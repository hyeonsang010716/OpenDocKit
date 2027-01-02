"""Titles told by the style they are set in, whatever its size and weight: a style whose lines stand, nearly all through the
document, where titles stand (`_mark_titles_by_their_style`)."""

from collections import Counter, defaultdict
import re
from typing import NamedTuple

from opendockit._compat import sum
from opendockit.extractors._pdf_bylines import _read_names
from opendockit.extractors._pdf_model import _BOLD_HEADING_MIN_RATIO, _HEADING_MIN_RATIO, _Line, _Page
from opendockit.extractors._pdf_running_heads import _RUN_STEP
from opendockit.extractors._pdf_section_names import _A_NUMBER, _names_a_section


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
_ENDS_BEFORE = 0.3         # how much shorter a line is than the one under it and ends there, of the width of that
_TIMES_A_PERSON = 1.5      # the same of names and of lines in capitals, which may be the persons who speak
_TIMES_A_TITLE = 4         # how often a title is met in the document ('In Germany' in every chapter), on the average, at most
_PASSES = 3                # looks at the document, each with the styles found before: a title may stand over a title

# A font without a name, and one of a typewriter, whose lines are code
_NO_NAME = frozenset({"", "unknown"})
_TYPEWRITER = re.compile(r"mono|courier|typewriter|consol|menlo|cmtt|cmsltt|cmitt|sftt|letter ?gothic", re.IGNORECASE)
# The kinds of number that begin again under each title over them, with their first; those of the examples of a book on
# language do not
_BEGIN_AGAIN = {"bracket": re.compile(r"\(1\)"), "letter": re.compile(r"\(?a[.)]"), "letters": re.compile(r"aa[.)]"),
                "lower": re.compile(r"\(?i[.)]")}
_LABEL = re.compile(r"\s*(?:(?:fig(?:ure|\.)?|table|source|note|chart|box|plate|map|photo|foto|equation|theorem|lemma|corollary|proposition"
                    r"|definition|proof|continued|quelle|abbildung|abb|tabelle|tab|tabla|tableau|figura)\b|(?:그림|표|사진|출처|자료|図|表|图|圖|写真|出典|資料|来源)\s*[\d:：.])",
                    re.IGNORECASE)
# What a line of a formula or of a form holds, and how one that goes on ends
_NO_WORDS = re.compile(r"[=<>\u2264\u2265\u2208\u2211]|_{3}|\.{4}")
_GOES_ON = re.compile(r"\b(?:or|and|und|oder|et|ou|y|e|o)$", re.IGNORECASE)
_WORD = re.compile(r"[^\W\d_]{3}|[\u1100-\u11ff\u3040-\u30ff\u3400-\u9fff\uac00-\ud7a3]{2}")
# How the text over a title ends: a sentence, with its quotes and the numbers of its notes, or a formula with its number
_SENTENCE_ENDS = re.compile(r"(?:\(\d+(?:\.\d+)?\)|[.?!\u3002\uff01\uff1f\u2026][)\"'\u201d\u2019\u00bb\]]*)\s*"
                            r"(?:\[\^[^\]]*\]\s*)*(?:\^?\{?[\d,\s*\u2020]+\}?)?\s*$")
_ENDS = re.compile(r"[.,;:\u3002\u3001\uff0c\uff1a\uff1b][)\"'\u201d\u2019\]]*\s*(?:\^?\{?\d+\}?)?\s*$")
# The kinds of number a title begins with, each with the signs around it
_MARKS = (("lower", re.compile(r"\(?[ivx]{1,5}[.)]\s+\S")),
          ("roman", re.compile(r"[IVXL]{1,7}[.)]\s+\S")), ("capital", re.compile(r"\(?[A-Z][.)]\s+\S")),
          ("parts", re.compile(r"\d{1,2}(?:\.\d{1,2})+\.?\s+\S")), ("number", re.compile(r"\d{1,2}\.\s+\S")),
          ("half", re.compile(r"\d{1,2}\)\s+\S")),
          ("bracket", re.compile(r"\(\d{1,2}\)\s+\S")), ("letter", re.compile(r"\(?[a-z][.)]\s+\S")),
          ("letters", re.compile(r"([a-z])\1[.)]\s+\S")))
_OPENS = "\"'([\u00a7\u00ab\u201c\u2018\u00bf\u00a1["


def _mark_titles_by_their_style(pages: list[_Page], body_size: float) -> None:
    """Give the lines of a title the number of the title (`_Line.title_run`) and the weight of a bold line, where the style
    they are set in is one of titles.

    A book sets its smaller titles in the size of the text, in capitals, slanted or in another font, and says nowhere that
    they are bold. What tells them is where they stand: a style is one of titles where its lines stand with space over
    them and text or another title right under them in seven of ten places it is met, four times on three pages at least.
    The kind of number is part of the style: the titles of a thesis are set as the text, and only 'I.', '1.' and 'a)' tell
    them (`_Style.mark`).

    Deliberate: asked of the document, not of a line. A slanted line over a paragraph may be anything; twenty of them that
    stand nowhere else are titles. What is set so again and again and is none is left out: running heads
    (`_without_running_heads`), the persons of a play, the authors under the titles of chapters
    (`_names_under_titles`), the examples of a book on language ('(12) …', which does not begin again at '(1)' under the
    next title), lines of code, captions, and lines that begin with a sign, which are items. A line over one that is
    not known to be text or a title, or right under one, is not counted for or against its style. Titles that are bold at the size of the
    text, or larger, are left to the rules for those (Pinned by: test_pdf_title_styles.py)."""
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
                  if (style.mark or characters[style] <= most) and _is_of_titles(style, group, others[style])
                  and not _names_under_titles(group, body_size)}
        if known == titles.keys():
            break
        known = frozenset(titles)
    lacking = {id(run.lines[0]): run for style, group in titles.items() if not style.bold or style.size < body_size * _BOLD_HEADING_MIN_RATIO
               for run in group}.values()
    for number, run in enumerate(lacking, start=1):
        for line in run.lines:
            line.bold, line.title_run = True, number


def _is_of_titles(style: _Style, group: list[_Run], others: int) -> bool:
    first = _BEGIN_AGAIN.get(style.mark)
    if first and sum(first.match(run.lines[0].text) is not None for run in group) < 2:
        return False
    # the persons of a play and the two of an interview are named again and again
    said = [run.lines[0].text for run in group]
    people = sum(text.isupper() or _reads_as_people(text) for text in said)
    if (_TIMES_A_PERSON if 2 * people > len(said) else _TIMES_A_TITLE) * len(set(said)) < len(said):
        return False
    return len(group) >= _TITLES_MIN and len({run.page for run in group}) >= _PAGES_MIN and len(group) >= _ROLE_SHARE * (len(group) + others)


def _ends_before_its_text(lines: list[_Line]) -> bool:
    """Whether a line of a run ends well before the next, which begins right under it: a title, and its text in the same style."""
    return any(abs(above.x0 - below.x0) < above.size and below.x1 - above.x1 > _ENDS_BEFORE * (below.x1 - below.x0)
               for above, below in zip(lines, lines[1:], strict=False))


def _names_under_titles(group: list[_Run], body_size: float) -> bool:
    """Whether most lines of a style stand right under a line in the size of a heading, as the author of a chapter does."""
    near = [(run, run.above) for run in group if run.above is not None and 0 < run.lines[0].top - run.above.top < _NAME_UNDER * run.above.size]
    large = sum(above.size >= body_size * _HEADING_MIN_RATIO for _, above in near)
    people = sum(above.bold and _reads_as_people(run.lines[0].text) for run, above in near)
    return 2 * large > len(group) or 2 * people > len(group)


def _reads_as_people(text: str) -> bool:
    """'Ann Lee and Bo de Vries', and 'Ann Lee, University of the Sea'."""
    return not _mark_of(text) and (_read_names(text).loosely or _read_names(text.split(",")[0]).loosely)    # 'I. Introduction'


def _mark_of(text: str) -> str:
    """The kind of number a line begins with."""
    return next((name for name, pattern in _MARKS if pattern.match(text)), "")


def _style_of(line: _Line) -> _Style:
    letters = [char for char in line.text if char.isalpha()]
    capitals = len(letters) > 3 and all(not char.islower() for char in letters) and any(char.isupper() for char in letters)
    font = line.face[0] if line.face and line.face[0] not in _NO_NAME else ""
    return _Style(font, line.bold, line.italic, capitals, round(line.size * 2) / 2)


def _step_of(pages: list[_Page], styles: dict[int, _Style], text: _Style) -> float:
    """The usual distance of two lines of the text, in its size."""
    steps = Counter(round((below.top - above.top) / above.size, 1) for page in pages for above, below in zip(page.lines, page.lines[1:], strict=False)
                    if styles[id(above)] == styles[id(below)] == text and above.size and 0 < below.top - above.top < 4 * above.size)
    return steps.most_common(1)[0][0] if steps else 1.3


def _without_running_heads(pages: list[_Page]) -> dict[int, list[_Line]]:
    """The lines of each page without those at its top or foot that are met there on several pages, their numbers apart, two
    of them near each other: 'I. Introduction' at the top of a page in each of ten chapters is a title (Pinned by:
    test_pdf_title_styles.py::TestAStyleOfTitles::test_a_title_at_the_top_of_pages_far_from_each_other)."""
    edges = {page.number: {id(line): re.sub(r"[\W\d_]+", "", line.text).lower() for line in _at_the_edges(page.lines)} for page in pages}
    places: defaultdict[str, list[int]] = defaultdict(list)
    for number in sorted(edges):
        for said in set(edges[number].values()):
            places[said].append(number)
    running = {said for said, numbers in places.items() if len(numbers) >= _TIMES_AT_AN_EDGE
               and any(after - before <= _RUN_STEP for before, after in zip(numbers, numbers[1:], strict=False))}
    return {page.number: [line for line in page.lines if not line.at_a_head and edges[page.number].get(id(line)) not in running] for page in pages}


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
            or _TYPEWRITER.search(style.font) or _ends_before_its_text(run.lines)
            or any(line.links or line.footnote or line.outline_level or line.code for line in run.lines)
            or _NO_WORDS.search(said) or _GOES_ON.search(said) or not _WORD.search(said) or _ENDS.search(said) or _LABEL.match(said)
            or not (said[0].isalnum() or said[0] in _OPENS)):    # a sign before the line is that of an item
        return False
    if style == text and (under_gap := run.under.top - last.top if run.under is not None else 0) < _SPACE_ABOVE * step * body_size and under_gap > 0:
        return False
    small_capitals = said == said.lower() and style.font != text.font and not style.italic
    if said[0].islower() and not small_capitals and not _mark_of(said):
        return False
    above, under = run.above, run.under
    if above is not None and above.top < first.top < above.top + _SPACE_ABOVE * step * body_size and above.x0 < first.x1 and first.x0 < above.x1:
        over = styles[id(above)]
        over_mark = _mark_of(above.text)
        if over == text and not over_mark or over == style and over_mark == _mark_of(said):
            return False
        if over not in known and over._replace(mark=over_mark) not in known:
            return None    # right under a line that may be a title itself
    if (under is None or not 0 < under.top - last.top <= _SPACE_UNDER * step * body_size
            or under.x0 >= max(line.x1 for line in run.lines) or min(line.x0 for line in run.lines) >= under.x1):
        return False
    beneath = styles[id(under)]
    # words set off inside a sentence, which goes on under them
    if under.text[:1].islower() and not _mark_of(under.text):
        return None
    if (above is not None and above.top < first.top and styles[id(above)] == text and not _mark_of(above.text)
            and not _SENTENCE_ENDS.search(above.text)):
        return False if above.text.rstrip()[-1:] in ",:;" else None
    mark = _mark_of(under.text)
    if beneath.font == text.font and not (beneath.bold or beneath.italic or beneath.capitals or mark) and abs(under.size - body_size) <= 0.6:
        return len(under.text) >= _TEXT_UNDER
    if beneath == style and mark == _mark_of(said):
        return False
    return beneath in known or beneath._replace(mark=mark) in known or under.size >= body_size * _BOLD_HEADING_MIN_RATIO and None


class _Heading(NamedTuple):
    """A heading in the order of the document: its first line, its level, and whether its level is to be told from its style."""

    line: _Line
    level: int
    own: bool


def _levels_under_the_others(headings: list[_Heading]) -> dict[int, int]:
    """The levels of the titles told by their style among the headings of a document. A style stands one under the heading
    or the style it is first met under, and goes back to its place when it is met again; the level most of its titles get is
    that of all of them. A style whose other titles have a level (by their numbers) has that, and the one of the sections of
    a paper ('Introduction', 'References') stands right under the title, whatever stands between: its authors, its journal."""
    styles = {id(heading.line): _style_of(heading.line)._replace(mark=_mark_of(heading.line.text), bold=False) for heading in headings}
    given: defaultdict[_Style, Counter[int]] = defaultdict(Counter)
    for heading in headings:
        if heading.line.title_run and not heading.own:
            given[styles[id(heading.line)]][heading.level] += 1
    level_of = {style: _most(levels) for style, levels in given.items()}
    level_of.update({style: _under_the_title(headings) for style in _of_sections(headings, styles) - level_of.keys()})
    above: list[tuple[_Style | None, int, float]] = []    # the headings a title stands under: style, level and size
    votes: defaultdict[_Style, Counter[int]] = defaultdict(Counter)
    for heading in headings:
        line, style = heading.line, styles[id(heading.line)]
        level = level_of.get(style, 0) if heading.own else heading.level
        if level:
            above = [*((entry for entry in above if entry[1] < level) if heading.own else ()), (style if heading.own else None, level, line.size)]
            continue
        place = next((index for index, (other, _, _) in enumerate(above) if other == style), None)
        if place is not None:
            del above[place + 1:]
        else:
            while above and above[-1][0] is not None and above[-1][2] < style.size - 0.6:
                above.pop()
            above.append((style, above[-1][1] + 1 if above else 1, style.size))
        votes[style][above[-1][1]] += 1
    level_of.update({style: _most(levels) for style, levels in votes.items()})
    return {id(heading.line): level_of[styles[id(heading.line)]] for heading in headings if heading.own}


def _most(levels: Counter[int]) -> int:
    return min(levels, key=lambda level: (-levels[level], level))


def _under_the_title(headings: list[_Heading]) -> int:
    """The level of the sections: that of the others with such a name ('1. Introduction' over 'References'); else one under
    the first heading, where no other stands beside it, or that of the first."""
    others = [heading for heading in headings if not heading.own]
    if not others:
        return 1
    named = Counter(heading.level for heading in others if _names_a_section(heading.line.text))
    if named:
        return _most(named)
    top = min(heading.level for heading in others)
    return top + 1 if others[0].level == top and sum(heading.level == top for heading in others) == 1 else top


def _of_sections(headings: list[_Heading], styles: dict[int, _Style]) -> set[_Style]:
    """The styles of the sections of a paper: all of their titles, two of them or the first have the names of such sections,
    met once in the document."""
    times = Counter(_A_NUMBER.sub("", heading.line.text.strip()).casefold() for heading in headings)
    titles: defaultdict[_Style, list[bool]] = defaultdict(list)
    for heading in headings:
        if heading.own:
            text = heading.line.text
            titles[styles[id(heading.line)]].append(_names_a_section(text) and times[_A_NUMBER.sub("", text.strip()).casefold()] == 1)
    first = {styles[id(heading.line)]: place for place, heading in reversed([*enumerate(headings)]) if heading.own}
    # two headings of chapters after it: an 'Introduction' of one of them
    return {style for style, named in titles.items() if all(named) or sum(named) > 1 or named[0] and sum(
        not heading.own and not _names_a_section(heading.line.text) for heading in headings[first[style]:]) < 2}
