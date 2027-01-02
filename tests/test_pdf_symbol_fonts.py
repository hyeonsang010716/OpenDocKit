"""Text of a PDF in Symbol and ZapfDingbats, the fonts of signs every reader has (`_pdf_symbol_fonts`)."""

from io import BytesIO

import pdfplumber
import pytest

from opendockit import convert
from opendockit.extractors import _pdf_pdfminer  # noqa: F401 (pdfplumber reads the fonts through it)
from opendockit.extractors._pdf_symbol_fonts import _WIDTHS, as_drawn
from opendockit.extractors._symbol_font import SYMBOL, ZAPF_DINGBATS, ZAPF_DINGBATS_NAMED


def _pdf(font: bytes, codes: bytes, *more: bytes) -> bytes:
    """A page with the word `Sign` in Helvetica and the codes in the font described by `font`, and `more` objects from number 7."""
    stream = b"BT /H 11 Tf 72 700 Td (Sign) Tj /F 11 Tf 40 0 Td <" + codes.hex().encode() + b"> Tj ET"
    objects = [b"<</Type/Catalog/Pages 2 0 R>>", b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
               b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 600 800]/Contents 4 0 R/Resources<</Font<</F 5 0 R/H 6 0 R>>>>>>",
               b"<</Length %d>>stream\n%s\nendstream" % (len(stream), stream), b"<</Type/Font" + font + b">>",
               b"<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>", *more]
    data, places = b"%PDF-1.4\n", []
    for number, body in enumerate(objects, 1):
        places.append(len(data))
        data += b"%d 0 obj\n%s\nendobj\n" % (number, body)
    table = b"".join(b"%010d 00000 n \n" % place for place in places)
    return data + b"xref\n0 %d\n0000000000 65535 f \n%strailer<</Size %d/Root 1 0 R>>\nstartxref\n%d\n%%%%EOF" % (
        len(objects) + 1, table, len(objects) + 1, len(data))


def _signs(font: bytes, codes: bytes, *more: bytes) -> str:
    text = convert(_pdf(font, codes, *more), "a.pdf").sections[0].text
    assert text.startswith("Sign")
    return "".join(text[4:].split())


def _chars(font: bytes, codes: bytes) -> list[dict]:
    with pdfplumber.open(BytesIO(_pdf(font, codes))) as pdf:
        return pdf.pages[0].chars


_TYPE1 = b"/Subtype/Type1/FirstChar 0/LastChar 255/Widths[" + b"600 " * 256 + b"]/BaseFont/"


class TestTheCodesOfTheFont:
    def test_a_document_of_reportlab(self):
        """It sets each sign Helvetica does not hold in Symbol or ZapfDingbats, and names no encoding."""
        from reportlab.pdfgen import canvas

        buffer = BytesIO()
        pdf = canvas.Canvas(buffer)
        pdf.setFont("Helvetica", 11)
        pdf.drawString(72, 700, "Dallas \u2192 Atlanta, n \u2265 5 and \u2264 9, \u03b1 \u2260 \u03b2, \u03c7 = 3.1")
        pdf.drawString(72, 680, "\u2714 paid, \u2718 open")
        pdf.save()

        text = convert(buffer.getvalue(), "a.pdf").sections[0].text

        assert "Dallas \u2192 Atlanta, n \u2265 5 and \u2264 9, \u03b1 \u2260 \u03b2, \u03c7 = 3.1" in text
        assert "\u2714 paid, \u2718 open" in text

    @pytest.mark.parametrize("name", [b"Symbol", b"Symbol,Bold", b"ABCDEF+Symbol", b"SymbolMT", b"Symbol-Italic"])
    def test_names_of_symbol(self, name):
        assert _signs(_TYPE1 + name, b"\x61\xb3\xa3\xa0") == "\u03b1\u2265\u2264\u20ac"

    @pytest.mark.parametrize("name", [b"ZapfDingbats", b"ITCZapfDingbats", b"ZapfDingbatsITC"])
    def test_names_of_dingbats(self, name):
        assert _signs(_TYPE1 + name, b"\x34\x38\xd5") == "\u2714\u2718\u2192"

    def test_a_truetype_font_that_is_not_in_the_file(self):
        assert _signs(_TYPE1.replace(b"Type1", b"TrueType") + b"SymbolMT", b"\x61\xb3") == "\u03b1\u2265"

    def test_a_truetype_font_with_its_program_is_read_as_before(self):
        """Its codes are those of the program."""
        font = b"/Subtype/TrueType/BaseFont/SymbolMT/FirstChar 65/LastChar 66/Widths[600 600]/FontDescriptor 7 0 R"

        assert _signs(font, b"AB", b"<</Type/FontDescriptor/FontName/SymbolMT/Flags 32/FontFile2 8 0 R>>", b"<</Length 0>>stream\n\nendstream") == "AB"


class TestTheEncodingOfTheFile:
    def test_an_encoding_of_letters_is_passed_over(self):
        """The font has no letters: pdfium draws the same signs."""
        assert _signs(_TYPE1 + b"Symbol/Encoding/WinAnsiEncoding", b"ab") == "\u03b1\u03b2"
        assert _signs(_TYPE1 + b"Symbol/Encoding<</BaseEncoding/WinAnsiEncoding/Differences[97/beta]>>", b"ab") == "\u03b2\u03b2"
        assert _signs(_TYPE1 + b"ZapfDingbats/Encoding/StandardEncoding", b"48") == "\u2714\u2718"

    @pytest.mark.parametrize("program", [b"FontFile", b"FontFile2", b"FontFile3"])
    def test_an_encoding_of_a_font_in_the_file_goes_first(self, program):
        descriptor = b"<</Type/FontDescriptor/FontName/ABCDEF+Symbol/Flags 4/" + program + b" 8 0 R>>"
        empty = b"<</Length 0/Length1 0>>stream\n\nendstream"

        assert _signs(_TYPE1 + b"ABCDEF+Symbol/FontDescriptor 7 0 R/Encoding/WinAnsiEncoding", b"ab", descriptor, empty) == "ab"
        named = b"ABCDEF+ZapfDingbats/FontDescriptor 7 0 R/Encoding<</BaseEncoding/WinAnsiEncoding/Differences[65/a20]>>"
        assert _signs(_TYPE1 + named, b"AB", descriptor, empty) == "\u2714B"
        assert _signs(_TYPE1 + b"ABCDEF+Symbol/FontDescriptor 7 0 R/Encoding<</Differences[65/emptyset]>>", b"Ab", descriptor, empty) == "\u2205\u03b2"

    def test_names_of_single_codes_go_first(self):
        """The codes they do not name are those of the font."""
        assert _signs(_TYPE1 + b"Symbol/Encoding<</Differences[97/emptyset 99/nothing]>>", b"abc") == "\u2205\u03b2\u03c7"

    def test_names_of_dingbats_at_other_codes(self):
        """A form of the tax office lists the whole font at codes of its own: its bullets were lost and a letter stood for a code that
        draws nothing."""
        font = _TYPE1 + b"ZapfDingbats/Encoding<</Differences[65/.notdef 129/a71/a20]>>"

        assert _signs(font, b"\x81A\x82") == "\u25cf\u2714"

    def test_a_program_that_says_its_codes_goes_first(self):
        program = b"%!PS-AdobeFont-1.0: Symbol\n/Encoding 256 array\ndup 97 /beta put\nreadonly def\ncurrentfile eexec\n"
        font = _TYPE1 + b"ABCDEF+Symbol/FontDescriptor 7 0 R"
        descriptor = b"<</Type/FontDescriptor/FontName/ABCDEF+Symbol/Flags 4/FontFile 8 0 R>>"

        assert _signs(font, b"a", descriptor, b"<</Length %d/Length1 %d>>stream\n%s\nendstream" % (len(program), len(program), program)) == "\u03b2"

    def test_other_fonts_are_read_as_before(self):
        assert _signs(_TYPE1 + b"Times-Roman", b"ab4") == "ab4"
        assert _signs(_TYPE1 + b"SymbolistSans", b"ab4") == "ab4"

    def test_the_table_of_the_file_goes_first(self):
        table = b"/CIDInit /ProcSet findresource begin begincmap 1 begincodespacerange <00> <FF> endcodespacerange 1 beginbfchar <61> <0041> endbfchar endcmap"

        assert _signs(_TYPE1 + b"Symbol/ToUnicode 7 0 R", b"ab", b"<</Length %d>>stream\n%s\nendstream" % (len(table), table)) == "A\u03b2"

    @pytest.mark.parametrize("encoding", [b"<</Differences 7>>", b"<</Differences[(a) null 97 98.5/alpha/#ff/beta]>>", b"<<>>"])
    def test_broken_encodings_do_not_fail(self, encoding):
        assert _signs(_TYPE1 + b"Symbol/Encoding" + encoding, b"ab") == "\u03b1\u03b2"
        # (a page pdfminer fails on is read by pdfium, which has the signs too)
        assert [char["text"] for char in _chars(_TYPE1 + b"Symbol/Encoding" + encoding, b"ab")[-2:]] == ["\u03b1", "\u03b2"]

    def test_a_name_written_as_a_string_does_not_fail(self):
        assert [char["text"] for char in _chars(_TYPE1[:-len(b"/BaseFont/")] + b"/BaseFont(Symbol)", b"ab")[-2:]] == ["a", "b"]


def _page(content: bytes, annotation: bytes = b"", *more: bytes) -> str:
    """The text of a page with Helvetica as `H`, Symbol as `S` and ZapfDingbats as `Z`; `more` objects from number 8."""
    objects = [b"<</Type/Catalog/Pages 2 0 R/AcroForm<</Fields[%s]>>>>" % annotation, b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
               b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 600 800]/Contents 4 0 R/Annots[%s]/Resources<</Font<</H 5 0 R/S 6 0 R/Z 7 0 R>>>>>>"
               % annotation, b"<</Length %d>>stream\n%s\nendstream" % (len(content), content),
               *(b"<</Type/Font/Subtype/Type1/BaseFont/%s>>" % name for name in (b"Helvetica", b"Symbol", b"ZapfDingbats")), *more]
    data, places = b"%PDF-1.4\n", []
    for number, body in enumerate(objects, 1):
        places.append(len(data))
        data += b"%d 0 obj\n%s\nendobj\n" % (number, body)
    table = b"".join(b"%010d 00000 n \n" % place for place in places)
    return convert(data + b"xref\n0 %d\n0000000000 65535 f \n%strailer<</Size %d/Root 1 0 R>>\nstartxref\n%d\n%%%%EOF" % (
        len(objects) + 1, table, len(objects) + 1, len(data)), "a.pdf").sections[0].text


def _text(x: int, y: int, font: bytes, text: bytes) -> bytes:
    return b"BT /%s 11 Tf %d %d Td (%s) Tj ET\n" % (font, x, y, text)


class TestListsWithTheirMarkInSymbol:
    def test_a_dash(self):
        """A privacy notice from the web: its dashes are code 2D of Symbol, a minus, which begins no item."""
        lines = [b"First point of the notice", b"Second point of the notice", b"Third point of the notice"]
        content = _text(72, 740, b"H", b"The notice says:") + b"".join(
            _text(72, 720 - 16 * place, b"S", b"-") + _text(90, 720 - 16 * place, b"H", line) for place, line in enumerate(lines))

        text = _page(content)

        assert [line for line in text.split("\n") if line] == ["The notice says:", *(f"- {line.decode()}" for line in lines)]

    def test_an_asterisk(self):
        assert "* First point" in _page(_text(72, 740, b"S", b"*") + _text(80, 740, b"H", b"First point"))

    def test_a_minus_of_a_number_or_a_formula_stays(self):
        text = _page(_text(72, 740, b"S", b"-5 \xb0") + _text(72, 700, b"H", b"a") + _text(80, 700, b"S", b"- b"))

        assert "\u22125 \xb0" in text
        assert "a \u2212 \u03b2" in text


class TestAFieldTickedWithALetter:
    @pytest.mark.parametrize(("value", "sign"), [(b"4", "\u2714"), (b"l", "\u25cf")])
    def test_the_sign_stands_in_its_place(self, value, sign):
        drawn = b"/Tx BMC q BT /Z 10 Tf 2 2 Td (%s) Tj ET Q EMC" % value
        text = _page(_text(72, 702, b"H", b"Accepted:") + _text(72, 680, b"H", b"Another line"), b"8 0 R",
                     b"<</Type/Annot/Subtype/Widget/FT/Tx/T(a)/F 4/Rect[130 700 150 712]/V(%s)/DA(/Z 10 Tf)/AP<</N 9 0 R>>>>" % value,
                     b"<</Type/XObject/Subtype/Form/BBox[0 0 20 12]/Resources<</Font<</Z 7 0 R>>>>/Length %d>>stream\n%s\nendstream"
                     % (len(drawn), drawn))

        assert text.index("Accepted:") < text.index(sign) < text.index("Another line")
        assert "a:" not in text

    def test_a_value_in_letters_stays(self):
        assert as_drawn("4", {"Helvetica"}) == as_drawn("4", {"ZapfDingbats", "Helvetica"}) == as_drawn("4", set()) == "4"


@pytest.mark.parametrize("name", [b"uarrow", b"unicode", b"uni12zz", b"u110000"])
@pytest.mark.parametrize("font", [b"Symbol", b"ZapfDingbats"])
def test_a_name_that_only_looks_like_a_code(font, name):
    """pdfminer reads such a name as a number and fails; the whole page lost its headings and tables."""
    result = convert(_pdf(b"/Subtype/Type1/BaseFont/%s/Encoding<</Differences[65/%s]>>" % (font, name), b"ABC"), "a.pdf")

    assert not [warning for warning in result.warnings if "Structure analysis" in warning]


def test_the_tables():
    """Both were compared with what pdfium reads for each code; of Unicode's two forms of a letter the Greek one is taken."""
    assert len(ZAPF_DINGBATS) == 202 and len(ZAPF_DINGBATS_NAMED) == 201
    assert [ZAPF_DINGBATS[code] for code in (0x21, 0x34, 0x48, 0x6C, 0x8D, 0xAC, 0xC0, 0xD4, 0xD5, 0xFE)] == list(
        "\u2701\u2714\u2605\u25cf\u2775\u2460\u2780\u2794\u2192\u27be")
    assert [ZAPF_DINGBATS_NAMED[name] for name in ("a1", "a20", "a71", "a120", "a191")] == list("\u2701\u2714\u25cf\u2460\u27be")
    assert SYMBOL[0xB3] == "\u2265"


def test_the_widths():
    """Those of Adobe, which reportlab has by the names of the glyphs: pdfminer gave a sign the width of another, or none."""
    from reportlab.pdfbase import _fontdata_widths_symbol, _fontdata_widths_zapfdingbats

    dingbats = {ZAPF_DINGBATS_NAMED.get(name, " "): width for name, width in _fontdata_widths_zapfdingbats.widths.items()}
    assert {sign: _WIDTHS["ZapfDingbats"].get(sign) for sign in dingbats} == dingbats
    by_code = {code: _fontdata_widths_symbol.widths[name] for code, name in enumerate(_symbol_names()) if name}
    # Of the two forms of a sign that is one character (with serifs and without) the widths are those of the second
    by_code |= {0xD2: by_code[0xE2], 0xD3: by_code[0xE3], 0xD4: by_code[0xE4]}
    assert {code: _WIDTHS["Symbol"].get({**SYMBOL, 0xA0: "\u20ac"}[code]) for code in by_code} == by_code


def _symbol_names() -> tuple:
    from reportlab.pdfbase import _fontdata_enc_symbol

    return _fontdata_enc_symbol.SymbolEncoding


def test_signs_take_their_place_on_the_line():
    """Without a width a sign and the word after it were as far apart as two columns."""
    check, cross = _chars(b"/Subtype/Type1/BaseFont/ZapfDingbats", b"\x34\x38")[-2:]

    assert round(check["width"], 2) == round(0.846 * 11, 2) and cross["x0"] == pytest.approx(check["x1"])
