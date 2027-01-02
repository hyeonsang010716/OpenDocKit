"""Two columns that pdfminer read in halves are read one after the other (`_pdf_reading_order._read_halves_of_columns_together`)."""

import io
from types import SimpleNamespace

import pytest
from reportlab.pdfgen.canvas import Canvas

from opendockit import convert
from opendockit.extractors._pdf_reading_order import _read_halves_of_columns_together


_LEFT, _RIGHT = (60.0, 290.0), (310.0, 540.0)
_WORDS = "of the rain that was measured at ten places"


def _part(name: str, side: tuple[float, float], top: float, count: int = 12, first: str = "", last: str = "") -> list[SimpleNamespace]:
    """`count` lines of a column from `top` down, the first and the last with other words."""
    texts = [f"The {name} {row} {_WORDS}." for row in range(count)]
    texts[0], texts[-1] = first or texts[0], last or texts[-1]
    return [SimpleNamespace(x0=side[0], x1=side[1], top=top + 12 * row, bottom=top + 12 * row + 10, height=10, text=text)
            for row, text in enumerate(texts)]


def _sheet(lines: list[SimpleNamespace], **page) -> SimpleNamespace:
    return SimpleNamespace(**{"lines": lines, "width": 600.0, "simple": False, "two_pages": False, "tables": [], "figures": [], "rules": [],
                              "bands": [], **page})


def _order(upper_left: dict, upper_right: dict, lower_left: dict, lower_right: dict, **page) -> list[str]:
    """The parts in the order they are read on a page that was read in halves, each with the words given for it."""
    left = page.pop("left", _LEFT)
    parts = {"a": _part("a", left, 80, **upper_left), "c": _part("c", _RIGHT, 80, **upper_right),
             "b": _part("b", left, 245, **lower_left), "d": _part("d", _RIGHT, 250, **lower_right)}
    lines = [line for part in parts.values() for line in part]
    lines[:0] = page.pop("beside", [])
    sheet = _sheet(lines, **page)
    _read_halves_of_columns_together(sheet)
    of = {id(line): name for name, part in parts.items() for line in part}
    names = [of[id(line)] for line in sheet.lines if id(line) in of]
    return [name for at, name in enumerate(names) if not at or names[at - 1] != name]


_CUT = {"last": "The mean of all the places was lower than the"}
_GOES_ON = {"first": "mean of the year before, which had been dry."}


class TestHalvesOfColumns:
    def test_a_sentence_goes_on_in_the_left_column(self) -> None:
        assert _order(_CUT, {}, _GOES_ON, {}) == ["a", "b", "c", "d"]

    def test_a_sentence_goes_on_in_the_right_column(self) -> None:
        assert _order({}, _CUT, {}, _GOES_ON) == ["a", "b", "c", "d"]

    def test_halves_without_evidence_are_left_as_read(self) -> None:
        assert _order({}, {}, {}, {}) == ["a", "c", "b", "d"]

    @pytest.mark.parametrize("last", ["3. Isolated Star Cluster", "3.1 Numbers of the Stars", "IV. DATA ANALYSIS", "B. Results of the Year", "B.2. Prediction of Motion",
                                      "4.1 Datasets", "4.1.2. Metrics"])
    def test_a_heading_has_its_text_after_it(self, last: str) -> None:
        assert _order({"last": last}, {}, {}, {}) == _order({}, {"last": last}, {}, {}) == ["a", "b", "c", "d"]

    @pytest.mark.parametrize("last", ["Time:", "from which it turns out that:", "3 of the ten places were dry", "3. The rain fell at ten places, and it was cold.", "A mean of all the places",
                                      "4 Places", "2.5 GHz", "4.1 Dry places"])
    def test_other_ends_announce_nothing(self, last: str) -> None:
        assert _order({"last": last}, {}, {}, {}) == ["a", "c", "b", "d"]

    def test_evidence_for_both_orders_is_none(self) -> None:
        assert _order(_CUT, {}, {**_GOES_ON, **_CUT}, _GOES_ON) == ["a", "c", "b", "d"]

    @pytest.mark.parametrize(("later", "earlier"), [
        ("5 Experimental Results", "4.6 Experimental Design"), ("v = at + b (3)", "s = vt (2)"), ("[29] L. Lyu, Maps of the sky.", "[18] L. Jin, On maps.")])
    def test_numbers_out_of_turn(self, later: str, earlier: str) -> None:
        assert _order({}, {"first": later}, {"first": earlier}, {}) == ["a", "b", "c", "d"]
        assert _order({}, {"first": earlier}, {"first": later}, {}) == ["a", "c", "b", "d"]

    @pytest.mark.parametrize("across", [
        {"tables": [SimpleNamespace(x0=60, top=224, x1=540, bottom=243)]}, {"figures": [(60, 224, 540, 243)]},
        {"rules": [(235, 200, 400)]}, {"bands": [(228, 240, 60, 540)]}])
    def test_nothing_is_joined_past_what_reaches_over_the_gap(self, across: dict) -> None:
        assert _order(_CUT, {}, _GOES_ON, {}, **across) == ["a", "c", "b", "d"]

    def test_a_picture_in_one_column_does_not_part_it(self) -> None:
        assert _order(_CUT, {}, _GOES_ON, {}, figures=[(60, 224, 290, 243)]) == ["a", "b", "c", "d"]


class TestNumbersBeforeTheRightColumn:
    def test_they_stay_with_their_text(self) -> None:
        """The number of a clause or a reference hangs in the gap before the right column."""
        upper_left, lower_left = _part("a", _LEFT, 80, **_CUT), _part("b", _LEFT, 245, **_GOES_ON)
        upper_right, lower_right = _part("c", _RIGHT, 80), _part("d", _RIGHT, 250)
        for part, number in ((upper_right, "8.6"), (lower_right, "9.1")):
            part.insert(6, SimpleNamespace(x0=293.0, x1=307.0, top=part[6].top, bottom=part[6].bottom, height=10, text=number))
        sheet = _sheet([*upper_left, *upper_right, *lower_left, *lower_right])
        _read_halves_of_columns_together(sheet)
        assert [line.text for line in sheet.lines] == [line.text for part in (upper_left, lower_left, upper_right, lower_right) for line in part]


class TestTextsSideBySide:
    def test_clauses_with_the_same_numbers(self) -> None:
        upper, lower = {"first": "4.1 The one of the two", **_CUT}, {**_GOES_ON, "last": "4.2 The other of them"}
        assert _order(upper, upper, lower, {**lower, "first": "The mean of the year before."}) == ["a", "c", "b", "d"]

    def test_two_scripts(self) -> None:
        sides = {"first": "\u7d0d\u5165\u696d\u8005\u306f" * 300}
        assert _order(_CUT, sides, _GOES_ON, sides) == ["a", "c", "b", "d"]


    @pytest.mark.parametrize(("clauses", "side_by_side"), [(6, True), (4, False)])
    def test_clauses_that_begin_level_all_down_the_page(self, clauses: int, side_by_side: bool) -> None:
        """The sentence goes on by chance from one clause to the next."""
        words = {"first": "mean of the year before, which had been dry.", "last": "The mean of all the places was lower than the"}
        other = {"first": "Of the year before nothing at all is known.", "last": "Nobody was there at the time to look."}
        parts = [_part(f"{side}{at}", span, 80 + 50 * at, count=3 if side_by_side else 4, **given)
                 for at in range(clauses) for side, span, given in (("l", _LEFT, words), ("r", _RIGHT, other))]
        lines = [line for part in parts for line in part]
        sheet = _sheet(lines)
        _read_halves_of_columns_together(sheet)
        assert ([id(line) for line in sheet.lines] == [id(line) for line in lines]) is side_by_side


class TestPagesOfOtherKinds:
    @pytest.mark.parametrize(("third", "read"), [(True, ["a", "c", "b", "d"]), (False, ["a", "b", "c", "d"])])
    def test_a_page_of_three_columns(self, third: bool, read: list[str]) -> None:
        """The left side holds two columns itself: short lines stand beside its wide ones on many rows."""
        beside = _part("e", (50.0, 130.0), 80, count=6) if third else []
        assert _order(_CUT, {}, _GOES_ON, {}, left=(140.0, 290.0), beside=beside) == read

    def test_a_page_without_a_wide_line(self) -> None:
        buffer = io.BytesIO()
        canvas = Canvas(buffer, pagesize=(595, 842), invariant=1)
        canvas.drawString(72, 700, "Short")
        canvas.save()
        assert "Short" in convert(buffer.getvalue(), "a.pdf").text
