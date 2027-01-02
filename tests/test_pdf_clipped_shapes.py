"""Lines and boxes outside the clipping path are not read, and those that run off the page are cut to it."""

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
    def test_a_box_that_runs_off_the_page_is_cut_to_the_clip(self):
        assert _boxes(_CLIP + b"0.9 g 100 -500 200 900 re f -20 300 900 50 re f Q") == [(100, 100, 300, 400), (50, 300, 450, 350)]

    def test_a_line_that_runs_off_the_page_is_cut_to_the_clip(self):
        assert _boxes(_CLIP + b"100 -500 m 100 900 l S -20 300 m 700 300 l S Q", "lines") == [
            (100, 100, 100, 700), (50, 300, 450, 300)]

    def test_a_shape_that_ends_on_the_page_keeps_its_sides(self):
        assert _boxes(_CLIP + b"0.9 g 20 50 500 300 re f 100 10 200 900 re f Q") == [(20, 50, 520, 350), (100, 10, 300, 700)]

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
        assert _boxes(_CLIP + b"1 g -50 -50 700 942 re f Q") == [(-50, -50, 650, 892)]

    def test_a_white_box_that_runs_off_the_page_stays_as_it_was_drawn_and_a_white_line_is_cut(self):
        assert _boxes(_CLIP + b"1 g 100 -500 200 900 re f 100 -500 2 900 re f Q") == [(100, -500, 300, 400), (100, 100, 102, 400)]

    @pytest.mark.parametrize("lines", [
        b"100 -500 1 900 re 299 -500 1 900 re f", b"100 -500 1 900 re f 299 -500 1 900 re f", b"1 w 100 -500 m 100 400 l S 300 -500 m 300 400 l S"])
    def test_a_white_box_goes_when_both_its_sides_are_drawn_as_lines(self, lines):
        content = _CLIP + b"0 g 60 300 9 9 re f 1 g 100 -500 200 900 re f 0.8 g " + lines + b" 0 g 70 300 9 9 re f Q"
        boxes = [*_boxes(content), *_boxes(content, "lines")]

        assert (100, -500, 300, 400) not in boxes
        assert len(boxes) == len(set(boxes)) == 4
        assert {box[1] for box in boxes} == {100, 300}

    @pytest.mark.parametrize("lines", [
        b"100 -500 1 900 re f", b"100 -500 1 900 re f 200 -500 1 900 re f", b"100 300 200 1 re f 100 350 200 1 re f",
        b"100 -500 1 900 re f -20 399 700 1 re f", b"100 -500 200 900 re f"])
    def test_a_white_box_with_one_side_drawn_stays(self, lines):
        assert (100, -500, 300, 400) in _boxes(_CLIP + b"1 g 100 -500 200 900 re f 0.8 g " + lines + b" Q")

    def test_white_cells_that_run_off_the_page_are_a_table(self):
        rows = b"".join(b"-10 %d 229 29 re f 220 %d 320 29 re f " % (y, y) for y in (600, 570, 540))
        words = b"".join(_at(60, y + 10, b"Name %d" % y) + _at(230, y + 10, b"%d.5" % y) for y in (600, 570, 540))
        text = convert(_page(b"q 50 100 500 600 re W n 0.2 g -10 539 550 91 re f 1 g " + rows + b"0 g " + words + b"Q"), "a.pdf").text

        assert "| Name 570 | 570.5 |" in text

    def test_a_coloured_ground_and_one_with_a_line_around_it_are_cut(self):
        assert _boxes(_CLIP + b"0.9 g -50 -50 700 942 re f 1 g -50 -50 700 942 re B Q") == [(50, 100, 450, 700)] * 2

    def test_a_slanted_line_that_runs_out_is_left_as_it_is(self):
        assert _boxes(_CLIP + b"100 -50 m 300 400 l S Q", "lines") == [(100, -50, 300, 400)]

    @pytest.mark.parametrize("second", [b"300 300 50 50", b"300 100 50 50", b"50 300 50 50", b"100.5 100 50 50"])
    def test_nothing_is_seen_under_two_clips_that_lie_apart(self, second):
        clips = b"q 50 100 50 50 re W n " + second + b" re W n 0 g "

        assert _boxes(clips + b"60 -10 20 200 re f 60 110 250 20 re f Q 60 110 20 20 re f") == [(60, 110, 80, 130)]

    def test_clips_that_touch_cut_nothing(self):
        assert _boxes(b"q 50 100 50 50 re W n 100 100 50 50 re W n 0 g 60 110 250 20 re f 60 -10 250 200 re f Q") == [(60, 110, 310, 130), (60, -10, 310, 190)]

    def test_the_part_of_a_drawing_that_is_cropped_away_is_no_table_in_the_text(self):
        """A paper shows the right half of a drawing it embeds whole. Each box of the left half has a clip of its own, outside the box of
        the form: they lay over the text beside the figure and cut its words in two."""
        boxes = b"".join(b"q %d %d 100 40 re W n %d %d 100 40 re S Q " % (x, y, x, y) for x in (-208, -103, 0) for y in (0, 45, 90))
        words = b"".join(_at(60, 405 + 15 * line, b"These words of the text stand where a box is drawn") for line in range(9))
        page = _page(words + b"q 1 0 0 1 300 400 cm /Fm Do Q", forms={b"Fm": _form(boxes, box=b"[0 0 105 135]")})

        assert convert(page, "a.pdf").text.count("These words of the text stand where a box is drawn") == 9

    @pytest.mark.parametrize("foot", [b"102.5", b"101.9", b"100.5"])
    def test_the_line_under_a_sheet_is_no_row_of_it(self, foot):
        """Excel clips every cell to itself. The row under the foot of the page is under no clip that is left."""
        cells = b"".join(b"q %d %d 90 20 re W n %d %d 90 20 re S Q " % (x, y, x, y) for x in (100, 190) for y in range(-20, 300, 20))
        words = b"".join(_at(105, y + 6, b"Name %d" % y) + _at(195, y + 6, b"%d.5" % y) for y in range(120, 300, 20))

        text = convert(_page(b"q 50 " + foot + b" 400 600 re W n " + cells + b"Q " + words + _at(120, 88, b"Foot of the page 8 of 12")), "a.pdf").text

        assert "Foot of the page 8 of 12" in text.splitlines()

    def test_the_path_of_a_cut_shape_is_that_of_what_is_left(self):
        with pdfplumber.open(BytesIO(_page(_CLIP + b"0.5 g 100 -500 200 900 re f Q"))) as pdf:
            box = pdf.pages[0].rects[0]

        assert [round(value) for value in (box["top"], box["bottom"], box["height"], box["width"])] == [442, 742, 300, 200]
        assert sorted({(round(x), round(y)) for x, y in box["pts"]}) == [(100, 442), (100, 742), (300, 442), (300, 742)]
        assert [step[0] for step in box["path"]] == ["m", "l", "l", "l", "h"]
        assert {round(y) for step in box["path"] for _, y in step[1:]} == {442, 742}

    def test_a_shape_in_a_form_is_cut_to_the_box_of_the_form(self):
        content = b"q 1 0 0 1 100 200 cm /Fm Do Q"

        assert _boxes(content, forms={b"Fm": _form(b"0.5 g 10 -300 20 1000 re f", box=b"[0 0 100 550]")}) == [(110, 200, 130, 750)]

    def test_a_thick_line_beside_the_clip_is_kept_while_its_ink_shows(self):
        assert _boxes(b"q 50 304 470 300 re W n 12 w 60 300 m 510 300 l S 60 290 m 510 290 l S Q", "lines") == [(60, 300, 510, 300)]

    def test_the_tag_of_a_path_outside_does_not_go_to_the_letter_before_it(self):
        content = (b"/P << /MCID 0 >> BDC " + _at(70, 720, b"Text") + b"EMC " + _CLIP
                   + b"/Artifact BMC 100 20 50 50 re 200 20 50 50 re f EMC Q")
        with pdfplumber.open(BytesIO(_page(content))) as pdf:
            page = pdf.pages[0]

            assert not page.rects
            assert [(char["tag"], char["mcid"]) for char in page.chars] == [("P", 0)] * 4


class TestAPageDrawnInParts:
    """A cut box has a side at the clip that the page does not show."""

    def test_a_table_drawn_in_two_bands_is_read_as_one_drawn_at_once(self):
        table = (b"60 600 150 20 re 210 600 150 20 re 60 620 150 20 re 210 620 150 20 re S "
                 + _at(65, 626, b"Name") + _at(215, 626, b"First value here") + _at(65, 606, b"Other") + _at(215, 606, b"Second value here"))
        bands = b"q 0 0 250 842 re W n " + table + b"Q q 250 0 345 842 re W n " + table + b"Q"

        assert "| Name | First value here |" in convert(_page(bands), "a.pdf").text

    def test_a_box_that_runs_off_a_page_in_bands_gets_no_side_at_the_seams(self):
        box = b"60 -20 160 900 re S "
        content = b"".join(b"q 0 %d 595 281 re W n %sQ " % (bottom, box) for bottom in (0, 281, 562))

        assert set(_boxes(content)) == {(60, -20, 220, 880)}

    def test_two_grounds_side_by_side_are_no_table(self):
        words = b"".join(_at(60, y, b"Menu entry") + _at(210, y, b"Text of the article") for y in range(500, 660, 16))
        content = _CLIP + b"1 g 0 -2000 200 4000 re f 200 -2000 395 4000 re f 0 g " + words + b"Q"

        assert "|" not in convert(_page(content), "a.pdf").text
