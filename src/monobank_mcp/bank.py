"""HTTP client for the monobank personal API."""

import httpx2
from fastmcp.exceptions import ToolError

from monobank_mcp.config import MONOBANK_TOKEN

client = httpx2.AsyncClient(
    base_url="https://api.monobank.ua",
    headers={"X-Token": MONOBANK_TOKEN},
    timeout=30,
)


async def request(method: str, path: str, body: dict | None = None) -> httpx2.Response:
    response = await client.request(method, path, json=body)
    if not response.is_success:
        raise ToolError(f"monobank API returned {response.status_code}: {response.text}")
    return response
