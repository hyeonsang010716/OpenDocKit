"""HTML rendering: content placed outside the body, MathML equations, block elements."""

from email.message import EmailMessage
import time
import warnings

from bs4 import BeautifulSoup
import pytest

from opendockit import ConvertOptions, DocumentFormat, convert
from opendockit.extractors import _html_base
from opendockit.extractors._html_tables import _names_values_in_pairs, _table_rows
from opendockit.extractors.html import extract_html
from tests import needs_html5_tokenizer
from tests.timing import fastest


class TestContentOutsideTheBody:
    """lxml puts content after `</html>` and a second concatenated document outside the body (a second html root and so on). Only
    the body was read, so that content vanished without a warning. A browser shows all of it in document order."""

    @pytest.mark.parametrize(
        ("html", "expected"),
        [
            ("<html><body><p>본문</p></body></html><p>꼬리 글</p>", "본문\n\n꼬리 글"),
            ("<html><body><p>본문</p></body><p>바디 뒤</p></html>", "본문\n\n바디 뒤"),
            ("<html><body><p>본문</p></body></html>\n꼬리 텍스트", "본문\n\n꼬리 텍스트"),
            ("<html><body><p>표1</p></body></html><table><tr><td>a</td><td>1</td></tr></table>",
             "표1\n\n| a | 1 |\n| --- | --- |"),
        ],
    )
    @needs_html5_tokenizer
    def test_content_after_the_body_is_kept_in_document_order(self, html, expected):
        data = html.encode()

        result = convert(data, "a.html")

        assert result.text == expected

    @needs_html5_tokenizer
    def test_second_concatenated_document_is_kept(self):
        html = ('<html><head><meta charset="utf-8"><title>내보내기</title></head><body><table><tr><th>이름</th><th>금액</th></tr>'
                '<tr><td>홍</td><td>100</td></tr></table></body></html>\n'
                '<html><body><table><tr><th>이름</th><th>금액</th></tr><tr><td>김</td><td>200</td></tr></table></body></html>')

        result = convert(html.encode(), "a.html")

        assert result.text == ("# 내보내기\n\n| 이름 | 금액 |\n| --- | --- |\n| 홍 | 100 |\n\n"
                               "| 이름 | 금액 |\n| --- | --- |\n| 김 | 200 |")
        assert result.metadata["title"] == "내보내기"

    def test_doctype_and_comments_outside_the_document_are_not_text(self):
        html = "<!DOCTYPE html>\n<!-- 앞 주석 -->\n<html><head><title>t</title></head><body><p>x</p></body></html>\n<!-- 뒤 -->\n"

        result = convert(html.encode(), "a.html")

        assert result.text == "# t\n\nx"


class TestTitleInsideSvg:
    """The `<title>` of an inline SVG icon (its tooltip) became the title and the heading of a page that had none."""

    def test_svg_title_is_not_the_page_title(self):
        html = ('<html><body><p>Intro text here.</p><svg viewBox="0 0 10 10"><title>Close icon</title><path d="M0"/></svg>'
                "<p>Text</p></body></html>")

        result = convert(html.encode(), "a.html")

        assert result.text == "Intro text here.\n\nText"
        assert "title" not in result.metadata

    def test_page_title_after_an_svg_title_is_still_found(self):
        html = '<html><body><svg><title>Logo</title></svg><p>Text</p><title>Report</title></body></html>'

        result = convert(html.encode(), "a.html")

        assert result.metadata["title"] == "Report"

    def test_title_inside_math_is_not_the_page_title(self):
        html = "<html><body><p>본문</p><math><title>수식 제목</title><mi>x</mi></math></body></html>"

        result = convert(html.encode(), "a.html")

        assert "title" not in result.metadata
        assert result.text.startswith("본문")


class TestTextShapedLikeAListPlaceholder:
    """Private-use text in a list item shaped like the placeholder of a nested list (`\ue0240\ue025`) pointed at a list that did
    not exist, and the whole document was rejected as corrupted."""

    @pytest.mark.parametrize(("html", "expected"), [
        ("<ul><li>a \ue0240\ue025 b</li></ul>", "- a 0 b"),
        ("<ul><li>a &#xe024;0&#xe025; b</li></ul>", "- a 0 b"),
        ("<ul><li>a \ue0240\ue025 b<ul><li>x</li></ul></li></ul>", "- a 0 b\n  - x"),
    ])
    def test_is_text(self, html, expected):
        assert convert(html.encode(), "a.html").text == expected


class TestListInsideAQuoteInsideAnItem:
    """A list in a quote block inside a list item was taken out of the quote and put under the item, and the quote block left
    behind was folded onto one line."""

    def test_list_stays_in_the_quote(self):
        html = "<ul><li>a<blockquote><p>q</p><ul><li>b<ul><li>c</li></ul></li></ul></blockquote></li><li>z</li></ul>"

        extraction = extract_html(html.encode(), ConvertOptions())

        assert extraction.sections[0].text.strip() == "- a\n\n> q\n>\n> - b\n>   - c\n\n- z"

    def test_deeply_nested_quotes_and_lists_stay_bounded(self):
        html = "<ul><li>a<blockquote>" * 800 + "끝"

        result = convert(html.encode(), "a.html")

        assert result.text.endswith("끝")

    def test_quote_with_paragraphs_keeps_its_lines(self):
        html = "<ul><li>a<blockquote><p>q1</p><p>q2</p></blockquote></li></ul>"

        assert convert(html.encode(), "a.html").text == "- a\n\n> q1\n>\n> q2"


class TestItemTextStartingLikeABlock:
    """List item text that starts with `|` or a fence was taken for a table or code block: the bullet was left empty and the
    text moved under it."""

    def test_html_table_in_an_item_keeps_its_lines(self):
        """A table drawn as HTML (for its merged cells) inside an item was folded onto one line, onto the bullet line when it
        opened the item; it keeps its lines below the item as a Markdown table does."""
        table = '<table><tr><th colspan="2">Head</th></tr><tr><td>a</td><td>b</td></tr></table>'
        drawn = '<table>\n<tr><th colspan="2">Head</th></tr>\n<tr><td>a</td><td>b</td></tr>\n</table>'

        result = convert(f"<ul><li>Item text{table}</li><li>{table}</li><li>last</li></ul>".encode(), "a.html")

        assert result.text == f"- Item text\n\n{drawn}\n\n-\n\n{drawn}\n\n- last"

    def test_html_table_opening_a_nested_item_stays_in_it(self):
        """A nested item holding only a table drawn as HTML was left as an empty bullet, which cleaning strips of its
        indentation as a bare marker: the item came out as one of the outer list (`- a\\n-`) and the table outside both. It
        stays on the nested bullet line, on one line, as before the lines of such a table were kept."""
        table = '<table><tr><td colspan="2">T</td></tr><tr><td>z</td><td>b</td></tr></table>'
        drawn = '<table> <tr><th colspan="2">T</th></tr> <tr><td>z</td><td>b</td></tr> </table>'

        assert convert(f"<ul><li>a<ul><li>{table}</li><li>c</li></ul></li><li>d</li></ul>".encode(), "a.html").text == (
            f"- a\n  - {drawn}\n  - c\n- d")
        assert convert(f"<ol><li>a<ol><li>{table}</li></ol></li></ol>".encode(), "a.html").text == f"1. a\n   1. {drawn}"

    @pytest.mark.parametrize(("html", "expected"), [
        ("<ul><li><code>&lt;table&gt;</code> starts a table<br>second line</li></ul>", "- <table> starts a table second line"),
        ("<ul><li>&lt;tablet&gt; line one<br>line two</li></ul>", "- <tablet> line one line two"),
        ("<ol><li>&lt;table&gt;<br>opens</li><li>&lt;tr&gt;<br>row</li></ol>", "1. <table> opens\n2. <tr> row"),
        ("<ul><li>&lt;table&gt;<br>&lt;tr&gt;&lt;td&gt;x&lt;/td&gt;&lt;/tr&gt;<br>&lt;/table&gt; typed</li></ul>",
         "- <table> <tr><td>x</td></tr> </table> typed"),
        ('<table><tr><td><ul><li>&lt;table&gt; - d<br>c</li></ul></td><td>x</td></tr><tr><td colspan="2">m</td></tr>'
         '</table>', '<table>\n<tr><th>- &lt;table> - d c</th><th>x</th></tr>\n<tr><td colspan="2">m</td></tr>\n</table>'),
    ])
    def test_item_text_that_starts_with_a_table_tag_stays_on_the_bullet_line(self, html, expected):
        """Item text that starts with the words `<table>` or `<tablet>` was taken for a table drawn as HTML: the bullet was left
        empty and the text moved under it with its lines kept, inside a table cell too."""
        assert convert(html.encode(), "a.html").text == expected

    @pytest.mark.parametrize(("html", "expected"), [
        ("<ul><li>| a | b |</li><li>```js</li></ul>", "- | a | b |\n- \\```js"),
        ("<ul><li>| a | b |<ul><li>n</li></ul></li></ul>", "- | a | b |\n  - n"),
    ])
    def test_text_stays_on_the_bullet_line(self, html, expected):
        assert convert(html.encode(), "a.html").text == expected

    def test_lines_of_which_only_the_first_starts_like_a_quote_are_one_line_of_text(self):
        """A quote block has `>` on every line. Kept as lines, the second line left the item."""
        html = "<ul><li>&gt; 인용처럼 시작<br>다음 줄</li><li>둘</li></ul>"

        assert convert(html.encode(), "a.html").text == "- > 인용처럼 시작 다음 줄\n- 둘"

    def test_table_in_an_item_still_goes_below(self):
        html = "<ul><li><table><tr><td>a</td><td>b</td></tr></table></li></ul>"

        assert convert(html.encode(), "a.html").text == "-\n\n| a | b |\n| --- | --- |"

    def test_quote_of_several_lines_at_the_start_of_an_item_goes_below(self):
        html = "<ul><li><blockquote>quoted<br>second</blockquote></li><li>x</li><li><blockquote>one</blockquote></li></ul>"

        assert convert(html.encode(), "a.html").text == "-\n\n> quoted\n> second\n\n- x\n- > one"


class TestLineBreaksInALinkAddress:
    """A line break or tab in an `href` was percent-encoded into the address (`%0Afoo`); a browser removes them first."""

    @pytest.mark.parametrize(("href", "expected"), [
        ("https://example.com/\nfoo", "https://example.com/foo"),
        ("https://example.com/a\r\n\tb c", "https://example.com/ab%20c"),
        ("ht\ntps://example.com/", "https://example.com/"),
    ])
    def test_are_removed(self, href, expected):
        html = f'<p><a href="{href}">열기</a></p>'

        assert convert(html.encode(), "a.html", ConvertOptions(keep_links=True)).text == f"[열기]({expected})"


class TestRelativeLinksOfAPageWithABase:
    """A relative address is written as text, because a saved file does not say where it came from. One with `<base href>` does:
    4,610 links on 81 of 2,300 saved pages lost their address."""

    @pytest.mark.parametrize(("base", "href", "expected"), [
        ("https://example.com/news/", "a.html", "[read](https://example.com/news/a.html)"),
        ("https://example.com/news/", "/b?x=1", "[read](https://example.com/b?x=1)"),
        ("https://example.com/news/", "//other.org/c", "[read](https://other.org/c)"),
        ("https://example.com/news/", "https://other.org/d", "[read](https://other.org/d)"),
        ("https://example.com/news/", "#top", "read"),
        ("https://example.com/news/", "", "read"),
        ("https://example.com/news/", "javascript:go()", "read"),
        ("https://example.com/news/", "http://[", "[read](http://[)"),   # as without a base
        ("https://example.com/news/", "//[", "read"),
        ("/news/", "a.html", "read"),
        ("javascript:x", "a.html", "read"),
        ("file:///c:/", "a.html", "read"),
        ("http://", "a.html", "read"),
        ("http://[domain]/", "a.html", "read"),
        ("http://[domain]/", "https://other.org/d", "[read](https://other.org/d)"),
        ("http://example.com/news/", "http://", "read"),
        ("https://example.com/" + "a" * 2_000 + "/", "a.html", "read"),   # every link would repeat it: 1.2 GB for a page of 280 KB
    ])
    def test_start_from_it(self, base, href, expected):
        html = f'<html><head><base target="_top"><base href="{base}"></head><body><p><a href="{href}">read</a></p></body></html>'

        assert convert(html.encode(), "a.html").text == expected


class TestFallbackContentOfObjectAndCanvas:
    """The fallback content of `<object>` and `<canvas>`, which a page shows where the object or drawing cannot be shown, was
    removed with the element: a page made of an embedded PDF with a fallback paragraph gave 'No text was extracted'."""

    @pytest.mark.parametrize(("html", "expected"), [
        ('<object data="x.pdf" type="application/pdf"><param name="a" value="b"><p>보고서를 내려받으세요.</p></object>',
         "보고서를 내려받으세요."),
        ('<p>앞</p><canvas width="300" height="150"><p>매출 그래프: 1분기 10억</p></canvas>', "앞\n\n매출 그래프: 1분기 10억"),
        ('<p>본문</p><embed src="x.swf"><iframe src="x.html">프레임</iframe>', "본문"),
    ])
    def test_is_read(self, html, expected):
        assert convert(html.encode(), "a.html").text == expected


class TestTypedFormulas:
    """MathJax and KaTeX take `\\( … \\)` and `\\[ … \\]` in the text of a page for formulas. They were written as they stand,
    which Markdown reads as text in brackets."""

    LIBRARY = '<script src="https://cdn.example.com/npm/mathjax@3/es5/tex-mml-chtml.js"></script>'

    def _text(self, body: str, library: str = LIBRARY) -> str:
        return convert(f"<html><head>{library}</head><body>{body}</body></html>".encode(), "a.html").text

    @pytest.mark.parametrize("library", [
        LIBRARY,
        '<link rel="stylesheet" href="/assets/katex.min.css">',
        "<script>window.MathJax = {tex: {}};</script>",
        "<script>if (a<b) {} renderMathInElement(document.body);</script>",
        "<script><!-- window.MathJax = {} --></script>",
        '<script id="MathJax-script" src=""></script>',
        '<script>s.src = "https://cdn.example.com/mathjax/3.2.0/es5/tex-mml-chtml.min.js";</script>',
        '<script data-x="a<b" src="tex-svg.js"></script>',
        '<script type="text/x-mathjax-config">MathJax.Hub.Config({});</script>',
    ])
    def test_formula_of_a_page_that_loads_the_library(self, library):
        assert self._text(r"<p>Let \(x^2\) be 80\%.</p>", library) == r"Let $x^2$ be 80\%."

    @pytest.mark.parametrize("library", [
        "",
        "<script src='app.js'></script>",
        "<style>.katex {}</style>",
        f"<!-- {LIBRARY} -->",
        '<link rel="canonical" href="https://example.com/mathjax-or-katex">',
        '<link rel="stylesheet" href="a.css">MathJax',
        '<script type="application/ld+json">{"headline": "Why we left mathjax/es5/tex.js"}</script>',
        '<script>var tags = ["latex-svg"];</script>',
        "<script src='latex-svg.js'></script>",
    ])
    def test_page_without_the_library_keeps_its_brackets(self, library):
        body = r"<h1>T</h1><p>MathJax: \[credits\] and \(x\)</p>"

        assert self._text(body, library).endswith(r"MathJax: \[credits\] and \(x\)")

    def test_displayed_formula_is_set_apart(self):
        assert self._text(r"<p>then:\[ a &lt; b \]where</p>") == "then: $a < b$ where"

    def test_line_breaks_inside_a_formula(self):
        assert self._text(r"<p>\[<br>a = b \\<br>c d<br>\] end<br>next \(q\)</p>") == "$a = b \\\\ c d$ end\nnext $q$"

    def test_formulas_side_by_side_do_not_join_their_dollars(self):
        assert self._text(r"<p>\(y\)\(z\)</p>") == "$y$ $z$"

    def test_dollars_never_meet(self):
        assert self._text(r"<p>\(x\)\( \)\(y\) $z$\(w\)$v$</p>") == "$x$ $y$ $z$ $w$ $v$"

    def test_displayed_formula_before_a_comma(self):
        assert self._text(r"<p>then \[x\], and</p>") == "then $x$, and"

    @pytest.mark.parametrize("formula", [r"\begin{equation} a \text{ for \(n\)} \end{equation}", r"$$a \text{ for \(n\)}$$"])
    def test_formula_inside_other_delimiters_is_left_alone(self, formula):
        assert self._text(f"<p>{formula} \\(k\\)</p>") == f"{formula} $k$"

    @pytest.mark.parametrize("opening", ["$$", r"\begin{equation}"])
    def test_other_delimiters_without_an_end_hold_nothing(self, opening):
        assert self._text(f"<p>{opening} \\(k\\)</p>") == f"{opening} $k$"

    def test_title_is_written_once(self):
        page = r"<title>\(a\) of \[b\]</title>" + self.LIBRARY
        result = convert((page + r"<p>\(a\) of \[b\]</p><p>t</p>").encode(), "a.html")

        assert result.text == "$a$ of $b$\n\nt"
        assert result.metadata["title"] == "$a$ of $b$"

    def test_comment_inside_a_formula(self):
        assert self._text(r"<p>\(x<!-- c -->y\) z</p>") == "$xy$ z"

    def test_empty_formula_shows_nothing(self):
        assert self._text(r"<p>a \( \) b \(% note\)</p>") == "a b"

    def test_end_inside_braces_is_not_the_end(self):
        assert self._text(r"<p>\(\text{if \(z\)} y\) z</p>") == r"$\text{if \(z\)} y$ z"

    def test_row_spacing_after_a_line_end_opens_nothing(self):
        assert self._text(r"<p>\[a\\[2pt]b\] and \\(no\\)</p>") == r"$a\\[2pt]b$ and \\(no\\)"

    def test_opening_without_an_end_is_text(self):
        assert self._text(r"<p>a \(open \(x\)</p><p>\[ b</p>") == "a \\(open $x$\n\n\\[ b"

    def test_another_element_ends_the_stretch(self):
        assert self._text(r"<p>\(<b>x</b>_1\) and \(k\)</p>") == r"\(**x**_1\) and $k$"

    def test_line_break_right_after_a_formula_stays(self):
        assert self._text(r"<p>\(x\)<br>\(y\)<br>z</p>") == "$x$\n$y$\nz"

    def test_brace_that_closes_nothing_does_not_hide_the_end(self):
        assert self._text(r"<p>\(a } b\) c</p>") == "$a } b$ c"

    def test_delimiters_in_a_comment_are_not_read(self):
        assert self._text(r"<p>a<!-- \(x\) --> \(y\)</p>") == "a $y$"

    def test_text_libxml2_puts_inside_a_wbr_is_kept(self):
        assert self._text(r"<p>\(a<wbr>b\) and the rest</p>") == r"\(ab\) and the rest"

    def test_code_and_ignored_parts_are_left_alone(self):
        body = (r"<pre>\(x\)</pre><p><code>\(x\)</code></p>"
                r'<div class="tex2jax_ignore"><p>\(i\)</p><p class="tex2jax_process">\(j\)</p></div>')

        assert self._text(body) == "```\n\\(x\\)\n```\n\n\\(x\\)\n\n\\(i\\)\n\n$j$"

    def test_heading_and_table_cell(self):
        body = r"<h2>The \(L^2\) norm</h2><table><tr><th>A</th><th>B</th></tr><tr><td>\(x_1\)</td><td>2</td></tr></table>"

        assert self._text(body) == "## The $L^2$ norm\n\n| A | B |\n| --- | --- |\n| $x_1$ | 2 |"

    def test_front_part_of_a_large_page_knows_a_library_at_its_end(self):
        page = "<html><body>" + r"<p>value \(x\) here</p>" * 4_000 + self.LIBRARY + "</body></html>"

        text = convert(page.encode(), "a.html", ConvertOptions(max_chars=1_000)).text

        assert "value $x$ here" in text
        assert "\\(" not in text

    @pytest.mark.timing
    @pytest.mark.parametrize("piece", [r"\(x\) ", r"\( {", r"\(", r"\(x\)<b>a</b>", r"\( <br>"])
    def test_time_grows_with_the_page(self, piece):
        def page(times: int) -> bytes:
            return (self.LIBRARY + "<p>" + piece * times + "</p>").encode()

        small, large = page(5_000), page(20_000)
        assert fastest(lambda: convert(large, "a.html")) < fastest(lambda: convert(small, "a.html")) * 10 + 0.5


class TestMathMl:
    """MathML was read by joining its characters only, so `r²π` read as `r2π` and the fraction 3/4 as `34`. The LaTeX the document
    wrote (annotation, alttext) is used; without it the structure is linearized LaTeX-style. The same ` $…$ ` notation as Office
    and Hangul (HWP) equations."""

    def test_tex_annotation_is_used_once(self):
        """LaTeXML (arXiv HTML) output: the characters of the presentation MathML and of the annotation were joined, giving
        `x2+12x^{2}+\\frac{1}{2}`."""
        html = ('<p>손실은 <math alttext="x^{2}+\\frac{1}{2}" display="inline"><semantics><mrow><msup><mi>x</mi><mn>2</mn></msup>'
                '<mo>+</mo><mfrac><mn>1</mn><mn>2</mn></mfrac></mrow>'
                '<annotation encoding="application/x-tex">x^{2}+\\frac{1}{2}</annotation></semantics></math> 이다.</p>')

        result = convert(html.encode(), "a.html")

        assert result.text == "손실은 $x^{2}+\\frac{1}{2}$ 이다."

    def test_alttext_is_used_when_there_is_no_annotation(self):
        html = '<p>값 <math alttext="{\\displaystyle a_{n}}"><msub><mi>a</mi><mi>n</mi></msub></math> 을 본다.</p>'

        result = convert(html.encode(), "a.html")

        assert result.text == "값 $a_{n}$ 을 본다."

    @pytest.mark.timing
    def test_time_of_a_long_word_in_the_alttext(self):
        def page(size: int) -> bytes:
            return f'<p>Let <math alttext="{"a" * size}"><mi>x</mi></math>.</p>'.encode()

        assert fastest(lambda: convert(page(80_000), "a.html")) < fastest(lambda: convert(page(1000), "a.html")) + 1

    @pytest.mark.parametrize("words", ["Alternative text not available", "x squared plus 1 = the total", "엑스 제곱 더하기 일"])
    def test_alttext_in_words_is_not_the_formula(self, words):
        """Every one of the 10,283 formulas of a book read `$Alternative text not available$`."""
        html = f'<p>Let <math alttext="{words}"><msup><mi>x</mi><mn>2</mn></msup><mo>+</mo><mn>1</mn></math>.</p>'

        assert convert(html.encode(), "a.html").text == "Let $x^2+1$."

    @pytest.mark.parametrize("mathml, expected", [
        ('<mo>(</mo><mfrac linethickness="0"><mi>n</mi><mi>k</mi></mfrac><mo>)</mo>', r"\binom{n}{k}"),
        ('<mrow><mo>(</mo><mfrac linethickness="0.0pt"><mi>n</mi><mi>k</mi></mfrac><mo>)</mo></mrow><mo>+</mo><mn>1</mn>', r"\binom{n}{k}+1"),
        ('<mfenced><mstyle><mfrac linethickness="0px"><mi>n</mi><mi>k</mi></mfrac></mstyle></mfenced>', r"\binom{n}{k}"),
        ('<msup><mrow><mo>(</mo><mfrac linethickness="0"><mi>n</mi><mi>k</mi></mfrac><mo>)</mo></mrow><mn>2</mn></msup>',
         r"{\binom{n}{k}}^2"),
        ('<msqrt><mo>(</mo><mfrac linethickness="0"><mi>n</mi><mi>k</mi></mfrac><mo>)</mo></msqrt>', r"\sqrt{\binom{n}{k}}"),
        ('<mo>(</mo><mfrac linethickness="0"><mfrac linethickness="0"><mi>a</mi><mi>b</mi></mfrac><mo>}</mo></mfrac><mo>)</mo>',
         r"\binom{{a \atop b}}{\}}"),
        ('<mfrac linethickness="0"><mi>n</mi><mi>k</mi></mfrac>', r"{n \atop k}"),                    # no parentheses
        ('<mo>[</mo><mfrac linethickness="0"><mi>n</mi><mi>k</mi></mfrac><mo>]</mo>', r"[{n \atop k}]"),
        ('<mo>(</mo><mfrac><mi>n</mi><mi>k</mi></mfrac><mo>)</mo>', r"(\frac{n}{k})"),                # these draw a bar
        ('<mfrac linethickness="thick"><mi>n</mi><mi>k</mi></mfrac>', r"\frac{n}{k}"),
        ('<mfrac linethickness="0.5px"><mi>n</mi><mi>k</mi></mfrac>', r"\frac{n}{k}"),
    ])
    def test_fraction_without_a_bar_is_no_division(self, mathml, expected):
        """`linethickness="0"` came out as `\\frac`, so the binomial coefficient "n choose k" read as `(\\frac{n}{k})`. The same
        notation as Office equations (test_office_equations.py::TestOmmlFractionsWithoutABar)."""
        assert convert(f"<p>Let <math>{mathml}</math>.</p>".encode(), "a.html").text == f"Let ${expected}$."

    @pytest.mark.parametrize("before, after, expected", [
        ("<mo>(</mo>x", "y<mo>)</mo>", r"(x{n \atop k}y)"),
        ("<mo>(</mo>", "+1<mo>)</mo>", r"({n \atop k}+1)"),
        ("<mo>(</mo>\n <!-- n over k --> ", "\n <mo>)</mo>", r"\binom{n}{k}"),       # white space and a comment are no text
        ("(", ")", r"\binom{n}{k}"),                                               # parentheses without an element
    ])
    def test_text_between_the_parentheses_and_a_fraction_keeps_them(self, before, after, expected):
        """Text without an element of its own is not valid MathML but is read. Only the elements were looked at, so the
        parentheses around `x`, the fraction and `y` were taken for those of a binomial coefficient and dropped."""
        mathml = f'{before}<mfrac linethickness="0"><mi>n</mi><mi>k</mi></mfrac>{after}'
        assert convert(f"<p>Let <math>{mathml}</math>.</p>".encode(), "a.html").text == f"Let ${expected}$."

    @pytest.mark.parametrize("html, expected", [
        ('<math alttext="x squared plus one"></math>', "$x squared plus one$"),                    # nothing else says it
        ('<math alttext="sum of xx and yy"><mo>&#x2062;</mo></math>', "$sum of xx and yy$"),
        ('<math alttext="sum of xx and yy"><mfrac><mrow/><mrow/></mfrac></math>', "$sum of xx and yy$"),
        ('<math alttext="the empty set"><mfenced open="{" close="}"><mrow><mspace width="1em"/></mrow></mfenced></math>', "$\\{ \\}$"),
        ('<math alttext="sum of xx and yy"><mfenced></mfenced></math>', "$sum of xx and yy$"),
        ('<math alttext="sum of xx and yy"><mi>&#xfffd;</mi></math>', "$sum of xx and yy$"),
        ('<math alttext="sum of xx and yy"><apply><plus/><ci>xx</ci><ci>yy</ci></apply></math>', "$sum of xx and yy$"),
        ('<math alttext="x\\mbox{ if odd }"><mi>y</mi></math>', "$x\\mbox{ if odd }$"),            # LaTeX with words in it
        ('<math alttext="a+b"><mi>a</mi><mo>+</mo><mi>b</mi></math>', "$a+b$"),
    ])
    def test_any_other_alttext_is_used_as_written(self, html, expected):
        assert convert(f"<p>{html}</p>".encode(), "a.html").text == expected

    @staticmethod
    def _wikipedia_formula(display: bool) -> str:
        """A formula as a saved Wikipedia article holds it (MediaWiki's Math extension): the MathML in a `display: none` copy
        for screen readers, then the SVG picture, aria-hidden, with the TeX in its alt."""
        mode, tag = ("display", "div") if display else ("inline", "span")
        kind = "block" if display else "inline"
        block = ' display="block"' if display else ""
        return (f'<{tag} class="mwe-math-element mwe-math-element-{kind}">'
                f'<{tag} class="mwe-math-mathml-{mode} mwe-math-mathml-a11y" style="display: none;">'
                f'<math xmlns="http://www.w3.org/1998/Math/MathML"{block} '
                'alttext="{\\displaystyle E=mc^{2}}"><semantics><mrow class="MJX-TeXAtom-ORD"><mstyle displaystyle="true" '
                'scriptlevel="0"><mi>E</mi><mo>=</mo><mi>m</mi><msup><mi>c</mi><mrow class="MJX-TeXAtom-ORD"><mn>2</mn></mrow>'
                '</msup></mstyle></mrow><annotation encoding="application/x-tex">{\\displaystyle E=mc^{2}}</annotation>'
                f'</semantics></math></{tag}><img src="https://wikimedia.org/api/rest_v1/media/math/render/svg/0abc" '
                f'class="mwe-math-fallback-image-{mode} mw-invert skin-invert" aria-hidden="true" '
                'style="vertical-align: -0.338ex; width:9.5ex; height:2.676ex;" alt="{\\displaystyle E=mc^{2}}">'
                f'</{tag}>')

    def test_formula_of_a_saved_wikipedia_article_is_read_once(self):
        """Wikipedia hides the MathML of every formula with `display: none` and draws the formula with an aria-hidden picture
        whose alt is the TeX. Both were removed, so every formula of a saved article vanished without a trace."""
        html = (f"<html><body><main><p>The equation {self._wikipedia_formula(False)} relates mass and energy.</p>"
                f"<p>In full:</p>{self._wikipedia_formula(True)}<p>where c is the speed of light.</p></main></body></html>")

        result = convert(html.encode(), "Mass-energy_equivalence.html")

        assert result.text == ("The equation $E=mc^{2}$ relates mass and energy.\n\nIn full:\n\n$E=mc^{2}$\n\n"
                               "where c is the speed of light.")

    def test_hidden_formula_without_a_picture_after_it_is_removed(self):
        """Only the hidden copy of a formula drawn by an aria-hidden picture right after it is kept: other hidden MathML, and a
        hidden copy beside more than the formula or hidden by the `hidden` attribute, are hidden content as before."""
        html = ('<p>A<span style="display:none"><math><mi>x</mi></math></span> B'
                '<span style="display:none"><math><mi>y</mi></math></span><img src="y.png" alt="y"> C'
                '<span style="display:none">note <math><mi>z</mi></math></span><img src="z.svg" aria-hidden="true" alt="z"> D'
                '<span hidden><math><mi>w</mi></math></span><img src="w.svg" aria-hidden="true" alt="w"> E'
                '<span style="display:none"><math><mi>v</mi></math></span><img src="chevron.svg" aria-hidden="true" alt=""> F'
                '<span style="display:none"><math><mi>u</mi></math></span> Show <img src="u.svg" aria-hidden="true" alt="u"> G</p>')

        result = convert(html.encode(), "a.html")

        assert result.text == "A B [Image: y] C D E F Show G"

    @pytest.mark.parametrize(("source", "latex"), [
        ('<annotation encoding="application/x-tex">{\\displaystyle \\frac{a}{b}}</annotation>', "\\frac{a}{b}"),
        ('<annotation encoding="application/x-tex">{\\displaystyle a}+{\\displaystyle b}</annotation>',
         "{\\displaystyle a}+{\\displaystyle b}"),
        ('<annotation encoding="application/x-tex">{\\displaystyle \\{x\\}}</annotation>', "\\{x\\}"),
        ('<annotation encoding="application/x-tex">{\\displaystyle a\\}</annotation>', "{\\displaystyle a\\}"),
    ])
    def test_display_style_wrapper_of_wikipedia_is_taken_off(self, source, latex):
        """Wikipedia wraps every formula in `{\\displaystyle …}`, in its TeX annotation as in its alttext; only the alttext lost
        it. Only a group that holds the whole formula is taken off."""
        html = f"<p>So <math><semantics><mi>x</mi>{source}</semantics></math>.</p>"

        assert convert(html.encode(), "a.html").text == f"So ${latex}$."

    def test_presentation_mathml_is_linearized(self):
        html = ("<p>면적 <math><msup><mi>r</mi><mn>2</mn></msup><mi>π</mi></math>, 비율 <math><mfrac><mn>3</mn><mn>4</mn></mfrac></math>, "
                "근 <math><msqrt><mn>2</mn></msqrt></math>, 첨자 <math><msub><mi>a</mi><mn>10</mn></msub></math>, "
                "세제곱근 <math><mroot><mi>x</mi><mn>3</mn></mroot></math>, "
                "합 <math><munderover><mo>∑</mo><mrow><mi>i</mi><mo>=</mo><mn>1</mn></mrow><mi>n</mi></munderover><mi>i</mi></math></p>")

        result = convert(html.encode(), "a.html")

        assert result.text == ("면적 $r^2π$, 비율 $\\frac{3}{4}$, 근 $\\sqrt{2}$, 첨자 $a_{10}$, 세제곱근 $\\sqrt[3]{x}$, "
                               "합 $∑_{i=1}^{n}i$")

    @pytest.mark.parametrize(("mathml", "latex"), [
        ("<msup><msup><mi>x</mi><mn>2</mn></msup><mn>3</mn></msup>", "{x^2}^3"),
        ("<msup><msup><mi>f</mi><mo>&#x2032;</mo></msup><mn>2</mn></msup>", "{f^′}^2"),
        ("<msub><msub><mi>a</mi><mi>i</mi></msub><mi>j</mi></msub>", "{a_i}_j"),
        ("<msup><mrow><mi>a</mi><mo>+</mo><mi>b</mi></mrow><mn>2</mn></msup>", "{a+b}^2"),
        ("<msup><msub><mi>a</mi><mi>i</mi></msub><mn>2</mn></msup>", "a_i^2"),
        ("<msup><mrow><mi>x</mi></mrow><mn>2</mn></msup>", "x^2"),
        ("<mmultiscripts><mi>C</mi><none/><none/><mprescripts/><mn>6</mn><mn>14</mn></mmultiscripts>", "{}_{6}^{14}C"),
        ("<msup><mstyle><mi>a</mi><mo>+</mo><mi>b</mi></mstyle><mn>2</mn></msup>", "{a+b}^2"),
        ("<msup><semantics><mrow><mi>a</mi><mo>+</mo><mi>b</mi></mrow><annotation>a+b</annotation></semantics><mn>2</mn></msup>",
         "{a+b}^2"),
        ("<msup><mpadded><msup><mi>x</mi><mn>2</mn></msup></mpadded><mn>3</mn></msup>", "{x^2}^3"),
        ("<msup><mrow><mrow><mi>x</mi></mrow></mrow><mn>2</mn></msup>", "x^2"),
        ("<msub><msup><msub><mi>a</mi><mi>i</mi></msub><mn>2</mn></msup><mi>j</mi></msub>", "{a_i^2}_j"),
        ("<msub><munder><mo>∑</mo><mi>i</mi></munder><mi>j</mi></msub>", "{∑_{i}}_j"),
        ("<mi>x</mi><msub><mphantom><mi>y</mi></mphantom><mi>i</mi></msub>", "x{}_i"),
    ])
    def test_script_on_a_scripted_or_grouped_base_keeps_its_group(self, mathml, latex):
        """A script on a base that is itself a script on the same side came out as `x^2^3` (a LaTeX error, confusable with
        `x^{2^3}`), and one on a group of several elements applied to its last one (`a+b^2`): such a base is braced, as in
        Office equations. A superscript on a subscript and a group of one element stay as they are. The pre- and
        post-scripts of an `mmultiscripts` were joined to the base (`C614`). A group in an element that only styles or spaces
        it is a group too, a script under a limit or a superscript on a subscript clashed with a script on the same side
        around it, and a script on an empty base (an `mphantom`) went to what came before it."""
        assert convert(f"<p><math>{mathml}</math></p>".encode(), "a.html").text == f"${latex}$"

    @pytest.mark.parametrize(("mathml", "latex"), [
        ("<mmultiscripts><mi>R</mi><mi>i</mi><mi>j</mi><mi>k</mi><none/></mmultiscripts>", "R_{i}^{j}{}_{k}"),
        ("<msup><mmultiscripts><mi>X</mi><mi>a</mi><mi>b</mi></mmultiscripts><mn>2</mn></msup>", "{X_{a}^{b}}^2"),
        ("<mmultiscripts><mi>X</mi><mi>a</mi></mmultiscripts>", "X_{a}"),
        ("<mmultiscripts><mrow><mi>A</mi><mi>B</mi></mrow><mn>1</mn><mn>2</mn></mmultiscripts>", "{AB}_{1}^{2}"),
        ("<mmultiscripts><msub><mi>x</mi><mi>i</mi></msub><mi>j</mi><none/></mmultiscripts>", "{x_i}_{j}"),
        ("<mmultiscripts><mi>X</mi><mprescripts/><mi>a</mi><mi>b</mi><mi>c</mi></mmultiscripts>", "{}_{a}^{b}{}_{c}X"),
        ("<mmultiscripts><mrow><mi>A</mi><mi>B</mi></mrow><mprescripts/><mn>1</mn><none/></mmultiscripts>", "{}_{1}AB"),
    ])
    def test_scripts_of_an_mmultiscripts_follow_each_other(self, mathml, latex):
        """The pairs of scripts of an `mmultiscripts` were put side by side, so a tensor `R_i^j_k` had a double subscript; the
        last script of an odd count was dropped; and its base was not braced as the base of other scripts is, nor was it braced
        as a script under another one. The pairs stand on empty groups, as a tensor is written."""
        assert convert(f"<p><math>{mathml}</math></p>".encode(), "a.html").text == f"${latex}$"

    def test_tex_in_a_mathjax_script_is_the_formula(self):
        """`<script type="math/tex">` is the input of MathJax 2 and what kramdown (Jekyll, GitHub Pages) writes for `$…$` and
        `$$…$$`; in a page MathJax has not rendered the formula is nowhere else, and it vanished with the scripts. In a page saved
        after MathJax ran, the formula is read once: from the MathML MathJax put before the script, or from the TeX when the
        rendered formula is only drawn glyphs."""
        kramdown = ('<p>By the theorem <script type="math/tex">a^2+b^2=c^2</script> holds.</p>'
                    '<script type="math/tex; mode=display">\\sum_{i=1}^{n} i</script><p>Hence.</p>')
        frame = '<span class="MathJax" id="MathJax-Element-1-Frame">{inside}</span><script type="math/tex">E=mc^2</script>'
        with_mathml = frame.format(inside='<span class="MJX_Assistive_MathML"><math><mi>E</mi><mo>=</mo><mi>m</mi>'
                                          "<msup><mi>c</mi><mn>2</mn></msup></math></span>")
        glyphs_only = frame.format(inside="<span>E</span><span>=</span><span>m</span><span>c</span><span>2</span>")

        assert convert(kramdown.encode(), "a.html").text == "By the theorem $a^2+b^2=c^2$ holds.\n\n$\\sum_{i=1}^{n} i$\n\nHence."
        assert convert(f"<p>Energy {with_mathml} holds.</p>".encode(), "a.html").text == "Energy $E=mc^2$ holds."
        assert convert(f"<p>Energy {glyphs_only} holds.</p>".encode(), "a.html").text == "Energy $E=mc^2$ holds."
        assert convert(b'<p>x</p><script type="text/javascript">var a = "math/tex";</script>', "a.html").text == "x"

    def test_only_the_mathjax_frame_right_before_the_script_is_replaced(self):
        """Any earlier sibling whose class held the letters 'mathjax' was taken for MathJax's frame and replaced by the formula:
        a container of paragraphs, or a hint span before other text, was lost. Only the element right before the script (white
        space and comments between) with a class MathJax gives its frames is the frame."""
        container = ('<div class="mathjax"><p>Paragraph one.</p><p>Paragraph two.</p></div>'
                     '<script type="math/tex; mode=display">x^2</script><p>end</p>')
        hint = '<p><span class="mathjax-hint">See note.</span> and then <script type="math/tex">a+b</script></p>'
        frame = ('<p>Let <span class="MathJax_Preview"></span><span class="MathJax" id="MathJax-Element-1-Frame"><span>x</span>'
                 '</span> <!-- c --> <script type="math/tex" id="MathJax-Element-1">x^2</script> be.</p>')

        assert convert(container.encode(), "a.html").text == "Paragraph one.\n\nParagraph two.\n\n$x^2$\n\nend"
        assert convert(hint.encode(), "a.html").text == "See note. and then $a+b$"
        assert convert(frame.encode(), "a.html").text == "Let $x^2$ be."

    def test_mathjax_frame_is_found_by_its_id(self):
        """MathJax 2 gives the frame of a formula the id of its script followed by `-Frame`, and puts a displayed one in a block
        of its own. The CommonHTML display block (`mjx-chtml MJXc-display`) was not among the classes taken for a frame, and the
        formula came out twice, from its MathML and from its TeX; the frame of the PreviewHTML output kept its glyphs before
        the TeX. A frame that holds MathML is read from it alone, without the glyphs beside it."""
        chtml = ('<p>a</p><span class="mjx-chtml MJXc-display" style="text-align: center;"><span id="MathJax-Element-1-Frame" '
                 'class="mjx-chtml MathJax_CHTML"><span class="mjx-math"><span class="mjx-char">E</span></span><span '
                 'class="MJX_Assistive_MathML MJX_Assistive_MathML_Block"><math display="block"><mi>E</mi><mo>=</mo><mi>m</mi>'
                 '</math></span></span></span><script type="math/tex; mode=display" id="MathJax-Element-1">E=m</script><p>b</p>')
        preview = ('<p>Let <span class="MathJax_PHTML" id="MathJax-Element-2-Frame"><span class="MJXp-mi">x</span></span>'
                   '<script type="math/tex" id="MathJax-Element-2">x^2</script> be.</p>')
        other = ('<p>Let <span id="MathJax-Element-3-Frame">x</span><script type="math/tex" id="MathJax-Element-3">x^2</script>'
                 ' and <span id="note">see</span><script type="math/tex" id="MathJax-Element-4">y</script>.</p>')

        assert convert(chtml.encode(), "a.html").text == "a\n\n$E=m$\n\nb"
        assert convert(preview.encode(), "a.html").text == "Let $x^2$ be."
        assert convert(other.encode(), "a.html").text == "Let $x^2$ and see$y$."

    def test_mathjax_display_block_stays_a_block(self):
        """The display block of a formula, a `<div>`, was turned into a span with its formula, which then ran into the text
        around it."""
        html = ('<div>We have<div class="MathJax_Display"><span class="MathJax" id="MathJax-Element-5-Frame"><nobr>y</nobr>'
                '</span></div><script type="math/tex; mode=display" id="MathJax-Element-5">y^2</script>and so on.</div>')

        assert convert(html.encode(), "a.html").text == "We have\n\n$y^2$\n\nand so on."

    def test_a_formula_that_opens_a_fragment_is_kept(self):
        """The parser puts a script before the first text or block of a fragment in the head, which is removed: a fragment that
        opened with a formula lost it, where with a `<body>` written it was read. After a title or a meta element the head is
        the page's own and its scripts stay there."""
        display = '<script type="math/tex; mode=display">E=mc^2</script>\n<p>is famous</p>'
        titled = '<title>T</title><script type="math/tex">x</script><p>body</p>'

        assert convert(display.encode(), "a.html").text == "$E=mc^2$\n\nis famous"
        assert convert(b'<script type="math/tex">E</script>', "a.html").text == "$E$"
        assert convert(titled.encode(), "a.html").text == "# T\n\nbody"

    @needs_html5_tokenizer
    def test_formulas_that_open_a_fragment_stay_in_the_line_after_them(self):
        """The text after them stays on their line. The older parser of libxml2 (Windows) puts that text in a paragraph of its
        own, so it comes after a blank line there."""
        inline = '<script type="math/tex">E</script> <script type="math/tex">m</script> are letters.'

        assert convert(inline.encode(), "a.html").text == "$E$ $m$ are letters."

    def test_comments_in_the_tex_of_a_script_are_left_out(self):
        """kramdown wraps a displayed formula in `% <![CDATA[` and `%]]>`: once the lines were joined, the `%` of the wrapper
        made the whole formula a comment, and a comment inside a formula took the next line along. An escaped `\\%` is a
        percent sign and stays."""
        kramdown = ('<p>text</p>\n<script type="math/tex; mode=display">% <![CDATA[\n\\begin{aligned}\na &= b \\\\\n'
                    'c &< d\n\\end{aligned} %]]></script>\n<p>more</p>')
        comment = '<p>a <script type="math/tex">x % the first term\n+ y</script> and <script type="math/tex">50\\%</script></p>'

        assert convert(kramdown.encode(), "a.html").text == "text\n\n$\\begin{aligned} a &= b \\\\ c &< d \\end{aligned}$\n\nmore"
        assert convert(comment.encode(), "a.html").text == "a $x + y$ and $50\\%$"

    @pytest.mark.parametrize(("tex", "latex"), [
        ("\\text{Growth 5%} + y", "\\text{Growth 5%} + y"),
        ("\\href{a%20b}{x} % link\n+ 1", "\\href{a%20b}{x} + 1"),
        ("\\frac{a}{b} % \\{ is a brace\n+ \\{c\\}", "\\frac{a}{b} + \\{c\\}"),
        ("\\verb|%| + x", "\\verb|%| + x"),
        ("\\url{a%b}{\\text{%}} % end\n+ z", "\\url{a%b}{\\text{%}} + z"),
    ])
    def test_a_percent_sign_inside_braces_is_no_comment(self, tex, latex):
        """MathJax reads the argument of a command that takes text as it is written, so a `%` there is no comment:
        `\\text{Growth 5%}` was cut in the middle of its group, `$\\text{Growth 5$`, and the rest of the formula was lost."""
        html = f'<p>a <script type="math/tex">{tex}</script> b</p>'

        assert convert(html.encode(), "a.html").text == f"a ${latex}$ b"

    @pytest.mark.parametrize(("tex", "latex"), [
        ("\\frac{a % numerator\n + 1}{b} + c", "\\frac{a + 1}{b} + c"),
        ("f(x) = {\n a + b % first term\n + c % second\n}", "f(x) = { a + b + c }"),
        ("x^{2 % one line} + 1", "x^{2 } + 1"),
        ("\\href{a%20b}{x % the label\n+ 1}", "\\href{a%20b}{x + 1}"),
    ])
    def test_a_comment_inside_braces_is_left_out(self, tex, latex):
        """MathJax reads the argument of `\\frac`, of a script or of a group as TeX again, where a `%` is a comment: kept, it
        turned the rest of the formula into a comment once the lines were joined (`\\frac{a % numerator + 1}{b} + c`). A
        comment inside braces ends at the end of its line or at the brace that closes the group, so the braces stay paired."""
        html = f'<p>a <script type="math/tex">{tex}</script> b</p>'

        assert convert(html.encode(), "a.html").text == f"a ${latex}$ b"

    @pytest.mark.timing
    def test_many_mathjax_formulas_take_linear_time(self):
        """The script of every rendered formula was removed on its own, each looking up its place among its siblings: a
        paragraph of 20,000 formulas took 14 seconds where 10,000 took 3."""
        def seconds(count: int) -> float:
            data = ("<p>" + "<span class='MathJax'><nobr>x</nobr></span><script type='math/tex'>x_i</script> and " * count
                    + "</p>").encode()
            return fastest(lambda: convert(data, "a.html"))

        small, large = seconds(2_000), seconds(16_000)

        assert large < 16 * small + 0.5

    def test_literal_text_is_escaped(self):
        """A `$` in the text of an equation ended the math span (`$$5×n$` opened display math), and braces typed in an `<mo>` or
        as fences vanished as LaTeX grouping. They are escaped as in Office equations; the LaTeX the converter writes is not."""
        html = ("<p>Total <math><mtext>$</mtext><mn>5</mn><mo>×</mo><mi>n</mi></math> per unit, "
                "<math><mo>{</mo><mi>a</mi><mo>}</mo><mo>∪</mo><mfenced open='{' close='}'><mi>b</mi></mfenced></math>, "
                "<math><mfrac><mn>50</mn><mtext>%</mtext></mfrac><mi>#</mi><mi>\\</mi></math></p>")

        assert convert(html.encode(), "a.html").text == ("Total $\\$5×n$ per unit, $\\{a\\}∪\\{b\\}$, "
                                                        "$\\frac{50}{\\%}\\#\\backslash$")

    def test_words_of_an_mtext_keep_their_spaces(self):
        """The text of an `<mtext>` was stripped like a variable, so `f(x)=1 if x>0` read `1ifx>0`. Words become `\\text{…}`
        with their end spaces; an mtext of spaces is one space and one of symbols stays literal."""
        html = ("<p><math><mi>f</mi><mo>(</mo><mi>x</mi><mo>)</mo><mo>=</mo><mn>1</mn><mtext>&nbsp;if&nbsp;</mtext>"
                "<mi>x</mi><mo>&gt;</mo><mn>0</mn></math>, "
                "<math><mi>a</mi><mtext> </mtext><mi>b</mi><mtext>,</mtext><mi>c</mi><mtext>모든&nbsp;</mtext><mi>n</mi></math></p>")

        assert convert(html.encode(), "a.html").text == r"$f(x)=1\text{ if }x>0$, $a b,c\text{모든 }n$"

    def test_math_inside_a_table_cell_stays_in_the_cell(self):
        html = ("<table><tr><th>항목</th><th>식</th></tr>"
                "<tr><td>넓이</td><td><math><mi>π</mi><msup><mi>r</mi><mn>2</mn></msup></math></td></tr></table>")

        result = convert(html.encode(), "a.html")

        assert result.text == "| 항목 | 식 |\n| --- | --- |\n| 넓이 | $πr^2$ |"


class TestBlockElements:
    def test_legend_is_a_line_of_its_own(self):
        """`<legend>` was read as inline and ran into the following text, as in '신청인 정보이름: 홍길동'."""
        html = "<form><fieldset><legend>신청인 정보</legend>이름: 홍길동</fieldset></form>"

        result = convert(html.encode(), "a.html")

        assert result.text == "신청인 정보\n\n이름: 홍길동"


class TestRowsLeftOutByTheGridLimit:
    """HTML also reports, with a warning like the other formats (DOCX, PPTX, HWP, HWPX), the bottom rows dropped by the grid cell
    limit (`markdown._MAX_GRID_CELLS`). In a table with very many rows, such as an ERP's 'Excel download' HTML, the bottom rows
    vanished without a warning."""

    def test_rows_left_out_are_reported(self, monkeypatch):
        monkeypatch.setattr("opendockit.markdown._MAX_GRID_CELLS", 20)
        rows = "".join(f"<tr><td>행{index}</td><td>{index}</td></tr>" for index in range(30))
        data = f"<table><tr><th>이름</th><th>값</th></tr>{rows}</table>".encode()

        result = convert(data, "a.html")

        assert "행29" not in result.text
        assert "The table is too large; the bottom 21 row(s) could not be converted." in result.warnings

    def test_small_table_has_no_warning(self):
        data = b"<table><tr><th>A</th><th>B</th></tr><tr><td>1</td><td>2</td></tr></table>"

        result = convert(data, "a.html")

        assert result.warnings == []


class TestSpanBudgetOfFrontParts:
    def test_front_parts_that_are_not_returned_leave_the_span_budget_as_they_found_it(self, monkeypatch):
        """A large page is first drawn from its front (`html._extract_front`). The tables of a conversion share one span budget
        (`markdown.span_budget`, lowered here to 10 tables); spent by a front part that was then dropped, the page drawn whole
        ignored the spans of its first tables and the text under the limit was not the front of the full conversion."""
        monkeypatch.setattr("opendockit.markdown._CONVERSION_SPAN_BUDGET", 100_000)
        table = ('<table><tr><td rowspan="100" colspan="100"></td><td>x</td></tr><tr><td>y</td></tr>'
                 + "<tr><td></td></tr>" * 98 + "</table>")
        data = f"<html><body>{table * 30}{'<i></i>' * 5000}<p>{'tail words ' * 2000}</p></body></html>".encode()
        full = convert(data, "a.html", ConvertOptions(max_chars=None))

        result = convert(data, "a.html", ConvertOptions(max_chars=full.char_count - 1))

        assert full.text.startswith("x\n\ny\n\nx") and "| | x |" in full.text  # spans honored, then the budget is used up
        assert result.exceeded and result.text == full.text[:full.char_count - 1].rstrip()

    @pytest.mark.parametrize(("table", "spans"), [
        # a two-row header: the header rows are drawn a second time to be joined (12 span cells: rowspan 10, colspan 2)
        ('<table><thead><tr><th colspan="2">Head</th><th>H2</th></tr><tr><th>a</th><th>b</th><th>c</th></tr></thead>'
         '<tr><td rowspan="10">merged</td><td>y</td><td>z</td></tr>' + "<tr><td>y</td><td>z</td></tr>" * 9 + "</table>", 12),
        # an HTML table with a table in a cell: the grid is built again with it (5 span cells: rowspan 3, colspan 2)
        ('<table><tr><th>A</th><th>B</th></tr><tr><td rowspan="3">merged</td>'
         '<td><table><tr><td>i1</td><td>i2</td></tr><tr><td>i3</td><td>i4</td></tr></table></td></tr>'
         '<tr><td>y</td></tr><tr><td>z</td></tr><tr><td colspan="2">wide</td></tr></table>', 5),
    ], ids=["two-row-header", "nested-table"])
    def test_a_table_is_charged_once(self, monkeypatch, table, spans):
        """An HTML table was charged for its header grid as well, or once more when it was built again with a table inside
        a cell, so the next table lost spans a page drawing each table once keeps. Under a budget of exactly two tables'
        spans, both keep theirs."""
        data = f"<html><body>{table}<p>between</p>{table}</body></html>".encode()
        unbounded = convert(data, "a.html", ConvertOptions(max_chars=None))
        monkeypatch.setattr("opendockit.markdown._CONVERSION_SPAN_BUDGET", 2 * spans)

        result = convert(data, "a.html", ConvertOptions(max_chars=None))

        assert result.text == unbounded.text
        first, second = result.text.split("between")
        assert first.strip() == second.strip()

class TestNestedListInsideATableCell:
    """A nested list was detached into a placeholder while rendering and not put back. A table with a table inside a cell renders
    its cells twice (flattened, and embedded), and the second rendering saw only the placeholder text and could not find the
    detached list, so the whole document was rejected as 'corrupted' with an IndexError."""

    def test_list_cell_next_to_a_cell_holding_a_table_is_rendered(self):
        html = ("<table border=1><tr><th>항목</th><th colspan=2>내용</th></tr>"
                "<tr><td>사유</td><td colspan=2><ol><li>장비 교체<ul><li>노트북 5대</li><li>모니터 3대</li></ul></li>"
                "<li>신규 지급</li></ol></td></tr>"
                "<tr><td>품목</td><td colspan=2><table><tr><th>품목</th><th>수량</th></tr><tr><td>노트북</td><td>5</td></tr>"
                "</table></td></tr><tr><td>결재</td><td>팀장</td><td>본부장</td></tr></table>")

        result = convert(html.encode(), "a.html")

        assert "1. 장비 교체<br>└ - 노트북 5대<br>└ - 모니터 3대<br>2. 신규 지급" in result.text
        assert "<td>노트북</td><td>5</td>" in result.text

    def test_levels_of_a_list_in_a_cell_are_marked(self):
        """Leading spaces of a line in a cell are removed, so every level of a list in a cell came out as one:
        `1. 설계<br>1. 스키마 검토<br>2. API 초안<br>2. 구현`. They are marked as DOCX and HWP mark them."""
        items = ("<ol><li>설계<ol><li>스키마 검토</li><li>API 초안</li></ol></li>"
                 "<li>구현<ul><li>백엔드<ul><li>인증</li></ul></li></ul></li></ol>")
        rows = "".join(f"<tr><td>{number}분기</td><td>계획 {number}</td></tr>" for number in range(2, 6))
        html = f"<table><tr><th>분기</th><th>계획</th></tr><tr><td>1분기</td><td>{items}</td></tr>{rows}</table>"

        result = convert(html.encode(), "a.html")

        assert result.text.splitlines()[2] == ("| 1분기 | 1. 설계<br>└ 1. 스키마 검토<br>└ 2. API 초안<br>2. 구현<br>└ - 백엔드<br>"
                                               "└─ - 인증 |")

    def test_list_outside_a_cell_keeps_its_indentation(self):
        result = convert("<ol><li>설계<ol><li>스키마 검토</li></ol></li></ol>".encode(), "a.html")

        assert result.text == "1. 설계\n   1. 스키마 검토"


_DATASET_XML = ('<?xml version="1.0" standalone="yes"?>\n<NewDataSet>\n  <Table>\n    <EMP_NO>1001</EMP_NO>\n'
                '    <EMP_NM>홍길동</EMP_NM>\n  </Table>\n  <Table>\n    <EMP_NO>1002</EMP_NO>\n    <EMP_NM>김철수</EMP_NM>\n'
                '  </Table>\n</NewDataSet>')


class TestXmlDataWithHtmlElementNames:
    """XML data using an element with the same name as an HTML one (`<Table>`), like the `<NewDataSet><Table>…` of .NET
    `DataSet.WriteXml`, was detected as HTML, so cell values ran together as '1001홍길동' and bs4's XMLParsedAsHTMLWarning leaked
    out to the caller. The same XML without `<Table>` is text, exactly as written."""

    @pytest.mark.parametrize("filename", ["export.xml", None])
    def test_xml_data_whose_root_is_not_html_is_text(self, filename):
        data = _DATASET_XML.encode()

        result = convert(data, filename)

        assert result.format is DocumentFormat.TEXT
        assert result.text == _DATASET_XML

    @pytest.mark.parametrize("html", [
        '<?xml version="1.0" encoding="utf-8"?>\n<!DOCTYPE html>\n<html xmlns="http://www.w3.org/1999/xhtml"><body>'
        '<table><tr><td>a</td><td>1</td></tr></table></body></html>',
        '<?xml version="1.0" encoding="utf-8"?>\n<TABLE><TR><TD>a</TD><TD>1</TD></TR></TABLE>',
    ])
    def test_xhtml_and_html_exports_with_an_xml_declaration_stay_html_without_leaking_a_warning(self, html):
        data = html.encode()

        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            result = convert(data, None)

        assert result.format is DocumentFormat.HTML
        assert result.text == "| a | 1 |\n| --- | --- |"
        assert [warning.category.__name__ for warning in caught] == []


class TestPagesWithAnXmlDeclaration:
    """A page that starts with an XML declaration makes bs4 warn at the place that called the parser, and the filter that
    keeps the warning from the caller names the modules that call it. A saved page (MHTML) is parsed in more places than a
    plain one: to see which frames were saved, and how much visible text a part holds."""

    _PAGE = ('<?xml version="1.0" encoding="utf-8"?>\n<html xmlns="http://www.w3.org/1999/xhtml"><head><title>t</title></head>'
             '<body>{body}<iframe src="cid:frame1"></iframe></body></html>')

    @classmethod
    def _saved_page(cls, body: str) -> bytes:
        frame = cls._PAGE.format(body="<p>frame text</p>")
        return ('MIME-Version: 1.0\r\nContent-Type: multipart/related; boundary=b; type="text/html"\r\n\r\n'
                "--b\r\nContent-Type: text/html; charset=utf-8\r\nContent-Location: http://example.com/\r\n\r\n"
                f"{cls._PAGE.format(body=body)}\r\n"
                f"--b\r\nContent-Type: text/html; charset=utf-8\r\nContent-ID: <frame1>\r\n\r\n{frame}\r\n--b--\r\n").encode()

    @pytest.mark.parametrize("paragraphs", [1, 3000], ids=["short", "long"])
    def test_saved_page_is_read_without_leaking_a_warning(self, paragraphs):
        data = self._saved_page("<p>hello page</p>" * paragraphs)

        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            result = convert(data, "a.mht")

        assert result.format is DocumentFormat.HTML
        assert result.text.startswith("# t\n\nhello page")
        assert [warning.category.__name__ for warning in caught] == []


_ARIA_GRID = """<html><body><h2>주문 목록</h2>
<div role="grid" class="ag-root">
<div role="row" class="ag-header-row"><div role="columnheader">주문번호</div><div role="columnheader">고객</div>
<div role="columnheader">금액</div><div role="columnheader">상태</div></div>
<div role="row"><div role="gridcell">A-1001</div><div role="gridcell"></div><div role="gridcell">15,000</div>
<div role="gridcell">배송중</div></div>
<div role="row"><div role="gridcell">A-1002</div><div role="gridcell"><span>김철수</span></div><div role="gridcell">230,000</div>
<div role="gridcell">취소</div></div>
</div></body></html>"""
_ORDER_TABLE = ("| 주문번호 | 고객 | 금액 | 상태 |\n| --- | --- | --- | --- |\n| A-1001 | | 15,000 | 배송중 |\n"
                "| A-1002 | 김철수 | 230,000 | 취소 |")


class TestAriaGridTables:
    """A div table built with ARIA roles (`role=grid|table|treegrid` > `row` > `cell|gridcell|columnheader|rowheader`) and no
    `<table>` (AG Grid, the list screens of in-house systems) was scattered into a paragraph per cell, and an empty cell shifted
    the columns. It is rendered as a grid, like a real table."""

    def test_div_grid_is_a_table_and_an_empty_cell_keeps_its_column(self):
        result = convert(_ARIA_GRID.encode(), "a.html")

        assert result.text == "## 주문 목록\n\n" + _ORDER_TABLE

    def test_role_table_with_row_groups_and_row_headers(self):
        html = ('<div role="table"><div role="rowgroup"><div role="row"><span role="columnheader">이름</span>'
                '<span role="columnheader">점수</span></div></div><div role="rowgroup"><div role="row">'
                '<span role="rowheader">홍길동</span><span role="cell">90</span></div><div role="row">'
                '<span role="rowheader">김철수</span><span role="cell">80</span></div></div></div>')

        result = convert(html.encode(), "a.html")

        assert result.text == "| 이름 | 점수 |\n| --- | --- |\n| 홍길동 | 90 |\n| 김철수 | 80 |"

    def test_column_index_places_cells_of_a_row_with_missing_cells(self):
        html = ('<div role="grid"><div role="row"><div role="columnheader" aria-colindex="1">일자</div>'
                '<div role="columnheader" aria-colindex="2">입금</div><div role="columnheader" aria-colindex="3">출금</div></div>'
                '<div role="row"><div role="gridcell" aria-colindex="1">03-01</div>'
                '<div role="gridcell" aria-colindex="3">5,000</div></div></div>')

        result = convert(html.encode(), "a.html")

        assert result.text == "| 일자 | 입금 | 출금 |\n| --- | --- | --- |\n| 03-01 | | 5,000 |"

    def test_grid_role_without_rows_is_read_as_before(self):
        html = '<div role="grid"><p>목록이 비었습니다.</p></div><table role="grid"><tr><td>가</td><td>1</td></tr></table>'

        result = convert(html.encode(), "a.html")

        assert result.text == "목록이 비었습니다.\n\n| 가 | 1 |\n| --- | --- |"


_CONTRACT = """<html><body><h3>계약 개요</h3>
<table border=1>
<tr><th>계약명</th><td>2024 서버 유지보수</td><th>계약번호</th><td>C-2024-031</td></tr>
<tr><th>계약금액</th><td>13,200,000원</td><th>계약기간</th><td>2024.04.01~2025.03.31</td></tr>
<tr><th>발주처</th><td>대한물산</td><th>담당자</th><td>김부장</td></tr>
</table>
<table border=1>
<tr><th>계약명</th><td>2024 서버 유지보수</td></tr>
<tr><th>계약금액</th><td>13,200,000원</td></tr>
</table></body></html>"""


class TestNameValueTablesWithRowHeaders:
    """In a name | value table whose every row has the shape `th, td, th, td` (the name cells are th), the values of the first row
    became the header (an LLM reads '계약명' as a column name). It is rendered as a table with no header (an empty header row). A
    table whose first row is a column header ('역할 | 이름 | 연락처', only the first cell th) is unchanged."""

    def test_name_value_rows_are_all_data_rows(self):
        result = convert(_CONTRACT.encode(), "a.html")

        assert ("| --- | --- | --- | --- |\n| 계약명 | 2024 서버 유지보수 | 계약번호 | C-2024-031 |\n"
                "| 계약금액 | 13,200,000원 | 계약기간 | 2024.04.01~2025.03.31 |") in result.text
        assert "| --- | --- |\n| 계약명 | 2024 서버 유지보수 |\n| 계약금액 | 13,200,000원 |" in result.text

    def test_name_value_form_with_a_wide_value_has_no_header_cells(self):
        html = ("<table><tr><th>성명</th><td>홍길동</td><th>직급</th><td>과장</td></tr>"
                "<tr><th>부서</th><td>재무팀</td><th>입사일</th><td>2019-03-02</td></tr>"
                "<tr><th>연락처</th><td colspan=3>010-1234-5678</td></tr></table>")

        result = convert(html.encode(), "a.html")

        assert result.text == ("<table>\n<tr><td>성명</td><td>홍길동</td><td>직급</td><td>과장</td></tr>\n"
                               "<tr><td>부서</td><td>재무팀</td><td>입사일</td><td>2019-03-02</td></tr>\n"
                               '<tr><td>연락처</td><td colspan="3">010-1234-5678</td></tr>\n</table>')

    @pytest.mark.parametrize("html", [
        "<table><tr><th>역할</th><td>이름</td><td>연락처</td></tr><tr><th>배포 책임</th><td>홍길동</td><td>010</td></tr></table>",
        "<table><tr><th>구분</th><th>값</th></tr><tr><th>가</th><td>1</td></tr><tr><th>나</th><td>2</td></tr></table>",
        "<table><tr><td>계약명</td><td>서버</td></tr><tr><th>금액</th><td>1,000</td></tr></table>",
    ])
    def test_tables_whose_first_row_can_be_a_header_keep_it(self, html):
        result = convert(html.encode(), "a.html")

        assert "| --- |" in result.text and not result.text.startswith("|  |")

    @pytest.mark.parametrize("spacer", ["<tr></tr>", "<tr> </tr>"])
    @pytest.mark.parametrize("position", [0, 1, 3])
    def test_empty_row_does_not_cancel_the_pairs(self, spacer, position):
        rows = ["<tr><th>계약명</th><td>2024 서버 유지보수</td></tr>", "<tr><th>계약금액</th><td>1,000,000원</td></tr>",
                "<tr><th>기간</th><td>12개월</td></tr>"]
        rows.insert(position, spacer)

        result = convert(f"<table>{''.join(rows)}</table>".encode(), "a.html")

        assert result.text == "| | |\n| --- | --- |\n| 계약명 | 2024 서버 유지보수 |\n| 계약금액 | 1,000,000원 |\n| 기간 | 12개월 |"

    def test_table_of_empty_rows_only_is_not_a_pair_table(self):
        table = BeautifulSoup("<table><tr></tr><tr></tr><tr><td>x</td></tr></table>", "lxml").table

        assert not _names_values_in_pairs(_table_rows(table))


class TestConfluenceTaskList:
    """Whether each item of a Confluence checklist (`<ul class="inline-task-list"><li class="checked">`) is done was lost. They get
    the same symbols as form check boxes."""

    def test_checked_and_open_tasks_are_marked(self):
        html = ('<ul class="inline-task-list"><li class="checked">스테이징 검증</li><li>DB 백업</li>'
                '<li class="checked">릴리스 노트 작성</li></ul><ul><li class="checked">보통 목록</li></ul>')

        result = convert(html.encode(), "a.html")

        assert result.text == "- ☒ 스테이징 검증\n- ☐ DB 백업\n- ☒ 릴리스 노트 작성\n\n- 보통 목록"


_WORD_HTML_LIST = """<html><head><meta http-equiv=Content-Type content="text/html; charset=utf-8"></head>
<body><div class=WordSection1>
<p class=MsoListParagraph style='mso-list:l0 level1 lfo1'><![if !supportLists]><span style='font-family:Wingdings'>§<span
style='font:7.0pt "Times New Roman"'>&nbsp; </span></span><![endif]>1단계: 현황 조사</p>
<p class=MsoListParagraph style='mso-list:l0 level2 lfo1'><![if !supportLists]><span style='font-family:Wingdings;mso-fareast-font-family:Wingdings'>Ø<span
style='font:7.0pt "Times New Roman"'>&nbsp; </span></span><![endif]>세부: 설문</p>
<p class=MsoListParagraph style='mso-list:l1 level1 lfo2'><![if !supportLists]><span style='font-family:Symbol'>·<span>&nbsp;&nbsp;</span></span><![endif]>항목</p>
<p class=MsoNormal><span style='font-family:Wingdings'>þ</span> 동의 <span style='font-family:Wingdings'>¨</span> 미동의</p>
<p class=MsoNormal><span style='font-family:"Wingdings 2"'>R</span> 확인함</p>
<p class=MsoNormal><font face="Wingdings">x</font> 옛 메일 체크 <span style="font-family: Symbol">a</span>=0.5</p>
</div></body></html>"""


class TestSymbolFontsInHtml:
    """An .htm saved by Word and Outlook HTML mail write bullets and check boxes drawn with a symbol font (Wingdings, Wingdings 2,
    Symbol) as the character at that code in the font (`§`, `Ø`, `þ`, `¨`, `R`). The font was not looked at, so checked and
    unchecked items came out as `þ` and `¨`. They are converted with the same per-font table as DOCX and PPTX
    (`_symbols.SYMBOL_GLYPHS`)."""

    def test_symbol_font_characters_become_the_symbols_they_show(self):
        data = _WORD_HTML_LIST.encode()

        result = convert(data, "a.htm")

        # the bullet symbols (▪, ➢, •) of list paragraphs are replaced by the `-` of the nested list
        # (test_core_word_lists_cell_blocks_and_mail_lines.py)
        assert result.text == ("- 1단계: 현황 조사\n  - 세부: 설문\n- 항목\n\n☑ 동의 □ 미동의\n\n☑ 확인함\n\n"
                               "☒ 옛 메일 체크 α=0.5")

    def test_text_in_an_ordinary_font_inside_a_symbol_font_span_is_kept(self):
        data = ("<p><span style='font-family:Wingdings'>þ<span style='font-family:\"맑은 고딕\"'> 동의 þ</span></span>"
                "<span style='font-family:Symbol'> 가 </span></p>").encode()

        result = convert(data, "a.html")

        assert result.text == "☑ 동의 þ 가"

    @pytest.mark.timing
    def test_symbol_font_in_the_font_shorthand_and_deep_nesting(self):
        import time

        data = ("<p><span style='font: 10pt Wingdings'>þ</span> 확인</p>" + "<font face='Wingdings'>þ" * 3000).encode()
        started = time.perf_counter()

        result = convert(data, "a.html")

        assert time.perf_counter() - started < 5.0
        assert result.text.startswith("☑ 확인")
        assert "þ" not in result.text


_SHAPE_WARNING = ("This page is too large or too deeply nested to read with the HTML5 parser, and the one bundled with lxml "
                  "on this platform was used instead, so content of malformed or multi-part HTML and mail (text after the "
                  "end of the page, further mail parts) may be missing.")


@pytest.mark.skipif(_html_base.TREE_BUILDER != "html5lib", reason="only where html5lib builds the tree is there a shape to fall back from")
class TestLargePagesKeepTheOlderParser:
    """html5lib reads a page like a browser but is Python: the time it spends on the text an unclosed raw-text element
    swallows grows with the square of that text (1.12 MB took 36.8 s, against 0.14 s for libxml2). Past
    `_HTML5LIB_MAX_CHARS` the page goes to the older parser, which is what this platform did before html5lib was used at
    all, and the result says so instead of losing content silently."""

    def _page(self, chars: int) -> bytes:
        filler = "<p>재고 현황</p>" * (chars // 16)
        return f"<html><body><textarea name=memo/>{filler}</body></html>".encode()

    def test_a_page_over_the_limit_is_read_by_the_older_parser_and_says_so(self):
        data = self._page(_html_base._HTML5LIB_MAX_CHARS * 2)

        result = convert(data, "a.html")

        assert len(data) > _html_base._HTML5LIB_MAX_CHARS
        assert [warning for warning in result.warnings if "to read with the HTML5 parser" in warning] == [_SHAPE_WARNING]
        assert "재고 현황" in result.text

    def test_a_page_under_the_limit_is_read_whole_without_a_warning(self):
        result = convert(self._page(1_000), "a.html")

        assert result.warnings == []
        assert "재고 현황" in result.text

    def test_a_mail_with_a_large_attachment_reads_its_body_with_the_html5_parser(self):
        """The limit is about the HTML that is parsed, not the file it came in. Decided from the file, an ordinary mail with
        a 400 KB attachment had a body of a few hundred bytes read by the older parser: the text after its `</html>` was
        lost — the very content html5lib is used for — and the warning blamed the size of a tiny page."""
        message = EmailMessage()
        message["Subject"] = "분기 실적"
        message["From"] = "a@example.com"
        message["To"] = "b@example.com"
        message.set_content("plain body")
        message.add_alternative("<html><body><p>본문입니다</p></body></html>\n<p>페이지 끝 뒤의 문단</p>", subtype="html")
        message.add_attachment(bytes(range(256)) * 1600, maintype="application", subtype="octet-stream",
                               filename="data.bin")
        data = message.as_bytes()

        result = convert(data, "mail.eml")

        assert len(data) > _html_base._HTML5LIB_MAX_CHARS, "the file must be over the limit for this to test anything"
        assert "본문입니다" in result.text
        assert "페이지 끝 뒤의 문단" in result.text
        assert _SHAPE_WARNING not in result.warnings

    def test_the_limit_counts_characters_not_bytes(self):
        """html5lib's time grows with the characters it reads. Counted in bytes, a Korean page — three bytes a character in
        UTF-8 — went to the older parser at a third of the size of an English one."""
        filler = "<p>재고 현황 보고</p>" * (_html_base._HTML5LIB_MAX_CHARS // 20)   # 15 characters, 27 bytes each
        data = f"<html><body>{filler}</body></html>\n<p>페이지 끝 뒤의 문단</p>".encode()

        result = convert(data, "a.html")

        assert len(data) > _html_base._HTML5LIB_MAX_CHARS > len(data.decode())
        assert _SHAPE_WARNING not in result.warnings
        assert "페이지 끝 뒤의 문단" in result.text

    @pytest.mark.timing
    def test_a_page_over_the_limit_does_not_take_the_quadratic_path(self):
        """The point of the limit: the same page took 36 s through html5lib and a third of a second through the older parser."""
        started = time.perf_counter()

        convert(self._page(_html_base._HTML5LIB_MAX_CHARS * 4), "a.html")

        assert time.perf_counter() - started < 10


@pytest.mark.skipif(_html_base.TREE_BUILDER != "html5lib", reason="only where html5lib builds the tree is there a shape to fall back from")
class TestDeeplyNestedPagesKeepTheOlderParser:
    """html5lib walks the open elements for every tag, so its time grows with the square of the nesting: 8,000 nested
    `<div>` (39 KB) took 6.2 s against libxml2's 0.05 s, closed or not. Size does not catch that, so the markup is read once
    for its depth before a builder is chosen."""

    def test_a_deeply_nested_page_is_read_by_the_older_parser_and_says_so(self):
        for closing in ("", "</div>" * (_html_base._HTML5LIB_MAX_DEPTH + 10)):
            data = f"<html><body>{'<div>' * (_html_base._HTML5LIB_MAX_DEPTH + 10)}깊은 본문{closing}</body></html>".encode()

            result = convert(data, "a.html")

            assert len(data) < _html_base._HTML5LIB_MAX_CHARS, "the size limit must not be what caught this"
            assert [warning for warning in result.warnings if "to read with the HTML5 parser" in warning] == [_SHAPE_WARNING]
            assert "깊은 본문" in result.text

    def test_a_page_of_unclosed_paragraphs_is_not_taken_for_a_deep_one(self):
        """`<p>` and its kind are left open as a matter of course and HTML closes them, so they must not count as nesting —
        malformed markup like this is what the HTML5 parser is here for."""
        data = ("<html><body>" + "<p>문단" * (_html_base._HTML5LIB_MAX_DEPTH + 10) + "</body></html>").encode()

        result = convert(data, "a.html")

        assert result.warnings == []
        assert "문단" in result.text

    @pytest.mark.timing
    def test_the_depth_is_read_quickly(self):
        """The check is one pass that stops at the limit: it must cost a fraction of a parse, not another one."""
        markup = "<html><body>" + "<div><span>x</span></div>" * 20_000 + "</body></html>"
        started = time.perf_counter()

        _html_base.builder_for(markup)

        assert time.perf_counter() - started < 1.0


class TestOlderHtmlParser:
    """Where lxml bundles libxml2 2.11 (its Windows wheels) html5lib builds the tree instead. An install that has neither —
    an old lxml and no html5lib — still loses text after `</html>` and the further HTML parts of a mail, and says so."""

    def test_an_install_without_any_html5_parser_is_reported_once(self, monkeypatch):
        monkeypatch.setattr("opendockit.extractors.html.READS_LIKE_A_BROWSER", False)

        result = convert("<html><body><p>본문</p></body></html>".encode(), "a.html")

        assert [warning for warning in result.warnings if "libxml2 2.14" in warning] == [
            "The installed lxml bundles an HTML parser older than libxml2 2.14 (as its Windows builds do) and html5lib is "
            "not installed, so content of malformed or multi-part HTML and mail (text after the end of the page, further "
            "mail parts) may be missing."]

    def test_an_html5_parser_adds_no_warning(self, monkeypatch):
        monkeypatch.setattr("opendockit.extractors.html.READS_LIKE_A_BROWSER", True)

        assert convert("<html><body><p>본문</p></body></html>".encode(), "a.html").warnings == []

