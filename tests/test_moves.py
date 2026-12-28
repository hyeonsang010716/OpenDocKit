"""Elements moved or taken out of a tree of lxml (`_moves`): what that costs, and that it stays in proportion."""

from io import BytesIO
import re
import zipfile

from lxml import etree
import pytest

from opendockit import convert
from opendockit.exceptions import DocumentTooLargeError
from opendockit.extractors import _moves
from opendockit.extractors._moves import Moves, declared_around, take_out
from opendockit.extractors._xml import markup_budget, markup_left
from tests import builder
from tests.test_converter import _epub_bytes
from tests.test_office_alternate_content import _P14, _pptx_with_shape_xml, _raw_shape, _wrapped
from tests.timing import allowed, fastest


_TOO_MUCH = "^The document has too much markup to convert.$"
_MATHML = "http://www.w3.org/1998/Math/MathML"
_NAME = "http://mirage.invalid/of-sixty-letters-as-many-names-have-them-more-or-less"


def _hidden(count: int) -> tuple[str, str]:
    """Declarations for an element and for one inside it: `count` prefixes of one name, and the same prefixes bound anew.
    lxml looks through all of them for each of the first, and finds none."""
    return ("".join(f' xmlns:n{number}="{_NAME}"' for number in range(count)),
            "".join(f' xmlns:n{number}="urn:{number}"' for number in range(count)))


def _own(count: int) -> str:
    return "".join(f' xmlns:o{number}="{_NAME}"' for number in range(count))


def _epub(body: str, outer: str = "", inner: str = "") -> bytes:
    chapter = (f'<html xmlns="http://www.w3.org/1999/xhtml" xmlns:e="http://www.idpf.org/2007/ops"{outer}><head><title>t</title></head>'
               f"<body{inner}>{body}</body></html>")
    buffer = BytesIO()
    with zipfile.ZipFile(BytesIO(_epub_bytes())) as source, zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as target:
        for name in source.namelist():
            target.writestr(name, chapter if name == "a.xhtml" else source.read(name))
    return buffer.getvalue()


def _switch(case: str, default: str) -> str:
    return (f'<e:switch><e:case required-namespace="{_MATHML}">{case}</e:case>'
            f"<e:default>{default}</e:default></e:switch>")


def _nested(levels: int, inside: str) -> str:
    for _ in range(levels):
        inside = _switch(inside, "")
    return inside


def _deck(shapes: int, declared: int, own: int) -> bytes:
    """A slide of wrapped shapes, each binding `own` prefixes, with twice `declared` bound around them."""
    outer, inner = _hidden(declared)
    wrapped = _wrapped((_P14, _raw_shape("seen"))).replace("<p:sp>", f"<p:sp{_own(own)}>", 1)
    assert not own or _NAME in wrapped
    return builder.zip_with(_pptx_with_shape_xml(_raw_shape("PLACE")), edit={"ppt/slides/slide1.xml": lambda xml: (
        xml.replace("<p:sld ", f"<p:sld{outer} ", 1).replace("<p:cSld", f"<p:cSld{inner}", 1)
        .replace("</p:spTree>", wrapped * shapes + "</p:spTree>"))})


class TestTakingOut:
    def test_element_and_the_text_after_it_are_gone(self):
        root = etree.fromstring("<a>one<b>two<c/>three</b>four<d/>five</a>")

        take_out(root[0])

        assert etree.tostring(root) == b"<a>one<d/>five</a>"

    def test_element_inside_one_already_taken_out(self):
        root = etree.fromstring("<a><b><c><b/></c></b></a>")
        outer, inner = root.iter("b")

        take_out(outer)
        take_out(inner)

        assert etree.tostring(root) == b"<a/>"

    def test_comments_instructions_and_references_go_with_it(self):
        parser = etree.XMLParser(resolve_entities=False)
        root = etree.fromstring('<!DOCTYPE a [<!ENTITY e "x">]><a><b>&e;<!-- c --><?p i?>&e;</b>z</a>', parser)

        take_out(root[0])

        assert len(root) == 0

    def test_branch_of_a_switch_that_is_not_read(self):
        assert convert(_epub(_switch("<b>seen</b>", "<i/>" * 10 + "hidden") + " after"), "a.epub").text.strip() == "**seen** after"

    @pytest.mark.timing
    @pytest.mark.parametrize("held", ["none", "child"])
    def test_time_follows_what_it_holds(self, held):
        """An element of the program's own on something inside makes lxml move that too."""
        def run(count: int) -> float:
            def once():
                root = etree.fromstring('<p:r xmlns:p="urn:p" xmlns:q="urn:q"><p:a><q:b>' + "<p:x/><q:y p:z='1'/>" * count + "</q:b></p:a></p:r>")
                kept = root[0][0] if held == "child" else None
                take_out(root[0])
                return kept
            return fastest(once)

        assert run(80_000) < 8 * run(20_000) + 0.02   # 4.1 s against 0.3 s with `remove`

    @pytest.mark.timing
    def test_document_with_a_large_branch_that_is_not_read(self):
        data = _epub(_switch("<b>seen</b>", "<i/>" * 200_000))

        assert fastest(lambda: convert(data, "a.epub"), runs=1) < allowed(1.0)   # 5.1 s

    @pytest.mark.timing
    def test_slide_with_a_large_drawing_in_ink(self):
        ink = "<p:contentPart>" + "<a:x/>" * 200_000 + "</p:contentPart>"
        data = builder.zip_with(_pptx_with_shape_xml(_raw_shape("seen")), edit={
            "ppt/slides/slide1.xml": lambda xml: xml.replace("</p:spTree>", ink + "</p:spTree>")})

        assert "seen" in convert(data, "a.pptx").text
        assert fastest(lambda: convert(data, "a.pptx"), runs=1) < allowed(1.5)   # 5 s

    @pytest.mark.parametrize("held", ["&nbsp;", "<!--c-->", "<?p i?>"])
    def test_branch_of_a_switch_that_holds_what_is_no_element(self, held):
        outer = "".join(f' xmlns:n{number}="urn:{number}"' for number in range(70))
        text = convert(_epub("a " + _switch(f"b{held}c", ""), outer), "a.epub").text

        assert text == ("a b c" if held == "&nbsp;" else "a bc")

    @pytest.mark.parametrize("held", ["&e;", "<?p i?>", "<!--c-->"])
    def test_deleted_text_of_a_hwpx_that_holds_what_is_no_element(self, held):
        data = builder.hwpx_bytes(f'<hp:p><hp:run><hp:t>a<hp:deleteBegin Id="2" TcId="2"/>b{held}c<hp:deleteEnd Id="2" TcId="2"/>d'
                                  "</hp:t></hp:run></hp:p>")
        with_entity = builder.zip_with(data, edit={"Contents/section0.xml": lambda xml: re.sub(
            r"(<\?xml[^>]*\?>)?", lambda found: found.group() + '<!DOCTYPE x [<!ENTITY e "x">]>', xml, count=1)})

        assert convert(with_entity, "a.hwpx").text == "ad"


class TestDeclaredAround:
    def test_most_around_one_of_the_elements(self):
        root = etree.fromstring('<a xmlns:p="1" xmlns:q="2"><x/><b xmlns:p="3"><b/><x xmlns:r="4"/></b><c xmlns:p="5"/><x/></a>')

        assert declared_around(root, "x") == 4
        assert declared_around(root, "x", "a") == 4
        assert declared_around(root, "c") == 3
        assert declared_around(root, "a") == 2
        assert declared_around(root, "none") == 0

    def test_too_many_on_one_element(self):
        def root(count: int) -> etree._Element:
            return etree.fromstring("<a" + "".join(f' xmlns:p{number}="u"' for number in range(count)) + "><x/></a>")

        assert declared_around(root(_moves._MOST_BOUND_IN_A_ROW), "x") == _moves._MOST_BOUND_IN_A_ROW
        with pytest.raises(DocumentTooLargeError, match=_TOO_MUCH):
            declared_around(root(_moves._MOST_BOUND_IN_A_ROW + 1), "x")


class TestMoving:
    @staticmethod
    def _charged(xml: str, around: int, *, times: int = 1) -> int:
        root = etree.fromstring(xml)
        with markup_budget(1_000_000):
            moves = Moves(root, around)
            for _ in range(times):
                moves.charge(root[0])
            tags, others = markup_left()
        assert others == 4_000_000
        return 1_000_000 - tags

    def test_few_declarations_around_cost_nothing(self):
        assert self._charged(f"<a><b{_own(50)}/></a>", 64) == 0
        assert self._charged(f"<a><b{_own(50)}/></a>", 65) == 51 * 65 * (65 + 1024) >> 14

    def test_every_search_is_counted(self):
        """One for each declaration inside, each prefix of an element, and each attribute with a namespace."""
        def tags(searches: int, steps: int = 0) -> int:
            return (searches * 512 * 1536 >> 14) + (steps >> 13)

        root = '<a xmlns:p="1" xmlns:q="2">{}</a>'
        assert self._charged(root.format("<b/>"), 512) == tags(1)
        assert self._charged(root.format("<b><p:c/><p:c/><q:d/></b>"), 512) == tags(3)
        assert self._charged(root.format('<b p:e="1" f="2"><c q:e="3"/></b>'), 512) == tags(3)
        assert self._charged(root.format('<b xmlns:r="3"><c xmlns:s="4"/></b>'), 512) == tags(3)
        steps = 600 + 1 + sum(min(number, 511) + 1 for number in range(1, 601))   # the elements, and their attributes
        assert self._charged(root.format("<b>" + '<c p:e="1"/>' * 600 + "</b>"), 512) == tags(512, steps)

    def test_what_is_moved_again_is_counted(self):
        """800 elements with an attribute each and `<b>`; the tree holds `<a>` too."""
        xml = "<a><b>" + '<c d="1"/>' * 800 + "</b></a>"

        assert self._charged(xml, 0) == 0
        assert self._charged(xml, 0, times=2) == 1600 >> 3
        assert self._charged(xml, 0, times=3) == (1600 >> 3) + (1601 >> 3)

    def test_declarations_moved_again_are_searched_for_however_few_are_around(self):
        xml = f'<a xmlns:p="1"><b{_own(1_000)}/></a>'

        assert self._charged(xml, 20) == 0
        assert self._charged(xml, 20, times=2) == 999 * 20 * 1044 >> 14
        assert self._charged(xml, 20, times=3) == (999 * 20 * 1044 >> 14) + (1000 * 20 * 1044 >> 14)

    def test_steps_through_the_list_of_namespaces_are_counted(self, monkeypatch):
        """An element that uses a declaration not met before is looked for to the end of the list."""
        declares = '<p:c xmlns:p="1"/>'

        assert self._charged("<a><b>" + declares * 1_000 + "</b></a>", 0) == 0   # free
        assert self._charged("<a><b>" + declares * 2_000 + "</b></a>", 0) == (1 + 2_000 * 2_003 // 2 - 1) >> 13
        monkeypatch.setattr(_moves, "_FREE_STEPS", 0)
        assert self._charged("<a><b><c/>" + declares * 1_000 + "<c/>" * 50_000 + "</b></a>", 0) == (
            50_002 + 1_000 * 1_001 // 2) >> 13
        late = "<a xmlns:q='2'><b>" + declares * 1_000 + "<q:c/>" * 50_000 + "</b></a>"   # met behind all of them
        assert self._charged(late, 1) == (1 + sum(min(place, 1_001) for place in range(2, 1_002)) + 50_000 * 1_001) >> 13

    def test_free_steps_are_free_once(self):
        xml = "<a><b>" + '<p:c xmlns:p="1"/>' * 1_000 + "</b></a>"

        assert self._charged(xml, 0, times=2) > (1_001 >> 3) + 50

    def test_large_group_whose_shapes_declare_a_namespace_each_is_read(self):
        """As PowerPoint writes the shapes of a map: `a16` for each, and `a` for the points of all."""
        group = "<b>" + '<c><q:id xmlns:q="Q"/>' + "<p:pt/>" * 60 + "</c>"
        assert self._charged('<a xmlns:p="1">' + (group.removeprefix("<b>") * 4_500).join(("<b>", "</b>")) + "</a>", 40) < 2_000

    def test_more_than_can_be_counted(self, monkeypatch):
        def fails(element):
            raise etree.XPathEvalError("Growing nodeset hit limit")

        monkeypatch.setattr(_moves, "_ELEMENTS_AND_ATTRIBUTES", fails)
        with pytest.raises(DocumentTooLargeError, match=_TOO_MUCH):
            self._charged("<a><b/></a>", 0)

    @pytest.mark.parametrize("node", ["<!--c-->", "<?p i?>", "&e;"])
    def test_node_that_is_no_element(self, node):
        parser = etree.XMLParser(resolve_entities=False)
        root = etree.fromstring(f'<!DOCTYPE a [<!ENTITY e "x">]><a>{node}z<b/></a>', parser)

        with markup_budget(1_000_000):
            Moves(root, 1000).charge(root[0])
            assert markup_left()[0] == 1_000_000
        take_out(root[0])

        assert [child.tag for child in root] == ["b"]

    def test_slide_that_binds_many_prefixes_is_read(self):
        """It was refused past 512, whatever there was to move."""
        assert convert(_deck(3, 600, 2), "a.pptx").text.count("seen") == 3

    def test_wrappers_in_wrappers_are_read(self):
        assert convert(_epub(_nested(20, "<b>seen</b>" + "<i/>" * 5_000)), "a.epub").text == "seen"

    @pytest.mark.parametrize("build", [
        lambda count: (_deck(count, 250, 40), "a.pptx"),
        lambda count: (_epub(_switch(f"<b{_own(40)}>seen</b>", "") * count, *_hidden(250)), "a.epub")], ids=["pptx", "epub"])
    def test_moves_that_would_take_long_are_too_much_markup(self, build):
        assert convert(*build(20)).text.count("seen") == 20
        with pytest.raises(DocumentTooLargeError, match=_TOO_MUCH):
            convert(*build(2_000))

    @pytest.mark.timing
    @pytest.mark.parametrize("build", [
        lambda: (_deck(2_500, 250, 40), "a.pptx"),
        lambda: (_epub(_switch(f"<b{_own(40)}>seen</b>", "") * 2_500, *_hidden(250)), "a.epub"),
        lambda: (_epub(_nested(100, "<i/>" * 800_000)), "a.epub"),
        lambda: (_epub(_switch("<b>" + '<x xmlns="http://www.w3.org/1999/xhtml"/>' * 250_000 + "</b>", "")), "a.epub"),
        lambda: (_epub(_nested(50, f"<b{_own(1_000)}/>") * 200, *_hidden(30)), "a.epub"),
    ], ids=["pptx", "epub", "nested", "repeated", "nested-few-around"])
    def test_time_until_it_is_refused(self, build):
        data, filename = build()

        def refused():
            with pytest.raises(DocumentTooLargeError):
                convert(data, filename)

        assert fastest(refused, runs=1) < allowed(4.0)   # 4 to 21 s; libxml2 2.12 takes 3 of them to parse the first two
