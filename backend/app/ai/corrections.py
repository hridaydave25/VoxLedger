"""The local reviewer approves spelling suggestions for one catalogue business."""
import argparse
import sqlite3
from contextlib import closing
from decimal import Decimal
from typing import Literal

from pydantic import Field, field_validator
from app.ai.numbers import number
from app.core.config import PROJECT_ROOT
from app.schemas.models import Model

DATABASE = PROJECT_ROOT / ".local" / "corrections.sqlite3"


class Correction(Model):
    reason: Literal["invoice_only", "spelling"]
    phrase: str = Field(min_length=1, max_length=50)
    digits: str = Field(pattern=r"^[0-9]{1,12}(?:\.[0-9]{1,4})?$")

    @field_validator("phrase")
    @classmethod
    def number_phrase(cls, phrase):
        phrase = " ".join(phrase.casefold().split())
        if not phrase or len(phrase.split()) > 4:
            raise ValueError("Supply only a short number spelling.")
        return phrase


def connect(path):
    path.parent.mkdir(exist_ok=True)
    db = sqlite3.connect(path)
    db.execute("""CREATE TABLE IF NOT EXISTS corrections (
        business TEXT, phrase TEXT, digits TEXT, reviewed INTEGER DEFAULT 0,
        PRIMARY KEY (business, phrase, digits))""")
    return db


def suggest(business, correction, path=DATABASE):
    if correction.reason == "invoice_only":
        return {"status": "invoice_only", "saved": False, "digits": correction.digits}
    if any(ch.isdigit() for ch in correction.phrase) or number(correction.phrase) is not None:
        return {"status": "requires_rule_review", "saved": False}
    with closing(connect(path)) as db, db:
        db.execute("INSERT OR IGNORE INTO corrections(business,phrase,digits) VALUES(?,?,?)",
                   (business, correction.phrase, str(Decimal(correction.digits))))
    return {"status": "submitted_for_review", "saved": True}


def reviewed(business, path=DATABASE):
    if not path.exists():
        return {}
    with closing(connect(path)) as db:
        return dict(db.execute("SELECT phrase, digits FROM corrections WHERE business=? AND reviewed=1",
                               (business,)))


def approve(business, phrase, digits, path=DATABASE):
    if number(phrase) is not None:
        raise ValueError("Built-in readings require a code review.")
    with closing(connect(path)) as db, db:
        db.execute("UPDATE corrections SET reviewed=0 WHERE business=? AND phrase=?", (business, phrase))
        changed = db.execute("UPDATE corrections SET reviewed=1 WHERE business=? AND phrase=? AND digits=?",
                             (business, phrase, digits))
        if changed.rowcount != 1:
            raise ValueError("No matching proposal")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("business")
    parser.add_argument("--approve", nargs=2, metavar=("PHRASE", "DIGITS"))
    args = parser.parse_args()
    if args.approve:
        approve(args.business, *args.approve)
    else:
        with closing(connect(DATABASE)) as db:
            for row in db.execute("SELECT phrase,digits,reviewed FROM corrections WHERE business=?", (args.business,)):
                print(row)

