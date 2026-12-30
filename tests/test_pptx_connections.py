"""The connectors of a slide (`_connections`, docs/decisions/office.md): which box of a flow chart leads to which. The boxes alone
said it nowhere: three sizes in one row and three intervals in the next came out as six paragraphs."""

from collections.abc import Callable
from io import BytesIO

from PIL import Image
from pptx import Presentation
from pptx.enum.shapes import MSO_CONNECTOR, MSO_SHAPE
from pptx.oxml.ns import qn
from pptx.util import Pt
import pytest

from opendockit import ConversionResult, ConvertOptions, convert


class _Slide:
    def __init__(self, layout: int = 6) -> None:
        self._deck = Presentation()
        self.shapes = self._deck.slides.add_slide(self._deck.slide_layouts[layout]).shapes

    def box(self, text: str, left: int, top: int, shapes=None):
        shape = (self.shapes if shapes is None else shapes).add_shape(MSO_SHAPE.RECTANGLE, Pt(left), Pt(top), Pt(100), Pt(40))
        shape.text_frame.text = text
        return shape

    def line(self, start=None, end=None, *, head: str | None = None, tail: str | None = "triangle", places=(0, 0, 50, 50)):
        line = self.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, *map(Pt, places))
        if start is not None:
            line.begin_connect(start, 2)
        if end is not None:
            line.end_connect(end, 0)
        stroke = line.line._get_or_add_ln()
        for name, kind in (("headEnd", head), ("tailEnd", tail)):
            if kind:
                stroke.append(stroke.makeelement(qn(f"a:{name}"), {"type": kind}))
        return line

    def convert(self, **options) -> ConversionResult:
        stream = BytesIO()
        self._deck.save(stream)
        return convert(stream.getvalue(), "a.pptx", ConvertOptions(**options))

    def text(self, **options) -> str:
        return self.convert(**options).sections[0].text

    def connections(self) -> list[str]:
        _, found, listed = self.text().partition("[Connections]\n")
        return listed.split("\n") if found else []


def _with_two_boxes() -> tuple[_Slide, object, object]:
    slide = _Slide()
    return slide, slide.box("Order", 50, 50), slide.box("Stock", 50, 200)


class TestGlued:
    def test_the_slide_says_which_box_leads_to_which(self):
        slide = _Slide()
        root = slide.box("Aneurysm", 200, 20)
        for place, (size, interval) in enumerate((("3.0 cm", "every 3 years"), ("4.0 cm", "every year"))):
            one, two = slide.box(size, 50 + 200 * place, 150), slide.box(interval, 50 + 200 * place, 300)
            slide.line(one, two)
            slide.line(root, one)

        assert slide.text() == ("Aneurysm\n\n3.0 cm\n\n4.0 cm\n\nevery 3 years\n\nevery year\n\n[Connections]\n- 3.0 cm → every 3 years\n"
                                "- Aneurysm → 3.0 cm\n- Aneurysm → 4.0 cm\n- 4.0 cm → every year")

    @pytest.mark.parametrize(("head", "tail", "written"), [
        (None, "triangle", "- Order → Stock"), ("triangle", None, "- Stock → Order"), ("arrow", "arrow", "- Order ↔ Stock"),
        (None, None, "- Order — Stock"), ("none", "none", "- Order — Stock"),
        ("oval", "triangle", "- Order → Stock"), ("stealth", "oval", "- Stock → Order"), ("oval", "diamond", "- Order — Stock")])
    def test_the_arrow_gives_the_direction(self, head, tail, written):
        slide, one, two = _with_two_boxes()
        slide.line(one, two, head=head, tail=tail)

        assert slide.connections() == [written]

    def test_a_connection_drawn_twice_is_written_once(self):
        slide, one, two = _with_two_boxes()
        slide.line(one, two)
        slide.line(one, two)

        assert slide.connections() == ["- Order → Stock"]

    def test_a_box_in_a_group_has_its_words(self):
        slide = _Slide()
        inner = slide.box("Inner", 50, 50, slide.shapes.add_group_shape().shapes)
        slide.line(inner, slide.box("Outer", 50, 200))

        assert inner._element.getparent().tag == qn("p:grpSp")
        assert slide.connections() == ["- Inner → Outer"]

    def test_long_words_are_cut_and_a_mark_in_front_is_text(self):
        slide = _Slide()
        slide.line(slide.box("> 5.0 cm", 50, 50), slide.box("a word " * 40, 50, 200))
        line, = slide.connections()

        assert line.startswith("- \\> 5.0 cm → a word a word") and line.endswith("…") and len(line) < 100


    def test_a_box_is_named_as_its_text_is_written(self):
        """`10^6 cells` was named '106 cells', and a struck value read like the one that holds."""
        slide, one, two = _with_two_boxes()
        paragraph = one.text_frame.paragraphs[0]
        paragraph.runs[0].text = "10"
        paragraph.add_run().text = "6"
        paragraph.runs[1]._r.get_or_add_rPr().set("baseline", "30000")
        two.text_frame.paragraphs[0].runs[0]._r.get_or_add_rPr().set("strike", "sngStrike")
        slide.line(one, two)

        assert slide.connections() == ["- 10^6 → ~~Stock~~"]

    @pytest.mark.parametrize(("words", "written"), [
        ("$5 million and more " + "words " * 20, "- $5 million and more words"), ("Budget of $5 " + "words " * 20, "- Budget of $5 words"),
        ("$5 or $6 " + "words " * 20, "- $5 or $6 words")])
    def test_the_sign_of_a_price_does_not_cut_a_name(self, words, written):
        slide, one, two = _with_two_boxes()
        one.text_frame.text = words
        slide.line(one, two)
        line, = slide.connections()

        assert line.startswith(written) and line.endswith("words… → Stock")

    def test_the_heading_of_the_list_is_in_the_chunk_of_its_items(self):
        slide = _Slide()
        boxes = [slide.box(f"Step {number} of the way an order goes", 50, 50 * number) for number in range(12)]
        for one, two in zip(boxes, boxes[1:], strict=False):
            slide.line(one, two)

        for size in (400, 500, 600, 700):
            assert not any(chunk.text.endswith("[Connections]") for chunk in slide.convert().chunks(size))


class TestNothingIsSaid:
    @staticmethod
    def _hide(shape) -> None:
        shape._element.find(f".//{qn('p:cNvPr')}").set("hidden", "1")

    def test_of_a_slide_without_connectors(self):
        assert _with_two_boxes()[0].text() == "Order\n\nStock"

    @pytest.mark.parametrize("hidden", ["box", "line"])
    def test_of_what_is_hidden(self, hidden):
        slide, one, two = _with_two_boxes()
        line = slide.line(one, two)
        self._hide(one if hidden == "box" else line)

        assert slide.connections() == []

    def test_of_a_box_without_words_or_of_a_box_and_itself(self):
        slide, one, _ = _with_two_boxes()
        slide.line(one, slide.box("", 300, 50))
        slide.line(one, one)
        slide.line(one, slide.box("\u200b", 300, 200))

        assert slide.connections() == []

    def test_of_two_shapes_with_one_number(self):
        slide, one, two = _with_two_boxes()
        slide.line(one, two)
        slide.box("Copy", 300, 50)._element.find(f".//{qn('p:cNvPr')}").set("id", str(two.shape_id))

        assert slide.connections() == []


class TestEndsThatAreNotGlued:
    """Read by where they are drawn, on a slide that has a glued connector."""

    @staticmethod
    def _slide(change: Callable[[object], None] | None = None, places=(300, 90, 300, 200), *, glued: bool = True) -> list[str]:
        slide, one, two = _with_two_boxes()
        slide.box("Pay", 250, 50)
        slide.box("Ship", 250, 200)
        if glued:
            slide.line(one, two)
        line = slide.line(places=places)
        if change:
            change(line._element.spPr.find(qn("a:xfrm")))
        return slide.connections()

    def test_an_end_that_touches_a_box_is_at_the_box(self):
        assert self._slide() == ["- Order → Stock", "- Pay → Ship"]
        assert self._slide(places=(300, 200, 300, 90)) == ["- Order → Stock", "- Ship → Pay"]

    def test_a_turned_connector(self):
        """A line of 110 pt drawn level about the middle between the boxes, and turned upright."""
        def turn(place):
            place.set("rot", "5400000")

        assert self._slide(turn, places=(245, 145, 355, 145)) == ["- Order → Stock", "- Pay → Ship"]

    def test_an_end_that_touches_none_or_two_is_left_out(self):
        assert self._slide(places=(300, 90, 300, 150)) == ["- Order → Stock"]
        assert self._slide(places=(300, 90, 300, 91)) == ["- Order → Stock"]   # both ends at one box

    @pytest.mark.parametrize("target", ["group", "picture", "turned", "inherited", "wide group"])
    def test_an_end_at_a_shape_on_a_panel_is_not_at_the_panel(self, target):
        """The arrows of a drawing to the parts of a program, each a group on one panel, were all written as arrows to the panel."""
        slide, one, two = _with_two_boxes()
        slide.line(one, two)
        slide.box("Pay", 250, 20)
        panel = slide.box("Panel", 220, 120)
        panel.width, panel.height = Pt(300), Pt(300)
        if target == "picture":
            stream = BytesIO()
            Image.new("RGB", (4, 4)).save(stream, "PNG")
            slide.shapes.add_picture(stream, Pt(250), Pt(200), Pt(100), Pt(40))
        else:
            group = slide.shapes.add_group_shape().shapes if "group" in target else None
            if target == "wide group":
                slide.box("Far", 0, 160, group)
                slide.box("Farther", 620, 480, group)
            inner = slide.box("Part", 250, 200, group)
            inner.rotation = 1 if target == "turned" else 0
            if target == "inherited":   # as a placeholder that has its place from the layout
                inner._element.spPr.remove(inner._element.spPr.find(qn("a:xfrm")))
        slide.line(places=(300, 60, 300, 200))

        assert slide.connections() == ["- Order → Stock"]

    def test_a_placeholder_stands_where_its_layout_puts_it(self):
        slide = _Slide(layout=1)
        body = next(shape for shape in slide.shapes if shape.placeholder_format.idx == 1)
        body.text_frame.text = "Body"
        one, two = slide.box("Order", 0, 0), slide.box("Stock", 200, 0)
        slide.line(one, two)
        x, y = body.left.pt + 60, body.top.pt
        slide.line(two, places=(250, 40, x, y))

        assert slide.connections() == ["- Order → Stock", "- Stock → Body"]

    @pytest.mark.parametrize("value", ["1" + "0" * 400, "-" + "9" * 30, "1.5", ""])
    @pytest.mark.parametrize("place", ["off", "ext"])
    def test_a_place_that_is_none_is_no_reason_to_refuse_the_deck(self, value, place):
        def change(frame):
            for name in frame.find(qn(f"a:{place}")).attrib:
                frame.find(qn(f"a:{place}")).set(name, value)

        assert self._slide(change) == ["- Order → Stock"]

    def test_nothing_is_guessed_on_a_slide_without_a_glued_one(self):
        assert self._slide(glued=False) == []


def test_the_character_limit_holds():
    slide = _Slide()
    boxes = [slide.box(f"box {number} " + "word " * 12, 50 + number, 50) for number in range(12)]
    for one in boxes:
        for two in boxes:
            slide.line(one, two)
    result = slide.convert(max_chars=2000)

    assert "[Connections]" in result.text and len(result.text) < 2300
    assert any("stopped" in warning for warning in result.warnings)
    assert len(slide.connections()) == 132
