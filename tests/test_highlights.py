"""Text the author highlighted or set in red, kept as `<mark>…</mark>` and `<mark class="red">…</mark>` when asked for
(`ConvertOptions.keep_highlights`, docs/decisions/inline-formatting.md). Every reader dropped it without a word: a form that says
'fill in what is highlighted in yellow' came out with nothing to tell the blanks by, an amended code without its new text."""

from io import BytesIO
import re
import struct

from docx import Document
from docx.enum.style import WD_STYLE_TYPE
from docx.enum.text import WD_COLOR_INDEX
from lxml import etree
import pytest

from opendockit import ConversionResult, ConvertOptions, DocumentFormat, Section, SectionKind, convert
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

    def test_light_letters_on_a_dark_colour_are_a_label(self):
        assert highlight_of((31, 56, 100), (255, 255, 255)) is None
        assert highlight_of((255, 255, 0), (255, 255, 255)) is highlight_of((31, 56, 100), None) is Highlight.PEN

    def test_a_character_that_cleaning_takes_away_is_not_marked(self):
        assert _word(_run("a "), _run("\u200b", _YELLOW), _run("b")) == "a b"


def _table(*rows: tuple[str, ...], marked: str) -> bytes:
    """A table of Word with the cell `marked` highlighted; a row of one cell reaches over all columns."""
    width = max(map(len, rows))
    return _docx("<w:tbl>" + "".join("<w:tr>" + "".join(
        f'<w:tc><w:tcPr><w:gridSpan w:val="{width if len(row) == 1 else 1}"/></w:tcPr><w:p>{_run(cell, _YELLOW if cell == marked else "")}</w:p></w:tc>'
        for cell in row) + "</w:tr>" for row in rows) + "</w:tbl>")


class TestTheTextIsTheSame:
    """What is decided by what a text says is asked of the text, not of its tags (`markdown.without_highlights`)."""

    @staticmethod
    def _same(data: bytes, name: str) -> str:
        text = convert(data, name, _ON).text
        assert "<mark" in text
        assert _TAGS.sub("", text) == convert(data, name).text
        return text

    @pytest.mark.parametrize("marked", ["Budget 2026", "Item", "1,200"])
    def test_the_title_of_a_table_of_two_columns(self, marked):
        text = self._same(_table(("Budget 2026",), ("Item", "Amount"), ("Travel", "1,200"), marked=marked), "a.docx")

        assert "<table>" not in text

    def test_the_unit_beside_the_title_of_a_table(self):
        self._same(_table(("예산", "", "", "(단위: 천원)"), ("a", "b", "c", "d"), ("1", "2", "3", "4"), marked="(단위: 천원)"), "a.docx")

    def test_a_merged_value_is_repeated_by_the_length_of_its_words(self):
        value = "a value that is repeated " * 3 + "in every row it reaches"
        assert 90 < len(value) <= 100
        data = (f"<table><tr><th>A</th><th>B</th></tr><tr><td rowspan=2><mark>{value}</mark></td><td>1</td></tr>"
                "<tr><td>2</td></tr></table>").encode()

        assert self._same(data, "a.html").count(value) == 2

    @pytest.mark.parametrize("paragraphs", [
        ("1.1 신청서", "1.2 사본", "신청서는 사본과 함께 제출하여야 합니다.", "끝."),
        ("□ 추진 배경", "ㅇ 세부 내용을 정하여 시행하기로 하였습니다.", "본문 문장은 길게 이어집니다.", "끝.")])
    def test_the_headings_of_a_hangul_document(self, paragraphs):
        head = ('<hh:charProperties itemCnt="2"><hh:charPr id="0" height="1000" textColor="#000000" shadeColor="none"/>'
                '<hh:charPr id="1" height="1000" textColor="#000000" shadeColor="#FFFF00"/></hh:charProperties>')
        for marked in range(1, 3):
            self._same(_hwpx("".join(_runs((int(place == marked), text)) for place, text in enumerate(paragraphs)), head), "a.hwpx")

    def test_a_block_of_code(self):
        document = Document()
        style = document.styles.add_style("Source Code", WD_STYLE_TYPE.PARAGRAPH)
        for line in ("def read(path):", "    return open(path)", "print(read)"):
            document.add_paragraph(style=style).add_run(line).font.highlight_color = WD_COLOR_INDEX.YELLOW if "return" in line else None
        stream = BytesIO()
        document.save(stream)

        assert convert(stream.getvalue(), "a.docx", _ON).text == convert(stream.getvalue(), "a.docx").text == (
            "```\ndef read(path):\n    return open(path)\nprint(read)\n```")

    def test_the_colon_of_a_definition(self):
        assert self._same(b"<dl><dt><mark>Name:</mark></dt><dd>Kim</dd></dl>", "a.html") == "<mark>Name:</mark> Kim"


class TestChunks:
    @pytest.mark.parametrize("size", [120, 300, 1000])
    @pytest.mark.parametrize("cell", [False, True])
    def test_a_highlight_that_is_cut_is_closed_and_opened_again(self, size, cell):
        words = " ".join(f"The contractor number {number} must register before work begins." for number in range(60))
        marked = _run("First. ") + _run(words, _RED) + _run(" Last words, without a mark.")
        table = "<w:tbl><w:tr><w:tc><w:p>{}</w:p></w:tc><w:tc><w:p>{}</w:p></w:tc></w:tr><w:tr><w:tc><w:p>{}</w:p></w:tc><w:tc><w:p>{}</w:p></w:tc></w:tr></w:tbl>"
        data = _docx(table.format(_run("Who"), _run("What"), _run("All"), marked) if cell else f"<w:p>{marked}</w:p>")
        chunks = [chunk.text for chunk in convert(data, "a.docx", _ON).chunks(size)]

        assert len(chunks) > 3
        assert all(len(chunk) <= size and chunk.count('<mark class="red">') == chunk.count("</mark>") for chunk in chunks)
        assert not any(re.search(r"<mark[^>]*>\s*</mark>", chunk) for chunk in chunks)
        assert all('<mark class="red">' in chunk for chunk in chunks if "contractor" in chunk)
        told = " ".join(chunks)
        assert all(f"number {number} " in " ".join(_TAGS.sub("", told).split()) for number in range(60))

    @pytest.mark.parametrize("size", [20, 30, 60, 80, 100, 130, 160, 200])
    @pytest.mark.parametrize("first", ["All", "A long description of the duty in the cell before it, which fills the room of the row"])
    def test_no_piece_is_longer_than_asked_or_holds_half_of_a_tag(self, size, first):
        """The room left beside another cell was less than a tag is long: the chunk was longer than asked, or the tag cut in two."""
        words = "The contractor shall register before any work begins on the site and pay the full fee in advance. " * 2
        text = f'| Who | Rule |\n| --- | --- |\n| {first} | <mark class="red">{words.strip()}</mark> |'
        for form in (text, f"<mark>{words.strip()}</mark>"):
            chunks = self._chunks(form, size, keep_highlights=True)

            assert all(len(chunk) <= size and chunk.count("<mark") == chunk.count("</mark>") for chunk in chunks)
            assert not any("mark" in _TAGS.sub("", chunk) or "class=" in _TAGS.sub("", chunk) for chunk in chunks)
            assert len(chunks) <= 3 * len(self._chunks(_TAGS.sub("", form), size)) + 3

    @staticmethod
    def _chunks(text: str, size: int, format: DocumentFormat = DocumentFormat.DOCX, **options) -> list[str]:
        result = ConversionResult(format, text, [Section(SectionKind.DOCUMENT, 1, text)], options=ConvertOptions(**options))
        return [chunk.text for chunk in result.chunks(size)]

    @pytest.mark.parametrize("text", [
        "The `</mark>` tag closes, the `<mark>` tag opens. ", "The element `<mark></mark>` marks a text. "])
    def test_a_tag_a_document_writes_about_is_text(self, text):
        text += " ".join(f"word{number}" for number in range(60))

        for chunks in (self._chunks(text, 120), self._chunks(text, 120, DocumentFormat.MARKDOWN, keep_highlights=True)):
            assert " ".join(chunks) == text

    def test_a_backslash_at_the_cut_does_not_escape_the_tag(self):
        text = "<mark>" + " ".join(f"C:\\dir{number}\\" for number in range(60)) + "</mark>"
        chunks = self._chunks(text.replace("\\</mark>", "</mark>"), 120, keep_highlights=True)

        assert len(chunks) > 3 and all(len(chunk) <= 120 and chunk.endswith("</mark>") for chunk in chunks)
        assert not any(re.search(r"(?<!\\)(?:\\\\)*\\</mark>", chunk) for chunk in chunks)
