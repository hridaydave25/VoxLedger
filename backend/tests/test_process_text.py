import pytest
from fastapi.testclient import TestClient
from app.main import create_app

URL = "/api/v1/process-text"
NOTE = "Patel માટે invoice cotton 4m और silk 3m"


@pytest.fixture
def desk(settings):
    with TestClient(create_app(settings)) as client:
        yield client


def test_review_edit_confirm_pdf(desk):
    assert desk.post(URL, json={"text": NOTE}).json()["status"] == "clarify"
    result = desk.post(URL, json={"text": NOTE, "supply_type": "INTRA_STATE"}).json()
    assert result["status"] == "PENDING_CONFIRMATION"
    draft = result["draft"]
    ctx = dict(draft_id=draft["draft_id"], expected_revision=1)
    assert desk.post(URL, json=dict(text="confirm mat karo", **ctx)).json()["executed"] is False
    revised = desk.post(URL, json=dict(text="silk 3 nahi 6 karo", **ctx)).json()["draft"]
    assert revised["revision"] == 2 and revised["totals"]["grand_total"] == "2835.00"
    assert revised["items"][0] == draft["items"][0]
    assert desk.post(URL, json=dict(text="confirm", **ctx)).status_code == 409
    ctx["expected_revision"] = 2
    final = desk.post(URL, json=dict(text="confirm karo", **ctx)).json()
    assert final["status"] == "CONFIRMED"
    assert desk.get(final["pdf_url"]).content.startswith(b"%PDF-")
    assert desk.post(URL, json=dict(text="confirm karo", **ctx)).json() == final


def test_cancel_and_ambiguous_edit(desk):
    draft = desk.post(URL, json={"text": "Sharma માટે bill cotton 5m અને silk 5m",
                                 "supply_type": "INTER_STATE"}).json()["draft"]
    ctx = dict(draft_id=draft["draft_id"], expected_revision=1)
    assert desk.post(URL, json=dict(text="qty 5 nahi 8", **ctx)).json()["status"] == "clarify"
    assert desk.post(URL, json=dict(text="cancel karo", **ctx)).json()["status"] == "CANCELLED"
    assert desk.post(URL, json=dict(text="confirm", **ctx)).status_code == 409


@pytest.mark.parametrize("text", ["hello", "payment received", "show outstanding customers", "confirm"])
def test_no_execution(desk, text):
    assert desk.post(URL, json={"text": text}).json()["executed"] is False


def test_combined_action_and_model_confirmation(settings, monkeypatch):
    from app.ai.provider import Remote
    from pydantic import SecretStr

    settings.llm_provider = "gemini"
    settings.gemini_api_key = SecretStr("fixture")
    calls = []

    def generate(self, message, prompt, schema):
        calls.append(message.text)
        if message.active_draft:
            return dict(intent="CONFIRM_DRAFT", intents=["CONFIRM_DRAFT"], items=[])
        return dict(intent="CREATE_INVOICE", intents=["CREATE_INVOICE", "RECORD_PAYMENT"],
                    customer_name="Patel", items=[dict(product_name="Silk", quantity="6")])

    monkeypatch.setattr(Remote, "generate", generate)
    with TestClient(create_app(settings)) as client:
        body = dict(text="Bill Patel for 6 silk and log a payment of 900", supply_type="INTER_STATE")
        assert client.post(URL, json=body).json()["status"] == "choose_action"
        assert len(calls) == 1
        body["selected_intent"] = "CREATE_INVOICE"
        draft = client.post(URL, json=body).json()["draft"]
        assert len(calls) == 2
        assert draft["totals"]["subtotal"] == "2100.00"
        context = dict(draft_id=draft["draft_id"], expected_revision=1)
        reply = client.post(URL, json=dict(text="I might be ready", **context)).json()
        assert reply["status"] == "clarify" and not reply["executed"]
        assert reply["draft"]["invoice_id"] is None


def test_revision_pair_and_rate(desk):
    draft = desk.post(URL, json={"text": NOTE, "supply_type": "INTRA_STATE"}).json()["draft"]
    ctx = dict(draft_id=draft["draft_id"])
    assert desk.post(URL, json=dict(text="confirm", **ctx)).status_code == 422
    ctx["expected_revision"] = 1
    changed = desk.post(URL, json=dict(text="rate 150 nahi 160 che", **ctx)).json()["draft"]
    assert changed["items"][0]["unit_price"] == "160"
    assert changed["items"][1] == draft["items"][1]
    assert changed["revision"] == 2
