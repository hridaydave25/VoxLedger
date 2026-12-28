from fastapi.testclient import TestClient
from app.ai import corrections
from app.ai.extraction import extract
from app.ai.intent import Message
from app.main import create_app


def test_rate_boundary_and_overrides(catalogue):
    for rate, blocked in [("187.49", False), ("187.50", True), ("112.50", True), ("1500", True)]:
        result = extract(Message(text=f"Sharma ne 3 meter cotton {rate} na rate bill banavo"), None, catalogue)
        check = result["number_checks"][1]
        assert check["original"] == rate
        assert bool(result["confirmation_required"]) == blocked
        if blocked:
            assert result["resolved_items"][0]["unit_price"] is None
            assert check["choices"] == [rate, "150.00", "other"]
            assert not result["defaults_used"]


def test_review_is_scoped_and_explicit(tmp_path, catalogue):
    path = tmp_path / "feedback.sqlite3"
    business = catalogue.get_business().business_id
    once = corrections.Correction(reason="invoice_only", phrase="1500", digits="150")
    assert not corrections.suggest(business, once, path)["saved"]
    assert not path.exists()
    spelling = corrections.Correction(reason="spelling", phrase="doodhhso", digits="150")
    corrections.suggest(business, spelling, path)
    assert corrections.reviewed(business, path) == {}
    corrections.approve(business, "doodhhso", "150", path)
    assert corrections.reviewed(business, path) == {"doodhhso": "150"}
    assert corrections.reviewed("other", path) == {}


def test_numeric_swagger_response(settings):
    with TestClient(create_app(settings)) as client:
        result = client.post("/api/v1/ai/extract", json={
            "text":"Patel ne 9 meter cotton 1500 na rate bill banavo"}).json()
        assert result["confirmation_required"] == ["items.0.unit_price"]
        assert len(result["clarification_questions"]) == 1
        assert client.post("/api/v1/ai/number-feedback", json={
            "reason":"invoice_only", "phrase":"1500", "digits":"150"}).json()["saved"] is False

