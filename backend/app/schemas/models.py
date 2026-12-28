from datetime import date
from decimal import Decimal
from enum import StrEnum
from typing import Annotated, Literal
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator


Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
Quantity = Annotated[Decimal, Field(gt=0, allow_inf_nan=False)]
Money = Annotated[Decimal, Field(ge=0, allow_inf_nan=False)]
TaxRate = Annotated[Decimal, Field(ge=0, le=100, allow_inf_nan=False)]


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", validate_assignment=True)


class Intent(StrEnum):
    CREATE_INVOICE = "CREATE_INVOICE"
    RECORD_PAYMENT = "RECORD_PAYMENT"
    CHECK_BALANCE = "CHECK_BALANCE"
    LIST_OUTSTANDING = "LIST_OUTSTANDING"
    SALES_SUMMARY = "SALES_SUMMARY"
    EDIT_DRAFT = "EDIT_DRAFT"
    CONFIRM_DRAFT = "CONFIRM_DRAFT"
    CANCEL_DRAFT = "CANCEL_DRAFT"
    GREETING = "GREETING"
    UNKNOWN = "UNKNOWN"


class DraftState(StrEnum):
    INCOMPLETE = "INCOMPLETE"
    PENDING_CONFIRMATION = "PENDING_CONFIRMATION"
    CONFIRMED = "CONFIRMED"
    CANCELLED = "CANCELLED"


class SupplyType(StrEnum):
    INTRA_STATE = "INTRA_STATE"
    INTER_STATE = "INTER_STATE"


class BusinessProfile(Model):
    business_id: Text
    name: Text
    address: Text
    gstin: Text | None = None


class Customer(Model):
    customer_id: Text
    name: Text
    address: Text | None = None
    gstin: Text | None = None
    aliases: list[Text] = Field(default_factory=list)


class Product(Model):
    product_id: Text
    name: Text
    unit: Text
    default_price: Money | None = None
    hsn: Text | None = None
    gst_rate: TaxRate | None = None
    aliases: list[Text] = Field(default_factory=list)


class Catalogue(Model):
    demonstration: Literal[True]
    notice: Text
    business: BusinessProfile
    customers: list[Customer]
    products: list[Product]

    @model_validator(mode="after")
    def unique_record_ids(self) -> "Catalogue":
        for records, id_field in (
            (self.customers, "customer_id"),
            (self.products, "product_id"),
        ):
            ids = [getattr(record, id_field) for record in records]
            if len(ids) != len(set(ids)):
                raise ValueError(f"Duplicate {id_field}")
        return self


class ExtractedItem(Model):
    product_name: Text | None = None
    quantity: Quantity | None = None
    unit: Text | None = None
    unit_price: Money | None = None


class ExtractionResult(Model):
    intent: Intent
    customer_name: Text | None = None
    items: list[ExtractedItem] = Field(default_factory=list)
    missing_fields: list[Text] = Field(default_factory=list)
    ambiguities: list[Text] = Field(default_factory=list)


class BillingLine(ExtractedItem):
    model_config = ConfigDict(from_attributes=True)
    product_id: Text | None = None
    hsn: Text | None = None
    gst_rate: TaxRate | None = None
    price_source: Literal["explicit", "catalogue"] | None = None
    taxable: Money | None = None
    cgst: Money | None = None
    sgst: Money | None = None
    igst: Money | None = None
    total: Money | None = None


class Totals(Model):
    subtotal: Money
    cgst: Money
    sgst: Money
    igst: Money
    total_tax: Money
    grand_total: Money


class InvoiceDraft(Model):
    """A revision includes the reviewed catalogue snapshot and calculated totals."""

    draft_id: UUID = Field(default_factory=uuid4)
    revision: Annotated[int, Field(strict=True, ge=1)] = 1
    state: DraftState = DraftState.INCOMPLETE
    customer_id: Text | None = None
    items: list[BillingLine] = Field(default_factory=list)
    supply_type: SupplyType | None = None
    totals: Totals | None = None
    invoice_id: UUID | None = None
    invoice_number: str | None = None
    invoice_date: date | None = None
    business_snapshot: BusinessProfile | None = None
    customer_snapshot: Customer | None = None
    demonstration: Literal[True] = True
    missing_fields: list[Text] = Field(default_factory=list)
    ambiguities: list[Text] = Field(default_factory=list)


class HealthResponse(Model):
    status: Literal["ok"] = "ok"
    service: str
