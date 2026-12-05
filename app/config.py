"""Settings loaded from environment / .env. Missing optional keys become "".

On the shared website each person brings their own API keys (sent with every request, never stored);
server keys from .env are used only when ALLOW_SERVER_KEYS=true (the owner's laptop)."""
import os
from dataclasses import dataclass, field, replace
from functools import lru_cache

from dotenv import load_dotenv

PROVIDERS = {"anthropic", "gemini"}
USER_KEY_FIELDS = ("anthropic_api_key", "gemini_api_key", "serpapi_api_key", "apify_token", "hibp_api_key")
MAX_KEY_LEN = 300


@dataclass
class Settings:
    token_secret: str = ""
    test_mode_code: str = ""
    access_codes: dict = field(default_factory=dict)  # code -> person's name
    allow_server_keys: bool = False
    ai_provider: str = "anthropic"
    anthropic_api_key: str = ""
    anthropic_model: str = "claude-sonnet-5-5"
    gemini_api_key: str = ""
    gemini_model: str = "gemini-3.5-flash"
    serpapi_api_key: str = ""
    apify_token: str = ""
    hibp_api_key: str = ""

    @property
    def ai_key(self) -> str:
        return self.gemini_api_key if self.ai_provider == "gemini" else self.anthropic_api_key

    @property
    def ai_key_name(self) -> str:
        return "GEMINI_API_KEY" if self.ai_provider == "gemini" else "ANTHROPIC_API_KEY"


def _parse_codes(raw: str) -> dict:
    codes = {}
    for pair in raw.split(","):
        name, _, code = pair.strip().partition(":")
        if name.strip() and code.strip():
            codes[code.strip()] = name.strip()
    return codes


def request_settings(base: Settings, keys) -> Settings:
    """Settings for one request: the person's own keys, plus server keys only if allowed."""
    keys = keys if isinstance(keys, dict) else {}
    clean = {}
    for f in USER_KEY_FIELDS:
        v = keys.get(f)
        v = v.strip() if isinstance(v, str) and len(v.strip()) <= MAX_KEY_LEN else ""
        clean[f] = v or (getattr(base, f) if base.allow_server_keys else "")
    provider = keys.get("ai_provider")
    clean["ai_provider"] = provider if provider in PROVIDERS else base.ai_provider
    return replace(base, **clean)


@lru_cache
def get_settings() -> Settings:
    load_dotenv()
    e = lambda k, d="": os.getenv(k, d).strip()
    provider = e("AI_PROVIDER").lower()
    codes = _parse_codes(e("ACCESS_CODES"))
    if e("TEST_MODE_CODE"):
        codes.setdefault(e("TEST_MODE_CODE"), "owner")
    return Settings(
        token_secret=e("TOKEN_SECRET"),
        test_mode_code=e("TEST_MODE_CODE"),
        access_codes=codes,
        allow_server_keys=e("ALLOW_SERVER_KEYS").lower() in ("1", "true", "yes"),
        ai_provider=provider if provider in PROVIDERS else "anthropic",
        anthropic_api_key=e("ANTHROPIC_API_KEY"),
        anthropic_model=e("ANTHROPIC_MODEL") or "claude-sonnet-5-5",
        gemini_api_key=e("GEMINI_API_KEY"),
        gemini_model=e("GEMINI_MODEL") or "gemini-3.5-flash",
        serpapi_api_key=e("SERPAPI_API_KEY"),
        apify_token=e("APIFY_TOKEN"),
        hibp_api_key=e("HIBP_API_KEY"),
    )
