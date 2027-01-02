"""Cambria Math, the font of Word's formulas, in files that say wrong what its glyphs are (`_pdf_cambria`)."""
from types import SimpleNamespace

from pdfminer.cmapdb import CMap, FileUnicodeMap
import pytest

from opendockit import ConvertOptions, convert
from opendockit.extractors._pdf_cambria import _BY_GLYPH, _characters_of_cambria
from opendockit.extractors._pdf_pdfminer import _with_the_characters_of_cambria
from tests.test_pdf import _raw_pdf


_LETTERS = {"B": 0x0724, "a": 0x073D, "n": 0x074A, "k": 0x0747}  # the italic ones
_C = "\U0001d436"


def _italic(text: str) -> str:
    return "".join(chr(0x1D434 + ord(letter) - ord("A") - (6 if letter.islower() else 0)) for letter in text)


def _pdf(said: dict[int, str], shown: list[tuple[list[int], str | None]], font: bytes = b"ABCDEF+CambriaMath", numbered_anew: bool = False) -> bytes:
    """A line of glyphs by their numbers, in pieces that may say what they stand for; `said` is what the font says each glyph is."""
    def utf16(text: str) -> bytes:
        return text.encode("utf-16-be").hex().upper().encode()

    content = b"BT /F1 11 Tf 72 700 Td\n"
    for numbers, actual in shown:
        show = b"<%s> Tj\n" % b"".join(b"%04X" % number for number in numbers)
        content += show if actual is None else b"/Span << /ActualText <FEFF%s> >> BDC\n%sEMC\n" % (utf16(actual), show)
    content += b"ET"
    cmap = (b"/CIDInit /ProcSet findresource begin 12 dict begin begincmap /CMapName /T def 1 begincodespacerange <0000> <FFFF> "
            b"endcodespacerange %d beginbfchar %s endbfchar endcmap CMapName currentdict /CMap defineresource pop end end"
            % (len(said), b" ".join(b"<%04X> <%s>" % (number, utf16(text)) for number, text in said.items())))

    def stream(data: bytes) -> bytes:
        return b"<< /Length %d >>\nstream\n%s\nendstream" % (len(data), data)

    return _raw_pdf({
        1: b"<< /Type /Catalog /Pages 2 0 R >>", 2: b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        3: b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
        4: stream(content), 5: b"<< /Type /Font /Subtype /Type0 /BaseFont /%s /Encoding /Identity-H /ToUnicode 6 0 R /DescendantFonts [<< "
                               b"/Type /Font /Subtype /CIDFontType2 /BaseFont /%s /CIDSystemInfo << /Registry (Adobe) /Ordering (Identity) "
                               b"/Supplement 0 >> /DW 550 /CIDToGIDMap %s /FontDescriptor << /Type /FontDescriptor /FontName /%s /Flags 4 "
                               b"/FontBBox [0 -200 1000 800] /ItalicAngle 0 /Ascent 800 /Descent -200 /CapHeight 700 /StemV 80 >> >>] >>"
                               % (font, font, b"7 0 R" if numbered_anew else b"/Identity", font),
        6: stream(cmap), 7: stream(b"\0" * 8)})


def _text(*args, **options) -> str:
    return convert(_pdf(*args, **options), "a.pdf", ConvertOptions(page_markers=False)).text.strip()


_BANK = [_LETTERS[letter] for letter in "Bank"]
_AS_FIRST = dict.fromkeys(_BANK, _italic("B") * 2)  # as Adobe's library says the letters of a word


class TestCambriaMath:
    def test_the_letters_of_a_word_said_as_its_first_one(self):
        assert _text(_AS_FIRST, [(_BANK, None)]) == _italic("Bank")

    @pytest.mark.parametrize("times", [2, 4])
    def test_a_letter_said_again_and_again(self, times):
        assert _text({0x0725: _C * times}, [([0x0725], None)]) == _C

    def test_large_signs_said_to_be_nothing_known(self):
        said = {0x0DCD: "\ufffd", 0x0D6B: "\ufffd", 0x0725: _C, 0x0D6F: "\ufffd"}

        assert _characters_of_cambria(said) == {0x0DCD: "\u2211", 0x0D6B: "(", 0x0725: _C, 0x0D6F: ")"}

    def test_numbers_of_glyphs_said_as_characters(self):
        said = {number: chr(number) for number in (0x0725, 0x073D, 0x0DCD, 0x0B35)}

        assert _characters_of_cambria(said) == {0x0725: _C, 0x073D: _italic("a"), 0x0DCD: "\u2211", 0x0B35: "1"}

    def test_a_font_that_says_it_right_is_believed(self):
        said = {0x0725: _italic("X"), 0x0DCD: "S", 0x0531: "\u0531", 0x0533: "\u0533"}

        assert _characters_of_cambria(said) == said

    def test_a_font_numbered_by_the_codes_of_its_characters_is_believed(self):
        said = {number: chr(number) for number in (0x03B9, 0x03BB, 0x03BE, 0x03BF, 0x0725)}

        assert _characters_of_cambria(said) == said

    def test_the_name_may_have_a_space(self):
        assert _text(_AS_FIRST, [(_BANK, None)], font=b"Cambria#20Math") == _italic("Bank")

    def test_numbers_an_encoding_gives_are_not_those_of_the_glyphs(self):
        font = SimpleNamespace(basefont="CambriaMath", cmap=CMap(), unicode_map=FileUnicodeMap())
        font.unicode_map.cid2unichr = said = dict(_AS_FIRST)
        _with_the_characters_of_cambria(font, {})

        assert font.unicode_map.cid2unichr is said

    def test_glyphs_numbered_anew_keep_what_is_said(self):
        said = dict.fromkeys((1, 2, 3, 4), _C * 2) | {0x0725: "x"}

        assert _characters_of_cambria(said) == said
        assert _text({1: _italic("B") * 2, 2: _italic("a") * 2}, [([1, 2], None)]) == _italic("Ba")

    @pytest.mark.parametrize("other", [{"font": b"ABCDEF+LatinModernMath"}, {"numbered_anew": True}])
    def test_other_fonts_only_say_their_letters_once(self, other):
        assert _text(_AS_FIRST, [(_BANK, None)], **other) == _italic("BBBB")

    def test_the_table(self):
        assert [_BY_GLYPH[number] for number in (0x0744, 0x07DA, 0x0B34, 0x0D46)] == ["\u210e", "\U0001d6fd", "0", "\u2212"]


class TestTheTextOfASequence:
    def test_one_letter_again_and_again_is_not_taken(self):
        assert _text(_AS_FIRST, [(_BANK[:1], None), (_BANK[1:3], _italic("B") * 4), (_BANK[3:], None)]) == _italic("Bank")

    def test_nor_what_is_nothing_known(self):
        assert _text({0x0725: _C}, [([0x0725], "\ufffd")]) == _C

    def test_another_text_is(self):
        assert _text({0x0725: _C}, [([0x0725], "x")]) == "x"
