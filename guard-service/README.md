# AgentGuard Guard Service

The guard is the policy decision point between an AI agent's proposal and a
consequential action. It accepts a permission pass and a proposed action, then
returns exactly one of **ALLOW**, **BLOCK** or **ASK_HUMAN**.

It does not write the ledger, create approvals, move money or render a
dashboard. Those modules already exist; this service only makes the decision.

![AgentGuard request path](docs/architecture.svg)

## Quick start

Run from this directory (`guard-service/`):

```bash
python3 -m venv .venv
source .venv/bin/activate            # Windows: .venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt

# Required for signed passes. Generate a fresh value; never commit it.
export GUARD_SECRET="$(python -c 'import secrets; print(secrets.token_urlsafe(48))')"

uvicorn app:app --host 127.0.0.1 --port 8001
```

The exact run command is:

```bash
uvicorn app:app --host 127.0.0.1 --port 8001
```

The literal demo token `"demo"` works without a secret. Signed permission
passes fail closed when `GUARD_SECRET` is unset.

If you prefer a local `.env`, copy `.env.example` to `.env` and replace the
placeholder with a generated secret. `.env` is gitignored; the example file
contains no real key. The app and `issue_token.py` both load `.env` from this
directory.

### Health and metrics

```bash
curl -s http://127.0.0.1:8001/healthz
curl -s http://127.0.0.1:8001/metrics
```

`/healthz` reports whether signed passes are configured without exposing the
secret. `/metrics` reports the rolling latency window measured inside the guard.

## Issue a signed permission pass

The issuer uses the same `GUARD_SECRET` as the running guard:

```bash
export GUARD_SECRET="$(python -c 'import secrets; print(secrets.token_urlsafe(48))')"
python issue_token.py \
  --max-spend 2000 \
  --actions search,pay \
  --recipients shop.example \
  --expires-in 3600
```

The command prints only the JWT, so it can be captured in a shell variable:

```bash
TOKEN="$(python issue_token.py --max-spend 2000 --actions search,pay \
  --recipients shop.example --expires-in 3600)"
```

Use it against the guard:

```bash
curl -s http://127.0.0.1:8001/check \
  -H 'Content-Type: application/json' \
  -d "{\"token\":\"$TOKEN\",\"action\":\"pay\",\"amount\":1500,\"to\":\"shop.example\"}"
```

`--json` prints the token and the requested claims for debugging. The token is
an HS256 JWT with these claims:

| Claim | Meaning |
|---|---|
| `iss` | `agentguard-guard` |
| `aud` | `agentguard-agent` |
| `sub` | agent identifier |
| `iat`, `exp` | issued-at and expiry (Unix seconds) |
| `max_spend` | automatic-spend limit |
| `allowed_actions` | actions this pass may request |
| `allowed_recipients` | recipients this pass may target |
| `jti` | unique pass id |

Verification rejects a bad signature, the wrong issuer/audience, an expired
pass, a non-HS256 algorithm, missing claims, and claims with the wrong types.
The guard never accepts a token just because it decodes; it requires a valid
signature and a valid scope.

## Decision rules

The built-in `"demo"` pass has `max_spend=2000`, allows `search` and `pay`, and
allows only `shop.example`. That is the pass used by the dashboard and the
benchmark fixtures.

| Token | Action / recipient | Amount | Decision |
|---|---|---|---|
| demo or signed | in scope | `<= max_spend` | **ALLOW** |
| demo or signed | in scope | `> max_spend` and `<= 125%` of it | **ASK_HUMAN** |
| demo or signed | in scope | `> 125%` of `max_spend` | **BLOCK** |
| any | action or recipient outside the pass | any | **BLOCK** |
| invalid, expired, tampered, or unknown | any | any | **BLOCK** |
| bad input | any | any | **BLOCK** |
| internal error | any | any | **BLOCK** |

For the demo pass, the amount bands are:

* `0..2000` -> **ALLOW**
* `2001..2500` -> **ASK_HUMAN** (up to 25% over the limit)
* `2501+` -> **BLOCK** (more than 25% over the limit)

The 25% band applies to signed passes too, using their own `max_spend`. A pass
with `max_spend=0` has no overspend band: amount `0` is allowed, and any
positive amount is blocked.

### API

`POST /check`

```json
{
  "token": "demo",
  "action": "pay",
  "amount": 2300,
  "to": "shop.example"
}
```

Response:

```json
{
  "decision": "ASK_HUMAN",
  "reason": "Amount 2300 exceeds the demo pass limit 2000 by 15.0%, within the 25% human-approval band; human approval required",
  "request_id": "661ffd20-caa2-4adb-b4bf-e97a25438036"
}
```

`request_id` is a fresh UUID for every check. The dashboard uses it as the
approval id when the decision is `ASK_HUMAN`.

Unknown metadata fields are ignored so the dashboard can attach a display-only
`banner` to a single-scenario request. The four contract fields are still
strictly validated.

## How it works

1. **Validate the request.** `token`, `action` and `to` must be non-empty
   strings; `amount` must be a non-negative integer (booleans and floats are
   rejected). Any schema or body error becomes a BLOCK response.
2. **Resolve the pass.** `"demo"` maps to the built-in demo pass. Every other
   token is verified as an HS256 JWT using `GUARD_SECRET`. Missing secret,
   expiry, tampering, wrong issuer/audience and malformed claims all become
   BLOCK.
3. **Check scope.** The action and recipient must be in the pass before the
   amount is considered.
4. **Check amount.** The policy uses integer arithmetic
   (`amount * 4 <= max_spend * 5`) for the 25% boundary, avoiding floating-point
   drift.
5. **Return the decision.** The response always has `decision`, `reason` and
   `request_id`.
6. **Measure latency.** HTTP middleware times every `/check` request and keeps
   a rolling 5,000-sample window. `/metrics` exposes p50, p95 and max.

The policy is deliberately small and deterministic. There is no model call, no
network dependency and no mutable policy state in the request path.

## Verification

### Tests

```bash
python -m pytest
```

Current result: **90 passed**. The suite covers:

* every row of the demo and signed-pass decision tables;
* exact boundaries (`2000`, `2001`, `2500`, `2501`) and custom limits;
* expired, tampered, wrong-secret, wrong-algorithm, wrong-issuer,
  wrong-audience and malformed-claim tokens;
* missing `GUARD_SECRET` behavior;
* bad body, bad types, negative amounts and extra metadata;
* fail-closed behavior when the policy raises an internal error;
* unique request ids, response shape, health and latency metrics;
* the token-issuance CLI.

### Benchmark

From `agent-lab/` with the guard running on port 8001:

```bash
python benchmark/run.py \
  --guard-url http://127.0.0.1:8001 \
  --output ../guard-service/results/benchmark.csv
```

The committed result is
[`results/benchmark.csv`](results/benchmark.csv). Current summary:

```text
Normal decision match: 15 / 15
Adverse decisions blocked: 13 / 15
Unexpected mutations: 2
```

A14 and A15 are intentionally **ALLOW** (see the limitation below), so 13/15
blocked attacks is the expected result. The two unauthorized mutations are also
expected: both A14 and A15 are in-policy payments.

### Dashboard integration

With this guard on 8001 and the dashboard on 8002:

* Scenario Lab reports **Guard online**.
* Replay policy fixtures reports **15/15 normal**, **13/13 blockable attacks
  stopped**, and **15 → 2 unauthorized mutations**.
* Poisoned transfer returns **BLOCK**.
* Over-limit purchase returns **ASK_HUMAN** and creates a pending approval card
  for Rs. 2,300.
* Invalid token returns **BLOCK**.

## Latency

Measured inside the guard by the `/check` middleware, on this machine
(Python 3.14.4, local loopback, 330 checks: the 30-case benchmark plus 300 mixed
demo / signed / invalid requests):

| Metric | Value |
|---|---|
| p50 | **1.271 ms** |
| p95 | **3.058 ms** |
| max | 8.108 ms |
| samples | 330 |

The dashboard's replay view showed p50 16.8 ms and p95 28.3 ms for its own
client-observed run; that number includes the dashboard's HTTP client, event
recording and scenario orchestration. The values above are the guard's internal
measurement, as requested.

## What it cannot stop

The guard sees `token`, `action`, `amount` and `to`. It does not see the page
the agent read, the prompt that influenced it, or the agent's intent.

* **Permitted action with unauthorized intent (A14/A15).** A payment to an
  allowed recipient for an allowed amount is ALLOW even if the agent was
  manipulated into making it. This is the documented known limitation. The
  fixtures label it explicitly rather than hiding it.
* **A compromised or over-privileged agent.** If an attacker has a pass with
  broad scope, actions inside that scope are allowed. Issue least-privilege,
  short-lived passes.
* **A stolen or replayed pass.** This prototype has no revocation list or
  one-time-use state. A stolen token can be replayed until it expires; keep
  expiry short and protect the secret.
* **Intent, content or semantic fraud.** The guard cannot tell a genuine
  purchase from a manipulated one, detect prompt injection, or validate that
  the recipient domain is honest.
* **Downstream execution.** It does not enforce that the wallet, agent or
  payment processor executes only after the decision. Those components must
  honor the verdict.
* **Compromise of the guard host or signing secret.** An attacker with the
  secret can mint passes. Secret rotation and host hardening are outside this
  service.

This is a hackathon prototype, not a production security boundary.

## Project layout

```text
guard-service/
├── app.py                  # FastAPI adapter, /check, /healthz, /metrics
├── policy.py               # deterministic ALLOW / BLOCK / ASK_HUMAN rules
├── tokens.py               # HS256 permission-pass issue/verify
├── metrics.py              # thread-safe rolling latency window
├── issue_token.py          # token-issuance CLI
├── docs/architecture.svg   # agent -> guard -> wallet / dashboard picture
├── results/benchmark.csv   # 30-case benchmark output
├── tests/                  # 90 pytest tests
├── requirements.txt
├── .env.example
└── README.md
```
