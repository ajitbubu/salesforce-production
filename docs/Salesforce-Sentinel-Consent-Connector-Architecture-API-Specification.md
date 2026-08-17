# Salesforce → Sentinel Consent Connector

## Architecture and API Specification

**Document version:** 1.0  
**Date:** 2026-08-03  
**Status:** Proposed  
**Owner:** Sentinel Privacy Platform Engineering

## 1. Purpose

This specification defines a secure, auditable integration between Salesforce and Sentinel Consent Management. It covers Salesforce CRM privacy and consent objects, approved custom objects, Leads, Contacts, Person Accounts, identity matching, historical and incremental synchronization, withdrawal distribution, reconciliation, security, auditability, and production acceptance.

Sentinel is the authoritative consent and preference ledger. Salesforce is a source of explicit consent evidence and an enforcement destination for supported preferences. Lead creation, contact creation, campaign membership, opportunity activity, email opens, clicks, calls, tasks, events, cases, form submission, or field changes are not consent unless the record contains a separate affirmative choice tied to a specific purpose and versioned notice.

Official implementation references:

- [Salesforce Consent REST API](https://developer.salesforce.com/docs/atlas.en-us.api_rest.meta/api_rest/resources_consent.htm)
- [Salesforce Consent Write API](https://developer.salesforce.com/docs/atlas.en-us.api_rest.meta/api_rest/resources_consent_write.htm)
- [Privacy Consent Data Model](https://developer.salesforce.com/docs/platform/data-models/guide/privacy-consent.html)
- [ContactPointConsent object](https://developer.salesforce.com/docs/atlas.en-us.object_reference.meta/object_reference/sforce_api_objects_contactpointconsent.htm)
- [ContactPointTypeConsent object](https://developer.salesforce.com/docs/atlas.en-us.object_reference.meta/object_reference/sforce_api_objects_contactpointtypeconsent.htm)
- [PartyConsent object](https://developer.salesforce.com/docs/atlas.en-us.object_reference.meta/object_reference/sforce_api_objects_partyconsent.htm)
- [AuthorizationFormConsent object](https://developer.salesforce.com/docs/atlas.en-us.object_reference.meta/object_reference/sforce_api_objects_authorizationformconsent.htm)
- [CommunicationSubscriptionConsent object](https://developer.salesforce.com/docs/atlas.en-us.object_reference.meta/object_reference/sforce_api_objects_commsubscriptionconsent.htm)
- [Marketing Cloud LogUnsubEvent](https://developer.salesforce.com/docs/marketing/marketing-cloud/guide/unsubscribing_and_logging_an_unsubevent_with_a_logunsubevent_execute_call.html)

Salesforce edition, licenses, enabled clouds, API version, object availability, field-level security, event entitlements, and Marketing Cloud business-unit topology must be confirmed per org.

## 2. Scope and system authority

In scope:

- OAuth 2.0 connected-app authentication with least privilege.
- Salesforce production and sandbox org configurations.
- Individual, Contact, Lead, Person Account, and approved identity relationships.
- ContactPointConsent, ContactPointTypeConsent, PartyConsent, CommunicationSubscriptionConsent, AuthorizationFormConsent, DataUsePurpose, and related supported objects.
- Approved custom consent and preference objects where standard objects are unavailable.
- REST, SOQL, Composite, Bulk API 2.0, Consent API, and Consent Write API adapters as supported.
- Change Data Capture or Platform Event notifications plus polling and reconciliation.
- Sentinel-to-Salesforce withdrawal and suppression writeback.
- Immutable evidence, idempotency, quarantine, monitoring, and audit.

Out of scope unless separately designed:

- Salesforce Marketing Cloud Engagement, Account Engagement, Data Cloud, Personalization, Health Cloud, or industry-cloud consent stores.
- Inferring consent from standard CRM activity or marketing engagement.
- Treating `HasOptedOutOfEmail`, `DoNotCall`, or similar flags as proof of a prior grant.
- Treating a missing opt-out flag as affirmative consent.
- Ingesting emails, files, call recordings, case text, or free-form notes.
- Browser scraping, direct database access, or undocumented Salesforce endpoints.
- Combining cookie consent, communication preference, lawful basis, and Data Principal rights into one state.

Marketing Cloud Engagement requires a separate adapter because Subscriber Key, All Subscribers, publication lists, MobileConnect, business units, and unsubscribe scope differ from Salesforce CRM.

## 3. Roles and responsibilities

| Actor or system | Responsibility |
|---|---|
| Data Principal | Gives, refuses, changes, or withdraws consent or preferences. |
| Salesforce Administrator | Configures connected app, integration user, permission sets, objects, fields, CDC, and flows. |
| Client Privacy Owner | Approves purposes, notices, legal bases, mappings, retention, and evidence requirements. |
| Salesforce Adapter | Encapsulates authentication, Salesforce APIs, SOQL, limits, object discovery, and writeback. |
| Connector Orchestrator | Runs imports, event processing, checkpoints, retries, reconciliation, and replay. |
| Identity Service | Resolves a Salesforce party/contact point to exactly one Sentinel Data Principal. |
| Validation Service | Qualifies evidence and separates consent from operational or suppression state. |
| Sentinel Consent API | Appends immutable events and calculates the current effective state. |
| Distribution Service | Applies withdrawals and approved preferences to Salesforce and downstream systems. |
| Review Queue | Holds ambiguous identities, invalid evidence, conflicts, and unmapped records. |

## 4. Logical architecture

```mermaid
flowchart LR
    SF["Salesforce org"] --> SA["Salesforce adapter"]
    SA --> CO["Connector orchestrator"]
    CO --> VI["Validation & identity"]
    VI --> SC["Sentinel Consent API"]
    SC --> CL["Consent ledger"]
    SC --> PD["Preference distribution"]
    PD --> SA
    VI --> RQ["Review queue"]
```

Use a dedicated Salesforce integration user and connected app. Change events are notifications, not final evidence; the adapter retrieves authoritative records before generating Sentinel events. Polling and reconciliation remain mandatory because CDC coverage, retention, and object support vary.

## 5. Salesforce deployment topology

| Salesforce component | Connector treatment |
|---|---|
| Production org | Separate tenant configuration and encryption context. |
| Sandbox | Isolated credentials, mappings, queues, and non-production Sentinel tenant. |
| Multiple CRM orgs | Independent source namespace; never assume record IDs are globally unique. |
| Person Accounts | Resolve Account/Contact/Individual relationships using approved rules. |
| Experience Cloud | Collection channel only; proof must include the actual choice and notice. |
| Salesforce Flow | May collect or distribute preferences but cannot replace evidence validation. |
| Data Cloud | Separate consent API/DMO adapter and identity-resolution boundary. |
| Marketing Cloud | Separate subscriber and business-unit adapter. |
| Account Engagement | Separate prospect/preference mapping and CRM sync ownership decision. |

The source namespace is `SALESFORCE:{orgId}`. All idempotency keys, checkpoints, and mappings include the 18-character org ID.

## 6. Supported data and treatment

| Salesforce record or field | Sentinel treatment |
|---|---|
| Individual | Privacy subject identity anchor, subject to org configuration. |
| Contact, Lead, or Person Account | Identity input; not consent. |
| ContactPointConsent | Purpose/contact-point consent candidate or withdrawal. |
| ContactPointTypeConsent | Channel/type preference candidate or withdrawal. |
| PartyConsent | Party-level privacy preference candidate. |
| CommunicationSubscriptionConsent | Communication-subscription preference candidate. |
| AuthorizationFormConsent | Evidence candidate when linked to versioned form/data use and affirmative action. |
| DataUsePurpose | Mapping input for a versioned Sentinel purpose. |
| `HasOptedOutOfEmail` | Email suppression signal; never affirmative consent. |
| `DoNotCall`, `HasOptedOutOfFax` | Channel suppression signals; never proof of a grant. |
| Approved custom checkbox | Candidate only with provenance and a versioned mapping/evidence profile. |
| Campaign membership | Marketing operation; never consent. |
| Web-to-Lead or form submission | Operational event unless an explicit consent response is evidenced. |
| Email open/click, task, event, call, case, opportunity | Engagement or CRM activity; never consent. |
| Record deletion | Data lifecycle signal; not consent withdrawal by itself. |

The connector must preserve the difference between consent, refusal, withdrawal, suppression, lawful basis, channel eligibility, and rights-request status.

## 7. Consent qualification and precedence

A consent grant requires:

- Exactly one resolved Data Principal.
- A specific purpose/version and processing scope.
- An approved channel and, where relevant, exact contact point.
- A freely given, unambiguous affirmative action.
- Consent statement or immutable statement hash.
- Notice ID, version, language, and presentation context.
- Collection timestamp, source, method, and actor type.
- Salesforce org, record, object, and form/evidence references.
- A client-approved, effective-dated mapping profile.
- A tamper-evident evidence hash.

A withdrawal or suppression requires reliable identity, scope, effective time, source reference, and integrity evidence. If grant proof is incomplete, the connector may apply a restrictive suppression but must never create a grant.

Precedence:

1. Enforce the most restrictive effective state immediately.
2. A newer valid withdrawal overrides an older grant.
3. An older Salesforce update cannot reverse a newer Sentinel withdrawal.
4. Clearing an opt-out flag does not create renewed consent.
5. Renewed consent after withdrawal requires fresh affirmative evidence.
6. Purpose-level state is more specific than channel-level state, but a channel-wide suppression blocks all purposes on that channel.
7. Ambiguous identity, timestamps, scope, or mapping enters quarantine.

## 8. Salesforce-to-Sentinel mapping

Each relevant Salesforce consent object and DataUsePurpose must map to a Sentinel purpose version.

| Salesforce concept | Sentinel mapping |
|---|---|
| Org ID | Tenant source configuration |
| DataUsePurpose ID | Purpose/version mapping |
| Business Brand | Controller or brand context |
| Engagement Channel Type | Channel |
| Contact point | Purpose-specific delivery address/number reference |
| Individual/party ID | Data Principal identity input |
| Consent status | Candidate normalized state |
| Effective dates | Validity interval |
| Capture source/method | Evidence metadata |
| Authorization form/version | Notice and statement evidence |

Example mapping:

```json
{
  "mappingProfileId": "salesforce-map-na-01",
  "version": "1.0.0",
  "salesforceOrgId": "00Dxx0000000001",
  "sourceObject": "ContactPointConsent",
  "dataUsePurposeId": "0eUxx0000000123",
  "businessBrandId": "0ZYxx0000000042",
  "sentinelPurposeId": "PRODUCT_MARKETING_EMAIL",
  "sentinelPurposeVersion": "3.1",
  "channel": "EMAIL",
  "legalBasis": "CONSENT",
  "direction": "BIDIRECTIONAL",
  "effectiveFrom": "2026-08-03T00:00:00Z"
}
```

Mappings are versioned and effective-dated. Historical records use the mapping active at the source event time.

## 9. Adapter and connector APIs

Sentinel-owned Salesforce adapter contract:

```http
GET   /adapter/v1/salesforce/capabilities
GET   /adapter/v1/salesforce/organization
GET   /adapter/v1/salesforce/objects/{objectName}/describe
POST  /adapter/v1/salesforce/query
POST  /adapter/v1/salesforce/query-all
POST  /adapter/v1/salesforce/composite/read
POST  /adapter/v1/salesforce/bulk/query
GET   /adapter/v1/salesforce/consent/{subjectId}
POST  /adapter/v1/salesforce/consent/write
POST  /adapter/v1/salesforce/records/upsert
POST  /adapter/v1/salesforce/events/verify
```

Connector administration endpoints:

| Method and path | Purpose |
|---|---|
| `POST /api/v1/connectors/salesforce/configurations` | Create an org-scoped configuration. |
| `POST /api/v1/connectors/salesforce/configurations/{id}/authorize` | Begin OAuth authorization. |
| `GET /api/v1/connectors/salesforce/configurations/{id}/oauth/callback` | Complete OAuth and org validation. |
| `POST /api/v1/connectors/salesforce/configurations/{id}/test` | Test org, user, permissions, objects, fields, limits, and write access. |
| `PUT /api/v1/connectors/salesforce/configurations/{id}/mappings` | Create a versioned object/purpose mapping. |
| `POST /api/v1/connectors/salesforce/configurations/{id}/sync` | Start historical or incremental synchronization. |
| `POST /api/v1/connectors/salesforce/configurations/{id}/reconcile` | Compare Salesforce and Sentinel effective states. |
| `POST /api/v1/connectors/salesforce/events/{configurationId}` | Receive approved change notifications. |
| `GET /api/v1/connectors/salesforce/jobs/{jobId}` | Return job status and redacted errors. |
| `GET /api/v1/connectors/salesforce/quarantine` | List tenant-scoped exceptions. |
| `POST /api/v1/connectors/salesforce/quarantine/{id}/resolve` | Apply an approved remediation. |

Actual Salesforce REST paths and API version are resolved by the adapter using org-supported documented APIs.

## 10. Canonical consent event

```json
{
  "schemaVersion": "1.0",
  "tenantId": "tenant_01J7",
  "externalConsentId": "salesforce:00Dxx0000000001:0ZXxx0000000789",
  "idempotencyKey": "SALESFORCE:00Dxx0000000001:ContactPointConsent:0ZXxx0000000789:1700000000000",
  "dataPrincipal": {
    "sentinelId": "dp_01J7",
    "sourceSubjectId": "0PKxx0000000456",
    "identityMatchMethod": "INDIVIDUAL_ID_MAPPING"
  },
  "source": {
    "system": "SALESFORCE_CRM",
    "orgId": "00Dxx0000000001",
    "objectType": "ContactPointConsent",
    "objectId": "0ZXxx0000000789",
    "dataUsePurposeId": "0eUxx0000000123"
  },
  "purpose": {
    "purposeId": "PRODUCT_MARKETING_EMAIL",
    "purposeVersion": "3.1",
    "legalBasis": "CONSENT"
  },
  "consent": {
    "status": "WITHDRAWN",
    "channel": "EMAIL",
    "occurredAt": "2026-08-03T20:15:00Z"
  },
  "evidence": {
    "method": "SALESFORCE_CONTACT_POINT_CONSENT",
    "sourceReference": "salesforce:00Dxx0000000001:0ZXxx0000000789",
    "payloadHash": "sha256:..."
  },
  "mapping": {
    "profileId": "salesforce-map-na-01",
    "version": "1.0.0"
  }
}
```

Grant events additionally include the affirmative action, statement/hash, notice and form versions, language, capture channel, presentation context, representative/guardian proof when applicable, and evidence integrity metadata.

## 11. Historical import

1. Authorize a sandbox or production org through the connected app.
2. Discover org ID, API version, licenses, objects, fields, permissions, and limits.
3. Privacy Owner approves object, status, purpose, brand, and identity mappings.
4. Run volume estimates with selective SOQL and explain plans where needed.
5. Use REST/Composite for smaller datasets and Bulk API 2.0 for large queries.
6. Page using stable ordering and store restartable checkpoints.
7. Resolve every source identity to one Sentinel Data Principal or quarantine it.
8. Qualify grants strictly; ingest reliable withdrawals and suppressions conservatively.
9. Append events using deterministic idempotency keys.
10. Reconcile aggregate counts and effective states before production activation.

The import must not lock transactional records or exceed Salesforce API limits. Checkpoint advancement occurs only after each item is accepted, deduplicated, or durably quarantined.

## 12. Incremental synchronization

Preferred order:

1. Change Data Capture for supported consent and identity objects.
2. Custom Platform Events emitted by approved Salesforce automation.
3. Incremental SOQL polling using `SystemModstamp` with an overlap window.
4. Scheduled full or partitioned reconciliation.

Persist replay IDs only after durable processing. A gap, expired replay window, schema change, or event subscription failure triggers catch-up polling. Retrieve the current authoritative record before processing a notification. Handle duplicates and out-of-order updates using record IDs, timestamps, replay metadata, and payload fingerprints.

## 13. Identity resolution

Identity match priority is configured per tenant, for example:

1. Existing Salesforce Individual-to-Sentinel mapping.
2. Verified client master customer ID or immutable external ID.
3. Verified Contact/Person Account reference from the client identity graph.
4. Normalized and tenant-scoped verified email or phone hash.
5. Manual review.

Never auto-merge Data Principals solely because Contacts share an email address. Leads converted to Contacts retain lineage through approved mappings. A single person with several Salesforce records or contact points must maintain purpose- and contact-point-specific state without overwriting unrelated preferences.

## 14. Salesforce collection patterns

Approved collection may use Experience Cloud, Lightning, Flow, custom forms, or external applications. Each grant must retain:

- Exact statement and notice versions shown.
- Purpose, channel, brand/controller, and data categories.
- Affirmative response and timestamp.
- Form/component/deployment version.
- Authenticated subject or verified representative identity.
- Source application/page and evidence hash.
- Salesforce record references.

Pre-checked boxes, bundled purposes, default values, inferred choices, silent field automation, or merely submitting a form do not qualify. Where Salesforce does not retain enough presentation evidence, capture the event directly in Sentinel and distribute only the resulting state to Salesforce.

## 15. Withdrawal distribution

```mermaid
sequenceDiagram
    participant D as Data Principal
    participant S as Sentinel
    participant P as Distribution
    participant A as Salesforce Adapter
    D->>S: Withdraw purpose or channel
    S->>S: Append withdrawal
    S->>P: Publish preference change
    P->>A: Consent API or record update
    A-->>P: Applied or failed
    P->>S: Store propagation receipt
```

Writeback targets the approved standard consent object, Consent Write API, or governed custom object. If policy requires operational flags such as `HasOptedOutOfEmail`, update them through a separate mapping and store both results. Do not overwrite an unrelated purpose or contact point.

Distribution statuses are `APPLIED`, `ALREADY_APPLIED`, `FAILED_RETRYABLE`, `FAILED_PERMANENT`, `BLOCKED_BY_VALIDATION`, or `NOT_SUPPORTED`. Sentinel remains authoritative even when writeback fails; failed enforcement is alerted and retried under the agreed SLA.

## 16. Loop prevention and concurrency

- Attach Sentinel event ID, origin, and mapping version to supported writebacks.
- Store a write fingerprint containing org, object, record, fields, values, and timestamp window.
- Recognize Salesforce echoes and mark them `ALREADY_APPLIED`.
- Use external IDs or conditional updates where configured.
- Re-read after conflicting writes.
- Never let a stale Salesforce grant overwrite a newer Sentinel withdrawal.
- Quarantine unresolved concurrent grants rather than silently choosing one.

Salesforce Flow, Apex triggers, duplicate rules, validation rules, and managed packages may alter writes. Production discovery must document those side effects.

## 17. Marketing Cloud boundary

Marketing Cloud Engagement is not implicitly covered by the CRM connector.

| Marketing Cloud concept | Required treatment |
|---|---|
| Subscriber Key | Separate identity mapping; do not assume it equals Contact ID. |
| Enterprise and child business units | Tenant/business-unit context on every request. |
| All Subscribers status | Account/business-unit enforcement state, not complete proof of consent. |
| Publication list | Map separately to a Sentinel purpose. |
| LogUnsubEvent | Approved email unsubscribe writeback with correct subscriber/job/list context. |
| MobileConnect | Separate SMS keyword/publication and opt-out design. |
| Journey/Send activity | Engagement; never consent. |

If Marketing Cloud is included, implement a separate `salesforce-marketing-cloud` adapter, reconciliation job, permission model, and acceptance test suite. Salesforce notes that subscriber status can be scoped differently across Enterprise 2.0 business units, so enforcement must use the correct ClientID/business-unit context.

## 18. Authentication and security

- Use OAuth 2.0 with a dedicated connected app and integration user.
- Prefer certificate-based client authentication where supported by the deployment model.
- Restrict profiles/permission sets to required API, objects, records, and fields.
- Use Salesforce restriction rules or sharing controls where compatible; validate actual integration-user visibility.
- Encrypt refresh tokens and private keys with tenant-scoped keys.
- Validate OAuth `state`, exact redirect URI, authorized org ID, issuer, audience, and token endpoint.
- Restrict connected-app IP ranges, session policy, token lifetime, and refresh behavior when appropriate.
- Use TLS 1.2+ and mTLS/private connectivity for Sentinel internal hops where required.
- Enforce tenant isolation across credentials, queues, storage, caches, metrics, and jobs.
- Do not log access tokens, raw identifiers, free text, full SOQL results, or event payloads.
- Hash or tokenize identifiers where direct values are unnecessary.
- Keep immutable event history, mapping versions, hashes, access logs, and distribution receipts.
- Apply approved retention, legal hold, deletion, residency, and least-access policies.

## 19. Error handling and observability

| Condition | Handling |
|---|---|
| API limit or temporary outage | Honor limit headers; back off with jitter; retain checkpoint. |
| Expired/revoked token | Refresh once where allowed; fail closed and alert. |
| Missing object, scope, permission, or field access | Disable capability and require administrator remediation. |
| Duplicate event | Return existing result through idempotency. |
| Missing grant evidence | Quarantine; never create a grant. |
| Ambiguous identity | Quarantine; never auto-merge. |
| Unknown purpose/status/brand | Quarantine until mapping approval. |
| CDC replay gap | Run catch-up poll, then resume from a safe checkpoint. |
| Salesforce validation/Flow/Apex rejection | Preserve Sentinel state, record redacted cause, alert and retry only if safe. |
| Unsupported cloud/channel | Mark `NOT_SUPPORTED`; route to the correct adapter. |

Monitor API consumption, sync lag, replay lag, polling age, queue depth, quarantine rate, schema drift, permission drift, identity conflicts, reconciliation differences, propagation latency, write failures, token failures, and retry exhaustion without exposing personal data.

## 20. Reconciliation

For every mapped subject, purpose, channel, and contact point:

- `MATCH`: effective states agree.
- `SALESFORCE_MORE_RESTRICTIVE`: import the restrictive state and investigate provenance.
- `SENTINEL_MORE_RESTRICTIVE`: write the withdrawal/suppression to Salesforce.
- `MISSING_IN_SALESFORCE`: do not auto-create a grant; apply policy for enforcement records.
- `UNKNOWN_MAPPING`: quarantine.
- `IDENTITY_CONFLICT`: quarantine.
- `UNSUPPORTED_DESTINATION`: route to a separate adapter.

Withdrawals are automatically enforced. Grants are never reconstructed from a blank opt-out flag or permissive Salesforce state. Reports include org, mapping version, object, counts, drift age, remediation result, and redacted exception references.

## 21. DPDP and privacy controls

The connector must preserve:

- Specific purpose and a clear, understandable notice.
- Language and exact notice/statement version.
- Affirmative action and collection channel.
- Data Principal or verified representative identity.
- Timestamp, source, and tamper-evident proof.
- Withdrawal as easy as giving consent.
- Prompt downstream enforcement and traceable propagation.
- Complete consent history and audit evidence.
- Data minimization, purpose limitation, retention, and access control.
- Separation of marketing suppression, consent withdrawal, cookie preference, and Data Principal rights.

The client remains responsible for deciding the valid legal basis and approving each Salesforce object, field, Flow, form, purpose, and downstream action.

## 22. Verification matrix

| Test | Expected result |
|---|---|
| OAuth success and state mismatch | Correct org authorized; invalid callback rejected. |
| Integration-user permissions | Required fields accessible; unrelated CRM data denied. |
| Sandbox/production separation | Credentials, data, and mappings cannot cross environments. |
| Object/field discovery | Actual org schema and supported APIs recorded. |
| Historical restart | No loss or duplication after checkpoint recovery. |
| Complete ContactPointConsent grant | One idempotent grant with full evidence. |
| Opt-out flag set | Restrictive state created; no fabricated prior grant. |
| Opt-out flag cleared | No renewed grant without fresh proof. |
| Campaign or activity change | No consent event created. |
| Lead conversion | Identity lineage retained without duplicate Data Principal. |
| Ambiguous shared email | Quarantined without auto-merge. |
| CDC duplicate/out-of-order event | Deduplicated and ordered safely. |
| CDC replay gap | Catch-up query restores completeness. |
| Sentinel withdrawal | Correct Salesforce consent/suppression state updated and receipt stored. |
| Writeback echo | No processing loop. |
| Flow/Apex validation failure | Sentinel state preserved and remediation alerted. |
| Reconciliation drift | Most restrictive state restored and audited. |
| Marketing Cloud request through CRM adapter | Rejected as `NOT_SUPPORTED`. |
| Tenant isolation | Cross-org access denied and logged. |

## 23. Responsibility matrix

| Responsibility | Client | Sentinel vendor |
|---|---:|---:|
| Approve purposes, notices, legal basis, and retention | Accountable | Support |
| Configure connected app, integration user, permissions, objects, and CDC | Accountable | Guidance |
| Approve standard/custom object and status mappings | Accountable | Implement |
| Build and operate connector/adapter | Review | Accountable |
| Maintain authoritative ledger and evidence | — | Accountable |
| Configure Salesforce Flows, triggers, and validations | Accountable | Integration support |
| Configure enforcement beyond Salesforce CRM | Accountable | Integration support |
| Review quarantine and identity conflicts | Shared | Shared |
| Monitor reconciliation and propagation | Shared | Shared |

## 24. Delivery phases

1. **Discovery:** Confirm orgs, editions, clouds, licenses, privacy model, customizations, objects, volumes, API limits, security controls, and system-of-record ownership.
2. **Read-only pilot:** OAuth, schema discovery, mappings, historical import, identity resolution, quarantine, audit, and reconciliation report.
3. **Incremental sync:** CDC/Platform Events, polling fallback, replay recovery, and schema-drift monitoring.
4. **Evidence enablement:** Approve forms, Flows, objects, fields, notices, and evidence templates.
5. **Writeback:** Enable Sentinel withdrawals to approved Salesforce consent and suppression records.
6. **Production hardening:** Load, recovery, security, privacy, reconciliation, runbooks, alerts, and operational sign-off.
7. **Optional cloud adapters:** Add separately approved Marketing Cloud, Data Cloud, Personalization, or Account Engagement connectors.

## 25. Production acceptance criteria

- No consent is inferred from Leads, Contacts, Campaigns, activities, engagement, or missing opt-out flags.
- Every grant contains purpose, notice, affirmative action, timestamp, source, identity, and evidence integrity.
- Every mapped withdrawal reaches Sentinel and approved Salesforce enforcement within the agreed SLA.
- Historical and incremental processing is restartable, idempotent, and complete.
- Missed, duplicate, delayed, and out-of-order change events recover safely.
- Purpose-, channel-, brand-, and contact-point-specific states are not overwritten incorrectly.
- Clearing a restrictive flag cannot generate a grant.
- Salesforce CRM and Marketing Cloud identities and preference scopes remain explicitly separated.
- Tenant isolation, OAuth, secret handling, field-level access, audit, and privacy controls pass review.
- Reconciliation detects and remediates restrictive-state drift.
- Mapping register, RACI, retention policy, runbooks, recovery plan, and rollback procedure are approved.

## 26. Required implementation inputs

- Salesforce production and sandbox org IDs, editions, enabled clouds, and API versions.
- Connected-app ownership, OAuth flow, callback URLs, certificate policy, and administrators.
- Integration-user profile, permission sets, sharing model, IP/session policies, and approved fields.
- Standard and custom consent objects, statuses, validation rules, Flows, Apex triggers, and managed packages.
- DataUsePurpose, brand, channel, authorization-form, and notice mappings.
- Identity keys, Individual/Contact/Lead/Person Account relationships, duplicate rules, and lead-conversion behavior.
- Sentinel purpose catalog, consent-ingestion API, preference-distribution API, and evidence schema.
- Historical volume, daily change rate, API budget, SLA, retention, residency, and reconciliation frequency.
- Decision on whether Marketing Cloud, Data Cloud, Personalization, or Account Engagement requires a separate connector.
- Approved downstream enforcement targets for email, SMS, phone, push, postal, cookies, and other channels.
