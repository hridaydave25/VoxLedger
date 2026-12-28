from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from app.main import create_app

URL = "/api/v1/invoices/draft"
LINE = dict(product_id="product-georgette", quantity="50", unit_price="180")
BODY = dict(customer_id="customer-sharma", supply_type="INTRA_STATE", items=[LINE])


@pytest.fixture
def api(settings):
    with TestClient(create_app(settings)) as client:
        yield client


def test_review_correct_and_confirm(api):
    response = api.post(URL, json=BODY)
    assert response.status_code == 201
    data = response.json()
    path = URL + "/" + data["draft_id"]
    assert data["totals"] == dict(subtotal="9000.00", cgst="225.00", sgst="225.00",
                                  igst="0.00", total_tax="450.00", grand_total="9450.00")
    assert data["invoice_id"] is None
    old = {"expected_revision": 1}
    patch = dict(**old, items=[dict(LINE, quantity="40", unit_price="160")])
    updated = api.patch(path, json=patch).json()
    assert updated["totals"]["grand_total"] == "6720.00"
    assert updated["revision"] == 2
    assert api.patch(path, json=patch).status_code == 409
    assert api.post(path+"/confirm", json=old).status_code == 409
    assert api.get(path).json() == updated

    def confirm(_):
        response = api.post(path+"/confirm", json={"expected_revision": 2})
        assert response.status_code == 200
        return response.json()

    with ThreadPoolExecutor(max_workers=5) as pool:
        invoices = list(pool.map(confirm, range(10)))
    assert all(invoice == invoices[0] for invoice in invoices)
    assert invoices[0]["invoice_number"] and invoices[0]["invoice_id"]
    assert invoices[0]["state"] == "CONFIRMED"
    assert api.post(path+"/cancel", json={"expected_revision": 3}).status_code == 409
    assert api.patch(path, json=dict(patch, expected_revision=3)).status_code == 409


def test_incomplete_and_cancel(api):
    data = api.post(URL, json={"items":[dict(LINE, unit_price=None)]}).json()
    path = URL + "/" + data["draft_id"]
    assert data["state"] == "INCOMPLETE" and data["totals"] is None
    assert "items.0.unit_price" in data["missing_fields"]
    assert api.post(path+"/confirm", json={"expected_revision":1}).status_code == 409
    updated = api.patch(path, json=dict(BODY, expected_revision=1)).json()
    assert updated["state"] == "PENDING_CONFIRMATION"
    cancelled = api.post(path+"/cancel", json={"expected_revision":2}).json()
    assert cancelled["state"] == "CANCELLED" and cancelled["invoice_id"] is None
    assert api.post(path+"/confirm", json={"expected_revision":3}).status_code == 409


def test_multiline_interstate_and_default(api):
    data = api.post(URL, json=dict(BODY, supply_type="INTER_STATE", items=[
        dict(product_id="product-cotton", quantity="2.5"), dict(LINE, quantity="1", unit_price="0.10")])).json()
    assert data["items"][0]["price_source"] == "catalogue"
    assert data["totals"]["igst"] == "18.76"
    assert data["totals"]["grand_total"] == "393.86"
    assert Decimal(data["totals"]["cgst"]) == Decimal(data["totals"]["sgst"]) == 0


@pytest.mark.parametrize("field,value", [
    ("quantity", 0), ("quantity", -1), ("quantity","NaN"), ("unit_price","Infinity"),
    ("unit_price","-1"), ("unit_price","0.001"), ("product_id","missing"), ("gst_rate",0)
])
def test_invalid_line(api,field,value):
    assert api.post(URL, json=dict(BODY, items=[dict(LINE, **{field:value})])).status_code == 422

