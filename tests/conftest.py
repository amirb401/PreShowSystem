import httpx
import pytest
from app.config import Settings
from app.inputs import ScanInput


@pytest.fixture
def settings():
    return Settings(token_secret="s" * 32, test_mode_code="pw", anthropic_api_key="k",
                    serpapi_api_key="serp", apify_token="apify", hibp_api_key="hibp")


@pytest.fixture
def full_input():
    return ScanInput(name="Dana Levi", phone="+972501234567", email="d@x.co", usernames=["dl"])


@pytest.fixture
async def client():
    async with httpx.AsyncClient() as c:
        yield c


@pytest.fixture(autouse=True)
def _reset_login_guard():
    from app import main
    main.FAILED.clear()
    yield
    main.FAILED.clear()
