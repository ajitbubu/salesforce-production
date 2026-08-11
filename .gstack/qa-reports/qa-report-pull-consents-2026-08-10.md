# QA Report — pull_consents.py (Salesforce consent collector)

- **Date:** 2026-08-10
- **Target:** CLI tool, tested live against org `MyOrg` (read-only SOQL only)
- **Tier:** Standard (fix critical/high/medium; defer low)
- **Mode:** Live CLI QA (no web UI — browser phases replaced by end-to-end CLI runs)
- **Health score:** baseline 96 → final 99

## Test matrix (all live against production org)

| # | Test | Result |
|---|------|--------|
| T1 | Full pull with `--out` | PASS — 19 records |
| T2 | Single email (`alice.brown@example.com`) | PASS — 2 records |
| T3 | Nonexistent email | PASS — clean warning, empty export |
| T4 | Apostrophe email (`o'brien@`) — SOQL escaping | PASS — no crash, no injection |
| T5 | Slash email (`x/y@`) — filename safety | **FAIL → FIXED** (ISSUE-001) |
| T6 | Bad `--org` alias | PASS (correct error, but raw traceback — ISSUE-003) |
| T7 | Repeated `setup_logger` calls | **FAIL → FIXED** (ISSUE-002) |
| T8 | `run_pull.sh bob.johnson@example.com` | PASS — exit 0, logged, export written |

## Issues

### ISSUE-001 — Export filename built from raw email (path traversal)
- **Severity:** Medium (Functional/Security)
- **Repro:** `python pull_consents.py "x/y@example.com"` created `exports/…-consents-x/y_at_example.com.json` (a subdirectory); `../` in the email would write outside `exports/` entirely, and `mkdir(parents=True)` creates the dirs.
- **Fix:** `pull_consents.py` — suffix now sanitized with `re.sub(r'[^A-Za-z0-9._-]', '_', …)`.
- **Status:** verified — re-run produced flat `…-consents-x_y_at_example.com.json`, no subdirs.
- **Commit:** a809788

### ISSUE-002 — Duplicate log lines from stacked handlers
- **Severity:** Medium (Functional)
- **Repro:** calling `setup_logger('x')` twice printed every log line twice.
- **Fix:** `utils/logger.py` — early return when the named logger already has handlers.
- **Status:** verified — repeat setup prints once.
- **Commit:** fe176ea

### ISSUE-003 — Raw traceback on bad `--org` alias
- **Severity:** Low (UX) — **deferred** (Standard tier)
- The RuntimeError message itself is good; wrapping `main()` to print it without a stack trace would be friendlier for cron logs.

### ISSUE-004 — `--out` help text names wrong default path
- **Severity:** Low (Content) — **deferred**
- Help says `data/exports/<timestamp>-consents.json`; actual default is `exports/<timestamp>-consents-<all|email>.json`.

## Regression tests

`tests/test_regressions.py` (stdlib `unittest`, no framework install needed) — 4 tests covering both fixes, all passing. Run: `python -m unittest discover tests`. Commit: 8365cb8.

## Repo changes made during QA

- `git init` + baseline commit (folder was not a repo; needed for atomic fix commits).
- `.gitignore` excludes `exports/`, `logs/`, `.venv/`, `__pycache__/` — exports contain personal data and must stay out of git (per README).

## Verified working

- sf CLI OAuth reuse (`from_cli`) authenticates cleanly.
- SOQL escaping blocks quote injection.
- Pagination path (`query_all`) exercised on full pulls.
- Empty-result and error paths behave sanely.

## PR summary

> QA found 4 issues, fixed 2 (both medium, verified with regression tests), deferred 2 low. Health score 96 → 99.
