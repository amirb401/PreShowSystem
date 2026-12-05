"""Settings loaded from environment / .env. Missing optional keys become ""."""
import os
from dataclasses import dataclass
from functools import lru_cache

from dotenv import load_dotenv


@dataclass
class Settings:
    token_secret: str = ""
    test_mode_code: str = ""
    anthropic_api_key: str = ""
    anthropic_model: str = "claude-sonnet-5-5"
    serpapi_api_key: str = ""
    apify_token: str = ""
    hibp_api_key: str = ""


@lru_cache
def get_settings() -> Settings:
    load_dotenv()
    e = lambda k, d="": os.getenv(k, d).strip()
    return Settings(
        token_secret=e("TOKEN_SECRET"),
        test_mode_code=e("TEST_MODE_CODE"),
        anthropic_api_key=e("ANTHROPIC_API_KEY"),
        anthropic_model=e("ANTHROPIC_MODEL") or "claude-sonnet-5-5",
        serpapi_api_key=e("SERPAPI_API_KEY"),
        apify_token=e("APIFY_TOKEN"),
        hibp_api_key=e("HIBP_API_KEY"),
    )
