"""Documents and their search index in one SQLite file."""

import logging
import re
from collections import defaultdict
from collections.abc import AsyncIterator, Iterable
from contextlib import asynccontextmanager

import aiosqlite
import numpy as np

from monobank_mcp.config import DATA_DIR
from monobank_mcp.documents import embeddings
from monobank_mcp.models import DocumentName, DocumentPages, FoundPassage, Passage, SearchResult, Source

logger = logging.getLogger(__name__)

# Raise the number when pdf.py or the tables change, so documents are read again.
FILE = DATA_DIR / "documents-v1.db"

# The trigram index compares three-letter pieces of words, because Ukrainian endings change:
# "комісія" and "комісії" still share most pieces.
SCHEMA = """
CREATE TABLE IF NOT EXISTS documents (name TEXT PRIMARY KEY, file_name TEXT, in_force_from TEXT, url TEXT);
CREATE TABLE IF NOT EXISTS pages (name TEXT, number INTEGER, text TEXT, PRIMARY KEY (name, number));
CREATE VIRTUAL TABLE IF NOT EXISTS passages USING fts5(
    name UNINDEXED, page UNINDEXED, section UNINDEXED, text UNINDEXED,
    section_words, text_words, tokenize = 'trigram'
);
-- Keyed by text, so a new version of a document only needs vectors for the passages that changed.
CREATE TABLE IF NOT EXISTS vectors (text TEXT PRIMARY KEY, vector BLOB NOT NULL);
"""
# What a vector is made from: the same fee differs between cards, so the section matters.
VECTOR_TEXT = "section || char(10) || text"
VECTOR_BATCH = 4
CANDIDATES = 50

# The PDFs mix apostrophe characters and sometimes use a Latin "i" inside Ukrainian words.
SAME_LETTERS = str.maketrans({"’": "'", "ʼ": "'", "`": "'", "i": "і"})


@asynccontextmanager
async def connect() -> AsyncIterator[aiosqlite.Connection]:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    async with aiosqlite.connect(FILE) as db:
        await db.executescript(SCHEMA)
        yield db


async def fetch_one(db: aiosqlite.Connection, query: str, name: DocumentName) -> aiosqlite.Row | None:
    async with db.execute(query, (name,)) as cursor:
        return await cursor.fetchone()


def words(text: str) -> str:
    """Lowercase words with one space around each, so that a piece can also mark where a word starts or ends."""
    return f" {' '.join(re.findall(r"[\w']+", text.lower().translate(SAME_LETTERS)))} "


async def stored_file_name(name: DocumentName) -> str | None:
    async with connect() as db:
        row = await fetch_one(db, "SELECT file_name FROM documents WHERE name = ?", name)
    return row and row[0]


async def save(
    name: DocumentName, file_name: str, in_force_from: str, url: str, pages: list[str], passages: list[Passage]
) -> None:
    """Replace the stored version of a document."""
    async with connect() as db:
        for table in ("documents", "pages", "passages"):
            await db.execute(f"DELETE FROM {table} WHERE name = ?", (name,))
        await db.execute("INSERT INTO documents VALUES (?, ?, ?, ?)", (name, file_name, in_force_from, url))
        await db.executemany("INSERT INTO pages VALUES (?, ?, ?)", ((name, i, page) for i, page in enumerate(pages, 1)))
        # A generator, so that aiosqlite prepares the words in its own thread and not in the event loop.
        await db.executemany(
            "INSERT INTO passages VALUES (?, ?, ?, ?, ?, ?)",
            ((name, p.page, p.section, p.text, words(p.section), words(p.text)) for p in passages),
        )
        await db.commit()  # everything at once: a crash before this keeps the old version


async def source(db: aiosqlite.Connection, name: DocumentName) -> Source:
    in_force_from, url = await fetch_one(db, "SELECT in_force_from, url FROM documents WHERE name = ?", name)
    (total_pages,) = await fetch_one(db, "SELECT count(*) FROM pages WHERE name = ?", name)
    return Source(in_force_from=in_force_from, url=url, total_pages=total_pages)


async def read(name: DocumentName, first_page: int, page_count: int) -> DocumentPages:
    async with connect() as db:
        rows = await db.execute_fetchall(
            "SELECT number, text FROM pages WHERE name = ? AND number >= ? ORDER BY number LIMIT ?",
            (name, first_page, page_count),
        )
        return DocumentPages(**(await source(db, name)).model_dump(), pages=dict(rows))


async def add_missing_vectors() -> None:
    """Compute vectors for new passages. Every batch is saved, so an interrupted run continues where it stopped."""
    async with connect() as db:
        await db.execute(f"DELETE FROM vectors WHERE text NOT IN (SELECT {VECTOR_TEXT} FROM passages)")
        await db.commit()
        rows = await db.execute_fetchall(
            f"SELECT DISTINCT {VECTOR_TEXT} FROM passages WHERE {VECTOR_TEXT} NOT IN (SELECT text FROM vectors)"
        )
        texts = [text for (text,) in rows]
        for start in range(0, len(texts), VECTOR_BATCH):
            batch = texts[start : start + VECTOR_BATCH]
            vectors = await embeddings.embed(batch)
            await db.executemany(
                "INSERT OR REPLACE INTO vectors VALUES (?, ?)",
                [(text, vector.tobytes()) for text, vector in zip(batch, vectors)],
            )
            await db.commit()


async def search_words(db: aiosqlite.Connection, names: list[DocumentName], query: str) -> list[FoundPassage]:
    pieces = {f" {word} "[i : i + 3] for word in words(query).split() for i in range(len(word))}
    rows = await db.execute_fetchall(
        f"""SELECT name, page, section, text FROM passages
        WHERE passages MATCH ? AND name IN ({", ".join("?" * len(names))})
        ORDER BY rank LIMIT ?""",
        (" OR ".join(f'"{piece}"' for piece in pieces), *names, CANDIDATES),
    )
    return [FoundPassage(document=name, page=page, section=section, text=text) for name, page, section, text in rows]


async def search_meaning(db: aiosqlite.Connection, names: list[DocumentName], query: str) -> list[FoundPassage]:
    rows = list(
        await db.execute_fetchall(
            f"""SELECT name, page, section, passages.text, vector
            FROM passages JOIN vectors ON vectors.text = section || char(10) || passages.text
            WHERE name IN ({", ".join("?" * len(names))})""",
            names,
        )
    )
    if not rows:  # not indexed yet: do not wait for the model
        return []
    try:
        [query_vector] = await embeddings.embed([embeddings.QUERY_PREFIX + query])
    except Exception:  # words alone still give an answer
        logger.exception("Could not search by meaning, used words only")
        return []
    # shortcut: compares with every vector, fine for thousands of passages; use sqlite-vec for hundreds of thousands
    vectors = np.frombuffer(b"".join(row[4] for row in rows), dtype=np.float32).reshape(len(rows), -1)
    best = np.argsort(-(vectors @ query_vector))[:CANDIDATES]
    return [
        FoundPassage(document=name, page=page, section=section, text=text)
        for name, page, section, text, _ in (rows[i] for i in best)
    ]


def merge(*rankings: list[FoundPassage]) -> list[FoundPassage]:
    """Reciprocal rank fusion: passages that are high in several rankings come first."""
    scores: defaultdict[tuple[str, str], float] = defaultdict(float)
    found: dict[tuple[str, str], FoundPassage] = {}
    for ranking in rankings:
        # The terms repeat parts of the tariffs word for word: count and return such a passage once.
        unique: dict[tuple[str, str], FoundPassage] = {}
        for passage in ranking:
            unique.setdefault((passage.section, passage.text), passage)
        for rank, (key, passage) in enumerate(unique.items(), 1):
            scores[key] += 1 / (60 + rank)
            found.setdefault(key, passage)
    return sorted(found.values(), key=lambda passage: -scores[passage.section, passage.text])


async def search(names: Iterable[DocumentName], query: str, limit: int = 5) -> SearchResult:
    names = list(names)
    if not words(query).strip():
        return SearchResult(sources={}, passages=[])
    async with connect() as db:
        rankings = [await search_words(db, names, query), await search_meaning(db, names, query)]
        passages = merge(*rankings)[:limit]
        sources = {name: await source(db, name) for name in dict.fromkeys(passage.document for passage in passages)}
    return SearchResult(sources=sources, passages=passages)
