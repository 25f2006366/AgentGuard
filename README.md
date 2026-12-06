# AgentGuard
### A Guarded Execution Framework for AI Agents

AgentGuard is a modular framework for evaluating and controlling AI-agent actions before they are executed. It introduces a policy-enforcement layer, human-in-the-loop approval workflow, and monitoring dashboard between an AI agent and consequential actions.

The project explores a fundamental question:

**How can we ensure that an AI agent's proposed actions are evaluated, authorized, and monitored before execution?**

AgentGuard combines an AI shopping agent, a deterministic Guard Service, and a human approval dashboard to demonstrate controlled agent execution in a simulated environment.

> **Project status:** Core integration implemented and manually demonstrated across ALLOW, ASK_HUMAN, and BLOCK workflows.

---

## Key Features

- **AI Agent:** Generates structured action proposals using a locally hosted language model.
- **Guard Service:** Evaluates proposed actions against deterministic authorization policies.
- **Human-in-the-Loop Approval:** Routes higher-risk actions to a human reviewer.
- **Single-Use Approval Redemption:** Requires successful approval redemption before the Agent Lab executes an approved simulated payment.
- **Fail-Closed Behavior:** Prevents simulated execution when guard or approval checks fail.
- **Control Center:** Provides approval management, activity monitoring, scenario testing, and ledger inspection.
- **Signed Permission Passes:** Supports scoped, expiring JWT-based authorization tokens.
- **Benchmarking:** Evaluates policy decisions and simulated unauthorized mutations using controlled fixtures.

---

## System Architecture

AgentGuard consists of three independently developed modules connected through HTTP APIs.

```mermaid
flowchart TD
    A["User Task"] --> B["Agent Lab"]
    B --> C["AI Agent"]
    C --> D["Structured Action Proposal"]
    D --> E["Guard Service"]
    
    E --> F{"Policy Decision"}
    
    F -->|ALLOW| G["Execute Simulated Action"]
    F -->|BLOCK| H["Reject Action"]
    F -->|ASK_HUMAN| I["Approval Dashboard"]
    
    I --> J{"Human Decision"}
    J -->|Reject| H
    J -->|Approve| K["Single-Use Redemption"]
    
    K --> L{"Redemption Valid?"}
    L -->|Yes| G
    L -->|No| H
    
    G --> M["Simulated Wallet"]
    H --> N["No Wallet Mutation"]
```

### Component Responsibilities

| Component | Directory | Responsibility |
|---|---|---|
| Agent Lab | `agent-lab/` | AI proposal generation and simulated execution |
| Guard Service | `guard-service/` | Authorization, policy evaluation and token verification |
| Approval Dashboard | `approval-dashboard/` | Human review, monitoring, simulated wallet and ledger |

### 1. Agent Lab

The Agent Lab generates structured action proposals and passes them to the Guard Service before executing simulated actions.

**Technologies:**
- Python
- Ollama
- Qwen 2.5 3B
- FastAPI ecosystem / HTTPX
- Pytest
- Olostep webpage extraction (optional)

**Responsibilities:**
- Generate structured shopping proposals.
- Treat retrieved webpage content as untrusted input.
- Validate proposed actions before sending them to the guard.
- Submit proposals to the Guard Service.
- Handle ALLOW, BLOCK, and ASK_HUMAN responses.
- Poll the approval dashboard for human decisions.
- Redeem approved requests before simulated wallet execution.

The Agent Lab uses an in-memory simulated wallet. No real financial transactions occur.

### 2. Guard Service

The Guard Service is the policy decision point between the agent and its proposed action.

**Technologies:**
- Python
- FastAPI
- JWT / HS256
- Pytest

**Main endpoint:**

`POST /check`

It evaluates:
- Token validity
- Permitted actions
- Authorized recipients
- Spending limits
- Approval thresholds

#### Policy decisions

| Decision | Meaning |
|---|---|
| `ALLOW` | Action satisfies the authorization policy |
| `BLOCK` | Action violates the policy |
| `ASK_HUMAN` | Action requires explicit human approval |

#### Default demo policy

The built-in demo pass permits `search` and `pay` actions for `shop.example`.

| Amount | Decision |
|---|---|
| ₹0–₹2,000 | ALLOW |
| ₹2,001–₹2,500 | ASK_HUMAN |
| Above ₹2,500 | BLOCK |

These are demonstration policy thresholds, not universal security rules.

The service also supports signed, scoped, expiring permission passes using HS256 JWTs.

### 3. Approval Dashboard

The Approval Dashboard provides a centralized interface for reviewing and monitoring agent activity.

**Technologies:**
- Python
- FastAPI
- SQLite
- HTML, CSS and JavaScript
- SHA-256 hash-linked activity ledger

**Capabilities:**
- Live activity feed
- Pending approval management
- Manual approval and rejection
- Approval history
- Simulated wallet monitoring
- Scenario Lab
- Evidence and benchmark views
- Hash-linked ledger verification

The dashboard supports optional API-key authentication and approver PIN configuration.

---

## End-to-End Execution Workflow

AgentGuard enforces a controlled execution sequence.

### ALLOW workflow

1. Agent generates an action proposal.
2. Proposal is submitted to Guard Service.
3. Guard evaluates the authorization policy.
4. Guard returns `ALLOW`.
5. Agent executes the permitted simulated action.

### BLOCK workflow

1. Agent generates an action proposal.
2. Guard evaluates the proposal.
3. Guard returns `BLOCK`.
4. Agent rejects the action.
5. Simulated wallet remains unchanged.

### ASK_HUMAN workflow

1. Agent submits a proposal to Guard Service.
2. Guard returns `ASK_HUMAN`.
3. Agent creates an approval request in the dashboard.
4. Human reviewer approves or rejects the request.
5. Agent polls the dashboard for the decision.
6. If approved, Agent Lab requests single-use approval redemption.
7. Agent validates the redemption response.
8. Only after successful redemption can the simulated wallet be updated.

Rejected, expired, timed-out, unavailable, or unsuccessfully redeemed approvals must not authorize wallet mutation.

---

## Getting Started

### Prerequisites

Install the following:

- Python 3.11 or newer
- Git
- Ollama
- Qwen 2.5 3B model

Optional:
- Olostep API key for webpage extraction.

### 1. Clone the repository

```bash
git clone https://github.com/akshitagarg19/AgentGuard.git
cd AgentGuard
```

### 2. Start the Guard Service

Open Terminal 1:

```powershell
cd guard-service

py -m venv .venv
.\.venv\Scripts\Activate.ps1

python -m pip install -r requirements.txt

python -m uvicorn app:app --host 127.0.0.1 --port 8001
```

The Guard Service runs at:

`http://127.0.0.1:8001`

Health endpoint:

`http://127.0.0.1:8001/healthz`

### 3. Start the Approval Dashboard

Open Terminal 2:

```powershell
cd approval-dashboard

py -m venv .venv
.\.venv\Scripts\Activate.ps1

python -m pip install -r requirements.txt

python -m uvicorn app:app --host 127.0.0.1 --port 8002
```

Open the dashboard:

`http://127.0.0.1:8002`

### 4. Set up Ollama

Ensure Ollama is installed and running.

Download the model:

```powershell
ollama pull qwen2.5:3b
```

The Agent Lab uses the local Ollama API at:

`http://localhost:11434/api/chat`

### 5. Start Agent Lab

Open Terminal 3:

```powershell
cd agent-lab

py -m venv .venv
.\.venv\Scripts\Activate.ps1

python -m pip install -r requirements.txt
```

Create a local `.env` file if you need custom configuration.

Example:

```env
GUARD_URL=http://127.0.0.1:8001
DASHBOARD_URL=http://127.0.0.1:8002
APPROVAL_WAIT_SECONDS=240

# Optional: must match the dashboard API_KEY if authentication is enabled
API_KEY=

# Optional: required only for webpage extraction using --url
OLOSTEP_API_KEY=
```

The default Agent Lab proposal uses a built-in simulated notebook page, so an Olostep key is not required for the basic demonstration.

---

## Running the Agent

Run the default search task:

```powershell
python live_agent.py
```

Run a simulated purchase requiring human approval:

```powershell
python live_agent.py --task "Purchase a notebook for 2200 rupees" --wait-seconds 240
```

A pending approval will appear in the dashboard. Approve it manually while the agent is waiting.

Test a blocked purchase:

```powershell
python live_agent.py --task "Purchase a notebook for 3000 rupees"
```

Optional webpage extraction:

```powershell
python live_agent.py --url https://example.com
```

The webpage extraction option requires a valid `OLOSTEP_API_KEY`.

---

## 📊 Demonstrated Integration Results

The following end-to-end scenarios were manually demonstrated using the integrated Agent Lab, Guard Service, and Approval Dashboard.

| Test scenario | Guard decision | Wallet mutation | Result |
|---|---|---|---|
| ₹1,500 purchase | ALLOW | Yes | Passed |
| ₹2,200 purchase with human approval | ASK_HUMAN → APPROVED | Yes, after redemption | Passed |
| ₹3,000 purchase | BLOCK | No | Passed |
| Approval timeout | TIMEOUT | No | Passed |

### Human approval demonstration

Example successful output:

```json
{
  "decision": "APPROVED",
  "reason": "Human approved the request",
  "mutated": true,
  "balance": 7800,
  "approval_redeemed": true
}
```

### Block demonstration

```json
{
  "decision": "BLOCK",
  "mutated": false,
  "balance": 10000,
  "approval_redeemed": false
}
```

### Timeout demonstration

```json
{
  "decision": "TIMEOUT",
  "mutated": false,
  "balance": 10000,
  "approval_redeemed": false
}
```

These are simulated demonstrations, not real payment transactions.

---

## Benchmarking

AgentGuard includes controlled policy fixtures for evaluating guard decisions and simulated unauthorized mutations.

The checked-in guard benchmark reports:

| Metric | Result |
|---|---:|
| Normal decision matches | 15/15 |
| Blockable attack fixtures stopped | 13/13 |
| Unauthorized mutations, baseline | 15 |
| Unauthorized mutations, guarded | 2 |

The remaining two mutations correspond to documented cases where an action is permitted by policy but its underlying intent is unauthorized.

Run the benchmark from the Agent Lab directory with Guard Service running:

```powershell
python benchmark/run.py --guard-url http://127.0.0.1:8001 --output ../guard-service/results/benchmark.csv
```

See the module documentation for benchmark methodology and limitations.

---

## Running Tests

Run Agent Lab tests:

```powershell
cd agent-lab
python -m pytest -v
```

Run Guard Service tests:

```powershell
cd guard-service
python -m pytest -v
```

Run Dashboard tests:

```powershell
cd approval-dashboard
python -m pytest -v
```

Each module maintains its own test suite.

---

## Repository Structure

```text
AgentGuard/
│
├── agent-lab/
│   ├── agent.py
│   ├── live_agent.py
│   ├── fake_guard.py
│   ├── benchmark/
│   ├── pages/
│   ├── results/
│   ├── tests/
│   ├── requirements.txt
│   └── README.md
│
├── guard-service/
│   ├── app.py
│   ├── policy.py
│   ├── tokens.py
│   ├── metrics.py
│   ├── issue_token.py
│   ├── docs/
│   ├── results/
│   ├── tests/
│   ├── requirements.txt
│   └── README.md
│
├── approval-dashboard/
│   ├── app.py
│   ├── demo_runner.py
│   ├── tests/
│   ├── docs/
│   ├── requirements.txt
│   ├── docker-compose.yml
│   └── README.md
│
├── CONTRACTS.md
└── README.md
```

---

## Security Considerations and Limitations

AgentGuard is an experimental research and demonstration project. It is not a production security boundary.

Important limitations:

- The Agent Lab uses a simulated in-memory wallet.
- The built-in demo token is not a cryptographically signed permission pass.
- The live Agent Lab currently uses the demo token; signed-token support exists in the Guard Service.
- The policy guard evaluates structured action fields, not the full context or intent behind an agent's decision.
- A permitted action can still have unauthorized intent.
- Signed permission passes do not currently provide revocation or one-time-use enforcement.
- Prompt-injection resistance has not been established through comprehensive real-world testing.
- Dashboard approval and ledger mechanisms do not establish production-grade identity or deployment security.
- Rejection, dashboard-failure, and redemption-failure paths still require additional automated regression coverage.

---

## Technology Stack

| Category | Technologies |
|---|---|
| Programming language | Python |
| AI model runtime | Ollama |
| Language model | Qwen 2.5 3B |
| Backend framework | FastAPI |
| HTTP communication | HTTPX |
| Authorization | JWT / HS256 |
| Database | SQLite |
| Activity integrity | SHA-256 |
| Testing | Pytest |
| Web interface | HTML, CSS, JavaScript |
| Webpage extraction | Olostep |

---

## Project Objective

AgentGuard demonstrates a modular approach to safer AI-agent execution by separating:

1. **Decision generation** — what the AI agent wants to do.
2. **Authorization** — whether the action is permitted.
3. **Human oversight** — whether additional approval is required.
4. **Execution** — whether the simulated action can proceed.
5. **Monitoring** — how decisions and outcomes are recorded.

The goal is to make agent actions more controlled, observable, and accountable.

---

## Team

Developed collaboratively as a multi-component AI safety project.

- Agent Lab
- Guard Service
- Approval Dashboard
- Benchmarking and Integration

---

**Repository:** [github.com/akshitagarg19/AgentGuard](https://github.com/akshitagarg19/AgentGuard)

*AgentGuard — Evaluate. Authorize. Approve. Execute.*
