"""Demo invoice review. Each revision stores its own tax and price snapshot."""
from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import APIRouter, Body, HTTPException, Request
from pydantic import Field

from app.repositories.interfaces import DraftConflictError
from app.schemas.models import BillingLine, DraftState, InvoiceDraft, Model, SupplyType, Text, Totals

router = APIRouter(prefix="/api/v1/invoices/draft", tags=["Invoice drafts"])
Revision = Annotated[int, Field(strict=True, ge=1)]
PAISE = Decimal("0.01")


class Line(Model):
    product_id: Text
    quantity: Decimal | None = Field(default=None, gt=0, max_digits=12, decimal_places=4)
    unit_price: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=2)


class DraftInput(Model):
    customer_id: Text | None = None
    supply_type: SupplyType | None = None
    items: list[Line] = Field(default_factory=list, max_length=100)


class Correction(DraftInput):
    expected_revision: Revision


class Decision(Model):
    expected_revision: Revision


def currency(value):
    return value.quantize(PAISE, rounding=ROUND_HALF_UP)


def calculate(draft):
    for line in draft.items:
        line.taxable = currency(line.quantity * line.unit_price)
        tax = line.taxable * line.gst_rate / 100
        if draft.supply_type == SupplyType.INTRA_STATE:
            line.cgst = line.sgst = currency(tax / 2)
            line.igst = Decimal("0.00")
        else:
            line.cgst = line.sgst = Decimal("0.00")
            line.igst = currency(tax)
        line.total = line.taxable + line.cgst + line.sgst + line.igst

    subtotal = sum(line.taxable for line in draft.items)
    cgst = sum(line.cgst for line in draft.items)
    sgst = sum(line.sgst for line in draft.items)
    igst = sum(line.igst for line in draft.items)
    total_tax = cgst + sgst + igst
    draft.totals = Totals(subtotal=subtotal, cgst=cgst, sgst=sgst, igst=igst,
                          total_tax=total_tax, grand_total=subtotal + total_tax)
    draft.state = DraftState.PENDING_CONFIRMATION


def build(data, catalogue, previous=None):
    draft = InvoiceDraft()
    if previous:
        draft.draft_id = previous.draft_id
        draft.revision = previous.revision + 1
        draft.customer_id = previous.customer_id
        draft.supply_type = previous.supply_type
        draft.items = previous.items
    for field in ("customer_id", "supply_type"):
        if field in data.model_fields_set:
            setattr(draft, field, getattr(data, field))
        if getattr(draft, field) is None:
            draft.missing_fields.append(field)
    if draft.customer_id and not catalogue.get_customer(draft.customer_id):
        raise HTTPException(422, "Unknown customer ID")
    if "items" in data.model_fields_set:
        draft.items = []
        for index, item in enumerate(data.items):
            product = catalogue.get_product(item.product_id)
            if not product:
                raise HTTPException(422, f"Unknown product at item {index + 1}")
            price = item.unit_price
            source = "explicit" if price is not None else None
            if "unit_price" not in item.model_fields_set and product.default_price is not None:
                price = product.default_price
                source = "catalogue"
            draft.items.append(BillingLine(product_id=product.product_id, product_name=product.name,
                                           quantity=item.quantity, unit=product.unit, unit_price=price,
                                           price_source=source, gst_rate=product.gst_rate, hsn=product.hsn))
    if not draft.items:
        draft.missing_fields.append("items")
    for index, line in enumerate(draft.items):
        for field in ("quantity", "unit_price", "gst_rate"):
            if getattr(line, field) is None:
                draft.missing_fields.append(f"items.{index}.{field}")
    if not draft.missing_fields:
        calculate(draft)
    return draft


def read(request, draft_id):
    draft = request.app.state.drafts.get(draft_id)
    if draft is None:
        raise HTTPException(404, "Draft not found")
    return draft


def replace(request, draft, revision):
    try:
        return request.app.state.drafts.replace(draft, revision)
    except DraftConflictError:
        raise HTTPException(409, "Draft changed. Retrieve the latest revision.") from None


EXAMPLE = {"customer_id": "customer-sharma", "supply_type": "INTRA_STATE",
           "items": [{"product_id": "product-georgette", "quantity": "50", "unit_price": "180"}]}


@router.post("", status_code=201, summary="Create a demonstration draft")
def create_draft(request: Request, data: DraftInput = Body(openapi_examples={
        "complete": {"summary": "50 metres at ₹180", "value": EXAMPLE},
        "incomplete": {"summary": "Ask for the quantity and rate", "value": {
            **EXAMPLE, "items": [{"product_id": "product-georgette", "unit_price": None}]}}})) -> InvoiceDraft:
    """Omit unit_price to use the catalogue. Send null to keep the price unresolved."""
    return request.app.state.drafts.create(build(data, request.app.state.catalogue))


@router.get("/{draft_id}")
def get_draft(draft_id: UUID, request: Request) -> InvoiceDraft:
    return read(request, draft_id)


@router.patch("/{draft_id}", summary="Correct a draft and recalculate")
def correct_draft(draft_id: UUID, request: Request, data: Correction = Body(examples=[{
        "expected_revision": 1, "items": [{"product_id": "product-georgette",
                                           "quantity": "40", "unit_price": "160"}]}])) -> InvoiceDraft:
    """Include all desired lines when replacing items. Omitted top-level fields are retained."""
    draft = read(request, draft_id)
    if draft.state in (DraftState.CONFIRMED, DraftState.CANCELLED) or draft.revision != data.expected_revision:
        raise HTTPException(409, "Draft closed or stale revision")
    if data.model_fields_set == {"expected_revision"}:
        raise HTTPException(422, "Provide a correction")
    return replace(request, build(data, request.app.state.catalogue, draft), data.expected_revision)


def decide(request, draft_id, revision, target):
    draft = read(request, draft_id)
    if draft.state == target and draft.revision == revision + 1:
        return draft
    if draft.revision != revision or draft.state in (DraftState.CONFIRMED, DraftState.CANCELLED):
        raise HTTPException(409, "Draft closed or stale revision")
    if target == DraftState.CONFIRMED:
        if draft.state != DraftState.PENDING_CONFIRMATION:
            raise HTTPException(409, "Complete the draft before confirming")
        draft.invoice_id = uuid4()
        draft.invoice_number = f"DEMO-{draft.invoice_id.hex.upper()}"
        draft.invoice_date = datetime.now(timezone(timedelta(hours=5, minutes=30))).date()
        draft.business_snapshot = request.app.state.catalogue.get_business()
        draft.customer_snapshot = request.app.state.catalogue.get_customer(draft.customer_id)
    draft.state = target
    draft.revision += 1
    try:
        return request.app.state.drafts.replace(draft, revision)
    except DraftConflictError:
        winner = read(request, draft_id)
        if winner.state == target and winner.revision == revision + 1:
            return winner
        raise HTTPException(409, "Draft changed. Review the latest revision.") from None


@router.post("/{draft_id}/confirm")
def confirm(draft_id: UUID, request: Request, data: Decision = Body(examples=[{"expected_revision": 2}])) -> InvoiceDraft:
    """Explicitly confirm the reviewed revision. Repeat the identical request to retry."""
    return decide(request, draft_id, data.expected_revision, DraftState.CONFIRMED)


@router.post("/{draft_id}/cancel")
def cancel(draft_id: UUID, request: Request, data: Decision = Body(examples=[{"expected_revision": 1}])) -> InvoiceDraft:
    return decide(request, draft_id, data.expected_revision, DraftState.CANCELLED)

