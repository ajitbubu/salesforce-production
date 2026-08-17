# End-to-End Consent Architecture

How consent flows from **upstream capture points**, through this connector, into
**Salesforce as the consent system of record**, and out to **downstream consumers**
that must honor it.

---

## 1. Big picture

```mermaid
flowchart LR
    subgraph UP["UPSTREAM — where consent is captured"]
        WF["Web forms /<br/>signup pages"]
        PC["Preference<br/>center"]
        CS["Customer support /<br/>manual entry"]
        LEG["Legacy CRM /<br/>data migration"]
    end

    subgraph CONN["THIS CONNECTOR (salesforce-consent-creator)"]
        EXP["JSON export<br/>(data/*.json)"]
        PUSH["push_to_salesforce.py<br/>validate → find-or-create → update"]
        EXP --> PUSH
    end

    subgraph SF["SALESFORCE — consent system of record"]
        MODEL["Consent data model<br/>Contact · Individual ·<br/>ContactPointEmail ·<br/>ContactPointConsent ·<br/>DataUsePurpose"]
    end

    subgraph DOWN["DOWNSTREAM — who honors consent"]
        MKT["Email marketing<br/>platform"]
        ANA["Analytics /<br/>reporting"]
        AUD["Compliance<br/>audits"]
    end

    WF --> EXP
    PC --> EXP
    CS --> EXP
    LEG --> EXP
    PUSH -->|"REST API<br/>(sf CLI OAuth session)"| MODEL
    MODEL -->|"SOQL pull<br/>(sf data query / Python)"| MKT
    MODEL --> ANA
    MODEL --> AUD
```

**Direction of truth:** consent decisions are *born* upstream, but Salesforce holds
the authoritative current state. Downstream systems never modify consent — they
only read it (pull) and act on it.

---

## 2. System flow: Salesforce ⇄ external consent platform (PMP/IDP)

The round-trip view. Salesforce plays **both** ends: it is the *upstream* source
of who the customers are, and the *downstream* system of record for their
consent. In the middle sits an **external consent platform** — a PMP
(Preference Management Platform) with an IdP (Identity Provider) — outside
Salesforce, where the actual consent is collected and audited.

```mermaid
flowchart LR
    subgraph UP["1 · UPSTREAM — Salesforce"]
        MASTER["Customer master data<br/>Contacts + email addresses"]
    end

    subgraph EXT["2 · CONSENT COLLECTION & AUDIT — PMP / IDP (outside Salesforce)"]
        IDP["IdP<br/>verifies who the<br/>person is (login)"]
        PMP["PMP preference center<br/>person chooses<br/>OptIn / OptOut per purpose"]
        AUDIT["Consent audit log<br/>who · what · when ·<br/>proof of capture"]
        IDP --> PMP
        PMP --> AUDIT
    end

    subgraph DOWN["3 · DOWNSTREAM — Salesforce (consent system of record)"]
        CONN["Connector<br/>data/incoming/ → cron →<br/>push_to_salesforce.py"]
        CHAIN["Consent chain<br/>Individual · ContactPointEmail ·<br/>ContactPointConsent · DataUsePurpose"]
        HIST["ContactPointConsentHistory<br/>(field history audit)"]
        CONN --> CHAIN
        CHAIN --> HIST
    end

    MASTER -->|"pull: who to ask<br/>(SOQL / CSV export)"| PMP
    AUDIT -->|"send: decisions as<br/>JSON export"| CONN
```

The three legs:

1. **Upstream (Salesforce → PMP/IDP):** Salesforce supplies the customer list —
   who exists and which email addresses they have — so the external platform
   knows *whom* to ask. Pulled via SOQL / CSV export (see §5).
2. **Collection & audit (outside Salesforce):** the person authenticates
   through the IdP (so the decision is provably *theirs*), records their
   choices in the PMP preference center, and the platform keeps its own
   capture-side audit log.
3. **Downstream (PMP/IDP → Salesforce):** the platform exports decisions as
   JSON into `data/incoming/`; the scheduled connector upserts the consent
   chain, and Salesforce's field history adds the storage-side audit trail.

Two audit logs by design: the PMP proves *how consent was captured*; Salesforce
history proves *how the record of it changed over time*. Together they cover a
compliance inquiry end to end.

---

## 3. Salesforce consent data model

```mermaid
erDiagram
    Contact ||--o| Individual : "IndividualId"
    Individual ||--o{ ContactPointEmail : "ParentId"
    ContactPointEmail ||--o{ ContactPointConsent : "ContactPointId"
    DataUsePurpose ||--o{ ContactPointConsent : "DataUsePurposeId"

    Contact {
        Id Id PK
        string Email "match key for upserts"
        Id IndividualId FK
    }
    Individual {
        Id Id PK
        string LastName "the privacy party"
    }
    ContactPointEmail {
        Id Id PK
        string EmailAddress "unique per person here"
        Id ParentId FK "links to Individual"
    }
    ContactPointConsent {
        Id Id PK
        Id ContactPointId FK
        Id DataUsePurposeId FK
        picklist PrivacyConsentStatus "OptIn | OptOut | Seen | NotSeen"
        datetime EffectiveFrom
    }
    DataUsePurpose {
        Id Id PK
        string Name "e.g. Marketing Communications Consent (Test)"
    }
```

Why each object exists:

| Object | Role |
| --- | --- |
| **Contact** | The business record (who the person is to sales/service) |
| **Individual** | The *privacy party* — GDPR/CCPA data-subject anchor |
| **ContactPointEmail** | One reachable channel (an email address) for that party |
| **ContactPointConsent** | The consent decision for **one channel × one purpose** |
| **DataUsePurpose** | *Why* you want to contact them (marketing, billing, …) |

One person can have many channels; each channel can carry a separate consent per
purpose. That granularity is the whole point of the model: "OptIn to marketing
email, OptOut of SMS" is representable without ambiguity.

---

## 4. Inbound (upstream → Salesforce): the push flow

```mermaid
sequenceDiagram
    participant U as Upstream system
    participant F as JSON export file
    participant P as push_to_salesforce.py
    participant CLI as sf CLI
    participant SF as Salesforce REST API

    U->>F: export consent events<br/>(email, name, status, purpose)
    P->>F: load + validate rows
    P->>CLI: sf org auth show-access-token
    CLI-->>P: OAuth access token
    loop per record
        P->>SF: SELECT Contact WHERE Email = ?
        alt not found
            P->>SF: INSERT Contact
        end
        opt no Individual linked
            P->>SF: INSERT Individual, link Contact.IndividualId
        end
        P->>SF: SELECT ContactPointEmail WHERE EmailAddress = ?
        alt not found
            P->>SF: INSERT ContactPointEmail (ParentId → Individual)
        end
        P->>SF: SELECT Consent WHERE ContactPointId + DataUsePurposeId
        alt not found
            P->>SF: INSERT ContactPointConsent (status, EffectiveFrom = now)
        else status changed
            P->>SF: UPDATE status + EffectiveFrom
        else unchanged
            P-->>P: skip (already up to date)
        end
    end
    P-->>U: summary report (created / updated / unchanged / failed)
```

Design properties:

- **Idempotent** — every step is find-or-create keyed on email address (and
  purpose for consents). Replaying a file, or overlapping exports, never
  duplicates records.
- **Upsert semantics for status** — a new decision (OptIn → OptOut) updates the
  existing consent row and stamps a fresh `EffectiveFrom`, preserving a single
  current-state record per channel × purpose.
- **Row isolation** — one malformed row logs an error; the batch continues.
  Non-zero exit code signals partial failure to a scheduler.
- **Dry-run** — `--dry-run` previews all writes for a new file before committing.

---

## 5. Outbound (Salesforce → downstream): the pull flow

Downstream systems read the current consent state and filter their audiences by it.

```mermaid
sequenceDiagram
    participant D as Downstream system<br/>(e.g. marketing platform)
    participant SF as Salesforce

    D->>SF: SOQL: consents for purpose "Marketing…" WHERE status = 'OptIn'
    SF-->>D: email addresses currently opted in
    D->>D: send only to that audience
```

Example query every consumer should run (never cache consent for long):

```sql
SELECT ContactPoint.Name, PrivacyConsentStatus, EffectiveFrom
FROM ContactPointConsent
WHERE DataUsePurpose.Name = 'Marketing Communications Consent (Test)'
  AND PrivacyConsentStatus = 'OptIn'
```

Ways to pull (see [USAGE_GUIDE.md](USAGE_GUIDE.md) §4):

- `scripts/get_consents.sh <email>` — one user's full consent history in one
  command (resolves the polymorphic ContactPoint lookup for you; `--csv` to export)
- `sf data query --result-format csv` — ad-hoc / cron-friendly export
- Python `SalesforceClient.query()` — programmatic integration
- Salesforce Reports / native integrations — for platforms already connected

---

## 6. Authentication architecture

```mermaid
flowchart TD
    A["Connector needs a session"] --> B{"sf CLI logged in?"}
    B -- yes --> C["sf org auth show-access-token<br/>→ reuse browser-OAuth session"]
    B -- no --> D{"Org allows SOAP login()?"}
    D -- yes --> E[".env username + password +<br/>security token (SOAP login)"]
    D -- no --> F["✗ blocked — run<br/>sf org login web once"]
    C --> G["Salesforce REST API"]
    E --> G
```

The CLI-session path is preferred: it works with modern org security defaults
(SOAP login disabled), needs no credentials in `.env`, and tokens refresh via
the CLI. The SOAP path exists as a fallback for environments without the CLI.
Both entry points (`push_to_salesforce.py` and `create_consents.py`) follow
this order automatically: try `SalesforceClient.from_cli()` first, fall back
to `.env` credentials.

---

## 7. Operational picture

| Concern | Approach |
| --- | --- |
| **Scheduling** | Cron runs `scripts/run_push.sh` every 15 min: pushes every JSON in `data/incoming/`, archives to `data/processed/` or `data/failed/`, logs to `logs/push.log` |
| **Ordering** | Last write wins per file order; upstream should export events chronologically |
| **Duplicates** | Prevented by design (find-or-create). If legacy duplicates exist, dedupe keyed on `EmailAddress`, keeping the Individual-linked copy |
| **Auditability** | `EffectiveFrom` stamps each decision change; Salesforce field history tracking can be enabled on `PrivacyConsentStatus` for a full trail |
| **Secrets** | `.env` never committed; CLI path keeps tokens out of the repo entirely |
| **Verification** | After any batch: `SELECT COUNT() FROM ContactPointConsent WHERE ...` per purpose, compare to expected |

---

## 8. Scaling design — feeding Privacy Central at volume

When record volume grows, consent state must flow from Salesforce into the
**Privacy Central consent database** (our downstream replica that other
services query). The design below keeps Salesforce as the single system of
record and treats Privacy Central as an eventually-consistent read replica.

### 8.1 Sync architecture

```mermaid
flowchart LR
    subgraph SF["SALESFORCE — system of record"]
        CONSENT["ContactPointConsent<br/>+ SystemModstamp"]
        CDC["Change Data Capture<br/>(Pub/Sub API events)"]
        BULK["Bulk API 2.0<br/>query jobs"]
        CONSENT --> CDC
        CONSENT --> BULK
    end

    subgraph SYNC["SYNC LAYER"]
        WORKER["Sync worker<br/>(stateless, horizontally scalable)"]
        WM[("Watermark store<br/>last SystemModstamp synced")]
        Q[["Delivery queue<br/>(at-least-once)"]]
        DLQ[["Dead-letter queue"]]
        WORKER <--> WM
        WORKER --> Q
        Q -.->|"failed after retries"| DLQ
    end

    subgraph PC["PRIVACY CENTRAL"]
        UPSERT["Idempotent upsert<br/>key: sf_consent_id"]
        DB[("Consent database")]
        UPSERT --> DB
    end

    CDC -->|"near-real-time deltas"| WORKER
    BULK -->|"nightly reconciliation<br/>+ backfill"| WORKER
    Q --> UPSERT
    DLQ -.->|"replay from watermark"| WORKER
```

Two feeds, deliberately redundant:

1. **Delta feed (CDC):** Change Data Capture on `ContactPointConsent` emits an
   event per change within seconds. The sync worker subscribes via the Pub/Sub
   API and forwards to the delivery queue. This is the low-latency path.
2. **Reconciliation feed (Bulk):** a nightly Bulk API 2.0 query pulls every
   record with `SystemModstamp > watermark` and re-upserts. This catches missed
   events (subscription gaps, worker downtime beyond the 72-hour CDC replay
   window) and is also the backfill mechanism for first sync.

### 8.2 Scaling tiers — choose the extraction method by volume

| Daily change volume | Extraction | Notes |
| --- | --- | --- |
| < 10k | Scheduled SOQL pull (current approach) | REST + `queryMore` pagination (2k/page); a cron every N minutes filtering on `SystemModstamp > watermark` is enough |
| 10k – 1M | Bulk API 2.0 query jobs | Async CSV results, millions of rows per job, doesn't burn per-record REST calls |
| Near-real-time needed | CDC + Pub/Sub API | Sub-second deltas; combine with nightly Bulk reconciliation |

The same tiering applies **inbound** (upstream → Salesforce): the current
push does ~5 REST calls per record — fine to ~1k records/file. Beyond that,
batch with the Composite/sObject Collections API (200 records per call), and
past ~10k rows per file switch to Bulk API 2.0 ingest jobs.

### 8.3 Delivery contract into Privacy Central

- **Idempotent upsert** keyed on the Salesforce record Id (`sf_consent_id`).
  At-least-once delivery + idempotent writes = exactly-once effect, without
  distributed transactions.
- **Ordering:** last-write-wins per key using `SystemModstamp` — a stale event
  arriving late must never overwrite a newer state. Store `SystemModstamp` in
  Privacy Central and reject older values on upsert.
- **Schema mapping:** one Privacy Central row per channel × purpose, carrying
  `sf_consent_id`, email, purpose, `PrivacyConsentStatus`, `EffectiveFrom`,
  `SystemModstamp`, and sync timestamp. Consumers of Privacy Central filter on
  status exactly as they would in Salesforce.
- **Failure isolation:** per-record retries with exponential backoff; after N
  attempts the record goes to the dead-letter queue with the error attached.
  DLQ replay re-enters the normal path — safe because upserts are idempotent.

### 8.4 Operational guardrails at scale

| Concern | Design answer |
| --- | --- |
| **Salesforce API limits** | Bulk/CDC paths consume almost no REST quota; monitor `sf limits api display`; the sync layer backs off on `REQUEST_LIMIT_EXCEEDED` |
| **Lag visibility** | Export `now − watermark` as the sync-lag metric; alert when it exceeds the SLA (e.g. 15 min) |
| **Reconciliation** | Nightly `COUNT per purpose × status` on both sides must match; any drift triggers a targeted re-sync from the last good watermark |
| **DLQ depth** | Alert on non-zero age > 1h; DLQ contents are the exact records needing attention |
| **PII handling** | Consent rows are personal data: TLS in transit, least-privilege integration user (read-only on the five consent objects), pull deltas not full exports, and Privacy Central inherits the deletion pipeline (a GDPR erasure in Salesforce propagates as a delete event) |
| **Replay safety** | Everything downstream of the queue is idempotent, so any slice of history can be replayed after an incident without double-effects |

### 8.5 Growth path from today's implementation

1. **Now (≤ a few k records):** keep the cron pull, but add the watermark —
   filter on `SystemModstamp > last_sync` instead of full exports, and upsert
   into Privacy Central keyed on record Id. This alone makes the current
   design scale ~100×.
2. **Next (10k+/day):** move extraction to Bulk API 2.0 query jobs; add the
   delivery queue + DLQ so Privacy Central outages don't lose changes.
3. **Later (real-time SLA):** enable CDC on `ContactPointConsent`, add the
   Pub/Sub subscriber, keep the nightly Bulk job as reconciliation.

Each step reuses the previous one's components; nothing is thrown away.

---

## 9. Current implementation status

| Piece | Status |
| --- | --- |
| Inbound push connector (`push_to_salesforce.py`) | ✅ built, tested against dev org |
| Idempotency + status updates | ✅ verified (re-run → "already up to date"; OptIn↔OptOut flip works) |
| CLI OAuth auth path | ✅ working (no SOAP toggle needed) |
| Outbound pulls | ✅ via `sf data query` / Python (§5) |
| Per-user consent lookup (`scripts/get_consents.sh`) | ✅ built, tested (email → ContactPointEmail → consents, CSV export supported) |
| Batch creator (`create_consents.py`) | ✅ runs on modern API (CLI auth, `EmailAddress`/`ParentId`/`ContactPointId` fields) — ⚠ not idempotent; re-runs duplicate records |
| Scheduled/automated runs | ✅ cron every 15 min via `scripts/run_push.sh` watching `data/incoming/` |
| Field history tracking on consent | ✅ deployed — `PrivacyConsentStatus` + `EffectiveFrom` tracked in `ContactPointConsentHistory` (metadata in `salesforce-metadata/`) |
