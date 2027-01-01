"""The labels of a figure the document names are written together (`_pdf_figure_labels`)."""

from collections.abc import Callable
import io

import pytest
from reportlab.pdfgen.canvas import Canvas

from opendockit import convert
from opendockit.extractors._pdf_figure_labels import _one_under_the_other, _start_of_longest_run


_CAPTION = "Figure 1: The rain of the year."
_BODY = ("The measurements were taken every month at the same place and",
         "at the same hour, and are given below as they were noted down.")


def _chart(canvas: Canvas) -> None:
    canvas.setFont("Helvetica", 8)
    for step in range(5):
        canvas.drawString(5, 20 + 35 * step, str(100 * step))
    canvas.drawString(120, 150, "Seoul")
    canvas.drawString(200, 90, "Busan")


def _text(draw: Callable[[Canvas], object], caption: str = _CAPTION, caption_at: float = 404) -> str:
    buffer = io.BytesIO()
    canvas = Canvas(buffer, pagesize=(595, 842), invariant=1)
    canvas.setFont("Helvetica", 11)
    for number, line in enumerate(_BODY):
        canvas.drawString(72, 760 - 14 * number, line)
    canvas.beginForm("chart", 0, 0, 300, 180)
    draw(canvas)
    canvas.endForm()
    canvas.saveState()
    canvas.translate(100, 420)
    canvas.doForm("chart")
    canvas.restoreState()
    canvas.setFont("Helvetica", 11)
    canvas.drawString(100, caption_at, caption)
    canvas.drawString(72, 360, "The year was a dry one in the south of the country.")
    canvas.save()
    return convert(buffer.getvalue(), "a.pdf").text


class TestTheLabelsOfAFigure:
    def test_are_one_block_with_the_ticks_in_a_row(self) -> None:
        blocks = _text(_chart).split("\n\n")
        block = next(block for block in blocks if "Seoul" in block)
        assert sorted(block.split()) == ["0", "100", "200", "300", "400", "Busan", "Seoul"]
        assert "Seoul" in block.split("\n") and "Busan" in block.split("\n")
        assert any(len(line.split()) > 1 for line in block.split("\n"))
        assert _CAPTION in blocks

    def test_stay_as_they_are_when_nothing_names_the_figure(self) -> None:
        assert "Seoul" in _text(_chart, "The rain of the year.").split("\n\n")

    def test_do_not_take_in_a_caption_that_stands_in_the_drawing(self) -> None:
        def chart(canvas: Canvas) -> None:
            canvas.setFont("Helvetica", 8)
            for step in range(5):
                canvas.drawString(5, 40 + 30 * step, str(100 * step))
            canvas.drawString(120, 150, "Seoul")
            canvas.drawString(1, 1, ".")

        blocks = _text(chart, caption_at=419).split("\n\n")
        assert _CAPTION in blocks
        assert any("300 200 100 0" in block for block in blocks)

    def test_lose_no_word(self) -> None:
        named, unnamed = _text(_chart), _text(_chart, "The rain of the year.")
        assert sorted(named.replace("Figure 1:", "").split()) == sorted(unnamed.split())


class TestOneUnderTheOther:
    def test_numbers_that_follow_each_other_are_a_row(self) -> None:
        assert _one_under_the_other(["100", "80", "-5%", "Seoul", "Busan", "0.5"]) == "100 80 -5%\nSeoul\nBusan\n0.5"

    @pytest.mark.parametrize("mark", ["-", "=", "---", "- one", "+ one", "* one", "1. one", "9. 9.02", "| a", "\\# one"])
    def test_what_starts_a_block_of_markdown_stands_alone(self, mark: str) -> None:
        assert _one_under_the_other(["time", mark, "bins"]) == f"time\n\n{mark}\n\nbins"

    @pytest.mark.parametrize("text", ["Which of these cities had more rain in May than it had in April?", "two\nlines"])
    def test_a_longer_text_is_a_paragraph(self, text: str) -> None:
        assert _one_under_the_other(["Prompt", text, text]) == f"Prompt\n\n{text}\n\n{text}"


@pytest.mark.parametrize(("members", "start"), [([3], 3), ([1, 2, 5, 6, 7], 5), ([1, 2, 3, 6, 7], 1), ([1, 4, 8], 1)])
def test_the_block_stands_where_most_of_the_labels_do(members: list[int], start: int) -> None:
    assert _start_of_longest_run(members) == start
