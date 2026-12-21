"""Pinned for docs/decisions/office-code.md: paragraphs of a DOCX or ODT in a style for code are one code block with their
indentation, and everything else in the document is written as it was (`_code_styles`)."""

from io import BytesIO

from docx import Document
from docx.enum.style import WD_STYLE_TYPE
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
import pytest

from opendockit import ConvertOptions, convert
from tests.test_odf import _odt


_READER = ("# read the file", "def read(path):", "    with open(path) as lines:", "        yield from lines", "", "print(read)")
_NEWS = ("Press review", "12.04-13.04.06", "Source: the agency. Hot line", "The minister said: we go on (for now);", "Main page / Region")


def _style(document, name: str, based_on: str | None = None):
    if name in [style.name for style in document.styles]:
        return document.styles[name]
    style = document.styles.add_style(name, WD_STYLE_TYPE.PARAGRAPH)
    if based_on:
        style.base_style = document.styles[based_on]
    return style


def _docx(*parts, then=None) -> bytes:
    """Paragraphs: a string is one of body text, (style, line, line, ...) one paragraph for each line in the style."""
    document = Document()
    for part in parts:
        if isinstance(part, str):
            document.add_paragraph(part)
            continue
        name, *lines = part
        for line in lines:
            document.add_paragraph(line, style=_style(document, name))
    if then is not None:
        then(document)
    stream = BytesIO()
    document.save(stream)
    return stream.getvalue()


def _text(data: bytes, **options) -> str:
    return convert(data, "a.docx", ConvertOptions(**options)).text


def _block(*lines: str) -> str:
    return "\n".join(("```", *lines, "```"))


def _without(monkeypatch, data: bytes, **options) -> str:
    """The text as it is without this module."""
    with monkeypatch.context() as patch:
        patch.setattr("opendockit.extractors._code_styles.CodeParagraphs.write", lambda *_: None)
        return _text(data, **options)


class TestDocx:
    @pytest.mark.parametrize("name", ["Source Code", "SourceCode", "source code", "Code Block"])
    def test_a_style_that_says_code(self, name: str) -> None:
        assert _text(_docx("Before.", (name, *_READER), "After.")) == f"Before.\n\n{_block(*_READER)}\n\nAfter."

    def test_it_needs_no_other_sign(self) -> None:
        assert _block("the output of the run") in _text(_docx("Before.", ("Source Code", "the output of the run"), "After."))

    @pytest.mark.parametrize("name", ["HTML Preformatted", "Preformatted Text", "Code", "Verbatim"])
    def test_a_style_for_typed_text_that_holds_code(self, name: str) -> None:
        assert _block(*_READER) in _text(_docx("Before.", (name, *_READER), "After."))

    def test_the_lines_of_one_paragraph(self) -> None:
        """Pandoc writes a code block as one paragraph with line breaks."""
        def build(document) -> None:
            run = document.add_paragraph(style=_style(document, "Source Code")).add_run()
            for index, line in enumerate(_READER):
                if index:
                    run.add_break()
                run.add_text(line)

        assert _text(_docx("Before.", then=build)) == f"Before.\n\n{_block(*_READER)}"

    def test_colours_and_bold_words_of_the_code(self) -> None:
        def build(document) -> None:
            paragraph = document.add_paragraph(style=_style(document, "Source Code"))
            paragraph.add_run("def").bold = True
            paragraph.add_run(" read(").italic = True
            paragraph.add_run("path):")

        assert _text(_docx("Before.", then=build)) == f"Before.\n\n{_block('def read(path):')}"

    def test_spaces_that_do_not_break(self) -> None:
        assert _block("if a:", "    b()") in _text(_docx("Before.", ("Source Code", "if a:", "\u00a0\u00a0\u00a0\u00a0b()")))

    def test_two_listings_with_text_between(self) -> None:
        text = _text(_docx(("Source Code", "a = 1"), "Between.", ("Source Code", "b = 2")))
        assert text == f"{_block('a = 1')}\n\nBetween.\n\n{_block('b = 2')}"

    def test_a_fence_in_the_code(self) -> None:
        assert "````\na\n```\nb\n````" in _text(_docx("Before.", ("Source Code", "a", "```", "b")))

    def test_a_bold_line_of_code_is_no_title(self) -> None:
        """A document without heading styles takes its titles from bold lines (`_look_headings`)."""
        def build(document) -> None:
            for line, bold in (("import os", True), ("print(os.name)", False)):
                document.add_paragraph(style=_style(document, "Source Code")).add_run(line).bold = bold
            document.add_paragraph("The text goes on after the code for a while, as text does.")

        assert _block("import os", "print(os.name)") in _text(_docx("The text before the code, as long as text is.", then=build))


class TestOdt:
    _STYLES = ('<office:styles><style:style style:name="Preformatted_20_Text" style:display-name="Preformatted Text" style:family="paragraph"/>'
               '<style:style style:name="Source_20_Code" style:family="paragraph"/>'
               '<style:style style:name="Own" style:family="paragraph" style:parent-style-name="Source_20_Code"/></office:styles>')

    @pytest.mark.parametrize("style", ["Source_20_Code", "Preformatted_20_Text"])
    def test_a_listing(self, style: str) -> None:
        lines = ('import os', '<text:s text:c="0"/>for name in os.listdir():', '<text:s text:c="12"/><text:span>print(name)</text:span>', '',
                 'x<text:tab/>=<text:s/>1')
        body = "".join(f'<text:p text:style-name="{style}">{line}</text:p>' for line in lines)
        text = _odt(f"<text:p>Before.</text:p>{body}<text:p>After.</text:p>", styles=self._STYLES)
        assert text == "Before.\n\n" + _block("import os", " for name in os.listdir():", "            print(name)", "", "x\t= 1") + "\n\nAfter."

    def test_a_style_based_on_one_for_code_needs_code(self) -> None:
        def text(line: str) -> str:
            return _odt(f'<text:p text:style-name="Own">{line}</text:p>', styles=self._STYLES)

        assert text("See the source for details.") == "See the source for details."
        assert text("x = f(1)") == _block("x = f(1)")

    @pytest.mark.parametrize("inside", [
        '<text:a xlink:href="https://example.org">open</text:a>',
        '<text:note text:note-class="footnote"><text:note-citation>1</text:note-citation><text:note-body><text:p>note</text:p></text:note-body></text:note>',
        '<text:page-number>4</text:page-number>'])
    def test_what_a_code_block_cannot_show(self, inside: str) -> None:
        assert "```" not in _odt(f'<text:p text:style-name="Source_20_Code">x = {inside}(1)</text:p>', styles=self._STYLES)

    def test_a_typed_letter(self) -> None:
        body = "".join(f'<text:p text:style-name="Preformatted_20_Text">{line}</text:p>' for line in _NEWS)
        assert _odt(body, styles=self._STYLES) == "\n\n".join(_NEWS)


class TestNothingElseChanges:
    """Text in such a style that is no code, and code in other places, is written as without this module."""

    @pytest.mark.parametrize("name", ["HTML Preformatted", "Preformatted Text", "Code"])
    @pytest.mark.parametrize("lines", [_NEWS, ("[Position Held]",), ("input Time Censored Treatment Number;",), ("XXXXXXXX",),
                                       ("Dear Sir,", "    return the form to the office", "Yours")])
    def test_typed_text_that_is_no_code(self, name: str, lines, monkeypatch) -> None:
        data = _docx("Before.", (name, *lines), "After.")
        assert _text(data) == _without(monkeypatch, data) and "```" not in _text(data)

    @pytest.mark.parametrize("name", ["Source Reference", "Listing Number", "Code of Conduct", "Codes", "Description"])
    def test_other_styles(self, name: str, monkeypatch) -> None:
        data = _docx("Before.", (name, *_READER), "After.")
        assert _text(data) == _without(monkeypatch, data) and "```" not in _text(data)

    def test_a_style_based_on_one_for_code(self) -> None:
        def build(line: str):
            def add(document) -> None:
                _style(document, "Source Code")
                document.add_paragraph(line, style=_style(document, "House", "Source Code"))
            return add

        assert "```" not in _text(_docx("Before.", then=build("See the source for details.")))
        assert _block("x = f(1); y = g(2)") in _text(_docx("Before.", then=build("x = f(1); y = g(2)")))

    def test_in_a_table_a_header_and_a_text_box(self, monkeypatch) -> None:
        def build(document) -> None:
            style = _style(document, "Source Code")
            cell = document.add_table(1, 2).cell(0, 0)
            cell.paragraphs[0].text, cell.paragraphs[0].style = "x = 1", style
            document.sections[0].header.paragraphs[0].text = "y = 2"
            document.sections[0].header.paragraphs[0].style = style

        data = _docx("Before.", then=build)
        assert _text(data, include_headers_footers=True) == _without(monkeypatch, data, include_headers_footers=True)

    def test_a_heading_in_such_a_style(self, monkeypatch) -> None:
        def build(document) -> None:
            style = _style(document, "Source Code")
            level = OxmlElement("w:outlineLvl")
            level.set(qn("w:val"), "0")
            style.element.get_or_add_pPr().append(level)
            document.add_paragraph("Program", style=style)

        data = _docx("Before.", then=build)
        assert "# Program" in _text(data) and _text(data) == _without(monkeypatch, data)


class TestNothingIsLost:
    """A run that holds what a code block cannot show stays as it was."""

    @staticmethod
    def _struck(paragraph) -> None:
        paragraph.add_run("old()").font.strike = True

    @staticmethod
    def _raised(paragraph) -> None:
        paragraph.add_run("2").font.superscript = True

    @staticmethod
    def _hidden(paragraph) -> None:
        paragraph.add_run("secret()").font.hidden = True

    @staticmethod
    def _linked(paragraph) -> None:
        link = OxmlElement("w:hyperlink")
        link.set(qn("r:id"), paragraph.part.relate_to("https://example.org/docs", "http://schemas.openxmlformats.org/officeDocument/2006/"
                                                      "relationships/hyperlink", is_external=True))
        run = paragraph.add_run("open()")
        link.append(run._r)
        paragraph._p.append(link)

    @staticmethod
    def _numbered(paragraph) -> None:
        properties = paragraph._p.get_or_add_pPr()
        numbering = properties.get_or_add_numPr()
        numbering.get_or_add_ilvl().val = 0
        numbering.get_or_add_numId().val = 1

    @staticmethod
    def _joined(paragraph) -> None:
        """The mark of the paragraph is deleted: it is one with the next."""
        mark = OxmlElement("w:rPr")
        mark.append(OxmlElement("w:del"))
        paragraph._p.get_or_add_pPr().append(mark)

    @staticmethod
    def _symbol(paragraph) -> None:
        symbol = OxmlElement("w:sym")
        symbol.set(qn("w:font"), "Symbol")
        symbol.set(qn("w:char"), "F061")
        paragraph.add_run()._r.append(symbol)

    @pytest.mark.parametrize("what", ["_struck", "_raised", "_hidden", "_linked", "_numbered", "_joined", "_symbol"])
    def test_something_else_in_a_line(self, what: str, monkeypatch) -> None:
        def build(document) -> None:
            paragraph = document.add_paragraph("x = ", style=_style(document, "Source Code"))
            getattr(self, what)(paragraph)
            document.add_paragraph("After.")

        data = _docx("Before.", then=build)
        assert _text(data) == _without(monkeypatch, data) and "```" not in _text(data)

    def test_an_address_that_is_its_own_text(self) -> None:
        def build(document) -> None:
            paragraph = document.add_paragraph("curl ", style=_style(document, "Source Code"))
            self._linked(paragraph)
            paragraph._p.findall(f"{qn('w:hyperlink')}/{qn('w:r')}")[0].text = "https://example.org/docs"

        assert _block("curl https://example.org/docs") in _text(_docx("Before.", then=build))


class TestCharacterLimit:
    @pytest.mark.parametrize("name", ["Source Code", "Preformatted Text"])
    def test_the_cut_text_is_the_front_of_the_full_text(self, name: str) -> None:
        lines = ["# one", "# two", "# three", "value = read(path)", "    print(value)", "Some words of output", "x = 1"]
        data = _docx("Before the code.", (name, *lines), "After the code.", "More text at the end.")
        full = _text(data)
        assert _block(*lines) in full
        for limit in range(1, len(full) + 3):
            result = convert(data, "a.docx", ConvertOptions(max_chars=limit))
            assert result.text == full[:limit].rstrip(), limit
            assert bool(result.warnings) == (limit < len(full)), limit
