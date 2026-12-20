"""Where the pictures of a Word 97-2003 document (.doc) stand in its text, and where their bytes are ([MS-DOC]).

A picture is one character of the text. U+0001 is a picture in the line: its run says where in the Data stream the picture is
(sprmCPicLocation), a PICF header before the shape that shows it. U+0008 is a drawing anchored in the paragraph: the table of
anchors (PlcfSpaMom) names its shape, and the shape the entry of the document's store of pictures, whose bytes are in the
WordDocument stream. Both say the place in so many words, so a picture is never set by guess.

Every offset is checked against its stream, and the records and properties walked are bounded.
"""

from bisect import bisect_right
from collections.abc import Iterator
from dataclasses import dataclass
from itertools import pairwise
import re
import struct

from opendockit.extractors._officeart import BITMAPS, METAFILES, NOT_DRAWN, SHAPE_FLAGS, STORE_ENTRY, is_hidden, shape_picture


SPRM_PICTURE_PLACE, SPRM_FORM_DATA = 0x6A03, 0x0806
PICTURE_SPRMS = frozenset((SPRM_PICTURE_PLACE, SPRM_FORM_DATA))
_IN_LINE, _ANCHORED = "\x01", "\x08"
# The PICF before a picture: its length in all, its own length, and how the picture is kept
_PICF_SIZE = 68
_KEPT_AS_SHAPE, _KEPT_AS_SHAPE_WITH_NAME, _KEPT_AS_WMF = 0x64, 0x66, 0x08
_SHAPE_GROUP, _SHAPE_PROPERTIES, _MORE_PROPERTIES = 0xF003, 0xF00B, 0xF122
_ANCHOR_SIZE = 26  # an SPA, the data of PlcfSpaMom
_BOX_SIZE, _BOX_SHAPE = 22, 14  # an FTXBXS, the data of PlcftxbxTxt, and where in it the number of the shape is
_SHOWN = re.compile(r"[^\x00-\x20]")
# Bounds: pictures of a document, records of drawings walked, properties of shapes looked through
_PICTURES_MAX = 20_000
_RECORDS_MAX = 1_000_000
_PROPERTIES_MAX = 5_000_000
_DEPTH_MAX = 32


@dataclass(frozen=True, slots=True)
class PicturePlace:
    """Where the bytes of a picture are: the record in the WordDocument stream (`in_text_stream`) or the Data stream, or for
    `end` above 0 the plain bytes up to there."""

    start: int
    end: int = 0
    in_text_stream: bool = False


class DocPictures:
    """The pictures of a document. `runs` are (stream offset start, end, offset in the Data stream) of the runs that name one."""

    def __init__(self, table: bytes, data: bytes, runs: list[tuple[int, int, int]], anchors: tuple[int, int],
                 drawings: tuple[int, int]) -> None:
        self._table, self._data = table, data
        self._runs = runs
        self._records_left = _RECORDS_MAX
        self._properties_left = _PROPERTIES_MAX
        self._in_data: dict[int, PicturePlace | None] = {}  # each picture of the Data stream is looked at once
        self._shape_at = self._anchors(anchors)
        self._shapes = self._drawn(drawings) if self._shape_at else {}

    def find(self, characters: str, offsets: list[int], start: int, end: int) -> list[tuple[int, PicturePlace]]:
        """(position, place) of the pictures of `characters[start:end]`, in order."""
        found: list[tuple[int, PicturePlace]] = []
        end = min(end, len(offsets))
        for mark in (_IN_LINE, _ANCHORED):
            at = characters.find(mark, start, end)
            while at >= 0 and len(found) < _PICTURES_MAX:
                if mark == _IN_LINE:
                    place = self._in_line(offsets[at])
                    if place is not None:
                        found.append((at, place))
                else:
                    found += [(at, place) for place in self._shapes.get(self._shape_at.get(at, 0), ())]
                at = characters.find(mark, at + 1, end)
        found.sort(key=lambda picture: picture[0])
        return found[:_PICTURES_MAX]

    def boxes_of_pictures_only(self, characters: str, start: int, end: int, boxes: tuple[int, int]) -> list[tuple[int, int, int]]:
        """(start, end, position of the anchor in the main text) of each text box of `characters[start:end]` that holds a
        picture in the line and no text: the box is the frame of the picture, which stands where the box is anchored."""
        at, length = boxes
        count = (length - 4) // (4 + _BOX_SIZE) if length > 4 and at + length <= len(self._table) else 0
        if count <= 0 or not self._shape_at:
            return []
        anchor_of = {shape: position for position, shape in self._shape_at.items()}
        edges = struct.unpack_from(f"<{count + 1}I", self._table, at)
        data = at + 4 * (count + 1) + _BOX_SHAPE
        found = []
        done = 0
        for index, (first, last) in enumerate(pairwise(edges)):
            if not done <= first < last <= end - start:
                continue
            done = last
            anchor = anchor_of.get(struct.unpack_from("<I", self._table, data + _BOX_SIZE * index)[0])
            if anchor is not None and characters.find(_IN_LINE, start + first, start + last) >= 0 \
                    and _SHOWN.search(characters, start + first, start + last) is None:
                found.append((start + first, start + last, anchor))
        return found

    def _in_line(self, offset: int) -> PicturePlace | None:
        index = bisect_right(self._runs, offset, key=lambda run: run[0]) - 1
        if index < 0 or offset >= self._runs[index][1]:
            return None
        at = self._runs[index][2]
        if at not in self._in_data:
            self._in_data[at] = self._picf(at)
        return self._in_data[at]

    def _picf(self, at: int) -> PicturePlace | None:
        """The picture a PICF at `at` of the Data stream stands before."""
        if at + _PICF_SIZE > len(self._data):
            return None
        length, header, kept_as = struct.unpack_from("<IHH", self._data, at)
        end = at + length
        if header != _PICF_SIZE or length <= header or end > len(self._data):
            return None
        at += header
        if kept_as == _KEPT_AS_WMF:
            return PicturePlace(at, end)
        if kept_as == _KEPT_AS_SHAPE_WITH_NAME:
            at += 1 + self._data[at]
        elif kept_as != _KEPT_AS_SHAPE:
            return None
        # The shape names its picture by its number in the store of the whole document, and the picture itself comes right after
        # the shape: one entry, whatever the number (854 of 854 in local documents). Looked for by that number among the
        # entries here, two of three pictures were not found
        shows = False
        for version, instance, record_type, body, stop, _ in self._records(self._data, at, end):
            if record_type == _SHAPE_PROPERTIES and not shows:
                shows = shape_picture(self._properties(self._data, instance, body, stop)) > 0
            elif record_type == STORE_ENTRY:
                held = _held(self._data, body, stop)
                return PicturePlace(held) if shows and held >= 0 else None
            elif record_type in METAFILES | BITMAPS:  # (the record itself, without an entry around it)
                return PicturePlace(body - 8) if shows else None
        return None

    def _properties(self, stream: bytes, count: int, body: int, end: int) -> bytes:
        """The `count` properties of a shape from `body`, none once `_PROPERTIES_MAX` are read."""
        count = min(count, (end - body) // 6)
        self._properties_left -= count
        return stream[body:body + 6 * count] if self._properties_left >= 0 else b""

    def _anchors(self, plc: tuple[int, int]) -> dict[int, int]:
        """position → number of the shape anchored there."""
        at, length = plc
        count = (length - 4) // (4 + _ANCHOR_SIZE) if length > 4 and at + length <= len(self._table) else 0
        if count <= 0:
            return {}
        data = at + 4 * (count + 1)
        return {position: struct.unpack_from("<I", self._table, data + _ANCHOR_SIZE * index)[0]
                for index, position in enumerate(struct.unpack_from(f"<{count}I", self._table, at))}

    def _drawn(self, content: tuple[int, int]) -> dict[int, list[PicturePlace]]:
        """number of a shape → the pictures it shows, for a group of shapes those of all its shapes ([MS-DOC]
        OfficeArtContent: the store of pictures, then the drawings, a byte before each)."""
        at, length = content
        end = at + length
        if not length or end > len(self._table):
            return {}
        store: list[int] = []
        pictures: dict[int, list[PicturePlace]] = {}
        while at + 8 <= end:
            group_end = group = shape = 0
            shown, added = True, False
            stop = min(at + 8 + struct.unpack_from("<I", self._table, at + 4)[0], end)
            for version, instance, record_type, body, after, depth in self._records(self._table, at, stop):
                if record_type == STORE_ENTRY:
                    store.append(struct.unpack_from("<I", self._table, body + 28)[0] if after - body >= 36 else -1)
                elif record_type == _SHAPE_GROUP and depth > 1 and body >= group_end:
                    group_end, group = after, 0  # (the group around all the shapes of a drawing, at depth 1, is none)
                elif record_type == SHAPE_FLAGS and after - body >= 8:
                    shape, flags = struct.unpack_from("<II", self._table, body)
                    shown, added = not flags & NOT_DRAWN, False
                    if body < group_end:
                        group = shape = group or shape
                elif record_type == _SHAPE_PROPERTIES and shown:
                    number = shape_picture(self._properties(self._table, instance, body, after))
                    if 0 < number <= len(store) and 0 < store[number - 1] < 0xFFFFFFFF:
                        pictures.setdefault(shape, []).append(PicturePlace(store[number - 1], in_text_stream=True))
                        added = True
                elif record_type == _MORE_PROPERTIES and added and is_hidden(self._properties(self._table, instance, body, after)):
                    pictures[shape].pop()
                    added = False
            at = stop + 1
        return pictures

    def _records(self, stream: bytes, at: int, end: int, depth: int = 0) -> Iterator[tuple[int, int, int, int, int, int]]:
        """(version, instance, type, body start, body end, depth) of the records from `at` to `end`, depth first."""
        while at + 8 <= end and self._records_left > 0:
            self._records_left -= 1
            head, record_type, length = struct.unpack_from("<HHI", stream, at)
            body, after = at + 8, at + 8 + length
            if after > end:
                break
            yield head & 0xF, head >> 4, record_type, body, after, depth
            if head & 0xF == 0xF and depth < _DEPTH_MAX:
                yield from self._records(stream, body, after, depth + 1)
            at = after


def _held(stream: bytes, body: int, end: int) -> int:
    """Where the record of the picture is that an entry of a store holds itself, after its 36 bytes and its name; -1 for none."""
    at = body + 36 + (stream[body + 33] if body + 33 < end else 0)
    return at if at + 8 <= end else -1
