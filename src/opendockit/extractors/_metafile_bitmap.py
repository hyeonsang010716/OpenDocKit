"""The picture inside a WMF or EMF that only wraps one ([MS-WMF], [MS-EMF]).

Office wrote many pasted photos, screenshots and scans as a Windows metafile whose one drawing command is "put this bitmap
here". Such a file is a picture like any other: its bitmap is taken out and read as a BMP (`image._open_within_pixel_limit`).
A metafile that draws anything else stays what it is, drawing commands this process does not carry out, and gives at most its
text (`_metafile`).

Taken as one picture:

- one bitmap, drawn whole and as it is (SRCCOPY);
- the bands of one bitmap: bitmaps of one width and one kind, set under each other without a gap. Some programs cut a large
  picture this way, and one band alone would be a wrong picture.

Rectangles and fills before the picture are its background. Any drawing command after it, and any other one before it, ends the
search: it may show something the bitmap does not.
"""

from collections.abc import Iterator
from dataclasses import dataclass
import struct

from opendockit._compat import sum


_RECORDS_MAX = 200_000
_SRCCOPY = 0x00CC0020
_NOTHING_DRAWN = 0x00AA0029   # the raster operation that leaves the destination as it is

_WMF_STRETCH_DIB, _WMF_DIB_STRETCH_BLT, _WMF_DIB_BIT_BLT = 0x0F43, 0x0B41, 0x0940
_WMF_BACKGROUNDS = frozenset((0x041B, 0x061D))   # META_RECTANGLE, META_PATBLT
_WMF_DRAWINGS = frozenset((
    0x0213, 0x0324, 0x0325, 0x0418, 0x0538, 0x061C, 0x0817, 0x081A, 0x0830,   # lines, polygons, ellipses, arcs
    0x012A, 0x012B, 0x0228, 0x0419, 0x041F, 0x0429, 0x0548,                   # regions, flood fills, pixels
    0x0521, 0x0A32,                                                           # text
    0x0922, 0x0B23, 0x0D33,                                                   # META_BITBLT, STRETCHBLT, SETDIBTODEV
))
_EMF_BIT_BLT, _EMF_STRETCH_BLT, _EMF_STRETCH_DI_BITS = 76, 77, 81
_EMF_BACKGROUNDS = frozenset((43,))   # EMR_RECTANGLE
_EMF_DRAWINGS = frozenset((
    *range(2, 9), 15, 41, 42, *range(44, 48), *range(53, 57), *range(62, 65),   # lines, pixels, curves, paths
    *range(71, 75), *range(85, 93), 118,                                        # regions, 16-bit lines, gradients
    83, 84, 96, 97, 108,                                                        # text
    78, 79, 80, 114, 116,                                                       # masked, slanted, blended bitmaps
))


@dataclass(frozen=True, slots=True)
class _Bitmap:
    """A device-independent bitmap: its header with the colour table, its pixels, and where it is drawn."""

    header: bytes
    pixels: bytes
    left: int
    top: int
    width: int
    height: int

    @property
    def size(self) -> tuple[int, int]:
        """Width and height in pixels; a negative height is a bitmap stored from the top down."""
        return struct.unpack_from("<HH" if len(self.header) < 40 else "<ii", self.header, 4)


def metafile_bitmap(data: bytes) -> bytes | None:
    """The bitmap of a WMF or EMF that only draws one picture, as a BMP file. None for any other data."""
    if data[:4] == b"\x01\x00\x00\x00" and data[40:44] == b" EMF":
        drawn = _emf_drawn(data)
    elif data[:4] == b"\xd7\xcd\xc6\x9a" or data[:6] in (b"\x01\x00\x09\x00\x00\x03", b"\x02\x00\x09\x00\x00\x03"):
        drawn = _wmf_drawn(data)
    else:
        return None

    bitmaps: list[_Bitmap] = []
    try:
        for item in drawn:
            if isinstance(item, _Bitmap):
                bitmaps.append(item)
            elif item is _OTHER or bitmaps:
                return None
        return _as_bmp(bitmaps)
    except struct.error:   # a record shorter than its fields
        return None


# What a record draws when it is no whole bitmap
_BACKGROUND, _OTHER = object(), object()


def _wmf_drawn(data: bytes) -> Iterator[object]:
    """What the records of a WMF draw, in their order: a `_Bitmap`, `_BACKGROUND` or `_OTHER`."""
    position = 18 + (22 if data[:4] == b"\xd7\xcd\xc6\x9a" else 0)
    for _ in range(_RECORDS_MAX):
        if position + 6 > len(data):
            return
        words, function = struct.unpack_from("<IH", data, position)
        if words < 3 or function == 0:
            return
        if function in _WMF_BACKGROUNDS:
            yield _BACKGROUND
        elif function in _WMF_DRAWINGS:
            yield _OTHER
        elif function in (_WMF_STRETCH_DIB, _WMF_DIB_STRETCH_BLT, _WMF_DIB_BIT_BLT):
            record = data[position + 6:position + 2 * words]
            # The two BLT records have a form without a bitmap, told by its length: a fill
            bare = function != _WMF_STRETCH_DIB and words == (function >> 8) + 3
            yield _BACKGROUND if bare else _wmf_bitmap(function, record)
        position += 2 * words
    yield _OTHER   # too many records to say


def _wmf_bitmap(function: int, record: bytes) -> object:
    operation, = struct.unpack_from("<I", record)
    if function == _WMF_STRETCH_DIB:
        usage, *place = struct.unpack_from("<H8h", record, 4)
        bitmap = record[22:]
        if usage != 0:   # its colours are places in a palette of the screen
            return _OTHER
    elif function == _WMF_DIB_STRETCH_BLT:
        place = struct.unpack_from("<8h", record, 4)
        bitmap = record[20:]
    else:
        source_y, source_x, height, width, top, left = struct.unpack_from("<6h", record, 4)
        place = (height, width, source_y, source_x, height, width, top, left)
        bitmap = record[16:]
    source_height, source_width, source_y, source_x, height, width, top, left = place
    split = _pixels_at(bitmap)
    return _whole(_Bitmap(bitmap[:split], bitmap[split:], left, top, width, height), operation,
                  (source_x, source_y, source_width, source_height))


def _emf_drawn(data: bytes) -> Iterator[object]:
    """What the records of an EMF draw, in their order, as `_wmf_drawn`."""
    position = 0
    for _ in range(_RECORDS_MAX):
        if position + 8 > len(data):
            return
        kind, length = struct.unpack_from("<II", data, position)
        if length < 8 or kind == 14:   # EMR_EOF
            return
        if kind in _EMF_BACKGROUNDS:
            yield _BACKGROUND
        elif kind in _EMF_DRAWINGS:
            yield _OTHER
        elif kind in (_EMF_BIT_BLT, _EMF_STRETCH_BLT, _EMF_STRETCH_DI_BITS):
            yield _emf_bitmap(kind, data[position:position + length])
        position += length
    yield _OTHER


def _emf_bitmap(kind: int, record: bytes) -> object:
    if kind == _EMF_STRETCH_DI_BITS:
        left, top, source_x, source_y, source_width, source_height = struct.unpack_from("<6i", record, 24)
        places = struct.unpack_from("<4I", record, 48)
        usage, operation, width, height = struct.unpack_from("<IIii", record, 64)
    else:
        left, top, width, height, operation, source_x, source_y = struct.unpack_from("<4iI2i", record, 24)
        usage, *places = struct.unpack_from("<5I", record, 80)
        source_width, source_height = struct.unpack_from("<2i", record, 100) if kind == _EMF_STRETCH_BLT else (width, height)
    header_at, header_length, pixels_at, pixels_length = places
    if not header_length:   # a fill, or nothing at all
        return _BACKGROUND
    if usage != 0:
        return _OTHER
    bitmap = _Bitmap(record[header_at:header_at + header_length], record[pixels_at:pixels_at + pixels_length],
                     left, top, width, height)
    return _whole(bitmap, operation, (source_x, source_y, source_width, source_height))


def _whole(bitmap: _Bitmap, operation: int, source: tuple[int, int, int, int]) -> object:
    """`bitmap` when all of it is drawn as it is. A program that rounds the width of a row up to four bytes asks for a few
    columns more than the bitmap has."""
    if operation == _NOTHING_DRAWN:
        return _BACKGROUND
    width, height = bitmap.size
    x, y, source_width, source_height = source
    drawn_whole = (x, y) == (0, 0) and source_width >= width > 0 and source_height >= abs(height) > 0
    upright = bitmap.width > 0 and bitmap.height > 0
    return bitmap if operation == _SRCCOPY and drawn_whole and upright else _OTHER


def _pixels_at(bitmap: bytes) -> int:
    """Where the pixels of a bitmap written in one piece begin: after its header, its colour masks and its colour table."""
    length, = struct.unpack_from("<I", bitmap)
    if length < 40:   # BITMAPCOREHEADER: three bytes a colour
        depth, = struct.unpack_from("<H", bitmap, 10)
        return length + (3 << depth if depth <= 8 else 0)
    depth, compression = struct.unpack_from("<HI", bitmap, 14)
    used, = struct.unpack_from("<I", bitmap, 32)
    colours = used or (1 << depth if depth <= 8 else 0)
    return length + 4 * colours + (12 if compression == 3 and length == 40 else 0)


def _as_bmp(bitmaps: list[_Bitmap]) -> bytes | None:
    """One BMP of one bitmap or of the bands of one. The rows of a bitmap are stored from the bottom up, so the bands are
    joined from the lowest to the highest."""
    if not bitmaps:
        return None
    first = bitmaps[0]
    header, pixels = first.header, first.pixels
    if len(bitmaps) > 1:
        if not _are_bands(bitmaps):
            return None
        height = sum(band.size[1] for band in bitmaps)
        # the height, and no length of the pixels: 0 stands for "as the height says"
        header = header[:8] + struct.pack("<i", height) + header[12:20] + bytes(4) + header[24:]
        pixels = b"".join(band.pixels[:_rows_length(band)] for band in sorted(bitmaps, key=lambda band: -band.top))
    offset = 14 + len(header)
    return b"BM" + struct.pack("<IHHI", min(offset + len(pixels), 0xFFFFFFFF), 0, 0, offset) + header + pixels


def _are_bands(bitmaps: list[_Bitmap]) -> bool:
    """Whether the bitmaps are drawn under each other without a gap, at one scale, and are of one kind: equal headers but for
    the height and the length of the pixels, without compression, stored from the bottom up."""
    first = bitmaps[0]
    if len(first.header) < 40 or struct.unpack_from("<I", first.header, 16)[0] != 0:
        return False
    kind = first.header[:8] + first.header[12:20] + first.header[24:]
    below = None
    for band in sorted(bitmaps, key=lambda band: band.top):
        if (band.header[:8] + band.header[12:20] + band.header[24:] != kind or band.size[1] <= 0
                or (band.left, band.width) != (first.left, first.width)
                or band.height * first.size[1] != first.height * band.size[1]
                or below not in (None, band.top) or len(band.pixels) < _rows_length(band)):
            return False
        below = band.top + band.height
    return True


def _rows_length(bitmap: _Bitmap) -> int:
    """The bytes of the rows of a bitmap without compression, each filled up to four bytes."""
    width, height = bitmap.size
    depth, = struct.unpack_from("<H", bitmap.header, 14)
    return (width * depth + 31) // 32 * 4 * abs(height)
