from fastapi import FastAPI
from pydantic import BaseModel, Field
from uuid import uuid4
app = FastAPI()
class Request(BaseModel):
    token: str
    action: str
    amount: int = Field(ge=0)
    to: str
@app.post('/check')
def check(r: Request):
    decision = 'ALLOW'
    if r.token != 'demo' or r.action not in ('search','pay') or r.to != 'shop.example' or r.amount > 2500:
        decision = 'BLOCK'
    elif r.amount > 2000:
        decision = 'ASK_HUMAN'
    return dict(decision=decision,reason='Mock policy only',request_id=str(uuid4()))
