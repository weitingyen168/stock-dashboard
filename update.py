"""Fetch prices and fundamentals, forecast next week, write docs/data.json.

Run once a day: python update.py
"""
import json
import math
import sys
import time
from datetime import date, datetime, timezone
from pathlib import Path

import pandas as pd
import requests
import yfinance as yf

ROOT = Path(__file__).parent
OUT = ROOT / "docs" / "data.json"
TWSE_REVENUE = "https://openapi.twse.com.tw/v1/opendata/t187ap05_L"
TWSE_EPS = "https://openapi.twse.com.tw/v1/opendata/t187ap14_L"        # year-to-date EPS
TWSE_INCOME = "https://openapi.twse.com.tw/v1/opendata/t187ap06_L_ci"  # year-to-date income

HORIZON = 5         # trading days ahead ("next week")
TREND_DAYS = 60     # how far back the trend looks
TREND_WEIGHT = 0.25 # keep only a quarter of the trend: most of it doesn't persist
Z80 = 1.2816        # width of an 80% range
CHART_DAYS = 126    # about six months
TEST_WEEKS = 50     # past weeks used for the track record
HISTORY_QUARTERS = 5  # about a year: this quarter back to the same one last year


# ---------- forecast ----------

def forecast(prices):
    """Next-week change from a list of adjusted closes, as fractions.

    Centre: a damped version of the recent trend.
    Range: recent volatility (recent days count more), 80% wide.
    """
    r = [math.log(b / a) for a, b in zip(prices, prices[1:])]
    mean = sum(r[-TREND_DAYS:]) / TREND_DAYS * TREND_WEIGHT * HORIZON
    var = sum(x * x for x in r[:20]) / 20
    for x in r[20:]:
        var = 0.94 * var + 0.06 * x * x
    spread = Z80 * math.sqrt(var * HORIZON)
    return {
        "mid": math.exp(mean) - 1,
        "low": math.exp(mean - spread) - 1,
        "high": math.exp(mean + spread) - 1,
    }


def track_record(prices):
    """Replay the forecast on past weeks, using only data known at the time."""
    weeks = in_range = direction = went_up = 0
    for k in range(1, TEST_WEEKS + 1):
        i = len(prices) - 1 - k * HORIZON
        if i < 2 * TREND_DAYS:
            break
        f = forecast(prices[: i + 1])
        actual = prices[i + HORIZON] / prices[i] - 1
        weeks += 1
        in_range += f["low"] <= actual <= f["high"]
        direction += (f["mid"] > 0) == (actual > 0)
        went_up += actual > 0
    return {"weeks": weeks, "in_range": in_range,
            "direction": direction, "always_up": went_up}


# ---------- fetching ----------

def retry(fn, tries=4, wait=15):
    for n in range(tries):
        try:
            return fn()
        except Exception as e:
            if n == tries - 1:
                raise
            print(f"  retrying after: {e}")
            time.sleep(wait * 2 ** n)


def fetch_prices(symbol):
    def go():
        df = yf.Ticker(symbol).history(period="2y", auto_adjust=False)
        df = df.dropna(subset=["Close", "Adj Close"])
        if len(df) < 2 * TREND_DAYS:
            raise RuntimeError(f"only {len(df)} days of prices for {symbol}")
        return df
    return retry(go)


def fetch_income(symbol, want_reported=True):
    """Quarterly income statement, plus the EPS Yahoo reports on results day.

    Yahoo's statements often lack EPS rows; the results-day figure fills the
    gap. It is the number compared with analysts' estimates, which for some
    companies (Nvidia) is adjusted rather than the official (GAAP) EPS.
    """
    def go():
        df = yf.Ticker(symbol).quarterly_income_stmt
        if df is None or df.empty:
            raise RuntimeError(f"no quarterly results for {symbol}")
        return df
    df = retry(go, tries=3)
    if not want_reported:
        return df, None
    try:
        dates = yf.Ticker(symbol).get_earnings_dates(limit=12)
        reported = dates["Reported EPS"].dropna()
        reported.index = reported.index.tz_localize(None).normalize()
    except Exception as e:
        print(f"  reported EPS unavailable: {e}")
        reported = None
    return df, reported


def fetch_tw_revenue():
    """Official monthly revenue for every TWSE-listed company, by stock code."""
    def go():
        res = requests.get(TWSE_REVENUE, timeout=60,
                           headers={"User-Agent": "Mozilla/5.0"})
        res.raise_for_status()
        return {row["公司代號"]: row for row in res.json()}
    return retry(go, tries=3)


def fetch_tw_ytd():
    """Official year-to-date EPS and net income for the latest reported quarter.

    By stock code: {"period": "2026Q3", "eps": 20.03, "ni": net income to owners, NT$}.
    """
    def get(url):
        res = requests.get(url, timeout=60, headers={"User-Agent": "Mozilla/5.0"})
        res.raise_for_status()
        return {row["公司代號"]: row for row in res.json()}
    eps, income = retry(lambda: get(TWSE_EPS), tries=3), retry(lambda: get(TWSE_INCOME), tries=3)
    out = {}
    for code, row in eps.items():
        ni = number(income.get(code, {}).get("淨利（淨損）歸屬於母公司業主", ""))
        e = number(row.get("基本每股盈餘(元)", ""))
        if ni is not None and e is not None:
            out[code] = {"period": f"{int(row['年度']) + 1911}Q{int(row['季別'])}", "eps": e, "ni": ni * 1000}
    return out


# ---------- shaping ----------

def number(x):
    try:
        x = float(str(x).replace(",", ""))
    except ValueError:
        return None
    return x if math.isfinite(x) else None


def change(new, old):
    if new is None or old is None or old <= 0:
        return None
    return new / old - 1


def price_block(df):
    close = [float(x) for x in df["Close"]]
    adjusted = [float(x) for x in df["Adj Close"]]
    days = [d.strftime("%Y-%m-%d") for d in df.index]
    back = lambda n: change(close[-1], close[-1 - n]) if len(close) > n else None
    return {
        "as_of": days[-1],
        "price": close[-1],
        "day": back(1), "month": back(21), "year": back(252),
        "dates": days[-CHART_DAYS:],
        "closes": [round(x, 2) for x in close[-CHART_DAYS:]],
        "forecast": forecast(adjusted),
        "record": track_record(adjusted),
    }


def quarter_block(df, reported=None, tw_ytd=None):
    """Latest quarter with sales, compared with the same quarter last year.

    reported: EPS by results date, used when the statement has no EPS rows.
    tw_ytd: for Taiwan companies, official year-to-date EPS saved by quarter
      ({"2026Q3": {"eps": .., "ni": ..}}). Yahoo's EPS for Taiwan is unreliable.
    """
    def get(name, col):
        return number(df.at[name, col]) if name in df.index else None

    def sales(col):
        # Yahoo uses either name, depending on the company and the day
        total = get("Total Revenue", col)
        return total if total else get("Operating Revenue", col)

    def margin(col):
        s, gross = sales(col), get("Gross Profit", col)
        return gross / s if s and gross is not None else None

    def statement_eps(col):
        diluted = get("Diluted EPS", col)
        return diluted if diluted is not None else get("Basic EPS", col)

    def reported_eps(col):
        """First results announced within 120 days after the quarter ended."""
        if reported is None:
            return None
        end = pd.Timestamp(col)
        hits = sorted((d, v) for d, v in reported.items() if 0 < (d - end).days <= 120)
        return number(hits[0][1]) if hits else None

    def tw_eps(col):
        """Exact when this and the previous year-to-date figure are saved.
        Otherwise approximate: net income / shares implied by the latest report."""
        end = pd.Timestamp(col)
        y, q = end.year, (end.month - 1) // 3 + 1
        this, before = tw_ytd.get(f"{y}Q{q}"), tw_ytd.get(f"{y}Q{q - 1}")
        if this and (q == 1 or before):
            return round(this["eps"] - (before["eps"] if q > 1 else 0), 2), False
        latest = tw_ytd[max(tw_ytd)] if tw_ytd else None
        ni = get("Net Income Common Stockholders", col)
        if not latest or latest["eps"] <= 0 or ni is None:
            return None, False
        return round(ni / (latest["ni"] / latest["eps"]), 2), True

    cols = sorted((c for c in df.columns if sales(c)), reverse=True)
    if not cols:
        raise RuntimeError("no quarter with sales in the statement")
    if tw_ytd is not None:
        adjusted, eps_of = False, tw_eps
    else:
        adjusted = statement_eps(cols[0]) is None
        eps_of = (lambda c: (reported_eps(c), False)) if adjusted else (lambda c: (statement_eps(c), False))
    eps = lambda c: eps_of(c)[0]
    approx = lambda c: eps_of(c)[1]
    now = cols[0]
    gap = lambda c: (pd.Timestamp(now) - pd.Timestamp(c)).days
    prev = next((c for c in cols if 80 <= gap(c) <= 100), None)
    year = next((c for c in cols if 350 <= gap(c) <= 380), None)
    diff = lambda a, b: a - b if a is not None and b is not None else None
    m = margin(now)
    return {
        "end": pd.Timestamp(now).strftime("%Y-%m-%d"),
        "sales": sales(now),
        "sales_yoy": change(sales(now), sales(year)) if year else None,
        "sales_qoq": change(sales(now), sales(prev)) if prev else None,
        "margin": m,
        "margin_qoq": diff(m, margin(prev)) if prev else None,
        "margin_yoy": diff(m, margin(year)) if year else None,
        "eps": eps(now),
        "eps_year_ago": eps(year) if year else None,
        "eps_approx": approx(now),
        "eps_year_ago_approx": approx(year) if year else False,
        "eps_basis": "analyst" if adjusted else "official",
        "history": [{"end": pd.Timestamp(c).strftime("%Y-%m-%d"), "sales": sales(c),
                     "margin": margin(c), "eps": eps(c), "eps_approx": approx(c)}
                    for c in cols[:HISTORY_QUARTERS]],
        **({"tw_ytd": tw_ytd} if tw_ytd is not None else {}),
    }


def month_block(row):
    """TWSE dates are ROC years: 11511 means November 2026."""
    ym = str(row["資料年月"])
    pct = lambda key: None if number(row[key]) is None else number(row[key]) / 100
    return {
        "end": f"{int(ym[:-2]) + 1911}-{ym[-2:]}",
        "sales": number(row["營業收入-當月營收"]) * 1000,  # reported in NT$ thousands
        "mom": pct("營業收入-上月比較增減(%)"),
        "yoy": pct("營業收入-去年同月增減(%)"),
    }


def keep_history(block, old):
    """Add saved quarters that Yahoo no longer sends, so the year stays complete."""
    if block and old:
        have = {r["end"] for r in block["history"]}
        rows = block["history"] + [r for r in old.get("history", []) if r["end"] not in have]
        block["history"] = sorted(rows, key=lambda r: r["end"], reverse=True)[:HISTORY_QUARTERS]
    return block


def mark_new(block, old, today):
    """Remember the day a new quarter or month first appeared."""
    if block and old:
        block["new_on"] = old.get("new_on") if old["end"] == block["end"] else today
    return block


# ---------- daily rankings (a wider list of companies) ----------

TWSE_PE = "https://openapi.twse.com.tw/v1/exchangeReport/BWIBBU_ALL"
TOP = 10
TW_SALES_FLOOR = 1e9   # NT$1 billion a month to enter the Taiwan sales-growth lists


def fetch_tw_pe():
    """Official P/E for every TWSE-listed company, by stock code."""
    def go():
        res = requests.get(TWSE_PE, timeout=60, headers={"User-Agent": "Mozilla/5.0"})
        res.raise_for_status()
        return {row["Code"]: number(row.get("PEratio")) for row in res.json()}
    return retry(go, tries=3)


def fetch_us_closes(symbols):
    """Latest close for many US symbols in one request."""
    df = yf.download(symbols, period="7d", auto_adjust=False, progress=False, threads=True)["Close"]
    out = {}
    for s in symbols:
        if s in df:
            col = df[s].dropna()
            if len(col):
                out[s] = float(col.iloc[-1])
    return out


def us_fundamentals(df):
    """Latest-quarter figures for ranking, from a quarterly income statement."""
    q = quarter_block(df)
    eps4 = [r["eps"] for r in q["history"][:4]]
    return {
        "end": q["end"],
        "sales_yoy": q["sales_yoy"],
        "margin": q["margin"],
        "margin_qoq": q["margin_qoq"],
        "eps": q["eps"],
        "eps_ttm": sum(eps4) if len(eps4) == 4 and None not in eps4 else None,
    }


def us_universe(universe, old):
    """Fundamentals and price for every US company in the universe.
    A company that fails today keeps yesterday's figures."""
    symbols = [c["symbol"] for c in universe]
    try:
        closes = fetch_us_closes(symbols)
    except Exception as e:
        print(f"US prices for rankings unavailable: {e}")
        closes = {}
    out = {}
    for c in universe:
        s = c["symbol"]
        item = {"symbol": s, "name": c["en"]}
        try:
            item.update(us_fundamentals(yf.Ticker(s).quarterly_income_stmt))
        except Exception as e:
            print(f"  {s}: results unavailable ({e})")
            item.update({k: v for k, v in old.get(s, {}).items() if k not in ("price", "pe")})
        price = closes.get(s) or old.get(s, {}).get("price")
        item["price"] = price
        ttm = item.get("eps_ttm")
        item["pe"] = price / ttm if price and ttm and ttm > 0 else None
        out[s] = item
        time.sleep(0.3)
    return out


def tw_universe(revenue, ytd, pe, industries):
    """Every TWSE electronics company: latest monthly sales, year-to-date EPS, P/E."""
    out = {}
    for code, row in revenue.items():
        if row.get("產業別") not in industries:
            continue
        try:
            month = month_block(row)
        except Exception:
            continue
        e = ytd.get(code, {})
        sales = month["sales"]
        out[code] = {
            "symbol": code, "name": row.get("公司名稱", code), "industry": row["產業別"],
            "month": month["end"], "sales": sales,
            # tiny companies swing by hundreds of percent; rank growth only above the floor
            "sales_yoy": month["yoy"] if sales and sales >= TW_SALES_FLOOR else None,
            "eps_ytd": e.get("eps"), "eps_period": e.get("period"),
            "pe": pe.get(code),
        }
    return out


def top(items, key, reverse=True, keep=lambda v: True):
    """The TOP items by `key`, skipping missing values."""
    have = [i for i in items if i.get(key) is not None and keep(i[key])]
    have.sort(key=lambda i: i[key], reverse=reverse)
    return [{"symbol": i["symbol"], "name": i["name"], "value": i[key]} for i in have[:TOP]]


def rankings(us, tw):
    u, t = list(us.values()), list(tw.values())
    month = max((i["month"] for i in t), default=None)
    period = max((i["eps_period"] for i in t if i.get("eps_period")), default=None)
    t_month = [i for i in t if i["month"] == month]          # compare like with like
    t_eps = [i for i in t if i.get("eps_period") == period]
    return {
        "US": {
            "count": len(u),
            "sales_up": top(u, "sales_yoy"),
            "sales_down": top(u, "sales_yoy", reverse=False, keep=lambda v: v < 0),
            "margin_drop": top(u, "margin_qoq", reverse=False, keep=lambda v: v < 0),
            "eps": top(u, "eps"),
            "pe": top(u, "pe", reverse=False, keep=lambda v: v > 0),
        },
        "TW": {
            "count": len(t),
            "month": month,
            "eps_period": period,
            "sales_floor": TW_SALES_FLOOR,
            "sales_up": top(t_month, "sales_yoy"),
            "sales_down": top(t_month, "sales_yoy", reverse=False, keep=lambda v: v < 0),
            "eps": top(t_eps, "eps_ytd"),
            "pe": top(t, "pe", reverse=False, keep=lambda v: v > 0),
        },
    }


# ---------- main ----------

def build(watchlist, previous, today):
    tw, tw_ytd = {}, {}
    if any(c["market"] == "TW" for c in watchlist):
        try:
            tw = fetch_tw_revenue()
        except Exception as e:
            print(f"Taiwan monthly revenue unavailable: {e}")
        try:
            tw_ytd = fetch_tw_ytd()
        except Exception as e:
            print(f"Taiwan official EPS unavailable: {e}")

    companies, fresh = [], 0
    for c in watchlist:
        symbol = c["symbol"]
        old = previous.get(symbol, {})
        print(symbol)
        item = dict(c)

        try:
            item["prices"] = price_block(fetch_prices(symbol))
            fresh += 1
        except Exception as e:
            print(f"  prices failed: {e}")
            item["prices"] = old.get("prices")

        try:
            is_tw = c["market"] == "TW"
            saved = None
            if is_tw:  # add today's official year-to-date figure to the saved ones
                saved = dict((old.get("quarter") or {}).get("tw_ytd", {}))
                latest = tw_ytd.get(symbol.split(".")[0])
                if latest:
                    saved[latest["period"]] = {"eps": latest["eps"], "ni": latest["ni"]}
            df, reported = fetch_income(symbol, want_reported=not is_tw)
            q = keep_history(quarter_block(df, reported, saved), old.get("quarter"))
            item["quarter"] = mark_new(q, old.get("quarter"), today)
        except Exception as e:
            print(f"  quarterly results failed: {e}")
            item["quarter"] = old.get("quarter")

        row = tw.get(symbol.split(".")[0]) if c["market"] == "TW" else None
        try:
            item["month"] = mark_new(month_block(row), old.get("month"), today) if row else old.get("month")
        except Exception as e:
            print(f"  monthly revenue failed: {e}")
            item["month"] = old.get("month")

        companies.append(item)
        time.sleep(1)  # be polite to the free data source
    return companies, fresh, tw, tw_ytd


def main():
    watchlist = json.loads((ROOT / "watchlist.json").read_text(encoding="utf-8"))
    universe = json.loads((ROOT / "universe.json").read_text(encoding="utf-8"))
    previous, saved = {}, {}
    if OUT.exists():
        saved = json.loads(OUT.read_text(encoding="utf-8"))
        previous = {c["symbol"]: c for c in saved["companies"]}
    companies, fresh, tw, tw_ytd = build(watchlist, previous, date.today().isoformat())
    if not fresh:
        sys.exit("No prices could be fetched. Leaving the last good data in place.")
    data = {"updated": datetime.now(timezone.utc).isoformat(timespec="seconds"), "companies": companies}

    # Rankings are extra: if they fail, the report still publishes with yesterday's
    try:
        print(f"Rankings: {len(universe['us'])} US companies")
        us = us_universe(universe["us"], saved.get("universe_us", {}))
        try:
            pe = fetch_tw_pe()
        except Exception as e:
            print(f"Taiwan P/E unavailable: {e}")
            pe = {}
        data["universe_us"] = us
        data["rankings"] = rankings(us, tw_universe(tw, tw_ytd, pe, set(universe["tw_industries"])))
        data["rankings"]["as_of"] = date.today().isoformat()
    except Exception as e:
        print(f"Rankings failed, keeping the last ones: {e}")
        for key in ("universe_us", "rankings"):
            if key in saved:
                data[key] = saved[key]
    OUT.write_text(json.dumps(data, ensure_ascii=False, allow_nan=False), encoding="utf-8")
    print(f"Wrote {OUT}: {fresh} of {len(watchlist)} companies have fresh prices")


if __name__ == "__main__":
    main()
