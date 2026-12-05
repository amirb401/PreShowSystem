"""Signed, stateless session token (HMAC-SHA256), same format as the prototype."""
import base64
import hashlib
import hmac
import json
import time


def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def _unb64(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def sign_token(payload: dict, secret: str, minutes: int = 30) -> str:
    body = _b64(json.dumps({**payload, "exp": int((time.time() + minutes * 60) * 1000)}).encode())
    sig = hmac.new(secret.encode(), body.encode(), hashlib.sha256).digest()
    return body + "." + _b64(sig)


def verify_token(token, secret: str) -> dict | None:
    try:
        body, sig = str(token).split(".")
        good = hmac.new(secret.encode(), body.encode(), hashlib.sha256).digest()
        if not hmac.compare_digest(good, _unb64(sig)):
            return None
        p = json.loads(_unb64(body))
        if not p.get("exp") or time.time() * 1000 > p["exp"]:
            return None
        return p
    except Exception:
        return None
