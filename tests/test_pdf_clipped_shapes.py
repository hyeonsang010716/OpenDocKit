"""Lines and boxes are read as far as the clipping path shows them."""

from io import BytesIO

import pdfplumber
import pytest

from opendockit import convert
from tests.test_pdf_clipped_text import _at, _form, _page

_CLIP = b"q 50 100 400 600 re W n "


def _boxes(content: bytes, kind: str = "rects", **page: object) -> list[tuple[int, int, int, int]]:
    """(left, bottom, right, top) of the shapes of the page, from its lower left corner."""
    with pdfplumber.open(BytesIO(_page(content, **page))) as pdf:
        return [tuple(round(shape[side]) for side in ("x0", "y0", "x1", "y1")) for shape in getattr(pdf.pages[0], kind)]


class TestATableThatRunsPastThePage:
    """A web page printed to a PDF draws a table of several pages whole on each of them and clips it to the text."""

    def _printed(self, *, clip: bytes) -> str:
        rows = b"".join(b"60 %d 150 20 re S 210 %d 150 20 re S " % (y, y) for y in range(-500, 660, 20))
        words = b"".join(_at(65, y + 6, b"Name %d" % y) + _at(215, y + 6, b"%d.5" % y) for y in range(100, 660, 20))
        return convert(_page(clip + rows + words + b"Q " + _at(70, 66, b"2024 Smith et al. 8 of 12")), "a.pdf").text

    def test_the_foot_of_the_page_is_no_row_of_the_table(self):
        lines = self._printed(clip=_CLIP).splitlines()

        assert "2024 Smith et al. 8 of 12" in lines
        assert "| Name 100 | 100.5 |" in lines

    def test_without_the_clip_the_table_is_on_the_page_there(self):
        assert "2024 Smith et al. 8 of 12" not in self._printed(clip=b"q ").splitlines()


class TestShapesAndTheirClip:
    def test_a_box_is_cut_to_the_clip(self):
        assert _boxes(_CLIP + b"0.9 g 100 -500 200 900 re f 20 300 500 50 re f Q") == [(100, 100, 300, 400), (50, 300, 450, 350)]

    def test_a_line_is_cut_to_the_clip(self):
        assert _boxes(_CLIP + b"100 -500 m 100 900 l S 0 300 m 500 300 l S Q", "lines") == [(100, 100, 100, 700), (50, 300, 450, 300)]

    @pytest.mark.parametrize(("kind", "drawn"), [
        ("rects", b"100 20 200 50 re f"), ("rects", b"470 300 50 50 re S"), ("lines", b"100 50 m 300 50 l S"),
        ("rects", b"10 300 20 20 re f"), ("rects", b"100 720 50 20 re f"), ("curves", b"100 20 m 150 60 200 60 250 20 c S")])
    def test_a_shape_outside_the_clip_is_not_on_the_page(self, kind, drawn):
        assert _boxes(_CLIP + drawn + b" Q", kind) == []
        assert len(_boxes(drawn, kind)) == 1

    def test_only_the_shapes_of_the_clip_are_cut(self):
        content = b"100 20 200 50 re f " + _CLIP + b"100 20 200 50 re f 100 300 50 50 re f Q 100 40 200 50 re f"

        assert _boxes(content) == [(100, 20, 300, 70), (100, 300, 150, 350), (100, 40, 300, 90)]

    def test_each_box_of_one_path_is_cut(self):
        assert _boxes(_CLIP + b"100 20 200 50 re 100 300 900 50 re f Q") == [(100, 300, 450, 350)]

    def test_half_the_width_of_a_line_may_stand_out(self):
        assert _boxes(_CLIP + b"0 g 48.4 98.4 200 50 re f Q") == [(48, 98, 248, 148)]

    @pytest.mark.parametrize("clip", [b"q 0 0 595 842 re W n ", b"q 1 1 593 840 re W n ", b"q -10 -10 700 900 re W n "])
    def test_a_box_that_runs_off_the_page_keeps_its_sides(self, clip):
        assert _boxes(clip + b"0.5 g -28 -28 200 900 re f 500 300 200 20 re f Q") == [(-28, -28, 172, 872), (500, 300, 700, 320)]

    def test_the_white_ground_of_the_page_gets_no_sides_around_the_text(self):
        assert _boxes(_CLIP + b"1 g 0 0 595 842 re f 100 -500 200 900 re f Q") == [(0, 0, 595, 842), (100, 100, 300, 400)]

    def test_a_coloured_ground_and_one_with_a_line_around_it_are_cut(self):
        assert _boxes(_CLIP + b"0.9 g 0 0 595 842 re f 1 g 0 0 595 842 re B Q") == [(50, 100, 450, 700)] * 2

    def test_a_slanted_line_that_runs_out_is_left_as_it_is(self):
        assert _boxes(_CLIP + b"100 0 m 300 400 l S Q", "lines") == [(100, 0, 300, 400)]

    def test_a_clip_that_shows_nothing_cuts_nothing(self):
        assert _boxes(b"q 50 100 50 50 re W n 300 300 50 50 re W n 0 g 60 -10 20 200 re f Q") == [(60, -10, 80, 190)]

    def test_a_shape_in_a_form_is_cut_to_the_box_of_the_form(self):
        content = b"q 1 0 0 1 100 200 cm /Fm Do Q"

        assert _boxes(content, forms={b"Fm": _form(b"0.5 g 10 -100 20 300 re f", box=b"[0 0 100 50]")}) == [(110, 200, 130, 250)]

    def test_the_path_of_a_cut_shape_is_that_of_what_is_left(self):
        with pdfplumber.open(BytesIO(_page(_CLIP + b"0.5 g 100 -500 200 900 re f Q"))) as pdf:
            box = pdf.pages[0].rects[0]

        assert [round(value) for value in (box["top"], box["bottom"], box["height"], box["width"])] == [442, 742, 300, 200]
        assert sorted({(round(x), round(y)) for x, y in box["pts"]}) == [(100, 442), (100, 742), (300, 442), (300, 742)]
        assert [step[0] for step in box["path"]] == ["m", "l", "l", "l", "h"]
        assert {round(y) for step in box["path"] for _, y in step[1:]} == {442, 742}
