"""Where the headings and the tables of a conversion result are in its text (`ConversionResult.outline`).

The structure is read back from the finished Markdown and not carried from the readers: what is said here is what stands in
`text`, at the offsets it stands at, also after pictures were described or the text was cut at the limit, and no reader and
no byte of the text had to change for it. Nothing here runs unless it is asked for.
"""

from collections.abc import Iterator
import re
from typing import Literal, NamedTuple, TypeAlias

from opendockit.converter import _header, _layout
from opendockit.extractors._mail import FORWARDED_MAIL_TITLE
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
    rank: int = 0   # of a heading: it stands under those of a lower rank before it (`_rank`)
    quotes: int = 0   # how many quotation marks stand before it


_HEADING = re.compile(r"(#{1,6})[ \t]+(\S.*)")
# What may stand before a heading or a table on its line: quotation marks and the marks of list items
_BEFORE = re.compile(r"(?:[ \t>]|(?:[-*+]|\d{1,9}[.)])(?=[ \t]))*")
_LIST_MARK = re.compile(r"(?:[-*+]|\d{1,9}[.)])[ \t]")
_RULE = re.compile(r"\|?[ \t]*:?-+:?[ \t]*(?:\|[ \t]*:?-+:?[ \t]*)*\|?")
_BAR = re.compile(r"(?<!\\)\|")
_TABLE_TAG = re.compile(r"<(/?)table(?=[\s>])", re.IGNORECASE)
_OPENS_TABLE = re.compile(r"<table(?:\s[^<>]*)?>(.*)", re.IGNORECASE)
_OPENS_ROW = re.compile(r"[ \t>]*<(?:tr|thead|tbody|caption|col(?:group)?)[\s>]", re.IGNORECASE)
_UNDERLINE = re.compile(r" {0,3}={3,}[ \t]*")
_MARKER = re.compile(r"<!-- (?:Page \d+|Text read from image) -->")
# The headings the converter puts before each message of a mailbox and before a mail attached to another (`_mail.py`)
_MESSAGE = re.compile(r"Message \d+")
_SECTION_RANK, _MESSAGE_RANK, _FORWARDED_RANK = 0, 1, 2


def outline(result: ConversionResult) -> list[OutlineItem]:
    """The headings and tables of `result.text`, in order (`ConversionResult.outline`)."""
    items = []
    for block, above in with_paths(result):
        path = tuple(heading.title for heading in above)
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


def with_paths(result: ConversionResult) -> Iterator[tuple[Block, tuple[Block, ...]]]:
    """Each block of the text with the headings it stands under, the outermost first. A heading on one page of a
    PDF holds on the next; one on a slide or a sheet, or in a message of a mailbox, ends with it, and everything there
    stands under the heading the converter gave it, whatever the levels. A heading in a quotation holds to its end
    (Pinned by: test_outline.py::TestPaths)."""
    above: list[Block] = []
    for block in blocks(result):
        while above and above[-1].quotes > block.quotes:
            above.pop()
        if block.kind == "heading":
            while above and above[-1].quotes == block.quotes and above[-1].rank >= block.rank:
                above.pop()
        yield block, tuple(above)
        if block.kind == "heading":
            above.append(block)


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
                yield Block("heading", start, start + len(header), section, len(match[1]), match[2], _SECTION_RANK)
        # Only the section the text ends in was cut in its middle
        yield from _section_blocks(_Lines(text, body, end), section, result.format, cut=result.exceeded and end == len(text))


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


def _section_blocks(lines: _Lines, section: int | None, format: DocumentFormat, *, cut: bool) -> Iterator[Block]:
    texts = lines.texts
    if format is DocumentFormat.TEXT:
        # Plain text holds scripts and data, and no Markdown was written into it: a line that starts with a number sign is a
        # comment there, not a heading (Pinned by: test_outline.py::TestHeadings::test_plain_text_has_none).
        found = {first: _Found("code", last) for first, last in _fences(texts, tildes=True, cut=cut).items()}
    elif format is DocumentFormat.MARKDOWN:
        found = _authored(texts, cut=cut)
    else:
        found = _converted(texts, cut=cut)
    index = written = 0
    while index < len(texts):
        block = found.get(index)
        if block is None:
            index += 1
            continue
        yield from _running_text(lines, written, index, section)
        yield lines.block(block.kind, index, block.last, section)._replace(
            level=block.level, title=block.title, rank=_rank(block, format), quotes=_quotes(texts[index]))
        index = written = block.last + 1
    yield from _running_text(lines, written, len(texts), section)


def _rank(heading: _Found, format: DocumentFormat) -> int:
    if format is DocumentFormat.HTML and heading.level == 2:   # mail is read as HTML
        if _MESSAGE.fullmatch(heading.title):
            return _MESSAGE_RANK
        if heading.title == FORWARDED_MAIL_TITLE:
            return _FORWARDED_RANK
    return _FORWARDED_RANK + heading.level


def _running_text(lines: _Lines, first: int, end: int, section: int | None) -> Iterator[Block]:
    """The lines from `first` up to `end` as paragraphs: runs of lines that are not blank."""
    start = None
    for index in range(first, end + 1):
        if index < end and lines.texts[index].strip():
            start = index if start is None else start
        elif start is not None:
            yield lines.block("text", start, index - 1, section)._replace(quotes=_quotes(lines.texts[start]))
            start = None


def _fences(texts: list[str], *, tildes: bool, cut: bool) -> dict[int, int]:
    """First line → last line of the code blocks. `clean_text` escapes a fence that nothing closes, so one that is left open
    where the text was cut is code up to there: its comments came out as headings
    (Pinned by: test_outline.py::TestCut::test_code_is_code_up_to_the_cut)."""
    fences = code_fences(texts, tildes=tildes)
    if not cut or not fences.unpaired:
        return dict(fences.blocks)
    open_at = fences.unpaired[0]
    return {first: last for first, last in fences.blocks if first < open_at} | {open_at: len(texts) - 1}


def _converted(texts: list[str], *, cut: bool) -> dict[int, _Found]:
    """What is in a text the converter wrote, by first line. Its tables have one form each, and nothing else is taken for one."""
    found = {first: _Found("code", last) for first, last in _fences(texts, tildes=False, cut=cut).items()}
    index = 0
    described = False   # inside what a vision model said of a picture, a quotation that starts with `[Image]`
    while index < len(texts):
        line = texts[index]
        if index not in found:
            content = line[_BEFORE.match(line).end():]
            described = line.lstrip().startswith(">") and (described or content.startswith("[Image] "))
            block = None
            if content.startswith("|"):
                block = _bar_table(texts, index, authored=False)
            elif content == "<table>":
                block = _written_table(texts, index, cut=cut)
            elif _MARKER.fullmatch(line):
                block = _Found("marker", index)
            elif not described:
                # A heading in the description of a picture is the picture's, not the document's
                # (Pinned by: test_outline.py::TestHeadings::test_in_the_description_of_a_picture_there_is_none)
                block = _heading(content, index)
            if block is not None:
                found[index] = block
        index = found[index].last + 1 if index in found else index + 1
    return found


def _authored(texts: list[str], *, cut: bool) -> dict[int, _Found]:
    """What is in Markdown an author wrote, in forms the converter does not write too."""
    fences = _fences(texts, tildes=True, cut=cut)
    found = {first: _Found("code", last) for first, last in fences.items()}
    silent = _settings_and_comments(texts)
    html = _html_tables(texts, {line for first, last in fences.items() for line in range(first, last + 1)} | silent, cut=cut)
    index = 0
    while index < len(texts):
        line = texts[index]
        if index not in found and index not in silent and not line.startswith(("    ", "\t")):   # so indented, it is code
            content = line[_BEFORE.match(line).end():]
            block = _Found("html_table", html[index]) if index in html else _bar_table(texts, index, authored=True)
            block = block or _heading(content, index) or _underlined(texts, index)
            if block is not None and block.kind == "heading" and block.last == index:
                # `## Title ##`; in what the converter writes, such signs are the title's own ("C #")
                bare = block.title.rstrip("#")
                if bare != block.title and bare[-1:] in ("", " ", "\t"):
                    block = block._replace(title=bare.rstrip()) if bare.strip() else None
            if block is not None:
                found[index] = block
        index = found[index].last + 1 if index in found else index + 1
    return found


def _heading(content: str, index: int) -> _Found | None:
    match = _HEADING.fullmatch(content)
    return _Found("heading", index, len(match[1]), match[2].rstrip()) if match else None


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


def _settings_and_comments(texts: list[str]) -> set[int]:
    """The lines of the settings between `---` lines at the top of a file, and of comments that run over lines: a number sign
    there is no heading (Pinned by: test_outline.py::TestHeadings::test_settings_and_comments_of_a_markdown_file_have_none)."""
    silent: set[int] = set()
    if texts[0].rstrip() == "---":
        closing = next((index for index, line in enumerate(texts) if index and line.rstrip() in ("---", "...")), 0)
        silent.update(range(closing + 1 if closing else 0))
    opened = None
    for index, line in enumerate(texts):
        if opened is None:
            if "-->" not in line and line.lstrip().startswith("<!--"):
                opened = index
        elif "-->" in line:
            silent.update(range(opened, index + 1))
            opened = None
    return silent


def _bar_table(texts: list[str], index: int, *, authored: bool) -> _Found | None:
    """The Markdown table whose header row is line `index`: the next line is its rule, with as many cells. The converter
    starts and ends each row with a bar; an author may leave those out."""
    if "|" not in texts[index] or index + 1 >= len(texts):
        return None
    quotes = _quotes(texts[index])
    header = texts[index][_BEFORE.match(texts[index]).end():].rstrip()
    rule = texts[index + 1].lstrip(" \t>").rstrip()
    if "|" not in rule or not (authored or rule.startswith("|")) or not _RULE.fullmatch(rule):
        return None
    if _quotes(texts[index + 1]) != quotes or _cells(header) != _cells(rule):
        return None
    last = index + 1
    while last + 1 < len(texts):
        row = texts[last + 1].lstrip(" \t>")
        bare = authored and "|" in row and not (_LIST_MARK.match(row) or _HEADING.fullmatch(row) or row.startswith(("```", "~~~")))
        if not (row.startswith("|") or bare) or _quotes(texts[last + 1]) != quotes:
            break
        last += 1
    return _Found("table", last)


def _cells(row: str) -> int:
    return len(_BAR.findall(row)) + 1 - row.startswith("|") - (len(row) > 1 and row.endswith("|") and not row.endswith("\\|"))


def _quotes(line: str) -> int:
    return line.count(">", 0, _BEFORE.match(line).end()) if ">" in line else 0


def _written_table(texts: list[str], index: int, *, cut: bool) -> _Found | None:
    """The HTML table the converter wrote from line `index` (`markdown.TableGrid`): its tag alone on the line, a line for each
    row, the end tag alone. Held to that form because prose that starts a line with the word `<table>` would have taken
    what follows with it. Where the text was cut, the last line may be the beginning of one
    (Pinned by: test_outline.py::TestTables::test_a_tag_in_prose_is_no_table, TestCut)."""
    last = index + 1
    while last < len(texts) and (row := texts[last].lstrip(" \t>").rstrip()).startswith("<tr>") and row.endswith("</tr>"):
        last += 1
    if last < len(texts):
        rest = texts[last].lstrip(" \t>").rstrip()
        if rest == "</table>" and last > index + 1:
            return _Found("html_table", last)
        if not cut or last + 1 < len(texts) or not (rest.startswith("<tr>") or "<tr>".startswith(rest) or "</table>".startswith(rest)):
            return None
        last += 1
    return _Found("html_table", last - 1) if cut else None


def _html_tables(texts: list[str], silent: set[int], *, cut: bool) -> dict[int, int]:
    """First line → last line of the HTML tables an author wrote in Markdown, in any form. One is taken for a table only when a
    row or the like follows its tag and its end is in the text, or the text was cut inside it. Known accepted gap: prose
    that writes out the tags of a whole table over several lines. The tags are counted once for all tables, so many that
    are never closed take linear time (Pinned by: test_outline.py::TestTime)."""
    ends: dict[int, int] = {}
    waiting: list[tuple[int, int]] = []   # (line, the number of tables open before it)
    depth = 0
    for index, line in enumerate(texts):
        if index in silent or "table" not in line.lower():
            continue
        tags = _TABLE_TAG.findall(line)   # "/" for an end tag
        if not tags:
            continue
        match = _OPENS_TABLE.match(line, _BEFORE.match(line).end())
        if match:
            # On its line, or after a blank line or a comment
            after = match[1] if match[1].strip() else next(
                (text for text in texts[index + 1:index + 4] if text.strip() and not text.lstrip().startswith("<!--")), "")
            if _OPENS_ROW.match(after):
                waiting.append((index, depth))
        depth += len(tags) - 2 * tags.count("/")
        while waiting and waiting[-1][1] >= depth:
            ends[waiting.pop()[0]] = index
    if cut:
        ends.update((index, len(texts) - 1) for index, _ in waiting)
    return ends
