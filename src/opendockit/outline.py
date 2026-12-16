"""Where the headings and the tables of a conversion result are in its text (`ConversionResult.outline`).

The structure is read back from the finished Markdown and not carried from the readers: what is said here is what stands in
`text`, at the offsets it stands at, also after pictures were described or the text was cut at the limit, and no reader and
no byte of the text had to change for it. Nothing here runs unless it is asked for.
"""

from collections.abc import Iterator
import re
from typing import Literal, NamedTuple, TypeAlias

from opendockit.converter import _header, _layout
from opendockit.markdown import code_fences
from opendockit.models import ConversionResult, DocumentFormat, OutlineItem, SectionKind


BlockKind: TypeAlias = Literal["heading", "table", "html_table", "code", "marker", "text"]


class Block(NamedTuple):
    """A run of whole lines of the text: `text[start:end]`, without the line break it ends in. Only blank lines are in none."""

    kind: BlockKind
    start: int
    end: int
    section: int | None   # the position of its section in `ConversionResult.sections`
    level: int = 0
    title: str = ""
    opens_section: bool = False   # the heading the converter gives a slide or a sheet


_HEADING = re.compile(r" {0,3}(#{1,6})[ \t]+(\S.*)")
# What may stand before a table on its line: quotation marks and the mark of a list item
_BEFORE_TABLE = re.compile(r"[ \t>]*(?:(?:[-*+]|\d{1,9}[.)])[ \t]+)?")
_RULE = re.compile(r"\|?[ \t]*:?-+:?[ \t]*(?:\|[ \t]*:?-+:?[ \t]*)*\|?")
_BAR = re.compile(r"(?<!\\)\|")
_TABLE_TAG = re.compile(r"<(/?)table(?=[\s>])", re.IGNORECASE)
_OPENS_TABLE = re.compile(r"<table(?:\s[^<>]*)?>(.*)", re.IGNORECASE)
_OPENS_ROW = re.compile(r"[ \t>]*<(?:tr|thead|tbody|caption|colgroup)[\s>]", re.IGNORECASE)
_UNDERLINE = re.compile(r" {0,3}={3,}[ \t]*")
_MARKER = re.compile(r"<!-- (?:Page \d+|Text read from image) -->")


def outline(result: ConversionResult) -> list[OutlineItem]:
    """The headings and tables of `result.text`, in order (`ConversionResult.outline`)."""
    items = []
    for block, path in with_paths(result):
        if block.kind not in ("heading", "table", "html_table"):
            continue
        kind, index = SectionKind.DOCUMENT, 1
        if block.section is not None:
            kind, index = result.sections[block.section].kind, result.sections[block.section].index
        if block.kind == "heading":
            items.append(OutlineItem("heading", block.title, block.level, path, block.start, block.end, kind, index))
        else:
            items.append(OutlineItem("table", None, None, path, block.start, block.end, kind, index))
    return items


def with_paths(result: ConversionResult) -> Iterator[tuple[Block, tuple[str, ...]]]:
    """Each block of the text with the titles of the headings it stands under, the outermost first. A heading on one page of a
    PDF holds on the next; one on a slide or a sheet ends with it, and everything there stands under the slide's or the
    sheet's own heading, whatever the levels
    (Pinned by: test_outline.py::TestPaths)."""
    above: list[tuple[int, str]] = []
    for block in blocks(result):
        if block.opens_section:
            above = []
        elif block.kind == "heading":
            while above and above[-1][0] >= block.level:
                above.pop()
        yield block, tuple(title for _, title in above)
        if block.kind == "heading":
            above.append((0 if block.opens_section else block.level, block.title))


def blocks(result: ConversionResult) -> Iterator[Block]:
    """The text as blocks, in order: every line of it that is not blank is in exactly one."""
    text = result.text
    for section, start, body, end in _sections(result):
        if start < body:
            header = text[start:body].rstrip()
            match = _HEADING.fullmatch(header)
            if match is None:
                yield Block("marker", start, start + len(header), section)
            else:
                yield Block("heading", start, start + len(header), section, len(match[1]), match[2], True)
        yield from _section_blocks(_Lines(text, body, end), section, result)


def _sections(result: ConversionResult) -> Iterator[tuple[int | None, int, int, int]]:
    """(position in `sections`, where it starts with its heading or page marker, where its body starts, where it ends) of each
    section in `text`. The places are those the converter gave them (`converter._layout`). A text that is not what the
    sections give, as of a result whose `text` was replaced, is one piece of no section
    (Pinned by: test_outline.py::TestOffsets::test_a_text_that_was_replaced_is_read_as_one_piece)."""
    joined, starts = _layout(result.sections, result.options)
    lead = len(joined) - len(joined.lstrip())
    if not result.sections or not joined.startswith(result.text, lead):
        yield None, 0, 0, len(result.text)
        return
    length = len(result.text)
    for position, (section, start) in enumerate(zip(result.sections, starts, strict=True)):
        header = _header(section, result.options)
        first = start - len(header) - (2 if header and section.text else 0)
        first, body, end = (min(max(offset - lead, 0), length) for offset in (first, start, start + len(section.text)))
        if first < end or first < body:   # past the cut of a text over the limit there is nothing of it
            yield position, first, body, end


class _Lines:
    """The lines of `text[start:end]`: what each says and where each starts in `text`."""

    __slots__ = ("starts", "texts")

    def __init__(self, text: str, start: int, end: int) -> None:
        self.texts = text[start:end].split("\n")
        self.starts = []
        for line in self.texts:
            self.starts.append(start)
            start += len(line) + 1

    def block(self, kind: BlockKind, first: int, last: int, section: int | None, level: int = 0, title: str = "") -> Block:
        return Block(kind, self.starts[first], self.starts[last] + len(self.texts[last]), section, level, title)


class _Found(NamedTuple):
    """A block other than running text: its kind, its last line and, of a heading, its level and title."""

    kind: BlockKind
    last: int
    level: int = 0
    title: str = ""


def _section_blocks(lines: _Lines, section: int | None, result: ConversionResult) -> Iterator[Block]:
    # Plain text holds scripts and data, and no Markdown was written into it: a line that starts with a number sign is a
    # comment there, not a heading (Pinned by: test_outline.py::TestHeadings::test_plain_text_has_none).
    plain = result.format is DocumentFormat.TEXT
    authored = result.format is DocumentFormat.MARKDOWN   # Markdown its author wrote, in forms the converter does not write
    texts = lines.texts
    fences = dict(code_fences(texts, tildes=plain or authored).blocks)   # tildes as `clean_text` reads them
    fenced = {index for first, last in fences.items() for index in range(first, last + 1)}
    html = {} if plain else _html_tables(texts, fenced, cut=result.exceeded)

    index = written = 0
    while index < len(texts):
        found = None
        if index in fences:
            found = _Found("code", fences[index])
        elif index in html:
            found = _Found("html_table", html[index])
        elif not plain:
            found = _bar_table(texts, index, fenced, authored=authored) or _one_line(texts[index], index, authored=authored)
            if found is None and authored:
                found = _underlined(texts, index)
        if found is None:
            index += 1
            continue
        yield from _running_text(lines, written, index, section)
        yield lines.block(found.kind, index, found.last, section, found.level, found.title)
        index = written = found.last + 1
    yield from _running_text(lines, written, len(texts), section)


def _running_text(lines: _Lines, first: int, end: int, section: int | None) -> Iterator[Block]:
    """The lines from `first` up to `end` as paragraphs: runs of lines that are not blank."""
    start = None
    for index in range(first, end):
        if not lines.texts[index].strip():
            if start is not None:
                yield lines.block("text", start, index - 1, section)
            start = None
        elif start is None:
            start = index
    if start is not None:
        yield lines.block("text", start, end - 1, section)


def _one_line(line: str, index: int, *, authored: bool) -> _Found | None:
    """The heading or the mark of the converter that line `index` is."""
    if _MARKER.fullmatch(line):
        return _Found("marker", index)
    match = _HEADING.fullmatch(line)
    if match is None:
        return None
    title = match[2].rstrip()
    if authored:   # `## Title ##`; in what the converter writes, such signs are the title's own ("C #")
        bare = title.rstrip("#")
        if bare != title and bare[-1:] in ("", " ", "\t"):
            title = bare.rstrip()
    return _Found("heading", index, len(match[1]), title) if title else None


def _underlined(texts: list[str], index: int) -> _Found | None:
    """A title with a line of equals signs under it, in Markdown an author wrote. Deliberate: one line of text, and not with
    hyphens. In the corpora nearly every such line of equals signs was under a title, and hyphens were under the last line of
    a broken table or of the settings at the top of a file (docs/decisions/outline.md;
    Pinned by: test_outline.py::TestHeadings::test_an_underlined_title_of_a_markdown_file)."""
    title = texts[index].strip()
    if (not title or index + 1 >= len(texts) or not _UNDERLINE.fullmatch(texts[index + 1]) or _UNDERLINE.fullmatch(texts[index])
            or (index and texts[index - 1].strip() and not _HEADING.fullmatch(texts[index - 1]))):
        return None
    return _Found("heading", index + 1, 1, title)


def _bar_table(texts: list[str], index: int, fenced: set[int], *, authored: bool) -> _Found | None:
    """The Markdown table whose header row is line `index`: the next line is its rule, with as many cells. The converter
    starts and ends each row with a bar; an author may leave those out."""
    if "|" not in texts[index] or index + 1 >= len(texts) or index + 1 in fenced:
        return None
    header = texts[index][_BEFORE_TABLE.match(texts[index]).end():].rstrip()
    rule = texts[index + 1].lstrip(" \t>").rstrip()
    if "|" not in rule or not (authored or header.startswith("|")) or not _RULE.fullmatch(rule) or _cells(header) != _cells(rule):
        return None
    last = index + 1
    while last + 1 < len(texts) and last + 1 not in fenced:
        row = texts[last + 1].lstrip(" \t>")
        if not (row.startswith("|") or (authored and "|" in row and not _HEADING.fullmatch(row))):
            break
        last += 1
    return _Found("table", last)


def _cells(row: str) -> int:
    return len(_BAR.findall(row)) + 1 - row.startswith("|") - (len(row) > 1 and row.endswith("|") and not row.endswith("\\|"))


def _html_tables(texts: list[str], fenced: set[int], *, cut: bool) -> dict[int, int]:
    """First line → last line of the HTML tables. A table is taken for one only when a row or the like follows its tag and
    its end is in the section, or the text was cut inside it: prose that starts a line with the word `<table>` would have
    made everything after it a table (Pinned by: test_outline.py::TestTables::test_a_tag_in_prose_is_no_table).
    The tags are counted once for all tables, so many that are never closed take linear time
    (Pinned by: test_outline.py::TestTime)."""
    ends: dict[int, int] = {}
    waiting: list[tuple[int, int]] = []   # (line, the number of tables open before it)
    depth = 0
    for index, line in enumerate(texts):
        if index in fenced or "table" not in line.lower():
            continue
        tags = _TABLE_TAG.findall(line)   # "/" for an end tag
        if not tags:
            continue
        match = _OPENS_TABLE.match(line, _BEFORE_TABLE.match(line).end())
        if match and _OPENS_ROW.match(match[1] if match[1].strip() else texts[index + 1] if index + 1 < len(texts) else ""):
            waiting.append((index, depth))
        closed = tags.count("/")
        depth += len(tags) - 2 * closed
        while waiting and waiting[-1][1] >= depth:
            ends[waiting.pop()[0]] = index
    if cut:
        ends.update((index, len(texts) - 1) for index, _ in waiting)
    return ends
