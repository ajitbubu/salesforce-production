# Salesforce Connector — Step-by-Step Usage Guide

How to connect to your Salesforce org, pull data out of it, and create Contact Point
Consent records — using either the **Salesforce CLI** (recommended) or the **Python
connector** in this project.

> **TL;DR** — the fastest working path:
>
> ```bash
> sf org login web --alias MyOrg --instance-url https://<your-org>.my.salesforce.com --set-default
> sf data query --query "SELECT Id, Name, Email FROM Contact LIMIT 10" --target-org MyOrg
> sf apex run --file create-consent-records.apex --target-org MyOrg
> ```

---

## 1. Prerequisites

| Requirement | Check with |
| --- | --- |
| Python 3.10+ | `python3 --version` |
| Salesforce CLI (`sf`) | `sf version` |
| A Salesforce org (Developer Edition works) | log in at your instance URL |
| Admin access to that org | needed for Setup changes |

Install the Salesforce CLI if missing:

```bash
npm install -g @salesforce/cli     # or: brew install salesforce-cli
```

---

## 2. Project setup

```bash
cd salesforce-production

# Create a virtualenv and install Python dependencies
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt

# Create your credentials file
cp .env.example .env
```

Edit `.env` with your org's values:

```ini
SALESFORCE_USERNAME=you@yourorg.com
SALESFORCE_PASSWORD=YourPassword
SALESFORCE_SECURITY_TOKEN=YourSecurityToken
SALESFORCE_INSTANCE_URL=https://<your-org>.my.salesforce.com
```

**Getting a security token:** Salesforce → avatar (top right) → *Settings* →
search "Reset My Security Token" → *Reset Security Token*. The token is emailed
to the address on your Salesforce user record. Note: resetting invalidates the
previous token everywhere.

> ⚠️ `.env` contains real credentials. Never commit it to git.

---

## 3. Connect to Salesforce

### Method A — Salesforce CLI (recommended)

Uses browser OAuth, so it works even when the org blocks username/password API
logins (the default for new orgs).

```bash
sf org login web --alias MyOrg \
  --instance-url https://<your-org>.my.salesforce.com \
  --set-default
```

A browser window opens — log in and approve access. Verify:

```bash
sf org list          # shows MyOrg as connected
sf org display --target-org MyOrg   # shows access token, API version, etc.
```

### Method B — Python connector (`simple-salesforce`)

The Python scripts authenticate with username + password + security token via
SOAP login. **New Salesforce orgs block this by default.** To enable it (one-time,
admin only):

1. Salesforce **Setup** → Quick Find: type `OAuth`
2. Open **OAuth and OpenID Connect Settings**
3. Turn on **Allow SOAP API login()** (optionally also **Allow OAuth
   Username-Password Flows**)

Then test the connection:

```bash
.venv/bin/python -c "
from config import Config
from utils.salesforce_client import SalesforceClient
c = SalesforceClient(Config.SALESFORCE_USERNAME, Config.SALESFORCE_PASSWORD,
                     Config.SALESFORCE_SECURITY_TOKEN, Config.SALESFORCE_INSTANCE_URL)
print(c.query('SELECT COUNT() FROM Contact')['totalSize'], 'contacts visible')
"
```

---

## 4. Pull data from Salesforce

All reads use **SOQL** (Salesforce's SQL dialect). Two ways to run it:

### Using the CLI

```bash
# Contacts
sf data query --target-org MyOrg \
  --query "SELECT Id, Name, Email FROM Contact ORDER BY Name"

# Contact Point Emails with their linked Individual
sf data query --target-org MyOrg \
  --query "SELECT Id, EmailAddress, ParentId FROM ContactPointEmail"

# Consents with related Data Use Purpose
sf data query --target-org MyOrg \
  --query "SELECT Name, PrivacyConsentStatus, EffectiveFrom, DataUsePurpose.Name FROM ContactPointConsent ORDER BY Name"

# Export to CSV or JSON
sf data query --target-org MyOrg --result-format csv \
  --query "SELECT Id, Name, Email FROM Contact" > contacts.csv
sf data query --target-org MyOrg --json \
  --query "SELECT Id, Name FROM DataUsePurpose"
```

### Using Python

```python
from config import Config
from utils.salesforce_client import SalesforceClient

client = SalesforceClient(
    username=Config.SALESFORCE_USERNAME,
    password=Config.SALESFORCE_PASSWORD,
    security_token=Config.SALESFORCE_SECURITY_TOKEN,
    instance_url=Config.SALESFORCE_INSTANCE_URL,
)

result = client.query("SELECT Id, Name, Email FROM Contact ORDER BY Name")
for record in result["records"]:
    print(record["Name"], "-", record["Email"])
```

### Handy SOQL patterns

```sql
-- Filter
SELECT Id, Name FROM Contact WHERE Name IN ('Alice Brown', 'Bob Johnson')

-- Count
SELECT COUNT() FROM ContactPointConsent

-- Traverse a relationship (child → parent)
SELECT Name, DataUsePurpose.Name FROM ContactPointConsent

-- Records created today
SELECT Id, Name FROM ContactPointConsent WHERE CreatedDate = TODAY
```

To discover an object's real field names (they vary by API version — see
Troubleshooting):

```bash
sf sobject describe --sobject ContactPointEmail --target-org MyOrg
```

### Pull the consent records for a specific user

The quick way — a helper script wraps the whole lookup:

```bash
scripts/get_consents.sh alice.brown@example.com          # one user's consents
scripts/get_consents.sh                                  # all consents, with emails
scripts/get_consents.sh alice.brown@example.com --csv > alice.csv
SF_ORG_ALIAS=OtherOrg scripts/get_consents.sh bob@x.com  # different org alias
```

What it does under the hood — the consent chain joins like this:

```text
Contact.IndividualId → Individual ← ContactPointEmail.ParentId ← ContactPointConsent.ContactPointId
```

`ContactPointConsent.ContactPoint` is polymorphic (it can point to email, phone,
etc.), so you can read through it with `TYPEOF`, but you **cannot filter on its
fields directly** — filter in two steps via the ContactPointEmail instead.

```bash
# All consents, with the email address resolved through the polymorphic field
# (this is exactly what get_consents.sh runs with no arguments;
#  append --result-format csv > consents.csv for an export)
sf data query --target-org MyOrg --query "
  SELECT Id, Name, PrivacyConsentStatus, EffectiveFrom, EffectiveTo,
         DataUsePurpose.Name, ContactPointId, CreatedDate,
         TYPEOF ContactPoint WHEN ContactPointEmail THEN EmailAddress END
  FROM ContactPointConsent
  ORDER BY CreatedDate"

# Step 1: find the user's ContactPointEmail id
sf data query --target-org MyOrg --query "
  SELECT Id FROM ContactPointEmail WHERE EmailAddress = 'alice.brown@example.com'"

# Step 2: pull the consents attached to it
sf data query --target-org MyOrg --query "
  SELECT Id, Name, PrivacyConsentStatus, EffectiveFrom, DataUsePurpose.Name
  FROM ContactPointConsent WHERE ContactPointId = '9Vlaj0000001UC9CAM'"
```

The same two-step lookup in Python, reusing the CLI login:

```python
from utils.salesforce_client import SalesforceClient

sf = SalesforceClient.from_cli()  # reuses the sf CLI OAuth session

email = 'alice.brown@example.com'
cpes = sf.query(
    f"SELECT Id FROM ContactPointEmail WHERE EmailAddress = '{email}'"
)['records']

for cpe in cpes:
    consents = sf.query(
        "SELECT Id, Name, PrivacyConsentStatus, EffectiveFrom, DataUsePurpose.Name "
        f"FROM ContactPointConsent WHERE ContactPointId = '{cpe['Id']}'"
    )['records']
    for c in consents:
        print(c['Name'], c['PrivacyConsentStatus'], c['EffectiveFrom'])
```

Note the loop: if duplicate ContactPointEmail records exist for one address
(see Troubleshooting), each carries its own consents — check all of them.

---

## 5. Create consent records

### The data model

```text
Contact ──IndividualId──▶ Individual
                              ▲
                              │ ParentId
                      ContactPointEmail ◀──ContactPointId── ContactPointConsent ──DataUsePurposeId──▶ DataUsePurpose
```

For each contact the scripts create: an **Individual** (the privacy "party"),
a **ContactPointEmail** (the email channel, linked to the Individual), and a
**ContactPointConsent** (Opt-In for a specific **DataUsePurpose**).

### Before running, the org must contain

- The contacts listed in `config.py` (`CONTACT_NAMES`) — **with email addresses**
- A Data Use Purpose named exactly as in `config.py` (`DATA_USE_PURPOSE_NAME`)

### Run it (Apex via CLI — recommended)

```bash
sf apex run --file create-consent-records.apex --target-org MyOrg
```

The script is **idempotent**: it skips contacts that already have records, so
re-running never creates duplicates. Expected output on a second run:
can

```text
✓ Created 0 Contact Point Email records (4 already existed)
✓ Created 0 Contact Point Consent records (4 already existed)
```

### Run it (Python)

Requires Method B connectivity (Section 3):

```bash
.venv/bin/python create_consents.py
```

> ⚠️ The Python script does **not** currently check for existing records —
> every run creates a new set. Prefer the Apex script for repeated runs.

### Verify the results

```bash
sf data query --target-org MyOrg \
  --query "SELECT Name, PrivacyConsentStatus, EffectiveFrom FROM ContactPointConsent ORDER BY Name"
```

Or in the Salesforce UI: App Launcher → search "Contact Point Consents".

---

## 6. Push data INTO Salesforce (downstream sync)

`push_to_salesforce.py` treats Salesforce as a downstream system: it reads
people + consent decisions from a JSON file (exported from your upstream
system) and upserts the full consent chain.

### Input format

A JSON array — see [data/sample_push.json](data/sample_push.json):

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

- `last_name` and `email` are required
- `consent_status`: `OptIn`, `OptOut`, `Seen`, or `NotSeen` (default `OptIn`)
- `purpose` is optional — defaults to `DATA_USE_PURPOSE_NAME` in `config.py`
  (the purpose must already exist in the org)

### Run it

```bash
# Preview what would change — nothing is written
.venv/bin/python push_to_salesforce.py --file data/sample_push.json --dry-run

# Push for real
.venv/bin/python push_to_salesforce.py --file data/sample_push.json

# Different org alias
.venv/bin/python push_to_salesforce.py --file data.json --org MyOrg
```

### What it does per record

1. **Contact** — matched by email; created if missing
2. **Individual** — created and linked via `Contact.IndividualId` if missing
3. **ContactPointEmail** — matched by `EmailAddress`; created with `ParentId`
   → Individual if missing (repairs unlinked ones too)
4. **ContactPointConsent** — matched by contact point + Data Use Purpose;
   created if missing, or **status updated** if the incoming value differs
   (so pushing `OptOut` for an existing `OptIn` flips it and stamps a new
   `EffectiveFrom`)

Every step is find-or-create: re-pushing the same file reports
"already up to date" and never duplicates. One bad row logs an error and the
rest of the batch continues; the exit code is non-zero if any row failed.

### Authentication

The push script prefers your **sf CLI session** (no `.env` needed — works even
with SOAP login disabled), falling back to `.env` credentials if the CLI isn't
logged in. Just make sure you've run `sf org login web --alias MyOrg ...` at
some point; if the session expires, any `sf` command (e.g. `sf org open`)
refreshes it.

### Scheduled (automatic) pushes

A cron job runs [scripts/run_push.sh](scripts/run_push.sh) **every 15 minutes**:

1. Drop upstream JSON exports into `data/incoming/`
2. Each cycle pushes every file found there
3. Files move to `data/processed/` on success or `data/failed/` if any row
   failed, timestamped either way
4. All output is appended to `logs/push.log`

```bash
crontab -l                      # see the schedule
tail -f logs/push.log           # watch runs
./scripts/run_push.sh           # trigger a cycle manually
crontab -e                      # change the frequency (or remove the line to stop)
```

### Consent audit trail

Field history tracking is deployed for `ContactPointConsent`
(metadata source: `salesforce-metadata/`). Every change to
`PrivacyConsentStatus` or `EffectiveFrom` is recorded with old/new values:

```bash
sf data query --target-org MyOrg \
  --query "SELECT Field, OldValue, NewValue, CreatedDate FROM ContactPointConsentHistory ORDER BY CreatedDate DESC"
```

### Changing one person's consent

Two ways to flip a specific person's consent status (example: opting
Jane Smith out).

**Option A — through the push pipeline (recommended).** This is the normal
"upstream file → Salesforce" path and keeps the audit trail consistent:

```bash
# 1. Drop an opt-out file into the incoming queue
cat > data/incoming/optout_jane_smith.json <<'EOF'
[
  {
    "first_name": "Jane",
    "last_name": "Smith",
    "email": "jane.smith@example.com",
    "consent_status": "OptOut"
  }
]
EOF

# 2. Push (or wait for the 15-minute cron)
./scripts/run_push.sh

# 3. Verify
./scripts/get_consents.sh jane.smith@example.com
```

**Option B — direct sf CLI update** (what the pipeline does under the hood):

```bash
# 1. Resolve the person's ContactPointEmail id(s) by email.
#    (ContactPoint is polymorphic, so consents can't be filtered by email
#    directly — hence the two-step lookup.)
sf data query --target-org MyOrg \
  --query "SELECT Id FROM ContactPointEmail WHERE EmailAddress = 'jane.smith@example.com'"

# 2. Find their consent record(s) using the id(s) from step 1
sf data query --target-org MyOrg \
  --query "SELECT Id, PrivacyConsentStatus FROM ContactPointConsent WHERE ContactPointId IN ('<id-from-step-1>')"

# 3. Update the status (repeat per consent record id)
sf data update record --target-org MyOrg \
  --sobject ContactPointConsent \
  --record-id <consent-id-from-step-2> \
  --values "PrivacyConsentStatus=OptOut EffectiveFrom=$(date -u +%Y-%m-%dT%H:%M:%S.000Z)"
```

> **Duplicate chains:** some people have more than one `ContactPointEmail`
> for the same address (e.g. from repeated batch loads). Option A only
> updates the first chain it resolves, so always verify with
> `get_consents.sh <email>` afterwards and flip any leftover record with
> Option B step 3.

---

## 7. Troubleshooting

| Error | Cause | Fix |
| --- | --- | --- |
| `ModuleNotFoundError: No module named 'dotenv'` | Dependencies not installed / venv not active | `python3 -m venv .venv && .venv/bin/pip install -r requirements.txt`, run with `.venv/bin/python` |
| `You must provide login information or an instance and token` | `simple-salesforce` called with wrong argument combo | Pass `username`, `password`, `security_token` as separate kwargs plus `domain` (already fixed in `utils/salesforce_client.py`) |
| `INVALID_OPERATION: SOAP API login() is disabled` | Org blocks username/password API login (default in new orgs) | Enable **Allow SOAP API login()** (Section 3, Method B) — or use the CLI instead |
| `INVALID_LOGIN` | Wrong password or stale security token | Reset the token (Section 2) and update `.env` |
| `No such column 'PartyId' on entity 'ContactPointEmail'` | Field names changed between API versions — modern API uses `ParentId` (→ Individual) | Use `ParentId`; check real fields with `sf sobject describe` |
| `Field is not writeable: ContactPointEmail.Name` | `Name` is auto-derived on current API versions | Don't set it; set `EmailAddress` only |
| `INVALID_OR_NULL_FOR_RESTRICTED_PICKLIST` on consent status | Used the label `Opt In` instead of the API value | Use `OptIn` |
| Duplicate records after multiple runs | Script ran repeatedly without existence checks | Use the idempotent Apex script; dedupe keyed on `EmailAddress`, keeping the copy linked to an Individual |
| `NamedOrgNotFoundError` from `sf` | No org authenticated under that alias | `sf org login web --alias MyOrg ...` (Section 3, Method A) |
| `Warning: apex execute is not a sf command` | Old command name | The command is `sf apex run --file <file>` |

---

## 7. Project layout

```text
salesforce-consent-creator/
├── create_consents.py           # Python entry point (creates records via REST API)
├── push_to_salesforce.py        # Downstream push: JSON file → full consent chain (idempotent)
├── create-consent-records.apex  # Apex equivalent, idempotent (run via sf CLI)
├── config.py                    # Contact names, purpose name, env loading
├── data/
│   └── sample_push.json         # Input template for push_to_salesforce.py
├── .env                         # Your credentials (never commit)
├── .env.example                 # Credential template
├── requirements.txt             # Python dependencies
└── utils/
    ├── salesforce_client.py     # simple-salesforce wrapper (CLI or SOAP auth, query, create/update)
    └── logger.py                # Logging setup
```
