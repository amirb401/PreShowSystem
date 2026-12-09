"""Settings loaded from environment / .env. Missing optional keys become "".

On the shared website each person brings their own API keys (sent with every request, never stored);
server keys from .env are used only when ALLOW_SERVER_KEYS=true (the owner's laptop)."""
import os
from dataclasses import dataclass, field, replace
from functools import lru_cache

from dotenv import dotenv_values, find_dotenv, load_dotenv

PROVIDERS = {"anthropic", "gemini"}
USER_KEY_FIELDS = ("anthropic_api_key", "gemini_api_key", "serpapi_api_key", "apify_token", "hibp_api_key")
MAX_KEY_LEN = 300
# AI settings come only from the .env file when one exists (a work shell may hold a proxy URL/keys);
# os.environ is used only when there is no .env (Render).
AI_VARS = ("AI_PROVIDER", "ANTHROPIC_API_KEY", "ANTHROPIC_MODEL", "ANTHROPIC_BASE_URL",
           "GEMINI_API_KEY", "GEMINI_MODEL", "GEMINI_BASE_URL")


@dataclass
class Settings:
    token_secret: str = ""
    test_mode_code: str = ""
    access_codes: dict = field(default_factory=dict)  # code -> person's name
    allow_server_keys: bool = False
    ai_provider: str = "anthropic"
    anthropic_api_key: str = ""
    anthropic_model: str = "claude-sonnet-5-5"
    anthropic_base_url: str = "https://api.anthropic.com"
    gemini_api_key: str = ""
    gemini_model: str = "gemini-3.5-flash"
    gemini_base_url: str = "https://generativelanguage.googleapis.com/"
    serpapi_api_key: str = ""
    apify_token: str = ""
    hibp_api_key: str = ""
    maigret_cmd: str = ""
    numint_cmd: str = ""
    ghunt_cmd: str = ""
    enable_gravatar: bool = True
    enable_wayback: bool = True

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


def _flag(name: str, default: bool = True) -> bool:
    v = os.getenv(name)
    if v is None or not v.strip():
        return default
    return v.strip().lower() not in ("0", "false", "no", "off")


def _env_path() -> str:
    return find_dotenv(usecwd=True)


@lru_cache
def get_settings() -> Settings:
    path = _env_path()
    if path:
        load_dotenv(path, override=True)
    file_vals = dotenv_values(path) if path else None
    e = lambda k, d="": os.getenv(k, d).strip()
    ai = lambda k: ((file_vals.get(k) or "") if file_vals is not None else os.getenv(k, "")).strip()
    provider = ai("AI_PROVIDER").lower()
    codes = _parse_codes(e("ACCESS_CODES"))
    if e("TEST_MODE_CODE"):
        codes.setdefault(e("TEST_MODE_CODE"), "owner")
    return Settings(
        token_secret=e("TOKEN_SECRET"),
        test_mode_code=e("TEST_MODE_CODE"),
        access_codes=codes,
        allow_server_keys=e("ALLOW_SERVER_KEYS").lower() in ("1", "true", "yes"),
        ai_provider=provider if provider in PROVIDERS else "anthropic",
        anthropic_api_key=ai("ANTHROPIC_API_KEY"),
        anthropic_model=ai("ANTHROPIC_MODEL") or "claude-sonnet-5-5",
        anthropic_base_url=ai("ANTHROPIC_BASE_URL") or Settings.anthropic_base_url,
        gemini_api_key=ai("GEMINI_API_KEY"),
        gemini_model=ai("GEMINI_MODEL") or "gemini-3.5-flash",
        gemini_base_url=ai("GEMINI_BASE_URL") or Settings.gemini_base_url,
        serpapi_api_key=e("SERPAPI_API_KEY"),
        apify_token=e("APIFY_TOKEN"),
        hibp_api_key=e("HIBP_API_KEY"),
        maigret_cmd=e("MAIGRET_CMD"),
        numint_cmd=e("NUMINT_CMD"),
        ghunt_cmd=e("GHUNT_CMD"),
        enable_gravatar=_flag("ENABLE_GRAVATAR"),
        enable_wayback=_flag("ENABLE_WAYBACK"),
    )
