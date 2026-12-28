"""The styles part of an XLSX as it is given to openpyxl: with its alternate content settled, or reduced to its display
formats."""

from collections import deque
from collections.abc import Iterator
import hashlib
import html
from itertools import islice
import re

from lxml import etree
from openpyxl.xml.constants import SHEET_MAIN_NS

from opendockit.extractors._alternate_content import (
    ALTERNATE_CONTENT,
    CHOICE,
    UNDERSTOOD_BY_EXCEL,
    children_shown,
    settle_alternate_content,
)
from opendockit.extractors._package import _xml_parser, decimal_int


_XML_NAMESPACE = "{http://www.w3.org/XML/1998/namespace"  # as the names lxml gives begin: `{namespace}local`
_IN_AN_ATTRIBUTE = str.maketrans({"&": "&amp;", "<": "&lt;", '"': "&quot;", "\t": "&#9;", "\n": "&#10;", "\r": "&#13;"})
_IN_TEXT = str.maketrans({"&": "&amp;", "<": "&lt;", ">": "&gt;", "\r": "&#13;"})
_BEFORE_A_PART = b"\xef\xbb\xbf\t\n\r "  # the byte order mark of UTF-8 and white space
# The encodings a part may declare and still show the letters of its names as they are, in every byte it has. In UTF-7, in
# the ISO-2022 family and in HZ a letter can be written another way, and libxml2 reads them
_SHOW_THEIR_LETTERS = frozenset({b"utf-8", b"utf8", b"us-ascii", b"ascii", b"iso-8859-1", b"latin1", b"windows-1252", b"cp1252"})
_ENCODING_DECLARED = re.compile(rb"""\sencoding\s*=\s*["']([^"']*)["']""")
_LONGEST_DECLARATION = 1024  # bytes of an XML declaration that is read for its encoding
_MOST_PIECES = 4096  # of what is being written, before they are joined: 900,000 elements in one entry held 2,700,000 pieces
_MOST_AT_ONCE = 4096  # characters of a text or a value that is joined with the other pieces; a longer one is written by itself
_MOST_HELD = 65536  # characters of text and values among the pieces, before they are joined
_ESCAPED_IN_TEXT = re.compile("[&<>\r]")
_LONGEST_LEAD = 16  # characters of the prefix of a list that its entries are written under: about one bound here
_LONG_NAMES = 512  # characters of the name of an element, with its namespace and prefix, that is kept once made
# A namespace bound to a name of more than 256 bytes, as a part without a document type writes it (the name is no longer
# than the bytes of the value: a character reference is longer than its character, and there are no entities)
_LONG_NAMESPACE = re.compile(rb"""xmlns(?::[^\s=:<>"'&/]*)?\s*=\s*(?:"[^"]{257}|'[^']{257})""")


class StylesNotWritten(ValueError):
    """The styles cannot be given to openpyxl with their alternate content settled. They are given reduced to display
    formats then, which counts the entries through the alternate content without writing any (`display_formats_only`)."""

    def __init__(self) -> None:
        super().__init__("The styles cannot be written with their alternate content settled.")


def shows_its_letters(data: bytes) -> bool:
    """Whether the bytes of this XML part show the letters of its element names as they are, so that a name that is not
    among its bytes is not in the part: UTF-8, ASCII or Latin-1 by its declaration (UTF-8 without one). Not UTF-16 or
    UTF-32 (a zero byte among the first four), not EBCDIC (it does not begin with `<`), not an encoding in which a letter
    can be written another way: a part in UTF-7 that wrote the word `+AEE-lternateContent` was passed on as it was
    (Pinned by: test_office_alternate_content.py::TestXlsxStylesAlternateContent::
    test_part_shows_its_letters_only_in_an_encoding_known_to_write_them_as_they_are,
    test_styles_whose_bytes_cannot_show_the_word_are_parsed_to_know)."""
    start = data[:64].lstrip(_BEFORE_A_PART)
    if b"\x00" in data[:4] or start[:1] != b"<":
        return False
    if not start.startswith(b"<?xml"):
        return True
    end = data.find(b"?>", 0, _LONGEST_DECLARATION)
    if end < 0:
        return False
    declared = _ENCODING_DECLARED.search(data, 0, end)
    return declared is None or declared.group(1).lower() in _SHOW_THEIR_LETTERS


class _Bound(dict):
    """The prefixes under which what is written names a namespace (`{namespace` → the prefix and its colon), each bound
    once, on the root of the part. They begin with a part of the SHA-256 of the part (`stem`), so no element of the part
    binds one of them to something else on the way down."""

    def __init__(self, stem: str) -> None:
        super().__init__()
        self.stem = stem

    def __missing__(self, namespace: str) -> str:
        prefix = self[namespace] = f"{self.stem}{len(self)}:"
        return prefix


class _Written:
    """What is written of one alternate content: short pieces, joined whenever there are many or they hold much text,
    and a long text by itself, so that little is held as characters (a string with one emoji takes four bytes a
    character: 100 MB of text in one alternate content took 1.1 GB more than the part; Pinned by:
    test_office_alternate_content.py::TestXlsxStylesAlternateContent::test_what_an_entry_holds_is_not_held_many_times_over)."""

    __slots__ = ("chunks", "held", "out")

    def __init__(self) -> None:
        self.out: list[str] = []
        self.chunks: list[bytes] = []
        self.held = 0

    def joined(self) -> None:
        if self.out:
            self.chunks.append("".join(self.out).encode())
            self.out.clear()
            self.held = 0

    def text(self, text: str, escaped: dict[int, str]) -> None:
        if len(text) > _MOST_AT_ONCE:
            self.joined()
            # Not copied to be escaped when nothing in it is, as in nearly every text
            plain = escaped is _IN_TEXT and _ESCAPED_IN_TEXT.search(text) is None
            self.chunks.append((text if plain else text.translate(escaped)).encode())
        else:
            self.held += len(text)
            self.out.append(text.translate(escaped))

    def whole(self) -> bytes | list[bytes]:
        """What was written: in one piece when it is short, as it was joined otherwise. Not joined once more: it can be as
        long as the part, whose tree still holds it (100 MB of text: 93 MB more; Pinned by:
        test_office_alternate_content.py::TestXlsxStylesAlternateContent::test_what_was_written_is_not_joined_while_the_tree_holds_it)."""
        self.joined()
        return self.chunks if len(self.chunks) > 1 else b"".join(self.chunks)


def _start_written(element: etree._Element, default: str | None, lead: tuple[str | None, str], bound: _Bound,
                   written: _Written) -> tuple[str, str | None]:
    """Write the start tag of an element up to its last attribute. Returns the name it is written under and the default
    namespace inside it.

    An element of the default namespace (`default`; None when it is not known) is written without a prefix, one of the
    namespace of the list under the prefix of the list (`lead`: the namespace and the prefix with its colon), one of
    no namespace with `xmlns=""`, and any other under a prefix bound on the root (`bound`), as an attribute in a
    namespace is. Nothing is declared where it is used: a namespace named by 40,000 elements would be written 40,000
    times, and its name can be as long as the part (a workbook of 2.4 KB: 4.0 s and 4.1 GB).

    A namespace is `{` and its name here, the beginning of the name lxml gives an element, and "" for none: lxml makes
    that name anew for every element and attribute, as long as the namespace is, which is why styles with a long one
    are not written (`styles_excel_takes`)."""
    own, _, local = element.tag.rpartition("}")
    out = written.out
    if own == default:
        name = local
        out.append("<" + name)
    elif own == lead[0]:
        name = lead[1] + local
        out.append("<" + name)
    elif not own:
        name, default = local, ""
        out.append(f'<{name} xmlns=""')
    else:
        name = ("xml:" if own == _XML_NAMESPACE else bound[own]) + local
        out.append("<" + name)
    for attribute, value in element.items():
        if attribute[0] == "{":
            space, _, local = attribute.rpartition("}")
            attribute = ("xml:" if space == _XML_NAMESPACE else bound[space]) + local
        if len(out) > _MOST_PIECES or written.held > _MOST_HELD:
            written.joined()  # a start tag may hold 10 MB of values, which lxml gives all at once
        out.append(f' {attribute}="')
        written.text(value, _IN_AN_ATTRIBUTE)
        out.append('"')
    return name, default


def _branch(alternate: etree._Element) -> Iterator[etree._Element]:
    """The children of the one choice of a settled `mc:AlternateContent`."""
    choice = next(alternate.iterchildren(CHOICE), None)
    return iter(choice if choice is not None else ())


def _write_shown(alternate: etree._Element, default: str | None, lead: tuple[str | None, str],
                 bound: _Bound) -> bytes | list[bytes]:
    """What the choice of a settled `mc:AlternateContent` holds, as text that needs nothing of what stands around it but
    the names `_start_written` writes: the elements of the choice, and of an alternate content inside them the elements
    of its choice in its place. A comment and a processing instruction inside an element are written as they are, and so
    is the text after a child; between the entries of a branch nothing but elements is written (a comment there would be
    an entry of the list: openpyxl makes a font of any child of `fonts`).

    It does not call itself: a part may be 256 elements deep, and a reader called from deep in a program has no such
    room left (Pinned by: test_office_alternate_content.py::TestXlsxStylesAlternateContent::
    test_entry_as_deep_as_a_part_may_be_is_written)."""
    written = _Written()
    out = written.out
    # Of each element being written: its children still to write, the element, the name that ends it (none for an
    # alternate content), the default namespace inside it, whether its children are those of an element (of a branch
    # otherwise)
    frames: list[tuple[Iterator[etree._Element], etree._Element, str, str | None, bool]] = [
        (_branch(alternate), alternate, "", default, False)]
    while frames:
        children, element, name, default, inside = frames[-1]
        for child in children:
            if len(out) > _MOST_PIECES or written.held > _MOST_HELD:
                written.joined()
            tag = child.tag
            if tag == ALTERNATE_CONTENT:
                frames.append((_branch(child), child, "", default, False))
                break
            if isinstance(tag, str):
                named, within = _start_written(child, default, lead, bound, written)
                text = child.text
                if len(child) or text:
                    out.append(">")
                    if text:
                        written.text(text, _IN_TEXT)
                        text = None  # not kept while the next one is read: each may be as long as the part
                    frames.append((iter(child), child, named, within, True))
                    break
                out.append("/>")
            elif not inside:
                continue
            elif tag is etree.Comment:
                out.append(f"<!--{child.text}-->")
            elif tag is etree.PI:
                out.append(f"<?{child.target} {child.text or ''}?>")
            if inside and (tail := child.tail):
                written.text(tail, _IN_TEXT)
        else:
            frames.pop()
            if name:
                out.append(f"</{name}>")
            if frames and frames[-1][4] and (tail := element.tail):
                written.text(tail, _IN_TEXT)
    return written.whole()


def _names_above(parent: etree._Element) -> tuple[str | None, tuple[str | None, str], bool]:
    """How what stands under this element of the part as lxml writes it can be named for nothing: the default namespace
    there, when it is known, and the namespace and prefix of the element when it has a prefix that is not long; and
    whether the names of the element are long."""
    tag, prefix = parent.tag, parent.prefix
    namespace = tag.rpartition("}")[0]
    long = len(tag) + len(prefix or "") > _LONG_NAMES
    if prefix is None:
        return namespace, (None, ""), long
    return None, ((namespace, prefix + ":") if len(prefix) <= _LONGEST_LEAD else (None, "")), long


def _pass_over_those_inside(alternate: etree._Element, found: Iterator[etree._Element]) -> None:
    """Take from a search of the part, which has come to this alternate content, the ones that stand inside it.

    In a function of its own, so that nothing of it is left: lxml empties an element in the square of what it holds once
    something inside it is held, and the name a loop gives its elements holds the last of them (120 alternate contents
    around 900,000 elements took 100 s kept in a list, and 40 around 200,000 took 4.9 s for that one name; Pinned by:
    test_office_alternate_content.py::TestTimeOfSettling::test_time_of_the_styles_does_not_follow_the_alternate_content_inside_another)."""
    for _ in islice(alternate.iter(ALTERNATE_CONTENT), 1, None):
        next(found)


def styles_excel_takes(data: bytes) -> bytes:
    """The styles part with, of each `mc:AlternateContent`, what Excel takes in the place of the element: the first choice
    whose namespaces it understands, otherwise the fallback (`settle_alternate_content`).

    Cells name their format by its place in `cellXfs`, a format its font by its place in `fonts`. Hancom Office writes
    some of these entries inside alternate content (the choice for itself, with attributes of its own, and the fallback
    for the others), openpyxl passes over an element it does not know in some lists and makes an entry of it in others,
    and every cell format after a wrapped one was taken for the one before it: a date came out as `45000.00`, the amount
    after it without its format, and no warning said so. Excel (16.118 for Mac) counts the entry of the fallback, or of
    a choice it understands, in its place (Pinned by: test_office_alternate_content.py::TestXlsxStylesAlternateContent).

    Deliberate: nothing is moved. To put an element in another place lxml searches the namespace declarations around
    that place, and the declarations a document may write there cost what it likes: 2,000 wrapped cell formats under
    250 prefixes of 1,000 letters, bound on the root and bound again on the list, took 16.3 s in a workbook of 6.7 KB.
    Each alternate content that stands in no other is emptied and given a name that marks its place, the part is
    written by lxml, which searches nothing, and what its choice holds is written here (`_write_shown`) and put where
    the mark is. The names are a quarter of the SHA-256 of the part, which the part cannot hold
    (Pinned by: test_office_alternate_content.py::TestTimeOfSettling::test_time_of_the_styles_does_not_follow_the_prefixes_bound_around_them).

    What is written does not grow with the names of the namespaces: each is bound once, on the root, however many
    elements name it (Pinned by: test_office_alternate_content.py::TestXlsxStylesAlternateContent::
    test_styles_written_again_do_not_grow_with_the_names_of_their_namespaces).

    Deliberate: styles that cannot be written this way are not (`StylesNotWritten`, and openpyxl is given the stylesheet
    reduced to display formats in their place, which settles the same tree and writes none of it). Styles with a document
    type, which a part of an Office document may not have: lxml leaves it out when its name is not the root's, entities
    and all, and a default it gives an attribute goes by the written name of the element. Styles that bind a namespace
    to a name of more than 256 bytes: lxml makes the name of an element or an attribute anew each time it is asked,
    as long as its namespace is, and a document binds a namespace once and names it as often as it likes (300,000
    elements under one of 100,000 letters, in a workbook of 5 KB, took 9.3 s where openpyxl does not read them, and
    499,000 alternate contents under an element of such a namespace 47 s). The declaration is looked for in the bytes
    of the part, so one that is only quoted, in a comment or a value, counts too: asking every element of the tree what
    it binds costs more than reading the styles does. And a copy that the parser refuses although it read the part (a
    start tag of more than 10,000,000 bytes, which a value full of `"` becomes when each is written `&quot;`), or that
    holds an entry openpyxl rejects (`_openpyxl_reading._apply_stylesheet_noting_styles`). These workbooks were
    converted before
    (Pinned by: test_office_alternate_content.py::TestXlsxStylesNotWritten).

    A part without the word, as nearly all, is returned as it is after one search of its bytes (`shows_its_letters`),
    and so is one that holds the word and no alternate content, or that does not parse (left to what reads it next).
    The tree is not charged to the budget of markup: the styles have a bound of their own, which reduces them before
    they come here and refuses no workbook (`spreadsheet._stylesheet_too_large`), and openpyxl's tree of the same part
    is not charged either."""
    shown_as_written = shows_its_letters(data)
    if shown_as_written and b"AlternateContent" not in data:
        return data
    try:
        root = etree.fromstring(data, parser=_xml_parser())
    except etree.XMLSyntaxError:
        return data
    # A root that is alternate content has no place to be put in: openpyxl reads no styles there, as before
    if root.tag == ALTERNATE_CONTENT or next(root.iter(ALTERNATE_CONTENT), None) is None:
        return data
    # What is not written is told before the part is settled: the reader that takes over settles it again. In another
    # encoding the declarations are looked for in the part as lxml writes it, in UTF-8: a prefix can have letters that
    # ASCII writes as references
    if (root.getroottree().docinfo.internalDTD is not None
            or _LONG_NAMESPACE.search(data if shown_as_written else etree.tostring(root, encoding="UTF-8")) is not None):
        raise StylesNotWritten
    settle_alternate_content(root, UNDERSTOOD_BY_EXCEL)
    mark = hashlib.sha256(data).hexdigest()[:16]
    bound = _Bound("n" + mark)
    shown: list[bytes | list[bytes]] = []
    name = "m" + mark
    found = root.iter(ALTERNATE_CONTENT)
    alternate = next(found, None)
    long_names: dict[etree._Element, tuple] = {}
    while alternate is not None:
        # The ones inside this one are written with it, and passed over here before it is emptied: the search has the
        # next one in its hands already
        if len(alternate):
            _pass_over_those_inside(alternate, found)
            following = next(found, None)
            parent = alternate.getparent()
            names = long_names.get(parent)
            if names is None:
                names = _names_above(parent)
                # The name and the prefix of an element stand in the part once, each up to 50,000 letters long, and lxml
                # makes them anew each time they are asked. The long ones are kept, which are no more than the part has
                # room for (50,000 alternate contents under a name of 45,000 letters: 0.71 s, and 0.17 s as under a
                # short one; Pinned by: test_office_alternate_content.py::TestTimeOfSettling::
                # test_time_of_the_styles_does_not_follow_the_name_of_the_element_above_an_alternate_content)
                if names[2]:
                    long_names[parent] = names
            shown.append(_write_shown(alternate, *names[:2], bound))
        else:
            following = next(found, None)
            shown.append(b"")
        # The element itself marks the place, emptied and under a name in no namespace, which lxml does not look for:
        # a comment put before each of 990,000 took 200 MB, and removing an element costs a search too
        alternate.clear(keep_tail=True)
        alternate.tag = name
        alternate = following
    if bound:
        root.set("n" + mark, "")  # where the namespaces of what was written are bound, in the start tag of the root
    # An emptied element keeps the namespaces it bound itself, so they stand in its tag (none has a `"` in its name:
    # the parser refuses it)
    marks = re.compile(rb"<m" + mark.encode() + rb'''(?:\s+[^\s=]+="[^"]*")*\s*/>''')
    around = marks.split(etree.tostring(root.getroottree(), xml_declaration=True, encoding="UTF-8"))
    if len(around) != len(shown) + 1:  # a part that held its own mark, which none can
        return data
    if bound:
        declared = "".join(f' xmlns:{prefix[:-1]}="{namespace[1:].translate(_IN_AN_ATTRIBUTE)}"' for namespace, prefix in bound.items())
        around[0] = around[0].replace(f' n{mark}=""'.encode(), declared.encode(), 1)
    parts: list[bytes] = [b""] * (2 * len(shown) + 1)
    parts[0::2] = around
    parts[1::2] = shown
    if any(type(piece) is list for piece in shown):
        parts = [piece for part in parts for piece in (part if type(part) is list else (part,))]
    return b"".join(parts)


def display_formats_only(root: etree._Element) -> tuple[bytes, bool]:
    """A minimal stylesheet with the display formats (numFmts and each cell format's numFmtId) of the styles, and whether
    any display format was unreadable and dropped (such cells get the General format, so dates come out as serial numbers
    — the warning differs).

    Cells point to a position in the cell-format list with `s="n"`, so the number and order of cell formats are kept. Without
    display formats dates come out as serial numbers and amounts as raw values, so the styles are not discarded entirely. The dxf
    entries that conditional formatting points to by position are also kept in number, as empty ones. Fonts, fills and borders are
    dropped (superscript/subscript applied to a whole cell disappears with them).

    The styles are read as openpyxl reads them, or a cell takes the format of another without a word: elements are known by
    their name in any namespace, and of two lists of one kind the last counts (Pinned by:
    test_office_alternate_content.py::TestXlsxStylesNotWritten::test_reduced_styles_are_read_as_openpyxl_reads_them).

    Of alternate content, what Excel takes is counted in the place of the element, so that every cell format keeps its place
    (Pinned by: test_office_alternate_content.py::TestXlsxStylesAlternateContent). Styles without any are read as they were:
    going through 130,000 cell formats one by one took 22 ms where `findall` takes 16."""
    settled = settle_alternate_content(root, UNDERSTOOD_BY_EXCEL)

    def entries(of: str, name: str) -> list[etree._Element]:
        lists = children_shown(root, f"{{*}}{of}") if settled else root.iterchildren(f"{{*}}{of}")
        last = deque(lists, maxlen=1)
        if not last:
            return []
        return list(children_shown(last[0], f"{{*}}{name}")) if settled else last[0].findall(f"{{*}}{name}")

    # Formats whose id is not a number are dropped, and cell formats pointing to such an id, or to one openpyxl cannot hold,
    # become General (0) — carried over
    # as is, they would be rejected again.
    number_formats = entries("numFmts", "numFmt")
    ids = [xf.get("numFmtId") for xf in entries("cellXfs", "xf")]
    usable = {number: is_format_id(number) for number in set(ids)}  # each once: 130,000 cell formats name a few of them
    lost = (any(not is_number(fmt.get("numFmtId")) or not fmt.get("formatCode") for fmt in number_formats)
            or any(number is not None and not known for number, known in usable.items()))
    formats = [(fmt.get("numFmtId"), fmt.get("formatCode", "")) for fmt in number_formats if is_number(fmt.get("numFmtId"))]
    cell_formats = [number if usable[number] else "0" for number in ids]
    return number_formats_stylesheet(formats, cell_formats, len(entries("dxfs", "dxf"))), lost


def number_formats_stylesheet(formats: list[tuple[str, str]], cell_formats: list[str], differential: int) -> bytes:
    """A minimal stylesheet: the display formats (id, format code), one cell format per entry of `cell_formats` (its numFmtId) and
    `differential` empty dxf entries."""
    number_formats = "".join(f'<numFmt numFmtId="{number}" formatCode="{html.escape(code)}"/>' for number, code in formats)
    cell_xfs = "".join(f'<xf numFmtId="{number}" applyNumberFormat="1"/>' for number in cell_formats) or '<xf numFmtId="0"/>'
    return (f'<styleSheet xmlns="{SHEET_MAIN_NS}"><numFmts>{number_formats}</numFmts><fonts><font/></fonts>'
            '<fills><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill></fills>'
            '<borders><border/></borders><cellStyleXfs><xf numFmtId="0"/></cellStyleXfs>'
            f'<cellXfs>{cell_xfs}</cellXfs><cellStyles><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles>'
            f"<dxfs>{'<dxf/>' * differential}</dxfs></styleSheet>").encode()


def is_number(value: str | None) -> bool:
    # Digits `int()` refuses (more than 4,300 of them) are not a number either: a cell style index like that rejected the whole
    # document (Pinned by: test_audit_spreadsheet.py::TestIntegerAttributesTooLongToRead).
    return value is not None and value.strip().isascii() and decimal_int(value.strip(), None) is not None


def is_format_id(value: str | None) -> bool:
    """Whether openpyxl can take this as the number format of a cell format: it holds it in 32 bits, and a larger number,
    which no display format has, got the whole workbook rejected
    (Pinned by: test_office_alternate_content.py::TestXlsxStylesNotWritten::test_number_format_openpyxl_cannot_hold)."""
    return is_number(value) and int(value) < 1 << 31
