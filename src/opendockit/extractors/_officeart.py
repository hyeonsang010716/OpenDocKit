"""The picture records of OfficeArt drawings ([MS-ODRAW] OfficeArtBlip), as XLS and PPT files keep them."""

import struct
import sys
import zlib


METAFILES = frozenset((0xF01A, 0xF01B, 0xF01C))  # EMF, WMF, PICT
BITMAPS = frozenset((0xF01D, 0xF01E, 0xF01F, 0xF029, 0xF02A))  # JPEG, PNG, DIB, TIFF, JPEG (CMYK)
DIB = 0xF01F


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
            payload = zlib.decompressobj().decompress(payload, min(max_bytes + 1, sys.maxsize))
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
    return b"BM" + struct.pack("<IHHI", 14 + len(payload), 0, 0, 14 + header_size + palette + masks) + payload
