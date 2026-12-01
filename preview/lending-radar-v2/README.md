# Lending Radar v2 (staging)

A simple, mobile-first screen that uses **public credit-rating actions** as a proxy for whether a sector or company looks **OK / Caution / Avoid** to lend to right now.

This is a new version, built only on the `smartmoney-staging` preview path. It does not touch the live Lending Radar or the `india-regime-engine` repo.

**Staging URL:** https://cakashoza-cmyk.github.io/smartmoney-staging/preview/lending-radar-v2/

## Rules

- Official public pages, press releases, listing JSON and rationale PDFs only. No logins, paywalls or captcha bypass. Robots.txt and rate limits are respected.
- Every number is from a source or is shown as **Insufficient data**, never as zero.
- Industry and location are filled only where the agency states them. Company names are never used to guess a district.
- Thresholds live in `config/thresholds.json`, labelled **caution-only, not back-tested**, until a back-test is published on the page.
- No HDFC branding, no customer data, no buy/sell or investment calls.
- Educational trust line on the page: *Built from public credit-rating actions; not a credit decision; educational.*

## Run locally

```bash
cd preview/lending-radar-v2   # or this folder
pip install requests
# pdftotext (poppler-utils) is used for a capped set of CARE PDFs
python3 pipeline/run.py --pause 1.0
python3 -m pytest -q tests
# then serve this folder (index.html + data/)
```

`python3 pipeline/run.py --skip-fetch` rebuilds the UI bundle from `data/processed/actions.jsonl`.

GitHub Actions runs the same pipeline weekly (Saturday) and on demand, and commits `web/data/`.
