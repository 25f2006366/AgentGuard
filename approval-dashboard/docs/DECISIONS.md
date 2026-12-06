# Implementation Decisions

This file explains *why* AgentGuard Control Center was built the way it was. The short version: when anything is uncertain (guard offline, bad reply, expired approval), the system refuses to act, every decision is recorded in a log that shows if it was edited, and nothing involves real money.

- The ledger remains JSONL plus SHA-256 hash chaining, with canonical JSON omitting `prev_hash` and `hash`.
- The guard-service is the real guard (signed passes, deterministic rules); the built-in 'demo' pass is used by the dashboard and benchmark fixtures.
- `EVENT_LOG` selects a test or process-specific ledger path; SQLite stores approvals and the simulated wallet.
- Approval `APPROVED` and `REJECTED` decisions are terminal. Expiry is derived from `APPROVAL_TTL_SECONDS` and persisted as `EXPIRED`.
- Approval fingerprinting binds action, recipient, and amount. Redemption is guarded by both fingerprint and a single-use redeemed flag.
- The dashboard posts approval webhook notifications asynchronously with a short timeout; notification failures never affect approval creation.
- The guard `/check` contract is the only guard integration surface. Any guard that follows this contract can replace it. Unavailable or malformed guard replies fail closed with `BLOCK`.
- Scenario runs execute in daemon threads and report status through the run ID. Every scenario result is recorded into the ledger.
- Benchmark evidence uses the 30 fixture cases and is labelled as policy-fixture evidence, never as a live adversarial test.
- All payment behavior is simulated in SQLite; no real payment or security guarantee is implied.
- `.env` is loaded from the dashboard directory at application startup; `.env.example` contains placeholders only.
- A CLI approval only changes its simulated wallet after the dashboard confirms single-use redemption; an APPROVED status alone is insufficient.
- Evidence is derived from the latest completed guarded benchmark run and matched to fixture IDs in fixture order. The baseline mutation column is used for the differential, and unmeasured results are not presented as measured.
- The no-guard side-by-side balance is an isolated illustrative wallet; it does not debit the protected SQLite wallet.
- An optional `API_KEY` protects event ingestion, approval creation, and redemption using the `X-API-Key` header; the approver PIN remains a separate decision credential.
- API-generated timestamps and identifiers are supplied by an injectable `Runtime` on `app.state.runtime`; production defaults remain UTC wall-clock time and UUIDs.
- Approval expiry records use a conditional state update, and the SQLite transaction is committed before an expired decision is rejected, preventing duplicate expiry events or rollback to PENDING.
- Ledger appends and demo rewrites share a process-local lock and replace rewritten logs atomically. Multi-process ledger safety is not established.
- If the guard cannot be reached or replies with something malformed, the action is blocked ("fail closed"). A benchmark run in which the guard was unreachable is marked invalid and is excluded from the evidence scorecard and the report.
- Unauthorized mutations are counted the same way for the baseline and guarded runs: a case where the simulated wallet changed even though the fixture is marked unauthorized. This is why the two known-limitation cases (A14 and A15) appear in the guarded count.
- Decision counts (ALLOW, BLOCK, ASK_HUMAN) are kept separate from approval states (PENDING, APPROVED, REJECTED, EXPIRED), because they measure different things.
- Both themes follow contrast checks in the test suite, and notification popups use an explicit type (success, danger, warning, info) so that a blocked attack and a successful verification are never styled the same way.

## Verification

- Automated tests run in CI on every push (see the CI badge in the README). Run them locally with `python -m pytest -q`.
- Docker run verified: both images built, both containers started and passed the health check, and the dashboard reached the fixture guard over the Docker network.
- Benchmark evidence is limited to the 30 checked-in policy fixtures and the guard. It is not a live adversarial evaluation.