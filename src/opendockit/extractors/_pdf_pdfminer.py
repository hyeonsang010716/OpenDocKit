"""What is replaced in pdfminer and pdfplumber so that a hostile or damaged PDF stays within the limits and an odd font
still gives its text: reference loops, the budget for inflated streams, the count of drawn objects, the size of font
tables, overprinted copies, symbol fonts, fill opacity, Type 3 fonts and embedded CMaps.

Importing this module replaces functions of pdfminer for the whole process.
"""

from collections import Counter, deque
from collections.abc import Callable, Iterable, Iterator
import contextlib
from contextvars import ContextVar
from dataclasses import dataclass, field
from functools import lru_cache
import gzip
from io import BytesIO
from itertools import count, islice
import json
import math
import os
import re
from statistics import median
import struct
import sys
import unicodedata
import zlib

from pdfminer import ascii85 as pdfminer_ascii85
from pdfminer import layout as pdfminer_layout
from pdfminer import pdffont, pdftypes
from pdfminer.ascii85 import asciihexdecode
from pdfminer.cmapdb import CMap, CMapDB, CMapParser, FileUnicodeMap, IdentityCMap
from pdfminer.encodingdb import EncodingDB, name2unicode
from pdfminer.glyphlist import glyphname2unicode
from pdfminer.layout import (
    LTChar,
    LTFigure,
    LTLayoutContainer,
    LTLine,
    LTPage,
    LTRect,
    LTTextBoxHorizontal,
    LTTextBoxVertical,
    LTTextGroup,
    LTTextLineHorizontal,
)
from pdfminer.pdfcolor import PREDEFINED_COLORSPACE
from pdfminer.pdfdevice import PDFTextDevice
from pdfminer.pdfinterp import LITERAL_FORM, LITERAL_IMAGE, PDFContentParser, PDFGraphicState, PDFPageInterpreter
from pdfminer.pdftypes import (
    LITERALS_ASCII85_DECODE,
    LITERALS_ASCIIHEX_DECODE,
    LITERALS_FLATE_DECODE,
    PDFObjRef,
    PDFStream,
    list_value,
    resolve1,
)
from pdfminer.psparser import LIT, PSLiteral, literal_name
from pdfminer.utils import MATRIX_IDENTITY, Plane, choplist, decode_text, get_bound, mult_matrix
from pdfplumber.page import PDFPageAggregatorWithMarkedContent
from pdfplumber.utils import geometry as pdfplumber_geometry

from opendockit._compat import sum, sum_as_from_3_12
from opendockit.exceptions import DocumentTooLargeError
from opendockit.extractors import _pdf_rewrites  # installs the faster equals of three library functions
from opendockit.extractors._pdf_bidi import _RIGHT_TO_LEFT, _is_mark
from opendockit.extractors._pdf_cambria import _characters_of_cambria, _said_again
from opendockit.extractors._pdf_drawn_glyphs import draw_glyph, drawn_glyph
from opendockit.extractors._pdf_formula_fonts import (
    _LARGE,
    _NAMES_OF_SIGNS,
    _SIGNS,
    _STRUCK,
    _both_as_one,
    _formula_font,
    _is_numbered_by_tex,
    _sign_by_number,
)
from opendockit.extractors._pdf_model import _ARTIFACT, _SYMBOL_BULLETS, _is_white
from opendockit.extractors._pdf_symbol_fonts import read_as_signs
from opendockit.extractors._symbols import symbol_glyph


# all_texts: also groups the characters inside a Form XObject (LTFigure) into text boxes. Some generators put the whole body in an XObject.
_LAPARAMS = {"line_overlap": 0.5, "char_margin": 2.0, "line_margin": 0.5, "word_margin": 0.1,
             "boxes_flow": 0.5, "all_texts": True}
_FIRST_SEEN = count()


def _first_seen_order(obj: object) -> int:
    """Number used instead of id() inside pdfminer.layout: the order in which an object was first seen (stored on the object, never reused).

    Deliberate: pdfminer's text-box grouping (LTLayoutContainer.group_textboxes) decides which of two equally distant pairs to group
    first by the ids in the heap element (distance, id(box), id(box), …), so for 13 of 30 table-heavy public paper PDFs the reading
    order and character count differed from run to run even within one process (the character-limit verdict wavered too). In that
    module id is used only for this tie-break and only has to be unique per object. First-seen order is the order of the text-box
    list, so it is deterministic, and the result is one of the orders that could already come out before. The function is not copied
    and changed so that later pdfminer fixes are not overwritten (Pinned by: test_pdf.py::TestDeterministicLayout).
    """
    attributes = getattr(obj, "__dict__", None)
    if attributes is None:
        return id(obj)  # text boxes and groups all have a __dict__
    order = attributes.get("_opendockit_order")
    if order is None:
        order = attributes["_opendockit_order"] = next(_FIRST_SEEN)
    return order


pdfminer_layout.id = _first_seen_order  # a module-global name, so only that module's id() changes (the builtin id is untouched)
# pdfplumber averages the places of the rules it snaps together with the built-in sum (`utils.geometry.snap_objects`), which
# from Python 3.12 adds floats with a compensation: on 3.11 a rule could be put a hair apart and a table read otherwise, in 5
# of 7,794 real documents, all PDFs. There that module's sum is the sum of 3.12 (`_compat`), a module-global name as `id`
# above, so any user of pdfplumber in the process gets it too; from 3.12 nothing is put in place
# (Pinned by: test_compat.py::TestSum::test_pdfplumber_snaps_rules_to_the_average_of_3_12).
if sys.version_info < (3, 12):
    pdfplumber_geometry.sum = sum_as_from_3_12
_resolve_one_step = PDFObjRef.resolve


def _resolve_without_cycles(reference: PDFObjRef, default: object = None) -> object:
    """Resolver used instead of `PDFObjRef.resolve`: follows a chain of indirect objects that hold only a reference to its end, and
    returns `default` when the chain loops back (same as a missing object).

    Deliberate: pdfminer's `resolve1` and `resolve_all` repeat `resolve` until the value is no longer a reference, so with an object
    that points to itself (or two that point to each other) such as `7 0 obj 7 0 R endobj`, wherever it sat — document info, form
    annotations, page resources — the conversion never finished (both our own resolving and the page reading of pdfminer and
    pdfplumber). All resolving goes through this method, so it is stopped in this one place. An ordinary reference without a chain is
    the same single `getobj` as before, and a chain ends at the same object too — only looping chains change
    (Pinned by: test_pdf.py::TestSelfReferencingObjects).
    """
    target = _resolve_one_step(reference, default)
    if not isinstance(target, PDFObjRef):
        return target  # almost every reference ends here
    seen = {reference.objid}

    while isinstance(target, PDFObjRef):
        if target.objid in seen:
            return default
        seen.add(target.objid)
        target = _resolve_one_step(target, default)
    return target


PDFObjRef.resolve = _resolve_without_cycles  # a class attribute, so it applies to every PDFObjRef resolution in this process
_TOO_LARGE = "The document becomes too large when decompressed."  # same wording as the ZIP/HWP decompression bomb
_INFLATE_CHUNK = 1 << 20  # amount inflated at a time when measuring size (only this much is held in memory)


# Work pdfminer's grouping of text lines into text boxes (`group_textlines`) may do on one layout: the objects in the plane cells
# it looks through to find each line's neighbours (`Plane.find`) plus the lines it gathers to merge their boxes (`uniq`), counted
# by `_find_counted` and `_uniq_counted`. The page's own layout may spend this on its own and the Form XObjects drawn on the page
# share another such allowance (reset per page read), as for text-box grouping. Lines within the line margin of each other all
# find each other and every line re-adds the whole box it joins: characters drawn alternately at two places, rising 0.1pt every
# two characters, took 4.3 seconds at 2,000 characters (5.4KB), 15.8 seconds at 4,000 and 62.5 seconds at 8,000, inside one page
# and with no warning (boxes_flow None does not avoid it, and the result is few boxes). Over the 566 PDFs of the review corpus the
# largest layout does 3.5 million (0.1 seconds), p99 27,000; 20 million costs about 0.5 seconds. Pinned by:
# test_audit_pdf_text.py::TestTooMuchLineGrouping.
_LINE_GROUPING_WORK = 20_000_000
# Code points the `cmap` tables of the embedded TrueType fonts of one document may name in all (`_unicode_map_of_the_font`).
_DOCUMENT_CMAP_CODES = 12_000_000


# ASCII85 data is decoded this many characters at a time (a multiple of the five that make four bytes).
_ASCII85_PIECE = 5 * 65_536
_ASCII85_WHITE_SPACE = b" \t\n\r\x0b"  # what the standard library's decoder passes over
_ASCII85_ZEROS = ord("z")  # the abbreviation of four zero bytes: one character where five stand otherwise
_ASCII85_AROUND_A_MARK = b" \t\n\r\x0b\x0c"  # the white space of the library's patterns for the marks of the start and the end


def _ascii85_body(data: bytes) -> bytes:
    """The data without the marks of its start (`<~` or `~`) and its end (`~>` or `~`), as pdfminer's `start_re` and `end_re`
    leave it. Those patterns begin with white space of any length, so a search that fails is tried again from every
    character of a run: 80,000 spaces behind the filter took 12 s. This reads each end once (Pinned by:
    test_pdf_resource_limits.py::TestAscii85InPieces::test_marks_are_taken_off_as_the_patterns_of_the_library_do)."""
    start = data.lstrip(_ASCII85_AROUND_A_MARK)
    if start[:1] == b"<":
        start = start[1:].lstrip(_ASCII85_AROUND_A_MARK)
    if start[:1] == b"~":
        data = start[1:].lstrip(_ASCII85_AROUND_A_MARK)
    end = data.rstrip(_ASCII85_AROUND_A_MARK)
    if end[-1:] == b">":
        end = end[:-1].rstrip(_ASCII85_AROUND_A_MARK)
    if end[-1:] == b"~":
        data = end[:-1].rstrip(_ASCII85_AROUND_A_MARK)
    return data


def ascii85decode(data: bytes) -> bytes:
    """pdfminer's `ascii85decode`, with the data decoded a piece at a time.

    The decoder of the standard library is written in Python and holds some forty bytes for each one it reads: a file of
    10 MB behind the filter took 405 MB to convert and now takes 134 MB, one of 31 MB 1,077 MB and now 250 MB. Five characters
    stand for four bytes, and `z` alone for four zero bytes, so data cut where a five ends decodes to the same bytes piece
    by piece: a piece ends where the characters before it that are not `z` come to a multiple of five. Data the library
    raises on raises in the piece that holds the fault, and data with a `y` (which the library raises on) or no longer
    than a piece is decoded whole as before (Pinned by: test_pdf_resource_limits.py::TestAscii85InPieces)."""
    body = _ascii85_body(data)
    if len(body) <= _ASCII85_PIECE or b"y" in body:
        return pdfminer_ascii85.a85decode(body)
    body = body.translate(None, _ASCII85_WHITE_SPACE)
    pieces, at, length = [], 0, len(body)
    while at < length:
        end = min(at + _ASCII85_PIECE, length)
        if end < length:
            over = (end - at - body.count(b"z", at, end)) % 5   # characters of a five that is cut
            while over:
                end -= 1
                over -= body[end] != _ASCII85_ZEROS
            if end == at:
                return pdfminer_ascii85.a85decode(body)   # fewer than five characters before a `z`: the library raises
        pieces.append(pdfminer_ascii85.a85decode(body[at:end]))
        at = end
    return b"".join(pieces)


pdftypes.ascii85decode = ascii85decode  # `PDFStream.decode` looks the function up in its module


@dataclass(slots=True)
class _InflateBudget:
    """Total bytes one document may inflate to (`max_uncompressed_bytes`, the same limit as ZIP/HWP). Measured streams (`charged`)
    and walked objects (`walked`) are held as id → object (prevents id reuse) so nothing is charged or walked twice. When exceeded,
    `exceeded` is set — noticed even if pdfplumber wraps the exception in `PdfminerException`."""

    remaining: int
    exceeded: bool = False
    charged: dict[int | tuple[int, int | None], object] = field(default_factory=dict)  # id, or (object number, generation)
    walked: dict[int, object] = field(default_factory=dict)
    font_entries: int = 0  # number of entries font ranges (/W, mapping tables) may still expand to (`_bounded_font_ranges`)
    font_ranges_cut: bool = False
    painted: dict[int, tuple[object, int]] = field(default_factory=dict)  # content stream → paint operator count (`_drawn_objects`)
    forms: dict[tuple[int, int], tuple[object, ...]] = field(default_factory=dict)  # form → drawn object count (`_content_objects`)
    cmap_codes: int = _DOCUMENT_CMAP_CODES  # code points the `cmap` tables of embedded TrueType fonts may still name (`_DOCUMENT_CMAP_CODES`)
    undecoded_fonts: bool = False  # met a CID font whose encoding CMap was not found, so no character decodes (`_cmap_or_embedded`)
    ungrouped_layouts: int = 0  # layouts laid out without text-box grouping for having too many text boxes (`_group_few_textboxes`)
    grouping_cost: int = 0  # text-box grouping cost the Form XObjects of the page being read spent (`_PAGE_GROUPING_COST`, reset per page)
    figure_line_work: int = _LINE_GROUPING_WORK  # line-grouping work left to the Form XObjects of the page being read (`_LINE_GROUPING_WORK`)
    line_work: int | None = None  # line-grouping work left to the layout being grouped (None outside `group_textlines`)
    grouping_boxes: bool = False  # a layout is being grouped by its text boxes: what lies between two is looked for (`_BOXES_BETWEEN`)
    line_spent_layout: object = None  # the layout whose line grouping gave up last: its boxes are not grouped (`_group_few_textboxes`)
    unruled_pages: set[int] = field(default_factory=set)  # pages whose ruled tables were not looked for (`_MAX_RULE_CROSSINGS`)
    long_texts: dict[int, tuple[object, bool]] = field(default_factory=dict)  # ToUnicode stream → a code of it stands for a long text
    page_glyphs: int = 0  # glyphs pdfminer has drawn on the page being read (`_MAX_READ_GLYPHS`, reset per page)
    page_kept: int = 0  # those it kept (`_MAX_KEPT_GLYPHS`)
    page_text: int = 0  # characters the kept ones stand for (`_MAX_READ_TEXT`)

    def new_page(self) -> None:
        """Resets the per-page allowances of layout analysis (`_PAGE_GROUPING_COST`, `_LINE_GROUPING_WORK`). Pinned by:
        test_audit_pdf_text.py::TestTooManyTextBoxes::test_the_forms_of_a_page_are_not_charged_for_those_of_the_page_before,
        TestTooMuchLineGrouping::test_the_forms_of_a_page_start_with_a_whole_allowance."""
        self.grouping_cost, self.figure_line_work = 0, _LINE_GROUPING_WORK
        self.page_glyphs = self.page_kept = self.page_text = 0


_INFLATE_BUDGET: ContextVar[_InflateBudget | None] = ContextVar("pdf_inflate_budget", default=None)
_decode_unbounded = PDFStream.decode


def _decode_within_budget(stream: PDFStream) -> None:
    """Decoder used instead of `PDFStream.decode`: during a conversion (`_INFLATE_BUDGET`) it first measures the inflated size by
    inflating a little at a time (`_charge`) and calls pdfminer's decoder unchanged only when within the limit. This guards, in one
    place, even the streams pdfminer decodes on its own such as object streams and cross-reference streams
    (Pinned by: test_pdf_resource_limits.py::TestDecompressedStreamBudget). The function is not copied (same reason as
    `_first_seen_order`)."""
    budget = _INFLATE_BUDGET.get()
    if budget is not None:
        _charge(stream, budget)
    _decode_unbounded(stream)


PDFStream.decode = _decode_within_budget  # outside a conversion (no budget) it behaves as before


def _inline_data_in_linear_time(self: PDFContentParser, pos: int, target: bytes = b"EI") -> tuple[int, bytes]:
    """`PDFContentParser.get_inline_data` with the data gathered in a list and joined once.

    pdfminer adds every piece it reads to the data read so far (`data += …`): a piece per buffer of the stream and two at every
    `E`, so reading an inline image costs its size times its pieces — 5MB of compressed image data (an `E` every 256 bytes) took 8.5
    seconds inside one page, and 20MB would take over two minutes. The steps are pdfminer's, so the data, the position and the
    errors are the same; only the joining is done once. Deliberate exception to not copying pdfminer's functions: the cost is in
    the body of the function, so no wrapper can avoid it (Pinned by: test_pdf_resource_limits.py::TestLargeInlineImages)."""
    self.seek(pos)
    i = 0
    parts = []
    while i <= len(target):
        self.fillbuf()
        if i:
            c = bytes((self.buf[self.charpos],))
            parts.append(c)
            self.charpos += 1
            if (len(target) <= i and c.isspace()) or (i < len(target) and c == bytes((target[i],))):
                i += 1
            else:
                i = 0
        else:
            try:
                j = self.buf.index(target[0], self.charpos)
                parts.append(self.buf[self.charpos:j + 1])
                self.charpos = j + 1
                i = 1
            except ValueError:
                parts.append(self.buf[self.charpos:])
                self.charpos = len(self.buf)
    data = b"".join(parts)[:-(len(target) + 1)]  # strip the last part
    return pos, re.sub(rb"(\x0d\x0a|[\x0d\x0a])$", b"", data)


_inline_data_unbounded = PDFContentParser.get_inline_data
PDFContentParser.get_inline_data = _inline_data_in_linear_time


def _charge(stream: PDFStream, budget: _InflateBudget) -> None:
    """Charges the size the stream's Flate stages will inflate to against the limit. Raises DocumentTooLargeError when exceeded.
    Other filters and broken streams are not measured (pdfminer decodes them as before — ASCII filters shrink the data, image
    filters are not decoded).

    Every Flate stage is charged, not only the first: with `/Filter [/FlateDecode /FlateDecode]` the first stage inflated to a
    few KB and passed, and pdfminer then inflated the second to 200MB under a 10MB limit. A stage that is followed by another
    Flate stage has been measured to fit, so it is decoded by pdfminer's own decoder (predictor included) to get the next stage's
    input; a stream with a single Flate stage is only measured, as before
    (Pinned by: test_audit_pdf_head.py::TestStreamCompressedTwice)."""
    # Keyed by the object's number in the file: the second pdfplumber document (`ungrouped`, pages with very many text pieces)
    # builds new stream objects for the same file objects, and by `id` each stream decoded there was charged a second time (a
    # dense page inflating to 6.4MB was rejected at a 10MB limit). A stream without a number is keyed by `id` as before
    # (Pinned by: test_audit_pdf_head.py::TestStreamReadThroughTheUngroupedDocument).
    key = id(stream) if stream.objid is None else (stream.objid, stream.genno)
    if key in budget.charged or stream.rawdata is None:
        return
    budget.charged[key] = stream
    try:
        data = stream.rawdata
        if stream.decipher:
            data = stream.decipher(stream.objid, stream.genno, data, stream.attrs)
        filters = stream.get_filters()
        for index, (name, params) in enumerate(filters):
            if name in LITERALS_ASCII85_DECODE:
                data = ascii85decode(data)
            elif name in LITERALS_ASCIIHEX_DECODE:
                data = asciihexdecode(data)
            elif name in LITERALS_FLATE_DECODE:
                budget.remaining -= _inflated_size(data, budget.remaining + 1)
                if budget.remaining < 0 or not any(later in LITERALS_FLATE_DECODE for later, _ in filters[index + 1:]):
                    break
                stage = PDFStream({"Filter": name, "DecodeParms": params}, data)
                _decode_unbounded(stage)
                data = stage.data
            else:
                break
    except Exception:  # noqa: BLE001 — a stream that could not be measured is handled by pdfminer's decoder as before
        return

    if budget.remaining < 0:
        budget.exceeded = True
        raise DocumentTooLargeError(_TOO_LARGE)


def _inflated_size(data: bytes, limit: int) -> int:
    """Inflates zlib data `_INFLATE_CHUNK` at a time and only measures the size (stops on reaching `limit`). Returns the size
    inflated up to the broken spot — pdfminer's corrupted-stream decoding (`decompress_corrupted`) inflates that far as well. Stops
    at the zlib end (`eof`) — bytes left after the end (a line break counted in `/Length`) stay in `unconsumed_tail`, and without
    this check they were fed back in forever (Pinned by:
    test_pdf_resource_limits.py::TestStreamWithBytesAfterTheZlibEnd)."""
    inflater, size = zlib.decompressobj(), 0
    try:
        while data and size < limit and not inflater.eof:
            size += len(inflater.decompress(data, _INFLATE_CHUNK))
            data = inflater.unconsumed_tail
    except zlib.error:
        pass
    return size


def _charge_page(page: object, budget: _InflateBudget) -> None:
    """Charges the page's content streams and resources (Form XObjects, fonts, patterns etc., including nested resources) against
    the limit before pdfium or pdfminer decode them.

    pdfium inflates the content streams whole when surveying a page (`_survey_page`), so 1.6GB had already been used before
    anything was handed to pdfminer. Image XObjects and attachments are not measured (deliberate) — they are not decoded to read
    text, and large scanned-image documents would hit the limit. Resource dictionaries are shared by several pages, so they are
    walked only once per document (`walked`).
    """
    pending = [page.page_obj.attrs.get("Contents"), page.page_obj.resources]
    while pending:
        obj = pending.pop()
        try:
            obj = obj.resolve() if isinstance(obj, PDFObjRef) else obj
        except DocumentTooLargeError:
            raise
        except Exception:  # noqa: BLE001 — page reading meets a broken reference itself and handles it
            continue
        if not isinstance(obj, PDFStream | dict | list) or id(obj) in budget.walked:
            continue
        budget.walked[id(obj)] = obj
        if isinstance(obj, PDFStream):
            if _name(obj.attrs.get("Subtype")) == "Image" or _name(obj.attrs.get("Type")) == "EmbeddedFile":
                continue
            _charge(obj, budget)
            obj = obj.attrs
        if isinstance(obj, dict):
            pending.extend(value for key, value in obj.items() if key != "Parent")
        else:
            pending.extend(obj)
    _charge_repeated_contents(page, budget)


def _charge_repeated_contents(page: object, budget: _InflateBudget) -> None:
    """Charges a content stream listed several times in the page's `/Contents` once more for every further listing: pdfium joins
    the page's streams into one before reading them, so it holds such a stream as often as it is listed, as if each listing were a
    stream of its own. Measured once, a 21KB file listing one stream of 20MB 80 times used 3.5GB in 10.5 seconds under a limit of
    500MB (Pinned by: test_pdf_resource_limits.py::TestContentStreamListedManyTimes)."""
    try:
        streams = _content_streams(page)
    except DocumentTooLargeError:
        raise
    except Exception:  # noqa: BLE001 — page reading meets a broken reference itself and handles it
        return
    listed = Counter(id(stream) for stream in streams)
    if len(listed) == len(streams):
        return
    for stream in {id(stream): stream for stream in streams}.values():
        if listed[id(stream)] > 1:
            try:
                size = len(stream.get_data())
            except DocumentTooLargeError:
                raise
            except Exception:  # noqa: BLE001 — a stream that cannot be decoded is met by page reading as before
                continue
            budget.remaining -= size * (listed[id(stream)] - 1)
    if budget.remaining < 0:
        budget.exceeded = True
        raise DocumentTooLargeError(_TOO_LARGE)


# Estimated upper bound on the number of objects a page will draw (`_drawn_objects`). When opening a page pdfium creates one object
# per paint operator and per drawn form (about 2.8KB per form object, about 0.4KB per rectangle), so a 7-level chain in which each
# form draws the next one 10 times (a 3.4KB file, 2.1 million objects) used 5.9GB, and a 253KB file repeating `0 0 1 1 re f` ten
# million times without any form used 3.6GB, merely by opening the page. Content streams are measured only once per document
# (`walked` in `_charge_page`), so the decompression limit cannot stop this (when several pages share one stream it was opened
# again for each page), and the drawn-object limit (`_MAX_PAGE_OBJECTS`) is counted only after pdfium has opened the page. At
# 500,000 objects pdfium needs about 1.4GB to open a page of forms and about 0.2GB for a page of shapes — a paper's figure page with
# 240,000 Form XObjects (480,000 objects) is still read with pdfium's simple extraction as before.
# Known accepted gap: a page with more than 500,000 paint operators (a very dense drawing or map) is not read for text either;
# only a warning is given (Pinned by: test_pdf_resource_limits.py::TestRepeatedFormXObjects, TestManyPaintOperators).
_MAX_DRAWN_OBJECTS = 500_000
# Bytes of content a page may make pdfium read (`_page_drawing`: each content stream as often as `/Contents` lists it, each form's
# content as often as it is drawn). Operators that paint nothing make no object, so a form of a million `q Q` (4.8KB file) drawn n
# times passed the estimate up to n = 500,000; pdfminer took 4.4 seconds at n = 1, 17 at n = 4 and 88 at n = 16, and pdfium reads
# such content at about 60MB a second (256MB: 4.4 seconds). Past this bound nobody opens the page. A page's content stream is rarely
# above a few MB, and a page drawing 128MB is past the drawn-object limit long before (Pinned by:
# test_pdf_resource_limits.py::TestContentThatPaintsNothing).
_MAX_OPENED_CONTENT_BYTES = 128 << 20
# A form chain deeper than this is treated as over the limit without counting how much it multiplies further down. When the deep
# part was counted as one object, pdfminer (no depth limit) spent more than 12 minutes drawing a 10KB file that multiplies below
# level 32. The page survey (`_survey_page`) counts down to this depth as well.
_FORM_NESTING_MAX = 32
# Operators that create a drawn object (text showing, path painting, shading, inline images) and XObject drawing (`/Name Do`).
# The same characters inside strings are counted too, so the estimate is slightly high (fine for an upper-bound check).
_PAINT_OPERATOR = re.compile(rb"(?<![^\s\])>])(?:Tj|TJ|'|\"|[fFSsBb]\*?|sh|BI)(?=[\s\[(/<%]|$)")
_XOBJECT_CALL = re.compile(rb"/([^\s/\[\]()<>{}%]+)\s*Do(?=[\s\[(/<%]|$)")
_NAME_ESCAPE = re.compile(rb"#([0-9A-Fa-f]{2})")
_REPEATED_FORMS_SKIPPED = " were not read because they have too many drawing elements or forms (Form XObject) nested too deeply."


def _drawn_objects(page: object, limit: int, painted: dict[int, tuple[object, int]] | None = None,
                   forms: dict[tuple[int, int], tuple[object, ...]] | None = None) -> int:
    """Estimate of the number of drawn objects that drawing the page will create (`_page_drawing`)."""
    return _page_drawing(page, limit, painted, forms)[0]


def _page_drawing(page: object, limit: int, painted: dict[int, tuple[object, int]] | None = None,
                  forms: dict[tuple[int, int], tuple[object, ...]] | None = None) -> tuple[int, int, int, int]:
    """Estimate of the number of drawn objects that drawing the page will create (forms are multiplied by the number of times they
    are drawn; once over `limit` the value where counting stopped), and the bytes of content read to draw them — each content stream
    as often as `/Contents` lists it, and each form's content as often as it is drawn: all its bytes (`_MAX_OPENED_CONTENT_BYTES`),
    the tokens pdfminer reads from them (`_content_cost`, `_MAX_READ_CONTENT_TOKENS`) and the pieces they add to paths
    (`_path_segments`, `_MAX_READ_PATH_SEGMENTS`).

    Called before pdfium or pdfminer open the page (`_MAX_DRAWN_OBJECTS`). pdfminer decodes the content and form streams anyway
    (the decoded data is cached), so the extra cost is one regex pass. With `painted` handed over from the document (content stream
    id → (stream, paint operator count)) a content stream shared by several pages is counted only once. The count inside a form
    (`forms`) is also taken only once per document — when 300 pages draw a form with 400,000 operators, each page spent 0.2 seconds
    more (Pinned by: test_pdf_resource_limits.py::TestFormSharedByPages). Broken references and streams count as 0 and are left for
    page reading to meet as before.
    """
    painted = {} if painted is None else painted
    forms = {} if forms is None else forms
    try:
        resources = resolve1(page.page_obj.resources)
        streams = _content_streams(page)
        for stream in streams:
            if id(stream) not in painted:
                painted[id(stream)] = (stream, _paint_operators(stream.get_data(), limit))
        paints = sum(painted[id(stream)][1] for stream in streams)
        calls = _page_calls(streams, limit)
        objects, read = _FormWalk(limit, forms).drawn(calls, resources, 0, paints)
        parents = _parent_resources(page.page_obj)
        if parents is not None and parents is not resources:
            # pdfium takes inherited resources from `/Parent`, pdfminer from the path through the page tree
            other, other_read = _FormWalk(limit, forms).drawn(calls, parents, 0, paints)
            objects, read = max(objects, other), tuple(max(pair) for pair in zip(read, other_read, strict=True))
        for stream in streams:
            read = _plus(read, _reading_cost(stream.get_data()))
        return (objects, *read)
    except DocumentTooLargeError:
        raise
    except Exception:  # noqa: BLE001 — the estimate is a bonus. Page reading meets a broken structure itself and handles it
        return 0, 0, 0, 0



_PAGE_TREE_LEVELS = 1024  # levels of the page tree pdfium follows, through `/Kids` and through `/Parent` (its kMaxPageLevel)


def _parent_resources(page_obj: object) -> object:
    """The resources pdfium gives a page without `/Resources` of its own: those of the nearest node up its `/Parent` chain. None
    when the page has its own (or none is found).

    pdfminer passes inherited attributes down the path through the page tree, pdfium looks them up through `/Parent`, so a page
    whose `/Parent` is not the node listing it drew, in pdfium, the forms of other resources than the drawn-object estimate looked
    at — a form drawing itself twice there took gigabytes (Pinned by:
    test_pdf_resource_limits.py::TestPagesPdfiumNumbersOtherwise::test_resources_inherited_through_parent_are_estimated)."""
    raw = getattr(page_obj, "raw", None)
    if raw is None:
        doc, pageid = getattr(page_obj, "doc", None), getattr(page_obj, "pageid", None)
        raw = resolve1(doc.getobj(pageid)) if doc is not None and isinstance(pageid, int) else None
    if not isinstance(raw, dict) or "Resources" in raw:
        return None
    node, seen = resolve1(raw.get("Parent")), set()
    while isinstance(node, dict) and id(node) not in seen and len(seen) < _PAGE_TREE_LEVELS:
        if "Resources" in node:
            return resolve1(node["Resources"])
        seen.add(id(node))
        node = resolve1(node.get("Parent"))
    return None

def _content_streams(page: object) -> list[PDFStream]:
    """The content streams of the page in the order drawn, a stream listed several times in `/Contents` as often as listed."""
    contents = resolve1(page.page_obj.attrs.get("Contents"))
    streams = [resolve1(part) for part in contents] if isinstance(contents, list) else [contents]
    return [stream for stream in streams if isinstance(stream, PDFStream)]


_CALL_AT_START = re.compile(rb"\s*Do(?=[\s\[(/<%]|$)")  # the `Do` of a call whose name ends the stream before
_NAME_CHARACTERS = re.compile(rb"[^\s/\[\]()<>{}%]+")


def _page_calls(streams: list[PDFStream], limit: int) -> Counter:
    """XObject calls (name → times) of the page's content streams drawn one after the other: the calls of each stream are looked for
    once, and taken as often as the stream is listed, so that the result is that of looking through the streams joined by line
    breaks (pdfminer and pdfium draw them as one stream) — also for a call whose name ends one stream and whose `Do` starts a later
    one. Joining them first held the page's contents again: one stream of 20MB listed 80 times held 1.6GB (Pinned by:
    test_pdf_resource_limits.py::TestContentStreamListedManyTimes)."""
    seen: dict[int, tuple[Counter, bool, bool, bytes | None]] = {}
    for stream in streams:
        if id(stream) not in seen:
            data = stream.get_data()
            ending = data.rstrip()
            slash = ending.rfind(b"/")
            name = ending[slash + 1:] if slash >= 0 else b""
            last = name if name and _NAME_CHARACTERS.fullmatch(name) else None
            seen[id(stream)] = (_xobject_calls(data, limit), not ending, bool(_CALL_AT_START.match(data)), last)
    listed = Counter(id(stream) for stream in streams)
    calls: Counter = Counter()
    for key, times in listed.items():
        for name, drawn in seen[key][0].items():
            calls[name] += drawn * times
    pending = None  # the name ending the streams so far, waiting for its `Do`
    for stream in streams:
        _, blank, starts_with_do, last = seen[id(stream)]
        if blank:
            continue
        if pending is not None and starts_with_do:
            calls[pending] += 1
        pending = last
    return calls


def _xobject_calls(data: bytes, limit: int) -> Counter:
    """XObject calls (name → times) of a content stream. Only the first `limit + 1` calls are looked at: every call is at least one
    object, so with more the estimate is over the limit anyway. `findall` listed every name first — a 65MB stream of five million
    different names held 500MB (Pinned by: test_audit_pdf_head.py::TestManyDistinctXObjectNames)."""
    return Counter(match[1] for match in islice(_XOBJECT_CALL.finditer(data), limit + 1))


# Classes of content bytes for counting tokens (`_content_cost`): white space, delimiters, the rest.
_TOKEN_CLASSES = bytes(32 if byte in b"\x00\t\n\x0c\r " else 100 if byte in b"()<>[]{}/%" else 120 for byte in range(256))


_NOTHING_READ = (0, 0, 0)


def _plus(cost: tuple[int, ...], more: tuple[int, ...]) -> tuple[int, ...]:
    return tuple(one + other for one, other in zip(cost, more, strict=True))


def _times(cost: tuple[int, ...], times: int) -> tuple[int, ...]:
    return tuple(one * times for one in cost)


def _content_cost(data: bytes) -> tuple[int, int]:
    """Bytes of a content stream and the tokens pdfminer reads from them: runs of bytes that are neither white space nor
    delimiters, and each delimiter (`(`, `<`, `[`, `/` …). Counted on a copy with each byte replaced by its class, at the speed of a
    byte copy.

    pdfminer's time goes with the tokens it reads, not with the bytes: per MB without white space a million `q Q` took 3.1 seconds
    (2 million tokens), segments of a long path (`x y l`) 1.1, colours 0.8, curves 0.6, numbers 0.3, white space next to nothing;
    per token they are all within 2 to 5 microseconds. Counted by bytes, a page with a 5MB inline image (0.3 seconds) and one with a
    single map path of 400,000 segments (4.3 seconds) were sent to pdfium's simple extraction and lost their tables. Inline image
    data is not left out by finding `ID … EI` — those letters can stand inside a string, which would hide the operators after it —
    but image data holds few tokens: compressed data about one per 16 bytes (20MB: 1.25 million, read in 0.7 seconds with
    `_inline_data_in_linear_time`), data without a white-space or delimiter byte one (Pinned by:
    test_pdf_resource_limits.py::TestContentThatPaintsNothing)."""
    classes = data.translate(_TOKEN_CLASSES)
    return len(data), classes.count(b" x") + classes.count(b"d") + (classes[:1] == b"x")


# Operators that add a piece to the current path (`m l c v y h re`). The same letters inside strings are counted too (fine for an
# upper bound).
_PATH_OPERATOR = re.compile(rb"(?<![^\s\])>])(?:re|[mlcvyh])(?=[\s\[(/<%]|$)")


def _reading_cost(data: bytes) -> tuple[int, int, int]:
    """Bytes, tokens (`_content_cost`) and path pieces (`_path_segments`) of a content stream."""
    return (*_content_cost(data), _path_segments(data))


def _path_segments(data: bytes) -> int:
    """Pieces added to paths in a content stream (`_MAX_READ_PATH_SEGMENTS` in pdf.py). Only counts."""
    return sum(1 for _ in _PATH_OPERATOR.finditer(data))


def _paint_operators(data: bytes, limit: int) -> int:
    """Number of paint operators in a content stream (`limit + 1` when over `limit`). Only counts, so that a stream with ten million
    of them does not build a list."""
    return sum(1 for _ in islice(_PAINT_OPERATOR.finditer(data), limit + 1))


def _is_form(obj: object) -> bool:
    return isinstance(obj, PDFStream) and _name(obj.attrs.get("Subtype")) == "Form"


def _content_objects(data: bytes, resources: object, limit: int, counted: dict[tuple[int, int], tuple[object, ...]],
                     active: set[int], depth: int, paints: int | None = None) -> int:
    """Estimate of the number of drawn objects one content stream `data` will create (`_drawn_objects`), drawn inside the forms
    `active` (normally none). A form counts as times drawn × (1 form object + the count inside the form) and is counted only once per
    form (`counted`, (form id, id of the resources it uses) → (form, resources, count) — holding the objects prevents id reuse. A form
    without resources inherits those of whatever draws it, so if it draws other XObjects it is counted per such resources, otherwise
    once under resource id 0). A form that comes back to itself is counted as pdfium draws it (`_FormWalk`), and a form deeper than
    `_FORM_NESTING_MAX` counts as over the limit. The number of paint operators already counted is passed in as `paints`."""
    return _FormWalk(limit, counted, active).objects(data, resources, depth, paints)[0]


# pdfium draws a form inside a form down to its 40th level, also when the form comes back to itself: a form that draws itself once
# is drawn 41 times. pdfminer stops at the form that comes back (`parent_stream_ids`), so it draws fewer.
_CYCLE_DRAWS = 41


class _FormWalk:
    """The forms drawn from one content stream, followed down to their contents (`_content_objects`).

    A form that comes back to itself was counted as one object, and pdfium follows such a loop down to its nesting level (40): when
    a form of the loop is drawn twice, every level doubles the forms of the next, so an 800-byte file whose form draws itself twice
    used 3.9GB in 6 seconds and 10.7GB in 20 seconds merely by pdfium opening the page (the same with two forms drawing each other
    twice). Such a loop — a call on the way round drawn more than once, or a second loop met while one is still open (two ways round
    give as many paths as Fibonacci numbers) — is over the limit. A loop whose every call is drawn once is followed by pdfium only as
    deep as its nesting level, so the form it comes back to counts `_CYCLE_DRAWS` times its contents; the forms between are not
    remembered (`counted`), as their count holds the loop only partly (Pinned by:
    test_pdf_resource_limits.py::TestFormsDrawingThemselves)."""

    __slots__ = ("calls", "chain", "counted", "limit", "loop", "outside")

    def __init__(self, limit: int, counted: dict[tuple[int, int], tuple[object, ...]], outside: set[int] | None = None) -> None:
        self.limit, self.counted = limit, counted
        self.outside = outside or set()  # forms the stream is drawn inside, an unknown number of times: coming back is over
        self.chain: dict[int, int] = {}  # form being drawn → its place in the chain of forms being drawn
        self.calls: list[int] = []  # how many times the call drawing each form of the chain draws it
        self.loop: int | None = None  # place in the chain of the form an open loop comes back to

    def objects(self, data: bytes, resources: object, depth: int, paints: int | None = None) -> tuple[int, tuple[int, int, int]]:
        """Drawn objects of the content stream `data`, and what reading it and its forms costs (`_reading_cost`)."""
        total = _paint_operators(data, self.limit) if paints is None else paints
        objects, read = self.drawn(_xobject_calls(data, self.limit), resources, depth, total)
        return objects, _plus(read, _reading_cost(data))

    def drawn(self, calls: Counter, resources: object, depth: int, total: int) -> tuple[int, tuple[int, int, int]]:
        """`total` plus the drawn objects of the XObject calls `calls` (name → times) made with `resources`, and what reading the
        content of the forms costs (`_reading_cost`): each form's content and that of the forms inside it, as often as it is drawn."""
        limit, counted = self.limit, self.counted
        read = _NOTHING_READ
        xobjects = resolve1(resources.get("XObject")) if isinstance(resources, dict) and calls else None

        for raw, times in calls.items():
            name = _NAME_ESCAPE.sub(lambda match: bytes([int(match[1], 16)]), raw)
            form = resolve1(xobjects.get(name.decode("utf-8", "replace"))) if isinstance(xobjects, dict) else None
            if not _is_form(form):
                total += times  # an image or a missing name is one object
                continue
            if id(form) in self.outside:
                return limit + 1, read
            if id(form) in self.chain:
                place = self.chain[id(form)]
                if times > 1 or self.loop is not None or any(drawn > 1 for drawn in self.calls[place + 1:]):
                    return limit + 1, read
                self.loop = place  # its contents are counted again when the form it comes back to is left
                total += 1
                continue
            if depth >= _FORM_NESTING_MAX:
                return limit + 1, read
            inherited = resolve1(form.attrs.get("Resources")) or resources
            key = (id(form), 0) if (id(form), 0) in counted else (id(form), id(inherited))
            inner, inner_read = (counted[key][-1], counted[key][-2]) if key in counted else (None, _NOTHING_READ)
            if inner is None:
                place = len(self.calls)
                self.chain[id(form)] = place
                self.calls.append(times)
                form_data = form.get_data()
                inner, inner_read = self.objects(form_data, inherited, depth + 1)
                del self.chain[id(form)]
                self.calls.pop()
                if self.loop == place:
                    # pdfium goes round the loop down to its nesting level
                    inner, inner_read, self.loop = inner * _CYCLE_DRAWS, _times(inner_read, _CYCLE_DRAWS), None
                if self.loop is None:  # a loop still open comes back above: the count holds only part of it
                    if not _XOBJECT_CALL.search(form_data):
                        key = (id(form), 0)  # the count of a form that draws no other XObject does not depend on the resources
                    counted[key] = (form, inherited, inner_read, inner)
            total += times * (1 + inner)
            read = _plus(read, _times(inner_read, times))
            if total > limit:
                break
        return total, read


# The text a /ToUnicode map gives one code is long when it is written in more characters of the map than this, from its `<` to
# its `>` whatever stands between: 64 characters of text. Over 3,506 maps of 1,626 public PDFs the longest is 49 (one test
# file of a viewer; 23 below it): ligatures, and words a writer drew as one glyph.
_LONG_GLYPH_TEXT = re.compile(rb"<[^<>]{257,}>")
# Dictionaries of resources and forms followed for the fonts of a page (`_gives_a_code_long_text`)
_FONT_RESOURCES_FOLLOWED = 5000


def _gives_a_code_long_text(page: object, budget: _InflateBudget) -> bool:
    """Does a /ToUnicode map of a font of the page - in its resources, those pdfium takes from `/Parent`, or those of a form in
    them - give one code a long text (`_LONG_GLYPH_TEXT`)?

    pdfium's text page holds a character for each unit of that text for each glyph drawn, 0.3 KB each: an 18 KB file whose one
    code stands for 2,000 characters, drawn 2,000 times, took 1.2 GB there, and 4,000 by 4,000 more than 3 GB within a second.
    No text of a document is written so, and pdfium is not let open such a page (Pinned by:
    test_pdf_resource_limits.py::TestGlyphsOfAPage).

    Known accepted gap: False when the fonts cannot be looked through - a map that does not decode, resources that go on past
    `_FONT_RESOURCES_FOLLOWED` dictionaries - as for every estimate taken before a page is read; and what else gives a glyph
    more than one character in pdfium (/ActualText, the letters of a compatibility character) is not looked for."""
    try:
        page_obj = page.page_obj
        pending, seen = [page_obj.resources, _parent_resources(page_obj)], set()
        while pending:
            current = resolve1(pending.pop())
            if not isinstance(current, dict) or id(current) in seen:
                continue
            seen.add(id(current))
            if len(seen) > _FONT_RESOURCES_FOLLOWED:
                return False
            fonts = resolve1(current.get("Font"))
            for font in fonts.values() if isinstance(fonts, dict) else ():
                font = resolve1(font)
                table = resolve1(font.get("ToUnicode")) if isinstance(font, dict) else None
                if not isinstance(table, PDFStream):
                    continue
                if id(table) not in budget.long_texts:
                    budget.long_texts[id(table)] = (table, _LONG_GLYPH_TEXT.search(table.get_data()) is not None)
                if budget.long_texts[id(table)][1]:
                    return True
            xobjects = resolve1(current.get("XObject"))
            for xobject in xobjects.values() if isinstance(xobjects, dict) else ():
                xobject = resolve1(xobject)
                if _is_form(xobject):
                    pending.append(xobject.attrs.get("Resources"))
        return False
    except DocumentTooLargeError:
        raise
    except Exception:  # noqa: BLE001 — the look is a bonus. Page reading meets a broken structure itself and handles it
        return False


# What pdfminer draws on one page before the page is given up. It keeps about 2.5 KB a glyph and takes some 5 microseconds to
# draw one, and the count pdfium gives of a page (`_MAX_PAGE_CHARS` in pdf.py: above 200,000 the page is not given to pdfminer)
# leaves out what lies off the page: one string of a million glyphs (a 1.5 KB file) took 20 s and 2.5 GB. A glyph removed as a
# copy on the same spot (`_MAX_OVERPRINTS`: of bold drawn by printing four times, the fourth) is not kept and counts only for
# the time; the copies that stay count as kept.
_MAX_KEPT_GLYPHS = 250_000
_MAX_READ_GLYPHS = 1_000_000
_MAX_READ_TEXT = 2_000_000


class _TooManyGlyphs(Exception):
    """A page draws more glyphs, or stands for more text, than pdfminer is let read (`_MAX_KEPT_GLYPHS`, `_MAX_READ_GLYPHS`,
    `_MAX_READ_TEXT`)."""


# Bytes of one string of a content stream pdfminer reads before the page is given up (`_TooManyGlyphs`). It reads a string
# whole before it draws its first glyph and keeps some 70 bytes for each: one string of 30 MB (a 30 KB file) took 2.2 GB.
_MAX_STRING_BYTES = 2_000_000
_string_of_any_length = PDFContentParser._parse_string
_hex_string_of_any_length = PDFContentParser._parse_hexstring


def _parse_bounded_string(self: PDFContentParser, s: bytes, i: int) -> int:
    """`_parse_string` of the parser of content streams, which gives a page up when the string being read is longer than
    `_MAX_STRING_BYTES`. The count is of the string as pdfminer itself reads it, across the buffers and the streams of a
    page; strings of the objects of a document are read by another parser and are not bounded here (Pinned by:
    test_pdf_resource_limits.py::TestGlyphsOfAPage)."""
    at = _string_of_any_length(self, s, i)
    if len(self._curtoken) > _MAX_STRING_BYTES and _INFLATE_BUDGET.get() is not None:
        raise _TooManyGlyphs
    return at


def _parse_bounded_hex_string(self: PDFContentParser, s: bytes, i: int) -> int:
    """`_parse_hexstring` bounded like `_parse_bounded_string`: two digits stand for a byte."""
    at = _hex_string_of_any_length(self, s, i)
    if len(self._curtoken) > 2 * _MAX_STRING_BYTES and _INFLATE_BUDGET.get() is not None:
        raise _TooManyGlyphs
    return at


PDFContentParser._parse_string = _parse_bounded_string
PDFContentParser._parse_hexstring = _parse_bounded_hex_string
# The faster tokenizer (`_pdf_rewrites`, installed when it was imported above, before these were set) reads a string of
# no more than `_LONGEST_STRING` bytes (256; hex 512 digits) and leaves a longer one to these: far below the bound, which
# so asks nothing of what it reads. Said here so that `_pdf_rewrites.install()` run again keeps the copy beside them
# (Pinned by: test_pdf_rewrites.py::TestInstalledOnlyWhereCompared::test_bounded_strings_stand_beside_the_copy)
_pdf_rewrites.agree_with_helper("_parse_string", _parse_bounded_string)
_pdf_rewrites.agree_with_helper("_parse_hexstring", _parse_bounded_hex_string)


# Upper bound on expanding font ranges. pdfminer expands the ranges of a CID font's /W and /W2 (`c1 c2 w`) and the bfrange/cidrange
# of mapping tables (ToUnicode, Encoding CMap) into a dictionary one entry at a time. A 3KB PDF with the single line
# `/W [40000 400000000 500]` used tens of GB (the decompression limit does not measure expansion). One font's table is expanded
# only up to `_FONT_RANGE_ENTRIES` (CIDs are 0–65535, so twice that is plenty) and the total for the whole document up to
# `_DOCUMENT_FONT_RANGE_ENTRIES` (so that thousands of small font dictionaries cannot get around it; an entry is around 100 bytes,
# so a few hundred MB); the remaining ranges are cut and a warning is given. By the specification a mapping-table range stays
# within the last byte (256 entries), so ordinary documents never reach this
# (Pinned by: test_pdf_resource_limits.py::TestFontRangeBounds).
_FONT_RANGE_ENTRIES = 1 << 17
_DOCUMENT_FONT_RANGE_ENTRIES = 1 << 21
_FONT_RANGES_CUT = ("The character width or Unicode mapping table ranges of a PDF font are abnormally large, so part of them was not read "
                    "(some characters may be missing or misplaced).")
_unbounded_widths, _unbounded_widths2 = pdffont.get_widths, pdffont.get_widths2
_unbounded_cmap_keyword = CMapParser.do_keyword


def _range_allowance(count: int, left: int, budget: _InflateBudget) -> int:
    """How many entries of a `count`-entry range may be expanded (up to the smaller of what is left for this font, `left`, and what
    is left for the whole document)."""
    allowed = max(0, min(count, left, budget.font_entries))
    budget.font_entries -= allowed
    if allowed < count:
        budget.font_ranges_cut = True
    return allowed


def _bounded_font_ranges(seq: object, group: int) -> list:
    """Copy of a /W (`group` 3: c1 c2 w) or /W2 (5: c1 c2 w vx vy) array with the end (c2) of range entries reduced to fit the bound.
    Array-form entries (`c [w1 w2 …]`) are left alone because they expand only to the array length. Grouping works as in pdfminer's
    `get_widths` (numbers are collected; `group` of them make a range, and when an array comes the preceding number is its start)."""
    budget = _INFLATE_BUDGET.get()
    if budget is None or not isinstance(seq, list):
        return seq
    bounded: list = []
    numbers: list = []
    left = _FONT_RANGE_ENTRIES

    for value in seq:
        value = resolve1(value)
        if isinstance(value, list):
            bounded.extend(numbers)
            bounded.append(value)
            numbers = []
            continue
        if not isinstance(value, int | float):
            continue  # pdfminer also skips values that are neither numbers nor arrays (collected numbers are kept)
        numbers.append(value)
        if len(numbers) < group:
            continue
        first, last = numbers[0], numbers[1]
        if isinstance(first, int) and isinstance(last, int) and last >= first:
            allowed = _range_allowance(last - first + 1, left, budget)
            left -= allowed
            numbers[1] = first + allowed - 1  # with 0 allowed the end is before the start, so pdfminer expands nothing
        bounded.extend(numbers)
        numbers = []
    bounded.extend(numbers)
    return bounded


def _bounded_cmap_keyword(self: CMapParser, pos: int, token: object) -> None:
    """Handler used instead of `CMapParser.do_keyword`: at `endbfrange`/`endcidrange`, which close a range block, it reduces the
    ends of the stacked ranges to fit the bound and then calls pdfminer's handler unchanged (only during a conversion). A bfrange
    whose value is an array is left alone because it expands only to the array length. cidrange is counted by the last 4 bytes, as
    pdfminer does. The function is not copied (same reason as `_first_seen_order`)."""
    budget = _INFLATE_BUDGET.get()
    if budget is not None and token in (CMapParser.KEYWORD_ENDBFRANGE, CMapParser.KEYWORD_ENDCIDRANGE):
        tail = 4 if token is CMapParser.KEYWORD_ENDCIDRANGE else None
        left = getattr(self, "_opendockit_left", _FONT_RANGE_ENTRIES)
        stack = self.curstack

        for index in range(0, len(stack) - 2, 3):
            (_, start), (end_pos, end), (_, code) = stack[index:index + 3]
            if not isinstance(start, bytes) or not isinstance(end, bytes) or len(start) != len(end) or isinstance(code, list):
                continue
            low = int.from_bytes(start[-tail:] if tail else start, "big")
            high = int.from_bytes(end[-tail:] if tail else end, "big")
            if high < low:
                continue
            allowed = _range_allowance(high - low + 1, left, budget)
            left -= allowed
            if allowed <= high - low:
                width = min(len(end), tail or len(end))
                # with 0 allowed, move the end to just before the start — if the start is 0, give it another length so pdfminer skips it
                cut = (low + allowed - 1).to_bytes(width, "big") if low + allowed > 0 else b""
                stack[index + 1] = (end_pos, end[:len(end) - width] + cut)
        self._opendockit_left = left
    _unbounded_cmap_keyword(self, pos, token)


pdffont.get_widths = lambda seq: _unbounded_widths(_bounded_font_ranges(seq, 3))
pdffont.get_widths2 = lambda seq: _unbounded_widths2(_bounded_font_ranges(seq, 5))
CMapParser.do_keyword = _bounded_cmap_keyword  # outside a conversion (no budget) it behaves as before


# When the same character is drawn on the same spot (character, font, size, position to 0.1pt) more often than this, the remaining
# copies are dropped as soon as their layout object is created (`_render_char_few_copies`). A 106KB page that repeated its content
# stream thousands of times grew with the square of the number of copies in pdfminer's line grouping (group_textlines) and fragment
# merging and used 110 seconds and 2.2GB. Fake bold (drawn two or three times on top of itself) is left alone so that copy removal
# (`_without_drawing_artifacts`) handles it as before. Known limitation: copies drawn slightly shifted are not on the same spot and
# are not reduced (Pinned by: test_pdf_resource_limits.py::TestOverprintedText).
_MAX_OVERPRINTS = 3
_render_char_all_copies = PDFPageAggregatorWithMarkedContent.render_char


# On a character that lies on its side or stands on its head: how many the page had drawn before it. The layout keeps no order of
# drawing for those: each is a line of its own to it, or comes from the end of its line (`_pdf_sideways`)
_DRAWN_AS = "_opendockit_drawn_as"


def _render_char_few_copies(self: PDFPageAggregatorWithMarkedContent, *args: object, **kwargs: object) -> float:
    """Renderer used instead of pdfplumber's `render_char`: during a conversion, when the character just created is a copy beyond
    the `_MAX_OVERPRINTS`-th on the same spot, it is removed from the layout at once (the advance width is returned unchanged, so
    the next character's position is the same). For a character under fill opacity (`_FILL_ALPHA`) the fill colour is replaced by
    the visible colour blended onto a white background (`_blended_fill`). The function is not copied."""
    if len(args) > 4 and _SIZE_IN_DOTS in args[1].__dict__:  # (as pdfminer calls it)
        args = _in_sizes(args, args[1])
    advance = _render_char_all_copies(self, *args, **kwargs)
    budget = _INFLATE_BUDGET.get()
    if budget is None:
        return advance
    objs = self.cur_item._objs
    char = objs[-1] if objs else None
    if isinstance(char, LTChar):
        budget.page_glyphs += 1
        if budget.page_glyphs > _MAX_READ_GLYPHS:
            raise _TooManyGlyphs
        font = kwargs.get("font", args[1] if len(args) > 1 else None)
        if getattr(char.graphicstate, _CLIP, None) is not None and _dropped_for_its_clip(
                self, objs, char, font, kwargs.get("fontsize", args[2] if len(args) > 2 else 0.0),
                kwargs.get("scaling", args[3] if len(args) > 3 else 1.0), kwargs.get("rise", args[4] if len(args) > 4 else 0.0)):
            return advance
        _blended_fill(char.graphicstate)
        _symbol_font_glyph(char, font)
        # Word's formulas saved by Adobe's library: the font says each of its letters twice or more. A ligature (`ff`) is no such letter
        # (Pinned by: test_pdf_formulas.py::TestLettersTheFontSaysTwice)
        if len(char._text) > 1 and _said_again(char._text):
            char._text = char._text[0]
        if (named := getattr(font, _NAMED_CODES, None)) is not None:
            cid = kwargs.get("cid", args[5] if len(args) > 5 else None)
            if char._text.startswith("(cid:") or char._text == "\\" and cid == _CAP and cid not in named:
                char._text = _sign_by_number(str(char.fontname), cid, named.get(cid)) or char._text
        if (char._text in _STRUCK or char._text == "\u2192") and len(objs) > 1:
            _take_what_is_under_it(objs, char)
        if rise := kwargs.get("rise", args[4] if len(args) > 4 else 0.0):
            page = self._stack[0] if self._stack else self.cur_item
            page.__dict__.setdefault(_RISES, {})[char.matrix, char.y0] = rise * char.matrix[3]
        _win_ansi_bullet(char, font, kwargs.get("cid", args[5] if len(args) > 5 else None))
        copies = self.cur_item.__dict__.setdefault("_opendockit_copies", Counter())
        # NaN is keyed as None: it is unequal even to itself, so copies drawn at a NaN position each got a key of their own and
        # were never capped (Pinned by: test_audit_pdf_text.py::TestCharactersAtNonFinitePositions::
        # test_copies_at_a_nan_position_are_counted_as_copies)
        key = (char.get_text(), char.fontname, *(None if value != value else round(value, 1)
                                                 for value in (char.size, char.x0, char.y0)))
        copies[key] += 1
        if copies[key] > _MAX_OVERPRINTS:
            objs.pop()
        else:
            budget.page_kept += 1
            budget.page_text += len(char._text)
            if budget.page_kept > _MAX_KEPT_GLYPHS or budget.page_text > _MAX_READ_TEXT:
                raise _TooManyGlyphs
            char.__dict__[_DRAWN_AS] = budget.page_glyphs
            _set_on_its_letter(objs)
            _note_digits(self, objs)
            mode = self.__dict__.get(_RENDER_MODE, 0)
            if mode in _NOTED_MODES and not char._text.isspace():
                page = self._stack[0] if self._stack else self.cur_item
                page.__dict__.setdefault(_NOTED_MODES[mode], set()).add((char.x0, char.y0))
    return advance


# A mark is drawn on the letter before it when it is no wider than this share of its size and its middle lies within the
# letter, give or take this share of the size (`_set_on_its_letter`).
_MARK_WIDTH_RATIO = 0.1
_MARK_REACH_RATIO = 0.15


# The steps between the digits of a number differ by this part of the size at most, in a line that is stretched to its width.
# A space is wider: three times this in the narrowest fonts.
_DIGIT_STEP_OFF = 0.05
# The widths of the digits of a font that says some are narrower than others differ by this part of the size at least
_DIGIT_WIDTHS_OFF = 0.02
_DIGITS = frozenset("0123456789")
# On the device of a page: font, size and direction → [the steps of digits close together, those with a gap between them,
# the least and the greatest width of a digit]
_DIGIT_STEPS = "_opendockit_digit_steps"


def _note_digits(device: object, objs: list) -> None:
    """Notes how far the last character stands from the one before, where both are digits of one font and size on one line."""
    if len(objs) < 2:
        return
    before, char = objs[-2], objs[-1]
    if not (isinstance(before, LTChar) and before._text in _DIGITS and char._text in _DIGITS and before.fontname == char.fontname):
        return
    a, b, c, d, x, y = char.matrix
    if before.matrix[:4] != (a, b, c, d) or (a and b) or (c and d):
        return
    if a:
        size, wide, step, onward = char.height, (before.width, char.width), x - before.matrix[4], a > 0
        apart = max(char.x0, before.x0) - min(char.x1, before.x1)
        level = abs(char.y0 - before.y0) + abs(char.y1 - before.y1)
    else:
        size, wide, step, onward = char.width, (before.height, char.height), y - before.matrix[5], b > 0
        apart = max(char.y0, before.y0) - min(char.y1, before.y1)
        level = abs(char.x0 - before.x0) + abs(char.x1 - before.x1)
    if not 0 < abs(step) <= size or (step > 0) != onward or level > 0.02 * size:
        return
    key = (char.fontname, round(size, 1), bool(a), onward)
    noted = device.__dict__.setdefault(_DIGIT_STEPS, {}).setdefault(key, [Counter(), [], *wide])
    noted[2:] = min(noted[2], *wide), max(noted[3], *wide)
    if apart <= _LAPARAMS["word_margin"] * size:
        noted[0][round(abs(step) / size, 2)] += 1
    else:
        noted[1].append((before, char, abs(step) / size))


def _join_digits_at_their_step(device: object) -> None:
    """Widens a digit with a gap after it where the next one stands as far on as the digits of its font and size do that have none.

    A font of Chinese journals (E-BZ) says that its '1' and '9' are narrower than the place they are given, so the gap after them was
    a word gap and `0.0121` read `0.01 2 1`. The usual step (the median) tells such a digit from a number of its own: in a condensed
    font two numbers a space apart stand as near as two digits of another, but not as near as its own do. A font whose digits are all
    of one width gives each its place: gaps between those are the spacing of the line, which is read with the rest of the line
    (`_letter_spacings`). The gap left is a little under a word gap, as the spacing of a letter-spaced line is known by its narrowest
    gap, and the lower left corner of no character moves, by which characters are known (`_NOTED_MODES`)
    (Pinned by: test_pdf_character_spacing.py::TestDigitsNarrowerThanTheirPlace)."""
    for (_, size, level, _), (close, open_, narrowest, widest) in device.__dict__.pop(_DIGIT_STEPS, {}).items():
        if not close or not open_ or widest - narrowest < _DIGIT_WIDTHS_OFF * size:
            continue
        usual = median(close.elements())
        for before, char, step in open_:
            if abs(step - usual) > _DIGIT_STEP_OFF:
                continue
            low, high = (before, char) if (before.x0 < char.x0 if level else before.y0 < char.y0) else (char, before)
            x0, y0, x1, y1 = low.bbox
            left = 0.9 * _LAPARAMS["word_margin"] * (char.height if level else char.width)
            low.set_bbox((x0, y0, high.x0 - left, y1) if level else (x0, y0, x1, high.y0 - left))


_PAGE_IN_A_FORM = 0.02       # how far the sides of a form may lie from those of the page it is, in sides of the page
_HELD_BY_THE_FORM = 0.9     # of the characters of the page, those the form holds at least
_FORMS_AROUND_A_PAGE = 4
_FOOT_OF_A_PAGE = 0.1       # of its height: where the number of the page is stamped, and no caption of a figure in the form


def _take_the_page_out_of_its_form(page: object) -> None:
    """Puts what a form as large as the page holds on the page itself, when the page has next to nothing beside it.

    A publisher that stamps page numbers and the name of the proceedings on finished papers draws each page of them as
    one form and the stamp beside it (as in the published papers of the ACL Anthology). pdfminer lays a form out by
    itself, as the drawing it is elsewhere, and what mends the lines and the order of a page leaves the lines of a
    drawing as they are (`_pdf_pieces._rejoined_lines`): the same paper read from its author's file came out better. A
    figure within the page stays a form (Pinned by: test_pdf_page_in_a_form.py)."""
    for _ in range(_FORMS_AROUND_A_PAGE):
        objs = getattr(page, "_objs", None)
        if not isinstance(page, LTPage) or not isinstance(objs, list):
            return
        least = max(_characters_in(page) * _HELD_BY_THE_FORM, 1)
        at = next((index for index, obj in enumerate(objs) if isinstance(obj, LTFigure) and _is_as_large_as(obj, page)
                   and _characters_in(obj) >= least), None)
        if at is None:
            return
        form = objs[at]
        stamped = _stamped_under(page, form)
        objs[:] = [obj for held in objs for obj in (form._objs if held is form else (held,)) if id(obj) not in stamped]
        if stamped:
            foot = LTFigure("foot", page.bbox, (1, 0, 0, 1, 0, 0))
            foot._objs = list(stamped.values())
            objs.append(foot)


def _stamped_under(page: LTPage, form: LTFigure) -> dict[int, LTChar]:
    """The characters of the page under all those of the form, by their id: the number of the page. They are kept in a form
    of their own. On the page they are put into a text with the column they stand nearer to, and where the left column
    begins under a figure the number drew the right one before it
    (Pinned by: test_pdf_page_in_a_form.py::test_the_number_under_the_columns_does_not_turn_them_round)."""
    beside = [obj for obj in page._objs if isinstance(obj, LTChar)]
    if not beside:
        return {}
    lowest = min((char.y0 for char in _characters(form) if char.get_text().strip()), default=page.y0)
    foot = min(lowest, page.y0 + page.height * _FOOT_OF_A_PAGE)
    return {id(char): char for char in beside if char.y1 <= foot}


def _is_as_large_as(figure: LTFigure, page: LTPage) -> bool:
    across, up = page.width * _PAGE_IN_A_FORM, page.height * _PAGE_IN_A_FORM
    return (figure.x0 <= page.x0 + across and figure.x1 >= page.x1 - across
            and figure.y0 <= page.y0 + up and figure.y1 >= page.y1 - up)


def _characters(container: LTPage | LTFigure) -> Iterator[LTChar]:
    """The characters of a page or a form and of the forms in it."""
    waiting = [container]
    while waiting:
        for held in waiting.pop()._objs:
            if isinstance(held, LTFigure):
                waiting.append(held)
            elif isinstance(held, LTChar):
                yield held


def _characters_in(container: LTPage | LTFigure) -> int:
    return sum(1 for _ in _characters(container))


_end_page_as_drawn = PDFPageAggregatorWithMarkedContent.end_page


def _end_page_with_whole_numbers(self: PDFPageAggregatorWithMarkedContent, page: object) -> None:
    """Joins the digits of a number (`_join_digits_at_their_step`) and takes the page out of the form it is drawn as
    (`_take_the_page_out_of_its_form`) before the characters of the page are put on lines."""
    _join_digits_at_their_step(self)
    _take_the_page_out_of_its_form(getattr(self, "cur_item", None))
    _end_page_as_drawn(self, page)


PDFPageAggregatorWithMarkedContent.end_page = _end_page_with_whole_numbers


def _set_on_its_letter(objs: list) -> None:
    """Joins a mark that was just drawn (a vowel sign, a tone mark, an accent: a glyph of marks only, with no width to
    speak of) to the letter drawn before it, when it stands over that letter: the letter carries the text of both and
    the mark is taken out.

    Thai sets a vowel under a letter and a tone mark over both ('อยู่'), each a glyph that moves nothing. pdfminer puts
    two characters on one line when they are closer than twice the width of the wider — never, for two glyphs without
    width — so the line ended between the two marks, and the pieces came out in another order ('…อยู' on one line, the
    tone mark and the rest of the sentence elsewhere). Joined to its letter the mark needs no place of its own.
    Deliberate: not a mark of Hebrew or Arabic, which a program that draws a line in the order of the page draws before
    its letter; those are set on their letter by their place (`_pdf_bidi._visual_units`)
    (Pinned by: test_pdf_actual_text.py::TestMarksSetOnALetter). Nor the stroke that negates a sign, which TeX draws before it
    (`_take_what_is_under_it`)."""
    if len(objs) < 2:
        return
    mark, letter = objs[-1], objs[-2]
    if getattr(letter, "_text", None) in _ACCENT_MARKS:
        _under_its_accent(objs)  # the other way round: an accent, then the letter under it
        return
    text = mark.get_text()
    if text in _ACCENT_MARKS:
        _over_its_letter(objs)
        return
    if not isinstance(letter, LTChar) or not _is_mark(text) or text == "\u0338" or _RIGHT_TO_LEFT.search(text) or not letter.get_text().strip():
        return
    size = max(mark.size, 1.0)
    reach = size * _MARK_REACH_RATIO
    if (mark.width <= size * _MARK_WIDTH_RATIO and abs(mark.size - letter.size) <= 0.1
            and letter.x0 - reach <= (mark.x0 + mark.x1) / 2 <= letter.x1 + reach
            and min(mark.y1, letter.y1) - max(mark.y0, letter.y0) > 0):
        letter._text = letter.get_text() + text
        objs.pop()


# An accent that stands alone as a character (the acute of a font of TeX), and the mark that sets it on a letter.
_ACCENT_MARKS = {"\u00b4": "\u0301", "\u0060": "\u0300", "\u02c6": "\u0302", "^": "\u0302", "\u00a8": "\u0308",
                 "\u02dc": "\u0303", "~": "\u0303", "\u00b8": "\u0327", "\u02c7": "\u030c", "\u02d8": "\u0306",
                 "\u00af": "\u0304", "\u02d9": "\u0307", "\u02da": "\u030a", "\u02dd": "\u030b", "\u02db": "\u0328"}


# The letters a font sets under an accent in place of `i` and `j`: they have no dot, and Unicode no accented form of them
_DOTLESS = {"\u0131": "i", "\u0237": "j"}
# An accent stands at most this share of the size higher or lower than its letter: TeX raises it by a quarter over a capital.
# The sign of an integral that a font calls a circumflex stood under the last letter of the line above by 0.72
_ACCENT_RISE_RATIO = 0.5


def _under_its_accent(objs: list) -> None:
    """Joins the letter that was just drawn to the accent drawn right before it at the same place: the letter becomes
    the accented letter and the accent is taken out.

    TeX sets a letter with an accent as two glyphs where its font has no glyph for both (the fonts it uses by default):
    the accent, then the letter under it. Read one after the other, every such letter of a French, Spanish or German
    text came out as the accent and the letter ('autoris\u00b4e' for 'autoris\u00e9', 't\u00b4el\u00b4ephones'), where
    `pdftotext` writes the letter
    (Pinned by: test_pdf_actual_text.py::TestAccentsDrawnBeforeTheirLetter)."""
    if len(objs) >= 2 and (joined := _accented(objs[-1], objs[-2])):
        objs[-1]._text = joined
        del objs[-2]


def _over_its_letter(objs: list) -> None:
    """Joins the accent that was just drawn to the letter drawn right before it at the same place, the other way round:
    the typesetting programs of some publishers of journals draw the letter, then the accent over it ('Evolu\u00e7a\u02dco' for
    'Evolu\u00e7\u00e3o'), and the accent cut the word in two where it stood a little higher
    (Pinned by: test_pdf_actual_text.py::TestAccentsDrawnAfterTheirLetter)."""
    if joined := _accented(objs[-2], objs[-1]):
        objs[-2]._text = joined
        objs.pop()


def _accented(letter: object, accent: object) -> str | None:
    """The letter with the accent as one character. None when they are not one letter.

    They are when the accent is of the letter's size, its middle lies within the letter, the two are on one line, and
    Unicode has that letter with that accent as one character: an accent beside a letter it does not stand over, or
    over a letter that takes no such accent, stays as it was drawn. The letter under an accent may be an `i` without its
    dot ('Garc\u00b4\u0131a'), which is the letter `i` ('Garc\u00eda')."""
    if not isinstance(accent, LTChar) or not isinstance(letter, LTChar):
        return None
    mark = _ACCENT_MARKS.get(accent.get_text())
    if mark is None:
        return None
    text = letter.get_text()
    if len(text) != 1 or not text.isalpha():
        return None
    joined = unicodedata.normalize("NFC", _DOTLESS.get(text, text) + mark)
    if (len(joined) == 1 and abs(accent.size - letter.size) <= 0.1
            and letter.x0 <= (accent.x0 + accent.x1) / 2 <= letter.x1
            and abs(accent.y0 - letter.y0) <= letter.size * _ACCENT_RISE_RATIO):
        return joined
    return None


# Symbol font PostScript name (subset prefix, ',Bold' and '-Regular' removed; lower case without spaces) → font name in
# `_symbols.SYMBOL_GLYPHS`.
_SYMBOL_FONT_NAMES = {"symbol": "symbol", "symbolmt": "symbol", "wingdings": "wingdings", "wingdings2": "wingdings 2",
                      "wingdings3": "wingdings 3", "webdings": "webdings"}


@lru_cache(maxsize=256)
def _symbol_font(fontname: object) -> str | None:
    """pdfminer font name ('ABCDEF+Wingdings-Regular', 'Wingdings2,Bold') → symbol font table name. None if not a symbol font.

    PyMuPDF writes the names of the fonts it adds (`china-s`) as strings, not as names, and pdfminer hands those on as bytes: the
    lookup raised, and the page was read without its tables and headings (Pinned by:
    test_pdf_fonts.py::TestFontNameWrittenAsAString)."""
    if isinstance(fontname, bytes):
        fontname = fontname.decode("latin-1")
    if not isinstance(fontname, str):
        return None
    name = re.sub(r"^[A-Z]{6}\+", "", fontname)
    return _SYMBOL_FONT_NAMES.get(re.split(r"[,-]", name, maxsplit=1)[0].replace(" ", "").lower())


def _take_what_is_under_it(objs: list, char: LTChar) -> None:
    """Makes one character of a sign and the one TeX drew right before it on the same spot: the stroke that negates it, or the foot of a
    "maps to". Read as two, a stroke nobody could name left `j = k` where the page says `j \u2260 k`, and a named one stood before its
    sign and cut the formula in two (Pinned by: test_pdf_formulas.py::TestSignsDrawnAsTwo)."""
    under = objs[-2]
    if isinstance(under, LTChar) and abs(under.x0 - char.x0) < 0.15 * char.size and abs(under.matrix[5] - char.matrix[5]) < 0.1 * char.size:
        sign = _both_as_one(under._text, str(under.fontname), char._text)
        if sign is not None:
            char._text, char.fontname = sign, under.fontname  # in the font of the first: that of the second may be one of text
            del objs[-2]


def _symbol_font_glyph(char: LTChar, font: object) -> None:
    """When a symbol font character comes out in the private use area (U+F020–F0FF), or a Wingdings one as a letter of
    Windows-1252, replaces it using that font's table (`_symbols.symbol_glyph`).

    The check boxes in a PDF exported by Word (☑ = F052 and ☐ = F0A3 in Wingdings 2, □ = F06F and ☒ = F078 in Wingdings) are code
    points missing from the shared mapping (`markdown._SYMBOL_FONT_GLYPHS`), so they were deleted and which side had been ticked
    was lost (Pinned by: test_pdf_fonts.py::TestSymbolFontCheckboxes). Bullet code points (`_SYMBOL_BULLETS`) are left alone —
    bullet detection works on those characters and the shared mapping converts them later. Code points not in the table are left
    alone too (left to the shared mapping as before). The font name is 'unknown' when there is no font descriptor (FontName), so
    the font dictionary's BaseFont is checked as well.
    """
    text = char._text
    if len(text) != 1 or text in _SYMBOL_BULLETS or text.isspace():
        return
    basefont = getattr(font, "basefont", None)
    name = _symbol_font(char.fontname) or _symbol_font(basefont)
    if not name:
        return
    if 0xF020 <= ord(text) <= 0xF0FF:
        glyph = symbol_glyph(name, ord(text))
    elif name != "symbol":
        # A Wingdings font holds no letters, nor does Webdings: where a character of it comes out as one — 'm' for the circle Hangul's PDF
        # sets before an item, '§' and 'ž' for its small squares and dots — the PDF named the glyph by its number read as
        # Windows-1252, and the number is looked up as it is for the private use area. A number the table does not hold
        # is left as it came (Pinned by: test_pdf_fonts.py::TestWingdingsGlyphsReadAsLetters).
        try:
            glyph = symbol_glyph(name, text.encode("cp1252")[0])
        except UnicodeEncodeError:
            glyph = None
    else:
        glyph = None
    if glyph:
        char._text = glyph


# Codes above 32 that WinAnsiEncoding leaves unused: the specification draws a bullet for each (Appendix D, note 6).
_WIN_ANSI_BULLET_CODES = frozenset((0x7F, 0x81, 0x8D, 0x8F, 0x90, 0x9D))
_SYMBOLIC_FONT_FLAG = 4


def _win_ansi_bullet(char: LTChar, font: object, cid: object) -> None:
    """Reads a code that WinAnsiEncoding leaves unused (`_WIN_ANSI_BULLET_CODES`) as the bullet the specification draws for it.

    reportlab writes the bullets of its lists as code 7F in WinAnsiEncoding Helvetica. pdfminer has no character for the code,
    so the bullets came out as `(cid:127)`, were removed and the page was reported as having characters without a Unicode
    mapping (Pinned by: test_pdf_fonts.py::TestWinAnsiUnusedCodesAreBullets). Only a code pdfminer could not map is read so —
    one a ToUnicode entry or the font's /Differences name keeps that character — and only in a font whose /Encoding names
    WinAnsiEncoding without /Differences (`_names_win_ansi`; pdfminer then uses its shared WinAnsi table itself: /Differences
    may give the code a glyph under a name pdfminer does not know, '/G7F' in a subset font). pdfminer reads
    a TrueType font without /Encoding with the same table, but a viewer draws such a font with its built-in encoding or, when
    it is not symbolic, StandardEncoding, where these codes have no glyph: it gets no bullet. A Type 3 font draws its own glyphs
    and a symbolic font (descriptor flag 4) uses the encoding built into the font, so both are left alone (Pinned by:
    test_pdf_fonts.py::TestWinAnsiUnusedCodesAreBullets::test_fonts_that_do_not_draw_the_win_ansi_bullet_get_none). The flags
    may be an indirect object, or a whole number written as a real ('4.0'): read as they were written, they were taken for no
    flags and a symbolic font got bullets (Pinned by: ::test_a_symbolic_font_gets_no_bullet).
    """
    if cid not in _WIN_ANSI_BULLET_CODES or char._text != f"(cid:{cid})":
        return
    if (not isinstance(font, pdffont.PDFSimpleFont) or isinstance(font, pdffont.PDFType3Font)
            or getattr(font, "cid2unicode", None) is not EncodingDB.win2unicode or not getattr(font, _NAMES_WIN_ANSI, False)):
        return
    flags = resolve1(font.descriptor.get("Flags")) if isinstance(font.descriptor, dict) else None
    if isinstance(flags, float) and flags.is_integer():
        flags = int(flags)
    if isinstance(flags, int) and flags & _SYMBOLIC_FONT_FLAG:
        return
    char._text = "•"


# The names TeX's fonts give their signs, in the list pdfminer looks every name up in: a name it holds already keeps its character
for _name, _sign in _NAMES_OF_SIGNS.items():
    glyphname2unicode.setdefault(_name, _sign)


_NAMED_CODES = "opendockit_named_codes"  # attribute of a font of Computer Modern's formulas: `_named_codes` of it
_CAP = 92  # the number of the intersection in the font of signs, that of the backslash in text
_RISES = "_opendockit_rises"  # on the layout of a page: how far the characters set with a text rise stand over the base their matrix gives


def _named_codes(spec: dict) -> dict[int, str]:
    """The codes a font's /Differences name, and the names."""
    named: dict[int, str] = {}
    try:
        encoding = resolve1(spec.get("Encoding"))
        code = 0
        for entry in map(resolve1, resolve1(encoding.get("Differences")) or () if isinstance(encoding, dict) else ()):
            if isinstance(entry, int):
                code = entry
            else:
                named[code] = literal_name(entry)
                code += 1
    except Exception:  # noqa: BLE001 — an encoding that cannot be read names nothing
        return named
    return named


_NAMES_WIN_ANSI = "opendockit_names_win_ansi"  # attribute of a pdfminer font (`_names_win_ansi`)
_simple_font_init = pdffont.PDFSimpleFont.__init__


def _names_win_ansi(self: pdffont.PDFSimpleFont, descriptor: object, widths: object, spec: object) -> None:
    """Initializer used instead of `PDFSimpleFont.__init__`: it also notes on the font whether its dictionary names
    WinAnsiEncoding (as /Encoding, or as the /BaseEncoding of an encoding dictionary). pdfminer keeps only the table it chose,
    and it chooses the WinAnsi table for a TrueType font without /Encoding as well (`_win_ansi_bullet`)."""
    _simple_font_init(self, descriptor, widths, spec)
    encoding = resolve1(spec.get("Encoding")) if isinstance(spec, dict) else None
    if isinstance(encoding, dict):
        encoding = resolve1(encoding.get("BaseEncoding"))
    setattr(self, _NAMES_WIN_ANSI, getattr(encoding, "name", None) == "WinAnsiEncoding")
    if isinstance(spec, dict) and _is_numbered_by_tex(str(getattr(self, "basefont", "") or getattr(resolve1(spec.get("BaseFont")), "name", ""))):
        setattr(self, _NAMED_CODES, _named_codes(spec))


pdffont.PDFSimpleFont.__init__ = _names_win_ansi


# A CFF font program (FontFile3 /Type1C) may bring an encoding of its own: which glyph each code draws. This many bytes of the
# program are looked at (its header, strings, charset and encoding stand at its front in the files seen; a table past the
# end is no table), and a font holds at most this many glyphs.
_CFF_BYTES_MAX = 1024 * 1024
# What is read of a program is bounded, for a program is read each time a file makes pdfminer build its font again (a font
# written into the resources of a page or of a form has no object number to be remembered by): the dictionary that says
# where its tables are is a few hundred bytes, and an encoding names 256 codes, so the glyphs past the first thousand have
# no code.
_CFF_DICTIONARY_BYTES_MAX = 4096
_CFF_GLYPHS_MAX = 1024
_CFF_GLYPH_NAMES = "opendockit_cff_glyph_names"  # attribute of the stream of a program: what `_cff_glyph_names` read from it
_CFF_ROS = (12, 30)  # the operator that makes a font CID-keyed: it has no encoding
_type1_font_init = pdffont.PDFType1Font.__init__


def _type1_font_with_its_own_encoding(self: pdffont.PDFType1Font, rsrcmgr: object, spec: dict) -> None:
    """Initializer used instead of `PDFType1Font.__init__`: a Type 1 font without /Encoding whose program is embedded as CFF
    is read with the encoding built into that program (PDF 32000-1 9.6.6.1, Table 114).

    pdfminer does so for a program in the Type 1 format (FontFile) and reads the CFF one (FontFile3) with StandardEncoding:
    a bank statement whose fonts draw `é` at code E9 read `ProtØgØ`, `DØpts`, `Ł` for `è`, 27 wrong letters a page, and
    nothing said so (Pinned by: test_pdf_fonts.py::TestEncodingBuiltIntoACffFont). A code keeps what it read as before when
    the program names no glyph for it or names it by a name that says no character (`G38`): the letters of ASCII stand at
    their codes in such fonts. /ToUnicode goes first as ever, and a font with /Encoding is read by it.

    A program that names a letter or a digit of ASCII as another character is not believed at all: a form whose fonts name
    the glyph drawn for `A` `five` and the one for `u` `c` hides its text from a reader of names - `Auto Policy Number` read
    `5cb] C]ZWQg Ac[PS` - while its codes are the text (Pinned by: ::test_program_that_renames_the_letters_is_not_believed).
    """
    _type1_font_init(self, rsrcmgr, spec)
    _with_the_descent_of_text(self)
    if isinstance(spec, dict):
        read_as_signs(self, spec)
    if type(self) is not pdffont.PDFType1Font or not isinstance(spec, dict) or "Encoding" in spec:
        return
    try:
        descriptor = resolve1(spec.get("FontDescriptor"))
        program = resolve1(descriptor.get("FontFile3")) if isinstance(descriptor, dict) else None
        if not isinstance(program, PDFStream) or getattr(resolve1(program.get("Subtype")), "name", None) != "Type1C":
            return
    except Exception:  # noqa: BLE001 — a descriptor that cannot be read says nothing; the font is read as before
        return
    read = getattr(program, _CFF_GLYPH_NAMES, None)
    if read is None:
        # Read once for a program: the same stream stands behind the font however often the font is built
        read = {}, frozenset()
        try:
            head = _program_head(program)
            if head is not None:
                read = _characters_of_glyph_names(_cff_glyph_names(head))
        except DocumentTooLargeError:
            raise
        except Exception:  # noqa: BLE001 — a program that cannot be read says nothing; the font is read as before
            pass
        setattr(program, _CFF_GLYPH_NAMES, read)
    named, nameless = read
    if any(character != chr(code) for code, character in named.items() if code < 0x80 and chr(code).isalnum()):
        return
    characters = {**self.cid2unicode, **named}
    for code in nameless:
        characters.pop(code, None)
    self.cid2unicode = characters


pdffont.PDFType1Font.__init__ = _type1_font_with_its_own_encoding


def _program_head(program: PDFStream) -> bytes | None:
    """The first `_CFF_BYTES_MAX` bytes of a font program, inflated no further and charged to the document's limit: None
    for a stream that is stored otherwise than plain or under one Flate filter without a predictor, with ASCII filters
    before it or none (Distiller's ASCII format writes `[/ASCII85Decode /FlateDecode]`; an ASCII filter only shrinks).

    `get_data` inflates the whole stream and keeps it: a file whose FontFile3 inflates to 300 MB would hold it all for an
    encoding that stands in its first kilobytes (Pinned by:
    test_pdf_fonts.py::TestEncodingBuiltIntoACffFont::test_only_the_head_of_a_program_is_inflated)."""
    data = program.rawdata
    if data is None:
        return None
    if program.decipher:
        data = program.decipher(program.objid, program.genno, data, program.attrs)
    filters = program.get_filters()
    for index, (name, params) in enumerate(filters):
        if name in LITERALS_ASCII85_DECODE:
            data = ascii85decode(data)
        elif name in LITERALS_ASCIIHEX_DECODE:
            data = asciihexdecode(data)
        elif name in LITERALS_FLATE_DECODE and index == len(filters) - 1 and (params or {}).get("Predictor", 1) == 1:
            break
        else:
            return None
    else:
        return data[:_CFF_BYTES_MAX]
    inflater, pieces, size = zlib.decompressobj(), [], 0
    try:
        while data and size < _CFF_BYTES_MAX and not inflater.eof:
            pieces.append(inflater.decompress(data, _CFF_BYTES_MAX - size))
            size += len(pieces[-1])
            data = inflater.unconsumed_tail
    except zlib.error:
        pass  # what was inflated before the broken spot is read, as pdfminer reads a broken stream
    budget = _INFLATE_BUDGET.get()
    key = id(program) if program.objid is None else (program.objid, program.genno)
    if budget is not None and key not in budget.charged:  # a stream measured whole (`_charge`) is charged already
        budget.remaining -= size
        if budget.remaining < 0:
            budget.exceeded = True
            raise DocumentTooLargeError(_TOO_LARGE)
    return b"".join(pieces)


# The endings of the glyph names of the private use area that draw a character in another cut: `oneoldstyle` a 1,
# `ampersandsmall` an ampersand, `Asmall` a small capital A
_GLYPH_CUTS = ("taboldstyle", "oldstyle", "small", "superior", "inferior")


def _characters_of_glyph_names(names: dict[int, str]) -> tuple[dict[int, str], frozenset[int]]:
    """The characters of the glyph names that say text, by code, and the codes whose name says a character that is no text:
    one of the private use area, a surrogate, an unassigned one, U+FFFD, or a control other than a tab or a line end
    (`Asmall` is U+F761, `uni0000` a NUL).

    Such a code has no character: it is not the one of StandardEncoding, which the font does not draw there (`oneoldstyle`
    at E8 read `Ł`), and cleaning would remove the one of the private use area, so either way the page lost the character
    and with the second also the warning of a character without a mapping. But where the name is another cut of the very
    character StandardEncoding has at that code - `oneoldstyle` at the code of `1`, `dollaroldstyle` at `$`, `Asmall` at
    `a` - the code reads as before: it is that character. A name that says no character at all (`G38`) is in neither
    (Pinned by: test_pdf_fonts.py::TestEncodingBuiltIntoACffFont::test_glyph_name_of_no_text_has_no_character)."""
    named: dict[int, str] = {}
    nameless = set()
    for code, name in names.items():
        try:
            characters = name2unicode(name)
        except (KeyError, ValueError):
            continue
        if characters and all(_is_text(one) for one in characters):
            named[code] = characters
        elif not _another_cut_of_the_standard_character(code, name):
            nameless.add(code)
    return named, frozenset(nameless)


def _another_cut_of_the_standard_character(code: int, name: str) -> bool:
    standard = EncodingDB.std2unicode.get(code)
    if standard is None:
        return False
    for cut in _GLYPH_CUTS:
        if name.endswith(cut) and len(name) > len(cut):
            try:
                return name2unicode(name[:-len(cut)]).casefold() == standard.casefold()
            except (KeyError, ValueError):
                return False
    return False


def _is_text(character: str) -> bool:
    kind = unicodedata.category(character)
    return character != "\ufffd" and kind not in ("Co", "Cs", "Cn") and (kind != "Cc" or character in "\t\n\r")


def _cff_glyph_names(program: bytes) -> dict[int, str]:
    """The glyph name of each code in the encoding a CFF font program brings (Adobe Technical Note 5176, sections 12 and 13):
    nothing for a program that uses a predefined encoding - StandardEncoding is what the font is read with already, and
    the Expert sets hold no text - for a CID-keyed one, and for one whose charset is predefined other than ISOAdobe.
    Raises `struct.error`, `IndexError` or `ValueError` when the program ends early or is not laid out as one."""
    _, at = _cff_index(program, program[2])     # the Name INDEX stands behind the header, whose size is its third byte
    dictionaries, at = _cff_index(program, at)
    strings, at = _cff_index(program, at)
    first, last = _cff_object(program, dictionaries, 0)
    if last - first > _CFF_DICTIONARY_BYTES_MAX:
        raise ValueError
    top = _cff_dictionary(program[first:last])
    encoding, charset, glyphs = (top.get(operator, (0,))[-1] for operator in (16, 15, 17))
    if _CFF_ROS in top or encoding in (0, 1) or charset in (1, 2) or not glyphs:
        return {}
    if min(encoding, charset, glyphs) < 0:
        raise ValueError  # a place before the start of the program: counted from its end, it would read something
    (count,) = struct.unpack_from(">H", program, glyphs)
    count = min(count, _CFF_GLYPHS_MAX)
    # The string of each glyph: glyph 0 is .notdef, and the charset names the others
    if charset == 0:
        string_ids = list(range(min(count, _CFF_ISO_ADOBE_GLYPHS)))
    else:
        string_ids, kind, at = [0], program[charset], charset + 1
        if kind == 0:
            string_ids += struct.unpack_from(f">{count - 1}H", program, at)
        elif kind in (1, 2):
            while len(string_ids) < count:
                start, left = struct.unpack_from(">HB" if kind == 1 else ">HH", program, at)
                string_ids += range(start, start + min(left, count - len(string_ids) - 1) + 1)
                at += 3 if kind == 1 else 4
        else:
            raise ValueError

    def name(string_id: int) -> str:
        standard = pdffont.CFFFont.STANDARD_STRINGS
        if string_id < len(standard):
            return standard[string_id]
        first, last = _cff_object(program, strings, string_id - len(standard))
        return program[first:min(last, first + _CFF_NAME_BYTES_MAX)].decode("latin-1")

    found: dict[int, str] = {}
    kind, at = program[encoding], encoding + 1
    if kind & 0x7F == 0:        # the code of each glyph, from glyph 1
        codes = program[at + 1:at + 1 + program[at]]
        at += 1 + program[at]
        for glyph, code in enumerate(codes[:max(len(string_ids) - 1, 0)], 1):
            found[code] = name(string_ids[glyph])
    elif kind & 0x7F == 1:      # ranges of codes, their glyphs in order from glyph 1
        ranges, glyph = program[at], 1
        at += 1
        for index in range(ranges):
            start, left = program[at + 2 * index], program[at + 2 * index + 1]
            for code in range(start, min(start + left, 0xFF) + 1):
                if glyph >= len(string_ids):
                    break
                found[code] = name(string_ids[glyph])
                glyph += 1
            else:
                glyph += max(start + left - 0xFF, 0)  # the codes of the range past 255 take their glyphs too
                continue
            break
        at += 2 * ranges
    else:
        raise ValueError
    if kind & 0x80:             # codes that draw a glyph another code draws already, named by their string
        for index in range(program[at]):
            code, string_id = struct.unpack_from(">BH", program, at + 1 + 3 * index)
            found[code] = name(string_id)
    return found


_CFF_ISO_ADOBE_GLYPHS = 229  # the predefined charset ISOAdobe: glyph n is string n
_CFF_NAME_BYTES_MAX = 128    # a glyph name is at most 127 characters (Adobe Technical Note 5176 and PostScript names)


def _cff_index(program: bytes, at: int) -> tuple[tuple[int, int, int], int]:
    """The INDEX at `at` as (the number of its objects, the size of an offset, where its offsets begin), and where the INDEX
    ends. Only its last offset is read: the objects are looked up one at a time (`_cff_object`), for an INDEX may claim
    65,535 of them."""
    (count,) = struct.unpack_from(">H", program, at)
    if not count:
        return (0, 0, 0), at + 2
    size = program[at + 2]
    if not 1 <= size <= 4:
        raise ValueError
    offsets = at + 3
    base = offsets + (count + 1) * size - 1
    if base + 1 > len(program):
        raise ValueError
    end = base + int.from_bytes(program[offsets + count * size:offsets + (count + 1) * size], "big")
    if end > len(program) or end <= base:
        raise ValueError
    return (count, size, offsets), end


def _cff_object(program: bytes, index: tuple[int, int, int], number: int) -> tuple[int, int]:
    """Where object `number` of an INDEX (`_cff_index`) starts and ends."""
    count, size, offsets = index
    if not 0 <= number < count:
        raise IndexError
    base = offsets + (count + 1) * size - 1
    at = offsets + number * size
    start = int.from_bytes(program[at:at + size], "big")
    end = int.from_bytes(program[at + size:at + 2 * size], "big")
    if not 1 <= start <= end or base + end > len(program):
        raise ValueError
    return base + start, base + end


def _cff_dictionary(data: bytes) -> dict[int | tuple[int, int], tuple[int, ...]]:
    """The whole-number operands of each operator of a CFF DICT (an operand that is a real number is read as 0: the offsets
    looked up here are whole)."""
    found: dict[int | tuple[int, int], tuple[int, ...]] = {}
    operands: list[int] = []
    at = 0
    while at < len(data):
        byte = data[at]
        if byte <= 21:
            operator: int | tuple[int, int] = byte
            if byte == 12:
                operator = (12, data[at + 1])
                at += 1
            found[operator] = tuple(operands) or (0,)
            operands = []
            at += 1
        elif byte == 28:
            operands.append(struct.unpack_from(">h", data, at + 1)[0])
            at += 3
        elif byte == 29:
            operands.append(struct.unpack_from(">i", data, at + 1)[0])
            at += 5
        elif byte == 30:
            at += 1
            while data[at] & 0x0F != 0x0F and data[at] >> 4 != 0x0F:
                at += 1
            at += 1
            operands.append(0)
        elif 32 <= byte <= 246:
            operands.append(byte - 139)
            at += 1
        elif 247 <= byte <= 250:
            operands.append((byte - 247) * 256 + data[at + 1] + 108)
            at += 2
        elif 251 <= byte <= 254:
            operands.append(-(byte - 251) * 256 - data[at + 1] - 108)
            at += 2
        else:
            raise ValueError
    return found


# A marked-content sequence may say what its glyphs stand for (`/Span << /ActualText (…) >> BDC … EMC`, PDF 32000-1 14.9.4).
# The glyphs of one cluster of a script are taken together up to this many, and its text is this long at most; a longer
# sequence is left as its glyphs say (`_stand_for`).
_JOINERS = ("\u200c", "\u200d")
_ACTUAL_TEXT_GLYPHS = 8
_ACTUAL_TEXT_CHARS = 32
_TAGS = "_opendockit_tags"
_begin_tag_flat = PDFPageAggregatorWithMarkedContent.begin_tag
_end_tag_flat = PDFPageAggregatorWithMarkedContent.end_tag


def _begin_tag_nested(self: PDFPageAggregatorWithMarkedContent, tag: object, props: object = None) -> None:
    """Begins a marked-content sequence inside the one that is open, and notes the text it says its glyphs stand for.

    pdfplumber keeps one tag and one MCID, not the sequences inside each other: a `/Span` with an `ActualText` inside
    the content of a table cell (`/P << /MCID 7 >> BDC`) took the MCID away from itself and from everything after it up
    to the end of the cell, so those characters belonged to no cell of a tagged table. A sequence without an MCID of its
    own is part of the one around it (Pinned by: test_pdf_actual_text.py::TestSequencesInsideEachOther)."""
    if _INFLATE_BUDGET.get() is None:
        return _begin_tag_flat(self, tag, props)
    item = getattr(self, "cur_item", None)
    stack = self.__dict__.setdefault(_TAGS, [])
    stack.append((self.cur_tag, self.cur_mcid, _actual_text(props), item, len(item._objs) if item is not None else 0))
    around, outside = self.cur_mcid, self.cur_tag == _ARTIFACT
    _begin_tag_flat(self, tag, props)
    if self.cur_mcid is None:
        self.cur_mcid = around
    if outside:
        self.cur_tag = _ARTIFACT  # a sequence inside an artifact is part of it (`_pdf_margins._marked_keys`)
    return None


def _end_tag_nested(self: PDFPageAggregatorWithMarkedContent) -> None:
    """Ends the innermost marked-content sequence: its glyphs take the text it said they stand for (`_stand_for`), and
    the tag and MCID of the sequence around it apply again."""
    stack = self.__dict__.get(_TAGS)
    if _INFLATE_BUDGET.get() is None or not stack:
        return _end_tag_flat(self)
    tag, mcid, actual, item, start = stack.pop()
    if actual and item is not None and item is getattr(self, "cur_item", None):
        _stand_for(item._objs, start, actual)
    self.cur_tag, self.cur_mcid = tag, mcid
    return None


def _actual_text(props: object) -> str | None:
    """The `ActualText` of the property list of a marked-content sequence; None when it has none, it is no text, or it
    holds nothing to see.

    Deliberate: a text of spaces and marks without a shape says what a glyph is not, not what it is. InDesign writes a
    soft hyphen (U+00AD) over the space glyph it sets at every place a word may be broken, and over the hyphen of a word
    it did break. Taken as the text, that put a hyphen before every such word ('these -distributions are') on ten
    documents of the benchmark. The glyphs of such a sequence are read as they are drawn (Pinned by:
    test_pdf_actual_text.py::TestActualText::test_a_text_with_nothing_to_see_changes_nothing). The one exception is a
    zero-width joiner or non-joiner alone, which LibreOffice and a browser write over the glyph they set for it: it is
    part of the spelling of a Persian or a Hindi word and is kept where it stands between two letters of such a script
    (Pinned by: test_pdf_actual_text.py::TestActualText::test_a_joiner_inside_a_word_is_kept). The other is one space,
    which a browser writes over the glyph of a space its font gives no name: `_stand_for` takes it for such a glyph
    only."""
    if not isinstance(props, dict):
        return None
    try:
        value = resolve1(props.get("ActualText"))
        text = decode_text(value) if isinstance(value, bytes) else None
    except Exception:  # noqa: BLE001 — a broken entry says nothing; the glyphs are read as they are
        return None
    if text is None or text in _JOINERS or text == " ":
        return text  # a zero-width joiner or non-joiner is part of a spelling (`markdown.without_invisible`)
    if not any(unicodedata.category(letter)[0] not in "CZ" for letter in text):
        return None
    # One letter of a formula again and again, or U+FFFD: what Adobe's library makes of the letters of a word and of the large signs
    # (`_pdf_cambria`). The glyphs say it better (Pinned by: test_pdf_cambria.py::TestTheTextOfASequence)
    return None if _said_again(text) or not text.strip("\ufffd") else text


def _stand_for(objs: list, start: int, actual: str) -> None:
    """Gives the glyphs drawn since `objs[start]` the text their marked-content sequence says they stand for.

    A glyph is not always a character. The vowel sign of Hindi drawn before its consonant, the stacked marks of Thai,
    a ligature of Arabic, a letter in the form of its place in the word: a browser and LibreOffice write the glyphs and,
    around them, the characters they stand for. Read from the glyphs alone, the sign before the consonant was a
    character without a name (U+0000), marks were lost or stood apart from their letter, and of the words of a Hindi
    Wikipedia article 70% were found where `pdftotext`, which reads `ActualText`, finds 97%.

    Deliberate: a space is taken only by one glyph whose own text is a control character (`_is_nameless`). Chrome
    (Skia/PDF) draws the space of some fonts (NanumGothic, Apple SD Gothic Neo) as a glyph its ToUnicode map calls
    U+0001 and writes `ActualText ( )` around it: left as the glyph says, every space of the document was lost ('정부는오늘'), where
    pdfium and `pdftotext` read them. A space said of any other glyph says what the glyph is not, as the soft hyphen
    InDesign writes over a space does (`_actual_text`), and changes nothing
    (Pinned by: test_pdf_actual_text.py::TestActualText::test_a_space_is_taken_by_a_glyph_without_a_name).

    One glyph takes the text. Several glyphs on one line become one: the widest keeps its place from top to bottom, is
    as wide as all of them and carries the text, and the others are taken out — the text of a cluster cannot be dealt
    out among its glyphs, which are not in the order of its characters. Deliberate: a sequence of more than
    `_ACTUAL_TEXT_GLYPHS` glyphs or `_ACTUAL_TEXT_CHARS` characters is a line or a paragraph given another wording, not
    a cluster; its glyphs keep their places and their own text, on which the columns of a table are found. An empty
    `ActualText` (a hyphen at the end of a line that is no part of the word) changes nothing either
    (Pinned by: test_pdf_actual_text.py)."""
    chars = [obj for obj in objs[start:] if isinstance(obj, LTChar)]
    if not chars or len(chars) > _ACTUAL_TEXT_GLYPHS or len(actual) > _ACTUAL_TEXT_CHARS:
        return
    if actual == " " and not (len(chars) == 1 and _is_nameless(chars[0].get_text())):
        return
    if "".join(char.get_text() for char in chars) == actual:
        return
    carrier = max(chars, key=lambda char: char.width)
    if len(chars) > 1:
        boxes = [char.bbox for char in chars]
        if not all(math.isfinite(value) for box in boxes for value in box):
            return
        if any(min(char.y1, carrier.y1) - max(char.y0, carrier.y0) <= 0 for char in chars):
            return  # glyphs of more than one line
        carrier.set_bbox((min(box[0] for box in boxes), carrier.y0, max(box[2] for box in boxes), carrier.y1))
        gone = {id(char) for char in chars if char is not carrier}
        objs[start:] = [obj for obj in objs[start:] if id(obj) not in gone]
    carrier._text = actual


def _is_nameless(text: str) -> bool:
    """Whether the text a font gives a glyph is control characters only: no name of a character at all."""
    return bool(text) and all(unicodedata.category(letter) == "Cc" for letter in text)


_add_to_line = LTTextLineHorizontal.add


def _add_keeping_the_reach(self: LTTextLineHorizontal, obj: object) -> None:
    """Adds a character to a line as pdfminer does, but a mark set on a letter does not take the end of the line back.

    pdfminer writes a space where a character starts further right than the one before it ended. A vowel sign or an
    accent drawn as a glyph of its own stands over its letter and ends before the letter does — in a browser's PDF it
    has no width at all — so the letter after it started 'far' from it and a space was written into the word
    ('प्राकृ तिक' for 'प्राकृतिक') (Pinned by: test_pdf_actual_text.py::TestMarksSetOnALetter)."""
    reach = getattr(self, "_x1", None)
    _add_to_line(self, obj)
    if reach is not None and isinstance(obj, LTChar) and obj.x1 < reach and _is_mark(obj.get_text()):
        self._x1 = reach


LTTextLineHorizontal.add = _add_keeping_the_reach
PDFPageAggregatorWithMarkedContent.begin_tag = _begin_tag_nested  # outside a conversion (no budget) both behave as before
PDFPageAggregatorWithMarkedContent.end_tag = _end_tag_nested
PDFPageAggregatorWithMarkedContent.render_char = _render_char_few_copies  # outside a conversion (no budget) it behaves as before


# Cost bound of pdfminer's text-box grouping (`group_textboxes`), counted as the square of a layout's text-box count
# (`_group_few_textboxes`). The page's own layout (the body, and its regrouping after joining pieces, `_rejoined_lines`) may cost
# up to this on its own, and the layouts of every Form XObject drawn on the page (`all_texts`) share another such allowance
# (`grouping_cost`, reset per page read by the caller), so a page runs at most three groupings of up to 1,000 boxes each (the
# body, the body again after joining pieces, its forms together). The bound limits the pairs of boxes pdfminer keeps in its heap,
# not the time: for every pair pdfminer also looks through the plane for a box lying between the two, which costs more the
# further apart the boxes lie and the more of them lie on top of each other. Measured on an Apple M4, one grouping of up to 1,000
# boxes takes 2 seconds when they lie 30pt apart on an A4-sized page and about 4 when they are scattered over a 6,900pt page.
# Known remaining cost (inside one page, where the time budget does not look): a 12KB page under every bound — 990 characters
# scattered over the page, 990 more in a form and one line drawn in two pieces, so that the body is grouped twice — takes 10 to
# 12 seconds (the same on main). A layout whose line grouping gave up is not grouped at all, whatever its box count
# (`line_spent_layout`). Grouping keeps a
# heap of every pair of boxes: one layout of 1,000 separate boxes took 2 seconds, 1,500 6 seconds, 2,000 14 seconds, and a 68KB
# page whose 6,000 characters lie far off the page (each its own box) 122 seconds inside one page, where the time budget does
# not look. Per layout, a 4.3KB form of 1,400 boxes drawn 15 times spent 54 seconds. The pdfium estimate of line pieces
# (`_survey_page`) did not see either: pdfium keeps positions in single precision, so characters 20pt apart at x = 2e9 fell on
# the same spot. One shared page allowance charged the body for the grouping that joining pieces discards and for the forms
# analysed before it, so pages within the bound lost their column order. Over the 983 pages of the 566 PDFs of the review
# corpus the largest page spends 848² (0.72 of it, 2.0 seconds to read), the next 320² (0.10). Pinned by:
# test_audit_pdf_text.py::TestTooManyTextBoxes (the allowance of forms per page:
# ::test_the_forms_of_a_page_are_not_charged_for_those_of_the_page_before,
# ::test_a_page_read_again_is_not_charged_for_the_forms_of_the_page_read_before_it).
_PAGE_GROUPING_COST = 1_000_000
_group_all_textboxes = LTLayoutContainer.group_textboxes


def _group_few_textboxes(self: LTLayoutContainer, laparams: object, boxes: list) -> list:
    """Replacement of pdfminer's `group_textboxes`: during a conversion, a layout whose grouping cost (the square of its box
    count) is beyond its allowance — `_PAGE_GROUPING_COST` for the page's own layout, what is left of the page's shared
    allowance for Form XObjects (`grouping_cost`) — is ordered as pdfminer orders it without grouping (`boxes_flow` None:
    vertical boxes right to left, then horizontal boxes top to bottom and left to right) — the boxes are analysed, numbered in
    that order and no group is returned, so `analyze` sorts them by those numbers. The conversion is told
    (`ungrouped_layouts`) so that the page gets the warning of pages read without text-box grouping. The function is not copied
    (same reason as `_first_seen_order`)."""
    budget = _INFLATE_BUDGET.get()
    if budget is None:
        return _group_all_textboxes(self, laparams, boxes)
    if budget.line_spent_layout is self:
        # Its lines were left a box each (`_group_textlines_within`, which counted the layout already). Such lines lie within
        # the line margin of each other, and boxes lying on top of each other are what pdfminer groups slowest: 500 of them
        # on a page (1.8KB) took 8 seconds, 1,000 in a form (29KB) 52, under the bound below
        # (Pinned by: test_audit_pdf_text.py::TestTooMuchLineGrouping::test_lines_left_ungrouped_are_not_grouped_as_boxes).
        budget.line_spent_layout = None
    else:
        cost = len(boxes) ** 2
        groups = None
        if not isinstance(self, LTFigure):
            if cost <= _PAGE_GROUPING_COST:
                groups = _grouped_to_a_bounded_depth(self, laparams, boxes, budget)
        elif budget.grouping_cost + cost <= _PAGE_GROUPING_COST:
            budget.grouping_cost += cost
            groups = _grouped_to_a_bounded_depth(self, laparams, boxes, budget)
        if groups is not None:
            return groups
        budget.ungrouped_layouts += 1
    for box in boxes:
        box.analyze(laparams)
    ordered = sorted(boxes, key=lambda box: (0, -box.x1, -box.y0) if isinstance(box, LTTextBoxVertical) else (1, -box.y0, box.x0))
    for index, box in enumerate(ordered):
        box.index = index
    return []


# The tree of groups pdfminer builds is walked by recursion (`LTTextGroup.analyze`, two frames a level), and boxes of one
# width in a column are grouped two by two into a tree as deep as there are boxes: a page of 700 short lines ended in
# RecursionError and was read without structure, a quarter of its lines gone. A layout whose tree is deeper than
# `_GROUP_DEPTH_MAX` is ordered without grouping instead, with the warning of such pages. Of 2,307 real PDFs the deepest
# tree has 61 levels. Pinned by:
# test_audit_pdf_text.py::TestTooManyTextBoxes::test_boxes_that_chain_into_a_deep_tree_are_ordered_without_grouping.
_GROUP_DEPTH_MAX = 200


def _grouped_to_a_bounded_depth(self: LTLayoutContainer, laparams: object, boxes: list, budget: _InflateBudget) -> list | None:
    """pdfminer's grouping of the text boxes of a layout, or None when its tree of groups is deeper than
    `_GROUP_DEPTH_MAX`: the caller orders the boxes without grouping."""
    budget.grouping_boxes = True
    try:
        groups = _group_all_textboxes(self, laparams, boxes)
    finally:
        budget.grouping_boxes = False
    stack = [(group, 1) for group in groups]
    while stack:
        member, depth = stack.pop()
        if depth > _GROUP_DEPTH_MAX:
            return None
        if isinstance(member, LTTextGroup):
            stack.extend((inner, depth + 1) for inner in member)
    return groups


LTLayoutContainer.group_textboxes = _group_few_textboxes  # outside a conversion (no budget) it behaves as before


_group_all_textlines = LTLayoutContainer.group_textlines
_find_unbounded = Plane.find
_uniq_unbounded = pdfminer_layout.uniq


class _LineGroupingSpent(Exception):
    """The layout being grouped into text boxes has spent its line-grouping allowance (`_LINE_GROUPING_WORK`)."""


def _charge_line_work(budget: _InflateBudget, work: float) -> None:
    budget.line_work -= work
    if budget.line_work < 0:
        raise _LineGroupingSpent


# How many of the boxes that reach into an area `Plane.find` gives while text boxes are grouped. `group_textboxes` asks it one
# thing: whether the area around two boxes holds any box but the two. It made a set of every box there and took the two out,
# so three boxes answer as all of them do, and the search can end at the third. Nothing else of the grouping changes, the order
# of equally distant pairs (`_first_seen_order`) included. Between two boxes far apart on a page of hundreds lies most of the
# page, and for every pair all of it was looked through: a paper of 23 pages took 29 seconds, 24 of them here, and takes 11
# (Pinned by: test_pdf_box_grouping.py).
_BOXES_BETWEEN = 3


def _find_counted(self: Plane, bbox: tuple[float, float, float, float]) -> object:
    """`Plane.find` that, while text boxes are grouped, ends at `_BOXES_BETWEEN` of them, and that, inside `group_textlines`
    during a conversion, first charges the objects in the cells it will look
    through (and, before counting them, the number of cells). The function is not copied (Pinned by:
    test_audit_pdf_text.py::TestTooMuchLineGrouping::test_each_kind_of_work_counts_towards_the_allowance)."""
    budget = _INFLATE_BUDGET.get()
    if budget is not None and budget.grouping_boxes:
        return islice(_find_unbounded(self, bbox), _BOXES_BETWEEN)
    if budget is not None and budget.line_work is not None:
        x0, y0, x1, y1 = (max(self.x0, bbox[0]), max(self.y0, bbox[1]), min(self.x1, bbox[2]), min(self.y1, bbox[3]))
        if x0 < x1 and y0 < y1:
            _charge_line_work(budget, (math.floor((x1 - x0) / self.gridsize) + 1) * (math.floor((y1 - y0) / self.gridsize) + 1))
            _charge_line_work(budget, sum(len(self._grid.get(cell, ())) for cell in self._getrange(bbox)))
    return _find_unbounded(self, bbox)


# Work charged for each distinct line `group_textlines` adds to a box (`_uniq_counted`), against 1 for each line it only looks
# at: adding updates the box (measured: about 0.5µs, a repeated member about 0.03µs). Pinned by:
# test_audit_pdf_text.py::TestTooMuchLineGrouping::test_each_kind_of_work_counts_towards_the_allowance.
_LINE_ADD_WORK = 10


def _uniq_counted(objs: object) -> object:
    """pdfminer's `uniq` (used in `group_textlines` only) that, inside `group_textlines` during a conversion, charges the
    lines gathered for one box, and `_LINE_ADD_WORK` more for each distinct one, which pdfminer then adds to the box."""
    budget = _INFLATE_BUDGET.get()
    if budget is None or budget.line_work is None:
        return _uniq_unbounded(objs)
    objs = objs if isinstance(objs, list) else list(objs)  # pdfminer passes its list of members
    _charge_line_work(budget, len(objs))
    return _charged_distinct(objs, budget)


def _charged_distinct(objs: list, budget: _InflateBudget) -> object:
    for obj in _uniq_unbounded(objs):
        _charge_line_work(budget, _LINE_ADD_WORK)
        yield obj


def _group_textlines_within(self: LTLayoutContainer, laparams: object, lines: list) -> object:
    """Replacement of pdfminer's `group_textlines`: during a conversion it runs with the work allowance of the layout (its own
    `_LINE_GROUPING_WORK` for the page's layout, the page's shared allowance for Form XObjects). If the allowance is spent,
    every line becomes a text box of its own (linear), those boxes are ordered without text-box grouping
    (`_group_few_textboxes`, `line_spent_layout`), and the page gets the warning of pages read without text-box grouping
    (`ungrouped_layouts`). The function is not copied."""
    budget = _INFLATE_BUDGET.get()
    if budget is None:
        yield from _group_all_textlines(self, laparams, lines)
        return
    figure = isinstance(self, LTFigure)
    budget.line_work = budget.figure_line_work if figure else _LINE_GROUPING_WORK
    try:
        boxes = list(_group_all_textlines(self, laparams, lines))
    except _LineGroupingSpent:
        boxes = None
    finally:
        if figure:
            # What this form left is what the next form of the page may spend (Pinned by:
            # test_audit_pdf_text.py::TestTooMuchLineGrouping::test_the_forms_drawn_on_a_page_share_one_allowance)
            budget.figure_line_work = max(budget.line_work, 0)
        budget.line_work = None
    budget.line_spent_layout = None
    if boxes is None:
        budget.ungrouped_layouts += 1
        budget.line_spent_layout = self
        boxes = []
        for line in lines:
            box = LTTextBoxHorizontal() if isinstance(line, LTTextLineHorizontal) else LTTextBoxVertical()
            box.add(line)
            if not box.is_empty():
                boxes.append(box)
    yield from boxes


# Plane cells the objects handed to one of pdfminer's planes may span together, at most (`_extend_coarsely`). An object is filed
# under every 50pt cell it covers, and the groups of text-box grouping cover the union of their boxes, so one character of size
# 200,000 in a form with a large BBox (859 bytes) took 8.6 seconds, two characters 100,000pt apart 1.6 seconds (both grow with the
# square of the size). 20,000 cells hold 7,000pt × 7,000pt at 50pt — an A0 poster is 3,300 cells. Pinned by:
# test_audit_pdf_text.py::TestTooMuchLineGrouping::test_far_apart_or_huge_characters_do_not_fill_the_plane_cell_by_cell.
_PLANE_CELLS = 20_000
_extend_unbounded = Plane.extend


def _extend_coarsely(self: Plane, objs: object) -> None:
    """`Plane.extend` that, during a conversion and on an empty plane, first widens the cells (doubling the 50pt size) until the
    union of the objects (within the plane) spans at most `_PLANE_CELLS` of them. The cells only index the objects — `find`
    still checks each object's box — so only the order in which `find` gives its objects can change, and only on planes whose
    objects span more than `_PLANE_CELLS` cells, which no page reaches (14,400pt square is 83,000 cells, but text spread over all
    of it is unknown in the corpus). The function is not copied."""
    if _INFLATE_BUDGET.get() is None or self._seq:
        _extend_unbounded(self, objs)
        return
    objs = list(objs)
    inside = [(max(self.x0, obj.x0), max(self.y0, obj.y0), min(self.x1, obj.x1), min(self.y1, obj.y1)) for obj in objs]
    inside = [box for box in inside if all(math.isfinite(value) for value in box) and box[0] <= box[2] and box[1] <= box[3]]
    if inside:
        width = max(box[2] for box in inside) - min(box[0] for box in inside)
        height = max(box[3] for box in inside) - min(box[1] for box in inside)
        while (width // self.gridsize + 2) * (height // self.gridsize + 2) > _PLANE_CELLS:
            self.gridsize *= 2
    _extend_unbounded(self, objs)


LTLayoutContainer.group_textlines = _group_textlines_within  # outside a conversion (no budget) it behaves as before
Plane.find = _find_counted
Plane.extend = _extend_coarsely
pdfminer_layout.uniq = _uniq_counted
# Fill opacity (ExtGState `/ca`). pdfminer does not read the `gs` operator (`do_gs` is an empty function), so a browser-printed
# `color: rgba(0,0,0,0.08)` watermark looked like black text, slipped past the faint-watermark check (`_faint_watermark`) and got
# into table cells as 'S AM P LE'. Only `/ca` is read from `gs` and attached to the graphics state (`copy` carries it over too so
# that `q`/`Q` save and restore it), and the fill colour of characters is replaced by the visible colour blended onto a white
# background — for characters only, during a conversion only. Transparency groups, soft masks and blend modes are not considered
# (known limitation).
# Pinned by: test_pdf.py::TestHorizontalWatermark::test_black_watermark_made_faint_by_transparency_is_dropped
_FILL_ALPHA = "_opendockit_fill_alpha"
_STROKE_ALPHA = "_opendockit_stroke_alpha"  # `/CA`, for the shapes nobody sees (`_paint_path_inside_its_clip`)
_copy_graphic_state = PDFGraphicState.copy


def _set_graphic_state(self: PDFPageInterpreter, name: object) -> None:
    """`gs` operator: reads only the opacity of fills `/ca` and of lines `/CA` from the resources' ExtGState dictionary
    (pdfminer reads nothing)."""
    try:
        states = resolve1(self.resources.get("ExtGState"))
        state = resolve1(states.get(getattr(name, "name", name))) if isinstance(states, dict) else None
        alphas = {name: resolve1(state.get(key)) for name, key in ((_FILL_ALPHA, "ca"), (_STROKE_ALPHA, "CA"))} if isinstance(
            state, dict) else {}
    except Exception:  # noqa: BLE001 — broken resources are drawn without opacity (same as before)
        return
    for name, alpha in alphas.items():
        if isinstance(alpha, int | float) and not isinstance(alpha, bool):
            setattr(self.graphicstate, name, min(max(float(alpha), 0.0), 1.0))


def _copy_with_fill_alpha(self: PDFGraphicState) -> PDFGraphicState:
    copied = _copy_graphic_state(self)
    for name in (_FILL_ALPHA, _STROKE_ALPHA):
        alpha = getattr(self, name, None)
        if alpha is not None:
            setattr(copied, name, alpha)
    clip = getattr(self, _CLIP, None)
    if clip is not None:
        setattr(copied, _CLIP, clip)
    return copied


def _blended_fill(state: PDFGraphicState) -> None:
    """Replaces the fill colour of a graphics state whose fill opacity is below 1 (the copy made for one character drawing) with
    the colour blended onto a white background (once only)."""
    alpha = getattr(state, _FILL_ALPHA, 1.0)
    if alpha >= 1.0 or getattr(state, "_opendockit_blended", False):
        return
    state._opendockit_blended = True
    colour = state.ncolor
    if isinstance(colour, int | float):
        state.ncolor = 1 - alpha * (1 - colour)
    elif isinstance(colour, tuple) and len(colour) == 3 and all(isinstance(value, int | float) for value in colour):
        state.ncolor = tuple(1 - alpha * (1 - value) for value in colour)
    elif isinstance(colour, tuple) and len(colour) == 4 and all(isinstance(value, int | float) for value in colour):
        state.ncolor = tuple(alpha * value for value in colour)  # for CMYK the amount of ink shrinks by the opacity


PDFPageInterpreter.do_gs = _set_graphic_state
PDFGraphicState.copy = _copy_with_fill_alpha


# The clipping paths a page sets, for the documents whose writer clips each table cell (`_pdf_clip_tables`): during the
# reading of such a document (`_CELL_CLIPS`), each clip that is a rectangle along the axes of the page is noted on the
# page's layout (`_CLIPS`, in pdfminer's coordinates, in drawing order). pdfminer reads the operators `W` and `W*` and
# does nothing; outside such a document that is still all that happens. A page notes `_MAX_CLIPS` at most.
# The writer whose clips are read (`pdf._clips_its_cells`: "hancom" or "word"), False for any other
_CELL_CLIPS: ContextVar[str | bool] = ContextVar("pdf_cell_clips", default=False)
_CLIPS = "_opendockit_clips"
_MAX_CLIPS = 20_000
_CLIP_PATH_MAX = 6  # a rectangle is `re` or `m l l l h` (pdfminer keeps both as five segments), at most with its closing line


def _note_clip(self: PDFPageInterpreter) -> None:
    """`W`, `W*`: notes the box of a clipping path set on the page itself (not inside a form XObject) that is a
    rectangle along the axes: one closed run of lines through its four corners in turn (`m l l l h`, as `re` is kept
    too). Two diagonals have the corners of a box and clip nothing like one."""
    if not _CELL_CLIPS.get():
        return
    try:
        path = self.curpath
        count = len(path)
        if not 4 <= count <= _CLIP_PATH_MAX or path[0][0] != "m" or path[1][0] != "l" or path[2][0] != "l" or path[3][0] != "l":
            return
        if count > 4 and (path[4][0] not in "lh" or (count > 5 and path[5][0] not in "lh")):
            return
        item = getattr(self.device, "cur_item", None)
        if not isinstance(item, LTPage):
            return
        a, b, c, d, e, f = self.ctm
        corners = [(round(a * x + c * y + e, 2), round(b * x + d * y + f, 2)) for _, x, y in path[:4]]
        (x0, y0), (x1, y1), (x2, y2), (x3, y3) = corners
        # each side runs along an axis, and the corner across is across on both
        if x0 == x2 or y0 == y2 or not ((x0 == x1 and y1 == y2 and x2 == x3 and y3 == y0)
                                        or (y0 == y1 and x1 == x2 and y2 == y3 and x3 == x0)):
            return
        noted = item.__dict__.setdefault(_CLIPS, [])
        if len(noted) < _MAX_CLIPS:
            noted.append((min(x0, x2), min(y0, y2), max(x0, x2), max(y0, y2)))
    except Exception:  # noqa: BLE001 — a clip that cannot be measured is one that is not noted
        return


# Text drawn outside the clipping path in force is not on the page: a spreadsheet draws the whole of a long cell and
# clips it to the cell, so the end of it lay among the letters of the next cell; a layout program leaves the text of a
# frame that was cropped away in the stream. pdfminer reads `W` and `W*` and does nothing.
#
# The clip is kept with the graphics state (`_CLIP`; `q` and `Q` save and restore it through `copy`), as the box of
# the points of the path, the control points of its curves too: the box is never smaller than the area the path
# leaves, so what lies outside the box lies outside the clip, whatever the shape or the winding rule. The path is the
# whole path as it stands when the operator that ends it comes (`n`, or one that paints it), not as it stood at `W`:
# `re W re n` clips to both rectangles (`_clip_wanted`, `_clipping`); a `W` whose path is never ended clips nothing.
# Under a matrix that turns or slants, the box is the box of the path's own box (`_path_box`, `_clip_to_path`).
# Each clip is cut to the one before it. A form XObject starts from the clip of its caller cut to its own /BBox
# (`_form_inside_its_clip`, `_state_inside_the_clip`).
#
# A character is dropped as it is drawn only when no part of it can lie inside the clip (`_outside_its_clip`): its
# box has no part inside, and neither has the reach of its font around its origin. The box pdfminer gives a character
# is not where its ink is. It is as high as the font size, from the descent of the font: the glyphs of a font of large
# delimiters (descent three times the size) are drawn 30pt above their boxes, and by their boxes the brackets and sums
# of every formula of a real paper were outside their clips, each of which a viewer shows. It is as wide as /Widths
# says, and a glyph may be wider. So the reach is the /FontBBox of the font (`_reach`). The ink of a glyph may also be
# a small part of its box: a writer that clips each hyphen to the stroke of it leaves a clip a fifteenth of the box
# high, so no share of the box inside is asked for, only that some part is. The upper third of a line cut by the edge
# of its frame is read by anybody (the last line of a notice, on a real page), and a sliver of a letter kept is what
# was kept before.
#
# A character that cannot be judged is kept: one of a font that does not say where its ink is (a /FontBBox that is
# not the box of a font, a Type3 font, a font written downwards), one without an advance unless it is a mark on a
# glyph that went (`_dropped_for_its_clip`; pdfminer draws a whole string of a font without widths on one spot), and
# one of a string pdfminer does not place where it is drawn (`_placed`).
#
# A space puts no ink on the page: it goes only with the glyphs it stands among (`_dropped_for_its_clip`). Text in
# the invisible render mode (`3 Tr`) is kept: it is the text layer of a scan, never shown, and a clip says nothing
# about it. The dropped characters of a page are counted on its layout (`_CLIPPED`), so that a page left with less
# text is not taken for one pdfminer could not read and handed to pdfium, which would bring the hidden text back
# (`pdf._read_page`). Known limitations: the clip that text itself adds (render modes 4 to 7) is not followed, and
# neither is a soft mask; a page read by pdfium keeps its clipped text; the clip is the one pdfminer reads, so where
# pdfminer reads the stream otherwise than a viewer (the data of an inline image ended early, a number written
# wrong), text a viewer shows can go.
# Pinned by: test_pdf_clipped_text.py (docs/decisions/pdf.md)
_CLIP = "_opendockit_clip"
_REACH = "_opendockit_reach"  # on a pdfminer font: (`_reach`)
_FORM_CLIP = "_opendockit_form_clip"
_FORM_BOX = "_opendockit_form_box"  # on the stream of a form: the corners of its /BBox and its /Matrix, or False
_SHOWN = "_opendockit_shown"  # on the figure of a form: the clip it was drawn under, cut to its box (`shown_box`)
_CLIP_WANTED = "_opendockit_clip_wanted"  # on an interpreter: `W` came and the path is not ended yet
_MEASURED = "_opendockit_measured_path"  # on an interpreter (`_path_box`)
_CLIPPED = "_opendockit_clipped"  # on the layout of a page: how many characters that are no space were dropped
_UNDRAWN = "_opendockit_undrawn"  # on the layout of a page: (x0, y0) of the characters drawn in a mode without ink (`_pdf_unseen`)
_OUTLINED = "_opendockit_outlined"  # the same of those drawn with a line round each letter
_INVISIBLE = 3
_NOTED_MODES = {_INVISIBLE: _UNDRAWN, 7: _UNDRAWN, 1: _OUTLINED, 2: _OUTLINED, 5: _OUTLINED, 6: _OUTLINED}
_Clip = tuple[float, float, float, float]


def _cut_to(clip: _Clip | None, box: _Clip) -> _Clip:
    if clip is None:
        return box
    return (max(clip[0], box[0]), max(clip[1], box[1]), min(clip[2], box[2]), min(clip[3], box[3]))


def _box_of(points: list[tuple[float, float]], ctm: tuple[float, ...]) -> _Clip | None:
    """The box of the points on the page, or None when one of them is no finite number."""
    a, b, c, d, e, f = ctm
    xs = [a * x + c * y + e for x, y in points]
    ys = [b * x + d * y + f for x, y in points]
    box = (min(xs), min(ys), max(xs), max(ys))
    return box if all(math.isfinite(value) for value in box) else None


def _clip_wanted(self: PDFPageInterpreter) -> None:
    """`W`, `W*`: the path being built will be the clip once it is painted (`_clipping`), and the clip is noted
    for a document whose writer clips each table cell (`_note_clip`)."""
    self.__dict__[_CLIP_WANTED] = True
    _note_clip(self)


def _path_box(self: PDFPageInterpreter) -> _Clip | None:
    """The box of the points of the current path, in the coordinates it was built in. A path is measured once: when
    it comes again grown (pdfminer does not end the path at `F`, so `re W F` over and over builds one path), only
    the segments added since are looked at (`_MEASURED`: the path, how many of its segments were measured, their
    box). 10,000 lines of `re W F` took over a minute."""
    path = self.curpath
    measured = self.__dict__.get(_MEASURED)
    if measured is not None and measured[0] is path and measured[1] <= len(path):
        done, box = measured[1], measured[2]
    else:
        done, box = 0, None
    if done < len(path):
        added = path[done:]  # a slice: `islice` would walk the path from its start each time
        xs = [segment[index] for segment in added for index in range(1, len(segment) - 1, 2)]
        ys = [segment[index] for segment in added for index in range(2, len(segment), 2)]
        if xs:
            box = (min(xs), min(ys), max(xs), max(ys)) if box is None else (
                min(box[0], min(xs)), min(box[1], min(ys)), max(box[2], max(xs)), max(box[3], max(ys)))
        self.__dict__[_MEASURED] = (path, len(path), box)
    return box


def _clip_to_path(self: PDFPageInterpreter) -> None:
    """Cuts the clip of the graphics state to the box of the current path (under a matrix that turns or slants, the
    box of that box). A path that cannot be measured leaves the clip as it was."""
    try:
        box = _path_box(self)
        if box is not None:
            x0, y0, x1, y1 = box
            box = _box_of([(x0, y0), (x1, y0), (x0, y1), (x1, y1)], self.ctm)
        if box is not None:
            state = self.graphicstate
            setattr(state, _CLIP, _cut_to(getattr(state, _CLIP, None), box))
    except Exception:  # noqa: BLE001 — a clip that cannot be measured is one that is not followed
        pass


def _clipping(paint: Callable[..., None]) -> Callable[..., None]:
    """The operator that ends a path, setting the clip first when `W` asked for it."""
    def painted(self: PDFPageInterpreter, *args: object) -> None:
        if self.__dict__.get(_CLIP_WANTED):
            self.__dict__[_CLIP_WANTED] = False
            _clip_to_path(self)
        paint(self, *args)
    return painted


_init_resources = PDFPageInterpreter.init_resources
# How many numbers a colour of a space takes where nothing says it: more than an operator can have, so that pdfminer leaves
# the colour as it was. Any guess would read black as white (`0 0 0 1` of a print profile, taken for a grey), and large white
# letters across other text are taken out as a watermark
_UNKNOWN_COUNT = 1000


def _resources_with_sound_colours(self: PDFPageInterpreter, resources: dict) -> None:
    """The resources of a content stream, with a colour space pdfminer can read in place of each one it cannot.

    An ICC profile has to say how many components it has (/N). A profile for print without it (/Alternate and /Range are
    there) raised in pdfminer, and the whole page was read without its tables, headings and accents for the sake of a
    colour. The number is read from what else the profile says; where nothing does, the colours of the space are passed
    over (Pinned by: test_pdf_colour_spaces.py)."""
    named = resolve1(resources)
    spaces = resolve1(named.get("ColorSpace")) if isinstance(named, dict) else None
    if isinstance(spaces, dict):
        sound = {key: _sound_space(spec) for key, spec in spaces.items()}
        if any(sound[key] is not spec for key, spec in spaces.items()):
            resources = {**named, "ColorSpace": sound}
    _init_resources(self, resources)


def _sound_space(spec: object) -> object:
    """`spec`, or the colour space to read in its place."""
    space = resolve1(spec)
    if not isinstance(space, list) or space and literal_name(resolve1(space[0])) != "ICCBased":
        return spec if space != [] else _space_of(None)
    profile = resolve1(space[1]) if len(space) > 1 else None
    if isinstance(profile, PDFStream) and type(profile.get("N")) is int and profile["N"] > 0:
        return spec
    return _space_of(_components(profile))


def _space_of(count: int | None) -> list:
    return [LIT("ICCBased"), PDFStream({"N": count or _UNKNOWN_COUNT}, b"")]


def _components(profile: object, *, nested: bool = False) -> int | None:
    """How many components an ICC profile has: its /N wherever it is written, else those of its /Alternate (a space, or
    a profile that says it: one step, as a profile may name itself), else half the numbers of its /Range. None if
    nothing says it."""
    if not isinstance(profile, PDFStream):
        return None
    count = resolve1(profile.get("N"))
    if type(count) is int and count > 0:
        return count
    other = resolve1(profile.get("Alternate"))
    parts = other if isinstance(other, list) else [other]
    name = resolve1(parts[0]) if parts else None
    if isinstance(name, PSLiteral):
        if name.name in _ALTERNATES:
            return PREDEFINED_COLORSPACE[name.name].ncomponents
        if name.name == "ICCBased" and len(parts) > 1 and not nested and (count := _components(resolve1(parts[1]), nested=True)):
            return count
    extent = resolve1(profile.get("Range"))
    return len(extent) // 2 or None if isinstance(extent, list) else None


# The spaces that say by their name how many components they have
_ALTERNATES = frozenset(("DeviceGray", "DeviceRGB", "DeviceCMYK", "CalGray", "CalRGB", "Lab"))


_init_state = PDFPageInterpreter.init_state
_do_xobject = PDFPageInterpreter.do_Do


def _state_inside_the_clip(self: PDFPageInterpreter, ctm: object) -> None:
    """The graphics state a content stream starts with: that of pdfminer, with the clip its caller left for it (a
    form XObject) or none (a page)."""
    _init_state(self, ctm)
    clip = getattr(self.device, _FORM_CLIP, None)
    if clip is not None:
        setattr(self.graphicstate, _CLIP, clip)


def _form_inside_its_clip(self: PDFPageInterpreter, xobjid_arg: object) -> None:
    """`Do`: a form XObject is drawn inside the clip in force cut to its own /BBox, and a picture that is a rule as
    that rule (`_draws_a_rule`). A form that is the picture of one character is that character (`_pdf_drawn_glyphs`)."""
    device = self.device
    before = getattr(device, _FORM_CLIP, None)
    clip = getattr(self.graphicstate, _CLIP, None)
    pixel = False
    glyph = None
    try:
        xobj = resolve1(self.xobjmap.get(literal_name(xobjid_arg)))
        if isinstance(xobj, PDFStream):
            glyph = drawn_glyph(self, literal_name(xobjid_arg), xobj)
            # (what pdfminer draws as a picture: `do_Do`)
            pixel = (xobj.get("Subtype") is LITERAL_IMAGE and "Width" in xobj and "Height" in xobj
                     and _draws_a_rule(self, xobj))
            placed = xobj.__dict__.get(_FORM_BOX)  # read once: a form may be drawn tens of thousands of times
            if placed is None:
                placed = False
                if xobj.get("Subtype") is LITERAL_FORM and "BBox" in xobj:
                    x0, y0, x1, y1 = (float(value) for value in list_value(xobj["BBox"]))
                    matrix = tuple(float(value) for value in list_value(xobj.get("Matrix", MATRIX_IDENTITY)))
                    if len(matrix) == 6:
                        placed = ([(x0, y0), (x1, y0), (x1, y1), (x0, y1)], matrix)
                xobj.__dict__[_FORM_BOX] = placed
            if placed:
                box = _box_of(placed[0], mult_matrix(placed[1], self.ctm))
                if box is not None:
                    clip = _cut_to(clip, box)
    except Exception:  # noqa: BLE001 — a box that cannot be measured clips nothing
        pass
    if glyph is not None:
        draw_glyph(self, glyph)
        return
    if pixel:
        _fill_unit_square(self)  # a rule drawn as a picture (`_is_painted_pixel`)
        return
    setattr(device, _FORM_CLIP, clip)
    held = _held(device)
    try:
        _do_xobject(self, xobjid_arg)
    finally:
        setattr(device, _FORM_CLIP, before)
    _note_where_shown(device, held, clip)


def _held(device: object) -> tuple[object, int] | None:
    """What the layout holds so far, where the next figure will be put."""
    item = getattr(device, "cur_item", None)
    objs = getattr(item, "_objs", None)
    return (item, len(objs)) if isinstance(objs, list) else None


def _note_where_shown(device: object, held: tuple[object, int] | None, clip: _Clip | None) -> None:
    """Notes on the figure pdfminer has made of a form the part of the page it was shown in (`shown_box`)."""
    if held is None or clip is None:
        return
    item, count = held
    objs = item._objs  # type: ignore[attr-defined]
    if getattr(device, "cur_item", None) is item and len(objs) == count + 1 and isinstance(objs[-1], LTFigure):
        objs[-1].__dict__[_SHOWN] = clip


def shown_box(figure: LTFigure) -> _Clip | None:
    """The part of the page a form was shown in, in pdfminer's coordinates: the clip in force where it was drawn, cut to
    its /BBox (the box of the path of `W`, never smaller than the real clip), or None when it was drawn under no clip
    and its box could not be measured. A paper that shows a part of a page of drawings includes the whole page as a form
    and clips it: the box pdfminer gives the figure is that of the whole page, lying over the text around the part shown
    (`_pdf_drawings._named_figures`)."""
    return figure.__dict__.get(_SHOWN)


_render_string = PDFTextDevice.render_string
_RENDER_MODE = "_opendockit_render_mode"
_RUN = "_opendockit_clipped_run"  # on a device, for the string being drawn under a clip (`_dropped_for_its_clip`)
_JUDGED = "_opendockit_judged"    # on a device: the font and the clip of the last glyph with an advance drawn under a clip, and whether it went
_PLACED = "_opendockit_placed"  # on a device: whether pdfminer places the string being drawn where it is drawn (`_placed`)
_REACH_LEAST = 0.5              # a /FontBBox narrower or lower than this share of the size is not the box of a font


def _render_string_with_its_mode(self: PDFTextDevice, textstate: object, *args: object, **kwargs: object) -> None:
    """Draws the string with the character spacing pdfminer leaves out (`_spacing_left_out`), and keeps on the device
    what `_outside_its_clip` and `_dropped_for_its_clip` need of the string and pdfminer does not hand to
    `render_char`: its render mode, whether it is placed where it is drawn, a run of its own for the spaces."""
    values = self.__dict__
    values[_RENDER_MODE] = getattr(textstate, "render", 0)
    values[_RUN] = None
    values[_PLACED] = _placed(textstate)
    spacing, leading = _spacing_left_out(textstate, args[0] if args else kwargs.get("seq"))
    if leading:
        _move_on(textstate, -spacing)
    _render_string(self, textstate, *args, **kwargs)
    if spacing:
        _move_on(textstate, spacing)


def _spacing_left_out(textstate: object, seq: object) -> tuple[float, bool]:
    """The character spacing pdfminer leaves out of a string, and whether it also adds one too early. The spacing
    (`Tc`) comes after every glyph. pdfminer adds it before every glyph but the first of a string, so the string ends
    one spacing short and the next string of the line starts that much short of where it is drawn: 65pt on a real
    equation set with `5.354 Tc`, 47pt in a real paper, a quarter of a point or more for 149,000 characters of 132
    among 3,258 real documents. And when a number of a `TJ` array comes before the first glyph, it adds the spacing
    before that glyph too, so the whole string stands one spacing on. (0.0, False) for a string with no glyph, no
    spacing, or a text state that cannot be read.
    Pinned by: test_pdf_string_spacing.py (docs/decisions/pdf-rows.md)"""
    try:
        spacing = float(textstate.charspace) * float(textstate.scaling) * 0.01
        font = textstate.font
        if not spacing or not math.isfinite(spacing) or font is None:
            return 0.0, False
        leading = False
        for piece in seq:
            if isinstance(piece, bytes):
                if piece and next(iter(font.decode(piece)), None) is not None:  # one byte of a two-byte font is no glyph
                    return spacing, leading
            elif isinstance(piece, int | float):
                leading = True
    except Exception:  # noqa: BLE001 — a string that cannot be read is drawn as pdfminer draws it
        pass
    return 0.0, False


def _placed(textstate: object) -> bool:
    """Whether pdfminer places the string where it is drawn. It gives a font of several bytes no word spacing, where
    a viewer adds it after a one-byte code 32, and a spacing that is no finite number places nothing: such a string
    is not judged against its clip (`_outside_its_clip`), and neither is one whose text state cannot be read."""
    try:
        font = textstate.font
        return (math.isfinite(float(textstate.charspace) * float(textstate.scaling))
                and not (textstate.wordspace and font is not None and font.is_multibyte()))
    except Exception:  # noqa: BLE001
        return False


def _move_on(textstate: object, by: float) -> None:
    """Moves the place the next glyph of the line is drawn at along its line: across, or for a font written downwards
    along the height, where pdfminer counts the advance of such a font (a positive spacing raises the number)."""
    x, y = textstate.linematrix
    textstate.linematrix = (x, y + by) if textstate.font.is_vertical() else (x + by, y)


def _apart(box: _Clip, clip: _Clip) -> bool:
    """Whether no part of the box lies inside the clip. A box at no place (not a number) is apart from nothing."""
    return box[2] < clip[0] or box[0] > clip[2] or box[3] < clip[1] or box[1] > clip[3]


def _reach(font: object) -> tuple[float, float, float, float] | None:
    """How far left, below, right and above the origin of a glyph the font may put ink, in units of its size: its
    /FontBBox, and below and above also the box pdfminer gives a character (the descent and one size above it). None
    for a font that does not say: one whose /FontBBox is not the box of a font (none, all zeros, `[0 0 1 1]`: less
    than `_REACH_LEAST` of the size across or upwards), a Type3 font (its glyphs are drawings in a space of their
    own), a font written downwards. Kept on the font."""
    reach = getattr(font, _REACH, None)
    if reach is None:
        reach = False
        try:
            if not isinstance(font, pdffont.PDFType3Font) and not font.is_vertical():
                left, below, right, above = (float(value) for value in font.bbox)
                left, right, below, above = left * font.hscale, right * font.hscale, below * font.vscale, above * font.vscale
                low = float(font.get_descent())
                if (right - left >= _REACH_LEAST and above - below >= _REACH_LEAST
                        and all(math.isfinite(value) for value in (left, below, right, above, low))):
                    reach = (min(left, 0.0), min(below, low), right, max(above, low + 1.0))
        except Exception:  # noqa: BLE001 — a font whose box cannot be read does not say
            pass
        setattr(font, _REACH, reach)
    return reach or None


def _outside_its_clip(char: LTChar, device: object, font: object, fontsize: float, scaling: float, rise: float) -> bool:
    """Whether the character was drawn to be seen and no part of it can lie inside the clip it was drawn under:
    neither its box nor the reach of its font around its origin (`_reach`). A character that cannot be judged is
    kept: one of a font that does not say where its ink is, one without a width (a font whose widths are not known:
    pdfminer draws the whole string on one spot), one of a string pdfminer cannot place (`_placed`)."""
    clip = getattr(char.graphicstate, _CLIP, None)
    if clip is None or not _apart((char.x0, char.y0, char.x1, char.y1), clip):
        return False
    values = device.__dict__
    if values.get(_RENDER_MODE, 0) == _INVISIBLE or not values.get(_PLACED, True) or not char.adv:
        return False
    try:
        reach = _reach(font)
        if reach is None:
            return False
        across = fontsize * scaling
        ends = (0.0, char.adv, reach[0] * across, reach[2] * across)
        left, right = min(ends), max(ends)
        low, high = reach[1] * fontsize + rise, reach[3] * fontsize + rise
        box = _box_of([(left, low), (right, low), (left, high), (right, high)], char.matrix)
    except Exception:  # noqa: BLE001 — a character whose reach cannot be measured is kept
        return False
    return box is not None and _apart(box, clip)


def _dropped_for_its_clip(device: object, objs: list, char: LTChar, font: object, fontsize: float, scaling: float,
                          rise: float) -> bool:
    """Takes the character just drawn (the last of `objs`) off the layout when it is outside its clip, and says so.
    A space puts no ink on the page, and a clip says nothing of it: it goes only with the glyphs it stands among. A
    space outside the clip goes when the glyph before it in its string went; before the first glyph of the string, when
    that glyph goes. A space after a glyph that stays is kept wherever it stands: the space that ends a line, drawn
    past the edge of its cell, is what tells that the next line starts a new word (15 of 124 real documents saved by
    Hangul have one)."""
    outside = _outside_its_clip(char, device, font, fontsize, scaling, rise)
    run = device.__dict__.get(_RUN)
    if run is None:
        # [whether the last glyph of the string went (None before the first), the spaces outside the clip before the first]
        run = device.__dict__[_RUN] = [None, []]
    if char._text.isspace():
        if not outside or run[0] is False:
            return False
        if run[0] is None:
            run[1].append(char)
            return False
        objs.pop()
        return True
    values = device.__dict__
    clip = getattr(char.graphicstate, _CLIP, None)
    if char.adv:
        values[_JUDGED] = (font, clip, outside)
    else:
        # A glyph with no advance of its own stands on the glyph before it (a Thai vowel or tone mark): the hidden half
        # of a real slide deck came out as its marks alone, a table of `ี ้ ิ ่`. It goes with that glyph when that glyph
        # was the last one with an advance drawn under this same clip, in its font, and went, and when its own box, a
        # line where it stands, is outside the clip too and it was drawn to be seen. Anything else is a glyph that
        # cannot be judged and stays (every glyph of a font without widths; a mark after a clip that has ended).
        judged = values.get(_JUDGED)
        outside = (judged is not None and judged[0] is font and judged[1] == clip and judged[2] and clip is not None
                   and values.get(_RENDER_MODE, 0) != _INVISIBLE and _apart((char.x0, char.y0, char.x1, char.y1), clip))
    leading, run[0], run[1] = run[1], outside, []
    if not outside:
        return False
    objs.pop()
    while leading and objs and objs[-1] is leading[-1]:
        objs.pop()
        leading.pop()
    page = device._stack[0] if device._stack else device.cur_item  # the page itself, from inside a form too
    page.__dict__[_CLIPPED] = page.__dict__.get(_CLIPPED, 0) + 1
    return True


PDFPageInterpreter.do_W = _clip_wanted
PDFPageInterpreter.do_W_a = _clip_wanted
for _operator in ("do_n", "do_S", "do_f", "do_F", "do_f_a", "do_B", "do_B_a"):  # `s`, `b` and `b*` go through these
    setattr(PDFPageInterpreter, _operator, _clipping(getattr(PDFPageInterpreter, _operator)))
PDFPageInterpreter.init_resources = _resources_with_sound_colours
PDFPageInterpreter.init_state = _state_inside_the_clip
PDFPageInterpreter.do_Do = _form_inside_its_clip


# A picture of one pixel whose data is longer than this many bytes is not one that draws a rule, and is not decoded
_PIXEL_DATA_MAX = 64
# ... and one stretched to more than this (pt) both across and down is an area, one stretched to no more either way a dot
_PIXEL_RULE_MAX = 3.0
_PIXEL = "_opendockit_pixel"  # on a picture: whether it is one painted pixel (read once: it may be drawn thousands of times)


def _is_painted_pixel(image: PDFStream) -> bool:
    """Whether a picture is a stencil mask (`/ImageMask true`) of one pixel that is painted: a rectangle filled with the
    current colour, whatever it is stretched to (PDF 32000-1 8.9.6.2).

    A mask with its one sample left unpainted draws nothing, and a picture of one pixel that is no mask has a colour of
    its own: both stay pictures, and so does a mask whose sample cannot be read."""
    painted = image.__dict__.get(_PIXEL)
    if painted is None:
        painted = False
        try:
            if (resolve1(image.get_any(("W", "Width"))) == 1 and resolve1(image.get_any(("H", "Height"))) == 1
                    and resolve1(image.get_any(("IM", "ImageMask"))) is True
                    and len(image.get_rawdata() or b"") <= _PIXEL_DATA_MAX):
                filters = image.get_filters()
                if all(name in LITERALS_FLATE_DECODE for name, _ in filters):
                    # Data without a filter is read as it lies: decoding keeps the stream for as long as the document
                    # is read, and a page may draw thousands of rules, each a stream of its own
                    data = (not filters and image.decipher is None and image.get_rawdata()) or image.get_data()
                    # the sample that is painted: 0, or 1 under `/Decode [1 0]`
                    decode = resolve1(image.get_any(("D", "Decode")))
                    marks = resolve1(decode[0]) if decode else 0
                    painted = data[0] >> 7 == marks  # the first bit of the first byte is the sample
        except Exception:  # noqa: BLE001 — a picture that cannot be read is left to the reader of pictures
            painted = False
        image.__dict__[_PIXEL] = painted
    return painted


def _draws_a_rule(interpreter: PDFPageInterpreter, image: PDFStream) -> bool:
    """Whether a picture drawn now is a rule: one painted pixel (`_is_painted_pixel`) stretched to no more than
    `_PIXEL_RULE_MAX` one way and to more the other. It is then drawn as the rectangle it is (`_fill_unit_square`) and
    not as a picture.

    dvips with Ghostscript paints every rule of a page as a mask of one pixel stretched to its length: read as
    pictures, no table of such a paper had a rule and no footnote its rule, in 84 of 11,653 real documents. A pixel
    stretched over an area is the ground of a slide or the box of a figure, and stays a picture: as rectangles those
    became the cells of tables that are none. One that stays small both ways is a dot of a plot or of a picture drawn
    dot by dot, tens of thousands on a page, and one stretched to nothing paints nothing.
    Pinned by: test_pdf_pixel_rules.py (docs/decisions/pdf-tables.md)"""
    if not _is_painted_pixel(image):
        return False
    try:
        a, b, c, d, x, y = (float(value) for value in interpreter.ctm)
        thin, long = sorted((math.hypot(a, b), math.hypot(c, d)))
        # (a pixel at no place, under a matrix that ran over, stays with the pictures, which are guarded against it)
        return 0.0 < thin <= _PIXEL_RULE_MAX < long and math.isfinite(a + b + c + d + x + y)
    except Exception:  # noqa: BLE001 — under a matrix that cannot be read it stays a picture
        return False


def _fill_unit_square(interpreter: PDFPageInterpreter) -> None:
    """Draws the rectangle a painted pixel is (`_is_painted_pixel`): the unit square under the matrix in force."""
    square = [("m", 0, 0), ("l", 1, 0), ("l", 1, 1), ("l", 0, 1), ("h",)]
    interpreter.device.paint_path(interpreter.graphicstate, False, True, False, square)


_IMAGE_CLIPS = "_opendockit_image_clips"  # on the layout of a page (`image_clips`)
_inline_image = PDFPageInterpreter.do_EI
_render_image = PDFPageAggregatorWithMarkedContent.render_image


def _inline_image_inside_its_clip(self: PDFPageInterpreter, obj: object) -> None:
    """`EI`: an inline image is drawn inside the clip in force, as one drawn by `Do` is (`_form_inside_its_clip`), and
    one that is a rule as that rule (`_draws_a_rule`)."""
    if isinstance(obj, PDFStream) and _draws_a_rule(self, obj):
        _fill_unit_square(self)
        return
    device = self.device
    before = getattr(device, _FORM_CLIP, None)
    setattr(device, _FORM_CLIP, getattr(self.graphicstate, _CLIP, None))
    try:
        _inline_image(self, obj)
    finally:
        setattr(device, _FORM_CLIP, before)


def _render_image_with_its_clip(self: PDFPageAggregatorWithMarkedContent, *args: object, **kwargs: object) -> None:
    """Notes on the layout of the page, for every picture drawn, its box and the clip it was drawn under (`image_clips`)."""
    _render_image(self, *args, **kwargs)
    try:
        figure = self.cur_item  # pdfminer opens a figure of the unit square around a picture
        page = self._stack[0] if self._stack else figure
        noted = page.__dict__.get(_IMAGE_CLIPS)
        if noted is None:
            noted = page.__dict__[_IMAGE_CLIPS] = []
        noted.append(((figure.x0, figure.y0, figure.x1, figure.y1), self.__dict__.get(_FORM_CLIP)))
    except Exception:  # noqa: BLE001 — a picture whose clip cannot be noted is one that is not clipped
        pass


def image_clips(layout: object) -> list[tuple[_Clip, _Clip | None]]:
    """(the box of a picture, the clip it was drawn under or None) for every picture of a page, in the order they were
    drawn, in pdfminer's coordinates: noted while the page was read, by the clip that is followed for its text (the
    box of the path of `W`, cut to the /BBox of each form; never smaller than the real clip). The page used to be
    interpreted a second time for it: 15% of the time of 60 real documents (docs/decisions/pdf.md)."""
    return list(layout.__dict__.get(_IMAGE_CLIPS, ()))


PDFPageInterpreter.do_EI = _inline_image_inside_its_clip
PDFPageAggregatorWithMarkedContent.render_image = _render_image_with_its_clip


_CLIP_SLACK = 2.0  # points a shape may stand out of its clip or of the page
_APART = 0.01  # two clips further apart than this have no part in common
_SEEN_ALPHA = 1 / 255  # the least opacity a page drawn in 256 shades shows anything of
_TEXT_AREA = 0.6  # of the page, across or upwards: the clip of its text is longer, one of a band or a tile is not
_THIN = 3.0  # a filled box no wider than this is a line
_PAINTING = "_opendockit_painting"  # on the device while it paints a path of several boxes, for which it calls itself
# On the layout of a page: the boxes of the lines and frames that ran off it and were cut to the clip, each as it was drawn and as it is seen
_CUT_OFF = "_opendockit_cut_off"
_GROUNDS = "_opendockit_grounds"  # on the device: the last white boxes that ran off the page (`_without_framed_grounds`), with their page
_paint_path = PDFPageAggregatorWithMarkedContent.paint_path


def _paint_path_inside_its_clip(self: PDFPageAggregatorWithMarkedContent, gstate: object, stroke: bool, fill: bool,
                                *args: object) -> None:
    """A shape outside the clip in force is not on the page, and one that runs off the page is cut to the clip.

    A web page printed to a PDF draws a table that goes on over several pages whole on each of them, from far above the
    page to far below it, and clips it to the space of the text. Read as drawn, the frame and the sides of the table ran on
    through the foot of the page: the line there ("2024 ... et al. ... 8 of 12") became a row of the table, and the rows
    of the page were found together with the frames around them.

    Only what runs off the page is cut, and only at a side of the clip inside the page: a cut box has a side there that the
    page does not show, and a page drawn in bands or tiles would get one through its words at every seam. For the same
    reason a clip that is not most of the page (`_TEXT_AREA`) cuts nothing along that way. The
    shapes are looked at when the whole path is painted: the device puts the tag of the path on the last shape there is,
    which would be the letter before it (Pinned by: test_pdf_clipped_shapes.py).

    What is painted wholly transparent is not on the page either. Google Slides draws a box of that kind under each of its
    texts, and their sides, each a little over or under the next, cut the rows of a table set in such texts to pieces
    (Pinned by: test_pdf_invisible_shapes.py)."""
    stroke = stroke and getattr(gstate, _STROKE_ALPHA, 1.0) >= _SEEN_ALPHA
    fill = fill and getattr(gstate, _FILL_ALPHA, 1.0) >= _SEEN_ALPHA
    if not stroke and not fill:
        return
    args = (stroke, fill, *args)
    clip = getattr(gstate, _CLIP, None)
    if clip is not None and max(clip[0] - clip[2], clip[1] - clip[3]) > _APART:
        return  # clips that have no part in common: nothing is seen, and a clip is followed as a box no smaller than itself
    shapes = getattr(self.cur_item, "_objs", None)
    if clip is None or shapes is None or self.__dict__.get(_PAINTING):
        _paint_path(self, gstate, *args)
        return
    before = len(shapes)
    self.__dict__[_PAINTING] = True
    try:
        _paint_path(self, gstate, *args)
    finally:
        self.__dict__[_PAINTING] = False
    if len(shapes) > before and clip[0] <= clip[2] and clip[1] <= clip[3]:
        page = self._stack[0] if self._stack else self.cur_item
        grounds, lines = [], []
        drawn = [(shape, shape.bbox) for shape in shapes[before:]]
        shapes[before:] = [shape for shape, _ in drawn if _cut_to_its_clip(shape, clip, page.bbox, grounds, lines)]
        cut_off = [(box, shape.bbox) for shape, box in drawn if shape.bbox != box]
        if cut_off:
            page.__dict__.setdefault(_CUT_OFF, []).extend(cut_off)
        if grounds or lines:
            known = self.__dict__.get(_GROUNDS)
            if known is None or known[0] is not page:
                known = self.__dict__[_GROUNDS] = (page, deque(maxlen=8))
            known[1].extend((ground, shapes, set()) for ground in grounds)
            _without_framed_grounds(known[1], lines)


def _cut_to_its_clip(shape: object, clip: _Clip, page: _Clip, grounds: list[object], lines: list[_Clip]) -> bool:
    """Cuts a box, or a line along an axis, that runs off the page to `clip`; False for a shape wholly outside the clip,
    which is to be left out. A white box wider than a line stays as it was drawn: it is a ground or a cell, and cut, two
    of them side by side would be the cells of a table. Such boxes are put in `grounds`, and in `lines` the box of each
    line that was cut, as it was drawn."""
    slack = _CLIP_SLACK + (shape.linewidth or 0) / 2 if shape.stroke else _CLIP_SLACK
    x0, y0, x1, y1 = shape.bbox
    if x0 > clip[2] + slack or x1 < clip[0] - slack or y0 > clip[3] + slack or y1 < clip[1] - slack:
        return False
    most = [clip[axis + 2] - clip[axis] >= _TEXT_AREA * (page[axis + 2] - page[axis]) for axis in (0, 1)]
    low = [side if long and own < edge - slack and side > edge + slack else -math.inf
           for long, own, side, edge in zip(most, (x0, y0), clip[:2], page[:2], strict=True)]
    high = [side if long and own > edge + slack and side < edge - slack else math.inf
            for long, own, side, edge in zip(most, (x1, y1), clip[2:], page[2:], strict=True)]
    if not any(map(math.isfinite, (*low, *high))):
        return True
    if isinstance(shape, LTRect):
        if not shape.stroke and min(x1 - x0, y1 - y0) > _THIN and _is_white(shape.non_stroking_color):
            grounds.append(shape)
            return True
    elif not isinstance(shape, LTLine) or x0 != x1 and y0 != y1:
        return True
    if min(x1 - x0, y1 - y0) <= _THIN:
        lines.append(shape.bbox)
    shape.pts = [(min(max(x, low[0]), high[0]), min(max(y, low[1]), high[1])) for x, y in shape.pts]
    shape.set_bbox(get_bound(shape.pts))
    shape.original_path = [("m" if index == 0 else "l", point) for index, point in enumerate(shape.pts)] + (
        [("h",)] if isinstance(shape, LTRect) else [])
    return True


def _without_framed_grounds(grounds: Iterable[tuple[object, list, set[int]]], lines: list[_Clip]) -> None:
    """Takes out each white box that ran off the page (`grounds`: the box, the shapes it is among, its sides seen so far)
    once two opposite sides of it are drawn as `lines`: those are cut to the clip and show where the box is, and its own
    sides went on through the foot of the page. Any other white box stays: white cells may be all there is of a table."""
    for ground, shapes, sides in grounds:
        for line in lines:
            across = 0 if line[2] - line[0] <= line[3] - line[1] else 1
            sides.update(side for side in (across, across + 2) if abs(line[side] - ground.bbox[side]) <= _THIN)
        if {0, 2} <= sides or {1, 3} <= sides:
            index = next((index for index in range(len(shapes) - 1, -1, -1) if shapes[index] is ground), None)
            if index is not None:
                del shapes[index]


PDFPageAggregatorWithMarkedContent.paint_path = _paint_path_inside_its_clip
PDFTextDevice.render_string = _render_string_with_its_mode


_type3_font_init = pdffont.PDFType3Font.__init__
# A Type 3 font whose box is more of its sizes high than this, in units not much smaller than a size, counts its glyphs in the dots
# of a printer. (The box of Cambria is 5.6 sizes high: its units are thousandths.)
_BOX_IN_SIZES, _A_DOT_LEAST = 5.0, 0.1
# How high a letter stands, in sizes, in the typefaces of TeX and within 5 % in Times
_TOPS_OF_LETTERS = {**dict.fromkeys("bdhkl", 0.694), **dict.fromkeys("BDEFHIKLMNPRTUVWXYZ", 0.683), **dict.fromkeys("0123456789", 0.66),
                    **dict.fromkeys("mnruvwxyz", 0.436), **dict.fromkeys("aceopqs", 0.448), **dict.fromkeys("CGOS", 0.705)}
# How wide the marks of a sentence are, in sizes
_WIDTH_OF_A_MARK = {**dict.fromkeys(".,:;", 0.278), "-": 0.333}
# Of a font: how many letters are asked, and how long the stream of a glyph may be. The picture of a letter is some hundred bytes.
_LETTERS_ASKED, _GLYPH_BYTES = 24, 4096
_NAMES_OF_A_FONT = 1024
_BOX_OF_A_GLYPH = re.compile(rb"\s*(?:[-+\d.]+\s+){3}([-+\d.]+)\s+[-+\d.]+\s+([-+\d.]+)\s+d1\b")
# On a Type 3 font: its size in the units of text space at which pdfminer takes it to be one high, negative when it is drawn on its head
_SIZE_IN_DOTS = "_opendockit_size_in_dots"


def _measure_dots(font: pdffont.PDFType3Font, spec: dict) -> None:
    """Notes how large a Type 3 font is whose glyphs are drawn in the dots of a printer, and takes its widths and its descent in sizes.

    A paper made by dvips and Distiller has its letters as pictures of 300 or 600 dots an inch, in
    fonts of /FontMatrix [1 0 0 -1 0 0] shown at a size of 1 through a matrix of 0.12. pdfminer asks neither the font's matrix nor its
    box for the height of a character: a letter of ten points was 0.12 high and stood on its head. Every line of such a paper was a
    paragraph, no heading was found, and columns of single letters became tables ('| P r o v e n |').
    The size is the middle one of what the tops of the letters say, by the box each glyph states for itself (`d1`), else of what
    the widths of the marks of a sentence say, else the height of the font's box. Left as they are: fonts whose box is at most
    `_BOX_IN_SIZES` sizes high (pdfTeX, matplotlib, LibreOffice) or whose units are small parts of a size (`_A_DOT_LEAST`), one that is
    turned or slanted by its matrix, and one whose box does not fit its letters or its widths: it says nothing true of its size.
    Pinned by: test_pdf_printer_dots.py (docs/decisions/pdf-fonts.md)"""
    (a, b, c, d), (_, low, _, high) = font.matrix[:4], font.bbox
    if b or c or a < _A_DOT_LEAST or abs(d) < _A_DOT_LEAST or not _BOX_IN_SIZES < (high - low) * abs(d) < math.inf or abs(low) > high:
        return
    size = _size_by_its_glyphs(font, spec) or high - low
    # (a box holds the glyphs in use alone, a hyphen or a brace of three sizes; the widest glyph is no hair)
    if not 0.03 * size < high - low < 5 * size or not 0.1 * size < max(font.widths.values(), default=0) < 10 * size:
        return
    font.hscale, font.vscale = a / (size * abs(d)), 1 / size
    setattr(font, _SIZE_IN_DOTS, size * d)
    _take_the_signs_of_tex(font, spec, size)


def _names_of_glyphs(spec: dict) -> dict[int, str]:
    """The glyph of each code of a Type 3 font."""
    names: dict[int, str] = {}
    code = 0
    for entry in map(resolve1, resolve1(resolve1(spec["Encoding"])["Differences"])[:_NAMES_OF_A_FONT]):
        if isinstance(entry, int):
            code = entry
        else:
            names[code] = literal_name(entry)
            code += 1
    return names


def _box_of_a_glyph(glyph: object) -> tuple[float, float] | None:
    """From where to where up the line a glyph reaches, by what it states (`d1`)."""
    glyph = resolve1(glyph)
    drawn = (glyph.data if glyph.rawdata is None else glyph.rawdata) if isinstance(glyph, PDFStream) else None
    box = _BOX_OF_A_GLYPH.match(glyph.get_data()[:200]) if drawn and len(drawn) <= _GLYPH_BYTES else None
    return (float(box[1]), float(box[2])) if box is not None else None


# The characters Computer Modern has at other codes than ASCII, or where ASCII has none (TeX's OT1): the least and the greatest width,
# and from where at least to where up the line the glyph reaches, in sizes
_TEX_SIGNS = {11: ("ff", 0.5, 0.78, -0.3, 0.65), 12: ("fi", 0.48, 0.74, -0.3, 0.65), 13: ("fl", 0.48, 0.74, -0.3, 0.65),
              14: ("ffi", 0.73, 1.1, -0.3, 0.65), 15: ("ffl", 0.73, 1.1, -0.3, 0.65), 92: ("\u201c", 0.4, 0.7, 0.3, 0.6),
              123: ("\u2013", 0.4, 0.7, 0.18, 0.2), 124: ("\u2014", 0.8, 1.3, 0.18, 0.2), 34: ("\u201d", 0.4, 0.7, 0.3, 0.6)}
# An `i`, a full stop or a comma is narrower than the first of these in every font but those of a typewriter; a full stop and a comma
# reach no higher than the second, and a glyph that reaches lower than the third hangs under the line, in sizes
_NARROW, _TOP_OF_A_STOP, _UNDER_THE_LINE = 0.42, 0.2, -0.1
_DIGITS_OF_36 = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"


def _take_the_signs_of_tex(font: pdffont.PDFType3Font, spec: dict, size: float) -> None:
    """Gives a font of text of TeX counted in dots (`_measure_dots`) its ligatures, opening quotes and dashes.

    dvips and Distiller name a glyph by its number ('AC' or '#0C' for 12), so pdfminer read the code as if it were ASCII: 'first' was 'rst',
    'efficient' 'eÆcient' (the name 'AE' of 14 is that of a letter), an opening quote a backslash and a dash a brace.
    Each glyph has to be as wide and to stand as high as the sign in Computer Modern. Left as they are: a font of a typewriter, which has
    straight quotes and arrows at those codes, and is known by an `i`, a full stop or a comma that is not narrow; a glyph that hangs under
    the line, as the ligatures of italics do, where the `f` of the font does not (small capitals have arrows there), or no full stop or
    comma lies on the line at its code (formulas have a beta there, as large as 'fi'); and the straight quote of a font without another
    of these signs, which may be of an encoding that has one.
    Pinned by: test_pdf_printer_dots.py::TestSignsOfTex (docs/decisions/pdf-fonts.md)"""
    if "ToUnicode" in spec or not any(0 < font.widths.get(ord(character), 0) < _NARROW * size for character in "il.,"):
        return
    names, glyphs = _names_of_glyphs(spec), resolve1(spec["CharProcs"])
    signs: dict[int, str] = {}

    def box_at(code: int) -> tuple[float, float]:
        low, high = _box_of_a_glyph(glyphs.get(names.get(code))) or (0.0, math.inf)
        return low / size, high / size

    of_italics = box_at(ord("f"))[0] < _UNDER_THE_LINE and min(box_at(ord("."))[1], box_at(ord(","))[1]) < _TOP_OF_A_STOP
    for code, (sign, least, most, lowest, highest) in _TEX_SIGNS.items():
        name = names.get(code)
        if name not in (chr(code), f"#{code:02X}", chr(65 + code // 36) + _DIGITS_OF_36[code % 36]) or code == ord('"') and not signs:
            continue
        low, high = box_at(code)
        if (least <= font.widths.get(code, 0) / size <= most and lowest <= low and highest <= high < math.inf
                and (low > _UNDER_THE_LINE or of_italics)):
            signs[code] = sign
    font.cid2unicode = {**font.cid2unicode, **signs}  # (a new one: fonts of one encoding share it)


def _size_by_its_glyphs(font: pdffont.PDFType3Font, spec: dict) -> float:
    """The size of a Type 3 font in the units of its glyphs, 0 when nothing says it."""
    names = _names_of_glyphs(spec)
    glyphs = resolve1(spec["CharProcs"])
    by_letters, by_marks = [], []
    for code, name in names.items():
        text = font.cid2unicode.get(code, "")
        if text in _WIDTH_OF_A_MARK:
            by_marks.append(font.widths.get(code, 0) / _WIDTH_OF_A_MARK[text])
        elif text in _TOPS_OF_LETTERS and len(by_letters) < _LETTERS_ASKED and (box := _box_of_a_glyph(glyphs.get(name))):
            by_letters.append(box[1] / _TOPS_OF_LETTERS[text])
    sizes = sorted(size for size in by_letters or by_marks if size > 0)
    return sizes[len(sizes) // 2] if sizes else 0.0


def _in_sizes(arguments: tuple, font: object) -> tuple:
    """The arguments of `render_char` for a font measured by `_measure_dots`: its size, and the matrix that sets it on its feet."""
    size = getattr(font, _SIZE_IN_DOTS)
    matrix, _, fontsize, scaling, rise, *others = arguments
    if size < 0:
        a, b, c, d, e, f = matrix
        matrix, rise = (a, b, -c, -d, e, f), -rise
    return matrix, font, fontsize * abs(size), scaling, rise, *others
# The name matplotlib gives a glyph its font has no name for: 'uni' and the number of the glyph in eight digits, at most FFFF. As
# the name of characters it would say U+0000 and another one, which nobody writes
_GLYPH_NUMBER_NAME = re.compile(r"uni0000[0-9a-fA-F]{4}")


def _characters_of_its_codes(spec: dict) -> dict[int, str] | None:
    """The characters of a Type3 font whose codes are Latin-1 and whose glyph names say otherwise, None for any other font.

    matplotlib before 3.11 writes the text of a figure so (its fonts 'of type 3', the default): each code is the character, and
    the name of a glyph the font does not name is its number, `uni00000037` for the 'T' of Times New Roman. pdfminer read
    the names, and the labels of a chart came out as other letters and control characters ('7;7' for 'TXT'; '0.25' as
    nothing). Asked of a font without /ToUnicode, all of whose glyphs are named so, with codes from the space to FF: Ghostscript
    counts the codes of the same names up from 0, where they say nothing (Pinned by: test_pdf_glyph_number_names.py)."""
    try:
        encoding = resolve1(spec.get("Encoding"))
        named = resolve1(encoding.get("Differences")) if isinstance(encoding, dict) and "ToUnicode" not in spec else None
        codes: list[int] = []
        code = 0
        for entry in (resolve1(entry) for entry in named or ()):
            if isinstance(entry, int):
                code = entry
                continue
            if _GLYPH_NUMBER_NAME.fullmatch(literal_name(entry)) is None:
                return None
            codes.append(code)
            code += 1
    except Exception:  # noqa: BLE001 — an encoding that cannot be read says nothing
        return None
    if not codes or min(codes) < 0x20 or max(codes) > 0xFF:
        return None
    return {code: chr(code) for code in codes}


def _type3_font_with_descriptor_descent(self: pdffont.PDFType3Font, rsrcmgr: object, spec: dict) -> None:
    """Takes a Type3 font's descent from the Descent of its font descriptor (FontDescriptor). If missing or 0, the bottom of FontBBox
    as pdfminer does.

    pdfminer takes the bottom of a Type3 character box from the bottom of FontBBox. When LibreOffice exports a variable font
    ('Noto Sans KR'), only the digits are Type3 (FontBBox -1.05em, Descent -0.288em), so they sat 0.78em below characters of other
    fonts on the same baseline, and a table cell split into 'Total<br>450' and a paragraph into '검 / . / 토'
    (Pinned by: test_pdf_fonts.py::TestType3DigitsOnALine). A Type3 font descriptor's values are in glyph space units.

    Descent is used only when it lies between the bottom of FontBBox and 0; a value outside that which falls inside once divided by
    1000 is taken as written in 1000 units. Some generator writes Descent in 1000 units (-288) for a font whose glyph space is text
    space (FontMatrix [1 0 0 1 0 0]), which made the descent -288em, moved the character boxes off the page and made the digits
    vanish without a warning (Pinned by: test_pdf_round44.py::TestType3DescentInTheWrongUnit).
    If neither applies, the pdfminer value (bottom of FontBBox) stays.

    The characters are those of the codes where the glyphs are named by number (`_characters_of_its_codes`)."""
    _type3_font_init(self, rsrcmgr, spec)
    self.cid2unicode = _characters_of_its_codes(spec) or self.cid2unicode
    _take_the_descent(self, spec)
    with contextlib.suppress(Exception):  # (a font that cannot be measured is read as pdfminer reads it)
        _measure_dots(self, spec)


def _take_the_descent(self: pdffont.PDFType3Font, spec: dict) -> None:
    """The part of `_type3_font_with_descriptor_descent` about the descent."""
    try:
        descriptor = resolve1(spec.get("FontDescriptor"))
        descent = resolve1(descriptor.get("Descent")) if isinstance(descriptor, dict) else None
    except Exception:  # noqa: BLE001 — with a broken font descriptor the pdfminer value is kept
        return
    if not isinstance(descent, int | float) or isinstance(descent, bool) or not math.isfinite(descent) or not descent:
        return
    lowest = self.descent  # bottom of FontBBox as taken by pdfminer
    if not isinstance(lowest, int | float) or lowest >= 0:
        return
    # Dividing by 1000 is tried only for fonts whose glyph space is roughly em units (FontMatrix scale 0.1 or more) — not for a
    # large Descent in a 1000-unit font
    candidates = (-abs(float(descent)), -abs(float(descent)) / 1000) if self.vscale >= 0.1 else (-abs(float(descent)),)
    for candidate in candidates:
        if lowest <= candidate:
            self.descent = candidate
            return


pdffont.PDFType3Font.__init__ = _type3_font_with_descriptor_descent


class _EncodingCMap(CMap):
    """Table holding an embedded encoding CMap stream (character code bytes → CID). pdfminer's `CMapParser` is meant for ToUnicode
    and passes a cidrange on as `add_cid2unichr(CID, code bytes)` — here it is taken as code → CID. When a 1-byte code and a 2-byte
    code starting with it collide, the one that came first is kept. `codes` is the same table flattened to (code bytes → CID)
    (`_cid_font_with_code_keyed_unicode`)."""

    def __init__(self) -> None:
        super().__init__()
        self.codes: dict[bytes, int] = {}

    def add_cid2unichr(self, cid: int, code: object) -> None:
        if not isinstance(code, bytes) or not code or not isinstance(cid, int):
            return
        table = self.code2cid
        for byte in code[:-1]:
            table = table.setdefault(byte, {})
            if not isinstance(table, dict):
                return
        if not isinstance(table.get(code[-1]), dict):
            table[code[-1]] = cid
            self.codes[code] = cid


class _EncodingCMapParser(CMapParser):
    """`CMapParser` that reads cidchar as (code bytes, CID). pdfminer unpacks cidchar pairs in (CID, code) order and skips them
    all. The other keywords (including the range expansion bound `_bounded_cmap_keyword`) are unchanged."""

    def do_keyword(self, pos: int, token: object) -> None:
        if token is not self.KEYWORD_ENDCIDCHAR:
            super().do_keyword(pos, token)
            return
        for code, cid in choplist(2, [obj for _, obj in self.popall()]):
            self.cmap.add_cid2unichr(cid, code)


def _embedded_cmap(stream: PDFStream) -> CMap | None:
    """Table read from a CMap stream embedded as the encoding. None if it cannot be read or is empty."""
    cmap = _EncodingCMap()
    try:
        _EncodingCMapParser(cmap, BytesIO(stream.get_data())).run()
    except Exception:  # noqa: BLE001 — a broken stream stays an empty CMap as in pdfminer (`_check_budget` notices an exceeded limit)
        return None
    return cmap if cmap.code2cid else None


# Predefined CMaps that pdfminer ships without the table Adobe builds them on (`usecmap`), and that table. They hold only what
# they change of it: the half-width Latin letters, and in the vertical one the marks and small kana that stand upright.
_CMAP_BUILT_ON = {"UniJIS-UCS2-HW-H": "UniJIS-UCS2-H", "UniJIS-UCS2-HW-V": "UniJIS-UCS2-H",
                  "ETenms-B5-H": "ETen-B5-H", "ETenms-B5-V": "ETen-B5-H"}
_cmap_data = CMapDB._load_data


def _fill(table: dict, base: dict) -> None:
    """Adds to a table of codes (byte → CID, or → the table of the next byte) the codes only `base` has."""
    for byte, below in base.items():
        if not isinstance(below, dict):
            table.setdefault(byte, below)
        elif isinstance(inner := table.setdefault(byte, {}), dict):
            _fill(inner, below)


# What no name of a CMap holds: the 148 pdfminer ships are letters, digits and hyphens.
_NOT_IN_A_CMAP_NAME = re.compile(r"[\\/:]")
_OWN_CMAP_FOLDER = os.path.join(os.path.dirname(pdffont.__file__), "cmap")


def _cmap_file(name: str) -> object:
    """`CMapDB._load_data(name)`, for a name that is a file name, and on Windows from pdfminer's own folder.

    The name comes from the document: the /Encoding of a font, and for the table to Unicode the Registry and Ordering of
    its /CIDSystemInfo. pdfminer joins it to each of its folders and asks the file system about the result
    (`os.path.realpath`) before it checks that the result is inside the folder.

    A name that is a path of its own is so looked up as that path, and on Windows `\\\\host\\share\\x` is a connection to
    `host`: Windows tries SMB and then WebDAV, offering the user's credentials, and waits for the answer. Measured on
    Windows 11 with an address no network routes: a PDF of 873 bytes with one such font took 42 s to convert, with
    connections tried to ports 445 and 80 of the address. `convert` is offline, and a name with a separator or a colon
    names no CMap, so it is refused before anything is asked, on every system, as a CMap that is not there
    (Pinned by: test_pdf_fonts.py::TestCMapNamesFromTheDocument).

    pdfminer looks in `CMAP_PATH` first, `/usr/share/pdfminer/` when it is not set, and then in its own folder. On Windows
    that default is `\\usr\\share\\pdfminer` of the current drive, which any user of the machine may create (`C:\\` lets
    authenticated users add folders), so one user could change the characters every other user's PDFs come out with: with
    a table put there, `100만` of a Korean PDF came out as `900만`. On Windows it is not looked in: a CMap is read from
    pdfminer's own folder, as `_load_data` reads it. Where `CMAP_PATH` is set the folders are pdfminer's, as before: that
    is the choice of whoever runs the process. Elsewhere nothing changes: `/usr/share` is the administrator's there
    (Pinned by: test_pdf_fonts.py::TestCMapNamesFromTheDocument::test_the_folder_any_user_can_make_is_not_looked_in_windows).
    """
    name = name.replace("\0", "")   # as pdfminer takes it
    if _NOT_IN_A_CMAP_NAME.search(name):
        raise CMapDB.CMapNotFound(name)
    if os.name != "nt" or "CMAP_PATH" in os.environ:
        return _cmap_data(name)
    path = os.path.join(_OWN_CMAP_FOLDER, f"{name}.json.gz")
    if not os.path.exists(path):
        raise CMapDB.CMapNotFound(name)
    with gzip.open(path, "rt", encoding="utf-8") as file:
        data = json.load(file)
    for key in ("CID2UNICHR_H", "CID2UNICHR_V"):
        if key in data:
            data[key] = {int(cid): char for cid, char in data[key].items()}
    if data.get("CODE2CID"):
        data["CODE2CID"] = CMapDB._convert_code2cid_keys(data["CODE2CID"])
    return type(str(name), (), data)


def _cmap_data_with_its_base(name: str) -> object:
    """`CMapDB._load_data` with the four predefined CMaps of `_CMAP_BUILT_ON` made whole.

    pdfminer's copies hold 96, 347, 95 and 125 codes of 9,772 and 13,961, and a code a CMap does not hold is skipped: of a
    Japanese bill set in MS Mincho (not embedded, UniJIS-UCS2-HW-V) only digits and marks came out, with no warning, and of
    Chinese in ETenms-B5-H the second bytes of the characters, read as Latin letters. With the codes of the base each is the
    CMap Adobe publishes, code for code; what it holds itself stays. Every other CMap is loaded as before
    (Pinned by: test_pdf_fonts.py::TestCMapWithoutItsBase)."""
    data = _cmap_file(name)
    base = _CMAP_BUILT_ON.get(name)
    if base is not None:
        _fill(data.CODE2CID, CMapDB.get_cmap(base).code2cid)
    return data


CMapDB._load_data = staticmethod(_cmap_data_with_its_base)


_cid_font_cmap = pdffont.PDFCIDFont.get_cmap_from_spec


def _cmap_or_embedded(self: pdffont.PDFCIDFont, spec: dict, strict: bool) -> object:
    """Encoding CMap of a CID font. Even when /Encoding is a stream, pdfminer only looks up a predefined CMap by the CMapName inside
    it and, if there is none, uses an empty CMap, so not one character of that font came out. WeasyPrint embeds the code → CID table
    as a stream for OTF (CFF) Korean fonts (`/WP-Encod-0`) — 4,117 Hangul characters out of the 4,476 characters of an exam paper
    PDF vanished without a warning (Pinned by: test_pdf_round48.py::TestEmbeddedEncodingCMap). When the lookup by name fails and it
    is a stream, that table is read. If it is still empty, the document being converted is told so that each page is compared with
    pdfium (`_UNDECODED_TEXT_RATIO`)."""
    cmap = _cid_font_cmap(self, spec, strict)
    if type(cmap) is not CMap or cmap.code2cid:
        return cmap
    try:
        stream = resolve1(spec.get("Encoding"))
    except Exception:  # noqa: BLE001 — with a broken reference pdfminer's empty CMap stays
        stream = None
    embedded = _embedded_cmap(stream) if isinstance(stream, PDFStream) else None
    if embedded is not None:
        return embedded
    budget = _INFLATE_BUDGET.get()
    if budget is not None:
        budget.undecoded_fonts = True
    return cmap


pdffont.PDFCIDFont.get_cmap_from_spec = _cmap_or_embedded


_add_cid2unichr = FileUnicodeMap.add_cid2unichr


def _add_cid2unichr_of_one_byte(self: FileUnicodeMap, cid: int, code: object) -> None:
    """A destination of a ToUnicode map written as one byte is the character of that number.

    A destination is UTF-16BE, two bytes at least, and pdfminer decodes it so: one byte is half a character and came
    out as nothing. The scanner software of Canon (IJ Scan Utility) writes the text it recognised over the picture of
    the page in a font whose map is `<00> <7f> <00>`, the codes 0 to 127 to the characters 0 to 127 with one byte for
    the first of them: every letter and digit of such a scan was read as nothing and only the letters past 127, which
    the map lists in full, came out ('éúééú á ő é' for a menu in Hungarian, English and German), with no warning.
    pdfium and poppler read the byte as the number it is (Pinned by: test_pdf_fonts.py::TestToUnicodeOfOneByte)."""
    _add_cid2unichr(self, cid, code[0] if isinstance(code, bytes) and len(code) == 1 else code)


FileUnicodeMap.add_cid2unichr = _add_cid2unichr_of_one_byte
_cid_font_init = pdffont.PDFCIDFont.__init__
_truetype_font_init = pdffont.PDFTrueTypeFont.__init__
# A font of text whose /Descent is deeper than this part of the size is given the one after it
_DEEP_DESCENT, _USUAL_DESCENT = 0.45, 0.22


def _with_the_descent_of_text(font: pdffont.PDFFont) -> None:
    """Lifts the boxes of the characters of a font whose /Descent is that of its deepest glyph.

    pdfminer sets the box of a character one size high from the descent. Fonts for Chinese typesetting (E-BZ, -1.03 of the size), Source
    Han and Noto (-1.05) and Cambria (-2.5, for the brackets of its formulas) say how deep any glyph of the whole font goes, so the
    digits and marks set in them lay most of a size under the letters beside them and became lines of their own. Of every kind but Type 3,
    for one typeface may be embedded as two kinds and was torn apart with one of them lifted. Not the fonts of signs and of large signs of
    TeX (CMSY, CMEX): theirs do hang from the line, and are placed by their row.
    Pinned by: test_pdf_fonts.py::TestADescentOfTheDeepestGlyph (docs/decisions/pdf-fonts.md)"""
    try:
        deep = font.descent * font.vscale < -_DEEP_DESCENT
    except OverflowError:  # a whole number of hundreds of digits
        deep = True
    if deep and _formula_font(font.fontname) not in (_SIGNS, _LARGE):
        font.descent = -_USUAL_DESCENT / font.vscale


def _truetype_font_with_the_descent_of_text(self: pdffont.PDFTrueTypeFont, *args: object) -> None:
    """`_with_the_descent_of_text` for a font of single bytes."""
    _truetype_font_init(self, *args)
    _with_the_descent_of_text(self)


pdffont.PDFTrueTypeFont.__init__ = _truetype_font_with_the_descent_of_text


def _with_the_characters_of_cambria(font: pdffont.PDFCIDFont, spec: dict) -> None:
    """Gives Word's font of formulas the characters its glyph numbers say, where the file says them wrong (`_pdf_cambria`)."""
    said = font.unicode_map
    if type(said) is not FileUnicodeMap or "CambriaMath" not in str(getattr(font, "basefont", "")).replace(" ", ""):
        return
    if type(font.cmap) is not IdentityCMap or isinstance(resolve1(spec.get("CIDToGIDMap")), pdftypes.PDFStream):
        return  # its numbers are not those of the glyphs
    font.unicode_map = FileUnicodeMap()
    font.unicode_map.cid2unichr = _characters_of_cambria(said.cid2unichr)


def _cid_font_with_code_keyed_unicode(self: pdffont.PDFCIDFont, rsrcmgr: object, spec: dict, *args: object) -> None:
    """A font that uses an embedded encoding CMap (`_EncodingCMap`) together with ToUnicode uses the character code itself as the
    character number, and its character widths (/W, /W2) are re-keyed to that code.

    By the specification ToUnicode maps character code → character, but pdfminer looks it up by the CID the CMap gave. When the
    embedded table gives a CID different from the code, the character became `(cid:n)` and was deleted, and a fallback font without
    Hangul glyphs (DejaVu) sends hundreds of Hangul codes all to CID 0 (.notdef), so the characters cannot even be told apart by
    CID (a real textbook PDF: 17,810 characters → 5,189, Pinned by: test_pdf_round48.py::TestEmbeddedEncodingCMap::
    test_text_is_read_when_character_codes_differ_from_cids, test_codes_that_all_share_the_notdef_glyph_keep_their_own_letters).
    Without ToUnicode a mapping table looked up by CID (Adobe-Korea1 etc.) has to be used, so the font is left as it is."""
    _cid_font_init(self, rsrcmgr, spec, *args)
    _with_the_descent_of_text(self)
    _with_the_characters_of_cambria(self, spec)
    cmap = self.cmap
    if not isinstance(cmap, _EncodingCMap) or type(self.unicode_map) is not FileUnicodeMap:
        return
    numbers = {int.from_bytes(code, "big"): cid for code, cid in cmap.codes.items()}  # code as an integer → original CID
    self.cmap = _EncodingCMap()
    for code in cmap.codes:
        self.cmap.add_cid2unichr(int.from_bytes(code, "big"), code)
    self.widths = {number: self.widths[cid] for number, cid in numbers.items() if cid in self.widths}
    self.disps = {number: self.disps[cid] for number, cid in numbers.items() if cid in self.disps}


pdffont.PDFCIDFont.__init__ = _cid_font_with_code_keyed_unicode


# The most bytes of a TrueType `cmap` table that are read, the most code points its subtables may name in all, and the most
# the tables of one document may (`_InflateBudget.cmap_codes`). A table names ranges, not glyphs, so a few bytes name billions
# of code points, and a font has 65,535 glyphs at most: a font that names every character of the basic plane in four
# subtables names 262,144 code points. A table over its allowance gives the glyphs named before it; with the allowance of
# the document spent, the fonts after it have no map and their text is reported as text of a font without one.
_CMAP_BYTES_MAX = 16_000_000
_CMAP_CODES_MAX = 1_200_000


class _CMapWork:
    """The code points the subtables of one `cmap` table may still name (`_CMAP_CODES_MAX`)."""

    __slots__ = ("left",)

    def __init__(self, left: int) -> None:
        self.left = left

    def take(self, codes: int) -> int:
        """As many of `codes` as are left."""
        taken = max(0, min(codes, self.left))
        self.left -= taken
        return taken


def _cmap_format_0(table: bytes, at: int, work: _CMapWork) -> Iterator[tuple[int, int]]:
    yield from enumerate(struct.unpack_from(f">{work.take(256)}B", table, at + 6))


def _cmap_format_4(table: bytes, at: int, work: _CMapWork) -> Iterator[tuple[int, int]]:
    """Segments of 16-bit codes. A segment with an offset reads its glyphs from the array the offset points at, counted from
    the place of the offset itself; a glyph of 0 there is no glyph, whatever the delta."""
    (doubled,) = struct.unpack_from(">H", table, at + 6)
    segments = doubled // 2
    ends = struct.unpack_from(f">{segments}H", table, at + 14)
    starts = struct.unpack_from(f">{segments}H", table, at + 16 + doubled)
    deltas = struct.unpack_from(f">{segments}h", table, at + 16 + 2 * doubled)
    offsets_at = at + 16 + 3 * doubled
    offsets = struct.unpack_from(f">{segments}H", table, offsets_at)
    for index, (first, last, delta, offset) in enumerate(zip(starts, ends, deltas, offsets, strict=True)):
        codes = work.take(last - first + 1)
        if codes <= 0:
            continue
        if not offset:
            for code in range(first, first + codes):
                yield code, (code + delta) & 0xFFFF
            continue
        glyphs = struct.unpack_from(f">{codes}H", table, offsets_at + 2 * index + offset)
        for code, glyph in enumerate(glyphs, first):
            if glyph:
                yield code, (glyph + delta) & 0xFFFF


def _cmap_format_6(table: bytes, at: int, work: _CMapWork) -> Iterator[tuple[int, int]]:
    first, codes = struct.unpack_from(">HH", table, at + 6)
    yield from enumerate(struct.unpack_from(f">{work.take(codes)}H", table, at + 10), first)


def _cmap_format_10(table: bytes, at: int, work: _CMapWork) -> Iterator[tuple[int, int]]:
    first, codes = struct.unpack_from(">II", table, at + 12)
    yield from enumerate(struct.unpack_from(f">{work.take(codes)}H", table, at + 20), first)


def _cmap_format_12(table: bytes, at: int, work: _CMapWork) -> Iterator[tuple[int, int]]:
    (groups,) = struct.unpack_from(">I", table, at + 12)
    for group in range(min(groups, (len(table) - at - 16) // 12)):
        first, last, glyph = struct.unpack_from(">III", table, at + 16 + 12 * group)
        codes = work.take(last - first + 1)
        if codes <= 0:
            if not work.left:
                return
            continue
        yield from zip(range(first, first + codes), range(glyph, glyph + codes), strict=True)


_CMAP_FORMATS = {0: _cmap_format_0, 4: _cmap_format_4, 6: _cmap_format_6, 10: _cmap_format_10, 12: _cmap_format_12}


def _unicode_map_of_the_font(self: pdffont.TrueTypeFont) -> FileUnicodeMap:
    """What each glyph of an embedded TrueType font is, from the font's own `cmap` table: the last source of a CID font that
    names its glyphs by number and has no ToUnicode (`PDFCIDFont`, Adobe-Identity and Adobe-UCS). Replaces
    `TrueTypeFont.create_unicode_map`.

    pdfminer read the commonest subtable (format 4) wrongly: the offset of a segment counts from the place of that offset in
    its array, and pdfminer counted every one from the start of the array, so only the first segment with an offset was read
    right — of the 2,691 glyphs Arial names, 1,261 came out as another character and nothing said so ('25°C ± 2, price £ 10'
    read '25±C¡²¡2,¡price¡¤¡10': the letters of ASCII stand in a segment without an offset and survive, so the page looks
    read). It also gave a glyph of 0 the delta of its segment, kept the last of the characters that share a glyph (the soft
    hyphen for the hyphen, which cleaning then removes; U+00A0 for the space), raised on a subtable of a format it does not
    know — a table of variation sequences (format 14) stands under the Unicode platform in most current fonts — and walked
    whatever a table named: a subtable is a list of ranges, and a few bytes name billions of code points.

    Here every Unicode subtable (platform 0; platform 3, encodings 1 and 10) of a known format is read, a glyph gets the lowest
    of its code points (the hyphen, the space, the Greek letter before the sign that looks like it), surrogates and code
    points past U+10FFFF are no characters, a subtable of another format is passed over, and a subtable that ends early gives
    what was read before its end. The ranges of one table may name `_CMAP_CODES_MAX` code points in all, those of a document
    `_DOCUMENT_CMAP_CODES` (Pinned by: test_pdf_truetype_cmap.py)."""
    if b"cmap" not in self.tables:
        raise pdffont.TrueTypeFont.CMapNotFound
    offset, length = self.tables[b"cmap"]
    self.fp.seek(offset)
    table = self.fp.read(min(length, _CMAP_BYTES_MAX))
    lowest: dict[int, int] = {}
    budget = _INFLATE_BUDGET.get()
    allowed = _CMAP_CODES_MAX if budget is None else min(_CMAP_CODES_MAX, budget.cmap_codes)
    work = _CMapWork(allowed)
    try:
        (subtables,) = struct.unpack_from(">H", table, 2)
        for index in range(min(subtables, (len(table) - 4) // 8)):
            platform, encoding, at = struct.unpack_from(">HHL", table, 4 + 8 * index)
            if not (platform == 0 or (platform == 3 and encoding in (1, 10))):
                continue
            (number,) = struct.unpack_from(">H", table, at)
            read = _CMAP_FORMATS.get(number)
            if read is None:
                continue
            try:
                for code, glyph in read(table, at, work):
                    if glyph and (glyph not in lowest or code < lowest[glyph]) and _is_character(code):
                        lowest[glyph] = code
            except struct.error:   # this subtable ends early: what it gave before stays, and the next one is read
                continue
    except struct.error:
        pass
    if budget is not None:
        budget.cmap_codes -= allowed - work.left
    if not lowest:
        raise pdffont.TrueTypeFont.CMapNotFound
    unicode_map = FileUnicodeMap()
    unicode_map.cid2unichr = {glyph: chr(code) for glyph, code in lowest.items() if glyph <= 0xFFFF}
    return unicode_map


def _is_character(code: int) -> bool:
    return code < 0xD800 or 0xE000 <= code <= 0x10FFFF and code & 0xFFFE != 0xFFFE


pdffont.TrueTypeFont.create_unicode_map = _unicode_map_of_the_font


def _name(value: object) -> str:
    return str(getattr(value, "name", "") or "")
