# Tech stock daily report

**Live page: https://weitingyen168.github.io/stock-dashboard/**

A web page that refreshes every weekday with prices, a next-week estimate, sales, gross margin and EPS for US and Taiwan tech companies. No AI and no API keys. I built it for my family, who follow these companies.

**How it runs:** a GitHub Actions job runs the tests, fetches the data, commits `docs/data.json` (the daily "Daily data" commits) and redeploys GitHub Pages, every weekday after both markets close. There's no server.

**Keeping the estimate honest:** every card shows how the same method would have done on each of the past 50 weeks, using only prices known at the time. In the December 2026 run, the price landed inside the 80% range 31 to 42 times out of 50, depending on the stock. That's a little under the target, so the range is somewhat too narrow, and the direction call is about a coin flip. The page shows that track record beside "always guess up" so nobody reads too much into it.

Each company also shows its last five quarters (about a year) of sales, gross margin and EPS. Taiwan EPS comes from the Taiwan Stock Exchange; Yahoo's Taiwan EPS is unreliable.

## Put it online

1. Create an empty **public** GitHub repo (free GitHub Pages needs public) and push these files to `main`.
2. In the repo: **Settings > Pages > Source: GitHub Actions**.
3. **Actions > Daily update > Run workflow**. The link appears on the finished run.

Anyone with the link can open the page.

## Try it on your computer

```
pip install -r requirements.txt
python update.py
python -m http.server -d docs
```

Then open http://localhost:8000.

## Daily top 10

Below the overview, the page ranks a wider list of companies each day: sales growth and drops, biggest gross-margin drops (US), EPS from high to low, and P/E from low to high.

- **US:** the ~80 large tech companies in `universe.json`, one Yahoo request each. P/E is the price divided by the last four quarters of EPS.
- **Taiwan:** every TWSE-listed company in the electronics industries (about 460), from the exchange's open data: monthly sales, year-to-date EPS and the official P/E. Sales growth only counts companies with NT$1 billion+ in monthly sales, because tiny companies swing by hundreds of percent.
- If the rankings fail on a given day, the page keeps the previous day's.

## Change the companies

Edit `watchlist.json`. Taiwan Stock Exchange companies use `.TW` (`2330.TW`). Companies on the Taipei Exchange use `.TWO`; they work, but without monthly sales.

## How the next-week estimate works

- **Middle:** one quarter of the average 60-day trend, carried forward five trading days.
- **Range:** based on recent volatility, sized so the price should land inside about 80% of the time.
- **Track record:** the same method replayed on the past 50 weeks, using only prices known at each point.

It ignores news and earnings dates.

## If something breaks

- If a source fails, the page keeps that company's last good numbers and names any company with older prices.
- If no prices load, the run fails and the site stays as it was.
- Prices come from `yfinance`, an unofficial Yahoo Finance library for personal use. Yahoo sometimes blocks it; if that happens often, replace `fetch_prices` and `fetch_income` in `update.py` with a paid source.
