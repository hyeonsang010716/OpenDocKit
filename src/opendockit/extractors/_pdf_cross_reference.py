"""The cross-reference of a damaged PDF rebuilt from the objects in the file.

A PDF says where each of its objects lies in its cross-reference sections. When those offsets are wrong, pdfminer
cannot find the objects behind them and reads what it can reach: of 5,104 real PDFs, three came out as their first page
alone (a linearized document whose link from the first section to the rest points seven bytes short, a section of
offsets that lead nowhere) and nine as no page at all, read then by pdfium's simple extraction without tables or
headings. Readers such as pdfium and poppler rebuild the cross-reference by looking through the file for the objects;
this does the same for pdfminer, so that every page is read by pdfminer under the bounds every other page is read under
(Pinned by: test_pdf.py::TestPagesOutOfReach).
"""

from collections import deque
from io import BytesIO
import re

from pdfminer.pdfdocument import PDFXRef
from pdfminer.pdfparser import PDFParser
from pdfminer.pdftypes import PDFObjRef


# The head of an object, `12 0 obj`, where no letter, digit or sign stands just before it: objects follow each other on
# one line in some files ('endobj 1 0 obj'); then the words that open a stream and end an object. The file is walked
# forward once over these: the body of a stream that opens inside an object is stepped over to its `endstream`, so that
# a picture or a font cannot hold an object head by chance, and nothing is looked for twice.
_STEP = re.compile(rb"(?<![0-9A-Za-z.+-])(\d{1,10})[ \t\r\n\f\x00]+(\d{1,5})[ \t\r\n\f\x00]+obj(?![0-9A-Za-z])"
                   rb"|(?<![A-Za-z])(stream|endobj)(?![A-Za-z])")
_TRAILER = re.compile(rb"trailer[ \t\r\n\f\x00]*<<")
# How many trailers are read, the last ones of the file: the one of the last revision is what counts, and a file can
# hold any number of the word
_TRAILERS_READ = 32
# How much of the file one trailer is read from: a trailer is a small dictionary, and one that does not close within
# this is left out (read whole, an open `<<` or `[` took the rest of the file onto pdfminer's stack)
_TRAILER_BYTES = 65536
_TRAILER_END = re.compile(rb"(?<![A-Za-z])(?:startxref|trailer|xref)(?![A-Za-z])")
# How far into an object, and no further than its `endobj`, `/Type /Catalog` is looked for when no trailer names the root
_CATALOG_WINDOW = 1024
_CATALOG_HINT = re.compile(rb"/Type\s*/Catalog\b")


def rebuilt(data: bytes) -> PDFXRef | None:
    """A cross-reference of every object whose head is in the file (the last of a number wins, as the last revision of
    a file comes last) with a trailer that names the root of the document: that of the last trailer that names one, or
    the last object that says it is the catalog. None when there is no such root."""
    xref = PDFXRef()
    offsets = xref.offsets
    position, inside = 0, False
    while True:
        step = _STEP.search(data, position)
        if step is None:
            break
        position = step.end()
        word = step.group(3)
        if word is None:
            offsets[int(step.group(1))] = (None, step.start(1), int(step.group(2)))
            inside = True
        elif word == b"endobj":
            inside = False
        elif inside:
            after = data.find(b"endstream", position)
            position = len(data) if after == -1 else after + 9
    if not offsets:
        return None
    trailer = _last_trailer(data)
    if not isinstance(trailer.get("Root"), PDFObjRef):
        root = _last_catalog(data, offsets)
        if root is None:
            return None
        trailer = {key: value for key, value in trailer.items() if key not in ("Prev", "XRefStm")}
        trailer["Root"] = PDFObjRef(None, root)
    xref.trailer = trailer
    return xref


def _last_trailer(data: bytes) -> dict:
    """The keys of the trailers of the file, a later one over an earlier one, but for those that lead to other sections
    (the rebuilt cross-reference is all of them)."""
    starts = deque((found.end() - 2 for found in _TRAILER.finditer(data)), maxlen=_TRAILERS_READ)
    trailer: dict = {}
    for start in starts:
        # The piece ends where the next section or trailer begins, and pdfminer hands over the object before
        # `startxref`, which is put there
        end = _TRAILER_END.search(data, start, start + _TRAILER_BYTES)
        piece = data[start:end.start() if end else start + _TRAILER_BYTES]
        parser = PDFParser(BytesIO(piece + b"\nstartxref\n"))
        try:
            _, value = parser.nextobject()
        except MemoryError:
            raise
        except Exception:  # noqa: BLE001 - a trailer that does not read is one less to go by
            continue
        if isinstance(value, dict):
            trailer.update(value)
    trailer.pop("Prev", None)
    trailer.pop("XRefStm", None)
    return trailer


def _last_catalog(data: bytes, offsets: dict) -> int | None:
    """The number of the last object that says it is the catalog. Each object is looked through up to the head of the
    next one, its `endobj` or `_CATALOG_WINDOW` bytes, whichever comes first, so the whole search reads the file at most
    once whatever objects it holds."""
    heads = sorted((position, number) for number, (_, position, _) in offsets.items())
    for index in range(len(heads) - 1, -1, -1):
        position, number = heads[index]
        end = min(heads[index + 1][0] if index + 1 < len(heads) else len(data), position + _CATALOG_WINDOW)
        close = data.find(b"endobj", position, end)
        if _CATALOG_HINT.search(data, position, close if close != -1 else end):
            return number
    return None
