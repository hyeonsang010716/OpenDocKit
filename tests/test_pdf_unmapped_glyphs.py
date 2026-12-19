"""Pages whose fonts give no Unicode for what they draw (`_pdf_unmapped`).

pdfminer writes such a glyph as '(cid:21)' and it is left out of the text. A German press release came out as four links
without words, a Japanese table of 29 pages as empty headings and tables, and the one warning was that of a paper lacking
two signs of a formula: 'some characters may be missing', without a page."""

import pytest

from opendockit import ConvertOptions, convert
from tests.test_image import FakeDescriber, described
from tests.test_pdf import _raw_pdf


_NO_MARKERS = ConvertOptions(page_markers=False)
_LOST = "have lost much of their text because their fonts give no Unicode for it"


def _pdf(*pages: bytes, annotations: bytes = b"") -> bytes:
    """Pages that write with /F1, a font that is read, and /F2, one cut down to glyph numbers (Identity-H, no /ToUnicode)."""
    objects = {1: b"<< /Type /Catalog /Pages 2 0 R >>",
               2: b"<< /Type /Pages /Kids [%s] /Count %d >>" % (b" ".join(b"%d 0 R" % (10 + 2 * n) for n in range(len(pages))),
                                                                len(pages)),
               3: b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
               4: b"<< /Type /Font /Subtype /Type0 /BaseFont /ABCDEF+Cut /Encoding /Identity-H /DescendantFonts [5 0 R] >>",
               5: b"<< /Type /Font /Subtype /CIDFontType2 /BaseFont /ABCDEF+Cut /DW 600 /FontDescriptor 6 0 R"
                  b" /CIDSystemInfo << /Registry (Adobe) /Ordering (Identity) /Supplement 0 >> >>",
               6: b"<< /Type /FontDescriptor /FontName /ABCDEF+Cut /Flags 4 /Ascent 800 /Descent -200 >>"}
    for number, content in enumerate(pages):
        objects[10 + 2 * number] = (
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents %d 0 R /Annots [%s]"
            b" /Resources << /Font << /F1 3 0 R /F2 4 0 R >> >> >>" % (11 + 2 * number, annotations))
        objects[11 + 2 * number] = b"<< /Length %d >>\nstream\n%s\nendstream" % (len(content), content)
    return _raw_pdf(objects)


def _read(text: bytes, x: int, y: int, size: int = 11) -> bytes:
    return b" BT /F1 %d Tf %d %d Td (%s) Tj ET" % (size, x, y, text)


def _cut(text: str, x: int, y: int, size: int = 11) -> bytes:
    """Text in the font of glyph numbers: each letter by its number in Arial, 29 below its code."""
    return b" BT /F2 %d Tf %d %d Td <%s> Tj ET" % (size, x, y, "".join(f"{ord(letter) - 29:04X}" for letter in text).encode())


_BODY = [b"The report of the year was read to the members.", b"Its figures stand in the table on the next page.",
         b"They were approved without a vote against them."]
_READ_PAGE = b"".join(_read(line, 72, 700 - 14 * n) for n, line in enumerate(_BODY))
_CUT_PAGE = (_cut("Annual report", 72, 760, 20)
             + b"".join(_cut(line.decode(), 72, 700 - 14 * n) for n, line in enumerate(_BODY)))
_RULES = (b" ".join(b"%d 500 m %d 580 l S" % (x, x) for x in (72, 222, 372)) + b" "
          + b" ".join(b"72 %d m 372 %d l S" % (y, y) for y in (500, 540, 580)))
_CELLS = (("Item", 80, 555), ("Amount", 230, 555), ("Membership", 80, 515), ("1,200", 230, 515))


class TestPageThatLostItsText:
    def test_the_page_is_handed_over_as_a_picture_and_named(self):
        result = convert(_pdf(_READ_PAGE, _CUT_PAGE, _READ_PAGE), "a.pdf")

        assert [(image.kind.name, image.section_index) for image in result.images] == [("PAGE", 2)]
        assert result.warning_codes == ["pages_as_images", "characters_missing", "needs_ocr"]
        assert f"1 PDF page(s) (2) {_LOST}, so each whole page was handed over as an image." in result.warnings
        assert [detail.pages for detail in result.warning_details] == [(2,)] * 3

    def test_the_other_pages_read_as_they_would_alone(self):
        result = convert(_pdf(_READ_PAGE, _CUT_PAGE, _READ_PAGE), "a.pdf", _NO_MARKERS)

        assert result.sections[0].text.strip() == result.sections[2].text.strip() == convert(
            _pdf(_READ_PAGE), "a.pdf", _NO_MARKERS).text

    def test_a_model_reads_the_picture(self):
        result = described(_pdf(_CUT_PAGE), "a.pdf", FakeDescriber(answers={1: "# Annual report"}), page_markers=False)

        assert result.text == "<!-- Text read from image -->\n# Annual report"
        assert result.warning_codes == ["pages_as_images", "characters_missing"]   # nobody has to read it any more

    def test_headings_without_words_and_tables_without_values_are_not_written(self):
        page = _CUT_PAGE + b" " + _RULES + b"".join(_cut(*cell) for cell in _CELLS)

        result = convert(_pdf(page), "a.pdf", _NO_MARKERS)

        assert result.text == "" and result.is_empty

    def test_what_is_read_on_the_page_stays(self):
        page = _CUT_PAGE + _read(b"Total 1,200", 72, 600) + _read(b"<draft>", 72, 450) + _cut("of May", 120, 450) + b" " + _RULES + b"".join(
            _cut(*cell) if x == 80 else _read(cell[0].encode(), *cell[1:]) for cell in _CELLS for x in (cell[1],))

        text = convert(_pdf(page), "a.pdf", _NO_MARKERS).text

        assert "Total 1,200" in text and "draft" in text and "| | Amount |\n| --- | --- |\n| | 1,200 |" in text
        assert "#" not in text

    @pytest.mark.parametrize(("first", "second"), [(b"<0.05>", b""), (b"< 5 %", b"3 >"), (b"---", b"-----")])
    def test_a_value_that_looks_like_markup_stays(self, first, second):
        page = (_CUT_PAGE + b" " + _RULES + _cut("Item", 80, 555) + _cut("Amount", 80, 515)
                + _read(first, 230, 555) + _read(second, 230, 515))

        text = convert(_pdf(page), "a.pdf", _NO_MARKERS).text

        assert first.decode() in text.replace("\\", "") and second.decode() in text.replace("\\", "")

    def test_a_link_without_words_keeps_its_address(self):
        link = (b"<< /Type /Annot /Subtype /Link /Rect [70 695 400 712] /A << /S /URI /URI (https://example.com/report) >> >>")

        assert "(https://example.com/report)" in convert(_pdf(_CUT_PAGE, annotations=link), "a.pdf", _NO_MARKERS).text

    @pytest.mark.parametrize("options", [{"extract_images": False}, {"max_images": 0}], ids=["no-pictures", "past-the-budget"])
    def test_a_page_no_picture_was_made_of_needs_ocr(self, options):
        result = convert(_pdf(_READ_PAGE, _CUT_PAGE), "a.pdf", ConvertOptions(**options))

        assert not result.images
        assert f"1 PDF page(s) (2) {_LOST}: they need OCR." in result.warnings
        assert "needs_ocr" in result.warning_codes and "pages_as_images" not in result.warning_codes

    def test_a_table_that_is_not_written_does_not_count_against_the_limit(self):
        """The bars of the empty table were counted while the page was read: a text of exactly the limit was cut."""
        page = _CUT_PAGE + b" " + _RULES + b"".join(_cut(*cell) for cell in _CELLS) + _read(b"Total", 72, 450)
        data = _pdf(page)
        whole = convert(data, "a.pdf", _NO_MARKERS)

        result = convert(data, "a.pdf", ConvertOptions(page_markers=False, max_chars=len(whole.text)))

        assert whole.text == "Total" and not result.exceeded and result.text == "Total"


class TestPageThatLacksAFewCharacters:
    def _unpictured(self, page: bytes):
        result = convert(_pdf(_READ_PAGE, page), "a.pdf", _NO_MARKERS)
        assert not result.images and result.warning_codes == ["characters_missing"]
        assert result.warning_details[0].pages == (2,)
        return result

    def test_the_warning_says_how_many_and_where(self):
        result = self._unpictured(_READ_PAGE + _cut("x=y", 72, 600))

        assert result.warnings == ["3 character(s) on 1 PDF page(s) (2) could not be read because their font gives no Unicode "
                                   "for them."]

    def test_a_merged_value_is_counted_once(self):
        """It is written on every row it covers."""
        rules = (b" 72 500 m 72 580 l S 222 500 m 222 580 l S 372 500 m 372 580 l S 72 500 m 372 500 l S 72 580 m 372 580 l S"
                 b" 222 540 m 372 540 l S")
        page = _READ_PAGE + rules + _cut("x=y", 80, 535) + _read(b"Rent", 230, 555) + _read(b"Wages", 230, 515)

        assert self._unpictured(page).warnings[0].startswith("3 character(s)")

    def test_a_share_below_the_bound_is_no_lost_page(self):
        """The labels of a chart under a page of text: 29 of 144 glyphs."""
        self._unpictured(_READ_PAGE + _cut("Cost of membership by the year", 72, 600))

    def test_signs_on_a_page_of_few_words_are_no_lost_text(self):
        self._unpictured(_read(b"Agenda", 72, 700) + _cut("abcdefghijklmno", 72, 600))

    def test_a_run_of_one_glyph_counts_once(self):
        """Dots leading to the page numbers of a table of contents, or a border drawn with a sign, are no text."""
        page = b"".join(_read(line, 72, 700 - 20 * n) + _cut("." * 60, 330, 700 - 20 * n, 6) for n, line in enumerate(_BODY))

        assert "180 character(s)" in self._unpictured(page).warnings[0]

    def test_a_document_read_whole_has_no_warning(self):
        assert convert(_pdf(_READ_PAGE), "a.pdf").warnings == []


class TestFootnotesOfTheOtherPages:
    """The lines of unmapped glyphs that a page does not write in its body (a slanted stamp, a running header) hide no mark
    of a note. The page was held back from the linking of notes for being handed over, and the next page with it."""

    _NOTES = (b"".join(_read(b"The body of the second page goes on line after line here.", 72, 700 - 14 * n) for n in range(12))
              + b" BT /F1 11 Tf 72 520 Td (The debt ratio rose to 135) Tj /F1 6.6 Tf 3.85 Ts (1) Tj /F1 11 Tf 0 Ts"
                b" (% in the first half.) Tj ET 72 160 144 0.5 re f"
                b" BT /F1 5.4 Tf 72 148 Td 3.15 Ts (1) Tj /F1 9 Tf 0 Ts ( Debt is stated without its interest.) Tj ET")

    def test_a_stamp_of_such_glyphs_on_the_page_before(self):
        stamp = b" BT /F2 16 Tf 0.8 0.6 -0.6 0.8 100 250 Tm <%s> Tj ET" % "".join(
            f"{ord(letter) - 29:04X}" for letter in "Confidential copy for the members").encode()
        data = _pdf(_read(b"Agenda of the day", 72, 700) + stamp, self._NOTES)

        pictured, plain = (convert(data, "a.pdf", ConvertOptions(extract_images=images)) for images in (True, False))

        assert [image.kind.name for image in pictured.images] == ["PAGE"]
        assert "[^1]: Debt is stated" in pictured.sections[1].text
        assert pictured.sections[1].text == plain.sections[1].text
