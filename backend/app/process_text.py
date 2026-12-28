"""One message per request. Only explicit commands can close a draft."""
import re
import unicodedata
from decimal import Decimal
from uuid import UUID

from fastapi import HTTPException, Request
from pydantic import Field, ValidationError

from app.ai.extraction import matches
from app.ai.intent import Message, Prediction, local_intent, route
from app.billing import Correction, Decision, cancel, confirm, correct_draft, read
from app.schemas.models import DraftState, Intent, Model, SupplyType, Text


class TextRequest(Model):
    text: Text = Field(max_length=2000)
    draft_id: UUID | None = None
    expected_revision: int | None = Field(default=None, strict=True, ge=1)
    supply_type: SupplyType | None = None
    selected_intent: Intent | None = None

    model_config = {"extra": "forbid", "json_schema_extra": {"examples": [
        {"text": "Patel માટે invoice cotton 4m और silk 3m", "supply_type": "INTRA_STATE"}
    ]}}


def clarify(question, draft=None, **details):
    return dict(status="clarify", executed=False, clarification_questions=[question],
                draft=draft, **details)


def change_line(request, draft, text):
    if draft is None:
        return clarify("Select a draft and revision to edit.")
    value = " ".join(unicodedata.normalize("NFC", text).casefold().split()).rstrip("!.।")
    match = re.fullmatch(
        r"(?:(?:item|line) ([1-9]\d{0,2}) |(.+?) )?"
        r"(?:(rate|price|भाव|ભાવ|रेट|qty|quantity|मात्रा|જથ્થો) )?"
        r"(\d+(?:\.\d+)?) (?:nahi|nahin|નહીં|नहीं) (\d+(?:\.\d+)?)"
        r"(?: che| છે| है| karo| કરો| करो| kar do)?", value)
    if not match:
        return clarify("Specify the item, field and old and new values in digits.", draft)
    index, name, field, old, new = match.groups()
    if name in {"rate", "price", "भाव", "ભાવ", "रेट", "qty", "quantity", "मात्रा", "જથ્થો"} and not field:
        field, name = name, None
    if not field and not name:
        return clarify("Specify quantity or rate.", draft)
    rate = field in {"rate", "price", "भाव", "ભાવ", "रेट"}
    candidates = list(enumerate(draft.items, 1))
    if index:
        candidates = [(i, line) for i, line in candidates if i == int(index)]
    elif name:
        products = matches(name, request.app.state.catalogue.list_products())
        if len(products) != 1:
            return clarify("Specify a unique product or line number.", draft)
        candidates = [(i, line) for i, line in candidates if line.product_id == products[0].product_id]
    hits = [i for i, line in candidates if (line.unit_price if rate else line.quantity) == Decimal(old)]
    if len(hits) != 1:
        return clarify("Check the old value and specify one matching line number.", draft)
    lines = []
    for i, line in enumerate(draft.items, 1):
        item = dict(product_id=line.product_id, quantity=line.quantity)
        if line.price_source != "catalogue":
            item["unit_price"] = line.unit_price
        if i == hits[0]:
            item["unit_price" if rate else "quantity"] = new
        lines.append(item)
    try:
        change = Correction(expected_revision=draft.revision, items=lines)
    except ValidationError:
        return clarify("Check the quantity and rate precision and enter valid digits.", draft)
    return reply(correct_draft(draft.draft_id, request, change), Intent.EDIT_DRAFT)


def reply(draft, intent):
    result = dict(status=draft.state.value, intent=intent, executed=True, draft=draft)
    if draft.state == DraftState.CONFIRMED:
        result["pdf_url"] = f"/api/v1/invoices/{draft.invoice_id}/pdf"
    return result


def process_message(data: TextRequest, request: Request, extract_text, draft_from_result):
    if (data.draft_id is None) != (data.expected_revision is None):
        raise HTTPException(422, "Supply draft_id and expected_revision together")
    draft = read(request, data.draft_id) if data.draft_id else None
    message = Message(text=data.text, active_draft=draft is not None)
    action = local_intent(message)
    if data.selected_intent and action and data.selected_intent != action:
        return clarify("The selected action differs from the text. Restate one request.")
    if action in (Intent.CONFIRM_DRAFT, Intent.CANCEL_DRAFT):
        if not draft:
            return clarify("Select the draft and reviewed revision.")
        decision = Decision(expected_revision=data.expected_revision)
        handler = confirm if action == Intent.CONFIRM_DRAFT else cancel
        return reply(handler(draft.draft_id, request, decision), action)
    if draft and (draft.revision != data.expected_revision or draft.state in (DraftState.CONFIRMED, DraftState.CANCELLED)):
        raise HTTPException(409, "Draft closed or stale revision")
    if action == Intent.EDIT_DRAFT or (draft and re.search(r"\b(?:nahi|nahin|नहीं|નહીં)\s+\d", data.text, re.I)):
        return change_line(request, draft, data.text)
    if action and action != Intent.CREATE_INVOICE:
        return route(Prediction(intent=action, intents=[action], source="local"))
    selection = Intent.CREATE_INVOICE if data.selected_intent == Intent.CREATE_INVOICE else None
    result = extract_text(message, request, selection)
    if result.get("status") == "choose_action":
        options = [o["intent"] for o in result["choices"]]
        if data.selected_intent is None or data.selected_intent not in options:
            return result
        if data.selected_intent != Intent.CREATE_INVOICE:
            return route(Prediction(intent=data.selected_intent, intents=[data.selected_intent], source=result["source"]))
        return clarify("Send the invoice details alone to review the selected action.")
    intents = result.get("intents", [])
    if selection and selection not in intents and not result.get("extracted"):
        return clarify("Please specify the invoice request.")
    if intents and intents[0] in {Intent.CONFIRM_DRAFT, Intent.CANCEL_DRAFT, Intent.EDIT_DRAFT} and not result.get("extracted"):
        return clarify("Review the draft and send an explicit edit, confirm or cancel command.", draft)
    if intents and intents[0] != Intent.CREATE_INVOICE and not result.get("extracted"):
        return route(Prediction(intent=intents[0], intents=intents, source=result["source"]))
    if draft:
        return clarify("Review the current draft or start a separate invoice.", draft)
    questions = list(result.get("clarification_questions", []))
    if result.get("confirmation_required") and not questions:
        questions.append("Verify the flagged quantities and rates.")
    if not data.supply_type:
        questions.append("Choose INTRA_STATE or INTER_STATE.")
    if questions or result.get("confirmation_required"):
        return dict(status="clarify", executed=False, clarification_questions=questions, review=result)
    if not result.get("customer_id") or not result.get("resolved_items"):
        return clarify("Specify the customer and invoice items.", review=result)
    return reply(draft_from_result(request, data.supply_type, result), Intent.CREATE_INVOICE)
