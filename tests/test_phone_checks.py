import pytest
from app.evidence import EvidenceStore
from app.phone_checks import ANY_IL_MOBILE, numint_items, phone_regex, text_exposure
from tests.helpers import ev

PHONE = "+972501234567"


@pytest.mark.parametrize("text", ["call 050-1234567 now", "0501234567", "+972 50 123 4567", "972501234567",
                                  "050 123 4567", "+972-50-1234567", "050.123.4567"])
def test_phone_regex_matches_formats(text):
    assert phone_regex(PHONE).search(text)


@pytest.mark.parametrize("text", ["050-1234568", "1050123456789", "my id 501234567"])
def test_phone_regex_rejects_others(text):
    assert not phone_regex(PHONE).search(text)


def test_any_il_mobile():
    assert ANY_IL_MOBILE.search("WhatsApp: 054-9876543") and not ANY_IL_MOBILE.search("03-1234567")


def test_text_exposure_exact_and_own_profile():
    s = EvidenceStore()
    s.add([ev("google", "https://yad2.co.il/x", via="name", title="Bike for sale", text="Call 050-123-4567"),
           ev("instagram", "https://www.instagram.com/me/", via="provided", title="פרופיל", text="bio: WhatsApp 054-9876543"),
           ev("instagram", "https://www.instagram.com/other/", via="username", title="x", text="054-1111111"),
           ev("google", "https://n.com", via="name", title="n", text="nothing here")])
    items = text_exposure(s, PHONE)
    assert [(i["kind"], i["url"]) for i in items] == [("exact", "https://yad2.co.il/x"), ("own_profile", "https://www.instagram.com/me/")]
    assert "9876543" not in items[1]["detail"] and "543" in items[1]["detail"]  # masked


def test_text_exposure_without_phone_still_checks_own_profiles():
    s = EvidenceStore()
    s.add([ev("instagram", "https://www.instagram.com/me/", via="provided", text="0521234567")])
    assert [i["kind"] for i in text_exposure(s, None)] == ["own_profile"]


def test_numint_items():
    items = numint_items({"sites": [{"site": "instagram", "registered": "yes", "hint": None},
                                    {"site": "amazon", "registered": "rate_limited", "hint": None},
                                    {"site": "snapchat", "registered": "no", "hint": None}]})
    assert [(i["kind"], i["where"]) for i in items] == [("registered", "instagram"), ("unchecked", "amazon")]
    assert items[0]["url"] == "https://www.instagram.com/"
    assert items[0]["detail"] == "המספר שלך מקושר לחשבון ב-instagram"
    assert items[1]["url"] == "" and items[1]["detail"] == "לא הצלחנו לבדוק את amazon"
    assert numint_items(None) == []
