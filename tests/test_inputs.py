import pytest
from app.inputs import normalize_usernames, parse_scan_input

def test_normalize_usernames():
    assert normalize_usernames("@john_doe, https://www.instagram.com/jane.d/ ,  x  ,john_doe") == ["john_doe", "jane.d", "x"]
def test_usernames_list_input(): assert normalize_usernames(["@a", "b"]) == ["a", "b"]
def test_usernames_capped_at_3(): assert len(normalize_usernames("a,b,c,d,e")) == 3
def test_requires_one_identifier():
    with pytest.raises(ValueError): parse_scan_input({"consent": True})
def test_bad_phone_rejected():
    with pytest.raises(ValueError): parse_scan_input({"phone": "123", "consent": True})
def test_bad_email_rejected():
    with pytest.raises(ValueError): parse_scan_input({"email": "nope", "consent": True})
def test_consent_required():
    with pytest.raises(ValueError): parse_scan_input({"name": "Dana Levi"})
def test_ok_minimal():
    s = parse_scan_input({"email": "A@B.co ", "consent": True})
    assert s.email == "a@b.co" and s.phone is None and s.usernames == [] and s.name == ""
def test_ok_full():
    s = parse_scan_input({"name": " Dana Levi ", "phone": "050-1234567", "usernames": "@dl", "consent": True})
    assert s.name == "Dana Levi" and s.phone == "+972501234567" and s.usernames == ["dl"]


def test_usernames_reject_option_like_and_dedupe_case():
    assert normalize_usernames("-h, --help, .., ..x, John, john, ok") == ["John", "ok"]


def test_english_name_field():
    s = parse_scan_input({"name": "דנה לוי", "name_en": " Dana Levi ", "consent": True})
    assert s.name == "דנה לוי" and s.name_en == "Dana Levi"
    assert parse_scan_input({"name_en": "Dana Levi", "consent": True}).name_en == "Dana Levi"


def test_names_list_dedupes():
    s = parse_scan_input({"name": "Dana Levi", "name_en": "dana levi", "consent": True})
    assert s.names() == ["Dana Levi"]
    assert parse_scan_input({"name": "דנה לוי", "name_en": "Dana Levi", "consent": True}).names() == ["דנה לוי", "Dana Levi"]


def test_instagram_handle_parsed():
    from app.inputs import normalize_handle
    assert parse_scan_input({"consent": True, "instagram": "https://instagram.com/Dana.Levi/"}).instagram == "Dana.Levi"
    assert parse_scan_input({"consent": True, "instagram": "@dana_l"}).instagram == "dana_l"
    assert normalize_handle("@-bad") == "" and normalize_handle(None) == ""
    with pytest.raises(ValueError):
        parse_scan_input({"consent": True, "instagram": "@-bad"})


def test_old_token_inp_loads_without_instagram():
    from app.inputs import ScanInput
    assert ScanInput(**{"name": "x", "usernames": []}).instagram == ""


@pytest.mark.parametrize("raw", ["https://www.instagram.com/p/ABC123/", "https://www.facebook.com/dana.levi",
                                 "https://www.instagram.com/reel/XYZ/", "dana levi", "@-bad"])
def test_instagram_invalid_rejected(raw):
    with pytest.raises(ValueError, match="שם המשתמש באינסטגרם לא תקין"):
        parse_scan_input({"consent": True, "name": "Dana Levi", "instagram": raw})


def test_instagram_profile_url_forms_accepted():
    for raw in ("https://www.instagram.com/dana.levi/", "instagram.com/dana.levi", "https://m.instagram.com/dana.levi?hl=he"):
        assert parse_scan_input({"consent": True, "instagram": raw}).instagram == "dana.levi"
    assert parse_scan_input({"consent": True, "name": "Dana", "instagram": "  "}).instagram == ""
