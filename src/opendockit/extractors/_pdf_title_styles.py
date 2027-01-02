"""Titles told by the style they are set in, whatever its size and weight: a style whose lines stand, nearly all through the
document, where titles stand (`_mark_titles_by_their_style`)."""

from collections import Counter, defaultdict
import re
from typing import NamedTuple

from opendockit._compat import sum
from opendockit.extractors._pdf_model import _BOLD_HEADING_MIN_RATIO, _HEADING_MIN_RATIO, _Line, _Page


class _Style(NamedTuple):
    """How a line is set: the family of its font, its weight and slant, whether all its letters are capitals, its size in half points."""

    font: str
    bold: bool
    italic: bool
    capitals: bool
    size: float
    mark: str = ""    # the kind of number a title begins with ('I.', '1.', 'a)'), where the style is told by it too


class _Run(NamedTuple):
    """Lines of one style, one after the other at the distance of lines, with the lines of the page before and after them."""

    page: int
    lines: list[_Line]
    above: _Line | None
    under: _Line | None


_TITLES_MIN = 4            # titles a style has at least, and the pages they stand on
_PAGES_MIN = 3
_ROLE_SHARE = 0.7          # runs of the style that stand as titles, of all it has
_TEXT_SHARE = 0.1          # characters of the document in the style of titles, at most
_LINES_MAX = 3             # lines and characters of a title, at most
_CHARACTERS_MAX = 140
_SPACE_ABOVE = 1.35        # how far over the title the text above it ends, in the step of the lines of the text
_SPACE_UNDER = 4.0         # how far under it the text begins, at most
_TEXT_UNDER = 30           # characters of the line of text under it, at least
_SMALLEST = 0.7            # size of a title in the size of the text, at least
_TIMES_AT_AN_EDGE = 3      # times a line stands at the top or the foot of a page and is the running head
_NAME_UNDER = 4.0          # how far under the title of a chapter its author stands, at most, in the size of the title
_PASSES = 3                # looks at the document, each with the styles found before: a title may stand over a title

_LABEL = re.compile(r"\s*(?:fig(?:ure|\.)?|table|source|note|chart|box|plate|map|photo|equation|abbildung|tabelle|tabla|tableau"
                    r"|그림|표|図|表|图)\b", re.IGNORECASE)
_ENDS = re.compile(r"[.,;:\u3002\u3001\uff0c][)\"'\u201d\u2019\]]*\s*(?:\^?\{?\d+\}?)?\s*$")
# The kinds of number a title begins with, each with the signs around it
_MARKS = (("roman", re.compile(r"[IVXL]{1,7}[.)]\s+\S")), ("capital", re.compile(r"\(?[A-Z][.)]\s+\S")),
          ("parts", re.compile(r"\d{1,2}(?:\.\d{1,2})+\.?\s+\S")),
          ("number", re.compile(r"\d{1,2}[.)]\s+\S")), ("bracket", re.compile(r"\(\d{1,2}\)\s+\S")), ("letter", re.compile(r"[a-z][.)]\s+\S")),
          ("letters", re.compile(r"([a-z])\1[.)]\s+\S")), ("lower", re.compile(r"\(?[ivx]{1,5}[.)]\s+\S")))
_QUOTES = "\"'(\u201c\u2018\u00bf\u00a1["


def _mark_titles_by_their_style(pages: list[_Page], body_size: float) -> None:
    """Give the lines of a title the number of the title (`_Line.title_run`) and the weight of a bold line, where the style
    they are set in is one of titles.

    Deliberate: PROTOTYPE"""
    read = [page for page in pages if not page.simple]
    styles = {id(line): _style_of(line) for page in read for line in page.lines}
    characters: Counter[_Style] = Counter()
    for page in read:
        for line in page.lines:
            characters[styles[id(line)]] += len(line.text)
    if not body_size or not characters:
        return
    text = characters.most_common(1)[0][0]
    if not text.font:
        return
    # a line of two fonts of the same look ('TimesNewRomanPS' beside 'TimesNewRomanPSMT') is a line of the text
    styles = {line: text if style == text._replace(font="") else style for line, style in styles.items()}
    step = _step_of(read, styles, text)
    lines = _without_running_heads(read)
    runs = [run for page in read for run in _runs(page.number, lines[page.number], styles, text, step)]
    most = _TEXT_SHARE * sum(characters.values())
    known: frozenset[_Style] = frozenset()
    for _ in range(_PASSES):
        found: defaultdict[_Style, list[_Run]] = defaultdict(list)
        others: Counter[_Style] = Counter()
        for run in runs:
            style = styles[id(run.lines[0])]
            mark = _mark_of(run.lines[0].text)
            marked = style._replace(mark=mark)
            if style == text and not mark:
                continue
            stands = _stands_as_a_title(run, styles, text, known, body_size, step)
            if stands is None:
                continue
            if stands:
                for kind in {style, marked} - {text}:
                    found[kind].append(run)
            else:
                for kind in {style, marked} - {text}:
                    others[kind] += 1
        titles = {style: group for style, group in found.items()
                  if (style.mark or characters[style] <= most) and _is_of_titles(group, others[style]) and not _names_under_titles(group, body_size)}
        if known == titles.keys():
            break
        known = frozenset(titles)
    lacking = {id(run.lines[0]): run for style, group in titles.items() if not style.bold or style.size < body_size * _BOLD_HEADING_MIN_RATIO
               for run in group}.values()
    for number, run in enumerate(lacking, start=1):
        for line in run.lines:
            line.bold, line.title_run = True, number


def _is_of_titles(group: list[_Run], others: int) -> bool:
    return len(group) >= _TITLES_MIN and len({run.page for run in group}) >= _PAGES_MIN and len(group) >= _ROLE_SHARE * (len(group) + others)


def _names_under_titles(group: list[_Run], body_size: float) -> bool:
    """Whether most lines of a style stand right under a line in the size of a heading, as the author of a chapter does."""
    under = sum(run.above is not None and run.above.size >= body_size * _HEADING_MIN_RATIO
                and 0 < run.lines[0].top - run.above.top < _NAME_UNDER * run.above.size for run in group)
    return 2 * under > len(group)


def _mark_of(text: str) -> str:
    """The kind of number a line begins with."""
    return next((name for name, pattern in _MARKS if pattern.match(text)), "")


def _style_of(line: _Line) -> _Style:
    letters = [char for char in line.text if char.isalpha()]
    capitals = len(letters) > 3 and all(not char.islower() for char in letters) and any(char.isupper() for char in letters)
    return _Style(line.face[0] if line.face else "", line.bold, line.italic, capitals, round(line.size * 2) / 2)


def _step_of(pages: list[_Page], styles: dict[int, _Style], text: _Style) -> float:
    """The usual distance of two lines of the text, in its size."""
    steps = Counter(round((below.top - above.top) / above.size, 1) for page in pages for above, below in zip(page.lines, page.lines[1:], strict=False)
                    if styles[id(above)] == styles[id(below)] == text and above.size and 0 < below.top - above.top < 4 * above.size)
    return steps.most_common(1)[0][0] if steps else 1.3


def _without_running_heads(pages: list[_Page]) -> dict[int, list[_Line]]:
    """The lines of each page without those at its top or foot that are met there on several pages, their numbers apart."""
    edges = {page.number: {id(line): re.sub(r"[\W\d_]+", "", line.text).lower() for line in _at_the_edges(page.lines)} for page in pages}
    times = Counter(said for page in edges.values() for said in set(page.values()))
    return {page.number: [line for line in page.lines if times[edges[page.number].get(id(line), "\0")] < _TIMES_AT_AN_EDGE] for page in pages}


def _at_the_edges(lines: list[_Line]) -> list[_Line]:
    if not lines:
        return []
    top, foot = min(line.top for line in lines), max(line.top for line in lines)
    return [line for line in lines if line.top <= top + 2 * line.size or line.top >= foot - 2 * line.size]


def _runs(page: int, lines: list[_Line], styles: dict[int, _Style], text: _Style, step: float) -> list[_Run]:
    """The lines of a page that are not in the style of the text, those of one style right under each other together."""
    runs = []
    first = 0
    while first < len(lines):
        style = styles[id(lines[first])]
        last = first + 1
        near = (1.2 if style == text else 1.6) * step * style.size
        while last < len(lines) and styles[id(lines[last])] == style and 0 < lines[last].top - lines[last - 1].top <= near \
                and (style == text or _mark_of(lines[last].text) in ("", _mark_of(lines[first].text))):
            last += 1
        if style.font:
            runs.append(_Run(page, lines[first:last], lines[first - 1] if first else None, lines[last] if last < len(lines) else None))
        first = last
    return runs


def _stands_as_a_title(run: _Run, styles: dict[int, _Style], text: _Style, known: frozenset[_Style], body_size: float, step: float) -> bool | None:
    """Whether a run stands where a title does: apart from what is above it, over the text or over another title, and reads as one.
    None where that cannot be said: an entry of a list of contents, or a line over one that may be a title itself."""
    first, last = run.lines[0], run.lines[-1]
    said = " ".join(line.text for line in run.lines).strip()
    style = styles[id(first)]
    if any(line.among_entries for line in run.lines):
        return None
    if (len(run.lines) > _LINES_MAX or len(said) > _CHARACTERS_MAX or not body_size * _SMALLEST <= first.size < body_size * _HEADING_MIN_RATIO
            or any(line.links or line.footnote or line.outline_level or line.code for line in run.lines)
            or _ENDS.search(said) or _LABEL.match(said) or not any(map(str.isalpha, said))):
        return False
    if style == text and (under_gap := run.under.top - last.top if run.under is not None else 0) < _SPACE_ABOVE * step * body_size and under_gap > 0:
        return False
    small_capitals = said == said.lower() and style.font != text.font and not style.italic
    if said[0].islower() and not small_capitals and not _mark_of(said):
        return False
    above, under = run.above, run.under
    if above is not None and above.top < first.top < above.top + _SPACE_ABOVE * step * body_size and above.x0 < first.x1 and first.x0 < above.x1:
        return False
    if (under is None or not 0 < under.top - last.top <= _SPACE_UNDER * step * body_size
            or under.x0 >= max(line.x1 for line in run.lines) or min(line.x0 for line in run.lines) >= under.x1):
        return False
    beneath = styles[id(under)]
    mark = _mark_of(under.text)
    if beneath.font == text.font and not (beneath.bold or beneath.italic or beneath.capitals or mark) and abs(under.size - body_size) <= 0.6:
        return len(under.text) >= _TEXT_UNDER
    if beneath == style and mark == _mark_of(said):
        return False
    return beneath in known or beneath._replace(mark=mark) in known or under.size >= body_size * _BOLD_HEADING_MIN_RATIO and None


def _levels_under_the_others(headings: list[tuple[_Line, int]]) -> dict[int, int]:
    """The levels of the titles told by their style among the headings of a document, in order, each heading with its level and 0
    for those titles. A style stands one under the heading or the style it is first met under, and goes back to its place when
    it is met again; the level most of its titles get is that of all of them."""
    kinds: list[tuple[_Line, _Style, int]] = []
    above: list[tuple[_Style | None, int, float]] = []    # the headings a title stands under: style, level and size
    votes: defaultdict[_Style, Counter[int]] = defaultdict(Counter)
    for line, level in headings:
        if level:
            above = [(None, level, line.size)]
            continue
        style = _style_of(line)._replace(mark=_mark_of(line.text), font="", bold=False)
        place = next((index for index, (other, _, _) in enumerate(above) if other == style), None)
        if place is not None:
            del above[place + 1:]
        else:
            while above and above[-1][0] is not None and above[-1][2] < style.size - 0.6:
                above.pop()
            above.append((style, above[-1][1] + 1 if above else 1, style.size))
        kinds.append((line, style, above[-1][1]))
        votes[style][above[-1][1]] += 1
    most = {style: min(counts, key=lambda level: (-counts[level], level)) for style, counts in votes.items()}
    return {id(line): most[style] for line, style, _ in kinds}
