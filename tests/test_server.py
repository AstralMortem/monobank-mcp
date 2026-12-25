import asyncio
import json
import os

os.environ["MONOBANK_TOKEN"] = "test-token"
os.environ["MCP_TOKEN"] = "mcp-secret"

import httpx2
from fastmcp import Client

import monobank_mcp

seen: list[httpx2.Request] = []


def bank(request: httpx2.Request) -> httpx2.Response:
    seen.append(request)
    if request.url.path == "/personal/client-info":
        return httpx2.Response(429, json={"errorDescription": "Too many requests"})
    if request.url.path.startswith("/personal/statement/"):
        return httpx2.Response(200, json=[{"id": "tx1", "amount": -100}])
    if b"no-answer" in request.content:
        raise httpx2.ReadTimeout("", request=request)
    return httpx2.Response(200, json={"paymentId": "p1"})


async def run() -> None:
    monobank_mcp.client = httpx2.AsyncClient(
        base_url="https://api.monobank.ua",
        headers=monobank_mcp.client.headers,
        transport=httpx2.MockTransport(bank),
    )
    async with Client(monobank_mcp.mcp) as mcp:

        async def call(tool: str, **args):
            return await mcp.call_tool(tool, args, raise_on_error=False)

        period = {"from_time": "2026-01-01T00:00:00+02:00", "to_time": "2026-01-02T00:00:00+02:00"}
        assert not (await call("get_statement", **period)).is_error
        assert seen[-1].url.path == "/personal/statement/0/1767218400/1767304800"
        assert seen[-1].headers["X-Token"] == "test-token"

        receiver = {"type": "phone", "phone": "380501234567"}
        payment = {"external_id": "e1", "receiver": receiver, "amount": 100, "purpose": "test"}
        assert not (await call("create_payment", **payment)).is_error
        assert json.loads(seen[-1].content) == {
            "externalId": "e1", "receiver": receiver, "amount": 100, "purpose": "test",
        }

        unanswered = await call("create_payment", **{**payment, "external_id": "no-answer"})
        assert unanswered.is_error and "same external_id: no-answer" in unanswered.content[0].text

        limited = await call("get_client_info")
        assert limited.is_error and "429" in limited.content[0].text

        sent = len(seen)
        assert (await call("get_statement", **period, account="../client-info")).is_error
        assert (await call("get_statement", from_time="2026-01-01T00:00:00")).is_error
        assert (await call("set_webhook", url="http://example.com")).is_error
        assert (await call("create_payment", **{**payment, "amount": 99})).is_error
        assert len(seen) == sent, "invalid input must not reach the bank"


async def run_auth() -> None:
    app = monobank_mcp.mcp.http_app(stateless_http=True)
    initialize = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "initialize",
        "params": {
            "protocolVersion": "2025-06-18",
            "capabilities": {},
            "clientInfo": {"name": "test", "version": "1"},
        },
    }
    async with (
        app.router.lifespan_context(app),
        httpx2.AsyncClient(transport=httpx2.ASGITransport(app=app), base_url="http://localhost") as http,
    ):
        for authorization, status in [
            (None, 401),
            ("Bearer ", 401),
            ("Bearer wrong", 401),
            ("Bearer test-token", 401),
            ("Bearer mcp-secret", 200),
        ]:
            headers = {"Accept": "application/json, text/event-stream"}
            if authorization is not None:
                headers["Authorization"] = authorization
            response = await http.post("/mcp", json=initialize, headers=headers)
            assert response.status_code == status, (authorization, response.status_code)


def test_server() -> None:
    asyncio.run(run())


def test_auth() -> None:
    asyncio.run(run_auth())


if __name__ == "__main__":
    test_server()
    test_auth()
    print("ok")
