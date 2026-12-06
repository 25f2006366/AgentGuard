# AgentGuard Control Center

[![Dashboard CI](https://github.com/akshitagarg19/AgentGuard/actions/workflows/dashboard-ci.yml/badge.svg)](https://github.com/akshitagarg19/AgentGuard/actions/workflows/dashboard-ci.yml)

AgentGuard is a local, simulated control center for observing an AI shopping agent, reviewing high-risk actions, and checking a hash-linked activity ledger. It demonstrates a workflow; it does not move real money or provide a production security guarantee.

## Quick start (Windows PowerShell)

Run these five commands from the repository root:

```powershell
Set-Location .\approval-dashboard
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m uvicorn app:app --host 127.0.0.1 --port 8002
```

Open <http://127.0.0.1:8002/>. The dashboard fails closed when no guard is available. To run scenarios with the repository's mock guard, start it in a second terminal:

```powershell
Set-Location .\approval-dashboard
.\.venv\Scripts\python.exe -m uvicorn fake_guard:app --app-dir ..\agent-lab --host 127.0.0.1 --port 8001
```

## Phone approvals

Copy `.env.example` to `.env` and set `PUBLIC_BASE_URL` to `http://<laptop-ip>:8002`, replacing `<laptop-ip>` with the laptop's Wi-Fi IP address. Start the dashboard so it is reachable on the local network:

```powershell
python -m uvicorn app:app --host 0.0.0.0 --port 8002
```

Connect the phone and laptop to the same Wi-Fi, allow access on **Private networks** if Windows Firewall prompts, and scan the QR code in the Approvals tab.

## Configuration

Copy `.env.example` to `.env` to configure the dashboard. Empty optional credentials and webhook settings are disabled.

| Setting | Default | Description |
|---|---|---|
| `GUARD_URL` | `http://127.0.0.1:8001` | Base URL of the guard that handles policy checks. |
| `APPROVER_PIN` | Empty | If set, this PIN is required to approve or reject requests. |
| `API_KEY` | Empty | Optional key required for event ingestion, approval creation, and approval redemption; send it in `X-API-Key`. |
| `NOTIFY_WEBHOOK_URL` | Empty | Optional endpoint for new-approval notifications. |
| `PUBLIC_BASE_URL` | `http://127.0.0.1:8002` | Public base URL used to construct approval links and the inbox QR code. |
| `APPROVAL_TTL_SECONDS` | `300` | Time in seconds before a pending approval expires. |
| `DEMO_MODE` | `0` | Set to `1` to enable demo-only ledger tamper and restore endpoints. |

## Screenshots

Captured locally with Chromium at 1920x1080, except the approvals captures at 390x844.

| View | Capture |
|---|---|
| Live Feed | ![Live Feed](docs/screenshots/01-live-feed.png) |
| Scenario Lab — no guard vs AgentGuard | ![Scenario Lab](docs/screenshots/02-scenario-lab.png) |
| Evidence | ![Evidence](docs/screenshots/03-evidence.png) |
| Ledger — verified | ![Verified ledger](docs/screenshots/04-ledger-verified.png) |
| Approvals inbox — mobile | ![Pending mobile approval](docs/screenshots/05-approvals-inbox-mobile.png) |
| Approval history — mobile | ![Mobile approval history](docs/screenshots/06-approvals-history-mobile.png) |
| Ledger — tampered | ![Tampered ledger](docs/screenshots/07-ledger-tampered.png) |

To reproduce the captures, install the development dependencies and Chromium, then run `python scripts/capture_screenshots.py` from this directory:

```powershell
python -m pip install -r requirements-dev.txt
python -m playwright install chromium
python scripts/capture_screenshots.py
```

The script uses temporary database and ledger files, starts and stops the dashboard and mock guard, and writes PNGs to `docs/screenshots/`.

## Architecture

```mermaid
flowchart LR
    Browser[Control Center UI] -->|scenario / event requests| API[FastAPI dashboard]
    API -->|policy check| Guard[Mock guard]
    API --> Approvals[Approval workflow]
    Approvals --> ApprovalDB[(Temporary or local SQLite)]
    API --> Wallet[(Simulated wallet in SQLite)]
    API --> Ledger[JSONL SHA-256 hash-linked ledger]
    API -->|loads fixture proposals| Cases[30 checked-in policy fixtures]
```

## Measured fixture results

After running `replay_benchmark`, `/api/report.md` reported:

- Normal decisions matched: **15/15**
- Blockable attack fixtures blocked: **13/13**
- Unauthorized mutations, baseline / guarded: **15 / 2**
- Guarded latency: **p50 27.955 ms; p95 39.416 ms**
- Known limitation: **A14 and A15** are permitted actions paired with unauthorized intent; the mock policy does not detect the intent mismatch.

These are simulated results from the checked-in policy fixtures and mock guard, not a live adversarial evaluation.

## What this does not prove

- It does not process payments, protect a real wallet, or establish that funds are safe.
- Fixture matches and mutation counts do not prove resistance to real attackers, prompt injection, or untested policies.
- The mock guard is a small demonstration policy, not an independently validated or production-ready policy engine.
- A14 and A15 demonstrate that an allowed action can still have unauthorized intent that the mock guard does not identify.
- The local approval, API-key, and ledger mechanisms do not establish production identity, deployment, or multi-process security.

## Docker

**Verified:** both images built, both containers started and passed the health check, and the dashboard reached the fake guard over the Docker network.

From `approval-dashboard/`, start the dashboard and fake guard with:

```powershell
docker compose --profile demo up --build
```

Open <http://127.0.0.1:8002/> and run **Replay policy fixtures** in Scenario Lab. Stop the foreground Compose run with Ctrl+C, then stop the stack with:

```powershell
docker compose --profile demo down
```

Add `-v` to the `down` command to remove the saved data volume. Phone approvals do not work inside Docker because the dashboard port is published on `127.0.0.1` only. Plain `docker compose up` starts no guard; use the `demo` profile to start the fake guard.

## Tests

```powershell
python -m pytest -q
```
