"""Keep the version of each document that is in force today on disk."""

import asyncio
import logging
from collections import defaultdict
from collections.abc import Collection
from datetime import datetime
from typing import get_args
from zoneinfo import ZoneInfo

import httpx2
from fastmcp.exceptions import ToolError

from monobank_mcp.documents import database, pdf
from monobank_mcp.models import DocumentName, DocumentVersion

# Separate from the API client, so the X-Token header never goes to the website.
site = httpx2.AsyncClient(base_url="https://monobank.ua", timeout=60)

logger = logging.getLogger(__name__)
locks: defaultdict[DocumentName, asyncio.Lock] = defaultdict(asyncio.Lock)
indexing: asyncio.Task[None] | None = None


async def fetch(path: str) -> httpx2.Response:
    try:
        response = await site.get(path)
    except httpx2.TransportError as error:
        raise ToolError(f"No answer from monobank.ua for {path}") from error
    if not response.is_success:
        raise ToolError(f"monobank.ua returned {response.status_code} for {path}")
    return response


async def current_version(name: DocumentName) -> DocumentVersion:
    entries = (await fetch(f"/api/info/versioning-docs/{name}")).json().get("result") or []
    versions = [DocumentVersion.model_validate(entry) for entry in entries]
    today = datetime.now(ZoneInfo("Europe/Kyiv")).date().isoformat()
    # The bank may publish the next version before it takes effect.
    in_force = [version for version in versions if version.in_force_from <= today]
    if not in_force:
        raise ToolError(f"monobank.ua lists no version of {name} in force today")
    return max(in_force, key=lambda version: version.in_force_from)


async def update(name: DocumentName) -> None:
    """Ask the bank which version is in force, and download it only if it is not the one on disk."""
    async with locks[name]:  # parallel calls must not download the same file twice
        version = await current_version(name)
        if await database.stored_file_name(name) == version.file_name:
            return
        response = await fetch(f"/pdf/{version.file_name}")
        pages, passages = await pdf.extract(response.content)
        await database.save(name, version.file_name, version.in_force_from, str(response.url), pages, passages)


async def update_all(required: Collection[DocumentName]) -> None:
    """Update every document, but fail only for the required ones.

    Search needs all of them on disk even to search one: it ranks words by how rare they are in the whole index.
    """
    names = get_args(DocumentName)
    results = await asyncio.gather(*map(update, names), return_exceptions=True)
    for name, result in zip(names, results):
        if name in required and isinstance(result, BaseException):
            raise result


async def index() -> None:
    try:
        await database.add_missing_vectors()
    except Exception:  # for example, no network to download the model; the next search tries again
        logger.exception("Could not index documents by meaning, search uses words only")


def start_indexing() -> None:
    """Index new passages in the background: the first time takes minutes, longer than MCP clients wait."""
    global indexing
    if indexing is None or indexing.done():
        indexing = asyncio.create_task(index())
