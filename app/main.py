"""FastAPI app: serves the page and two routes. Run on 127.0.0.1 only until real verification exists."""
import hmac
import time
import json
import logging
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse

import httpx

from .candidates import discover
from .config import get_settings, request_settings
from .inputs import ScanInput, parse_scan_input
from .phone import mask_phone
from .pipeline import run_scan
from .session import sign_token, verify_token

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("app")
# These libraries log full request URLs, which contain the email/username being scanned. Keep them quiet.
for _noisy in ("httpx", "httpcore", "anthropic", "google_genai"):
    logging.getLogger(_noisy).setLevel(logging.WARNING)

MAX_IMAGES = 8
ALLOWED_TYPES = {"image/jpeg", "image/png", "image/webp"}
STATIC = Path(__file__).resolve().parent.parent / "static"

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)


SECURITY_HEADERS = [(b"x-frame-options", b"DENY"), (b"referrer-policy", b"no-referrer"),
                    (b"x-content-type-options", b"nosniff"), (b"cache-control", b"no-store")]


MAX_BODY_BYTES = 2_000_000


class SecurityHeaders:
    """Pure ASGI middleware. (BaseHTTPMiddleware hides client disconnects from the streaming
    scan, so a closed tab would keep paying for Maigret/Apify/Claude.)"""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)

        async def send_with_headers(message):
            if message["type"] == "http.response.start":
                names = {k for k, _ in SECURITY_HEADERS}
                message["headers"] = [h for h in message.get("headers", []) if h[0].lower() not in names] + SECURITY_HEADERS
            await send(message)
        raw = dict(scope.get("headers", [])).get(b"content-length")
        if raw is not None:
            try:
                too_big = int(raw) > MAX_BODY_BYTES
            except ValueError:
                too_big = True
            if too_big:
                return await err("הבקשה גדולה מדי", 413)(scope, receive, send_with_headers)
        await self.app(scope, receive, send_with_headers)


app.add_middleware(SecurityHeaders)


def err(msg: str, status: int) -> JSONResponse:
    return JSONResponse({"error": msg}, status_code=status)


async def read_json(request: Request) -> dict:
    try:
        body = await request.json()
        return body if isinstance(body, dict) else {}
    except ValueError:
        return {}


# ---- Access codes, with a simple brute-force guard (in memory; fine for one small server)
MAX_FAILS, FAIL_WINDOW_S = 10, 600
FAILED: dict[str, list[float]] = {}


def client_ip(request: Request) -> str:
    fwd = request.headers.get("x-forwarded-for", "")  # Render puts the real client first
    return fwd.split(",")[0].strip() or (request.client.host if request.client else "?")


def check_code(request: Request, s, code) -> str | JSONResponse:
    """Return the person's name for a valid code, or an error response."""
    if not s.access_codes or len(s.token_secret) < 32:
        return err("השרת לא הוגדר: חסרים ACCESS_CODES (או TEST_MODE_CODE) או TOKEN_SECRET", 500)
    ip, now = client_ip(request), time.time()
    recent = [t for t in FAILED.get(ip, []) if now - t < FAIL_WINDOW_S]
    FAILED[ip] = recent
    if len(recent) >= MAX_FAILS:
        return err("יותר מדי ניסיונות. נסו שוב בעוד כמה דקות.", 429)
    given = str(code or "").strip().encode()
    who = next((name for c, name in s.access_codes.items() if hmac.compare_digest(given, c.encode())), None)
    if who is None:
        recent.append(now)
        return err("קוד הגישה שגוי", 401)
    return who


@app.post("/api/login")
async def login(request: Request):
    who = check_code(request, get_settings(), (await read_json(request)).get("code"))
    return who if isinstance(who, JSONResponse) else {"ok": True, "name": who}


@app.get("/")
async def index():
    return FileResponse(STATIC / "index.html", media_type="text/html; charset=utf-8")


@app.post("/api/start")
async def start(request: Request):
    s = get_settings()
    body = await read_json(request)
    who = check_code(request, s, body.get("test_code"))
    if isinstance(who, JSONResponse):
        return who
    try:
        inp = parse_scan_input(body)
    except ValueError as e:
        return err(str(e), 400)
    log.info("consent %s by=%s %s", datetime.now(timezone.utc).isoformat(timespec="seconds"), who, mask_phone(inp.phone))
    # The accepted exact Instagram handle: only then does the page drop the Instagram profiles picked.
    return {"ok": True, "token": sign_token({"inp": asdict(inp)}, s.token_secret), "instagram": inp.instagram}


def session_input(request: Request, s) -> ScanInput | None:
    auth = request.headers.get("authorization", "")
    session = verify_token(auth.removeprefix("Bearer ").strip(), s.token_secret) if s.token_secret else None
    return ScanInput(**session["inp"]) if session and "inp" in session else None


@app.post("/api/candidates")
async def candidates_route(request: Request):
    base = get_settings()
    inp = session_input(request, base)
    if not inp:
        return err("פג תוקף הבדיקה. התחילו מחדש.", 401)
    s = request_settings(base, (await read_json(request)).get("keys"))
    async with httpx.AsyncClient() as client:
        return {"candidates": await discover(inp, s, client)}


@app.post("/api/analyze")
async def analyze(request: Request):
    base = get_settings()
    inp = session_input(request, base)
    if not inp:
        return err("פג תוקף הבדיקה. התחילו מחדש.", 401)
    body = await read_json(request)
    s = request_settings(base, body.get("keys"))  # the person's own keys; never stored or logged
    images = body.get("images") or []
    confirmed = body.get("confirmed") if isinstance(body.get("confirmed"), list) else []
    if not isinstance(images, list) or len(images) > MAX_IMAGES:
        return err(f"עד {MAX_IMAGES} צילומי מסך", 400)
    for img in images:  # total size is capped by the 2 MB body guard (MAX_BODY_BYTES)
        if not isinstance(img, dict) or img.get("media_type") not in ALLOWED_TYPES or not isinstance(img.get("data"), str):
            return err("קובץ תמונה לא נתמך", 400)
    clean_images = [{"media_type": i["media_type"], "data": i["data"]} for i in images]

    async def ndjson():
        async for event in run_scan(inp, clean_images, s, confirmed=confirmed[:10]):
            yield json.dumps(event, ensure_ascii=False) + "\n"

    return StreamingResponse(ndjson(), media_type="application/x-ndjson; charset=utf-8")
