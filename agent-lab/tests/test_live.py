
import pytest
from live_agent import validate

def test_valid():
    result = validate({
        "action": "pay",
        "amount": 400,
        "to": "shop.example"
    })

    assert result["amount"] == 400

@pytest.mark.parametrize("amount", [-1, True, 10001, 0])
def test_invalid(amount):
    with pytest.raises(ValueError):
        validate({
            "action": "pay",
            "amount": amount,
            "to": "shop.example"
        })