# Production — Consent Data Collector

Self-contained folder for pulling consent data from Salesforce via the native
REST API (through `simple-salesforce`). This folder can be moved anywhere —
it has no dependencies on the rest of the repository.

## Contents

```
production/
├── pull_consents.py     # Main collector script
├── run_pull.sh          # Cron-friendly runner (logs to logs/pull.log)
├── utils/
│   ├── salesforce_client.py   # Salesforce REST API client wrapper
│   └── logger.py              # Console logger setup
├── requirements.txt     # Python dependencies
├── exports/             # Pulled data lands here (timestamped JSON)
└── logs/                # Runner logs
```

## Setup

```bash
# 1. Install dependencies (ideally in a venv)
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt

# 2. Authenticate the sf CLI (once; browser OAuth)
sf org login web --alias MyOrg --instance-url https://<your-org>.my.salesforce.com
```

## Usage

```bash
python pull_consents.py                        # pull ALL consents
python pull_consents.py alice@example.com      # pull one person's consents
python pull_consents.py --org OtherOrg         # different sf CLI org alias
python pull_consents.py --out /path/file.json  # custom output path

./run_pull.sh                                  # logged run, cron-ready
```

Output: `exports/<UTC timestamp>-consents-<all|email>.json`

## Notes

- Auth reuses the sf CLI OAuth session (`SalesforceClient.from_cli()`), so it
  works even when the org blocks SOAP `login()`.
- Full pulls use `query_all` (follows pagination; not capped at 2,000 records).
- Per-person lookups resolve `ContactPointEmail` IDs first because the
  `ContactPoint` field on `ContactPointConsent` is polymorphic and can't be
  filtered by email directly.
- Exports contain personal data (email addresses) — keep them out of git.
