"""The values of a filled PDF form are read where the page shows them, and stay in the list at its end where that is not sure."""

from PIL import Image
import pytest
from reportlab.lib.utils import ImageReader

from opendockit import convert
from opendockit.extractors import _pdf_form_drawing
from tests.test_pdf import _convert_within, _korean_pdf, _raw_pdf


_FONT = b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"


def _shown(text: bytes, *, box: bytes = b"0 0 200 20", more: bytes = b"", place: bytes = b"11 Tf 2 6 Td") -> bytes:
    """The appearance of a field that draws `text`."""
    content = b"/Tx BMC BT /F1 %s (%s) Tj ET EMC" % (place, text)
    return (b"<< /Type /XObject /Subtype /Form /BBox [%s] /Resources << /Font << /F1 9 0 R >> %s >> /Length %d >>\nstream\n%s\nendstream"
            % (box, more, len(content), content))


def _form(printed: bytes, *fields: tuple[bytes, bytes, bytes], page: bytes = b"", catalog: bytes = b"") -> bytes:
    """A page that prints `printed` (operators) with text fields of `(rectangle, entries, appearance)`."""
    objects = {1: b"<< /Type /Catalog /Pages 2 0 R /AcroForm << /Fields [] %s >> >>" % catalog,
               2: b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
               4: b"<< /Length %d >>\nstream\n%s\nendstream" % (len(printed), printed), 9: _FONT}
    numbers = []
    for index, (rectangle, entries, appearance) in enumerate(fields):
        number = 10 + 2 * index
        numbers.append(b"%d 0 R" % number)
        objects[number] = (b"<< /Type /Annot /Subtype /Widget /FT /Tx /Rect [%s] %s /AP << /N %d 0 R >> >>"
                           % (rectangle, entries, number + 1))
        objects[number + 1] = appearance
    objects[3] = (b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] %s /Contents 4 0 R /Resources << /Font << /F1 9 0 R >> >>"
                  b" /Annots [%s] >>" % (page, b" ".join(numbers)))
    return _raw_pdf(objects)


def _text(data: bytes) -> str:
    return convert(data, "a.pdf").sections[0].text


def _flat(data: bytes) -> str:
    return " ".join(_text(data).split())


_LABEL = b"BT /F1 11 Tf 50 706 Td (Applicant:) Tj ET BT /F1 11 Tf 50 600 Td (A line of the body of the form.) Tj ET"
_BOX = b"104 700 304 720"
_NAMED = b"/T (field_1) /V (Hong Gildong)"


class TestValuesInPlace:
    def test_values_fill_the_cells_of_their_table(self):
        """A schedule of 12 months came out empty, with 96 lines `MARZEC: 7` under it."""
        def draw(pdf, index):
            for row, month in enumerate(("Month", "January", "February")):
                pdf.drawString(75, 706 - row * 24, month)
                for column, kind in enumerate(("Paper", "Glass")):
                    if not row:
                        pdf.drawString(205 + column * 100, 706, kind)
                    else:
                        pdf.acroForm.textfield(name=f"f{row}{column}", value=f"{row}{column},1{column}", x=202 + column * 100,
                                               y=701 - row * 24, width=96, height=18, fontName="Helvetica", fontSize=10, borderWidth=0)
            for x in (70, 200, 300, 400):
                pdf.line(x, 652, x, 724)
            for y in (652, 676, 700, 724):
                pdf.line(70, y, 400, y)

        assert _text(_korean_pdf(draw)) == ("| Month | Paper | Glass |\n| --- | --- | --- |\n"
                                            "| January | 10,10 | 11,11 |\n| February | 20,10 | 21,11 |")

    def test_a_value_stands_after_the_text_printed_before_it(self):
        assert _flat(_form(_LABEL, (_BOX, _NAMED, _shown(b"Hong Gildong")))) == (
            "Applicant: Hong Gildong A line of the body of the form.")

    def test_a_label_just_above_the_value_names_it(self):
        data = _form(b"BT /F1 9 Tf 106 722 Td (Applicant) Tj ET", (_BOX, _NAMED, _shown(b"Hong Gildong")))

        assert _flat(data) == "Applicant Hong Gildong"

    @pytest.mark.parametrize("printed", [
        b"BT /F1 11 Tf 50 600 Td (A line of the body of the form.) Tj ET",
        b"BT /F1 11 Tf 400 706 Td (Page 1) Tj ET",
        b"BT /F1 11 Tf 120 760 Td (A title far above) Tj ET",
    ])
    def test_a_value_the_page_prints_no_label_for_keeps_its_name(self, printed):
        assert _text(_form(printed, (_BOX, _NAMED, _shown(b"Hong Gildong")))).endswith("\n\nfield_1: Hong Gildong")

    @pytest.mark.parametrize("page", [b"/MediaBox [-40 100 555 942]", b"/CropBox [10 10 580 830]"])
    def test_on_a_turned_or_shifted_page(self, page):
        text = _text(_form(_LABEL, (_BOX, _NAMED, _shown(b"Hong Gildong")), page=page))

        assert text.count("Hong Gildong") == 1 and "field_1" not in text

    @pytest.mark.parametrize("turn", [90, 180, 270])
    def test_on_a_page_shown_turned(self, turn):
        """Its text runs down or up the page as it is shown, or upside down, and is read as before with the value once."""
        assert _text(_form(_LABEL, (_BOX, _NAMED, _shown(b"Hong Gildong")), page=b"/Rotate %d" % turn)).count("Hong Gildong") == 1

    def test_an_appearance_is_stretched_onto_its_field(self):
        """The box of the appearance is laid on the rectangle of the field, wherever its own origin is."""
        content = b"BT /F1 22 Tf 104 12 Td (Hong Gildong) Tj ET"
        appearance = (b"<< /Type /XObject /Subtype /Form /BBox [100 0 500 40] /Resources << /Font << /F1 9 0 R >> >> /Length %d >>\n"
                      b"stream\n%s\nendstream" % (len(content), content))

        assert _flat(_form(_LABEL, (_BOX, _NAMED, appearance))).startswith("Applicant: Hong Gildong A line")


class TestValuesThatStayInTheList:
    """No value may be lost, and none written twice."""

    @pytest.mark.parametrize("entries, appearance", [
        (_NAMED, _shown(b"Hong")),                                    # shows a part of it
        (_NAMED, _shown(b"HONG GILDONG")),                            # shows it another way
        (_NAMED, _shown(b"Hong Gildong", place=b"11 Tf 190 6 Td")),   # runs out of its box
        (_NAMED, _shown(b"Hong Gildong", place=b"1 Tf 2 6 Td")),      # too small to be seen: removed as hidden text
        (_NAMED, _shown(b"Hong Gildong", place=b"11 Tf 0 1 -1 0 60 2 Tm")),   # written up the page
        (_NAMED, _shown(b"Hong Gildong", place=b"11 Tf -1 0 0 -1 90 12 Tm")),   # upside down
        (_NAMED, b"<< /Type /XObject /Subtype /Form /Length 0 >>\nstream\n\nendstream"),
        (_NAMED, b"<< /Type /XObject /Subtype /Form /BBox [0 0 0 0] /Length 0 >>\nstream\n\nendstream"),
        (_NAMED, b"null"),
        (_NAMED + b" /Ff 16777216", _shown(b"Hong Gildong")),         # a cell for each character (comb)
    ])
    def test_a_field_that_does_not_draw_its_value(self, entries, appearance):
        text = _text(_form(_LABEL, (_BOX, entries, appearance)))

        assert text == "Applicant:\n\nA line of the body of the form.\n\nfield_1: Hong Gildong"

    def test_a_value_over_printed_text(self):
        printed = _LABEL + b" BT /F1 11 Tf 108 706 Td (dd/mm/yyyy) Tj ET"
        text = _text(_form(printed, (_BOX, _NAMED, _shown(b"Hong Gildong"))))

        assert "dd/mm/yyyy" in text and text.endswith("\n\nfield_1: Hong Gildong")

    def test_a_value_across_a_rule_of_a_table(self):
        """Its letters were parted among the two cells: `| Page 1 Qmkr | fh |`."""
        printed = _LABEL + b" 0.5 w 48 690 m 48 730 l S 130 690 m 130 730 l S 310 690 m 310 730 l S 48 690 m 310 690 l S 48 730 m 310 730 l S"
        text = _text(_form(printed, (_BOX, _NAMED, _shown(b"Hong Gildong"))))

        assert text.endswith("\n\nfield_1: Hong Gildong") and text.count("Gildong") == 1

    def test_two_fields_on_one_place(self):
        text = _flat(_form(_LABEL, (_BOX, _NAMED, _shown(b"Hong Gildong")),
                           (_BOX, b"/T (field_2) /V (Kim Minsu)", _shown(b"Kim Minsu"))))

        assert text == "Applicant: Hong Gildong A line of the body of the form. field_2: Kim Minsu"

    @pytest.mark.parametrize("entries", [b"/F 2", b"/Ff 8192"], ids=["hidden", "password"])
    def test_what_was_never_read_is_not_read_now(self, entries):
        assert "Gildong" not in _text(_form(_LABEL, (_BOX, _NAMED + b" " + entries, _shown(b"Hong Gildong"))))

    def test_a_scanned_page_stays_a_picture(self):
        """A scan is told by how little text it has: with its values as text, its picture was left out as a background."""
        def draw(pdf, index):
            pdf.drawImage(ImageReader(Image.effect_noise((600, 840), 60)), 0, 0, 595, 842)
            pdf.drawString(50, 706, "Name:")
            pdf.acroForm.textfield(name="n", value="Hong Gildong " * 9, x=85, y=700, width=490, height=20, fontName="Helvetica", fontSize=7)

        result = convert(_korean_pdf(draw), "a.pdf")

        assert len(result.images) == 1
        assert result.text.endswith("\n\nn: " + " ".join(["Hong Gildong"] * 9))

    @pytest.mark.parametrize("values", [["A-117", "B-118", "C-119", "D-120"], ["A-117"] * 4], ids=["of its page", "the same"])
    def test_a_value_in_a_header_the_pages_repeat(self, values):
        """`Case number:` stands on every page and is written once; the number beside it went with it."""
        def draw(pdf, index):
            pdf.drawString(70, 800, "Case number:")
            pdf.acroForm.textfield(name=f"case{index}", value=values[index], x=150, y=794, width=200, height=18, fontName="Helvetica",
                                   fontSize=10)
            for line in range(12):
                pdf.drawString(70, 740 - line * 20, f"Sentence {line} of part {index} says something else about matter {line * index + line}.")

        for section, value in zip(convert(_korean_pdf(draw, 4), "a.pdf").sections, values, strict=True):
            assert section.text.count(value) == 1


class TestWhatLiesUnderAValue:
    @pytest.mark.parametrize("printed", [b"BT /F1 11 Tf 111 706 Td (      ) Tj ET", b"BT /F1 11 Tf 104 705 Td (____________) Tj ET"],
                             ids=["blanks", "a line to write on"])
    def test_blanks_do_not_cut_its_words(self, printed):
        """`M arkt Triftern`: a form is printed with blanks where its values go."""
        text = _text(_form(_LABEL + b" " + printed, (_BOX, _NAMED, _shown(b"Hong Gildong"))))

        assert "Hong Gildong" in text and "field_1" not in text


class TestOtherPaths:
    def test_an_xfa_form_whose_values_stand_in_place_is_read(self):
        data = _form(_LABEL, (_BOX, _NAMED, _shown(b"Hong Gildong")), catalog=b"/XFA 8 0 R")

        result = convert(data, "a.pdf")

        assert " ".join(result.text.split()).endswith("Applicant: Hong Gildong A line of the body of the form.")
        assert result.warnings == []

    def test_a_page_read_with_pdfium_after_all_lists_its_values(self, monkeypatch):
        """pdfium does not draw the fields, so a value put into pdfminer's page was in neither text."""
        from opendockit.extractors import pdf as extractor

        read_page = extractor._read_page_from

        def unmeasured(*args, **kwargs):
            page = read_page(*args, **kwargs)
            page.unmeasured, page.lines = True, []
            return page

        monkeypatch.setattr(extractor, "_read_page_from", unmeasured)
        text = _text(_form(_LABEL, (_BOX, _NAMED, _shown(b"Hong Gildong"))))

        assert "A line of the body of the form." in text and text.endswith("field_1: Hong Gildong")


class TestBounds:
    def test_an_appearance_that_draws_itself(self):
        loop = _shown(b"Hong Gildong) Tj ET /X Do /X Do BT (", more=b"/XObject << /X 11 0 R >>")

        assert "Hong Gildong" in _convert_within(_form(_LABEL, (_BOX, _NAMED, loop)), 10).text

    def test_no_more_fields_than_the_bound_are_drawn(self, monkeypatch):
        monkeypatch.setattr(_pdf_form_drawing, "_MAX_DRAWN_FIELDS", 2)
        printed = b" ".join(b"BT /F1 11 Tf 50 %d Td (Row %d:) Tj ET" % (706 - 30 * row, row) for row in range(4))
        text = _text(_form(printed, *((b"120 %d 320 %d" % (700 - 30 * row, 720 - 30 * row), b"/T (f%d) /V (value %d)" % (row, row),
                                       _shown(b"value %d" % row)) for row in range(4))))

        assert "Row 1: value 1" in text and text.endswith("\n\nf2: value 2\nf3: value 3")

    @pytest.mark.parametrize("name, bound", [("_MAX_APPEARANCE_BYTES", 10), ("_MAX_PAGE_APPEARANCE_BYTES", 10), ("_MAX_VALUE_CHARS", 5),
                                             ("_MAX_OVERLAP_WORK", 1)])
    def test_past_a_bound_the_value_is_listed(self, monkeypatch, name, bound):
        monkeypatch.setattr(_pdf_form_drawing, name, bound)

        assert _text(_form(_LABEL, (_BOX, _NAMED, _shown(b"Hong Gildong")))).endswith("\n\nfield_1: Hong Gildong")
