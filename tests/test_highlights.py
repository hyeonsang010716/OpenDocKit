"""Text the author highlighted or set in red, kept as `<mark>…</mark>` and `<mark class="red">…</mark>` when asked for
(`ConvertOptions.keep_highlights`, docs/decisions/inline-formatting.md). Every reader dropped it without a word: a form that says
'fill in what is highlighted in yellow' came out with nothing to tell the blanks by, an amended code without its new text."""

import re
import struct

from lxml import etree
import pytest

from opendockit import ConvertOptions, convert
from opendockit.extractors._inline import LINK_OPEN, Highlight, highlight_of, link_close, mark_emphasis, mark_highlight, resolve_inline
from opendockit.extractors.hwp import TAG_CHAR_SHAPE
from tests import builder
from tests.test_hwp import _fake_hwp
from tests.test_hwp_emphasis import _hwpx, _runs
from tests.test_hwp_size_headings import _paragraph
from tests.test_inline_formatting import _deck, _docx, _run, _text_box
from tests.test_odf import _package


_ON = ConvertOptions(keep_highlights=True)
_YELLOW, _RED = '<w:highlight w:val="yellow"/>', '<w:color w:val="FF0000"/>'
_TAGS = re.compile(r'<mark(?: class="red")?>|</mark>')


def _word(*runs: str, properties: str = "", options: ConvertOptions = _ON) -> str:
    return convert(_docx(f"<w:p><w:pPr>{properties}</w:pPr>{''.join(runs)}</w:p>"), "a.docx", options).text


class TestWord:
    def test_highlighted_and_red_text_is_marked(self):
        runs = (_run("Pay within "), _run("30 days", _YELLOW), _run(" or "), _run("lose the licence", _RED), _run("."))

        assert _word(*runs) == 'Pay within <mark>30 days</mark> or <mark class="red">lose the licence</mark>.'
        assert _word(*runs, options=ConvertOptions()) == "Pay within 30 days or lose the licence."

    def test_runs_marked_alike_are_one_and_space_stays_outside(self):
        assert _word(_run("the "), _run("new ", _YELLOW), _run("text", _YELLOW), _run(" ", _YELLOW), _run("here")) == (
            "the <mark>new text</mark> here")

    def test_a_whole_paragraph_is_marked(self):
        """Unlike bold, which is how a paragraph is styled."""
        assert _word(_run("Every contractor must register.", _YELLOW + "<w:b/>")) == "<mark>Every contractor must register.</mark>"

    @pytest.mark.parametrize("properties", [
        '<w:highlight w:val="none"/>', '<w:highlight w:val="white"/>', '<w:highlight w:val="lightGray"/>', '<w:highlight w:val="black"/>',
        '<w:color w:val="auto"/>', '<w:color w:val="0070C0"/>', '<w:color w:val="C55A11"/>', '<w:shd w:val="clear" w:fill="auto"/>',
        '<w:shd w:val="clear" w:fill="D9D9D9"/>', '<w:highlight w:val="bogus"/>', '<w:color w:val="#F00"/>'])
    def test_what_is_the_design_of_the_document_is_not(self, properties):
        assert _word(_run("a "), _run("word", properties)) == "a word"

    def test_a_coloured_shading_is_a_highlight(self):
        assert _word(_run("a "), _run("word", '<w:shd w:val="clear" w:color="auto" w:fill="FFFF99"/>')) == "a <mark>word</mark>"

    def test_a_heading_stays_plain(self):
        assert _word(_run("Scope", _RED), properties='<w:pStyle w:val="Heading1"/>') == "# Scope"

    def test_with_bold_a_strike_and_a_raised_letter(self):
        text = _word(_run("the "), _run("old", _RED + "<w:strike/>"), _run(" and "), _run("new", _RED + "<w:b/>"), _run(" rate m"),
                     _run("2", _YELLOW + '<w:vertAlign w:val="superscript"/>'))

        assert text == 'the <mark class="red">~~old~~</mark> and <mark class="red">**new**</mark> rate m<mark>^2</mark>'

    def test_without_links_and_emphasis(self):
        options = ConvertOptions(keep_highlights=True, keep_emphasis=False, keep_links=False)

        assert _word(_run("a "), _run("b", "<w:b/>"), _run(" "), _run("c", _YELLOW), options=options) == "a b <mark>c</mark>"


class TestOtherFormats:
    def test_powerpoint(self):
        def build(slide):
            paragraph = _text_box(slide, ("due ", {}), ("Friday", {}), (" at ", {}), ("noon", {}))
            for run, xml in ((1, '<a:highlight xmlns:a="{0}"><a:srgbClr val="FFFF00"/></a:highlight>'),
                             (3, '<a:solidFill xmlns:a="{0}"><a:srgbClr val="FF0000"/></a:solidFill>')):
                paragraph.runs[run]._r.get_or_add_rPr().append(
                    etree.fromstring(xml.format("http://schemas.openxmlformats.org/drawingml/2006/main")))

        assert convert(_deck(build), "a.pptx", _ON).sections[0].text == 'due <mark>Friday</mark> at <mark class="red">noon</mark>'

    def test_hwpx(self):
        head = ('<hh:charProperties itemCnt="4"><hh:charPr id="0" height="1000" textColor="#000000" shadeColor="none"/>'
                '<hh:charPr id="1" height="1000" textColor="#000000" shadeColor="#FFFF00"/>'
                '<hh:charPr id="2" height="1000" textColor="#FF0000" shadeColor="none"><hh:bold/></hh:charPr>'
                '<hh:charPr id="3" height="1000" textColor="#0000FF" shadeColor="#D9D9D9"/></hh:charProperties>')
        data = _hwpx(_runs((0, "접수는 "), (1, "11월 30일"), (0, "까지, "), (2, "우편 불가"), (0, ", "), (3, "문의처")), head)

        assert convert(data, "a.hwpx", _ON).text == '접수는 <mark>11월 30일</mark>까지, <mark class="red">**우편 불가**</mark>, 문의처'
        assert convert(data, "a.hwpx").text == "접수는 11월 30일까지, **우편 불가**, 문의처"

    def test_hwp(self):
        def shape(text: int, shade: int) -> bytes:
            return b"\x00" * 42 + struct.pack("<iIbbIIII", 1000, 0, 0, 0, text, 0, shade, 0) + b"\x00" * 4

        shapes = (shape(0, 0xFFFFFFFF), shape(0, 0x0000FFFF), shape(0x000000FF, 0xFFFFFFFF))  # none, yellow behind, red letters
        data = _fake_hwp(None, sections=[_paragraph("접수 마감 우편 불가", (0, 1), (5, 0), (6, 2))], docinfo_extra=b"".join(
            builder.hwp_record(TAG_CHAR_SHAPE, 0, one) for one in shapes))

        assert convert(data, "a.hwp", _ON).text == '<mark>접수 마감</mark> <mark class="red">우편 불가</mark>'
        assert convert(data, "a.hwp").text == "접수 마감 우편 불가"

    def test_opendocument(self):
        automatic = ('<style:style style:name="H" style:family="text"><style:text-properties fo:background-color="#ffff00"/></style:style>'
                     '<style:style style:name="R" style:family="text"><style:text-properties fo:color="#ff0000"/></style:style>'
                     '<style:style style:name="T" style:family="text"><style:text-properties fo:background-color="transparent"/></style:style>')
        body = ('<text:p>send <text:span text:style-name="H">two copies</text:span>, <text:span text:style-name="R">not by post</text:span>'
                ', <text:span text:style-name="T">please</text:span></text:p>')
        data = _package("text", body, automatic=automatic)

        assert convert(data, "a.odt", _ON).text == 'send <mark>two copies</mark>, <mark class="red">not by post</mark>, please'

    def test_html(self):
        data = b"<h1>The <mark>plan</mark></h1><p>Bring <mark>your <b>own</b> cup</mark> and <code><mark>x</mark></code>.</p>"

        assert convert(data, "a.html", _ON).text == "# The plan\n\nBring <mark>your **own** cup</mark> and x."
        assert "<mark>" not in convert(data, "a.html").text


class TestTheTagAndTheOtherMarks:
    def test_a_link_marked_in_part_stays_one_link(self):
        text = f"see {LINK_OPEN}the {mark_highlight('new', Highlight.PEN)} rules{link_close('https://a.example/')}"

        assert resolve_inline(text) == "see [the <mark>new</mark> rules](https://a.example/)"

    def test_a_link_marked_as_a_whole_lies_in_the_tag(self):
        text = mark_highlight("see ", Highlight.PEN) + LINK_OPEN + mark_highlight("the rules", Highlight.PEN) + link_close("https://a.example/")

        assert resolve_inline(text) == "<mark>see [the rules](https://a.example/)</mark>"

    @pytest.mark.parametrize("edge", ["\\", "!", "*", "1. ", "- ", "가", "「법」"])
    def test_the_text_beside_and_inside_is_the_same_without_the_tags(self, edge):
        for inner in ("word", f"{edge}word", f"word{edge}", edge):
            for bold in (False, True):
                plain = f"before {edge}" + mark_emphasis(inner, bold, False) + f"{edge} after"
                marked = f"before {edge}" + mark_highlight(mark_emphasis(inner, bold, False), Highlight.RED) + f"{edge} after"

                assert re.sub(r"\\", "", _TAGS.sub("", resolve_inline(marked))) == re.sub(r"\\", "", resolve_inline(plain))

    def test_a_backslash_does_not_escape_the_tag(self):
        assert resolve_inline("C:\\" + mark_highlight("Users\\", Highlight.PEN) + "x") == "C:\\\\<mark>Users\\\\</mark>x"

    def test_a_document_cannot_write_the_temporary_marks(self):
        data = b"\x16a\x18 plain \x17b\x18"

        assert "<mark" not in convert(data, "a.txt", _ON).text + convert(b"<p>" + data + b"</p>", "a.html", _ON).text

    def test_white_grey_and_black_have_no_hue(self):
        assert [highlight_of(shade, None) for shade in ((255, 255, 255), (217, 217, 217), (0, 0, 0), None)] == [None] * 4
        assert highlight_of((255, 242, 204), (255, 0, 0)) is Highlight.PEN  # pale yellow, before the colour of the letters
