"""Minimal Apify client: run an actor synchronously and return its dataset items."""
import httpx


async def run_actor(actor: str, payload: dict, token: str, client: httpx.AsyncClient, timeout_s: int = 110) -> list[dict]:
    res = await client.post(
        f"https://api.apify.com/v2/acts/{actor}/run-sync-get-dataset-items",
        params={"timeout": str(timeout_s), "format": "json", "clean": "true"},
        headers={"Authorization": f"Bearer {token}"}, json=payload, timeout=timeout_s + 10,
    )
    res.raise_for_status()
    data = res.json()
    return [d for d in data if isinstance(d, dict) and not d.get("error")] if isinstance(data, list) else []
