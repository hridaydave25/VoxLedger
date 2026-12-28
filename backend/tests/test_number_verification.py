import pytest
from app.ai.extraction import extract
from app.ai.intent import Message
from app.ai.numbers import number


class Simulated:
    def __init__(self, quantity, price):
        self.quantity = quantity
        self.price = price

    def generate(self, *args):
        return dict(intent="CREATE_INVOICE", intents=["CREATE_INVOICE"], customer_name="Patel",
                    items=[dict(product_name="Cotton", quantity=self.quantity, unit="meter",
                                unit_price=self.price)])


@pytest.mark.parametrize("phrase,expected", [
    ("dodh so", 150), ("dedhsau", 150), ("દોઢ સો", 150), ("ढाईसौ", 250),
    ("સવા ત્રણસો", 325), ("साढ़े चार सौ", 450), ("two hundred and forty five", 245),
    ("six hundred", 600), ("સાડા પાંચસો", 550), ("પચાસ કે સાઠ", None),
    ("a hundred or two", None), ("-12", None), ("1e5", None),
])
def test_composition(phrase, expected):
    assert number(phrase) == expected


@pytest.mark.parametrize("quantity,price", [
    ("dodhso", "8"), ("8", "dodhso"), ("8", "dohdsuuu"),
    ("8", "200 or 150"), ("8", "150 total"), ("8", "200.01"),
    ("8", "-200"), ("8", "200 and record payment 400"),
])
def test_untrusted_rate_does_not_qualify_for_default(catalogue, quantity, price):
    msg = Message(text=f"Invoice Patel for {quantity} meters of cotton at {price}")
    response = extract(msg, Simulated(8, 200), catalogue)
    assert response["resolved_items"][0]["unit_price"] is None
    assert "items.0.unit_price" in response["confirmation_required"]
    assert response["clarification_questions"]


def test_omitted_rate_and_unclear_rate_are_different(catalogue):
    msg = Message(text="Invoice Patel for 8 meters of cotton at an unclear rate")
    result = extract(msg, Simulated(8, None), catalogue)
    assert result["resolved_items"][0]["unit_price"] is None
    assert not result["defaults_used"]
    assert result["confirmation_required"] == ["items.0.unit_price"]


def test_price_cannot_verify_quantity(catalogue):
    msg = Message(text="Invoice Patel for nine meters of cotton at 155")
    result = extract(msg, Simulated(155, 155), catalogue)
    assert result["resolved_items"][0]["quantity"] is None
    assert result["confirmation_required"] == ["items.0.quantity"]


def test_malformed_quantity_gets_a_question(catalogue):
    msg = Message(text="Invoice Patel for sevvennn meters of cotton at 160")
    result = extract(msg, Simulated("sevvennn", 160), catalogue)
    assert result["confirmation_required"] == ["items.0.quantity"]
    assert result["resolved_items"][0]["unit_price"] == "160"
    assert any("quantity" in question for question in result["clarification_questions"])

