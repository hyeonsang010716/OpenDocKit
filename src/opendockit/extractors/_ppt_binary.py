"""PowerPoint 97-2003 (.ppt) read in Python, for a machine without LibreOffice: the text of each slide in order, its
title, its tables (groups of shapes in this format, `_Records._table`), its pictures and its speaker notes ([MS-PPT]). Charts
are not read: with LibreOffice installed the presentation goes through it as before (`legacy.extract_ppt`).

The slides are found as PowerPoint finds them: the last edit named by the Current User stream, the chain of edits
before it and their persist directories, the document's list of slides, and each slide's container. Every offset is
checked against the stream, each edit and each record is visited once, and records, slides and characters are bounded.
"""

from bisect import bisect_left, bisect_right
from dataclasses import dataclass, field
import re
import struct
import zlib

from opendockit._compat import sum
from opendockit.extractors._inline import SUBSCRIPT, SUPERSCRIPT, mark_emphasis, mark_script
from opendockit.extractors._mtef import is_equation, ole_equation_latex
from opendockit.extractors._officeart import BITMAPS, METAFILES, picture_file
from opendockit.extractors._symbols import symbol_font_text


# Record types
_DOCUMENT = 0x03E8
_SLIDE = 0x03EE
_NOTES = 0x03F0
_SLIDE_ATOM = 0x03EF
_SLIDE_PERSIST = 0x03F3
_SLIDE_LIST = 0x0FF0
_TEXT_HEADER = 0x0F9F
_TEXT_CHARS = 0x0FA0
_TEXT_BYTES = 0x0FA8
_OUTLINE_TEXT_REF = 0x0F9E
# How a text is written (StyleTextPropAtom): runs of paragraphs, then runs of characters, each with a mask that says
# which properties follow ([MS-PPT] 2.9.44, TextPFException and TextCFException)
_STYLE_TEXT_PROP = 0x0FA1
_FONT_ENTITY = 0x0FB7
_FONTS_MAX = 2000
# The numbers of a symbol font as PowerPoint keeps them in a text: moved into the private use area
_SYMBOL_CODES = re.compile("[\uf020-\uf0ff]")
_USER_EDIT = 0x0FF5
_PERSIST_DIRECTORY = 0x1772
_CLIENT_TEXTBOX = 0xF00D
_SLIDE_INFO = 0x03F9
# A table is a group of shapes ([MS-ODRAW] OfficeArtSpgrContainer) whose own shape, the first, says so: bit 0 of its
# `tableProperties` (property 0x039F), among the properties of the shape (OfficeArtFOPT, OfficeArtTertiaryFOPT). Each cell
# is a shape of the group with its place in it (OfficeArtChildAnchor: left, top, right, bottom) and its text box.
_SHAPE_GROUP = 0xF003
_SHAPE = 0xF004
_SHAPE_PROPERTIES = (0xF00B, 0xF122)
_CHILD_ANCHOR = 0xF00F
# The flags of a shape (OfficeArtFSP) that say it is deleted, or is the background of the slide
_SHAPE_FLAGS = 0xF00A
_NOT_ON_THE_SLIDE = 0x0008 | 0x0400
# A shape shows a picture when its properties name an entry (from 1) of the document's picture store (pib, 0x0104). An
# entry (OfficeArtFBSE) says where in the stream "Pictures" the record of its picture is.
_PICTURE_PROPERTY = 0x0104
# One filled with a picture names it in fillBlip (0x0186), with the kind of fill (fillType, 0x0180: 3 is a picture over the
# whole shape, 2 a texture) and whether the shape is filled at all (bit 4 of 0x01BF, stated when bit 20 is set)
_FILL_KIND, _FILL_PICTURE, _FILL_FLAGS = 0x0180, 0x0186, 0x01BF
_FILL_IS_PICTURE = 3
_FILL_STATED, _FILLED = 1 << 20, 1 << 4
_DRAWING_GROUP = 0x040B
_STORE_ENTRY = 0xF007
_TABLE_PROPERTIES = 0x039F
_TABLE = -2
# Cells of one table at most, and how far apart (in the units of the anchors, 576 to the inch) two edges may be and be one
_CELLS_MAX = 20_000
_EDGE_TOLERANCE = 3
# The atoms of fields in a text box: slide number, date and time, generic date, header, footer, RTF date
_FIELDS = frozenset((0x0FD8, 0x0FF7, 0x0FF8, 0x0FF9, 0x0FFA, 0x1015))
_EX_OBJ_LIST = 0x0409
_EX_EMBED = 0x0FCC
_EX_OLE_OBJ = 0x0FC3
_EX_OBJ_REF = 0x0BC1
_CSTRING = 0x0FBA
_OLE_STORAGE = 0x1011
# The text type given to an equation read from an OLE object on the slide
_EQUATION = -1
# The entry of a picture among the texts of a slide: (`_PICTURE`, where its record is in the stream "Pictures")
_PICTURE = -3
# An equation object's storage is decompressed to this size at most (real ones are a few kilobytes)
_STORAGE_MAX = 4_000_000
# and all the storages of a presentation to this size together
_INFLATED_MAX = 64_000_000
# Text types of a TextHeaderAtom that are a slide's title
_TITLE_TYPES = (0, 6)
# Text types of a slide's body placeholders (bulleted by default)
_BODY_TYPES = (1, 7, 8)
# Bounds: edits in the chain, records walked, slides, bytes of text decoded in all, depth of containers
_EDITS_MAX = 1000
_RECORDS_MAX = 2_000_000
_SLIDES_MAX = 10_000
_CHARS_MAX = 20_000_000
# and the properties of shapes looked through for a picture, and pictures on the slides
_PROPERTIES_MAX = 5_000_000
_PICTURES_MAX = 20_000
_DEPTH_MAX = 32


class PptFormatError(Exception):
    """The streams are no PowerPoint 97-2003 presentation this reader can read."""


@dataclass(slots=True)
class Table:
    """A table of a slide: each cell as (row, column, rows it spans, columns it spans, text), from the top left."""

    cells: list[tuple[int, int, int, int, str]] = field(default_factory=list)


@dataclass(slots=True)
class Slide:
    """One slide: its title (None when it has none), its other texts in order as (role, text) — the role "body" for a body
    placeholder's paragraphs, "equation" for the LaTeX of an equation object, "table" for a `Table`, "picture" for the place of
    a picture (`PictureStream`), "text" for any other — and its speaker notes."""

    title: str | None = None
    texts: list[tuple[str, "str | Table | int"]] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    hidden: bool = False


class PictureStream:
    """The pictures kept in the stream "Pictures" of a presentation, each read once, by the place of its record.

    Their bytes are bounded: the compressed ones inflate to `max_inflated_bytes` together, and the others are no more than the
    stream together, which holds each once. Records made to lie inside each other took a copy of the stream each."""

    def __init__(self, stream: bytes, max_inflated_bytes: int) -> None:
        self._stream = stream
        self._inflated_left = max_inflated_bytes
        self._copied_left = len(stream)
        self._files: dict[int, bytes] = {}

    def file(self, place: int) -> bytes:
        """The picture file whose record is at `place`, empty when there is none that can be read."""
        if place not in self._files:
            self._files[place] = self._read(place)
        return self._files[place]

    def _read(self, place: int) -> bytes:
        header = _header(self._stream, place)
        if header is None:
            return b""
        _, instance, record_type, length = header
        if place + 8 + length > len(self._stream):
            return b""
        entry = (record_type, instance, place + 8, length)
        if record_type in METAFILES:
            picture = picture_file(self._stream, entry, self._inflated_left) or b""
            self._inflated_left -= len(picture)
            return picture
        if record_type not in BITMAPS or length > self._copied_left:
            return b""
        self._copied_left -= length
        return picture_file(self._stream, entry, 0) or b""


def read_ppt(document: bytes, current_user: bytes, *, pictures: bool = False) -> list[Slide]:
    """The slides of a PowerPoint 97-2003 presentation, from its "PowerPoint Document" and "Current User" streams. With
    `pictures` the places of the pictures are among the texts of the slides."""
    persist = _persist_directory(document, _current_edit(current_user))
    reader = _Records(document)
    root = _record_at(document, persist.get(persist.pop(-1), -1), _DOCUMENT)
    if root is None:
        raise PptFormatError
    slides_list = reader.slide_list(root)
    notes_by_id = reader.notes_list(root)
    reader.equations = reader.equation_objects(root, persist)
    if pictures:
        reader.pictures = reader.picture_places(root)
    slides = []
    for persist_id, outline in slides_list[:_SLIDES_MAX]:
        container = _record_at(document, persist.get(persist_id, -1), _SLIDE)
        slide = Slide()
        texts: list[tuple[int, str]] = []
        notes_id = None
        if container is not None:
            texts, notes_id = reader.slide_texts(container, outline)
            slide.hidden = reader.hidden
        if all(kind == _PICTURE for kind, _ in texts):
            texts = outline + texts  # the text kept in the list of slides, for a slide whose shapes hold none of their own
        for kind, text in texts:
            if isinstance(text, int):
                slide.texts.append(("picture", text))
            elif isinstance(text, Table):
                slide.texts.append(("table", text))
            elif kind in _TITLE_TYPES and slide.title is None and text.split():
                # A title box holding only spaces is no title: it took the place of the title typed in the next one, which
                # then came out as a paragraph
                # (Pinned by: test_legacy_native_ppt.py::TestPresentations::test_blank_title_box_leaves_the_title_to_the_next)
                slide.title = " ".join(text.split())
            elif _plain(text).strip():
                slide.texts.append(("equation" if kind == _EQUATION else "body" if kind in _BODY_TYPES else "text", text))
        if notes_id and notes_id in notes_by_id:
            notes = _record_at(document, persist.get(notes_by_id[notes_id], -1), _NOTES)
            if notes is not None:
                # every text box of the notes page: its body, or a text box of another kind (a deck that keeps its notes
                # in a box of its own)
                reader.marks = False
                slide.notes = [text.replace(LEVEL_MARK, "") for _, text in reader.slide_texts(notes, [], tables=False)[0]
                               if isinstance(text, str) and _plain(text).strip()]
                reader.marks = True
        slides.append(slide)
    return slides


def _edges(values: list[int]) -> list[int]:
    """The distinct edges among `values` in order, two within `_EDGE_TOLERANCE` of each other being one."""
    edges: list[int] = []
    for value in sorted(values):
        if not edges or value - edges[-1] > _EDGE_TOLERANCE:
            edges.append(value)
    return edges


def _edge_at(edges: list[int], value: int) -> int:
    """The number of the edge (`_edges`) that `value`, one of the values it was made from, is."""
    return max(bisect_right(edges, value) - 1, 0)


def _current_edit(current_user: bytes) -> int:
    """The offset of the last UserEditAtom, from the CurrentUserAtom."""
    if len(current_user) < 20:
        raise PptFormatError
    record_type = struct.unpack_from("<H", current_user, 2)[0]
    if record_type != 0x0FF6:
        raise PptFormatError
    return struct.unpack_from("<I", current_user, 16)[0]


def _persist_directory(document: bytes, edit: int) -> dict[int, int]:
    """persist id → offset in the PowerPoint Document stream, the newest edit's entries over the older ones."""
    entries: dict[int, int] = {}
    seen: set[int] = set()
    directories: set[int] = set()  # a directory named by several edits is read once
    entries_max = len(document) // 4  # an entry takes four bytes of the stream at least
    document_id = None
    while edit and edit not in seen and len(seen) < _EDITS_MAX:
        seen.add(edit)
        atom = _record_at(document, edit, _USER_EDIT)
        if atom is None or atom[2] - atom[1] < 20:
            break
        start = atom[1]
        offset_last_edit, offset_directory, doc_ref = struct.unpack_from("<III", document, start + 8)
        if document_id is None:
            document_id = doc_ref
        directory = None if offset_directory in directories else _record_at(document, offset_directory, _PERSIST_DIRECTORY)
        directories.add(offset_directory)
        if directory is not None:
            at, end = directory[1], directory[2]
            while at + 4 <= end:
                head = struct.unpack_from("<I", document, at)[0]
                first, count = head & 0xFFFFF, head >> 20
                at += 4
                for index in range(count):
                    if at + 4 > end or len(entries) >= entries_max:
                        break
                    entries.setdefault(first + index, struct.unpack_from("<I", document, at)[0])
                    at += 4
        edit = offset_last_edit
    if document_id is None:
        raise PptFormatError
    entries[-1] = document_id  # where read_ppt finds the document's id
    return entries


_BOLD, _ITALIC, _RAISED, _LOWERED = 1, 2, 4, 8
# The temporary marks of scripts, strikes, emphasis and links (`_inline`)
_LINE_END = re.compile("([\n\x0b])")
# Marked lines of runs in one presentation at most (the most in 207 public ones: a few thousand)
_MARKS_MAX = 50_000
_MARKS = re.compile(r"[\x02-\x06\x0e-\x15]")
# The temporary mark of one level of nesting, at the start of a paragraph of a body placeholder (`_with_levels`). A
# character of the file that is one is no text, as with the marks above.
LEVEL_MARK = "\x15"
_DEEPEST_LEVEL = 4  # a paragraph of [MS-PPT] has one of five levels


def _plain(text: str) -> str:
    """The text without the temporary marks (few texts hold one: looked for first, the search being the cheaper)."""
    return _MARKS.sub("", text) if _MARKS.search(text) is not None else text
_PARAGRAPH_RUN = struct.Struct("<IHI")  # count of characters, level, mask
_CHARACTER_RUN = struct.Struct("<II")  # count of characters, mask
_PARAGRAPH_SIZES: dict[int, int] = {}  # mask → bytes of the properties it says follow, the tab stops apart
# mask → bytes of its properties, where the font is, the symbols' font, where the position (raised, lowered) is
_CHARACTER_SIZES: dict[int, tuple[int, int, int, int]] = {}


def _marked(line: str, look: int) -> str:
    """The line of a run between the temporary marks of its look, as a run of PPTX is marked (`pptx._inline_parts`):
    raised or lowered inside, bold and italic outside."""
    if not line.strip():
        return line
    if look & (_RAISED | _LOWERED):
        line = mark_script(line, SUPERSCRIPT if look & _RAISED else SUBSCRIPT)
    return mark_emphasis(line, bool(look & _BOLD), bool(look & _ITALIC))


def _paragraph_size(mask: int) -> int:
    # bullet flags; bullet character, font, size; alignment, line spacing, space before and after, left margin, indent,
    # default tab; font alignment, wrapping flags, text direction; the bullet colour
    twos = bool(mask & 0xF) + sum(1 for bit in (0x80, 0x10, 0x40, 0x800, 0x1000, 0x2000, 0x4000, 0x100, 0x400, 0x8000,
                                                 0x10000, 0x200000) if mask & bit) + bool(mask & 0xE0000)
    return 2 * twos + 4 * bool(mask & 0x20)


def _character_size(mask: int) -> tuple[int, int, int, int]:
    at = 2 * bool(mask & 0xFFFF)  # bold, italic and the other flags
    font = at if mask & 0x10000 else -1
    at += 2 * bool(mask & 0x10000) + 2 * bool(mask & 0x200000) + 2 * bool(mask & 0x400000)  # the font, East Asian, ANSI
    symbol = at if mask & 0x800000 else -1
    at += 2 * bool(mask & 0x800000)
    at += 2 * bool(mask & 0x20000) + 4 * bool(mask & 0x40000)  # size, colour
    return at + 2 * bool(mask & 0x80000), font, symbol, at if mask & 0x80000 else -1


def _fonts_of_characters(document: bytes, start: int, end: int, length: int,
                         paragraphs: list[tuple[int, int]] | None = None) -> list[tuple[int, int, int, int]] | None:
    """(count of characters, index of their font, index of the font of plain characters, look) of each run of
    characters of a StyleTextPropAtom over a text of `length` characters: the font named for symbols when there is
    one, else the font, -1 for none; the look is `_BOLD`, `_ITALIC`, `_RAISED`, `_LOWERED` the run itself says. None
    for a record whose runs do not count the text and the mark of its end, paragraphs and characters both. The runs
    of paragraphs are added to `paragraphs`, when given, as (count of characters, level)."""
    at = start
    runs: list[tuple[int, int, int, int]] = []
    try:
        left = length + 1
        while left > 0:
            count, level, mask = _PARAGRAPH_RUN.unpack_from(document, at)
            left -= count
            if paragraphs is not None and count:
                paragraphs.append((count, level))
            size = _PARAGRAPH_SIZES.get(mask)
            if size is None:
                size = _PARAGRAPH_SIZES.setdefault(mask, _paragraph_size(mask)) if len(_PARAGRAPH_SIZES) < 4096 else _paragraph_size(mask)
            at += 10 + size
            if mask & 0x100000:  # tab stops, after everything but the last three
                tail = 2 * (bool(mask & 0x10000) + bool(mask & 0xE0000) + bool(mask & 0x200000))
                if at - tail + 2 > end:
                    return None
                at += 2 + 4 * int.from_bytes(document[at - tail:at - tail + 2], "little")
            if at > end:
                return None
        if left:
            return None
        left = length + 1
        while left > 0:
            count, mask = _CHARACTER_RUN.unpack_from(document, at)
            left -= count
            sizes = _CHARACTER_SIZES.get(mask)
            if sizes is None:
                sizes = _CHARACTER_SIZES.setdefault(mask, _character_size(mask)) if len(_CHARACTER_SIZES) < 4096 else _character_size(mask)
            size, font_at, symbol_at, position_at = sizes
            at += 8
            if at + size > end:
                return None
            # bold and italic count when the mask says the run sets them (bits 1 and 2 of both)
            look = document[at] & mask & 3 if mask & 3 else 0
            if position_at >= 0 and (document[at + position_at] or document[at + position_at + 1]):
                look |= _LOWERED if document[at + position_at + 1] & 0x80 else _RAISED
            plain = document[at + font_at] | document[at + font_at + 1] << 8 if font_at >= 0 else -1
            font = document[at + symbol_at] | document[at + symbol_at + 1] << 8 if symbol_at >= 0 else plain
            at += size
            if count:  # a run of no characters says nothing: three million of them took 230 MB
                runs.append((count, font, plain, look))
    except struct.error:
        return None
    return runs if not left else None


def _header(document: bytes, at: int) -> tuple[int, int, int, int] | None:
    """(version, instance, type, length) of the record header at `at`, or None when it does not fit."""
    if at < 0 or at + 8 > len(document):
        return None
    word, record_type, length = struct.unpack_from("<HHI", document, at)
    return word & 0xF, word >> 4, record_type, length


def _record_at(document: bytes, at: int, wanted: int) -> tuple[int, int, int] | None:
    """(type, body start, body end) of the record of type `wanted` at `at`, or None."""
    header = _header(document, at)
    if header is None or header[2] != wanted:
        return None
    end = at + 8 + header[3]
    return (wanted, at + 8, end) if end <= len(document) else None


class _Records:
    """The walks over records of one stream, with one budget of records for all of them."""

    def __init__(self, document: bytes) -> None:
        self._document = document
        self._walked = 0
        self.hidden = False  # whether the last container read by `slide_texts` is a hidden slide
        # characters decoded in all: slides of the list that name the same container decode its text once more each
        self._decoded = 0
        self.equations: dict[int, str] = {}  # object id → LaTeX of the equation objects (`equation_objects`)
        # place of each picture of the document's store, in its order, -1 for none (`picture_places`)
        self.pictures: list[int] = []
        self._properties_left = _PROPERTIES_MAX
        self._pictures_left = _PICTURES_MAX
        self._inflate_left = _INFLATED_MAX  # bytes the storages of the whole presentation may decompress to
        # index → name of the document's fonts, found on the way to the list of slides (`slide_list`), which they precede
        self._fonts: dict[int, str] = {}
        self._symbol: frozenset[int] | None = None  # the indexes of the fonts named Symbol
        # lines of runs that may still be marked: six million characters in runs of two took 12 seconds and 2 GB
        self._marks_left = _MARKS_MAX
        # whether the look of the runs is marked in the texts read next: not in notes nor in a title, plain text in PPTX
        self.marks = True

    def _children(self, start: int, end: int, depth: int = 0):
        """(version, instance, type, body start, body end) of every record under the body from `start` to `end`, depth
        first, within the budget."""
        at = start
        while at + 8 <= end and self._walked < _RECORDS_MAX:
            self._walked += 1
            version, instance, record_type, length = _header(self._document, at)
            body, after = at + 8, at + 8 + length
            if after > end:
                break
            yield version, instance, record_type, body, after
            if version == 0xF and depth < _DEPTH_MAX:
                yield from self._children(body, after, depth + 1)
            at = after

    def slide_list(self, root: tuple[int, int, int]) -> list[tuple[int, list[tuple[int, str]]]]:
        """(persist id, texts kept in the list) of each slide of the document's list of slides (instance 0)."""
        slides: list[tuple[int, list[tuple[int, str]]]] = []
        for version, instance, record_type, body, end in self._children(root[1], root[2]):
            if record_type == _FONT_ENTITY and end - body >= 64 and len(self._fonts) < _FONTS_MAX:
                name = self._document[body:body + 64].decode("utf-16-le", "replace").split("\x00")[0]
                self._fonts.setdefault(instance, name)
            elif record_type == _SLIDE_LIST and instance == 0:
                # one entry per TextHeaderAtom, empty when no text follows it (an empty placeholder): an OutlineTextRefAtom
                # counts the headers, so a placeholder without text moved every later reference by one
                styled = 0  # the count of slides when the last text was read, while no record of how it is written was
                for _, _, inner, start, stop in self._children(body, end):
                    if inner == _SLIDE_PERSIST and stop - start >= 4:
                        if len(slides) >= _SLIDES_MAX:
                            break
                        slides.append((struct.unpack_from("<I", self._document, start)[0], []))
                    elif inner == _TEXT_HEADER and stop - start >= 4 and slides:
                        slides[-1][1].append((struct.unpack_from("<I", self._document, start)[0], ""))
                    elif inner in (_TEXT_CHARS, _TEXT_BYTES) and slides and slides[-1][1] and not slides[-1][1][-1][1]:
                        slides[-1][1][-1] = (slides[-1][1][-1][0], self._text(inner, start, stop))
                        styled = len(slides)
                    elif inner == _STYLE_TEXT_PROP and styled == len(slides):
                        styled = 0  # the first after a text is its own
                        kind = slides[-1][1][-1][0]
                        text = slides[-1][1][-1][1]
                        slides[-1][1][-1] = (kind, self._with_levels(text, start, stop, self.marks) if kind in _BODY_TYPES
                                             else self._with_symbols(text, start, stop, self.marks and kind not in _TITLE_TYPES))
                break
        return slides

    def notes_list(self, root: tuple[int, int, int]) -> dict[int, int]:
        """slide id of a notes page → its persist id, from the document's list of notes (instance 2): a slide names its
        notes by that id (SlideAtom.notesIdRef)."""
        found: dict[int, int] = {}
        for _, instance, record_type, body, end in self._children(root[1], root[2]):
            if record_type == _SLIDE_LIST and instance == 2:
                for _, _, inner, start, stop in self._children(body, end):
                    if inner == _SLIDE_PERSIST and stop - start >= 16:
                        persist_id, _, _, slide_id = struct.unpack_from("<IIII", self._document, start)
                        found.setdefault(slide_id, persist_id)
                break
        return found

    def slide_texts(self, container: tuple[int, int, int], outline: list[tuple[int, str]], *,
                    tables: bool = True) -> tuple[list[tuple[int, "str | Table | int"]], int | None]:
        """(text type, text) of the text boxes of a slide or notes container in their order, and the persist id of its
        notes. A text box that refers to the list of slides (OutlineTextRefAtom) takes that text. A group of shapes that
        is a table is one entry, (`_TABLE`, its `Table`), in place of the text boxes of its cells; without `tables` (a notes page,
        whose text is written as lines) its cells are text boxes like any other. A shape that shows a picture is
        (`_PICTURE`, the place of the picture), before its own text; the picture an equation object shows is left out for its
        LaTeX, as in PPTX."""
        texts: list[tuple[int, str | Table | int]] = []
        notes_id = None
        used: set[int] = set()
        self.hidden = False
        read_to = 0  # the end of the table read last: the records inside it are its cells
        shape_end = picture_end = 0  # the end of the shape being read, and of the last one that shows a picture
        shown = True
        for _, instance, record_type, body, end in self._children(container[1], container[2]):
            if body < read_to:
                continue
            if record_type == _SHAPE:
                shape_end, shown = end, True
            elif record_type == _SHAPE_FLAGS and end - body >= 8:
                shown = not struct.unpack_from("<I", self._document, body + 4)[0] & _NOT_ON_THE_SLIDE
            elif record_type == _SHAPE_PROPERTIES[0]:
                place = self._picture(instance, body, end) if shown and self.pictures else -1
                if place >= 0:
                    texts.append((_PICTURE, place))
                    picture_end = shape_end
            elif record_type == _SHAPE_GROUP:
                table = self._table(body, end, outline, used) if tables else None
                if table is not None:
                    texts.append((_TABLE, table))
                    read_to = end
            elif record_type == _SLIDE_INFO and end - body >= 12:
                # SSSlideInfoAtom: bit 0x4 of its flags hides the slide in the show
                self.hidden = bool(struct.unpack_from("<H", self._document, body + 10)[0] & 0x04)
            elif record_type == _SLIDE_ATOM and end - body >= 20:
                notes_id = struct.unpack_from("<I", self._document, body + 16)[0] or None
            elif record_type == _EX_OBJ_REF and end - body >= 4:
                latex = self.equations.get(struct.unpack_from("<I", self._document, body)[0])
                # charged against the bound on text: a reference is 12 bytes and its equation up to 20,000 characters
                if latex and self._emit(len(latex)):
                    if body < picture_end and texts and texts[-1][0] == _PICTURE:
                        texts.pop()
                    texts.append((_EQUATION, f"${latex}$"))
            elif record_type == _CLIENT_TEXTBOX:
                texts.extend(self._text_box(body, end, outline, used))
        return texts, notes_id

    def _text_box(self, body: int, end: int, outline: list[tuple[int, str]], used: set[int]) -> list[tuple[int, str]]:
        """(text type, text) of the texts of one text box; none for a box of page furniture."""
        kind = 4
        box: list[tuple[int, str]] = []
        fields = False
        styled = False  # whether the last entry is a text of the box still without the record of how it is written
        for _, _, inner, start, stop in self._children(body, end):
            if inner == _TEXT_HEADER and stop - start >= 4:
                kind = struct.unpack_from("<I", self._document, start)[0]
                styled = False
            elif inner in (_TEXT_CHARS, _TEXT_BYTES):
                box.append((kind, self._text(inner, start, stop)))
                styled = True
            elif inner == _STYLE_TEXT_PROP and styled:
                styled = False
                kind, text = box[-1]
                box[-1] = (kind, self._with_levels(text, start, stop, self.marks) if kind in _BODY_TYPES
                           else self._with_symbols(text, start, stop, self.marks and kind not in _TITLE_TYPES))
            elif inner == _OUTLINE_TEXT_REF and stop - start >= 4:
                index = struct.unpack_from("<I", self._document, start)[0]
                # each entry of the list once: a thousand boxes naming one long text wrote it a thousand times
                if index < len(outline) and index not in used and self._emit(len(outline[index][1])):
                    used.add(index)
                    box.append(outline[index])
                styled = False
            elif inner in _FIELDS:
                fields = True
        # a box holding only fields (a slide number, a date: the character `*` beside the field's atom) is page
        # furniture, as in PPTX (`pptx._holds_only_fields`)
        if fields and all(not _plain(text).replace("*", "").strip() for _, text in box):
            return []
        return box

    def picture_places(self, root: tuple[int, int, int]) -> list[int]:
        """Where in the stream "Pictures" each entry of the document's picture store is, in the order of the store (a shape
        names an entry by its number); -1 for an entry without a picture there."""
        places: list[int] = []
        for _, _, record_type, body, end in self._children(root[1], root[2]):
            if record_type == _DRAWING_GROUP:
                for _, _, inner, start, stop in self._children(body, end):
                    if inner == _STORE_ENTRY:
                        place = struct.unpack_from("<I", self._document, start + 28)[0] if stop - start >= 36 else 0xFFFFFFFF
                        places.append(-1 if place == 0xFFFFFFFF else place)
                break
        return places

    def _picture(self, count: int, body: int, end: int) -> int:
        """Where the picture is that a shape shows, or is filled with as in PPTX (a texture is none), by the `count`
        properties of the shape from `body`; -1 for none."""
        count = min(count, (end - body) // 6)
        self._properties_left -= count
        if self._properties_left < 0 or self._pictures_left <= 0:
            return -1
        own = fill = kind = 0
        filled = True
        for name, value in struct.iter_unpack("<HI", self._document[body:body + 6 * count]):
            name &= 0x3FFF
            if name == _PICTURE_PROPERTY:
                own = value
            elif name == _FILL_PICTURE:
                fill = value
            elif name == _FILL_KIND:
                kind = value
            elif name == _FILL_FLAGS and value & _FILL_STATED:
                filled = bool(value & _FILLED)
        number = own or (fill if kind == _FILL_IS_PICTURE and filled else 0)
        if not 0 < number <= len(self.pictures):
            return -1
        self._pictures_left -= 1
        return self.pictures[number - 1]

    def _shapes(self, start: int, end: int):
        """(type, body start, body end) of the records right under a container, within the budget of records."""
        at = start
        while at + 8 <= end and self._walked < _RECORDS_MAX:
            self._walked += 1
            _, _, record_type, length = _header(self._document, at)
            body, after = at + 8, at + 8 + length
            if after > end:
                break
            yield record_type, body, after
            at = after

    def _is_table(self, body: int, end: int) -> bool:
        """Whether the shape from `body` to `end`, the first of a group, says the group is a table."""
        at = body
        while at + 8 <= end:
            _, count, record_type, length = _header(self._document, at)
            after = at + 8 + length
            if after > end:
                break
            if record_type in _SHAPE_PROPERTIES:
                for place in range(min(count, length // 6)):
                    name, value = struct.unpack_from("<HI", self._document, at + 8 + 6 * place)
                    if name & 0x3FFF == _TABLE_PROPERTIES:
                        return bool(value & 1)
            at = after
        return False

    def _table(self, body: int, end: int, outline: list[tuple[int, str]], used: set[int]) -> Table | None:
        """The table a group of shapes is, or None when it is none: the shapes of the group with a place in it and a text
        box are its cells, set on the rows and columns their edges make.

        PowerPoint keeps the cells from the last to the first, and nothing but its place says which row and column a
        cell is in or how many it spans; read as text boxes in their order, a table was a list of its cells backwards.

        Deliberate: the group is a table only when every text box in it is the one text box of a cell with a place, and
        the cells are `_CELLS_MAX` at most. Otherwise it is read as before, its text boxes in their order: a text box
        in a group inside the group, in a shape without a place or with an empty one, or in the first shape would be in
        no cell, and its text was lost. Nothing is taken from the list of slides before that is known."""
        shapes = [(start, stop) for record_type, start, stop in self._shapes(body, end) if record_type == _SHAPE]
        if len(shapes) < 2 or len(shapes) - 1 > _CELLS_MAX or not self._is_table(*shapes[0]):
            return None
        cells: list[tuple[int, int, int, int, int, int]] = []
        for start, stop in shapes[1:]:
            anchor, box, boxes = None, None, 0
            for record_type, first, last in self._shapes(start, stop):
                if record_type == _CHILD_ANCHOR and last - first >= 16:
                    anchor = struct.unpack_from("<iiii", self._document, first)
                elif record_type == _CLIENT_TEXTBOX:
                    box, boxes = (first, last), boxes + 1
            if box is None:
                continue  # a border line
            if boxes > 1 or anchor is None or anchor[0] >= anchor[2] or anchor[1] >= anchor[3]:
                return None
            cells.append((*anchor, *box))
        inside = sum(record_type == _CLIENT_TEXTBOX for _, _, record_type, _, _ in self._children(body, end))
        if not cells or inside != len(cells):
            return None
        placed = [(left, top, right, bottom, "\n".join(piece.replace(LEVEL_MARK, "") for _, piece in self._text_box(first, last, outline, used)))
                  for left, top, right, bottom, first, last in cells]
        columns = _edges([left for left, _, _, _, _ in placed])
        rows = _edges([top for _, top, _, _, _ in placed])
        table = Table()
        for left, top, right, bottom, text in sorted(placed, key=lambda cell: (cell[1], cell[0])):
            row, column = _edge_at(rows, top), _edge_at(columns, left)
            # it spans the rows and the columns that start before it ends
            table.cells.append((row, column, max(bisect_left(rows, bottom - _EDGE_TOLERANCE) - row, 1),
                                max(bisect_left(columns, right - _EDGE_TOLERANCE) - column, 1), text))
        return table

    def _emit(self, count: int) -> bool:
        """Charge `count` characters taken again from the list of slides against the bound on text."""
        if self._decoded + count > _CHARS_MAX:
            return False
        self._decoded += count
        return True

    def equation_objects(self, root: tuple[int, int, int], persist: dict[int, int]) -> dict[int, str]:
        """object id → LaTeX of each embedded OLE object of the document whose ProgID is an equation's (ExObjList →
        ExEmbed → ExOleObjAtom, its storage found through the persist directory, decompressed when stored so)."""
        found: dict[int, str] = {}
        by_storage: dict[int, str | None] = {}  # several objects may name one storage: it is read once
        for _, _, record_type, body, end in self._children(root[1], root[2]):
            if record_type != _EX_OBJ_LIST:
                continue
            for _, _, kind, start, stop in self._children(body, end):
                if kind != _EX_EMBED:
                    continue
                atom, prog_id = None, None
                for _, instance, inner, first, last in self._children(start, stop):
                    if inner == _EX_OLE_OBJ and last - first >= 20:
                        atom = struct.unpack_from("<IIIII", self._document, first)
                    elif inner == _CSTRING and instance == 2:
                        prog_id = self._document[first:last].decode("utf-16-le", "replace")
                if atom is None or not is_equation(prog_id) or atom[2] in found:
                    continue
                if atom[4] not in by_storage:
                    container = self._storage(persist.get(atom[4], -1))
                    by_storage[atom[4]] = ole_equation_latex(container) if container else None
                latex = by_storage[atom[4]]
                if latex:
                    found[atom[2]] = latex
            break
        return found

    def _storage(self, at: int) -> bytes | None:
        """The compound file kept by an ExOleObjStg record: as it is (instance 0), or decompressed (instance 1: its size,
        then zlib), at most `_STORAGE_MAX` bytes."""
        header = _header(self._document, at)
        if header is None or header[2] != _OLE_STORAGE or at + 8 + header[3] > len(self._document):
            return None
        body = self._document[at + 8:at + 8 + header[3]]
        if header[1] != 1:
            return body
        if len(body) < 4 or struct.unpack_from("<I", body, 0)[0] > min(_STORAGE_MAX, self._inflate_left):
            return None
        try:
            container = zlib.decompressobj().decompress(body[4:], min(_STORAGE_MAX, self._inflate_left))
        except zlib.error:
            return None
        self._inflate_left -= len(container)
        return container

    def _with_levels(self, text: str, start: int, end: int, marks: bool) -> str:
        """`_with_symbols` for the text of a body placeholder, each paragraph that is not at the first level after one
        `LEVEL_MARK` for each level below it. The level of a paragraph is in the record of how the text is written
        ([MS-PPT] TextPFRun.indentLevel) and was read and dropped: every paragraph was an item of one flat list, where
        the same slide read as PPTX has 5,893 nested items in 198 presentations.
        Pinned by: test_legacy_native_ppt.py::TestLevelsOfBodyParagraphs"""
        runs: list[tuple[int, int]] = []
        written = self._with_symbols(text, start, end, marks, runs)
        if not any(level for _, level in runs) or written.count("\n") != text.count("\n"):
            return written
        levels, at, run, covered = [], 0, 0, runs[0][0]
        for paragraph in text.split("\n"):
            while at >= covered and run + 1 < len(runs):
                run += 1
                covered += runs[run][0]
            levels.append(min(runs[run][1], _DEEPEST_LEVEL))
            at += len(paragraph) + 1
        return "\n".join(LEVEL_MARK * level + paragraph for level, paragraph in zip(levels, written.split("\n"), strict=True))

    def _with_symbols(self, text: str, start: int, end: int, marks: bool = True,
                      paragraphs: list[tuple[int, int]] | None = None) -> str:
        """The text with the characters of a symbol font (kept as U+F020 to U+F0FF) as the characters they show, by the
        font the record of how the text is written (`start` to `end`) names for them (`_symbols.symbol_font_text`, as
        in PPTX). They were left out: 42 of 207 presentations lost a Greek letter, an arrow or a sign that way.
        Pinned by: test_legacy_native_ppt.py::TestSymbolFonts"""
        runs = _fonts_of_characters(self._document, start, end, len(text), paragraphs)
        if runs is None:
            if paragraphs is not None:
                paragraphs.clear()  # of a record that does not count the text
            return text
        if self._symbol is None:
            self._symbol = frozenset(index for index, name in self._fonts.items() if name.strip().lower() == "symbol")
        symbol, fonts = self._symbol, self._fonts
        coded = _SYMBOL_CODES.search(text) is not None
        looks = _BOLD | _ITALIC | _RAISED | _LOWERED if marks else 0
        # only the runs that say something are cut out of the text: most say nothing
        pieces, at, copied = [], 0, 0
        for count, font, plain, look in runs:
            run_end = at + count
            look &= looks
            if look or plain in symbol or (coded and font in fonts):
                piece = was = text[at:run_end]
                if plain in symbol or (font in fonts and _SYMBOL_CODES.search(piece)):
                    name = fonts.get(plain)
                    piece = symbol_font_text(fonts.get(font), piece, ascii_font=name, latin_font=name)
                if look and piece.strip() and self._marks_left > 0:
                    # each line of the run by itself: no mark goes over the end of a paragraph or a break of the line
                    lines = _LINE_END.split(piece, self._marks_left)
                    self._marks_left -= len(lines) // 2 + 1
                    marked = len(lines) if self._marks_left >= 0 else len(lines) - 1  # what is left after the last is not
                    piece = "".join(part if number % 2 or number >= marked else _marked(part, look)
                                    for number, part in enumerate(lines))
                if piece is not was:
                    pieces.append(text[copied:at])
                    pieces.append(piece)
                    copied = run_end
            at = run_end
        if not pieces:
            return text
        pieces.append(text[copied:])
        return "".join(pieces)

    def _text(self, record_type: int, start: int, end: int) -> str:
        raw = self._document[start:min(end, start + max(0, _CHARS_MAX - self._decoded))]
        self._decoded += len(raw)
        text = raw.decode("utf-16-le", "replace") if record_type == _TEXT_CHARS else raw.decode("cp1252", "replace")
        # a character of the file that is one of the temporary marks is no text (its count then differs from the
        # record of how it is written, which is left unread)
        # the end of a paragraph is a line feed from here on; a break of the line within one stays U+000B, so that a
        # paragraph is resolved whole, as one of PPTX is (a bold line before a break is not "bold throughout")
        return _plain(text.replace("\r", "\n"))
