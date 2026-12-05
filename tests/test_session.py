from app.session import sign_token, verify_token
def test_roundtrip(): assert verify_token(sign_token({"a": 1}, "s"*32), "s"*32)["a"] == 1
def test_wrong_secret(): assert verify_token(sign_token({"a": 1}, "s"*32), "t"*32) is None
def test_expired(): assert verify_token(sign_token({"a": 1}, "s"*32, minutes=-1), "s"*32) is None
def test_garbage(): assert verify_token("x.y", "s"*32) is None
def test_none(): assert verify_token(None, "s"*32) is None
