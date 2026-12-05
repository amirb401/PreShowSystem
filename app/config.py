"""Settings loaded from environment / .env. Missing optional keys become ""."""
import os
from dataclasses import dataclass
from functools import lru_cache

from dotenv import load_dotenv

PROVIDERS = {"anthropic", "gemini"}


@dataclass
class Settings:
    token_secret: str = ""
    test_mode_code: str = ""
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


@lru_cache
def get_settings() -> Settings:
    load_dotenv()
    e = lambda k, d="": os.getenv(k, d).strip()
    provider = e("AI_PROVIDER").lower()
    return Settings(
        token_secret=e("TOKEN_SECRET"),
        test_mode_code=e("TEST_MODE_CODE"),
        ai_provider=provider if provider in PROVIDERS else "anthropic",
        anthropic_api_key=e("ANTHROPIC_API_KEY"),
        anthropic_model=e("ANTHROPIC_MODEL") or "claude-sonnet-5-5",
        gemini_api_key=e("GEMINI_API_KEY"),
        gemini_model=e("GEMINI_MODEL") or "gemini-3.5-flash",
        serpapi_api_key=e("SERPAPI_API_KEY"),
        apify_token=e("APIFY_TOKEN"),
        hibp_api_key=e("HIBP_API_KEY"),
    )
