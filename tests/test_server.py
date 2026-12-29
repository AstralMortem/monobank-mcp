import asyncio
import json
import os
import tempfile

os.environ["MONOBANK_TOKEN"] = "test-token"
os.environ["MCP_TOKEN"] = "mcp-secret"
data_dir = tempfile.TemporaryDirectory()
os.environ["DATA_DIR"] = data_dir.name

import httpx2
import numpy as np
from fastmcp import Client

from monobank_mcp import bank
from monobank_mcp.documents import database, embeddings, pdf, store
from monobank_mcp.models import FoundPassage
from monobank_mcp.server import mcp as mcp_server

seen: list[httpx2.Request] = []


def bank_api(request: httpx2.Request) -> httpx2.Response:
    seen.append(request)
    if request.url.path == "/personal/client-info":
        return httpx2.Response(429, json={"errorDescription": "Too many requests"})
    if request.url.path.startswith("/personal/statement/"):
        return httpx2.Response(200, json=[{"id": "tx1", "amount": -100}])
    if b"no-answer" in request.content:
        raise httpx2.ReadTimeout("", request=request)
    return httpx2.Response(200, json={"paymentId": "p1"})


async def run() -> None:
    bank.client = httpx2.AsyncClient(
        base_url="https://api.monobank.ua",
        headers=bank.client.headers,
        transport=httpx2.MockTransport(bank_api),
    )
    async with Client(mcp_server) as mcp:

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


LAYOUT = """\
                    Біла картка
Зняття готівки за карткою           2% від суми зняття
\f                    Дитяча картка
Зняття готівки за карткою           Безкоштовно
Санкції за порушення зобов’язань    50 грн
                                    100 грн
\f                    Депозит
Строк розміщення                    12 місяців
\f                    Розстрочка
Кількість платежів                  до 24
\f                    Благодійність
Внесок на збір                      Без обмежень
"""
# As in the real tariffs, one title is bold and the other is only larger.
XML = """\
<page number="1"><fontspec id="0" size="22"/><fontspec id="1" size="16"/>
<text top="1" font="0"><b>Біла картка</b></text><text top="2" font="1">Зняття готівки за карткою</text></page>
<page number="2"><text top="1" font="0">Дитяча картка</text>
<text top="2" font="1">Зняття готівки за карткою</text></page>
<page number="3"><text top="1" font="0">Депозит</text><text top="2" font="1">Строк розміщення</text></page>
<page number="4"><text top="1" font="0">Розстрочка</text><text top="2" font="1">Кількість платежів</text></page>
<page number="5"><text top="1" font="0">Благодійність</text><text top="2" font="1">Внесок на збір</text></page>
"""


async def run_documents() -> None:
    requests: list[str] = []
    versions = [
        {"fileName": "future.pdf", "dtFrom": "2999-01-01"},
        {"fileName": "current.pdf", "dtFrom": "2026-01-01", "dtTo": "2998-12-31"},
        {"fileName": "old.pdf", "dtFrom": "2020-01-01", "dtTo": "2025-12-31"},
    ]

    def website(request: httpx2.Request) -> httpx2.Response:
        assert "X-Token" not in request.headers
        requests.append(request.url.path)
        if request.url.path == "/api/info/versioning-docs/rates":
            return httpx2.Response(200, json={"result": versions})
        if request.url.path in ("/pdf/current.pdf", "/pdf/newer.pdf"):
            return httpx2.Response(200, content=b"pdf")
        return httpx2.Response(404)

    async def extract(content: bytes):
        return pdf.parse(LAYOUT, XML)

    embedded: list[str] = []
    model_works = False

    async def embed(texts):
        """A model that knows one synonym: a kid is a child."""
        if not model_works:
            raise OSError("no network")
        embedded.extend(texts)
        return np.array([[1, 0] if "Дитяча" in text or "kid" in text else [0, 1] for text in texts], dtype=np.float32)

    embeddings.embed = embed
    store.site = httpx2.AsyncClient(base_url="https://monobank.ua", transport=httpx2.MockTransport(website))
    pdf.extract = extract
    async with Client(mcp_server) as mcp:

        async def call(tool: str, **args):
            return await mcp.call_tool(tool, args, raise_on_error=False)

        async def top(query: str) -> dict:
            result = await call("search_documents", document="rates", query=query)
            return result.structured_content["passages"][0]

        results = await asyncio.gather(*[call("read_document", document="rates") for _ in range(3)])
        assert not any(result.is_error for result in results)
        assert requests.count("/pdf/current.pdf") == 1, "parallel calls must share one download"

        # The same row exists for both cards: the section decides which fee is right.
        assert (await top("зняти готівку з дитячої картки"))["section"] == "Дитяча картка"
        assert (await top("зняти готівку з білої картки"))["section"] == "Біла картка"
        passage = await top("порушення зобов'язання")
        assert passage["page"] == 2 and passage["text"].endswith("| 50 грн\n| 100 грн")
        assert requests.count("/pdf/current.pdf") == 1, "an unchanged version must not be downloaded again"

        # Everything above worked without the model. Now it answers a question that shares no words with the passage.
        await store.indexing
        assert not (await call("search_documents", document="rates", query="kid")).structured_content["passages"]
        await store.indexing
        model_works = True
        await call("search_documents", document="rates", query="kid")
        await store.indexing
        assert len(embedded) == 5, "every passage once"
        assert (await top("kid"))["section"] == "Дитяча картка"
        await store.indexing
        assert embedded[5:] == ["query: kid"], "passages must not be embedded again"
        model_works = False
        assert (await top("зняти готівку з білої картки"))["section"] == "Біла картка", "words must be enough"

        versions.insert(1, {"fileName": "newer.pdf", "dtFrom": "2026-02-01"})
        read = (await call("read_document", document="rates", first_page=2, page_count=5)).structured_content
        assert read["in_force_from"] == "2026-02-01" and read["url"].endswith("/pdf/newer.pdf")
        assert list(read["pages"]) == ["2", "3", "4", "5"]
        assert "/pdf/future.pdf" not in requests

        assert not (await call("search_documents", document="rates", query="???")).structured_content["passages"]
        assert (await call("read_document", document="rates", first_page=6)).is_error
        for tool, args in [("read_document", {}), ("search_documents", {"query": "депозит"})]:
            assert (await call(tool, document="terms", **args)).is_error, "terms is not available here"


def test_merge() -> None:
    a, b, c = (FoundPassage(document="rates", page=1, section="", text=text) for text in "abc")
    a_in_terms = a.model_copy(update={"document": "terms"})
    assert database.merge([a, b, a_in_terms], [c, b]) == [b, a, c]
    assert database.merge([a, b], []) == [a, b]


async def run_auth() -> None:
    app = mcp_server.http_app(stateless_http=True)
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


def test_documents() -> None:
    asyncio.run(run_documents())


def test_auth() -> None:
    asyncio.run(run_auth())


if __name__ == "__main__":
    test_server()
    test_documents()
    test_merge()
    test_auth()
    print("ok")
