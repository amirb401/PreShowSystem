import pytest
from app.phone import normalize_israeli_phone, mask_phone, local_formats

@pytest.mark.parametrize("raw", ["050-1234567", "0501234567", "+972501234567", "972501234567", "50 123 4567"])
def test_normalize_ok(raw): assert normalize_israeli_phone(raw) == "+972501234567"

@pytest.mark.parametrize("raw", ["", "03-1234567", "12345", "+1 202 555 0100"])
def test_normalize_bad(raw): assert normalize_israeli_phone(raw) is None

def test_mask(): assert mask_phone("+972501234567") == "+97250****567"
def test_local_formats(): assert local_formats("+972501234567") == ["0501234567", "050-1234567"]
