"""What the HTML modules share: the tag sets and limits used by more than one of them, the state of the rendering in
progress (nesting depths, whether a cell or a heading is being written), and the placeholders that keep a piece of
finished text in the tree.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from functools import lru_cache
import re

from bs4 import BeautifulSoup, Tag, XMLParsedAsHTMLWarning
from bs4.builder import builder_registry
from bs4.element import NavigableString, PageElement, Script, Stylesheet
from lxml import etree

from opendockit._compat import sum
from opendockit.exceptions import DocumentTooLargeError
from opendockit.extractors._xml import TOO_MUCH_MARKUP, charge_markup, markup_allowed
from opendockit.models import quiet_warnings


# The modules that hand markup to the HTML parser, as the regex `models.quiet_warnings` matches the module a warning comes
# from. bs4 warns about a page that starts with an XML declaration at the place that called it, and the filter that keeps
# that warning from the caller of `convert` names these modules only
# (Pinned by: test_core_html.py::TestPagesWithAnXmlDeclaration).
_PARSER_CALLERS = r"opendockit\.extractors\._?html"

# Which tree builder reads a page like a browser.
#
# Malformed and multi-part pages (content after `</html>`, a second concatenated document, raw-text elements such as
# <textarea>/<xmp>, the later parts of a mail) are only read whole by a parser that follows HTML5. libxml2 has the HTML5
# tokenizer from 2.14, which lxml's Linux and macOS wheels bundle from lxml 6.0 — but its Windows wheels still bundle 2.11,
# and no lxml release changes that (7.0.0b1 was measured to bundle 2.11.9 as well). There, html5lib builds the tree instead:
# it is a full HTML5 parser, and bs4 can use it to build the same kind of tree. It costs 2 to 4 times the parse of an
# ordinary page, and far more on the two shapes it is quadratic on (`_HTML5LIB_MAX_CHARS`, `_HTML5LIB_MAX_DEPTH`), which is
# why it is not used where libxml2 is new enough.
# Where neither is available the old reading stays, and `html._OLD_PARSER_WARNING` says what may be missing
# (Pinned by: test_core_html.py::TestOlderHtmlParser).
HTML5_TOKENIZER = etree.LIBXML_VERSION >= (2, 14)
try:
    import html5lib as _html5lib
except ImportError:   # not installed: only the default dependency on Windows brings it
    _html5lib = None
TREE_BUILDER = "lxml" if HTML5_TOKENIZER or _html5lib is None else "html5lib"
# Whether the pages above are read whole, whichever builder does it.
READS_LIKE_A_BROWSER = HTML5_TOKENIZER or _html5lib is not None


# How large a page html5lib may read. Its tokenizer is Python, and the time it spends on the text an unclosed raw-text
# element (<textarea>, <xmp>, <plaintext>) swallows grows with the square of that text: measured on Windows 11, a page of
# 272 KB took 0.29 s, one of 547 KB 4.1 s and one of 1.12 MB 36.8 s, where libxml2 took 0.05 s, 0.05 s and 0.14 s. An
# ordinary page, attributes and all, costs only 2 to 4 times as much, but the shape cannot be known before parsing, so the
# limit is on size. Past it the page is read by the older parser and reported, which is what an install without html5lib
# does: a large page is never slower than it was
# (Pinned by: test_core_html.py::TestLargePagesKeepTheOlderParser).
_HTML5LIB_MAX_CHARS = 256 * 1024

# The builder for the document being read — the page, or one body of a mail — set by `html._read_one_document` from that
# document's own text, never from the file it came in (a mail's attachments are not HTML). One document is read by one
# builder from beginning to end: the front check of a large page parses a slice of it (`_extract_front`), and a slice small enough for
# html5lib while the whole page was not gave the two readings different text, so a limit met by the whole conversion was
# reported as exceeded (Pinned by:
# test_core_html_raw_text_and_removal.py::TestUnclosedRawTextElementInALargePage::test_textarea_closed_after_the_front_is_not_read_as_html).
builder_for_document: ContextVar[str | None] = ContextVar("builder_for_document", default=None)


# How deeply a page html5lib reads may nest. Its tree construction walks the open elements for every tag, so the time grows
# with the square of the nesting: measured on Windows 11, 2,000 nested `<div>` took 0.28 s, 4,000 took 1.05 s and 8,000 took
# 6.18 s, where libxml2 took 0.01 s, 0.02 s and 0.05 s — and closing every one of them makes no difference (8,000 closed:
# 5.86 s). Size does not catch this: the 8,000-deep page is 39 KB. Real pages nest a few tens deep
# (Pinned by: test_core_html.py::TestDeeplyNestedPagesKeepTheOlderParser).
_HTML5LIB_MAX_DEPTH = 1_000

# Elements left out of the depth estimate below, because markup leaves them open as a matter of course and HTML closes them
# on its own: counting them would read an ordinary page of unclosed `<p>` as thousands deep and send it to the older parser,
# which is the very markup html5lib is here for. Void elements never nest at all.
_SELF_CLOSING = frozenset({"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source",
                           "track", "wbr"})
_AUTO_CLOSING = frozenset({"p", "li", "dt", "dd", "option", "optgroup", "tr", "td", "th", "thead", "tbody", "tfoot",
                           "caption", "colgroup", "rt", "rp", "html", "head", "body"})
_TAG = re.compile(r"<(/?)([a-zA-Z][^\s/>]*)")

# How many raw-text elements (<textarea>, <xmp>, <plaintext>) may be left open before the page goes to the older parser.
# Each one swallows the rest of the document, and html5lib spends time on that text in proportion to its square, so a page
# that leaves thousands of them open is quadratic in their number as well: 2,000 took 0.6 s and 8,000 took 9.1 s. The number
# is `_html_dom._MAX_REOPENED`, the point at which the repair pass stops re-reading what was swallowed anyway, so nothing is
# given up that was being repaired
# (Pinned by: test_core_html_mail_hidden_and_frames.py::TestRawTextElementsLeftOpen::test_many_unclosed_elements_take_linear_time).
_HTML5LIB_MAX_RAW_TEXT_LEFT_OPEN = 16
_RAW_TEXT = frozenset({"textarea", "xmp", "plaintext"})


def _too_slow_a_shape(markup: str, depth_limit: int) -> bool:
    """Whether the markup is one of the shapes html5lib is quadratic on: nested deeper than `depth_limit`, or leaving more
    than `_HTML5LIB_MAX_RAW_TEXT_LEFT_OPEN` raw-text elements open.

    An estimate, not the tree: elements that close themselves or that HTML closes for you are left out (`_SELF_CLOSING`,
    `_AUTO_CLOSING`), and a stray end tag only ever lifts the depth back up. It is read once and stops at the first limit
    reached, so it costs a fraction of either parse.
    """
    depth = 0
    left_open = 0
    for match in _TAG.finditer(markup):
        name = match.group(2).lower()
        closing = bool(match.group(1))
        if name in _RAW_TEXT:
            left_open += -1 if closing else 1
            if left_open > _HTML5LIB_MAX_RAW_TEXT_LEFT_OPEN:
                return True
        if name in _SELF_CLOSING or name in _AUTO_CLOSING:
            continue
        if closing:
            depth = max(0, depth - 1)
        else:
            depth += 1
            if depth > depth_limit:
                return True
    return False


def builder_for(markup: "str | bytes") -> str:
    """The builder to read one document with: html5lib unless the markup is one of the shapes it is slow on.

    Takes the file as it arrived or the text it decoded to; the size is checked first, so the bytes are never copied for a
    document large enough for that to matter. Only tag names are read from them, and those are ASCII.
    """
    if TREE_BUILDER != "html5lib":
        return TREE_BUILDER
    if len(markup) > _HTML5LIB_MAX_CHARS:
        return "lxml"
    if isinstance(markup, bytes):
        markup = markup.decode("latin-1", "replace")
    return "lxml" if _too_slow_a_shape(markup, _HTML5LIB_MAX_DEPTH) else TREE_BUILDER


def parse_html(markup: str, *, lenient: bool = False) -> BeautifulSoup:
    """The tree of a page, built by whichever parser reads it like a browser here.

    Every HTML tree of this package is built through this function, so that the choice is made in one place. The warning
    filter is part of it: bs4 warns about a page that starts with an XML declaration, at the place that called it.

    `lenient` asks for the forgiving parser whatever this platform would otherwise use. It is for a question about what the
    markup holds rather than about what a browser would show: an HTML5 parser drops a `<frameset>` that comes after body
    content, which is right for rendering and wrong for noticing that a saved page keeps its body in a frame (Pinned by:
    test_audit_html_text.py::TestFrameCheckOfASavedPageWithoutFrames::test_body_inside_a_frame_is_still_reported).
    """
    # Inside a package that was counted from its archive before it was opened (a DOCX: imported content, w:altChunk), the
    # text parsed here is what that count could not see: a chunk that starts with a letter is no markup to it, and the
    # HTML of an `afchunk.mht` is MIME-encoded (Pinned by: test_markup_budget.py::TestContentTheArchiveCountCannotSee).
    charge_markup(markup, counted_whole=True)
    if lenient:
        builder = "lxml"
    else:   # the document's builder; outside a document (a lone call) decided from this markup alone
        builder = builder_for_document.get() or builder_for(markup)
    room = _room_for_a_tree()
    with quiet_warnings((XMLParsedAsHTMLWarning, _PARSER_CALLERS)):
        if room is None or (builder != "html5lib" and _surely_within(markup, room)):
            soup = BeautifulSoup(markup, builder)   # no budget (outside a conversion, a workbook), or none needed
        else:
            soup = _counted_soup(markup, builder, room)
    if builder == "html5lib":
        _type_the_text_of_scripts_and_styles(soup)
    return soup


# What one HTML tree may hold: as many nodes as the conversion's budget of markup allows (`_xml.markup_budget`), counted
# where bs4 makes them and not in the bytes of the page, which do not show them. An element, a text between two tags or
# a comment is a node of the first budget; an attribute is one of the second, and so is every fourth word of an attribute
# bs4 splits into a list (`class`, `rel`, ...). Measured before this, each in a file under 400 KB: 10,000 elements of 936
# attributes without a value (no `=`) took 2 GB as the chapter of an EPUB; one `class` of 150 MB, which is one
# attribute, 2.4 GB as imported content of a DOCX (16 MB for each MB, a string and a list slot for every word); and
# where html5lib builds the tree, 400 formatting elements left open before 5,000 paragraphs are opened again in each: 2
# million elements from 5,400 tags, 1.7 GB. A page of its own had no budget at all (45 MB of `<b>`: 3 GB).
# It is a bound on one tree and is not spent: a page is parsed more than once (its front, its title, its frames), one
# tree at a time. The rest of an element left open, read again and set into the tree it came from, is part of that tree
# and counts on from it (`parts_of`). What a package charges for the markup it hands over (`charge_markup`) is spent as
# before. The nodes are the nodes that are made: a table of 630,000 empty cells, which was read before there was a
# budget, has as many closing tags and is still read.
# (Pinned by: test_html_node_budget.py)
_WORDS_PER_NODE = 4
# The room of the tree whose parts are being parsed (`parts_of`): [nodes, words of attributes] still allowed
_room: ContextVar[list[int] | None] = ContextVar("html_tree_room", default=None)
_ROOM = "_opendockit_room"   # where a counted tree keeps what it left of its room, for its parts
# Every attribute bs4 may split, whatever the element (`HTMLTreeBuilder.DEFAULT_CDATA_LIST_ATTRIBUTES`): counting the
# words of one it then leaves whole costs a page nothing it would notice.
_SPLIT_ATTRIBUTES = frozenset({"class", "dropzone", "accesskey", "rev", "rel", "headers", "accept-charset", "archive", "sizes",
                               "sandbox", "for"})
# Past this length the words are not counted but taken as the most they can be, one for every two characters: counting
# them would make the list the count is there to refuse.
_COUNTED_VALUE_CHARS = 4096


def _room_for_a_tree() -> list[int] | None:
    """What the tree about to be built may hold, [nodes, words of attributes]: what is left for the tree it is a part
    of, or the conversion's budgets; None without a budget."""
    room = _room.get()
    if room is not None:
        return room
    allowed = markup_allowed()
    return None if allowed is None else [allowed[0], allowed[1] * _WORDS_PER_NODE]


@contextmanager
def parts_of(soup: BeautifulSoup) -> Iterator[None]:
    """The trees parsed inside are parts of `soup`, set into it afterwards (the rest of an element left open, read
    again: `_html_dom._reopen_raw_text_elements`), and have the room it left. Each bounded by itself, seventeen of them
    made a tree of seventeen times the budget. A tree that was built without the count is taken to have left the whole
    budget: twice the budget is the most the tree and its parts can come to."""
    room = soup.__dict__.get(_ROOM)   # not `getattr`: a name bs4 does not know is looked for as an element
    token = _room.set(room if room is not None else _room_for_a_tree())
    try:
        yield
    finally:
        _room.reset(token)


# The characters an attribute of an element, or a word of its value, has to come after: white space, `/`, a quote, its
# own `=`, or a character reference, which may stand for white space (`a&#9;b` is two words). Python's white space, which
# is what bs4 splits a value at, has these below U+0080 (U+001C to U+001F with them).
_SPACES = (" ", "\n", "\t", "\r", "\f", "\v", "\x1c", "\x1d", "\x1e", "\x1f", "/")
_MARKS = ('"', "'", "=", "&")
_SEPARATORS = _SPACES + _MARKS
# A node libxml2 makes has a `<` of its own or is one of two a `<` can give: on 220,000 generated pages the most was
# 2.05 elements, texts and comments for each `<`.
_NODES_PER_TAG = 2
# libxml2 hands a character reference, and every NUL, to bs4 as a text of its own, and bs4 keeps each until the text
# they are part of ends: 83 MB for each MB of NUL, in a script too, which no count of nodes saw (12 MB took 1 GB, and
# so did a 66 KB DOCX that imports them). Eight texts handed over after the first of a text count as a node, which is
# about what they weigh; the first is the node itself (counted too, a listing of 90,000 files that was read was refused)
# (Pinned by: test_html_node_budget.py::TestTextsHandedOverOneByOne)
_TEXTS_PER_NODE = 8
_NEITHER = bytes(sorted(set(range(256)) - set("".join(("<", *_SEPARATORS)).encode())))


def _surely_within(markup: str, room: list[int]) -> bool:
    """Whether the tree libxml2 builds from the markup cannot pass the budgets, by what is cheap to count in its text:
    then it is built without the count, which costs every node a call (6 % of the parse of an ordinary page, which
    is why the count is not simply always made). Nearly every page is: these bounds are far above what one holds
    (the most of 3,130 real pages, chapters and mails: 43,000 nodes, 22,000 attributes).

    Not asked where html5lib builds the tree: the elements it opens again have no `<` of their own."""
    size = len(markup)
    # A page of half a million characters or fewer, under the default budget, needs no look at all: every character a
    # `<`, and every one four bytes of UTF-8, would still be within
    if size * _NODES_PER_TAG + 8 <= room[0] and size * 4 * _WORDS_PER_NODE <= room[1]:
        return True
    tags = separators = handed = 0
    for encoded in _pieces(markup):
        kept = encoded.translate(None, _NEITHER)   # one pass: the `<` and the separators are what is left
        tags += kept.count(b"<")
        handed += kept.count(b"&") + encoded.count(b"\x00")   # each is a text handed over by itself (`_TEXTS_PER_NODE`)
        # White space above U+007F is not looked for character by character here: there is no more of it than
        # characters above U+007F, and no more of those than bytes UTF-8 adds to write them.
        separators += len(kept) + len(encoded)
    separators -= tags + size
    return tags * _NODES_PER_TAG + 8 + handed // _TEXTS_PER_NODE <= room[0] and separators * _WORDS_PER_NODE <= room[1]


def _pieces(markup: str) -> Iterator[bytes]:
    """The text in UTF-8, a megabyte of characters at a time: encoded whole, a page of 47 MB that is one script weighed
    45 MB more than before it was looked at."""
    for start in range(0, len(markup), 1 << 20):
        yield markup[start:start + (1 << 20)].encode("utf-8", "surrogatepass")


# White space as libxml2 takes it between the attributes of a start tag, and `/`, to " "; every other byte to "x": then
# " x" is where a run of them ends. The five other characters Python takes for white space (U+000B, U+001C to U+001F)
# are part of a name to libxml2: taken for white space here, 22 million attributes named U+001C were one run.
_RUNS = bytes.maketrans(bytes(range(256)), bytes(32 if byte in b" \n\t\r\f/" else 120 for byte in range(256)))
# How much of a page libxml2 is handed at a time while its tree is counted (`_PieceFed`)
_PIECE_CHARS = 1 << 20


def _places(piece: str | bytes) -> int:
    """No fewer than the attributes a start tag can have inside `piece`: an attribute starts after a run of white space
    or `/`, or after a quote (`a="1"b="2"`). On 300,000 generated start tags the runs alone were too few for 10,000 and
    the two together for none."""
    encoded = piece.encode("utf-8", "surrogatepass") if isinstance(piece, str) else piece
    # one more: a run may end where the piece does
    return encoded.translate(_RUNS).count(b" x") + 1 + encoded.count(b'"') + encoded.count(b"'")


class _PieceFed:
    """libxml2's parser for a counted tree, handed the page a piece at a time, so that one start tag of more attributes
    than a tree may hold is refused before it is read to its end.

    The count made while the tree is built (`_CountedSoup`) comes too late for such a tag: libxml2 gathers all its
    attributes before it hands the element over, 16 MB for each MB of `<p ab ab ab ...>`. Nothing in the text says
    where a start tag is, short of parsing it: counted over the whole text, the places an attribute can start refused
    pages of some ten nodes, 31 MB of numbers in a `<pre>` or 40 MB of records in a script, which libxml2 hands over as
    it reads them. So the parser is asked: after each piece, whether anything came of it, an element, a text or a
    comment (`_progress`). While nothing does, it is inside one thing it has not finished, and the places
    of that stretch are counted, from the piece before the first that gave nothing; the next piece is not handed over
    when they pass what a tree may hold of attributes. An ordinary page gives something for every piece and is not
    looked at. Known accepted gap: a comment or one attribute value is such a stretch too, and one of more than four
    million words, which is past 20 MB of it, refuses the page.
    (Pinned by: test_html_node_budget.py::TestOneStartTag)"""

    def __init__(self, parser: object, soup: BeautifulSoup, left: list[int], most: int) -> None:
        self._parser = parser
        self._soup = soup
        self._left = left
        self._most = most

    def _progress(self) -> tuple[int, int]:
        return self._left[0], len(self._soup.current_data)   # a text is gathered there until it ends

    def feed(self, markup: str | bytes) -> None:
        parser = self._parser
        if len(markup) <= _PIECE_CHARS:
            parser.feed(markup)
            return
        before = self._progress()
        earlier = None   # the piece before, in which the stretch libxml2 has not finished may have begun
        places = None    # of that stretch; None while every piece gives something
        for start in range(0, len(markup), _PIECE_CHARS):
            piece = markup[start:start + _PIECE_CHARS]
            if places is not None:
                places += _places(piece)
                if places > self._most:
                    raise DocumentTooLargeError(TOO_MUCH_MARKUP)
            parser.feed(piece)
            now = self._progress()
            if now != before:
                places = None
            elif places is None:
                places = _places(piece) + (_places(earlier) if earlier is not None else 0)
            before = now
            earlier = piece

    def close(self) -> object:
        return self._parser.close()


def ensure_html_fits(markup: str) -> None:
    """Refuse markup whose HTML tree would hold more attributes than the conversion's budgets allow, for a caller that
    has libxml2 build that tree itself, where nothing can be counted on the way (the chapter of an EPUB that is not XML,
    `epub._parse_chapter`: 10,000 elements of 936 attributes without a value were 1.6 GB there). Its elements the
    caller has charged: libxml2 makes no more of them than the text has `<`, and three. Costs a tree of bs4's, counted
    and dropped, only where the text has more places an attribute can start than the tree may hold attributes: built
    for every chapter the cheap bound on the nodes did not clear, one of 120,000 paragraphs took 6.3 s where it had
    taken 3.7 s."""
    room = _room_for_a_tree()
    if room is not None and sum(map(_places, _pieces(markup))) * _WORDS_PER_NODE > room[1]:
        with quiet_warnings((XMLParsedAsHTMLWarning, _PARSER_CALLERS)):
            _counted_soup(markup, "lxml", room)


def _spend_attributes(left: list[int], attributes) -> None:
    """Take the attributes of one element from `left`: a dict as libxml2 hands them over, or the pairs html5lib gives an
    element it opens again, whose values bs4 has split already."""
    if not isinstance(attributes, dict):
        attributes = dict(attributes)
    spent = len(attributes) * _WORDS_PER_NODE
    if not _SPLIT_ATTRIBUTES.isdisjoint(attributes):
        for name in _SPLIT_ATTRIBUTES.intersection(attributes):
            value = attributes[name]
            if isinstance(value, str):
                spent += len(value.split()) if len(value) <= _COUNTED_VALUE_CHARS else len(value) // 2
            elif isinstance(value, list):
                spent += len(value)
    left[1] -= spent
    if left[1] < 0:
        raise DocumentTooLargeError(TOO_MUCH_MARKUP)


# bs4's own, bound here: looked up through the name `BeautifulSoup` at every node, they followed whatever the name was
# set to afterwards
_soup_starttag = BeautifulSoup.handle_starttag
_soup_new_tag = BeautifulSoup.new_tag
_soup_object_was_parsed = BeautifulSoup.object_was_parsed


class _CountedSoup(BeautifulSoup):
    """A tree that counts its nodes while it is parsed (`_left`, None afterwards: then it is an ordinary tree). libxml2
    hands every element to `handle_starttag`, with its attributes as it read them; html5lib makes elements through
    `new_tag`, also the ones it opens again, and sets their attributes afterwards (`_counted_soup`). A text or a
    comment comes through `object_was_parsed` from either."""

    _left: list[int] | None = None
    _handed = 0   # texts handed over so far (`_TEXTS_PER_NODE`)

    def handle_starttag(self, name, namespace, nsprefix, attrs, *args, **kwargs):
        left = self._left
        if left is not None:
            left[0] -= 1
            if left[0] < 0:
                raise DocumentTooLargeError(TOO_MUCH_MARKUP)
            if attrs:
                _spend_attributes(left, attrs)
        return _soup_starttag(self, name, namespace, nsprefix, attrs, *args, **kwargs)

    def handle_data(self, data):
        left = self._left
        if left is not None and self.current_data:   # not the first of its text: that one is the node the text makes
            handed = self._handed = self._handed + 1
            if not handed % _TEXTS_PER_NODE:
                left[0] -= 1
                if left[0] < 0:
                    raise DocumentTooLargeError(TOO_MUCH_MARKUP)
        self.current_data.append(data)   # all bs4's own does

    def new_tag(self, *args, **kwargs):
        self._spend_node()
        return _soup_new_tag(self, *args, **kwargs)

    def object_was_parsed(self, *args, **kwargs):
        # html5lib brings its elements here too, which `new_tag` has counted: an element it builds counts twice, and
        # no page it is given (256 KB at most) has so many that it matters. Leaving them out here ran low: it sets some
        # texts into the tree by other ways (109 of 6,000 generated pages, by three nodes at most)
        left = self._left
        if left is not None:
            left[0] -= 1
            if left[0] < 0:
                raise DocumentTooLargeError(TOO_MUCH_MARKUP)
        return _soup_object_was_parsed(self, *args, **kwargs)

    def _spend_node(self) -> None:
        left = self._left
        if left is not None:
            left[0] -= 1
            if left[0] < 0:
                raise DocumentTooLargeError(TOO_MUCH_MARKUP)


def _counted_soup(markup: str, builder: str, room: list[int]) -> BeautifulSoup:
    """The tree of the markup, counted while it is built. A tree of its own spends a copy of `room`; a part of another
    tree (`parts_of`) spends that tree's room itself."""
    left = room if _room.get() is room else list(room)
    tree_builder = builder_registry.lookup(builder)()
    split = None
    soup = _CountedSoup.__new__(_CountedSoup)
    if builder == "html5lib":
        # html5lib gives an element its attributes after making it, through this method of the builder and nothing of
        # the tree's. It is private to bs4: where a release has none, the conversion fails rather than reads uncounted.
        # (It is given no page of more than 256 KB, which is no more attributes than that.)
        split = tree_builder._replace_cdata_list_attribute_values

        def counted(tag_name, attributes):
            if attributes:
                _spend_attributes(left, attributes)
            return split(tag_name, attributes)

        tree_builder._replace_cdata_list_attribute_values = counted  # fingerprinted in test_library_patches.py (RELIED_ON)
    elif HTML5_TOKENIZER:
        # A libxml2 without the HTML5 tokenizer (the Windows wheels) is not handed the page in pieces: it hands over
        # no text before the tag after it, nor the content of a script before its end, so a piece nothing came of
        # says nothing there, and 31 MB of numbers in a `<pre>` or 40 MB of records in a script were refused as one
        # start tag. Known accepted gap: one start tag is not bounded there before it is read, as it was not before
        # (Pinned by: test_html_node_budget.py::TestParserThatHoldsTextBack)
        parser_for = tree_builder.parser_for
        most = (markup_allowed() or (0, left[1]))[1]   # the attributes a tree may hold
        tree_builder.parser_for = lambda encoding: _PieceFed(parser_for(encoding), soup, left, most)
    soup.__dict__["_left"] = left
    try:
        soup.__init__(markup, builder=tree_builder)
    finally:
        soup.__dict__["_left"] = None
        tree_builder.__dict__.pop("parser_for", None)
        if isinstance(getattr(tree_builder, "parser", None), _PieceFed):
            tree_builder.parser = tree_builder.parser._parser   # as bs4 leaves it
        if split is not None:   # the tree keeps its builder: left counting, every tag made in it later was counted too
            del tree_builder._replace_cdata_list_attribute_values
    soup.__dict__[_ROOM] = left
    return soup


# The text of these elements is not content, and bs4 gives it a string class of its own so that `get_text()` can leave it
# out. The class is only applied where libxml2 builds the tree: html5lib leaves the text an ordinary string, while the tag
# still says it keeps `Script` / `Stylesheet` — so `get_text()` on it matched nothing and came back empty. The TeX of a
# `<script type="math/tex">`, which is the only thing the formula is written in on a page MathJax has not rendered, was
# read back that way and vanished. Given its class here, so that nothing downstream has to know which parser built the tree
# (Pinned by: test_core_html.py::TestMathMl::test_tex_in_a_mathjax_script_is_the_formula).
_TEXT_CLASSES = (("script", Script), ("style", Stylesheet))


def _type_the_text_of_scripts_and_styles(soup: BeautifulSoup) -> None:
    classes = dict(_TEXT_CLASSES)
    for element in soup.find_all(list(classes)):
        for child in list(element.contents):   # replaced as we go
            if type(child) is NavigableString:
                child.replace_with(classes[element.name](str(child)))


# Elements that are not content. Removed whole.
# nav is the site menu. footer is kept because it may hold information such as contact details. aside is removed only outside
# the main content (main/article), where it is taken for a side menu or an ad (`_drop_sidebars`).
# input/select/textarea are not removed — the values entered into a saved form are there (`_put_form_values`).
# button: only expander buttons (`_keep_expander_buttons`) keep their text; the rest are removed.
# The parser leaves the content of noframes/noembed as raw text, so it came out tags and all
# (Pinned by: test_core_html_mail_hidden_and_frames.py::TestNoFrames).
# `<object>` and `<canvas>` are not removed: what they hold is the fallback content a page shows where the object or the drawing
# cannot be shown, which is the case here (`<object data="x.pdf"><p>…</p></object>` gave 'No text was extracted')
# (Pinned by: test_core_html.py::TestFallbackContentOfObjectAndCanvas).
# `<datalist>` is the list of suggestions an input offers while one types, which a browser never draws: its options came out
# glued into one word after the field (`City AfghanistanAlbania…`), and so did the fallback `<select>` some pages put in it
# (Pinned by: test_text_html.py::TestFormValues::test_suggestions_of_a_datalist_are_left_out).
# What `<video>` and `<audio>` hold is for browsers that cannot play them, as `<noembed>` is, and a browser that can never shows
# it: "Your browser does not support the video tag." came out as a paragraph of the page, glued to the one of the audio after it
# (Pinned by: test_text_html.py::TestMediaFallbackAndQuotes). Their text alternative is a caption file (`<track>`).
_DROP_TAGS = ["script", "style", "noscript", "noframes", "noembed", "template", "svg", "iframe", "embed", "button", "head", "nav",
              "datalist", "video", "audio"]
def _unrendered(soup: BeautifulSoup) -> list[Tag]:
    """The elements of `_DROP_TAGS`, to be removed whole.

    An `<embed>` has no content and no end tag, but libxml2 does not know it as such: whatever follows it up to the end of
    the element around it became its content, and was removed with it. A page with a Flash banner near its top came out as
    'No text was extracted', its article inside the `<embed>`. One that holds something is made a plain element instead,
    without its attributes (`hidden` is common on a sound), so that what follows it stays where it is
    (Pinned by: test_core_html_blocks.py::TestAnEmbedHasNoContent)."""
    dropped = []
    for tag in soup.find_all(_DROP_TAGS):
        if tag.name == "embed" and tag.contents:
            tag.name = "span"
            tag.attrs = {}
        else:
            dropped.append(tag)
    return dropped


# An aside inside these elements is a warning/note box of the main content (`_drop_sidebars`). An element with one of these ARIA
# roles is the same landmark: Sphinx themes, docs.python.org and Read the Docs mark the body `<div role="main">`, and their
# footnotes, topics and sidebars (`<aside>` since docutils 0.18) were removed as side menus
# (Pinned by: test_core_html_blocks.py::TestAsideInsideTheMainContent::test_aside_inside_a_role_main_element_is_kept).
_MAIN_CONTENT_TAGS = ["main", "article"]
_MAIN_CONTENT_ROLES = frozenset(_MAIN_CONTENT_TAGS)


def _is_main_content(tag: Tag) -> bool:
    """Whether `tag` is the main content: a `<main>` / `<article>`, or an element whose ARIA role is main or article."""
    return tag.name in _MAIN_CONTENT_TAGS or not _MAIN_CONTENT_ROLES.isdisjoint(str(tag.get("role") or "").lower().split())


# Marks for checkboxes and radio buttons. The same characters as DOCX legacy form fields (docx.py).
_CHECKED, _UNCHECKED = "☒", "☐"


# A code block. Its text is the code as written, so no script or strikethrough marks are put inside (`_html_dom._mark_scripts`,
# `_mark_struck_text`). Inline code is not protected: it is written without backticks, and `<del><code>foo()</code></del>`
# would lose that it is struck.
_CODE_BLOCKS = frozenset({"pre"})


_HEADINGS = {"h1": 1, "h2": 2, "h3": 3, "h4": 4, "h5": 5, "h6": 6}


# Block elements. legend/hgroup/search were missing, so text ran into what followed, as in '신청인 정보이름: 홍길동'
# (legend "신청인 정보" glued to "이름: 홍길동") (Pinned by: test_core_html.py::TestBlockElements).
_BLOCK_TAGS = {"address", "article", "aside", "blockquote", "dd", "details", "dialog", "div", "dl", "dt",
               "fieldset", "figcaption", "figure", "footer", "form", "header", "hgroup", "hr", "legend", "main", "nav", "p",
               "search", "section", "summary", "caption", "center"}


# The answer of a folded question (`<dd>`, `_html_dom._folded_answers`): hidden by its own style until a script opens it. Decided
# by the declaration that wins (`style_sets`), like hiding: matched on the raw text, `/* display:none */` or a later
# `display:block` made a shown answer a folded one (Pinned by:
# test_core_html_mail_hidden_and_frames.py::TestHidingDecidedByTheWinningDeclaration::test_shown_answer_of_a_list_is_not_folded).
FOLDED_VALUES = {"display": "none"}

# A declaration of an inline style: `name: value`, with `!important` at its end.
_STYLE_DECLARATION = re.compile(r"\s*([\w-]+)\s*:(.*)", re.DOTALL)
_IMPORTANT = re.compile(r"!\s*important\s*$", re.IGNORECASE)
_STYLE_COMMENT = re.compile(r"/\*.*?(?:\*/|$)", re.DOTALL)
_GLOBAL_VALUES = frozenset({"inherit", "initial", "unset", "revert", "revert-layer"})
# The values a browser accepts for the properties that hide (the first word of the value): a declaration with any other value is
# invalid and dropped, so an earlier one stays in force — `display:none; display:bogus` is hidden (Pinned by:
# test_core_html_mail_hidden_and_frames.py::TestHidingDecidedByTheWinningDeclaration::test_invalid_later_declaration_does_not_show_it).
_KNOWN_VALUES = {
    "display": _GLOBAL_VALUES | {
        "none", "contents", "block", "inline", "inline-block", "flow", "flow-root", "flex", "inline-flex", "grid",
        "inline-grid", "table", "inline-table", "table-row-group", "table-header-group", "table-footer-group", "table-row",
        "table-cell", "table-column-group", "table-column", "table-caption", "list-item", "run-in", "ruby", "ruby-base",
        "ruby-text", "ruby-base-container", "ruby-text-container", "math", "-webkit-box", "-webkit-inline-box", "-webkit-flex",
        "-webkit-inline-flex", "-moz-box", "-moz-inline-box", "-ms-flexbox", "-ms-inline-flexbox", "-ms-grid",
        "-ms-inline-grid", "grid-lanes", "inline-grid-lanes"},
    "visibility": _GLOBAL_VALUES | {"visible", "hidden", "collapse"},
    "content-visibility": _GLOBAL_VALUES | {"visible", "hidden", "auto"},
}
# A value computed from a variable or a function is valid when the style is read; what it becomes is not known here.
_COMPUTED_VALUE = re.compile(r"(?:var|env|attr)\(", re.IGNORECASE)


# The longest inline style whose properties are kept for the next time it is asked about (`_style_properties`): the cache lives
# as long as the process, and kept whole, a thousand styles of a few MB held a server's memory long after their pages.
_CACHED_STYLE_CHARS = 4_096


def _style_properties(style: str) -> dict[str, str]:
    """The properties of an inline style that hide (`display`, `visibility`, `content-visibility`) and the first word of the value
    that wins for each (lowercase), as a browser applies them (`_read_style_properties`). A page checks one style several
    times — hidden, then under a hidden ancestor, then for a visible descendant — so the result for a short style is kept (the
    returned dict is shared: not to be changed)
    (Pinned by: test_core_html_mail_hidden_and_frames.py::TestHidingDecidedByTheWinningDeclaration::
    test_long_styles_are_not_kept_after_their_page)."""
    return _cached_style_properties(style) if len(style) <= _CACHED_STYLE_CHARS else _read_style_properties(style)


@lru_cache(maxsize=1024)
def _cached_style_properties(style: str) -> dict[str, str]:
    return _read_style_properties(style)


def _read_style_properties(style: str) -> dict[str, str]:
    """Comments left out, the declarations split at `;`, the last valid one written wins unless an earlier one is `!important`
    and it is not. One pass over the style (linear time)."""
    if "/*" in style:
        style = _STYLE_COMMENT.sub("", style)
    properties: dict[str, str] = {}
    important: set[str] = set()
    for declaration in style.split(";"):
        match = _STYLE_DECLARATION.match(declaration)
        if match is None:
            continue
        name = match.group(1).lower()
        value = match.group(2)
        marked = _IMPORTANT.search(value)
        if marked is not None:
            value = value[:marked.start()]
        elif name in important:
            continue
        words = value.split(None, 1)
        word = words[0].lower() if words else ""
        known = _KNOWN_VALUES.get(name)
        if known is None:
            continue   # only the properties that hide are asked about (and kept, `_cached_style_properties`)
        if word not in known and not _COMPUTED_VALUE.match(word):
            continue   # invalid: a browser drops the declaration
        if marked is not None:
            important.add(name)
        properties[name] = word
    return properties


def style_sets(style: str, values: dict[str, str]) -> bool:
    """Whether the winning declaration (`_style_properties`) of one of the properties of `values` in an inline style has that
    property's value."""
    if ":" not in style:
        return False
    properties = _style_properties(style)
    return any(properties.get(name) == value for name, value in values.items())


_WHITESPACE = re.compile(r"\s+")


# Number of bottom rows dropped by the table grid cell limit while the document is rendered (`_render_table` adds to it and
# `_extract` reports it as a warning).
_omitted_rows: ContextVar[list[int] | None] = ContextVar("omitted_rows", default=None)
# The character limit while the document is rendered (`_extract`), for drawing its tables (`markdown.TableGrid.render(room=...)`): a
# vertically merged value is repeated on every row it covers, and a 970 KB page with one 400,000-character cell merged over
# 30,000 rows was drawn to 80 million characters (6 s) before the page was counted
# (Pinned by: test_office_table_char_limit.py::TestMergedCopiesPastTheLimit::test_html_rowspan_copies_stop_at_the_limit). Only
# the table's own text is charged against it, so it holds wherever the table is written.
_table_room: ContextVar[int | None] = ContextVar("table_room", default=None)


@dataclass(frozen=True, slots=True)
class _Inline:
    """Links and emphasis to keep while the document is rendered (`ConvertOptions.keep_links`, `keep_emphasis`). `cut` holds the
    `id`s of the elements that may be cut at the end of the front part of a large document (`_open_at_the_end`): a link among
    them stays text, because its text may be different in the whole conversion. `base` is the address the page says its
    relative addresses start from (`<base href>`)."""

    links: bool
    emphasis: bool
    cut: frozenset[int]
    base: str | None = None
    highlights: bool = False  # `keep_highlights`: the text of `<mark>`


# None when these options are off — rendering is then exactly what it was before the options existed.
_inline: ContextVar[_Inline | None] = ContextVar("inline", default=None)


# How many lower rows of a two-column table to examine when deciding the title row of a multi-row header (the same range in
# which `markdown.table_title` looks for numeric cells).
_HEADER_PROBE_ROWS = 5


_BLOCK_GAP = "\n\n"


# parent id → (parent, child id → position). `_replace` measures the child positions once per parent and keeps them here.
_Places = dict[int, tuple[Tag, dict[int, int]]]


def _replace(node: PageElement, new: PageElement | str, places: _Places) -> None:
    """Same as `node.replace_with(new)`. The parent's child positions are measured once per parent and kept in `places`; since one node is
    swapped for one, the other siblings' positions are unchanged.

    bs4's `replace_with` looks up its own position in the parent's child list from the start, so many replacements under one parent took
    time quadratic in their number: 40,000 scripts 27.6 seconds, 40,000 pictures 14.9 seconds, 40,000 label svgs 15.1 seconds
    (Pinned by: test_core_th_rows_front_tables_and_linear_time.py::TestManySiblingsTakeLinearTime). Within one call, replace only through
    this function, or the positions no longer match.
    """
    parent = node.parent
    entry = places.get(id(parent))
    if entry is None or entry[0] is not parent:
        entry = places[id(parent)] = (parent, {id(child): index for index, child in enumerate(parent.contents)})
    where = entry[1]
    index = where.pop(id(node))
    node.extract(_self_index=index)
    parent.insert(index, new)
    where[id(parent.contents[index])] = index


def _content_holders(soup: BeautifulSoup) -> set[int]:
    """`id`s of the content elements (main / article, `_is_main_content`) and their ancestors, and of the ancestors of h1 (not h1
    itself)."""
    holders: set[int] = set()
    for tag in soup.find_all(lambda tag: tag.name == "h1" or _is_main_content(tag)):
        node = tag if _is_main_content(tag) else tag.parent
        while node is not None and id(node) not in holders:
            holders.add(id(node))
            node = node.parent
    return holders


def _list_number(value: object, default: int | None = None) -> int | None:
    text = str(value).strip() if value is not None else ""
    return int(text) if re.fullmatch(r"[+-]?\d{1,9}", text) else default


def _solid_length(node: Tag) -> int:
    return sum(len(text) - text.count(" ") for text in node.get_text(" ").split())
