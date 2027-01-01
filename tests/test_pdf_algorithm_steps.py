"""The numbers of the steps of an algorithm stand before their steps, in their order (`_pdf_row_joins`)."""

import io
from types import SimpleNamespace

from reportlab.pdfgen.canvas import Canvas

from opendockit import convert
from opendockit.extractors._pdf_model import _Line
from opendockit.extractors._pdf_row_joins import _put_steps_in_order


_STEPS = [(0, "Sort the trains by their time"), (0, "for each train k do"), (1, "count the trains at the station"), (1, "if the station is full then"),
          (2, "delay the train k"), (1, "else"), (2, "give a free track to the train k"), (1, "end if"), (0, "end for"), (0, "return the times")]
_COLUMN = ("The times of the trains are set by", "the order in which they come to the", "station, and a train that finds no",
           "free track waits for the first one", "that leaves. The others keep their", "times, as the table below shows for",
           "the ten stations of the line, where", "the trains of the morning were late", "by four minutes in the mean, and no", "train was late at the last of them.")


def _page(steps: list[tuple[str, int, str]], *, beside: tuple[str, ...] = (), pitch: float = 12) -> str:
    """Steps as [number, indent, text], the numbers written first as TeX does not but pdfminer groups them."""
    buffer = io.BytesIO()
    canvas = Canvas(buffer, pagesize=(595, 842), invariant=1)
    canvas.setFont("Helvetica", 10)
    canvas.drawString(72, 760, "The method is given in the steps below.")
    for row, (number, indent, text) in enumerate(steps):
        canvas.drawRightString(86, 720 - pitch * row, number)
        canvas.drawString(92 + 18 * indent, 720 - pitch * row, text)
    for row, line in enumerate(beside):
        canvas.drawString(320, 723 - pitch * row, line)
    canvas.save()
    return convert(buffer.getvalue(), "a.pdf").text


def _numbered(steps: list[tuple[int, str]]) -> list[tuple[str, int, str]]:
    return [(f"{number}:", indent, text) for number, (indent, text) in enumerate(steps, 1)]


def _lines(text: str) -> list[str]:
    return [line for line in text.split("\n") if line[:1].isdigit()]


_WRITTEN = [f"{number}: {text}" for number, (_, text) in enumerate(_STEPS, 1)]


class TestStepsOfAnAlgorithm:
    def test_each_step_has_its_number(self) -> None:
        assert _lines(_page(_numbered(_STEPS))) == _WRITTEN

    def test_beside_a_column_of_text_too(self) -> None:
        text = _page(_numbered(_STEPS), beside=_COLUMN)
        assert _lines(text) == _WRITTEN
        assert "\n".join(_COLUMN) in text

    def test_a_step_of_two_lines_keeps_them_together(self) -> None:
        steps = _numbered(_STEPS[:4])
        steps.insert(3, ("", 1, "and note them in the list"))
        text = _page(steps)
        assert "3: count the trains at the station\nand note them in the list" in text
        assert _lines(text) == _WRITTEN[:4]

    def test_a_number_that_is_not_counted_on_stays_alone(self) -> None:
        lines = _page([("7:", 2, "the gate is opened"), ("20:", 2, "the gate is closed")]).split("\n")
        assert "7: the gate is opened" not in lines
        assert "20: the gate is closed" not in lines

    def test_a_step_joined_to_the_next_column_does_not_draw_that_column_in(self) -> None:
        def line(text: str, x0: float, x1: float, row: float) -> _Line:
            return _Line(top=100 + 12 * row, bottom=110 + 12 * row, x0=x0, x1=x1, text=text, size=10)

        steps = [line(f"{number}: step", 72, 250 if number != 3 else 525, number) for number in range(1, 9)]
        beside = [line(f"text {row}", 307, 525, row + 0.4) for row in (1, 2, 4, 5, 6)]
        page = SimpleNamespace(lines=[*steps[:3], steps[4], steps[3], *steps[5:], *beside])
        _put_steps_in_order(page)
        assert page.lines == [*steps, *beside]
