"""Text struck with the tool of a viewer (a `/StrikeOut` annotation) is written `~~text~~`: without it deleted text reads as valid."""

from types import SimpleNamespace

from pdfminer.psparser import LIT
import pytest
from reportlab.pdfbase.pdfmetrics import stringWidth

from opendockit import ConvertOptions, convert
from opendockit.extractors import _pdf_strikes
from tests.test_pdf_clipped_text import _at, _page


_FEE, _OLD = "The fee is 4,000 won 3,500 won per page.", "4,000 won"


def _box(x: float, y: float, before: str, struck: str, size: float = 12) -> tuple[float, float, float, float]:
    """The box a viewer gives `struck`, which stands after `before` in a line set at x, y."""
    left = x + stringWidth(before, "Helvetica", size)
    return left, y - 0.21 * size, left + stringWidth(struck, "Helvetica", size), y + 0.95 * size


def _strike(*boxes: tuple[float, float, float, float], extra: bytes = b"", order: str = "rows", quads: bytes | None = None) -> bytes:
    points = [(x0, y1, x1, y1, x0, y0, x1, y0) if order == "rows" else (x0, y0, x1, y0, x1, y1, x0, y1) for x0, y0, x1, y1 in boxes]
    written = b" ".join(b"%.3f" % value for box in points for value in box)
    around = min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes)
    return b"<< /Type /Annot /Subtype /StrikeOut /Rect [%.3f %.3f %.3f %.3f] %s %s >>" % (
        *around, b"/QuadPoints [%s]" % written if quads is None else quads, extra)


def _text(content: bytes, *annotations: bytes, page: bytes = b"/MediaBox [0 0 595 842]") -> str:
    data = _page(content, page=page + b" /Annots [%s]" % b" ".join(annotations))
    return convert(data, "a.pdf", ConvertOptions(page_markers=False)).text.strip()


class TestStruckWithTheToolOfAViewer:
    CONTENT = _at(60, 700, _FEE.encode())
    BOX = _box(60, 700, "The fee is ", _OLD)
    STRUCK = "The fee is ~~4,000 won~~ 3,500 won per page."

    @pytest.mark.parametrize("order", ["rows", "around"])
    def test_the_text_in_its_box_is_struck(self, order):
        """The standard names the corners around the box, Acrobat writes them row by row."""
        assert _text(self.CONTENT) == _FEE
        assert _text(self.CONTENT, _strike(self.BOX, order=order)) == self.STRUCK

    @pytest.mark.parametrize("quads", [b"", b"/QuadPoints null"])
    def test_without_corners_its_rectangle_says_where(self, quads):
        assert _text(self.CONTENT, _strike(self.BOX, quads=quads)) == self.STRUCK

    @pytest.mark.parametrize("quads", [b"/QuadPoints []", b"/QuadPoints [1 2 3]", b""])
    def test_a_tool_laid_down_again_strikes_nothing(self, quads):
        """On a real data sheet no line is seen: the list is empty and the rectangle far larger than the page. All its table was struck."""
        nowhere = b"<< /Type /Annot /Subtype /StrikeOut /Rect [-32768 -32768 32768 32768] %s >>" % quads

        assert _text(self.CONTENT, nowhere) == _FEE
        assert _text(self.CONTENT + _at(60, 680, b"And one more line."), nowhere) == f"{_FEE}\nAnd one more line."
        assert _text(self.CONTENT, nowhere, _strike(self.BOX)) == self.STRUCK

    @pytest.mark.parametrize("flags", [b"/F 2", b"/F 32"])
    def test_one_that_is_not_shown_strikes_nothing(self, flags):
        assert _text(self.CONTENT, _strike(self.BOX, extra=flags)) == _FEE

    @pytest.mark.parametrize("kind", [b"/Highlight", b"/Underline", b"/Squiggly"])
    def test_the_other_tools_strike_nothing(self, kind):
        assert _text(self.CONTENT, _strike(self.BOX).replace(b"/StrikeOut", kind)) == _FEE

    @pytest.mark.parametrize("broken", [b"null", b"7", b"<< /Subtype /StrikeOut >>", b"<< /Subtype /StrikeOut /Rect [0 0 (a) 9] >>",
                                        b"<< /Subtype /StrikeOut /QuadPoints [1 2 3 4 /A 6 7 8] >>", b"99 0 R"])
    def test_a_broken_one_leaves_the_others(self, broken):
        assert _text(self.CONTENT, broken, _strike(self.BOX)) == self.STRUCK

    def test_a_line_drawn_there_too_strikes_it_once(self):
        x0, y0, x1, _ = self.BOX
        drawn = b"%.2f %.2f %.2f 0.6 re f\n" % (x0, 703, x1 - x0)

        assert _text(self.CONTENT + drawn) == self.STRUCK
        assert _text(self.CONTENT + drawn, _strike(self.BOX)) == self.STRUCK

    def test_one_letter_and_a_mark_alone_are_struck(self):
        """Of a line drawn on the page a word is asked for; what a reader marked needs none."""
        assert _text(_at(60, 700, b"Room 7 B"), _strike(_box(60, 700, "Room 7 ", "B"))) == "Room 7 ~~B~~"
        assert _text(_at(60, 700, b"Yes, sir"), _strike(_box(60, 700, "Yes", ","))) == "Yes~~,~~ sir"


class TestWhereItStands:
    def test_boxes_of_two_lines_that_overlap(self):
        """The boxes are higher than the lines are apart: each strikes its own line."""
        content = _at(60, 700, b"The first line stays here") + _at(60, 688, b"The second goes away now") + _at(60, 676, b"The third one stays too")
        x0, y0, x1, y1 = _box(60, 688, "The ", "second goes")

        assert _text(content, _strike((x0, y0 - 2, x1, y1 + 2))).split("\n") == [
            "The first line stays here", "The ~~second goes~~ away now", "The third one stays too"]

    def test_a_sentence_over_two_lines(self):
        content = _at(60, 700, b"The contract ends in May. It is") + _at(60, 686, b"renewed each year. Then it ends.")
        struck = _strike(_box(60, 700, "The contract ends in May. ", "It is"), _box(60, 686, "", "renewed each year."))

        assert _text(content, struck).split("\n") == ["The contract ends in May. ~~It is~~", "~~renewed each year.~~ Then it ends."]

    def test_the_struck_one_of_two_equal_words(self):
        content = _at(60, 700, b"pay 500 or pay 500 now")

        assert _text(content, _strike(_box(60, 700, "pay 500 or pay ", "500"))) == "pay 500 or pay ~~500~~ now"

    def test_a_page_whose_paper_does_not_begin_at_zero(self):
        content = _at(160, 900, _FEE.encode())

        assert _text(content, _strike(_box(160, 900, "The fee is ", _OLD)), page=b"/MediaBox [100 200 695 1042]"
                     ) == TestStruckWithTheToolOfAViewer.STRUCK

    @pytest.mark.parametrize("rotate, matrix", [(90, b"0 1 -1 0 300 60"), (180, b"-1 0 0 -1 500 300"), (270, b"0 -1 1 0 300 700")])
    def test_a_rotated_page(self, rotate, matrix):
        """The corners are those of the paper before it is turned."""
        a, b, c, d, e, f = map(float, matrix.split())
        x0, y0, x1, y1 = _box(0, 0, "The fee is ", _OLD)
        corners = [(a * x + c * y + e, b * x + d * y + f) for x in (x0, x1) for y in (y0, y1)]
        box = min(x for x, _ in corners), min(y for _, y in corners), max(x for x, _ in corners), max(y for _, y in corners)
        content = b"BT /F1 12 Tf %s Tm (%s) Tj ET\n" % (matrix, _FEE.encode())

        assert _text(content, _strike(box), page=b"/MediaBox [0 0 595 842] /Rotate %d" % rotate) == TestStruckWithTheToolOfAViewer.STRUCK

    def test_a_page_whose_text_stands_on_its_head(self):
        """The page is turned to be read, and its boxes with it."""
        content = b"".join(b"BT /F1 12 Tf -1 0 0 -1 500 %d Tm (%s) Tj ET\n" % (300 + 16 * row, line.encode())
                           for row, line in enumerate([_FEE, "It is paid each month.", "Nothing else is owed."]))
        x0, y0, x1, y1 = _box(0, 0, "The fee is ", _OLD)

        assert TestStruckWithTheToolOfAViewer.STRUCK in _text(content, _strike((500 - x1, 300 - y1, 500 - x0, 300 - y0)))

    @pytest.mark.parametrize("over, written", [
        (("25 m", "2"), "~~25 m^2~~ of land"), (("2",), "25 m^2 of land"), (("25 m",), "~~25 m~~^2 of land")])
    def test_a_raised_letter_goes_with_its_line(self, over, written):
        """Struck with its line it became a text of its own, and the first '2' of the line was marked for it."""
        at = 60 + stringWidth("25 m", "Helvetica", 12)
        content = (_at(60, 700, b"25 m") + b"BT /F1 7 Tf 1 0 0 1 %.2f 705 Tm (2) Tj ET\n" % at
                   + b"BT /F1 12 Tf 1 0 0 1 %.2f 700 Tm (of land) Tj ET\n" % (at + 7.5))
        box = 60 if "25 m" in over else at - 0.2, 697, at + 4.2 if "2" in over else at, 712

        assert _text(content, _strike(box)) == written

    def test_a_number_set_a_little_higher_than_its_line(self):
        parts = ["the price ", "4,000", " won now 4,000"]
        lefts = [60 + stringWidth("".join(parts[:number]), "Helvetica", 12) for number in range(3)]
        content = b"".join(b"BT /F1 12 Tf 1 0 0 1 %.2f %.1f Tm (%s) Tj ET\n" % (left, 700 + 0.8 * (number == 1), part.encode())
                           for number, (left, part) in enumerate(zip(lefts, parts, strict=True)))

        assert _text(content, _strike(_box(60, 700, parts[0], parts[1]))) == "the price ~~4,000~~ won now 4,000"
        assert _text(content, _strike(_box(60, 700, "", "".join(parts)))) == "~~the price 4,000 won now 4,000~~"

    def test_digits_a_little_under_the_line_and_marks_a_little_over_it(self):
        """As a Chinese journal sets them: 0.13 of the size under it and 0.04 over it. Struck, they were two lines."""
        parts, places, left = [("In ", 0), ("2022", -1.6), (", month ", 0.5), ("2", -1.6), (", it held", 0.5)], [], 60.0
        for text, up in parts:
            places.append(b"BT /F1 12 Tf 1 0 0 1 %.2f %.1f Tm (%s) Tj ET\n" % (left, 700 + up, text.encode()))
            left += stringWidth(text, "Helvetica", 12)
        whole = "".join(text for text, _ in parts)

        assert _text(b"".join(places), _strike(_box(60, 700, "", whole))) == f"~~{whole}~~"

    def test_a_rectangle_over_two_lines_does_not_say_what_is_struck(self):
        content = _at(60, 700, b"Keep this text. It is struck") + _at(60, 686, b"and this too. Keep the rest of it")

        assert "~" not in _text(content, _strike((60, 683, 210, 711), quads=b""))

    def test_a_value_in_a_table(self):
        rules = b"".join(b"60 %d m 360 %d l S\n" % (y, y) for y in (640, 670, 700, 730)) + b"".join(
            b"%d 640 m %d 730 l S\n" % (x, x) for x in (60, 210, 360))
        cells = [("Item", "Price"), ("Desk", "500"), ("Chair", "500")]
        content = rules + b"".join(_at(70 + 150 * column, 710 - 30 * row, cell.encode())
                                   for row, line in enumerate(cells) for column, cell in enumerate(line))

        assert _text(content, _strike(_box(220, 650, "", "500"))).split("\n")[-2:] == ["| Desk | 500 |", "| Chair | ~~500~~ |"]

    def test_a_struck_text_in_a_link(self):
        x0, y0, x1, y1 = self_box = TestStruckWithTheToolOfAViewer.BOX
        link = b"<< /Type /Annot /Subtype /Link /Rect [%.2f %.2f %.2f %.2f] /A << /S /URI /URI (https://example.org/a) >> >>" % (x0, y0, x1, y1)
        text = _text(TestStruckWithTheToolOfAViewer.CONTENT, link, _strike(self_box))

        assert "~~" in text and "(https://example.org/a)" in text and "4,000 won" in text


class TestLimits:
    def test_too_many_boxes_are_not_read(self, monkeypatch):
        monkeypatch.setattr(_pdf_strikes, "_BOXES_MAX", 2)
        boxes = [TestStruckWithTheToolOfAViewer.BOX] * 3

        assert _text(TestStruckWithTheToolOfAViewer.CONTENT, *map(_strike, boxes)) == _FEE
        assert _text(TestStruckWithTheToolOfAViewer.CONTENT, *map(_strike, boxes[:2])) == TestStruckWithTheToolOfAViewer.STRUCK

    def test_boxes_that_stand_nowhere_count_too(self):
        """Two thousand annotations with one list of 40,000 numbers past any size: 253 KB, and 50 seconds."""
        looked_at = []

        class _Number(float):
            def __new__(cls):
                looked_at.append(1)
                return super().__new__(cls, "inf")

        annotations = [{"Subtype": LIT("StrikeOut"), "QuadPoints": _Points(_Number)}] * 5
        page = SimpleNamespace(page_obj=SimpleNamespace(annots=annotations, mediabox=[0, 0, 595, 842], rotate=0), mediabox=(0, 0, 595, 842), height=842)

        assert _pdf_strikes._boxes_of_annotations(page) == []
        assert len(looked_at) <= 8 * _pdf_strikes._BOXES_MAX


class _Points(list):
    """A list that says it is long and makes each number as it is asked for."""

    def __init__(self, number: type) -> None:
        super().__init__([0.0] * 8)
        self._number = number

    def __len__(self) -> int:
        return 40_000

    def __getitem__(self, part: slice) -> list[float]:
        return [self._number() for _ in range(part.stop - part.start)]
