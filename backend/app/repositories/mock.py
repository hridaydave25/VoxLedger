from pathlib import Path
from threading import RLock
from uuid import UUID

from app.repositories.interfaces import DraftConflictError, DraftNotFoundError
from app.schemas.models import BusinessProfile, Catalogue, Customer, InvoiceDraft, Product


class JsonCatalogueRepository:
    """Loads and validates a demonstration snapshot once per instance."""

    def __init__(self, path: Path) -> None:
        self._catalogue = Catalogue.model_validate_json(path.read_text(encoding="utf-8"))
        self._lock = RLock()

    def add_customer(self, customer: Customer):
        with self._lock:
            if self.get_customer(customer.customer_id):
                raise ValueError("Customer ID already exists")
            self._catalogue.customers.append(customer.model_copy(deep=True))

    def add_product(self, product: Product):
        with self._lock:
            if self.get_product(product.product_id):
                raise ValueError("Product ID already exists")
            self._catalogue.products.append(product.model_copy(deep=True))

    def get_business(self) -> BusinessProfile:
        return self._catalogue.business.model_copy(deep=True)

    def list_customers(self) -> list[Customer]:
        return [customer.model_copy(deep=True) for customer in self._catalogue.customers]

    def get_customer(self, customer_id: str) -> Customer | None:
        return next(
            (customer for customer in self.list_customers() if customer.customer_id == customer_id),
            None,
        )

    def list_products(self) -> list[Product]:
        return [product.model_copy(deep=True) for product in self._catalogue.products]

    def get_product(self, product_id: str) -> Product | None:
        return next(
            (product for product in self.list_products() if product.product_id == product_id),
            None,
        )


class InMemoryDraftRepository:
    """Atomic per-process storage with detached copies and optimistic revisions."""

    def __init__(self) -> None:
        self._drafts: dict[UUID, InvoiceDraft] = {}
        self._lock = RLock()

    def create(self, draft: InvoiceDraft) -> InvoiceDraft:
        validated = InvoiceDraft.model_validate(draft.model_dump())
        with self._lock:
            if validated.draft_id in self._drafts:
                raise DraftConflictError("Draft already exists")
            if validated.revision != 1:
                raise DraftConflictError("New drafts must start at revision 1")
            self._drafts[validated.draft_id] = validated.model_copy(deep=True)
            return validated

    def get(self, draft_id: UUID) -> InvoiceDraft | None:
        with self._lock:
            draft = self._drafts.get(draft_id)
            return draft.model_copy(deep=True) if draft else None

    def get_invoice(self, invoice_id: UUID) -> InvoiceDraft | None:
        with self._lock:
            for draft in self._drafts.values():
                if draft.invoice_id == invoice_id and draft.state.value == "CONFIRMED":
                    return draft.model_copy(deep=True)
        return None

    def replace(self, draft: InvoiceDraft, expected_revision: int) -> InvoiceDraft:
        validated = InvoiceDraft.model_validate(draft.model_dump())
        with self._lock:
            current = self._drafts.get(validated.draft_id)
            if current is None:
                raise DraftNotFoundError(validated.draft_id)
            if current.revision != expected_revision:
                raise DraftConflictError("Draft revision has changed")
            if current.state.value in ("CONFIRMED", "CANCELLED"):
                raise DraftConflictError("Draft is closed")
            if validated.revision != expected_revision + 1:
                raise DraftConflictError("Replacement must increment revision by one")
            self._drafts[validated.draft_id] = validated.model_copy(deep=True)
            return validated
