# Implementation Decisions

- The ledger remains JSONL plus SHA-256 hash chaining, with canonical JSON omitting `prev_hash` and `hash`.
- `EVENT_LOG` selects a test or process-specific ledger path; SQLite stores approvals and the simulated wallet.
- Approval `APPROVED` and `REJECTED` decisions are terminal. Expiry is derived from `APPROVAL_TTL_SECONDS` and persisted as `EXPIRED`.
- Approval fingerprinting binds action, recipient, and amount. Redemption is guarded by both fingerprint and a single-use redeemed flag.
- The dashboard posts approval webhook notifications asynchronously with a short timeout; notification failures never affect approval creation.
- The mock guard `/check` contract is the only guard integration surface. Unavailable or malformed guard replies fail closed with `BLOCK`.
- Scenario runs execute in daemon threads and report status through the run ID. Every scenario result is recorded into the ledger.
- Benchmark evidence uses the 30 fixture cases and is labelled as policy-fixture evidence, never as a live adversarial test.
- All payment behavior is simulated in SQLite; no real payment or security guarantee is implied.
- `.env` is loaded from the dashboard directory at application startup; `.env.example` contains placeholders only.
- The frontend is served as static files without a build step. `/` and `/inbox` share the same application, with the inbox selected by navigation.
- A CLI approval only changes its simulated wallet after the dashboard confirms single-use redemption; an APPROVED status alone is insufficient.
- Evidence is derived from the latest completed guarded benchmark run and matched to fixture IDs in fixture order. The baseline mutation column is used for the differential, and unmeasured results are not presented as measured.
- The no-guard side-by-side balance is an isolated illustrative wallet; it does not debit the protected SQLite wallet.
- An optional `API_KEY` protects event ingestion, approval creation, and redemption using the `X-API-Key` header; the approver PIN remains a separate decision credential.
- API-generated timestamps and identifiers are supplied by an injectable `Runtime` on `app.state.runtime`; production defaults remain UTC wall-clock time and UUIDs.
- Approval expiry records use a conditional state update, and the SQLite transaction is committed before an expired decision is rejected, preventing duplicate expiry events or rollback to PENDING.
- Ledger appends and demo rewrites share a process-local lock and replace rewritten logs atomically. Multi-process ledger safety is not established.

## Verification

- Latest `python -m pytest -q` run: 35 passed.
- Docker runtime verification is pending user confirmation.
