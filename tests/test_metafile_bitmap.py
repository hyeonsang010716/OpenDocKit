"""A WMF or EMF that only wraps a bitmap is read as that picture (`_metafile_bitmap`)."""

import io
import struct

from PIL import Image
import pytest

from opendockit import ConvertOptions, convert
from opendockit.extractors import _metafile_bitmap
from opendockit.extractors._metafile_bitmap import metafile_bitmap
from tests.builder import (
    dib_bytes,
    emf_blt,
    emf_bytes,
    emf_of_records,
    emf_stretch_di_bits,
    wmf_bytes,
    wmf_of_records,
    wmf_stretch_dib,
)
from tests.test_metafile import _pptx_with_picture


RECTANGLE = (0x041B, struct.pack("<4h", 90, 101, 0, 0))
LINE = (0x0213, struct.pack("<2h", 5, 5))


def _photo(mode: str = "RGB", size: tuple[int, int] = (101, 90)) -> Image.Image:
    """A picture whose every row and column differs, so that a turned, cut or shuffled one is told apart."""
    picture = Image.new("RGB", size)
    picture.putdata([(x * 255 // size[0], y * 255 // size[1], (x * y) % 256) for y in range(size[1]) for x in range(size[0])])
    return picture.convert(mode)


def _read(metafile: bytes) -> Image.Image:
    bitmap = metafile_bitmap(metafile)
    assert bitmap is not None
    return Image.open(io.BytesIO(bitmap))


def _wmf_of_dib(header: bytes, pixels: bytes) -> bytes:
    """A WMF that draws a bitmap of 101 by 90 with this header."""
    body = struct.pack("<IH8h", 0x00CC0020, 0, 90, 101, 0, 0, 90, 101, 0, 0) + header + pixels
    return wmf_of_records((0x0F43, body + b"\x00" * (len(body) % 2)))


def _bands(picture: Image.Image, *heights: int, gap: int = 0) -> list[tuple[int, bytes]]:
    """The picture cut into bands of these heights, written from the lowest up as the programs do."""
    records, top = [], 0
    for height in heights:
        records.append(wmf_stretch_dib(picture.crop((0, top, picture.width, top + height)), top=top + gap * len(records)))
        top += height
    return records[::-1]


def _band(*, top: int = 0, scale: int = 1, compression: int = 0, height: int = 40, short: int = 0) -> tuple[int, bytes]:
    """The record of a band 40 rows high, drawn at `top`, with one thing other than usual."""
    header, pixels = dib_bytes(_photo(size=(101, 40)))
    header = header[:8] + struct.pack("<i", height) + header[12:16] + struct.pack("<I", compression) + header[20:]
    pixels = pixels[:len(pixels) - short]
    return 0x0F43, struct.pack("<IH8h", 0x00CC0020, 0, 40, 101, 0, 0, 40 * scale, 101, top, 0) + header + pixels


class TestOneBitmap:
    @pytest.mark.parametrize("mode", ["RGB", "L", "P", "1"])
    @pytest.mark.parametrize("wrapped", [lambda picture: wmf_of_records(wmf_stretch_dib(picture)),
                                         lambda picture: emf_of_records(emf_stretch_di_bits(picture))], ids=["wmf", "emf"])
    def test_the_picture_comes_out_as_it_is(self, wrapped, mode):
        picture = _photo(mode)

        assert _read(wrapped(picture)).convert("RGB").tobytes() == picture.convert("RGB").tobytes()

    @pytest.mark.parametrize("function, place", [
        (0x0B41, struct.pack("<8h", 90, 101, 0, 0, 90, 101, 0, 0)),   # META_DIBSTRETCHBLT
        (0x0940, struct.pack("<6h", 0, 0, 90, 101, 0, 0)),            # META_DIBBITBLT
    ])
    def test_the_other_records_of_a_wmf(self, function, place):
        picture = _photo()
        metafile = wmf_of_records((function, struct.pack("<I", 0x00CC0020) + place + b"".join(dib_bytes(picture))))

        assert _read(metafile).convert("RGB").tobytes() == picture.tobytes()

    def test_a_row_rounded_up_to_four_bytes_is_the_whole_picture(self):
        """Programs ask for 104 columns of a bitmap of 101."""
        metafile = wmf_of_records(wmf_stretch_dib(_photo(), source=(0, 0, 104, 90)))

        assert _read(metafile).size == (101, 90)

    @pytest.mark.parametrize("stretch", [True, False])
    def test_the_other_records_of_an_emf(self, stretch):
        assert _read(emf_of_records(emf_blt(_photo(), stretch=stretch))).convert("RGB").tobytes() == _photo().tobytes()

    @pytest.mark.parametrize("wrap", [lambda *dib: emf_of_records(emf_stretch_di_bits(_photo(), dib=dib)), _wmf_of_dib], ids=["emf", "wmf"])
    def test_the_headers_a_bitmap_may_have(self, wrap):
        photo = _photo()
        header, pixels = dib_bytes(photo)
        row = len(pixels) // 90
        upside = b"".join(pixels[at:at + row] for at in range(len(pixels) - row, -1, -row))
        blue_first = photo.convert("RGBA").transpose(Image.Transpose.FLIP_TOP_BOTTOM).tobytes("raw", "BGRA")
        masks = struct.pack("<3I", 0xFF0000, 0xFF00, 0xFF)
        fields = struct.pack("<IiiHHI", 40, 101, 90, 1, 32, 3) + header[20:24] + bytes(16)
        few = photo.convert("L").quantize(16)   # a colour table of three bytes a colour, after a header of twelve
        small, rows = dib_bytes(few)
        colours = b"".join(small[at:at + 3] for at in range(40, len(small), 4)).ljust(48, b"\x00")
        depth = struct.unpack_from("<H", small, 14)[0]

        for dib in ((header[:8] + struct.pack("<i", -90) + header[12:], upside),             # stored from the top down
                    (fields + masks, blue_first),
                    (struct.pack("<IHHHH", 12, 101, 90, 1, 24), pixels)):
            assert _read(wrap(*dib)).convert("RGB").tobytes() == photo.tobytes()
        core = struct.pack("<IHHHH", 12, 101, 90, 1, depth) + (colours if depth == 4 else colours.ljust(768, b"\x00"))
        assert _read(wrap(core, rows)).convert("RGB").tobytes() == few.convert("RGB").tobytes()

    def test_a_mask_of_transparency_is_not_one(self):
        """SRCCOPY does not know it, and its bytes are often 0: the picture came out blank."""
        photo = _photo()
        pixels = photo.convert("RGBA").transpose(Image.Transpose.FLIP_TOP_BOTTOM).tobytes("raw", "BGRA").replace(b"\xff", b"\xfe")
        clear = bytes(byte if place % 4 != 3 else 0 for place, byte in enumerate(pixels))
        header = (struct.pack("<IiiHHI", 108, 101, 90, 1, 32, 3) + bytes(20)
                  + struct.pack("<4I", 0xFF0000, 0xFF00, 0xFF, 0xFF000000) + bytes(52))

        assert _read(emf_of_records(emf_stretch_di_bits(photo, dib=(header, clear)))).mode == "RGB"

    @pytest.mark.parametrize("fill", [
        RECTANGLE,
        (0x041B, struct.pack("<4h", 500, 500, -10, -10)),                                    # the page around it
        (0x041B, struct.pack("<4h", 60, 60, 20, 20)),                                        # under it
        (0x061D, struct.pack("<I4h", 0x00F00021, 90, 101, 0, 0)),                            # META_PATBLT
        (0x0B41, struct.pack("<I4hH4h", 0x00F00021, 0, 0, 0, 0, 0, 90, 101, 0, 0)),          # the BLT records without a bitmap
        (0x0940, struct.pack("<I2hH4h", 0x00F00021, 0, 0, 0, 90, 101, 0, 0)),
        wmf_stretch_dib(_photo(), operation=0x00AA0029),                                     # draws nothing
    ])
    def test_a_background_before_the_picture_is_passed_over(self, fill):
        assert _read(wmf_of_records(fill, fill, wmf_stretch_dib(_photo()))).size == (101, 90)

    @pytest.mark.parametrize("fill", [
        (43, struct.pack("<4i", 0, 0, 101, 90)), emf_blt(None, stretch=True, box=(0, 0, 101, 90)), emf_blt(None, stretch=False, box=(0, 0, 101, 90))])
    def test_a_background_in_an_emf(self, fill):
        assert _read(emf_of_records(fill, emf_stretch_di_bits(_photo()))).size == (101, 90)


class TestBands:
    def test_the_bands_of_a_picture_are_one_picture(self):
        """Taken one by one they were strips 41 pixels high; the largest alone is a wrong picture."""
        picture = _photo()

        assert _read(wmf_of_records(*_bands(picture, 40, 40, 10))).convert("RGB").tobytes() == picture.tobytes()

    @pytest.mark.parametrize("records", [
        _bands(_photo(), 40, 50, gap=1),                                                     # apart
        [wmf_stretch_dib(_photo()), wmf_stretch_dib(_photo(), left=101)],                    # side by side
        [wmf_stretch_dib(_photo()), wmf_stretch_dib(_photo("L"), top=90)],                   # of two kinds
        [wmf_stretch_dib(_photo()), wmf_stretch_dib(_photo())],                              # one over the other
        [wmf_stretch_dib(_photo()), wmf_stretch_dib(_photo(size=(50, 90)), top=90)],         # of two widths
        [_band(), _band(top=40, scale=2)],                                                   # at two scales
        [_band(), _band(top=40, compression=1)],
        [_band(compression=1), _band(top=40, compression=1)],
        [_band(), _band(top=40, height=-40)],                                                # stored from the top down
        [_band(), _band(top=40, short=200)],                                                 # with rows missing
    ])
    def test_other_bitmaps_together_are_not(self, records):
        assert metafile_bitmap(wmf_of_records(*records)) is None


class TestWhatStaysADrawing:
    @pytest.mark.parametrize("records", [
        [wmf_stretch_dib(_photo()), LINE],
        [LINE, wmf_stretch_dib(_photo())],
        [wmf_stretch_dib(_photo()), RECTANGLE],                                              # over the picture
        [wmf_stretch_dib(_photo(), source=(0, 0, 50, 90))],                                  # a part of it
        [wmf_stretch_dib(_photo(), operation=0x008800C6)],                                   # a mask
        [wmf_stretch_dib(_photo(), usage=1)],                                                # colours of the screen's palette
        [wmf_stretch_dib(_photo(), flipped=True)],
        [RECTANGLE],
    ])
    def test_no_picture_is_taken_out(self, records):
        assert metafile_bitmap(wmf_of_records(*records)) is None

    @pytest.mark.parametrize("function", sorted(_metafile_bitmap._WMF_DRAWINGS))
    def test_every_drawing_record_of_a_wmf(self, function):
        for records in ([(function, bytes(16)), wmf_stretch_dib(_photo())], [wmf_stretch_dib(_photo()), (function, bytes(16))]):
            assert metafile_bitmap(wmf_of_records(*records)) is None

    @pytest.mark.parametrize("kind", sorted(_metafile_bitmap._EMF_DRAWINGS))
    def test_every_drawing_record_of_an_emf(self, kind):
        for records in ([(kind, bytes(16)), emf_stretch_di_bits(_photo())], [emf_stretch_di_bits(_photo()), (kind, bytes(16))]):
            assert metafile_bitmap(emf_of_records(*records)) is None

    def test_what_the_lists_of_drawing_records_hold(self):
        """One of each kind by its number in [MS-WMF] and [MS-EMF]: the tests above go by the lists themselves."""
        assert {0x0213, 0x0324, 0x0325, 0x0418, 0x0538, 0x061C, 0x0817, 0x081A, 0x0830, 0x012B, 0x0548, 0x041F, 0x0521, 0x0A32,
                0x0922, 0x0B23, 0x0D33} <= _metafile_bitmap._WMF_DRAWINGS
        assert {2, 3, 4, 5, 6, 7, 8, 15, 42, 44, 45, 46, 47, 54, 55, 56, 62, 63, 64, 71, 78, 79, 80, 83, 84, 85, 91, 92, 96, 97, 108,
                114, 116, 118} <= _metafile_bitmap._EMF_DRAWINGS

    def test_colours_of_the_palette_of_the_screen_in_an_emf(self):
        assert metafile_bitmap(emf_of_records(emf_stretch_di_bits(_photo(), usage=1))) is None

    @pytest.mark.parametrize("box", [(0, 200, 101, 290), (60, 0, 160, 90), (-400, 0, 101, 40)])
    def test_rectangles_beside_the_picture_are_a_drawing(self, box):
        """The bars of a chart and the bitmap of its legend: the legend alone came out, without a warning."""
        left, top, right, bottom = box

        assert metafile_bitmap(wmf_of_records((0x041B, struct.pack("<4h", bottom, right, top, left)), wmf_stretch_dib(_photo()))) is None
        assert metafile_bitmap(emf_of_records((43, struct.pack("<4i", *box)), emf_stretch_di_bits(_photo()))) is None

    @pytest.mark.parametrize("turn, taken", [
        ((0x0103, struct.pack("<H", 8)), True), ((0x0103, struct.pack("<H", 3)), False),
        ((0x020C, struct.pack("<2h", 90, 101)), True), ((0x020C, struct.pack("<2h", -90, 101)), False),
        ((0x020E, struct.pack("<2h", 90, -101)), False),
        ((0x0410, struct.pack("<4h", 1, 1, 1, 2)), True), ((0x0412, struct.pack("<4h", 1, -1, 1, 1)), False),
    ])
    def test_a_mapping_that_turns_the_picture_of_a_wmf(self, turn, taken):
        assert (metafile_bitmap(wmf_of_records(turn, wmf_stretch_dib(_photo()))) is not None) == taken

    @pytest.mark.parametrize("turn, taken", [
        ((17, struct.pack("<I", 8)), True), ((17, struct.pack("<I", 2)), False),
        ((9, struct.pack("<2i", 101, 90)), True), ((9, struct.pack("<2i", 101, -90)), False),
        ((11, struct.pack("<2i", -101, 90)), False), ((31, struct.pack("<4i", 1, 1, -1, 1)), False),
        ((35, struct.pack("<6f", 2, 0, 0, 2, 5, 5)), True), ((35, struct.pack("<6f", 1, 0, 0, -1, 0, 90)), False),
        ((36, struct.pack("<6fI", 0, 1, -1, 0, 0, 0, 2)), False),
    ])
    def test_a_mapping_that_turns_the_picture_of_an_emf(self, turn, taken):
        """The bitmap came out upright where the file shows it upside down, mirrored or on its side."""
        assert (metafile_bitmap(emf_of_records(turn, emf_stretch_di_bits(_photo()))) is not None) == taken

    @pytest.mark.parametrize("flags, taken", [(1, True), (0, False)])
    def test_records_of_emf_plus_beside_the_bitmap(self, flags, taken):
        """Without the flag that says both kinds of records draw the same, what the others draw was lost."""
        comment = (70, struct.pack("<I", 32) + b"EMF+" + struct.pack("<HHII", 0x4001, flags, 28, 16) + bytes(16))

        assert (metafile_bitmap(emf_of_records(comment, emf_stretch_di_bits(_photo()))) is not None) == taken

    def test_a_file_cut_off_after_some_of_its_bands(self):
        whole = wmf_of_records(*_bands(_photo(), 40, 50))
        last = len(whole) - 6

        assert metafile_bitmap(whole) is not None and metafile_bitmap(whole[:last]) is None

    def test_too_many_records(self, monkeypatch):
        monkeypatch.setattr(_metafile_bitmap, "_RECORDS_MAX", 2)
        assert _read(wmf_of_records(wmf_stretch_dib(_photo()))).size == (101, 90)
        assert metafile_bitmap(wmf_of_records(RECTANGLE, wmf_stretch_dib(_photo()))) is None

    def test_a_drawing_with_text_keeps_its_text(self):
        assert metafile_bitmap(wmf_bytes([(b"Sales", 0, 0, "Arial", 0)])) is None
        assert metafile_bitmap(emf_bytes([("Sales", 0, 0)])) is None

    def test_damaged_files(self):
        for whole in (wmf_of_records(wmf_stretch_dib(_photo())), emf_of_records(emf_stretch_di_bits(_photo()))):
            for end in (*range(0, 200, 3), len(whole) // 2):
                metafile_bitmap(whole[:end])   # nothing, or a picture Pillow finds cut; never an error
        assert metafile_bitmap(b"\x89PNG\r\n\x1a\n" + bytes(100)) is None


class TestInDocuments:
    def test_it_is_a_picture_of_the_document(self):
        """It was `[Image]`, with the warning that a picture could not be read."""
        result = convert(_pptx_with_picture(wmf_of_records(wmf_stretch_dib(_photo()))), "a.pptx")

        assert [(image.mime_type, Image.open(io.BytesIO(image.data)).size) for image in result.images] == [("image/jpeg", (101, 90))]
        assert result.warnings == []

    def test_a_small_one_is_dropped_like_any_icon(self):
        data = _pptx_with_picture(wmf_of_records(wmf_stretch_dib(_photo(size=(20, 20)))))

        for decode_images in (True, False):
            result = convert(data, "a.pptx", ConvertOptions(decode_images=decode_images))
            assert "[Image" not in result.text
            assert result.images == result.warnings == []
