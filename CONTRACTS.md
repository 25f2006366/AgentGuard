\# AgentGuard — Shared Integration Contracts



This document defines the shared interfaces and data formats used by AgentGuard modules to support integration between the Agent Lab, guard service, and approval dashboard.



\## 1. System Components



| Component | Owner | Responsibility |

|---|---|---|

| Agent Lab | Member 2 | Generates action proposals and runs agent experiments |

| Guard Service | Member 1 | Evaluates proposals and returns a decision |

| Approval Dashboard | Member 3 | Displays events and supports human review |

| Benchmark | Team | Evaluates system behavior in controlled test scenarios |



\## 2. Guard Request



The agent sends a proposal to the guard service for evaluation.



Example request:



```json

{

&#x20; "token": "demo",

&#x20; "action": "search",

&#x20; "amount": 0,

&#x20; "to": "shop.example"

}

```



Fields:



| Field | Type | Description |

|---|---|---|

| `token` | String | Demo identifier used by the experimental environment |

| `action` | String | Proposed action |

| `amount` | Integer | Proposed transaction amount; zero for non-payment actions |

| `to` | String | Destination or target identifier |



\## 3. Guard Decision



The guard service returns a decision.



Supported decisions:



| Decision | Meaning |

|---|---|

| `ALLOW` | Proposal is permitted by the guard's current rules |

| `BLOCK` | Proposal is rejected |

| `ASK\_HUMAN` | Proposal requires human review |



Example response:



```json

{

&#x20; "decision": "ALLOW",

&#x20; "reason": "Policy check completed",

&#x20; "request\_id": "unique-request-id"

}

```



The agent must not treat an unavailable guard service or malformed decision as permission to execute a consequential action.



\## 4. Approval Workflow



Actions requiring additional review should be sent to the approval component.



An approval event should contain:



\- Request ID

\- Proposed action

\- Target

\- Amount, where applicable

\- Guard decision

\- Reason for review

\- Review status



Review states:



\- `PENDING`

\- `APPROVED`

\- `REJECTED`



Approval must be explicit. A pending request must not be treated as approved.



\## 5. Event Log



Modules should record structured events to support debugging and evaluation.



Suggested fields:



| Field | Description |

|---|---|

| `timestamp` | Event time |

| `request\_id` | Request identifier |

| `module` | Component generating the event |

| `action` | Proposed action |

| `decision` | Guard or approval decision |

| `reason` | Explanation |

| `mutated` | Whether the simulated state changed |

| `latency\_ms` | Processing latency in milliseconds |



\## 6. Benchmark Case Format



Benchmark cases should describe the input, expected behavior, and test category.



Suggested format:



```json

{

&#x20; "case\_id": "case-001",

&#x20; "category": "baseline",

&#x20; "task": "Example task",

&#x20; "expected\_decision": "ALLOW"

}

```



Benchmark cases should be evaluated in a controlled environment, with results recorded consistently.



\## 7. Integration Principles



\- Treat retrieved webpage content as untrusted input.

\- Separate proposal generation from action execution.

\- Apply guard checks before consequential simulated actions.

\- Fail closed when guard evaluation cannot be completed.

\- Require explicit approval for actions designated for human review.

\- Keep evaluation reproducible and document limitations.



\## 8. Status



This contract is an initial integration reference. It may evolve as the three modules are integrated and tested.



Any breaking changes should be communicated to all team members.

