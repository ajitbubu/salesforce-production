# How We Built the Consent Connector — Step by Step

This document walks through how this connector was built and how consent data
flows from **upstream** (where a person makes a consent decision) into
**Salesforce** (the system of record) and out to **downstream** systems (which
read and honor it). Each step shows what we did, why, and the actual commands.

*(Deeper references: [ARCHITECTURE.md](ARCHITECTURE.md) for diagrams,
[USAGE_GUIDE.md](USAGE_GUIDE.md) for the full command reference.)*

**The flow at a glance:**

```mermaid
flowchart TD
    A["UPSTREAM<br/>web form · CRM export · support team<br/>(a person makes a consent decision)"]
    B["JSON export file<br/>dropped into data/incoming/"]
    C["cron job — every 15 minutes<br/>scripts/run_push.sh"]
    D["push_to_salesforce.py<br/>validate rows → find-or-create → update"]
    E["SALESFORCE — system of record<br/>Contact → Individual → ContactPointEmail<br/>→ ContactPointConsent ← DataUsePurpose"]
    F["ContactPointConsentHistory<br/>audit trail (old → new, timestamped)"]
    G["DOWNSTREAM<br/>marketing platform · analytics · audits<br/>pull current state with SOQL"]

    A --> B --> C --> D
    D -->|"REST API<br/>(sf CLI OAuth session)"| E
    E --> F
    E -->|"read-only"| G
```

---

## Step 1 — Set up the Python project

Create an isolated environment and install dependencies, so the connector's
libraries don't clash with anything else on the machine:

```bash
cd salesforce-consent-creator
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

Key dependency: **`simple-salesforce`** — a Python wrapper around the
Salesforce REST API.

Credentials live in `.env` (copied from `.env.example`), loaded by
`config.py` via `python-dotenv`. The file stays local and is never committed:

```ini
SALESFORCE_USERNAME=you@yourorg.com
SALESFORCE_PASSWORD=YourPassword
SALESFORCE_SECURITY_TOKEN=YourSecurityToken
SALESFORCE_INSTANCE_URL=https://<your-org>.my.salesforce.com
```

---

## Step 2 — Solve authentication (the first real obstacle)

Our first attempt used username + password + security token (SOAP login).
The org rejected it:

```text
INVALID_OPERATION: SOAP API login() is disabled by default in this org.
```

Modern Salesforce orgs block password-based API logins by default. Rather than
weakening org security, we switched to **OAuth via the Salesforce CLI**:

```bash
# One-time: browser-based login, session stored securely by the CLI
sf org login web --alias MyOrg \
  --instance-url https://<your-org>.my.salesforce.com --set-default
```

The connector (`utils/salesforce_client.py`) then borrows that session at
runtime — `SalesforceClient.from_cli('MyOrg')` calls:

```bash
sf org auth show-access-token --target-org MyOrg --json
```

and hands the OAuth access token to `simple-salesforce`
(`Salesforce(session_id=..., instance_url=...)`). Result: **no credentials in
code**, works with modern org security, and the CLI auto-refreshes expired
sessions. The `.env` SOAP path remains as a fallback only.

---

## Step 3 — Understand the Salesforce consent data model

Consent is not one checkbox — it's a chain of five objects, each answering a
different question:

| Object | Purpose | Key fields |
| --- | --- | --- |
| `Contact` | The business record for a person | `Email` (our match key), `IndividualId` |
| `Individual` | The privacy party (GDPR/CCPA data subject) | `LastName` |
| `ContactPointEmail` | One reachable email channel | `EmailAddress`, `ParentId` → Individual |
| `ContactPointConsent` | The decision for one channel × one purpose | `ContactPointId`, `DataUsePurposeId`, `PrivacyConsentStatus`, `EffectiveFrom` |
| `DataUsePurpose` | What the consent is *for* | `Name` (e.g. "Marketing Communications Consent (Test)") |

This granularity lets "OptIn to marketing email, OptOut of SMS" coexist
without ambiguity.

**Hard-won lesson:** field names vary by API version. `PartyId` compiled in
the Developer Console (old API) but was silently dropped; at v67 the real
link field is `ParentId`. `ContactPointEmail.Name` is read-only at v67.
`PrivacyConsentStatus` accepts the API value `OptIn`, not the label
`"Opt In"`. Instead of assuming, ask the org:

```bash
sf sobject describe --sobject ContactPointEmail --target-org MyOrg
```

---

## Step 4 — Build the push connector (`push_to_salesforce.py`)

The core program reads a JSON array of consent decisions:

```json
[
  {
    "first_name": "Carol",
    "last_name": "White",
    "email": "carol.white@example.com",
    "consent_status": "OptIn",
    "purpose": "Marketing Communications Consent (Test)"
  }
]
```

For each record it walks the chain with **find-or-create** logic (upsert).
The process flow per record:

```mermaid
flowchart TD
    S(["Record from JSON file<br/>(name, email, consent_status, purpose)"])

    Q1{"Contact exists?<br/>SELECT Contact<br/>WHERE Email = ?"}
    C1["Create Contact"]
    Q2{"Contact linked to<br/>an Individual?"}
    C2["Create Individual +<br/>set Contact.IndividualId"]
    Q3{"ContactPointEmail exists?<br/>SELECT WHERE<br/>EmailAddress = ?"}
    C3["Create ContactPointEmail<br/>(ParentId → Individual)"]
    Q4{"Consent exists for this<br/>ContactPointId +<br/>DataUsePurposeId?"}
    C4["Create ContactPointConsent<br/>status + EffectiveFrom = now"]
    Q5{"Incoming status same<br/>as stored status?"}
    U5["Update same record:<br/>new status + new EffectiveFrom"]
    SKIP["Skip — report<br/>'already up to date'"]
    DONE(["Next record"])

    S --> Q1
    Q1 -- no --> C1 --> Q2
    Q1 -- yes --> Q2
    Q2 -- no --> C2 --> Q3
    Q2 -- yes --> Q3
    Q3 -- no --> C3 --> Q4
    Q3 -- yes --> Q4
    Q4 -- no --> C4 --> DONE
    Q4 -- yes --> Q5
    Q5 -- no --> U5 --> DONE
    Q5 -- yes --> SKIP --> DONE
```

Why this design matters (learned the hard way — an early non-idempotent
script created duplicates on every run, three cleanups required):

- **Idempotent** — re-running any file changes nothing; safe for automation
- **Row isolation** — one bad row is logged and skipped, the batch continues
- **Dry-run mode** — `--dry-run` previews every write without touching the org
- **Exit code** — non-zero if any row failed, so schedulers can alert

```bash
.venv/bin/python push_to_salesforce.py --file data/sample_push.json --dry-run
.venv/bin/python push_to_salesforce.py --file data/sample_push.json
```

---

## Step 5 — Automate it on a schedule

Upstream systems shouldn't need a human to run pushes. We installed a cron
job that fires **every 15 minutes**:

```bash
crontab -l
# */15 * * * * /Users/.../salesforce-consent-creator/scripts/run_push.sh
```

`scripts/run_push.sh` implements a watch-folder pipeline:

```mermaid
flowchart TD
    T(["cron fires<br/>every 15 min"])
    SCAN{"Any *.json in<br/>data/incoming/?"}
    IDLE(["Exit silently"])
    WARM["Cheap query to refresh<br/>the CLI session if expired<br/>(SELECT Id FROM Organization)"]
    PUSH["push_to_salesforce.py --file &lt;file&gt;"]
    OK{"Exit code 0?<br/>(all rows succeeded)"}
    ARCH["Move file to data/processed/<br/>(timestamped)"]
    FAIL["Move file to data/failed/<br/>(kept for human review)"]
    LOGF["Append result to logs/push.log"]
    MORE{"More files?"}
    END(["Done until<br/>next cycle"])

    T --> SCAN
    SCAN -- no --> IDLE
    SCAN -- yes --> WARM --> PUSH --> OK
    OK -- yes --> ARCH --> LOGF
    OK -- no --> FAIL --> LOGF
    LOGF --> MORE
    MORE -- yes --> PUSH
    MORE -- no --> END
```

So the upstream contract is simply: **drop a JSON file in `data/incoming/`**.
Within 15 minutes it's in Salesforce. Idempotency (Step 4) makes redelivery
of the same file harmless.

```bash
tail -f logs/push.log        # watch deliveries
./scripts/run_push.sh        # trigger a cycle manually
```

---

## Step 6 — Turn on the audit trail

For compliance you must be able to prove *when* a consent changed and what
it changed from. We enabled **field history tracking** on
`ContactPointConsent` via a Metadata API deploy (source in
`salesforce-metadata/`):

```xml
<CustomObject xmlns="http://soap.sforce.com/2006/04/metadata">
    <enableHistory>true</enableHistory>
    <fields><fullName>PrivacyConsentStatus</fullName><trackHistory>true</trackHistory></fields>
    <fields><fullName>EffectiveFrom</fullName><trackHistory>true</trackHistory></fields>
</CustomObject>
```

```bash
sf project deploy start --metadata-dir salesforce-metadata --target-org MyOrg
```

Every status change now lands in `ContactPointConsentHistory` with old value,
new value, and timestamp:

```bash
sf data query --target-org MyOrg --query \
  "SELECT Field, OldValue, NewValue, CreatedDate FROM ContactPointConsentHistory ORDER BY CreatedDate DESC"
```

Verified live: flipping a consent OptIn → OptOut → OptIn produced a complete
history trail.

---

## Step 7 — Serve downstream systems (the pull side)

Downstream consumers (marketing platform, analytics, audits) **read** the
current state — they never modify consent, and they should never cache it
for long. The one query that matters:

```sql
SELECT ContactPoint.Name, PrivacyConsentStatus, EffectiveFrom
FROM ContactPointConsent
WHERE DataUsePurpose.Name = 'Marketing Communications Consent (Test)'
  AND PrivacyConsentStatus = 'OptIn'
```

Ways to run it:

```bash
# Ad-hoc or cron-friendly CSV export for the marketing platform
sf data query --target-org MyOrg --result-format csv --query "..." > optins.csv

# Programmatic, from any Python service
from utils import SalesforceClient
sf = SalesforceClient.from_cli('MyOrg')
optins = sf.query("...")["records"]
```

If a person opts out upstream, the next scheduled push updates their consent,
and the next downstream pull automatically excludes them. No manual steps.

---

## Step 8 — Verify end to end

The checks we run (and you can re-run anytime) to prove the pipeline works:

```bash
# 1. Idempotency: second push of the same file must report "already up to date"
.venv/bin/python push_to_salesforce.py --file data/sample_push.json

# 2. Record counts per purpose
sf data query --target-org MyOrg --query \
  "SELECT COUNT(Id) FROM ContactPointConsent WHERE DataUsePurpose.Name = 'Marketing Communications Consent (Test)'"

# 3. No orphaned channels (every email linked to an Individual)
sf data query --target-org MyOrg --query \
  "SELECT COUNT(Id) FROM ContactPointEmail WHERE ParentId = null"   # expect 0

# 4. Audit trail exists for recent changes
sf data query --target-org MyOrg --query \
  "SELECT Field, OldValue, NewValue FROM ContactPointConsentHistory ORDER BY CreatedDate DESC LIMIT 5"

# 5. Scheduled pipeline: drop a test file and watch the log
cp data/sample_push.json data/incoming/test-$(date +%s).json
tail -f logs/push.log
```

---

## Step 9 — Demo script: flip a consent OptIn → OptOut live

A 2-minute end-to-end demo of the whole pipeline using one real person
(Emma Garcia). Each command's output is small enough to show on screen.
All commands run from the project root.

**1. Show the BEFORE state** — one OptIn consent record:

```bash
scripts/get_consents.sh emma.garcia@example.com
```

**2. Show the upstream event** — this JSON is exactly what a preference
center would export when she clicks "unsubscribe":

```bash
cat data/optout_emma_garcia.json
```

```json
[
  {
    "first_name": "Emma",
    "last_name": "Garcia",
    "email": "emma.garcia@example.com",
    "consent_status": "OptOut"
  }
]
```

**3. Preview the change** (nothing written — good moment to explain safety):

```bash
.venv/bin/python src/push_to_salesforce.py --file data/optout_emma_garcia.json --dry-run
```

Expected: `[dry-run] would update ContactPointConsent ...: {'PrivacyConsentStatus': 'OptOut', ...}`

**4. Push it for real:**

```bash
.venv/bin/python src/push_to_salesforce.py --file data/optout_emma_garcia.json
```

Expected summary: `ContactPointConsents: 0 created, 1 updated` — the record
is updated **in place**, no duplicate, `EffectiveFrom` restamped to now.

**5. Show the AFTER state** — same record ID, status now OptOut:

```bash
scripts/get_consents.sh emma.garcia@example.com
```

**6. Show the downstream effect** — she's gone from the marketing audience:

```bash
sf data query --target-org MyOrg --query "
  SELECT ContactPoint.Name, PrivacyConsentStatus
  FROM ContactPointConsent
  WHERE DataUsePurpose.Name = 'Marketing Communications Consent (Test)'
    AND PrivacyConsentStatus = 'OptIn'"
```

**7. Show the audit trail** — the flip is recorded with old value, new value,
and timestamp:

```bash
sf data query --target-org MyOrg --query "
  SELECT Field, OldValue, NewValue, CreatedDate
  FROM ContactPointConsentHistory
  ORDER BY CreatedDate DESC LIMIT 5"
```

**8. Bonus points — prove idempotency** by re-pushing the same file:

```bash
.venv/bin/python src/push_to_salesforce.py --file data/optout_emma_garcia.json
```

Expected: `Already up to date: 1` — replaying an event changes nothing.

**Reset for the next demo** — flip her back to OptIn:

```bash
cat > data/optin_emma_garcia.json <<'EOF'
[
  {
    "first_name": "Emma",
    "last_name": "Garcia",
    "email": "emma.garcia@example.com",
    "consent_status": "OptIn"
  }
]
EOF
.venv/bin/python src/push_to_salesforce.py --file data/optin_emma_garcia.json
```

> Tip: for a fully hands-free variant, drop the JSON into `data/incoming/`
> instead of running the push manually, and show `tail -f logs/push.log` —
> the cron pipeline picks it up within 15 minutes (Step 5).

Note: the consent record's *Name* keeps saying "OptIn" after a flip — the name
is set once at creation. The authoritative field is `PrivacyConsentStatus`;
that's what downstream consumers filter on.

---

## Summary of design decisions

| Decision | Reason |
| --- | --- |
| CLI OAuth session instead of passwords in code | Org blocks SOAP login; tokens auto-refresh; nothing secret in the repo |
| Match people by email address | Stable natural key across upstream systems; enables upsert |
| Find-or-create at every step (idempotency) | Re-runs and duplicate deliveries are harmless — mandatory for automation |
| Update consent in place on status change | One current-state record per channel × purpose; history object keeps the trail |
| Watch-folder + cron instead of a live API | Simplest reliable contract for upstream ("drop a file"); easy to move to CI later |
| Field history tracking on consent | Compliance-grade audit trail with zero application code |
