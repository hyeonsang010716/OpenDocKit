"""The headings a vision model names on a page, put into the text of the page.

The model sees the picture of a page and its text in numbered blocks (`_table_edits.split_blocks`), in which no line is
marked as a heading, and answers with the text of the headings and the blocks they stand in. Nothing it writes goes into
the document: a heading is taken only when its text is whole lines of those blocks, and what changes are the `#` marks, the
line breaks around them and the escape of a mark that starts a line. No network and no model here (`opendockit.refine` has
those).
"""

from bisect import bisect_right
from collections.abc import Callable, Iterable, Mapping, Sequence
import json
import re
from typing import NamedTuple

from opendockit.markdown import code_fences, escape_block_marks


# A heading the model found where the rules had none, until the levels are given (`with_levels`)
NEW_LEVEL = 2
# Headings of one page that are looked for: no page has more, and each is looked for in every line of its blocks
_MAX_NAMED = 300
# The lines of one heading
_MAX_LINES = 12
_MARK = re.compile(r"\s{0,3}(#{1,6})\s+(?=\S)")
# What is not compared: white space, marks of emphasis, escapes, heading marks and line breaks of a cell
_NOT_COMPARED = re.compile(r"<br\s*/?>|[\s*_\\#]+")
_ESCAPE = re.compile(r"\A\\(?=[#>])")
# Lines of a table or a code block are no headings
_NO_TITLE = ("|", "<", "```")


class Named(NamedTuple):
    """A heading as the model named it."""

    blocks: tuple[int, ...]
    text: str


class Heading(NamedTuple):
    """A heading line of a text: where its marks stand, its level and what follows them."""

    start: int
    end: int
    level: int
    title: str


def read_headings(answer: str) -> list[Named] | None:
    """The headings in a model's answer (`_table_edits.read_answer`); None when it holds no list of them, or none
    that can be read. One of another form is left out."""
    start, end = answer.find("{"), answer.rfind("}")
    if start < 0 or end < start:
        return None
    try:
        named = json.loads(answer[start:end + 1], strict=False)["headings"]
    except (ValueError, KeyError, TypeError, RecursionError):
        return None
    if not isinstance(named, list):
        return None
    read = [Named(tuple(sorted(set(one["blocks"]))), one["text"]) for one in named[:_MAX_NAMED]
            if isinstance(one, dict) and isinstance(one.get("text"), str) and isinstance(one.get("blocks"), list)
            and one["blocks"] and all(type(block) is int for block in one["blocks"])]
    return read if read or not named else None   # a list of which nothing can be read does not say that the page has no heading


def headings_of(text: str) -> list[Heading]:
    """The heading lines of a text, outside its code blocks."""
    if "#" not in text:
        return []
    lines, found, at = text.split("\n"), [], 0
    code = _code_lines(lines)
    for number, line in enumerate(lines):
        if number not in code and (mark := _MARK.match(line)) is not None:
            found.append(Heading(at + mark.start(1), at + mark.end(1), len(mark[1]), line[mark.end():].strip()))
        at += len(line) + 1
    return found


def without_marks(text: str) -> str:
    """`text` with no line marked as a heading, for the model to see: it is not to repeat what the rules found."""
    for heading in reversed(headings_of(text)):
        rest = text[heading.end:]
        text = text[:heading.start] + rest[len(rest) - len(rest.lstrip(" \t")):]
    return text


def with_headings(text: str, places: Mapping[int, tuple[int, int]], named: Iterable[Named],
                  untouchable: re.Pattern[str]) -> str:
    """`text` with the named headings and no others. `places` says where each block the model saw stands now (the tables of
    the page may have been corrected since). A heading the rules had too keeps its level. One whose text is not whole lines that
    follow one another is left out, and so is one that holds `untouchable`, the placeholder of a picture."""
    lines = text.split("\n")
    code = _code_lines(lines)
    letters = [_NOT_COMPARED.sub("", line) for line in lines]
    titles = [number not in code and bool(letters[number]) and not line.lstrip().startswith(_NO_TITLE)
              and untouchable.search(line) is None for number, line in enumerate(lines)]
    line_at = _line_numbers(lines)
    taken: dict[int, int] = {}   # the first line of each heading, and its last
    used: set[int] = set()
    for one in named:
        wanted = _NOT_COMPARED.sub("", one.text)
        spans = sorted({places[block] for block in one.blocks if block in places})
        inside = [number for start, end in spans for number in range(line_at(start), line_at(end) + 1)] if wanted else []
        within = set(inside)
        run = next((run for start in inside if titles[start] and wanted.startswith(letters[start])
                    and (run := _run_from(start, wanted, lines, letters, titles, used)) is not None and within.issuperset(run)), None)
        if run is not None:
            taken[run[0]] = run[-1]
            used.update(range(run[0], run[-1] + 1))
    out: list[str] = []
    parted = False   # whether what comes next is set off by a blank line
    number = 0
    while number < len(lines):
        line, mark = lines[number], None if number in code else _MARK.match(lines[number])
        if number in taken:
            last = taken[number]
            level = len(mark[1]) if mark is not None else NEW_LEVEL
            if out and out[-1].strip():
                out.append("")
            out.append(f"{'#' * level} " + " ".join(_title(part) for part in lines[number:last + 1] if part.strip()))
            parted, number = True, last + 1
            continue
        if parted and line.strip():
            out.append("")
        parted = False
        out.append(line if mark is None else _plain(line[mark.end():], line))
        number += 1
    written = "\n".join(out)
    # Nothing but marks, escapes at the start of a line and white space may differ, whatever happened above
    return written if _content(written) == _content(text) else text


def with_levels(text: str, levels: Sequence[int | None]) -> str:
    """`text` with the levels of its headings, one for each of `headings_of(text)`; None leaves one as it is."""
    for heading, level in reversed(list(zip(headings_of(text), levels, strict=True))):
        if level is not None:
            text = f"{text[:heading.start]}{'#' * max(1, min(level, 6))}{text[heading.end:]}"
    return text


def _run_from(start: int, wanted: str, lines: list[str], letters: list[str], titles: list[bool], used: set[int]) -> list[int] | None:
    """The lines from `start` on whose text together is `wanted`, with nothing but blank lines between them."""
    run: list[int] = []
    at = 0
    for number in range(start, len(letters)):
        if run and not lines[number].strip():
            continue
        if not titles[number] or number in used or len(run) == _MAX_LINES or not wanted.startswith(letters[number], at):
            return None
        run.append(number)
        at += len(letters[number])
        if at == len(wanted):
            return run
    return None


def _title(line: str) -> str:
    """A line as the text of a heading: without its mark, or without the escape a mark at the start of a line of text needed."""
    mark = _MARK.match(line)
    return line[mark.end():].strip() if mark is not None else _ESCAPE.sub("", line.strip())


def _content(text: str) -> str:
    """All of `text` but white space, the mark of a heading and the escape at the start of a line."""
    return "".join("".join(_title(line).split()) if _MARK.match(line) is None
                   else "".join(_ESCAPE.sub("", _title(line)).split()) for line in text.split("\n"))


def _plain(title: str, line: str) -> str:
    """A heading of the rules as a line of text; as it was when the text alone would mark something else (a rule, a code
    block)."""
    if title.startswith(("```", "~~~")) or re.search(r"\w", title) is None:
        return line
    return escape_block_marks(title)


def _code_lines(lines: list[str]) -> set[int]:
    return {line for first, last in code_fences(lines, tildes=False).blocks for line in range(first, last + 1)}


def _line_numbers(lines: list[str]) -> Callable[[int], int]:
    starts, at = [], 0
    for line in lines:
        starts.append(at)
        at += len(line) + 1
    return lambda place: bisect_right(starts, place) - 1
