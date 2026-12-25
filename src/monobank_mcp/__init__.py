import os
import secrets
import time
from typing import Annotated, Any, Literal, NotRequired, TypedDict

import httpx2
from fastmcp import FastMCP
from fastmcp.exceptions import ToolError
from fastmcp.server.auth import AccessToken, TokenVerifier
from pydantic import AwareDatetime, Field

client = httpx2.AsyncClient(
    base_url="https://api.monobank.ua",
    headers={"X-Token": os.environ["MONOBANK_TOKEN"]},
    timeout=30,
)

MCP_TOKEN = os.environ["MCP_TOKEN"]
if not MCP_TOKEN:
    raise SystemExit("MCP_TOKEN must not be empty")


class EnvTokenVerifier(TokenVerifier):
    async def verify_token(self, token: str) -> AccessToken | None:
        if secrets.compare_digest(token.encode(), MCP_TOKEN.encode()):
            return AccessToken(token=token, client_id="owner", scopes=[])
        return None


mcp = FastMCP(
    "monobank",
    auth=EnvTokenVerifier(),
    instructions=(
        "Access to the user's monobank account. All money amounts are integers in minor "
        "units (kopiykas, cents). Currencies are numeric ISO 4217 codes (980 UAH, 840 USD, "
        "978 EUR). Times in responses are Unix seconds. get_client_info and get_statement "
        "are each limited to one call per 60 seconds: reuse earlier results, and wait "
        "before retrying on a 429 error."
    ),
)

READ = {"readOnlyHint": True}
WRITE = {"readOnlyHint": False, "destructiveHint": True}


class Receiver(TypedDict):
    """Fill only the fields that match `type`."""

    type: Literal["iban", "card", "phone"]
    iban: NotRequired[Annotated[str, Field(description="UA + 27 digits")]]
    name: NotRequired[Annotated[str, Field(description="iban only: must match the company's registered name")]]
    code: NotRequired[Annotated[str, Field(description="iban only: EDRPOU / RNOKPP code")]]
    card: NotRequired[Annotated[str, Field(description="13-19 digits")]]
    phone: NotRequired[Annotated[str, Field(description="0XXXXXXXXX or 380XXXXXXXXX")]]


async def request(method: str, path: str, body: dict | None = None) -> httpx2.Response:
    response = await client.request(method, path, json=body)
    if not response.is_success:
        raise ToolError(f"monobank API returned {response.status_code}: {response.text}")
    return response


@mcp.tool(annotations=READ)
async def get_currency_rates() -> list[dict[str, Any]]:
    """Get monobank exchange rates. Updated at most once every 5 minutes."""
    return (await request("GET", "/bank/currency")).json()


@mcp.tool(annotations=READ)
async def get_bank_public_key() -> dict[str, Any]:
    """Get the bank's public key, its id and the server time."""
    return (await request("GET", "/bank/sync")).json()


@mcp.tool(annotations=READ)
async def get_client_info() -> dict[str, Any]:
    """Get the client's name, accounts, jars and balances. Account and jar ids are used by get_statement."""
    return (await request("GET", "/personal/client-info")).json()


@mcp.tool(annotations=READ)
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
    return (await request("GET", f"/personal/statement/{account}/{start}/{end}")).json()


@mcp.tool(annotations=WRITE)
async def set_webhook(
    url: Annotated[str, Field(pattern=r"^(https://.+)?$", description="https:// URL; empty string disables the webhook")],
) -> str:
    """Replace the URL that receives every new transaction. Use only when the user explicitly asks.

    The bank checks the URL with a GET request that must return 200.
    """
    await request("POST", "/personal/webhook", {"webHookUrl": url})
    return "ok"


@mcp.tool(annotations=WRITE)
async def create_payment(
    external_id: Annotated[
        str,
        Field(max_length=50, description="Unique payment id. Reuse the same one when retrying: duplicates are rejected for 24 hours"),
    ],
    receiver: Receiver,
    amount: Annotated[int, Field(ge=100, description="Amount in kopiykas: 15000 is 150 UAH")],
    purpose: Annotated[str, Field(min_length=3, max_length=420)],
    callback_url: Annotated[
        str | None, Field(max_length=2000, description="URL that receives the final payment status")
    ] = None,
) -> dict[str, Any]:
    """Create a UAH payment from the client's card. Use only when the user explicitly asks.

    The client must confirm it in the monobank app within 3 minutes. A 403 means payments
    are not enabled for this token at https://api.monobank.ua/.
    """
    body = {"externalId": external_id, "receiver": receiver, "amount": amount, "purpose": purpose}
    if callback_url:
        body["callbackUrl"] = callback_url
    try:
        response = await request("POST", "/personal/payment/create", body)
    except httpx2.TransportError as error:
        # FastMCP's own timeout message says "please retry", which could create a second payment.
        raise ToolError(
            "No answer from monobank, so the payment may already exist. Ask the user to check the "
            f"monobank app before retrying, and retry only with the same external_id: {external_id}"
        ) from error
    return response.json()


@mcp.tool(annotations=READ)
async def get_payment_status(payment_id: str) -> dict[str, Any]:
    """Get a payment's status by the paymentId that create_payment returned."""
    return (await request("POST", "/personal/payment/status", {"paymentId": payment_id})).json()


@mcp.tool(annotations=WRITE)
async def cancel_payment(payment_id: str) -> dict[str, Any]:
    """Cancel a payment that is still awaiting the client's confirmation."""
    return (await request("POST", "/personal/payment/cancel", {"paymentId": payment_id})).json()


def main() -> None:
    # The container binds 0.0.0.0, which turns FastMCP's DNS rebinding guard off by default.
    mcp.run(transport="http", host="0.0.0.0", port=8000, stateless_http=True, host_origin_protection=True)
