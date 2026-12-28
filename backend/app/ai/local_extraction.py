"""Conservative full-message invoice grammar. Unsupported wording falls back."""
import re
import unicodedata
from pydantic import ValidationError
from app.schemas.models import ExtractionResult, ExtractedItem, Intent

from app.ai.numbers import HALF, number


def aliases(records):
    return "|".join(re.escape(v) for v in sorted(
        {v for record in records for v in [record.name, *record.aliases]}, key=len, reverse=True))


# A multiplier starts a line only at a token boundary. Model digits stay in the name.
MULTIPLIER = re.compile(r"(?<![\w.+/-])([0-9]+)\s*[x×]\s*(?=[^\W\d_])", re.I)
ACTION = re.compile(r"\b(?:pay|paid|payment|cancel|confirm|at|rate|remove|discount|refund|received|ignore|instead|except|minus|do not|don't|never|no|not|plus|add|record|credit|balance|pending|skip|delete)\b", re.I)


def purchase_lines(text):
    text = " ".join(text.split()).rstrip(".!")
    markers = list(MULTIPLIER.finditer(text))
    if not markers or len(markers) > 100:
        return None
    header = text[:markers[0].start()].strip(" ,:-")
    if ACTION.search(header) or not re.search(r"\b(?:bill|invoice)\b", header, re.I):
        return None
    header = re.sub(r"^(?:please )?(?:(?:make|create|generate|prepare) (?:an? )?)?(?:bill|invoice)\b(?: for)? ?", "", header, flags=re.I)
    header = re.sub(r"^(?:customer name|customer|buyer) +", "", header, flags=re.I)
    header = header.strip(" ,:-")
    customer = re.sub(r"(?: +(?:with|items?|products?|issne|isne|usne|for|bill|invoice))+$", "", header, flags=re.I).strip(" ,:-")
    if not customer or re.search(r"\b(?:and|or|with|for|bill|invoice)\b", customer, re.I) or re.search(r"\d|[^\w .'-]", customer) or len(customer.split()) > 5:
        return None
    lines = []
    for index, marker in enumerate(markers):
        end = markers[index + 1].start() if index + 1 < len(markers) else len(text)
        name = text[marker.end():end].strip()
        if index + 1 < len(markers):
            name = re.sub(r"(?: +and| +ane| +aur|[,+;])$", "", name, flags=re.I).rstrip(", ")
        else:
            name = re.sub(r" (?:lia|liya) hai$", "", name, flags=re.I)
        if not re.fullmatch(r"[1-9][0-9]{0,7}", marker[1]) or not name or ACTION.search(name):
            return None
        lines.append((marker[1], name))
    return customer, lines


# Only consume grammatical words surrounding catalogue entities and measured lines.
BILL_WORDS = set("""
bill invoice बिल બિલ make please create prepare generate for an a the with name
ko ne ke liye naam ka ki nu no mate bhai bana banao banavo kar karo do dena de
diya hai chahiye send karna needs wants banaao bhejo
ने करो तैयार दिया बनाना खाते को के लिए का की नाम में बने बनाओ बना चाहिए दो दीजिए निकालो निकाल देना भेजो गया है
મોકલો માટે ને નું નો ના નામે બિલ ભાઈ લીધું ભાવ બનાવો બનાવી આપો આપ્યું છે કરો કરી દેજો રાખજો કાઢો જોઈએ તૈયાર
""".split())
BILL_MARKERS = {"bill", "invoice", "बिल", "બિલ"}
LENGTH = r"(?:meters?|metres?|m|मीटर|મીટર)"
AMOUNT = r"(?:[0-9०-९૦-૯]+(?:\.[0-9०-९૦-૯]+)?|[^\W\d_][^ ,;]*)"


def measured_lines(text, catalogue):
    """Read full, quantity-bearing notes and reject any unconsumed clause."""
    text = re.sub(r"(?<!\d)[,:;]|[,:;](?!\d)", " ", text.casefold().strip().rstrip(".!"))
    text = " ".join(text.split())
    if not BILL_MARKERS.intersection(re.findall(r"[^\s,:;]+", text)):
        return None
    buyers = catalogue.list_customers()
    products = catalogue.list_products()
    if not buyers or not products:
        return None
    buyer = list(re.finditer(rf"(?<!\w)(?:{aliases(buyers)})(?!\w)", text, re.I))
    if len(buyer) != 1:
        return None
    match = buyer[0]
    customer = match.group()
    if sum(customer in [v.casefold() for v in [r.name, *r.aliases]] for r in buyers) != 1:
        return None
    text = text[:match.start()] + " BUYER " + text[match.end():]
    goods = rf"(?:{aliases(products)})"
    # Only digits may touch the unit. Otherwise "naam georgette" reads as "naa m georgette".
    modifier = "|".join(map(re.escape, HALF))
    length = rf"((?:(?:{modifier}) )?{AMOUNT})(?:(?<=\d)\s*|\s+){LENGTH}"
    pattern = re.compile(
        rf"(?<![\w.+/-])(?:{length}\s+(?:of )?({goods})|({goods})\s+{length})"
        rf"(?:નું)?(?!\w)"
        rf"(?:\s*,?\s*(?:@|at |rate |ભાવ |दर |₹)\s*({AMOUNT})(?!\w))?", re.I)
    lines = []
    cursor = 0
    for hit in pattern.finditer(text):
        gap = text[cursor:hit.start()].strip(" ,:;")
        if lines:
            if gap not in ("", "and", "ane", "અને", "તથા", "और", "plus"):
                return None
        elif not set(gap.split()) <= BILL_WORDS | {"BUYER"}:
            return None
        q, name, reverse_name, reverse_q, rate = hit.groups()
        qty = number(q or reverse_q)
        price = number(rate) if rate else None
        if qty is None or qty <= 0 or (rate and price is None):
            return None
        product = name or reverse_name
        records = [r for r in products if product in [v.casefold() for v in [r.name, *r.aliases]]]
        if len(records) != 1 or records[0].unit != "meter":
            return None
        lines.append((product, q or reverse_q, rate))
        cursor = hit.end()
    if not lines or not set(text[cursor:].strip(" ,:;").split()) <= BILL_WORDS | {"BUYER"}:
        return None
    return customer, lines


def local_extract(message, catalogue):
    text = " ".join(unicodedata.normalize("NFC", message.text).split()).rstrip(".!")
    measured = measured_lines(text, catalogue)
    # Leave established rate clauses with the existing independent price verifier.
    if measured and (all(rate is None for _, _, rate in measured[1])
                     or not re.match(r"invoice .+? for ", text, re.I)):
        buyer, entries = measured
        try:
            return ExtractionResult(intent=Intent.CREATE_INVOICE, customer_name=buyer,
                                    items=[ExtractedItem(product_name=name, quantity=number(qty), unit="meter",
                                                         unit_price=number(rate) if rate else None)
                                           for name, qty, rate in entries])
        except ValidationError:
            return None
    customers = aliases(catalogue.list_customers())
    products = aliases(catalogue.list_products())
    purchase = purchase_lines(text)
    if purchase:
        customer, lines = purchase
        # Keep unknown names for catalogue clarification, never treat extra amounts as names.
        def plausible_product(name):
            if products and re.fullmatch(products, name, re.I):
                return True
            # A trailing integer may identify a model. Never interpret it as a price.
            return bool(re.fullmatch(r"[^\W\d_]\w*(?: [^\W\d_]\w*){0,5}(?: [0-9]{1,4})?", name)
                        and not re.search(r"\b(?:and|or|each|rs|inr|total|per|qty|quantity|price|tax|gst|rupees|for|x)\b", name, re.I))

        if all(plausible_product(name) for _, name in lines):
            return ExtractionResult(
                intent=Intent.CREATE_INVOICE, customer_name=customer,
                items=[ExtractedItem(product_name=name, quantity=qty) for qty, name in lines])
    item = rf"(?P<quantity>.{{1,60}}?) (?P<unit>meter) (?P<product>{products}) (?:at )?(?P<price>.{{1,60}}?)(?: na rate| ના rate| rate से| na bhav ma)?"
    patterns = [
        rf"(?P<customer>{customers}) (?:ne|ને|को) (?P<items>.+) (?:bill banavo|બિલ બનાવો|बिल बनाओ|aapo bill)",
        rf"Make an invoice for (?P<customer>{customers}) for (?P<items>.+)",
    ]
    for pattern in patterns:
        match = re.fullmatch(pattern, text, re.IGNORECASE)
        if not match:
            continue
        parts = re.split(r" (?:and|ane|અને|और) ", match["items"], flags=re.IGNORECASE)
        items = []
        for part in parts:
            parsed = re.fullmatch(item, part, re.IGNORECASE)
            if not parsed:
                return None
            quantity = number(parsed["quantity"])
            price = number(parsed["price"])
            if quantity is None or price is None:
                return None
            items.append(dict(product_name=parsed["product"], quantity=quantity,
                              unit=parsed["unit"], unit_price=price))
        try:
            return ExtractionResult(intent=Intent.CREATE_INVOICE, customer_name=match["customer"],
                                    items=[ExtractedItem(**item) for item in items])
        except ValidationError:
            return None
    return None
