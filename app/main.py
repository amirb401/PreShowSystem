"""FastAPI app: serves the page and two routes. Run on 127.0.0.1 only until real verification exists."""
import hmac
import json
import logging
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse

from .config import get_settings
from .inputs import ScanInput, parse_scan_input
from .phone import mask_phone
from .pipeline import run_scan
from .session import sign_token, verify_token

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("app")
# These libraries log full request URLs, which contain the email/username being scanned. Keep them quiet.
for _noisy in ("httpx", "httpcore", "anthropic"):
    logging.getLogger(_noisy).setLevel(logging.WARNING)

MAX_IMAGES = 8
MAX_TOTAL_BASE64 = 9_000_000
ALLOWED_TYPES = {"image/jpeg", "image/png", "image/webp"}
STATIC = Path(__file__).resolve().parent.parent / "static"

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    res = await call_next(request)
    res.headers["X-Frame-Options"] = "DENY"
    res.headers["Referrer-Policy"] = "no-referrer"
    res.headers["X-Content-Type-Options"] = "nosniff"
    res.headers["Cache-Control"] = "no-store"
    return res


def err(msg: str, status: int) -> JSONResponse:
    return JSONResponse({"error": msg}, status_code=status)


async def read_json(request: Request) -> dict:
    try:
        body = await request.json()
        return body if isinstance(body, dict) else {}
    except ValueError:
        return {}


@app.get("/")
async def index():
    return FileResponse(STATIC / "index.html", media_type="text/html; charset=utf-8")


@app.post("/api/start")
async def start(request: Request):
    s = get_settings()
    if not s.test_mode_code or len(s.token_secret) < 32:
        return err("השרת לא הוגדר: חסרים TEST_MODE_CODE או TOKEN_SECRET בקובץ .env", 500)
    body = await read_json(request)
    if not hmac.compare_digest(str(body.get("test_code") or "").strip().encode(), s.test_mode_code.encode()):
        return err("סיסמת הבדיקה שגויה", 401)
    try:
        inp = parse_scan_input(body)
    except ValueError as e:
        return err(str(e), 400)
    log.info("consent %s %s", datetime.now(timezone.utc).isoformat(timespec="seconds"), mask_phone(inp.phone))
    return {"ok": True, "token": sign_token({"inp": asdict(inp)}, s.token_secret)}


@app.post("/api/analyze")
async def analyze(request: Request):
    s = get_settings()
    auth = request.headers.get("authorization", "")
    session = verify_token(auth.removeprefix("Bearer ").strip(), s.token_secret) if s.token_secret else None
    if not session or "inp" not in session:
        return err("פג תוקף הבדיקה. התחילו מחדש.", 401)
    images = (await read_json(request)).get("images") or []
    if not isinstance(images, list) or len(images) > MAX_IMAGES:
        return err(f"עד {MAX_IMAGES} צילומי מסך", 400)
    total = 0
    for img in images:
        if not isinstance(img, dict) or img.get("media_type") not in ALLOWED_TYPES or not isinstance(img.get("data"), str):
            return err("קובץ תמונה לא נתמך", 400)
        total += len(img["data"])
    if total > MAX_TOTAL_BASE64:
        return err("התמונות גדולות מדי. העלו פחות צילומים.", 413)
    inp = ScanInput(**session["inp"])
    clean_images = [{"media_type": i["media_type"], "data": i["data"]} for i in images]

    async def ndjson():
        async for event in run_scan(inp, clean_images, s):
            yield json.dumps(event, ensure_ascii=False) + "\n"

    return StreamingResponse(ndjson(), media_type="application/x-ndjson; charset=utf-8")
