"""Equation Editor 3.0 and MathType equations (MTEF) written as LaTeX (`_mtef`), in DOCX, PPTX and .ppt."""

import struct

import pytest

from opendockit import ConvertOptions, convert
from opendockit.extractors import legacy
from opendockit.extractors._mtef import equation_native_latex, mtef_latex, ole_equation_latex
from opendockit.extractors._ppt_binary import read_ppt
from tests import builder
from tests.builder import (
    equation_object,
    mtef_char,
    mtef_equation,
    mtef_line,
    mtef_matrix,
    mtef_template,
    mtef_text,
    ppt_bytes,
)


# Equation Editor 3.0 selectors
_FRACTION, _SCRIPT, _ROOT, _BARS, _PARENTHESES, _SUM, _BIG_INTEGRAL_OPERATOR = 14, 15, 13, 4, 1, 29, 42


def _fraction(numerator: bytes, denominator: bytes) -> bytes:
    return mtef_template(_FRACTION, 0, mtef_line(numerator), mtef_line(denominator))


def _superscript(text: str) -> bytes:
    return mtef_template(_SCRIPT, 0, mtef_line(), mtef_line(mtef_text(text, 8)))


class TestEquationEditor3:
    def test_fractions_scripts_and_roots(self):
        equation = mtef_equation(mtef_text("x"), mtef_char("=", 6),
                                 _fraction(mtef_text("a") + _superscript("2"), mtef_text("b")),
                                 mtef_template(_ROOT, 0, mtef_line(mtef_text("s")), mtef_line()))

        assert mtef_latex(equation) == "x=\\frac{a^2}{b}\\sqrt{s}"

    def test_limits_of_a_big_operator_come_lower_then_upper(self):
        """The slots of a sum are main, lower, upper: written in the specification's order (upper first), the limits of
        ∑ from i=1 to N came out swapped."""
        total = mtef_template(_SUM, 1, mtef_line(mtef_text("x")), mtef_line(mtef_text("i=1")), mtef_line(mtef_text("N")),
                              mtef_char("\u2211", 22))

        assert mtef_latex(mtef_equation(total)) == "\u2211_{i=1}^N x"

    def test_a_big_operator_whose_operator_is_a_line(self):
        """A big integral-style operator may hold its operator as a line: writers set a word under a letter with it."""
        operator = mtef_template(_BIG_INTEGRAL_OPERATOR, 1, mtef_line(), mtef_line(mtef_text("fast")), mtef_line(),
                                 mtef_line(mtef_text("p")))

        assert mtef_latex(mtef_equation(operator)) == "p_{fast}"

    def test_fences_of_mathtypes_own_glyphs_take_the_templates_symbol(self):
        """The expanding bars of a fence are characters of MathType's own font (U+EC07, U+EC08): written as they are,
        |M|^2 lost its bars."""
        bars = mtef_template(_BARS, 0, mtef_line(mtef_text("M")), mtef_char("\uec07", 22), mtef_char("\uec08", 22))

        assert mtef_latex(mtef_equation(bars, _superscript("2"))) == "|M|^2"

    def test_embellishments_keep_the_rest_of_the_line(self):
        """Equation Editor 3.0 ends each embellishment with an END of its own: read as the end of the list, the line
        stopped at the first prime."""
        equation = mtef_equation(mtef_text("B"), mtef_char("+", 6), mtef_char("B", embellishments=(5,)), mtef_text("x"),
                                 mtef_char("+", 6), mtef_char("v", embellishments=(11,)))

        assert mtef_latex(equation) == "B+B'x+\\vec{v}"

    def test_matrices_text_and_functions(self):
        matrix = mtef_template(_PARENTHESES, 0, mtef_line(mtef_matrix(2, 2, *(mtef_line(mtef_text(c, 8)) for c in "1001"))),
                               mtef_char("(", 22), mtef_char(")", 22))
        equation = mtef_equation(mtef_text("sin", 2), mtef_text("x"), mtef_text(" for all ", 1), matrix)

        assert mtef_latex(equation) == "sin x for all (\\begin{matrix}1 & 0 \\\\ 0 & 1\\end{matrix})"

    def test_syntax_characters_of_the_text_are_escaped(self):
        assert mtef_latex(mtef_equation(mtef_text("$5", 1), mtef_char("{", 2), mtef_char("%", 2))) == "\\$5\\{\\%"


class TestOtherVersions:
    def test_mathtype_records_and_definitions(self):
        """MTEF 5 gives a record its options in a byte of their own, and comes with definitions to skip: a colour
        definition has an options byte too (its name follows when bit 4 is set)."""
        colour = b"\x10\x04" + struct.pack("<HHH", 1000, 0, 0) + b"Red\x00"
        font = b"\x11\x05Times New Roman\x00"
        equation = mtef_equation(mtef_char("y", version=5), mtef_char("=", 6, version=5),
                                 mtef_template(11, 0, mtef_line(mtef_char("1", 8, version=5), version=5),
                                               mtef_line(mtef_char("2", 8, version=5), version=5), version=5),
                                 version=5, before=b"\x13WinAllBasicCodePages\x00" + font + colour)

        assert mtef_latex(equation) == "y=\\frac{1}{2}"

    def test_mathtype_3_characters_are_in_the_symbol_font(self):
        """MTEF 2 keeps characters of 8 bits in the font's encoding: `m` in the Greek typeface is μ."""
        equation = mtef_equation(mtef_text("Dm", 4, version=2), mtef_char("~", 6, version=2), mtef_text("0.01", 8, version=2),
                                 mtef_char("n", 4, version=2, embellishments=(17,)), version=2)

        assert mtef_latex(equation) == "\u0394\u03bc\u223c0.01\\bar{\u03bd}"  # `~` of the Symbol font is U+223C


class TestDamagedEquations:
    @pytest.mark.parametrize("data", [b"", b"\x07\x01\x01\x03\x00\x0a\x01\x00\x00", b"\x03\x01\x01\x03\x00\x0a\x01\x02\x83",
                                      b"\x03\x01\x01\x03\x00\x0a\x00", b"\x05\x01\x00\x04\x00DSMT4"])
    def test_what_cannot_be_read_is_none(self, data):
        assert mtef_latex(data) is None

    def test_nesting_past_the_bound_is_none(self):
        nested = mtef_text("x")
        for _ in range(200):
            nested = _fraction(nested, mtef_text("y"))

        assert mtef_latex(mtef_equation(nested)) is None

    def test_a_stream_without_equation_native_is_none(self):
        assert ole_equation_latex(builder.ole_container({"Contents": b"x" * 100})) is None
        assert ole_equation_latex(b"not a compound file") is None
        assert equation_native_latex(b"\xff\xff") is None


_EQUATION = mtef_equation(mtef_text("E"), mtef_char("=", 6), mtef_text("m"), mtef_text("c"), _superscript("2"))


class TestInDocuments:
    def test_docx_equation_object_is_written_as_latex(self):
        document = ('<w:p><w:r><w:t xml:space="preserve">Energy: </w:t></w:r><w:r><w:object '
                    'xmlns:v="urn:schemas-microsoft-com:vml" xmlns:o="urn:schemas-microsoft-com:office:office">'
                    '<v:shape id="_x0000_i1025"><v:imagedata r:id="rIdPreview" o:title=""/></v:shape>'
                    '<o:OLEObject Type="Embed" ProgID="Equation.3" ShapeID="_x0000_i1025" DrawAspect="Content" '
                    'ObjectID="_1" r:id="rIdOle"/></w:object></w:r><w:r><w:t xml:space="preserve"> holds.</w:t></w:r></w:p>')
        relationships = ('<Relationship Id="rIdOle" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/'
                         'oleObject" Target="embeddings/oleObject1.bin"/></Relationships>')
        data = builder.zip_with(
            builder.docx_bytes(),
            edit={"word/document.xml": lambda xml: xml.replace("<w:sectPr", document + "<w:sectPr", 1),
                  "word/_rels/document.xml.rels": lambda xml: xml.replace("</Relationships>", relationships),
                  "[Content_Types].xml": lambda xml: xml.replace(
                      "</Types>", '<Default Extension="bin" ContentType="application/vnd.openxmlformats-officedocument.'
                                  'oleObject"/></Types>')},
            add={"word/embeddings/oleObject1.bin": equation_object(_EQUATION)})

        result = convert(data, "a.docx")

        assert "Energy: $E=mc^2$ holds." in result.text
        assert not any("OLE object" in warning for warning in result.warnings)

    def test_pptx_equation_object_is_written_as_latex(self):
        frame = ('<p:graphicFrame><p:nvGraphicFramePr><p:cNvPr id="9" name="Equation"/><p:cNvGraphicFramePr/><p:nvPr/>'
                 '</p:nvGraphicFramePr><p:xfrm><a:off x="0" y="0"/><a:ext cx="100" cy="100"/></p:xfrm><a:graphic>'
                 '<a:graphicData uri="http://schemas.openxmlformats.org/presentationml/2006/ole"><p:oleObj '
                 'name="Equation" r:id="rIdEq" progId="Equation.3"><p:embed/></p:oleObj></a:graphicData></a:graphic>'
                 '</p:graphicFrame>')
        relationships = ('<Relationship Id="rIdEq" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/'
                         'oleObject" Target="../embeddings/oleObject1.bin"/></Relationships>')
        data = builder.zip_with(
            builder.pptx_bytes(),
            edit={"ppt/slides/slide1.xml": lambda xml: xml.replace("</p:spTree>", frame + "</p:spTree>", 1),
                  "ppt/slides/_rels/slide1.xml.rels": lambda xml: xml.replace("</Relationships>", relationships),
                  "[Content_Types].xml": lambda xml: xml.replace(
                      "</Types>", '<Default Extension="bin" ContentType="application/vnd.openxmlformats-officedocument.'
                                  'oleObject"/></Types>')},
            add={"ppt/embeddings/oleObject1.bin": equation_object(_EQUATION)})

        assert "$E=mc^2$" in convert(data, "a.pptx").text

    @pytest.mark.parametrize("compressed", [False, True])
    def test_ppt_equation_object_is_written_on_its_slide(self, monkeypatch, compressed):
        monkeypatch.setattr(legacy, "find_soffice", lambda: None)
        deck = [("Energy", [(4, "It holds:")], None), ("Next", [], None)]
        data = ppt_bytes(deck, objects={0: (equation_object(_EQUATION), "Equation.3", compressed)})

        text = convert(data, "deck.ppt", ConvertOptions(extract_images=False)).text

        assert text == "## Slide 1: Energy\n\nIt holds:\n\n$E=mc^2$\n\n## Slide 2: Next"

    def test_ppt_object_that_is_not_an_equation_is_not_opened(self, monkeypatch):
        monkeypatch.setattr(legacy, "find_soffice", lambda: None)
        data = ppt_bytes([("Sheet", [], None)], objects={0: (equation_object(_EQUATION), "Excel.Sheet.8", False)})

        assert convert(data, "deck.ppt").text == "## Slide 1: Sheet"


class TestWhatTheReviewFound:
    def test_a_container_olefile_overflows_on_keeps_the_document(self):
        """A huge mini sector shift makes olefile raise OverflowError: it rejected the whole DOCX or PPTX."""
        container = bytearray(equation_object(_EQUATION))
        struct.pack_into("<H", container, 0x20, 63)

        assert ole_equation_latex(bytes(container)) is None

    def test_a_function_is_set_apart_from_what_comes_before(self):
        equation = mtef_equation(mtef_text("n"), mtef_text("ln", 2), mtef_char("λ", 4))

        assert mtef_latex(equation) == "n ln λ"

    def test_mathtypes_spaces_are_spaces(self):
        equation = mtef_equation(mtef_text("for", 1), mtef_char("\ueb04", 24), mtef_text("2"), mtef_char("\uef02", 24),
                                 mtef_text("P"))

        assert mtef_latex(equation) == "for 2 P"

    def test_characters_latex_reads_as_syntax_are_escaped(self):
        equation = mtef_equation(mtef_text("R&D", 1), mtef_char("~", 6), mtef_text("a_b", 1))

        assert mtef_latex(equation) == "R\\&D∼a\\_b"

    def test_an_optional_argument_holding_a_bracket_is_braced(self):
        root = mtef_template(_ROOT, 1, mtef_line(mtef_text("x")), mtef_line(mtef_char("[", 2), mtef_text("n"),
                                                                             mtef_char("]", 2)))

        assert mtef_latex(mtef_equation(root)) == "\\sqrt[{[n]}]{x}"

    @pytest.mark.parametrize(("variation", "command"), [(0, "overleftarrow"), (1, "overrightarrow"),
                                                        (2, "overleftrightarrow")])
    def test_the_over_arrow_of_equation_editor_3_points_as_its_variation_says(self, variation, command):
        arrow = mtef_template(47, variation, mtef_line(mtef_text("AB")))

        assert mtef_latex(mtef_equation(arrow)) == f"\\{command}{{AB}}"

    def test_equation_text_of_a_document_is_bounded(self, monkeypatch):
        """Objects naming one equation again and again wrote it every time; past the budget an equation keeps its
        preview, as before it was read."""
        from opendockit.extractors import _mtef

        monkeypatch.setattr(_mtef, "DOCUMENT_LATEX_MAX", 20)
        budget: dict = {}

        assert [_mtef.charged(budget, "x" * 8) for _ in range(3)] == ["x" * 8, "x" * 8, None]

    def test_a_ppt_storage_named_by_many_objects_is_read_once(self, monkeypatch):
        from opendockit.extractors import _ppt_binary

        opened = []
        original = _ppt_binary.ole_equation_latex
        monkeypatch.setattr(_ppt_binary, "ole_equation_latex", lambda data: opened.append(1) or original(data))
        shared = (equation_object(_EQUATION), "Equation.3", True)
        slides = read_ppt(*ppt_bytes([("A", [], None), ("B", [], None)], objects={0: shared, 1: shared}, streams=True))

        assert [slide.texts for slide in slides] == [[("equation", "$E=mc^2$")]] * 2 and len(opened) == 1


def _v5(*parts: bytes) -> str | None:
    return mtef_latex(mtef_equation(*parts, version=5))


def _line5(*items: bytes) -> bytes:
    return mtef_line(*items, version=5)


def _template5(selector: int, variation: int, *parts: bytes) -> bytes:
    return mtef_template(selector, variation, *parts, version=5)


def _text5(text: str, typeface: int = 3) -> bytes:
    return mtef_text(text, typeface, version=5)


class TestMathType5Templates:
    """The templates of MathType 4 and later (MTEF 5), one each: the variation bits choose the side of a fence, the slash of a
    fraction, scripts before their base, a doubled bar, the side of a brace, the direction and labels of an arrow."""

    @pytest.mark.parametrize(("equation", "latex"), [
        (lambda: _template5(1, 1, _line5(_text5("x")), mtef_char("(", 6, version=5)), "(x"),
        (lambda: _template5(1, 2, _line5(_text5("x")), mtef_char(")", 6, version=5)), "x)"),
        (lambda: _template5(1, 3, _line5(_text5("x")), mtef_char("(", 6, version=5), mtef_char(")", 6, version=5)), "(x)"),
        (lambda: _template5(9, 3, _line5(_text5("a,b")), mtef_char("[", 6, version=5), mtef_char(")", 6, version=5)), "[a,b)"),
        (lambda: _template5(10, 1, _line5(_text5("x")), _line5(_text5("3"))), "\\sqrt[3]{x}"),
        (lambda: _template5(11, 0, _line5(_text5("a")), _line5(_text5("b"))), "\\frac{a}{b}"),
        (lambda: _template5(11, 2, _line5(_text5("a")), _line5(_text5("b"))), "a/b"),
        (lambda: _template5(29, 1, _line5(_text5("i")), _line5(_text5("2"))) + _text5("x"), "{}_i^2x"),
        (lambda: _template5(12, 0, _line5(_text5("x"))), "\\underline{x}"),
        (lambda: _template5(13, 1, _line5(_text5("x"))), "\\overline{\\overline{x}}"),
        (lambda: _template5(24, 1, _line5(_text5("abc")), _line5(_text5("n"))), "\\overbrace{abc}^n"),
        (lambda: _template5(25, 0, _line5(_text5("abc")), _line5(_text5("n"))), "\\underbrace{abc}_n"),
        (lambda: _template5(14, 0x04, _line5(_text5("k")), _line5()), "\\xrightarrow{k}"),
        (lambda: _template5(14, 0x1C, _line5(_text5("k")), _line5(_text5("m"))), "\\xleftarrow[m]{k}"),
        (lambda: _template5(14, 0x34, _line5(_text5("k")), _line5()), "\\xleftrightarrow{k}"),
        (lambda: _template5(14, 0x05, _line5(_text5("k")), _line5()), "\\xrightleftarrows{k}"),
        (lambda: _template5(14, 0x06, _line5(_text5("k")), _line5()), "\\xrightleftharpoons{k}"),
        (lambda: _template5(31, 1, _line5(_text5("v"))), "\\overleftarrow{v}"),
        (lambda: _template5(31, 3, _line5(_text5("v"))), "\\overleftrightarrow{v}"),
        (lambda: _template5(31, 6, _line5(_text5("v"))), "\\underrightarrow{v}"),
        (lambda: _template5(26, 0, _line5(_text5("12")), _line5(_text5("4"))), "4 \\overline{)12}"),
        (lambda: _template5(30, 0, _line5(_text5("a")), _line5(_text5("b"))), "\u27e8a|b\u27e9"),
        (lambda: _template5(32, 0, _line5(_text5("x"))), "\\widetilde{x}"),
        (lambda: _template5(36, 0, _line5(_text5("x"))), "\\cancel{x}"),
        (lambda: _template5(37, 0, _line5(_text5("x"))), "\\boxed{x}"),
        # A selector no table names: its slots, in order
        (lambda: _template5(99, 0, _line5(_text5("p")), _line5(_text5("q"))), "p q"),
    ])
    def test_template(self, equation, latex):
        assert _v5(equation()) == latex


class TestEquationEditor3Templates:
    @pytest.mark.parametrize(("equation", "latex"), [
        (lambda: mtef_template(16, 1, mtef_line(mtef_text("x"))), "\\underline{\\underline{x}}"),
        (lambda: mtef_template(27, 0, mtef_line(mtef_text("abc")), mtef_line(mtef_text("n"))), "\\overbrace{abc}^n"),
        # variation 1: the label is under the arrow
        (lambda: mtef_template(19, 1, mtef_line(mtef_text("k"))), "\\xrightarrow[k]{}"),
        (lambda: mtef_template(19, 0, mtef_line(mtef_text("k")), mtef_line(mtef_text("m"))), "\\xrightarrow[m]{k}"),
        (lambda: mtef_template(48, 0, mtef_line(mtef_text("AB"))), "\\overset{\u2322}{AB}"),
        (lambda: mtef_template(45, 0, mtef_line(mtef_text("a")), mtef_line(mtef_text("b"))), "\u27e8a|b\u27e9"),
        (lambda: mtef_template(40, 0, mtef_line(mtef_text("12")), mtef_line(mtef_text("4"))), "4 \\overline{)12}"),
        (lambda: mtef_template(1, 1, mtef_line(mtef_text("x")), mtef_char("(", 22)), "(x"),
    ])
    def test_template(self, equation, latex):
        assert mtef_latex(mtef_equation(equation())) == latex


class TestRecordsThatAreNotTheEquation:
    """Sizes, fonts, colours, preferences and records of later versions before the equation are passed over, each by its own
    length; one read a byte short or long ends the equation (None)."""

    @pytest.mark.parametrize("record", [
        b"\x08\x01\x00",  # a font style
        b"\x09\x65\x00\x00", b"\x09\x64\x00\x00\x00", b"\x09\x02",  # sizes
        b"\x0a",  # full size
        b"\x0f\x02",  # a colour
        b"\x10\x05" + bytes(8) + b"red\x00", b"\x10\x00" + bytes(6),  # colour definitions: CMYK and named, RGB
        b"\x11\x03Symbol\x00",  # a font
        b"\x12\x00\x01\x2f\x01\x2f\x02\x00\x01\x00",  # the equation's preferences: two arrays of dimensions, two styles
        b"\x13abc\x00",  # an encoding
        b"\x64\x03xyz",  # a record of a later version: its length, then that many bytes
        b"\x64\xff\x03\x00xyz",  # the same with a length of two bytes
    ])
    def test_a_record_before_the_equation_is_passed_over(self, record):
        assert mtef_latex(mtef_equation(_text5("x"), version=5, before=record)) == "x"

    def test_a_ruler_of_equation_editor_3_is_passed_over(self):
        assert mtef_latex(mtef_equation(mtef_text("x"), before=b"\x07\x02" + bytes(6))) == "x"

    @pytest.mark.parametrize("nudge", [b"\x05\x05", b"\x80\x80" + bytes(4)])  # small, then large (two words more)
    def test_a_nudged_character_keeps_its_place(self, nudge):
        nudged = b"\x02\x08" + nudge + bytes((3 + 128,)) + b"y\x00"

        assert _v5(_text5("x"), nudged) == "xy"

    def test_an_unknown_record_ends_the_equation(self):
        assert mtef_latex(mtef_equation(_text5("x"), version=5, before=b"\x14")) is None
