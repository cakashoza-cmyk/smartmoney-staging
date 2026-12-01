# Money Flow (staging)

A tab of [India Smart Money](https://cakashoza-cmyk.github.io/smartmoney-staging/) that tracks where disclosed funds are moving in Indian capital markets, in four layers, from free official sources only.

Staging URL: https://cakashoza-cmyk.github.io/smartmoney-staging/preview/money-flow/

This is an additive preview. It does not change existing Smart Money tables, identifiers or JSON exports, and it does not touch the live site.

## What it shows

A short, deterministic summary of “where is money going this week / month?”, then four collapsible layers:

1. **Investor-type flows** — NSDL daily confirmed FPI equity (and debt) nets, with 1-week, 1-month, 3-month and 12-month totals; NSE provisional FII and DII cash-market flows for the sessions on file; AMFI monthly mutual-fund net inflows by scheme category.
2. **Sector flows** — NSDL fortnightly FPI net investment and assets under custody by sector. Mutual-fund *sector* allocation is not published by AMFI as a free official aggregate, so that line is marked Unknown unless a partial picture can be built from parsed AMC monthly portfolio files.
3. **Stock-level flows** — quarter-to-quarter shareholding-pattern changes (promoter, FII/FPI, DII, mutual fund, public) for the Nifty 500, plus NSE bulk and block deals.
4. **Insider signals** — SEBI PIT Regulation 7(2) filings (quantities from official XBRL), SAST Regulation 29, and the NSE Regulation 31 pledged-share book, with clusters (several people buying the same company, or a rise in pledged share when two snapshots exist).

Every figure has a source, a link and an as-of date. Missing data is shown as “Insufficient data” or “Unknown”, never as zero. No language model writes numbers. There are no buy, sell or target calls.

Analyst notes, if any, sit in a clearly labelled box separate from the official figures.

## Sources

| Layer | Source | Official page |
| --- | --- | --- |
| FPI daily | NSDL daily trends (latest + archive, month at a time) | [Latest](https://www.fpi.nsdl.co.in/web/Reports/Latest.aspx), [Archive](https://www.fpi.nsdl.co.in/web/Reports/Archive.aspx) |
| FII / DII daily | NSE provisional cash-market API (latest session; history accumulates) | [NSE FII/DII](https://www.nseindia.com/reports/fii-dii) |
| MF category | AMFI monthly workbook | [AMFI monthly](https://www.amfiindia.com/research-information/amfi-monthly) |
| FPI sector | NSDL fortnightly sector-wise FPI investment | [NSDL fortnightly](https://www.fpi.nsdl.co.in/web/Reports/FPI_Fortnightly_Selection.aspx) |
| MF sector | AMC monthly portfolios, when parsed (partial) | [AMFI portfolio disclosure](https://www.amfiindia.com/online-center/portfolio-disclosure) |
| Shareholding | NSE XBRL shareholding patterns, Nifty 500 | [NSE SHP](https://www.nseindia.com/companies-listing/corporate-filings-shareholding-pattern) |
| Deals | NSE bulk and block deals | [NSE deals](https://www.nseindia.com/report-detail/display-bulk-and-block-deals) |
| Insiders | NSE PIT (`/api/corporates-pit-gg` + XBRL), SAST Reg 29, pledged-share book | [PIT](https://www.nseindia.com/companies-listing/corporate-filings-insider-trading), [SAST 29](https://www.nseindia.com/companies-listing/corporate-filings-regulation-29), [Reg 31](https://www.nseindia.com/companies-listing/corporate-filings-regulation-31) |

Known gaps, not worked around:

- NSE does not publish a working public historical FII/DII API (tested endpoints returned 404 or 503). Week/month/quarter/year DII (and NSE FII) totals are shown only when enough sessions have been accumulated.
- BSE FII/DII and BSE deal/insider pages returned a JavaScript shell or HTML rather than data. They are marked blocked.
- CDSL’s daily FPI cash table was stale when checked (August 2024 figures beside current derivative figures) and is not used.
- AMFI’s free monthly report is by scheme category, not by equity sector.
- The NSE pledge API is a current book, not a labelled creation/release log. A rise or fall is shown only when two snapshots can be compared.

NSE often returns 403 on the homepage and still serves the public JSON APIs after a cookie warm-up, which is how the main Smart Money pipeline already talks to NSE. If a job is blocked from GitHub Actions, the source is marked blocked and earlier rows are kept.

## Refresh

GitHub Actions, zero cost, on a weekday evening IST schedule (and on demand):

```
python3 pipeline/run.py --db data/smartmoney.db
```

The optional database is the public Smart Money release asset (read-only). It is not committed, and this preview never writes to the live `india-regime-engine` or `smartmoney` repositories.

## Tests

```
python3 -m pytest -q tests
```
