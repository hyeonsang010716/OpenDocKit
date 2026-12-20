"""The pictures of OfficeArt drawings ([MS-ODRAW]), as XLS, PPT and DOC files keep them: the records that hold them
(OfficeArtBlip) and the properties by which a shape names one."""

from dataclasses import dataclass
import struct
import sys
import zlib


METAFILES = frozenset((0xF01A, 0xF01B, 0xF01C))  # EMF, WMF, PICT
BITMAPS = frozenset((0xF01D, 0xF01E, 0xF01F, 0xF029, 0xF02A))  # JPEG, PNG, DIB, TIFF, JPEG (CMYK)
DIB = 0xF01F
# An entry of the store of pictures (OfficeArtFBSE); the flags of a shape (OfficeArtFSP), and those of one that is deleted or
# is the background of the page
STORE_ENTRY, SHAPE_FLAGS = 0xF007, 0xF00A
NOT_DRAWN = 0x0008 | 0x0400
# A shape shows a picture when its properties name an entry (from 1) of the store of pictures (pib). One filled with a
# picture names it in fillBlip, with the kind of fill (fillType: 3 is a picture over the whole shape, 2 a texture) and
# whether the shape is filled at all (bit 4 of 0x01BF, stated when bit 20 is set)
_PICTURE, _FILL_KIND, _FILL_PICTURE, _FILL_FLAGS = 0x0104, 0x0180, 0x0186, 0x01BF
_FILL_IS_PICTURE = 3
_FILL_STATED, _FILLED = 1 << 20, 1 << 4
# Whether a shape is hidden: bit 1 of 0x03BF, stated when bit 17 is set
_GROUP_FLAGS, _HIDDEN_STATED, _HIDDEN = 0x03BF, 1 << 17, 1 << 1


def is_hidden(properties: bytes) -> bool:
    """Whether the properties of a shape say that it is hidden. Both records of them may (OfficeArtFOPT and
    OfficeArtTertiaryFOPT)."""
    return any(name & 0x3FFF == _GROUP_FLAGS and value & _HIDDEN_STATED and value & _HIDDEN
               for name, value in struct.iter_unpack("<HI", properties))


def shape_picture(properties: bytes) -> int:
    """The number (from 1) in the store of the picture a shape shows, or is filled with, by its properties (the fixed part of
    OfficeArtFOPT: a whole number of six-byte entries); 0 for none. A texture is none, and a hidden shape shows none, as in PPTX."""
    own = fill = kind = 0
    filled = True
    for name, value in struct.iter_unpack("<HI", properties):
        name &= 0x3FFF
        if name == _PICTURE:
            own = value
        elif name == _FILL_PICTURE:
            fill = value
        elif name == _FILL_KIND:
            kind = value
        elif name == _FILL_FLAGS and value & _FILL_STATED:
            filled = bool(value & _FILLED)
        elif name == _GROUP_FLAGS and value & _HIDDEN_STATED and value & _HIDDEN:
            return 0
    return own or (fill if kind == _FILL_IS_PICTURE and filled else 0)


def picture_file(store: bytes | bytearray, entry: tuple[int, int, int, int], max_bytes: int) -> bytes | None:
    """Picture record → picture file bytes. The leading header (1–2 identifiers + 1 marker byte; a 34-byte header for metafiles) is
    stripped.

    Metafiles (EMF, WMF) may be deflate-compressed. The inflated size is bounded by `max_bytes` (the document's remaining
    decompression limit). A DIB is a bitmap without a file header, so a BMP header is prepended. None when it cannot be read.
    `entry` is (type, instance, content start, length) of the record in `store`.
    """
    picture_type, instance, start, length = entry
    end = start + length
    start += 16 * (1 + (instance & 1))  # an odd instance value means two identifiers
    if picture_type in METAFILES:
        if start + 34 > end:
            return None
        payload = bytes(store[start + 34:end])
        if store[start + 32] != 0:  # 0 = deflate, 0xFE = no compression
            return payload or None
        try:
            # zlib takes the length as a C ssize_t (`hwp._read_stream_to_end`)
            payload = zlib.decompressobj().decompress(payload, min(max(max_bytes, 0) + 1, sys.maxsize))
        except zlib.error:
            return None
        return payload if payload and len(payload) <= max_bytes else None
    if picture_type not in BITMAPS or start + 1 >= end:
        return None

    payload = bytes(store[start + 1:end])
    if picture_type != DIB:
        return payload
    if len(payload) < 40:
        return None
    (header_size,), (bit_count, compression), (colors_used,) = (
        struct.unpack_from("<I", payload), struct.unpack_from("<HI", payload, 14), struct.unpack_from("<I", payload, 32))
    palette = 4 * (colors_used or (1 << bit_count if bit_count <= 8 else 0))
    masks = 12 if compression == 3 and header_size == 40 else 0  # color masks of BI_BITFIELDS
    offset = 14 + header_size + palette + masks
    if offset > len(payload) + 14:  # (a damaged count of colours: it was an error that took the document with it)
        return None
    return b"BM" + struct.pack("<IHHI", 14 + len(payload), 0, 0, offset) + payload


@dataclass(slots=True)
class InflateBudget:
    """The bytes that the compressed pictures of one document may still inflate to."""

    left: int


class PictureStream:
    """The pictures kept in a stream of a document, each read once, by the place of its record.

    Their bytes are bounded: the records read are no more than the stream together, which holds each once, and the
    metafiles, which may be compressed, no more than what `budget` leaves. Records made to lie inside each other took a copy of the stream each."""

    def __init__(self, stream: bytes, budget: InflateBudget) -> None:
        self._stream = stream
        self._budget = budget
        self._copied_left = len(stream)
        self._files: dict[int, bytes] = {}

    def file(self, place: int) -> bytes:
        """The picture file whose record is at `place`, empty when there is none that can be read."""
        if place not in self._files:
            self._files[place] = self._read(place)
        return self._files[place]

    def _read(self, place: int) -> bytes:
        if not 0 <= place <= len(self._stream) - 8:
            return b""
        head, record_type, length = struct.unpack_from("<HHI", self._stream, place)
        if place + 8 + length > len(self._stream):
            return b""
        entry = (record_type, head >> 4, place + 8, length)
        if record_type not in METAFILES | BITMAPS or length > self._copied_left:
            return b""
        self._copied_left -= length
        try:
            picture = picture_file(self._stream, entry, self._budget.left) or b""
        except struct.error:   # a damaged picture is its own loss, never that of the text
            return b""
        if record_type in METAFILES:
            self._budget.left = max(self._budget.left - len(picture), 0)
        return picture

    def piece(self, start: int, end: int) -> bytes:
        """The bytes from `start` to `end`, for a picture kept there without a record."""
        if not 0 <= start < end <= min(len(self._stream), start + self._copied_left):
            return b""
        if start not in self._files:
            self._copied_left -= end - start
            self._files[start] = self._stream[start:end]
        return self._files[start]
