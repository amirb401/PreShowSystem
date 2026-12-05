"""Stream Claude's findings and clean every line. Links come only from the evidence store."""
import json
import re
from typing import AsyncIterator

import anthropic

from .config import Settings
from .evidence import EvidenceStore
from .inputs import ScanInput
from .prompt import SYSTEM_PROMPT, build_user_content

CATEGORIES = {"family", "work", "education", "travel", "home", "pets", "routine", "contact", "hobbies",
              "accounts", "breaches", "sensitive", "other"}
LEVELS = {"low", "medium", "high"}


def _s(v, n: int = 400) -> str:
    return v.strip()[:n] if isinstance(v, str) else ""


def clean_line(line: str, store: EvidenceStore) -> dict | None:
    line = line.strip()
    if not line.startswith("{"):
        return None
    try:
        o = json.loads(line)
    except ValueError:
        return None
    if not isinstance(o, dict):
        return None
    t = o.get("type")
    if t == "fact" and _s(o.get("text")):
        ev = store.get(_s(o.get("e"), 10))
        return {
            "type": "fact",
            "category": o.get("category") if o.get("category") in CATEGORIES else "other",
            "text": _s(o.get("text"), 300),
            "source": re.sub(r"^\[?[GAEBIFS]\d+\]?\s*[–\-:]?\s*", "", _s(o.get("source"), 200)),
            "url": ev.url if ev else "",
            "risk": o.get("risk") if o.get("risk") in LEVELS else "medium",
            "confidence": "low" if o.get("confidence") == "low" else "high",
            "fix": _s(o.get("fix"), 500),
        }
    if t == "tip" and _s(o.get("text")):
        return {"type": "tip", "text": _s(o.get("text"), 400)}
    if t == "summary":
        try:
            score = round(float(o.get("score")))
        except (TypeError, ValueError):
            score = 1
        return {"type": "summary", "score": min(10, max(1, score)), "headline": _s(o.get("headline"), 200)}
    return None


async def _text_stream(settings: Settings, content: list[dict]) -> AsyncIterator[str]:
    client = anthropic.AsyncAnthropic(api_key=settings.anthropic_api_key or None)
    async with client.beta.messages.stream(
        model=settings.anthropic_model,
        max_tokens=8000,
        system=SYSTEM_PROMPT,
        messages=[{"role": "user", "content": content}],
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",  # if a safety classifier declines, the API reruns on a fallback model
    ) as stream:
        async for text in stream.text_stream:
            yield text


async def stream_findings(store: EvidenceStore, images: list[dict], inp: ScanInput, settings: Settings) -> AsyncIterator[dict]:
    content = build_user_content(store, images, inp)
    buf = ""
    async for piece in _text_stream(settings, content):
        buf += piece
        while "\n" in buf:
            line, buf = buf.split("\n", 1)
            if (o := clean_line(line, store)) is not None:
                yield o
    if (o := clean_line(buf, store)) is not None:
        yield o
