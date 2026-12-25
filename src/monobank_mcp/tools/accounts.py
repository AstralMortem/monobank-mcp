import time
from typing import Annotated, Any

from fastmcp import FastMCP
from pydantic import AwareDatetime, Field

from monobank_mcp import bank
from monobank_mcp.tools import READ, WRITE

router = FastMCP("accounts")


@router.tool(annotations=READ)
async def get_currency_rates() -> list[dict[str, Any]]:
    """Get monobank exchange rates. Updated at most once every 5 minutes."""
    return (await bank.request("GET", "/bank/currency")).json()


@router.tool(annotations=READ)
async def get_bank_public_key() -> dict[str, Any]:
    """Get the bank's public key, its id and the server time."""
    return (await bank.request("GET", "/bank/sync")).json()


@router.tool(annotations=READ)
async def get_client_info() -> dict[str, Any]:
    """Get the client's name, accounts, jars and balances. Account and jar ids are used by get_statement."""
    return (await bank.request("GET", "/personal/client-info")).json()


@router.tool(annotations=READ)
async def get_statement(
    from_time: Annotated[AwareDatetime, Field(description="ISO 8601 with UTC offset")],
    to_time: Annotated[
        AwareDatetime | None, Field(description="ISO 8601 with UTC offset; defaults to now")
    ] = None,
    account: Annotated[
        str, Field(pattern=r"^[A-Za-z0-9_-]+$", description="Account or jar id; 0 is the default account")
    ] = "0",
) -> list[dict[str, Any]]:
    """Get transactions for a period of at most 31 days + 1 hour, up to 500 per call.

    If exactly 500 are returned, call again with to_time set to the oldest one's time
    and drop duplicates by id.
    """
    start = int(from_time.timestamp())
    end = int(to_time.timestamp() if to_time else time.time())
    return (await bank.request("GET", f"/personal/statement/{account}/{start}/{end}")).json()


@router.tool(annotations=WRITE)
async def set_webhook(
    url: Annotated[str, Field(pattern=r"^(https://.+)?$", description="https:// URL; empty string disables the webhook")],
) -> str:
    """Replace the URL that receives every new transaction. Use only when the user explicitly asks.

    The bank checks the URL with a GET request that must return 200.
    """
    await bank.request("POST", "/personal/webhook", {"webHookUrl": url})
    return "ok"
