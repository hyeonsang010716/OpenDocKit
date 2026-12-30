"""Word 97-2003 (.doc) read in Python, for a machine without LibreOffice: the text of the main document from its piece
table, its paragraphs, its tables from their cell and row marks, its headings from the built-in heading styles, its
fields by their results, its hyperlinks, the numbers and bullets of its lists, its footnotes and endnotes and its text
boxes ([MS-DOC]), and where its pictures stand (`_doc_pictures`); of a Word 6.0 / 95 file its text. Headers and footers and
comments are not read: with LibreOffice installed the document goes through it as before (`legacy.extract_doc`).

Every length the file states is checked against the stream it points into, the pieces are read in CP order once each,
and the characters, pieces, pages and styles read are bounded: a damaged or hostile file ends with fewer paragraphs,
never with a hang or a text larger than its own stream.
"""

from array import array
from bisect import bisect_right
from collections import deque
from collections.abc import Iterator
from dataclasses import dataclass, field, replace
from itertools import groupby
import re
import struct
import unicodedata

from opendockit._compat import sum
from opendockit.extractors._doc_pictures import PICTURE_SPRMS, SPRM_FORM_DATA, SPRM_PICTURE_PLACE, DocPictures, PicturePlace
from opendockit.extractors._encoding import decode_text
from opendockit.extractors._inline import (
    LINK_OPEN,
    SUBSCRIPT,
    SUPERSCRIPT,
    field_link,
    link_close,
    mark_emphasis,
    mark_script,
    mark_strike,
    plain_inline,
)
from opendockit.extractors._look_headings import TitlesByLook
from opendockit.extractors._symbols import symbol_character


# The FIB (File Information Block) at the start of the WordDocument stream
_WORD_IDENT = 0xA5EC
_FLAG_TABLE_STREAM = 0x0200  # fWhichTblStm: the table stream is 1Table, not 0Table
_FIB_BASE = 32
# Places in FibRgFcLcb97 (pairs of fc, lcb) and in FibRgLw97
_FC_STSHF, _FC_PLCF_BTE_PAPX, _FC_CLX = 1, 13, 33
_FC_FONTS = 15  # SttbfFfn
_SPRM_SYMBOL = 0x6A09
_SYMBOL_PLACE = "("  # the character that stands in the text where a symbol is
_FONTS_MAX = 4096
_FC_PLCF_SPA, _FC_DRAWINGS, _FC_BOXES = 40, 50, 56  # PlcfSpaMom, DggInfo, PlcftxbxTxt
_FC_FND_REF, _FC_FND_TXT, _FC_END_REF, _FC_END_TXT = 2, 3, 46, 47
# Word 6.0 / 95: its identifier, and the flag of a file saved fast (its text in pieces)
_WORD6_IDENT = 0xA5DC
_FLAG_COMPLEX = 0x0004
_LW_CCP_TEXT = 3
# A piece of the piece table whose fc has this bit holds 8-bit characters at half the offset
_FC_COMPRESSED = 0x40000000
# Bounds: pieces, FKP pages, styles and characters read at most
_PIECES_MAX = 200_000
_PAGES_MAX = 100_000
_STYLES_MAX = 4096
_CHARS_MAX = 20_000_000
# Paragraph properties: the operand sizes by the spra field of a sprm, and the sprms read
_OPERAND = {0: 1, 1: 1, 2: 2, 3: 4, 4: 2, 5: 2, 7: 3}
_SPRM_IN_TABLE, _SPRM_TTP, _SPRM_INNER_TTP = 0x2416, 0x2417, 0x244C
_SPRM_INNER_CELL, _SPRM_DEPTH = 0x244B, 0x6649
# How deep a table may stand in the cells of others and still be a table of its own: deeper, its paragraphs are those
# of the cell around it
_TABLE_DEPTH_MAX = 8
# The tables inside cells of one document, and their cells, that are read as tables: past them the paragraphs of a
# table inside a cell are the lines of the cell of the outer table, as all were before (four times what the document
# with the most of them holds among 254). Each is a grid to build and draw: 200,000 paragraphs that each opened seven
# tables took 17 s and 1.6 GB
_INNER_TABLE_PARTS_MAX = 10_000
INNER_CELL, INNER_ROW = 1, 2
_SPRM_DEF_TABLE = 0xD608
# sprms that change the cells a row was defined with: sprmTInsert, sprmTDelete, sprmTDxaCol, sprmTMerge, sprmTSplit,
# sprmTVertMerge
_SPRMS_OF_CELLS = frozenset({0x7621, 0x5622, 0x7623, 0x5624, 0x5625, 0xD62B})
_ROW_CELLS_MAX = 63  # the cells of a row in Word
# How a cell is merged (TC80): the first of cells merged along the row, a cell merged into the one before; a cell
# merged with the one above, the first of cells merged down
MERGED_FIRST, MERGED, MERGED_ABOVE, MERGED_DOWN_FIRST = 0x01, 0x02, 0x20, 0x40
_CELL_MERGES = MERGED_FIRST | MERGED | MERGED_ABOVE | MERGED_DOWN_FIRST
_SPRM_CHG_TABS, _SPRM_HUGE_PAPX = 0xC615, 0x6646
_SPRM_ILVL, _SPRM_ILFO = 0x260A, 0x460B
# Lists: the definitions (PlfLst) and the lists made of them (PlfLfo) in FibRgFcLcb97, their sizes, and the most read
_FC_PLF_LST, _FC_PLF_LFO = 73, 74
_LSTF_SIZE, _LVLF_SIZE, _LFO_SIZE = 28, 28, 16
_LISTS_MAX = 2048
_LIST_LEVELS = 9
_NUMBER_TEXT_MAX = 64  # characters of a number text that are read (the longest of 254 public documents has 18)
# The number formats (nfc) by the names DOCX gives them (`_lists.DOCX_NUMBER_SHAPES`); another is written in digits
_NUMBER_FORMATS = {0: "decimal", 1: "upperRoman", 2: "lowerRoman", 3: "upperLetter", 4: "lowerLetter", 5: "ordinal", 12: "aiueo", 13: "iroha",
                   14: "decimalFullWidth", 18: "decimalEnclosedCircle", 22: "decimalZero", 23: "bullet",
                   24: "ganada", 25: "chosung", 26: "decimalEnclosedFullstop", 27: "decimalEnclosedParen",
                   30: "ideographTraditional", 31: "ideographZodiac", 33: "taiwaneseCounting", 34: "ideographLegalTraditional",
                   35: "taiwaneseCountingThousand", 37: "chineseCounting", 38: "chineseLegalSimplified",
                   39: "chineseCountingThousand", 41: "koreanDigital", 42: "koreanCounting", 43: "koreanLegal",
                   44: "koreanDigital2", 45: "hebrew1", 46: "arabicAlpha", 48: "arabicAbjad", 58: "russianLower",
                   59: "russianUpper", 255: "none"}
# Character properties read: the sprms that turn bold, italic and strike-through on or off (a toggle: 0 off, 1 on, 0x80
# as the style has it, 0x81 the opposite of the style), the one of superscript and subscript, and the one that names
# the character style; and the bits of a look, how a character is written
_FC_PLCF_BTE_CHPX = 12
_SPRM_ISS, _SPRM_CHARACTER_STYLE = 0x2A48, 0x4A30
_BOLD, _ITALIC, _STRUCK, _SUPER, _SUB = 1, 2, 4, 8, 16
# hidden text (sprmCFVanish) and text deleted with the changes tracked (sprmCFRMarkDel): not written (`_written`), and
# a paragraph of it is no item of a list
_VANISHED, _DELETED = 32, 64
_GONE = _VANISHED | _DELETED
_TOGGLES = {0x0835: _BOLD, 0x0836: _ITALIC, 0x0837: _STRUCK, 0x2A53: _STRUCK, 0x083C: _VANISHED, 0x0800: _DELETED}
_STI_STRESSED = (87, 88)  # the built-in character styles Strong and Emphasis
_STYLE_NONE = 0x0FFF
_STYLE_DEPTH = 32
# Built-in style identifiers (sti) of the headings and the title
_STI_HEADINGS = range(1, 10)
_STI_TITLE = 62


class DocFormatError(Exception):
    """The WordDocument stream is no Word 97-2003 document this reader can read."""


@dataclass(slots=True)
class Paragraph:
    """One paragraph of the main document: its text (fields shown by their results), its heading level (0 for none), and
    whether it is in a table, ends a cell or ends a row."""

    text: str
    level: int = 0
    in_table: bool = False
    row_end: bool = False
    cell_end: bool = False
    # the list the paragraph is an item of (its place in `DocContent.lists`) and its level in it (0 to 8), or None
    item: tuple[int, int] | None = None
    # what stands before its text once its number is known (`legacy.extract_doc_natively`)
    mark: str = ""
    # of the mark of a row: the cells the row is made of
    cells: "RowCells | None" = None
    # how deep in tables the paragraph is (1 in a table, 2 in a table inside a cell …), and in a table inside a cell
    # whether it ends a cell (`INNER_CELL`) or is the mark of a row (`INNER_ROW`): those are paragraph marks there
    depth: int = 1
    inner: int = 0
    # whether it is a title by its look (`_TitleLooks`, `legacy.extract_doc_natively`)
    title: bool = False
    # the pictures that stand in it, written after its text: kept apart from the text, they change nothing of how it is read
    pictures: tuple[PicturePlace, ...] = ()
    # what is written for them (`legacy.extract_doc_natively`)
    shown_pictures: str = ""


@dataclass(frozen=True, slots=True)
class RowCells:
    """The cells of a row as its mark defines them: the place of each edge from left to right, one more than the cells,
    and how each cell is merged (`MERGED_FIRST` …)."""

    edges: tuple[int, ...]
    merges: tuple[int, ...]


@dataclass(slots=True)
class DocTable:
    """A table of the main document: its rows of cells, and for each row the cells its mark defines (None for a row
    that says nothing of them, or whose cells are not as many as it holds). A cell is its text, or, when a table
    stands in it, its paragraphs and tables in order."""

    rows: "list[list[str | tuple[str | DocTable, ...]]]"
    cells: list[RowCells | None]
    nested: bool = False  # whether a table stands in one of its cells


@dataclass(frozen=True, slots=True)
class ListLevel:
    """A level of a list: its number format by the name DOCX gives it ('decimal', 'bullet', 'none' …), its number text
    with U+0000 and a digit from 1 to 9 where the numbers of the levels go, the number it starts at, whether the numbers of the levels
    above are written in digits, and the level after which it counts from its start again (`_lists.NumberLevel`)."""

    number_format: str
    text: str
    start: int = 1
    legal: bool = False
    restart_after: int | None = None


@dataclass(frozen=True, slots=True)
class DocList:
    """A list of the document (an LFO): the definition it is made of (lsid: lists of one definition count on together),
    its levels with what the list replaces of them, and the levels it starts again with their numbers."""

    definition: int
    levels: tuple[ListLevel, ...]
    starts: tuple[tuple[int, int], ...] = ()


@dataclass(slots=True)
class DocContent:
    """What is read of a document: the paragraphs of the main document, its notes as (label, text) in the order of their
    references, and the paragraphs of its text boxes, each with its pictures."""

    paragraphs: list[Paragraph]
    notes: list[tuple[str, str]]
    boxes: list[tuple[str, tuple[PicturePlace, ...]]]
    lists: list[DocList | None] = field(default_factory=list)


def read_doc(word: bytes, table: bytes, data: bytes = b"", *, links: bool = True, emphasis: bool = True,
             pictures: bool = False) -> DocContent:
    """The main document, notes and text boxes of a Word 97-2003 file, from its WordDocument, table and Data streams.
    Without `links` the result of a HYPERLINK field is its text; without `emphasis` bold and italic are not marked. With
    `pictures` the paragraphs say which pictures stand in them."""
    fib = _Fib(word)
    pieces = _pieces(table, fib.fc_lcb(_FC_CLX))
    counts = fib.story_lengths()
    characters, offsets = _text(word, pieces, sum(counts))
    styles = _heading_styles(table, fib.fc_lcb(_FC_STSHF))
    properties = _paragraph_properties(word, table, fib.fc_lcb(_FC_PLCF_BTE_PAPX), data)
    text_end = counts[0]
    starts = [sum(counts[:index]) for index in range(len(counts))]
    named: list[tuple[int, int, int]] | None = [] if pictures else None
    runs = _character_runs(word, table, fib.fc_lcb(_FC_PLCF_BTE_CHPX), named)
    drawn = DocPictures(table, data, named, fib.fc_lcb(_FC_PLCF_SPA), fib.fc_lcb(_FC_DRAWINGS)) if named is not None else None
    marked = characters  # (below, a mark of a picture is also what stands for a sign that is not written)
    characters = _with_symbols(characters, offsets, runs, table, fib.fc_lcb(_FC_FONTS))
    characters = _with_section_ends(characters, table, fib.fc_lcb(_FC_PLCF_SED), text_end)
    looks = _Looks(runs, *_style_looks(table, fib.fc_lcb(_FC_STSHF)), 0 if emphasis else _BOLD | _ITALIC, properties)
    notes: list[tuple[str, str]] = []
    markers: dict[int, str] = {}
    for story, (ref, txt) in ((1, (_FC_FND_REF, _FC_FND_TXT)), (4, (_FC_END_REF, _FC_END_TXT))):
        characters = _with_typed_note_marks(characters, table, fib.fc_lcb(ref), fib.fc_lcb(txt), starts[story], counts[story],
                                            text_end)
        story_text = characters[starts[story]:starts[story] + counts[story]]
        for cp, text in zip(_plc_cps(table, fib.fc_lcb(ref), 2), _note_texts(table, fib.fc_lcb(txt), story_text, links, looks,
                                                                                 offsets[starts[story]:starts[story] + counts[story]]),
                            strict=False):
            if 0 <= cp < text_end and characters[cp:cp + 1] == "\x02" and cp not in markers:
                label = str(len(notes) + 1)
                markers[cp] = f"[^{label}]"
                notes.append((label, text))
    boxes_text = characters[starts[5]:starts[5] + counts[5]]
    box_texts = _shown_paragraphs(boxes_text.replace("\x07", "\r").split("\r"), links, looks, offsets[starts[5]:starts[5] + counts[5]])
    in_boxes = _pictures_shown(drawn, marked, offsets, looks, starts[5], starts[5] + counts[5])
    in_text = _pictures_shown(drawn, marked, offsets, looks, 0, text_end)
    if drawn is not None and in_boxes:
        frames = drawn.boxes_of_pictures_only(marked, starts[5], starts[5] + counts[5], fib.fc_lcb(_FC_BOXES))
        kept = []
        for at, place in in_boxes:  # (the frames are in the order of the text, none over another)
            index = bisect_right(frames, at, key=_run_start) - 1
            if index >= 0 and at < frames[index][1]:
                in_text.append((frames[index][2], place))
            else:
                kept.append((at, place))
        in_boxes = kept
        in_text.sort(key=lambda picture: picture[0])
    ends = [match.start() for match in _PARAGRAPH_END.finditer(characters, starts[5], starts[5] + counts[5])]
    boxes = [(text, shown) for text, shown in zip(box_texts, _by_paragraph(in_boxes, ends, len(box_texts)), strict=True) if text or shown]
    lists = _lists(table, fib.fc_lcb(_FC_PLF_LST), fib.fc_lcb(_FC_PLF_LFO))
    items = _Items(lists, _style_lists(table, fib.fc_lcb(_FC_STSHF))) if any(lists) else None
    paragraphs = _paragraphs(characters[:text_end], offsets[:text_end], properties, styles, markers, looks, links, items, in_text)
    return DocContent(paragraphs, notes, boxes, lists)


def _pictures_shown(pictures: DocPictures | None, characters: str, offsets: list[int], looks: "_Looks", start: int,
                    end: int) -> list[tuple[int, PicturePlace]]:
    """(position, place) of the pictures in `characters[start:end]` that are shown: not hidden or deleted text, and not in the
    instruction of a field (what Word keeps there is not on the page), by the rules of the text around them."""
    found = pictures.find(characters, offsets, start, end) if pictures is not None else []
    if not found:
        return found
    if looks.some_gone:
        found = [(at, place) for at, place in found if not looks.gone_at(offsets[at], looks.style_at(offsets[at]))]
    shown = []
    fields: list[bool] = []
    hidden = 0  # paragraphs an open instruction has run over, as in `_paragraphs`
    marks = _FIELD_MARK.finditer(characters, start, end)
    mark = next(marks, None)
    for at, place in found:
        while mark is not None and mark.start() < at:
            char = mark.group()
            if char == "\x13":
                fields.append(False)
            elif char == "\x14" and fields:
                fields[-1] = True
            elif char == "\x15" and fields:
                fields.pop()
            elif char in "\r\x07":
                hidden = hidden + 1 if fields and not all(fields) else 0
                if hidden > _INSTRUCTION_PARAGRAPHS:
                    fields.clear()
                    hidden = 0
            mark = next(marks, None)
        if all(fields):
            shown.append((at, place))
    return shown


def _by_paragraph(pictures: list[tuple[int, PicturePlace]], ends: list[int], count: int) -> list[tuple[PicturePlace, ...]]:
    """The pictures of each of `count` paragraphs, the marks of whose ends are at `ends`."""
    parts: list[list[PicturePlace]] = [[] for _ in range(count)]
    for at, place in pictures:
        parts[min(bisect_right(ends, at), count - 1)].append(place)
    return [tuple(part) for part in parts]


def read_word6(word: bytes) -> DocContent:
    """The paragraphs of a Word 6.0 / 95 file (identifier 0xA5DC): its text only, from fcMin or from its piece table in
    the WordDocument stream, one byte a character; table cells as paragraphs."""
    if len(word) < 0x168 or struct.unpack_from("<H", word, 0)[0] != _WORD6_IDENT:
        raise DocFormatError
    flags = struct.unpack_from("<H", word, 10)[0]
    fc_min = struct.unpack_from("<I", word, 0x18)[0]
    ccp_text = min(struct.unpack_from("<i", word, 0x34)[0], _CHARS_MAX)
    if ccp_text < 0:
        raise DocFormatError
    if flags & _FLAG_COMPLEX:
        raw = bytearray()
        for start, end, offset, _ in _pieces(word, struct.unpack_from("<II", word, 0x160)):
            raw += word[offset:offset + min(end - start, ccp_text - len(raw))]
            if len(raw) >= ccp_text:
                break
        raw = bytes(raw)
    else:
        raw = word[fc_min:fc_min + ccp_text]
    # the lid of a Word 6 file is the language of the Word that wrote it, not of its text: the code page is read from
    # the text itself (`decode_text`), a CP being a byte of it (fcMin + CP)
    characters = decode_text(raw)[0]
    paragraphs = [Paragraph(text=_shown_text(part)) for part in characters.replace("\x07", "\r").split("\r")]
    return DocContent(paragraphs, [], [])


def _plc_cps(table: bytes, plc: tuple[int, int], data_size: int) -> list[int]:
    """The CPs of a PLC with data of `data_size` bytes each, the last (the end) left out."""
    at, length = plc
    if length < 4 or at + length > len(table):
        return []
    count = min((length - 4) // (4 + data_size), _PIECES_MAX)
    return list(struct.unpack_from(f"<{count}I", table, at)) if count else []


# The table of sections (PlcfSed) and the size of what it holds for each section (a Sed)
_FC_PLCF_SED, _SED_SIZE = 6, 12


def _with_section_ends(characters: str, table: bytes, sections: tuple[int, int], text_end: int) -> str:
    """The text with the mark that ends a section (0x0C, the last character before the start of the next section) made a
    paragraph mark. Nothing moves, so every position stays what the file says.

    A section mark ends the last paragraph of its section as a paragraph mark does, and the properties of that paragraph
    are those of its run ([MS-DOC] 2.4.3). Read as a line break, like the same character typed as a page break, the last
    paragraph of a section ran on into the first of the next: a heading that opens a section was a second line of the
    text before it, and no heading (22 of 413 real documents held one; Pinned by:
    test_legacy_native.py::TestSectionMarks). A 0x0C the table of sections does not name is a page break inside its
    paragraph and stays a line break.

    Deliberate: a section mark that stands right after the end of a paragraph or a cell, or after a page break or
    another section mark, is left as it was. It is an empty paragraph of its own with the properties of the paragraphs
    around it: made a paragraph in a numbered list, it took a number ('(d)' became '(e)' in one of 413 real documents,
    where LibreOffice writes '(d)')."""
    ends = sorted({cp - 1 for cp in _plc_cps(table, sections, _SED_SIZE)[1:]
                   if 1 < cp <= text_end and characters[cp - 1:cp] == "\x0c" and characters[cp - 2] not in "\r\x07\x0c"})
    if not ends:
        return characters
    pieces, start = [], 0
    for end in ends:
        pieces += (characters[start:end], "\r")
        start = end + 1
    return "".join(pieces) + characters[start:]


# A note mark typed by the author is ten characters at most in Word
_TYPED_MARK_MAX = 10


def _with_typed_note_marks(characters: str, table: bytes, refs: tuple[int, int], texts: tuple[int, int], story_at: int,
                           story_length: int, text_end: int) -> str:
    """The text with each note mark typed by the author (`*`: a reference whose FRD is 0) made the mark of an
    automatic number, in the main text and before its note. Nothing moves, so every position stays what the file says.

    Only the automatic mark was known: a brief with seven notes marked `*` lost all of them, 527 words, and kept the
    stars in its text. The mark is the one character at the reference, when the note starts with it: what a mark of
    several characters looks like in a file is known from one real note only (`**`, the reference at its second
    star), so only a sign repeated before the reference and at the start of the note is taken with it; a mark of
    letters could not be told from the words around it (`*See` before `also`), and its first character alone is taken.
    Pinned by: test_legacy_native.py::TestWhatTheReviewFound::test_notes_with_a_mark_typed_by_the_author"""
    at, length = refs
    count = min((length - 4) // 6, _PIECES_MAX) if length >= 10 and at + length <= len(table) else 0
    if not count:
        return characters
    flags = struct.unpack_from(f"<{count}H", table, at + 4 * ((length - 4) // 6 + 1))
    if all(flags):
        return characters
    cps = struct.unpack_from(f"<{count}I", table, at)
    at, length = texts
    known = min(length // 4, _PIECES_MAX) if length >= 8 and at + length <= len(table) else 0
    note_cps = struct.unpack_from(f"<{known}I", table, at) if known else ()
    text_end = min(text_end, len(characters))
    story_end = min(story_at + story_length, len(characters))
    marks: dict[int, str] = {}  # place → the mark that stands there instead
    for index, (cp, flag) in enumerate(zip(cps, flags, strict=True)):
        if flag or index >= len(note_cps) or not 0 <= cp < text_end:
            continue
        note_at = story_at + note_cps[index]
        if not story_at <= note_at < story_end:
            continue
        sign = characters[cp]
        if sign <= " " or characters[note_at] != sign or cp in marks or note_at in marks:
            continue
        size = 1
        if not sign.isalnum():
            while (size < _TYPED_MARK_MAX and cp - size >= 0 and note_at + size < story_end
                   and characters[cp - size] == sign and characters[note_at + size] == sign and cp - size not in marks):
                size += 1
        marks[cp] = marks[note_at] = "\x02"
        for step in range(1, size):
            marks[cp - step] = marks[note_at + step] = "\x01"
    if not marks:
        return characters
    pieces, last = [], 0
    for place in sorted(marks):
        pieces.append(characters[last:place])
        pieces.append(marks[place])
        last = place + 1
    pieces.append(characters[last:])
    return "".join(pieces)


def _note_texts(table: bytes, plc: tuple[int, int], story: str, links: bool = True, looks: "_Looks | None" = None,
                offsets: list[int] | None = None) -> list[str]:
    """The text of each note of a notes story, cut at the CPs of its PLC (no data), its own reference mark left out."""
    at, length = plc
    if length < 8 or at + length > len(table):
        return []
    count = min(length // 4, _PIECES_MAX)
    cps = struct.unpack_from(f"<{count}I", table, at)
    texts = []
    for start, end in zip(cps, cps[1:], strict=False):
        part = story[start:end] if 0 <= start <= end else ""
        written = offsets[start:end] if offsets is not None and 0 <= start <= end else None
        texts.append(" ".join(text for text in _shown_paragraphs(part.split("\r"), links, looks, written) if text))
    return texts


def table_stream_name(word: bytes) -> str:
    """The name of the table stream the FIB names: 1Table or 0Table."""
    if len(word) < 12 or struct.unpack_from("<H", word, 0)[0] != _WORD_IDENT:
        raise DocFormatError
    return "1Table" if struct.unpack_from("<H", word, 10)[0] & _FLAG_TABLE_STREAM else "0Table"


class _Fib:
    def __init__(self, word: bytes) -> None:
        if len(word) < _FIB_BASE + 2 or struct.unpack_from("<H", word, 0)[0] != _WORD_IDENT:
            raise DocFormatError
        at = _FIB_BASE
        csw = struct.unpack_from("<H", word, at)[0]
        at += 2 + csw * 2
        if at + 2 > len(word):
            raise DocFormatError
        cslw = struct.unpack_from("<H", word, at)[0]
        lw = at + 2
        at = lw + cslw * 4
        if cslw <= _LW_CCP_TEXT or at + 2 > len(word):
            raise DocFormatError
        self.ccp_text = struct.unpack_from("<i", word, lw + _LW_CCP_TEXT * 4)[0]
        self._lw, self._cslw = lw, cslw
        count = struct.unpack_from("<H", word, at)[0]
        self._blob = at + 2
        self._count = count
        self._word = word
        if self.ccp_text < 0 or self._blob + count * 8 > len(word):
            raise DocFormatError

    def story_lengths(self) -> list[int]:
        """The lengths in characters of the main document, footnotes, headers, comments, endnotes and text boxes."""
        lengths = []
        for index in (_LW_CCP_TEXT, 4, 5, 7, 8, 9):
            value = struct.unpack_from("<i", self._word, self._lw + index * 4)[0] if index < self._cslw else 0
            lengths.append(max(0, min(value, _CHARS_MAX)))
        return lengths

    def fc_lcb(self, index: int) -> tuple[int, int]:
        """The (offset, length) pair `index` of FibRgFcLcb, or (0, 0) when the FIB has fewer."""
        if index >= self._count:
            return 0, 0
        return struct.unpack_from("<II", self._word, self._blob + index * 8)


def _pieces(table: bytes, clx: tuple[int, int]) -> list[tuple[int, int, int, bool]]:
    """(cp start, cp end, stream offset, 8-bit) of each piece of the piece table (Clx: Prc entries, then the Pcdt)."""
    at, length = clx
    end = at + length
    if not length or end > len(table):
        raise DocFormatError
    while at < end and table[at] == 0x01:  # Prc: a grpprl the pieces refer to, not read here
        if at + 3 > end:
            raise DocFormatError
        size = struct.unpack_from("<h", table, at + 1)[0]
        if size < 0:
            raise DocFormatError  # a negative size would walk back for ever
        at += 3 + size
    if at + 5 > end or table[at] != 0x02:
        raise DocFormatError
    size = struct.unpack_from("<I", table, at + 1)[0]
    at += 5
    if size < 4 or at + size > end:
        raise DocFormatError
    count = min((size - 4) // 12, _PIECES_MAX)
    cps = struct.unpack_from(f"<{count + 1}I", table, at)
    descriptors = at + (count + 1) * 4
    pieces = []
    for index in range(count):
        fc = struct.unpack_from("<I", table, descriptors + index * 8 + 2)[0] & 0x7FFFFFFF
        compressed = bool(fc & _FC_COMPRESSED)
        offset = (fc & ~_FC_COMPRESSED) // 2 if compressed else fc
        # the CPs of the pieces follow each other: a piece that goes back over CPs already read is left out, so the text
        # is never read more than once whatever the table says
        if cps[index + 1] > cps[index] >= (pieces[-1][1] if pieces else 0):
            pieces.append((cps[index], cps[index + 1], offset, compressed))
    return pieces


def _text(word: bytes, pieces: list[tuple[int, int, int, bool]], ccp_text: int) -> tuple[str, list[int]]:
    """The characters of the main document (CPs 0 to `ccp_text`) and the stream offset of each, for its properties."""
    characters: list[str] = []
    offsets: list[int] = []
    # a stream holds no more characters than its bytes: pieces at other CPs over the same bytes read them once in all
    wanted = min(ccp_text, _CHARS_MAX, len(word))
    total = 0
    for start, end, offset, compressed in pieces:
        if start >= wanted:
            break
        width = 1 if compressed else 2
        count = min(end, wanted) - start
        count = min(count, max(0, wanted - total))
        raw = word[offset:offset + count * width]
        count = len(raw) // width
        if compressed:
            characters.append(raw[:count].decode("latin-1").translate(_CP1252))
        else:
            # one string character per code unit, so that a string index stays a CP past a surrogate pair (`_whole`)
            characters.append("".join(map(chr, array("H", raw[:count * 2]))))
        offsets.extend(range(offset, offset + count * width, width))
        total += count
        if total >= wanted:
            break
    return "".join(characters), offsets


def _heading_styles(table: bytes, stshf: tuple[int, int]) -> dict[int, int]:
    """istd → heading level (1 to 9; the title 1) of the styles of the STSH that are the built-in headings or title."""
    at, length = stshf
    end = at + length
    if length < 4 or end > len(table):
        return {}
    header = struct.unpack_from("<H", table, at)[0]
    if header < 4 or at + 2 + header > end:
        return {}
    count = min(struct.unpack_from("<H", table, at + 2)[0], _STYLES_MAX)
    at += 2 + header
    levels = {}
    for istd in range(count):
        if at + 2 > end:
            break
        size = struct.unpack_from("<H", table, at)[0]
        if size >= 2 and at + 2 + size <= end:
            sti = struct.unpack_from("<H", table, at + 2)[0] & 0x0FFF
            if sti in _STI_HEADINGS:
                levels[istd] = sti
            elif sti == _STI_TITLE:
                levels[istd] = 1
        at += 2 + size
    return levels


@dataclass(slots=True)
class _Properties:
    istd: int
    in_table: bool
    row_end: bool
    # the list the paragraph is an item of (the index of its LFO from 1; 0 for none) and its level in it, when the
    # paragraph says so itself
    ilfo: int | None = None
    ilvl: int | None = None
    # of the mark of a row: the cells the row is made of (`_row_cells`)
    cells: "RowCells | None" = None
    depth: int = 1
    inner: int = 0


def _paragraph_properties(word: bytes, table: bytes, plcf: tuple[int, int], data: bytes = b"") -> list[tuple[int, int, _Properties]]:
    """(stream offset start, end, properties) of the paragraph runs of the PAPX FKP pages, in order."""
    at, length = plcf
    if length < 12 or at + length > len(table):
        return []
    count = min((length - 4) // 8, _PAGES_MAX)
    pages = struct.unpack_from(f"<{count}I", table, at + (count + 1) * 4)
    runs = []
    read: set[int] = set()
    for page in pages:
        base = (page & 0x3FFFFF) * 512
        # A page is read once, whatever the bin table says, as a page of character runs is (`_character_runs`): one page
        # named 100,000 times took 5 s and 556 MB for a file of 800 KB
        # (Pinned by: test_legacy_native.py::TestHostileCharacterProperties::test_a_page_of_paragraphs_named_many_times_is_read_once)
        if base + 512 > len(word) or base in read:
            continue
        read.add(base)
        fkp = word[base:base + 512]
        crun = fkp[511]
        if crun == 0 or (crun + 1) * 4 + crun * 13 > 511:
            continue
        fcs = struct.unpack_from(f"<{crun + 1}I", fkp, 0)
        for run in range(crun):
            offset = fkp[(crun + 1) * 4 + run * 13] * 2
            runs.append((fcs[run], fcs[run + 1], _papx(fkp, offset, data)))
    runs.sort(key=lambda run: run[0])
    return runs


def _papx(fkp: bytes, offset: int, data: bytes = b"") -> _Properties:
    """The style and the table sprms of the PapxInFkp at `offset` of an FKP page; the properties too many for the page
    are in the Data stream where sprmPHugePapx points (a wide table's row marks hold their TTP there)."""
    if offset == 0 or offset >= 511:
        return _Properties(0, False, False)
    size = fkp[offset]
    start = offset + 1
    if size == 0:
        if start >= 511:
            return _Properties(0, False, False)
        size = fkp[start] * 2
        start += 1
    else:
        size = size * 2 - 1
    end = min(start + size, 511)
    if end - start < 2:
        return _Properties(0, False, False)
    istd = struct.unpack_from("<H", fkp, start)[0]
    in_table, row_end, huge, ilfo, ilvl, cells, inner, depth = _table_sprms(fkp, start + 2, end)
    if huge is not None and huge + 2 <= len(data):
        length = struct.unpack_from("<H", data, huge)[0]
        more_in_table, more_row_end, _, more_ilfo, more_ilvl, more_cells, more_inner, more_depth = _table_sprms(
            data, huge + 2, min(huge + 2 + length, len(data)))
        in_table, row_end = in_table or more_in_table, row_end or more_row_end
        inner, depth = max(inner, more_inner), (depth if more_depth is None else more_depth)
        ilfo, ilvl = (more_ilfo if ilfo is None else ilfo), (more_ilvl if ilvl is None else ilvl)
        # (what the Data stream says comes after what the page says: its cells are the row's, and what either does
        # not read of the cells leaves the row without them)
        cells = False if cells is False or more_cells is False else (more_cells or cells)
    if not inner and depth is None:  # (nearly every paragraph)
        return _Properties(istd, in_table, row_end, ilfo, ilvl, (cells or None) if row_end else None)
    return _Properties(istd, in_table, row_end, ilfo, ilvl, (cells or None) if row_end else None,
                       min(max(depth or 1, 1), _TABLE_DEPTH_MAX + 1), inner)


def _row_cells(operand: bytes) -> "RowCells | None":
    """The cells of a row from the operand of its sprmTDefTable: the number of cells, the place of each edge from left
    to right (in twentieths of a point), then a TC80 of twenty bytes a cell — as many as the operand holds — whose
    first two bytes say how the cell is merged. None when the edges are not all there or do not go from left to right."""
    size = len(operand)
    if size < 1:
        return None
    count = operand[0]
    if not 1 <= count <= _ROW_CELLS_MAX or size < 1 + (count + 1) * 2:
        return None
    edges = struct.unpack_from(f"<{count + 1}h", operand, 1)
    if any(right < left for left, right in zip(edges, edges[1:], strict=False)):
        return None
    first = 1 + (count + 1) * 2
    held = min(count, (size - first) // 20)
    merges = tuple(struct.unpack_from("<H", operand, first + cell * 20)[0] & _CELL_MERGES for cell in range(held))
    return RowCells(edges, merges + (0,) * (count - held))


def _table_sprms(buffer: bytes, at: int, end: int) -> (
        "tuple[bool, bool, int | None, int | None, int | None, RowCells | None | bool, int, int | None]"):
    """(in a table, ends a row, offset of a huge PAPX in the Data stream, list, level in the list, the cells of the
    row, `INNER_CELL` or `INNER_ROW` for a paragraph that ends a cell or a row of a table inside a cell, how deep in
    tables) from the paragraph sprms between `at` and `end`; None for what none of them sets. A row whose cells a sprm
    changes and one whose definition cannot be read have False for their cells: they are said, and not read."""
    in_table = row_end = changed = inner_cell = inner_row = False
    huge = ilfo = ilvl = cells = depth = None
    said = False
    while at + 2 <= end:
        sprm = struct.unpack_from("<H", buffer, at)[0]
        at += 2
        spra = sprm >> 13
        if spra == 6:  # variable: a byte of size, two for sprmTDefTable
            if sprm == _SPRM_DEF_TABLE:
                if at + 2 > end:
                    break
                operand = struct.unpack_from("<H", buffer, at)[0] + 1
            else:
                if at >= end or (sprm == _SPRM_CHG_TABS and buffer[at] == 255):
                    break  # sprmPChgTabs of 255 is sized by its contents: the walk ends here
                operand = buffer[at] + 1
        else:
            operand = _OPERAND[spra]
        if at + operand > end:
            break
        if sprm == _SPRM_IN_TABLE:
            in_table = bool(buffer[at])
        elif sprm in (_SPRM_TTP, _SPRM_INNER_TTP):
            row_end = row_end or bool(buffer[at])
            if sprm == _SPRM_INNER_TTP:
                inner_row = bool(buffer[at])
        elif sprm == _SPRM_INNER_CELL:
            inner_cell = bool(buffer[at])
        elif sprm == _SPRM_DEPTH:
            depth = struct.unpack_from("<i", buffer, at)[0]
        elif sprm & 0x1C00 == 0x1400:  # a sprm of a table
            if sprm == _SPRM_DEF_TABLE:
                cells = _row_cells(bytes(buffer[at + 2:at + operand]))
                said = True
            elif sprm in _SPRMS_OF_CELLS:
                changed = True  # (the cells are not as the row defined them: the row is read without them)
        elif sprm == _SPRM_HUGE_PAPX:
            huge = struct.unpack_from("<I", buffer, at)[0]
        elif sprm == _SPRM_ILFO:
            ilfo = struct.unpack_from("<h", buffer, at)[0]
        elif sprm == _SPRM_ILVL:
            ilvl = buffer[at]
        at += operand
    # (the mark of a row of a table inside a cell says it ends a cell too: it is the mark of the row)
    inner = INNER_ROW if inner_row else INNER_CELL if inner_cell else 0
    return in_table, row_end, huge, ilfo, ilvl, False if changed or (said and cells is None) else cells, inner, depth


def _paragraphs(characters: str, offsets: list[int], runs: list[tuple[int, int, _Properties]],
                levels: dict[int, int], markers: dict[int, str] | None = None, looks: "_Looks | None" = None,
                links: bool = True, items: "_Items | None" = None,
                pictures: list[tuple[int, PicturePlace]] | None = None) -> list[Paragraph]:
    """The paragraphs of the text: each ends at a paragraph mark (CR) or a cell mark (BEL), and takes the properties of
    the run that holds its mark; fields are shown by their results, and the characters as they are written (`_Looks`).
    Each takes the `pictures` that stand before its mark and in no paragraph before it."""
    starts = [run[0] for run in runs]
    paragraphs = []
    first = 0  # the place of the first character of the paragraph
    markers = markers or {}
    fields: list[bool] = []
    hidden = 0  # paragraphs an open instruction has run over
    carried: list[str] = []  # the texts of the paragraphs before whose marks are deleted
    own: tuple[int, tuple[int, int] | None] = (0, None)  # the heading level and the list of the last of them

    def between(start: int, end: int) -> "str | list[str]":
        """The characters of a paragraph, the marks of its notes written as their labels (one piece a character)."""
        part = characters[start:end]
        if not markers or "\x02" not in part:
            return part
        return [markers.get(start + place, char) if char == "\x02" else char for place, char in enumerate(part)]

    waiting = deque(pictures or ())

    def standing(end: int) -> tuple[PicturePlace, ...]:
        if not waiting:
            return ()
        taken = []
        while waiting and waiting[0][0] < end:
            taken.append(waiting.popleft()[1])
        return tuple(taken)

    titles = _TitleLooks(looks, characters, offsets) if looks is not None else None  # (`Paragraph.title`)
    for match in _PARAGRAPH_END.finditer(characters):
        index, char = match.start(), match.group()
        start = first
        current = between(first, index)
        properties = _run_at(runs, starts, offsets[index]) if index < len(offsets) else None
        if properties is None:
            properties = _Properties(0, char == "\x07", False)
        written = looks.of(offsets, first, index, properties.istd) if looks is not None and current else None
        text = _shown_text(current, fields, written, links)
        joined = bool(carried)  # (run on from paragraphs whose marks are deleted, below)
        first = index + 1
        hidden = hidden + 1 if fields and not all(fields) else 0
        if hidden > _INSTRUCTION_PARAGRAPHS:
            fields.clear()
            hidden = 0
        item = items.of(properties) if items is not None else None
        if looks is not None and looks.some_gone and index < len(offsets):
            gone = looks.gone_at(offsets[index], properties.istd)
            # A paragraph whose mark is deleted runs on into the next, as Word shows the document once the change is
            # taken: the 'B' left of a deleted line stood alone before 'iological threats', and a deleted chapter
            # title was an empty heading that counted. Outside a table: the paragraphs of a cell stay its own
            # (Pinned by: test_legacy_native.py::TestHiddenAndDeletedText)
            in_table = properties.in_table or char == "\x07"
            if gone & _DELETED and not in_table:
                carried.append(text)
                own = (levels.get(properties.istd, 0), item)
                continue
            if carried:
                if in_table:
                    # nothing to run on into before a table: the paragraph is what it was
                    paragraphs.append(Paragraph(text="".join(carried), level=own[0], item=own[1], pictures=standing(start)))
                else:
                    text = "".join(carried) + text
                carried.clear()
            # A hidden mark ends its paragraph all the same (one document hides the marks of a run of numbered
            # paragraphs, and they are paragraphs in LibreOffice too); a paragraph hidden whole is no item of a list
            if gone and item is not None and not text.strip():
                item = None
        paragraphs.append(Paragraph(text=text, level=levels.get(properties.istd, 0),
                                    in_table=properties.in_table or char == "\x07", row_end=properties.row_end and char == "\x07",
                                    cell_end=char == "\x07", item=item,
                                    # (the cells of a row: of the mark of a row, or of the paragraph that is the
                                    # mark of a row of a table inside a cell — not of a mark that says it is both)
                                    cells=properties.cells if (char == "\x07") != (properties.inner == INNER_ROW) else None,
                                    depth=properties.depth, inner=properties.inner if char != "\x07" else 0))
        if waiting and not paragraphs[-1].row_end and paragraphs[-1].inner != INNER_ROW:  # (the mark of a row is written nowhere)
            paragraphs[-1].pictures = standing(index)
        if titles is not None:
            titles.see(paragraphs[-1], start, index, properties.istd, joined)
    if first < len(characters):  # text after the last mark
        last = min(len(characters), len(offsets))
        written = looks.of(offsets, first, last, looks.style_at(offsets[last - 1])) if looks is not None and first < last else None
        tail = between(first, len(characters))
        carried.append(_shown_text(tail, fields, written if written and len(written) == len(tail) else None, links))
        own = (0, None)
    if carried or waiting:
        paragraphs.append(Paragraph(text="".join(carried), level=own[0], item=own[1], pictures=standing(len(characters))))
    if titles is not None:
        titles.mark()
    return paragraphs


class _TitleLooks:
    """The paragraphs of the body that are titles by their look (`_look_headings`, `Paragraph.title`), as DOCX tells them: a
    table is one block between paragraphs, an empty paragraph none. Whether a paragraph is bold as a whole is asked only
    of a paragraph that reads as a title and of the running text right after it: asked of every short paragraph, it made a
    document of short paragraphs 4 % slower to convert, for nothing."""

    def __init__(self, looks: "_Looks", characters: str, offsets: list[int]) -> None:
        self._looks, self._characters, self._offsets = looks, characters, offsets
        self._titles: TitlesByLook[tuple[Paragraph, int, int, int]] = TitlesByLook(self._bold, plain_inline)
        self._block = 0
        self._in_table = False
        self._styled = False  # whether a paragraph has been written as a heading by its style: no title by look is then

    def _bold(self, paragraph: tuple[Paragraph, int, int, int]) -> bool:
        return self._looks.wholly_bold(self._characters, self._offsets, *paragraph[1:])

    def see(self, paragraph: Paragraph, start: int, end: int, istd: int, joined: bool) -> None:
        """The paragraph just read, from `start` to its mark at `end`, of the style `istd`; `joined`: run on from paragraphs
        whose marks are deleted (no title: only its last part would be looked at)."""
        if paragraph.in_table:
            self._block += not self._in_table
            self._in_table = True
            return
        self._in_table = False
        if self._styled or (paragraph.level and self._is_written_heading(paragraph.text)):
            self._styled = True  # (nothing more is looked for: the document has headings of its own)
            return
        if paragraph.text.strip():
            self._titles.add(self._block, (paragraph, start, end, istd), paragraph.text,
                             paragraph.item is not None or joined)
            self._block += 1

    @staticmethod
    def _is_written_heading(text: str) -> bool:
        """Whether the text of a paragraph in a heading style is written as a heading (`legacy.extract_doc_natively`):
        it shows something, on one line, no longer than a heading may be."""
        shown = plain_inline(text).translate(_SCRIPT_MARKS).strip()
        return bool(shown) and "\n" not in shown and len(shown) <= HEADING_MAX_CHARS

    def mark(self) -> None:
        if self._styled:
            return
        for title in self._titles.titles:
            title[0].title = True


class _Items:
    """Which list a paragraph is an item of: the list and the level it names itself, or else those of its style."""

    def __init__(self, lists: list[DocList | None], styles: dict[int, tuple[int | None, int | None]]) -> None:
        self._lists = lists
        self._styles = styles

    def of(self, properties: _Properties) -> tuple[int, int] | None:
        ilfo, ilvl = properties.ilfo, properties.ilvl
        if ilfo is None or ilvl is None:
            style = self._styles.get(properties.istd)
            if style is None:
                if ilfo is None:
                    return None  # most paragraphs
            else:
                ilfo, ilvl = (style[0] if ilfo is None else ilfo), (style[1] if ilvl is None else ilvl)
        # 0 is no list, 2047 the numbering of Word 6, a negative one a list the paragraph was taken out of
        if ilfo is None or not 1 <= ilfo <= len(self._lists) or self._lists[ilfo - 1] is None:
            return None
        return ilfo - 1, min(ilvl or 0, _LIST_LEVELS - 1)


def _character_sprms(buffer: bytes, at: int, end: int, of_pictures: dict[int, int] | None = None) -> list[tuple[int, int]]:
    """(sprm, operand) of the character sprms read (`_TOGGLES`, superscript and subscript, the character style) among
    those between `at` and `end`; those that name a picture (`_doc_pictures`) go to `of_pictures`, when given."""
    found = []
    while at + 2 <= end:
        sprm = struct.unpack_from("<H", buffer, at)[0]
        at += 2
        spra = sprm >> 13
        if spra == 6:
            if at >= end:
                break
            operand = buffer[at] + 1
        else:
            operand = _OPERAND[spra]
        if at + operand > end:
            break
        if sprm in _TOGGLES or sprm == _SPRM_ISS:
            found.append((sprm, buffer[at]))
        elif sprm == _SPRM_CHARACTER_STYLE:
            found.append((sprm, struct.unpack_from("<H", buffer, at)[0]))
        elif sprm == _SPRM_SYMBOL:
            found.append((sprm, struct.unpack_from("<I", buffer, at)[0]))  # the font, then the number in it
        elif of_pictures is not None and sprm in PICTURE_SPRMS:
            of_pictures[sprm] = int.from_bytes(buffer[at:at + operand], "little")
        at += operand
    return found


def _looked(sprms: list[tuple[int, int]], style: int) -> int:
    """The look `sprms` give to a character whose style gives it the look `style`."""
    look = style
    for sprm, operand in sprms:
        bit = _TOGGLES.get(sprm)
        if bit is not None:
            on = bool(style & bit) if operand == 0x80 else not style & bit if operand == 0x81 else bool(operand & 1)
            look = look | bit if on else look & ~bit
        elif sprm == _SPRM_ISS:
            look = look & ~(_SUPER | _SUB) | (_SUPER if operand == 1 else _SUB if operand == 2 else 0)
    return look


def _style_records(table: bytes, stshf: tuple[int, int]) -> Iterator[tuple[int, int, int, int, list[tuple[int, int]]]]:
    """(istd, built-in identifier, kind: 1 paragraph and 2 character, the style it is based on, the (start, end) of its
    first two property lists in the table stream) of the paragraph and character styles of the STSH: each STD names its
    base and holds, after its name, the paragraph sprms (after two bytes of its istd) and the character sprms of a
    paragraph style, or the character sprms of a character style. A style that cannot be read is left out."""
    at, length = stshf
    end = at + length
    if length < 6 or end > len(table):
        return
    header = struct.unpack_from("<H", table, at)[0]
    if header < 4 or at + 2 + header > end:
        return
    count = min(struct.unpack_from("<H", table, at + 2)[0], _STYLES_MAX)
    base_size = struct.unpack_from("<H", table, at + 4)[0]
    at += 2 + header
    for istd in range(count):
        if at + 2 > end:
            break
        size = struct.unpack_from("<H", table, at)[0]
        start, stop = at + 2, at + 2 + size
        at = stop
        if size < base_size + 2 or base_size < 6 or stop > end:
            continue
        sti, kind_and_base, counts = struct.unpack_from("<HHH", table, start)
        kind, based_on, upxs = kind_and_base & 0xF, kind_and_base >> 4, counts & 0xF
        if kind not in (1, 2):
            continue
        place = start + base_size
        place += 2 + (struct.unpack_from("<H", table, place)[0] + 1) * 2  # the name, its length before and a null after
        lists = []
        for _ in range(min(upxs, 2)):
            place += (place - start) & 1
            if place + 2 > stop:
                break
            held = struct.unpack_from("<H", table, place)[0]
            place += 2
            if place + held > stop:
                break
            lists.append((place, place + held))
            place += held
        yield istd, sti & 0x0FFF, kind, based_on, lists


def _style_looks(table: bytes, stshf: tuple[int, int]) -> tuple[dict[int, int], frozenset[int]]:
    """istd → the look the style gives its characters, with what the styles it is based on give (`_style_records`), and
    the character styles that are Strong and Emphasis. A style that cannot be read gives none."""
    stressed = set()
    own: dict[int, tuple[int, list[tuple[int, int]]]] = {}  # istd → (the style it is based on, its sprms)
    for istd, sti, kind, based_on, lists in _style_records(table, stshf):
        if kind == 2 and sti in _STI_STRESSED:
            stressed.add(istd)
        place = kind % 2  # the second list of a paragraph style, the first of a character style
        own[istd] = (based_on, _character_sprms(table, *lists[place]) if place < len(lists) else [])
    looks: dict[int, int] = {}

    def look_of(istd: int, depth: int) -> int:
        if istd in looks:
            return looks[istd]
        based_on, sprms = own.get(istd, (_STYLE_NONE, []))
        base = look_of(based_on, depth + 1) if based_on != _STYLE_NONE and based_on != istd and depth < _STYLE_DEPTH else 0
        looks[istd] = _looked(sprms, base)
        return looks[istd]

    for istd in own:
        look_of(istd, 0)
    return looks, frozenset(stressed)


def _style_lists(table: bytes, stshf: tuple[int, int]) -> dict[int, tuple[int | None, int | None]]:
    """istd → the (list, level) a paragraph style gives its paragraphs, each from the style itself or else from the
    styles it is based on; None for what none of them sets."""
    own: dict[int, tuple[int, int | None, int | None]] = {}
    for istd, _, kind, based_on, lists in _style_records(table, stshf):
        if kind == 1 and lists and lists[0][1] - lists[0][0] >= 2:
            _, _, _, ilfo, ilvl, *_ = _table_sprms(table, lists[0][0] + 2, lists[0][1])
            own[istd] = (based_on, ilfo, ilvl)
    given: dict[int, tuple[int | None, int | None]] = {}

    def of(istd: int, depth: int) -> tuple[int | None, int | None]:
        if istd in given:
            return given[istd]
        based_on, ilfo, ilvl = own.get(istd, (_STYLE_NONE, None, None))
        if (ilfo is None or ilvl is None) and based_on != _STYLE_NONE and based_on != istd and depth < _STYLE_DEPTH:
            base = of(based_on, depth + 1)
            ilfo, ilvl = (base[0] if ilfo is None else ilfo), (base[1] if ilvl is None else ilvl)
        given[istd] = (ilfo, ilvl)
        return given[istd]

    for istd in own:
        of(istd, 0)
    return {istd: found for istd, found in given.items() if found != (None, None)}


_NUMBER_TEXT = {code: f"\x00{code + 1}" if code < 9 else " " for code in (*range(0x20), 0x7F)}


def _list_level(table: bytes, at: int, end: int) -> tuple[ListLevel, int] | None:
    """The level (LVL) at `at` of the table stream and the place after it, or None when it runs past `end`: its LVLF,
    the properties of its paragraph and of its number, and its number text, in which a character below 9 stands for
    the number of that level."""
    if at + _LVLF_SIZE > end:
        return None
    start, nfc, flags = struct.unpack_from("<iBB", table, at)
    chpx, papx, restart = table[at + 24], table[at + 25], table[at + 26]
    at += _LVLF_SIZE + papx + chpx
    if at + 2 > end:
        return None
    size = struct.unpack_from("<H", table, at)[0]
    at += 2
    if at + size * 2 > end:
        return None
    written = table[at:at + min(size, _NUMBER_TEXT_MAX) * 2].decode("utf-16-le", "replace")
    # a level is one character, so a digit typed after it is text ('%1' and '0' were level 10, and no number); another
    # control character would break the line of the item or be read as a mark of its text
    text = _whole(written).translate(_NUMBER_TEXT)
    level = ListLevel(_NUMBER_FORMATS.get(nfc, "decimal"), text, start if 0 <= start <= 0x7FFFFFFF else 1, bool(flags & 0x04),
                      restart if flags & 0x08 else None)
    return level, at + size * 2


def _lists(table: bytes, plf_lst: tuple[int, int], plf_lfo: tuple[int, int]) -> list[DocList | None]:
    """The lists of the document in the order paragraphs name them (ilfo, from 1): each an LFO that names a definition
    of PlfLst (an LSTF of one level or nine, the levels after all the LSTFs) and replaces the start or the whole of
    some of its levels. None for one whose definition is not found."""
    at, length = plf_lst
    end = at + length
    definitions: dict[int, tuple[ListLevel, ...]] = {}
    if length >= 2 and end <= len(table):
        count = struct.unpack_from("<H", table, at)[0]
        if count > min(_LISTS_MAX, (length - 2) // _LSTF_SIZE):
            return []  # (a part of them would be read with the levels of others)
        place = at + 2 + count * _LSTF_SIZE
        for index in range(count):
            lsid, simple = struct.unpack_from("<i", table, at + 2 + index * _LSTF_SIZE)[0], table[at + 2 + index * _LSTF_SIZE + 26] & 1
            levels = []
            for _ in range(1 if simple else _LIST_LEVELS):
                # the levels stand after the table, where its length does not reach: up to the end of the stream
                read = _list_level(table, place, len(table))
                if read is None:
                    break
                levels.append(read[0])
                place = read[1]
            else:
                definitions.setdefault(lsid, tuple(levels))
                continue
            break
    at, length = plf_lfo
    end = at + length
    if length < 4 or end > len(table) or not definitions:
        return []
    count = struct.unpack_from("<I", table, at)[0]
    if count > min(_LISTS_MAX, (length - 4) // _LFO_SIZE):
        return []
    named = [(struct.unpack_from("<i", table, at + 4 + index * _LFO_SIZE)[0], table[at + 4 + index * _LFO_SIZE + 12])
             for index in range(count)]
    place = at + 4 + count * _LFO_SIZE
    lists: list[DocList | None] = []
    for lsid, replaced in named:
        levels = list(definitions.get(lsid, ()))
        starts: dict[int, int] = {}
        place += 4  # the LFOData of the list: a CP, then what it replaces of its levels
        if replaced > _LIST_LEVELS:
            place = len(table)  # what comes after cannot be found: the lists from here on are their definitions
        for _ in range(replaced):
            if place + 8 > len(table):
                place = len(table)
                break
            start, flags = struct.unpack_from("<iI", table, place)
            place += 8
            ilvl = flags & 0xF
            if flags & 0x20:  # the whole level
                read = _list_level(table, place, len(table))
                if read is None:
                    place = len(table)
                    break
                place = read[1]
                if ilvl < len(levels):
                    # the start of the level it writes counts only when the list says it starts again (fStartAt)
                    if flags & 0x10:
                        levels[ilvl] = read[0]
                        starts[ilvl] = read[0].start
                    else:
                        levels[ilvl] = replace(read[0], start=levels[ilvl].start)
            elif flags & 0x10 and 0 <= start <= 0x7FFFFFFF and ilvl < _LIST_LEVELS:
                starts[ilvl] = start
        lists.append(DocList(lsid, tuple(levels), tuple(sorted(starts.items()))) if levels else None)
    return lists


def _font_names(table: bytes, sttb: tuple[int, int]) -> list[str]:
    """The names of the fonts of the document in the order runs name them (SttbfFfn: each an FFN, its name in UTF-16
    after 39 bytes and up to a NUL)."""
    at, length = sttb
    end = at + length
    if length < 4 or end > len(table) or table[at:at + 2] == b"\xff\xff":  # (0xFFFF: a table of another shape, never seen)
        return []
    names = []
    place = at + 4
    for _ in range(min(struct.unpack_from("<H", table, at)[0], _FONTS_MAX)):
        if place >= end:
            break
        size = table[place]
        name = table[place + 40:min(place + 1 + size, end)]
        names.append(name[:len(name) // 2 * 2].decode("utf-16-le", "replace").partition("\x00")[0])
        place += 1 + size
    return names


def _with_symbols(characters: str, offsets: list[int], runs: list[tuple[int, int, list[tuple[int, int]]]], table: bytes,
                  sttb: tuple[int, int]) -> str:
    """The text with its symbols: a character a run gives a font and a number in it (sprmCSymbol; Insert > Symbol) stands
    in the text as `(`, and is the character of that number in that font (`_symbols.symbol_character`, as a DOCX
    w:sym). One it names no character for is a mark that is not written. `question(s intent` was `question’s intent`,
    `120(F` was `120°F`, and every box of a form a `(`
    (Pinned by: test_legacy_native.py::TestSymbols)."""
    place = characters.find(_SYMBOL_PLACE)
    if place < 0 or not runs:
        return characters
    # Each `(` of the text is looked up in the runs, which are in the order of the stream: what is kept is no more than
    # the text holds. Every byte of every run of symbols written down was 3.5 GB for streams of 2 MB
    # (Pinned by: test_legacy_native.py::TestSymbols::test_runs_of_symbols_over_no_text_take_no_memory)
    glyphs: dict[int, str] = {}  # the font and the number of a symbol → its character
    names: list[str] | None = None
    shown: list[str] = []
    done = 0
    while 0 <= place < len(offsets):
        offset = offsets[place]
        index = bisect_right(runs, offset, key=_run_start) - 1
        if index >= 0 and offset < runs[index][1]:
            for sprm, operand in runs[index][2]:
                if sprm == _SPRM_SYMBOL:
                    glyph = glyphs.get(operand)
                    if glyph is None:
                        if names is None:
                            names = _font_names(table, sttb)
                        font = operand & 0xFFFF
                        glyph = symbol_character(names[font] if font < len(names) else "", operand >> 16)
                        # (one character of the text for each: the places of the characters are those of the stream)
                        glyph = glyphs[operand] = glyph if len(glyph) == 1 and glyph.isprintable() else "\x01"
                    shown += (characters[done:place], glyph)
                    done = place + 1
                    break
        place = characters.find(_SYMBOL_PLACE, place + 1)
    return "".join(shown) + characters[done:] if shown else characters


def _run_start(run: tuple) -> int:
    return run[0]


def _character_runs(word: bytes, table: bytes, plcf: tuple[int, int],
                    pictures: list[tuple[int, int, int]] | None = None) -> list[tuple[int, int, list[tuple[int, int]]]]:
    """(stream offset start, end, sprms read) of the character runs of the CHPX FKP pages that hold one, in order. With
    `pictures`, the runs that name a picture are added to it: (start, end, offset of the picture in the Data stream)."""
    at, length = plcf
    if length < 12 or at + length > len(table):
        return []
    count = min((length - 4) // 8, _PAGES_MAX)
    runs = []
    read: set[int] = set()
    for page in struct.unpack_from(f"<{count}I", table, at + (count + 1) * 4):
        base = (page & 0x3FFFFF) * 512
        # A page is read once, whatever the bin table says: the runs are then no more than the stream holds. One page
        # of a hundred runs named 100,000 times took 3 GB
        # (Pinned by: test_legacy_native.py::TestHostileCharacterProperties::test_a_page_named_many_times_is_read_once)
        if base + 512 > len(word) or base in read:
            continue
        read.add(base)
        fkp = word[base:base + 512]
        crun = fkp[511]
        if crun == 0 or (crun + 1) * 4 + crun > 511:
            continue
        fcs = struct.unpack_from(f"<{crun + 1}I", fkp, 0)
        for run in range(crun):
            offset = fkp[(crun + 1) * 4 + run] * 2
            if offset == 0:
                continue
            of_pictures: dict[int, int] | None = {} if pictures is not None else None
            sprms = _character_sprms(fkp, offset + 1, min(offset + 1 + fkp[offset], 511), of_pictures)
            # (with sprmCFData the place is that of the data of a form field)
            if of_pictures and SPRM_PICTURE_PLACE in of_pictures and not of_pictures.get(SPRM_FORM_DATA):
                pictures.append((fcs[run], fcs[run + 1], of_pictures[SPRM_PICTURE_PLACE]))
            if sprms:
                runs.append((fcs[run], fcs[run + 1], sprms))
    runs.sort(key=lambda run: run[0])
    if pictures:
        pictures.sort()
    return runs


class _Looks:
    """How each character of the text is written, as DOCX reads it (docs/decisions/inline-formatting.md): by what its
    own run sets — bold, italic, strike-through, a script — and by the character styles Strong and Emphasis. What the
    style of its paragraph or another character style gives is how the text is styled, not a stress in it; the styles
    are read all the same, a run saying of each property only whether it differs from them
    (Pinned by: test_legacy_native.py::TestCharacterFormatting)."""

    def __init__(self, runs: list[tuple[int, int, list[tuple[int, int]]]], styles: dict[int, int], stressed: frozenset[int],
                 hidden: int, paragraphs: list[tuple[int, int, _Properties]]) -> None:
        self._paragraphs = paragraphs
        self._paragraph_starts = [run[0] for run in paragraphs]
        self._runs = runs
        self._starts = [run[0] for run in runs]
        self._styles = styles
        self._stressed = stressed
        self._kept = ~hidden
        self._seen: dict[tuple[int, int], int] = {}  # (run, paragraph style) → look
        self._shown_looks: dict[tuple[int, int], int] = {}  # (run, paragraph style) → the look shown, styles too (`wholly_bold`)
        # whether any run says that its text is hidden or deleted: in few documents, and only they are asked of each mark
        self.some_gone = any(_TOGGLES.get(sprm, 0) & _GONE for run in runs for sprm, _ in run[2])

    def style_at(self, offset: int) -> int:
        """The style of the paragraph that holds the character at `offset`; 0, the style of body text, when none does."""
        properties = _run_at(self._paragraphs, self._paragraph_starts, offset)
        return properties.istd if properties is not None else 0

    def _look(self, index: int, istd: int) -> int:
        sprms = self._runs[index][2]
        style = self._styles.get(istd, 0)
        named = next((operand for sprm, operand in sprms if sprm == _SPRM_CHARACTER_STYLE), None)
        under = style | self._styles.get(named, 0) if named is not None else style
        own = 0  # what the run itself sets: 0x80 leaves a property as the style has it
        for sprm, operand in sprms:
            if sprm == _SPRM_ISS:
                own |= _SUPER | _SUB
            elif operand != 0x80:
                own |= _TOGGLES.get(sprm, 0)
            else:
                own &= ~_TOGGLES.get(sprm, 0)
        look = _looked(sprms, under) & own
        if named in self._stressed:
            look |= self._styles.get(named, 0) & ~own & (_BOLD | _ITALIC)
        return look & self._kept  # (with `_GONE`, which `own` holds only when the run itself says so)

    def wholly_bold(self, characters: str, offsets: list[int], first: int, end: int, istd: int) -> bool:
        """Whether every character of `characters[first:end]` that is shown, white space and field instructions left
        out, is bold: as its run sets it or its paragraph or character style gives it (`_look_headings`). Unlike
        `of`, which marks a stress, the styles count here, and whether bold is marked at all (`emphasis`) does not."""
        runs, starts, style, shown_looks = self._runs, self._starts, self._styles.get(istd, 0), self._shown_looks
        start = stop = -1
        look = style
        shown = False
        fields: list[bool] = []  # of each open field, whether its instruction is being read: up to its separator (0x14)
        for place in range(first, min(end, len(offsets))):
            char = characters[place]
            if char in "\x13\x14\x15":
                if char == "\x13":
                    fields.append(True)
                elif fields and char == "\x15":
                    fields.pop()
                elif fields:
                    fields[-1] = False
                continue
            if char.isspace() or char < " " or True in fields:  # (a note mark, a picture, a cell mark: no text)
                continue
            offset = offsets[place]
            if not start <= offset < stop:
                index = bisect_right(starts, offset) - 1
                if index >= 0 and runs[index][0] <= offset < runs[index][1]:
                    start, stop = runs[index][0], runs[index][1]
                    look = shown_looks.get((index, istd), -1)
                    if look < 0:
                        sprms = runs[index][2]
                        named = next((operand for sprm, operand in sprms if sprm == _SPRM_CHARACTER_STYLE), None)
                        look = shown_looks[index, istd] = _looked(sprms, style | self._styles.get(named, 0) if named is not None else style)
                else:  # up to the next run that holds properties
                    start, stop, look = offset, (starts[index + 1] if index + 1 < len(starts) else 1 << 62), style
            if look & _GONE:
                continue
            if not look & _BOLD:
                return False
            shown = True
        return shown

    def gone_at(self, offset: int, istd: int) -> int:
        """Whether the character at `offset`, in a paragraph of the style `istd`, is hidden (`_VANISHED`) or deleted
        (`_DELETED`) text; 0 when it is neither."""
        index = bisect_right(self._starts, offset) - 1
        if index < 0 or not self._runs[index][0] <= offset < self._runs[index][1]:
            return 0
        look = self._seen.get((index, istd), -1)
        if look < 0:
            look = self._seen[index, istd] = self._look(index, istd)
        return look & _GONE

    def of(self, offsets: list[int], first: int, end: int, istd: int) -> list[int] | None:
        """The look of each character at `offsets[first:end]` in a paragraph of the style `istd`; None when every one
        is plain."""
        runs, starts, seen = self._runs, self._starts, self._seen
        end = min(end, len(offsets))
        if not runs or first >= end:
            return None
        # A paragraph of one piece, its offsets rising: plain when no run with properties reaches into it. Most
        # paragraphs are, and are not walked a character at a time
        # (one piece: its characters one or two bytes each, side by side. A paragraph with a piece of a file saved fast
        # in its middle does not span what its characters need, and is walked)
        low, high = offsets[first], offsets[end - 1]
        if high - low in (end - first - 1, 2 * (end - first - 1)):
            after = bisect_right(starts, low)
            if (after == len(starts) or starts[after] > high) and (after == 0 or runs[after - 1][1] <= low):
                return None
        looks = []
        start = stop = -1
        look = 0
        marked = False
        for offset in offsets[first:end]:
            if not start <= offset < stop:
                index = bisect_right(starts, offset) - 1
                if index >= 0 and runs[index][0] <= offset < runs[index][1]:
                    start, stop = runs[index][0], runs[index][1]
                    look = seen.get((index, istd), -1)
                    if look < 0:
                        look = seen[index, istd] = self._look(index, istd)
                    marked = marked or look != 0
                else:
                    # up to the next run that holds properties
                    start, stop = offset, (starts[index + 1] if index + 1 < len(starts) else 1 << 62)
                    look = 0
            looks.append(look)
        return looks if marked else None


def _run_at(runs: list[tuple[int, int, _Properties]], starts: list[int], offset: int) -> _Properties | None:
    index = bisect_right(starts, offset) - 1
    if index >= 0 and runs[index][0] <= offset < runs[index][1]:
        return runs[index][2]
    return None


# The bytes 0x80-0x9F of an 8-bit piece in Windows-1252; the five it leaves undefined stay themselves ([MS-DOC])
_CP1252 = {byte: bytes([byte]).decode("cp1252") for byte in range(0x80, 0xA0) if byte not in (0x81, 0x8D, 0x8F, 0x90, 0x9D)}


# the longest text of a heading, as `legacy.extract_doc_natively` writes one (`docx._HEADING_MAX_CHARS`; not imported: a
# module of other formats is not loaded for one number)
HEADING_MAX_CHARS = 120
_SCRIPT_MARKS = dict.fromkeys(range(0x02, 0x07))  # (the temporary marks of strikes and scripts: `_TitleLooks`)
_PARAGRAPH_END = re.compile("[\r\x07]")
_FIELD_MARK = re.compile("[\x13\x14\x15\r\x07]")
_SURROGATE = re.compile("[\ud800-\udfff]")


def _whole(text: str) -> str:
    """The text with the surrogate pairs of UTF-16 pieces joined into their characters; a lone half is replaced."""
    if _SURROGATE.search(text) is None:
        return text
    return text.encode("utf-16-le", "surrogatepass").decode("utf-16-le", "replace")


# Characters of the text that are marks, not text: a picture, a drawn object, a footnote or comment reference; and the
# control characters that are the temporary marks of links, emphasis, strike-through and scripts (`_inline`), which the
# text of a document must not forge
_MARKS = (dict.fromkeys(map(ord, "\x01\x02\x03\x04\x05\x06\x08\x1f\x0f\x10\x11\x12\x13\x14\x15\x16\x17\x18"), None)
          | {0x0B: "\n", 0x0C: "\n", 0x0E: "\n", 0x1E: "-"})


_ANY_MARK = re.compile("[" + "".join(f"\\x{code:02x}" for code in sorted(_MARKS)) + "]")


def _without_marks(text: str) -> str:
    """The text without the characters that are marks (`_MARKS`). Few paragraphs hold one, and looking for one first is
    a tenth of the time of translating every character."""
    return text.translate(_MARKS) if _ANY_MARK.search(text) else text


# Paragraphs an open field's instruction may run over at most: past them the field is taken for one that never closes,
# and what follows is shown (a damaged field would otherwise hide the rest of the document)
_INSTRUCTION_PARAGRAPHS = 3
# Characters of a field's instruction kept to look for the address of a link
_INSTRUCTION_MAX = 4096


def _shown_text(text: "str | list[str]", stack: list[bool] | None = None, looks: list[int] | None = None,  # noqa: C901
                links: bool = True) -> str:
    """The text as shown: a field (0x13 instruction 0x14 result 0x15) by its result, nested fields alike; a field with no
    result shows nothing; marks of pictures and references dropped. `stack` (whether each open field's result has
    begun) carries a field over a paragraph mark: an instruction that runs into the next paragraph hides it there too.

    The result of a HYPERLINK field that opens and closes in this text, outside any other field, is set between the
    temporary marks of a link with the address its instruction names (`_inline.field_link`, `resolve_inline`); the
    result of one that runs over a paragraph mark is text, and so is one whose instruction is longer than
    `_INSTRUCTION_MAX`, whose address has a space in its host, or that shows nothing to read."""
    if stack is None:
        stack = []
    if "\x13" not in text and not stack and looks is None:
        return _whole(_without_marks("".join(text)))
    if _SURROGATE.search("".join(text)):
        # the two halves of a character are written alike: a mark between them would leave neither a character
        looks = list(looks)
        for place, char in enumerate(text):
            if place and "\udc00" <= char <= "\udfff":
                looks[place] = looks[place - 1]
    if "\x13" not in text and not stack:
        # no field: the stretches of one look, found without walking the characters one at a time
        pieces, at = [], 0
        for look, same in groupby(looks):
            size = len(tuple(same))
            pieces.append(_written(_without_marks("".join(text[at:at + size])), look))
            at += size
        return _whole("".join(pieces))
    shown: list[str] = []  # stretches of text between their marks (`_written`), and the marks of links between them
    run: list[str] = []
    written = 0  # the look of the characters of `run`
    instruction: list[str] | None = None  # of the field opened in this text outside any other, while it is read
    link: tuple[int, str] | None = None  # the place in `shown` where its result begins, and its address
    whole = True  # the instruction is all there, not cut at `_INSTRUCTION_MAX`

    def cut() -> None:
        if run:
            shown.append(_written(_without_marks("".join(run)), written))
            run.clear()

    for place, char in enumerate(text):
        if char == "\x13":
            if not stack:
                instruction, link, whole = [], None, True
            else:
                instruction = None  # a field inside the instruction: the address is not what is written there
            stack.append(False)
        elif char == "\x14":
            if stack:
                stack[-1] = True
                if len(stack) == 1 and instruction is not None:
                    # an instruction that was cut names half an address, or none
                    url = _address(field_link("".join(instruction))) if whole and links else None
                    if url is not None:
                        cut()
                        link = (len(shown), url)
                instruction = None
        elif char == "\x15":
            if stack:
                stack.pop()
                if not stack and link is not None:
                    cut()
                    # The link holds the result without the white space and line breaks at its ends, and a result
                    # with nothing to read (a picture, a mark) is no link: the mark of the link kept a paragraph of
                    # nothing from being empty, and a line break inside it from being the end of the paragraph
                    result = "".join(shown[link[0]:])
                    core = result.strip()
                    del shown[link[0]:]
                    if any(unicodedata.category(one)[0] not in "CZ" for one in core):
                        start = result.index(core)
                        shown += [result[:start], LINK_OPEN, core, link_close(link[1]), result[start + len(core):]]
                    else:
                        shown.append(result)
                if not stack:
                    link = None
        elif not stack or all(stack):
            if looks is not None and looks[place] != written:
                cut()
                written = looks[place]
            run.append(char)
        elif instruction is not None:
            if len(instruction) < _INSTRUCTION_MAX:
                instruction.append(char)
            else:
                whole = False
    cut()
    return _whole("".join(shown))


def _written(text: str, look: int) -> str:
    """`text` between the temporary marks of its look, as the other formats set them (`_docx_runs`): the script inside,
    then the strike-through, then bold and italic. Text that is hidden or deleted is not written, as DOCX leaves
    out a run with w:vanish and a w:del (Pinned by: test_legacy_native.py::TestHiddenAndDeletedText)."""
    if not look:
        return text
    if look & _GONE:
        return ""
    if look & (_SUPER | _SUB):
        text = mark_script(text, SUPERSCRIPT if look & _SUPER else SUBSCRIPT)
    if look & _STRUCK:
        text = mark_strike(text)
    return mark_emphasis(text, bool(look & _BOLD), bool(look & _ITALIC))


def _address(url: str | None) -> str | None:
    """The address of a link, or None for one whose host holds a space ('http:// www.nps.gov/volunteer' typed into the
    field: written with the space encoded it leads nowhere)."""
    if url is None:
        return None
    host = url.partition("://")[2].partition("/")[0] if "://" in url else url
    return None if "%20" in host else url


def _shown_paragraphs(parts: list[str], links: bool = True, looks: "_Looks | None" = None,
                      offsets: list[int] | None = None) -> list[str]:
    """The shown text of each paragraph of a story, a field carried over its paragraph marks as in the main document."""
    fields: list[bool] = []
    shown, hidden = [], 0
    at = 0  # the place of the paragraph in `offsets`: its characters and the mark that ends it
    for part in parts:
        written = None
        if looks is not None and offsets is not None and part and at + len(part) <= len(offsets):
            # the runs of a character say how it differs from its paragraph's style: the style is read first
            written = looks.of(offsets, at, at + len(part), looks.style_at(offsets[at + len(part) - 1]))
        at += len(part) + 1
        shown.append(_shown_text(part, fields, written, links).strip())
        hidden = hidden + 1 if fields and not all(fields) else 0
        if hidden > _INSTRUCTION_PARAGRAPHS:
            fields.clear()
            hidden = 0
    return shown


class _OpenTable:
    """A table being read: its rows so far, the cells of the row being read and the parts of the cell being read."""

    __slots__ = ("rows", "defined", "row", "cell", "nested")

    def __init__(self) -> None:
        self.nested = False
        self.rows: list[list[str | tuple[str | DocTable, ...]]] = []
        self.defined: list[RowCells | None] = []
        self.row: list[str | tuple[str | DocTable, ...]] = []
        self.cell: list[str | DocTable] = []

    def end_cell(self, *, whole: bool = False) -> None:
        """The parts read are a cell of the row: its text, or its paragraphs and tables when a table stands in it."""
        parts, self.cell = self.cell, []
        if all(isinstance(part, str) for part in parts):
            self.row.append("\n".join(part for part in parts if part or whole))
        else:
            self.row.append(tuple(part for part in parts if part))
            self.nested = True

    def end_row(self, cells: RowCells | None = None) -> None:
        self.rows.append(self.row)
        self.defined.append(cells if cells is not None and len(cells.merges) == len(self.row) else None)
        self.row = []

    def ended(self) -> "DocTable | None":
        """The table, once nothing more of it comes: what was read of a row without its mark is a row."""
        if self.cell:
            self.end_cell()
        if self.row:
            self.end_row()
        return DocTable(self.rows, self.defined, self.nested) if self.rows else None


def doc_blocks(paragraphs: list[Paragraph]) -> list[tuple[int, str] | DocTable]:
    """The blocks of the document in order: a paragraph as (heading level, 0 for none, text), or a table.
    A cell holds the paragraphs up to its cell mark; a row ends at the mark of the row (TTP), whose own paragraph is no
    cell. A table inside a cell is read the same way from the paragraphs that say they are deeper (sprmPItap) — its
    cells end at the paragraphs marked so (sprmPFInnerTableCell), its rows at those marked as their marks
    (sprmPFInnerTtp) — and is a part of the cell it stands in
    (Pinned by: test_legacy_native.py::TestTablesInCells)."""
    blocks: list[tuple[int, str] | DocTable] = []
    open_tables: list[_OpenTable] = []  # the table being read, and those inside a cell of the one before
    parts_left = _INNER_TABLE_PARTS_MAX  # (`_INNER_TABLE_PARTS_MAX`)

    def written(paragraph: Paragraph) -> str:
        # the mark of a list item stands before its text; a paragraph of nothing has none
        text = paragraph.text.strip()
        return paragraph.mark + text if text and paragraph.mark else text

    def in_cell(paragraph: Paragraph) -> str:
        return " ".join(part for part in (written(paragraph), paragraph.shown_pictures) if part)

    def end_tables(depth: int) -> None:
        """End the tables deeper than `depth`: each is a part of the cell it stands in, the outermost a block."""
        while len(open_tables) > depth:
            table = open_tables.pop().ended()
            if table is not None:
                (open_tables[-1].cell if open_tables else blocks).append(table)

    for paragraph in paragraphs:
        if paragraph.in_table:
            depth, inner = paragraph.depth, paragraph.inner
            if depth > 1 and parts_left <= 0:
                depth, inner = 1, 0  # (no more tables inside cells: a line of the cell of the outer table)
            elif depth > _TABLE_DEPTH_MAX:
                depth, inner = max(len(open_tables), 1), 0  # (too deep: a paragraph of the cell around it)
            end_tables(depth)
            while len(open_tables) < depth:
                parts_left -= bool(open_tables)
                open_tables.append(_OpenTable())
            table = open_tables[-1]
            if depth > 1:
                # (what the mark of a row holds, which is nothing in a real document, is a cell of its own)
                table.cell.append(in_cell(paragraph)) if inner != INNER_ROW or paragraph.text.strip() else None
                if inner:
                    parts_left -= 1
                    if table.cell:
                        table.end_cell()
                    if inner == INNER_ROW and table.row:
                        table.end_row(paragraph.cells)
            elif paragraph.row_end:
                if table.cell:
                    table.end_cell(whole=True)
                if table.row:
                    table.end_row(paragraph.cells)
            else:
                table.cell.append(in_cell(paragraph))
                if paragraph.cell_end:
                    table.end_cell()
            continue
        end_tables(0)
        text = written(paragraph)
        if text:
            blocks.append((min(paragraph.level, 6), text))
        if paragraph.shown_pictures:
            blocks.append((0, paragraph.shown_pictures))
    end_tables(0)
    return blocks
