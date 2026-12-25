from typing import Annotated, Any

import httpx2
from fastmcp import FastMCP
from fastmcp.exceptions import ToolError
from pydantic import Field

from monobank_mcp import bank
from monobank_mcp.models import Receiver
from monobank_mcp.tools import READ, WRITE

router = FastMCP("payments")


@router.tool(annotations=WRITE)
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
        response = await bank.request("POST", "/personal/payment/create", body)
    except httpx2.TransportError as error:
        # FastMCP's own timeout message says "please retry", which could create a second payment.
        raise ToolError(
            "No answer from monobank, so the payment may already exist. Ask the user to check the "
            f"monobank app before retrying, and retry only with the same external_id: {external_id}"
        ) from error
    return response.json()


@router.tool(annotations=READ)
async def get_payment_status(payment_id: str) -> dict[str, Any]:
    """Get a payment's status by the paymentId that create_payment returned."""
    return (await bank.request("POST", "/personal/payment/status", {"paymentId": payment_id})).json()


@router.tool(annotations=WRITE)
async def cancel_payment(payment_id: str) -> dict[str, Any]:
    """Cancel a payment that is still awaiting the client's confirmation."""
    return (await bank.request("POST", "/personal/payment/cancel", {"paymentId": payment_id})).json()
