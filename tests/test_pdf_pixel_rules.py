"""Rules drawn as pictures: dvips and Ghostscript stretch a mask of one pixel to the length of every rule of a page
(`_pdf_pdfminer._is_painted_pixel`)."""

from base64 import a85encode
from io import BytesIO
from types import SimpleNamespace
import zlib

from pdfminer.pdftypes import PDFStream
from pdfminer.psparser import LIT
import pdfplumber
import pytest

from opendockit import ConvertOptions, convert
from opendockit.extractors._pdf_pdfminer import _draws_a_rule, _is_painted_pixel, image_clips


_PLAIN = ConvertOptions(page_markers=False)
_LEFT, _TOP, _ROW = 100, 700, 20
_COLUMNS = (100, 200, 300, 400)
_CELLS = [["Model", "Precision", "Recall"], ["Alpha", "0.81", "0.77"], ["Beta", "0.84", "0.79"]]
_GRID = "| Model | Precision | Recall |\n| --- | --- | --- |\n| Alpha | 0.81 | 0.77 |\n| Beta | 0.84 | 0.79 |"

_PIXEL = "/IM true /W 1 /H 1 /BPC 1"


def _pixel(x: float, y: float, width: float, height: float, *, keys: str = _PIXEL, sample: str = "\x00") -> str:
    return f"q {width} 0 0 {height} {x} {y} cm BI {keys} ID {sample}\nEI Q"


def _filled(x: float, y: float, width: float, height: float) -> str:
    return f"{x} {y} {width} {height} re f"


def _page(drawn: list[str], cells: list[list[str]] = _CELLS) -> bytes:
    """A page with a line of text, the cells of a table and the operators `drawn`."""
    from reportlab.pdfgen import canvas

    buffer = BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=(595, 842), pageCompression=0)
    pdf.setFont("Helvetica", 10)
    pdf.drawString(_LEFT, 760, "The two models are compared in the table on this page.")
    for row, texts in enumerate(cells):
        for x, text in zip(_COLUMNS, texts, strict=False):
            pdf.drawString(x + 6, _TOP - row * _ROW - 14, text)
    pdf._code.extend(drawn)
    pdf.save()
    return buffer.getvalue()


def _grid(rule: object, **how: str) -> list[str]:
    """The rules of the table, each drawn by `rule`: the level ones downwards from their top, as dvips draws them."""
    level = [rule(_LEFT, _TOP - row * _ROW, 300, -0.5, **how) for row in range(4)]
    return level + [rule(x, _TOP, 0.5, -3 * _ROW, **how) for x in _COLUMNS]


def _drawn(data: bytes) -> tuple[list[dict], list[dict]]:
    with pdfplumber.open(BytesIO(data)) as pdf:
        return pdf.pages[0].rects, pdf.pages[0].images


def _notes(rule: object, **how: str) -> bytes:
    """A table of two columns whose second holds two lines in each cell: only its rules say where a row ends."""
    lines = [(106, 686, "Item"), (256, 686, "Note"), (106, 666, "Pump"), (256, 666, "Checked in March"),
             (256, 654, "and again in June"), (106, 636, "Valve"), (256, 636, "Replaced"), (256, 624, "in the spring")]
    text = [f"BT /F1 10 Tf {x} {y} Td ({line}) Tj ET" for x, y, line in lines]
    level = [rule(_LEFT, top, 300, -0.5, **how) for top in (700, 680, 650, 620)]
    return _page(text + level + [rule(x, 700, 0.5, -80, **how) for x in (100, 250, 400)], [])


_NOTES = "| Item | Note |\n| --- | --- |\n| Pump | Checked in March<br>and again in June |\n| Valve | Replaced<br>in the spring |"


class TestRulesDrawnAsAPixel:
    def test_a_grid_of_pixels_is_the_grid_of_a_table(self):
        text = convert(_notes(_pixel), "a.pdf", _PLAIN).text

        assert _NOTES in text
        assert text == convert(_notes(_filled), "a.pdf", _PLAIN).text
        assert _NOTES not in convert(_notes(lambda *place: ""), "a.pdf", _PLAIN).text

    def test_a_grid_of_one_line_a_cell_reads_as_the_same_grid_drawn_with_rectangles(self):
        text = convert(_page(_grid(_pixel)), "a.pdf", _PLAIN).text

        assert _GRID in text
        assert text == convert(_page(_grid(_filled)), "a.pdf", _PLAIN).text

    def test_a_table_between_level_rules_keeps_its_header(self):
        cells = [["Sample", "Mass"], ["kaolinite", "10"], ["illite", "30"], ["humus", "200"]]
        rules = [_pixel(_LEFT, _TOP - down, 200, -0.4) for down in (0, _ROW, 4 * _ROW)]

        text = convert(_page(rules, cells), "a.pdf", _PLAIN).text

        assert "| Sample | Mass |\n| --- | --- |\n| kaolinite | 10 |\n| illite | 30 |\n| humus | 200 |" in text

    def test_a_pixel_is_the_rectangle_it_covers_in_its_colour(self):
        rects, images = _drawn(_page(["1 0 0 rg", _pixel(100, 500, 300, -0.5)]))

        assert not images
        assert [(rect["x0"], rect["x1"], rect["y0"], rect["y1"], rect["fill"], rect["stroke"], rect["non_stroking_color"],
                 rect["evenodd"]) for rect in rects] == [(100, 400, 499.5, 500, True, False, (1, 0, 0), False)]

    def test_a_rule_in_white_reads_as_a_white_rectangle_does(self):
        """The colour is that of the page when the rule is painted, whatever the reader then makes of a white rule."""
        white = convert(_notes(lambda *place: "1 g " + _pixel(*place)), "a.pdf", _PLAIN).text

        assert white == convert(_notes(lambda *place: "1 g " + _filled(*place)), "a.pdf", _PLAIN).text

    def test_a_rule_drawn_upwards_or_to_the_left_is_the_same_rule(self):
        rects, _ = _drawn(_page([_pixel(400, 499.5, -300, 0.5)]))

        assert [(rect["x0"], rect["x1"], rect["y0"], rect["y1"]) for rect in rects] == [(100, 400, 499.5, 500)]

    def test_a_rule_turned_a_quarter_is_an_upright_rule(self):
        """On a page set sideways dvips draws under a turned matrix: the rule that is 300 long and 0.5 thick stands upright."""
        turned = f"q 0 300 -0.5 0 200 300 cm BI {_PIXEL} ID \x00\nEI Q"

        rects, images = _drawn(_page([turned]))

        assert [(rect["x0"], rect["x1"], rect["y0"], rect["y1"]) for rect in rects] == [(199.5, 200, 300, 600)] and not images

    def test_an_area_turned_a_quarter_is_no_rule(self):
        rects, images = _drawn(_page([f"q 0 300 -40 0 200 300 cm BI {_PIXEL} ID \x00\nEI Q"]))

        assert not rects and len(images) == 1

    def test_a_pixel_sheared_wide_is_no_rule(self):
        rects, images = _drawn(_page([f"q 300 0 150 -2 100 500 cm BI {_PIXEL} ID \x00\nEI Q"]))

        assert not rects and len(images) == 1

    def test_the_entries_of_an_inline_picture_may_be_written_in_full(self):
        keys = "/ImageMask true /Width 1 /Height 1 /BitsPerComponent 1"

        rects, images = _drawn(_page([_pixel(100, 500, 300, -0.5, keys=keys)]))

        assert len(rects) == 1 and not images

    def test_a_pixel_turned_askew_is_no_rectangle(self):
        """Its four corners are drawn as they stand, and pdfplumber keeps such a shape as a curve: no rule of a table."""
        turned = f"q 200 100 -0.4 0.8 200 300 cm BI {_PIXEL} ID \x00\nEI Q"

        with pdfplumber.open(BytesIO(_page([turned]))) as pdf:
            page = pdf.pages[0]
            assert not page.rects and not page.images and len(page.curves) == 1
        assert "compared in the table" in convert(_page([turned]), "a.pdf", _PLAIN).text

    @pytest.mark.parametrize("width, height, rule", [
        (300, 3, True), (3, 300, True), (300, 3.01, False), (40, 30, False),   # a rule, an area
        (3.01, 0.4, True), (3, 3, False), (2, 0.4, False), (0.4, 0.4, False),  # a short rule, a dot
        (300, 0, False), (0, 300, False),                                      # stretched to nothing: nothing is painted
    ])
    def test_only_a_pixel_stretched_thin_and_long_is_a_rule(self, width, height, rule):
        """A pixel stretched over an area is a fill (the ground of a slide, the box of a chart), not a rule: it stays the
        picture it was, and a grid of such fills is no table. So does a dot: a plot or a picture drawn dot by dot has
        tens of thousands on a page."""
        rects, images = _drawn(_page([_pixel(100, 200, width, height)]))

        assert (len(rects), len(images)) == ((1, 0) if rule else (0, 1))

    def test_a_page_of_rules_alone_does_not_need_ocr(self):
        page = _page(_grid(_pixel), [[""]]).replace(b"The two models are compared in the table on this page.", b" ")

        assert not any("OCR" in warning for warning in convert(page, "a.pdf", _PLAIN).warnings)


class TestPicturesThatStayPictures:
    @pytest.mark.parametrize("keys, sample", [
        (f"{_PIXEL} /D [1 0]", "\x00"),                    # the one sample is left unpainted
        (_PIXEL, "\xff"),
        ("/W 1 /H 1 /BPC 8 /CS /G", "\x00"),               # a colour of its own, no mask
        ("/IM true /W 2 /H 1 /BPC 1", "\x00"),
        ("/IM true /W 1 /H 2 /BPC 1", "\x00\x00"),
        (_PIXEL, "\x00" * 65),                             # not the data of one pixel
    ])
    def test_another_picture_is_no_rule(self, keys, sample):
        rects, images = _drawn(_page([_pixel(100, 500, 300, -0.5, keys=keys, sample=sample)]))

        assert not rects and len(images) == 1

    @pytest.mark.parametrize("matrix", ["0 0 0 0 100 500", "1e40 0 0 1e40 0 0", "300 0 0 -0.5 1e40 1e40", "nan 0 0 1 0 0"])
    def test_a_pixel_at_no_place_does_not_stop_the_page(self, matrix):
        page = _page([f"q {matrix} cm BI {_PIXEL} ID \x00\nEI Q"])

        assert "compared in the table" in convert(page, "a.pdf", _PLAIN).text

    def test_a_mask_whose_decode_paints_the_other_sample_is_a_rule(self):
        rects, images = _drawn(_page([_pixel(100, 500, 300, -0.5, keys=f"{_PIXEL} /D [1 0]", sample="\xff")]))

        assert len(rects) == 1 and not images

    @pytest.mark.parametrize("attributes, data", [
        ({}, b""), ({"Filter": LIT("DCTDecode")}, b"\x00"), ({"Filter": LIT("FlateDecode")}, b"no deflate"), ({"Decode": 7}, b"\x00"),
        ({"Decode": [0.5, 1]}, b"\x00"), ({"Decode": [LIT("x")]}, b"\x00"),
    ])
    def test_a_mask_that_cannot_be_read_is_left(self, attributes, data):
        stream = PDFStream({"Width": 1, "Height": 1, "ImageMask": True, **attributes}, data)

        assert not _is_painted_pixel(stream)


_MASK = b"/Type /XObject /Subtype /Image /Width 1 /Height 1 /ImageMask true /BitsPerComponent 1"


def _raw(content: bytes, picture: bytes = _MASK, data: bytes = b"\x00", *, page: bytes = b"") -> bytes:
    """A page written byte by byte, for what a canvas cannot write: its content, and a picture named `P` (`Do`), as
    Ghostscript writes a pixel that is drawn often."""
    content = b"BT /F1 10 Tf 106 686 Td (Text of the page) Tj ET " + content
    objects = [b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
               b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R /Resources << /XObject << /P 5 0 R >>"
               b" /Font << /F1 << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> >> >> " + page + b" >>",
               b"<< /Length %d >> stream\n%s\nendstream" % (len(content), content),
               b"<< %s /Length %d >> stream\n%s\nendstream" % (picture, len(data), data)]
    body, places = b"%PDF-1.4\n", []
    for number, value in enumerate(objects, 1):
        places.append(len(body))
        body += b"%d 0 obj\n%s\nendobj\n" % (number, value)
    table = b"".join(b"%010d 00000 n \n" % place for place in places)
    return body + b"xref\n0 6\n0000000000 65535 f \n%strailer << /Size 6 /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF" % (table, len(body))


_TWICE = b"q 300 0 0 -0.5 100 700 cm /P Do Q q 300 0 0 -0.5 100 600 cm /P Do Q"


class TestAPixelDrawnByItsName:
    def test_it_is_a_rule_every_time_it_is_drawn(self):
        rects, images = _drawn(_raw(_TWICE))

        assert [(rect["x0"], rect["x1"], rect["y1"]) for rect in rects] == [(100, 400, 700), (100, 400, 600)]
        assert not images

    def test_the_sample_is_the_first_bit_of_its_byte(self):
        assert len(_drawn(_raw(_TWICE, data=b"\x01"))[0]) == 2
        assert len(_drawn(_raw(_TWICE, data=b"\x80"))[1]) == 2
        assert len(_drawn(_raw(_TWICE, _MASK + b" /Decode [1 0]", b"\x80"))[0]) == 2

    def test_a_form_is_drawn_as_a_form(self):
        """What `Do` draws is a picture only when it says so: a form that carries the entries of a mask is still a form."""
        form = _MASK.replace(b"/Subtype /Image", b"/Subtype /Form /BBox [0 0 1 1]")

        rects, images = _drawn(_raw(_TWICE, form, b"0 0 m"))

        assert not rects and not images

    @pytest.mark.parametrize("matrix", [None, (), ("a", 0, 0, 1, 0, 0), (float("nan"), 0, 0, 1, 0, 0), (float("inf"), 0, 0, 1, 0, 0),
                                        (300, 0, 0, 1, float("inf"), 0), (300, 0, 0, 1, 0, float("nan"))])
    def test_under_a_matrix_that_cannot_be_read_it_stays_a_picture(self, matrix):
        stream = PDFStream({"Width": 1, "Height": 1, "ImageMask": True}, b"\x00")

        assert not _draws_a_rule(SimpleNamespace(ctm=matrix), stream)
        assert _draws_a_rule(SimpleNamespace(ctm=(300, 0, 0, -0.5, 100, 700)), stream)

    def test_plain_data_is_read_without_decoding_the_stream(self):
        """A stream that is decoded is kept until the document is read: 128 MB more for 200,000 rules on 50 pages."""
        stream = PDFStream({"W": 1, "H": 1, "IM": True}, b"\x00")

        assert _is_painted_pixel(stream) and stream.data is None and stream.rawdata == b"\x00"

    def test_a_picture_drawn_many_times_is_judged_once(self):
        stream, read = PDFStream({"Width": 1, "Height": 1, "ImageMask": True}, b"\x00"), []
        filters = stream.get_filters
        stream.get_filters = lambda: read.append(1) or filters()

        assert _is_painted_pixel(stream) and _is_painted_pixel(stream) and len(read) == 1

    def test_the_sample_is_in_the_first_byte(self):
        assert len(_drawn(_raw(_TWICE, data=b"\x00\xff"))[0]) == 2
        assert len(_drawn(_raw(_TWICE, data=b"\xff\x00"))[1]) == 2

    def test_data_of_64_bytes_is_still_read(self):
        assert len(_drawn(_raw(_TWICE, data=b"\x00" * 64))[0]) == 2
        assert len(_drawn(_raw(_TWICE, data=b"\x00" * 65))[1]) == 2

    def test_one_picture_is_a_rule_where_it_is_drawn_thin_and_a_picture_where_it_is_not(self):
        thin, wide = b"q 300 0 0 -0.5 100 700 cm /P Do Q ", b"q 300 0 0 -40 100 600 cm /P Do Q "

        for content in (thin + wide, wide + thin):
            rects, images = _drawn(_raw(content))
            assert [(rect["x0"], rect["x1"], rect["y1"]) for rect in rects] == [(100, 400, 700)]
            assert [(image["x0"], image["x1"], image["y1"]) for image in images] == [(100, 400, 600)]

    @pytest.mark.parametrize("page", [b"/Rotate 90", b"/Rotate 180", b"/Rotate 270", b"/CropBox [50 60 500 700]"])
    def test_on_a_turned_or_cropped_page_it_stands_where_a_rectangle_does(self, page):
        pixel = _drawn(_raw(b"q 300 0 0 -0.5 100 700 cm /P Do Q q 0.5 0 0 -80 100 700 cm /P Do Q", page=page))[0]
        filled = _drawn(_raw(b"100 699.5 300 0.5 re f 100 620 0.5 80 re f", page=page))[0]

        assert len(pixel) == 2
        assert [[rect[side] for side in ("x0", "x1", "top", "bottom")] for rect in pixel] == [
            [rect[side] for side in ("x0", "x1", "top", "bottom")] for rect in filled]

    def test_a_rule_inside_a_form_stands_where_the_form_is_drawn(self):
        form = b"/Type /XObject /Subtype /Form /BBox [0 0 595 842]"
        inside = b"q 300 0 0 -0.5 100 700 cm BI /IM true /W 1 /H 1 /BPC 1 ID \x00\nEI Q"

        rects, images = _drawn(_raw(b"q 1 0 0 1 20 30 cm /P Do Q", form, inside))

        assert [(rect["x0"], rect["x1"], rect["y0"], rect["y1"]) for rect in rects] == [(120, 420, 729.5, 730)] and not images

    def test_a_picture_drawn_after_a_rule_keeps_its_clip(self):
        """The clip a picture is drawn under is noted for it (`image_clips`); a rule before it leaves that as it was."""
        clipped = b"q 100 500 50 50 re W n q 300 0 0 -0.5 100 540 cm /P Do Q q 200 0 0 200 100 400 cm /P Do Q Q"

        with pdfplumber.open(BytesIO(_raw(clipped))) as pdf:
            page = pdf.pages[0]
            assert len(page.rects) == 1 and len(page.images) == 1
            assert image_clips(page.layout) == [((100, 400, 300, 600), (100, 500, 150, 550))]

    def test_a_compressed_pixel_is_a_rule(self):
        rects, images = _drawn(_raw(_TWICE, _MASK + b" /Filter /FlateDecode", zlib.compress(b"\x00")))

        assert len(rects) == 2 and not images

    @pytest.mark.parametrize("picture, data", [
        (_MASK, b"\xff"),                                                  # left unpainted
        (_MASK + b" /Decode [1 0]", b"\x00"),
        (_MASK.replace(b"/ImageMask true", b"/ColorSpace /DeviceGray"), b"\x00"),
        (_MASK.replace(b"/Width 1", b"/Width 2"), b"\x00"),
        (_MASK + b" /Filter /FlateDecode", b"\x00"),                        # data that cannot be read
        (_MASK + b" /Filter [/ASCII85Decode /FlateDecode]", a85encode(zlib.compress(b"\x00")) + b"~>"),   # another filter
        (_MASK.replace(b"/ImageMask true", b"/ImageMask 1"), b"\x00"),
    ])
    def test_another_picture_stays_one(self, picture, data):
        rects, images = _drawn(_raw(_TWICE, picture, data))

        assert not rects and len(images) == 2


class TestAnInlinePixelThatIsCompressed:
    def test_it_is_a_rule(self):
        content = b"q 300 0 0 -0.5 100 700 cm BI /IM true /W 1 /H 1 /BPC 1 /F /Fl ID " + zlib.compress(b"\x00") + b"\nEI Q"

        rects, images = _drawn(_raw(content))

        assert [(rect["x0"], rect["x1"], rect["y1"]) for rect in rects] == [(100, 400, 700)] and not images
