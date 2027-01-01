"""What stands at one height in two columns of text is not joined into one line (`_pdf_row_joins._Gutter`)."""

import io
from types import SimpleNamespace

import pytest
from reportlab.pdfgen.canvas import Canvas

from opendockit import convert
from opendockit.extractors._pdf_model import _Line
from opendockit.extractors._pdf_row_joins import _gutter_of_text


_LEFT = [f"the rain of year {row} was measured at ten of the places" for row in range(10, 34)]
_RIGHT = [f"and the sun of day {row} was seen at only two of them" for row in range(10, 34)]
_PITCH = 13


def _page(left: dict[int, list[tuple[float, str]]], right: dict[int, list[tuple[float, str]]]) -> str:
    """Two columns of 24 lines; the rows in `left` and `right` hold other pieces [x, text] in place of the line there."""
    buffer = io.BytesIO()
    canvas = Canvas(buffer, pagesize=(595, 842), invariant=1)
    canvas.setFont("Helvetica", 10)
    for column, lines, x in ((left, _LEFT, 60), (right, _RIGHT, 312)):
        for row, text in enumerate(lines):
            for at, piece in column.get(row, [(x, text)]):
                canvas.drawString(at, 740 - _PITCH * row, piece)
    canvas.save()
    return convert(buffer.getvalue(), "a.pdf").text


def _mixed(text: str) -> list[str]:
    return [line for line in text.split("\n") if "the sun of day" in line and not line.startswith("and the sun of day")]


class TestPiecesOfTwoColumns:
    def test_a_legend_is_not_joined_to_the_text_beside_it(self) -> None:
        names = {row: [(200, name), (270, f"({row})")] for row, name in enumerate(("Ricci", "Zou", "Toba", "Corral", "Lanzuisi"), 8)}
        text = _page(names, {})
        assert not _mixed(text)
        assert "\n".join(_RIGHT[6:14]) in text

    @pytest.mark.parametrize("mark", ["3.", "(3)", "b)"])
    def test_a_number_at_the_end_of_a_line_is_no_list_number_of_the_text_beside_it(self, mark: str) -> None:
        assert not _mixed(_page({10: [(60, "Number of pages"), (278, mark)]}, {}))

    def test_the_numbers_of_a_list_in_the_right_column_are_its_own(self) -> None:
        text = _page({}, {row: [(312, f"{row - 8}."), (330, "see the sun of the day")] for row in (9, 10, 11)})
        assert [f"{number}. see the sun of the day" in text for number in (1, 2, 3)] == [True] * 3

    @pytest.mark.parametrize("beside", [0, 1])
    def test_only_a_row_with_running_text_is_parted(self, beside: int) -> None:
        def line(x0: float, x1: float, row: int) -> _Line:
            return _Line(top=100 + 12 * row, bottom=110 + 12 * row, x0=x0, x1=x1, text="text", size=10)

        left, right = ([line(x0, x0 + 230, row) for row in range(20)] for x0 in (60, 312))
        gutter = _gutter_of_text(SimpleNamespace(lines=[*left, *right], width=595))
        pieces = [line(60, 90, 30), line(400, 420, 30)]
        assert gutter.parts(pieces) == []
        row = [pieces[0], right[5]] if beside else [left[5], pieces[1]]
        assert gutter.parts(row) == [row[:1], row[1:]]
        assert gutter.parts([right[5], pieces[1]]) == []
        assert _gutter_of_text(SimpleNamespace(lines=[*left, *right[:5]], width=595)).parts(row) == []
