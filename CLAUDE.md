# Tech stock daily report

A read-only website for Wei's father and family: a daily report on US and Taiwan tech companies, to stay informed for trading.

## Status (2026-12-15)

- First real-data run done locally on 2026-12-15 (Python 3.12, `.venv`). Nvidia, Apple and TSMC checked against company releases, Nasdaq and TWSE: matching, except as noted under "Watch out for".
- Each card shows a "Past year, by quarter" table (5 quarters), requested by Wei's father: easy access to old quarterly results. Keep the one-week estimate too.
- Publishing to a public GitHub repo with Pages on 2026-12-15, at Wei's request.

## Next steps

1. Run `python update.py` locally (use Python 3.12). This is the first real-data test. Fix whatever breaks.
2. Check a few companies against Yahoo Finance: price, last-day change, sales, gross margin, EPS. Check one Taiwan company's monthly sales against TWSE/MOPS.
3. View it: `python -m http.server -d docs`, then http://localhost:8000.
4. Create a public repo, push to `main`, and set Pages to deploy from GitHub Actions (commands below).
5. Confirm the "Daily update" run passes and the live page shows real data.
6. Share the link with the family.

```
git init -b main
git add .
git commit -m "Tech stock daily report"
gh repo create stock-dashboard --public --source . --push
gh api -X POST "repos/{owner}/{repo}/pages" -f build_type=workflow
gh run watch
```

- Push rejected over the workflow file: `gh auth refresh -s workflow`, then push again.
- First run failed at the Pages step: Pages was not enabled in time. Run `gh run rerun --failed`.
- Page address: `gh api "repos/{owner}/{repo}/pages" --jq .html_url`

Creating the public repo makes the code and page visible to anyone. Ask Wei before doing it.

## Files

- `watchlist.json`: the companies
- `universe.json`: the wider US list for the daily top 10, plus the TWSE industries included (all TWSE electronics companies)
- `update.py`: fetches data, computes the estimate, writes `docs/data.json`
- `docs/index.html`: the whole page (English/Chinese, light/dark), no build step
- `tests/test_update.py`: offline checks, run with `python tests/test_update.py`
- `.github/workflows/daily.yml`: runs weekdays at 22:17 UTC and on every push to `main`, saves the data, deploys

## Decided by Wei

- Public companies only, US and Taiwan
- Predict one week ahead
- A website the whole family can open
- Avoid AI if it isn't needed
- Get something working first, ask his father for details later

## Chosen by Claude, open to change

- The 10 companies are placeholders
- Estimate: a quarter of the 60-day trend, with an 80% range from recent volatility. Each card shows its 50-week track record beside "always guess up". Keep that comparison visible.
- Chinese mode uses red for up and green for down (Taiwan convention)
- GitHub Pages and Actions for hosting, because they are free

## Watch out for

- Rankings US list must report results in US$: Yahoo gives TSM/ASML ADR results in NT$/EUR against a US$ price (EPS 147, P/E 0.7 for TSM on 2026-12-19), so they're left out.
- Daily top 10 requested by Wei's father (2026-12-19): sales up/down, margin drop, EPS high to low, P/E low to high, drawn from as many companies as possible. ChatGPT API dropped (not needed). Free sources kept.

- `yfinance` is unofficial and for personal use. Yahoo may block GitHub's servers even if it works locally. If so, move the fetch to a home computer or use a paid source.
- Keep Python 3.12 in the workflow: 3.13+ is expected to reject TWSE's certificate.
- TWSE may refuse foreign servers. The page still works without monthly sales.
- Yahoo's statements no longer have EPS rows and sometimes call sales "Operating Revenue". US EPS comes from Yahoo's results-day figure (the analysts' basis, adjusted for some companies such as Nvidia); the page labels it.
- Never use Yahoo's EPS for Taiwan companies: it was wrong for Quanta and Delta. Taiwan EPS comes from TWSE's official year-to-date EPS, saved daily in `tw_ytd`. A quarter is exact once two year-to-date figures are saved; otherwise it is net income / official share count, marked "≈".
- Yahoo's quarterly statement can lag a quarter (Nvidia's October 2026 quarter was missing in December).
- Yahoo's last-day US close can differ from the official close by a few cents.
- Never commit simulated data to `docs/data.json`.

## Ask Wei's father

- Which companies does he follow?
- Is one week the right horizon?
- Is a website enough, or does he want LINE or email too?
