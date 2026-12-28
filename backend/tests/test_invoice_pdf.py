from decimal import Decimal
from io import BytesIO
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from pypdf import PdfReader

from app.main import create_app
from app.invoice_pdf import amount_words, render_invoice

BASE = "/api/v1/invoices/draft"
BODY = {"customer_id": "customer-sharma", "supply_type": "INTRA_STATE",
        "items": [{"product_id": "product-georgette", "quantity": "50", "unit_price": "180"}]}


@pytest.fixture
def api(settings):
    with TestClient(create_app(settings)) as client:
        yield client


def confirmed(api, body=BODY):
    created = api.post(BASE, json=body)
    assert created.status_code == 201
    draft = created.json()
    result = api.post(f"{BASE}/{draft['draft_id']}/confirm", json={"expected_revision": draft["revision"]})
    assert result.status_code == 200
    return result.json()


def pdf(api, invoice):
    return api.get(f"/api/v1/invoices/{invoice['invoice_id']}/pdf")


def test_download_snapshot_and_retries(api):
    invoice = confirmed(api)
    response = pdf(api, invoice)
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/pdf"
    assert response.headers["content-disposition"] == f'attachment; filename="{invoice["invoice_number"]}.pdf"'
    assert response.content.startswith(b"%PDF-")
    reader = PdfReader(BytesIO(response.content))
    assert len(reader.pages) == 1
    text = reader.pages[0].extract_text()
    for expected in ("DEMONSTRATION INVOICE", invoice["invoice_number"], invoice["invoice_date"],
                     "Sharma Fabrics", "GSTIN: Not provided", "HSN: Not provided", "9000.00", "225.00",
                     "9450.00", "Rupees Nine Thousand Four Hundred Fifty Only", "Authorized signatory"):
        assert expected in text
    # Later catalogue edits and returned-copy mutations cannot change an invoice.
    api.app.state.catalogue._catalogue.customers[0].name = "Changed name"
    api.app.state.catalogue._catalogue.products[0].default_price = Decimal("999")
    api.app.state.catalogue._catalogue.business.name = "Changed seller"
    detached = api.app.state.drafts.get_invoice(uuid_from(invoice["invoice_id"]))
    detached.customer_snapshot.name = "Tampered"
    assert pdf(api, invoice).content == response.content
    retry = api.post(f"{BASE}/{invoice['draft_id']}/confirm", json={"expected_revision": 1})
    assert retry.json() == invoice
    assert float(reader.pages[0].mediabox.width) == pytest.approx(595.276, abs=.01)


def uuid_from(value):
    from uuid import UUID
    return UUID(value)


def test_pdf_rejects_unconfirmed_cancelled_and_unknown(api):
    draft = api.post(BASE, json=BODY).json()
    assert api.get(f"/api/v1/invoices/{draft['draft_id']}/pdf").status_code == 404
    snapshot = api.app.state.drafts.get(uuid_from(draft["draft_id"]))
    with pytest.raises(ValueError):
        render_invoice(snapshot)
    api.post(f"{BASE}/{draft['draft_id']}/cancel", json={"expected_revision": 1})
    assert api.get(f"/api/v1/invoices/{draft['draft_id']}/pdf").status_code == 404
    assert api.get(f"/api/v1/invoices/{uuid4()}/pdf").status_code == 404


def test_multipage_and_interstate(api):
    invoice = confirmed(api, {**BODY, "supply_type": "INTER_STATE", "items": BODY["items"] * 100})
    response = pdf(api, invoice)
    assert response.status_code == 200
    pages = PdfReader(BytesIO(response.content)).pages
    assert len(pages) > 2
    text = "\n".join(page.extract_text() for page in pages)
    assert text.count("HSN: Not provided") == 100
    assert "945000.00" in text and "45000.00" in text
    for index, page in enumerate(pages, 1):
        assert f"Page {index}" in page.extract_text()
    assert all("Product / HSN" in p.extract_text() for p in pages[:-1])


def test_corrected_amounts_and_safe_markup(api):
    api.post("/api/v1/customers", json={"customer_id": "custom", "name": "A & B <shop>"})
    draft = api.post(BASE, json={**BODY, "customer_id": "custom"}).json()
    path = f"{BASE}/{draft['draft_id']}"
    api.patch(path, json={"expected_revision": 1, "items": [{**BODY["items"][0], "quantity": "40", "unit_price": "160"}]})
    invoice = api.post(path + "/confirm", json={"expected_revision": 2}).json()
    text = PdfReader(BytesIO(pdf(api, invoice).content)).pages[0].extract_text()
    assert "6720.00" in text and "9450.00" not in text
    assert "A & B <shop>" in text


@pytest.mark.parametrize("amount,expected", [("0.00", "Rupees Zero Only"),
    ("1.01", "Rupees One and One Paise Only"),
    ("12345678.90", "Rupees One Crore Twenty Three Lakh Forty Five Thousand Six Hundred Seventy Eight and Ninety Paise Only")])
def test_amount_in_words(amount, expected):
    assert amount_words(Decimal(amount)) == expected


def test_unsupported_script_is_explicit(api):
    api.post("/api/v1/customers", json={"customer_id": "native", "name": "પટેલ"})
    invoice = confirmed(api, {**BODY, "customer_id": "native"})
    result = pdf(api, invoice)
    assert result.status_code == 422
    assert "Native-script" in result.json()["detail"]


def test_openapi_download_media(api):
    schema = api.get("/openapi.json").json()
    response = schema["paths"]["/api/v1/invoices/{invoice_id}/pdf"]["get"]["responses"]["200"]
    assert set(response["content"]) == {"application/pdf"}


def test_catalogue_hsn_and_rounding_are_preserved(api):
    response = api.post('/api/v1/products', json={"product_id": "tiny", "name": "Sample item",
        "unit": "piece", "default_price": "0.10", "gst_rate": "5", "hsn": "DEMO-HSN"})
    assert response.status_code == 201
    invoice = confirmed(api, {**BODY, "items": [{"product_id": "tiny", "quantity": "1"}]})
    assert invoice['items'][0]['hsn'] == 'DEMO-HSN'
    assert invoice['totals']['grand_total'] == '0.10'
    text = PdfReader(BytesIO(pdf(api, invoice).content)).pages[0].extract_text()
    assert 'HSN: DEMO-HSN' in text and 'Rupees Zero and Ten Paise Only' in text
