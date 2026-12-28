def test_mixed_purchase(settings):
    from fastapi.testclient import TestClient
    from app.main import create_app
    with TestClient(create_app(settings)) as api:
        api.post("/api/v1/customers", json={"customer_id":"buyer", "name":"Athrav"})
        names = ["pringles", "dairy milk", "books", "pen"]
        for name in names:
            api.post("/api/v1/products", json=dict(product_id=name, name=name, unit="piece",
                                                  default_price="10", gst_rate="0")).raise_for_status()
        message = "Make a bill for customer name Athrav issne 2x pringles 4x dairy milk 2x books 10x pen lia hai"
        data = api.post("/api/v1/ai/extract", json={"text": message}).json()
        assert data["source"] == "local" and data["customer_id"] == "buyer"
        assert not data["clarification_questions"]
        assert [(item["product_name"], item["quantity"]) for item in data["resolved_items"]] == list(
            zip(names, ["2", "4", "2", "10"]))
        assert [check["status"] for check in data["number_checks"]] == ["verified"] * 4


def test_console_purchase(settings):
    from fastapi.testclient import TestClient
    from app.main import create_app
    with TestClient(create_app(settings)) as api:
        body = {"text": "Make a bill for tanay with 4x ps5 3x xbox 2x nintendo 12x steam deck"}
        data = api.post("/api/v1/ai/extract", json=body).json()
        api.post("/api/v1/customers", json={"customer_id":"test", "name":"Tanay"}).raise_for_status()
        for name in ("PS5", "Xbox", "Nintendo", "Steam Deck"):
            api.post("/api/v1/products", json=dict(product_id=name, name=name, unit="piece",
                                                  default_price="10", gst_rate="0")).raise_for_status()
        resolved = api.post("/api/v1/ai/extract", json=body).json()
        assert resolved["customer_id"] == "test" and not resolved["clarification_questions"]
        assert [i["quantity"] for i in resolved["resolved_items"]] == ["4", "3", "2", "12"]
        assert data["source"] == "local" and data["customer_id"] is None
        assert data["clarification_questions"]
        assert [(i["product_name"], i["quantity"]) for i in data["resolved_items"]] == [
            ("ps5", "4"), ("xbox", "3"), ("nintendo", "2"), ("steam deck", "12")]


def test_variable_product_lists(settings):
    from fastapi.testclient import TestClient
    from app.main import create_app
    from app.ai.local_extraction import local_extract
    from app.ai.intent import Message
    with TestClient(create_app(settings)) as api:
        for text, buyer, names, quantities in [
            ("Make a bill for Jay with items 4x ps5 3x xbox 3x steam deck 1x switch 2",
             "Jay", ["ps5", "xbox", "steam deck", "switch 2"], ["4", "3", "3", "1"]),
            ("Mina Shah invoice: 7× Model 4, 2X Tea and 5x Blue Box",
             "Mina Shah", ["Model 4", "Tea", "Blue Box"], ["7", "2", "5"]),
            ("Please create an invoice for Ali with 6 x A12; 9x pens",
             "Ali", ["A12", "pens"], ["6", "9"]),
        ]:
            result = api.post("/api/v1/ai/extract", json={"text": text}).json()
            assert result["extracted"]["customer_name"] == buyer
            assert [i["product_name"] for i in result["resolved_items"]] == names
            assert [i["quantity"] for i in result["resolved_items"]] == quantities
            assert all(i["unit_price"] is None for i in result["resolved_items"])
            assert all(x["status"] == "verified" for x in result["number_checks"])
        for tail in ("2x tea paid 300", "2x tea 3x", "0x tea", "2x tea at 100", "2x tea 3.5x milk"):
            assert local_extract(Message(text="Bill for Mina with " + tail), api.app.state.catalogue) is None
