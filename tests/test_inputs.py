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
