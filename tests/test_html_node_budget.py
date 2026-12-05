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


@pytest.fixture(autouse=True)
def budget_of_65536_tags(monkeypatch):
    """A sixteenth of the real budget (and 262,144 attributes), so that the pages of these tests stay small."""
    monkeypatch.setattr(_xml, "_FEWEST_TAGS", 65_536)
    monkeypatch.setattr(_xml, "_BYTES_PER_TAG", 1 << 40)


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
    @pytest.mark.parametrize("space", [" ", "\n", "　"])
    def test_words_of_one_long_class_are_counted(self, kind, space):
        """bs4 makes a list of them, a string and a slot for each: one `class` of 150 MB, which is one attribute, took
        2.4 GB. A value this long is not split to be counted: it is taken as a word for every two characters."""
        data, name = _as(kind, f'<p class="{("ab" + space) * 800_000}">x</p>')

        with pytest.raises(DocumentTooLargeError, match=_TOO_MUCH):
            convert(data, name)

    @pytest.mark.parametrize("kind", _KINDS)
    def test_one_start_tag_of_too_many_attributes_is_not_parsed(self, kind, monkeypatch):
        """libxml2 gathers the attributes of a start tag before it hands the element over, the same name again and again
        too: nothing counted while the tree is built would see them in time."""
        monkeypatch.setattr(_html_base, "_counted_soup", lambda *_: pytest.fail("the markup was parsed"))
        data, name = _as(kind, f"<p {'ab ' * 2_000_000}>x</p>")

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
        """Its words are places a word could start to the bound made before parsing, and nothing to the count."""
        page = f'<p title="{"ab " * 300_000}" style="{"a: b; " * 100_000}">x</p>'  # 600,000 spaces
        with markup_budget(100_000):  # 400,000 attributes, or 1.6 million words
            counted = []
            real = _html_base._counted_soup
            try:
                _html_base._counted_soup = lambda *arguments: counted.append(1) or real(*arguments)
                parse_html(page)
            finally:
                _html_base._counted_soup = real
        assert counted == [1]

    @pytest.mark.parametrize("piece", ["<b>", "<b></b>", "<!---->", "<?a?>", "</3>"])
    def test_page_of_its_own_has_the_budget_of_a_document(self, piece):
        """It had none: 45 MB of `<b>` took 3 GB. A comment, or the comment an HTML5 parser makes of `<?a?>` and `</3>`,
        is a node no element introduces."""
        with pytest.raises(DocumentTooLargeError, match=_TOO_MUCH):
            convert(_page(piece * 70_000), "a.html")

    def test_comments_and_elements_count_together(self):
        with markup_budget(100):
            parse_html("<p>a</p>" * 30 + "<!--c-->" * 30)  # 33 elements, 30 closing tags, 30 comments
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

        with pytest.raises(DocumentTooLargeError, match=_TOO_MUCH):
            convert(_page(f"<p {_NAMES}>x</p>" * 300), "a.html")
        with pytest.raises(DocumentTooLargeError, match=_TOO_MUCH):
            convert(_page(f'<p class="{"ab " * 800_000}">x</p>'), "a.html")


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

    def test_large_page_cut_at_the_limit_is_not_refused(self):
        """Read from its front (`html._extract_front`): the trees of the fronts are small, whatever the page holds."""
        from opendockit import ConvertOptions

        result = convert(_page("<p>some words of a paragraph</p>" * 200_000), "a.html", ConvertOptions(max_chars=20_000))

        assert result.exceeded

    def test_tree_is_an_ordinary_one_after_parsing(self):
        with markup_budget(10):
            soup = parse_html("<p>a</p>")
            for _ in range(100):
                soup.p.append(soup.new_tag("b", attrs={"class": "x y z"}))
            assert len(soup.find_all("b")) == 100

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
