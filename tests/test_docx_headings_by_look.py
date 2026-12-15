"""Pinned for docs/decisions/office.md: in a Word document with no heading style, a short line in bold over running text
is a heading (`extractors/_look_headings.py`), in DOCX and in a .doc read without LibreOffice alike."""

from __future__ import annotations

import io
import struct

import docx
from docx.enum.style import WD_STYLE_TYPE
import pytest

from opendockit import ConvertOptions, convert
from opendockit.extractors import legacy
from opendockit.extractors._look_headings import is_title_text
from tests.builder import doc_bytes


BODY = "The text under the title runs on for a while, long enough to read as the body of a section of the document."
SHORT = "A line of a form."


def _docx(*paragraphs: tuple[str, str], heading_style: bool = False) -> bytes:
    """A DOCX of the paragraphs given as (kind, text): "bold" a paragraph in bold, "plain" one that is not, "item" a
    bulleted item in bold, "partly" one with only its first word in bold."""
    document = docx.Document()
    if heading_style:
        document.add_heading("A styled heading", 1)
    for kind, text in paragraphs:
        if kind == "item":
            document.add_paragraph(style="List Bullet").add_run(text).bold = True
        elif kind == "partly":
            first, rest = text.split(" ", 1)
            paragraph = document.add_paragraph()
            paragraph.add_run(first).bold = True
            paragraph.add_run(" " + rest)
        else:
            document.add_paragraph().add_run(text).bold = kind == "bold"
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def _text(data: bytes, name: str = "a.docx", options: ConvertOptions | None = None) -> str:
    return convert(data, name, options or ConvertOptions()).text


class TestDocx:
    def test_a_short_bold_line_over_running_text_is_a_heading(self):
        text = _text(_docx(("bold", "Background of the Study"), ("plain", BODY), ("bold", "Methods"), ("plain", BODY)))

        assert text == f"## Background of the Study\n\n{BODY}\n\n## Methods\n\n{BODY}"

    def test_not_where_a_heading_style_is_used(self):
        text = _text(_docx(("bold", "Background of the Study"), ("plain", BODY), heading_style=True))

        assert "## " not in text and "Background of the Study" in text

    @pytest.mark.parametrize("after", [
        ("plain", SHORT),  # no running text after it
        ("bold", BODY),  # running text in bold too: a page of bold, not a title over it
        ("item", BODY),  # a list item
    ])
    def test_not_without_plain_running_text_right_after(self, after):
        assert "#" not in _text(_docx(("bold", "Background of the Study"), after, ("plain", BODY)))

    @pytest.mark.parametrize("title", [
        "Total Number of New Programs: 3",  # a label with its value
        "Adopted: August 24, 2005",
        "May 1, 2008",  # a date
        "The meeting was called to order.",  # a sentence
        "One two three four five six seven eight nine ten eleven twelve thirteen",  # too long for a title
        "00CFM1A-DA-132",  # a code more of digits than a title is
    ])
    def test_what_reads_as_no_title_stays_text(self, title):
        assert "#" not in _text(_docx(("bold", title), ("plain", BODY)))

    def test_a_line_only_partly_bold_or_an_item_is_no_title(self):
        assert "#" not in _text(_docx(("partly", "Background of the Study"), ("plain", BODY)))
        assert "## " not in _text(_docx(("item", "Background of the Study"), ("plain", BODY)))
        document = docx.Document()
        document.add_paragraph(style="List Number").add_run("Background of the Study").bold = True
        document.add_paragraph(BODY)
        buffer = io.BytesIO()
        document.save(buffer)

        assert _text(buffer.getvalue()) == f"1. Background of the Study\n\n{BODY}"

    def test_a_table_between_keeps_them_apart(self):
        document = docx.Document()
        document.add_paragraph().add_run("Background of the Study").bold = True
        document.add_table(rows=1, cols=2).rows[0].cells[0].text = "x"
        document.add_paragraph(BODY)
        buffer = io.BytesIO()
        document.save(buffer)

        assert "## " not in _text(buffer.getvalue())

    def test_bold_given_by_the_paragraph_style_or_a_character_style_counts(self):
        document = docx.Document()
        section = document.styles.add_style("Section Title", WD_STYLE_TYPE.PARAGRAPH)
        section.font.bold = True
        strong = document.styles.add_style("Loud", WD_STYLE_TYPE.CHARACTER)
        strong.font.bold = True
        document.add_paragraph("Background of the Study", style="Section Title")
        document.add_paragraph(BODY)
        document.add_paragraph().add_run("Methods", style="Loud")
        document.add_paragraph(BODY)
        # a run that switches the bold of its style off: not bold as a whole
        unbold = document.add_paragraph("Results ", style="Section Title")
        unbold.add_run("in short").bold = False
        document.add_paragraph(BODY)
        buffer = io.BytesIO()
        document.save(buffer)

        assert _text(buffer.getvalue()) == f"## Background of the Study\n\n{BODY}\n\n## Methods\n\n{BODY}\n\nResults in short\n\n{BODY}"

    def test_the_heading_is_not_emphasized_whatever_the_options(self):
        document = docx.Document()
        paragraph = document.add_paragraph()
        paragraph.add_run("Report of the ").bold = True
        run = paragraph.add_run("Board")
        run.bold = run.italic = True
        document.add_paragraph(BODY)
        buffer = io.BytesIO()
        document.save(buffer)

        for keep in (True, False):
            options = ConvertOptions(keep_emphasis=keep, keep_links=keep)
            assert _text(buffer.getvalue(), options=options).split("\n")[0] == "## Report of the Board"

    def test_a_text_box_is_not_the_text_of_its_paragraph(self):
        # the running text is bold, the plain text of a box in it is not: still a page of bold, no title over it
        data = _docx(("bold", "Background of the Study"), ("bold", BODY))
        box = ('<w:r><mc:AlternateContent xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006"><mc:Choice Requires="wps">'
               '<w:drawing><wp:anchor xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing" distT="0" distB="0" '
               'distL="0" distR="0" simplePos="0" relativeHeight="1" behindDoc="0" locked="0" layoutInCell="1" allowOverlap="1">'
               '<wp:simplePos x="0" y="0"/><wp:positionH relativeFrom="column"><wp:posOffset>0</wp:posOffset></wp:positionH>'
               '<wp:positionV relativeFrom="paragraph"><wp:posOffset>0</wp:posOffset></wp:positionV><wp:extent cx="100" cy="100"/>'
               '<wp:wrapNone/><wp:docPr id="9" name="Box"/><a:graphic xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">'
               '<a:graphicData uri="http://schemas.microsoft.com/office/word/2010/wordprocessingShape">'
               '<wps:wsp xmlns:wps="http://schemas.microsoft.com/office/word/2010/wordprocessingShape"><wps:spPr/><wps:txbx>'
               '<w:txbxContent><w:p><w:r><w:t>A plain note in a box</w:t></w:r></w:p></w:txbxContent></wps:txbx><wps:bodyPr/>'
               '</wps:wsp></a:graphicData></a:graphic></wp:anchor></w:drawing></mc:Choice></mc:AlternateContent></w:r>')
        data = _with_document_xml(data, lambda xml: xml.replace(f"<w:t>{BODY}</w:t></w:r>", f"<w:t>{BODY}</w:t></w:r>" + box, 1))

        text = _text(data)
        assert "A plain note in a box" in text and "#" not in text


def _with_document_xml(data: bytes, change) -> bytes:
    import zipfile

    source = zipfile.ZipFile(io.BytesIO(data))
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as target:
        for item in source.infolist():
            content = source.read(item.filename)
            if item.filename == "word/document.xml":
                content = change(content.decode("utf-8")).encode("utf-8")
            target.writestr(item, content)
    return buffer.getvalue()


_BOLD = struct.pack("<HB", 0x0835, 1)
_NOT_BOLD = struct.pack("<HB", 0x0835, 0)
_NO_BASE = 0x0FFF


def _doc(*paragraphs: tuple[str, bool], istd: int = 0, **document) -> str:
    """The text of a .doc of the paragraphs given as (text, bold), read without LibreOffice."""
    looks, at = [], 0
    for text, bold in paragraphs:
        if bold:
            looks.append((at, at + len(text), _BOLD))
        at += len(text) + 1  # (and its paragraph mark)
    data = doc_bytes([(text, istd, "para") for text, _ in paragraphs], looks=tuple(looks), **document)
    return convert(data, "a.doc").text


class TestDocReadWithoutLibreOffice:
    @pytest.fixture(autouse=True)
    def _no_libreoffice(self, monkeypatch):
        monkeypatch.setattr(legacy, "find_soffice", lambda: None)
        monkeypatch.setattr(legacy, "_run_soffice", lambda *args: pytest.fail("LibreOffice must not be started"))

    def test_a_short_bold_line_over_running_text_is_a_heading(self):
        assert _doc(("Background of the Study", True), (BODY, False)) == f"## Background of the Study\n\n{BODY}"

    def test_not_without_plain_running_text_right_after(self):
        assert "#" not in _doc(("Background of the Study", True), (SHORT, False), (BODY, False))
        assert "#" not in _doc(("Background of the Study", True), (BODY, True))
        assert "#" not in _doc(("Total Number of New Programs: 3", True), (BODY, False))

    def test_an_empty_paragraph_between_does_not_keep_them_apart(self):
        assert _doc(("Background of the Study", True), ("", False), (BODY, False)) == f"## Background of the Study\n\n{BODY}"

    def test_a_table_between_keeps_them_apart(self):
        data = doc_bytes([("Background of the Study", 0, "para"), ("x", 0, "cell"), ("", 0, "row"), (BODY, 0, "para")],
                         looks=((0, len("Background of the Study"), _BOLD),))

        assert "#" not in convert(data, "a.doc").text

    def test_the_instruction_of_a_field_is_not_its_text(self):
        # only the result of the field is bold, as Word shows it; its instruction is not
        title = "\x13 QUOTE x \x14Background of the Study\x15"
        data = doc_bytes([(title, 0, "para"), (BODY, 0, "para")], looks=((title.index("\x14") + 1, len(title) - 1, _BOLD),))

        assert convert(data, "a.doc").text == f"## Background of the Study\n\n{BODY}"

    def test_not_where_a_heading_style_is_used(self):
        data = doc_bytes([("Scope", 1, "para"), ("Background of the Study", 0, "para"), (BODY, 0, "para")],
                         looks=((6, 6 + len("Background of the Study"), _BOLD),))

        assert convert(data, "a.doc").text == f"# Scope\n\nBackground of the Study\n\n{BODY}"
        # a heading style further on says what a heading is in the whole document
        data = doc_bytes([("Background of the Study", 0, "para"), (BODY, 0, "para"), ("Scope", 1, "para")],
                         looks=((0, len("Background of the Study"), _BOLD),))

        assert convert(data, "a.doc").text == f"Background of the Study\n\n{BODY}\n\n# Scope"

    def test_bold_given_by_the_paragraph_style_counts(self):
        # every paragraph in a bold style; the running text switches it off
        styles = {1: (1, _NO_BASE, _BOLD, 0)}
        title, body = "Background of the Study", BODY
        data = doc_bytes([(title, 1, "para"), (body, 1, "para")], styles=(0, 0),
                         looks=((len(title) + 1, len(title) + 1 + len(body), _NOT_BOLD),), style_looks=styles)

        assert convert(data, "a.doc").text == f"## {title}\n\n{body}"


@pytest.mark.parametrize(("text", "title"), [
    ("Background of the Study", True),
    ("2.3 Space Station medical operations", True),
    ("Introduction:", True),
    ("STRENGTHS", True),
    ("Total: 3", False),
    ("Effect on Revenue: 0", False),
    ("May 2008", False),
    ("12-13-13", False),
    ("(Proceeding Terminated)", False),
    ("- an item typed by hand", False),
    ("A sentence that ends.", False),
    ("Two lines\nof a title", False),
    ("[A link](https://example.org)", False),
    ("ab", False),
])
def test_what_reads_as_a_title(text, title):
    assert is_title_text(text) is title
