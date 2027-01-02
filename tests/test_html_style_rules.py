"""The rules of a `<style>` element that hide elements by their class or id (`_html_css.hide_by_style_rules`).

Every document is built in memory.
"""

import pytest

from opendockit import convert
from opendockit.extractors import _html_css


_TEXT = "<p>The page says what it has to say in a line that is long enough.</p>"


def _page(css: str, body: str, head: str = "") -> bytes:
    return f"<html><head>{head}<style>{css}</style></head><body>{_TEXT}{body}</body></html>".encode()


def _text(css: str, body: str, head: str = "") -> str:
    return convert(_page(css, body, head), "a.html").text


_SEEN = "The page says what it has to say in a line that is long enough."


class TestHiddenByARule:
    @pytest.mark.parametrize(("css", "element"), [
        (".hidden { display: none }", '<a class="hidden" href="http://x.example/">link farm</a>'),
        (".hidden{display:none!important}", '<div class="note hidden">link farm</div>'),
        ("#notice { color: red; display: none; }", '<div id="notice">link farm</div>'),
        ("div.trap { display:none }", '<div class="trap">link farm</div>'),
        (".a.b { display: none }", '<p class="b c a">link farm</p>'),
        ("p#one.a { display: none }", '<p id="one" class="a">link farm</p>'),
        (".x, .hidden , .y { display: none }", '<p class="hidden">link farm</p>'),
        ("/* .hidden { display: block } */ .hidden { DISPLAY : NONE }", '<p class="hidden">link farm</p>'),
        ("@font-face { font-family: a; src: url(a) } .hidden { display: none }", '<p class="hidden">link farm</p>'),
        ("@media screen { .other { display: block } } .hidden { display: none }", '<p class="hidden">link farm</p>'),
        (".hidden { display: block; display: none }", '<p class="hidden">link farm</p>'),
    ])
    def test_element_is_removed(self, css, element):
        assert _text(css, element) == _SEEN

    def test_rule_of_a_style_element_in_the_body_counts(self):
        html = f"<html><body>{_TEXT}<p class='seo'>link farm</p><style>.seo{{display:none}}</style></body></html>"

        assert convert(html.encode(), "a.html").text == _SEEN

    def test_what_stands_inside_goes_with_it(self):
        body = '<div class="modal"><h2>Privacy</h2><p>statement</p><ul><li>one</li></ul></div><p>End</p>'

        assert _text(".modal { display: none }", body) == f"{_SEEN}\n\nEnd"

    def test_folded_answer_hidden_by_a_rule_is_kept_as_one_hidden_inline_is(self):
        body = '<h3>Question?</h3><div class="answer">The answer.</div>'

        assert _text(".answer { display: none }", body) == f"{_SEEN}\n\n### Question?\n\nThe answer."


class TestNotHidden:
    @pytest.mark.parametrize(("css", "element"), [
        # not one element by its class or id
        ("p { display: none }", "<p>kept text</p>"),
        (".js .panel { display: none }", '<div class="js"><p class="panel">kept text</p></div>'),
        (".panel:not(.open) { display: none }", '<p class="panel">kept text</p>'),
        (".panel[data-x] { display: none }", '<p class="panel" data-x="1">kept text</p>'),
        (".list > .item { display: none }", '<div class="list"><p class="item">kept text</p></div>'),
        ("* { display: none }", "<p>kept text</p>"),
        # inside a block that may not hold
        ("@media print { .panel { display: none } }", '<p class="panel">kept text</p>'),
        ("@media (max-width: 600px) { .panel { display: none } }", '<p class="panel">kept text</p>'),
        ("@supports (display: grid) { .panel { display: none } }", '<p class="panel">kept text</p>'),
        # another hiding, or none at all
        (".panel { visibility: hidden }", '<p class="panel">kept text</p>'),
        (".panel { display: nonesuch }", '<p class="panel">kept text</p>'),
        (".panel { display: none; display: block }", '<p class="panel">kept text</p>'),
        (".panel { display: block !important; display: none }", '<p class="panel">kept text</p>'),
        (".panel { -webkit-display: none }", '<p class="panel">kept text</p>'),
        # the element is another
        ("div.panel { display: none }", '<p class="panel">kept text</p>'),
        (".a.b { display: none }", '<p class="a">kept text</p>'),
        ("#one { display: none }", '<p id="two">kept text</p>'),
        (".Panel { display: none }", '<p class="panel">kept text</p>'),
    ])
    def test_element_stays(self, css, element):
        assert _text(css, element) == f"{_SEEN}\n\nkept text"

    @pytest.mark.parametrize("css", [
        ".tab { display: none } .tab.active { display: block }",
        ".tab { display: none } .tabs.open > .tab { display: block }",
        ".tab { display: none } .js .tab { display: block }",
        ".tab { display: none } .tab:target { display: block }",
        ".tab { display: none } p.tab { display: block }",
        ".tab { display: none } .tab { display: block }",
        ".tab { display: none } @media (min-width: 600px) { .tab { display: block } }",
        ".tab { display: none } p { display: block !important }",
        "#only { display: block } .tab { display: none }",
        # rules are not weighed against one another: one that names the element by a class could win
        ".tab { display: block } .tab { display: none }", ".w .active { display: block } div.tab.active { display: none }",
        "p:hover { display: block } .tab { display: none }", "p[title] { display: block } .tab { display: none }",
        ".tab { display: none !important } * { display: block !important }",
        ".tab { display: none !important } .wide .tab { display: flex !important }",
    ])
    def test_a_rule_that_could_show_it_again_keeps_it(self, css):
        assert _text(css, '<p id="only" class="tab active">kept text</p>') == f"{_SEEN}\n\nkept text"

    @pytest.mark.parametrize("css", [
        "p { display: block } .tab { display: none }", "body p { display: block } .tab { display: none }",
        "* { display: block } .tab { display: none }",
        ".other { display: block } .tab { display: none }",
        ".tab.open { display: block } .tab { display: none }",
        "div.tab { display: block !important } .tab { display: none }",
        ".tab { display: none !important } .wide .tab { display: flex }",
        "#another { display: block } .tab { display: none }",
    ])
    def test_a_rule_that_cannot_win_does_not_keep_it(self, css):
        assert _text(css, '<p id="only" class="tab">link farm</p>') == _SEEN

    def test_inline_display_wins_over_the_rule(self):
        assert _text(".tab { display: none }", '<p class="tab" style="display:block">kept text</p>') == f"{_SEEN}\n\nkept text"

    @pytest.mark.parametrize("classes", ["d-none d-md-block", "hidden md:flex", "veil reveal-md-inline",
                                         "hide show-for-large", "uk-hidden uk-visible@m", "d-none d-lg-inline-block",
                                         "hidden md:table-cell", "d-none d-md-table-cell", "hidden md:contents",
                                         "hidden md:list-item", "hidden md:flow-root", "hidden md:!block",
                                         "d-none d-xl-table-row-group"])
    def test_a_class_that_shows_it_in_a_style_sheet_not_read_keeps_it(self, classes):
        css = ".d-none, .hidden, .veil, .hide, .uk-hidden { display: none !important }"

        assert _text(css, f'<p class="{classes}">kept text</p>') == f"{_SEEN}\n\nkept text"

    @pytest.mark.parametrize("classes", ["hidden grid_6", "hidden blockquote", "hidden showcase", "hidden table",
                                         "hidden price-table-wide", "hidden " + "-table" * 40 + "1", "hidden d-md-" + "x" * 200 + "-block"])
    def test_a_class_that_only_looks_like_one_does_not(self, classes):
        assert _text(".hidden { display: none }", f'<p class="{classes}">link farm</p>') == _SEEN

    @pytest.mark.parametrize("name", ["ng-cloak", "v-cloak", "x-cloak"])
    def test_what_a_script_uncloaks_when_the_page_has_loaded_is_kept(self, name):
        assert _text(f".{name} {{ display: none !important }}", f'<p class="{name}">kept text</p>') == f"{_SEEN}\n\nkept text"

    def test_page_roots_are_not_hidden(self):
        html = ('<html class="no-js"><head><style>.no-js, .loading { display: none }</style></head>'
                f'<body class="loading">{_TEXT}</body></html>')

        assert convert(html.encode(), "a.html").text == _SEEN

    def test_element_holding_as_much_text_as_the_rest_of_the_page_is_kept(self):
        body = '<div class="app"><p>' + "The body waits for a script to show it. " * 5 + "</p></div>"

        assert "The body waits" in _text(".app { display: none }", body)

    @pytest.mark.parametrize("body", ['<div class="app"><h1>Title</h1></div>', '<div class="app"><main><p>Main</p></main></div>',
                                      '<article class="app"><p>Main</p></article>', '<div class="app" role="main"><p>Main</p></div>'])
    def test_element_holding_the_main_content_is_kept(self, body):
        text = _text(".app { display: none }", body + "<p>" + "More text of the page after it. " * 5 + "</p>")

        assert "Title" in text or "Main" in text

    def test_page_without_a_hiding_rule_is_read_as_before(self):
        assert _text("p { color: red }", '<p class="hidden">kept text</p>') == f"{_SEEN}\n\nkept text"


class TestStyleSheetsThatDoNotHold:
    """A style element for another medium, of another type, or for a page without scripts hides nothing on a screen."""

    @pytest.mark.parametrize("style", [
        '<style media="print">.n{display:none}</style>',
        '<style media="(max-width: 600px)">.n{display:none}</style>',
        '<style media="screen and (min-width: 900px)">.n{display:none}</style>',
        '<style type="text/template">.n{display:none}</style>',
        '<style type="text/less">.n{display:none}</style>',
        '<style type=" text/css ">.n{display:none}</style>',
        "<noscript><style>.n{display:none}</style></noscript>",
    ])
    def test_its_rule_does_not_hide(self, style):
        assert _text("", '<p class="n">kept text</p>', head=style) == f"{_SEEN}\n\nkept text"

    def test_style_of_a_formula_is_no_sheet_and_one_of_a_drawing_is_read_as_xml(self):
        assert _text("", '<math><style>.n{display:none}</style></math><p class="n">kept text</p>') == f"{_SEEN}\n\nkept text"
        head = "<style>.n{display:none}</style>"
        drawing = "<svg><style>.n.on{display&#58;block}</style></svg>"
        assert _text("", f'{drawing}<p class="n on">kept text</p>', head=head) == f"{_SEEN}\n\nkept text"
        assert _text("", '<svg><style>.n{display:none}</style></svg><p class="n">kept text</p>') == f"{_SEEN}\n\nkept text"

    def test_escape_that_gives_a_character_kept_apart(self):
        assert _text(r".n\e82e x{display:none}", '<p class="n.x">kept text</p>') == f"{_SEEN}\n\nkept text"

    def test_two_ids_name_no_element(self):
        assert _text("#t#c{display:none}", '<p id="t">kept text</p>') == f"{_SEEN}\n\nkept text"
        assert _text("#t{display:none}", '<p id="t">link farm</p>') == _SEEN

    def test_all_set_behind_a_comment_in_another_sheet_shows(self):
        head = "<style>.n{display:none}</style><style>.n.on{all/**/:unset}</style>"

        assert _text("", '<p class="n on">kept text</p>', head=head) == f"{_SEEN}\n\nkept text"

    def test_a_sheet_with_a_title_may_be_an_alternate_one(self):
        head = '<style title="one">b{}</style><style title="two">.n{display:none}</style>'

        assert _text("", '<p class="n">kept text</p>', head=head) == f"{_SEEN}\n\nkept text"

    @pytest.mark.parametrize("style", ["all:unset", r"d\69splay:block", "ALL: revert"])
    def test_inline_style_that_sets_display_some_other_way(self, style):
        assert _text(".n{display:none}", f'<p class="n" style="{style}">kept text</p>') == f"{_SEEN}\n\nkept text"

    def test_its_rule_does_not_hide_beside_a_sheet_that_does(self):
        head = '<style>.zz{display:none}</style><style media="print">.n{display:none}</style>'

        assert _text("", '<p class="n">kept text</p><p class="zz">link farm</p>', head=head) == f"{_SEEN}\n\nkept text"

    def test_style_inside_a_template_is_not_read(self):
        body = '<template><style>.n{display:none}</style></template><p class="n">kept text</p>'

        assert _text("", body) == f"{_SEEN}\n\nkept text"

    @pytest.mark.parametrize("style", ['<style media="screen">.n{display:none}</style>', '<style media=" ALL ">.n{display:none}</style>',
                                       '<style type="text/css">.n{display:none}</style>', '<style media="">.n{display:none}</style>'])
    def test_a_style_sheet_of_the_screen_hides(self, style):
        assert _text("", '<p class="n">link farm</p>', head=style) == _SEEN

    @pytest.mark.parametrize("style", ['<style media="print">.n{display:block}</style>',
                                       "<noscript><style>.w .n{display:block}</style></noscript>"])
    def test_what_such_a_sheet_shows_counts_as_shown(self, style):
        assert _text(".n{display:none}", '<p class="n">kept text</p>', head=style.replace(".n{display:block}", ".w .n{display:block}")) \
            == f"{_SEEN}\n\nkept text"

    def test_each_style_element_is_read_by_itself(self):
        head = "<style>.a{color:red</style><style>.n{display:none}</style>"

        assert _text("", '<p class="n">link farm</p>', head=head) == _SEEN


class TestRulesABrowserDropsOrReadsOtherwise:
    @pytest.mark.parametrize("css", [
        ".n, {display:none}", ",.n{display:none}",
        # the fourth review: selectors a browser drops
        ".n, .z::hover{display:none}", ".n, .z:selection{display:none}", ".n, ::root{display:none}",
        ".n, .z::before.q{display:none}", ".n, .z::before p{display:none}", ".n, [x=1]{display:none}",
        ".n, .z/**/b{display:none}", ".n, .z\\\nb{display:none}", "p#t#c.n{display:none}",
        r".n{display\3a none}", r".n{display\20:none}",
        "@namespace url(http://www.w3.org/2000/svg); .n{display:none}",
        "@namespace h url(http://www.w3.org/1999/xhtml); .n{display:none} h|p.n{display:block}",
        # a comment between two names is taken as the space it is not: the rule shows more, never less
        ".n{display:none} .w/**/.n.on{display:block}",
        # the fifth review
        ".q{x:#url(a(b)} .n{display:none} .z{y:)}", r"@\6e amespace url(http://www.w3.org/2000/svg); .n{display:none}",
        r".n{display:none!important} .n.on{display:block!\69mportant}",
        ".n{display:none;display:none var(--x)}", ".n{display:none} .n.on{display:var(--shown)}",
        ".n{display:none} .q{x:a-url(y \")\" )} .n.on{display:block} .k{content:\"z\"}",
        ".n{display:none} .q{background:url(a\\)\"b)} .n.on{display:block} .k{content:\"z\"}",
        ".y{color:red};.n{display:none}",
        ".n, input::-moz-focus-inner{display:none}", ".n, x:-ms-input-placeholder{display:none}",
        ".n{display:none} .q:before{content:\"{\"} .n.on{display:block}",
        ".n{display:none} .w[data-x='{'] .n{display:block}",
        ".n{display:none} .q:after{content:'}'} .w .n{display:block}",
        ".n{display:none} .tabs{ .n.on{display:block} }",
        ".n{ &.on{display:block} } .n{display:none}",
        ".tabs{ .n{display:none} }",
        ".n{display:none} .w .n{all:unset}", ".n{display:none} .w .n{ALL : revert}",
        ".n{display:none;display:bogus !important} .w .n{display:block}",
        ".n{display:none} @layer a{@supports (x:y){.w .n{display:block}}}",
        ".n{display:none} @supports (display:grid){.n.on{display:grid}}",
        ".n{display:none} @layer base{.n.on{display:block}}",
        # a rule that shows with a block in it, and the declarations a block holds for the rule around it
        ".n{display:none} .n.on{display:block; &:hover{color:red}}",
        ".n{display:none} .n.on{&:hover{color:red} display:block}",
        ".n{display:none} .n.on{@media (min-width:1px){display:block}}",
        ".n{ &.on{display:block} } .n{display:none}",
        ".n{display:none} .n.on{display:block; &:hover{ &:focus{color:red} }}",
        ".n{display:none} .n.on{&:hover{ &:focus{color:red} } display:block}",
        "@media print{.n{display:none; &:hover{color:red}}}", ".tabs{.n{display:none; &:hover{color:red}}}",
        # a bracket too many: read as a sheet that went wrong, though a browser drops one declaration only
        ".x{a:b)} .n{display:none}",
        # one selector of the list that not every browser reads: the rule is dropped
        ".n, .b:nonsense{display:none}", ".n, .1b{display:none}", ".n, .b >{display:none}", ".n, .b:not(){display:none}",
        ".n, %{display:none}", "> .n{display:none}", ".n, .b:has(p){display:none}", ".n, .b::-webkit-scrollbar{display:none}",
        # white space that is none in a style sheet is part of a name or a value
        ".n\u3000{display:none}", ".n\u00a0{display:none}", ".n\x0b{display:none}", ".n{display:\u3000none}",
        ".n{display:none\u3000}",
        ".n{\u3000display:none}",
        # what a tokeniser must not trip on
        ".n{display:none} .b{background:url(/img/*.png)} .n{display:block} .c{background:url(/img/*/x.png)}",
        ".n{display:none} .b{background:url(it's)} .n{display:block} .c{background:url(it's)}",
        ".n{display:none} .x{content:\"a\f} .n{display:block} .y{content:\"}",
        ".n{display:none} .n{display:block; --x:[;display:none;]}",
        ".n{display:none} .n{--x:(;display:none;); display:block}",
        ".n{display:none} .w{p{display:block}}",
        ".n{display:none !important} .w .n{display:block !important} .q .n{display:block}",
        # a comma inside brackets joins nothing
        "p:not(.x, .n, .y){display:none}", ".wrap :is(.x, .n, .y){display:none}", ".q, p:not(.x, .on, .y){display:none}",
        r".zz\,.n{display:none}",
        # what a browser does not read as written: nothing after it hides
        ".x{color:red}} .n{display:none}", ".x{width:calc(1px} .n{display:none}", ".x[a{color:red} .n{display:none}",
        ".x{color:red}) .n{display:none}", "@import 'x'; garbage; .n{display:none}",
        ".n{display:none} .q{content:\"abc", ".q{content:'abc\n'} .n{display:none}",
        # values that are not `none`
        r".n{display:none \9}", ".n{display:none !ie}", ".n{display:none block}", ".n{display:none/**/x}",
        # a comment mark in a string is no comment
        ".x::before{content:\"/*\"} .n.on{display:block} .y::after{content:\"*/\"} .n{display:none}",
        r".n{display:none} .w .n{d\69splay:block}", r".n{display:none} .w .n{display:bl\6fck}",
        ".\ue861{display:none} .n{display:none}",
    ])
    def test_element_stays(self, css):
        assert _text(css, '<p class="n on">kept text</p>') == f"{_SEEN}\n\nkept text"

    @pytest.mark.parametrize("css", [
        "@import url(a.css); .n{display:none}", "@charset 'utf-8'; @import 'a.css'; .n{display:none}",
        "@keyframes a{from{opacity:0}to{opacity:1}} .n{display:none}",
        ".q:before{content:\"{\"} .n{display:none}", ".q[title='}']{color:red} .n{display:none}",
        ".n{display:none} .on-sale{display:block}", ".n{display:none !important} .w .n{all:unset}",
        ".n{display:bogus !important;display:none}",
        ".n{display:none", ".n{display:none;", "@media print{p{display:block}} .n{display:none}",
        # an unquoted address runs to its bracket, whatever stands in it
        ".n{display:none} .q{background:url(a} .n.on{display:block} .k{background:url(b)}",
        "/* c */ .x{background:url(a.png)} .n{display:none}", ".x{background:URL( 'a{.png' )} .n /* farm */ {display:none}",
        "/* a */.n/* b */,/* c */.zz/* d */{/* e */display/* f */:/* g */none/* h */}", ".n, [x=a]{display:none}",
        r'.q{content:"a\"b{"} .n{display:none}', r".q{content:'\\'} .n{display:none}", ".n{display:none/* why */}",
        ".q{width:calc(1px + (2px * 3))} .n{display:none}", ".q[data-x=\"a]b\"]{color:red} .n{display:none}",
        r".n{d\69splay:none}", ".n{display:none ! important}", ".x{&:hover{color:red}} .n{display:none}",
        ".n{display:none} .w .n{display:block !ie}", ".n{display:none} .w .n{display:block!}",
    ])
    def test_element_is_removed(self, css):
        assert _text(css, '<p class="n on">link farm</p>') == _SEEN

    @pytest.mark.parametrize(("css", "classes"), [
        (r".hidden{display:none} @media(min-width:768px){.md\:table-cell{display:table-cell}}", "hidden md:table-cell"),
        (r".hidden{display:none} .x\:on{display:block}", "hidden x:on"),
        (r".hidden{display:none} .x\3A on{display:block}", "hidden x:on"),
        (r".hidden{display:none} .x\00003Aon{display:block}", "hidden x:on"),
        (r".hidden{display:none} .w-1\/2{display:block}", "hidden w-1/2"),
    ])
    def test_escaped_name_of_a_rule_that_shows(self, css, classes):
        assert _text(css, f'<p class="{classes}">kept text</p>') == f"{_SEEN}\n\nkept text"

    def test_escaped_character_beyond_the_first_plane(self):
        css = r".hidden{display:none} .hidden.\1F600 {display:block}"

        assert _text(css, '<p class="hidden \U0001f600">kept text</p>') == f"{_SEEN}\n\nkept text"

    def test_escaped_name_of_a_rule_that_hides(self):
        body = '<p class="sm:hidden">link farm</p><p class="sm">kept text</p><p class="hidden">kept too</p>'

        assert _text(r".sm\:hidden{display:none}", body) == f"{_SEEN}\n\nkept text\n\nkept too"

    def test_escaped_name_does_not_show_another_class(self):
        assert _text(r".hidden{display:none} .x\:on{display:block}", '<p class="hidden x">link farm</p>') == _SEEN


class TestTheRuleThatWins:
    def test_an_important_rule_among_those_that_hide_holds_against_a_plain_one_that_shows(self):
        css = ".a{display:none} .a.b{display:none !important} .w .a{display:block}"

        assert _text(css, '<p class="a b">link farm</p>') == _SEEN
        assert _text(css, '<p class="a">kept text</p>') == f"{_SEEN}\n\nkept text"

    def test_rules_are_not_weighed_by_their_order(self):
        assert _text(".a{display:none} .a{display:block} .a{display:none}", '<p class="a">kept text</p>') == f"{_SEEN}\n\nkept text"
        assert _text(".b{display:block} .a{display:none}", '<p class="a b">kept text</p>') == f"{_SEEN}\n\nkept text"
        assert _text(".a{display:none !important} .a{display:none} .w .a{display:block}", '<p class="a">link farm</p>') == _SEEN

    @pytest.mark.parametrize("css", [
        # each weighs more than `.a.b` in a browser and was read as weighing less
        ".a:not(#z){display:block} .a.b{display:none}", ":is(#m,#s) .a{display:block} .a.b{display:none}",
        ".x{.y{.a{display:block}}} .a.b{display:none}", ".x{.a{@media screen{display:block}}} .a.b{display:none}",
    ])
    def test_a_rule_that_weighs_more_than_it_looks(self, css):
        assert _text(css, '<p class="a b">kept text</p>') == f"{_SEEN}\n\nkept text"

    def test_rules_are_found_by_any_of_their_classes(self):
        css = ".zz.aa{display:none} .mm.zz{display:none}"

        assert _text(css, '<p class="aa zz">one</p><p class="zz mm">two</p><p class="zz">kept text</p>') == f"{_SEEN}\n\nkept text"

    def test_the_class_that_hides_is_not_what_shows(self):
        assert _text(".no-show{display:none}", '<p class="no-show">link farm</p>') == _SEEN
        assert _text(".d-md-block{display:none}", '<p class="d-md-block">link farm</p>') == _SEEN

    def test_the_inline_style_stays_beside_the_hiding(self):
        from opendockit.extractors._html_base import parse_html

        soup = parse_html('<html><head><style>.a{display:none}</style></head><body><p>' + "long text " * 20
                          + '</p><p class="a" style="color:red">x</p><p class="a" style=" ">y</p></body></html>')
        _html_css.hide_by_style_rules(soup)

        assert [tag["style"] for tag in soup.find_all("p", class_="a")] == ["color:red;display:none", "display:none"]


class TestElementsInsideOneAnother:
    def test_what_stands_inside_a_hidden_element_is_not_looked_at(self):
        body = '<div class="h"><div class="h"><p class="h">link farm</p></div></div><p>End</p>'

        assert _text(".h{display:none}", body) == f"{_SEEN}\n\nEnd"

    def test_only_the_outermost_hidden_element_is_marked(self):
        from opendockit.extractors._html_base import parse_html

        soup = parse_html('<html><head><style>.h{display:none}</style></head><body><p>' + "long text " * 20
                          + '</p><div class="h"><div><p class="h">x</p></div></div></body></html>')
        _html_css.hide_by_style_rules(soup)

        assert [tag.name for tag in soup.find_all(style=True)] == ["div"]

    def test_a_kept_element_does_not_keep_what_is_hidden_inside_it(self):
        long = "The body waits for a script to show it. " * 5
        body = f'<div class="h"><p>{long}</p><p class="h">link farm</p></div>'

        text = _text(".h{display:none}", body)

        assert "The body waits" in text and "link farm" not in text

    def test_text_of_hidden_elements_inside_counts_for_the_one_around_them(self):
        long = "The body waits for a script to show it. " * 5
        body = f'<div class="h"><div class="h x"><p>{long}</p></div></div>'

        assert "The body waits" in _text(".h{display:none}", body)

    def test_as_much_text_as_the_rest_of_the_page_is_kept_and_less_is_not(self):
        same = "<html><head><style>.h{display:none}</style></head><body><p>abcd</p><p class='h'>efgh</p></body></html>"
        less = same.replace("efgh", "efg")

        assert "efgh" in convert(same.encode(), "a.html").text
        assert "efg" not in convert(less.encode(), "a.html").text

    def test_text_under_other_named_elements_is_not_the_rest_of_the_page(self):
        # the page waits for a script, and its link farm is longer than what it says
        farm = "".join(f'<a class="h" href="http://x.example/{n}">link farm {n}</a>' for n in range(30))
        html = ("<html><head><style>.h,.app{display:none}</style></head><body><p>What the page shows before its script runs.</p>"
                f'<div class="app"><p>The body waits here, and it is longer than what the page shows without it.</p></div>{farm}'
                "</body></html>")

        text = convert(html.encode(), "a.html").text

        assert "The body waits here," in text and "link farm" not in text

    @pytest.mark.parametrize("unwritten", ["<noscript>{}</noscript>", "<div hidden>{}</div>", '<div style="display:none">{}</div>',
                                           "<nav>{}</nav>", "<script>{}</script>", '<div style="display:none"><p class="h">{}</p></div>',
                                           "<nav>menu</nav><aside>{}</aside>", '<div style="visibility:hidden">{}</div>',
                                           '<div style="content-visibility:hidden">{}</div>', "<dialog>{}</dialog>",
                                           "<div popover>{}</div>"])
    def test_text_that_is_never_written_is_not_text_of_the_page(self, unwritten):
        html = ("<html><head><style>.h{display:none}</style></head><body>" + unwritten.format("never written " * 40)
                + '<div class="h"><p>All the text of the page.</p></div></body></html>')

        assert convert(html.encode(), "a.html").text == "All the text of the page."

    def test_a_page_of_nothing_but_hidden_elements_keeps_them(self):
        html = '<html><head><style>.h{display:none}</style></head><body><p class="h">one</p><p class="h">two</p></body></html>'

        assert convert(html.encode(), "a.html").text == "one\n\ntwo"

    @pytest.mark.parametrize("outside", [
        "<select><option>one option</option><option>another option of the list</option></select>",
        "<option>words of an option that stands alone</option>", "<i>\uf015\uf015\uf015\uf015\uf015\uf015</i>", "<p>\u200b\u200b\ufeff\u00ad\u200b\u200b\u200b\u200b</p>",
    ])
    def test_text_that_is_not_written_is_no_text_outside(self, outside):
        html = f'<html><head><style>.h{{display:none}}</style></head><body>{outside}<div class="h">Body</div></body></html>'

        assert "Body" in convert(html.encode(), "a.html").text

    def test_what_is_known_not_to_be_written_is_not_asked_again(self, monkeypatch):
        # the answer "not written" was read as no answer: each string under a hidden element climbed to the root again (17 s)
        html = ('<html><head><style>.h{display:none}</style></head><body><p>' + "The page says this. " * 5
                + '</p><p class="h">link farm</p><div hidden>' + "<i>x" * 900 + "</div></body></html>")
        asked = 0
        hidden_by_style = _html_css._hidden_by_style

        def counted(tag):
            nonlocal asked
            asked += 1
            return hidden_by_style(tag)

        monkeypatch.setattr(_html_css, "_hidden_by_style", counted)

        assert convert(html.encode(), "a.html").text == ("The page says this. " * 5).strip()
        assert asked < 100

    def test_elements_a_thousand_deep_are_read(self):
        # the climb from an element to the one that holds it called itself once for each: 1,000 deep was refused
        html = ("<html><head><style>.h{display:none}</style></head><body><p>" + "The page says this. " * 5 + "</p>"
                + '<div class="h">' * 3000 + "link farm" + "</div>" * 3000 + "</body></html>")

        assert convert(html.encode(), "a.html").text == ("The page says this. " * 5).strip()

    def test_every_body_of_a_page_is_measured(self):
        html = ("<html><head><style>.h{display:none}</style></head><body><p>x</p></body>"
                '<body><div class="h"><p>All the text of the page, in a second body.</p></div></body></html>')

        assert "All the text of the page" in convert(html.encode(), "a.html").text

    def test_page_roots_are_not_hidden_even_when_small(self):
        html = ('<html><head><style>.no-js{display:none}</style></head><body><p>' + "long text " * 30 + "</p></body></html>")
        from opendockit.extractors._html_base import parse_html

        soup = parse_html(html.replace("<html>", '<html class="no-js">').replace("<body>", '<body class="no-js">')
                          .replace("<head>", '<head class="no-js">'))
        _html_css.hide_by_style_rules(soup)

        assert not soup.find_all(style=True)
        for root in ("head", "body"):
            soup = parse_html(html.replace(f"<{root}>", f'<{root} class="no-js">'))
            _html_css.hide_by_style_rules(soup)
            assert not soup.find_all(style=True)


class TestSelectorsAreTakenApart:
    @pytest.mark.parametrize(("selector", "plain", "others"), [
        (".a", ".a", 0), (".a:hover", ".a", 1), (".a[href]", ".a", 1), (".a:not(.b .c) p", ".a p", 1),
        (".a::before", ".a", 1), (".a:is(", ".a", 1), (".a[href", ".a", 1), ("a:not(:is(.b)):hover > i", "a > i", 2),
    ])
    def test_plain(self, selector, plain, others):
        assert _html_css._plain(selector) == (plain, others)

    @pytest.mark.parametrize(("selector", "last"), [(".a .b", ".b"), (".a>.b", ".b"), (".a + p.b", "p.b"), (".a~#c", "#c"),
                                                    (".b", ".b"), (".a .b:not(.c .d)", ".b"), (".a [x='a b'].b", ".b")])
    def test_last_element(self, selector, last):
        assert _html_css._last_element(_html_css._plain(selector)[0]) == last


class TestLimits:
    """Past what is read of the style elements nothing is hidden by a rule: the page is read as it was."""

    _HIDDEN = '<p class="hidden">kept text</p>'

    def test_under_the_limits_the_rule_hides(self):
        assert _text(".hidden{display:none}", self._HIDDEN) == _SEEN

    @pytest.mark.parametrize(("name", "css", "extra"), [
        ("_RULES_MAX", ".a{color:red}" * 4, ""),
        ("_DISPLAY_SELECTORS_MAX", ".a,.b,.c,.d{display:block}", ""),
        ("_DISPLAY_SELECTOR_CHARS_MAX", ".abcdefgh{display:block}", ""),
        ("_CSS_CHARS_MAX", ".a{color:red}", ""),
        ("_STYLES_MAX", "", "<style>.a{color:red}</style>" * 4),
        ("_MATCHES_MAX", "", "".join(f'<p class="hidden">kept {n}</p>' for n in range(4))),
    ])
    def test_past_a_limit_nothing_is_hidden(self, monkeypatch, name, css, extra):
        monkeypatch.setattr(_html_css, name, 3)
        if name == "_CSS_CHARS_MAX":
            monkeypatch.setattr(_html_css, name, 30)

        assert "kept text" in _text(".hidden{display:none}" + css, self._HIDDEN + extra)

    @pytest.mark.parametrize(("name", "css", "extra", "limit"), [
        ("_RULES_MAX", ".a{color:red}" * 2, "", 3),
        ("_DISPLAY_SELECTORS_MAX", ".a,.b{display:block}", "", 3),
        ("_DISPLAY_SELECTOR_CHARS_MAX", ".b{display:block}", "", len(".hidden") + len(".b")),
        ("_STYLES_MAX", "", "<style>.a{color:red}</style>" * 2, 3),
        # one class and one rule for the hidden element, and one rule that shows held against it
        ("_MATCHES_MAX", ".q .zz{display:block}", "", 3),
    ])
    def test_at_a_limit_the_rule_still_hides(self, monkeypatch, name, css, extra, limit):
        monkeypatch.setattr(_html_css, name, limit)

        assert _text(".hidden{display:none}" + css, '<p class="hidden">link farm</p>' + extra) == _SEEN
        monkeypatch.setattr(_html_css, name, limit - 1)
        assert "link farm" in _text(".hidden{display:none}" + css, '<p class="hidden">link farm</p>' + extra)

    def test_blocks_deeper_than_is_read(self, monkeypatch):
        deep = "@media screen{" * 5 + ".x{display:block}" + "}" * 5

        assert "kept text" in _text(".hidden{display:none}" + deep, self._HIDDEN)
        assert _text(".hidden{display:none}" + "@media screen{" * 4 + ".x{display:block}" + "}" * 4, self._HIDDEN) == _SEEN
        nested = "@media screen{" * 4 + ".x{display:block; &:hover{color:red}}" + "}" * 4
        assert "kept text" in _text(".hidden{display:none}" + nested, self._HIDDEN)
        assert _text(".hidden{display:none}" + nested[len("@media screen{"):-1], self._HIDDEN) == _SEEN

    @pytest.mark.parametrize("css", [
        "{" * 5000, "}" * 5000, "/*" * 5000, ".a{display:none}" + "[" * 5000 + "{display:block}",
        ".a{display:none} x" + ":is(" * 5000 + "{display:block}", ".a{display:none}" + ":" * 5000 + "{display:block}",
        ".hidden{display:none", "@media x{.a{display:none}", ".a{display:none}@media", ",,,{display:none}", "{display:none}",
        ".{display:none}", "#{display:none}", ".a.{display:none}", ".1a{display:none}",
    ])
    def test_broken_style_sheets_are_read(self, css):
        assert _SEEN in _text(css, '<p class="a">a</p>')


class TestMail:
    def test_html_body_of_a_mail_is_read_the_same_way(self):
        body = ('<html><head><style>.preheader{display:none} .footer{display:none} '
                "@media (max-width:600px){.footer{display:block}}</style></head><body>"
                '<span class="preheader">Preview text nobody sees</span>'
                f'{_TEXT}<p class="footer">Shown on a phone</p></body></html>')
        mail = ("MIME-Version: 1.0\nFrom: a@example.com\nTo: b@example.com\nSubject: News\n"
                "Content-Type: text/html; charset=utf-8\n\n" + body).encode()

        text = convert(mail, "a.eml").text

        assert "Preview text" not in text
        assert _SEEN in text and "Shown on a phone" in text
