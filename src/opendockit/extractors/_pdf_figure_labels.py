"""The labels of a figure, written together: the ticks of its axes in rows, its other labels one under the other."""

from bisect import bisect_left, bisect_right
from collections.abc import Collection, Iterable, Sequence
import re

from opendockit.extractors._pdf_drawings import _FIGURE_NAME
from opendockit.extractors._pdf_model import _Line, _Paragraph


_Box = tuple[float, float, float, float]

_NUMBER = r"[-\u2212\u2013+]?[\d.,]*\d[\d.,]*(?:[eE][-\u2212+]?\d+)?\s?[%kKM]?"
_TICKS = re.compile(rf"{_NUMBER}(?:\s+{_NUMBER})*")
# A text that is a block of Markdown, or makes one of the line over it: '-' under 'time' made a heading of 'time'
_BLOCK_MARK = re.compile(r"[-+*](?:\s|$)|[-=]+$|[>|#~`\\]|\d+[.)](?:\s|$)")
_LABEL_MAX = 60  # characters: a longer text in a figure (a prompt, a step of an example) is a paragraph of its own


def _write_labels_together(items: list[tuple[float, str, bool]], written: dict[int, int], paragraphs: Sequence[_Paragraph],
                           figures: Sequence[_Box]) -> None:
    """Write the labels of each figure the document names (`_pdf_drawings._named_figures`) as one block of `items`, in the
    place of one of them; the others keep their place, empty, as what is placed by them (tables, pictures) needs them.
    `written` holds the paragraphs that are text, each with the index of its item; headings and listings are not in it.

    Each tick of a chart was a paragraph, and so was each label of a diagram: in 135 papers 7,352 of them stood in rows of
    twelve or more, between the lines of the text. No word is left out.
    Pinned by: test_pdf_figure_labels.py (docs/decisions/pdf-tables.md)."""
    for members in _labels_of_figures(paragraphs, figures, written):
        block = _one_under_the_other([items[written[index]][1] for index in members])
        place = _start_of_longest_run(members)
        for index in members:
            top, _, is_block = items[written[index]]
            items[written[index]] = (top, block if index == place else "", is_block)


def _labels_of_figures(paragraphs: Sequence[_Paragraph], figures: Sequence[_Box], written: Collection[int]) -> list[list[int]]:
    """The paragraphs (by index, those in `written` only) all of whose lines have their middle in one figure, by figure. One
    that stands in two figures belongs to the first; one alone in its figure is left as it is,
    and so is a caption: it may stand a little inside the drawing."""
    if not figures:
        return []
    found: list[list[int]] = []
    taken: set[int] = set()
    by_height = sorted((_middle(paragraphs[index].lines[0])[1], index) for index in written
                       if not _FIGURE_NAME.match(paragraphs[index].lines[0].text))  # by height: not every one for every figure
    for x0, top, x1, bottom in figures:
        near = by_height[bisect_left(by_height, (top,)):bisect_right(by_height, (bottom, len(paragraphs)))]
        inside = sorted(index for _, index in near if index not in taken and all(
            x0 <= x <= x1 and top <= y <= bottom for x, y in map(_middle, paragraphs[index].lines)))
        if len(inside) > 1:
            found.append(inside)
            taken.update(inside)
    return found


def _middle(line: _Line) -> tuple[float, float]:
    return (line.x0 + line.x1) / 2, (line.top + line.bottom) / 2


def _start_of_longest_run(members: list[int]) -> int:
    """The first of the longest run of paragraphs that follow each other: where most of the labels stand already."""
    start = best = members[0]
    longest = 0
    for before, index in zip([None, *members], members, strict=False):
        if before is None or index != before + 1:
            start = index
        if index - start + 1 > longest:
            longest, best = index - start + 1, start
    return best


def _one_under_the_other(texts: Iterable[str]) -> str:
    """The labels a line each, and the numbers that follow each other in one line. Deliberate: labels at one height stay
    apart, as the names of two boxes side by side, each of two lines, would be mixed. A long text, one of several lines
    and one that starts as a block of Markdown does stand between blank lines, as they did."""
    block = ""
    before = ""  # what the last text was: "ticks", "label" or "text"
    for text in filter(None, map(str.strip, texts)):
        if len(text) > _LABEL_MAX or "\n" in text or _BLOCK_MARK.match(text):
            kind = "text"
        else:
            kind = "ticks" if _TICKS.fullmatch(text) else "label"
        joint = "" if not block else " " if kind == before == "ticks" else "\n\n" if "text" in (kind, before) else "\n"
        block += joint + text
        before = kind
    return block
