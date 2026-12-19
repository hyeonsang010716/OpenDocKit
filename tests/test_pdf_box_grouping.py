"""Text boxes are grouped as pdfminer groups them, though the search for a box between two ends at the third one found
(`_pdf_pdfminer._BOXES_BETWEEN`)."""

import random

from pdfminer.layout import LAParams, LTLayoutContainer, LTTextBoxHorizontal, LTTextBoxVertical, LTTextGroup
import pytest

from opendockit.extractors import _pdf_pdfminer


_PAGE = (0, 0, 600, 800)


def _box(x0: float, y0: float, width: float, height: float, vertical: bool = False) -> object:
    box = LTTextBoxVertical() if vertical else LTTextBoxHorizontal()
    box.set_bbox((x0, y0, x0 + width, y0 + height))
    return box


def _page(seed: int) -> list[tuple]:
    """Boxes on a coarse grid: many pairs are equally distant, many boxes touch, overlap or lie in the same place."""
    draw = random.Random(seed)
    step = draw.choice((10, 25, 50, 100))
    return [(draw.randrange(0, 560, step), draw.randrange(0, 760, step), draw.choice((5, 40, 200)), draw.choice((5, 12, 60)),
             draw.random() < 0.1) for _ in range(draw.randrange(2, 70))]


def _grouped(places: list[tuple], monkeypatch: pytest.MonkeyPatch, between: int | None) -> list:
    """The tree of groups of the boxes, each box written as its number, and the order the boxes are read in."""
    boxes = [_box(*place) for place in places]
    numbers = {id(box): number for number, box in enumerate(boxes)}
    monkeypatch.setattr(_pdf_pdfminer, "_BOXES_BETWEEN", between)
    token = _pdf_pdfminer._INFLATE_BUDGET.set(_pdf_pdfminer._InflateBudget(1_000_000))
    try:
        groups = LTLayoutContainer(_PAGE).group_textboxes(LAParams(), boxes)
    finally:
        _pdf_pdfminer._INFLATE_BUDGET.reset(token)

    def tree(member: object) -> object:
        return (type(member).__name__, [tree(inner) for inner in member]) if isinstance(member, LTTextGroup) else numbers[id(member)]

    return [tree(group) for group in groups]


@pytest.mark.parametrize("seed", range(60))
def test_the_groups_are_those_of_a_search_through_every_box(seed, monkeypatch):
    places = _page(seed)

    assert _grouped(places, monkeypatch, _pdf_pdfminer._BOXES_BETWEEN) == _grouped(places, monkeypatch, None)


def test_two_boxes_found_would_not_be_enough(monkeypatch):
    """The two boxes themselves are found too: the third is the first that can be another."""
    assert any(_grouped(_page(seed), monkeypatch, 2) != _grouped(_page(seed), monkeypatch, None) for seed in range(60))


def test_the_search_between_two_boxes_ends_at_the_third(monkeypatch):
    given = []
    find = _pdf_pdfminer._find_unbounded

    def counting(plane: object, area: tuple) -> object:
        given.append(0)
        for found in find(plane, area):
            given[-1] += 1
            yield found

    monkeypatch.setattr(_pdf_pdfminer, "_find_unbounded", counting)
    for seed in range(10):
        _grouped(_page(seed), monkeypatch, _pdf_pdfminer._BOXES_BETWEEN)
    cut = max(given)
    given.clear()
    for seed in range(10):
        _grouped(_page(seed), monkeypatch, None)

    assert cut == 3 < max(given)


def test_the_neighbours_of_a_line_are_all_found():
    """Lines are put into boxes by every line near them: that search is not cut."""
    plane = _pdf_pdfminer.Plane(_PAGE)
    plane.extend([_box(10, 10 * row, 50, 10) for row in range(20)])
    token = _pdf_pdfminer._INFLATE_BUDGET.set(_pdf_pdfminer._InflateBudget(1_000_000))
    try:
        assert len(list(plane.find(_PAGE))) == 20
    finally:
        _pdf_pdfminer._INFLATE_BUDGET.reset(token)
