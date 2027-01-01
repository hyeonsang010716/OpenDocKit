"""The face a document keeps for its headings: a font in a colour of their own, not the colour of its text."""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Iterator
import re

from opendockit._compat import sum
from opendockit.extractors._pdf_model import _BULLET_START, _HEADING_MIN_RATIO, _HEADING_SIZE_RATIO, _Face, _Line, _Page, _Paragraph
from opendockit.extractors._pdf_paragraphs import _ends_like_a_sentence, _heading_shaped


_LETTERS_SHARE = 0.8       # of the letters of a line, those in one face at least: the line is set in it
_CHROMA = 0.15             # the least difference between the parts of a colour that is none of the greys
_LARGE_PAGES = 2           # pages with a heading set large in the face, at least
_TEXT_SHARE = 0.05         # of the characters of the lines of the document, those in the face at the size of the text at most
_SHORT = 80                # characters of a line that may be a heading, and ...
_SHORT_SHARE = 0.9         # ... the share of the lines in the face at the size of the text that have no more
_LINES_TOGETHER = 2        # lines one after the other in the face: more are a text set in it
_TOGETHER_GAP = 6.0        # heights of a line, the most between two of them: a table found between them is none of the lines
_VALUE_UNDER = 30          # characters of a line under a name or a label, at most
_VALUE_GAP = 1.5           # heights of a line between the two, at most
# The full stop and the commas of Japanese and Chinese, which a bold line is not asked for
_SENTENCE_ENDS = ("\u3002", "\u3001", "\uff0c")
# The caption of a figure or a table in Korean, Japanese and Chinese, and the name of its source, as they are written in
# brackets ('[그림 1] …', '<표 2> …') or without a space ('図1 …')
_CAPTION = re.compile(r"[\[<(〈【]\s*(?:그림|표|사진|도표|자료|図|表|圖|图|写真)\s*\d|(?:図表|図|表|圖|图)\s*\d|(?:出典|出所|来源)\b")
# A figure set large ('44 sites', '12.4 bn', '38 %'), not the number of a section
_FIGURE = re.compile(r"\d[\d.,]*\s*(?:[^\w\s]|[a-z]|$)")


def _mark_lines_in_the_face_of_headings(pages: list[_Page], body_size: float) -> None:
    """Gives the weight of a bold line (`_Line.bold`) to a line set no larger than the text in the face of the larger
    headings, which is then asked as any bold line is (`_pdf_paragraphs._is_bold_heading`).

    A company sets the headings of its reports in a colour of their own, the lower ones at the size of the text and
    without weight. By size and weight alone they were text: of the headings of one report two in three.

    Deliberate: the colour has to be none of the greys and not that of the text. A font alone also sets captions, notes and
    the labels of figures. The face has to be seen in large headings on two pages (a figure or a sentence set large is
    none), in few characters of the document at the size of its text, and there in short lines (`_kept_for_headings`).
    Brands set more in their colour: names over a job, labels of charts, values. So a line right over a short one
    is none (`_names_a_value`), and three lines one after the other are a text in that colour. A line with a link is none, nor one
    that begins with a small letter (the middle of a sentence) or ends as a sentence of Japanese or Chinese does, nor a caption
    (Pinned by: test_pdf_heading_face.py)."""
    read = [page for page in pages if not page.simple]
    faces = _kept_for_headings(read, body_size) if body_size else frozenset()
    for page in read if faces else ():
        for first, last in _runs(page.lines, faces, body_size):
            run = page.lines[first:last]
            begins, ends = run[0].text.lstrip(), run[-1].text.rstrip()
            if (len(run) > _LINES_TOGETHER or any(line.links for line in run) or begins[:1].islower() or ends.endswith(_SENTENCE_ENDS)
                    or _CAPTION.match(begins) or _names_a_value(run, page.lines[last:last + 1])):
                continue
            for line in run:
                line.bold = True


def _kept_for_headings(pages: list[_Page], body_size: float) -> frozenset[_Face]:
    """The faces of the document that its large headings are set in and its text is not."""
    characters: Counter[_Face] = Counter()
    large: Counter[_Face] = Counter()
    small: defaultdict[_Face, list[int]] = defaultdict(list)
    for page in pages:
        for line in page.lines:
            if line.face:
                characters[line.face] += len(line.text)
                if line.size < body_size * _HEADING_SIZE_RATIO:
                    small[line.face].append(len(line.text))
        large.update({line.face for line in page.lines
                      if line.face and line.size >= body_size * _HEADING_MIN_RATIO and _may_be_a_large_heading(line)})
    if len(characters) < 2:
        return frozenset()
    text, total = characters.most_common(1)[0][0], sum(characters.values())
    return frozenset(face for face, seen in large.items()
                     if seen >= _LARGE_PAGES and _is_chromatic(face[1]) and face[1] != text[1] and sum(small[face]) <= _TEXT_SHARE * total
                     and sum(length <= _SHORT for length in small[face]) >= _SHORT_SHARE * len(small[face]))


def _may_be_a_large_heading(line: _Line) -> bool:
    text = line.text.strip()
    return _heading_shaped(_Paragraph([line])) and not _FIGURE.match(text) and not _ends_like_a_sentence(text)


def _runs(lines: list[_Line], faces: frozenset[_Face], body_size: float) -> Iterator[tuple[int, int]]:
    """Where the lines in one of the faces at the size of the text begin and end, those close under each other together."""
    first = None
    for place, line in enumerate(lines):
        inside = line.face in faces and line.size < body_size * _HEADING_SIZE_RATIO
        if first is not None and not (inside and line.face == lines[place - 1].face
                                      and -line.height <= line.top - lines[place - 1].bottom <= _TOGETHER_GAP * line.height):
            yield first, place
            first = None
        if inside and first is None:
            first = place
    if first is not None:
        yield first, len(lines)


def _names_a_value(run: list[_Line], after: list[_Line]) -> bool:
    """Whether the line after the run is a short one right under it: the job of a person, the value of a label."""
    last = run[-1]
    return any(len(line.text) < _VALUE_UNDER and not _BULLET_START.match(line.text) and line.x0 < last.x1 and last.x0 < line.x1
               and -last.height <= line.top - last.bottom <= _VALUE_GAP * last.height for line in after)


def _face_of(chars: list[dict]) -> _Face | None:
    """The family of the font and the colour `_LETTERS_SHARE` of the letters are drawn in; None where no one is."""
    found = Counter((str(char.get("fontname", "")), _colour(char.get("non_stroking_color"))) for char in chars if char["text"].isalpha())
    if not found:
        return None
    (name, colour), many = found.most_common(1)[0]
    if many < _LETTERS_SHARE * sum(found.values()):
        return None
    return re.split("[-,]", name.partition("+")[2] or name, maxsplit=1)[0], colour


def _colour(colour: object) -> tuple[float, ...]:
    parts = colour if isinstance(colour, tuple | list) else (colour,)
    return tuple(round(float(part), 2) for part in parts if isinstance(part, int | float))


def _is_chromatic(colour: tuple[float, ...]) -> bool:
    """Whether a colour of red, green and blue, or of four inks, is none of the greys. The parts of a colour of another
    kind go past 1 (the lightness of Lab up to 100), and it is not known here."""
    if len(colour) == 4:
        colour = tuple((1 - ink) * (1 - colour[3]) for ink in colour[:3])
    return len(colour) == 3 and max(colour) <= 1 and max(colour) - min(colour) >= _CHROMA
