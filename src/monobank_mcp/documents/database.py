"""Documents and their search index in one SQLite file."""

import re
import sqlite3
from collections.abc import Iterable, Iterator
from contextlib import contextmanager

from monobank_mcp.config import DATA_DIR
from monobank_mcp.models import DocumentName, DocumentPages, FoundPassage, Passage, SearchResult, Source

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
"""

# The PDFs mix apostrophe characters and sometimes use a Latin "i" inside Ukrainian words.
SAME_LETTERS = str.maketrans({"’": "'", "ʼ": "'", "`": "'", "i": "і"})


@contextmanager
def connect() -> Iterator[sqlite3.Connection]:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(FILE)
    try:
        connection.executescript(SCHEMA)
        with connection:  # one transaction: a crash cannot leave half a document
            yield connection
    finally:
        connection.close()


def words(text: str) -> str:
    """Lowercase words with one space around each, so that a piece can also mark where a word starts or ends."""
    return f" {' '.join(re.findall(r"[\w']+", text.lower().translate(SAME_LETTERS)))} "


def stored_file_name(name: DocumentName) -> str | None:
    with connect() as db:
        row = db.execute("SELECT file_name FROM documents WHERE name = ?", (name,)).fetchone()
    return row and row[0]


def save(
    name: DocumentName, file_name: str, in_force_from: str, url: str, pages: list[str], passages: list[Passage]
) -> None:
    """Replace the stored version of a document."""
    with connect() as db:
        for table in ("documents", "pages", "passages"):
            db.execute(f"DELETE FROM {table} WHERE name = ?", (name,))
        db.execute("INSERT INTO documents VALUES (?, ?, ?, ?)", (name, file_name, in_force_from, url))
        db.executemany("INSERT INTO pages VALUES (?, ?, ?)", [(name, i, page) for i, page in enumerate(pages, 1)])
        db.executemany(
            "INSERT INTO passages VALUES (?, ?, ?, ?, ?, ?)",
            [(name, p.page, p.section, p.text, words(p.section), words(p.text)) for p in passages],
        )


def source(db: sqlite3.Connection, name: DocumentName) -> Source:
    in_force_from, url = db.execute("SELECT in_force_from, url FROM documents WHERE name = ?", (name,)).fetchone()
    (total_pages,) = db.execute("SELECT count(*) FROM pages WHERE name = ?", (name,)).fetchone()
    return Source(in_force_from=in_force_from, url=url, total_pages=total_pages)


def read(name: DocumentName, first_page: int, page_count: int) -> DocumentPages:
    with connect() as db:
        rows = db.execute(
            "SELECT number, text FROM pages WHERE name = ? AND number >= ? ORDER BY number LIMIT ?",
            (name, first_page, page_count),
        )
        return DocumentPages(**source(db, name).model_dump(), pages=dict(rows.fetchall()))


def search(names: Iterable[DocumentName], query: str, limit: int = 5) -> SearchResult:
    names = list(names)
    pieces = {f" {word} "[i : i + 3] for word in words(query).split() for i in range(len(word))}
    if not pieces:
        return SearchResult(sources={}, passages=[])
    with connect() as db:
        rows = db.execute(
            f"""SELECT name, page, section, text FROM passages
            WHERE passages MATCH ? AND name IN ({", ".join("?" * len(names))})
            ORDER BY rank LIMIT ?""",
            # More rows than needed: the terms repeat parts of the tariffs word for word.
            (" OR ".join(f'"{piece}"' for piece in pieces), *names, limit * 4),
        )
        found: dict[str, FoundPassage] = {}
        for name, page, section, text in rows:
            found.setdefault(section + text, FoundPassage(document=name, page=page, section=section, text=text))
        passages = list(found.values())[:limit]
        sources = {name: source(db, name) for name in dict.fromkeys(passage.document for passage in passages)}
    return SearchResult(sources=sources, passages=passages)
