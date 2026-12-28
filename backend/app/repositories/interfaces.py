from typing import Protocol
from uuid import UUID

from app.schemas.models import BusinessProfile, Customer, InvoiceDraft, Product


class CatalogueRepository(Protocol):
    def get_business(self) -> BusinessProfile: ...

    def get_customer(self, customer_id: str) -> Customer | None: ...

    def list_customers(self) -> list[Customer]: ...

    def get_product(self, product_id: str) -> Product | None: ...

    def list_products(self) -> list[Product]: ...


class DraftRepository(Protocol):
    def get_invoice(self, invoice_id: UUID) -> InvoiceDraft | None: ...

    def create(self, draft: InvoiceDraft) -> InvoiceDraft: ...

    def get(self, draft_id: UUID) -> InvoiceDraft | None: ...

    def replace(self, draft: InvoiceDraft, expected_revision: int) -> InvoiceDraft: ...


class DraftConflictError(ValueError):
    """Duplicate draft or stale revision."""


class DraftNotFoundError(KeyError):
    """The requested draft does not exist."""
