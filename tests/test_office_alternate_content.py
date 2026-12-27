"""Which branch of an `mc:AlternateContent` is read: the one the document shows, not always the first."""

from io import BytesIO
import zipfile

from lxml import etree
import pytest

from opendockit import ConvertOptions, convert
from opendockit.exceptions import DocumentTooLargeError
from opendockit.extractors import _alternate_content as alternate_content
from opendockit.extractors._alternate_content import _UNDERSTOOD, settle_alternate_content
from tests import builder
from tests.test_office import _docx_with_body
from tests.test_office_comments import _commented, _docx_with_comments
from tests.test_office_scaling_and_note_order import _docx_with_notes
from tests.timing import Fastest, allowed, fastest


_MC = "http://schemas.openxmlformats.org/markup-compatibility/2006"
_W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_W14 = 'xmlns:w14="http://schemas.microsoft.com/office/word/2010/wordml" Requires="w14"'
# A namespace no program knows, one made up under Microsoft's own address, one of another office program, and the prefix of
# a known namespace bound to another
_UNKNOWN = 'xmlns:x99="http://mirage.invalid/ns2099" Requires="x99"'
_FORGED = 'xmlns:w17="http://schemas.microsoft.com/office/word/2099/wordml" Requires="w17"'
_OTHER_PROGRAM = 'xmlns:wpsCustomData="http://www.wps.cn/officeDocument/2013/wpsCustomData" Requires="wpsCustomData"'
_REBOUND = 'xmlns:wps="http://mirage.invalid/shape" Requires="wps"'
_NOT_UNDERSTOOD = (_UNKNOWN, _FORGED, _OTHER_PROGRAM, _REBOUND)


def _run(text: str) -> str:
    return f'<w:r><w:t xml:space="preserve">{text}</w:t></w:r>'


def _p(text: str) -> str:
    return f"<w:p>{_run(text)}</w:p>"


def _alternate(*choices: tuple[str, str], fallback: str | None = None) -> str:
    """An mc:AlternateContent of choices (attributes, content) and a fallback."""
    inside = "".join(f"<mc:Choice {attributes}>{content}</mc:Choice>" for attributes, content in choices)
    inside += f"<mc:Fallback>{fallback}</mc:Fallback>" if fallback is not None else ""
    return f"<mc:AlternateContent>{inside}</mc:AlternateContent>"


def _text(body: str) -> str:
    return convert(_docx_with_body(body), "a.docx").text


def _docx_written(body: str) -> bytes:
    """A document whose body is these characters. Built as a tree (`_docx_with_body`), an element loses every binding that
    the elements around it already hold, so a body that binds a prefix again has to be written."""
    def write(xml: str) -> str:
        return xml[:xml.index("<w:body>") + len("<w:body>")] + body + xml[xml.index("<w:sectPr"):]

    return builder.zip_with(_docx_with_body("<w:p/>"), edit={"word/document.xml": write})


def _element(xml: str) -> etree._Element:
    return etree.fromstring(f'<w:body xmlns:w="{_W}" xmlns:mc="{_MC}">{xml}</w:body>')


def _read(alternate: etree._Element) -> str | None:
    """The text of the branch left to be read of a settled mc:AlternateContent; None when nothing is."""
    choices = alternate.findall(f"{{{_MC}}}Choice")
    assert len(choices) <= 1
    return "".join(choices[0].itertext()) if choices else None


def _shown(xml: str) -> list[str | None]:
    """What is left to be read of each mc:AlternateContent of a body, once it is settled."""
    body = _element(xml)
    settle_alternate_content(body)
    return [_read(alternate) for alternate in body.iter(f"{{{_MC}}}AlternateContent")]


class TestBranchThatIsShown:
    """The first `mc:Choice` was read whatever it required. Word reads the first choice whose required namespaces it all
    understands, and the fallback when there is none: a document whose choice requires a namespace nobody knows shows its
    fallback to the person and gave its choice to the reader. The cases here were opened in Word (16.118 for Mac), which
    showed the branch the test names; where Word does not open the document, the test says so."""

    def test_choice_of_a_known_namespace_is_shown(self):
        assert _shown(_alternate((_W14, _p("choice")), fallback=_p("fallback"))) == ["choice"]

    @pytest.mark.parametrize("attributes", _NOT_UNDERSTOOD)
    def test_choice_of_a_namespace_that_is_not_understood_gives_way_to_the_fallback(self, attributes):
        assert _shown(_alternate((attributes, _p("choice")), fallback=_p("fallback"))) == ["fallback"]

    def test_every_required_namespace_has_to_be_understood(self):
        both = ('xmlns:w14="http://schemas.microsoft.com/office/word/2010/wordml" xmlns:x99="http://mirage.invalid/ns2099" '
                'Requires="w14 x99"')

        assert _shown(_alternate((both, _p("choice")), fallback=_p("fallback"))) == ["fallback"]

    def test_prefix_bound_to_nothing_beside_one_that_is_not_understood_does_not_make_the_choice_shown(self):
        beside = 'xmlns:x99="http://mirage.invalid/ns2099" Requires="zz x99"'

        assert _shown(_alternate((beside, _p("choice")), fallback=_p("fallback"))) == ["fallback"]

    def test_first_choice_that_is_understood_is_shown(self):
        alternate = _alternate((_UNKNOWN, _p("first")), (_W14, _p("second")), (_W14, _p("third")), fallback=_p("fallback"))

        assert _shown(alternate) == ["second"]

    def test_nothing_is_shown_without_a_choice_understood_or_a_fallback(self):
        assert _shown(_alternate((_UNKNOWN, _p("choice")))) == [None]

    def test_first_of_two_fallbacks_is_the_one(self):
        two = _alternate((_UNKNOWN, _p("choice")), fallback=_p("first")).replace(
            "</mc:AlternateContent>", f"<mc:Fallback>{_p('second')}</mc:Fallback></mc:AlternateContent>")

        assert _shown(two) == ["first"]

    @pytest.mark.parametrize("attributes", ["", 'Requires=""', 'Requires="zz"', 'Requires="wps"'])
    def test_prefix_bound_to_no_namespace_is_passed_over(self, attributes):
        """Word does not open a document whose choice has no `Requires` or requires a prefix bound to nothing: there is no
        shown branch to follow, and what a hand-written document means is its choice."""
        assert _shown(_alternate((attributes, _p("choice")), fallback=_p("fallback"))) == ["choice"]

    def test_prefix_names_the_namespace_bound_where_the_choice_stands(self):
        """The same prefix is the known namespace in one place and another one under an element that binds it again."""
        known, other = "http://schemas.microsoft.com/office/word/2010/wordml", "http://mirage.invalid/ns2099"
        one = _alternate(('Requires="w14"', _p("choice")), fallback=_p("fallback"))
        table = f'<w:tbl><w:tr><w:tc xmlns:w14="{other}">{one}</w:tc><w:tc>{one}</w:tc></w:tr></w:tbl>'
        body = etree.fromstring(f'<w:body xmlns:w="{_W}" xmlns:mc="{_MC}" xmlns:w14="{known}">{one}{table}{one}</w:body>')

        settle_alternate_content(body)

        assert [_read(alternate) for alternate in body.iter(f"{{{_MC}}}AlternateContent")] == [
            "choice", "fallback", "choice", "choice"]

    def test_prefix_bound_again_inside_an_element_is_what_it_was_after_the_element(self):
        """A prefix that is not understood on the body, bound to a known namespace in one cell: after the cell it is the
        one of the body again, not a prefix bound to nothing, which would be passed over."""
        known, other = "http://schemas.microsoft.com/office/word/2010/wordml", "http://mirage.invalid/ns2099"
        one = _alternate(('Requires="x99"', _p("choice")), fallback=_p("fallback"))
        table = f'<w:tbl><w:tr><w:tc xmlns:x99="{known}">{one}</w:tc><w:tc>{one}</w:tc></w:tr></w:tbl>'
        body = etree.fromstring(f'<w:body xmlns:w="{_W}" xmlns:mc="{_MC}" xmlns:x99="{other}">{table}{one}</w:body>')

        settle_alternate_content(body)

        assert [_read(alternate) for alternate in body.iter(f"{{{_MC}}}AlternateContent")] == ["choice", "fallback", "fallback"]

    def test_choice_that_is_not_a_child_of_the_element_is_not_one_of_its_choices(self):
        stray = f'<w:hyperlink><mc:Choice {_W14}>{_run("stray")}</mc:Choice></w:hyperlink>'
        body = _element("<w:p>" + _alternate((_UNKNOWN, _run("choice")), fallback=_run("fallback ") + stray) + "</w:p>")

        settle_alternate_content(body)

        assert [(branch.tag.rpartition("}")[2], "".join(branch.itertext())) for branch in body[0][0]] == [
            ("Choice", "fallback stray")]

    def test_prefix_bound_above_the_part_of_the_document_that_is_read_counts(self):
        document = etree.fromstring(
            f'<w:document xmlns:w="{_W}" xmlns:mc="{_MC}" xmlns:x99="http://mirage.invalid/ns2099"><w:body>'
            + _alternate(('Requires="x99"', _p("choice")), fallback=_p("fallback")) + "</w:body></w:document>")

        settle_alternate_content(document[0])

        assert _read(document[0][0]) == "fallback"

    def test_prefix_bound_on_a_choice_that_is_not_shown_is_bound_no_longer_after_it(self):
        bound = 'xmlns:w14="http://mirage.invalid/ns2099" Requires="w14"'
        document = etree.fromstring(
            f'<w:document xmlns:w="{_W}" xmlns:mc="{_MC}" xmlns:w14="http://schemas.microsoft.com/office/word/2010/wordml">'
            "<w:body>" + _alternate((bound, _p("first")), ('Requires="w14"', _p("second")), fallback=_p("fallback"))
            + _alternate(('Requires="w14"', _p("choice")), fallback=_p("fallback")) + "</w:body></w:document>")

        settle_alternate_content(document[0])

        assert [_read(alternate) for alternate in document[0]] == ["second", "choice"]

    def test_namespaces_office_writes_are_understood(self):
        """The namespaces Word, Excel and PowerPoint require in the files they write: one that falls out of the table sends
        every text box, chart or symbol of real documents to its fallback."""
        office = "http://schemas.microsoft.com/office/"
        written = ("word/2010/wordprocessingShape", "word/2010/wordprocessingGroup", "word/2010/wordprocessingCanvas",
                   "word/2010/wordprocessingInk", "word/2010/wordprocessingDrawing", "word/2010/wordml", "word/2012/wordml",
                   "word/2015/wordml/symex", "drawing/2014/chartex", "drawing/2015/9/8/chartex", "drawing/2015/10/21/chartex",
                   "drawing/2016/5/10/chartex", "drawing/2007/8/2/chart", "drawing/2010/main", "drawing/2016/ink",
                   "drawing/2017/model3d", "powerpoint/2010/main", "spreadsheetml/2009/9/main", "spreadsheetml/2010/11/main")

        assert {office + name for name in written} <= _UNDERSTOOD
        assert "urn:schemas-microsoft-com:vml" in _UNDERSTOOD

    def test_namespaces_word_does_not_take_are_not_understood(self):
        # Office for Mac writes a picture in two formats, the choice requiring this namespace: Word shows the fallback
        assert "http://schemas.microsoft.com/office/mac/drawingml/2008/main" not in _UNDERSTOOD
        assert "http://www.wps.cn/officeDocument/2013/wpsCustomData" not in _UNDERSTOOD


class TestSettledTree:
    """`settle_alternate_content` leaves of each element the branch that is shown as its only choice, in the copy being read,
    and moves nothing."""

    def test_alternate_content_office_writes_is_not_touched(self):
        body = _element(_p("before") + _alternate((_W14, _p("choice")), fallback=_p("fallback")) + _p("after"))
        before = etree.tostring(body)

        settle_alternate_content(body)

        assert etree.tostring(body) == before

    def test_part_without_alternate_content_is_not_walked(self, monkeypatch):
        monkeypatch.setattr(etree, "iterwalk", None)

        settle_alternate_content(_element(_p("one") + _p("two")))

    def test_only_the_children_that_hold_alternate_content_are_walked(self, monkeypatch):
        """A real document of 253,000 elements has four: walking all of it for them cost 60 ms of the 130 ms that reading
        its first lines takes."""
        walked = []
        iterwalk = etree.iterwalk
        monkeypatch.setattr(etree, "iterwalk", lambda element, **options: walked.append(element) or iterwalk(element, **options))
        inline = "<w:p><w:r>" + _alternate((_UNKNOWN, _run("choice")), fallback=_run("fallback")) * 2 + "</w:r></w:p>"
        body = _element(_p("one") + inline + _p("two") * 3 + _alternate((_UNKNOWN, _p("choice")), fallback=_p("fallback")) + _p("three"))

        settle_alternate_content(body)

        assert walked == [body[1], body[5]]
        assert "".join(body.itertext()) == "onefallbackfallbacktwotwotwofallbackthree"

    def test_alternate_content_after_a_child_whose_own_was_taken_out_is_settled(self):
        """What is looked for next is past the child being changed: an element inside a choice that was taken out leads
        nowhere."""
        inner = _alternate((_UNKNOWN, _run("inner choice")), fallback=_run("inner"))
        first = "<w:p>" + _alternate((_UNKNOWN, inner * 3), (_W14, inner)) + inner + "</w:p>"
        later = "<w:tbl><w:tr><w:tc><w:p>" + _alternate((_UNKNOWN, _run("choice")), fallback=_run("later")) + "</w:p></w:tc></w:tr></w:tbl>"
        body = _element(first + _p("between") + later + _alternate((_UNKNOWN, _p("choice")), fallback=_p("last")))

        settle_alternate_content(body)

        assert "".join(body.itertext()) == "innerinnerbetweenlaterlast"

    def test_alternate_content_that_is_the_root_is_settled(self):
        document = etree.fromstring(
            f'<w:body xmlns:w="{_W}" xmlns:mc="{_MC}">' + _alternate((_UNKNOWN, _p("choice")), fallback=_p("fallback")) + "</w:body>")

        settle_alternate_content(document[0])

        assert "".join(document.itertext()) == "fallback"

    def test_fallback_that_is_shown_is_the_choice_of_its_element(self):
        body = _element(_p("before") + _alternate((_UNKNOWN, _p("choice")), fallback=_p("one") + _p("two")) + _p("after"))

        settle_alternate_content(body)

        assert [child.tag.rpartition("}")[2] for child in body[1]] == ["Choice"]
        assert ["".join(block.itertext()) for block in body] == ["before", "onetwo", "after"]

    def test_fallback_beside_a_choice_that_is_shown_stays(self):
        """The picture of a chart whose values cannot be read is its fallback."""
        body = _element(_alternate((_UNKNOWN, _p("first")), (_W14, _p("second")), fallback=_p("fallback")))

        settle_alternate_content(body)

        assert [(branch.tag.rpartition("}")[2], "".join(branch.itertext())) for branch in body[0]] == [
            ("Choice", "second"), ("Fallback", "fallback")]

    def test_choices_other_than_the_one_shown_are_taken_out(self):
        """Word shows the first choice it understands, and what reads a paragraph takes every choice it meets."""
        body = _element(_alternate((_UNKNOWN, _p("first")), (_W14, _p("second")), (_W14, _p("third")), fallback=_p("fallback")))

        settle_alternate_content(body)

        assert "".join(body.itertext()) == "secondfallback"

    def test_element_that_shows_nothing_holds_nothing(self):
        body = _element(_p("before") + _alternate((_UNKNOWN, _p("choice"))) + _p("after"))

        settle_alternate_content(body)

        assert "".join(body.itertext()) == "beforeafter"

    def test_element_without_a_branch_is_left(self):
        body = _element(_p("before") + "<mc:AlternateContent/>" + _p("after"))
        before = etree.tostring(body)

        settle_alternate_content(body)

        assert etree.tostring(body) == before

    def test_alternate_content_inside_a_branch_that_is_shown_is_settled_too(self):
        inner = _alternate((_FORGED, _p("inner choice")), fallback=_p("inner fallback"))
        deeper = _alternate((_W14, _p("deep choice") + _alternate((_UNKNOWN, _p("deepest choice")), fallback=_p("deepest fallback"))))
        body = _element(_alternate((_UNKNOWN, _p("outer choice")), fallback=_p("outer fallback") + inner + deeper))

        settle_alternate_content(body)

        assert "".join(body.itertext()) == "outer fallbackinner fallbackdeep choicedeepest fallback"

    def test_choice_that_is_not_shown_is_not_walked_into(self):
        inner = _alternate((_UNKNOWN, _p("inner choice")), fallback=_p("inner fallback"))
        body = _element(_alternate((_UNKNOWN, inner), fallback=_p("fallback")))
        inside = body[0][0][0]

        settle_alternate_content(body)

        assert "".join(body.itertext()) == "fallback"
        assert [branch.tag.rpartition("}")[2] for branch in inside] == ["Choice", "Fallback"]

    @pytest.mark.parametrize("on_the_fallback", [False, True])
    def test_prefix_bound_on_the_element_around_is_the_one_an_element_inside_its_fallback_requires(self, on_the_fallback):
        """Nothing is moved out of the element or the fallback that binds a prefix: an element inside, asked after such a
        move, required a prefix bound to nothing and its choice was read."""
        binding = 'xmlns:x99="http://mirage.invalid/ns2099"'
        inner = _alternate(('Requires="x99"', _p("inner choice")), fallback=_p("inner fallback"))
        outer = _alternate((_FORGED, _p("outer choice")), fallback=inner)
        tag = "<mc:Fallback" if on_the_fallback else "<mc:AlternateContent"
        body = _element(outer.replace(tag, f"{tag} {binding}", 1))

        settle_alternate_content(body)

        assert "".join(body.itertext()) == "inner fallback"

    def test_known_prefix_bound_to_another_namespace_around_the_element_is_not_the_known_one_inside_its_fallback(self):
        known = 'xmlns:w14="http://schemas.microsoft.com/office/word/2010/wordml"'
        inner = _alternate(('Requires="w14"', _p("inner choice")), fallback=_p("inner fallback"))
        outer = _alternate(('Requires="w14"', _p("outer choice")), fallback=inner).replace(
            "<mc:AlternateContent", '<mc:AlternateContent xmlns:w14="http://mirage.invalid/ns2099"', 1)
        body = etree.fromstring(f'<w:body xmlns:w="{_W}" xmlns:mc="{_MC}" {known}>{outer}</w:body>')

        settle_alternate_content(body)

        assert "".join(body.itertext()) == "inner fallback"

    def test_part_settled_a_second_time_is_the_same(self):
        """One header part can be named as a header and as a footer, and is then settled twice."""
        inner = _alternate(('Requires="w14"', _p("inner choice")), fallback=_p("inner fallback"))
        outer = _alternate(('Requires="x99"', _p("outer choice")), fallback=inner).replace(
            "<mc:AlternateContent", '<mc:AlternateContent xmlns:x99="http://mirage.invalid/ns2099" '
                                    'xmlns:w14="http://mirage.invalid/ns2099"', 1)
        body = _element(outer + _alternate((_UNKNOWN, _p("choice")), fallback=_p("fallback")))
        settle_alternate_content(body)
        once = etree.tostring(body)

        settle_alternate_content(body)

        assert etree.tostring(body) == once
        assert "".join(body.itertext()) == "inner fallbackfallback"

    def test_fallback_that_states_requirements_is_still_shown_when_the_part_is_settled_again(self):
        """`Requires` means nothing on a fallback. Kept on the one that was named a choice, it made the second settling
        take the branch out: a header named as a header and as a footer gave its text once."""
        stated = _alternate((_UNKNOWN, _p("choice")), fallback=_p("fallback")).replace(
            "<mc:Fallback>", '<mc:Fallback xmlns:x98="http://mirage.invalid/ns2098" Requires="x98">')
        body = _element(stated)

        settle_alternate_content(body)
        settle_alternate_content(body)

        assert "".join(body.itertext()) == "fallback"

    def test_same_requirements_are_judged_once_while_the_same_prefixes_are_bound(self, monkeypatch):
        judged = []
        understood = alternate_content._understood
        monkeypatch.setattr(alternate_content, "_understood", lambda required, namespaces: judged.append(required) or understood(
            required, namespaces))
        body = etree.fromstring(
            f'<w:body xmlns:w="{_W}" xmlns:mc="{_MC}" xmlns:w14="http://schemas.microsoft.com/office/word/2010/wordml"><w:p>'
            + _alternate(('Requires="w14"', _run("choice"))) * 3 + "</w:p></w:body>")

        settle_alternate_content(body)

        assert len(judged) == 1

    def test_answers_kept_are_bounded(self, monkeypatch):
        """300,000 different `Requires` in one paragraph were 19 MB of answers."""
        monkeypatch.setattr(alternate_content, "_MOST_ANSWERS", 2)
        judged = []
        understood = alternate_content._understood
        monkeypatch.setattr(alternate_content, "_understood", lambda required, namespaces: judged.append(required) or understood(
            required, namespaces))
        required = ("w14", "w14 w14", "x99", "w14")
        body = etree.fromstring(
            f'<w:body xmlns:w="{_W}" xmlns:mc="{_MC}" xmlns:w14="http://schemas.microsoft.com/office/word/2010/wordml" '
            'xmlns:x99="http://mirage.invalid/ns2099"><w:p>'
            + "".join(_alternate((f'Requires="{one}"', _run("choice")), fallback=_run("fallback")) for one in required)
            + "</w:p></w:body>")

        settle_alternate_content(body)

        assert judged == list(required)
        assert [_read(alternate) for alternate in body.iter(f"{{{_MC}}}AlternateContent")] == ["choice", "choice", "fallback", "choice"]


class TestPrefixesBoundInARow:
    """lxml hands the bindings of one element out from the front of a list, at the square of their number: a paragraph of
    1 MB that binds 200,000 prefixes around one emoji took 4.8 s to settle, for a conversion of 0.1 s. Past what any program
    writes, the document has too much markup."""

    @staticmethod
    def _paragraph(bound: int, inside: str) -> str:
        return "<w:p " + " ".join(f'xmlns:n{number}="http://mirage.invalid/{number}"' for number in range(bound)) + f">{inside}</w:p>"

    def test_document_binding_more_than_the_limit_around_alternate_content_is_too_much_markup(self):
        emoji = "<w:r>" + _alternate(('Requires="w14"', "<w:t>choice</w:t>"), fallback="<w:t>fallback</w:t>") + "</w:r>"
        limit = alternate_content._MOST_BOUND_IN_A_ROW

        assert convert(_docx_written(self._paragraph(limit, emoji)), "a.docx").text == "choice"
        with pytest.raises(DocumentTooLargeError, match="^The document has too much markup to convert.$"):
            convert(_docx_written(self._paragraph(limit + 1, emoji)), "a.docx")

    def test_limit_is_far_above_what_word_binds(self):
        assert alternate_content._MOST_BOUND_IN_A_ROW >= 16 * 37  # the root Word writes binds 37

    def test_prefixes_bound_where_there_is_no_alternate_content_are_not_counted(self):
        """Only a child of the body that holds alternate content is walked."""
        many = self._paragraph(alternate_content._MOST_BOUND_IN_A_ROW + 1, _run("plain"))
        emoji = "<w:p><w:r>" + _alternate(('Requires="w14"', "<w:t>choice</w:t>"), fallback="<w:t>fallback</w:t>") + "</w:r></w:p>"

        assert convert(_docx_written(many + emoji), "a.docx").text == "plain\n\nchoice"

    def test_bindings_of_elements_one_after_the_other_are_not_in_a_row(self):
        each = self._paragraph(600, "<w:r>" + _alternate(('Requires="w14"', "<w:t>a</w:t>"), fallback="<w:t>b</w:t>") + "</w:r>")
        body = etree.fromstring(f'<w:body xmlns:w="{_W}" xmlns:mc="{_MC}" xmlns:w14="http://schemas.microsoft.com/office/word/2010/wordml">'
                                f"<w:tbl><w:tr><w:tc>{each * 4}</w:tc></w:tr></w:tbl></w:body>")

        settle_alternate_content(body)

        assert "".join(body.itertext()) == "ab" * 4


class TestDocxAlternateContent:
    """A paragraph or table inside an `mc:AlternateContent` that stands among the blocks of the body was not read at all, and
    inside a paragraph the first choice was read whatever it required: of 'Approved amount: USD 1,200' shown by Word, the
    text had nothing, or the 'USD 9,900' of the branch Word does not show."""

    def test_blocks_inside_alternate_content_are_read(self):
        table = ("<w:tbl><w:tr><w:tc>" + _p("Item") + "</w:tc><w:tc>" + _p("Amount") + "</w:tc></w:tr><w:tr><w:tc>" + _p("Fee")
                 + "</w:tc><w:tc>" + _p("1,200") + "</w:tc></w:tr></w:tbl>")
        body = _p("Decision") + _alternate((_W14, _p("Approved amount: USD 1,200") + table), fallback=_p("Approved amount: USD 9,900"))

        assert _text(body + _p("Signed")) == ("Decision\n\nApproved amount: USD 1,200\n\n| Item | Amount |\n| --- | --- |\n"
                                               "| Fee | 1,200 |\n\nSigned")

    @pytest.mark.parametrize("attributes", _NOT_UNDERSTOOD)
    def test_block_of_a_choice_that_is_not_understood_is_not_read(self, attributes):
        body = _p("Decision") + _alternate((attributes, _p("Approved amount: USD 9,900")), fallback=_p("Approved amount: USD 1,200"))

        assert _text(body) == "Decision\n\nApproved amount: USD 1,200"

    @pytest.mark.parametrize("attributes", _NOT_UNDERSTOOD)
    def test_runs_of_a_choice_that_is_not_understood_are_not_read(self, attributes):
        inside = _alternate((attributes, _run("USD 9,900")), fallback=_run("USD 1,200"))
        in_a_run = "<w:r>" + _alternate((attributes, "<w:t>net</w:t>"), fallback="<w:t>gross</w:t>") + "</w:r>"

        assert _text("<w:p>" + _run("Approved amount: ") + inside + _run(" ") + in_a_run + "</w:p>") == "Approved amount: USD 1,200 gross"

    def test_runs_of_a_choice_that_is_understood_are_read_and_its_fallback_is_not(self):
        inside = _alternate((_W14, _run("USD 1,200")), fallback=_run("USD 9,900"))

        assert _text("<w:p>" + _run("Approved amount: ") + inside + "</w:p>") == "Approved amount: USD 1,200"

    def test_second_choice_that_is_understood_is_not_read_beside_the_first(self):
        """Inside a paragraph every choice was read: 'USD 1,200' of the choice Word shows, then 'USD 9,900' of the next."""
        inside = _alternate((_W14, _run("USD 1,200")), (_W14, _run(" (USD 9,900)")), fallback=_run("USD 500"))
        block = _alternate((_W14, _p("Due in 30 days")), (_W14, _p("Due in 90 days")), fallback=_p("Due at once"))

        assert _text("<w:p>" + _run("Approved amount: ") + inside + "</w:p>" + block) == "Approved amount: USD 1,200\n\nDue in 30 days"

    def test_alternate_content_inside_a_fallback_that_is_shown_requires_the_prefix_bound_around_it(self):
        inner = _alternate(('Requires="x99"', _run("USD 9,900")), fallback=_run("USD 1,200"))
        outer = _alternate(('Requires="x99"', _run("USD 7,700")), fallback=inner).replace(
            "<mc:AlternateContent", '<mc:AlternateContent xmlns:x99="http://mirage.invalid/ns2099"', 1)

        assert _text("<w:p>" + _run("Approved amount: ") + outer + "</w:p>") == "Approved amount: USD 1,200"

    def test_alternate_content_that_shows_nothing_leaves_the_text_around_it(self):
        inside = "<w:p>" + _run("Af") + _alternate((_UNKNOWN, _run("x"))) + _run("ter") + "</w:p>"
        body = _p("Before") + _alternate((_UNKNOWN, _p("Not shown"))) + inside

        assert _text(body) == "Before\n\nAfter"

    def test_cell_of_a_table_follows_the_same_rule(self):
        cell = _alternate((_UNKNOWN, _p("9,900")), fallback=_p("1,200"))
        row = _alternate((_FORGED, "<w:tr><w:tc>" + _p("Hidden fee") + "</w:tc><w:tc>" + _p("500") + "</w:tc></w:tr>"), fallback="")
        table = ("<w:tbl><w:tr><w:tc>" + _p("Item") + "</w:tc><w:tc>" + _p("Amount") + "</w:tc></w:tr><w:tr><w:tc>" + _p("Fee")
                 + "</w:tc><w:tc>" + cell + "</w:tc></w:tr>" + row + "</w:tbl>")

        assert _text(table) == "| Item | Amount |\n| --- | --- |\n| Fee | 1,200 |"

    def test_text_box_of_a_choice_that_is_not_understood_is_read_from_the_fallback(self):
        def box(text: str) -> str:
            return ('<w:pict><v:shape xmlns:v="urn:schemas-microsoft-com:vml"><v:textbox><w:txbxContent>'
                    f"{_p(text)}</w:txbxContent></v:textbox></v:shape></w:pict>")

        boxes = _alternate((_UNKNOWN, box("Payment in 90 days")), fallback=box("Payment in 30 days"))
        body = "<w:p>" + _run("Terms") + "<w:r>" + boxes + "</w:r></w:p>"
        vml = 'xmlns:v="urn:schemas-microsoft-com:vml" Requires="v"'
        two = _alternate((vml, box("Payment in 30 days")), (vml, box("Payment in 90 days")), fallback=box("Payment in 60 days"))

        assert _text(body) == "Terms\n\nPayment in 30 days"
        assert _text("<w:p>" + _run("Terms") + "<w:r>" + two + "</w:r></w:p>") == "Terms\n\nPayment in 30 days"

    def test_footnote_follows_the_same_rule(self):
        note = "see " + "</w:t></w:r>" + _alternate((_UNKNOWN, _run("clause 9")), fallback=_run("clause 2")) + '<w:r><w:t xml:space="preserve">'
        body = '<w:p><w:r><w:t>Terms</w:t></w:r><w:r><w:footnoteReference w:id="2"/></w:r></w:p>'
        data = builder.zip_with(_docx_with_notes(body, {"2": "NOTE"}), edit={
            "word/footnotes.xml": lambda xml: xml.replace("<w:footnotes ", f'<w:footnotes xmlns:mc="{_MC}" ').replace("NOTE", note)})

        assert convert(data, "a.docx").text == "Terms[^1]\n\n[^1]: see clause 2"

    def test_comment_follows_the_same_rule(self):
        comment = ('<w:comment w:id="0" w:author="Kim"><w:p>' + _run("pay ") + _alternate((_FORGED, _run("late")), fallback=_run("now"))
                   + "</w:p></w:comment>")
        data = _docx_with_comments(_commented("0", "The ", "fee", " is due."), comment)

        assert convert(data, "a.docx").text == 'The fee is due.\n\n> Comment(Kim, on "fee"): pay now'

    def test_words_a_comment_is_on_are_those_of_the_choice_that_is_shown(self):
        ranged = ('<w:p><w:commentRangeStart w:id="0"/>' + _run("fee of ") + _alternate(
            (_W14, _run("USD 1,200")), (_W14, _run(" or USD 9,900")), fallback=_run("USD 500"))
            + '<w:commentRangeEnd w:id="0"/><w:r><w:commentReference w:id="0"/></w:r></w:p>')
        comment = '<w:comment w:id="0" w:author="Kim"><w:p>' + _run("agreed") + "</w:p></w:comment>"

        assert convert(_docx_with_comments(ranged, comment), "a.docx").text == (
            'fee of USD 1,200\n\n> Comment(Kim, on "fee of USD 1,200"): agreed')

    def test_header_follows_the_same_rule(self):
        from docx import Document

        document = Document()
        document.sections[0].header.paragraphs[0].text = "HEADER"
        document.add_paragraph("Body")
        buffer = BytesIO()
        document.save(buffer)
        shown = "</w:t></w:r>" + _alternate((_UNKNOWN, _run("Draft 9")), fallback=_run("Final 2")) + "<w:r><w:t>"
        header = next(name for name in zipfile.ZipFile(BytesIO(buffer.getvalue())).namelist() if name.startswith("word/header"))
        data = builder.zip_with(buffer.getvalue(), edit={header: lambda xml: xml.replace("HEADER", shown)})

        assert convert(data, "a.docx", ConvertOptions(include_headers_footers=True)).text.split("\n\n") == ["Final 2", "Body"]

    def test_picture_office_for_mac_wrote_in_two_formats_is_the_one_word_shows(self):
        """Office for Mac keeps a pasted drawing as a PDF in a choice requiring its own namespace and as a PNG in the fallback.
        Word shows the fallback (the namespace is one it does not take a choice for, on the Mac either); the PDF was taken,
        which is no picture here: the document lost the picture and warned of an unreadable one."""
        mac = 'xmlns:ma="http://schemas.microsoft.com/office/mac/drawingml/2008/main" Requires="ma"'
        fill = '<pic:blipFill><a:blip r:embed="{}"/><a:stretch><a:fillRect/></a:stretch></pic:blipFill>'
        relationship = ('<Relationship Id="rIdPdf" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" '
                        'Target="media/drawing.pdf"/>')
        data = builder.zip_with(builder.docx_with_images(), edit={
            "word/document.xml": lambda xml: xml.replace(
                fill.format("rId9"), _alternate((mac, fill.format("rIdPdf")), fallback=fill.format("rId9")), 1),
            "word/_rels/document.xml.rels": lambda xml: xml.replace("</Relationships>", relationship + "</Relationships>"),
            "[Content_Types].xml": lambda xml: xml.replace("</Types>", '<Default Extension="pdf" ContentType="application/pdf"/></Types>'),
        }, add={"word/media/drawing.pdf": "%PDF-1.4 a drawing"})

        result = convert(data, "a.docx", ConvertOptions(extract_images=True))

        assert [image.data for image in result.images] == [image.data for image in convert(
            builder.docx_with_images(), "a.docx", ConvertOptions(extract_images=True)).images]
        assert result.warnings == []

    def test_note_reference_of_a_branch_that_is_not_shown_takes_no_number(self):
        hidden = '<w:r><w:footnoteReference w:id="2"/></w:r>'
        shown = '<w:r><w:footnoteReference w:id="3"/></w:r>'
        body = "<w:p>" + _run("Terms") + _alternate((_UNKNOWN, hidden), fallback=shown) + "</w:p>"

        text = convert(_docx_with_notes(body, {"2": "not shown", "3": "shown"}), "a.docx").text

        assert text == "Terms[^1]\n\n[^1]: shown"


class TestChildrenTheParagraphWalkReadsWhereTheyStand:
    """`_docx_runs._CHARACTERS` names the children `_ParagraphReader.character` reads, and any other child is told from them
    at once: one missing from it would be walked into and lost without a word."""

    def test_tabs_breaks_and_hyphens_are_written(self):
        runs = ("<w:r><w:t>a</w:t><w:tab/><w:t>b</w:t><w:ptab/><w:t>c</w:t><w:noBreakHyphen/><w:t>d</w:t></w:r>"
                "<w:r><w:t>e</w:t><w:cr/><w:t>f</w:t><w:br/><w:t>g</w:t></w:r>")

        assert _text(f"<w:p>{runs}</w:p>") == "a b c-de\nf\ng"


@pytest.mark.timing
class TestTimeOfSettling:
    """Settling costs one pass over the children of the root that hold alternate content (what one element may bind is
    bounded: `TestPrefixesBoundInARow`). Each of these took four times the time for twice the document in a version that
    asked each choice for the namespaces in scope and moved or removed whole branches: 67 s for 216 KB with 32,000 prefixes
    and 32,000 choices, 20 s for one branch of 400,000 children that is not shown."""

    @staticmethod
    def _settling(document: str) -> float:
        """Seconds of the fastest settling of the body of a document written as these characters, parsed anew each time
        outside what is timed. A whole conversion also parses the part: on the Windows runner with Python 3.11 that took
        ten times as long for four times the prefixes and choices, three runs in a row (1.1 s where the others take 0.06 s),
        which a bound on the conversion took for the settling."""
        timer = Fastest()
        for _ in timer:
            body = etree.fromstring(document)[0]
            with timer:
                settle_alternate_content(body)
        return timer.seconds

    @staticmethod
    def _many_prefixes(count: int, *, in_one_element: bool) -> str:
        prefixes = " ".join(f'xmlns:n{number}="http://mirage.invalid/{number}"' for number in range(count))
        one = _alternate(('Requires="w14"', _run("a")), fallback=_run("b")) * count
        if in_one_element:
            one = _alternate(*((_UNKNOWN, _run("a")) for _ in range(count)), fallback=_run("b"))
        return (f'<w:document xmlns:w="{_W}" xmlns:mc="{_MC}" xmlns:w14="http://schemas.microsoft.com/office/word/2010/wordml" '
                f"{prefixes}><w:body><w:p>{one}</w:p></w:body></w:document>")

    @pytest.mark.parametrize("in_one_element", [False, True])
    def test_time_does_not_grow_with_the_prefixes_times_the_choices(self, in_one_element):
        small, large = (self._many_prefixes(count, in_one_element=in_one_element) for count in (4_000, 16_000))
        body = etree.fromstring(large)[0]

        settle_alternate_content(body)

        assert "".join(body.itertext()) == ("b" if in_one_element else "ab" * 16_000)
        # asked for the namespaces in scope, each choice took 1.4 ms of the larger document: 23 s
        assert self._settling(large) < 8 * self._settling(small) + 0.02

    def test_prefixes_bound_around_the_choices_are_not_read_for_every_choice(self):
        """Sixteen elements one inside the other, each binding 60 prefixes of its own, around 4,000 choices: asked for the
        namespaces in scope, each choice built a table of 1,000 of them."""
        def nested(bound: int) -> str:
            body = "<w:p>" + _alternate(('Requires="w14"', _run("a")), fallback=_run("b")) * 4_000 + "</w:p>"
            for depth in range(16):
                prefixes = " ".join(f'xmlns:n{depth}_{number}="http://mirage.invalid/{depth}/{number}"' for number in range(bound))
                body = f"<w:customXml {prefixes}>{body}</w:customXml>"
            return (f'<w:document xmlns:w="{_W}" xmlns:mc="{_MC}" xmlns:w14="http://schemas.microsoft.com/office/word/2010/wordml">'
                    f"<w:body>{body}</w:body></w:document>")

        bare, bound = nested(0), nested(60)

        assert len(next(etree.fromstring(bound).iter(f"{{{_MC}}}Choice")).nsmap) == 16 * 60 + 3
        # 0.35 s more when each choice asks, 0.001 s when the bindings are followed
        assert self._settling(bound) < self._settling(bare) + allowed(0.05)

    @pytest.mark.parametrize("shown_first", [False, True])
    def test_branch_that_is_not_shown_costs_no_more_for_being_large(self, shown_first):
        def one_large_branch(children: int) -> bytes:
            large = (_UNKNOWN if not shown_first else _W14, "<w:r/>" * children)
            choices = ((_W14, _run("shown")), large) if shown_first else (large,)
            return _docx_with_body("<w:p>" + _alternate(*choices, fallback=_run("shown")) + "</w:p>")

        small, large = one_large_branch(25_000), one_large_branch(100_000)

        assert convert(large, "a.docx").text == "shown"
        # lxml's `remove` of the branch took 0.08 s and 1.2 s
        assert fastest(lambda: convert(large, "a.docx")) < 8 * fastest(lambda: convert(small, "a.docx")) + 0.05
        assert fastest(lambda: convert(large, "a.docx")) < allowed(1.0)
