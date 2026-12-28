from fastapi.testclient import TestClient
from app.main import create_app


def test_custom_catalogue_invoice(settings):
    with TestClient(create_app(settings)) as client:
        for resource in ("customers", "products"):
            path = "/api/v1/" + resource
            schema = client.get("/openapi.json").json()["paths"][path]["post"]
            example = schema["requestBody"]["content"]["application/json"]["schema"]["examples"][0]
            assert client.post(path, json=example).status_code == 201
            assert client.post(path, json=example).status_code == 409
            assert client.get(path).json()[-1]["name"] == example["name"]
        response = client.post("/api/v1/invoices/draft", json={
            "customer_id":"customer-hriday", "supply_type":"INTRA_STATE",
            "items":[{"product_id":"product-beattles","quantity":"440"}]})
        assert response.status_code == 201
        assert response.json()["totals"]["grand_total"] == "83160.00"
        assert response.json()["items"][0]["price_source"] == "catalogue"

