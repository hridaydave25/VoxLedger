import pytest
from app.ai.extraction import extract
from app.ai.intent import Message

@pytest.mark.parametrize("text",[
 "Sharma ne 50 meter cotton 180 na rate bill banavo",
 "શર્મા ને 50 meter cotton 180 ના rate બિલ બનાવો",
 "शर्मा को 50 meter cotton 180 rate से बिल बनाओ",
 "Make an invoice for Sharma for 50 meter cotton at 180",
])
def test_local_without_provider(catalogue,text):
    result=extract(Message(text=text),None,catalogue)
    assert result["source"]=="local"
    assert result["extracted"]["items"][0]["quantity"]=="50"

@pytest.mark.parametrize("text",[
 "Do not make an invoice for Sharma for 50 meter cotton at 180",
 "Sharma ne 50 meter cotton 180 na rate bill banavo and record payment",
 "Sharma ne 0 meter cotton 180 na rate bill banavo",
 "Unknown ne 50 meter cotton 180 na rate bill banavo",
])
def test_partial_or_invalid_does_not_match(catalogue,text):
    with pytest.raises(RuntimeError):
        extract(Message(text=text),None,catalogue)

def test_multiple_items(catalogue):
    result=extract(Message(text="Sharma ne 50 meter cotton 180 na rate ane 20 meter silk 300 na rate bill banavo"),None,catalogue)
    assert len(result["extracted"]["items"])==2
    assert result["extracted"]["items"][1]["unit_price"]=="300"

@pytest.mark.parametrize("word,expected", [
    ("પચાસ", "50"), ("pachas", "50"), ("દોઢસો", "150"), ("dodhso", "150"),
    ("डेढ़ सौ", "150"), ("અઢીસો", "250"), ("ढाई सौ", "250"), ("સાડા ત્રણસો", "350"),
])
def test_number_words(catalogue, word, expected):
    text = f"Sharma ne {word} meter cotton 180 na rate bill banavo"
    response = extract(Message(text=text), None, catalogue)
    assert response["extracted"]["items"][0]["quantity"] == expected


def test_roman_rate_word(catalogue):
    text = "Patel ne pachas meter silk dodhso na bhav ma aapo bill"
    result = extract(Message(text=text), None, catalogue)
    line = result["extracted"]["items"][0]
    assert line["quantity"] == "50"
    assert line["unit_price"] is None
    assert result["number_checks"][1]["interpreted"] == "150"
    assert result["confirmation_required"] == ["items.0.unit_price"]

