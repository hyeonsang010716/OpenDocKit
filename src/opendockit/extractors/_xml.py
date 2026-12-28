"""XML parsers of lxml, one for each thread, and a string dictionary of its own for each thread that converts."""

from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
import re
import threading
from xml.parsers.expat import ExpatError, ParserCreate
import zlib

from lxml import etree

from opendockit.exceptions import DocumentTooLargeError


def thread_parser(**options: bool) -> Callable[[], etree.XMLParser]:
    """A function that gives the calling thread its own parser with these options, made on its first call there.

    lxml gives a thread that has no string dictionary yet the one of the parser it first parses with, which for a parser kept
    by a module is the dictionary of the thread that used it last: threads converting at once were left sharing one, which
    libxml2 does not allow, and names in their parses came out wrong (`own_dictionary`). A parser for each thread keeps the
    parsers of this library out of that (7 of 200 runs of eight threads converting different formats failed with the one
    `_package` parser; none of 300) (Pinned by: test_converter.py::TestXmlParsersPerThread)."""
    local = threading.local()

    def parser() -> etree.XMLParser:
        try:
            return local.parser
        except AttributeError:
            local.parser = etree.XMLParser(**options)
            return local.parser

    return parser


_OWNED = threading.local()


def own_dictionary() -> None:
    """Make sure the calling thread has a string dictionary of lxml of its own: its first parse goes through a parser made for
    it. Called before each conversion (`converter._converted`).

    A thread whose first parse went through a parser a library keeps for every thread (python-pptx, python-docx, openpyxl)
    took the dictionary of the thread that used that parser last, and kept it: two threads converting at once then added names
    to one dictionary, which libxml2 does not allow. A valid DOCX or XLSX came out as corrupted, a DOCX or HWPX with other
    text, or the process stopped on a bad access (a pool whose threads first converted a PPTX: 18 of 150 runs; four of five
    runs of six threads parsing after one crashed). Known accepted gap: such a parser still hands dictionaries on, so a thread
    that parsed through one before it first converts keeps the dictionary it took, and a thread outside the library whose first
    parse goes through one can take a converting thread's (Pinned by: test_converter.py::TestXmlParsersPerThread::
    test_threads_converting_after_a_shared_parser_keep_their_own_dictionaries)."""
    if not getattr(_OWNED, "done", False):
        etree.fromstring(b"<x/>", etree.XMLParser())
        _OWNED.done = True


# The tags a document may have trees built from (`markup_budget`, `tags_allowed`): a million, and with a decompression limit
# above the default one for every 512 bytes of it (1,024,000 with the default, 500 MB). Not fewer under a lower limit: what a
# tag costs does not depend on the bytes allowed, and the styles python-docx writes into every document are 24,000 tags.
# The largest of 2,956 real DOCX, PPTX, HWPX, OpenDocument and EPUB files has 658,000 in all its parts.
_FEWEST_TAGS = 1_000_000
_BYTES_PER_TAG = 512
# Attributes and entity references are nodes of a tree too, and no `<` introduces them: 200,000 elements of 52 attributes
# each (a 0.3 MB file) took 2.6 GB, three million references to an empty entity 500 to 740 MB. They have a budget of
# their own, this many for each tag allowed, counted as the bytes `=` and `&`. Real documents have 0.6 to 2.8 `=` for
# each `<` (HWPX the most: 810,000 in the largest) and next to no `&`.
_OTHERS_PER_TAG = 4
TOO_MUCH_MARKUP = "The document has too much markup to convert."
# The longest name, in bytes, a namespace may have in a part a tree is built of (`refuse_long_namespaces`). The longest in
# 68,000 parts of 4,900 real documents is 83
LONGEST_NAMESPACE = 1024
NAMESPACE_TOO_LONG = "The document has an XML namespace whose name is too long to convert."
# A declaration that may bind a longer one, as a part writes it. Names of prefixes and white space are looked at only so
# far, so that no match is longer than `_DECLARATION_BYTES`: what is read in pieces keeps that much of the piece before
_DECLARES_LONG = re.compile(rb"""xmlns(?::[^\s=:<>"'&/]{256}|(?::[^\s=:<>"'&/]{0,255})?(?:\s{64}|\s{0,63}=(?:\s{64}|"""
                            rb"""\s{0,63}(?:"[^"]{%d}|'[^']{%d}))))""" % (LONGEST_NAMESPACE + 1, LONGEST_NAMESPACE + 1))
_DECLARATION_BYTES = 1536
# What is left of the conversion's budgets (tags, attributes and references), whether the document was counted whole
# before it was opened, and what was left before that count (`recount_whole`)
_markup_left: ContextVar[list | None] = ContextVar("markup_left", default=None)
_TAGS, _OTHERS, _COUNTED_WHOLE, _TAGS_BEFORE, _OTHERS_BEFORE, _CHARGED_PARTS, _LOOKED_AT, _CHARTS, _ALLOWED = range(9)
# The encodings a part may state for its `<`, `=` and `&` to be counted as their ASCII bytes: ASCII and what extends it,
# with no other way to write the characters, and UTF-16 and UTF-32, where the bytes are there beside zeros. An escape
# encoding (ISO-2022, HZ) writes them as themselves and only counts too many. UTF-7 writes `<` as `+ADw-` as well, and
# libxml2 reads that; an EBCDIC code page (cp037, IBM500) has it at another byte. Named one by one for that reason.
_PLAIN_ENCODING = re.compile(
    rb"utf-?8|utf-?16(?:[bl]e)?|utf-?32(?:[bl]e)?|ucs-?[24]|iso-10646-ucs-[24]|us-ascii|ascii|ansi_x3\.4-1968|iso646-us|"
    rb"iso[-_]?8859[-_]\d+(?:-i)?|iso-ir-100|latin-?\d+|l\d|"
    rb"(?:x-)?windows-(?:125[0-8]|874|31j|932|936|949|950)|(?:cp|ms)(?:367|437|819|85[0257]|86[0-69]|874|932|936|949|950|125[0-8]|1361)|"
    rb"ibm(?:367|437|819|85[0257]|86[0-69])|macintosh|mac|macroman|maccyrillic|ks_c_5601-1987|(?:cs)?euc-?kr|uhc|johab|euc-?jp|"
    rb"shift[_-]jis|sjis|ms_kanji|csshiftjis|(?:cs)?gb2312|cn-gb|gbk|gb18030|euc-?cn|(?:cn-)?big-?5(?:-?hkscs)?|euc-?tw|tis-?620|"
    rb"koi8-(?:ru?|u)|iso-2022-(?:jp(?:-[12])?|kr|cn)|hz(?:-gb-2312)?",
    re.IGNORECASE)
_STATED_ENCODING = re.compile(rb"""encoding\s*=\s*["']\s*([^"'\s]*)""")
# Those of them whose characters may hold a quote, `=` or `<` as one of their bytes (`_hides_names`). UTF-16 and UTF-32 too
# when only stated: libxml2 reads a declaration written in ASCII and what follows it in the encoding stated
_HIDING_ENCODING = re.compile(rb"utf-?(?:16|32)|ucs|iso-10646|iso-2022|hz|johab|(?:cp|ms)1361", re.IGNORECASE)
_EBCDIC_START = b"\x4c\x6f\xa7\x94"  # `<?xm` in EBCDIC, which libxml2 looks for
# The start of almost every part: UTF-8, stated or not, and an element with no document type before it. Its bytes show the
# names of its namespaces, which one look tells (small documents took 3 to 5 % longer with `_hides_names` and
# `_declares_a_type` asked for each of their parts)
_SHOWS_ITS_NAMES = re.compile(
    rb"""(?:\xef\xbb\xbf)?(?:<\?xml version=["']1\.0["'] encoding=["'](?:UTF|utf)-8["'](?: standalone=["'](?:yes|no)["'])?\?>\s*)?<[A-Za-z]""")
_BLANK = b"\xef\xbb\xbf\xff\xfe\x00 \t\r\n"  # byte order marks, the zeros of UTF-16 and UTF-32, white space
# Where the XML declaration of a part is looked for. White space is allowed inside one, as much as its writer likes: a
# declaration that does not end in here is taken for one that hides its encoding.
HEAD_BYTES = 4096


def tags_allowed(max_uncompressed_bytes: int) -> int:
    """The budget of tags for a conversion with this decompression limit."""
    return max(_FEWEST_TAGS, max_uncompressed_bytes // _BYTES_PER_TAG)


@contextmanager
def markup_budget(tags: int | None) -> Iterator[None]:
    """Give the parts read inside this block (one conversion, `converter._converted`) one budget of tags that trees may be
    built from, and one of attributes and entity references (`charge_markup`).

    `max_chars` counts text and `max_uncompressed_bytes` counts bytes; neither counts what a parser builds. A million
    tags with no text between them are 4 MB of a part and a few KB of a file, and cost 150 MB to 1 GB of memory and up
    to 70 s once they are a tree with the objects the readers hang on it: a `content.xml` of 120 MB of `<text:s/>` (a
    0.23 MB file) took 3.6 GB, a DOCX of 9 million empty paragraphs passed 2 GB in a second. The budget makes that a
    `DocumentTooLargeError` before the tree is built (Pinned by: test_markup_budget.py). None is no budget (a workbook,
    `converter._converted`)."""
    if tags is None:
        token = _markup_left.set(None)
    else:
        tags = max(tags, 0)
        token = _markup_left.set([tags, tags * _OTHERS_PER_TAG, 0, tags, tags * _OTHERS_PER_TAG, {}, None, None, tags])
    try:
        yield
    finally:
        _markup_left.reset(token)


def is_plain(head: bytes) -> bool:
    """Whether the `<`, `=` and `&` of a part that starts with `head` are those bytes: False when it starts as EBCDIC, or
    its XML declaration states an encoding outside `_PLAIN_ENCODING` or does not end within `head`. The encoding is read
    from the declaration only (`encoding="application/x-tex"` of an element further on is not one)."""
    start = head.lstrip(_BLANK)
    if start.startswith(_EBCDIC_START):
        return False
    start = start.replace(b"\x00", b"")
    if not start.startswith(b"<?xml"):
        return True
    end = start.find(b"?>")
    if end < 0:
        return False
    stated = _STATED_ENCODING.search(start, 0, end)
    return stated is None or _PLAIN_ENCODING.fullmatch(stated.group(1)) is not None


def charge_markup(data: bytes | str, *, counted_whole: bool = False) -> None:
    """Take the tags, attributes and entity references of a part that is about to be parsed off the conversion's budgets;
    `DocumentTooLargeError` when one is spent. A part in an encoding that hides them (`is_plain`) costs its size. Nothing
    outside a conversion. Nothing either for a document counted whole before it was opened
    (`_package.charge_package_markup`), unless `counted_whole` says this is content that count could not see: text
    decoded out of a part, as the HTML of a MIME-encoded `afchunk.mht` is. A part whose namespaces have names too long
    to be read is refused here too, counted before or not (`refuse_long_namespaces`)."""
    if not counted_whole and not isinstance(data, str):
        refuse_long_namespaces(data)
    left = _markup_left.get()
    if left is None or bool(left[_COUNTED_WHOLE]) != counted_whole:
        return
    if isinstance(data, str):
        spend_markup(data.count("<"), data.count("=") + data.count("&"))
        return
    looked_at = left[_LOOKED_AT]
    if looked_at is None:
        spend_markup(*_markup_of(data))
        return
    # A workbook (`look_at_parts_once`): what is parsed to be looked at and dropped has an allowance of its own, and a
    # part is taken from it the first time only
    key = (len(data), zlib.crc32(data))
    if key not in looked_at[2]:
        looked_at[2].add(key)
        tags, others = _markup_of(data)
        looked_at[0] -= tags
        looked_at[1] -= others
        if looked_at[0] < 0 or looked_at[1] < 0:
            raise DocumentTooLargeError(TOO_MUCH_MARKUP)


class _LongNamespaceError(ValueError):
    """A namespace whose name is over `LONGEST_NAMESPACE` was declared (`_DeclaredNames`)."""


class _DeclaredNames:
    """Target of a parser that keeps nothing and stops at the first namespace whose name is too long."""

    def start_ns(self, prefix: str | None, name: str | None) -> None:
        name = name or ""   # None from expat where a default namespace is taken back
        if len(name) > LONGEST_NAMESPACE or len(name.encode("utf-8", "replace")) > LONGEST_NAMESPACE:
            raise _LongNamespaceError

    def close(self) -> None:
        return None


def binds_a_long_namespace(pieces: Iterable[bytes]) -> bool:
    """Whether a part, given in pieces, binds a namespace to a name over `LONGEST_NAMESPACE`: the parsers are asked, so in
    any encoding, and with the entities and default attributes the part declares put in. No tree is built. libxml2 reads on
    after what is not well-formed, as one of the readers does. expat, which openpyxl reads sheets and strings with, is asked
    too: it reads what libxml2 stops at (a comment of ten million letters, a name of 50,000, a code page of Python's)."""
    names = _DeclaredNames()
    parser = etree.XMLParser(target=names, resolve_entities=False, no_network=True, recover=True)
    expat = ParserCreate(namespace_separator=" ")
    expat.StartNamespaceDeclHandler = names.start_ns
    asked = [(parser.feed, parser.close), (expat.Parse, lambda: expat.Parse(b"", True))]
    try:
        for piece in pieces:
            asked = [one for one in asked if _still_reads(one[0], piece)]
            if not asked:
                break
        for _, close in asked:
            _still_reads(close)
    except _LongNamespaceError:
        return True
    return False


def _still_reads(step: Callable[..., object], *arguments: object) -> bool:
    """Whether a parser goes on after this step. What it cannot read, its reader finds out itself."""
    try:
        step(*arguments)
    except _LongNamespaceError:
        raise
    except (etree.LxmlError, ExpatError, LookupError, ValueError):
        return False
    return True


def _declares_a_type(head: bytes) -> bool:
    """Whether a part has a document type declaration, or `head` ends before that shows."""
    at = head.find(b"<")
    while at >= 0:
        if head.startswith(b"<?", at):
            at = head.find(b"?>", at)
        elif head.startswith(b"<!--", at):
            at = head.find(b"-->", at + 4)
        else:
            rest = head[at:at + len(b"<!DOCTYPE")]
            return b"<!DOCTYPE".startswith(rest) or b"<!--".startswith(rest)
        at = head.find(b"<", at) if at >= 0 else at
    return True


def _hides_names(head: bytes) -> bool:
    """Whether the encoding of a part that starts with `head` hides where the value of an attribute ends: UTF-16 and
    UTF-32, one outside `_PLAIN_ENCODING`, and those with a quote or an equals sign inside a character (ISO-2022, HZ, Johab)."""
    if b"\x00" in head or not is_plain(head):
        return True
    start = head.lstrip(_BLANK)
    stated = _STATED_ENCODING.search(start, 0, start.find(b"?>")) if start.startswith(b"<?xml") else None
    return stated is not None and _HIDING_ENCODING.match(stated.group(1)) is not None


def hides_its_namespaces(head: bytes) -> bool:
    """Whether the bytes of a part that starts with `head` need not show how long the names of its namespaces are: its
    encoding hides them, or it has a document type, which may declare them."""
    if _SHOWS_ITS_NAMES.match(head):
        return False
    head = bytes(head[:HEAD_BYTES])
    return _hides_names(head) or _declares_a_type(head)


def may_declare_long(piece: bytes, before: bytes = b"") -> bool:
    """Whether a part in a plain encoding may declare a namespace with a long name in `piece`, or across its start, where
    `before` is the end of what stands before it (`end_of_piece`). Text that quotes such a declaration looks the same."""
    return _DECLARES_LONG.search(before + piece if before else piece) is not None


def end_of_piece(piece: bytes, before: bytes = b"") -> bytes:
    """What `may_declare_long` needs of a piece, and of the end of what stands before it, to look across its end."""
    return piece[-_DECLARATION_BYTES:] if len(piece) >= _DECLARATION_BYTES else (before + piece)[-_DECLARATION_BYTES:]


def refuse_long_namespaces(data: bytes) -> None:
    """`DocumentTooLargeError` when a part that is about to be parsed binds a namespace to a name of more than
    `LONGEST_NAMESPACE` bytes. Nothing outside a conversion.

    lxml writes out the name of the namespace every time it is asked the name of an element or an attribute, and a part
    states it once: 100,000 elements in a namespace of a million letters, an ODT of 2.7 KB, took 27 s and a DOCX of 39 KB
    32 s, and the budget of markup allows ten times the elements. The bytes are searched first, at 0.2 to 0.4 ms a megabyte,
    and the parser is asked only where they show a long name or may hide one (`hides_its_namespaces`; a document type
    that declares neither an entity nor a default attribute hides none)
    (Pinned by: test_long_namespaces.py)."""
    if _markup_left.get() is None:
        return
    shows = _SHOWS_ITS_NAMES.match(data) is not None
    if shows and len(data) <= LONGEST_NAMESPACE:
        return
    if not may_declare_long(data):
        if shows:
            return
        head = bytes(data[:HEAD_BYTES])
        if not _hides_names(head) and not (_declares_a_type(head) and (b"<!ENTITY" in data or b"<!ATTLIST" in data)):
            return
    if binds_a_long_namespace((data,)):
        raise DocumentTooLargeError(NAMESPACE_TOO_LONG)


def refusing_long_namespaces(parse: Callable[..., object]) -> Callable[..., object]:
    """`parse`, a library's function that builds the tree of a part, with `refuse_long_namespaces` before it. For
    python-docx and python-pptx, which parse the parts of a package while they open it: they are counted from the archive
    (`_package.charge_package_markup`), and a package under a megabyte is not read for it, so that the names are looked at
    where the bytes are read anyway."""
    def parse_part(data: object, *args: object, **kwargs: object) -> object:
        if isinstance(data, bytes):
            refuse_long_namespaces(data)
        return parse(data, *args, **kwargs)

    return parse_part


def _markup_of(data: bytes) -> tuple[int, int]:
    """The tags, and the attributes and references, a part can hold at most: its `<`, and its `=` and `&`, or its size
    where its encoding may hide them (`is_plain`)."""
    if is_plain(bytes(data[:HEAD_BYTES])):
        return data.count(b"<"), data.count(b"=") + data.count(b"&")
    return len(data), len(data)


def look_at_parts_once() -> None:
    """From here to the end of the conversion, `charge_markup` takes a part of bytes from an allowance of its own, as
    large as the budgets are now, and only the first time that content is parsed. For a workbook, whose reader asks one
    part many questions and parses it for each (in a workbook of one sheet the relationships of the workbook ten
    times and those of the sheet eight), builds a tree for the answer and drops it: charged for each, a workbook of a
    tenth of the budget was refused; charged with what openpyxl builds of the same parts and keeps
    (`charge_kept_markup`), 120,000 hyperlinks on two sheets were
    (Pinned by: test_xlsx_markup_budget.py::TestPartsLookedAtAndDropped)."""
    left = _markup_left.get()
    if left is not None and left[_LOOKED_AT] is None:
        left[_LOOKED_AT] = [left[_TAGS], left[_OTHERS], set()]
        left[_CHARTS] = [left[_TAGS], left[_OTHERS]]


def charge_kept_markup(data: bytes) -> None:
    """Take a part from the conversion's budgets every time it is parsed, whatever `look_at_parts_once` set: for the
    parts a library builds objects of and keeps (openpyxl: the relationships, comments and drawings of every sheet
    that names them, once for each)."""
    refuse_long_namespaces(data)
    left = _markup_left.get()
    if left is not None and not left[_COUNTED_WHOLE]:
        spend_markup(*_markup_of(data))


def markup_within(size: int) -> bool:
    """Whether a document whose parts are `size` bytes together cannot spend what is left of the budgets, having no more
    tags, attributes or references than bytes: then nothing more of it is counted (`charge_markup` and
    `charge_kept_markup` take nothing, `chart_fits` says yes). True outside a conversion. For a document whose parts
    are charged as they are parsed and not counted before it is opened (a workbook): counting cost one of 2.8 ms
    another 0.04 ms, and nearly every workbook is under the megabyte that needs none."""
    left = _markup_left.get()
    if left is None:
        return True
    if size > min(left[_TAGS], left[_OTHERS]):
        return False
    if not left[_COUNTED_WHOLE]:
        left[_TAGS_BEFORE], left[_OTHERS_BEFORE] = left[_TAGS], left[_OTHERS]
        left[_COUNTED_WHOLE] = 1
    return True


def chart_fits(data: bytes) -> bool:
    """Whether the chart of a workbook may be parsed: the charts of one conversion have an allowance of their own
    (`look_at_parts_once`), from which this one is taken when it fits what is left. One that does not is left out, the
    workbook is not refused: the chart of a long column has more tags than any text document (200,000 scatter points
    are 1.6 million). Taken from the budget of the other parts, a chart of 125,000 points left none for the drawing of
    the next sheet and the workbook was refused, where one of 131,000 points was left out and the workbook read
    (Pinned by: test_xlsx_markup_budget.py::TestChartsHaveAnAllowanceOfTheirOwn)."""
    left = _markup_left.get()
    if left is None or left[_COUNTED_WHOLE] or left[_CHARTS] is None:
        return True
    tags, others = _markup_of(data)
    charts = left[_CHARTS]
    if tags > charts[0] or others > charts[1]:
        return False
    charts[0] -= tags
    charts[1] -= others
    # `charge_markup` takes nothing more for it where it is parsed
    left[_LOOKED_AT][2].add((len(data), zlib.crc32(data)))
    return True


def looked_at_fits(data: bytes) -> bool:
    """Whether a part a workbook looks at and drops may be parsed (`look_at_parts_once`): it was parsed before, or what
    is left of that allowance holds it. One that does not is left out by a reader that can do without it, where
    `charge_markup` would refuse the workbook: the cell comments of one sheet, 45,000 of them as Excel writes them
    (two runs of text with their properties, 1.2 million tags), refused a workbook whose cells read in 2 s
    (Pinned by: test_xlsx_markup_budget.py::TestPartsLeftOutWhenTheyDoNotFit)."""
    left = _markup_left.get()
    if left is None or left[_COUNTED_WHOLE] or left[_LOOKED_AT] is None:
        return True
    looked_at = left[_LOOKED_AT]
    if (len(data), zlib.crc32(data)) in looked_at[2]:
        return True
    tags, others = _markup_of(data)
    return tags <= looked_at[0] and others <= looked_at[1]


def spend_markup(tags: int, others: int) -> None:
    left = _markup_left.get()
    if left is None:
        return
    left[_TAGS] -= tags
    left[_OTHERS] -= others
    if left[_TAGS] < 0 or left[_OTHERS] < 0:
        raise DocumentTooLargeError(TOO_MUCH_MARKUP)


def markup_left() -> tuple[int, int] | None:
    """What is left of the conversion's budgets (tags; attributes and references); None outside a conversion."""
    left = _markup_left.get()
    return None if left is None else (left[_TAGS], left[_OTHERS])


def markup_allowed() -> tuple[int, int] | None:
    """The conversion's budgets as they were given, whatever has been spent since: what one HTML tree may hold
    (`_html_base.parse_html`). None outside a conversion."""
    left = _markup_left.get()
    return None if left is None else (left[_ALLOWED], left[_ALLOWED] * _OTHERS_PER_TAG)


def restore_markup(left: tuple[int, int] | None) -> None:
    """Put the conversion's budgets back to `left` (from `markup_left`), when the same content is parsed again from its
    start (the growing front parts of a large HTML page, `html._extract_front`): charged for each attempt, imported HTML
    of half the budget was refused that the whole conversion reads."""
    now = _markup_left.get()
    if now is not None and left is not None:
        now[_TAGS], now[_OTHERS] = left


def recount_whole() -> bool:
    """Start the count of a package that is about to be opened: the budgets go back to what they were before the last
    such count, so that a package opened again from a copy (the Transitional copy of a Strict document, a repaired
    package) is charged for the copy, which is what is parsed, and not for both. False outside a conversion."""
    left = _markup_left.get()
    if left is None:
        return False
    left[_CHARGED_PARTS] = {}
    if left[_COUNTED_WHOLE]:
        left[_TAGS], left[_OTHERS] = left[_TAGS_BEFORE], left[_OTHERS_BEFORE]
    else:
        left[_TAGS_BEFORE], left[_OTHERS_BEFORE] = left[_TAGS], left[_OTHERS]
        left[_COUNTED_WHOLE] = 1
    return True


def spend_for_part(name: str, tags: int, others: int) -> None:
    """`spend_markup` for a part counted from the archive, remembered by its name (`refund_part`)."""
    left = _markup_left.get()
    if left is not None:
        left[_CHARGED_PARTS][name] = (tags, others)
    spend_markup(tags, others)


def refund_part(name: str) -> None:
    """Give back what the count of the archive charged for the part of that name, because it is about to be charged
    where it is parsed (imported HTML, `_html_base.parse_html`): charged for both, a chunk of half the budget was
    refused. Nothing when the part was not charged, or already given back."""
    left = _markup_left.get()
    if left is not None:
        tags, others = left[_CHARGED_PARTS].pop(name, (0, 0))
        left[_TAGS] += tags
        left[_OTHERS] += others
