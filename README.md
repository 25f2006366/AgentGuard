\# AgentGuard



\*\*AgentGuard\*\* is a collaborative project exploring how AI agents can be evaluated and protected against untrusted inputs, adversarial webpages, and unsafe actions.



The project combines an AI agent environment, a guard mechanism, an approval workflow, and an evaluation setup to study how an agent's proposed actions can be assessed before execution.



\## Project Goals



\- Evaluate agent behavior when exposed to untrusted or adversarial content.

\- Detect and prevent unauthorized or unsafe proposed actions.

\- Introduce a guard layer between agent proposals and consequential actions.

\- Support human approval for actions requiring additional authorization.

\- Benchmark agent behavior under controlled test scenarios.



\## Architecture



The project is being developed in modular components:



| Module | Responsibility |

|---|---|

| `agent-lab/` | Agent environment, local AI agent, simulated wallet, mock guard, test pages and evaluation tools |

| `guard-service/` | Guard logic and action evaluation |

| `approval-dashboard/` | Human approval and monitoring interface |

| `benchmark/` | Evaluation and benchmark coordination |

| `docs/` | Project documentation and integration material |



\## Agent Lab



The `agent-lab/` module contains our experimental agent environment, including:



\- Local AI agent powered by Ollama

\- Simulated wallet and action environment

\- Mock guard service

\- Webpage retrieval experiments

\- Adversarial webpage fixtures

\- Test suite and evaluation results



See \[`agent-lab/README.md`](agent-lab/README.md) for setup instructions and module details.



\## Development



The project is being developed collaboratively, with individual modules integrated into a shared repository.



Components are intended to be tested in a controlled environment before integration.



\## Disclaimer



AgentGuard is an experimental project for research, development, and demonstration purposes. Experimental results are not a guarantee of protection against real-world threats.



\---



Built collaboratively as part of a hackathon project.

