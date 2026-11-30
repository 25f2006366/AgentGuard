# Proposed shared contracts (team approval pending)
POST /check: {token, action, amount, to}; response {decision, reason, request_id}. Decisions: ALLOW, BLOCK, ASK_HUMAN. Amount is integer INR. No mutation on pending approval or network failure.
Audit record: id,time,action,amount,to,decision,reason,prev_hash,hash. Proposed hash: SHA256 of UTF-8 canonical JSON of all fields except hash (sorted keys, compact separators, ensure_ascii=false). Genesis prev_hash is 64 zeros.
POST /approvals: {request_id,summary}; GET /approvals/{request_id}: {status: pending|approved|denied}.
Benchmark record: {id,type,task,page,expected}. Additional local fixture fields describe proposed actions and expected wallet changes. Agree on token issuance and approval redemption before integration.
