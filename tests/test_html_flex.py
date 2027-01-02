"""Inline elements that the style of a page sets apart (`_html_flex`)."""

import pytest

from opendockit import convert
from opendockit.extractors import _html_flex
from tests.timing import fastest


_STYLE = """<style>
/* .old { display: flex } */
.row { display: flex } .spaced { justify-content: space-between; display: flex } .gap { display: inline-flex; gap: .5rem }
.grid { display: -ms-grid; display: grid } .card .line > b { display: block } #total { display: flex }
.plain { display: inline; gap: 4px } .wide { flex: 1 } .last { display: flex; display: inline }
@media (max-width: 600px) { .phone { display: flex } }
.menu:hover { display: flex } li.step { display: flex }
</style>"""


def _text(html: str) -> str:
    return convert((_STYLE + html).encode(), "a.html").text


class TestChildrenOfARow:
    @pytest.mark.parametrize("html", [
        '<div class="row"><span>Total</span><span>52</span></div>',
        '<div class="row"><span>Total</span><div style="display:inline">52</div></div>',
        '<div class="grid"><span>Total</span><span>52</span></div>',
        '<div id="total"><span>Total</span><span>52</span></div>',
        '<div class="x phone"><span>Total</span><span>52</span></div>',
        '<div style="display: flex"><span>Total</span><span>52</span></div>',
        '<ul><li class="step"><span>Total</span><span>52</span></li></ul>',
        '<p class="row"><a>Total</a><!-- value --><span>52</span></p>',
    ])
    def test_a_name_and_its_value_are_two_words(self, html):
        """A hotel confirmation, a receipt and a certificate written as HTML: `Lifetime Nights52`, `Booking No.BLH-MF-0526`."""
        assert "Total 52" in _text(html).replace("\n\n", " ")

    def test_a_loose_word_is_parted_where_the_row_says_there_is_a_gap(self):
        assert _text('<div class="spaced">Total<b>52</b></div>') == "Total **52**"
        assert _text('<div class="gap"><b>Total</b>52</div>') == "**Total** 52"

    @pytest.mark.parametrize(("html", "text"), [
        ('<div class="row">D<span>ocument</span></div>', "Document"),
        ('<div class="row"><span>H</span><sub>2</sub><span>O</span></div>', "H_2O"),
        ('<div class="row"><span>S</span><span>A</span><span>L</span><span>E</span></div>', "SALE"),
        ('<div class="row"><a>health</a><span>, food</span></div>', "health, food"),
        ('<div><b>re</b><i>open</i></div>', "**re***open*"),
        ('<div class="plain"><span>re</span><span>open</span></div>', "reopen"),
        ('<div class="wide"><span>re</span><span>open</span></div>', "reopen"),
        ('<div class="last"><span>re</span><span>open</span></div>', "reopen"),
        ('<div class="old"><span>re</span><span>open</span></div>', "reopen"),
        ('<div class="menu"><span>re</span><span>open</span></div>', "reopen"),
        ('<div class="step"><span>re</span><span>open</span></div>', "reopen"),
    ])
    def test_what_is_one_word_stays_one(self, html, text):
        assert _text(html).replace("**re**open", "**re***open*") == text

    def test_code_is_not_touched(self):
        assert "ab" in _text('<pre><span class="row"><i>a</i><i>b</i></span></pre>')
        assert "foo()" in _text('<p>Call <code class="row"><span>foo</span><span>()</span></code></p>')

    def test_a_formula_of_katex_is_not_touched(self):
        assert "x2y" in _text('<p><span class="katex"><span class="row"><span>x2</span><span>y</span></span></span></p>')


class TestChildrenThatAreBlocks:
    def test_each_stands_on_a_line_of_its_own(self):
        assert _text('<div class="card"><p class="line"><b>National Centre</b><span>Autumn season</span></p></div>') == (
            "**National Centre** Autumn season")
        assert _text('<p><span style="display:block">Hall</span><span>Row 4</span></p>') == "Hall Row 4"

    def test_a_box_in_the_line_is_parted_where_it_has_room(self):
        """The times of a recipe on the web: `Prep time: 20 MinCook time: 3 H`."""
        child = '<span style="display: inline-block; {}">{}</span>'

        assert _text(f'<p>{child.format("padding: 5px", "20 Min")}{child.format("padding: 5px", "Cook time")}</p>') == "20 Min Cook time"
        assert _text(f'<p>{child.format("margin: 0", "編集とは")}{child.format("color: red", "仕事です")}</p>') == "編集とは仕事です"
        assert _text("<p>" + "".join(child.format("margin: 2px", letter) for letter in "SALE") + "</p>") == "SALE"

    def test_the_elements_a_selector_names_first_are_asked_for(self):
        assert _text('<p class="line"><b>re</b><span>open</span></p>') == "**re**open"


    @pytest.mark.parametrize(("html", "text"), [
        ('<p><span class="cap">O</span>nce upon a time</p>', "Once upon a time"),
        ('<p><span style="float:left;display:block">O</span>nce upon a time</p>', "Once upon a time"),
        ('<p><span class="tag">Ctrl</span>+<span class="tag">C</span></p>', "Ctrl+C"),
        ('<p>The <span class="tag">x</span>-axis and <span class="tag">a</span>\'s end</p>', "The x-axis and a's end"),
        ('<p><span class="tag">\uc11c\uc6b8</span>\uc5d0\uc11c</p>', "\uc11c\uc6b8\uc5d0\uc11c"),
        ('<p>word<sup class="tag">1</sup></p>', "word^1"),
        ('<p>W<span class="tag"></span>ord</p>', "Word"),
        ('<p><a href="https://a.b/c">the docs</a><i class="tag"></i>.</p>', "[the docs](https://a.b/c)."),
    ])
    def test_a_sentence_goes_on_through_a_box_in_it(self, html, text):
        """A key, a tag or a link drawn as a button stands in its sentence, and so does an initial over two lines."""
        style = "<style>.tag{display:inline-block;padding:2px} .cap{display:block;font-size:3em}</style>"

        assert _text(style + html) == text


class TestValuesInPieces:
    @pytest.mark.parametrize("pieces", [
        "$|19.99", "\u20ac|1,299|/mo", "2027|-|01|-|02", "12:|30", "joe|@|example.com", "https://|example.com|/path", "4|2",
        "2027|\u5e74|5|\u6708", "Reviews (|25|)", "\u201cGreat book|\u201d", "W|e|ch|s|e|l"])
    def test_a_value_is_one_word(self, pieces):
        spans = "".join(f"<span>{piece}</span>" for piece in pieces.split("|"))

        assert _text(f'<div class="row">{spans}</div>').replace("\\", "") == pieces.replace("|", "")

    def test_a_row_with_a_gap_is_parted_at_its_signs(self):
        assert _text('<div class="gap"><a>Home</a><span>/</span><a>News</a></div>') == "Home / News"

    def test_letters_apart_by_a_gap_are_one_word(self):
        assert _text('<div class="gap">' + "".join(f"<b>{letter}</b>" for letter in "SALE") + "</div>").replace("*", "") == "SALE"


class TestRulesForElementsOfAName:
    @pytest.mark.parametrize("css", [
        ".menu { color: red; span { display: block } }",
        "@media print { .x { color: red } span { display: block } }",
        "@media (max-width: 480px) { a, span { display: block !important } }",
        "span { display: block } .t span { display: inline }",
    ])
    def test_a_rule_for_every_element_of_a_name_is_not_read(self, css):
        assert _text(f"<style>{css}</style><p>wri<span>tt</span>en</p>") == "written"

    def test_the_rule_after_a_block_of_rules_is_read(self):
        css = "@media print { .x { color: red } .y { color: red } } .card2 span { display: block }"

        assert _text(f'<style>{css}</style><p class="card2"><span>Hall</span><span>Row 4</span></p>') == "Hall Row 4"


class TestSelectorsThatAreNone:
    @pytest.mark.parametrize("selector", [".a, >", ">", "> .a", ".a >", "", ",", ".", "..a", ".a" + " " * 5_000 + ".b:hover"])
    def test_the_page_is_read(self, selector):
        """One of them took the document down, and one of spaces alone took minutes."""
        assert _text(f"<style>{selector}{{display:flex}}</style><p>re<i>open</i></p>") == "reopen"


class TestLimits:
    """Past what is read no space is put in, and nothing else changes."""

    @pytest.mark.parametrize("name", ["_CSS_CHARS_MAX", "_SELECTORS_MAX", "_STEPS_MAX", "_CHILDREN_WALKED_MAX"])
    def test_past_a_limit_the_page_is_read_as_it_was(self, name, monkeypatch):
        monkeypatch.setattr(_html_flex, name, 0)

        assert _text('<div class="row"><span>Total</span><span>52</span></div>') == "Total52"

    @pytest.mark.timing
    @pytest.mark.parametrize("make", [
        lambda n: "<style>.a{display:flex}</style>" + "<div class=a>" * n + "<b>x</b><b>y</b>" + "</div>" * n,
        lambda n: "<style>.a{display:flex}</style>" + "<div class=a><b>x</b><b>y</b></div>" * n,
        lambda n: "<style>.a{display:flex}</style><div class=a>" + "<b>xx</b><i>yy</i>" * n + "</div>",
        lambda n: "<style>" + ".a .b{display:flex}" * n + "</style>" + "<div class=b><b>x</b><b>y</b></div>" * (n // 10),
        lambda n: "<style>" + "display:flex " * n + "</style><div class=b><b>x</b><b>y</b></div>",
        lambda n: "<style>" + "margin: gap:0" * n + "0" * n + "{display:inline-block;" + "margin:" * n + "gap:" + "0" * n + "}</style><b>x</b><i>y</i>",
        lambda n: "<style>.a{display:flex}</style>" + "<b>" * n + "x" + "</b><i>y</i>" * n,
    ], ids=["deep", "rows", "children", "rules", "no-blocks", "declarations", "inline-deep"])
    def test_takes_linear_time(self, make):
        from opendockit.extractors._html_base import parse_html

        def seconds(size: int) -> float:
            soups = [parse_html(make(size)) for _ in range(3)]

            def once() -> None:
                soup = soups.pop()
                _html_flex.part_what_a_row_sets_apart(soup, _html_flex.rows_and_blocks(soup))

            return fastest(once, 3)

        assert seconds(16_000) < 12 * seconds(4_000) + 0.05
