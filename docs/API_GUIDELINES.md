# API Guidelines — Salesforce Consent Connector

How this connector talks to Salesforce: endpoints, authentication, payloads,
and the rules to follow when extending it. Covers both directions:

- **Pull (upstream read):** `pull_consents.py` in this folder reads consent
  out of Salesforce.
- **Push (downstream write):** `push_to_salesforce.py` in
  `salesforce-consent-creator/` writes consent decisions into Salesforce,
  the consent system of record.

Both use the **Salesforce REST API** (v67.0) over HTTPS. The `sf` CLI is
never on the data path — at most it supplies an OAuth token.

---

## 1. Base URL and versioning

```
https://orgfarm-41de2871f5-dev-ed.develop.my.salesforce.com/services/data/v67.0/
```

- Always call the org's **My Domain** instance URL, never `login.salesforce.com`,
  for data requests.
- Pin the API version in one place (the client wrapper). When bumping, bump
  everywhere at once and re-run the regression tests in `tests/`.

## 2. Authentication

Two supported modes, in order of preference:

| Mode | Flag | How it works | Use when |
|---|---|---|---|
| CLI OAuth session | `--auth cli` (default) | Reuses the `sf` CLI login (`sf org login web --alias MyOrg`); token fetched via `sf org auth show-access-token` | Developer machines; anywhere the CLI is installed |
| SOAP `login()` | `--auth env` | Fresh `login()` with `SALESFORCE_USERNAME` / `PASSWORD` / `SECURITY_TOKEN` from `.env` | Servers/containers without the CLI |

Every request then carries:

```
Authorization: Bearer <access token>
Content-Type: application/json
```

**Org prerequisites for `--auth env`** (both were required in this org; new
orgs ship with them off):

1. Setup → **User Interface** → check **"Enable SOAP API login()"**
   (one-way: cannot be disabled once enabled)
2. A permission set granting **"Use Any API Auth"**
   (`PermissionsUseAnyApiAuth`) assigned to the integration user

**Deprecation warning:** Salesforce retires SOAP `login()` in **Summer '27**.
Before then, migrate `--auth env` to a **Connected App with the OAuth 2.0
client-credentials flow**:

```
POST /services/oauth2/token
grant_type=client_credentials&client_id=<key>&client_secret=<secret>
```

The returned `access_token` plugs into the existing client unchanged
(`SalesforceClient(session_id=token, instance_url=...)`).

Credential rules:

- Credentials live in `.env` only; never commit them (`.env` is gitignored —
  keep it that way).
- Never log the bearer token. Redact `Authorization` in any debug output.
- One integration user per environment; don't share personal logins.

## 3. Pull API (read path)

Single endpoint, SOQL in the query string:

```
GET /services/data/v67.0/query/?q=<url-encoded SOQL>
```

- **Pagination:** when `done` is `false`, follow `nextRecordsUrl` until done.
  Always use the client's `query_all()` — a bare `query()` caps at 2,000
  records and silently under-reports.
- **Polymorphic fields:** `ContactPointConsent.ContactPoint` can't be
  filtered directly. Resolve `ContactPointEmail` IDs first, then filter with
  `ContactPointId IN (...)` — this is what `pull_consents.py` does for
  per-person lookups. For reads, use `TYPEOF ContactPoint WHEN
  ContactPointEmail THEN EmailAddress END`.
- **SOQL injection:** any user-supplied value interpolated into SOQL must go
  through `escape_soql()` (escapes `\` and `'`). No exceptions.
- Strip the `attributes` metadata from records before persisting
  (`clean_record()`).

## 4. Push API (write path)

The push walks the consent chain **Contact → Individual → ContactPointEmail
→ ContactPointConsent**, find-or-create at every step, so re-pushing the
same input is idempotent.

Create (returns the new `id`):

```
POST /services/data/v67.0/sobjects/Contact/
POST /services/data/v67.0/sobjects/Individual/
POST /services/data/v67.0/sobjects/ContactPointEmail/
POST /services/data/v67.0/sobjects/ContactPointConsent/
```

Update (returns 204 No Content):

```
PATCH /services/data/v67.0/sobjects/<Object>/<recordId>
```

Example — status change, the most common write:

```
PATCH /services/data/v67.0/sobjects/ContactPointConsent/0ZXaj0000001jkfGAA
{"PrivacyConsentStatus": "OptOut", "EffectiveFrom": "2026-08-14T01:45:55+00:00"}
```

Full create payload for a new consent:

```json
{
  "Name": "Marketing Email - OptIn - Vivek Kushwaha",
  "ContactPointId": "9Vlaj0000001Ym1CAE",
  "DataUsePurposeId": "0ZWaj0000006721GAA",
  "PrivacyConsentStatus": "OptIn",
  "EffectiveFrom": "2026-08-14T01:56:41+00:00"
}
```

Write rules:

- **Downstream never invents consent.** Writes happen only from a decision
  file produced upstream (see §5); ad-hoc manual edits are for repair only.
- **Update all matches, not the first.** Duplicate ContactPointEmails and
  consents exist in this org; a `LIMIT 1` update can leave a stale OptIn
  behind (observed with Alice Brown). When flipping status, query without
  `LIMIT` and update every matching consent for that person + purpose.
- Set `EffectiveFrom` to the decision time (UTC ISO-8601) on every status
  change. Never backdate.
- `Name` is display-only, max 80 chars. IDs, not names, are the identity.
- Field history on ContactPointConsent (`ContactPointConsentHistory`) is the
  audit trail — one more reason to change status via PATCH rather than
  delete/recreate.

## 5. Decision-file contract (pipeline input)

The push pipeline's public interface is a JSON array dropped into
`salesforce-consent-creator/data/incoming/`:

```json
[
  {
    "first_name": "Vivek",
    "last_name": "Kushwaha",
    "email": "vkushwaha@DataSafeguard.AI",
    "consent_status": "OptIn",
    "purpose": "Marketing Communications Consent (Test)"
  }
]
```

- Required: `last_name`, `email`.
- `consent_status`: one of `OptIn`, `OptOut`, `Seen`, `NotSeen`
  (default `OptIn`).
- `purpose`: must name an existing **DataUsePurpose** in the org; create the
  purpose first (`POST /sobjects/DataUsePurpose/` with
  `CanDataSubjectOptOut=true`), then reference it. Defaults to the value in
  `config.py`.
- Files are processed by `scripts/run_push.sh` (cron-friendly) and archived
  to `data/processed/` on success or `data/failed/` on any row failure.
  Failed files are safe to move back into `incoming/` and re-run —
  idempotency guarantees no duplicates.

## 6. Error handling and retries

- **401 / INVALID_SESSION_ID:** token expired. CLI mode: run any cheap query
  through the CLI first to refresh (the runners already do). Env mode: the
  client logs in fresh per run, so just retry.
- **Connection reset / 5xx:** transient — retry the whole file, not the row
  (observed once; the runner's failed/ quarantine + requeue handled it).
- **INVALID_OPERATION "SOAP API login() is disabled":** org toggle missing —
  see §2 prerequisites.
- **INSUFFICIENT_ACCESS "Use Any API Auth":** permission set missing — §2.
- Never retry a 400 (bad payload) unchanged; log it and quarantine the file.

## 7. Limits

- REST API calls count against the org's 24-hour API request allocation
  (15,000/day on Developer Edition). The 15-minute cron cadence uses ~100
  calls/day for pulls — plenty of headroom, but batch new integrations
  rather than polling per record.
- `query_all` pages are 2,000 records; don't hand-roll pagination.
- Payloads are small JSON; no need for the Bulk API below ~10k records per
  run. If volumes grow past that, move the push to Bulk API 2.0
  (`/jobs/ingest`) rather than looping REST calls.

## 8. Consent data model (what the endpoints operate on)

```
Contact ──IndividualId──▶ Individual ◀──ParentId── ContactPointEmail
                                                         ▲
                                                         │ ContactPointId
                                                  ContactPointConsent ──DataUsePurposeId──▶ DataUsePurpose
                                                  (PrivacyConsentStatus lives here)
```

Consent is **per contact point × per purpose**, not per person. A person's
current status for a purpose is the latest non-superseded ContactPointConsent
reachable through their contact points — when duplicates exist, resolve by
newest `EffectiveFrom` and fix the duplicates.

---

*Related docs: `ARCHITECTURE.md` (end-to-end flow), `HOW_IT_WORKS.md`
(pipeline mechanics), `USAGE_GUIDE.md` (commands).*
