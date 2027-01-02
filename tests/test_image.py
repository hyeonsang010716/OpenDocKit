"""Image extraction, normalization and filling in descriptions (vision model).

The vision model is replaced by fake describers. The checks against the real OpenAI API are recorded in docs/design.md.
"""

import asyncio
import base64
import copy
from io import BytesIO
import pickle
import re
import struct
import unicodedata
import weakref
import zlib

from PIL import Image
import pytest

from opendockit import (
    ConvertOptions,
    CorruptedDocumentError,
    DocumentFormat,
    ImageKind,
    OpenAIImageDescriber,
    aconvert,
    convert,
    describe_images,
    render,
)
from opendockit.extractors import _pdf_figures
from opendockit.extractors.hwp import (
    TAG_BIN_DATA,
    TAG_CTRL_HEADER,
    TAG_PARA_HEADER,
    TAG_PARA_TEXT,
    TAG_SHAPE_PICTURE,
)
from opendockit.image import ImageSkipped, ImageUnreadable, prepare_image
from tests import builder, needs_openai_extra
from tests.timing import Fastest, fastest


class FakeDescriber:
    def __init__(self, answers=None, fail_ids=()):
        self.answers = answers or {}
        self.fail_ids = set(fail_ids)
        self.seen = []

    async def describe(self, image):
        self.seen.append(image)
        await asyncio.sleep(0)  # yields control like a real describer waiting on the network; without it everything finishes with no switch
        if image.id in self.fail_ids:
            raise RuntimeError("network error")
        return self.answers.get(image.id, f"설명 {image.id}\n세부 {image.id}")


def described(data, filename, describer=None, **options):
    return asyncio.run(aconvert(data, filename, ConvertOptions(**options), describer=describer or FakeDescriber()))


# Latin/digit fragments like those left in the text layer of a scanned Korean book (over 100 characters per page).
_LATIN_FRAGMENTS = ["2.1", "API", "GPT-4", "OpenAI API", "prompt = 'How much is 369 * 1235?'", "chat_completion(prompt)", "454965",
                    "gpt-3.5-turbo", "text-davinci-003", "https://platform.openai.com/docs/models", "LLM", "40"]


def _scan_with_text_layer(pages: list[list[str]], *, dense: bool = False, covered: list[bool] | None = None,
                          table_on_last: bool = False) -> bytes:
    """PDF with text-layer lines laid over a page-covering image (scan) on every page. `covered` can drop the covering image per page."""
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.cidfonts import UnicodeCIDFont
    from reportlab.pdfgen import canvas

    pdfmetrics.registerFont(UnicodeCIDFont("HYSMyeongJo-Medium"))
    width, height = A4
    buffer = BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=A4)
    for index, lines in enumerate(pages):
        if covered is None or covered[index]:
            pdf.drawImage(ImageReader(BytesIO(builder.png_bytes(600, 800, seed=20 + index))), 0, 0, width=width, height=height)
        pdf.setFont("HYSMyeongJo-Medium", 10)
        step = 18 if dense else 60
        for row, line in enumerate(lines):
            pdf.drawString(72 if dense else 72 + (row % 3) * 120, height - 72 - row * step, line)

        if table_on_last and index == len(pages) - 1:
            pdf.grid([300, 380, 460], [140, 115, 90])
            for row, cells in enumerate((("A1", "B1"), ("A2", "B2"))):
                for column, cell in enumerate(cells):
                    pdf.drawString(310 + column * 80, 122 - row * 25, cell)
        pdf.showPage()

    pdf.save()
    return buffer.getvalue()


class TestPrepareImage:
    def test_skips_tiny_icon_and_thin_separator(self):
        with pytest.raises(ImageSkipped):
            prepare_image(builder.png_bytes(16, 16), min_side=64, max_side=2048)
        with pytest.raises(ImageSkipped):
            prepare_image(builder.png_bytes(2000, 70), min_side=64, max_side=2048)

    def test_downscales_long_side_and_reencodes_to_jpeg(self):
        data = builder.png_bytes(4000, 1000, image_format="BMP")

        image = prepare_image(data, min_side=64, max_side=2048)

        assert (image.width, image.height, image.mime_type) == (2048, 512, "image/jpeg")
        assert Image.open(BytesIO(image.data)).format == "JPEG"

    @pytest.mark.parametrize("mode", ["I;16", "I;16B", "I", "F"])
    def test_high_bit_depth_grayscale_is_converted_not_a_crash(self, mode):
        """For 16-bit grayscale (I;16) Pillow raised ValueError in the downscaling step and convert died with an exception outside
        ConversionError (long side 8192 or more). It is converted to 8-bit grayscale and then downscaled."""
        source = BytesIO()
        Image.linear_gradient("L").resize((9000, 1000)).convert("I").convert(mode).save(source, format="TIFF")

        image = prepare_image(source.getvalue(), min_side=64, max_side=2048)

        assert (image.width, image.height) == (2048, 228)
        assert Image.open(BytesIO(image.data)).getextrema() != (0, 0)

    def test_keeps_transparency_as_png(self):
        image = prepare_image(builder.png_bytes(mode="RGBA"), min_side=64, max_side=2048)

        assert image.mime_type == "image/png"

    def test_broken_png_is_unreadable_not_a_crash(self):
        """Pillow raises SyntaxError when it meets a corrupted PNG chunk while reading pixels. That was outside the list of caught
        exceptions, so convert died with an exception that is not a ConversionError (found by fuzzing that tampered with a
        picture embedded in a real HWP)."""
        data = builder.png_bytes(400, 300)
        start = data.index(b"IDAT") - 4
        (length,) = struct.unpack(">I", data[start:start + 4])
        payload, rest = data[start + 8:start + 8 + length], data[start + 12 + length:]

        def chunk(kind: bytes, body: bytes) -> bytes:
            return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))

        broken = data[:start] + chunk(b"IDAT", payload[:length // 2]) + chunk(b"IDA\x03", payload[length // 2:]) + rest

        with pytest.raises(ImageUnreadable):
            prepare_image(broken, min_side=64, max_side=2048)

    def test_undecodable_vector_image_is_unreadable(self):
        """Pillow cannot render the WMF/EMF of Hangul (HWP) documents on macOS or Linux."""
        with pytest.raises(ImageUnreadable):
            prepare_image(b"\xd7\xcd\xc6\x9a" + b"\x00" * 100, min_side=64, max_side=2048)


class TestStandaloneImage:
    def test_without_describer_keeps_image_and_placeholder(self):
        result = convert(builder.png_bytes(image_format="JPEG"), "사진.jpg")

        assert result.format is DocumentFormat.IMAGE
        assert result.text == "[Image]"
        assert [image.kind for image in result.images] == [ImageKind.STANDALONE]

    def test_wide_uploaded_image_is_not_dropped_as_separator(self):
        """Divider filtering (aspect ratio 20:1) applies only to pictures inside a document. A wide banner uploaded by a user
        (4208×180) used to be dropped."""
        result = convert(builder.png_bytes(4200, 180), "banner.png")

        assert len(result.images) == 1
        assert result.text == "[Image]"

    def test_describer_fills_text_as_image_block(self):
        result = described(builder.png_bytes(), "a.png")

        assert result.text == "> [Image] 설명 1\n> 세부 1"

    def test_empty_answer_for_uploaded_image_is_reported_as_failed(self):
        """When the describer gave a blank answer for an image uploaded on its own, the text was only '[Image]' yet the result
        came back as a success with no warning. The whole document is that one picture, so it is reported as a description
        failure, and calling again retries."""
        result = described(builder.png_bytes(), "a.png", FakeDescriber(answers={1: ""}))

        assert result.text == "[Image]"
        assert result.images[0].failed
        assert any("could not be described" in warning for warning in result.warnings)

    @pytest.mark.parametrize("data", [builder.png_bytes(200, 120)[:60], b"\xff\xd8\xff\xe0" + b"\x00" * 200],
                             ids=["truncated_png", "junk_jpeg"])
    def test_uploaded_image_that_cannot_be_decoded_is_rejected_as_corrupted(self, data):
        """When an image uploaded on its own could not be decoded, the text was only '[Image]' yet the result came back as a
        success with no warning at all. The whole document is that one picture, so it is rejected like any other corrupted file."""
        with pytest.raises(CorruptedDocumentError) as error:
            convert(data, "scan.png")

        assert isinstance(error.value.__cause__, ImageUnreadable)

    @pytest.mark.parametrize("size_field", [0, None], ids=["zero", "padded"])
    def test_bmp_is_detected_without_trusting_the_file_size_field(self, size_field):
        """A file was taken for a BMP only when the file size in the BMP header (bfSize) equaled the actual length, so files that
        wrote 0 there and files with trailing padding bytes were rejected as an "unsupported format". Detection uses 'BM' and
        the DIB header size."""
        data = bytearray(builder.png_bytes(200, 120, image_format="BMP"))
        if size_field is None:
            data += b"\x00" * 16
        else:
            data[2:6] = size_field.to_bytes(4, "little")

        result = convert(bytes(data), "scan.bmp")

        assert result.format is DocumentFormat.IMAGE
        assert len(result.images) == 1


class TestDocxImages:
    def test_places_description_after_text_with_context_and_alt(self):
        describer = FakeDescriber()

        result = described(builder.docx_with_images(), "a.docx", describer)

        assert result.text.startswith("차트 앞 문단입니다.\n\n> [Image] 설명 1\n> 세부 1")
        first = describer.seen[0]
        assert first.alt == "분기별 매출 차트"
        assert first.context == "차트 앞 문단입니다."

    def test_drops_tiny_icon_and_renders_cell_image_in_one_line(self):
        result = described(builder.docx_with_images(), "a.docx")

        assert "아이콘" in result.text and "[Image] 설명 2" not in result.text.split("아이콘")[1].split("|")[0]
        assert "| 사진 | [Image] 설명 3<br>세부 3 |" in result.text

    def test_repeated_logo_is_removed_as_decoration(self):
        result = convert(builder.docx_with_images(logo_count=3), "a.docx")

        assert len(result.images) == 2
        assert result.text.count("[Image") == 2

    def test_same_picture_is_decoded_once(self, monkeypatch):
        """When the same picture appeared several times (a stamp or logo on every page) it was decoded, downscaled and re-encoded
        for each reference. This is done only once."""
        from opendockit import converter

        calls = []
        monkeypatch.setattr(converter, "prepare_image",
                            lambda data, **options: calls.append(data) or prepare_image(data, **options))

        convert(builder.docx_with_images(logo_count=4), "a.docx")

        assert len(calls) == len(set(calls))

    def test_unreadable_picture_in_a_document_is_reported_in_warnings(self):
        """A picture that could not be decoded (WMF, EMF, corrupted) was left as just '[Image]' with no warning, so there was no way
        to tell that the picture content was missing."""
        import base64

        broken = base64.b64encode(builder.png_bytes(200, 120)[:60]).decode()
        html = f'<p>본문</p><img src="data:image/png;base64,{broken}"><img src="data:image/png;base64,{broken}">'

        result = convert(html.encode(), "a.html")

        assert result.images == []
        assert "[Image]" in result.text
        assert any("1 image(s) are in an unreadable format" in warning for warning in result.warnings)

    def test_extract_images_off_leaves_no_placeholder(self):
        result = convert(builder.docx_with_images(), "a.docx", ConvertOptions(extract_images=False))

        assert result.images == []
        assert "[Image" not in result.text


class TestOtherFormats:
    def test_pptx_picture_shape(self):
        result = described(builder.pptx_with_image(), "a.pptx")

        assert result.text == "## Slide 1: 구성도\n\n> [Image] 설명 1\n> 세부 1"

    def test_xlsx_sheet_image_goes_after_table(self):
        result = described(builder.xlsx_with_image(), "a.xlsx")

        assert result.text.endswith("| a | 1 |\n\n> [Image] 설명 1\n> 세부 1")

    def test_xlsx_that_is_large_only_because_of_its_picture_keeps_merges_and_picture(self):
        """Full load was decided by file size (2MB), so a workbook that was large only because of a picture fell to streaming and
        lost the picture and the merged-cell information. What uses memory is the cell data, so the decision uses the sheet XML
        size."""
        import random

        import openpyxl
        from openpyxl.drawing.image import Image as SheetImage

        noise = Image.frombytes("RGB", (1000, 1000), random.Random(1).randbytes(3_000_000))
        picture = BytesIO()
        noise.save(picture, format="PNG")
        workbook = openpyxl.Workbook()
        sheet = workbook.active
        for row in (["권역", "지점"], ["수도권", "강남"], [None, "종로"]):
            sheet.append(row)
        sheet.merge_cells("A2:A3")
        sheet.add_image(SheetImage(BytesIO(picture.getvalue())), "D2")
        buffer = BytesIO()
        workbook.save(buffer)
        assert len(buffer.getvalue()) > 2 * 1024 * 1024

        result = convert(buffer.getvalue(), "a.xlsx")

        assert "| 수도권 | 종로 |" in result.text
        assert len(result.images) == 1

    def test_xlsx_pictures_are_extracted_even_when_streamed(self, monkeypatch):
        """A workbook with large cell data is read by streaming (a real 130,000-row sheet). Even then pictures are taken straight
        from the ZIP. The picture after "계산 모델은 다음 그림과 같다" (the calculation model is shown in the following figure)
        used to be dropped entirely."""
        from opendockit.extractors import spreadsheet

        monkeypatch.setattr(spreadsheet, "_FULL_LOAD_MAX_SHEET_BYTES", 0)

        result = described(builder.xlsx_with_image(), "a.xlsx")

        assert result.text.endswith("| a | 1 |\n\n> [Image] 설명 1\n> 세부 1")

    def test_hwpx_pictures_in_body_and_table_cell(self):
        """The '그림입니다…' ("This is a picture…") caption Hangul (HWP) adds automatically is not used as alt text."""
        describer = FakeDescriber()

        result = described(builder.hwpx_with_images(), "a.hwpx", describer)

        assert "그림 앞 문단\n\n> [Image] 설명 1" in result.text
        assert "| 도면 | [Image] 설명 2<br>세부 2 |" in result.text
        assert describer.seen[0].alt is None

    def test_html_data_uri_is_extracted_but_external_url_is_not_fetched(self):
        import base64

        encoded = base64.b64encode(builder.png_bytes()).decode()
        html = f'<p>본문</p><img src="data:image/png;base64,{encoded}"><img src="https://example.com/a.png" alt="외부 그림">'

        result = described(html.encode(), "a.html")

        assert result.text == "본문\n\n[Image: 외부 그림]\n\n> [Image] 설명 1\n> 세부 1"

    def test_hwp_picture_via_bin_data(self, monkeypatch):
        record = builder.hwp_record
        picture = b"\x00" * 71 + struct.pack("<H", 1) + b"\x00" * 18
        section = b"".join([
            record(TAG_PARA_HEADER, 0, builder.hwp_para_header()),
            record(TAG_PARA_TEXT, 1, builder.hwp_text("앞 글", (11, "gso "))),
            record(TAG_CTRL_HEADER, 1, builder.hwp_ctrl("gso ")),
            record(TAG_SHAPE_PICTURE, 2, picture),
        ])
        bin_data = struct.pack("<HHH", 0x1, 1, 3) + "png".encode("utf-16-le")
        streams = {
            "FileHeader": builder.hwp_file_header(0),
            "DocInfo": record(TAG_BIN_DATA, 0, bin_data),
            "BodyText/Section0": section,
            "BinData/BIN0001.png": builder.png_bytes(),
        }
        result = described(_hwp_container(streams), "a.hwp")

        assert result.text == "앞 글\n\n> [Image] 설명 1\n> 세부 1"


class TestHwpRepeatedAndBrokenPictures:
    def _document(self, monkeypatch, picture_stream: bytes, references: int) -> bytes:
        """Compressed HWP that refers to one picture (BinItem 1) `references` times."""
        record = builder.hwp_record
        picture = b"\x00" * 71 + struct.pack("<H", 1) + b"\x00" * 18
        paragraph = b"".join([
            record(TAG_PARA_HEADER, 0, builder.hwp_para_header()),
            record(TAG_PARA_TEXT, 1, builder.hwp_text("앞 글", (11, "gso "))),
            record(TAG_CTRL_HEADER, 1, builder.hwp_ctrl("gso ")),
            record(TAG_SHAPE_PICTURE, 2, picture),
        ])
        bin_data = struct.pack("<HHH", 0x1, 1, 3) + "bmp".encode("utf-16-le")
        deflate = lambda data: zlib.compress(data)[2:-4]  # noqa: E731
        return _hwp_container({
            "FileHeader": builder.hwp_file_header(1),
            "DocInfo": deflate(record(TAG_BIN_DATA, 0, bin_data)),
            "BodyText/Section0": deflate(paragraph * references),
            "BinData/BIN0001.bmp": picture_stream,
        })

    def test_picture_referenced_many_times_is_read_and_counted_once(self, monkeypatch):
        """The same picture was read and inflated again for every reference, so a document with 16,384 references to one picture
        took 150 seconds and 1.4GB. The decompression limit was also consumed per reference, so a valid document could be
        rejected as a "document that becomes too large". The picture stream is read only once."""
        bitmap = builder.png_bytes(400, 300, image_format="BMP")
        data = self._document(monkeypatch, zlib.compress(bitmap)[2:-4], references=10)

        result = convert(data, "a.hwp", ConvertOptions(max_uncompressed_bytes=len(bitmap) * 3))

        assert result.text.count("앞 글") == 10

    def test_picture_stream_named_by_many_binitems_is_read_and_counted_once(self, monkeypatch):
        """Read once per BinItem, 8,000 BinItems naming one stream of 2 MB (a short deflate stream and then zeros) took 16.6 s, and
        a compressed stream counts as stored toward the limit. The stream is read once, however many BinItems name it."""
        record = builder.hwp_record
        count = 50
        paragraphs = b"".join(
            record(TAG_PARA_HEADER, 0, builder.hwp_para_header()) + record(TAG_PARA_TEXT, 1, builder.hwp_text("앞 글", (11, "gso ")))
            + record(TAG_CTRL_HEADER, 1, builder.hwp_ctrl("gso "))
            + record(TAG_SHAPE_PICTURE, 2, b"\x00" * 71 + struct.pack("<H", item) + b"\x00" * 18) for item in range(1, count + 1))
        bin_data = record(TAG_BIN_DATA, 0, struct.pack("<HHH", 0x1, 1, 3) + "bmp".encode("utf-16-le"))
        deflate = lambda data: zlib.compress(data)[2:-4]  # noqa: E731
        bitmap = builder.png_bytes(40, 30, image_format="BMP")
        data = _hwp_container({"FileHeader": builder.hwp_file_header(1), "DocInfo": deflate(bin_data * count),
                               "BodyText/Section0": deflate(paragraphs), "BinData/BIN0001.bmp": deflate(bitmap) + bytes(1_000_000)})

        result = convert(data, "a.hwp", ConvertOptions(max_uncompressed_bytes=5_000_000))

        assert result.text.count("앞 글") == count

    def test_picture_that_cannot_be_inflated_is_skipped(self, monkeypatch):
        """A broken compression stream in one picture does not reject the whole document. Only that picture is skipped."""
        data = self._document(monkeypatch, b"\xff\xfe not deflate \x00\x01", references=1)

        result = convert(data, "a.hwp")

        assert result.text == "앞 글"
        assert not result.images


class TestPdfImages:
    def test_crops_figure_in_reading_position_and_ignores_icon(self):
        result = described(builder.pdf_with_images(), "a.pdf")

        page = result.sections[0].text
        assert page == "그림 위 문단입니다\n\n> [Image] 설명 1\n> 세부 1\n\n그림 아래 문단입니다"

    def test_figure_is_rendered_at_its_native_resolution(self):
        """For a 400×240 original placed at 200×120pt, rendering at 2x (400×240) is enough, but when the original is larger than
        its displayed size it is rendered at the original's pixel count (up to 4x). Reading of small text was unstable."""
        from io import BytesIO as Buffer

        from reportlab.lib.utils import ImageReader
        from reportlab.pdfgen import canvas

        buffer = Buffer()
        pdf = canvas.Canvas(buffer)
        pdf.drawImage(ImageReader(Buffer(builder.png_bytes(900, 400, seed=12))), 72, 400, width=300, height=133)
        pdf.drawString(72, 300, "text")
        pdf.save()

        result = convert(buffer.getvalue(), "a.pdf")

        assert result.images[0].width >= 898

    @pytest.mark.parametrize("boxes", [b"/CropBox [ 100 100 495 742 ] /MediaBox [ ", b"/MediaBox [ -50 -50 545 792 ] /Unused [ "],
                             ids=["cropbox", "mediabox-origin"])
    def test_figure_is_cropped_where_it_is_shown_when_page_boxes_are_offset(self, boxes):
        """In print PDFs the CropBox is smaller than the MediaBox, or the MediaBox does not start at 0. Text and picture
        coordinates are relative to the MediaBox while rendering draws only the visible area (CropBox), so instead of the
        picture, the blank paper next to it and body text were cropped and sent to the vision model."""
        from reportlab.lib.utils import ImageReader
        from reportlab.pdfgen import canvas

        solid = BytesIO()
        Image.new("RGB", (400, 240), (200, 30, 30)).save(solid, format="PNG")
        buffer = BytesIO()
        pdf = canvas.Canvas(buffer, pagesize=(595, 842))
        pdf.drawString(172, 642, "text above")
        pdf.drawImage(ImageReader(solid), 172, 362, width=200, height=120)
        pdf.save()
        data = buffer.getvalue().replace(b"/MediaBox [ ", boxes, 1)
        assert boxes in data

        result = convert(data, "a.pdf")

        figure = Image.open(BytesIO(result.images[0].data)).convert("RGB")
        corners = [(5, 5), (figure.width - 6, 5), (5, figure.height - 6), (figure.width - 6, figure.height - 6)]
        assert all(figure.getpixel(point)[0] > 150 and figure.getpixel(point)[1] < 90 for point in corners)

    def test_page_of_vector_outlines_without_text_is_sent_whole_for_ocr(self):
        """A design PDF whose text was converted to outlines has neither text nor images, only vector shapes. It was not treated
        as a scanned page, so only an empty result came out. A page with many curves and no text at all is sent whole."""
        from reportlab.pdfgen import canvas

        buffer = BytesIO()
        pdf = canvas.Canvas(buffer)
        for index in range(120):
            path = pdf.beginPath()
            path.moveTo(72, 780 - index * 6)
            path.curveTo(150, 790 - index * 6, 250, 770 - index * 6, 400, 780 - index * 6)
            pdf.drawPath(path)
        pdf.save()

        result = described(buffer.getvalue(), "a.pdf")

        assert [image.kind for image in result.images] == [ImageKind.PAGE]
        assert "설명 1" in result.text

    def test_page_with_only_a_frame_is_not_sent(self):
        """A blank page with only a frame and divider lines has no content. It is not sent to the vision model."""
        from reportlab.pdfgen import canvas

        buffer = BytesIO()
        pdf = canvas.Canvas(buffer)
        pdf.rect(40, 40, 500, 760)
        pdf.line(40, 400, 540, 400)
        pdf.save()

        result = convert(buffer.getvalue(), "a.pdf")

        assert not result.images

    def test_image_only_page_is_sent_whole_for_ocr(self):
        describer = FakeDescriber(answers={2: "# 스캔 제목\n스캔 본문"})

        result = described(builder.pdf_with_images(), "a.pdf", describer)

        assert describer.seen[1].kind is ImageKind.PAGE
        assert result.sections[1].text == "<!-- Text read from image -->\n# 스캔 제목\n스캔 본문"
        assert not any("OCR" in warning for warning in result.warnings)

    def test_scanned_page_with_a_few_stamp_characters_is_still_sent_whole(self):
        """On a scanned page with a few characters in the text layer, such as a scanner-app stamp or a fax header, the whole
        image was filtered out as "background" and the content vanished entirely (with no warning). If there are only a few
        characters and an image covers the page, it is a scanned page."""
        from reportlab.lib.pagesizes import A4
        from reportlab.lib.utils import ImageReader
        from reportlab.pdfgen import canvas

        width, height = A4
        buffer = BytesIO()
        pdf = canvas.Canvas(buffer, pagesize=A4)
        pdf.drawImage(ImageReader(BytesIO(builder.png_bytes(1200, 1600, seed=3))), 0, 0, width=width, height=height)
        pdf.setFont("Helvetica", 9)
        pdf.drawString(width / 2, 20, "COPY")
        pdf.save()
        describer = FakeDescriber(answers={1: "스캔 본문"})

        result = described(buffer.getvalue(), "scan.pdf", describer)

        assert [image.kind for image in result.images] == [ImageKind.PAGE]
        assert "스캔 본문" in result.sections[0].text and "COPY" in result.sections[0].text

    def test_scan_cut_into_abutting_strips_under_a_korean_text_layer_is_one_background(self):
        """In a PDF whose scanner stored each page as 20 horizontal strips with an OCR text layer on top, every strip became a
        figure and 20 pictures per page (2,000 for 100 pages) were wedged into the text. When images drawn directly on the page
        abut with no gaps and cover the page, they are treated as one background and only the text layer is used."""
        lines = [f"한글 OCR 글자층 {row + 1}번째 줄: 스캔 문서를 문자 인식한 결과가 얹혀 있습니다." for row in range(12)]

        result = convert(builder.pdf_scanned_in_strips([lines, lines]), "scan.pdf")

        assert result.images == []
        assert result.text.count("문자 인식한 결과") == 24

    def test_scan_cut_into_abutting_strips_with_a_few_stamp_characters_is_sent_whole(self):
        """If a scanned page cut into strips has only a few characters (a stamp), the whole page is sent, as for a single-image scan."""
        result = convert(builder.pdf_scanned_in_strips([["COPY"]]), "scan.pdf")

        assert [image.kind for image in result.images] == [ImageKind.PAGE]

    def test_scan_cut_into_a_grid_of_scraps(self):
        """A filing of a court: 140 pieces 25pt high, and the stamp of the court as the only text. No piece is a picture by
        itself, so the page came out as its stamp, with no picture and no warning."""
        data = builder.pdf_scanned_in_strips([[f"Case 2:20-cr-00169 Document 1 Page {page} of 2"] for page in (1, 2)], strips=35, across=4)

        assert [image.kind for image in convert(data, "a.pdf").images] == [ImageKind.PAGE] * 2
        assert "may need OCR" in " ".join(convert(data, "a.pdf", ConvertOptions(extract_images=False)).warnings)

    def test_scraps_under_a_text_layer_are_a_background(self):
        lines = [f"한글 OCR 글자층 {row + 1}번째 줄: 스캔 문서를 문자 인식한 결과가 얹혀 있습니다." for row in range(12)]

        result = convert(builder.pdf_scanned_in_strips([lines], strips=35, across=4), "scan.pdf")

        assert result.images == [] and result.warnings == []

    def test_a_grid_of_pieces_large_enough_to_be_pictures_stays_pictures(self):
        data = builder.pdf_scanned_in_strips([["사진 여덟 장"]], strips=4, across=2)

        assert [image.kind for image in convert(data, "a.pdf").images] == [ImageKind.FIGURE] * 8

    def test_pictures_stacked_with_gaps_between_them_are_separate_figures(self):
        """If there are gaps between the strips (photos placed side by side), they are pictures, not a background."""
        result = convert(builder.pdf_scanned_in_strips([["사진 넉 장 아래 설명 글입니다."]], strips=4, gap=12), "a.pdf")

        assert [image.kind for image in result.images] == [ImageKind.FIGURE] * 4

    def test_scan_whose_text_layer_holds_only_latin_fragments_is_sent_whole(self):
        """The text layer of a PDF scanned from a Korean book held only Latin/digit fragments (over 100 characters per page). The
        pages were taken for pages with text and the page-covering scan image was dropped as background, so the Korean body
        vanished without a warning and only fragments such as 'API' and '2.1' came out. When the text layer of the pages with a
        covering image has no Hangul at all and characters are sparse, the text layer is not trusted and each whole page is
        handed over as an image."""
        data = _scan_with_text_layer([_LATIN_FRAGMENTS] * 3)
        describer = FakeDescriber(answers={1: "첫 쪽 한글 본문", 2: "둘째 쪽 한글 본문", 3: "셋째 쪽 한글 본문"})

        result = described(data, "scan.pdf", describer)

        assert [image.kind for image in result.images] == [ImageKind.PAGE] * 3
        assert all(f"{nth} 쪽 한글 본문" in section.text for nth, section in zip(("첫", "둘째", "셋째"), result.sections, strict=True))
        assert "chat_completion" in result.sections[0].text  # the text-layer fragments are not discarded
        assert any("no body text in their text layer" in warning and "3 PDF page(s) (1, 2, 3)" in warning for warning in result.warnings)

    def test_untrusted_text_layer_is_reported_when_pages_are_not_described(self):
        result = convert(_scan_with_text_layer([_LATIN_FRAGMENTS] * 3), "scan.pdf")

        assert [image.kind for image in result.images] == [ImageKind.PAGE] * 3
        assert any("3 page(s) whose text exists only as an image (1, 2, 3)" in warning for warning in result.warnings)

    def test_untrusted_pages_beyond_the_picture_budget_are_not_said_to_be_handed_over(self):
        """With `max_images` low, the render budget ran out before the last pages, yet the warning said every page with an
        untrusted text layer was handed over as an image. Only the rendered pages are named so; the others are named as read
        from their text layer only."""
        data = _scan_with_text_layer([_LATIN_FRAGMENTS] * 3)

        nothing = convert(data, "scan.pdf", ConvertOptions(max_images=0))
        some = convert(data, "scan.pdf", ConvertOptions(max_images=1))

        assert not nothing.images
        assert not any("handed over as an image" in warning for warning in nothing.warnings)
        assert any("3 PDF page(s) (1, 2, 3)" in warning and "only their text layer was read" in warning
                   for warning in nothing.warnings)
        # The render budget is twice `max_images`: pages 1 and 2 are rendered (the converter then keeps one), page 3 is not.
        handed = [warning for warning in some.warnings if "handed over as an image" in warning]
        assert len(handed) == 1 and "2 PDF page(s) (1, 2)" in handed[0]
        assert any("only their text layer was read" in warning and "(3)" in warning for warning in some.warnings)

    def test_untrusted_page_that_cannot_be_rendered_is_not_blamed_on_the_picture_budget(self, monkeypatch):
        """A page whose rendering fails in pdfium was reported like one past the render budget: 'there were too many
        pictures'."""
        import pypdfium2 as pdfium

        from opendockit.extractors import _pdf_figures

        rendered = _pdf_figures._PageRenderer._render

        def render(self, page_index, box, scale):
            if page_index == 1:
                raise pdfium.PdfiumError("Failed to render page.")
            return rendered(self, page_index, box, scale)

        monkeypatch.setattr(_pdf_figures._PageRenderer, "_render", render)

        result = convert(_scan_with_text_layer([_LATIN_FRAGMENTS] * 3), "scan.pdf")

        assert not any("too many pictures" in warning for warning in result.warnings)
        assert ("1 PDF page(s) (2) appear to have no body text in their text layer, but they could not be rendered as images, "
                "so only their text layer was read.") in result.warnings
        handed = [warning for warning in result.warnings if "handed over as an image" in warning]
        assert len(handed) == 1 and "2 PDF page(s) (1, 3)" in handed[0]

    def test_text_layer_with_korean_is_trusted_even_on_pages_without_korean(self):
        """If the text layer has Hangul on even one page, it is a text layer that can hold Hangul (a scan with proper OCR, a
        document laid over a background picture). Pages with only Latin/digits (code, tables) are also read from the text layer
        as is, and the covering image is left as background."""
        data = _scan_with_text_layer([_LATIN_FRAGMENTS, _LATIN_FRAGMENTS, [*_LATIN_FRAGMENTS, "한글 본문이 들어 있는 줄입니다"]])

        result = convert(data, "scan.pdf")

        assert not result.images
        assert not any("no body text in their text layer" in warning for warning in result.warnings)

    def test_dense_text_layer_without_korean_is_trusted(self):
        """In an English scan with proper OCR applied, or a document with English body text typeset over a background picture,
        characters fill the page even without Hangul. The text layer is the body."""
        line = "The quick brown fox jumps over the lazy dog and keeps running along the river bank."
        data = _scan_with_text_layer([[line] * 40] * 3, dense=True)

        result = convert(data, "scan.pdf")

        assert not result.images
        assert result.text.count("quick brown fox") == 120

    def test_few_covered_pages_in_a_text_document_are_not_treated_as_scans(self):
        """A document where a picture covers only a few pages, such as the cover or divider pages of an English document, is not a
        scan. The document's text layer is doubted only when pages with a covering image are more than half of the pages with
        text."""
        line = "Plain body text of a digital document that has no background picture at all."
        data = _scan_with_text_layer([_LATIN_FRAGMENTS, [line] * 30, [line] * 30, [line] * 30], dense=True,
                                     covered=[True, False, False, False])

        result = convert(data, "report.pdf")

        assert not result.images
        assert not any("no body text in their text layer" in warning for warning in result.warnings)

    def test_untrusted_text_layer_page_with_a_ruled_table_keeps_its_table(self):
        """On a page where a ruled table is detected, the text layer is intact enough to form a table. That page is not handed over
        as a scanned page."""
        data = _scan_with_text_layer([_LATIN_FRAGMENTS] * 3, table_on_last=True)

        result = convert(data, "scan.pdf")

        assert [image.section_index for image in result.images if image.kind is ImageKind.PAGE] == [1, 2]
        assert "| A1 | B1 |" in result.sections[2].text

    def test_undescribed_image_page_is_reported(self):
        result = convert(builder.pdf_with_images(), "a.pdf")

        assert result.sections[1].text == ""
        assert any("1 page(s) whose text exists only as an image (2)" in warning for warning in result.warnings)

    def test_identical_scanned_pages_are_each_counted(self):
        """A scan of 12 blank-looking pages that are the same picture: the copies are described once, through the first, and
        the warning counted the pictures, not the pages — 100 such pages were '10 page(s)'."""
        result = convert(_same_scan_on_every_page(12), "scan.pdf")

        assert len(result.images) == 1
        assert ("12 page(s) whose text exists only as an image (1, 2, 3, 4, 5, 6, 7, 8, 9, 10 and more) are empty because they "
                "did not go through image description (OCR).") in result.warnings

    def test_identical_scanned_pages_left_out_by_the_image_limit_are_each_counted(self):
        from opendockit.converter import _prepare_images
        from opendockit.models import Extraction, Section, SectionKind, marker_key

        extraction = Extraction()
        with marker_key("k"):
            markers = [extraction.add_image(builder.png_bytes(400, 300, seed=1), kind=ImageKind.PAGE) for _ in range(3)]
        sections = [Section(SectionKind.PAGE, index, "", None, marker) for index, marker in enumerate(markers, start=1)]
        warnings: list[str] = []

        images, _ = _prepare_images(extraction.images, sections, ConvertOptions(max_images=0), warnings, "k")

        assert images == []
        assert warnings == ["There are many images, so only 0 were selected for description (scanned pages first). 3 page(s) "
                            "whose text exists only as an image (1, 2, 3) were left out and are empty."]

    def test_identical_scanned_pages_described_through_the_first_are_not_reported(self):
        result = described(_same_scan_on_every_page(3), "scan.pdf", FakeDescriber(answers={1: "Scanned text"}))

        assert all("Scanned text" in section.text for section in result.sections) and len(result.sections) == 3
        assert not any("whose text exists only as an image" in warning for warning in result.warnings)


def _same_scan_on_every_page(pages: int) -> bytes:
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfgen import canvas

    buffer = BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=A4)
    width, height = A4
    for _ in range(pages):
        pdf.drawImage(ImageReader(BytesIO(builder.png_bytes(600, 800, seed=21))), 0, 0, width=width, height=height)
        pdf.showPage()
    pdf.save()
    return buffer.getvalue()


class TestScansReadWithoutPictures:
    """With `decode_images=False` or `extract_images=False` no page is handed over as a picture. A scan with a file number or a
    stamp as its only text came out as that number, with no warning: whoever reads the text alone (Dify, Open WebUI,
    LightRAG, `--no-images`) could not know that the pages were missing."""

    OPTIONS = pytest.mark.parametrize("options", [{"decode_images": False}, {"extract_images": False}],
                                      ids=["no decoding", "no pictures"])
    SENTENCE = "hold little text besides pictures, and what the pictures show was not read: they may need OCR."

    def _named(self, data: bytes, options: dict) -> list[int]:
        result = convert(data, "scan.pdf", ConvertOptions(**options))
        named = [detail.pages for detail in result.warning_details if self.SENTENCE in detail.message]
        assert len(named) <= 1 and not result.images
        return list(named[0]) if named else []

    @OPTIONS
    @pytest.mark.parametrize("line", ["DOC 2026-123 / {}", "문서번호 2026-123 / {}쪽"], ids=["Latin", "Hangul"])
    def test_pages_with_a_file_number_alone_are_named(self, options, line):
        data = builder.pdf_scanned_in_strips([[line.format(page)] for page in (1, 2, 3)])

        assert self._named(data, options) == [1, 2, 3]

    @OPTIONS
    def test_the_text_is_that_of_the_default_conversion_and_has_a_code(self, options):
        data = _scan_with_text_layer([_LATIN_FRAGMENTS] * 4, table_on_last=True)

        plain = convert(data, "scan.pdf", ConvertOptions(**options))

        assert plain.text == convert(data, "scan.pdf").text and "454965" in plain.text
        assert plain.warning_codes == ["needs_ocr"] and not plain.is_empty

    @OPTIONS
    def test_a_title_over_a_photo_is_not_named(self, options):
        """A cover and a divider in a document of other pages: with pictures they are handed over, but no text is missing."""
        body = [f"Line {row} of a page that says what the report has to say about harbours and boats." for row in range(30)]
        titles = ["", "", "", "", "", "", "", "", "", "Annual report of the harbour office", "2026"]
        data = _scan_with_text_layer([titles, body, body, titles, body], dense=True, covered=[True, False, False, True, False])

        handed = [image.section_index for image in convert(data, "report.pdf").images if image.kind is ImageKind.PAGE]

        assert handed == [1, 4] and self._named(data, options) == []

    @OPTIONS
    def test_the_cover_and_the_last_page_of_a_short_document_are_not_named(self, options):
        body = [f"Line {row} of a page that says what the report has to say about harbours and boats." for row in range(30)]
        data = _scan_with_text_layer([[""] * 9 + ["Annual report"], body, [""] * 9 + ["Thank you"]], dense=True,
                                     covered=[True, False, True])

        assert self._named(data, options) == []

    @OPTIONS
    def test_a_full_page_among_sparse_ones_is_not_named(self, options):
        """The text layer is doubted by the median of the pages, so a page full of text is among those doubted."""
        body = [f"Line {row} of a page that says what the report has to say about harbours and boats." for row in range(40)]
        data = _scan_with_text_layer([_LATIN_FRAGMENTS] * 4 + [body], dense=True)

        assert self._named(data, options) == [1, 2, 3, 4]

    @OPTIONS
    @pytest.mark.parametrize("angle", [20, 90], ids=["slanted", "sideways"])
    def test_a_turned_title_over_a_photo_is_not_named(self, options, angle):
        """Such text is not among the lines of the page, of which the page number alone was looked at."""
        from reportlab.lib.utils import ImageReader
        from reportlab.pdfgen import canvas

        buffer = BytesIO()
        pdf = canvas.Canvas(buffer, pagesize=(595, 842))
        pdf.drawImage(ImageReader(BytesIO(builder.png_bytes(600, 800))), 0, 0, 595, 842)
        pdf.drawString(290, 30, "12")
        pdf.translate(300, 400)
        pdf.rotate(angle)
        pdf.drawString(0, 0, "Annual report of the harbour office")
        pdf.save()

        assert "Annual report" in convert(buffer.getvalue(), "a.pdf", ConvertOptions(**options)).text
        assert self._named(buffer.getvalue(), options) == []

    @OPTIONS
    def test_a_long_form_value_is_text(self, options):
        from reportlab.lib.utils import ImageReader
        from reportlab.pdfgen import canvas

        buffer = BytesIO()
        pdf = canvas.Canvas(buffer, pagesize=(595, 842))
        pdf.drawImage(ImageReader(BytesIO(builder.png_bytes(400, 200))), 72, 700, 40, 20)
        pdf.acroForm.textfield(name="Report", value="What happened on the boat. " * 30, maxlen=2000, fieldFlags="multiline",
                               x=72, y=100, width=400, height=500)
        pdf.save()

        assert self._named(buffer.getvalue(), options) == []

    @OPTIONS
    def test_a_certificate_of_one_page_is_not_named(self, options):
        lines = ["", "", "", "", "", "", "", "", "Certificate of participation", "Kim Example", "Five kilometres in 36 minutes"]

        assert self._named(_scan_with_text_layer([lines], dense=True), options) == []

    @OPTIONS
    @pytest.mark.parametrize("row", [0, 42], ids=["top", "bottom"])
    def test_a_scanned_page_with_a_stamp_in_its_margin_is_named_among_other_pages(self, options, row):
        """A signed page scanned into a typed document."""
        body = [f"Line {row} of a page that says what the report has to say about harbours and boats." for row in range(30)]
        data = _scan_with_text_layer([body, body, [""] * row + ["Attachment 7"], body], dense=True,
                                     covered=[False, False, True, False])

        assert self._named(data, options) == [3]

    @OPTIONS
    def test_the_pages_are_those_handed_over_with_pictures(self, options):
        """A text layer of Latin fragments over a scan (more than 100 characters a page), a page of it with a ruled table."""
        data = _scan_with_text_layer([_LATIN_FRAGMENTS] * 4, table_on_last=True)

        handed = [image.section_index for image in convert(data, "scan.pdf").images if image.kind is ImageKind.PAGE]

        assert self._named(data, options) == handed == [1, 2, 3]

    @OPTIONS
    def test_a_scan_with_its_text_layer_is_not_named(self, options):
        lines = [f"한글 OCR 글자층 {row + 1}번째 줄: 스캔 문서를 문자 인식한 결과가 얹혀 있습니다." for row in range(12)]

        assert self._named(builder.pdf_scanned_in_strips([lines, lines]), options) == []

    @OPTIONS
    def test_little_text_beside_pictures_that_do_not_cover_the_page_is_not_named(self, options):
        data = builder.pdf_scanned_in_strips([["사진 넉 장 아래 설명 글입니다."]], strips=4, gap=12)

        assert self._named(data, options) == []

    @OPTIONS
    def test_a_picture_and_the_values_of_a_form_are_named(self, options):
        """The page has no text but what was filled in, and the picture does not cover it. Without the values it is named as
        a page that needs OCR, and with pictures it is handed over."""
        from reportlab.lib.utils import ImageReader
        from reportlab.pdfgen import canvas

        buffer = BytesIO()
        pdf = canvas.Canvas(buffer, pagesize=(595, 842))
        pdf.drawImage(ImageReader(BytesIO(builder.png_bytes(400, 200))), 72, 500, 200, 100)
        pdf.acroForm.textfield(name="Name", value="Kim Example", x=72, y=300, width=200, height=20)
        pdf.save()

        assert self._named(buffer.getvalue(), options) == [1]

    @OPTIONS
    def test_a_page_without_any_text_keeps_its_own_warning(self, options):
        result = convert(builder.pdf_scanned_in_strips([[], ["COPY"]]), "scan.pdf", ConvertOptions(**options))

        assert result.warnings == [
            "1 page(s) (1) whose text exists only as images are empty because they need OCR.",
            f"1 PDF page(s) (2) {self.SENTENCE}"]

    def test_nothing_is_said_when_the_pages_are_handed_over(self):
        result = convert(builder.pdf_scanned_in_strips([["COPY"]]), "scan.pdf")

        assert result.images and not any(self.SENTENCE in warning for warning in result.warnings)


class TestDescribeImages:
    def test_failure_keeps_placeholder_and_warns(self):
        result = described(builder.png_bytes(), "a.png", FakeDescriber(fail_ids={1}))

        assert result.text == "[Image]"
        assert any("could not be described (the vision model call failed)" in warning for warning in result.warnings)

    def test_describing_again_retries_only_failed_images_and_clears_warning(self):
        """Only the failed images are asked about again. Previously, calling again re-invoked everything including the images that
        had succeeded, and the failure warning stayed."""
        first = described(builder.docx_with_images(), "a.docx", FakeDescriber(fail_ids={1}))
        retry = FakeDescriber(answers={1: "다시 읽은 차트"})

        second = asyncio.run(describe_images(first, retry))

        assert [image.failed for image in first.images] == [True, False]
        assert [image.id for image in retry.seen] == [1]
        assert "[Image] 다시 읽은 차트" in second.text and "[Image] 설명 3" in second.text
        assert not any("could not be described" in warning for warning in second.warnings)

    def test_skip_answer_removes_decorative_figure(self):
        """Checked with a picture that has no alt text (#3, in the table cell). With alt text it stays
        (TestDecorativePictureWithAltText)."""
        result = described(builder.docx_with_images(), "a.docx", FakeDescriber(answers={3: "SKIP"}))

        assert "| 사진 |  |" in result.text

    @pytest.mark.parametrize("answer", ["SKIP", "SKIP.", "(SKIP)", "`SKIP`", "skip", "**SKIP**", "(판독 불가)"])
    def test_skip_answer_variants_count_as_decorative(self, answer):
        """The real gpt-4o-mini once answered in a decorated form like '(SKIP)' and those characters went into the text."""
        result = described(builder.docx_with_images(), "a.docx", FakeDescriber(answers={3: answer}))

        assert "SKIP" not in result.text.upper()
        assert "| 사진 |  |" in result.text
        assert result.images[1].decorative

    @pytest.mark.parametrize("answer", ["", None, "```\n```"], ids=["empty", "none", "fence-only"])
    def test_completely_empty_answer_for_a_figure_is_a_failure_not_a_decoration(self, answer):
        """A blank answer (`""`, None) was treated as decoration like SKIP and the picture was removed without a warning. SKIP is the
        model's verdict, but a blank answer is not an answer (a truncated response, empty content). As for a standalone image
        (`test_empty_answer_for_uploaded_image_is_reported_as_failed`), it is left as a failure so that calling again retries.
        SKIP-like verdicts remain decoration."""
        result = described(builder.docx_with_images(), "a.docx", FakeDescriber(answers={3: answer}))

        assert result.images[1].failed and not result.images[1].decorative
        assert "| 사진 | [Image] |" in result.text
        assert any("could not be described" in warning for warning in result.warnings)

    @pytest.mark.parametrize("answer", ["SKIP", "(판독 불가)", "**SKIP**"])
    def test_skip_answer_for_an_uploaded_image_is_a_failure(self, answer):
        """A standalone image gets a prompt that does not allow SKIP, but when the model answered SKIP those characters became the
        text. Like a blank answer, it is a failure."""
        result = described(builder.png_bytes(), "a.png", FakeDescriber(answers={1: answer}))

        assert result.text == "[Image]"
        assert result.images[0].failed and not result.images[0].decorative
        assert any("could not be described" in warning for warning in result.warnings)

    def test_skip_answer_for_a_scanned_page_is_a_failure(self):
        """When SKIP came back for a scanned page, `<!-- Text read from image -->\nSKIP` became the text."""
        describer = FakeDescriber(answers={2: "SKIP"})

        result = described(builder.pdf_with_images(), "a.pdf", describer)

        assert describer.seen[1].kind is ImageKind.PAGE
        assert "SKIP" not in result.text
        assert result.images[1].failed
        assert any("could not be described" in warning for warning in result.warnings)

    def test_strips_code_fence_lines_inside_description(self):
        """The real gpt-4o-mini wrapped only the body after the first-line summary in ```. A code block inside a quote block is
        noise to the LLM."""
        answer = "영수증\n\n```\n합계 265,000\n```"

        result = described(builder.png_bytes(), "a.png", FakeDescriber(answers={1: answer}))

        assert result.text == "> [Image] 영수증\n>\n> 합계 265,000"

    def test_strips_code_fence_wrapping(self):
        result = described(builder.png_bytes(), "a.png", FakeDescriber(answers={1: "```markdown\n표 설명\n```"}))

        assert result.text == "> [Image] 표 설명"

    def test_describes_every_image_by_default(self):
        """The default is unlimited. Real Hangul (HWP) documents often had more than 30 pictures (51, 32), and the content of
        pictures cut off by the limit was lost entirely. Only callers that want to bound the cost pass max_images."""
        from docx import Document
        from docx.shared import Inches

        document = Document()
        for seed in range(1, 36):
            document.add_paragraph(f"문단 {seed}").add_run().add_picture(BytesIO(builder.png_bytes(seed=seed)),
                                                                        width=Inches(1))
        buffer = BytesIO()
        document.save(buffer)

        result = convert(buffer.getvalue(), "a.docx")

        assert len(result.images) == 35
        assert not any("selected for description" in warning for warning in result.warnings)

    def test_caps_number_of_images_with_warning(self):
        result = convert(builder.docx_with_images(), "a.docx", ConvertOptions(max_images=1))

        assert len(result.images) == 1
        assert any("only 1 were selected for description" in warning for warning in result.warnings)

    def test_char_count_includes_image_descriptions_once_described(self):
        """The character count includes the text inside pictures (descriptions). It is counted again once descriptions are filled in."""
        original = convert(builder.png_bytes(), "a.png")

        updated = asyncio.run(describe_images(original, FakeDescriber()))

        assert original.char_count == len("[Image]")
        assert updated.char_count == len(updated.text) > original.char_count

    def test_description_stops_once_the_character_limit_is_exceeded(self):
        """If the limit is exceeded while filling in picture descriptions, the remaining pictures are not sent to the vision model."""
        describer = FakeDescriber(answers=dict.fromkeys(range(1, 13), "가" * 200))

        result = asyncio.run(aconvert(_docx_with_pictures(12), "a.docx", ConvertOptions(max_chars=700),
                                      describer=describer, max_concurrency=1))

        assert result.exceeded
        assert result.char_count > 700
        assert len(describer.seen) < 12

    def test_placeholders_of_images_that_turn_out_decorative_do_not_count_against_the_limit(self):
        """When a picture is judged decorative, the `[Image]` in its place is removed and the character count goes down. Deciding
        "exceeded" from the length before description (placeholders included) or from a midway length blocks a document that is
        within the limit once everything is done (in the real-file check a document with N = L came out as exceeded)."""
        data = _docx_with_pictures(6)
        everything_decorative = dict.fromkeys(range(1, 7), "SKIP")
        final = asyncio.run(aconvert(data, "a.docx", ConvertOptions(max_chars=None),
                                     describer=FakeDescriber(answers=everything_decorative))).char_count
        before = convert(data, "a.docx", ConvertOptions(max_chars=None)).char_count
        describer = FakeDescriber(answers=everything_decorative)

        result = asyncio.run(aconvert(data, "a.docx", ConvertOptions(max_chars=final), describer=describer))

        assert final < before, "this test is meaningful only for a document that shrinks when placeholders are removed"
        assert not result.exceeded
        assert result.char_count == final
        assert len(describer.seen) == 6

    def test_retry_does_not_count_already_described_images_twice(self):
        """When only the failed pictures are described again, adding the characters of already-described pictures once more makes a
        document within the limit exceed it."""
        answers = dict.fromkeys(range(1, 7), "가" * 100)
        first = asyncio.run(aconvert(_docx_with_pictures(6), "a.docx", ConvertOptions(max_chars=1_000),
                                     describer=FakeDescriber(answers=answers, fail_ids={1})))

        second = asyncio.run(describe_images(first, FakeDescriber(answers=answers)))

        assert not first.exceeded
        assert not second.exceeded
        assert second.char_count == len(second.text) < 1_000

    def test_images_are_not_described_when_the_text_alone_exceeds_the_limit(self):
        describer = FakeDescriber()

        result = described(builder.docx_with_images(), "a.docx", describer, max_chars=5)

        assert result.exceeded
        assert describer.seen == []

    def test_picture_in_vertically_merged_cell_is_described_once(self):
        """Repeating the value of a vertically merged cell copied the picture placeholder into every row too, so the same description
        went in as many times as there were rows."""
        import base64

        encoded = base64.b64encode(builder.png_bytes(200, 120, seed=1)).decode()
        rows = "".join(f"<tr><td>행 {row}</td></tr>" for row in range(1, 4))
        html = f'<table><tr><td rowspan="4"><img src="data:image/png;base64,{encoded}"> 분류</td><td>행 0</td></tr>{rows}</table>'

        result = described(html.encode(), "a.html")

        assert result.text.count("설명 1") == 1
        assert result.text.count("분류") == 4

    @pytest.mark.parametrize("answer", [[{"type": "text", "text": "막대 "}, {"type": "image_url"}, "차트"]],
                             ids=["content_blocks"])
    def test_describer_answer_given_as_content_blocks_is_joined(self, answer):
        """The `content` of a LangChain chat model can be a list of text parts. It was taken as is and the whole conversion died with
        an AttributeError."""
        describer = FakeDescriber(answers={1: answer})

        result = described(builder.png_bytes(), "a.png", describer)

        assert result.text == "> [Image] 막대 차트"

    @pytest.mark.parametrize("answer", [42, {"text": "x"}, [object()]], ids=["number", "dict", "unknown_block"])
    def test_describer_answer_that_is_not_text_fails_only_that_image(self, answer):
        describer = FakeDescriber(answers={1: answer})

        result = described(builder.docx_with_images(), "a.docx", describer)

        assert [image.failed for image in result.images] == [True, False]
        assert "[Image] 설명 3" in result.text
        assert any("could not be described (the vision model call failed)" in warning for warning in result.warnings)

    def test_does_not_mutate_original_result(self):
        original = convert(builder.png_bytes(), "a.png")

        updated = asyncio.run(describe_images(original, FakeDescriber()))

        assert original.text == "[Image]"
        assert updated.text.startswith("> [Image] 설명 1")


@needs_openai_extra
class TestOpenAIImageDescriber:
    def test_sends_prompt_context_and_image_as_data_url(self):
        class FakeChatModel:
            def __init__(self):
                self.messages = None

            async def ainvoke(self, messages):
                from langchain_core.messages import AIMessage

                self.messages = messages
                return AIMessage(content="막대 차트")

        model = FakeChatModel()
        describer = OpenAIImageDescriber(model, detail="low")
        image = convert(builder.docx_with_images(), "a.docx").images[0]

        answer = asyncio.run(describer.describe(image))

        text_part, image_part = model.messages[0].content
        assert answer == "막대 차트"
        assert "차트 앞 문단입니다." in text_part["text"] and "분기별 매출 차트" in text_part["text"]
        assert image_part["image_url"]["url"].startswith("data:image/jpeg;base64,")
        assert image_part["image_url"]["detail"] == "low"


def _docx_with_pictures(count: int) -> bytes:
    from docx import Document
    from docx.shared import Inches

    document = Document()
    for seed in range(1, count + 1):
        document.add_paragraph(f"문단 {seed}").add_run().add_picture(BytesIO(builder.png_bytes(seed=seed)), width=Inches(1))
    buffer = BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def _hwp_container(streams):
    """A real OLE container holding the streams of an HWP document."""
    return builder.ole_file(streams)


@needs_openai_extra
def test_openai_describer_uses_separate_http_client_per_event_loop(monkeypatch):
    """The default async HTTP client of langchain_openai is a process-global cache, so it is bound to the event loop that first used
    it. In workers and scripts that call asyncio.run several times, the second call failed with 'Event loop is closed'."""
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    describer = OpenAIImageDescriber()

    async def current_model():
        return describer._chat_model()

    first, second = asyncio.run(current_model()), asyncio.run(current_model())

    assert first is not second
    assert first.http_async_client is not None
    assert first.http_async_client is not second.http_async_client


@needs_openai_extra
def test_openai_describer_closes_the_http_client_of_the_current_event_loop(monkeypatch):
    """There was no way to close the HTTP client created per event loop, so connections stayed open after the loop ended."""
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    describer = OpenAIImageDescriber()

    async def use_and_close():
        client = describer._chat_model().http_async_client
        await describer.aclose()
        return client, describer._chat_model().http_async_client

    closed, fresh = asyncio.run(use_and_close())

    assert closed.is_closed
    assert fresh is not closed and not fresh.is_closed


def test_closing_a_describer_built_around_a_given_model_leaves_that_model_alone():
    """The client of a model passed in (a LangChain chat model built by the caller) belongs to the caller, so it is not closed."""
    model = ScriptedChatModel("막대 차트")
    describer = OpenAIImageDescriber(model)

    asyncio.run(describer.aclose())

    assert describer._chat_model() is model


def _html_with_one_figure() -> bytes:
    """HTML with a single picture (a body figure). Used to run end to end (`describe_images`) with a stand-in model whose
    answers, including the text-check answer, are scripted in order."""
    import base64

    uri = "data:image/png;base64," + base64.b64encode(builder.png_bytes()).decode()
    return f'<html><body><p>분기 매출 차트</p><img src="{uri}"><p>끝</p></body></html>'.encode()


class ScriptedChatModel:
    """Stand-in chat model that returns scripted answers in order."""

    def __init__(self, *answers):
        self.answers = list(answers)
        self.prompts = []

    async def ainvoke(self, messages):
        from langchain_core.messages import AIMessage

        self.prompts.append(messages[0].content[0]["text"])
        return AIMessage(content=self.answers.pop(0))


@needs_openai_extra
class TestNoContentSecondOpinion:
    """The real gpt-4o-mini answered '(판독 불가)' (illegible) about a third of the time even for pictures of sharp text. Trusting
    that answer alone and removing the picture as decoration loses the content, so a "no information" answer is followed by
    one more text-only check query."""

    def _figure(self):
        return convert(builder.docx_with_images(), "a.docx").images[0]

    @pytest.mark.parametrize("first", ["(판독 불가)", "SKIP", "", "빈 이미지", '"빈 이미지."', "내용 없음", "Blank image",
                                       "비어 있는 이미지.\n\nSKIP", "이 이미지는 비어 있는 도식 또는 그래픽입니다."])
    def test_second_pass_recovers_text_after_false_no_content(self, first):
        """The real model also gave short answers claiming emptiness, such as '빈 이미지' (empty image), for pictures of text 1–2
        times out of 12."""
        model = ScriptedChatModel(first, "FIG 4411")

        answer = asyncio.run(OpenAIImageDescriber(model).describe(self._figure()))

        assert answer == "FIG 4411"
        assert len(model.prompts) == 2 and "NONE" in model.prompts[1]

    def test_both_passes_empty_means_decorative(self):
        model = ScriptedChatModel("SKIP", "NONE")

        answer = asyncio.run(OpenAIImageDescriber(model).describe(self._figure()))

        assert answer == "SKIP"

    @pytest.mark.parametrize("answers", [("", ""), ("   ", "\n"), ("SKIP", ""), ("(판독 불가)", ""), ("", "NONE"),
                                         ("", "```\n```")])
    def test_empty_answer_in_either_pass_is_a_failure_not_a_decoration(self, answers):
        """A blank answer is not an answer (a truncated response, empty content). When the first answer was blank and the text
        check was blank too, `is_no_content("")` made it SKIP and the picture was removed without a warning. Decoration is only
        for when both passes **answered** "no text"; if either is blank it is left as a failure so that calling again asks again
        (the same as the blank-answer rule of `describe_images`). The same goes when only the text check is blank — the
        "illegible" of the first answer was not confirmed."""
        model = ScriptedChatModel(*answers)
        result = convert(_html_with_one_figure(), "a.html")

        described_result = asyncio.run(describe_images(result, OpenAIImageDescriber(model)))

        image = described_result.images[0]
        assert image.failed and not image.decorative and image.description is None
        assert "[Image]" in described_result.text
        assert any("could not be described" in warning for warning in described_result.warnings)

    def test_empty_first_answer_with_text_found_by_the_second_pass_uses_that_text(self):
        model = ScriptedChatModel("", "FIG 4411")
        result = convert(_html_with_one_figure(), "a.html")

        described_result = asyncio.run(describe_images(result, OpenAIImageDescriber(model)))

        assert described_result.images[0].description == "FIG 4411"

    @pytest.mark.parametrize("answer", ["막대 차트", "빈 칸이 비어 있는 신청서 양식. " + "| 항목 | 값 |\n" * 8])
    def test_normal_answer_needs_no_second_pass(self, answer):
        """Even if a long description contains '비어 있' ("is empty") — a description of a blank form, say — no text check is made."""
        model = ScriptedChatModel(answer)

        asyncio.run(OpenAIImageDescriber(model).describe(self._figure()))

        assert len(model.prompts) == 1

    def test_substantive_first_answer_is_not_replaced_by_the_text_check(self):
        """A short chart description with just one value "(판독 불가)" (illegible) was replaced wholesale by the text check's list
        of text ("매출 120 135") and the chart summary was lost. If everything the text check found is already in the first
        answer, the first answer did read the picture."""
        first = "분기별 매출 막대 차트: 1분기 120, 2분기 135, 3분기 (판독 불가)"
        model = ScriptedChatModel(first, "매출\n120\n135")

        answer = asyncio.run(OpenAIImageDescriber(model).describe(self._figure()))

        assert answer == first

    def test_text_check_adds_what_a_substantive_first_answer_missed(self):
        """When the first answer read the picture (it shares text with the text check) but missed some text, both are kept.
        Dropping the first answer loses the summary; dropping the text check loses the text."""
        first = "신청서 양식: 성명 칸 비어 있음"
        model = ScriptedChatModel(first, "신청서\n성명\n접수번호 A-17")

        answer = asyncio.run(OpenAIImageDescriber(model).describe(self._figure()))

        assert answer == f"{first}\n\n신청서\n성명\n접수번호 A-17"


class TestResourceBounds:
    """Paths where memory and time balloon while hardly any text is produced. Resources run out before the character limit
    (`max_chars`) kicks in."""

    def test_hwpx_picture_referenced_many_times_is_read_once(self, monkeypatch):
        """The same picture was inflated from the ZIP again for every reference, so a 43KB document referring 80 times to one 40MB
        picture used 3.4GB."""
        import zipfile

        data = _hwpx_with_repeated_picture(references=20)
        reads = []
        original_read = zipfile.ZipFile.read

        def counting_read(self, name, *args, **kwargs):
            reads.append(name if isinstance(name, str) else name.filename)
            return original_read(self, name, *args, **kwargs)

        monkeypatch.setattr(zipfile.ZipFile, "read", counting_read)

        result = convert(data, "a.hwpx")

        assert result.text.count("앞 글") == 20
        assert reads.count("BinData/image1.bmp") == 1

    def test_hwpx_picture_that_cannot_be_inflated_is_skipped(self):
        """A broken compression stream in one picture does not reject the whole document (the same rule as HWP)."""
        data = bytearray(_hwpx_with_repeated_picture(references=1))
        start = data.find(b"BinData/image1.bmp") + len("BinData/image1.bmp")  # first occurrence is the local header; the compressed content follows
        data[start + 10:start + 30] = b"\xff" * 20

        result = convert(bytes(data), "a.hwpx")

        assert result.text == "앞 글"
        assert not result.images

    @pytest.mark.parametrize("streamed", [False, True], ids=["full-load", "streamed"])
    def test_xlsx_picture_referenced_many_times_is_read_once(self, monkeypatch, streamed):
        """A 56KB xlsx whose drawing XML referred to one picture 40 times used 1.2GB. Both openpyxl (full load) and direct reading
        (streaming) inflated the picture file again for each reference. In full load, if the size summed over all references
        exceeds the decompression limit, the workbook is read by streaming."""
        import zipfile

        from opendockit.extractors import spreadsheet

        if streamed:
            monkeypatch.setattr(spreadsheet, "_FULL_LOAD_MAX_SHEET_BYTES", 0)
        picture = builder.png_bytes(600, 600, image_format="BMP")
        data = _xlsx_with_repeated_picture(picture, references=12)
        reads = []
        original_read = zipfile.ZipFile.read

        def counting_read(self, name, *args, **kwargs):
            reads.append(name if isinstance(name, str) else name.filename)
            return original_read(self, name, *args, **kwargs)

        monkeypatch.setattr(zipfile.ZipFile, "read", counting_read)

        result = convert(data, "a.xlsx", ConvertOptions(max_uncompressed_bytes=len(picture) * 4))

        assert "| a | 1 |" in result.text
        assert reads.count("xl/media/image1.png") == 1

    @pytest.mark.parametrize("variant", ["single-quotes", "spaces", "char-reference", "drawing-elsewhere"])
    def test_xlsx_picture_reference_count_cannot_be_dodged(self, monkeypatch, variant):
        """References were counted only with a double-quote regex and the xl/drawings/ path, which could be dodged with single
        quotes, spaces, character references or a drawing file at another path (a 33KB file used 2.4GB). Like openpyxl, the
        sheet relationships are followed and attribute values are read by XML rules."""
        import zipfile

        picture = builder.png_bytes(600, 600, image_format="BMP")
        data = _xlsx_with_repeated_picture(picture, references=12)
        if variant == "drawing-elsewhere":
            data = _rename_part(data, "xl/drawings/drawing1.xml", "xl/pics/drawing1.xml")
        else:
            replacement = {"single-quotes": "r:embed='rId1'", "spaces": 'r:embed = "rId1"',
                           "char-reference": 'r:embed="rI&#100;1"'}[variant]
            data = builder.zip_with(data, edit={"xl/drawings/drawing1.xml": lambda xml: xml.replace('r:embed="rId1"', replacement)})
        reads = []
        original_read = zipfile.ZipFile.read

        def counting_read(self, name, *args, **kwargs):
            reads.append(name if isinstance(name, str) else name.filename)
            return original_read(self, name, *args, **kwargs)

        monkeypatch.setattr(zipfile.ZipFile, "read", counting_read)

        convert(data, "a.xlsx", ConvertOptions(max_uncompressed_bytes=len(picture) * 4))

        assert reads.count("xl/media/image1.png") <= 1

    def test_pdf_figure_on_a_huge_page_renders_only_its_own_area(self, monkeypatch):
        """To crop one picture the whole page was rendered at up to 4x, which used 9.4GB on an 8000pt page; on larger pages the
        picture was dropped without a warning."""
        from reportlab.lib.utils import ImageReader
        from reportlab.pdfgen import canvas


        pixels = _record_rendered_pixels(monkeypatch)
        buffer = BytesIO()
        pdf = canvas.Canvas(buffer, pagesize=(2000, 2000))
        pdf.drawString(72, 1900, "text")
        pdf.drawImage(ImageReader(BytesIO(builder.png_bytes(800, 400, seed=13))), 300, 1500, width=200, height=100)
        pdf.save()

        result = convert(buffer.getvalue(), "a.pdf")

        assert len(result.images) == 1
        assert result.images[0].width >= 798, "the picture area is still rendered at the original pixel size"
        assert max(pixels) <= _pdf_figures._MAX_RENDER_PIXELS

    def test_pdf_scanned_huge_page_is_rendered_within_the_pixel_cap(self, monkeypatch):
        from reportlab.lib.utils import ImageReader
        from reportlab.pdfgen import canvas


        pixels = _record_rendered_pixels(monkeypatch)
        buffer = BytesIO()
        pdf = canvas.Canvas(buffer, pagesize=(4000, 4000))
        pdf.drawImage(ImageReader(BytesIO(builder.png_bytes(800, 800, seed=14))), 0, 0, width=4000, height=4000)
        pdf.save()

        result = convert(buffer.getvalue(), "a.pdf")

        assert [image.kind for image in result.images] == [ImageKind.PAGE]
        assert max(pixels) <= _pdf_figures._MAX_RENDER_PIXELS

    @staticmethod
    def _pictures_on_huge_pages(size: int, pages: int = 1) -> tuple[bytes, list[tuple[float, float, float, float]]]:
        """`pages` pages of 2,600pt (past the pixel cap at the default scale), each with `size` × `size` distinct small pictures,
        and the pictures' boxes (from the top left of the page)."""
        from reportlab.lib.utils import ImageReader
        from reportlab.pdfgen import canvas

        side = 2600.0
        cell = side / size
        buffer = BytesIO()
        pdf = canvas.Canvas(buffer, pagesize=(side, side))
        boxes = []
        for page in range(pages):
            for number in range(size * size):
                x, y = number % size * cell + 2, number // size * cell + 2
                color = Image.new("RGB", (8, 8), (number % 251, page * 60, 90))
                picture = BytesIO()
                color.save(picture, "PNG")
                pdf.drawImage(ImageReader(BytesIO(picture.getvalue())), x, y, cell - 4, cell - 4)
                if page == 0:
                    boxes.append((x, side - y - (cell - 4), x + cell - 4, side - y))
            pdf.showPage()
        pdf.save()
        return buffer.getvalue(), boxes

    def test_pictures_of_a_huge_page_open_it_once(self, monkeypatch):
        """Each picture of a page past the pixel cap is drawn on its own, and the page was opened again for every one of them.
        The page is now opened once for its pictures and closed when the next page is drawn, when drawing fails and when the
        renderer is closed; the pictures are the same as from a page opened afresh."""
        import pypdfium2 as pdfium

        from opendockit import ConvertOptions

        class Page:
            def __init__(self, page, opened):
                self._page, self.closed = page, False
                opened.append(self)

            def __getattr__(self, name):
                return getattr(self._page, name)

            def close(self):
                self.closed = True
                self._page.close()

        class Document:
            def __init__(self, document):
                self._document, self.opened = document, []

            def __getitem__(self, index):
                return Page(self._document[index], self.opened)

            def close(self):
                self._document.close()

        data, boxes = self._pictures_on_huge_pages(4, pages=2)
        boxes = boxes[:6]

        def fresh(index, box):
            renderer = _pdf_figures._PageRenderer(data, ConvertOptions())
            try:
                return renderer.render(index, box)
            finally:
                renderer.close()

        expected = [fresh(0, box) for box in boxes] + [fresh(1, box) for box in boxes[:3]]
        renderer = _pdf_figures._PageRenderer(data, ConvertOptions())
        document = renderer._document = Document(renderer._document)
        drawn = [renderer.render(0, box) for box in boxes] + [renderer.render(1, box) for box in boxes[:3]]

        assert drawn == expected and all(drawn)
        assert len(document.opened) == 2 and document.opened[0].closed and not document.opened[1].closed

        render_bitmap = _pdf_figures._render_bitmap

        def failing(*args, **kwargs):
            raise pdfium.PdfiumError("drawing failed")

        monkeypatch.setattr(_pdf_figures, "_render_bitmap", failing)
        assert renderer.render(1, boxes[0]) is None
        assert document.opened[1].closed
        monkeypatch.setattr(_pdf_figures, "_render_bitmap", render_bitmap)
        assert renderer.render(1, boxes[1]) == fresh(1, boxes[1])
        assert len(document.opened) == 3

        renderer.close()
        assert all(page.closed for page in document.opened)

    @pytest.mark.timing
    def test_pictures_of_a_huge_page_take_linear_time(self):
        """A ruled grid with a picture in each of 3,600 cells (a 3,400pt page) spent 26 seconds opening the page once per
        picture."""
        from opendockit import ConvertOptions

        spent = []
        for size in (20, 60):
            data, boxes = self._pictures_on_huge_pages(size)
            timer = Fastest()
            for _ in timer:
                renderer = _pdf_figures._PageRenderer(data, ConvertOptions())  # anew: it keeps the page it drew from open
                try:
                    with timer:
                        assert all(renderer.render(0, box) for box in boxes)
                finally:
                    renderer.close()
            spent.append(timer.seconds)
        small, large = spent

        assert large < 12 * small + 0.5  # 9 times the pictures: 27 times as long when every picture opened the page again

    def test_describing_many_images_does_not_reassemble_the_document_for_each(self, monkeypatch):
        """The whole document was reassembled to check the limit each time one picture finished, so it slowed down with the square
        of the number of pictures (25 seconds for 3,332 pictures). While there is certainly headroom to the limit, no assembly
        is done."""
        from opendockit import describe as describe_module

        data = _docx_with_pictures(60)
        calls = []
        original_render = describe_module.render

        def counting_render(result):
            calls.append(1)
            return original_render(result)

        monkeypatch.setattr(describe_module, "render", counting_render)

        result = asyncio.run(aconvert(data, "a.docx", ConvertOptions(max_chars=500_000), describer=FakeDescriber()))

        assert not result.exceeded
        assert result.text.count("> [Image] 설명") == 60
        assert len(calls) <= 3

    @pytest.mark.parametrize("limit", [400, 700, 1_000, 1_300])
    def test_description_stops_at_exactly_the_image_that_crosses_the_limit(self, limit):
        """Even when assembly is skipped the stopping point must be the same: it stops at the k-th picture, the first k for which
        describing the first k pictures and removing the rest goes over the limit (this test also passes on the code before the
        fix — it pins behavior that must not change)."""
        from dataclasses import replace

        from opendockit.converter import render

        data = _docx_with_pictures(12)
        answers = {image_id: "가" * (20 + 15 * image_id) for image_id in range(1, 13)}
        base = convert(data, "a.docx", ConvertOptions(max_chars=limit))
        expected = next(count for count in range(1, 13) if render(replace(base, images=[
            replace(image, description=answers[image.id]) if index < count else replace(image, decorative=True)
            for index, image in enumerate(base.images)])).exceeded)
        describer = FakeDescriber(answers=answers)

        result = asyncio.run(describe_images(base, describer, max_concurrency=1))

        assert result.exceeded
        assert sum(1 for image in result.images if image.description) == expected
        assert len(describer.seen) == expected, "no call is sent once the limit is crossed"

    @pytest.mark.parametrize("max_concurrency", [1, 4])
    @pytest.mark.parametrize("waits", [True, False], ids=["describer that waits", "describer that never waits"])
    def test_no_call_is_sent_once_the_limit_is_known_to_be_exceeded(self, max_concurrency, waits):
        """The call waiting for a slot was sent as soon as the answer that crossed the limit freed one, before that answer
        was counted: one paid call per slot after the limit was known, and every remaining picture with a describer that
        answers without waiting. Only the calls already under way when the limit was crossed are sent; the descriptions
        kept are the same."""
        from dataclasses import replace

        from opendockit.converter import render

        base = convert(_docx_with_pictures(12), "a.docx", ConvertOptions(max_chars=700))
        answers = {image_id: "가" * (20 + 15 * image_id) for image_id in range(1, 13)}
        expected = next(count for count in range(1, 13) if render(replace(base, images=[
            replace(image, description=answers[image.id]) if index < count else replace(image, decorative=True)
            for index, image in enumerate(base.images)])).exceeded)
        calls = []

        class Describer:
            async def describe(self, image):
                calls.append(image.id)
                if waits:
                    await asyncio.sleep(0)
                return answers[image.id]

        result = asyncio.run(describe_images(base, Describer(), max_concurrency=max_concurrency))

        assert result.exceeded
        assert sum(1 for image in result.images if image.description) == expected
        assert len(calls) <= expected + (max_concurrency - 1 if waits else 0)

    def test_an_error_after_an_answer_ends_the_call_without_waiting_for_the_others(self, monkeypatch):
        """An error that taking an answer in does not catch ends `describe_images` at once and cancels the calls still under way,
        as the loop that took the answers one by one did; waiting for every call first held the error back until the slowest
        answer came."""
        import opendockit.describe as describe_module

        strip = describe_module._strip_code_fence

        def broken(text):
            if text == "boom":
                raise RuntimeError("broken")
            return strip(text)

        monkeypatch.setattr(describe_module, "_strip_code_fence", broken)
        base = convert(_docx_with_pictures(4), "a.docx")
        cancelled = []

        class Describer:
            async def describe(self, image):
                if image.id == 1:
                    return "boom"
                try:
                    await asyncio.Event().wait()   # never answers
                except asyncio.CancelledError:
                    cancelled.append(image.id)
                    raise
                return "never"

        async def run():
            return await asyncio.wait_for(describe_images(base, Describer(), max_concurrency=4), timeout=10)

        with pytest.raises(RuntimeError):
            asyncio.run(run())
        assert sorted(cancelled) == [2, 3, 4]

    @pytest.mark.parametrize("limit", [700, 1_300, 2_000])
    def test_description_stops_at_the_same_image_when_a_placeholder_appears_more_than_once(self, limit):
        """When the placeholder of one picture appears several times, its description goes in that many times. Counting the bound
        on one picture's increase only once kept calling past the limit while assembly was skipped (the stopping point must be
        the same as when assembling every time)."""
        from dataclasses import replace

        from opendockit.converter import render

        converted = convert(_docx_with_pictures(12), "a.docx", ConvertOptions(max_chars=limit))
        pattern = re.compile(r"(⟦IMG:[0-9a-f]+:\d+⟧)")
        base = render(replace(converted, sections=[replace(section, template=pattern.sub(r"\1 \1 \1", section.template))
                                                   for section in converted.sections]))
        answers = {image_id: "가" * (20 + 15 * image_id) for image_id in range(1, 13)}
        expected = next(count for count in range(1, 13) if render(replace(base, images=[
            replace(image, description=answers[image.id]) if index < count else replace(image, decorative=True)
            for index, image in enumerate(base.images)])).exceeded)
        describer = FakeDescriber(answers=answers)

        result = asyncio.run(describe_images(base, describer, max_concurrency=1))

        assert result.exceeded
        assert sum(1 for image in result.images if image.description) == expected


def _record_rendered_pixels(monkeypatch) -> list[int]:
    import pypdfium2 as pdfium

    pixels = []
    original_render = pdfium.PdfPage.render

    def recording_render(self, *args, **kwargs):
        bitmap = original_render(self, *args, **kwargs)
        pixels.append(bitmap.width * bitmap.height)
        return bitmap

    monkeypatch.setattr(pdfium.PdfPage, "render", recording_render)
    return pixels


def _hwpx_with_repeated_picture(references: int) -> bytes:
    import zipfile

    picture = ('<hp:p><hp:run><hp:t>앞 글</hp:t><hp:pic><hc:img xmlns:hc="http://www.hancom.co.kr/hwpml/2011/core" '
               'binaryItemIDRef="image1"/></hp:pic></hp:run></hp:p>')
    source = zipfile.ZipFile(BytesIO(builder.hwpx_bytes(picture * references)))
    buffer = BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name in source.namelist():
            content = source.read(name)
            if name == "Contents/content.hpf":
                content = content.replace(b"</opf:manifest>",
                                          b'<opf:item id="image1" href="BinData/image1.bmp"/></opf:manifest>')
            archive.writestr(name, content)
        archive.writestr("BinData/image1.bmp", builder.png_bytes(400, 300, image_format="BMP"))
    return buffer.getvalue()


def _xlsx_with_repeated_picture(picture: bytes, references: int) -> bytes:
    """xlsx whose drawing XML refers `references` times to one picture file (the `picture` bytes under the unchanged name
    xl/media/image1.png)."""
    import re
    import zipfile

    import openpyxl
    from openpyxl.drawing.image import Image as SheetImage

    workbook = openpyxl.Workbook()
    workbook.active.append(["a", 1])
    workbook.active.add_image(SheetImage(BytesIO(builder.png_bytes(100, 100))), "D2")
    source = BytesIO()
    workbook.save(source)
    buffer = BytesIO()
    with zipfile.ZipFile(source) as original, zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name in original.namelist():
            content = original.read(name)
            if name == "xl/media/image1.png":
                content = picture
            if name == "xl/drawings/drawing1.xml":
                anchor = re.search(rb"<oneCellAnchor>.*?</oneCellAnchor>", content, re.S).group(0)
                content = content.replace(anchor, anchor * references)
            archive.writestr(name, content)
    return buffer.getvalue()


def _rename_part(data: bytes, old: str, new: str) -> bytes:
    """Rename a part inside the ZIP and fix the relationship targets that point to it."""
    import zipfile

    old_target, new_target = old.split("/", 1)[1], new.split("/", 1)[1]  # path relative to xl/ → written in the form ../drawings/…
    buffer = BytesIO()
    with zipfile.ZipFile(BytesIO(data)) as source, zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as target:
        for info in source.infolist():
            content = source.read(info.filename)
            name = info.filename
            if name == old:
                name = new
            elif name == old.replace("drawings/", "drawings/_rels/") + ".rels":
                name = new.replace("pics/", "pics/_rels/") + ".rels"
            if name.endswith(".rels") or name == "[Content_Types].xml":
                content = content.replace(old_target.encode(), new_target.encode()).replace(
                    old.encode(), new.encode())
            target.writestr(name, content)
    return buffer.getvalue()


class TestAuditedImageGaps:
    @pytest.mark.parametrize(("mode", "scale"), [("F", 1 / 255), ("I", 257), ("F", 1000.0)],
                             ids=["float-0-1", "int-0-65535", "float-0-255000"])
    def test_wide_range_grayscale_keeps_its_gradient(self, mode, scale):
        """32-bit integer (I) and float (F) TIFFs do not have a 0–255 value range, so on conversion to 8 bits a float 0–1 image
        became all black and an integer 0–65535 image almost white. The picture's actual minimum–maximum is stretched to 0–255
        for the conversion."""
        gradient = Image.linear_gradient("L").resize((512, 128)).convert("F").point(lambda value: value * scale)
        source = BytesIO()
        gradient.convert(mode).save(source, format="TIFF")

        image = prepare_image(source.getvalue(), min_side=64, max_side=2048)

        decoded = Image.open(BytesIO(image.data)).convert("L")
        low, high = decoded.getextrema()
        histogram = decoded.histogram()
        assert low < 20 and high > 235
        assert max(histogram) < decoded.width * decoded.height * 0.1, "the gradient remains instead of collapsing onto one value"

    def test_float_picture_with_nan_or_infinity_keeps_its_gradient(self):
        """A NaN pixel (the 'no data' of a GeoTIFF) made the value range NaN, and one +inf made the scale 0: the whole picture
        came out black. The range is that of the finite values; NaN and -inf are black, +inf white."""
        gradient = Image.linear_gradient("L").rotate(90).resize((512, 128)).convert("F").point(lambda value: value / 255)  # dark → light
        gradient.putpixel((0, 0), float("nan"))   # first pixel: Pillow's extrema start from it
        for box, value in (((448, 0, 480, 32), float("nan")), ((448, 96, 480, 128), float("-inf")), ((32, 0, 64, 32), float("inf"))):
            gradient.paste(value, box)
        source = BytesIO()
        gradient.save(source, format="TIFF")

        decoded = Image.open(BytesIO(prepare_image(source.getvalue(), min_side=64, max_side=2048).data)).convert("L")

        assert abs(decoded.getpixel((256, 64)) - 128) < 10
        assert decoded.getpixel((500, 64)) > 235 and decoded.getpixel((10, 64)) < 20
        assert decoded.getpixel((464, 16)) < 20, "NaN is black"
        assert decoded.getpixel((464, 112)) < 20, "-inf is black"
        assert decoded.getpixel((48, 16)) > 235, "+inf is white"

    def test_float_picture_without_a_finite_value_is_read(self):
        picture = Image.new("F", (128, 128), float("nan"))
        picture.paste(float("inf"), (0, 0, 64, 128))
        source = BytesIO()
        picture.save(source, format="TIFF")

        decoded = Image.open(BytesIO(prepare_image(source.getvalue(), min_side=64, max_side=2048).data)).convert("L")

        assert decoded.getpixel((32, 64)) > 235 and decoded.getpixel((96, 64)) < 20

    def test_extract_images_off_does_not_send_an_uploaded_image_to_the_describer(self):
        """`extract_images=False` ignores images completely (docs/options.md). An image uploaded on its own was still sent to the
        describer."""
        describer = FakeDescriber()

        result = described(builder.png_bytes(), "a.png", describer, extract_images=False)

        assert result.images == []
        assert describer.seen == []
        assert result.text == ""
        assert any("extract_images" in warning for warning in result.warnings)

    def test_describer_that_raises_cancelled_error_itself_fails_only_that_image(self):
        """When the describer (or a library inside it) raised CancelledError by itself, the whole aconvert died with CancelledError
        although the outer task was not cancelled, losing the descriptions of the other pictures too. Unless the outside is
        being cancelled, only that picture is left as a failure."""
        class SelfCancelling(FakeDescriber):
            async def describe(self, image):
                await asyncio.sleep(0)
                if image.id == 2:
                    raise asyncio.CancelledError
                return f"설명 {image.id}"

        result = asyncio.run(aconvert(_docx_with_pictures(3), "a.docx", describer=SelfCancelling()))

        assert [(image.id, image.failed) for image in result.images] == [(1, False), (2, True), (3, False)]
        assert "[Image] 설명 3" in result.text
        assert any("could not be described" in warning for warning in result.warnings)

    @pytest.mark.timing
    @pytest.mark.no_rerun  # starts processes and checks how they end: one failure can be a real race
    def test_cancelling_aconvert_still_cancels_it(self):
        """The handling above must not swallow a real cancellation (cancel on the outer task) as well."""
        class Slow(FakeDescriber):
            async def describe(self, image):
                await asyncio.sleep(10)

        async def scenario():
            task = asyncio.create_task(aconvert(_docx_with_pictures(3), "a.docx", describer=Slow()))
            await asyncio.sleep(0.2)
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task

        asyncio.run(asyncio.wait_for(scenario(), 5))


def _tiff_pages(*colors: str, size: tuple[int, int] = (200, 260)) -> bytes:
    """Multi-page TIFF with a different color on each page (a fax or scan bundle)."""
    frames = [Image.new("RGB", size, color) for color in colors]
    buffer = BytesIO()
    frames[0].save(buffer, format="TIFF", save_all=True, append_images=frames[1:], compression="tiff_deflate")
    return buffer.getvalue()


class TestMultiPageTiff:
    """Only the first page of a multi-page TIFF was read, with no warning. Each page is registered as one picture so that the
    describer (OCR) sees every page."""

    def test_every_page_becomes_an_image_in_its_own_page_section(self):
        result = convert(_tiff_pages("red", "blue", "green"), "fax.tif")

        assert [image.kind for image in result.images] == [ImageKind.STANDALONE] * 3
        assert [section.index for section in result.sections] == [1, 2, 3]
        assert result.text == "<!-- Page 1 -->\n\n[Image]\n\n<!-- Page 2 -->\n\n[Image]\n\n<!-- Page 3 -->\n\n[Image]"
        assert [image.section_index for image in result.images] == [1, 2, 3]
        assert {Image.open(BytesIO(image.data)).getpixel((5, 5)) for image in result.images} == {
            Image.open(BytesIO(convert(_tiff_pages(color), "a.tif").images[0].data)).getpixel((5, 5))
            for color in ("red", "blue", "green")}

    def test_reduced_copy_of_a_page_is_no_page(self):
        """A frame marked as a reduced-resolution copy (NewSubfileType 1: the thumbnail a scanner stores after a page) is not
        a page: it was read as one, a second picture of the same page for the describer. A page with only its thumbnail is
        a TIFF of one page."""
        from PIL import TiffImagePlugin

        def tiff(*frames: tuple[str, tuple[int, int], int]) -> bytes:
            buffer = BytesIO()
            with TiffImagePlugin.AppendingTiffWriter(buffer, True) as writer:
                for color, size, kind in frames:
                    Image.new("RGB", size, color).save(writer, format="TIFF", tiffinfo={254: kind}, compression="tiff_deflate")
                    writer.newFrame()
            return buffer.getvalue()

        page, thumbnail = ((200, 260), 0), ((50, 65), 1)
        result = convert(tiff(("red", *page), ("red", *thumbnail), ("blue", *page), ("blue", *thumbnail)), "scan.tif")

        assert result.text == "<!-- Page 1 -->\n\n[Image]\n\n<!-- Page 2 -->\n\n[Image]"
        assert [Image.open(BytesIO(image.data)).size for image in result.images] == [(200, 260), (200, 260)]
        single = convert(tiff(("red", *page), ("red", *thumbnail)), "scan.tif")
        assert single.text == "[Image]"
        assert Image.open(BytesIO(single.images[0].data)).size == (200, 260)

    def test_pages_kept_are_bounded_by_the_uncompressed_limit(self):
        """Each page is kept as a lossless TIFF of its own, many times its size in a photographic file, and only the pixels of
        the pages were bounded: a 48 MB TIFF of 28 colour pages held 691 MB of them. The pages count toward
        `max_uncompressed_bytes`, as decompressed and prepared pictures do; the pages before the one that goes over are read."""
        import random

        from opendockit.image import split_tiff_pages

        noise = random.Random(5)
        frames = [Image.frombytes("RGB", (200, 260), bytes(noise.randrange(256) for _ in range(200 * 260 * 3))) for _ in range(4)]
        buffer = BytesIO()
        frames[0].save(buffer, format="TIFF", save_all=True, append_images=frames[1:], compression="tiff_jpeg", quality=50)
        page = len(split_tiff_pages(buffer.getvalue()).pages[0])

        split = split_tiff_pages(buffer.getvalue(), max_bytes=int(page * 2.5))
        result = convert(buffer.getvalue(), "scan.tif", ConvertOptions(max_uncompressed_bytes=int(page * 2.5)))

        assert (len(split.pages), split.stopped_at, split.too_many_pixels) == (2, 3, True)
        assert len(split_tiff_pages(buffer.getvalue(), max_bytes=None).pages) == 4
        assert result.warnings == ["The pages of the TIFF are too large in total, so only the first 2 page(s) were read as images.",
                                   "The file holds only pictures, and what they show was not read because they did not go "
                                   "through image description (OCR)."]

    def test_describer_sees_every_page(self):
        describer = FakeDescriber()

        result = described(_tiff_pages("red", "blue"), "scan.tiff", describer)

        assert len(describer.seen) == 2
        assert "설명 1" in result.text and "설명 2" in result.text

    def test_max_images_still_limits_the_pages_sent_to_the_describer(self):
        describer = FakeDescriber()

        result = described(_tiff_pages("red", "blue", "green"), "scan.tif", describer, max_images=1)

        assert len(describer.seen) == 1
        assert any("only 1 were selected" in warning for warning in result.warnings)

    def test_pages_beyond_the_page_cap_are_dropped_with_a_warning(self, monkeypatch):
        from opendockit import image as image_module

        monkeypatch.setattr(image_module, "MAX_TIFF_PAGES", 2)

        result = convert(_tiff_pages("red", "blue", "green"), "scan.tif")

        assert len(result.images) == 2
        assert any("first 2 page(s)" in warning for warning in result.warnings)

    def test_page_that_is_too_large_to_decode_stops_reading_with_a_warning(self, monkeypatch):
        from opendockit import image as image_module

        frames = [Image.new("RGB", (200, 260), "red"), Image.new("RGB", (400, 520), "blue")]
        buffer = BytesIO()
        frames[0].save(buffer, format="TIFF", save_all=True, append_images=frames[1:])
        monkeypatch.setattr(image_module, "_MAX_DECODE_PIXELS", 200 * 260)

        result = convert(buffer.getvalue(), "scan.tif")

        assert len(result.images) == 1
        assert any("Page 2 of the TIFF" in warning for warning in result.warnings)

    def test_single_page_tiff_and_animated_gif_stay_one_image(self):
        """The frames of an animated GIF are not pages — only the first frame is read (deliberate)."""
        frames = [Image.new("RGB", (120, 120), color) for color in ("red", "blue")]
        gif = BytesIO()
        frames[0].save(gif, format="GIF", save_all=True, append_images=frames[1:])

        for data, name in ((_tiff_pages("red"), "a.tif"), (gif.getvalue(), "a.gif")):
            result = convert(data, name)

            assert result.text == "[Image]"
            assert len(result.images) == 1
            assert result.warning_codes == ["needs_ocr"]   # nobody read it; no frame is said to be left out


class TestSamePictureTwice:
    @staticmethod
    def _deck(slides=2) -> bytes:
        from pptx import Presentation
        from pptx.util import Inches

        presentation = Presentation()
        picture = builder.png_bytes(seed=7)
        for index in range(slides):
            slide = presentation.slides.add_slide(presentation.slide_layouts[5])
            slide.shapes.title.text = f"조직도 {index + 1}"
            slide.shapes.add_picture(BytesIO(picture), Inches(1), Inches(2))
        buffer = BytesIO()
        presentation.save(buffer)
        return buffer.getvalue()

    def test_picture_used_twice_is_described_once_and_shown_at_both_places(self):
        """For the same picture appearing twice, below the repetition threshold (3 times), the second place vanished entirely from
        the text and sections. The description is obtained only once and put in both places."""
        describer = FakeDescriber(answers={1: "대표 아래 3개 본부가 있는 조직도"})

        result = described(self._deck(), "a.pptx", describer)

        assert len(describer.seen) == 1
        assert [section.text for section in result.sections] == ["> [Image] 대표 아래 3개 본부가 있는 조직도"] * 2
        assert result.text.count("대표 아래 3개 본부") == 2
        assert result.char_count == len(result.text)

    def test_picture_used_twice_keeps_both_placeholders_without_a_describer(self):
        result = convert(self._deck(), "a.pptx")

        assert len(result.images) == 1
        assert [section.text for section in result.sections] == ["[Image]", "[Image]"]

    def test_picture_repeated_up_to_the_threshold_is_still_removed_as_a_logo(self):
        result = convert(self._deck(slides=3), "a.pptx")

        assert result.images == []
        assert "[Image" not in result.text

    @pytest.mark.parametrize("limit_offset", [-1, 0, 1])
    def test_limit_is_exact_when_a_described_picture_appears_twice(self, limit_offset):
        full = described(self._deck(), "a.pptx", FakeDescriber(answers={1: "가" * 300}), max_chars=None)
        limit = full.char_count + limit_offset

        result = described(self._deck(), "a.pptx", FakeDescriber(answers={1: "가" * 300}), max_chars=limit)

        assert result.exceeded is (full.char_count > limit)


class TestDecorativePictureWithAltText:
    def test_alt_text_is_kept_when_the_picture_turns_out_decorative(self):
        """When the describer said decoration (SKIP), even the alt text the author had attached was removed. Alt text is information
        written by a person."""
        result = described(builder.docx_with_images(), "a.docx", FakeDescriber(answers={1: "SKIP"}))

        assert result.text.startswith("차트 앞 문단입니다.\n\n[Image: 분기별 매출 차트]\n\n아이콘")

    def test_decorative_picture_without_alt_text_is_removed(self):
        result = described(builder.docx_with_images(), "a.docx", FakeDescriber(answers={3: "SKIP"}))

        assert "| 사진 |  |" in result.text

    @pytest.mark.parametrize("answer", ["SKIP", "짧", "가" * 40])
    @pytest.mark.parametrize("limit_offset", [-1, 0, 1])
    def test_limit_is_exact_when_a_picture_with_alt_text_gets_any_answer(self, answer, limit_offset):
        """A picture with alt text keeps '[Image: …]' even when judged decorative, and a short description can be shorter than
        that. Either way, the floor used for the limit decision during description must not be larger than the real value."""
        answers = {1: answer, 3: "SKIP"}
        full = described(builder.docx_with_images(), "a.docx", FakeDescriber(answers=answers), max_chars=None)
        limit = full.char_count + limit_offset

        result = described(builder.docx_with_images(), "a.docx", FakeDescriber(answers=answers), max_chars=limit)

        assert result.exceeded is (full.char_count > limit)


def _docx_with_alt_text(alt: str) -> bytes:
    """Copy of `builder.docx_with_images` with the alt text of the first picture replaced. Line breaks are written as `&#xA;`,
    as Word does."""
    escaped = alt.replace("\n", "&#xA;")
    return builder.zip_with(builder.docx_with_images(),
                            {"word/document.xml": lambda xml: xml.replace('descr="분기별 매출 차트"', f'descr="{escaped}"')})


class TestOfficeAutoGeneratedAltText:
    """The alt text Office attaches automatically when a picture is inserted ("…이(가) 표시된 사진 / 자동 생성된 설명", the Korean
    form of "A picture containing … / Description automatically generated") is not information written by the author. It was
    handled as author alt text: put into the describer prompt, and left in the text as '[Image: …]' even after a decorative
    verdict."""

    @pytest.mark.parametrize("alt", [
        "로고, 폰트, 그래픽, 상징이(가) 표시된 사진\n\n자동 생성된 설명",
        "텍스트, 스크린샷, 디자인이(가) 표시된 사진\n\nAI 생성 콘텐츠는 정확하지 않을 수 있습니다.",
        "A picture containing text, logo\n\nDescription automatically generated",
        "A close-up of a sign\n\nAI-generated content may be incorrect.",
        "A screenshot of a computer\n\nDescription generated with very high confidence",
        "텍스트, 도표, 폰트, 스크린샷이(가) 표시된 사진",  # saved without the trailer (a real proposal DOCX)
        "지도이(가) 표시된 그림",
        "A picture containing text, logo",
        "A picture containing person, indoor",
        "A picture containing text, screenshot, font",
        "텍스트, 스크린샷, 소프트웨어, 컴퓨터 아이콘이(가) 표시된 사진",
        "그래픽, 폰트, 디자인이(가) 표시된 사진\n\nAI가 생성한 콘텐츠는 부정확할 수 있습니다.",  # a different trailer from a real DOCX
    ])
    def test_auto_generated_alt_text_is_dropped(self, alt):
        describer = FakeDescriber(answers={1: "SKIP"})

        result = described(_docx_with_alt_text(alt), "a.docx", describer)

        assert describer.seen[0].alt is None
        assert result.text.startswith("차트 앞 문단입니다.\n\n아이콘")

    @pytest.mark.parametrize("alt", ["홍길동 팀장이 표시된 사진", "A picture of the new office lobby",
                                     "도표이(가) 표시된 사진\n2팀 신설 후 조직도",
                                     "A picture containing our CEO John Smith at the launch",
                                     "A picture containing the 2025 sales team",
                                     "신제품 발표회 무대에서 연설하는 홍길동 대표의 모습이(가) 표시된 사진"])
    def test_author_alt_text_that_resembles_the_office_phrase_is_kept(self, alt):
        """An Office phrase without the trailer is dropped only when it is the single line '…이(가) 표시된 사진/그림' or
        'A picture containing …'. Text where the author added a line is kept. The part before it is dropped only when it has
        the Office shape (short words listed with commas; lowercase for English) — a sentence written by a person
        ('A picture containing our CEO …') is kept."""
        describer = FakeDescriber(answers={1: "SKIP"})

        result = described(_docx_with_alt_text(alt), "a.docx", describer)

        assert describer.seen[0].alt == " ".join(alt.split())
        assert f"[Image: {' '.join(alt.split())}]" in result.text

    @pytest.mark.parametrize("alt", ["Org chart of the sales team, exported from Visio as orgchart.png",
                                     "Revenue grew 20% in 2024. Source: finance-dashboard.png",
                                     "Quarterly revenue by region\nimage1.png",
                                     "Diagram showing how the request flows through the load balancer into app.png",
                                     "Revenue by region, 2024 vs 2023, exported as chart.png",
                                     "Org chart of the sales team, exported from Visio as reports/orgchart.png",
                                     "Sales team, Q1/Q2 summary.png", "Figure 1: 2024 revenue by region.png",
                                     "Diagram of the request flow into app.png", "Revenue grew. 2024 numbers in chart.png",
                                     "Sales up. 2024 chart.png", "Image 1. 2024 summit.jpg"])
    def test_author_alt_text_that_ends_in_a_file_name_is_kept(self, alt):
        """Anything that ended in a picture extension was taken for a file name an editor wrote in, so a sentence or a title
        the author wrote was dropped with it."""
        describer = FakeDescriber(answers={1: "SKIP"})

        result = described(_docx_with_alt_text(alt), "a.docx", describer)

        assert describer.seen[0].alt == " ".join(alt.split())
        assert f"[Image: {' '.join(alt.split())}]" in result.text

    @pytest.mark.parametrize("alt", ["image1.png", "IMG_1234.JPG", "Screenshot 2024-01-01 at 10.00.00.png",
                                     "Screen Shot 2019-05-10 at 3.45.12 PM.png", "사진 1.jpg", "media/image1.png",
                                     "C:\\Users\\Kim Min\\Pictures\\조직도 (최종).jpeg", "그림입니다.\n원본 그림의 이름: a.png",
                                     "Screen Shot 2020-05-01 at 3.45.12 PM (2).png",
                                     "Screenshot 2024-01-01 at 10.00.00 AM copy 2.png",
                                     "Captura de pantalla 2024-01-01 a las 10.00.00.png", "C:\\Users\\J. Smith\\Pictures\\a.png",
                                     "Photo Jan 01, 2024, 10 00 00 AM.jpg",
                                     "/Users/kim/Desktop/Screen Shot 2024-01-01 at 10.00.00.png",
                                     "Skärmavbild 2024-01-01 kl. 10.00.00.png"])
    def test_file_name_as_alt_text_is_dropped(self, alt):
        describer = FakeDescriber(answers={1: "SKIP"})

        described(_docx_with_alt_text(alt), "a.docx", describer)

        assert describer.seen[0].alt is None

    @pytest.mark.parametrize("alt", [
        unicodedata.normalize("NFD", "그림 3"),
        unicodedata.normalize("NFD", "그림입니다. 원본 그림의 이름: 조직도"),
        unicodedata.normalize("NFD", "로고, 폰트, 그래픽이(가) 표시된 사진\n\n자동 생성된 설명"),
        unicodedata.normalize("NFD", "텍스트, 스크린샷이(가) 표시된 사진"),
        "그림\u200b 3",
    ], ids=["numbered-nfd", "hangul-caption-nfd", "office-nfd", "office-without-trailer-nfd", "zero-width-space"])
    def test_auto_generated_alt_text_is_dropped_in_any_normalization(self, alt):
        """The patterns were matched on the alt text as the file wrote it: the same '그림 3' in decomposed jamo, or with a
        zero-width space, was kept as '[Image: 그림 3]' and sent to the describer, while composed it was dropped."""
        describer = FakeDescriber(answers={1: "SKIP"})

        result = described(_docx_with_alt_text(alt), "a.docx", describer)

        assert describer.seen[0].alt is None
        assert result.text.startswith("차트 앞 문단입니다.\n\n아이콘")

    def test_author_alt_text_that_mentions_a_description_is_kept(self):
        describer = FakeDescriber(answers={1: "SKIP"})

        result = described(_docx_with_alt_text("자동 생성된 설명 예시 화면"), "a.docx", describer)

        assert describer.seen[0].alt == "자동 생성된 설명 예시 화면"
        assert "[Image: 자동 생성된 설명 예시 화면]" in result.text


def _markdown_with_a_data_uri_picture(*, title: str = "", alt: str = "결과 그래프") -> bytes:
    import base64

    encoded = base64.b64encode(builder.png_bytes()).decode()
    return (f"# 실험 보고서\n\n결과는 아래 그림과 같다.\n\n![{alt}](data:image/png;base64,{encoded}{title})\n\n"
            "## 결론\n\n매출이 12% 늘었다.\n").encode()


class TestMarkdownDataUriPictures:
    """A data: URI picture embedded in Markdown (`![alt](data:image/png;base64,…)`) was not extracted as a picture and became
    body text, base64 and all (50,000 characters for one picture — the picture used up the character limit). Like a data: URI
    in HTML, it is registered as a picture and its alt text is passed along."""

    @pytest.mark.parametrize("title", ["", ' "그림 1"'])
    def test_data_uri_picture_is_extracted_with_its_alt_text(self, title):
        describer = FakeDescriber()

        result = described(_markdown_with_a_data_uri_picture(title=title), "report.md", describer)

        assert result.format is DocumentFormat.MARKDOWN
        assert result.text == ("# 실험 보고서\n\n결과는 아래 그림과 같다.\n\n> [Image] 설명 1\n> 세부 1\n\n## 결론\n\n매출이 12% 늘었다.")
        assert describer.seen[0].alt == "결과 그래프"
        assert "base64" not in result.text

    @pytest.mark.parametrize("scheme", ["Data:image/png", "DATA:IMAGE/PNG", "data:Image/png"])
    def test_data_uri_written_with_capitals_is_extracted(self, scheme):
        """The quick check before the picture pattern looked for `data:image/` in lower case only, while the pattern ignores
        case: a picture whose address was written with capitals left its base64 in the body."""
        data = _markdown_with_a_data_uri_picture().replace(b"data:image/png", scheme.encode())

        result = convert(data, "report.md")

        assert len(result.images) == 1
        assert result.text == "# 실험 보고서\n\n결과는 아래 그림과 같다.\n\n[Image: 결과 그래프]\n\n## 결론\n\n매출이 12% 늘었다."

    def test_without_picture_extraction_only_the_alt_text_is_left(self):
        result = convert(_markdown_with_a_data_uri_picture(), "report.md", ConvertOptions(extract_images=False))

        assert result.text == "# 실험 보고서\n\n결과는 아래 그림과 같다.\n\n[Image: 결과 그래프]\n\n## 결론\n\n매출이 12% 늘었다."
        assert not result.images

    def test_data_uri_inside_a_code_block_is_left_as_code(self):
        """Deliberate: what is inside a code block is example code — it is left as is."""
        data = b"```markdown\n![a](data:image/png;base64,iVBORw0KGgo=)\n```\n\nafter\n"

        result = convert(data, "a.md")

        assert result.text == "```markdown\n![a](data:image/png;base64,iVBORw0KGgo=)\n```\n\nafter"
        assert not result.images


class TestDataUriPictureInACodeBlockThatCleaningSees:
    """MD picture extraction paired code fences its own way: only at the start of a line, and a fence closed by one no longer
    than itself. `clean_text` and the converter pair them as CommonMark does (`markdown.code_fences`), so a fenced example
    indented in a list item, or closed by a longer fence, was a code block to them while its data: URI picture example was
    extracted and the code line became `[Image: logo]`. The extraction now sees the code blocks `clean_text` sees."""

    _PICTURE = f"![logo](data:image/png;base64,{base64.b64encode(builder.png_bytes()).decode()})"

    @pytest.mark.parametrize("document", [
        "1. Example:\n\n   ```markdown\n   # Example\n\n   {picture}\n   ```\n\nDone.\n",
        "Example:\n\n```markdown\n# Example\n\n{picture}\n````\n\nDone.\n",
        "Example:\n\n~~~\n{picture}\n~~~~~\n\nDone.\n",
        "> ```markdown\n> {picture}\n> ```\n\nDone.\n",
        "\u200b```markdown\n# Example\n\n{picture}\n```\n\nDone.\n",
        # A fence only once cleaning removes the zero-width space inside it, on both lines: the quick check before pairing looked
        # for a fence in the raw text and found none
        "Intro\n\n~~\u200b~\n{picture}\n~~\u200b~\n\nDone.\n",
        "Intro\n\n`\u200b``\n{picture}\n``\u2060`\n\nDone.\n",
        "1. Example:\r\n\r\n   ```markdown\r\n   {picture}\r\n   ```\r\n\r\nDone.\r\n",
    ])
    def test_picture_inside_a_code_block_that_cleaning_sees_stays_as_code(self, document):
        result = convert(document.format(picture=self._PICTURE).encode(), "guide.md")

        assert not result.images
        assert self._PICTURE in result.text
        assert "[Image" not in result.text

    def test_indented_example_in_a_list_item_is_kept_verbatim(self):
        data = f"1. Example:\n\n   ```markdown\n   {self._PICTURE}\n   ```\n\nDone.\n".encode()

        result = convert(data, "guide.md")

        assert result.text == f"1. Example:\n\n   ```markdown\n   {self._PICTURE}\n   ```\n\nDone."

    @pytest.mark.parametrize("document", [
        "````markdown\n{picture}\n```\n\nDone.\n",
        "```markdown\n\n{picture}\n``` x\n\nDone.\n",
        "> ```markdown\n\n{picture}\n> ```\n\nDone.\n",
    ])
    def test_picture_after_a_fence_that_is_never_closed_is_extracted(self, document):
        """A fence closed only by a shorter fence, by a fence line with text after it, or by a fence in a quote it is not in, is
        no code block to `clean_text` either: what follows it is text, and its picture is a picture. (The picture stands after a
        blank line so that no inline code pairs the fence lines around it.)"""
        result = convert(document.format(picture=self._PICTURE).encode(), "guide.md")

        assert "data:image" not in result.text
        assert "[Image: logo]" in result.text

    @pytest.mark.timing
    def test_many_indented_fences_that_are_never_closed_take_linear_time(self):
        """The fences are paired over the cleaned lines of the whole text: thousands of indented opening fences, each longer
        than every closing fence after it, are still walked once."""
        def run(count: int) -> float:
            data = ("   ````x\n" * count + "   ```\n" * count + "\n![a](data:image/png;base64,iVBORw0KGgo=)\n").encode()
            return fastest(lambda: convert(data, "a.md"))

        small, large = run(2_000), run(20_000)

        assert large < max(small * 30, 2.0)


class TestHeicWithoutTheOptionalExtra:
    """pillow-heif is an optional extra (`opendockit[heic]`) because its wheels bundle GPLv2/LGPLv3 libraries. Without it an
    uploaded HEIC was rejected as 'corrupted', which does not tell the user that one install command fixes it."""

    _HEIC = b"\x00\x00\x00\x18ftypheic\x00\x00\x00\x00mif1heic" + b"\x00" * 64

    def test_uploaded_heic_names_the_extra_to_install(self, monkeypatch):
        from opendockit import UnsupportedFormatError

        monkeypatch.setattr("opendockit.image.HEIF_AVAILABLE", False)

        with pytest.raises(UnsupportedFormatError, match=r'pip install "opendockit\[heic\]"'):
            convert(self._HEIC, "photo.heic")

    def test_unreadable_heic_with_the_extra_installed_is_still_corrupted(self, monkeypatch):
        from opendockit import CorruptedDocumentError

        monkeypatch.setattr("opendockit.image.HEIF_AVAILABLE", True)

        with pytest.raises(CorruptedDocumentError):
            convert(self._HEIC, "photo.heic")

    def test_avif_does_not_need_the_extra(self, monkeypatch):
        from io import BytesIO

        from PIL import Image

        monkeypatch.setattr("opendockit.image.HEIF_AVAILABLE", False)
        buffer = BytesIO()
        Image.new("RGB", (300, 200), (200, 30, 30)).save(buffer, "AVIF")

        assert len(convert(buffer.getvalue(), "photo.avif").images) == 1



_OUT_OF_MEMORY_WARNING = r"^(\d+) image\(s\) were too large to process in the memory available and were left as placeholder text\.$"


def _scanned_pages_pdf(pages: int) -> bytes:
    """A PDF whose pages are one full-page picture each, with no text layer."""
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfgen import canvas

    buffer = BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=A4)
    for page in range(pages):
        pdf.drawImage(ImageReader(BytesIO(builder.png_bytes(600, 800, seed=page))), 0, 0, width=A4[0], height=A4[1])
        pdf.showPage()
    pdf.save()
    return buffer.getvalue()


class TestOutOfMemoryWhileReadingAPicture:
    """A MemoryError while decoding or re-encoding a picture was taken for an unreadable picture: an uploaded photo was
    'corrupted' and a picture inside a document got the warning about its format. Running out of address space under a
    worker's memory limit is simulated by making one stage of `prepare_image` fail.

    An uploaded picture is the document: too large or too complex. A picture inside a document is left as its placeholder
    with a warning of its own and the text is kept — refusing the document took the text of a DOCX away for one
    13000×13000 RGBA PNG, which needs about 2 GiB to prepare."""

    @staticmethod
    def _out_of_memory(*_args, **_kwargs):
        raise MemoryError

    @pytest.fixture(params=["decoding", "retrying a cut JPEG", "re-encoding"])
    def no_memory(self, request, monkeypatch):
        """The three places of `prepare_image` a MemoryError goes up from."""
        import opendockit.image as image_module

        if request.param == "decoding":
            monkeypatch.setattr(image_module, "_decoded", self._out_of_memory)
        elif request.param == "retrying a cut JPEG":
            calls = []

            def unreadable_then_out_of_memory(*_args):
                calls.append(1)
                if len(calls) % 2:
                    raise OSError("image file is truncated")
                raise MemoryError

            monkeypatch.setattr(image_module, "_decoded", unreadable_then_out_of_memory)
        else:
            monkeypatch.setattr(image_module, "_encoded", self._out_of_memory)
        return request.param

    @staticmethod
    def _picture(stage: str, seed: int = 0) -> bytes:
        """A JPEG without its end marker, which is read a second time — or a PNG, which is not, for the first reading."""
        if stage == "decoding":
            return builder.png_bytes(400, 300, seed=seed)
        return builder.png_bytes(400, 300, seed=seed, image_format="JPEG")[:-2]

    def test_memory_error_is_not_an_unreadable_picture(self, no_memory):
        with pytest.raises(MemoryError):
            prepare_image(self._picture(no_memory), min_side=1, max_side=2048)

    def test_uploaded_picture_is_too_complex_not_corrupted(self, no_memory):
        from opendockit import TOO_COMPLEX_MESSAGE, DocumentTooLargeError

        with pytest.raises(DocumentTooLargeError, match=re.escape(TOO_COMPLEX_MESSAGE)):
            convert(self._picture(no_memory), "photo")

    @pytest.mark.parametrize("isolated", [False, True])
    def test_picture_inside_a_document_stays_a_placeholder_and_the_text_is_kept(self, no_memory, isolated):
        from opendockit.isolated import _run

        mime = "image/png" if no_memory == "decoding" else "image/jpeg"
        html = ("<p>Quarterly report</p>"
                + "".join(f'<p><img alt="{alt}" src="data:{mime};base64,{base64.b64encode(self._picture(no_memory, seed)).decode()}"></p>'
                          for seed, alt in enumerate(("Sales by region", "Costs by region")))
                + "<p>Revenue grew 5%.</p>").encode()

        result = _run(html, "a.html", None) if isolated else convert(html, "a.html")

        assert result.text == "Quarterly report\n\n[Image: Sales by region]\n\n[Image: Costs by region]\n\nRevenue grew 5%."
        assert result.images == []
        assert [re.match(_OUT_OF_MEMORY_WARNING, warning).group(1) for warning in result.warnings] == ["2"]

    def test_only_the_picture_that_ran_out_is_left_out(self, monkeypatch):
        import opendockit.converter as converter_module

        def prepare(data, **options):
            if Image.open(BytesIO(data)).size == (300, 200):
                raise MemoryError
            return prepare_image(data, **options)

        monkeypatch.setattr(converter_module, "prepare_image", prepare)
        pictures = [builder.png_bytes(300, 200, seed=1), builder.png_bytes(400, 300, seed=2), builder.png_bytes(300, 200, seed=3)]
        html = ("<p>Before</p>" + "".join(f'<p><img src="data:image/png;base64,{base64.b64encode(picture).decode()}"></p>'
                                         for picture in pictures) + "<p>After</p>").encode()

        result = convert(html, "a.html")

        assert result.text == "Before\n\n[Image]\n\n[Image]\n\n[Image]\n\nAfter"
        assert [(image.width, image.height) for image in result.images] == [(400, 300)]
        assert [re.match(_OUT_OF_MEMORY_WARNING, warning).group(1) for warning in result.warnings] == ["2"]

    def test_what_is_left_of_a_picture_is_released_before_the_next_one(self, monkeypatch):
        """The MemoryError holds the frames it went through, and they hold the half-read picture: kept as the outcome of that
        picture, it stayed in memory while the next ones were read. Dropping the error is enough — a Pillow picture is in no
        reference cycle — so no collection is run: a full one after each picture took 6.5 s for 500 small pictures."""
        import gc
        import weakref

        import opendockit.converter as converter_module

        pictures: list[weakref.ref] = []
        still_there: list[int] = []
        opened = Image.Image.__init__

        def tracked(self, *args, **kwargs):
            opened(self, *args, **kwargs)
            pictures.append(weakref.ref(self))

        def prepare(data, **options):
            still_there.append(sum(1 for picture in pictures if picture() is not None))
            return prepare_image(data, **options)

        def collected(*_args):
            raise AssertionError("a garbage collection was run")

        monkeypatch.setattr(converter_module, "prepare_image", prepare)
        monkeypatch.setattr(Image.Image, "__init__", tracked)
        monkeypatch.setattr(Image.Image, "thumbnail", self._out_of_memory)
        monkeypatch.setattr(gc, "collect", collected)
        html = ("<p>Text</p>" + "".join(f'<img src="data:image/png;base64,{base64.b64encode(builder.png_bytes(seed=seed)).decode()}">'
                                       for seed in range(3))).encode()

        enabled = gc.isenabled()
        gc.disable()   # reference counting alone
        try:
            result = convert(html, "a.html")
            left = sum(1 for picture in pictures if picture() is not None)
        finally:
            if enabled:
                gc.enable()

        assert len(pictures) >= 3 and left == 0
        assert still_there == [0, 0, 0]
        assert [re.match(_OUT_OF_MEMORY_WARNING, warning).group(1) for warning in result.warnings] == ["3"]

    def test_scanned_pages_that_all_ran_out_are_too_complex(self, monkeypatch):
        """Pages that exist only as a picture, none of which could be read: there is nothing else to give."""
        from opendockit import TOO_COMPLEX_MESSAGE, DocumentTooLargeError
        import opendockit.image as image_module

        data = _scanned_pages_pdf(2)
        assert [image.kind for image in convert(data, "scan.pdf").images] == [ImageKind.PAGE] * 2
        monkeypatch.setattr(image_module, "_encoded", self._out_of_memory)

        with pytest.raises(DocumentTooLargeError, match=re.escape(TOO_COMPLEX_MESSAGE)):
            convert(data, "scan.pdf")

    def test_one_scanned_page_that_ran_out_leaves_the_others(self, monkeypatch):
        import opendockit.converter as converter_module

        calls = []

        def prepare(data, **options):
            calls.append(1)
            if len(calls) == 1:
                raise MemoryError
            return prepare_image(data, **options)

        monkeypatch.setattr(converter_module, "prepare_image", prepare)

        result = convert(_scanned_pages_pdf(2), "scan.pdf")

        assert [image.section_index for image in result.images] == [2]
        assert any(re.match(_OUT_OF_MEMORY_WARNING, warning) for warning in result.warnings)

    @pytest.mark.parametrize("failing_page", [1, 2])
    def test_page_of_a_tiff_is_too_complex_not_corrupted(self, monkeypatch, failing_page):
        """A MemoryError while splitting the pages was gathered with the parser failures: 'Could not parse the IMAGE
        document. The file may be corrupted.'"""
        from opendockit import TOO_COMPLEX_MESSAGE, DocumentTooLargeError
        import opendockit.image as image_module

        transpose = image_module.ImageOps.exif_transpose

        def out_of_memory_on_one_page(image, **options):   # Pillow's TIFF reader calls it too, with `in_place`
            if not options and image.tell() == failing_page - 1:
                raise MemoryError
            return transpose(image, **options)

        monkeypatch.setattr(image_module.ImageOps, "exif_transpose", out_of_memory_on_one_page)

        with pytest.raises(DocumentTooLargeError, match=re.escape(TOO_COMPLEX_MESSAGE)):
            convert(_tiff_pages("white", "gray", "black"), "fax.tiff")

    def test_later_page_of_a_tiff_that_is_only_broken_keeps_the_pages_before_it(self, monkeypatch):
        import opendockit.image as image_module

        transpose = image_module.ImageOps.exif_transpose

        def broken_third_page(image, **options):
            if not options and image.tell() == 2:
                raise OSError("broken data stream")
            return transpose(image, **options)

        monkeypatch.setattr(image_module.ImageOps, "exif_transpose", broken_third_page)

        result = convert(_tiff_pages("white", "gray", "black"), "fax.tiff")

        assert len(result.images) == 2
        assert "Page 3 of the TIFF is corrupted or too large to read, so only the first 2 page(s) were read as images." in result.warnings

    def test_memory_error_deeper_in_the_chain_is_too_complex(self, monkeypatch):
        """A parser that wraps the MemoryError in its own exception, wrapped again by the converter, was a corrupted document:
        only the direct cause was looked at."""
        from opendockit import TOO_COMPLEX_MESSAGE, DocumentTooLargeError
        import opendockit.isolated as isolated

        def convert_that_runs_out(*_args):
            try:
                try:
                    raise MemoryError
                except MemoryError as inner:
                    raise ValueError("parser") from inner
            except ValueError as outer:
                raise CorruptedDocumentError("Could not parse the file format. The file may be corrupted.") from outer

        monkeypatch.setattr(isolated, "convert", convert_that_runs_out)

        with pytest.raises(DocumentTooLargeError, match=re.escape(TOO_COMPLEX_MESSAGE)):
            isolated._run(b"x", "a.txt", None)


class TestOnePictureInMemory:
    """`exif_transpose` returned a copy of the decoded picture and the downscale worked on another copy: three full-size
    pictures at the peak, 2.1 GiB for a 13000×13000 RGBA PNG. The opened picture is turned and shrunk itself."""

    @pytest.fixture
    def full_size_copies(self, monkeypatch) -> list[tuple[str, tuple[int, int]]]:
        made: list[tuple[str, tuple[int, int]]] = []
        for name in ("copy", "transpose"):
            original = getattr(Image.Image, name)

            def spy(self, *args, _name=name, _original=original, **options):
                made.append((_name, self.size))
                return _original(self, *args, **options)

            monkeypatch.setattr(Image.Image, name, spy)
        return made

    @pytest.mark.parametrize("orientation", [1, 6])
    def test_no_full_size_copy_is_made(self, full_size_copies, orientation):
        exif = Image.Exif()
        exif[0x0112] = orientation
        picture = Image.new("RGB", (3000, 2000), "white")
        picture.paste((200, 30, 30), (0, 0, 1500, 500))
        buffer = BytesIO()
        picture.save(buffer, format="JPEG", exif=exif)

        result = prepare_image(buffer.getvalue(), min_side=1, max_side=2048)

        assert (result.width, result.height) == ((2048, 1365) if orientation == 1 else (1365, 2048))
        assert [made for made in full_size_copies if 3000 in made[1]] == []

    def test_turned_picture_is_what_it_was(self):
        """The red corner of a picture stored on its side ends up where the orientation says."""
        exif = Image.Exif()
        exif[0x0112] = 6   # the stored picture is to be turned a quarter clockwise
        picture = Image.new("RGB", (400, 200), "white")
        picture.paste((255, 0, 0), (0, 0, 100, 100))
        buffer = BytesIO()
        picture.save(buffer, format="PNG", exif=exif)

        result = prepare_image(buffer.getvalue(), min_side=1, max_side=2048)

        shown = Image.open(BytesIO(result.data)).convert("RGB")
        assert shown.size == (200, 400)
        assert shown.getpixel((150, 50))[0] > 200 and shown.getpixel((150, 50))[1] < 60
        assert shown.getpixel((50, 350)) == (255, 255, 255)

    def test_tiles_and_the_whole_picture_come_from_the_same_pixels(self):
        """The whole picture is shrunk after its tiles were cut, not before."""
        picture = Image.new("RGB", (600, 9000), "white")
        picture.paste((0, 0, 0), (0, 8000, 600, 9000))
        buffer = BytesIO()
        picture.save(buffer, format="PNG")

        result = prepare_image(buffer.getvalue(), min_side=1, max_side=2048)

        assert (result.width, result.height) == (137, 2048)
        assert len(result.tiles) == 8
        assert Image.open(BytesIO(result.tiles[0])).width == 600
        assert Image.open(BytesIO(result.tiles[-1])).convert("RGB").getpixel((300, 1100)) == (0, 0, 0)

    def test_tiles_are_cut_one_at_a_time(self, monkeypatch):
        """Every tile is a full-resolution crop. They were all cut before the first was encoded, so a 3000×40000 picture was
        held twice over (1,124 MB at the peak instead of 710 MB); a tile is now cut when the one before it is encoded."""
        crops: list[tuple[weakref.ref, tuple[int, int]]] = []
        waiting: list[int] = []
        original = Image.Image.crop

        def spy(self, *args, **options):
            waiting.append(sum(1 for made, size in crops if (tile := made()) is not None and tile.size == size))
            tile = original(self, *args, **options)
            crops.append((weakref.ref(tile), tile.size))
            return tile

        monkeypatch.setattr(Image.Image, "crop", spy)
        picture = Image.new("RGB", (600, 9000), "white")
        buffer = BytesIO()
        picture.save(buffer, format="PNG")

        result = prepare_image(buffer.getvalue(), min_side=1, max_side=2048)

        assert len(result.tiles) == len(crops) == 8
        assert waiting == [0] * 8  # no tile still at full size when the next one is cut


def _tiff_with_a_tag_of_the_wrong_count() -> bytes:
    """A readable TIFF whose PlanarConfiguration tag holds two values where one is expected: Pillow reads it with a UserWarning."""
    from PIL import ImageDraw

    image = Image.new("RGB", (300, 160), "white")
    ImageDraw.Draw(image).text((20, 60), "INVOICE 4411", fill="black")
    buffer = BytesIO()
    image.save(buffer, format="TIFF")
    data = bytearray(buffer.getvalue())
    directory = struct.unpack_from("<I", data, 4)[0]
    for index in range(struct.unpack_from("<H", data, directory)[0]):
        entry = directory + 2 + 12 * index
        if struct.unpack_from("<H", data, entry)[0] == 284:
            struct.pack_into("<IHH", data, entry + 4, 2, 1, 1)
    return bytes(data)


class TestPillowWarnings:
    """Pillow's UserWarning about a tag it could not take as written leaked out of the single-picture path, so a program that
    turns warnings into errors had a readable picture rejected as 'corrupted' (and left as placeholder text inside a document)."""

    def test_uploaded_picture_with_a_metadata_warning_is_read_with_warnings_as_errors(self):
        import warnings

        data = _tiff_with_a_tag_of_the_wrong_count()

        with warnings.catch_warnings():
            warnings.simplefilter("error")
            result = convert(data, "scan.tiff")

        assert len(result.images) == 1

    def test_picture_with_a_metadata_warning_inside_a_document_gives_no_warning(self):
        import warnings

        from docx import Document

        document = Document()
        document.add_paragraph("Body")
        document.add_picture(BytesIO(_tiff_with_a_tag_of_the_wrong_count()))
        buffer = BytesIO()
        document.save(buffer)

        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            result = convert(buffer.getvalue(), "a.docx")

        assert len(result.images) == 1
        assert not result.warnings
        assert not [warning for warning in caught if "PIL" in (warning.filename or "")]


class TestTransparencyOfEveryMode:
    """Only RGBA, LA and P counted as transparent, so a PA picture (palette with alpha, as TIFF stores it) became a JPEG and
    its transparent background black."""

    @pytest.mark.parametrize("levels", [b"\x00\x80", b"\x00\x80\xff"])
    def test_levels_of_the_palette_of_a_png(self, levels):
        """A level for each entry, or for the first of them: the rest are opaque. Since 13.1 Pillow has them in the palette alone."""
        rows = b"".join(b"\0" + bytes(x // 100 for x in range(300)) for _ in range(120))
        data = (b"\x89PNG\r\n\x1a\n" + _png_chunk(b"IHDR", struct.pack(">IIBBBBB", 300, 120, 8, 3, 0, 0, 0))
                + _png_chunk(b"PLTE", bytes((250, 0, 0, 0, 250, 0, 0, 0, 250))) + _png_chunk(b"tRNS", levels)
                + _png_chunk(b"IDAT", zlib.compress(rows)) + _png_chunk(b"IEND", b""))

        result = prepare_image(data, min_side=1, max_side=2048)

        decoded = Image.open(BytesIO(result.data)).convert("RGBA")
        assert result.mime_type == "image/png"
        assert [decoded.getpixel((x, 60))[3] for x in (50, 150, 250)] == [0, 128, 255]

    @pytest.mark.parametrize(("mode", "image_format"), [("PA", "TIFF"), ("LA", "PNG"), ("RGBA", "WEBP")])
    def test_transparent_background_stays_transparent(self, mode, image_format):
        picture = Image.new("RGBA", (300, 120), (0, 0, 0, 0))
        picture.paste((0, 0, 0, 255), (20, 20, 280, 100))
        if mode == "PA":
            # Converted straight from RGBA, Pillow before 12 drops the alpha of a PA picture; the alpha is put in on its own.
            alpha = picture.getchannel("A")
            picture = picture.convert("RGB").convert("P").convert("PA")
            picture.putalpha(alpha)
        else:
            picture = picture.convert(mode)
        buffer = BytesIO()
        picture.save(buffer, format=image_format)

        result = prepare_image(buffer.getvalue(), min_side=1, max_side=2048)

        decoded = Image.open(BytesIO(result.data)).convert("RGBA")
        assert result.mime_type == "image/png"
        assert decoded.getpixel((2, 2))[3] == 0
        assert decoded.getpixel((150, 60))[3] == 255

    def test_lab_picture_is_opaque(self):
        """The bands of a Lab picture are L, A and B: its `A` is a colour axis, and the photo came out as a PNG several times
        the size of its JPEG. Its colours are kept."""
        picture = Image.new("RGB", (300, 200), (254, 0, 0)).convert("LAB")
        buffer = BytesIO()
        picture.save(buffer, format="TIFF")

        result = prepare_image(buffer.getvalue(), min_side=1, max_side=2048)

        assert result.mime_type == "image/jpeg"
        red, green, blue = Image.open(BytesIO(result.data)).convert("RGB").getpixel((150, 100))
        assert red > 200 and green < 60 and blue < 60

    def test_grey_png_with_a_transparent_level_stays_transparent(self):
        picture = Image.new("L", (300, 120), 0)
        picture.paste(255, (20, 20, 280, 100))
        buffer = BytesIO()
        picture.save(buffer, format="PNG", transparency=0)

        result = prepare_image(buffer.getvalue(), min_side=1, max_side=2048)

        assert result.mime_type == "image/png"
        assert Image.open(BytesIO(result.data)).convert("RGBA").getpixel((2, 2))[3] == 0


    @pytest.mark.parametrize("image_format", ["PNG", "GIF"])
    def test_transparent_palette_entry_stays_transparent(self, image_format):
        picture = Image.new("P", (300, 120), 0)
        picture.putpalette([255, 255, 255, 200, 30, 30])
        picture.paste(1, (20, 20, 280, 100))
        buffer = BytesIO()
        picture.save(buffer, format=image_format, transparency=0)

        result = prepare_image(buffer.getvalue(), min_side=1, max_side=2048)

        decoded = Image.open(BytesIO(result.data)).convert("RGBA")
        assert result.mime_type == "image/png"
        assert decoded.getpixel((2, 2))[3] == 0
        assert decoded.getpixel((150, 60)) == (200, 30, 30, 255)

    def test_premultiplied_picture_stays_transparent(self, monkeypatch):
        """A HEIF picture may come premultiplied (`RGBa`): its alpha band is spelled with a small `a`."""
        import opendockit.image as image_module

        picture = Image.new("RGBA", (300, 120), (0, 0, 0, 0))
        picture.paste((200, 30, 30, 255), (20, 20, 280, 100))
        monkeypatch.setattr(image_module, "_decoded", lambda _data, _max_side: picture.convert("RGBa"))

        result = prepare_image(b"heif", min_side=1, max_side=2048)

        decoded = Image.open(BytesIO(result.data)).convert("RGBA")
        assert result.mime_type == "image/png"
        assert decoded.getpixel((2, 2))[3] == 0
        assert decoded.getpixel((150, 60)) == (200, 30, 30, 255)


def _png(width: int, height: int, bit_depth: int, colour_type: int, row: bytes, transparent: bytes) -> bytes:
    """A PNG written chunk by chunk, every row the same, with a tRNS chunk (the colour that is transparent)."""
    def chunk(kind: bytes, body: bytes) -> bytes:
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))

    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, bit_depth, colour_type, 0, 0, 0))
            + chunk(b"tRNS", transparent) + chunk(b"IDAT", zlib.compress((b"\x00" + row) * height)) + chunk(b"IEND", b""))


def _transparent_columns(data: bytes, step: int = 1) -> list[int]:
    """The columns (every `step` pixels) of the picture `prepare_image` makes of `data` that are transparent."""
    result = prepare_image(data, min_side=1, max_side=2048)
    shown = Image.open(BytesIO(result.data)).convert("RGBA")
    return [x // step for x in range(0, shown.width, step) if shown.getpixel((x + step // 2, 5))[3] == 0]


class TestTransparentColourOfAPng:
    """The colour a PNG declares transparent (tRNS) is on the scale of the file; Pillow keeps it as written and compares its
    low byte with the 8-bit pixels it hands out. Level 300 of a 16-bit grey picture made the pixels of 8-bit level 44
    transparent and not the ones at 300."""

    # Column x holds the 16-bit level x * 256 + 44, except column 2 (level 0) and the last one (65535).
    _LEVELS = [0 if x == 2 else 65535 if x == 255 else x * 256 + 44 for x in range(256)]

    @pytest.mark.parametrize(("level", "columns"), [(300, [1]), (44, [0]), (0, [2]), (65535, [255]), (301, []), (11308, [44])])
    def test_level_of_a_16_bit_grey_picture(self, level, columns):
        data = _png(256, 40, 16, 0, struct.pack(">256H", *self._LEVELS), struct.pack(">H", level))

        assert _transparent_columns(data) == columns

    def test_16_bit_grey_picture_keeps_its_shades_beside_the_transparent_level(self):
        data = _png(256, 40, 16, 0, struct.pack(">256H", *self._LEVELS), struct.pack(">H", 300))

        result = prepare_image(data, min_side=1, max_side=2048)

        shown = Image.open(BytesIO(result.data)).convert("RGBA")
        assert result.mime_type == "image/png"
        assert [shown.getpixel((x, 5)) for x in (0, 100, 200)] == [(0, 0, 0, 255), (100, 100, 100, 255), (200, 200, 200, 255)]

    def test_colour_of_a_16_bit_rgb_picture(self):
        """Three bands of 20 pixels: the key (300, 0, 0), white, and (11264, 0, 0) — whose high byte is 44, the low byte of 300."""
        row = b"".join(struct.pack(">HHH", *colour) * 20 for colour in ((300, 0, 0), (65535, 65535, 65535), (11264, 0, 0)))
        data = _png(60, 40, 16, 2, row, struct.pack(">HHH", 300, 0, 0))

        assert _transparent_columns(data, step=20) == [0]

    @pytest.mark.parametrize(("bit_depth", "row", "level", "columns"), [
        (4, bytes([0x0F, 0x5A]) * 10, 15, [1]),        # levels 0, 15, 5, 10 again and again; white is transparent
        (4, bytes([0x0F, 0x5A]) * 10, 0, [0]),
        (2, bytes([0b00011011]) * 10, 3, [3]),         # levels 0, 1, 2, 3
        (2, bytes([0b00011011]) * 10, 1, [1]),
        (1, bytes([0b01010101]) * 5, 1, [1, 3]),       # black, white, black, white
        (1, bytes([0b01010101]) * 5, 0, [0, 2]),
    ])
    def test_level_of_a_grey_picture_with_few_bits(self, bit_depth, row, level, columns):
        data = _png(40, 40, bit_depth, 0, row, struct.pack(">H", level))

        assert _transparent_columns(data)[:len(columns)] == columns
        assert len(_transparent_columns(data)) == 40 // (4 if bit_depth > 1 else 2)

    @pytest.mark.parametrize(("colour_type", "row", "transparent"), [
        (0, bytes(range(40)), struct.pack(">H", 999)),
        (2, bytes(range(120)), struct.pack(">HHH", 999, 0, 0)),
    ])
    def test_colour_that_no_pixel_can_have_leaves_the_picture_opaque(self, colour_type, row, transparent):
        """999 & 0xFF is 231: a level the 8-bit picture does have."""
        result = prepare_image(_png(40, 40, 8, colour_type, row, transparent), min_side=1, max_side=2048)

        assert result.mime_type == "image/jpeg"

    def test_level_that_a_black_and_white_picture_cannot_have_leaves_it_opaque(self, monkeypatch):
        import opendockit.image as image_module

        picture = Image.new("1", (300, 120), 0)
        picture.paste(1, (20, 20, 280, 100))
        picture.info["transparency"] = 5
        monkeypatch.setattr(image_module, "_decoded", lambda _data, _max_side: picture)

        result = prepare_image(b"bilevel", min_side=1, max_side=2048)

        assert result.mime_type == "image/jpeg"

    def test_level_of_a_picture_that_is_stretched_to_8_bits_is_dropped(self, monkeypatch):
        """A 32-bit grey picture has its range stretched to 0–255: a level of the file means nothing on that scale."""
        import opendockit.image as image_module

        picture = Image.new("I", (300, 120), 0)
        picture.paste(40_000, (20, 20, 280, 100))
        picture.info["transparency"] = 255
        monkeypatch.setattr(image_module, "_decoded", lambda _data, _max_side: picture)

        result = prepare_image(b"grey", min_side=1, max_side=2048)

        assert result.mime_type == "image/jpeg"

    def test_keyed_background_leaves_no_fringe_when_downscaled(self):
        """Shrunk before the key was applied, the edge of the disc was a blend of magenta and black: not the key any more,
        so it stayed as an opaque purple rim."""
        from PIL import ImageDraw

        picture = Image.new("RGB", (2000, 2000), (255, 0, 255))
        ImageDraw.Draw(picture).ellipse((250, 250, 1750, 1750), fill=(0, 0, 0))
        buffer = BytesIO()
        picture.save(buffer, format="PNG", transparency=(255, 0, 255))

        result = prepare_image(buffer.getvalue(), min_side=1, max_side=500)

        shown = Image.open(BytesIO(result.data)).convert("RGBA")
        rim = [(x, y) for y in (100, 250, 400) for x in range(500)
               if shown.getpixel((x, y))[3] == 255 and shown.getpixel((x, y))[0] > 60]
        assert shown.size == (500, 500)
        assert shown.getpixel((3, 3))[3] == 0 and shown.getpixel((250, 250)) == (0, 0, 0, 255)
        assert rim == []

    def test_keyed_tall_picture_is_transparent_in_its_tiles_too(self):
        picture = Image.new("RGB", (600, 9000), (255, 0, 255))
        picture.paste((0, 0, 0), (100, 100, 500, 8900))
        buffer = BytesIO()
        picture.save(buffer, format="PNG", transparency=(255, 0, 255))

        result = prepare_image(buffer.getvalue(), min_side=1, max_side=2048)

        tile = Image.open(BytesIO(result.tiles[0])).convert("RGBA")
        assert tile.getpixel((5, 5))[3] == 0 and tile.getpixel((300, 600)) == (0, 0, 0, 255)


def _ruled_page(mode: str) -> Image.Image:
    """A 1000×2800 white page with 40 black rules 2 px thick and 60 px apart, as a form or a table on a bilevel scan has."""
    from PIL import ImageDraw

    page = Image.new("L", (1000, 2800), 255)
    for index in range(40):
        ImageDraw.Draw(page).rectangle((50, 100 + index * 60, 950, 101 + index * 60), fill=0)
    return page.convert(mode)


def _rules_down_the_middle(picture: Image.Image) -> int:
    grey = picture.convert("L")
    dark = [grey.getpixel((grey.width // 2, y)) < 200 for y in range(grey.height)]
    return sum(1 for y, is_dark in enumerate(dark) if is_dark and (y == 0 or not dark[y - 1]))


class TestBilevelAndPalettePicturesShrunkWithBlending:
    """Pillow shrinks a 1-bit or a palette picture by nearest neighbour whatever filter it is asked for: a 2 px rule of a fax
    either fell on a kept row or vanished, and a page of 100 rules shrunk to 0.29 kept 58 of them."""

    @pytest.mark.parametrize("mode", ["1", "P", "PA", "L"])
    def test_every_thin_rule_is_still_there(self, mode):
        buffer = BytesIO()
        _ruled_page(mode).save(buffer, format="TIFF" if mode == "PA" else "PNG")

        result = prepare_image(buffer.getvalue(), min_side=1, max_side=800)

        assert (result.width, result.height) == (286, 800)
        assert _rules_down_the_middle(Image.open(BytesIO(result.data))) == 40

    def test_transparent_palette_picture_keeps_its_transparency_without_a_fringe(self):
        """Converted to RGBA before the shrink, the transparent entry is an alpha band: its colour is never blended in."""
        from PIL import ImageDraw

        picture = Image.new("P", (2000, 2000), 0)
        picture.putpalette([255, 0, 255, 0, 0, 0])
        ImageDraw.Draw(picture).ellipse((250, 250, 1750, 1750), fill=1)
        buffer = BytesIO()
        picture.save(buffer, format="PNG", transparency=0)

        result = prepare_image(buffer.getvalue(), min_side=1, max_side=500)

        shown = Image.open(BytesIO(result.data)).convert("RGBA")
        visible = [shown.getpixel((x, y)) for y in (100, 250, 400) for x in range(500) if shown.getpixel((x, y))[3] > 0]
        assert result.mime_type == "image/png"
        assert shown.getpixel((3, 3))[3] == 0 and shown.getpixel((250, 250)) == (0, 0, 0, 255)
        assert [pixel for pixel in visible if pixel[0] > 60] == []

    def test_tiles_of_a_tall_bilevel_picture_are_blended_too(self):
        from PIL import ImageDraw

        picture = Image.new("L", (1500, 30000), 255)
        for index in range(40):
            ImageDraw.Draw(picture).rectangle((50, 100 + index * 60, 1450, 101 + index * 60), fill=0)
        buffer = BytesIO()
        picture.convert("1").save(buffer, format="PNG")

        result = prepare_image(buffer.getvalue(), min_side=1, max_side=800)

        first = Image.open(BytesIO(result.tiles[0]))
        assert first.size == (301, 800)
        assert _rules_down_the_middle(first) == 40


class TestScannedPageAtASmallScale:
    """A page whose text is only a picture is rendered and kept as the page. At a small `pdf_render_scale` its picture fell
    under `min_image_side`, was dropped as a decoration like an icon, and took the warning that names such pages with it: the
    page was empty and nothing said so."""

    @pytest.mark.parametrize("scale", [0.01, 0.1, 0.2, 2.0])
    def test_the_page_and_its_warning_stay(self, scale):
        result = convert(builder.pdf_with_images(), "a.pdf", ConvertOptions(pdf_render_scale=scale))

        assert [image.kind.value for image in result.images] == ["figure", "page"]
        assert any(warning.startswith("1 page(s) whose text exists only as an image (2)") for warning in result.warnings)

    def test_a_small_picture_inside_a_document_is_still_a_decoration(self):
        """Only the rendered page is taken out of the rule: a picture of the body under `min_image_side` goes as before."""
        result = convert(builder.docx_with_images(), "a.docx", ConvertOptions(min_image_side=10_000))

        assert result.images == [] and "[Image" not in result.text


class TestScannedPagesLeftOutByTheImageLimit:
    """A scanned page image that `max_images` left out leaves its page empty, yet the warning said it was 'left as a
    placeholder' and the page was named nowhere."""

    def test_page_left_out_is_named_as_empty(self):
        data = builder.pdf_scanned_in_strips([[], [], []], strips=1)

        result = convert(data, "s.pdf", ConvertOptions(max_images=1))

        assert [image.section_index for image in result.images] == [1]
        assert "There are many images, so only 1 were selected for description (scanned pages first). 1 page(s) whose text " \
               "exists only as an image (2) were left out and are empty." in result.warnings
        assert not any("left as placeholders only" in warning for warning in result.warnings)

    def test_pictures_left_out_beside_pages_are_counted_apart(self):
        from opendockit.converter import _prepare_images
        from opendockit.models import Extraction, Section, SectionKind, marker_key

        extraction = Extraction()
        with marker_key("k"):
            page = extraction.add_image(builder.png_bytes(400, 300, seed=1), kind=ImageKind.PAGE)
            figure = extraction.add_image(builder.png_bytes(400, 300, seed=2))
        sections = [Section(SectionKind.PAGE, 1, "", None, page), Section(SectionKind.PAGE, 2, "", None, figure)]
        warnings: list[str] = []

        images, _ = _prepare_images(extraction.images, sections, ConvertOptions(max_images=0), warnings, "k")

        assert images == []
        assert warnings == ["There are many images, so only 0 were selected for description (scanned pages first). 1 page(s) "
                            "whose text exists only as an image (1) were left out and are empty, and 1 other image(s) were "
                            "left as placeholders only."]


def _noise_tiles(seed: int, side: int = 1024) -> bytes:
    """A 1-bit PNG of one 64×64 tile of noise repeated: a few KB as PNG, hundreds of KB once re-encoded as JPEG."""
    import random

    rng = random.Random(seed)
    tile = Image.frombytes("1", (64, 64), bytes(rng.randrange(256) for _ in range(512)))
    image = Image.new("1", (side, side))
    for x in range(0, side, 64):
        for y in range(0, side, 64):
            image.paste(tile, (x, y))
    buffer = BytesIO()
    image.save(buffer, format="PNG", optimize=True)
    return buffer.getvalue()


def _prepared_bytes(data: bytes) -> int:
    image = prepare_image(data, min_side=64, max_side=2048)
    return len(image.data) + sum(len(tile) for tile in image.tiles)


class TestPreparedImageBudget:
    """Every prepared picture was kept, with no bound on their total: a 4.6 KB noise-tile PNG re-encodes to a 3 MB JPEG, so a
    376 KB DOCX with 300 of them gave 920 MB of picture bytes (2.3 GB in the server of an IsolatedConverter). The prepared
    pictures of a document now take at most `max_uncompressed_bytes`; the ones past it keep their placeholder."""

    def _docx(self, pictures: list[bytes]) -> bytes:
        from docx import Document
        from docx.shared import Inches

        document = Document()
        document.add_paragraph("Pictures follow.")
        for index, picture in enumerate(pictures):
            document.add_picture(BytesIO(picture), width=Inches(1))
            document.inline_shapes[index]._inline.docPr.set("descr", f"Floor plan {index + 1}")
        buffer = BytesIO()
        document.save(buffer)
        return buffer.getvalue()

    def test_pictures_past_the_budget_keep_their_placeholder_with_one_warning(self):
        pictures = [_noise_tiles(seed) for seed in range(4)]
        sizes = [_prepared_bytes(picture) for picture in pictures]
        data = self._docx(pictures)
        assert len(data) < sizes[0]  # each picture grows beyond the whole file once prepared

        result = convert(data, "a.docx", ConvertOptions(max_uncompressed_bytes=sizes[0] + sizes[1] + sizes[2] // 2))

        assert [image.alt for image in result.images] == ["Floor plan 1", "Floor plan 2"]
        assert "[Image: Floor plan 3]" in result.text and "[Image: Floor plan 4]" in result.text
        assert result.warnings == ["The images take too much memory once prepared (more than max_uncompressed_bytes), so 2 "
                                   "image(s) were left as placeholders only."]

    def test_pictures_within_the_default_budget_are_all_kept(self):
        data = self._docx([_noise_tiles(seed) for seed in range(4)])

        result = convert(data, "a.docx")

        assert [image.alt for image in result.images] == ["Floor plan 1", "Floor plan 2", "Floor plan 3", "Floor plan 4"]
        assert result.warnings == []

    def test_scanned_pages_are_prepared_before_pictures_and_pages_left_out_are_named(self):
        from opendockit.converter import _prepare_images
        from opendockit.models import Extraction, Section, SectionKind, marker_key

        extraction = Extraction()
        with marker_key("k"):
            figure = extraction.add_image(_noise_tiles(1))
            first = extraction.add_image(_noise_tiles(2), kind=ImageKind.PAGE)
            second = extraction.add_image(_noise_tiles(3), kind=ImageKind.PAGE)
        sections = [Section(SectionKind.PAGE, 1, "", None, "text " + figure), Section(SectionKind.PAGE, 2, "", None, first),
                    Section(SectionKind.PAGE, 3, "", None, second)]
        warnings: list[str] = []
        budget = _prepared_bytes(_noise_tiles(2)) + 1

        images, fallbacks = _prepare_images(extraction.images, sections, ConvertOptions(max_uncompressed_bytes=budget),
                                            warnings, "k")

        assert [image.section_index for image in images] == [2]
        assert fallbacks == {1: "[Image]", 2: "", 3: ""}
        assert warnings == ["The images take too much memory once prepared (more than max_uncompressed_bytes), so 1 page(s) "
                            "whose text exists only as an image (3) were left out and are empty, and 1 other image(s) were "
                            "left as placeholders only."]

    def test_logo_and_icon_past_the_budget_leave_nothing_and_are_not_counted(self):
        logo = builder.png_bytes(300, 200, seed=9)
        first = _noise_tiles(1, side=2048)  # about 3 MB prepared: more than the parts of the DOCX itself
        data = self._docx([first, _noise_tiles(2), logo, logo, logo, builder.png_bytes(16, 16, seed=2)])

        result = convert(data, "a.docx", ConvertOptions(max_uncompressed_bytes=_prepared_bytes(first) + 1))

        assert [image.alt for image in result.images] == ["Floor plan 1"]
        assert result.text == "Pictures follow.\n\n[Image: Floor plan 1]\n\n[Image: Floor plan 2]"
        assert result.warnings == ["The images take too much memory once prepared (more than max_uncompressed_bytes), so 1 "
                                   "image(s) were left as placeholders only."]

    def test_the_first_picture_is_kept_even_when_it_alone_is_over_the_budget(self):
        # One picture is bounded by `image_max_side` already; a lone upload under a lowered option is prepared as before.
        result = convert(builder.png_bytes(400, 300), "a.png", ConvertOptions(max_uncompressed_bytes=100))

        assert len(result.images) == 1
        assert result.warning_codes == ["needs_ocr"]   # nobody read it; it is not said to be too large


def _chunks(data: bytes) -> list[tuple[bytes, bytes, bool]]:
    """(kind, body, whether its CRC is right) of every chunk of a PNG."""
    chunks, position = [], 8
    while position < len(data):
        length = int.from_bytes(data[position:position + 4], "big")
        kind, body = data[position + 4:position + 8], data[position + 8:position + 8 + length]
        crc = int.from_bytes(data[position + 8 + length:position + 12 + length], "big")
        chunks.append((kind, body, zlib.crc32(kind + body) == crc))
        position += 12 + length
    return chunks


def _photo(width: int = 600, height: int = 400) -> Image.Image:
    """An opaque RGBA picture like a photo pasted into a document: a gradient under a pattern (the alpha band is all 255).
    The same picture every call."""
    gradient = Image.linear_gradient("L").resize((width, height)).convert("RGB")
    pattern = Image.frombytes("L", (width, height), bytes((x * 7919 + y * 104729) % 251 for y in range(height)
                                                          for x in range(width))).convert("RGB")
    return Image.blend(gradient, pattern, 0.35).convert("RGBA")


def _png_file(picture: Image.Image, **options) -> bytes:
    buffer = BytesIO()
    picture.save(buffer, format="PNG", **options)
    return buffer.getvalue()


def _png_chunk(kind: bytes, body: bytes) -> bytes:
    return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))


def _rgba_png(picture: Image.Image, *, interlaced: bool = False, after_rows: bytes = b"", before: bytes = b"",
              after: bytes = b"", end: bytes = b"") -> bytes:
    """An 8-bit RGBA PNG written chunk by chunk (unfiltered rows, Adam7 passes when `interlaced`), with `after_rows` inflated
    after the rows in the same zlib stream, the chunks `before` and `after` the picture data, and `end` inside IEND."""
    width, height = picture.size
    pixels = picture.tobytes()
    passes = ((0, 0, 8, 8), (4, 0, 8, 8), (0, 4, 4, 8), (2, 0, 4, 4), (0, 2, 2, 4), (1, 0, 2, 2), (0, 1, 1, 2)) if interlaced \
        else ((0, 0, 1, 1),)
    rows = b"".join(b"\x00" + b"".join(pixels[(y * width + x) * 4:(y * width + x) * 4 + 4] for x in range(x0, width, dx))
                    for x0, y0, dx, dy in passes if x0 < width for y in range(y0, height, dy))
    header = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, int(interlaced))
    return (b"\x89PNG\r\n\x1a\n" + _png_chunk(b"IHDR", header) + before
            + _png_chunk(b"IDAT", zlib.compress(rows + after_rows, 9)) + after + _png_chunk(b"IEND", end))


class TestPngPassedOnAsItIs:
    """An 8-bit RGBA PNG that needs no change was decoded and compressed again with the same pixels: the PNG compression of
    `Image.save` was most of the conversion time of a picture-heavy document (a real HWP with 51 pictures: 550 ms, 420 ms
    of it compressing, against 25 ms with pictures not decoded). Its file is handed on with only the chunks the rewrite
    had, so the pixels and the metadata left out are what they were."""

    def test_rgba_png_that_needs_no_change_is_its_own_picture_data(self):
        from PIL import PngImagePlugin

        picture = _photo()
        text = PngImagePlugin.PngInfo()
        text.add_text("Comment", "Taken at 37.5665 N, 126.9780 E")
        data = _png_file(picture, pnginfo=text, compress_level=9)  # not what the rewrite writes (level 6)

        result = prepare_image(data, min_side=1, max_side=2048)

        assert result.mime_type == "image/png" and (result.width, result.height) == picture.size
        assert [kind for kind, _, _ in _chunks(result.data)] == [b"IHDR", *[b"IDAT"] * (len(_chunks(data)) - 3), b"IEND"]
        assert result.data == b"\x89PNG\r\n\x1a\n" + b"".join(
            struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))
            for kind, body, _ in _chunks(data) if kind != b"tEXt")
        assert b"126.9780" not in result.data
        assert Image.open(BytesIO(result.data)).tobytes() == picture.tobytes()

    def test_colour_profile_is_kept_as_the_rewrite_kept_it(self):
        from PIL import ImageCms

        profile = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()

        result = prepare_image(_png_file(_photo(), icc_profile=profile), min_side=1, max_side=2048)

        assert Image.open(BytesIO(result.data)).info["icc_profile"] == profile

    @pytest.mark.parametrize("profile_chunk", [
        b"Profile of 37.5665 N\0\0" + zlib.compress(b"PROFILE"),            # a name of the file's own
        b"ICC Profile\0\0" + zlib.compress(b"PROFILE") + b"HIDDEN" * 20,    # bytes after the zlib stream, which Pillow ignores
    ], ids=["name", "after-the-stream"])
    def test_colour_profile_is_written_as_the_rewrite_writes_it(self, profile_chunk):
        picture = _photo()

        result = prepare_image(_rgba_png(picture, before=_png_chunk(b"iCCP", profile_chunk)), min_side=1, max_side=2048)

        assert [kind for kind, _, _ in _chunks(result.data)][:2] == [b"IHDR", b"iCCP"]
        assert _chunks(result.data)[1][1] == b"ICC Profile\0\0" + zlib.compress(b"PROFILE")
        assert Image.open(BytesIO(result.data)).tobytes() == picture.tobytes()

    @pytest.mark.parametrize("profiles", [
        [b"x\0\0" + b"HIDDEN not zlib"],                                      # Pillow reads no profile
        [b"x\0\0" + zlib.compress(b"HIDDEN first"), b"x\0\0" + zlib.compress(b"second")],  # Pillow takes one
    ], ids=["not-zlib", "two"])
    def test_colour_profile_pillow_did_not_take_is_not_handed_on(self, profiles):
        picture = _photo()
        before = b"".join(_png_chunk(b"iCCP", body) for body in profiles)

        data = _rgba_png(picture, before=before)
        taken = Image.open(BytesIO(data)).info.get("icc_profile")    # the last of them before Pillow 13.1, the first since

        result = prepare_image(data, min_side=1, max_side=2048)

        iccp = [body for kind, body, _ in _chunks(result.data) if kind == b"iCCP"]
        assert len(iccp) <= 1 and b"HIDDEN" not in result.data
        assert all(zlib.decompress(body.split(b"\0", 1)[1][1:]) == taken for body in iccp)
        assert Image.open(BytesIO(result.data)).tobytes() == picture.tobytes()

    def test_colour_profile_after_the_picture_data_is_written_anew(self):
        """libpng refuses an iCCP after IDAT as out of place; Pillow reads it, and the rewrite writes it before the data."""
        picture = _photo()
        profile = _png_chunk(b"iCCP", b"ICC Profile\0\0" + zlib.compress(b"PROFILE"))

        result = prepare_image(_rgba_png(picture, after=profile), min_side=1, max_side=2048)

        kinds = [kind for kind, _, _ in _chunks(result.data)]
        assert b"iCCP" not in kinds or kinds.index(b"iCCP") < kinds.index(b"IDAT")
        assert Image.open(BytesIO(result.data)).tobytes() == picture.tobytes()

    def test_end_chunk_with_a_payload_is_written_anew(self):
        picture = _photo()

        result = prepare_image(_rgba_png(picture, end=b"HIDDEN" * 100), min_side=1, max_side=2048)

        assert _chunks(result.data)[-1][:2] == (b"IEND", b"")
        assert Image.open(BytesIO(result.data)).tobytes() == picture.tobytes()

    @staticmethod
    def _turned_by_exif() -> bytes:
        exif = Image.Exif()
        exif[0x0112] = 3  # turned 180°: the size alone does not tell
        return _png_file(_photo(), exif=exif.tobytes())

    @staticmethod
    def _turned_by_xmp() -> bytes:
        from PIL import PngImagePlugin

        xmp = PngImagePlugin.PngInfo()
        xmp.add_itxt("XML:com.adobe.xmp", '<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF><rdf:Description '
                                          'tiff:Orientation="3"/></rdf:RDF></x:xmpmeta>')
        return _png_file(_photo(), pnginfo=xmp)

    @pytest.mark.parametrize("make", [_turned_by_exif, _turned_by_xmp], ids=["exif", "xmp"])
    def test_picture_with_an_orientation_is_turned(self, make):
        result = prepare_image(make.__func__(), min_side=1, max_side=2048)

        assert Image.open(BytesIO(result.data)).tobytes() == _photo().rotate(180).tobytes()

    def test_picture_over_the_long_side_is_shrunk(self):
        result = prepare_image(_png_file(_photo()), min_side=1, max_side=300)

        assert (result.width, result.height) == (300, 200)

    def test_16_bit_picture_is_written_at_8_bits(self):
        row = b"".join(struct.pack(">HHHH", x * 100, 30_000, 60_000, 65_535) for x in range(300))
        data = _png(300, 200, 16, 6, row, b"")
        data = data.replace(data[33:33 + 12], b"")  # without the tRNS chunk, which a colour type 6 picture cannot have

        result = prepare_image(data, min_side=1, max_side=2048)

        assert _chunks(result.data)[0][1][8:10] == b"\x08\x06"

    def test_file_written_without_compression_is_compressed(self):
        data = _png_file(_photo(), compress_level=0)

        result = prepare_image(data, min_side=1, max_side=2048)

        assert len(result.data) < len(data) / 2
        assert Image.open(BytesIO(result.data)).tobytes() == Image.open(BytesIO(data)).tobytes()

    def test_animation_gives_its_first_frame_only(self):
        first, second = _photo(), _photo().transpose(Image.Transpose.FLIP_LEFT_RIGHT)
        data = _png_file(first, save_all=True, append_images=[second])
        assert b"acTL" in data

        result = prepare_image(data, min_side=1, max_side=2048)

        assert b"acTL" not in result.data and b"fdAT" not in result.data
        assert Image.open(BytesIO(result.data)).tobytes() == first.tobytes()

    def test_frame_control_without_an_animation_is_written_anew(self):
        """An `fcTL` before the picture data makes Pillow decode it into the frame's box only, even without `acTL`: handed on
        without the chunk, the file showed the whole picture where the rewrite holds one row and the rest transparent."""
        picture = _photo()
        frame = _png_chunk(b"fcTL", struct.pack(">IIIIIHHBB", 0, picture.width, 1, 0, 0, 1, 1, 0, 0))
        data = _rgba_png(picture, before=frame)

        result = prepare_image(data, min_side=1, max_side=2048)

        assert Image.open(BytesIO(result.data)).tobytes() == Image.open(BytesIO(data)).convert("RGBA").tobytes()

    def test_picture_data_with_a_wrong_crc_is_written_anew(self):
        data = bytearray(_png_file(_photo()))
        end = data.index(b"IEND") - 4  # the CRC of the last IDAT chunk ends where the IEND chunk's length starts
        data[end - 4:end] = b"\x00\x00\x00\x00"

        try:
            result = prepare_image(bytes(data), min_side=1, max_side=2048)
        except ImageUnreadable:
            return  # a Pillow that checks the CRC of the picture data refuses it: nothing is handed on either
        assert all(right for _, _, right in _chunks(result.data))

    @staticmethod
    def _with_chunks(data: bytes, chunks: list[tuple[bytes, bytes]]) -> bytes:
        def chunk(kind: bytes, body: bytes) -> bytes:
            return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))
        return b"\x89PNG\r\n\x1a\n" + b"".join(chunk(kind, body) for kind, body in chunks)

    def test_second_header_chunk_is_written_anew(self):
        """libpng refuses a picture with an IHDR out of place; Pillow reads it. (IDAT chunks apart Pillow refuses itself.)"""
        chunks = [(kind, body) for kind, body, _ in _chunks(_png_file(_photo()))]
        header, picture, end = chunks[0], [chunk for chunk in chunks if chunk[0] == b"IDAT"], chunks[-1]

        result = prepare_image(self._with_chunks(b"", [header, *picture, header, end]), min_side=1, max_side=2048)

        assert [kind for kind, _, _ in _chunks(result.data)].count(b"IHDR") == 1
        assert Image.open(BytesIO(result.data)).tobytes() == _photo().tobytes()

    def test_bytes_hidden_after_the_picture_data_are_not_handed_on(self):
        chunks = [(kind, body) for kind, body, _ in _chunks(_png_file(_photo()))]
        picture = b"".join(body for kind, body in chunks if kind == b"IDAT") + b"HIDDEN-PAYLOAD" * 10
        data = self._with_chunks(b"", [chunks[0], (b"IDAT", picture), chunks[-1]])

        result = prepare_image(data, min_side=1, max_side=2048)

        assert b"HIDDEN" not in result.data
        assert Image.open(BytesIO(result.data)).tobytes() == _photo().tobytes()

    def test_picture_data_that_inflates_past_its_rows_is_written_anew(self, monkeypatch):
        """Zeros after the rows in the zlib stream: 8 MB of them inflate to 8 GB, which were inflated whole (3–10 s) to see where
        the stream ended and then handed on, against 0.05 s for the rewrite. Inflating stops just past the rows."""
        import opendockit.image as image_module

        inflated, decompressobj = [], zlib.decompressobj

        class Counting:
            def __init__(self):
                self._stream = decompressobj()

            def decompress(self, data, max_length=0):
                out = self._stream.decompress(data, max_length)
                inflated.append(len(out))
                return out

            def __getattr__(self, name):
                return getattr(self._stream, name)

        monkeypatch.setattr(image_module.zlib, "decompressobj", Counting)
        picture = _photo()
        rows = picture.height * (1 + picture.width * 4)

        result = prepare_image(_rgba_png(picture, after_rows=bytes(64 << 20)), min_side=1, max_side=2048)

        assert sum(inflated) <= rows + 1
        assert len(result.data) < 1 << 20 and _chunks(result.data)[0][1][8:10] == b"\x08\x06"
        picture_data = zlib.decompress(b"".join(body for kind, body, _ in _chunks(result.data) if kind == b"IDAT"))
        assert len(picture_data) == rows
        assert Image.open(BytesIO(result.data)).tobytes() == picture.tobytes()

    @pytest.mark.parametrize("interlaced", [False, True], ids=["rows", "adam7"])
    def test_picture_data_of_exactly_its_rows_is_handed_on(self, interlaced):
        for size in ((600, 400), (301, 203), (97, 410), (410, 97)):  # sizes whose passes are cut short
            picture = _photo(*size)
            data = _rgba_png(picture, interlaced=interlaced)

            result = prepare_image(data, min_side=1, max_side=2048)

            assert result.data == data, size
            assert Image.open(BytesIO(result.data)).tobytes() == picture.tobytes()

    @staticmethod
    def _generated_pngs():
        """(name, file) of RGBA PNGs as writers make them and with each anomaly a file can hold."""
        from PIL import PngImagePlugin

        profile = b"ICC Profile\0\0" + zlib.compress(b"PROFILE")
        text = PngImagePlugin.PngInfo()
        text.add_text("Comment", "a note")
        text.add_itxt("Title", "a title", zip=True)
        for size in ((600, 400), (257, 129)):
            picture = _photo(*size)
            yield f"pillow {size}", _png_file(picture)
            yield f"pillow level 9 {size}", _png_file(picture, compress_level=9)
            yield f"pillow text {size}", _png_file(picture, pnginfo=text)
            yield f"pillow profile {size}", _png_file(picture, icc_profile=b"PROFILE")
            for interlaced in (False, True):
                name = f"{size} {'adam7' if interlaced else 'rows'}"

                def png(interlaced=interlaced, picture=picture, **parts):
                    return _rgba_png(picture, interlaced=interlaced, **parts)
                plain = png()
                chunks = _chunks(plain)
                yield f"plain {name}", plain
                body = chunks[1][1]
                split = b"".join(_png_chunk(b"IDAT", body[i:i + 997]) for i in range(0, len(body), 997))
                yield f"split data {name}", plain.replace(_png_chunk(b"IDAT", body), split)
                yield f"split by a chunk {name}", plain.replace(
                    _png_chunk(b"IDAT", body), _png_chunk(b"IDAT", body[:500]) + _png_chunk(b"tEXt", b"a\0b")
                    + _png_chunk(b"IDAT", body[500:]))
                yield f"colour chunks {name}", png(before=_png_chunk(b"gAMA", struct.pack(">I", 45455))
                                                   + _png_chunk(b"sRGB", b"\0") + _png_chunk(b"pHYs", bytes(9))
                                                   + _png_chunk(b"PLTE", bytes(30)))
                yield f"profile {name}", png(before=_png_chunk(b"iCCP", profile))
                yield f"profile named {name}", png(before=_png_chunk(b"iCCP", b"HIDDEN\0\0" + zlib.compress(b"PROFILE")))
                yield f"profile tail {name}", png(before=_png_chunk(b"iCCP", profile + b"HIDDEN"))
                yield f"profile not zlib {name}", png(before=_png_chunk(b"iCCP", b"x\0\0HIDDEN"))
                yield f"two profiles {name}", png(before=_png_chunk(b"iCCP", b"x\0\0" + zlib.compress(b"HIDDEN"))
                                                  + _png_chunk(b"iCCP", profile))
                yield f"profile after the data {name}", png(after=_png_chunk(b"iCCP", profile))
                yield f"end payload {name}", png(end=b"HIDDEN")
                if not interlaced:   # Pillow cannot read interlaced data into a frame's box at all (unreadable on main too)
                    yield f"frame control {name}", png(before=_png_chunk(b"fcTL", struct.pack(
                        ">IIIIIHHBB", 0, picture.width, 1, 0, 0, 1, 1, 0, 0)))
                yield f"after the rows {name}", png(after_rows=b"HIDDEN" * 50)
                yield f"zeros after the rows {name}", png(after_rows=bytes(1 << 22))
                yield f"after the stream {name}", plain.replace(_png_chunk(b"IDAT", body), _png_chunk(b"IDAT", body + b"HIDDEN"))
                yield f"after the end {name}", plain + b"HIDDEN"
                yield f"text after the data {name}", png(after=_png_chunk(b"tEXt", b"Comment\0HIDDEN"))
                yield f"private chunk {name}", png(before=_png_chunk(b"prVt", b"HIDDEN"))

    def test_handed_on_file_means_what_the_rewrite_means(self, monkeypatch):
        """Differential: whatever is handed on carries the pixels and the chunks (type, order and content, the picture data
        aside) of the rewrite, inflates to exactly its rows and holds nothing after IEND; otherwise it is the rewrite."""
        import opendockit.image as image_module

        handed_on = set()
        for name, data in self._generated_pngs():
            try:
                result = prepare_image(data, min_side=1, max_side=2048)
            except ImageUnreadable:
                assert name.startswith("split by a chunk"), name   # Pillow refuses picture data chunks apart itself
                continue
            with monkeypatch.context() as patched:
                patched.setattr(image_module, "_png_as_it_is", lambda *args: None)
                rewrite = prepare_image(data, min_side=1, max_side=2048)
            if result.data == rewrite.data:
                continue
            handed_on.add(name)
            ours, theirs = _chunks(result.data), _chunks(rewrite.data)
            assert all(right for _, _, right in ours), name
            def described(chunks):   # the interlacing of the rows is how they are stored, not what they mean
                return [(kind, body[:12] if kind == b"IHDR" else body) for kind, body, _ in chunks if kind != b"IDAT"]
            assert described(ours) == described(theirs), name
            kinds = [kind for kind, _, _ in ours]
            assert kinds[0] == b"IHDR" and kinds[-1] == b"IEND" and kinds.count(b"IDAT") >= 1, name
            first = kinds.index(b"IDAT")
            assert set(kinds[first:-1]) == {b"IDAT"} and b"IDAT" not in kinds[:first], name   # the data together, nothing after
            assert result.data.endswith(_png_chunk(b"IEND", b"")), name
            width, height = result.width, result.height
            passes = ((0, 0, 8, 8), (4, 0, 8, 8), (0, 4, 4, 8), (2, 0, 4, 4), (0, 2, 2, 4), (1, 0, 2, 2), (0, 1, 1, 2)) \
                if ours[0][1][12] == 1 else ((0, 0, 1, 1),)
            expected = sum(len(range(y0, height, dy)) * (1 + 4 * len(range(x0, width, dx)))
                           for x0, y0, dx, dy in passes if x0 < width and y0 < height)
            stream = zlib.decompressobj()
            assert len(stream.decompress(b"".join(body for kind, body, _ in ours if kind == b"IDAT"))) == expected, name
            assert stream.eof and not stream.unused_data, name
            shown, written = Image.open(BytesIO(result.data)), Image.open(BytesIO(rewrite.data))
            assert shown.tobytes() == written.tobytes() and shown.info.get("icc_profile") == written.info.get("icc_profile"), name
        # The pass-through is still taken for what writers make
        assert {"pillow level 9 (600, 400)", "plain (600, 400) rows",
                "plain (600, 400) adam7", "split data (600, 400) rows", "colour chunks (600, 400) rows",
                "profile (600, 400) rows", "profile named (600, 400) rows", "after the end (600, 400) rows"} <= handed_on

    def test_pictures_that_need_a_change_are_still_rewritten(self):
        """A palette picture with a transparent entry, a grey one with alpha: made RGBA and written as before."""
        palette = _photo().convert("RGB").convert("P", palette=Image.Palette.ADAPTIVE)
        palette.info["transparency"] = 0
        grey = _photo().convert("LA")

        for picture in (palette, grey):
            result = prepare_image(_png_file(picture), min_side=1, max_side=2048)
            assert _chunks(result.data)[0][1][8:10] == b"\x08\x06"

    @pytest.mark.timing
    def test_handing_on_takes_a_fraction_of_compressing_again(self):
        """Measured: 13 ms against 88 ms before for a 1500×1000 opaque RGBA photo, of which 67 ms was compressing it.

        Handing on inflates the picture data once, to count its rows (`_png_as_it_is`), with the zlib of the interpreter;
        Pillow compresses with the zlib of its wheel, and one is not as fast as the other on every build. The Python 3.11.5
        that uv installs on x86-64 Linux inflates this picture in 30 ms on a CI runner where 3.12 takes 5 ms: handing on,
        with nothing written anew, came to 0.52 of compressing there (0.19 under 3.12) and the half was not kept. That
        inflation is timed on its own, with the same zlib on the same data, and taken out, which leaves Pillow's reading
        against Pillow's writing. On seven runners (Linux under 3.11.5, 3.12 and 3.14, macOS, Windows) what is left is
        0.10 to 0.36 of the bound, and 1.4 to 2.6 times the bound with the picture written anew. Compressing with the
        interpreter's zlib is no reference in its place: under 3.12 on x86-64 Linux it took well under half of Pillow's
        writing, and the bound failed with the picture handed on.
        """
        picture = _photo(1500, 1000)
        data = _png_file(picture)
        picture_data = b"".join(body for kind, body, _ in _chunks(data) if kind == b"IDAT")

        prepared = fastest(lambda: prepare_image(data, min_side=1, max_side=2048))
        inflated = fastest(lambda: zlib.decompress(picture_data))
        compressed = fastest(lambda: picture.save(BytesIO(), format="PNG"))

        assert prepared - inflated < compressed / 2


class TestStoredByAnEarlierRelease:
    """Results are stored to be described later (docs/server.md), also over an upgrade. What an earlier release pickled lacks
    the fields added since: 0.4.3 had no `cut_short` and no `warning_pages`."""

    @staticmethod
    def _stored(value, *missing: str):
        """`value` as a release without the fields `missing` pickled it."""
        make, arguments, (nothing, held), *_ = value.__reduce_ex__(4)
        earlier = make(*arguments)
        earlier.__setstate__((nothing, {name: content for name, content in held.items() if name not in missing}))
        return earlier

    @pytest.mark.parametrize("data", [builder.docx_with_images(), builder.png_bytes(400, 300), b"# a\n\nb"],
                             ids=["document", "picture", "no picture"])
    def test_it_is_described_as_a_new_one(self, data):
        class Describer:
            async def describe(self, image):
                return "a red square"

        new = convert(data)
        old = self._stored(new, "warning_pages")
        old.images = [self._stored(image, "cut_short") for image in old.images]

        assert old == new
        assert render(old).text == render(new).text
        described = asyncio.run(describe_images(old, Describer()))
        assert described == asyncio.run(describe_images(new, Describer()))
        assert described.warning_details == asyncio.run(describe_images(new, Describer())).warning_details

    def test_the_fields_it_lacks_are_its_own(self):
        """Two results do not share one default dict."""
        one, other = (self._stored(convert(b"a"), "warning_pages") for _ in range(2))
        one.warning_pages["x"] = (1,)

        assert other.warning_pages == {}

    def test_one_of_this_release_comes_back_as_it_was(self):
        result = convert(builder.docx_with_images())
        result.images[0].cut_short = True

        assert pickle.loads(pickle.dumps(result)) == result == copy.deepcopy(result)


class TestTextDrawnAsOutlines:
    """A page printed from a browser without its fonts: the date, the title and the address in the margins are characters, the
    article between them is drawn as shapes. It came out as its margins, with no warning."""

    @staticmethod
    def _page(sizes, *, rows: int = 12, letters: int = 40, pitch: float = 7.5, middle: str = "",
              pages: int = 1, on_its_head: bool = False) -> bytes:
        """A head and a foot of characters, and between them rows of filled shapes, their widths and heights from `sizes`."""
        from reportlab.pdfgen import canvas

        buffer = BytesIO()
        pdf = canvas.Canvas(buffer, pagesize=(595, 842))
        for _ in range(pages):
            if on_its_head:
                pdf.translate(595, 842)
                pdf.rotate(180)
            pdf.drawString(40, 815, "4/22/25, 7:39 PM  New initiatives for members")
            pdf.drawString(40, 20, "https://example.org/blog  3/4")
            pdf.drawString(60, 420, middle)
            for row in range(rows):
                for letter in range(letters):
                    width, height = sizes[(letter * 3 + row) % len(sizes)]
                    x, y = 60 + letter * pitch, 700 - row * 20
                    path = pdf.beginPath()
                    path.moveTo(x, y)
                    path.curveTo(x, y + height / 2, x + width / 2, y + height, x + width, y + height)
                    path.lineTo(x + width, y)
                    path.close()
                    pdf.drawPath(path, stroke=0, fill=1)
            pdf.showPage()
        pdf.save()
        return buffer.getvalue()

    LETTERS = ((4, 5), (5, 7), (2, 7), (6, 5), (5.5, 5), (3, 6.5), (7, 5))
    SENTENCE = "have their text drawn as shapes, so it was not read: they need OCR."

    def _named(self, data: bytes, **options) -> list[int]:
        result = convert(data, "a.pdf", ConvertOptions(**options))
        return [page for detail in result.warning_details if self.SENTENCE in detail.message for page in detail.pages]

    @pytest.mark.parametrize("on_its_head", [False, True])
    def test_the_page_is_handed_over_whole(self, on_its_head):
        result = described(self._page(self.LETTERS, on_its_head=on_its_head), "a.pdf")

        assert [image.kind for image in result.images] == [ImageKind.PAGE]
        assert "New initiatives for members" in result.text and not result.warnings

    def test_syllables_of_hangul_drawn_in_pieces_are_letters(self):
        """Three shapes to a syllable, side by side and under each other: no two of a line need share a baseline."""
        from reportlab.pdfgen import canvas

        buffer = BytesIO()
        pdf = canvas.Canvas(buffer, pagesize=(595, 842))
        pdf.drawString(40, 815, "4/22/25  3")
        for row in range(6):
            for letter in range(24):
                x, y, more = 60 + letter * 10, 700 - row * 18, (letter * 5 + row) % 7 / 5
                for left, low, width, height in ((0, 4 + more, 4 + more, 4 + more / 2), (6 + more / 2, 3, 1.5 + more / 2, 6), (2, more / 2, 5 + more, 2)):
                    pdf.ellipse(x + left, y + low, x + left + width, y + low + height, stroke=0, fill=1)
        pdf.save()

        assert self._named(buffer.getvalue(), extract_images=False) == [1]

    def test_without_pictures_the_page_is_named(self):
        data = self._page(self.LETTERS)

        assert self._named(data, extract_images=False) == [1]
        assert convert(data, "a.pdf", ConvertOptions(extract_images=False)).warning_codes == ["needs_ocr"]

    def test_past_the_number_of_pictures_the_page_is_named(self):
        assert self._named(self._page(self.LETTERS), max_images=0) == [1]

    def test_a_page_whose_page_number_is_taken_off_is_named(self):
        """Nothing is left of it once its running lines are gone."""
        result = convert(self._page(self.LETTERS, pages=4), "a.pdf", ConvertOptions(extract_images=False))

        assert {page for detail in result.warning_details for page in detail.pages} == {1, 2, 3, 4}

    @pytest.mark.parametrize(("sizes", "more"), [
        (((5, 5),), {}),
        (LETTERS, {"pitch": 13}),
        (((6, 5), (6, 9), (6, 14), (6, 7)), {}),
        (LETTERS, {"rows": 2}),
        (LETTERS, {"letters": 12}),
        (LETTERS, {"middle": "A sentence in the middle of the page is text of its own."}),
    ], ids=["dots", "markers apart", "bars of a chart", "two rows", "short rows", "text between the margins"])
    def test_other_shapes_say_nothing(self, sizes, more):
        result = convert(self._page(sizes, **more), "a.pdf")

        assert not result.images and not result.warnings
