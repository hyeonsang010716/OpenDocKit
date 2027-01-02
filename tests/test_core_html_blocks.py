"""HTML blocks: an aside inside the main content, blank lines inside a quote block, Notion to-do lists, a name | value table with a
full-width row in it."""


import pytest

from opendockit import convert
from tests.timing import allowed, fastest


class TestAnEmbedHasNoContent:
    """`<embed>` has no end tag, but the parser put what follows it inside it, and both were removed: a page with a Flash
    banner near its top came out as 'No text was extracted'. 8 of 2,300 saved pages lost text so."""

    @pytest.mark.parametrize(("html", "expected"), [
        ('<body><p>before</p><embed src="a.swf"><p>after one</p><div>after two</div></body>', "before\n\nafter one\n\nafter two"),
        ('<body><div><embed src="a.mp3" hidden="true"><h1>Title</h1><p>Text.</p></div><p>End.</p></body>', "# Title\n\nText.\n\nEnd."),
        ('<body><embed src="a.swf"><embed src="b.swf"><p>after both</p></body>', "after both"),
        ('<body><p>one <embed src="a.swf">two</p></body>', "one two"),
        ('<body><embed src="a.swf"><script>var x = 1;</script><p>text</p></body>', "text"),
    ])
    def test_what_follows_it_is_read(self, html, expected):
        assert convert(html.encode(), "a.html").text == expected


class TestMenuHoldingThePage:
    """A `<nav>` or `<aside>` left open holds the rest of the page, which was removed with it as a menu. 7 of 2,300 saved pages
    came out as their site name and footer."""

    _ARTICLE = "<h1>Harbour reopens</h1><p>The harbour reopened on Monday after two years of work.</p><p>Ships may enter again.</p>"

    @pytest.mark.parametrize("html", [
        "<body><aside><div>Menu</div><main>{}</main></aside></body>",
        '<body><nav><ul><li><a href="/">Home</a></li></ul><div role="main">{}</div></nav></body>',
        '<body><nav><ul><li><a href="/">Home</a></li></ul><div>{}</div></body>',   # no main: nearly all of the text
        '<body><p>Site</p><aside><a href="/a">A long list of links to other stories</a>{}</body>',
    ])
    def test_the_page_inside_it_is_read(self, html):
        text = convert(html.replace("{}", self._ARTICLE).encode(), "a.html").text

        assert "# Harbour reopens\n\nThe harbour reopened on Monday after two years of work.\n\nShips may enter again." in text

    @pytest.mark.parametrize("menu", [
        "<nav><h1>Navigation</h1><ul><li>Home</li><li>News</li></ul></nav>",
        "<nav>Home</nav><aside><h1>About us</h1><p>We have written about ships and harbours since 1980.</p></aside>",
        "<nav>Home</nav><aside><article><h2>Read next</h2><p>Another story.</p></article></aside>",
        "<nav><main></main>Home News</nav>",
        "<nav><ul><li>Home</li></ul><main hidden>loading</main></nav>",
        "<nav>Menu<noscript><main>template</main></noscript></nav>",
        '<nav>Menu<button role="main">Open</button></nav>',
    ])
    def test_a_menu_with_a_title_is_still_a_menu(self, menu):
        html = f"<body>{menu}<div>{self._ARTICLE}</div></body>"

        assert convert(html.encode(), "a.html").text == convert(f"<body><div>{self._ARTICLE}</div></body>".encode(), "a.html").text

    @pytest.mark.parametrize("menu", [
        '<nav><ul role="main"><li>Home</li><li>News</li></ul></nav>',
        '<nav>Home</nav><aside><div role="main"><p>We use cookies.</p></div></aside>',
        "<nav>Home</nav><aside><h1>About us</h1><p>We write about ships and harbours.</p></aside>",
    ])
    def test_a_menu_beside_the_main_content_is_still_a_menu(self, menu):
        """Index pages write each story as one link, so the few words of the menu are nearly all of the text outside links."""
        stories = '<main><a href="/1"><h2>Harbour reopens</h2><p>Ships may enter.</p></a></main>'

        assert convert(f"<body>{menu}{stories}</body>".encode(), "a.html").text == convert(
            f"<body>{stories}</body>".encode(), "a.html").text

    def test_a_main_inside_a_menu_inside_a_main_is_read(self):
        html = '<div role="main"><nav><ul><li>Home</li></ul><main><p>The notice.</p></main></nav></div>'

        assert convert(html.encode(), "a.html").text.endswith("The notice.")

    @pytest.mark.timing
    def test_many_menus_inside_each_other_take_linear_time(self):
        def page(count: int) -> bytes:
            return ("<body>" + "<aside><h1>t</h1><main>" * count + "<p>Text.</p>").encode()

        small, large = page(500), page(4_000)

        assert fastest(lambda: convert(large, "a.html")) < 8 * 3 * fastest(lambda: convert(small, "a.html"))


class TestSkipLinks:
    """'Skip to main content' stood first in the text of 208 of 2,300 saved pages. A browser shows it only to a keyboard user."""

    @pytest.mark.parametrize("link", [
        '<a class="skip-link screen-reader-text" href="#content">Skip to content</a>',
        '<a class="skipLink" href="#content">Zum Inhalt</a>',
        '<div id="skipNavi"><a href="#container">본문 바로가기</a> <a href="#gnb">주메뉴 바로가기</a></div>',
        '<ul class="skip"><li><a href="#menu">Aller au menu</a></li><li><a href="#main">Aller au contenu</a></li></ul>',
    ])
    def test_are_left_out(self, link):
        assert convert(f"<body>{link}<h1>Title</h1><p>Text.</p></body>".encode(), "a.html").text == "# Title\n\nText."

    @pytest.mark.parametrize("link", [
        '<p><a class="skipper" href="#crew">The skipper</a></p>',
        '<p><a class="toc" href="#one">One</a></p>',
        '<p><a class="skip" href="/next">Skip this part</a></p>',
        '<div class="skip-wrapper"><p>Read <a href="#two">part two</a> and <a href="/shop">buy</a>.</p></div>',
        f'<div class="skip"><p>{"A long text. " * 20}<a href="#two">part two</a></p></div>',
        '<p id="skip-to-q5">If no, go to <a href="#q5">question 5</a>.</p>',
        '<p class="skip-lazy">See <a href="#t1">Table 1</a> for the numbers.</p>',
        '<section id="skip-tests"><h2>Marks</h2><p>Use <a href="#marks">marks</a> for this.</p></section>',
    ])
    def test_other_links_stay(self, link):
        assert convert(f"<body>{link}</body>".encode(), "a.html").text == convert(
            f"<body>{link}</body>".replace("skip", "x").encode(), "a.html").text.replace("xper", "skipper")

    @pytest.mark.parametrize(("html", "expected"), [
        ('<h2 id="skip-connections"><a href="#skip-connections">Skip connections</a></h2><p>Text</p>', "## Skip connections\n\nText"),
        ('<h2><a id="skip-links" href="#skip-links">Skip links</a></h2><p>Text</p>', "## Skip links\n\nText"),
        ('<h3 class="skip"><a href="#toc">Skip</a></h3><p>Text</p>', "### Skip\n\nText"),
        ('<p id="skip"><a href="#skip">skip(n)</a></p><p>Text</p>', "skip(n)\n\nText"),
    ])
    def test_the_title_of_a_section_about_skipping_stays(self, html, expected):
        """A documentation page gives a section an id made of its title, and the title links to it."""
        assert convert(html.encode(), "a.html").text == expected

    @pytest.mark.timing
    @pytest.mark.parametrize("html", ['<div class="skip"><a href="#x">a</a>' * 8_000,
                                      f'<div class="{"x " * 100_000}">' + '<a href="#x">a</a> ' * 8_000])
    def test_blocks_so_named_inside_each_other_are_read_in_linear_time(self, html):
        data = f"<body><p>Skip</p>{html}</body>".encode()

        assert fastest(lambda: convert(data, "a.html")) < allowed(3)


class TestItemsWithNothingToWrite:
    """An item that holds an icon or nothing was written as a lone `-`: 2,800 lines on 527 of 2,300 saved pages."""

    def test_are_left_out(self):
        html = '<ul><li>one</li><li></li><li><a href="/f"><i class="icon"></i></a></li><li>two<ul><li> </li></ul></li></ul><p>after</p>'

        assert convert(html.encode(), "a.html").text == "- one\n- two\n\nafter"

    @pytest.mark.parametrize(("html", "expected"), [
        ("<ol><li>one</li><li></li><li>three</li></ol>", "1. one\n2.\n3. three"),   # the number counts
        ("<ul><li><ul><li>inner</li></ul></li></ul>", "-\n  - inner"),
    ])
    def test_a_number_and_a_nested_list_stay(self, html, expected):
        assert convert(html.encode(), "a.html").text == expected


class TestAsideInsideTheMainContent:
    """`<aside>` was taken for a site menu or advertisement and removed whole, so warning and note boxes inside the main content
    (article, main) vanished without a warning. An aside inside the main content is kept; an aside outside it (a side menu) is
    removed as before."""

    def test_warning_and_note_inside_an_article_are_kept(self):
        html = ('<html><body><nav>메뉴</nav><aside class="sidebar">사이드 메뉴</aside><main><article><h1>API 가이드</h1>'
                '<p>요청 한도는 분당 60회입니다.</p><aside class="warning"><strong>경고:</strong> API 키를 넣지 마세요.</aside>'
                '<aside class="note">참고: v1 은 종료됩니다.</aside><p>다음 단계로 진행합니다.</p></article></main></body></html>')

        result = convert(html.encode(), "a.html")

        assert result.text == ("# API 가이드\n\n요청 한도는 분당 60회입니다.\n\n**경고:** API 키를 넣지 마세요.\n\n참고: v1 은 종료됩니다.\n\n"
                               "다음 단계로 진행합니다.")

    def test_aside_inside_main_without_an_article_is_kept(self):
        html = "<main><p>본문</p><aside>참고 상자</aside></main>"

        result = convert(html.encode(), "a.html")

        assert result.text == "본문\n\n참고 상자"

    @pytest.mark.parametrize("role", ["main", "article", "region main"])
    def test_aside_inside_a_role_main_element_is_kept(self, role):
        """Sphinx themes, docs.python.org and Read the Docs mark the body `<div role="main">` and write footnotes and topics as
        `<aside>`. They were removed as side menus."""
        html = (f'<body><nav>메뉴</nav><aside class="menu"><p>사이드 메뉴</p></aside><div class="body" role="{role}"><h1>설정</h1>'
                '<p>기본 제한 시간은 30초입니다.</p><aside class="topic"><p>요약: 연결 전에 설정합니다.</p></aside>'
                '<aside class="footnote" role="doc-footnote"><p>이전 버전은 10초였습니다.</p></aside></div></body>')

        result = convert(html.encode(), "a.html")

        assert result.text == "# 설정\n\n기본 제한 시간은 30초입니다.\n\n요약: 연결 전에 설정합니다.\n\n이전 버전은 10초였습니다."

    def test_aria_hidden_wrapper_of_a_role_main_element_is_kept(self):
        """An aria-hidden element holding the main content is not removed, as for `<main>` (`_content_holders`)."""
        html = ('<body><div class="page"><div aria-hidden="true"><div role="main"><p>본문 첫 문단입니다.</p></div></div>'
                '<div aria-hidden="true"><p>팝업</p></div><p>바닥글 안내 문구입니다. 문의는 고객센터로 해 주세요.</p></div></body>')

        assert convert(html.encode(), "a.html").text == "본문 첫 문단입니다.\n\n바닥글 안내 문구입니다. 문의는 고객센터로 해 주세요."

    def test_sidebar_aside_outside_the_main_content_is_still_dropped(self):
        html = "<body><nav>메뉴</nav><div class=wrap><aside><ul><li>메뉴 1</li><li>메뉴 2</li></ul></aside><div><p>본문</p></div></div></body>"

        result = convert(html.encode(), "a.html")

        assert result.text == "본문"


class TestAsideOfADocument:
    """A contract, a hotel confirmation or a certificate written as HTML has no menu and leads nowhere. What stands in its `<aside>`
    is a column of the document: the guest's name and address, the scope of a certificate. They were removed without a word."""

    _GUEST = "<aside class='sidebar'><h2>Helena Wexford</h2><p>16 Belgrave Mews West, London</p>{}</aside>"
    _BODY = "<main><h1>Confirmation</h1><p>Two nights from 14 May.</p></main>"

    def _text(self, guest: str = "", around: str = "") -> str:
        return convert(f"<body>{self._GUEST.format(guest)}{self._BODY}{around}</body>".encode(), "a.html").text

    def test_it_is_read_where_it_stands(self):
        assert self._text() == ("## Helena Wexford\n\n16 Belgrave Mews West, London\n\n# Confirmation\n\nTwo nights from 14 May.")

    @pytest.mark.parametrize("place", ["#terms", "mailto:desk@hotel.example", "tel:+44201234", " JavaScript:print()"])
    def test_links_that_stay_on_the_page_are_not_counted(self, place):
        assert "Belgrave" in self._text(around=f'<p><a href="{place}">Terms</a> and <a>more</a></p>' * 8)

    def test_a_few_links_to_sources_are_no_site(self):
        assert "Belgrave" in self._text(around='<p><a href="https://hotel.example/">the hotel</a></p>' * 5)

    def test_a_page_with_many_links_is_one_of_a_site(self):
        assert "Belgrave" not in self._text(around='<p><a href="/next">Another hotel</a></p>' * 6)

    def test_a_page_with_a_menu_is_one_of_a_site(self):
        assert "Belgrave" not in self._text(around="<nav>Home</nav>")
        assert "Belgrave" not in self._text(around="<div role='navigation'>Home</div>")

    def test_a_column_of_addresses_is_no_list_of_contents(self):
        desk = "<aside><h2>Contact</h2><a href='mailto:desk@hotel.example'>desk@hotel.example</a> <a href='tel:+4420'>+44 20</a></aside>"

        assert "desk@hotel.example" in convert(f"<body>{desk}{self._BODY}</body>".encode(), "a.html").text

    def test_the_contents_of_the_document_are_left_out(self):
        """An aside of nothing but links leads through the document; its words are those of the titles."""
        contents = "<aside><!-- toc --><h2>Contents</h2><ul><li><a href='#a'>Scope</a></li><li><a href='#b'>Term</a></li></ul></aside>"

        assert convert(f"<body>{contents}{self._BODY}</body>".encode(), "a.html").text == "# Confirmation\n\nTwo nights from 14 May."

    def test_one_inside_another_is_read_once(self):
        assert self._text("<aside>Gold member</aside>").count("Gold member") == 1


class TestBlankLinesInsideAQuote:
    """Every blank line at a block boundary inside a quote block turned into a `>`, so 3 to 8 empty `>` lines appeared between the
    `<div><br></div>` paragraphs of a Gmail reply (1.6 times the characters of the quoted body). Between paragraphs there is one
    empty `>` line."""

    def test_paragraphs_in_a_quote_are_separated_by_one_empty_quote_line(self):
        html = "<blockquote><div>a</div><div>b</div><div><br></div><div>c</div></blockquote>"

        result = convert(html.encode(), "a.html")

        assert result.text == "> a\n>\n> b\n>\n> c"

    def test_nested_quote_keeps_its_markers(self):
        html = "<blockquote><p>바깥</p><blockquote><div>안 1</div><div><br></div><div>안 2</div></blockquote><p>다시 바깥</p></blockquote>"

        result = convert(html.encode(), "a.html")

        assert result.text == "> 바깥\n>\n> > 안 1\n> >\n> > 안 2\n>\n> 다시 바깥"

    def test_blank_lines_inside_a_code_block_in_a_quote_are_kept(self):
        html = "<blockquote><pre>def a():\n    pass\n\n\ndef b():\n    pass</pre></blockquote>"

        result = convert(html.encode(), "a.html")

        assert "pass\n>\n>\n> def b():" in result.text


class TestNotionToDoList:
    """Whether each item of a to-do list in a Notion export (`ul.to-do-list` > `div.checkbox-on` / `checkbox-off`) is done was lost.
    They get the same symbols as a Confluence checklist."""

    def test_done_and_open_items_are_marked(self):
        html = ('<ul class="to-do-list"><li><div class="checkbox checkbox-on"></div> <span class="to-do-children-checked">자료 송부'
                '</span></li><li><div class="checkbox checkbox-off"></div> <span class="to-do-children-unchecked">계약서 검토</span>'
                '</li></ul><ul><li><div class="checkbox-on"></div>보통 목록</li></ul>')

        result = convert(html.encode(), "a.html")

        assert result.text == "- ☒ 자료 송부\n- ☐ 계약서 검토\n\n- 보통 목록"


class TestNameValueTableWithAFullWidthRow:
    """When an approval-request table whose name cells are th had a row with a full-width body cell (`td colspan=4`) in it, the
    `th, td` pair test broke and the values of the first row became the header (th). A row with a single cell is skipped by the
    test."""

    def test_first_row_stays_a_data_row(self):
        html = ("<table><tr><th>문서번호</th><td>경영-031</td><th>기안일자</th><td>2024-03-05</td></tr>"
                "<tr><th>기안부서</th><td>경영지원팀</td><th>기안자</th><td>홍길동</td></tr>"
                "<tr><th>제목</th><td colspan=3>노트북 구매의 건</td></tr>"
                "<tr><td colspan=4>1. 목적: 노후 장비 교체</td></tr></table>")

        result = convert(html.encode(), "a.html")

        assert result.text == ("<table>\n<tr><td>문서번호</td><td>경영-031</td><td>기안일자</td><td>2024-03-05</td></tr>\n"
                               "<tr><td>기안부서</td><td>경영지원팀</td><td>기안자</td><td>홍길동</td></tr>\n"
                               '<tr><td>제목</td><td colspan="3">노트북 구매의 건</td></tr>\n'
                               '<tr><td colspan="4">1. 목적: 노후 장비 교체</td></tr>\n</table>')

    def test_one_pair_row_with_a_full_width_row_keeps_its_header(self):
        html = "<table><tr><th>구분</th><td>값</td></tr><tr><td colspan=2>설명</td></tr></table>"

        result = convert(html.encode(), "a.html")

        assert result.text.startswith("<table>\n<tr><th>구분</th><th>값</th></tr>")
