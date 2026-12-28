"""Replay synthetic predictions. Count only field-specific numeric clarification."""
import csv
import json
import sys
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from app.ai.extraction import extract
from app.ai.intent import Message
from app.core.config import Settings
from app.repositories.mock import JsonCatalogueRepository


class Replay:
    name = "gemini"

    def __init__(self, predictions):
        self.predictions = predictions

    def generate(self, message, *args):
        return self.predictions[message.text]


def evaluate():
    catalogue = JsonCatalogueRepository(Settings().catalogue_path)
    provider = Replay(json.loads(Path("evaluation/results/amount-live.json").read_text()))
    scores = dict(messages=0, fields=0, wrong_prices=0, wrong_quantities=0,
                  questions=0, unnecessary=0, missed_checks=0, local=0, incomplete=[])
    with open("evaluation/datasets/amount_safety.csv", encoding="utf8") as dataset:
        for line, row in enumerate(csv.DictReader(dataset), 2):
            try:
                output = extract(Message(text=row["text"]), provider, catalogue)
            except (KeyError, RuntimeError):
                scores["incomplete"].append(line)
                continue
            items = output.get("resolved_items", [])
            expected = row["truth"].split("|")
            if len(items) != len(expected):
                scores["incomplete"].append(line)
                continue
            scores["messages"] += 1
            scores["local"] += output["source"] == "local"
            for index, (item, gold) in enumerate(zip(items, expected)):
                for field, code, value in zip(("quantity","unit_price"), "qp", gold.split("/"), strict=True):
                    scores["fields"] += 1
                    flagged = f"items.{index}.{field}" in output["confirmation_required"]
                    needed = row["questions"][index:index+1] == code
                    if flagged:
                        assert item[field] is None
                        scores["questions"] += 1
                        scores["unnecessary"] += not needed
                    else:
                        scores["missed_checks"] += needed
                        if item[field] is None or Decimal(item[field]) != Decimal(value):
                            scores["wrong_prices" if code=="p" else "wrong_quantities"] += 1
    return scores


if __name__ == "__main__":
    scores = evaluate()
    print(scores)
    Path("evaluation/results/amount-scores.json").write_text(json.dumps(scores, indent=2))

