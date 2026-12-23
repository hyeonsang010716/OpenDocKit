"""Pinned for docs/decisions/office-code.md: paragraphs of a DOCX or ODT in a style for code are one code block with their
indentation, and everything else in the document is written as it was (`_code_styles`)."""

from io import BytesIO

from docx import Document
from docx.enum.style import WD_STYLE_TYPE
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
import pytest

from opendockit import ConvertOptions, convert
from tests.test_odf import _odt, _package
from tests.timing import fastest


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

    @pytest.mark.parametrize("lines", [
        ('print("\uae08\uc561\uc740 \uc0bc\ucc9c \uc6d0\uc785\ub2c8\ub2e4")', 'print("\ud569\uacc4\ub294 \uc624\ucc9c \uc6d0\uc785\ub2c8\ub2e4")'),
        ("total = a + b  # \uae08\uc561\uc744 \ubaa8\ub450 \ub354\ud55c \uac12\uc785\ub2c8\ub2e4", "print(total)"),
        (">>> 12 + 5", "17", ">>> 12 - 5", "7"),
    ], ids=["strings", "a comment", "sums"])
    def test_code_that_holds_another_script_or_no_letter(self, lines) -> None:
        """The words a line of code prints or is explained with are no words of text (docs/decisions/pdf-code.md, `_mostly_cjk`)."""
        assert _block(*lines) in _text(_docx("Before.", ("HTML Preformatted", *lines), "After."))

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

    def test_white_space_of_the_file(self) -> None:
        """White space between the elements is one space, and none at the ends of a paragraph; only `text:s` is indentation."""
        def text(line: str) -> str:
            return _odt(f'<text:p text:style-name="Source_20_Code">{line}</text:p>', styles=self._STYLES)

        assert text("\n   import os\n  ") == _block("import os")
        assert text("\n <text:span>  if</text:span> <text:span> x:</text:span>\n") == _block("if x:")
        assert text('<text:s text:c="4"/><text:span>if</text:span> x:') == _block("    if x:")

    def test_automatic_styles_of_the_lines(self) -> None:
        """LibreOffice gives lines with direct formatting styles of their own (`P1`, `P2`), which are one listing."""
        automatic = "".join(f'<style:style style:name="P{n}" style:family="paragraph" style:parent-style-name="Source_20_Code"/>' for n in (1, 2))
        body = '<text:p text:style-name="P1">see the log</text:p><text:p text:style-name="P2">of the run</text:p>'
        assert _odt(body, styles=self._STYLES, automatic=automatic) == _block("see the log", "of the run")

    def test_a_heading_in_such_a_style(self) -> None:
        styles = ('<office:styles><style:style style:name="Code" style:family="paragraph" style:parent-style-name="Heading_20_2"/>'
                  '<style:style style:name="Code_20_Block" style:family="paragraph" style:parent-style-name="Heading_20_2"/></office:styles>')
        assert _odt('<text:p text:style-name="Code">x = f(1)</text:p>', styles=styles) == "## x = f(1)"
        assert _odt('<text:p text:style-name="Code_20_Block">Program</text:p>', styles=styles) == "## Program"

    @pytest.mark.parametrize(("properties", "written"), [
        ('style:text-line-through-style="solid"', "~~old()~~"), ('style:text-position="super 58%"', "^{old()}"),
        ('text:display="none"', None)])
    def test_a_span_that_says_something(self, properties: str, written: str | None) -> None:
        automatic = f'<style:style style:name="T1" style:family="text"><style:text-properties {properties}/></style:style>'
        text = _odt('<text:p text:style-name="Source_20_Code">x = 1; <text:span text:style-name="T1">old()</text:span></text:p>',
                    styles=self._STYLES, automatic=automatic)
        assert "```" not in text and (written is None or written in text)

    def test_the_cut_text_is_the_front_of_the_full_text(self) -> None:
        body = "<text:p>Before.</text:p>" + "".join(f'<text:p text:style-name="Preformatted_20_Text">{line}</text:p>' for line in _READER)
        full = _odt(body + "<text:p>After.</text:p>", styles=self._STYLES)
        assert _block(*(line.strip() for line in _READER)) in full
        for limit in range(1, len(full) + 2):
            cut = _odt(body + "<text:p>After.</text:p>", ConvertOptions(max_chars=limit), styles=self._STYLES)
            assert cut == full[:limit].rstrip(), limit

    def test_more_white_space_than_code(self) -> None:
        """A paragraph of nothing but spaces filled the text up to the limit, and what followed was cut."""
        body = '<text:p text:style-name="Source_20_Code">' + '<text:s text:c="999"/>' * 30_000 + "x</text:p><text:p>After.</text:p>"
        assert _odt(body, styles=self._STYLES) == "x\n\nAfter."

    @pytest.mark.timing
    def test_a_style_with_a_long_name(self) -> None:
        """The style of each paragraph was looked at anew: 5 KB of file took half a minute."""
        def seconds(name: str) -> float:
            automatic = f'<style:style style:name="Z" style:family="paragraph" style:parent-style-name="{name}"/>'
            data = _package("text", '<text:p text:style-name="Z">q</text:p>' * 5_000, automatic=automatic)
            return fastest(lambda: convert(data, "a.odt"))

        assert seconds("n " * 50_000) < seconds("n") * 5 + 0.2

    def test_a_typed_letter(self) -> None:
        body = "".join(f'<text:p text:style-name="Preformatted_20_Text">{line}</text:p>' for line in _NEWS)
        assert _odt(body, styles=self._STYLES) == "\n\n".join(_NEWS)


class TestNothingElseChanges:
    """Text in such a style that is no code, and code in other places, is written as without this module."""

    @pytest.mark.parametrize("name", ["HTML Preformatted", "Preformatted Text", "Code"])
    @pytest.mark.parametrize("lines", [_NEWS, ("[Position Held]",), ("input Time Censored Treatment Number;",), ("XXXXXXXX",),
                                       ("Dear Sir,", "    return the form to the office", "Yours"),
                                       ("1. \ud68c\uc6d0 \uc815\ubcf4 \uc870\ud68c", "2. \uc0c1\ud488 \ub4f1\ub85d", "x = 1"),
                                       ('"\uae08\uc561\uc740 \uc6d0\uc785\ub2c8\ub2e4"', '"\ud569\uacc4\ub294 \uc6d0\uc785\ub2c8\ub2e4"'), ("12 + 5", "17", "12 - 5", "7"),
                                       (">" * 20,)])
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


    def test_a_line_joined_to_the_next(self, monkeypatch) -> None:
        """Both in the style: the characters are the same, but they are one line."""
        def build(document) -> None:
            style = _style(document, "Source Code")
            self._joined(document.add_paragraph("x = [1,", style=style))
            document.add_paragraph(" 2]", style=style)

        data = _docx("Before.", then=build)
        assert _text(data) == _without(monkeypatch, data) == "Before.\n\nx = [1, 2]"

    def test_a_drop_cap(self, monkeypatch) -> None:
        def build(document) -> None:
            style = _style(document, "Source Code")
            frame = OxmlElement("w:framePr")
            frame.set(qn("w:dropCap"), "drop")
            document.add_paragraph("d", style=style)._p.get_or_add_pPr().append(frame)
            document.add_paragraph("ef f(x):", style=style)

        data = _docx("Before.", then=build)
        assert _text(data) == _without(monkeypatch, data) == "Before.\n\ndef f(x):"

    def test_the_number_of_a_line(self) -> None:
        """A number is not in the text of the paragraph, so a line that types it as well must not hide it."""
        def build(document) -> None:
            for line in ("a = 1", "b = 2"):
                self._numbered(document.add_paragraph(line, style=_style(document, "Source Code")))

        assert "```" not in _text(_docx("Before.", then=build))

    @pytest.mark.parametrize("what", ["_numbered", "_symbol", "_struck"])
    def test_the_lines_around_such_a_line(self, what: str) -> None:
        def build(document) -> None:
            style = _style(document, "Source Code")
            document.add_paragraph("a = 1", style=style)
            getattr(self, what)(document.add_paragraph("b = 2", style=style))
            document.add_paragraph("c = 3", style=style)

        text = _text(_docx("Before.", then=build))
        assert text.startswith(f"Before.\n\n{_block('a = 1')}\n\n") and text.endswith(f"\n\n{_block('c = 3')}")

    def test_two_styles_are_two_blocks(self) -> None:
        text = _text(_docx(("Source Code", "a = 1"), ("Code Block", "b = 2")))
        assert text == f"{_block('a = 1')}\n\n{_block('b = 2')}"


class TestFencesTypedInTheText:
    """`clean_text` pairs the fences of the whole text: the first of a code block closed one typed before it, which left the code
    outside, its comments headings."""

    @pytest.mark.parametrize("typed", ["```python", "```", "Use ``` to open"])
    def test_before_the_code(self, typed: str, monkeypatch) -> None:
        data = _docx(typed, ("Source Code", "x = 1", "# c"), "```", "After.", ("Source Code", "y = 2"))
        assert _text(data) == _without(monkeypatch, data)
        assert "\n# c" not in _text(data)

    def test_in_the_header(self, monkeypatch) -> None:
        def build(document) -> None:
            document.sections[0].header.paragraphs[0].text = "```"

        data = _docx(("Source Code", "x = 1", "# c"), then=build)
        assert _text(data, include_headers_footers=True) == _without(monkeypatch, data, include_headers_footers=True)

    def test_after_the_code(self) -> None:
        text = _text(_docx(("Source Code", "x = 1"), "```", "After."))
        assert text == f"{_block('x = 1')}\n\n\\```\n\nAfter."


class TestCharacterLimit:
    @pytest.mark.parametrize("name", ["Source Code", "Preformatted Text"])
    def test_the_cut_text_is_the_front_of_the_full_text(self, name: str) -> None:
        lines = [*("#",) * 60, "# one", "value = read(path)", "    print(value)", "Some words of output", "x = 1"]
        data = _docx("Before the code.", (name, *lines), "After the code.", "More text at the end.")
        full = _text(data)
        assert _block(*lines) in full
        for limit in range(1, len(full) + 3):
            result = convert(data, "a.docx", ConvertOptions(max_chars=limit))
            assert result.text == full[:limit].rstrip(), limit
            assert bool(result.warnings) == (limit < len(full)), limit
