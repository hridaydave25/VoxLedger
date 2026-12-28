from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from typing import Literal
from app.ai.extraction import extract
from app.ai.corrections import Correction, suggest
from app.ai.intent import Message, classify, route
from app.process_text import TextRequest, process_message
from app.ai.provider import provider_for

from app.core.config import Settings
from app.billing import router, DraftInput, create_draft, Line
from app.schemas.models import InvoiceDraft, SupplyType
from pydantic import ValidationError
from app.invoice_pdf import router as pdf_router
from app.repositories.mock import InMemoryDraftRepository, JsonCatalogueRepository
from app.schemas.models import HealthResponse, Customer, Product
from fastapi import Body
from pydantic import Field
from decimal import Decimal


class PricedProduct(Product):
    default_price: Decimal = Field(ge=0, max_digits=12, decimal_places=2)
    gst_rate: Decimal = Field(ge=0, le=100, decimal_places=2)


def create_app(settings: Settings | None = None) -> FastAPI:
    config = settings if settings is not None else Settings()

    @asynccontextmanager
    async def lifespan(application: FastAPI):
        application.state.catalogue = JsonCatalogueRepository(config.catalogue_path)
        application.state.drafts = InMemoryDraftRepository()
        yield

    application = FastAPI(title=config.app_name, version="0.1.0", lifespan=lifespan)

    @application.get("/health", response_model=HealthResponse, tags=["health"])
    def health() -> HealthResponse:
        return HealthResponse(service=config.app_name)

    provider = provider_for(config, config.llm_provider or "local")

    @application.get("/api/v1/customers", tags=["Catalogue"])
    def customers(request: Request) -> list[Customer]:
        return request.app.state.catalogue.list_customers()

    @application.post("/api/v1/customers", tags=["Catalogue"], status_code=201)
    def add_customer(request: Request, customer: Customer = Body(examples=[
            {"customer_id": "customer-hriday", "name": "Hriday"}])) -> Customer:
        """Add a demo customer for this server session."""
        try:
            request.app.state.catalogue.add_customer(customer)
        except ValueError as error:
            raise HTTPException(409, str(error)) from None
        return customer

    @application.get("/api/v1/products", tags=["Catalogue"])
    def products(request: Request) -> list[Product]:
        return request.app.state.catalogue.list_products()

    @application.post("/api/v1/products", tags=["Catalogue"], status_code=201)
    def add_product(request: Request, product: PricedProduct = Body(examples=[
            {"product_id": "product-beattles", "name": "Beattles", "unit": "piece",
             "default_price": "180.00", "gst_rate": "5"}])) -> Product:
        """Add a demo product for this session. Supply a tax-exclusive rate and demo GST percentage."""
        try:
            request.app.state.catalogue.add_product(product)
        except ValueError as error:
            raise HTTPException(409, str(error)) from None
        return product

    @application.post("/api/v1/ai/number-feedback", tags=["AI"])
    def number_feedback(correction: Correction, request: Request):
        return suggest(request.app.state.catalogue.get_business().business_id, correction)

    @application.post("/api/v1/ai/extract", tags=["AI"])
    def extract_text(message: Message, request: Request, selected_intent: Literal["CREATE_INVOICE"] | None = None):
        try:
            return extract(message, provider, request.app.state.catalogue, selected_intent=selected_intent)
        except RuntimeError:
            if provider is None:
                raise HTTPException(503, "Local parsing was inconclusive. LLM fallback is disabled or missing a key.") from None
            status = provider.last.get("status") if hasattr(provider, "last") else None
            if status == 429:
                raise HTTPException(503, "LLM quota or rate limit reached. Retry later.") from None
            if status in (401, 403):
                raise HTTPException(502, "Check the configured LLM credentials and access.") from None
            raise HTTPException(502, "LLM request failed or returned invalid invoice data. Retry or enter items manually.") from None

    @application.post("/api/v1/ai/classify", tags=["AI"])
    def classify_text(message: Message):
        return route(classify(message, provider))

    @application.post("/api/v1/invoices/draft/from-message", status_code=201, tags=["Invoice drafts"])
    def draft_from_message(request: Request, supply_type: SupplyType, message: Message = Body(examples=[{
        "text": "Make a bill for customer name Athrav issne 2x pringles 4x dairy milk 2x books 10x pen lia hai"
    }])) -> InvoiceDraft:
        """Choose supply type, review the returned totals, then confirm using draft_id and revision."""
        if message.active_draft:
            raise HTTPException(422, "Review the active draft first")
        result = extract_text(message, request, None)
        return draft_from_result(request, supply_type, result)

    @application.post("/api/v1/process-text", tags=["Billing conversation"])
    def process_text(data: TextRequest, request: Request):
        """Send a billing note or an explicit command for the reviewed draft revision."""
        return process_message(data, request, extract_text, draft_from_result)

    def draft_from_result(request, supply_type, result):
        items = result.get("resolved_items", [])
        if (result.get("extracted", {}).get("intent") != "CREATE_INVOICE"
                or not result.get("customer_id") or not items or result.get("confirmation_required")
                or result.get("clarification_questions")
                or any(not item["product_id"] or item["quantity"] is None or item["unit_price"] is None
                       for item in items)):
            raise HTTPException(422, result.get("clarification_questions") or
                                result.get("clarification") or "Clarify the customer, products and amounts")
        try:
            data = DraftInput(customer_id=result["customer_id"], supply_type=supply_type,
                              items=[Line(product_id=item["product_id"], quantity=item["quantity"],
                                          unit_price=raw["unit_price"]) if raw["unit_price"] is not None
                                     else Line(product_id=item["product_id"], quantity=item["quantity"])
                                     for item, raw in zip(items, result["extracted"]["items"], strict=True)])
        except ValidationError as exc:
            raise HTTPException(422, exc.errors(include_input=False, include_context=False)) from None
        return create_draft(request, data)

    application.include_router(router)
    application.include_router(pdf_router)
    return application


app = create_app()
