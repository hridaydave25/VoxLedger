"""Read explicit decimal quantities and prices from supported invoice phrases."""
import re
import unicodedata
from decimal import Decimal

WORDS = {
    "one ek એક एक": 1, "two be do બે दो": 2, "three tran teen ત્રણ तीन": 3,
    "four char chaar ચાર चार": 4, "five panch paanch પાંચ पांच पाँच": 5,
    "six chhe chhah છ छह": 6, "seven sat saat સાત सात": 7,
    "eight ath aath આઠ आठ": 8, "nine nav nau નવ नौ": 9,
    "ten das દસ दस": 10, "eleven agiyar gyarah અગિયાર ग्यारह": 11,
    "twelve bar baarah બાર बारह": 12, "પંદર": 15,
    "twenty bees vis વીસ बीस": 20,
    "thirty tees tris ત્રીસ तीस": 30, "forty chalis ચાળીસ चालीस": 40,
    "fifty pachas pachaas પચાસ पचास": 50, "sixty સાઠ साठ": 60,
    "seventy સિત્તેર सत्तर": 70, "eighty એંસી अस्सी": 80, "ninety નેવું नब्बे": 90,
    "dodh dedh derh દોઢ डेढ़": "1.5", "adhi dhai અઢી ढाई": "2.5",
}
VALUES = {unicodedata.normalize("NFC", name): Decimal(value)
          for names, value in WORDS.items() for name in names.split()}
HUNDRED = r"(?:hundred|સો|सौ|so|sau)"
HALF = ("સાડા", "साढ़े", "sadha", "saade", "sadhe")
QUARTER = ("સવા", "सवा", "sava", "sawa")


def small(value):
    if re.fullmatch(r"\d+(?:\.\d+)?", value):
        return Decimal(value)
    if value in VALUES:
        return VALUES[value]
    parts = value.split()
    if len(parts) == 2:
        left, right = [VALUES.get(part) for part in parts]
        if left in range(20, 100, 10) and right in range(1, 10):
            return left + right
    return None


def number(text):
    value = " ".join(unicodedata.normalize("NFC", text).casefold().split())
    direct = small(value)
    if direct is not None:
        return direct
    # A standalone half modifier applies to the following whole number.
    # Keep hundred expressions on their own path below.
    modifier, _, rest = value.partition(" ")
    if modifier in HALF:
        whole = VALUES.get(rest)
        if whole is not None and 3 <= whole <= 99 and whole == int(whole):
            return whole + Decimal("0.5")
    match = re.fullmatch(rf"(.+?){HUNDRED}(?: (?:and )?(.+))?", value)
    if not match:
        return None
    base = match[1].strip()
    prefix, _, rest = base.partition(" ")
    extra = Decimal(0)
    if prefix in HALF + QUARTER:
        base = rest
        extra = Decimal("0.5" if prefix in HALF else "0.25")
    multiplier = small(base)
    tail = small(match[2]) if match[2] else Decimal(0)
    if multiplier is None or tail is None or not 1 <= multiplier <= 9 or tail >= 100:
        return None
    if multiplier != int(multiplier) and (extra or tail):
        return None
    return ((multiplier + extra) * 100 + tail).quantize(Decimal(1))

