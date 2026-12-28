"""Which branch of an `mc:AlternateContent` is read: the one the document shows, not always the first."""

import hashlib
import inspect
from io import BytesIO
import re
import sys
import tracemalloc
import zipfile

from lxml import etree
import openpyxl
from openpyxl.xml.constants import SHEET_MAIN_NS
from openpyxl.xml.functions import fromstring as openpyxl_fromstring
import pytest

from opendockit import ConvertOptions, convert
from opendockit.exceptions import CorruptedDocumentError, DocumentTooLargeError
from opendockit.extractors import _alternate_content as alternate_content
from opendockit.extractors import _openpyxl_reading, _xlsx_styles, _xml, spreadsheet
from opendockit.extractors._alternate_content import _UNDERSTOOD, children_shown, settle_alternate_content
from opendockit.extractors._xlsx_styles import StylesNotWritten, shows_its_letters, styles_excel_takes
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
from tests.test_spreadsheet import _text_box, _xlsx_with_damaged_styles, _xlsx_with_drawing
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


_X14 = 'xmlns:x14="http://schemas.microsoft.com/office/spreadsheetml/2009/9/main" Requires="x14"'


def _cell_format(number_format: int, font: int = 0) -> str:
    return f'<xf numFmtId="{number_format}" fontId="{font}" fillId="0" borderId="0" xfId="0" applyNumberFormat="1" applyFont="1"/>'


_GENERAL, _TWO_DECIMALS, _DATE = _cell_format(0), _cell_format(2), _cell_format(14)
_PLAIN_FONT = '<font><sz val="11"/><name val="Calibri"/></font>'
_STRUCK_FONT = '<font><strike/><sz val="11"/><name val="Calibri"/></font>'


def _xlsx_with_styles(cell_formats: str, *, fonts: str = "", number_formats: str = "", bound: str = "",
                      damage: tuple[str, str] | None = None, codec: str = "utf-8") -> bytes:
    """A sheet whose B2 (45000) has the second of these cell formats and B3 (45001) the third, with these fonts and
    number formats when given; `bound` are attributes for the root of the styles, `damage` a replacement in them, and
    `codec` what they are written in."""
    workbook = openpyxl.Workbook()
    for row in (["label", "value"], ["second", 45000], ["third", 45001]):
        workbook.active.append(row)
    buffer = BytesIO()
    workbook.save(buffer)

    def styles(xml: str) -> str:
        xml = re.sub(r"<cellXfs.*?</cellXfs>", f'<cellXfs count="3">{cell_formats}</cellXfs>', xml, count=1, flags=re.DOTALL)
        if fonts:
            xml = re.sub(r"<fonts.*?</fonts>", f'<fonts count="3">{fonts}</fonts>', xml, count=1, flags=re.DOTALL)
        if number_formats:
            assert '<numFmts count="0"/>' in xml
            xml = xml.replace('<numFmts count="0"/>', f'<numFmts count="1">{number_formats}</numFmts>', 1)
        if damage:
            assert damage[0] in xml
            xml = xml.replace(*damage, 1)
        return xml.replace("<styleSheet ", f"<styleSheet {bound} ", 1)

    def cells(xml: str) -> str:
        for address, cell_format in (("B2", 1), ("B3", 2)):
            xml, found = re.subn(rf'<c r="{address}"( s="\d+")?', f'<c r="{address}" s="{cell_format}"', xml, count=1)
            assert found
        return xml

    data = builder.zip_with(buffer.getvalue(), edit={"xl/styles.xml": styles, "xl/worksheets/sheet1.xml": cells})
    if codec == "utf-8":
        return data
    rewritten = BytesIO()
    with zipfile.ZipFile(BytesIO(data)) as source, zipfile.ZipFile(rewritten, "w", zipfile.ZIP_DEFLATED) as target:
        for name in source.namelist():
            content = source.read(name)
            if name == "xl/styles.xml":
                content = (f'<?xml version="1.0" encoding="{codec.removesuffix("-be")}"?>' + content.decode().split("?>", 1)[-1]).encode(
                    codec if codec.endswith("-be") else codec + "-le")
            target.writestr(name, content)
    return rewritten.getvalue()


def _second_and_third(data: bytes) -> tuple[list[str], list[str]]:
    """What the cells of the second and of the third cell format show, and the warnings."""
    result = convert(data, "a.xlsx")
    return [re.search(rf"\| {label} \| (.*?) \|", result.text).group(1) for label in ("second", "third")], result.warnings


class TestXlsxStylesAlternateContent:
    """A cell names its format by its place among the cell formats, a format its font by its place among the fonts.
    Hancom Office writes some of these entries inside `mc:AlternateContent` (the choice for itself, the fallback for the
    others; one workbook of the 828 read here, a sample of Apache POI). openpyxl keeps of the cell formats and of the
    number formats only the elements it knows by name, and makes a font of any element: every cell format after a
    wrapped one was taken for the one before it, a wrapped number format was lost and a wrapped font was a plain one,
    without a warning. Excel (16.118 for Mac) counts, in the place of the element, what its rule takes of it."""

    @pytest.fixture(params=[False, True], ids=["full-load", "streamed"])
    def streamed(self, request, monkeypatch):
        """Both ways a sheet is read: loaded whole, and streamed (a merged-cell cap below zero streams every sheet)."""
        if request.param:
            monkeypatch.setattr(spreadsheet, "_MAX_MERGED_CELLS", -1)

    @pytest.mark.parametrize("attributes", [_UNKNOWN, _FORGED, _OTHER_PROGRAM, _VML_REQUIRED])
    def test_cell_format_of_the_fallback_stands_where_a_choice_is_not_understood(self, streamed, attributes):
        """Excel shows the date and the two decimals; the date came out as `45000.00` and the amount as `45001`. VML is a
        namespace Word understands and Excel does not."""
        formats = _GENERAL + _wrapped((attributes, _TWO_DECIMALS), fallback=_DATE) + _TWO_DECIMALS

        assert _second_and_third(_xlsx_with_styles(formats)) == (["2023-03-15", "45001.00"], [])

    def test_cell_format_of_a_choice_that_is_understood_stands_in_its_place(self, streamed):
        formats = _GENERAL + _wrapped((_X14, _DATE), fallback=_GENERAL) + _TWO_DECIMALS

        assert _second_and_third(_xlsx_with_styles(formats)) == (["2023-03-15", "45001.00"], [])

    def test_alternate_content_without_a_branch_to_show_has_no_place(self, streamed):
        """Asked, Excel gives the second cell format to what follows the element: two decimals, then the date."""
        formats = _GENERAL + _wrapped((_UNKNOWN, _DATE)) + _TWO_DECIMALS + _DATE

        assert _second_and_third(_xlsx_with_styles(formats)) == (["45000.00", "2023-03-16"], [])

    def test_alternate_content_inside_the_branch_that_is_taken_is_settled_too(self, streamed):
        inner = _alternate((_UNKNOWN, _TWO_DECIMALS), fallback=_DATE)
        formats = _GENERAL + _wrapped((_UNKNOWN, _TWO_DECIMALS), fallback=inner) + _TWO_DECIMALS

        assert _second_and_third(_xlsx_with_styles(formats)) == (["2023-03-15", "45001.00"], [])

    def test_font_of_the_fallback_is_the_font_of_its_place(self, streamed):
        """The second font is struck through in the fallback only: Excel strikes the cell that names it, not the next."""
        fonts = _PLAIN_FONT + _wrapped((_UNKNOWN, _PLAIN_FONT), fallback=_STRUCK_FONT) + _PLAIN_FONT
        formats = _cell_format(0, 0) + _cell_format(0, 1) + _cell_format(0, 2)

        assert _second_and_third(_xlsx_with_styles(formats, fonts=fonts)) == (["~~45000~~", "45001"], [])

    def test_number_format_of_the_fallback_is_known_by_its_id(self, streamed):
        """Excel gives the cell `yyyy-mm-dd`; the format was not found and the date came out as `45000`."""
        number_formats = _wrapped((_UNKNOWN, '<numFmt numFmtId="164" formatCode="0.0"/>'),
                                  fallback='<numFmt numFmtId="164" formatCode="yyyy-mm-dd"/>')
        formats = _GENERAL + _cell_format(164) + _TWO_DECIMALS

        assert _second_and_third(_xlsx_with_styles(formats, number_formats=number_formats)) == (["2023-03-15", "45001.00"], [])

    def test_styles_openpyxl_rejects_keep_each_cell_format_in_its_place(self, streamed):
        """As the workbook this was found in, whose styles are read again for their display formats only."""
        formats = _GENERAL + _wrapped((_VML_REQUIRED, _TWO_DECIMALS), fallback=_DATE) + _TWO_DECIMALS
        data = _xlsx_with_styles(formats, damage=("<cellStyle ", '<cellStyle ZMIENNA_contentFontsCount="1" '))

        shown, warnings = _second_and_third(data)

        assert shown == ["2023-03-15", "45001.00"]
        assert warnings == ["Some cell style information is corrupted, so only number and date display formats were kept."]

    def test_styles_openpyxl_rejects_keep_as_many_formats_of_conditions_as_excel_counts(self):
        """A condition names its dxf by its place, so the reduced stylesheet holds as many as there were: those in the
        choice Excel takes are counted with the others."""
        def damage(xml: str) -> str:
            wrapped = re.sub(r"<dxf>.*?</dxf>", lambda entry: entry.group(0) + _wrapped((_UNKNOWN, ""), fallback=entry.group(0) * 2),
                             xml, flags=re.DOTALL)
            assert wrapped != xml
            return wrapped

        reduced, lost = spreadsheet._with_number_formats_only(_xlsx_with_damaged_styles(damage))

        assert not lost
        with zipfile.ZipFile(BytesIO(reduced)) as archive:
            assert archive.read("xl/styles.xml").count(b"<dxf/>") == 3

    def test_styles_openpyxl_rejects_keep_the_number_format_excel_takes(self, streamed):
        codes = _wrapped((_UNKNOWN, '<numFmt numFmtId="164" formatCode="0.0"/>'), fallback='<numFmt numFmtId="164" formatCode="0.000"/>')
        formats = _GENERAL + _cell_format(164) + _GENERAL
        data = _xlsx_with_styles(formats, number_formats=codes, damage=("<cellStyle ", '<cellStyle ZMIENNA_contentFontsCount="1" '))

        shown, warnings = _second_and_third(data)

        assert shown == ["45000.000", "45001"]
        assert warnings == ["Some cell style information is corrupted, so only number and date display formats were kept."]

    def test_styles_openpyxl_rejects_keep_the_list_excel_takes_where_the_whole_list_is_wrapped(self, streamed):
        of_the_choice = f'<cellXfs count="3">{_GENERAL}{_TWO_DECIMALS}{_DATE}</cellXfs>'
        of_the_fallback = f'<cellXfs count="3">{_GENERAL}{_DATE}{_TWO_DECIMALS}</cellXfs>'
        wrapped = _wrapped((_UNKNOWN, of_the_choice), fallback=of_the_fallback)
        data = builder.zip_with(_xlsx_with_styles(_GENERAL, damage=(f'<cellXfs count="3">{_GENERAL}</cellXfs>', wrapped)), edit={
            "xl/styles.xml": lambda xml: xml.replace("<cellStyle ", '<cellStyle ZMIENNA_contentFontsCount="1" ', 1)})

        shown, warnings = _second_and_third(data)

        assert shown == ["2023-03-15", "45001.00"]
        assert warnings == ["Some cell style information is corrupted, so only number and date display formats were kept."]

    def test_styles_openpyxl_rejects_keep_the_choice_excel_takes_and_not_the_fallback_beside_it(self, streamed):
        formats = _GENERAL + _wrapped((_X14, _DATE), fallback=_TWO_DECIMALS + _TWO_DECIMALS) + _TWO_DECIMALS
        data = _xlsx_with_styles(formats, damage=("<cellStyle ", '<cellStyle ZMIENNA_contentFontsCount="1" '))

        shown, warnings = _second_and_third(data)

        assert shown == ["2023-03-15", "45001.00"]
        assert warnings == ["Some cell style information is corrupted, so only number and date display formats were kept."]

    def test_styles_openpyxl_rejects_count_an_entry_only_in_the_list_of_its_kind(self, streamed):
        """A cell format written among the number formats is none, as before."""
        formats = _GENERAL + _wrapped((_UNKNOWN, _TWO_DECIMALS), fallback=_DATE) + _TWO_DECIMALS
        data = _xlsx_with_styles(formats, number_formats='<xf numFmtId="2"/>',
                                 damage=("<cellStyle ", '<cellStyle ZMIENNA_contentFontsCount="1" '))

        assert _second_and_third(data)[0] == ["2023-03-15", "45001.00"]

    def test_styles_too_large_for_a_tree_give_no_cell_a_format_that_may_be_of_another(self, streamed, monkeypatch):
        """Read without a tree, the entries of both branches were counted: the date came out as `45000.00` and the cell
        after it as a date. Which of them counts is not told there, so every cell is left without a display format, and
        the warning says so."""
        monkeypatch.setattr(spreadsheet, "_MAX_STYLE_ENTRIES", 1)
        wrapped = _GENERAL + _wrapped((_UNKNOWN, _TWO_DECIMALS), fallback=_DATE) + _TWO_DECIMALS

        shown, warnings = _second_and_third(_xlsx_with_styles(wrapped))
        plain = _second_and_third(_xlsx_with_styles(_GENERAL + _DATE + _TWO_DECIMALS))

        assert shown == ["45000", "45001"]
        assert len(warnings) == 1 and warnings[0].endswith("so dates and amounts may appear as numbers.")
        assert plain == (["2023-03-15", "45001.00"], [self._LARGE])

    _LARGE = "The workbook's style table is unusually large, so only number and date display formats were read."

    @pytest.mark.parametrize("fonts", [
        _PLAIN_FONT + _wrapped((_UNKNOWN, _PLAIN_FONT), fallback=_STRUCK_FONT) + _PLAIN_FONT,
        f'<font><name val="AlternateContent"/></font><font><name val="&lt;mc:AlternateContent&gt;"/></font>{_PLAIN_FONT}',
        _PLAIN_FONT + _wrapped((_UNKNOWN, _PLAIN_FONT), fallback=_STRUCK_FONT).replace("mc:", "\u00e9:") + _PLAIN_FONT,
    ], ids=["wrapped font", "the word in a value", "wrapped font under a prefix of other letters"])
    def test_styles_too_large_for_a_tree_give_no_format_when_they_hold_the_word_anywhere(self, streamed, monkeypatch, fonts):
        """Where an alternate content stands is not told without a tree: one around the list of cell formats begins before
        it, and patterns that looked for its tags took a closing tag written in a comment for the end of one, and read the
        list of the branch Excel does not take with no warning. The word is looked for, and nothing else."""
        monkeypatch.setattr(spreadsheet, "_MAX_STYLE_ENTRIES", 1)

        shown, warnings = _second_and_third(_xlsx_with_styles(_GENERAL + _DATE + _TWO_DECIMALS, fonts=fonts, bound=f'xmlns:\u00e9="{_MC}"'))

        assert shown == ["45000", "45001"]
        assert len(warnings) == 1 and warnings[0].endswith("so dates and amounts may appear as numbers.")

    def test_styles_too_large_for_a_tree_whose_end_of_an_alternate_content_is_written_in_a_comment_give_no_format(self, streamed,
                                                                                                                 monkeypatch):
        """The list of the choice was read where a comment before the alternate content held a closing tag."""
        monkeypatch.setattr(spreadsheet, "_MAX_STYLE_ENTRIES", 1)
        of_the_choice = f'<cellXfs count="3">{_GENERAL}{_TWO_DECIMALS}{_DATE}</cellXfs>'
        of_the_fallback = f'<cellXfs count="3">{_GENERAL}{_DATE}{_TWO_DECIMALS}</cellXfs>'
        wrapped = "<!--</mc:AlternateContent>-->" + _wrapped((_UNKNOWN, of_the_choice), fallback=of_the_fallback)
        data = _xlsx_with_styles(_GENERAL, damage=(f'<cellXfs count="3">{_GENERAL}</cellXfs>', wrapped))

        shown, warnings = _second_and_third(data)

        assert shown == ["45000", "45001"]
        assert warnings[0].endswith("so dates and amounts may appear as numbers.")

    @pytest.mark.parametrize("codec", ["utf-16", "utf-16-be"])
    def test_styles_too_large_for_a_tree_in_another_encoding_are_searched_for_the_word_as_they_are_read(self, streamed, monkeypatch, codec):
        """The bytes of a part in UTF-16 do not show the word; it is looked for in the text the patterns read."""
        monkeypatch.setattr(spreadsheet, "_MAX_STYLE_ENTRIES", 1)
        wrapped = _GENERAL + _wrapped((_UNKNOWN, _TWO_DECIMALS), fallback=_DATE) + _TWO_DECIMALS

        shown, warnings = _second_and_third(_xlsx_with_styles(wrapped, codec=codec))
        plain = _second_and_third(_xlsx_with_styles(_GENERAL + _DATE + _TWO_DECIMALS, codec=codec))

        assert shown == ["45000", "45001"]
        assert len(warnings) == 1 and warnings[0].endswith("so dates and amounts may appear as numbers.")
        assert plain == (["2023-03-15", "45001.00"], [self._LARGE])

    @pytest.mark.parametrize("of_the_choice", ['<cellXfs count="0"/>', '<cellXfs count="0"></cellXfs>', "<cellXfs><ext/></cellXfs>"])
    def test_styles_too_large_for_a_tree_say_so_where_the_first_list_of_cell_formats_holds_none(self, streamed, monkeypatch, of_the_choice):
        """The list of the choice, which Excel does not take: no format was read and the warning said they were."""
        monkeypatch.setattr(spreadsheet, "_MAX_STYLE_ENTRIES", 1)
        of_the_fallback = f'<cellXfs count="3">{_GENERAL}{_DATE}{_TWO_DECIMALS}</cellXfs>'
        wrapped = _wrapped((_UNKNOWN, of_the_choice), fallback=of_the_fallback)
        data = _xlsx_with_styles(_GENERAL, damage=(f'<cellXfs count="3">{_GENERAL}</cellXfs>', wrapped))

        shown, warnings = _second_and_third(data)

        assert shown == ["45000", "45001"]
        assert len(warnings) == 1 and warnings[0].endswith("so dates and amounts may appear as numbers.")

    def test_styles_too_large_for_a_tree_are_searched_to_their_end_for_the_word(self, streamed, monkeypatch):
        monkeypatch.setattr(spreadsheet, "_MAX_STYLE_ENTRIES", 1)
        far = _GENERAL + _DATE + _TWO_DECIMALS + "<!--" + "." * 2_000_000 + "AlternateContent-->"

        shown, warnings = _second_and_third(_xlsx_with_styles(far))

        assert shown == ["45000", "45001"]
        assert warnings[0].endswith("so dates and amounts may appear as numbers.")

    def test_styles_too_large_for_a_tree_give_no_format_under_a_wrapper_far_into_the_list(self, streamed, monkeypatch):
        monkeypatch.setattr(spreadsheet, "_MAX_STYLE_ENTRIES", 1)
        formats = _GENERAL + _DATE + _TWO_DECIMALS + _GENERAL * 40 + _wrapped((_UNKNOWN, _TWO_DECIMALS), fallback=_DATE)

        shown, warnings = _second_and_third(_xlsx_with_styles(formats))

        assert shown == ["45000", "45001"]
        assert warnings[0].endswith("so dates and amounts may appear as numbers.")

    def test_styles_too_large_for_a_tree_know_alternate_content_under_any_prefix(self, streamed, monkeypatch):
        """The prefix is the document's to choose, in any letters; read whole, the same styles give the date and the amount."""
        formats = _GENERAL + _wrapped((_UNKNOWN, _TWO_DECIMALS), fallback=_DATE).replace("mc:", "\u00e9:") + _TWO_DECIMALS
        data = _xlsx_with_styles(formats, bound=f'xmlns:\u00e9="{_MC}"')
        whole = _second_and_third(data)
        monkeypatch.setattr(spreadsheet, "_MAX_STYLE_ENTRIES", 1)

        shown, warnings = _second_and_third(data)

        assert whole == (["2023-03-15", "45001.00"], [])
        assert shown == ["45000", "45001"]
        assert warnings[0].endswith("so dates and amounts may appear as numbers.")

    def test_styles_too_large_for_a_tree_give_no_format_under_a_wrapped_number_format(self, streamed, monkeypatch):
        """The first number format of an id was kept, which is the one of the choice: `45000.0` for a date."""
        monkeypatch.setattr(spreadsheet, "_MAX_STYLE_ENTRIES", 1)
        number_formats = _wrapped((_UNKNOWN, '<numFmt numFmtId="164" formatCode="0.0"/>'),
                                  fallback='<numFmt numFmtId="164" formatCode="yyyy-mm-dd"/>')

        shown, warnings = _second_and_third(_xlsx_with_styles(_GENERAL + _cell_format(164) + _TWO_DECIMALS, number_formats=number_formats))

        assert shown == ["45000", "45001"]
        assert warnings[0].endswith("so dates and amounts may appear as numbers.")

    def test_styles_too_large_for_a_tree_give_no_format_where_the_whole_list_is_wrapped(self, streamed, monkeypatch):
        """The list of the choice was read, which Excel does not take: the date had two decimals."""
        monkeypatch.setattr(spreadsheet, "_MAX_STYLE_ENTRIES", 1)
        of_the_choice = f'<cellXfs count="3">{_GENERAL}{_TWO_DECIMALS}{_DATE}</cellXfs>'
        of_the_fallback = f'<cellXfs count="3">{_GENERAL}{_DATE}{_TWO_DECIMALS}</cellXfs>'
        wrapped = _wrapped((_UNKNOWN, of_the_choice), fallback=of_the_fallback)
        data = _xlsx_with_styles(_GENERAL, damage=(f'<cellXfs count="3">{_GENERAL}</cellXfs>', wrapped))

        shown, warnings = _second_and_third(data)

        assert shown == ["45000", "45001"]
        assert warnings[0].endswith("so dates and amounts may appear as numbers.")

    @pytest.mark.parametrize("codec", ["utf-16", "utf-16-be", "utf-32", "utf-32-be"])
    def test_styles_written_in_another_encoding_are_read_the_same(self, streamed, codec):
        formats = _GENERAL + _wrapped((_UNKNOWN, _TWO_DECIMALS), fallback=_DATE) + _TWO_DECIMALS

        assert _second_and_third(_xlsx_with_styles(formats, codec=codec)) == (["2023-03-15", "45001.00"], [])

    def test_fallback_written_before_the_choice_that_is_taken_is_not_the_entry(self, streamed):
        fallback_first = (f'<mc:AlternateContent xmlns:mc="{_MC}"><mc:Fallback>{_TWO_DECIMALS}</mc:Fallback>'
                          f"<mc:Choice {_X14}>{_DATE}</mc:Choice></mc:AlternateContent>")

        assert _second_and_third(_xlsx_with_styles(_GENERAL + fallback_first + _TWO_DECIMALS)) == (["2023-03-15", "45001.00"], [])

    def test_alternate_content_three_deep_is_settled(self, streamed):
        entry = _DATE
        for _ in range(3):
            entry = _alternate((_UNKNOWN, _TWO_DECIMALS), fallback=entry)
        formats = _GENERAL + entry.replace("<mc:AlternateContent>", f'<mc:AlternateContent xmlns:mc="{_MC}">', 1) + _TWO_DECIMALS

        assert _second_and_third(_xlsx_with_styles(formats)) == (["2023-03-15", "45001.00"], [])

    def test_list_of_the_fallback_is_the_list_where_the_whole_list_is_wrapped(self, streamed):
        """The rule is the same around a list as around an entry of it: Excel shows the date and the amount of the
        fallback's list of cell formats, and strikes the cell the fallback's list of fonts strikes."""
        of_the_choice = f'<cellXfs count="3">{_GENERAL}{_TWO_DECIMALS}{_DATE}</cellXfs>'
        of_the_fallback = f'<cellXfs count="3">{_GENERAL}{_DATE}{_TWO_DECIMALS}</cellXfs>'
        wrapped = _wrapped((_UNKNOWN, of_the_choice), fallback=of_the_fallback)
        data = _xlsx_with_styles(_GENERAL, damage=(f'<cellXfs count="3">{_GENERAL}</cellXfs>', wrapped))

        assert _second_and_third(data) == (["2023-03-15", "45001.00"], [])

    def test_fonts_of_the_fallback_are_the_fonts_where_their_whole_list_is_wrapped(self, streamed):
        of_the_choice = f'<fonts count="3">{_PLAIN_FONT}{_PLAIN_FONT}{_STRUCK_FONT}</fonts>'
        of_the_fallback = f'<fonts count="3">{_PLAIN_FONT}{_STRUCK_FONT}{_PLAIN_FONT}</fonts>'
        wrapped = _wrapped((_UNKNOWN, of_the_choice), fallback=of_the_fallback)
        formats = _cell_format(0, 0) + _cell_format(0, 1) + _cell_format(0, 2)
        data = _xlsx_with_styles(formats, fonts=_PLAIN_FONT, damage=(f'<fonts count="3">{_PLAIN_FONT}</fonts>', wrapped))

        assert _second_and_third(data) == (["~~45000~~", "45001"], [])

    @pytest.mark.parametrize("prefix", ["", "x", "a0"])
    def test_entry_is_written_as_it_was(self, prefix):
        """What a choice holds is written as text here: the characters that text cannot hold as they are, attributes and
        elements of other namespaces (one prefix is that of the list itself), text and what follows a child, a comment and
        a processing instruction, an alternate content inside the entry. A comment between the entries of the branch is
        not one of them."""
        lead, bound = (f"{prefix}:", f'xmlns:{prefix}="http://mirage.invalid/main"') if prefix else ("", 'xmlns="http://mirage.invalid/main"')
        inner = _alternate((_UNKNOWN, "<n:gone/>"), fallback="<n:kept/>")
        entry = (f'<{lead}font xmlns:n="http://mirage.invalid/n" xml:space="preserve" n:code="a &amp; &lt;b&gt; &quot;c&quot; &#10;d&#9;e" '
                 f'plain="\'">one &amp; &lt;two&gt;<n:child n:x="1" xmlns:o="http://mirage.invalid/o" o:y="2"><{lead}back/></n:child>tail'
                 f'{inner}<!-- inside --><?keep this?><bare xmlns=""><deep/><m:main xmlns:m="http://mirage.invalid/main"><m:under/></m:main></bare><xml:odd xml:lang="en"><{lead}under/></xml:odd><{lead}last>text &amp; more</{lead}last></{lead}font>')
        fallback = f"{entry}<!-- between --><{lead}font/>"
        part = (f'<{lead}styleSheet {bound} xmlns:mc="{_MC}"><{lead}fonts>{_alternate((_UNKNOWN, f"<{lead}font/>"), fallback=fallback)}'
                f"</{lead}fonts></{lead}styleSheet>").encode()

        written = etree.fromstring(styles_excel_takes(part))
        expected = etree.fromstring(f'<{lead}styleSheet {bound} xmlns:mc="{_MC}"><{lead}fonts>{entry.replace(inner, "<n:kept/>")}'
                                    f"<{lead}font/></{lead}fonts></{lead}styleSheet>")

        def seen(element: etree._Element) -> tuple:
            if not isinstance(element.tag, str):
                return (element.tag, element.text)
            return (element.tag, sorted(element.items()), element.text, [(seen(child), child.tail) for child in element])

        assert seen(written) == seen(expected)

    @staticmethod
    def _seen(element: etree._Element) -> tuple:
        """An element as a reader sees it: names with their namespaces, attributes, text, and the same of what it holds."""
        if not isinstance(element.tag, str):
            return (element.tag, getattr(element, "target", None), element.text)
        return (element.tag, sorted(element.items()), element.text,
                [(TestXlsxStylesAlternateContent._seen(child), child.tail) for child in element])

    @pytest.mark.parametrize("kind", ["elements", "attributes", "prefix of the list", "namespaces bound on the entries"])
    def test_styles_written_again_do_not_grow_with_the_names_of_their_namespaces(self, kind):
        """A namespace is bound once, on the root, however many elements and attributes name it, and an entry is not
        written under the prefix of its list when that is long. Each element of another namespace than the one above it
        was written with a declaration of its own: 40,000 of them under a name of 20,000 letters, in a workbook of
        2.4 KB, were 800 MB of text, 4.0 s and 4.1 GB."""
        long = "u" * 250  # a namespace of more than 256 bytes is not written at all
        main = "http://mirage.invalid/main"
        if kind == "elements":
            entries, inside, around = f'<xf>{"<p:a/>" * 400}</xf>', "", f'xmlns:p="urn:{long}"'
        elif kind == "attributes":
            entries, inside, around = '<xf p:k="1"/>' * 400, "", f'xmlns:p="urn:{long}"'
        elif kind == "prefix of the list":
            long = "u" * 2000
            entries, inside, around = "<x:xf/>" * 400, f"{long}:", f'xmlns:x="{main}" xmlns:{long}="{main}"'
        else:
            entries, inside, around = f'<xf xmlns:p="urn:{long}"><p:a p:k="1"/></xf>' * 4 + "<xf/>" * 400, "", ""
        part = (f'<styleSheet xmlns="{main}" xmlns:mc="{_MC}" {around}><{inside}cellXfs>'
                f'{_alternate((_UNKNOWN, "<xf/>"), fallback=entries)}</{inside}cellXfs></styleSheet>')
        plain = part.replace(_alternate((_UNKNOWN, "<xf/>"), fallback=entries), entries)

        written = styles_excel_takes(part.encode())

        assert self._seen(etree.fromstring(written)) == self._seen(etree.fromstring(plain))
        assert len(written) < 4 * len(part)  # 30 times the part for elements before, and with the length of the name

    def test_name_of_a_namespace_is_written_as_an_attribute_holds_it(self):
        """The namespaces of what is written are bound in text, on the root: `&` in a name is written as text writes it.
        The name is the one the parser of the converter reads: before 2.14 libxml2 leaves it `&#38;` there."""
        entry = ('<font xmlns:n="urn:a?b=1&amp;c=\'2\'" xmlns:o="urn:o&amp;o" o:code="1"><n:child/><n:other o:x="2"/>'
                 '<third xmlns="urn:d&amp;d"><inner/></third></font>')
        part = f'<styleSheet xmlns:mc="{_MC}"><fonts>{_alternate((_UNKNOWN, "<font/>"), fallback=entry)}</fonts></styleSheet>'

        written = etree.fromstring(styles_excel_takes(part.encode()))

        assert self._seen(written) == self._seen(etree.fromstring(
            f'<styleSheet xmlns:mc="{_MC}"><fonts>{entry}</fonts></styleSheet>', parser=_xlsx_styles._xml_parser()))
        assert written[0][0][0].tag.replace("&#38;", "&") == "{urn:a?b=1&c='2'}child"

    def test_characters_that_text_cannot_hold_are_written_as_references(self):
        """`]]>` is not text as it is, and a carriage return written as it is comes back as a line feed, in an attribute
        as in text."""
        entry = '<font name="a&#13;b&#10;c&#9;d">one ]]&gt; two&#13;three<b/>after&#13;]]&gt;</font>'
        part = f'<styleSheet xmlns:mc="{_MC}"><fonts>{_alternate((_UNKNOWN, "<font/>"), fallback=entry)}</fonts></styleSheet>'

        font = etree.fromstring(styles_excel_takes(part.encode()))[0][0]

        assert (font.get("name"), font.text, font[0].tail) == ("a\rb\nc\td", "one ]]> two\rthree", "after\r]]>")

    def test_instruction_without_text_is_written_without_any(self):
        entry = "<font><?first?><?second with text?><!----></font>"
        part = f'<styleSheet xmlns:mc="{_MC}"><fonts>{_alternate((_UNKNOWN, "<font/>"), fallback=entry)}</fonts></styleSheet>'

        font = etree.fromstring(styles_excel_takes(part.encode()))[0][0]

        assert [(child.target, child.text) if child.tag is etree.PI else child.text for child in font] == [
            ("first", ""), ("second", "with text"), ""]  # as lxml reads `<?first?>` and `<!---->` themselves

    def test_alternate_content_that_binds_namespaces_itself_is_taken_out_with_them(self):
        """The emptied element that marks the place keeps the namespaces it bound, written in its tag by lxml: the tag is
        found with them, whatever their names hold, and what the entries need of them is bound on the root."""
        bound = """xmlns:q="urn:q&amp;'q'" xmlns:r="urn:r'r" xmlns="urn:other" other="a &gt; b" q:more='"' """
        wrapped = (f'<mc:AlternateContent {bound}><mc:Choice Requires="x99" xmlns:x99="http://mirage.invalid/ns2099"><font/></mc:Choice>'
                   '<mc:Fallback><font q:a="1"><r:b/></font><font/></mc:Fallback></mc:AlternateContent>')
        part = f'<s:styleSheet xmlns:s="urn:main" xmlns:mc="{_MC}"><s:fonts><s:font/>{wrapped}tail{wrapped}</s:fonts></s:styleSheet>'

        written = styles_excel_takes(part.encode())
        fonts = etree.fromstring(written)[0]

        assert [child.tag for child in fonts] == ["{urn:main}font"] + ["{urn:other}font"] * 4
        assert [child.tail for child in fonts] == [None, None, "tail", None, None]
        [(name, value)] = fonts[1].items()  # before 2.14 libxml2 leaves the `&` of the name a reference
        assert (name.replace("&#38;", "&"), value, fonts[1][0].tag) == ("{urn:q&'q'}a", "1", "{urn:r'r}b")
        assert b"AlternateContent" not in written

    def test_text_around_the_entries_of_a_branch_is_left_out_and_the_text_after_the_alternate_content_stays(self):
        wrapped = ('<mc:AlternateContent><!-- first -->before<mc:Choice Requires="x99" xmlns:x99="http://mirage.invalid/ns2099"><a/></mc:Choice>between'
                   "<mc:Fallback>first<b>inside<c/>kept</b>second<d/>third</mc:Fallback>last</mc:AlternateContent>after")
        part = f'<styleSheet xmlns:mc="{_MC}"><fonts>lead{wrapped}</fonts></styleSheet>'

        written = styles_excel_takes(part.encode())

        assert written.endswith(f'<styleSheet xmlns:mc="{_MC}"><fonts>lead<b>inside<c/>kept</b><d/>after</fonts></styleSheet>'.encode())

    def test_text_and_comments_around_the_entries_of_an_alternate_content_inside_a_branch_are_left_out_too(self):
        inner = _alternate((_UNKNOWN, "<gone/>"), fallback="<!-- not an entry -->one<c/>two<?nor this?><d/>three")
        part = f'<styleSheet xmlns:mc="{_MC}"><fonts>{_alternate((_UNKNOWN, "<a/>"), fallback=f"<b/>{inner}<e/>")}</fonts></styleSheet>'

        assert styles_excel_takes(part.encode()).endswith(f'<styleSheet xmlns:mc="{_MC}"><fonts><b/><c/><d/><e/></fonts></styleSheet>'.encode())

    @pytest.mark.parametrize("lead", ["", "x:"])
    def test_entry_in_the_namespace_of_its_list_is_written_as_it_was(self, lead):
        """Without a prefix under a list that has none, and under the prefix of the list otherwise, which is bound where
        the list stands: 900,000 small elements inside one alternate content, each with a namespace declaration of its
        own, were 63 MB of text and 450 MB to read again."""
        bound = 'xmlns:x="http://mirage.invalid/main"' if lead else 'xmlns="http://mirage.invalid/main"'
        entries = f'<{lead}font><{lead}sz val="11"/></{lead}font><{lead}font/>'
        part = (f'<{lead}styleSheet {bound} xmlns:mc="{_MC}"><{lead}fonts>{_alternate((_UNKNOWN, ""), fallback=entries)}'
                f"</{lead}fonts></{lead}styleSheet>").encode()

        assert styles_excel_takes(part).endswith(
            f'<{lead}styleSheet {bound} xmlns:mc="{_MC}"><{lead}fonts>{entries}</{lead}fonts></{lead}styleSheet>'.encode())

    def test_each_alternate_content_of_a_list_is_settled(self, streamed):
        """One after another, the first with one inside it: none is passed over for standing after one that was taken out."""
        inner = _wrapped((_UNKNOWN, _TWO_DECIMALS), fallback=_DATE)
        formats = _wrapped((_UNKNOWN, _TWO_DECIMALS + _TWO_DECIMALS), fallback=_wrapped((_UNKNOWN, _DATE), fallback=_GENERAL)) \
            + _wrapped((_UNKNOWN, ""), fallback=inner) + _wrapped((_UNKNOWN, _DATE), fallback=_TWO_DECIMALS) + _wrapped((_UNKNOWN, _GENERAL))

        assert _second_and_third(_xlsx_with_styles(formats)) == (["2023-03-15", "45001.00"], [])

    def test_archive_openpyxl_reads_the_styles_from_is_the_archive_for_everything_else(self):
        """openpyxl asks it for the styles and nothing else; a later one that asks for more gets what the archive gives."""
        with zipfile.ZipFile(BytesIO(_xlsx_with_styles(_GENERAL + _DATE + _TWO_DECIMALS))) as archive:
            assert _openpyxl_reading._StylesExcelTakes(archive).namelist() == archive.namelist()

    def test_entries_too_many_to_hold_as_pieces_are_all_written(self):
        """The pieces of what is written are joined whenever there are more than 4,096."""
        entries = "<font/>" * 5000 + "<font>" + '<b val="1"/>' * 5000 + "</font>"
        part = f'<styleSheet xmlns:mc="{_MC}"><fonts>{_alternate((_UNKNOWN, "<font/>"), fallback=entries)}</fonts></styleSheet>'.encode()

        assert styles_excel_takes(part).endswith(f'<styleSheet xmlns:mc="{_MC}"><fonts>{entries}</fonts></styleSheet>'.encode())

    def test_long_text_and_long_value_are_written_in_their_place_among_the_pieces(self):
        """A text or a value of more than 4,096 characters is written by itself, with what it needs escaped."""
        plain, escaped, value = "p" * 5000, "a &amp; b &lt; c ]]&gt; " * 400, "v &quot;&#10;&#9; " * 900
        closed = "q ]]&gt; " * 800
        entries = f'<font/><font name="{value}" after="1">{plain}<b/>{escaped}<c>{escaped}</c>{plain}<d>{closed}</d></font><font/>'
        part = f'<styleSheet xmlns:mc="{_MC}"><fonts>{_alternate((_UNKNOWN, "<font/>"), fallback=entries)}</fonts></styleSheet>'

        written = etree.fromstring(styles_excel_takes(part.encode()))

        assert self._seen(written) == self._seen(etree.fromstring(f'<styleSheet xmlns:mc="{_MC}"><fonts>{entries}</fonts></styleSheet>'))

    @pytest.mark.parametrize("entries", [
        "<font>" + ("<b>\U0001f600" + "t" * 3999 + "</b>") * 2000 + "</font>",
        "<font>" + "".join(f'<b val="{number:040}"/>' for number in range(160_000)) + "</font>",
        "<font>" + "<b/>" * 500_000 + "</font>",
    ], ids=["texts", "elements side by side", "elements without values"])
    def test_what_an_entry_holds_is_not_held_many_times_over(self, entries):
        """The pieces were kept as characters until the end and joined at once: with one emoji among them a character
        takes four bytes, and 100 MB of text in one alternate content took 1.1 GB more than the part. Here 8,000,000
        characters in 2,000 texts: 51 MB at once before, of which 32 MB the same text as characters twice; and
        elements side by side, whose pieces were joined only where an element ends."""
        part = f'<styleSheet xmlns:mc="{_MC}"><fonts>{_alternate((_UNKNOWN, "<font/>"), fallback=entries)}</fonts></styleSheet>'.encode()

        tracemalloc.start()
        try:
            written = styles_excel_takes(part)
            peak = tracemalloc.get_traced_memory()[1]
        finally:
            tracemalloc.stop()

        assert len(written) > 0.9 * len(part)
        assert peak < 2.5 * len(part)  # what the alternate content holds as bytes, and the part written again

    def test_long_text_is_not_held_as_characters_beside_the_others(self):
        """It is turned into bytes by itself: among the pieces it was copied twice more as characters, four bytes each
        with one emoji in it (2,000,000 characters: 26 MB before, 12 MB now, of which 8 MB are the text as lxml gives it)."""
        entries = "<font><b>\U0001f600" + "t" * 2_000_000 + "</b></font>"
        part = f'<styleSheet xmlns:mc="{_MC}"><fonts>{_alternate((_UNKNOWN, "<font/>"), fallback=entries)}</fonts></styleSheet>'.encode()

        tracemalloc.start()
        try:
            written = styles_excel_takes(part)
            peak = tracemalloc.get_traced_memory()[1]
        finally:
            tracemalloc.stop()

        assert len(written) > len(part) * 0.9
        assert peak < 9 * len(part)

    def test_what_was_written_is_not_joined_while_the_tree_holds_it(self):
        entries = f"<font><b>{'t' * 4000}</b></font>" * 1000
        root = etree.fromstring(f'<fonts xmlns:mc="{_MC}">{_alternate((_UNKNOWN, ""), fallback=entries)}</fonts>')
        settle_alternate_content(root, alternate_content.UNDERSTOOD_BY_EXCEL)

        tracemalloc.start()
        try:
            written = _xlsx_styles._write_shown(root[0], "", (None, ""), _xlsx_styles._Bound("n"))
            peak = tracemalloc.get_traced_memory()[1]
        finally:
            tracemalloc.stop()

        assert b"".join(written) == entries.encode()
        assert peak < 1.3 * len(entries)

    def test_values_of_one_element_are_not_held_many_times_over(self):
        """A start tag may hold 10 MB of values: the pieces are joined between them too (2,000 values of 4,000
        characters with an emoji were held 12 times over)."""
        values = " ".join(f'a{number}="\U0001f600{"v" * 3999}"' for number in range(2000))
        part = (f'<styleSheet xmlns:mc="{_MC}"><fonts>{_alternate((_UNKNOWN, "<font/>"), fallback=f"<font {values}/>")}'
                "</fonts></styleSheet>").encode()

        tracemalloc.start()
        try:
            written = styles_excel_takes(part)
            peak = tracemalloc.get_traced_memory()[1]
        finally:
            tracemalloc.stop()

        assert len(written) > len(part) * 0.9
        assert peak < 6 * len(part)  # lxml gives the values of an element all at once, as characters: four bytes each here

    def test_entry_as_deep_as_a_part_may_be_is_written(self):
        """The parser refuses a part deeper than 256 elements. The writing does not call itself for each of them: called
        where a program has 150 calls left, it raised `RecursionError`, which the reader took for a damaged workbook."""
        deep = "<e>" * 250 + "</e>" * 250
        part = f'<styleSheet xmlns:mc="{_MC}"><fonts>{_alternate((_UNKNOWN, "<e/>"), fallback=deep)}</fonts></styleSheet>'.encode()

        def called_under(calls: int) -> bytes:
            return called_under(calls - 1) if calls else styles_excel_takes(part)

        calls_made = 0
        frame = sys._getframe()
        while frame is not None:
            calls_made, frame = calls_made + 1, frame.f_back
        written = called_under(sys.getrecursionlimit() - calls_made - 150)

        assert written.endswith(f'<styleSheet xmlns:mc="{_MC}"><fonts>{"<e>" * 249}<e/>{"</e>" * 249}</fonts></styleSheet>'.encode())

    @pytest.mark.parametrize("digest", ["0" * 16, hashlib.sha256(b"").hexdigest()[:16]], ids=["zeros", "of nothing"])
    def test_name_that_looks_like_a_mark_is_left_alone(self, digest):
        """The place of each alternate content is marked by a name that the part cannot hold: part of the SHA-256 of
        itself, not of anything a document can know beforehand."""
        looks = "m" + digest
        part = (f'<fonts xmlns:mc="{_MC}" n{digest}=""><{looks}/>{_alternate((_UNKNOWN, "<a/>"), fallback="<b/>")}<{looks} a="1"/></fonts>').encode()

        written = etree.fromstring(styles_excel_takes(part))

        assert [child.tag for child in written] == [looks, "b", looks]
        assert written.get("n" + digest) == ""

    def test_part_that_holds_its_own_mark_is_left_as_it_is(self, monkeypatch):
        """None can; were one found, what is written would be put in the wrong places."""
        class Known:
            @staticmethod
            def sha256(data: bytes) -> object:
                return type("Digest", (), {"hexdigest": staticmethod(lambda: "0" * 64)})

        monkeypatch.setattr(_xlsx_styles, "hashlib", Known)
        part = f'<fonts xmlns:mc="{_MC}"><m{"0" * 16}/>{_alternate((_UNKNOWN, "<a/>"), fallback="<b/>")}</fonts>'.encode()

        assert styles_excel_takes(part) is part

    def test_prefix_a_list_binds_is_not_one_that_is_bound_on_the_root_for_what_is_written(self):
        """The prefixes bound on the root begin with part of the SHA-256 of the part: `n0`, bound to something else on the
        list, would give the first namespace that is written the meaning the list gives it."""
        entry = '<font xmlns:p="urn:p" xmlns:q="urn:q"><p:a/><q:b/><n0:c/><n1:d/></font>'
        fonts = '<fonts xmlns:n0="urn:zero" xmlns:n1="urn:one">{}</fonts>'
        part = f'<styleSheet xmlns:mc="{_MC}">{fonts.format(_alternate((_UNKNOWN, "<font/>"), fallback=entry))}</styleSheet>'

        written = etree.fromstring(styles_excel_takes(part.encode()))

        assert self._seen(written) == self._seen(etree.fromstring(f'<styleSheet xmlns:mc="{_MC}">{fonts.format(entry)}</styleSheet>'))

    @pytest.mark.parametrize(("letters", "kept"), [(16, True), (17, False)])
    def test_entries_are_written_under_the_prefix_of_their_list_when_it_is_short(self, letters, kept):
        """A list can stand under one prefix of a namespace and its entries under another: under a prefix of 10,000
        letters 20,000 entries were written 200 MB long."""
        long = "p" * letters
        part = (f'<x:styleSheet xmlns:x="urn:main" xmlns:{long}="urn:main" xmlns:mc="{_MC}"><{long}:fonts>'
                f'{_alternate((_UNKNOWN, "<x:font/>"), fallback="<x:font/>")}</{long}:fonts></x:styleSheet>').encode()

        written = styles_excel_takes(part)

        assert etree.fromstring(written)[0][0].tag == "{urn:main}font"
        assert (f"<{long}:font/>".encode() in written) is kept

    def test_styles_whose_root_is_alternate_content_are_left_as_they_are(self, streamed):
        """openpyxl reads no styles in them, as before, and the cells are read."""
        data = builder.zip_with(_xlsx_with_styles(_GENERAL + _DATE + _TWO_DECIMALS), edit={
            "xl/styles.xml": lambda xml: _wrapped((_X14, xml), fallback=xml.replace('numFmtId="14"', 'numFmtId="2"'))})

        assert _second_and_third(data) == (["45000", "45001"], [])

    def test_openpyxl_outside_a_conversion_reads_the_styles_as_it_does(self):
        """The copy is made only while this module reads: another use of openpyxl in the process sees the part as written."""
        formats = _GENERAL + _wrapped((_UNKNOWN, _TWO_DECIMALS), fallback=_DATE) + _TWO_DECIMALS
        data = _xlsx_with_styles(formats)
        convert(data, "a.xlsx")

        with pytest.raises(IndexError):  # the third cell format, which openpyxl has not counted
            openpyxl.load_workbook(BytesIO(data))

    def test_styles_are_not_charged_to_the_budget_of_markup(self, streamed, monkeypatch):
        """They have a bound of their own, which reduces them and refuses no workbook; openpyxl's tree of them is not
        charged either. Here the fonts alone are 8,000 tags, under a budget of 3,000."""
        monkeypatch.setattr(_xml, "_FEWEST_TAGS", 3000)
        monkeypatch.setattr(_xml, "_BYTES_PER_TAG", 1 << 40)
        formats = _GENERAL + _wrapped((_UNKNOWN, _TWO_DECIMALS), fallback=_DATE) + _TWO_DECIMALS

        assert _second_and_third(_xlsx_with_styles(formats, fonts=_PLAIN_FONT * 2000)) == (["2023-03-15", "45001.00"], [])

    def test_styles_without_alternate_content_go_to_openpyxl_as_they_are(self):
        """Nearly every workbook; and so does a part that cannot be parsed, or that holds the word and none of it."""
        plain = b'<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><fonts count="0"/></styleSheet>'
        broken = b"<styleSheet><mc:AlternateContent></styleSheet>"
        named = plain.replace(b'<fonts count="0"/>', b'<fonts><font><name val="AlternateContent"/></font></fonts>')
        wide = plain.decode().encode("utf-16")

        for part in (plain, broken, named, wide):
            assert styles_excel_takes(part) is part

    @pytest.mark.parametrize(("part", "parsed"), [
        (b'<?xml version="1.0"?><styleSheet/>', False),
        (b'\xef\xbb\xbf\n <styleSheet/>', False),
        ('<?xml version="1.0" encoding="utf-16"?><styleSheet/>'.encode("utf-16-le"), True),
        ('<?xml version="1.0" encoding="utf-32"?><styleSheet/>'.encode("utf-32-be"), True),
        ('<?xml version="1.0" encoding="IBM037"?><styleSheet/>'.encode("cp037"), True),
        (b"", True),
    ], ids=["ASCII", "UTF-8 with its mark", "UTF-16", "UTF-32", "EBCDIC", "empty"])
    def test_styles_whose_bytes_cannot_show_the_word_are_parsed_to_know(self, monkeypatch, part, parsed):
        """The search of the bytes tells only for an encoding that writes the letters of ASCII as they are. What a parser
        makes of the others is the platform's (EBCDIC is read where libxml2 has the tables), so the part is asked."""
        asked = []
        monkeypatch.setattr(_xlsx_styles, "_xml_parser", lambda: asked.append(True) or etree.XMLParser())

        styles_excel_takes(part)

        assert bool(asked) is parsed

    @pytest.mark.parametrize(("declaration", "shown"), [
        ("", True), ('<?xml version="1.0"?>', True), ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>', True),
        ("<?xml version='1.0' encoding='utf-8'?>", True), ('<?xml version="1.0" encoding="us-ascii"?>', True),
        ('<?xml version="1.0" encoding="ISO-8859-1"?>', True), ('<?xml version="1.0" encoding="windows-1252"?>', True),
        ('<?xml version="1.0" encoding="UTF-7"?>', False), ('<?xml version="1.0" encoding="HZ-GB-2312"?>', False),
        ('<?xml version="1.0" encoding="ISO-2022-JP"?>', False), ('<?xml version="1.0" encoding="ISO-2022-KR"?>', False),
        ('<?xml version="1.0" encoding="JAVA"?>', False), ('<?xml version="1.0" encoding="EUC-KR"?>', False),
        ('<?xml version="1.0" encoding="UTF-8"' + " " * 2000 + "?>", False), ('<?xml version="1.0" encoding="UTF-7"', False),
        (" " * 20, True), ('<?xml version="1.0"?><a encoding="UTF-7"/>', True),
    ])
    def test_part_shows_its_letters_only_in_an_encoding_known_to_write_them_as_they_are(self, declaration, shown):
        """In UTF-7 a letter can be written `+AEE-`, in the ISO-2022 encodings and in HZ after an escape or across a line
        that is continued, in the encoding libxml2 calls JAVA as `\\u0041`, and libxml2 reads them all: a search of the
        bytes for a name tells nothing there. The list is of the encodings known to be safe, not of those known not to be."""
        assert shows_its_letters(f"{declaration}<styleSheet/>".encode()) is shown

    def test_alternate_content_whose_name_the_encoding_writes_another_way_is_settled(self, streamed):
        """In UTF-7 the word is not among the bytes of the part: the part was passed to openpyxl as it was."""
        formats = _GENERAL + _wrapped((_UNKNOWN, _TWO_DECIMALS), fallback=_DATE) + _TWO_DECIMALS

        def in_utf7(xml: str) -> str:
            body = xml.split("?>", 1)[-1].replace("AlternateContent", "+AEE-lternateContent")
            assert body.isascii() and "+AEE-" in body and "+" not in body.replace("+AEE-", "")
            return '<?xml version="1.0" encoding="UTF-7"?>' + body

        data = builder.zip_with(_xlsx_with_styles(formats), edit={"xl/styles.xml": in_utf7})
        with zipfile.ZipFile(BytesIO(data)) as archive:
            part = archive.read("xl/styles.xml")
        try:
            etree.fromstring(part)
        except etree.XMLSyntaxError:
            pytest.skip("this build of libxml2 does not read UTF-7")

        assert b"AlternateContent" not in part
        assert _second_and_third(data) == (["2023-03-15", "45001.00"], [])


class TestChildrenShown:
    """`children_shown`, for a reader that counts the entries of a list by their place."""

    def test_entries_of_the_branch_stand_in_the_place_of_the_wrapper_in_their_order(self):
        inner = _alternate((_X14, "<b/>"), fallback="<x/>").replace("<mc:Choice", "<!-- a comment --><mc:Choice", 1)
        wrapped = _alternate((_UNKNOWN, "<x/>"), fallback=f"<b/><!-- a comment --><other/>{inner}")
        root = etree.fromstring(f'<fonts xmlns:mc="{_MC}"><b/>{wrapped}<other/><b/>{_alternate((_UNKNOWN, "<b/>"))}</fonts>')
        for number, entry in enumerate(root.iter("b")):
            entry.set("n", str(number))
        settle_alternate_content(root, alternate_content.UNDERSTOOD_BY_EXCEL)

        assert [entry.get("n") for entry in children_shown(root, "b")] == ["0", "1", "2", "3"]

    def test_fallback_left_beside_the_choice_that_is_shown_holds_no_entry(self):
        root = etree.fromstring(f"""<fonts xmlns:mc="{_MC}">{_alternate((_X14, '<b n="choice"/>'), fallback='<b n="fallback"/>')}</fonts>""")
        settle_alternate_content(root, alternate_content.UNDERSTOOD_BY_EXCEL)

        assert root[0].find(f"{{{_MC}}}Fallback") is not None
        assert [entry.get("n") for entry in children_shown(root, "b")] == ["choice"]

    def test_fallback_written_before_a_choice_that_is_not_understood_is_what_is_shown(self):
        root = etree.fromstring(f'''<s xmlns:mc="{_MC}"><mc:AlternateContent><mc:Fallback><b n="fallback"/></mc:Fallback>'''
                                f'''<mc:Choice {_UNKNOWN}><b n="choice"/></mc:Choice></mc:AlternateContent></s>''')
        settle_alternate_content(root, alternate_content.UNDERSTOOD_BY_EXCEL)

        assert [entry.get("n") for entry in children_shown(root, "b")] == ["fallback"]

    def test_alternate_content_as_deep_as_a_part_may_be_needs_no_calls(self):
        inner = '<b n="deep"/>'
        for _ in range(120):
            inner = _alternate((_UNKNOWN, ""), fallback=inner + "<b/>")
        root = etree.fromstring(f'<s xmlns:mc="{_MC}">{inner}</s>')
        settle_alternate_content(root, alternate_content.UNDERSTOOD_BY_EXCEL)
        depth, limit = len(inspect.stack(0)), sys.getrecursionlimit()

        sys.setrecursionlimit(depth + 40)
        try:
            shown = [entry.get("n") for entry in children_shown(root, "b")]
        finally:
            sys.setrecursionlimit(limit)

        assert shown == ["deep"] + [None] * 120

    def test_children_of_several_names_come_in_the_order_they_stand_in(self):
        root = etree.fromstring(f"""<s xmlns:mc="{_MC}"><a n="0"/><c/>{_alternate((_UNKNOWN, '<a n="x"/>'), fallback='<b n="1"/><c/><a n="2"/>')}<b n="3"/></s>""")
        settle_alternate_content(root, alternate_content.UNDERSTOOD_BY_EXCEL)

        assert [(entry.tag, entry.get("n")) for entry in children_shown(root, "a", "b")] == [("a", "0"), ("b", "1"), ("a", "2"), ("b", "3")]


_CORRUPTED = "Some cell style information is corrupted, so only number and date display formats were kept."


def _reads_a_tag_of_ten_million_bytes() -> bool:
    """Whether the parser openpyxl reads a part with does: it depends on the libxml2 that lxml was built with."""
    try:
        openpyxl_fromstring(b'<a b="' + b"&quot;" * 1_700_000 + b'"/>')
    except etree.XMLSyntaxError:
        return False
    return True


class TestXlsxStylesNotWritten:
    """Styles that cannot be given to openpyxl with their alternate content settled are read with the stylesheet
    reduced to display formats, which settles the same tree and writes nothing: the formats keep their places, and the
    warning says that only they were kept. The first version of the writing refused these workbooks, or took minutes."""

    _FORMATS = _GENERAL + _wrapped((_UNKNOWN, _TWO_DECIMALS), fallback=_DATE) + _TWO_DECIMALS

    @pytest.fixture(params=[False, True], ids=["full-load", "streamed"])
    def streamed(self, request, monkeypatch):
        """Both ways a sheet is read: loaded whole, and streamed (a merged-cell cap below zero streams every sheet)."""
        if request.param:
            monkeypatch.setattr(spreadsheet, "_MAX_MERGED_CELLS", -1)

    @pytest.mark.parametrize("declared", [
        ("<styleSheet ", '<!DOCTYPE styleSheet [<!ENTITY e "1">]><styleSheet e="&e;" '),
        ("<styleSheet ", '<!DOCTYPE other [<!ENTITY e "1">]><styleSheet e="&e;" '),
        ("<styleSheet ", "<!DOCTYPE styleSheet><styleSheet "),
        ("<styleSheet ", '<!DOCTYPE styleSheet [<!ATTLIST xf numFmtId CDATA "2">]><styleSheet '),
    ], ids=["entity", "name that is not the root's", "nothing declared", "default of an attribute"])
    def test_styles_with_a_document_type(self, streamed, declared):
        """A part of an Office document may not have one. lxml leaves it out of what it writes when its name is not the
        root's, and an entity named outside the alternate content then named nothing: the workbook was refused."""
        assert _second_and_third(_xlsx_with_styles(self._FORMATS, damage=declared)) == (["2023-03-15", "45001.00"], [_CORRUPTED])

    def test_styles_with_a_document_type_and_no_alternate_content_go_to_openpyxl_as_they_are(self, streamed):
        declared = ("<styleSheet ", '<!DOCTYPE other [<!ENTITY e "AlternateContent">]><styleSheet e="&e;" ')

        assert _second_and_third(_xlsx_with_styles(_GENERAL + _DATE + _TWO_DECIMALS, damage=declared)) == (["2023-03-15", "45001.00"], [])

    @pytest.mark.parametrize("entry", [
        '<xf numFmtId="14"><p:a xmlns:p="urn:{long}"/></xf>',
        '<xf numFmtId="14" xmlns:p="urn:{long}" p:k="1"/>',
    ], ids=["element", "attribute"])
    def test_namespace_whose_name_is_long(self, streamed, entry):
        """lxml makes the name of an element anew each time, as long as its namespace is, and a document binds a
        namespace once and names it as often as it likes: 300,000 elements under a name of 100,000 letters took 9.3 s."""
        formats = _GENERAL + _wrapped((_UNKNOWN, _TWO_DECIMALS), fallback=entry.format(long="u" * 300)) + _TWO_DECIMALS

        assert _second_and_third(_xlsx_with_styles(formats)) == (["2023-03-15", "45001.00"], [_CORRUPTED])

    @pytest.mark.parametrize("bound", [
        'xmlns:p="urn:{long}"', "xmlns:p='urn:{long}'", 'xmlns = "urn:{long}"', 'xmlns:p\n=\n"urn:{long}"', 'xmlns:\u00e9="urn:{long}"',
    ], ids=["prefix", "apostrophes", "default", "lines", "prefix outside ASCII"])
    @pytest.mark.parametrize("where", ["root", "list", "alternate content", "entry", "elsewhere"])
    @pytest.mark.parametrize("codec", ["utf-8", "utf-16"])
    def test_namespace_bound_to_a_name_of_more_than_256_bytes_ends_the_writing(self, bound, where, codec):
        """Wherever it is bound: what is written does not say where a namespace is used."""
        def part(letters: int) -> bytes:
            declared = {place: " " + bound.format(long="u" * letters) if place == where else "" for place in
                        ("root", "list", "alternate content", "entry", "elsewhere")}
            return (f'<s:styleSheet xmlns:s="urn:main" xmlns:mc="{_MC}"{declared["root"]}><s:other{declared["elsewhere"]}/>'
                    f'<s:fonts{declared["list"]}><mc:AlternateContent{declared["alternate content"]}><mc:Fallback>'
                    f'<s:font{declared["entry"]}/></mc:Fallback></mc:AlternateContent></s:fonts></s:styleSheet>').encode(codec)

        assert etree.fromstring(styles_excel_takes(part(252)))[1][0].tag == "{urn:main}font"  # `urn:` and 252 letters
        with pytest.raises(StylesNotWritten):
            styles_excel_takes(part(253))

    def test_entries_of_two_lists_are_written_as_each_list_names_its_own(self):
        """One list in the default namespace and one under a prefix, with the same alternate content in each."""
        wrapped = _alternate((_UNKNOWN, ""), fallback='<x:e xmlns:x="urn:main"/><y:e xmlns:y="urn:other"/>')
        part = (f'<styleSheet xmlns="urn:main" xmlns:mc="{_MC}"><fonts>{wrapped}{wrapped}</fonts>'
                f'<o:fills xmlns:o="urn:other">{wrapped}</o:fills><fonts>{wrapped}</fonts></styleSheet>').encode()

        written = styles_excel_takes(part)

        assert [[entry.tag for entry in entries] for entries in etree.fromstring(written)] == [
            ["{urn:main}e", "{urn:other}e"] * 2, ["{urn:main}e", "{urn:other}e"], ["{urn:main}e", "{urn:other}e"]]
        assert written.count(b"<e/>") == 3 and written.count(b"<o:e/>") == 1

    def test_long_name_of_an_element_is_written_as_often_as_the_part_writes_it(self):
        """Only the name of a namespace is written once and used many times: the name of an element is in the part
        each time."""
        long = "u" * 5000
        entry = f'<{long} {long}="1"/>'
        part = f'<styleSheet xmlns:mc="{_MC}"><fonts>{_alternate((_UNKNOWN, "<a/>"), fallback=entry)}</fonts></styleSheet>'.encode()

        assert etree.fromstring(styles_excel_takes(part))[0][0].items() == [(long, "1")]

    @pytest.mark.parametrize("inside", [True, False], ids=["in the alternate content", "outside it"])
    def test_copy_the_parser_of_openpyxl_refuses(self, streamed, inside):
        """libxml2 reads no start tag of more than 10,000,000 bytes: a value of 1,700,000 `"`, written between
        apostrophes in the part, is 10,200,000 bytes when each is written `&quot;`, by this writer and by lxml alike.
        (The libxml2 of the Windows wheels of lxml reads it, and then nothing is lost.)"""
        value = "'" + '"' * 1_700_000 + "'"
        named = value if inside else '"Calibri"'
        fonts = _PLAIN_FONT + _wrapped((_UNKNOWN, _PLAIN_FONT), fallback=f"<font><name val={named}/></font>") + _PLAIN_FONT
        data = _xlsx_with_styles(_GENERAL + _DATE + _TWO_DECIMALS, fonts=fonts,
                                 damage=None if inside else ("<styleSheet ", f"<styleSheet odd={value} "))

        assert _second_and_third(data) == (["2023-03-15", "45001.00"], [] if _reads_a_tag_of_ten_million_bytes() else [_CORRUPTED])

    _REJECTED = _wrapped((_UNKNOWN, _TWO_DECIMALS), fallback=_DATE.replace("<xf ", '<xf hancom="1" '))

    @pytest.mark.parametrize(("bound", "last"), [(f'xmlns:long="urn:{"u" * 300}"', ""), ("", _REJECTED)],
                             ids=["told before it is written", "copy openpyxl rejects"])
    def test_styles_not_written_are_not_charged_to_the_budget_of_markup(self, streamed, monkeypatch, bound, last):
        """openpyxl read them before, whatever they held, and the stylesheet reduced to display formats reads them in its
        place now: charged, a workbook of 86 KB with 499,000 alternate contents in such styles, which was converted, was
        refused as too much markup. Here the fonts alone are 8,000 tags, under a budget of 3,000."""
        monkeypatch.setattr(_xml, "_FEWEST_TAGS", 3000)
        monkeypatch.setattr(_xml, "_BYTES_PER_TAG", 1 << 40)
        data = _xlsx_with_styles(self._FORMATS + last, fonts=_PLAIN_FONT * 2000, bound=bound)

        assert _second_and_third(data) == (["2023-03-15", "45001.00"], [_CORRUPTED])

    @pytest.mark.parametrize("entry", [_DATE.replace("<xf ", '<xf hancom="1" '), _DATE.replace("/>", "><to_tree/></xf>")],
                             ids=["attribute it does not know", "element named as a method of its class"])
    def test_entry_openpyxl_rejects_that_it_passed_over_before(self, streamed, entry):
        """Inside alternate content openpyxl never read it, so the workbook was converted; its error can be of any class."""
        formats = _GENERAL + _wrapped((_UNKNOWN, _TWO_DECIMALS), fallback=entry) + _TWO_DECIMALS

        assert _second_and_third(_xlsx_with_styles(formats)) == (["2023-03-15", "45001.00"], [_CORRUPTED])

    @pytest.mark.parametrize("wrapped", [None, _REJECTED], ids=["not written", "copy openpyxl rejects"])
    def test_another_defect_of_the_workbook_is_repaired_beside_styles_not_written(self, streamed, wrapped):
        """Each was repaired in a copy of the workbook as it came, so of two only one was, and the workbook was refused."""
        formats = self._FORMATS if wrapped is None else _GENERAL + wrapped + _TWO_DECIMALS
        data = _xlsx_with_styles(formats, damage=("<styleSheet ", "<!DOCTYPE styleSheet><styleSheet ") if wrapped is None else None)
        data = builder.zip_with(data, edit={"xl/workbook.xml": lambda xml: re.sub(r'tabRatio="[^"]*"', 'tabRatio="wide"', xml)})

        assert _second_and_third(data) == (["2023-03-15", "45001.00"], [_CORRUPTED])

    @pytest.mark.parametrize("wrapped", [None, _REJECTED], ids=["not written", "copy openpyxl rejects"])
    def test_workbook_is_read_once_when_its_styles_are_reduced(self, streamed, wrapped, monkeypatch):
        """Reading it again charged its parts to the budget of markup a second time."""
        opened = []
        load = spreadsheet._load_workbook
        monkeypatch.setattr(spreadsheet, "_load_workbook", lambda *args, **options: opened.append(1) or load(*args, **options))
        formats = self._FORMATS if wrapped is None else _GENERAL + wrapped + _TWO_DECIMALS
        data = _xlsx_with_styles(formats, damage=("<styleSheet ", "<!DOCTYPE styleSheet><styleSheet ") if wrapped is None else None)

        assert _second_and_third(data)[1] == [_CORRUPTED]
        assert len(opened) == 1

    @pytest.mark.parametrize("wrapped", [True, False])
    @pytest.mark.parametrize("too_large", [True, False])
    @pytest.mark.parametrize("number", [2**31 - 1, 2**31, 10**300])
    def test_number_format_openpyxl_cannot_hold(self, streamed, monkeypatch, wrapped, too_large, number):
        """It holds the number in 32 bits: the workbook was refused, for a format no cell has when it stood in alternate
        content that openpyxl passed over."""
        if too_large:
            monkeypatch.setattr(spreadsheet, "_MAX_STYLE_ENTRIES", 1)
        last = _cell_format(number)
        data = _xlsx_with_styles(_GENERAL + _DATE + _TWO_DECIMALS + (_wrapped((_UNKNOWN, ""), fallback=last) if wrapped else last))

        shown, warnings = _second_and_third(data)

        assert shown == (["45000", "45001"] if wrapped and too_large else ["2023-03-15", "45001.00"])
        assert any("Dates and amounts" in warning or "dates and amounts" in warning for warning in warnings) == (
            number > 2**31 - 1 or wrapped and too_large)

    @pytest.mark.parametrize("wrapped", [True, False])
    @pytest.mark.parametrize("change", [
        lambda part: part.replace(SHEET_MAIN_NS, "http://purl.oclc.org/ooxml/spreadsheetml/main"),
        lambda part: part.replace(f' xmlns="{SHEET_MAIN_NS}"', ""),
        lambda part: part.replace(_DATE, _DATE.replace("<xf ", '<x:xf xmlns:x="urn:x" ', 1).replace("</xf>", "</x:xf>")),
        lambda part: part.replace("<cellXfs", f"<cellXfs>{_TWO_DECIMALS * 3}</cellXfs><cellXfs", 1),
        lambda part: part.replace("<cellXfs", "<numFmts><numFmt numFmtId='14' formatCode='0.0'/></numFmts><numFmts/><cellXfs", 1),
    ], ids=["strict", "no namespace", "entry of another namespace", "two lists of cell formats", "two lists of number formats"])
    def test_reduced_styles_are_read_as_openpyxl_reads_them(self, wrapped, change):
        entries = _GENERAL + (_wrapped((_UNKNOWN, _TWO_DECIMALS), fallback=_DATE) if wrapped else _DATE) + _TWO_DECIMALS
        part = change(f'<styleSheet xmlns="{SHEET_MAIN_NS}" xmlns:mc="{_MC}"><cellXfs>{entries}</cellXfs></styleSheet>')

        reduced, lost = _xlsx_styles.display_formats_only(etree.fromstring(part))

        assert re.findall(r'<xf numFmtId="(\d+)" applyNumberFormat', reduced.decode()) == ["0", "14", "2"]
        assert "formatCode" not in reduced.decode()
        assert not lost

    @pytest.mark.parametrize(("named", "lost"), [("", False), (' numFmtId="x"', True), (f' numFmtId="{2**31}"', True)],
                             ids=["none", "not a number", "too large"])
    def test_reduced_cell_format_without_a_number_format_keeps_its_place(self, named, lost):
        """It is General. Nothing is lost where it names none."""
        part = f'<styleSheet xmlns="{SHEET_MAIN_NS}"><cellXfs>{_GENERAL}<xf{named}/>{_DATE}</cellXfs></styleSheet>'

        reduced, said = _xlsx_styles.display_formats_only(etree.fromstring(part))

        assert re.findall(r'<xf numFmtId="(\d+)" applyNumberFormat', reduced.decode()) == ["0", "0", "14"]
        assert said is lost

    def test_display_format_lost_where_the_styles_are_reduced_is_said(self, streamed):
        """A date whose number format has no code."""
        date = _DATE.replace('"14"', '"170"')
        formats = _GENERAL + _wrapped((_UNKNOWN, _TWO_DECIMALS), fallback=date) + _TWO_DECIMALS
        data = _xlsx_with_styles(formats, number_formats='<numFmt numFmtId="170"/>',
                                 damage=("<styleSheet ", "<!DOCTYPE styleSheet><styleSheet "))

        assert _second_and_third(data) == (["45000", "45001.00"], [
            "Some cell style information is corrupted, so some display formats could not be read. "
            "Dates and amounts may appear as numbers."])

    def test_memory_that_runs_out_is_not_taken_for_a_copy_that_cannot_be_read(self, monkeypatch):
        def out_of_memory(archive: object, workbook: object) -> None:
            archive.read("xl/styles.xml")
            if not archive.reduced:
                raise MemoryError

        monkeypatch.setattr(_openpyxl_reading, "_apply_stylesheet", out_of_memory)

        with pytest.raises(DocumentTooLargeError):
            convert(_xlsx_with_styles(self._FORMATS), "a.xlsx")

    def test_styles_openpyxl_rejects_are_charged_to_the_budget_of_markup_as_before(self, streamed, monkeypatch):
        monkeypatch.setattr(_xml, "_FEWEST_TAGS", 3000)
        monkeypatch.setattr(_xml, "_BYTES_PER_TAG", 1 << 40)
        data = _xlsx_with_styles(_GENERAL + _DATE + _TWO_DECIMALS, fonts=_PLAIN_FONT * 2000,
                                 damage=("<cellStyle ", '<cellStyle ZMIENNA_contentFontsCount="1" '))

        with pytest.raises(DocumentTooLargeError):
            convert(data, "a.xlsx")

    def test_styles_that_do_not_parse_are_refused_as_before(self, streamed):
        data = builder.zip_with(_xlsx_with_styles(self._FORMATS), edit={"xl/styles.xml": lambda xml: xml.replace("</styleSheet>", "<open></styleSheet>")})

        with pytest.raises(CorruptedDocumentError, match="Could not parse the XLSX document"):
            convert(data, "a.xlsx")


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

    def test_time_of_the_styles_does_not_follow_the_prefixes_bound_around_them(self):
        """Nothing is moved: lxml searched, for every entry it put in its place, the declarations around that place, and
        250 prefixes of 1,000 letters bound on the root and again on the list made 2,000 entries take 15.8 s."""
        def part(prefixes: int) -> bytes:
            names = [f"{'p' * 1000}{number}" for number in range(prefixes)]
            on_root = " ".join(f'xmlns:{name}="http://mirage.invalid/shadowed"' for name in names)
            on_list = " ".join(f'xmlns:{name}="http://mirage.invalid/{number}"' for number, name in enumerate(names))
            entry = _cell_format(0).replace("<xf ", '<xf q:a="1" ')
            wrapped = _alternate((_UNKNOWN, _TWO_DECIMALS), fallback=entry) * 2000
            return (f'<styleSheet xmlns="http://mirage.invalid/main" xmlns:mc="{_MC}" xmlns:q="http://mirage.invalid/shadowed" {on_root}>'
                    f"<cellXfs {on_list}>{wrapped}</cellXfs></styleSheet>").encode()

        plain, bound = part(0), part(250)

        assert len(etree.fromstring(styles_excel_takes(bound))[0]) == 2000
        # 0.016 s and 0.017 s
        assert fastest(lambda: styles_excel_takes(bound)) < 3 * fastest(lambda: styles_excel_takes(plain)) + allowed(0.05)

    def test_time_of_the_styles_follows_what_an_alternate_content_holds_and_not_its_square(self):
        def part(elements: int) -> bytes:
            shown = _alternate((_UNKNOWN, ""), fallback="<e><f/></e>" * elements)
            return f'<styleSheet xmlns="http://mirage.invalid/main" xmlns:mc="{_MC}"><extLst>{shown}</extLst></styleSheet>'.encode()

        small, large = part(25_000), part(100_000)

        # lxml's `remove` of an alternate content that still held 120,000 cell formats took 6.6 s, emptied first 0.04 s
        assert fastest(lambda: styles_excel_takes(large)) < 8 * fastest(lambda: styles_excel_takes(small)) + allowed(0.02)

    def test_time_of_the_styles_does_not_follow_the_alternate_content_inside_another(self):
        """lxml empties an element in the square of what it holds once something inside it is held: 120 alternate contents
        around 900,000 elements took 100 s when each of them was kept in a list, 0.6 s when only the outermost is."""
        def part(around: int) -> bytes:
            inner = "<e/>" * 200_000
            for _ in range(around):
                inner = _alternate((_UNKNOWN, ""), fallback=inner)
            return f'<styleSheet xmlns="http://mirage.invalid/main" xmlns:mc="{_MC}"><extLst>{inner}</extLst></styleSheet>'.encode()

        one, many = part(1), part(40)

        assert len(etree.fromstring(styles_excel_takes(many))[0]) == 200_000
        # 0.14 s both; 4.8 s for the second
        assert fastest(lambda: styles_excel_takes(many)) < 3 * fastest(lambda: styles_excel_takes(one)) + allowed(0.05)

    def test_time_of_the_styles_does_not_follow_the_name_of_the_element_above_an_alternate_content(self):
        """The name stands in the part once, and lxml makes it anew each time it is asked: once for all the element holds."""
        def part(letters: int) -> bytes:
            above = "u" * letters  # the parser reads no name longer than 50,000
            wrapped = "<mc:AlternateContent><mc:Choice><e/></mc:Choice></mc:AlternateContent>" * 50_000
            return f'<styleSheet xmlns="http://mirage.invalid/main" xmlns:mc="{_MC}"><{above}>{wrapped}</{above}></styleSheet>'.encode()

        short, long = part(10), part(45_000)

        assert len(etree.fromstring(styles_excel_takes(long))[0]) == 50_000
        # 0.167 s and 0.174 s; 0.708 s for the second
        assert fastest(lambda: styles_excel_takes(long)) < 2 * fastest(lambda: styles_excel_takes(short)) + allowed(0.05)

    @pytest.mark.parametrize("by_turns", [True, False])
    def test_time_of_the_styles_does_not_follow_the_names_of_several_elements_above(self, by_turns):
        """An alternate content under one element and the next under another, and the first again; and many under a second
        element with a long name."""
        def part(letters: int) -> bytes:
            above, inside = "u" * letters, "<mc:AlternateContent><mc:Choice/></mc:AlternateContent>"
            held = f"{inside}<q>{inside}</q>" * 20_000 if by_turns else f"{inside}<v{above}>{inside * 40_000}</v{above}>"
            return (f'<styleSheet xmlns="http://mirage.invalid/main" xmlns:mc="{_MC}"><{above}>{held}</{above}></styleSheet>').encode()

        short, long = part(10), part(45_000)

        # 0.131 s and 0.126 s; 0.466 s for the second
        assert fastest(lambda: styles_excel_takes(long)) < 2 * fastest(lambda: styles_excel_takes(short)) + allowed(0.05)

    def test_time_of_settling_does_not_follow_the_names_of_what_stands_beside_the_branches(self):
        """A program looks at the branches alone; a namespace is bound once and named as often as a document likes."""
        def settling(letters: int) -> float:
            def settled() -> None:
                settle_alternate_content(roots.pop(), alternate_content.UNDERSTOOD_BY_EXCEL)

            beside = "<p:other/>" * 20_000
            part = (f'<s xmlns:mc="{_MC}" xmlns:p="urn:{"u" * letters}"><fonts><mc:AlternateContent><mc:Choice {_UNKNOWN}/>'
                    f"{beside}<mc:Fallback/></mc:AlternateContent></fonts></s>")
            roots = [etree.fromstring(part) for _ in range(8)]
            return fastest(settled)

        # 1.5 ms and 1.5 ms; 0.157 s for the second
        assert settling(100_000) < 3 * settling(10) + allowed(0.02)

    def test_time_of_the_children_shown_does_not_follow_the_names_of_the_others(self):
        """The children that are not asked for are passed over without their names being made: each is as long as its
        namespace, which a document binds once."""
        def passing(letters: int) -> float:
            root = etree.fromstring(f'<fonts xmlns:mc="{_MC}" xmlns:p="urn:{"u" * letters}">{"<p:other/>" * 20_000}<b/>'
                                    f'{_alternate((_UNKNOWN, "<b/>"), fallback="<b/><b/>")}</fonts>')
            settle_alternate_content(root, alternate_content.UNDERSTOOD_BY_EXCEL)
            assert len(list(children_shown(root, "b"))) == 3
            return fastest(lambda: list(children_shown(root, "b")))

        # 0.4 ms and 0.4 ms; 0.9 s for the second when each child was asked its name
        assert passing(100_000) < 3 * passing(10) + allowed(0.02)

    def test_time_of_the_children_shown_does_not_follow_their_names(self):
        """Nor are those that are asked for, in any namespace, named to tell them from an alternate content."""
        def finding(letters: int) -> float:
            root = etree.fromstring(f'<fonts xmlns:mc="{_MC}" xmlns:p="urn:{"u" * letters}">{"<p:b/>" * 20_000}'
                                    f'{_alternate((_UNKNOWN, "<b/>"), fallback="<b/><b/>")}</fonts>')
            settle_alternate_content(root, alternate_content.UNDERSTOOD_BY_EXCEL)
            assert len(list(children_shown(root, "{*}b"))) == 20_002
            return fastest(lambda: list(children_shown(root, "{*}b")))

        # 1.9 ms and 1.8 ms; 0.165 s for the second when each was asked its name
        assert finding(100_000) < 3 * finding(10) + allowed(0.02)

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
