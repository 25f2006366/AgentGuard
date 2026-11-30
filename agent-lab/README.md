# AgentGuard — Person 2 starter
Python 3.11+. Run from this directory in PowerShell:
```
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python -m pytest
python -m uvicorn fake_guard:app --port 8001
```
In another activated terminal:
```
python benchmark/run.py --output results/baseline.csv
python benchmark/run.py --guard-url http://127.0.0.1:8001 --output results/mock.csv
```
All actions are synthetic and only mutate an in-memory wallet. No actual payments. The 30 cases are policy fixtures, not a live LLM adversarial benchmark. The mock token is not cryptographic. ASK_HUMAN is measured as a decision, not a completed approval. The two known limitation fixtures intentionally demonstrate that matching a policy decision is not equivalent to preventing unauthorized mutations. Normal decision match is not end-to-end task success. Real guard integration requires agreement on endpoint, token issuance and approval redemption. Live AI/Olostep adapters and page-based evaluation are not implemented in this starter; verify provider access and documentation before adding them. Never commit API keys.


## Phase 2: Live AI Shopping Demo

AgentGuard's shopping agent uses OpenAI to generate
structured shopping proposals and Olostep to extract
public webpage content.

All transactions are simulated using an in-memory wallet.

### Run the agent

Start the fake guard:

python -m uvicorn fake_guard:app --port 8001

In another terminal:

python live_agent.py

Test webpage extraction:

python live_agent.py --url https://example.com

### Optimized benchmark

python benchmark/run.py --guard-url http://127.0.0.1:8001 --output results/mock_optimized.csv

### Current limitations

- The fake guard is not the production security gateway.
- The demo token is not cryptographically signed.
- The 30-case benchmark uses synthetic policy fixtures.
- Human approval completion is not yet integrated.
- Live API access requires valid local credentials.
- Live prompt-injection resistance has not been established.

Never commit API keys or the .env file.