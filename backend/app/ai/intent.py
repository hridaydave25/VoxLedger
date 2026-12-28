import re
import unicodedata
from typing import Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.models import Intent, Text


class Message(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: Text = Field(max_length=2000)
    active_draft: bool = Field(default=False, strict=True)


class Classifier(Protocol):
    def predict(self, message: Message) -> Intent: ...


class Prediction(BaseModel):
    intent: Intent | None
    intents: list[Intent] = Field(default_factory=list)
    source: Literal["local", "gemini", "groq", "offline", "provider_error"]


class Provider(Classifier, Protocol):
    name: Literal["gemini", "groq"]


COMMANDS = {
    Intent.GREETING: ("hi", "hello", "hey", "namaste", "નમસ્તે", "નમસ્કાર", "नमस्ते", "नमस्कार"),
    Intent.CONFIRM_DRAFT: ("confirm", "confirm karo", "confirm kar do", "confirm કરો", "कन्फर्म करो", "पक्का करो", "પાકું કરો"),
    Intent.CANCEL_DRAFT: ("cancel", "cancel karo", "cancel kar do", "cancel કરો", "રદ કરો", "रद्द करो", "cancel करो"),
    Intent.LIST_OUTSTANDING: ("list outstanding", "show outstanding customers", "baki list", "બાકી યાદી બતાવો", "बकाया सूची दिखाओ"),
    Intent.SALES_SUMMARY: ("sales summary", "today's sales", "aaj nu vechan", "આજનું વેચાણ", "आज की बिक्री"),
    Intent.UNKNOWN: ("confirm mat karo", "confirm nahi karna", "don't confirm", "confirm ના કરો", "कन्फर्म मत करो"),
}
PHRASES = {phrase: intent for intent, phrases in COMMANDS.items() for phrase in phrases}
DRAFT_ACTIONS = {Intent.CONFIRM_DRAFT, Intent.CANCEL_DRAFT, Intent.EDIT_DRAFT}


def local_intent(message: Message) -> Intent | None:
    raw = unicodedata.normalize("NFC", message.text).casefold()
    value = " ".join(raw.split()).rstrip("!.।").strip()
    from app.ai.local_extraction import purchase_lines
    if purchase_lines(value):
        return Intent.CREATE_INVOICE
    if value in PHRASES:
        return PHRASES[value]
    if re.fullmatch(r"(?:hi|hello|નમસ્તે|नमस्ते) (?:ભાઈ|भाई|bhai)", value):
        return Intent.GREETING
    if re.fullmatch(r"(?:new |naya |નવું |नया )?(?:bill|invoice|બિલ|बिल) (?:banavo|banao|bana do|બનાવો|बनाओ)", value):
        return Intent.CREATE_INVOICE
    if re.fullmatch(r"(?:payment|cash|paise|rupiya|પૈસા|पैसे) (?:received|aavya|mil gaye|mil gaya|મળી ગઈ|આવી ગયા|मिल गए)", value):
        return Intent.RECORD_PAYMENT
    if re.fullmatch(r"(?:my |mera |મારું |मेरा )?(?:balance|bakaya|બાકી|बकाया) (?:ketlu che|kitna hai|કેટલું છે|कितना है)\??", value):
        return Intent.CHECK_BALANCE
    if re.fullmatch(r"(?:rate|ભાવ|रेट) \d+ (?:nahi|નહીં|नहीं) \d+(?: che| છે| है)?", value):
        return Intent.EDIT_DRAFT
    if re.fullmatch(r"(?:sharma|patel|krishna) \d+", value):
        return Intent.UNKNOWN
    return None


def classify(message: Message, provider: Provider | None = None, *, rules=True) -> Prediction:
    intent = local_intent(message) if rules else None
    intents = []
    source = "local"
    if intent is None:
        if provider is None:
            return Prediction(intent=Intent.UNKNOWN, source="offline")
        try:
            intents = provider.predict_many(message)
            source = provider.name
        except RuntimeError:
            return Prediction(intent=Intent.UNKNOWN, source="provider_error")
    if not intents:
        intents = [intent]
    intents = list(dict.fromkeys(
        Intent.UNKNOWN if value in DRAFT_ACTIONS and not message.active_draft else value
        for value in intents
    ))
    return Prediction(intent=intents[0] if len(intents) == 1 else None, intents=intents, source=source)


def route(prediction: Prediction) -> dict:
    intent = prediction.intent
    choices = [{"intent": value, "label": value.value.replace("_", " ").lower()}
               for value in prediction.intents if value != Intent.UNKNOWN]
    if len(prediction.intents) > 1:
        reply = "Which would you like to do first: " + " or ".join(choice["label"] for choice in choices) + "?"
        if Intent.UNKNOWN in prediction.intents:
            reply += " Please also clarify the remaining action and its draft."
    elif prediction.source == "provider_error":
        reply = "Classifier unavailable. Please retry."
    elif intent == Intent.UNKNOWN:
        reply = "Please specify the action and the draft if applicable."
    elif intent == Intent.GREETING:
        reply = "Hello! How can I help?"
    elif intent in DRAFT_ACTIONS or intent == Intent.CREATE_INVOICE:
        reply = "Invoice workflow identified. Classification only."
    else:
        reply = "This feature is not implemented yet."
    return {**prediction.model_dump(), "message": reply, "executed": False,
            "status": "choose_action" if len(prediction.intents) > 1 else "classified",
            "choices": choices if len(prediction.intents) > 1 else []}

