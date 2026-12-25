"""Turn a PDF into compact page texts and passages that know which section they belong to."""

import asyncio
import html
import re
import tempfile
from collections import Counter

from fastmcp.exceptions import ToolError

from monobank_mcp.models import Passage

PASSAGE_CHARS = 700
RIGHT_COLUMN_INDENT = 20
TITLE_SCALE = 1.25
CLAUSE = re.compile(r"\d+(\.\d+)*\.\s")


async def run(*command: str) -> str:
    process = await asyncio.create_subprocess_exec(
        *command, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE
    )
    output, error = await process.communicate()
    if process.returncode or not output.strip():
        raise ToolError(f"{command[0]} could not read the PDF: {error.decode(errors='replace')[:300]}")
    return output.decode(errors="replace")


async def extract(pdf: bytes) -> tuple[list[str], list[Passage]]:
    # -layout keeps the columns of tariff tables next to each other; the XML is only for finding headings.
    with tempfile.NamedTemporaryFile(suffix=".pdf") as file:  # pdftohtml cannot read standard input
        file.write(pdf)
        file.flush()
        layout, xml = await asyncio.gather(
            run("pdftotext", "-layout", file.name, "-"),
            run("pdftohtml", "-xml", "-i", "-stdout", file.name),
        )
    return await asyncio.to_thread(parse, layout, xml)


def parse(layout: str, xml: str) -> tuple[list[str], list[Passage]]:
    raw_pages = layout.removesuffix("\f").split("\f")
    return [compact(page) for page in raw_pages], split_passages(raw_pages, find_headings(xml))


def one_line(text: str) -> str:
    return " ".join(text.replace("\u200b", "").split())


def compact_line(line: str) -> str:
    """Drop layout padding, but keep `|` between table columns."""
    text = re.sub(r" {3,}", " | ", line.replace("\u200b", "").strip())
    return f"| {text}" if text and len(line) - len(line.lstrip()) >= RIGHT_COLUMN_INDENT else text


def compact(page: str) -> str:
    return "\n".join(filter(None, map(compact_line, page.splitlines())))


def find_headings(xml: str) -> list[dict[str, bool]]:
    """For every page, map each heading to whether it is a title (large text) or a subtitle (bold text)."""
    sizes = {font: int(size) for font, size in re.findall(r'<fontspec id="(\d+)" size="(\d+)"', xml)}
    headings = []
    for page in xml.split("<page ")[1:]:
        lines = [
            (sizes[font], one_line(html.unescape(re.sub(r"<[^>]+>", "", text))), "<b>" in text)
            for font, text in re.findall(r'<text [^>]*font="(\d+)">(.*?)</text>', page)
        ]
        letters = Counter()
        for size, text, _ in lines:
            letters[size] += len(text)
        # Compare with the same page: some tariff pages are scaled down as a whole.
        body = letters.most_common(1)[0][0] if letters else 0
        headings.append(
            {
                text: size >= body * TITLE_SCALE
                for size, text, bold in lines
                if len(text) > 2 and (bold or size >= body * TITLE_SCALE)
            }
        )
    return headings


def split_passages(pages: list[str], headings: list[dict[str, bool]]) -> list[Passage]:
    passages: list[Passage] = []
    title = subtitle = ""
    lines: list[str] = []

    def flush(page: int) -> None:
        if lines:
            section = " > ".join(filter(None, (title, subtitle)))
            passages.append(Passage(page=page, section=section, text="\n".join(lines)))
            lines.clear()

    for number, page in enumerate(pages, 1):
        page_headings = headings[number - 1] if number <= len(headings) else {}
        for raw in page.splitlines():
            line = compact_line(raw)
            if not line:
                continue
            heading = one_line(raw)
            if heading in page_headings:
                flush(number)
                if page_headings[heading]:
                    title, subtitle = heading, ""
                else:
                    subtitle = heading
                continue
            size = sum(map(len, lines))
            if size > PASSAGE_CHARS or (size > PASSAGE_CHARS / 2 and CLAUSE.match(line)):
                flush(number)
            lines.append(line)
        flush(number)
    return passages
