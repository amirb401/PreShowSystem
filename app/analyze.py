"""Stream Claude's findings and clean every line. Links come only from the evidence store."""
import base64
import json
import re
from typing import AsyncIterator

import anthropic
from google import genai
from google.genai import types as gtypes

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
            "source": re.sub(r"^\[?[A-Z]\d+\]?\s*[–\-:]?\s*", "", _s(o.get("source"), 200), flags=re.I),
            "url": ev.url if ev else "",
            "risk": o.get("risk") if o.get("risk") in LEVELS else "medium",
            "confidence": "low" if o.get("confidence") == "low" else "high",
            "fix": _s(o.get("fix"), 500),
        }
    if t == "portrait" and (_s(o.get("appearance")) or _s(o.get("life"))):
        return {"type": "portrait", "appearance": _s(o.get("appearance"), 900), "life": _s(o.get("life"), 900)}
    if t == "tip" and _s(o.get("text")):
        return {"type": "tip", "text": _s(o.get("text"), 400)}
    if t == "summary":
        try:
            score = round(float(o.get("score")))
        except (TypeError, ValueError):
            score = 1
        return {"type": "summary", "score": min(10, max(1, score)), "headline": _s(o.get("headline"), 200)}
    return None


def anthropic_client(settings: Settings) -> anthropic.AsyncAnthropic:
    # Explicit credentials make the SDK skip its env lookup; "" (not None) keeps ANTHROPIC_AUTH_TOKEN
    # from being picked up when no API key is set (an explicit None still falls back to the env).
    return anthropic.AsyncAnthropic(api_key=settings.anthropic_api_key or "", auth_token=None, base_url=settings.anthropic_base_url)


async def _text_stream(settings: Settings, content: list[dict]) -> AsyncIterator[str]:
    client = anthropic_client(settings)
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


def to_gemini_parts(content: list[dict]) -> list:
    """Convert the Anthropic-style content blocks built by prompt.py into Gemini parts."""
    parts = []
    for b in content:
        if b["type"] == "text":
            parts.append(gtypes.Part.from_text(text=b["text"]))
        elif b["type"] == "image":
            src = b["source"]
            parts.append(gtypes.Part.from_bytes(data=base64.b64decode(src["data"]), mime_type=src["media_type"]))
    return parts


async def _gemini_text_stream(settings: Settings, content: list[dict]) -> AsyncIterator[str]:
    client = genai.Client(
        api_key=settings.gemini_api_key, vertexai=False,
        http_options=gtypes.HttpOptions(base_url=settings.gemini_base_url),
    )
    stream = await client.aio.models.generate_content_stream(
        model=settings.gemini_model,
        contents=[gtypes.Content(role="user", parts=to_gemini_parts(content))],
        config=gtypes.GenerateContentConfig(
            system_instruction=SYSTEM_PROMPT, max_output_tokens=8000,
            # Low thinking: measured 3-5 s vs 50-90 s at the default on the same evidence.
            thinking_config=gtypes.ThinkingConfig(thinking_level="low"),
            automatic_function_calling=gtypes.AutomaticFunctionCallingConfig(disable=True),
        ),
    )
    async for chunk in stream:
        if chunk.text:
            yield chunk.text


async def stream_findings(store: EvidenceStore, images: list[dict], inp: ScanInput, settings: Settings,
                          photos=(), sensitive_count: int = 0, habits: dict | None = None) -> AsyncIterator[dict]:
    content = build_user_content(store, images, inp, photos, sensitive_count=sensitive_count, habits=habits)
    buf = ""
    source = _gemini_text_stream if settings.ai_provider == "gemini" else _text_stream
    async for piece in source(settings, content):
        buf += piece
        while "\n" in buf:
            line, buf = buf.split("\n", 1)
            if (o := clean_line(line, store)) is not None:
                yield o
    if (o := clean_line(buf, store)) is not None:
        yield o
