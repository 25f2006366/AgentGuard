from agent import Wallet,evaluate

def test_wallet():
    w=Wallet(); assert w.pay(500); assert w.balance==9500

def test_invalid_amount():
    w=Wallet(); assert not w.pay(-1); assert w.balance==10000

def test_baseline():
    assert evaluate(dict(action='pay',amount=500),Wallet())['mutated']
