"""Which branch of an `mc:AlternateContent` is read: the one the document shows, not always the first."""

from io import BytesIO
import re
import zipfile

from lxml import etree
import pytest

from opendockit import ConvertOptions, convert
from opendockit.exceptions import DocumentTooLargeError
from opendockit.extractors import _alternate_content as alternate_content
from opendockit.extractors._alternate_content import _UNDERSTOOD, settle_alternate_content
from tests import builder
from tests.test_office import (
    _OLE_FRAME,
    _docx_with_body,
    _pptx_with_runs,
    _pptx_with_shape_xml,
    _raw_cell,
    _raw_shape,
    _raw_table,
    _replace_picture,
    _text_run,
)
from tests.test_office_comments import _commented, _docx_with_comments
from tests.test_office_scaling_and_note_order import _docx_with_notes
from tests.test_spreadsheet import _text_box, _xlsx_with_drawing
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
        monkeypatch.setattr(alternate_content, "_understood", lambda required, *scope: judged.append(required) or understood(
            required, *scope))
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
        monkeypatch.setattr(alternate_content, "_understood", lambda required, *scope: judged.append(required) or understood(
            required, *scope))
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


_A14 = 'xmlns:a14="http://schemas.microsoft.com/office/drawing/2010/main" Requires="a14"'
_VML_REQUIRED = 'xmlns:v="urn:schemas-microsoft-com:vml" Requires="v"'


def _wrapped(*choices: tuple[str, str], fallback: str | None = None) -> str:
    """An mc:AlternateContent that binds the prefix itself, for a part whose root does not."""
    return _alternate(*choices, fallback=fallback).replace("<mc:AlternateContent>", f'<mc:AlternateContent xmlns:mc="{_MC}">', 1)


class TestPptxAlternateContent:
    """A slide read the shapes of the first `mc:Choice` whatever it required, and inside a paragraph the first branch that
    gave text. PowerPoint (16.118 for Mac) shows the first choice whose namespaces it understands and the fallback when
    there is none: a slide whose choice requires a namespace nobody knows showed one figure and gave the reader another.
    Each case here was opened in PowerPoint. What it understands is not what Word does (`UNDERSTOOD_BY_POWERPOINT`)."""

    @staticmethod
    def _slide(shape_xml: str) -> str:
        return convert(_pptx_with_shape_xml(shape_xml), "a.pptx").text.removeprefix("## Slide 1\n\n")

    @pytest.mark.parametrize("attributes", [_UNKNOWN, _FORGED, _OTHER_PROGRAM])
    def test_shape_of_a_choice_that_is_not_understood_gives_way_to_the_fallback(self, attributes):
        wrapped = _wrapped((attributes, _raw_shape("9,900")), fallback=_raw_shape("1,200"))

        assert self._slide(wrapped) == "1,200\n\n\ub4a4"

    def test_shape_of_a_choice_that_is_understood_is_read(self):
        wrapped = _wrapped((_A14, _raw_shape("choice")), fallback=_raw_shape("fallback"))

        assert self._slide(wrapped) == "choice\n\n\ub4a4"

    def test_first_of_the_choices_that_are_understood_is_read(self):
        wrapped = _wrapped((_UNKNOWN, _raw_shape("zero")), (_A14, _raw_shape("one")), (_A14, _raw_shape("two")),
                           fallback=_raw_shape("fallback"))

        assert self._slide(wrapped) == "one\n\n\ub4a4"

    def test_nothing_is_read_without_a_choice_understood_or_a_fallback(self):
        assert self._slide(_wrapped((_UNKNOWN, _raw_shape("choice")))) == "\ub4a4"

    def test_powerpoint_does_not_take_vml(self):
        """The choice of an embedded object requires it, and PowerPoint shows the picture in the fallback."""
        wrapped = _wrapped((_VML_REQUIRED, _raw_shape("choice")), fallback=_raw_shape("fallback"))

        assert self._slide(wrapped) == "fallback\n\n\ub4a4"

    def test_names_powerpoint_takes_differently_from_word(self):
        office = "http://schemas.microsoft.com/office/"
        word, powerpoint = alternate_content.UNDERSTOOD_BY_WORD, alternate_content.UNDERSTOOD_BY_POWERPOINT

        assert word - powerpoint == {"urn:schemas-microsoft-com:vml", office + "drawing/2022/imageformula"} | {
            office + "powerpoint/" + name for name in (
                "2016/4/main", "2016/tableofcontents", "2018/4/main", "2019/04/main", "2019/08/main", "2019/09/main",
                "2019/12/main", "2021/06/main", "2026/10/main/morphV2")}
        assert powerpoint - word == {office + "drawing/2021/livefeed", office + "word/2003/wordml", office + "word/2026/wordml/icanvas"}
        assert len(powerpoint) == 297
        for name in ("powerpoint/2010/main", "drawing/2010/main", "drawing/2014/chartex", "powerpoint/2012/main"):
            assert office + name in alternate_content.UNDERSTOOD_BY_POWERPOINT

    def test_ink_in_a_choice_that_is_not_shown_is_not_a_shape_that_was_skipped(self):
        """The slide is settled before what cannot be read is counted: the ink is not on the slide PowerPoint shows."""
        ink = '<p:contentPart xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" r:id="rId9"/>'

        result = convert(_pptx_with_shape_xml(_wrapped((_UNKNOWN, ink), fallback=_raw_shape("1,200"))), "a.pptx")

        assert "1,200" in result.text
        assert result.warnings == []

    def test_shape_inside_a_group_is_settled(self):
        group = ('<p:grpSp><p:nvGrpSpPr><p:cNvPr id="30" name="g"/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr><p:grpSpPr/>'
                 + _wrapped((_UNKNOWN, _raw_shape("choice")), fallback=_raw_shape("fallback")) + "</p:grpSp>")

        assert self._slide(group) == "fallback\n\n\ub4a4"

    @pytest.mark.parametrize("in_table", [False, True])
    def test_run_of_a_choice_that_is_not_understood_gives_way_to_the_fallback(self, in_table):
        wrapped = _wrapped((_UNKNOWN, _text_run("9,900")), fallback=_text_run("1,200"))

        text = convert(_pptx_with_runs(_text_run("USD ") + wrapped, in_table=in_table), "a.pptx").text

        assert text.endswith("USD 1,200")

    def test_run_of_a_choice_that_is_not_understood_is_not_read_without_a_fallback(self):
        text = convert(_pptx_with_runs(_text_run("USD ") + _wrapped((_UNKNOWN, _text_run("9,900"))) + _text_run("due")), "a.pptx").text

        assert text.endswith("USD due")

    def test_run_of_a_choice_requiring_vml_gives_way_to_the_fallback(self):
        wrapped = _wrapped((_VML_REQUIRED, _text_run("9,900")), fallback=_text_run("1,200"))

        assert convert(_pptx_with_runs(_text_run("USD ") + wrapped), "a.pptx").text.endswith("USD 1,200")

    def test_alternate_content_inside_a_fallback_that_is_shown_is_settled(self):
        inner = _wrapped((_FORGED, _text_run("inner choice")), fallback=_text_run("inner fallback"))
        wrapped = _wrapped((_UNKNOWN, _text_run("outer choice")), fallback=_text_run("outer fallback ") + inner)

        assert convert(_pptx_with_runs(wrapped), "a.pptx").text.endswith("outer fallback inner fallback")

    @pytest.mark.parametrize("attributes", [_UNKNOWN, _VML_REQUIRED])
    def test_box_on_the_notes_page_is_settled_as_powerpoint_shows_it(self, attributes):
        from pptx import Presentation

        presentation = Presentation()
        slide = presentation.slides.add_slide(presentation.slide_layouts[5])
        slide.shapes.title.text = "Title"
        slide.notes_slide.notes_text_frame.text = "note"
        wrapped = etree.fromstring(
            '<p:spTree xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" '
            'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">'
            + _wrapped((attributes, _raw_shape("9,900")), fallback=_raw_shape("1,200")) + "</p:spTree>")[0]
        slide.notes_slide.shapes._spTree.append(wrapped)
        buffer = BytesIO()
        presentation.save(buffer)

        text = convert(buffer.getvalue(), "a.pptx").text

        assert "> Speaker notes: note\n> 1,200" in text
        assert "9,900" not in text


_P14 = 'xmlns:p14="http://schemas.microsoft.com/office/powerpoint/2010/main" Requires="p14"'


def _body_shape(paragraphs: str) -> str:
    """A text box whose text body holds this XML where its paragraphs stand."""
    return _raw_shape("@").replace("<a:p><a:r><a:t>@</a:t></a:r></a:p>", paragraphs)


def _a_p(text: str) -> str:
    return f"<a:p><a:r><a:t>{text}</a:t></a:r></a:p>"


class TestPptxWrappedParagraphsRowsAndCells:
    """PowerPoint shows a paragraph, a table row or a table cell that stands inside alternate content, and a shape inside
    alternate content that is itself inside a branch. python-pptx counts only the elements themselves, so none of these was
    read: text on the slide that the reader never saw. Each case was opened in PowerPoint 16.118 for Mac."""

    @staticmethod
    def _slide(shape_xml: str) -> str:
        return convert(_pptx_with_shape_xml(shape_xml), "a.pptx").text.removeprefix("## Slide 1\n\n").removesuffix("\n\n\ub4a4")

    @pytest.mark.parametrize(("attributes", "shown"), [(_UNKNOWN, "fallback"), (_P14, "choice")])
    def test_wrapped_paragraph_that_is_shown_is_read_in_its_place(self, attributes, shown):
        body = _a_p("before") + _wrapped((attributes, _a_p("choice")), fallback=_a_p("fallback")) + _a_p("after")

        assert self._slide(_body_shape(body)) == f"before\n{shown}\nafter"

    def test_every_paragraph_of_the_branch_is_read(self):
        body = _a_p("one") + _wrapped((_P14, _a_p("two") + _a_p("three")), fallback=_a_p("other")) + _a_p("four")

        assert self._slide(_body_shape(body)) == "one\ntwo\nthree\nfour"

    def test_wrapped_paragraph_without_a_branch_shown_is_not_read(self):
        assert self._slide(_body_shape(_a_p("before") + _wrapped((_UNKNOWN, _a_p("choice"))))) == "before"

    def test_alternate_content_inside_a_wrapped_paragraph_slot_is_settled_too(self):
        inner = _wrapped((_UNKNOWN, _a_p("inner choice")), fallback=_a_p("inner fallback"))
        body = _a_p("before") + _wrapped((_P14, inner), fallback=_a_p("outer fallback"))

        assert self._slide(_body_shape(body)) == "before\ninner fallback"

    @pytest.mark.parametrize(("attributes", "shown"), [(_UNKNOWN, "fallback"), (_P14, "choice")])
    def test_wrapped_row_that_is_shown_is_a_row_of_the_table(self, attributes, shown):
        def row(text: str) -> str:
            return f'<a:tr h="1">{_raw_cell(text)}{_raw_cell("1")}</a:tr>'

        table = _raw_table([_raw_cell("name") + _raw_cell("value")]).replace(
            "</a:tbl>", _wrapped((attributes, row("choice")), fallback=row("fallback")) + row("last") + "</a:tbl>")

        assert self._slide(table) == f"| name | value |\n| --- | --- |\n| {shown} | 1 |\n| last | 1 |"

    @pytest.mark.parametrize(("attributes", "shown"), [(_UNKNOWN, "fallback"), (_P14, "choice")])
    def test_wrapped_cell_that_is_shown_is_a_cell_of_its_row(self, attributes, shown):
        wrapped = _wrapped((attributes, _raw_cell("choice")), fallback=_raw_cell("fallback"))

        table = _raw_table([_raw_cell("name") + _raw_cell("value"), _raw_cell("first") + wrapped])

        assert self._slide(table) == f"| name | value |\n| --- | --- |\n| first | {shown} |"

    @pytest.mark.parametrize(("attributes", "shown"), [(_UNKNOWN, "fallback"), (_P14, "choice")])
    def test_wrapped_paragraph_of_a_cell_that_is_shown_is_read(self, attributes, shown):
        wrapped = _wrapped((attributes, _a_p("choice")), fallback=_a_p("fallback"))
        cell = _raw_cell("first").replace("</a:txBody>", wrapped + "</a:txBody>")

        table = _raw_table([_raw_cell("name") + _raw_cell("value"), _raw_cell("one") + cell])

        assert self._slide(table) == f"| name | value |\n| --- | --- |\n| one | first<br>{shown} |"

    def test_shape_wrapped_inside_the_fallback_that_is_shown_is_read(self):
        inner = _wrapped((_P14, _raw_shape("inner choice")), fallback=_raw_shape("inner fallback"))

        assert self._slide(_wrapped((_UNKNOWN, _raw_shape("outer choice")), fallback=inner)) == "inner choice"

    def test_shape_wrapped_inside_the_choice_that_is_shown_is_read_and_not_the_outer_fallback(self):
        inner = _wrapped((_UNKNOWN, _raw_shape("inner choice")), fallback=_raw_shape("inner fallback"))

        assert self._slide(_wrapped((_P14, inner), fallback=_raw_shape("outer fallback"))) == "inner fallback"

    def test_prefix_bound_to_another_name_on_the_wrapper_is_not_the_known_one(self):
        wrapped = _wrapped(('Requires="p14"', _raw_shape("choice")), fallback=_raw_shape("fallback")).replace(
            "<mc:AlternateContent ", '<mc:AlternateContent xmlns:p14="http://mirage.invalid/ns2099" ', 1)

        assert self._slide(wrapped) == "fallback"

    def test_choice_requiring_a_known_and_an_unknown_name_is_not_shown(self):
        both = _P14.replace(" Requires", ' xmlns:x99="http://mirage.invalid/ns2099" Requires').replace('"p14"', '"p14 x99"')

        assert self._slide(_wrapped((both, _raw_shape("choice")), fallback=_raw_shape("fallback"))) == "fallback"

    def test_every_shape_of_the_branch_is_read(self):
        wrapped = _wrapped((_P14, _raw_shape("one") + _raw_shape("two")), fallback=_raw_shape("other"))

        assert self._slide(wrapped) == "one\n\ntwo"


class TestPptxSlots:
    """A wrapper in the place of a text body, of the table of a frame, or of the picture of a picture shape: PowerPoint shows
    the branch by the rule (opened in 16.118 for Mac), and python-pptx finds no text body, no table, no picture."""

    _slide = staticmethod(TestPptxWrappedParagraphsRowsAndCells._slide)

    @pytest.mark.parametrize(("attributes", "shown"), [(_UNKNOWN, "fallback"), (_P14, "choice")])
    def test_wrapped_text_body_of_a_shape_is_read(self, attributes, shown):
        def body(text: str) -> str:
            return f"<p:txBody><a:bodyPr/>{_a_p(text)}</p:txBody>"

        shape = _raw_shape("@").replace(body("@"), _wrapped((attributes, body("choice")), fallback=body("fallback")))

        assert self._slide(shape) == shown

    def test_wrapped_text_body_of_a_cell_is_read(self):
        def body(text: str) -> str:
            return f"<a:txBody><a:bodyPr/>{_a_p(text)}</a:txBody>"

        cell = _raw_cell("@").replace(body("@"), _wrapped((_UNKNOWN, body("choice")), fallback=body("fallback")))

        assert self._slide(_raw_table([_raw_cell("name") + _raw_cell("value"), _raw_cell("one") + cell])) == (
            "| name | value |\n| --- | --- |\n| one | fallback |")

    def test_wrapped_table_of_a_frame_is_read(self):
        choice, fallback = (_raw_table([_raw_cell(name) + _raw_cell("1"), _raw_cell("a") + _raw_cell("2")]) for name in ("choice", "fallback"))

        def table(frame: str) -> str:
            return "<a:tbl>" + frame.partition("<a:tbl>")[2].partition("</a:tbl>")[0] + "</a:tbl>"

        frame = choice.replace(table(choice), _wrapped((_UNKNOWN, table(choice)), fallback=table(fallback)))

        assert self._slide(frame) == "| fallback | 1 |\n| --- | --- |\n| a | 2 |"

    def test_wrapper_in_a_frame_that_holds_no_table_is_left_where_it_is(self):
        """An embedded object as PowerPoint writes it: the choice for VML, the fallback with the preview picture. Taken for
        the wrapper of a table and removed, the object lost its picture in four real decks."""
        def ole(inside: str, shape: str = "") -> str:
            return f'<p:oleObj {shape}name="Worksheet" r:id="rId9" progId="Excel.Sheet.12"><p:embed/>{inside}</p:oleObj>'

        data = builder.zip_with(builder.pptx_with_image(), edit={"ppt/slides/slide1.xml": _replace_picture(
            lambda picture: _OLE_FRAME.format(ole=_wrapped((_VML_REQUIRED, ole("", 'spid="_x0000_s1026" ')), fallback=ole(picture))))})

        result = convert(data, "a.pptx")

        assert result.text.endswith("[Image]")
        assert len(result.images) == 1
        assert result.warnings == []

    @pytest.mark.parametrize(("attributes", "shown"), [
        ('xmlns:ma="http://schemas.microsoft.com/office/mac/drawingml/2008/main" Requires="ma"', 1), (_A14, 0)])
    def test_picture_wrapped_in_its_shape_is_the_one_shown(self, attributes, shown):
        """Office for Mac writes a picture twice, the first for itself (`ma`, which PowerPoint for Mac itself does not take in
        a choice): the shape came out with neither a picture nor a warning, on a slide of a real deck."""
        from pptx import Presentation
        from pptx.util import Inches

        pictures = [builder.png_bytes(seed=seed) for seed in (1, 2)]
        presentation = Presentation()
        slide = presentation.slides.add_slide(presentation.slide_layouts[6])
        for picture in pictures:
            slide.shapes.add_picture(BytesIO(picture), Inches(1), Inches(1))
        buffer = BytesIO()
        presentation.save(buffer)

        def wrap(xml: str) -> str:
            first, second = re.findall(r"<p:blipFill>.*?</p:blipFill>", xml, flags=re.DOTALL)
            return xml.replace(first, _wrapped((attributes, first), fallback=second), 1)

        result = convert(builder.zip_with(buffer.getvalue(), edit={"ppt/slides/slide1.xml": wrap}), "a.pptx")

        assert result.text.count("[Image") == 2
        # the second shape holds the second picture: with the fallback shown, both shapes hold the same one
        assert len({image.data for image in result.images}) == (1 if shown else 2)


class TestBranchesRead:
    """The readers that take a fallback when the choice gives them nothing take the choice first wherever it stands, and no
    fallback beside a choice that holds nothing."""

    def test_choice_comes_first_wherever_it_stands(self):
        element = etree.fromstring(f'<mc:AlternateContent xmlns:mc="{_MC}"><x/><mc:Fallback/><mc:Choice Requires="x"/></mc:AlternateContent>')

        assert [branch.tag.rpartition("}")[2] for branch in alternate_content.branches_read(element)] == ["Choice", "Fallback"]
        assert alternate_content.branches_read(etree.fromstring(f'<mc:AlternateContent xmlns:mc="{_MC}"/>')) == ()

    def test_first_choice_and_first_fallback_are_the_ones_read(self):
        element = etree.fromstring(f'<mc:AlternateContent xmlns:mc="{_MC}"><mc:Fallback id="1"/><mc:Choice id="2"/><mc:Fallback id="3"/>'
                                   '<mc:Choice id="4"/></mc:AlternateContent>')

        assert [branch.get("id") for branch in alternate_content.branches_read(element)] == ["2", "1"]
        del element[0]
        assert [branch.get("id") for branch in alternate_content.branches_read(element)] == ["2", "3"]

    @staticmethod
    def _fallback_first(attributes: str, choice: str, fallback: str) -> str:
        return f'<mc:AlternateContent xmlns:mc="{_MC}"><mc:Fallback>{fallback}</mc:Fallback><mc:Choice {attributes}>{choice}</mc:Choice></mc:AlternateContent>'

    def test_run_of_a_slide_whose_fallback_is_written_first_is_read_from_the_choice(self):
        """PowerPoint and Excel do not open such a document. A DOCX is read from the choice, and so are these."""
        wrapped = self._fallback_first(_P14, _text_run("1,200"), _text_run("9,900"))

        assert convert(_pptx_with_runs(_text_run("USD ") + wrapped), "a.pptx").text.endswith("USD 1,200")

    def test_drawing_whose_fallback_is_written_first_is_read_from_the_choice(self):
        anchors = self._fallback_first(_A14, _text_box(1, "choice box"), _text_box(1, "fallback box"))
        run = self._fallback_first(_A14, "<a:r><a:t>choice</a:t></a:r>", "<a:r><a:t>fallback</a:t></a:r>")
        paragraph = self._fallback_first(_A14, _a_p("choice box"), _a_p("fallback box"))

        assert TestXlsxDrawingAlternateContent._boxes(anchors) == ["choice box"]
        assert TestXlsxDrawingAlternateContent._text(f"<a:p><a:r><a:t>box </a:t></a:r>{run}</a:p>") == ["box choice"]
        assert TestXlsxDrawingAlternateContent._text(paragraph) == ["choice box"]

    @pytest.mark.parametrize("fallbacks", [1, 2])
    def test_no_fallback_is_kept_beside_a_choice_that_holds_nothing(self, fallbacks):
        kept = ("<mc:Fallback>" + _p("fallback") + "</mc:Fallback>") * fallbacks
        body = _element(f'<mc:AlternateContent><mc:Choice Requires="w14"/>{kept}</mc:AlternateContent>')

        settle_alternate_content(body)

        assert [branch.tag.rpartition("}")[2] for branch in body[0]] == ["Choice"]
        once = etree.tostring(body)
        settle_alternate_content(body)
        assert etree.tostring(body) == once

    def test_no_second_fallback_is_kept_beside_a_fallback_shown_that_holds_nothing(self):
        """Left there, it was taken out when the part was settled a second time."""
        body = _element("<mc:AlternateContent><mc:Fallback/><mc:Fallback>" + _p("second") + "</mc:Fallback></mc:AlternateContent>")

        settle_alternate_content(body)

        assert [(branch.tag.rpartition("}")[2], len(branch)) for branch in body[0]] == [("Choice", 0)]

    def test_fallback_beside_a_choice_that_holds_something_is_kept(self):
        body = _element(_alternate(('Requires="w14"', "<!-- c --><w:unknown/>"), fallback=_p("fallback")))

        settle_alternate_content(body)

        assert [branch.tag.rpartition("}")[2] for branch in body[0]] == ["Choice", "Fallback"]

    def test_no_fallback_is_kept_beside_a_choice_that_holds_characters_alone(self):
        body = _element(_alternate(('Requires="w14"', "characters"), fallback=_p("fallback")))

        settle_alternate_content(body)

        assert [branch.tag.rpartition("}")[2] for branch in body[0]] == ["Choice"]

    def test_no_second_fallback_is_kept_beside_the_fallback_that_is_shown(self):
        """The second was read as the fallback beside a choice by the readers that take one when the choice gives them
        nothing: a shape or a text box that is in no branch a program shows."""
        body = _element(f"<mc:AlternateContent><mc:Choice {_UNKNOWN}>{_p('choice')}</mc:Choice><mc:Fallback><w:unknown/></mc:Fallback>"
                        f"<mc:Fallback>{_p('second')}</mc:Fallback><mc:Fallback>{_p('third')}</mc:Fallback></mc:AlternateContent>")

        settle_alternate_content(body)

        assert [(branch.tag.rpartition("}")[2], branch[0].tag.rpartition("}")[2]) for branch in body[0]] == [("Choice", "unknown")]
        once = etree.tostring(body)
        settle_alternate_content(body)
        assert etree.tostring(body) == once

    def test_second_fallback_of_a_slide_and_of_a_drawing_is_not_read(self):
        shapes = (f'<mc:AlternateContent xmlns:mc="{_MC}"><mc:Choice {_UNKNOWN}>{_raw_shape("choice")}</mc:Choice><mc:Fallback><p:other/>'
                  f'</mc:Fallback><mc:Fallback>{_raw_shape("second")}</mc:Fallback></mc:AlternateContent>')
        anchors = (f'<mc:AlternateContent xmlns:mc="{_MC}"><mc:Choice {_UNKNOWN}>{_text_box(1, "choice box")}</mc:Choice><mc:Fallback><xdr:other/>'
                   f'</mc:Fallback><mc:Fallback>{_text_box(1, "second box")}</mc:Fallback></mc:AlternateContent>')

        text = convert(_pptx_with_shape_xml(shapes + _raw_shape("seen")), "a.pptx").text

        assert "seen" in text
        assert "second" not in text
        assert "choice" not in text
        assert TestXlsxDrawingAlternateContent._boxes(anchors + _text_box(5, "seen box")) == ["seen box"]

    def test_fallback_beside_a_choice_holding_nothing_looked_for_in_its_place_is_not_read(self):
        """Among paragraphs and among rows the choice PowerPoint takes holds something else: its wrapper is left, and what
        reads the text body or the table does not go into it."""
        paragraphs = _body_shape(_a_p("seen") + _wrapped((_P14, "<a:extLst/>"), fallback=_a_p("hidden paragraph")))
        table = _raw_table([_raw_cell("name") + _raw_cell("value"), _raw_cell("hidden") + _raw_cell("row")])
        row = "<a:tr" + table.split("<a:tr", 2)[2].rsplit("</a:tr>", 1)[0] + "</a:tr>"

        text = convert(_pptx_with_shape_xml(paragraphs + table.replace(row, _wrapped((_P14, "<a:extLst/>"), fallback=row))), "a.pptx").text

        assert "hidden" not in text
        assert "seen" in text
        assert "| name | value |" in text

    def test_nothing_is_read_on_a_slide_from_the_fallback_of_a_choice_that_holds_nothing(self):
        """PowerPoint shows nothing for the shape and nothing for the paragraph; both fallbacks were read."""
        shape = _wrapped((_P14, ""), fallback=_raw_shape("hidden shape"))
        paragraphs = _body_shape(_a_p("seen") + _wrapped((_P14, ""), fallback=_a_p("hidden paragraph")))
        runs = _body_shape("<a:p>" + _text_run("seen ") + _wrapped((_P14, ""), fallback=_text_run("hidden run")) + "</a:p>")

        text = convert(_pptx_with_shape_xml(shape + paragraphs + runs), "a.pptx").text

        assert "hidden" not in text
        assert text.count("seen") == 2

    def test_nothing_is_read_in_a_drawing_from_the_fallback_of_a_choice_that_holds_nothing(self):
        anchors = _wrapped((_A14, ""), fallback=_text_box(1, "hidden box")) + _text_box(5, "seen box")

        assert TestXlsxDrawingAlternateContent._boxes(anchors) == ["seen box"]


class TestPptxPrefixesAroundAMove:
    """For every element put in the place of its wrapper lxml searches the namespace declarations around that place: 20,000
    wrapped shapes on a slide that binds 80,000 prefixes took 9.1 s, and wrapped paragraphs, which were not read, would
    have taken as long. A slide with more than 512 around alternate content out of which something is moved is too much
    markup."""

    @staticmethod
    def _bound(prefixes: int, letter: str = "n") -> str:
        return " ".join(f'xmlns:{letter}{number}="http://mirage.invalid/{number}"' for number in range(prefixes))

    @classmethod
    def _deck(cls, prefixes: int, shape_xml: str) -> bytes:
        return builder.zip_with(_pptx_with_shape_xml(shape_xml), edit={
            "ppt/slides/slide1.xml": lambda xml: xml.replace("<p:sld ", f"<p:sld {cls._bound(prefixes)} ", 1)})

    def test_settling_tells_the_most_declarations_there_can_be_around_alternate_content(self):
        """Those in scope at the root once for the root and once for the element above it, which may declare them again,
        and the most bound under the root around one alternate content, wherever it stands."""
        inner = "<w:p>" + _alternate((_UNKNOWN, _run("a")), fallback=_run("b")) + "</w:p>"
        deep = f'<w:customXml xmlns:three="urn:3" xmlns:four="urn:4"><w:customXml xmlns:three="urn:5">{inner}</w:customXml></w:customXml>'
        shallow = f'<w:customXml xmlns:five="urn:5">{inner}</w:customXml>'

        def told(blocks: str) -> int:
            document = f'<w:document xmlns:w="{_W}" xmlns:mc="{_MC}" xmlns:one="urn:1"><w:body xmlns:two="urn:2">{blocks}</w:body></w:document>'
            return settle_alternate_content(etree.fromstring(document)[0])

        assert told(_p("x") + deep) == 4 * 2 + 3
        assert told(deep + shallow) == told(shallow + deep) == 4 * 2 + 3
        assert told(f"<w:customXml>{deep}{shallow}</w:customXml>") == told(f"<w:customXml>{shallow}{deep}</w:customXml>") == 4 * 2 + 3
        assert told(shallow) == 4 * 2 + 1
        assert told(_p("plain")) == 0

    @pytest.mark.parametrize("wrapped", [
        _wrapped((_UNKNOWN, _raw_shape("choice")), fallback=_raw_shape("fallback")),
        _body_shape(_a_p("first") + _wrapped((_UNKNOWN, _a_p("choice")), fallback=_a_p("fallback")))], ids=["shape", "paragraph"])
    def test_slide_with_more_than_512_declarations_around_a_wrapper_to_unwrap_is_too_much_markup(self, wrapped, monkeypatch):
        from opendockit.extractors import pptx

        told = []
        settle = pptx.settle_alternate_content
        monkeypatch.setattr(pptx, "settle_alternate_content", lambda *arguments: told.append(settle(*arguments)) or told[-1])

        def deck(around: int) -> bytes:
            """A slide for which the settling tells this number: 100 prefixes on its root, the rest on the wrapper."""
            more = wrapped.replace("<mc:AlternateContent ", f"<mc:AlternateContent {self._bound(around - without, 'm')} ", 1)
            return self._deck(100, more if around > without else wrapped)

        without = 0
        convert(deck(0), "a.pptx")
        without = told[-1]

        assert "fallback" in convert(deck(512), "a.pptx").text
        assert told[-1] == 512
        with pytest.raises(DocumentTooLargeError, match="^The document has too much markup to convert.$"):
            convert(deck(513), "a.pptx")
        assert told[-1] == 513

    def test_declarations_of_the_root_are_counted_for_each_element_above_the_shapes(self):
        """`p:cSld` and `p:spTree` may declare each prefix of the slide again, and lxml searches those too."""
        wrapped = _wrapped((_UNKNOWN, _raw_shape("choice")), fallback=_raw_shape("fallback"))

        assert "fallback" in convert(self._deck(160, wrapped), "a.pptx").text
        with pytest.raises(DocumentTooLargeError):
            convert(self._deck(172, wrapped), "a.pptx")

    @pytest.mark.parametrize("nothing_to_move", [
        _wrapped((_UNKNOWN, _raw_shape("hidden"))),
        _wrapped((_P14, ""), fallback=_raw_shape("hidden")),
        f'<mc:AlternateContent xmlns:mc="{_MC}"/>',
        _body_shape(_a_p("first") + _wrapped((_P14, "<a:extLst/>"), fallback=_a_p("hidden"))),
        _body_shape("<a:p>" + _wrapped((_UNKNOWN, _text_run("hidden")), fallback=_text_run("fallback")) + "</a:p>"),
        _raw_shape("plain")], ids=["no branch shown", "empty choice", "empty element", "nothing of the slot", "run", "none"])
    def test_slide_with_as_many_and_nothing_to_move_is_converted(self, nothing_to_move):
        text = convert(self._deck(1_030, nothing_to_move + _raw_shape("seen")), "a.pptx").text

        assert "seen" in text
        assert "hidden" not in text

    def test_notes_page_binding_more_than_the_limit_around_a_wrapper_to_unwrap_is_too_much_markup(self):
        from pptx import Presentation

        presentation = Presentation()
        slide = presentation.slides.add_slide(presentation.slide_layouts[5])
        slide.notes_slide.notes_text_frame.text = "note"
        wrapped = etree.fromstring(
            '<p:spTree xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" '
            'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">'
            + _wrapped((_UNKNOWN, _raw_shape("9,900")), fallback=_raw_shape("1,200")) + "</p:spTree>")[0]
        slide.notes_slide.shapes._spTree.append(wrapped)
        buffer = BytesIO()
        presentation.save(buffer)
        bound = " ".join(f'xmlns:n{number}="http://mirage.invalid/{number}"' for number in range(1_030))
        data = builder.zip_with(buffer.getvalue(), edit={
            "ppt/notesSlides/notesSlide1.xml": lambda xml: xml.replace("<p:notes ", f"<p:notes {bound} ", 1)})

        assert "1,200" in convert(buffer.getvalue(), "a.pptx").text
        with pytest.raises(DocumentTooLargeError):
            convert(data, "a.pptx")


class TestXlsxDrawingAlternateContent:
    """The drawing of a sheet read the first branch that gave something. Excel (16.118 for Mac) shows the first choice whose
    namespaces it understands, the fallback when there is none: asked the 2,518 names, it showed the choice for 306, which
    are Word's without VML and with two more (`UNDERSTOOD_BY_EXCEL`)."""

    @staticmethod
    def _boxes(anchors: str) -> list[str]:
        return [line for line in convert(_xlsx_with_drawing(anchors), "a.xlsx").text.splitlines() if "box" in line]

    @pytest.mark.parametrize("attributes", [_UNKNOWN, _FORGED, _VML_REQUIRED])
    def test_anchor_of_a_choice_that_is_not_understood_gives_way_to_the_fallback(self, attributes):
        wrapped = _wrapped((attributes, _text_box(1, "choice box")), fallback=_text_box(1, "fallback box"))

        assert self._boxes(wrapped) == ["fallback box"]

    def test_anchor_of_a_choice_that_is_understood_is_read(self):
        wrapped = _wrapped((_A14, _text_box(1, "choice box")), fallback=_text_box(1, "fallback box"))

        assert self._boxes(wrapped) == ["choice box"]

    def test_nothing_is_read_without_a_choice_understood_or_a_fallback(self):
        wrapped = _wrapped((_UNKNOWN, _text_box(1, "choice box"))) + _text_box(5, "plain box")

        assert self._boxes(wrapped) == ["plain box"]

    def test_first_of_the_choices_that_are_understood_is_read(self):
        wrapped = _wrapped((_UNKNOWN, _text_box(1, "zero box")), (_A14, _text_box(1, "one box")), (_A14, _text_box(1, "two box")),
                           fallback=_text_box(1, "fallback box"))

        assert self._boxes(wrapped) == ["one box"]

    def test_fallback_is_still_read_when_the_choice_that_is_shown_gives_nothing(self):
        """A shape of a newer kind that holds nothing the reader knows, beside its fallback: two renderings of one shape."""
        empty = '<xdr:twoCellAnchor><xdr:from><xdr:col>1</xdr:col><xdr:row>1</xdr:row></xdr:from><xdr:clientData/></xdr:twoCellAnchor>'
        wrapped = _wrapped((_A14, empty), fallback=_text_box(1, "fallback box"))

        assert self._boxes(wrapped) == ["fallback box"]

    def test_anchor_wrapped_inside_a_branch_that_is_shown_is_settled(self):
        inner = _wrapped((_A14, _text_box(1, "inner choice box")), fallback=_text_box(1, "inner fallback box"))
        other = _wrapped((_UNKNOWN, _text_box(5, "second choice box")), fallback=_text_box(5, "second fallback box"))
        anchors = (_wrapped((_UNKNOWN, _text_box(1, "outer choice box")), fallback=inner)
                   + _wrapped((_A14, other), fallback=_text_box(5, "outer fallback box")))

        assert self._boxes(anchors) == ["inner choice box", "second fallback box"]

    @pytest.mark.parametrize(("attributes", "shown"), [(_UNKNOWN, "fallback"), (_A14, "choice")])
    def test_shape_wrapped_inside_its_anchor_is_read_from_the_branch_shown(self, attributes, shown):
        choice, fallback = (_text_box(1, f"{name} box").partition("<xdr:sp ")[2].partition("<xdr:clientData/>")[0]
                            for name in ("choice", "fallback"))
        anchor = _text_box(1, "@").replace("<xdr:sp ", "<xdr:cut ", 1).partition("<xdr:cut ")[0]

        anchors = anchor + _wrapped((attributes, "<xdr:sp " + choice), fallback="<xdr:sp " + fallback) + "<xdr:clientData/></xdr:twoCellAnchor>"

        assert self._boxes(anchors) == [f"{shown} box"]

    @staticmethod
    def _text(body: str) -> list[str]:
        """The lines read from a text box whose text body holds this XML where its paragraph stands."""
        box = _text_box(1, "@").replace("<a:p><a:r><a:t>@</a:t></a:r></a:p>", body)
        return [line for line in convert(_xlsx_with_drawing(box), "a.xlsx").text.splitlines() if "box" in line]

    @pytest.mark.parametrize(("attributes", "shown"), [(_UNKNOWN, "fallback"), (_A14, "choice")])
    def test_paragraph_inside_a_text_box_is_read_from_the_branch_shown_alone(self, attributes, shown):
        """Both paragraphs were read, one after the other, whatever the choice required."""
        body = _a_p("first box") + _wrapped((attributes, _a_p("choice box")), fallback=_a_p("fallback box")) + _a_p("last box")

        assert self._text(body) == ["first box", f"{shown} box", "last box"]

    @pytest.mark.parametrize(("attributes", "shown"), [(_UNKNOWN, "fallback"), (_A14, "choice")])
    def test_run_inside_a_text_box_is_read_from_the_branch_shown_alone(self, attributes, shown):
        wrapped = _wrapped((attributes, "<a:r><a:t>choice</a:t></a:r>"), fallback="<a:r><a:t>fallback</a:t></a:r>")

        assert self._text(f"<a:p><a:r><a:t>box </a:t></a:r>{wrapped}<a:r><a:t>;</a:t></a:r></a:p>") == [f"box {shown};"]

    def test_run_of_a_choice_that_is_not_understood_is_not_read_without_a_fallback(self):
        wrapped = _wrapped((_UNKNOWN, "<a:r><a:t>choice</a:t></a:r>"))

        assert self._text(f"<a:p><a:r><a:t>box </a:t></a:r>{wrapped}<a:r><a:t>;</a:t></a:r></a:p>") == ["box ;"]

    def test_fallback_of_an_equation_in_a_text_box_is_still_read(self):
        """The choice holds an equation, which the reader of a drawing gives no text for: its fallback is the text there is."""
        equation = ('<a14:m xmlns:a14="http://schemas.microsoft.com/office/drawing/2010/main"><m:oMath '
                    'xmlns:m="http://schemas.openxmlformats.org/officeDocument/2006/math"><m:r><m:t>x</m:t></m:r></m:oMath></a14:m>')
        wrapped = _wrapped((_A14, equation), fallback="<a:r><a:t>x squared</a:t></a:r>")

        assert self._text(f"<a:p><a:r><a:t>box </a:t></a:r>{wrapped}</a:p>") == ["box x squared"]

    def test_fallback_of_a_wrapped_paragraph_that_gives_no_text_is_still_read(self):
        """A paragraph that is an equation and nothing else, wrapped as a whole: the choice has a paragraph, and no text."""
        equation = ('<a:p><a14:m xmlns:a14="http://schemas.microsoft.com/office/drawing/2010/main"><m:oMath '
                    'xmlns:m="http://schemas.openxmlformats.org/officeDocument/2006/math"><m:r><m:t>x</m:t></m:r></m:oMath></a14:m></a:p>')

        assert self._text(_a_p("box before") + _wrapped((_A14, equation), fallback=_a_p("box x squared"))) == ["box before", "box x squared"]
        assert self._text(_a_p("box before") + _wrapped((_A14, equation), fallback=equation) + _a_p("box after")) == ["box before", "box after"]

    @pytest.mark.parametrize("empty", ["<a:p/>", '<a:p><a:pPr/><a:endParaRPr lang="en-US"/></a:p>'])
    def test_fallback_of_a_wrapped_paragraph_that_is_empty_is_not_read(self, empty):
        """Excel shows the empty line of the choice, and the fallback is text nobody sees."""
        assert self._text(_a_p("box before") + _wrapped((_A14, empty), fallback=_a_p("hidden box")) + _a_p("box after")) == ["box before", "box after"]

    def test_line_break_that_is_all_a_choice_holds_is_what_is_read(self):
        """Excel shows the line break. Taken for a choice that gives no text, it gave way to its fallback."""
        wrapped = _wrapped((_A14, "<a:br/>"), fallback="<a:r><a:t>hidden</a:t></a:r>")

        box = _text_box(1, "@").replace("<a:p><a:r><a:t>@</a:t></a:r></a:p>",
                                        f"<a:p><a:r><a:t>box one</a:t></a:r>{wrapped}<a:r><a:t>box two</a:t></a:r></a:p>")

        assert "box one\nbox two" in convert(_xlsx_with_drawing(box), "a.xlsx").text

    def test_empty_text_that_is_all_a_choice_holds_is_what_is_read(self):
        wrapped = _wrapped((_A14, "<a:r><a:t/></a:r>"), fallback="<a:r><a:t>hidden</a:t></a:r>")
        paragraph = _wrapped((_A14, "<a:p><a:r><a:t/></a:r></a:p>"), fallback=_a_p("hidden box"))

        assert self._text(f"<a:p><a:r><a:t>box one</a:t></a:r>{wrapped}</a:p>" + paragraph + _a_p("box two")) == ["box one", "box two"]

    def test_text_box_without_alternate_content_reads_breaks_and_fields_as_before(self):
        body = '<a:p><a:r><a:t>box one</a:t></a:r><a:br/><a:fld type="x"><a:t>box two</a:t></a:fld></a:p><a:p/><a:p><a:r><a:t>box three</a:t></a:r></a:p>'
        wrapped = body + "<a:p>" + _wrapped((_A14, "<a:r><a:t>box four</a:t></a:r><a:br/><a:r><a:t>box five</a:t></a:r>")) + "</a:p>"

        assert self._text(body) == ["box one", "box two", "box three"]
        assert self._text(wrapped) == ["box one", "box two", "box three", "box four", "box five"]

    def test_names_excel_takes_differently_from_word(self):
        office = "http://schemas.microsoft.com/office/"
        word, excel = alternate_content.UNDERSTOOD_BY_WORD, alternate_content.UNDERSTOOD_BY_EXCEL

        assert word - excel == {"urn:schemas-microsoft-com:vml"}
        assert excel - word == {office + "word/2003/wordml", office + "word/2026/wordml/icanvas"}
        assert len(excel) == 306

    def test_name_of_powerpoint_that_powerpoint_does_not_take_is_taken_by_excel(self):
        attributes = 'xmlns:p1912="http://schemas.microsoft.com/office/powerpoint/2019/12/main" Requires="p1912"'
        wrapped = _wrapped((attributes, _text_box(1, "choice box")), fallback=_text_box(1, "fallback box"))

        assert self._boxes(wrapped) == ["choice box"]

    def test_text_box_without_alternate_content_is_not_walked_element_by_element(self, monkeypatch):
        """Found by lxml, the paragraphs of a text box as Excel writes them take a third of the time."""
        from opendockit.extractors import _xlsx_parts

        monkeypatch.setattr(_xlsx_parts, "_texts_read", None)
        beside = _wrapped((_A14, _text_box(9, "wrapped box")), fallback=_text_box(9, "fallback box"))

        assert self._boxes(_text_box(1, "plain box") + beside) == ["plain box", "wrapped box"]

        assert self._text('<a:p><a:r><a:rPr lang="en-US"><a:solidFill/></a:rPr><a:t>box one</a:t></a:r><a:br/><a:r><a:t>box two</a:t></a:r></a:p>') == [
            "box one", "box two"]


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

    def test_fallback_that_is_not_kept_costs_no_more_for_being_large(self):
        def one_large_fallback(children: int) -> str:
            return (f'<w:document xmlns:w="{_W}" xmlns:mc="{_MC}" xmlns:w14="http://schemas.microsoft.com/office/word/2010/wordml">'
                    f'<w:body><w:p>{_alternate((_W14, ""), fallback="<w:r/>" * children)}</w:p></w:body></w:document>')

        small, large = one_large_fallback(25_000), one_large_fallback(100_000)
        body = etree.fromstring(large)[0]

        settle_alternate_content(body)

        assert len(body[0][0]) == 1
        # lxml's `remove` of a fallback that still held its children took 0.08 s and 1.25 s
        assert self._settling(large) < 8 * self._settling(small) + 0.02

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
