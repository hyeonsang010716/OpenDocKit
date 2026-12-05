"""What one HTML tree may hold (`_html_base._counted_soup`): the nodes are counted where bs4 makes them, because the bytes
of a page do not show them."""

import string

from bs4 import BeautifulSoup
import pytest

from opendockit import convert
from opendockit.exceptions import DocumentTooLargeError
from opendockit.extractors import _html_base, _xml
from opendockit.extractors._html_base import parse_html
from opendockit.extractors._xml import markup_budget, markup_left
from tests.test_converter import _epub_bytes
from tests.test_markup_budget import _with_part
from tests.test_office import _docx_with_chunks


_TOO_MUCH = "The document has too much markup to convert."
# 936 names of two characters: an element may hold each once
_NAMES = " ".join(first + second for first in string.ascii_lowercase for second in string.ascii_lowercase + string.digits)
needs_html5lib = pytest.mark.skipif(_html_base._html5lib is None, reason="html5lib is not installed")


# libxml2 with the HTML5 tokenizer (2.14: not in lxml's Windows wheels) reads `<?a?>` and `</3>` as comments and hands a
# text over as it reads it
needs_html5_tokenizer = pytest.mark.skipif(not _html_base.HTML5_TOKENIZER, reason="this libxml2 has no HTML5 tokenizer")


@pytest.fixture(autouse=True)
def budget_of_65536_tags(monkeypatch):
    """A sixteenth of the real budget (and 262,144 attributes), so that the pages of these tests stay small."""
    monkeypatch.setattr(_xml, "_FEWEST_TAGS", 65_536)
    monkeypatch.setattr(_xml, "_BYTES_PER_TAG", 1 << 40)


@pytest.fixture(autouse=True)
def tree_built_by_libxml2(monkeypatch):
    """The counts of these tests are libxml2's, which are exact. Where html5lib builds the tree (Windows) an element
    counts twice (`_CountedSoup.object_was_parsed`); the tests of html5lib set it themselves."""
    monkeypatch.setattr(_html_base, "TREE_BUILDER", "lxml")


def _page(body: str) -> bytes:
    return f"<html><body>{body}</body></html>".encode()


def _as(kind: str, body: str) -> tuple[bytes, str]:
    """The body as a page of its own, as the chapter of an EPUB, or as content imported into a DOCX."""
    if kind == "html":
        return _page(body), "a.html"
    if kind == "epub":
        return _with_part(_epub_bytes(), "a.xhtml", _page(body)), "a.epub"
    chunk = ("chunk1.html", "text/html", _page(body))
    return _docx_with_chunks('<w:altChunk r:id="rIdChunk"/>', {"rIdChunk": chunk}), "a.docx"


_KINDS = ["html", "epub", "docx"]


class TestNodesTheBytesDoNotShow:
    @pytest.mark.parametrize("kind", _KINDS)
    def test_attributes_without_a_value_are_counted(self, kind):
        """There is no `=` to count them by. 10,000 elements of 936 each, a 166 KB EPUB, took 2 GB."""
        data, name = _as(kind, f"<p {_NAMES}>x</p>" * 300)  # 280,800 attributes from 600 tags and no `=`

        with pytest.raises(DocumentTooLargeError) as raised:
            convert(data, name)

        assert str(raised.value) == _TOO_MUCH

    @pytest.mark.parametrize("kind", _KINDS)
    @pytest.mark.parametrize("space", [" ", "\n", "\u3000", "&#9;", "&#32", "&Tab;"])
    def test_words_of_one_long_class_are_counted(self, kind, space):
        """bs4 makes a list of them, a string and a slot for each: one `class` of 150 MB, which is one attribute, took
        2.4 GB. A value this long is not split to be counted: it is taken as a word for every two characters. White
        space written as a character reference splits it too, with no white space in the text of the page."""
        data, name = _as(kind, f'<p class="{("ab" + space) * 800_000}">x</p>')

        with pytest.raises(DocumentTooLargeError, match=_TOO_MUCH):
            convert(data, name)

    def test_text_of_another_script_is_not_taken_for_white_space(self):
        """The cheap bound takes every character above U+007F for a space a word could start after. A page it cannot
        clear is counted, not refused."""
        text = "\uac00\ub098\ub2e4 " * 100_000

        assert convert(_page(f"<p>{text}</p>"), "a.html").text.count("\uac00\ub098\ub2e4") == 100_000

    @pytest.mark.parametrize("attribute", ["class", "rel", "headers", "accesskey"])
    def test_words_of_many_short_lists_are_counted(self, attribute):
        words = " ".join(f"w{number}" for number in range(60))

        with pytest.raises(DocumentTooLargeError, match=_TOO_MUCH):
            convert(_page(f'<a {attribute}="{words}">x</a>' * 20_000), "a.html")  # 1.2 million words: four count as an attribute

    def test_long_value_that_is_not_split_costs_one_attribute(self):
        """Its words are places a word could start to the cheap bound, and nothing to the count."""
        page = f'<p title="{"ab " * 300_000}">x</p><p style="{"a: b; " * 100_000}">x</p>'  # 600,000 spaces
        with markup_budget(100_000):  # 400,000 attributes, or 1.6 million words
            counted = []
            real = _html_base._counted_soup
            try:
                _html_base._counted_soup = lambda *arguments: counted.append(1) or real(*arguments)
                parse_html(page)
            finally:
                _html_base._counted_soup = real
        assert counted == [1]

    @pytest.mark.parametrize("piece", ["<b>", "<b></b>", "<!---->", pytest.param("<?a?>", marks=needs_html5_tokenizer),
                                       pytest.param("</3>", marks=needs_html5_tokenizer), "<b>x</b>y"])
    def test_page_of_its_own_has_the_budget_of_a_document(self, piece):
        """It had none: 45 MB of `<b>` took 3 GB. A comment, or the comment an HTML5 parser makes of `<?a?>` and `</3>`,
        is a node no element introduces."""
        with pytest.raises(DocumentTooLargeError, match=_TOO_MUCH):
            convert(_page(piece * (70_000 if "x" not in piece else 24_000)), "a.html")   # three nodes a piece, the last

    def test_texts_count_with_the_elements(self):
        with markup_budget(100):
            parse_html("<b>x</b>" * 45)   # html, body, 45 elements and their 45 texts
            with pytest.raises(DocumentTooLargeError, match=_TOO_MUCH):
                parse_html("<b>x</b>" * 55)

    @needs_html5_tokenizer   # an older libxml2 ends the `<textarea>` itself and reads the page as one tree
    def test_rest_of_an_element_left_open_counts_on_from_its_tree(self):
        """What follows an unclosed `<textarea>` is read again and set into the tree: seventeen parts, each within the
        budget by itself, were a tree of seventeen times the budget."""
        from opendockit.extractors._html_dom import _reopen_raw_text_elements

        # the first tree leaves about 490 of 1,000; the three parts take 200 each, which is within the budget by
        # themselves, together too, and past what was left
        page = "<br>" * 500 + "<textarea>" + ("<br>" * 200 + "<textarea>") * 2 + "<br>" * 200
        with markup_budget(1000):
            soup = parse_html(page)
            with pytest.raises(DocumentTooLargeError, match=_TOO_MUCH):
                _reopen_raw_text_elements(soup, frozenset())
        with markup_budget(4000):
            soup = parse_html(page)
            _reopen_raw_text_elements(soup, frozenset())
            assert len(soup.find_all("br")) == 1100

    def test_comments_and_elements_count_together(self):
        with markup_budget(100):
            parse_html("<p>a</p>" * 30 + "<!--c-->" * 30)  # 32 elements, 30 texts, 30 comments
            with pytest.raises(DocumentTooLargeError, match=_TOO_MUCH):
                parse_html("<p>a</p>" * 30 + "<!--c-->" * 40)

    @needs_html5lib
    def test_elements_html5lib_opens_again_are_counted(self, monkeypatch):
        """Formatting elements left open are opened again in every paragraph that follows: 400 before 5,000 paragraphs
        were 2 million elements from 5,400 tags, 1.7 GB."""
        monkeypatch.setattr(_html_base, "TREE_BUILDER", "html5lib")
        opened = "".join(f'<b a="{number}">' for number in range(200))

        with pytest.raises(DocumentTooLargeError, match=_TOO_MUCH):
            convert(_page(f"<p>{opened}{'<p>x</p>' * 400}"), "a.html")  # 80,000 elements from 1,000 tags

    @needs_html5lib
    def test_attributes_html5lib_sets_are_counted(self, monkeypatch):
        monkeypatch.setattr(_html_base, "TREE_BUILDER", "html5lib")

        # pages html5lib is given: a longer one goes to libxml2 (`_HTML5LIB_MAX_CHARS`)
        many, words = _page(f"<p {_NAMES}>x</p>" * 80), _page(f'<p class="{"a " * 2000}">x</p>' * 30)
        # attributes the text does not show: 20 elements of 9 left open are opened again in each of 100 paragraphs
        again = _page("<p>" + "".join(f"<b {_NAMES[:26]} n={number}>" for number in range(20)) + "<p>x</p>" * 100)
        assert max(map(len, (many, words, again))) < _html_base._HTML5LIB_MAX_CHARS
        monkeypatch.setattr(_xml, "_FEWEST_TAGS", 2_000)   # 8,000 attributes: the pages hold 74,880, 60,000 words, 20,000

        for page in (many, words, again):
            assert _html_base.builder_for(page) == "html5lib"
            with pytest.raises(DocumentTooLargeError, match=_TOO_MUCH):
                convert(page, "a.html")

    @needs_html5lib
    @pytest.mark.parametrize("page", ['<p><b class="x">one<p>two</p>', '<p><font class="red big">one<p>two</p><p>three</p>'])
    def test_element_html5lib_opens_again_with_a_list_attribute_is_read(self, page, monkeypatch):
        """It hands the attributes of such an element over as pairs whose values are split already: the count took them
        for a dict and the page failed as corrupted."""
        plain = convert(page.encode(), "a.html").text
        monkeypatch.setattr(_html_base, "TREE_BUILDER", "html5lib")

        assert convert(page.encode(), "a.html").text == plain


@needs_html5_tokenizer
class TestTextsHandedOverOneByOne:
    """libxml2 hands every NUL and every character reference to bs4 as a text of its own, kept until the text ends:
    83 MB for each MB of NUL, in a script too. 12 MB took 1 GB and no node was made of it."""

    @pytest.mark.parametrize(("one", "inside"), [("\x00", "<script>{}</script>"), ("\x00", "<p>{}</p>"), ("&#256;", "<p>{}</p>"),
                                                 ("&amp;", "<p>{}</p>")])   # a reference in a script is none
    def test_eight_of_them_count_as_a_node(self, one, inside):
        with markup_budget(1000):
            assert parse_html(inside.format(one * 7_000)).find(True) is not None   # 875 and four nodes
            with pytest.raises(DocumentTooLargeError, match=_TOO_MUCH):
                parse_html(inside.format(one * 9_000))

    def test_they_count_with_the_nodes_of_a_counted_tree(self):
        elements = "<b></b>" * 300   # 600 `<`: not cleared by what is cheap to count, 302 nodes
        with markup_budget(1000):
            assert type(parse_html(elements + "\x00" * 4_000)) is not BeautifulSoup
            with pytest.raises(DocumentTooLargeError, match=_TOO_MUCH):
                parse_html(elements + "\x00" * 6_000)

    def test_first_text_handed_over_is_the_node_itself(self):
        """Counted as an eighth of a node more, a listing of 90,000 files that was read was refused."""
        with markup_budget(1000):
            assert len(parse_html("<i>x</i>" * 498).find_all("i")) == 498   # 996 nodes and those of the page around

    @pytest.mark.parametrize("one", ["\x00", "&amp;"])
    def test_page_with_few_of_them_is_built_without_the_count(self, one):
        assert _html_base._surely_within("<p>" + one * 7_000 + "</p>", [1000, 1_000_000])
        assert not _html_base._surely_within("<p>" + one * 9_000 + "</p>", [1000, 1_000_000])


class TestParserThatHoldsTextBack:
    """A libxml2 without the HTML5 tokenizer (lxml's Windows wheels) hands over no text before the tag after it: a piece
    nothing came of says nothing there, and 31 MB of numbers in a `<pre>` were refused as one start tag."""

    @pytest.fixture(autouse=True)
    def as_without_the_tokenizer(self, monkeypatch):
        monkeypatch.setattr(_html_base, "HTML5_TOKENIZER", False)
        monkeypatch.setattr(_html_base, "_PIECE_CHARS", 4096)

    def test_parser_that_holds_text_back_is_not_asked(self, monkeypatch):
        monkeypatch.setattr(_html_base._PieceFed, "feed", lambda *_: pytest.fail("the page was handed over in pieces"))
        with markup_budget(1000):
            tree = _html_base._counted_soup("<pre>" + "1 0 " * 30_000 + "</pre>", "lxml", [1000, 4000])

        assert len(tree.pre.string) == 120_000

    def test_attributes_are_counted_when_the_tag_is_handed_over(self):
        with markup_budget(1000), pytest.raises(DocumentTooLargeError, match=_TOO_MUCH):
            _html_base._counted_soup(f"<p {_NAMES}>x</p>" * 5, "lxml", [1000, 4000])   # 4,680 attributes


@needs_html5_tokenizer
class TestOneStartTag:
    """libxml2 gathers the attributes of a start tag before it hands the element over, the same name again and again
    too: the count made while the tree is built would see them too late. The page is handed to it in pieces, and a
    stretch nothing comes of is refused when it has more places an attribute can start than a tree may hold."""

    @pytest.fixture(autouse=True)
    def pieces_of_4096_characters(self, monkeypatch):
        monkeypatch.setattr(_html_base, "_PIECE_CHARS", 4096)

    @pytest.mark.parametrize("kind", _KINDS)
    @pytest.mark.parametrize("name", ["ab ", "\x1c ", "a=1 ", "ab/", 'a="1"', "a='1'", "ab\t", "ab\r", "ab\f", "ab\n"],
                             ids=["names", "names libxml2 takes and Python takes for space", "values", "after a slash",
                                  "after a quote", "after an apostrophe", "after a tab", "after a return",
                                  "after a form feed", "after a line feed"])
    def test_tag_of_too_many_attributes_is_refused_before_it_is_handed_over(self, kind, name, monkeypatch):
        handed_over = []
        start = _html_base._CountedSoup.handle_starttag
        monkeypatch.setattr(_html_base._CountedSoup, "handle_starttag",
                            lambda self, tag, *rest, **named: handed_over.append(tag) or start(self, tag, *rest, **named))
        data, file_name = _as(kind, f"<p {name * 600_000}>x</p>")   # the tree may hold 262,144 attributes

        with pytest.raises(DocumentTooLargeError, match=_TOO_MUCH):
            convert(data, file_name)
        assert "p" not in handed_over

    def test_stretch_ends_where_something_comes_of_a_piece(self):
        """Five comments of 1,000 words, each longer than a piece, with a paragraph between them: 5,000 places in all
        and no stretch of more than the 4,000 a tree of this budget may hold as attributes."""
        comment = "<!--" + "wwwwwwwww " * 1000 + "-->"
        page = "".join(comment + "<p>" + "x" * 9000 + "</p>" for _ in range(5))
        with markup_budget(1000):
            tree = _html_base._counted_soup(page, "lxml", [1000, 16_000])

        assert len(tree.find_all("p")) == 5

    def test_tag_that_starts_in_a_piece_something_came_of_is_counted_from_that_piece(self, monkeypatch):
        handed_over = []
        start = _html_base._CountedSoup.handle_starttag
        monkeypatch.setattr(_html_base._CountedSoup, "handle_starttag",
                            lambda self, tag, *rest, **named: handed_over.append(tag) or start(self, tag, *rest, **named))
        page = "<b>x</b>" * 12 + f"<p {'ab ' * 4500}>x</p>"   # 1,300 of them in the first piece, 3,200 in the others

        with markup_budget(1000), pytest.raises(DocumentTooLargeError, match=_TOO_MUCH):   # 4,000 attributes
            parse_html(page)
        assert "p" not in handed_over

    @pytest.mark.parametrize("page", ["", "<p>a</p>"])
    def test_page_of_one_piece_is_handed_over_whole(self, page):
        counted = _html_base._counted_soup(page, "lxml", [100, 100])

        assert str(counted) == str(BeautifulSoup(page, "lxml"))

    def test_it_is_refused_before_all_of_it_is_handed_to_the_parser(self, monkeypatch):
        fed = []
        feed = _html_base._PieceFed.feed

        class Noted:
            def __init__(self, parser):
                self._parser = parser

            def feed(self, piece):
                fed.append(len(piece))
                self._parser.feed(piece)

            def close(self):
                return self._parser.close()

        def noting(self, markup):
            self._parser = Noted(self._parser)
            feed(self, markup)

        monkeypatch.setattr(_html_base._PieceFed, "feed", noting)
        page = f"<p {'ab ' * 2_000_000}>x</p>"

        with markup_budget(1000), pytest.raises(DocumentTooLargeError, match=_TOO_MUCH):   # 4,000 attributes
            parse_html(page)
        assert sum(fed) < 20_000

    @pytest.mark.parametrize("page", [
        "<script>window.DATA = [" + '{"id": 1, "name": "a b", "tags": ["x", "y"]}, ' * 4000 + "];</script><p>body</p>",
        "<script>for (i = 0; i<n; i++) {}\nvar m = [" + "1, 2, 3, " * 20_000 + "];</script><p>body</p>",
        "<pre>" + "0 1 0 1\n" * 20_000 + "</pre><p>body</p>",
        "<style>" + "a { b: c }\n" * 15_000 + "</style><p>body</p>",
        "<textarea>" + "a b " * 40_000 + "</textarea><p>body</p>",
        "<title>" + "a b " * 40_000 + "</title><p>body</p>",
        "<div>" + "word " * 40_000 + "</div><p>body</p>",
        "<svg>" + ('<path d="' + "l 3 -4 " * 100 + '"/>') * 400 + "</svg><p>body</p>",
    ], ids=["records in a script", "numbers in a script after a less-than", "columns of a pre", "style", "textarea", "title", "text",
            "paths of a drawing"])
    def test_what_the_parser_hands_over_as_it_reads_is_no_such_stretch(self, page):
        """Counted over the whole text, the places refused pages of some ten nodes: 31 MB of numbers in a `<pre>`, 40 MB
        of records in a script."""
        with markup_budget(1000):   # 4,000 attributes, and every page here has more than 40,000 places
            assert parse_html(page).p.get_text() == "body"

    @pytest.mark.parametrize("page", ["<!-- " + "word " * 10_000 + "--><p>body</p>", '<p title="' + "word " * 10_000 + '">body</p>'],
                             ids=["comment", "value"])
    def test_one_comment_or_value_of_more_words_than_a_tree_may_hold_attributes_is_refused(self, page):
        """Known accepted gap: libxml2 hands neither over before its end, and only it knows which of the three it is in."""
        with markup_budget(1000), pytest.raises(DocumentTooLargeError, match=_TOO_MUCH):
            parse_html(page)

    @pytest.mark.parametrize("page", ["<!-- " + "word " * 3000 + "--><p>body</p>", '<p title="' + "word " * 3000 + '">body</p>'],
                             ids=["comment", "value"])
    def test_comment_or_value_of_fewer_is_read(self, page):
        with markup_budget(1000):
            assert parse_html(page).p.get_text() == "body"

    @pytest.mark.parametrize("size", [1, 2, 3, 7, 61])
    def test_tree_is_the_one_libxml2_builds_of_the_whole_page(self, size, monkeypatch):
        monkeypatch.setattr(_html_base, "_PIECE_CHARS", size)
        page = ('<!DOCTYPE html><html lang=en><head><meta charset="euc-kr"><title>a &amp; b</title><script>if (a<b && c>d) { x = "</p>"; }'
                '</script><style>p > b { }</style></head><body class="a b"><p title=\'a"b\' data-x="1>2">\uac00\ub098\ub2e4 &nbsp;&#65;&bogus; '
                "<b><i>one</b>two</i><!-- a > b -- c --><table><tr><td>1<td>2</table><textarea><p>raw</textarea><pre>\n a\r\n b</pre>"
                "<svg viewBox='0 0 1 1'><path d='M 1 2'/></svg><![CDATA[ x ]]><?pi y?></x><br/>\U0001f600 tail")
        with markup_budget(1000):
            counted = parse_html("<p>a</p>" * 300 + page)

        assert type(counted) is _html_base._CountedSoup
        assert str(counted) == str(BeautifulSoup("<p>a</p>" * 300 + page, "lxml"))

    def test_chapter_libxml2_builds_itself_is_not_parsed_to_be_counted_when_its_attributes_surely_fit(self, monkeypatch):
        """Its elements are charged by its `<` (`epub._parse_chapter`): a tree counted and dropped for every chapter the
        bound on the nodes did not clear made one of 120,000 paragraphs take 6.3 s for 3.7 s."""
        monkeypatch.setattr(_html_base, "_counted_soup", lambda *_: pytest.fail("parsed to be counted"))

        with markup_budget(1000):
            _html_base.ensure_html_fits("<p>one<br>two" * 30_000)   # 60,000 `<` and no attribute

    def test_chapter_libxml2_builds_itself_is_counted_when_its_attributes_may_not_fit(self):
        with markup_budget(1000):
            _html_base.ensure_html_fits("<p>" + "word " * 30_000)   # 30,000 places: counted, and one element
            with pytest.raises(DocumentTooLargeError, match=_TOO_MUCH):
                _html_base.ensure_html_fits(f"<p {_NAMES}>x</p>" * 5)   # 4,680 attributes


class TestPagesWithinTheBudgetReadAsTheyDid:
    def test_tree_outside_a_conversion_is_not_counted(self):
        assert markup_left() is None
        assert type(parse_html("<p>x</p>" * 100_000)) is BeautifulSoup

    @pytest.mark.parametrize("kind", _KINDS)
    def test_ordinary_page_reads_the_same(self, kind):
        words = " ".join(f"text-{number}" for number in range(12))  # utility classes, a dozen to an element
        body = f'<div class="{words}" data-x itemscope><p class="{words}">paragraph <a rel="noopener noreferrer" href="x?a=1&amp;b=2">link</a></p></div>'
        data, name = _as(kind, body * 2_000)

        assert convert(data, name).text.count("paragraph link") == 2_000

    def test_budget_is_for_one_tree_and_is_not_spent(self):
        """A page is parsed more than once (its front, its title, the frames it names), one tree at a time."""
        with markup_budget(1000):
            for _ in range(10):
                parse_html("<p>a</p>" * 400)
            assert markup_left() == (1000, 4000)

    def test_tree_has_the_whole_budget_whatever_the_conversion_has_spent(self):
        with markup_budget(1000):
            _xml.spend_markup(900, 3900)
            assert len(parse_html("<b></b>" * 600).find_all("b")) == 600

    def test_tree_may_hold_four_words_for_each_attribute_of_the_budget(self):
        """A budget of 1,000 tags is 4,000 attributes, or 16,000 words of a `class`."""
        element = '<p class="' + "w " * 2000 + '">x</p>'   # a value of 4,000 characters: its words are counted
        with markup_budget(1000):
            assert len(parse_html(element * 7 + "<b></b>" * 600).find_all("p")) == 7
            with pytest.raises(DocumentTooLargeError, match=_TOO_MUCH):
                parse_html(element * 9 + "<b></b>" * 600)

    def test_large_page_cut_at_the_limit_is_not_refused(self):
        """Read from its front (`html._extract_front`): the trees of the fronts are small, whatever the page holds."""
        from opendockit import ConvertOptions

        result = convert(_page("<p>some words of a paragraph</p>" * 200_000), "a.html", ConvertOptions(max_chars=20_000))

        assert result.exceeded

    @pytest.mark.parametrize("builder", ["lxml", pytest.param("html5lib", marks=needs_html5lib)])
    def test_tree_is_an_ordinary_one_after_parsing(self, builder, monkeypatch):
        monkeypatch.setattr(_html_base, "TREE_BUILDER", builder)
        with markup_budget(10):
            soup = parse_html("<p>a</p>")
            for _ in range(100):
                soup.p.append(soup.new_tag("b", attrs={"class": "x y z"}))
            assert len(soup.find_all("b")) == 100
            assert "parser_for" not in vars(soup.builder)
            assert not isinstance(getattr(soup.builder, "parser", None), _html_base._PieceFed)

    def test_ordinary_page_is_built_without_the_count(self):
        with markup_budget(1000):
            assert type(parse_html("<p>a</p>" * 100)) is BeautifulSoup
            assert type(parse_html("<p>a</p>" * 300)) is _html_base._CountedSoup   # 600 `<`: not surely within

    def test_closing_tags_are_no_nodes(self):
        """A table of 630,000 empty cells, 5.9 MB, was read before there was a budget and has as many closing tags."""
        with markup_budget(1000):
            assert len(parse_html("<table>" + "<tr><td></td><td></td></tr>" * 300 + "</table>").find_all("td")) == 600

    def test_markup_inside_a_script_is_no_node(self):
        with markup_budget(1000):
            soup = parse_html("<script>var t = [" + '"<li>x</li><!-- c -->",' * 1500 + "];</script><p>body</p>")
            assert soup.p.get_text() == "body"

    @pytest.mark.parametrize("element", ["script", "pre"])
    def test_indentation_is_not_words(self, element):
        """36 MB of the indentation of a script, or of the columns of a `<pre>`: white space is counted by its runs."""
        lines = ("x" + " " * 400 + "y\n") * 100   # 40,000 spaces, 200 runs
        with markup_budget(1000):   # 4,000 attributes, 16,000 words
            assert "y" in parse_html(f"<{element}>{lines}</{element}><p>body</p>").get_text()

    def test_attributes_bs4_splits_are_the_ones_counted(self):
        from bs4.builder import HTMLTreeBuilder

        split = set().union(*HTMLTreeBuilder.DEFAULT_CDATA_LIST_ATTRIBUTES.values())
        assert split <= _html_base._SPLIT_ATTRIBUTES

    @needs_html5lib
    def test_html5lib_reads_an_ordinary_page_the_same(self, monkeypatch):
        page = _page('<div class="a b" itemscope><p>one <b>two</b></p><!-- c --></div>' * 500)
        plain = convert(page, "a.html").text
        monkeypatch.setattr(_html_base, "TREE_BUILDER", "html5lib")

        assert convert(page, "a.html").text == plain

    @needs_html5lib
    def test_the_method_html5lib_attributes_are_counted_through_exists(self):
        """Private to bs4. Without it the count of `_counted_soup` would see no attribute html5lib sets."""
        from bs4.builder import builder_registry

        assert callable(builder_registry.lookup("html5lib")()._replace_cdata_list_attribute_values)


class TestWhatIsOnlyLookedAt:
    """The frames of a saved page are parsed to ask whether the body is in one, for a warning. A frame with more markup
    than a tree may hold was no reason to refuse a page that had been read."""

    def test_frame_too_large_to_look_into_is_taken_for_the_body(self, monkeypatch):
        from tests.test_core_html_mail_hidden_and_frames import _mhtml

        monkeypatch.setattr(_xml, "_FEWEST_TAGS", 2000)
        page = '<html><head><title>Shell</title></head><body><p>Shell page</p><iframe src="https://blog.example.com/PostView?no=1"></iframe></body></html>'

        result = convert(_mhtml(page, "<p>x</p>" * 3000), "a.mhtml")

        assert result.text == "Shell page"
        assert any("inside a frame" in warning for warning in result.warnings)
