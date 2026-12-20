"""A WMF or EMF that only wraps a bitmap is read as that picture (`_metafile_bitmap`)."""

import io
import struct

from PIL import Image
import pytest

from opendockit import ConvertOptions, convert
from opendockit.extractors._metafile_bitmap import metafile_bitmap
from tests.builder import dib_bytes, emf_bytes, emf_of_records, emf_stretch_di_bits, wmf_bytes, wmf_of_records, wmf_stretch_dib
from tests.test_metafile import _pptx_with_picture


RECTANGLE = (0x041B, struct.pack("<4h", 100, 100, 0, 0))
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


def _bands(picture: Image.Image, *heights: int, gap: int = 0) -> list[tuple[int, bytes]]:
    """The picture cut into bands of these heights, written from the lowest up as the programs do."""
    records, top = [], 0
    for height in heights:
        records.append(wmf_stretch_dib(picture.crop((0, top, picture.width, top + height)), top=top + gap * len(records)))
        top += height
    return records[::-1]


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

    def test_a_background_before_the_picture_is_passed_over(self):
        assert _read(wmf_of_records(RECTANGLE, RECTANGLE, wmf_stretch_dib(_photo()))).size == (101, 90)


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
