import asyncio
from typing import Annotated, get_args

from fastmcp import FastMCP
from fastmcp.exceptions import ToolError
from pydantic import Field

from monobank_mcp.documents import database, store
from monobank_mcp.models import DocumentName, DocumentPages, SearchResult
from monobank_mcp.tools import READ

router = FastMCP("documents")

DOCUMENTS = (
    "terms: rules for personal clients; rates: fees, limits and interest rates for personal clients; "
    "terms-changes: what changed in the latest version; terms-monobusiness and rates-monobusiness: "
    "the same for business clients; rates-acquiring: fees for accepting payments"
)


@router.tool(annotations=READ)
async def search_documents(
    query: Annotated[
        str,
        Field(min_length=3, description="Question or key words in Ukrainian. Name the card or service if there is one"),
    ],
    document: Annotated[
        DocumentName | None, Field(description=f"Search one document for better results, or omit for all. {DOCUMENTS}")
    ] = None,
) -> SearchResult:
    """Find the 5 most relevant passages in monobank's official rules and tariffs, in the versions in force today.

    Usually enough to answer without read_document. The same fee differs between cards, so check
    that `section` names the right card or service. `|` separates table columns.
    """
    names = [document] if document else get_args(DocumentName)
    await store.update_all(names)
    return await asyncio.to_thread(database.search, names, query)


@router.tool(annotations=READ)
async def read_document(
    document: Annotated[DocumentName, Field(description=DOCUMENTS)],
    first_page: Annotated[int, Field(ge=1)] = 1,
    page_count: Annotated[int, Field(ge=1, le=5)] = 1,
) -> DocumentPages:
    """Read whole pages of an official document, when a passage from search_documents is cut off or needs context."""
    await store.update(document)
    found = await asyncio.to_thread(database.read, document, first_page, page_count)
    if not found.pages:
        raise ToolError(f"{document} has only {found.total_pages} pages")
    return found
