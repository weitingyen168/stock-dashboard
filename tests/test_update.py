"""Offline checks with simulated prices. Run: python tests/test_update.py"""
import math
import random
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).parent.parent))
import update as u

TODAY = pd.Timestamp.now().normalize()


def fake_prices(seed, start=100.0, n=500, vol=0.02):
    rng, p, out = random.Random(seed), start, []
    for _ in range(n):
        p *= math.exp(rng.gauss(0.0004, vol))
        out.append(p)
    return pd.DataFrame({"Close": out, "Adj Close": out}, index=pd.bdate_range(end=TODAY, periods=n))


def fake_income(seed=0, scale=1e10):
    ends = pd.to_datetime(["2026-09-30", "2026-06-30", "2026-03-31", "2025-12-31", "2025-09-30"])
    sales = [1.2 * scale, 1.1 * scale, 1.05 * scale, 1.08 * scale, 1.0 * scale]
    gross = [.48 * sales[0], .5 * sales[1], .5 * sales[2], .5 * sales[3], .46 * sales[4]]
    return pd.DataFrame([sales, gross, [2.4, 2.2, 2.1, 2.1, 2.0]], columns=ends,
                        index=["Total Revenue", "Gross Profit", "Diluted EPS"])


ROW = {"資料年月": "11511", "營業收入-當月營收": "300,000,000",
       "營業收入-上月比較增減(%)": "-3.5", "營業收入-去年同月增減(%)": "21.25"}


def test_range_is_calibrated():
    inside = weeks = 0
    for s in range(80):
        r = u.track_record(list(fake_prices(s)["Adj Close"]))
        inside, weeks = inside + r["in_range"], weeks + r["weeks"]
    assert 0.76 < inside / weeks < 0.84, inside / weeks


def test_no_peeking():
    """Changing the final week must not change what earlier weeks predicted."""
    p = list(fake_prices(1)["Adj Close"])
    seen, real = [], u.forecast
    u.forecast = lambda x: seen.append(tuple(x)) or real(x)
    try:
        u.track_record(p)
    finally:
        u.forecast = real
    assert len(seen) == u.TEST_WEEKS
    assert all(s == tuple(p[:len(s)]) and len(s) <= len(p) - u.HORIZON for s in seen)


def test_quarter():
    q = u.quarter_block(fake_income())
    assert q["end"] == "2026-09-30"
    assert abs(q["sales_yoy"] - .2) < 1e-9
    assert abs(q["margin_qoq"] + .02) < 1e-9 and abs(q["margin_yoy"] - .02) < 1e-9
    assert q["eps"] == 2.4 and q["eps_year_ago"] == 2.0 and q["eps_basis"] == "official"


def test_quarter_yahoo_gaps():
    """Revenue named "Operating Revenue" and no EPS rows, as Yahoo sends in late 2026."""
    df = fake_income().rename(index={"Total Revenue": "Operating Revenue"}).drop("Diluted EPS")
    reported = pd.Series([2.5, 2.3, 9.9], index=pd.to_datetime(["2026-10-28", "2025-10-29", "2027-01-28"]))
    q = u.quarter_block(df, reported)
    assert q["sales"] == 1.2e10 and abs(q["sales_yoy"] - .2) < 1e-9
    assert q["eps"] == 2.5 and q["eps_year_ago"] == 2.3 and q["eps_basis"] == "analyst"
    assert u.quarter_block(df)["eps"] is None


def test_quarter_history():
    q = u.quarter_block(fake_income())
    assert [r["end"] for r in q["history"]] == ["2026-09-30", "2026-06-30", "2026-03-31", "2025-12-31", "2025-09-30"]
    assert q["history"][0] == {"end": "2026-09-30", "sales": 1.2e10, "margin": .48, "eps": 2.4, "eps_approx": False}
    # Yahoo drops the oldest quarter: the saved one is kept
    short = u.quarter_block(fake_income().drop(columns=pd.Timestamp("2025-09-30")))
    kept = u.keep_history(short, q)
    assert [r["end"] for r in kept["history"]] == [r["end"] for r in q["history"]]
    # a new quarter pushes the oldest out
    newer = {"history": [{"end": "2026-12-31", "sales": 1, "margin": None, "eps": None}]}
    assert [r["end"] for r in u.keep_history(newer, q)["history"]][-1] == "2025-12-31"


def test_taiwan_eps():
    """Exact from two official year-to-date figures; otherwise net income / official shares."""
    df = pd.concat([fake_income().drop("Diluted EPS"),
                    pd.DataFrame([[1.5e9] * 5], columns=fake_income().columns, index=["Net Income Common Stockholders"])])
    ytd = {"2026Q3": {"eps": 6.0, "ni": 6e9}, "2026Q2": {"eps": 4.0, "ni": 4e9}}
    q = u.quarter_block(df, None, ytd)
    assert q["eps"] == 2.0 and not q["eps_approx"] and q["eps_basis"] == "official"
    assert q["eps_year_ago"] == 1.5 and q["eps_year_ago_approx"]
    assert q["history"][1]["eps"] == 1.5 and q["history"][1]["eps_approx"]
    assert q["tw_ytd"] == ytd
    assert u.quarter_block(df, None, {})["eps"] is None  # nothing official: show nothing


def test_month():
    m = u.month_block(ROW)
    assert m["end"] == "2026-11" and m["sales"] == 3e11
    assert m["yoy"] == .2125 and m["mom"] == -.035


def test_failure_keeps_old_data():
    def fail(*_, **__):
        raise RuntimeError("down")
    saved = u.fetch_prices, u.fetch_income, u.fetch_tw_revenue, u.fetch_tw_ytd, u.time.sleep
    u.fetch_prices = u.fetch_income = u.fetch_tw_revenue = u.fetch_tw_ytd = fail
    u.time.sleep = lambda s: None
    try:
        w = [{"symbol": "2330.TW", "market": "TW", "en": "TSMC", "zh": "台積電"}]
        old = {"2330.TW": {"prices": {"as_of": "x"}, "quarter": {"end": "q"}, "month": {"end": "m"}}}
        got, fresh, *_ = u.build(w, old, "2026-12-15")
    finally:
        u.fetch_prices, u.fetch_income, u.fetch_tw_revenue, u.fetch_tw_ytd, u.time.sleep = saved
    assert fresh == 0 and got[0]["prices"] == {"as_of": "x"} and got[0]["month"] == {"end": "m"}


def test_us_fundamentals():
    f = u.us_fundamentals(fake_income())
    assert round(f["sales_yoy"], 4) == 0.2 and round(f["margin_qoq"], 4) == -0.02
    assert f["eps"] == 2.4 and round(f["eps_ttm"], 2) == 8.8   # last four quarters


def tw_row(code, name, industry, sales_k, yoy, ym="11511"):
    return {"資料年月": ym, "公司代號": code, "公司名稱": name, "產業別": industry,
            "營業收入-當月營收": str(sales_k), "營業收入-上月比較增減(%)": "0",
            "營業收入-去年同月增減(%)": str(yoy)}


def test_rankings():
    revenue = {r["公司代號"]: r for r in [
        tw_row("2330", "台積電", "半導體業", 300_000_000, 20),
        tw_row("2454", "聯發科", "半導體業", 50_000_000, -5),
        tw_row("9999", "小公司", "半導體業", 50_000, 900),        # under the floor: not ranked on growth
        tw_row("1101", "台泥", "水泥工業", 14_000_000, 6),        # not electronics: left out
        tw_row("2317", "鴻海", "其他電子業", 700_000_000, 10, ym="11510"),  # older month: not compared
    ]}
    ytd = {"2330": {"period": "2026Q3", "eps": 45.0}, "2454": {"period": "2026Q3", "eps": 50.0},
           "2317": {"period": "2026Q2", "eps": 99.0}}
    tw = u.tw_universe(revenue, ytd, {"2330": 25.0, "2454": None}, {"半導體業", "其他電子業"})
    assert set(tw) == {"2330", "2454", "9999", "2317"}
    us = {"A": {"symbol": "A", "name": "A", "sales_yoy": .3, "margin_qoq": -.01, "eps": 1.0, "pe": 40.0},
          "B": {"symbol": "B", "name": "B", "sales_yoy": -.1, "margin_qoq": .02, "eps": 3.0, "pe": -5.0},
          "C": {"symbol": "C", "name": "C", "sales_yoy": None, "margin_qoq": None, "eps": 2.0, "pe": 12.0}}
    r = u.rankings(us, tw)
    assert [i["symbol"] for i in r["US"]["sales_up"]] == ["A", "B"]
    assert [i["symbol"] for i in r["US"]["sales_down"]] == ["B"]
    assert [i["symbol"] for i in r["US"]["margin_drop"]] == ["A"]
    assert [i["symbol"] for i in r["US"]["eps"]] == ["B", "C", "A"]
    assert [i["symbol"] for i in r["US"]["pe"]] == ["C", "A"]        # negative P/E left out
    t = r["TW"]
    assert t["month"] == "2026-11" and t["eps_period"] == "2026Q3" and t["count"] == 4
    assert [i["symbol"] for i in t["sales_up"]] == ["2330", "2454"]  # small and older-month companies skipped
    assert [i["symbol"] for i in t["eps"]] == ["2454", "2330"]        # Q2 figure not mixed with Q3
    assert [i["symbol"] for i in t["pe"]] == ["2330"]


if __name__ == "__main__":
    for k, f in list(globals().items()):
        if k.startswith("test_"):
            f()
            print("ok", k)
