# AgentGuard Control Center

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

**Placeholder — Docker run verification is awaiting user confirmation.** This project has not had a Docker run verified as part of this work. I will update this section after the user confirms whether the Docker run was verified.

## Tests

```powershell
python -m pytest -q
```
