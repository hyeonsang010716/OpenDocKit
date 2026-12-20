"""The pictures of a Word 97-2003 document read without LibreOffice (`_doc_pictures`, `legacy.extract_doc_natively`)."""

import struct

import pytest

from opendockit import ConvertOptions, convert
from opendockit.extractors import _doc_pictures, legacy
from tests.builder import (
    doc_bytes,
    doc_picture,
    doc_picture_at,
    emf_bytes,
    escher_record,
    escher_shape,
    png_bytes,
    wmf_bytes,
    xls_emf_blip,
    xls_png_blip,
)
from tests.timing import fastest


LARGE, SMALLER = xls_png_blip(png_bytes(200, 120)), xls_png_blip(png_bytes(140, 90, seed=3))


@pytest.fixture(autouse=True)
def _no_libreoffice(monkeypatch):
    monkeypatch.setattr(legacy, "find_soffice", lambda: None)


def _sizes(result) -> list[tuple[int, int]]:
    return [(image.width, image.height) for image in result.images]


def _in_line(paragraphs, *pictures: bytes, options: ConvertOptions | None = None, more: bytes = b"", **rest):
    """The document whose every U+0001 is the next of `pictures`."""
    text = "".join(text + "\r" for text, *_ in paragraphs)
    places = [sum(map(len, pictures[:index])) for index in range(len(pictures))]
    looks = tuple(doc_picture_at(cp, place, more)
                  for cp, place in zip((cp for cp, char in enumerate(text) if char == "\x01"), places, strict=True))
    return convert(doc_bytes(paragraphs, data_stream=b"".join(pictures), looks=looks, **rest), "a.doc", options or ConvertOptions())


class TestPicturesInTheLine:
    def test_each_stands_after_its_paragraph(self):
        result = _in_line([("First.", 0, "p"), ("\x01", 0, "p"), ("Second.", 0, "p"), ("With a \x01 in it.", 0, "p"), ("Last.", 0, "p")],
                          doc_picture(SMALLER), doc_picture(LARGE))

        assert result.text == "First.\n\n[Image]\n\nSecond.\n\nWith a in it.\n\n[Image]\n\nLast."
        assert _sizes(result) == [(140, 90), (200, 120)]
        assert result.warnings == [legacy.NATIVE_WARNING]

    def test_a_heading_and_a_list_item_stay_what_they_are(self):
        """A picture written into the text of its paragraph would count for its length and its marks."""
        lists = {"list_definitions": (((0, "%1."),),), "items": {1: (1, 0), 2: (1, 0), 3: (1, 0)}}
        paragraphs = [("Title \x01", 1, "p"), ("one\x01", 0, "p"), ("\x01", 0, "p"), ("two", 0, "p")]
        with_pictures = _in_line(paragraphs, *[doc_picture(LARGE), doc_picture(SMALLER), doc_picture(LARGE)], **lists)
        without = _in_line(paragraphs, *[doc_picture(LARGE), doc_picture(SMALLER), doc_picture(LARGE)], **lists,
                           options=ConvertOptions(extract_images=False))

        assert with_pictures.text == "# Title\n\n[Image]\n\n1. one\n\n[Image]\n\n[Image]\n\n3. two"
        assert without.text == "# Title\n\n1. one\n3. two" and without.images == []

    def test_in_the_cell_of_a_table(self):
        cells = [("\x01", 0, "cell"), ("right", 0, "cell"), ("", 0, "row"), ("a", 0, "cell"), ("b\x01", 0, "cell"), ("", 0, "row")]

        assert _in_line(cells, doc_picture(LARGE), doc_picture(SMALLER)).text == "| [Image] | right |\n| --- | --- |\n| a | b [Image] |"

    def test_the_result_of_a_field_is_shown_and_its_instruction_is_not(self):
        paragraphs = [("A\x13INCLUDEPICTURE \x01\x14\x01\x15.", 0, "p")]

        assert _sizes(_in_line(paragraphs, doc_picture(LARGE), doc_picture(SMALLER))) == [(140, 90)]

    @pytest.mark.parametrize("sprm", [0x083C, 0x0800])   # hidden, deleted with the changes tracked
    def test_hidden_and_deleted_ones_are_left_out(self, sprm):
        result = _in_line([("Text\x01.", 0, "p")], doc_picture(LARGE), more=struct.pack("<HB", sprm, 1))

        assert result.images == [] and result.text == "Text."

    def test_the_data_of_a_form_field_is_no_picture(self):
        result = _in_line([("Text\x01.", 0, "p")], doc_picture(LARGE), more=struct.pack("<HB", 0x0806, 1))

        assert result.images == [] and result.text == "Text."

    def test_the_ways_a_picture_is_kept(self):
        """In a shape, in a shape after the name of its file, as a WMF alone (Word 97 and before)."""
        result = _in_line([("\x01", 0, "p")] * 3, doc_picture(LARGE, kept_as=0x66), doc_picture(SMALLER, number=1),
                          doc_picture(wmf_bytes([(b"Sales", 0, 0, "Arial", 0)], placeable=False), kept_as=8))

        assert _sizes(result) == [(200, 120), (140, 90)] and result.text.endswith("[Image: Sales]")

    @pytest.mark.parametrize("picture", [doc_picture(), doc_picture(LARGE, number=0)])
    def test_a_shape_without_its_picture(self, picture):
        result = _in_line([("Text\x01.", 0, "p")], picture)

        assert result.images == [] and result.text == "Text."

    def test_one_that_cannot_be_read_leaves_its_place(self):
        result = _in_line([("Text\x01.", 0, "p")], doc_picture(LARGE[:30]))

        assert result.text == "Text.\n\n[Image]" and any("unreadable format" in warning for warning in result.warnings)

    @pytest.mark.parametrize("damage", [
        lambda data: data[:40],
        lambda data: struct.pack("<I", 10 ** 8) + data[4:],
        lambda data: data[:4] + struct.pack("<H", 60) + data[6:],
        lambda data: data[:6] + struct.pack("<H", 0x55) + data[8:],
        lambda data: data[:68] + bytes(len(data) - 68),
    ])
    def test_a_damaged_header_is_no_picture(self, damage):
        result = _in_line([("Text\x01.", 0, "p")], damage(doc_picture(LARGE)))

        assert result.images == [] and result.text.startswith("Text.")

    def test_one_picture_named_many_times_is_read_once(self, monkeypatch):
        monkeypatch.setattr(_doc_pictures, "_PICTURES_MAX", 30)
        read = []
        picf = _doc_pictures.DocPictures._picf
        monkeypatch.setattr(_doc_pictures.DocPictures, "_picf", lambda self, at: read.append(at) or picf(self, at))
        text = "\x01" * 40
        result = convert(doc_bytes([(text, 0, "p")], data_stream=doc_picture(LARGE), looks=((0, 40, doc_picture_at(0, 0)[2]),)), "a.doc",
                         ConvertOptions(repeated_image_threshold=100))

        assert read == [0] and result.text.count("[Image]") == 30


    def test_one_kept_without_an_entry_around_it(self):
        body = escher_shape(1, ((0x4104, 7),)) + LARGE
        result = _in_line([("\x01", 0, "p")], struct.pack("<IHH", 68 + len(body), 68, 0x64) + bytes(60) + body)

        assert _sizes(result) == [(200, 120)]

    def test_a_field_that_never_closes_hides_no_more_than_its_instruction(self):
        text = [("A\x13 IF", 0, "p"), *[(f"line {number}", 0, "p") for number in range(5)], ("\x01", 0, "p")]

        assert len(_in_line(text, doc_picture(LARGE)).images) == 1

    def test_one_run_is_one_character(self):
        """A mark after the run that names the picture is not that picture."""
        data = doc_bytes([("\x01\x01", 0, "p")], data_stream=doc_picture(LARGE), looks=(doc_picture_at(0, 0),))

        assert convert(data, "a.doc").text == "[Image]"

    def test_a_paragraph_run_on_whose_mark_is_deleted_before_a_table(self):
        """Its picture went into the first cell."""
        paragraphs = [("gone\x01", 0, "p"), ("x", 0, "cell"), ("y", 0, "cell"), ("", 0, "row")]
        looks = (doc_picture_at(4, 0), (5, 6, struct.pack("<HB", 0x0800, 1)))

        assert convert(doc_bytes(paragraphs, data_stream=doc_picture(LARGE), looks=looks), "a.doc").text == (
            "gone\n\n[Image]\n\n| x | y |\n| --- | --- |")

    def test_a_word_6_file_says_its_pictures_are_not_read(self):
        result = convert(doc_bytes([("Text \x01", 0, "p")], word6=True), "a.doc")

        assert result.warnings == [legacy.NATIVE_WORD6_WARNING] and "its pictures" in legacy.NATIVE_WORD6_WARNING
        assert [detail.code for detail in result.warning_details] == ["reader_missing"]


class TestAnchoredPictures:
    def _result(self, paragraphs, *anchored, blips=(LARGE, SMALLER), **more):
        return convert(doc_bytes(paragraphs, anchored=anchored, blips=blips, **more), "a.doc")

    def test_each_stands_after_the_paragraph_it_is_anchored_in(self):
        """The shape says which picture it is: neither the order of the shapes nor that of the store."""
        result = self._result([("One\x08.", 0, "p"), ("Two.", 0, "p"), ("\x08Three.", 0, "p")],
                              (0x402, escher_shape(0x401, ((0x4104, 1),))), (0x401, escher_shape(0x402, ((0x4104, 2),))))

        assert result.text == "One.\n\n[Image]\n\nTwo.\n\nThree.\n\n[Image]" and _sizes(result) == [(140, 90), (200, 120)]

    def test_the_pictures_of_a_group(self):
        group = escher_record(0xF003, escher_shape(0x401, flags=1) + escher_shape(0x402, ((0x4104, 1),))
                              + escher_record(0xF003, escher_shape(0x403, flags=1) + escher_shape(0x404, ((0x4104, 2),)), version=0xF),
                              version=0xF)

        assert _sizes(self._result([("A\x08.", 0, "p"), ("B.", 0, "p")], (0x401, group))) == [(200, 120), (140, 90)]

    @pytest.mark.parametrize("shape", [
        escher_shape(0x401), escher_shape(0x401, ((0x4104, 9),)), escher_shape(0x401, ((0x4104, 1),), flags=8),
        escher_shape(0x401, ((0x4104, 1), (0x03BF, 0x00020002))),
        escher_shape(0x999, ((0x4104, 1),)), escher_shape(0x401, ((0x4180, 2), (0x4186, 1))),
    ])
    def test_shapes_that_show_none(self, shape):
        result = self._result([("A\x08.", 0, "p")], (0x401, shape))

        assert result.images == [] and result.text == "A."

    def test_a_drawing_gives_the_text_drawn_in_it(self):
        result = self._result([("A\x08.", 0, "p")], (0x401, escher_shape(0x401, ((0x4104, 1),))),
                              blips=(xls_emf_blip(emf_bytes([("Q3 revenue", 0, 0)])),))

        assert result.text == "A.\n\n[Image: Q3 revenue]"


class TestPicturesInTextBoxes:
    """The text of the boxes stands after the body, and their pictures with it, but for a box that only frames one."""

    def _result(self, *boxes, shapes=(0x401, 0x402)):
        body = [("One\x08.", 0, "p"), ("Two\x08.", 0, "p"), ("Three.", 0, "p")]
        text = "".join(text + "\r" for text, *_ in body) + "".join(box + "\r" for box in boxes)
        marks = [cp for cp, char in enumerate(text) if char == "\x01"]
        kept = [doc_picture(LARGE), doc_picture(SMALLER)]
        return convert(doc_bytes(body, boxes=tuple((box, 0) for box in boxes), box_shapes=shapes, data_stream=b"".join(kept),
                                 looks=tuple(doc_picture_at(cp, place) for cp, place in zip(marks, (0, len(kept[0])), strict=False)),
                                 anchored=tuple((shape, escher_shape(shape)) for shape in (0x402, 0x401))), "a.doc")

    def test_a_box_of_a_picture_alone_stands_where_it_is_anchored(self):
        result = self._result("\x01", "\x01")

        assert result.text == "One.\n\n[Image]\n\nTwo.\n\n[Image]\n\nThree." and _sizes(result) == [(140, 90), (200, 120)]

    def test_a_picture_with_its_caption_stays_with_it(self):
        assert self._result("\x01Figure 1", "Note").text == "One.\n\nTwo.\n\nThree.\n\nFigure 1\n\n[Image]\n\nNote"

    def test_a_box_whose_shape_is_anchored_nowhere(self):
        assert self._result("\x01", "Note", shapes=(0x777, 0x402)).text == "One.\n\nTwo.\n\nThree.\n\n[Image]\n\nNote"


    @pytest.mark.timing
    def test_time_of_many_boxes_of_pictures(self):
        """Each box was looked for among all the pictures: 32,000 boxes of a file of 2 MB took 76 seconds."""
        def seconds(boxes: int) -> float:
            body = "Text\x08."
            text = len(body) + 1
            looks = ((text, text + 2 * boxes, doc_picture_at(0, 0)[2]),)
            data = doc_bytes([(body, 0, "p")], boxes=(("\x01", 0),) * boxes, box_shapes=(0x401,) * boxes, looks=looks,
                             data_stream=doc_picture(LARGE), anchored=((0x401, escher_shape(0x401)),))
            return fastest(lambda: convert(data, "a.doc"))

        assert seconds(12_000) < 6 * seconds(2000) + 0.5


def test_records_walked_are_bounded(monkeypatch):
    monkeypatch.setattr(_doc_pictures, "_RECORDS_MAX", 3)

    assert _in_line([("\x01", 0, "p")] * 2, doc_picture(LARGE), doc_picture(SMALLER)).text.count("[Image]") <= 1


def test_properties_looked_through_are_bounded(monkeypatch):
    """A million records of 4,095 properties each, read over and over through headers that overlap, took minutes."""
    monkeypatch.setattr(_doc_pictures, "_PROPERTIES_MAX", 1)

    assert _in_line([("\x01", 0, "p")] * 2, doc_picture(LARGE), doc_picture(SMALLER)).text.count("[Image]") == 1
