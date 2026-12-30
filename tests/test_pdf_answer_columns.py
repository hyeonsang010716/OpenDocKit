"""Questions of a form whose answers are boxes under the heads 'Yes' and 'No', on a page without a grid."""

import pytest

from opendockit import ConvertOptions, convert
from tests.test_pdf import _FONT, _korean_pdf


_QUESTIONS = ("Planned Unit Development", "Condominium", "Cooperative", "New Construction")
_ANSWERS = "□■", "■□", "□■", "■□"


def _answers(pdf, x, y, marks, *, step=16):
    for number, mark in enumerate(marks):
        pdf.drawString(x + number * step, y, mark)


def _heads(pdf, x, y, heads=("Yes", "No"), *, step=16):
    pdf.setFont("Helvetica", 7)
    for number, head in enumerate(heads):
        pdf.drawCentredString(x + 5 + number * step, y, head)
    pdf.setFont(_FONT, 10)


def _form(pdf, left=60, x=250, top=700, *, step=16, skip=None):
    _heads(pdf, x, top + 13, step=step)
    for row, (question, marks) in enumerate(zip(_QUESTIONS, _ANSWERS, strict=True)):
        if row != skip:
            pdf.drawString(left, top - row * 14, question)
        _answers(pdf, x, top - row * 14, marks, step=step)


def _text(draw):
    return convert(_korean_pdf(lambda pdf, index: draw(pdf)), "form.pdf", ConvertOptions(page_markers=False)).text


_TABLE = """\
| | Yes | No |
| --- | --- | --- |
| Planned Unit Development | □ | ■ |
| Condominium | ■ | □ |
| Cooperative | □ | ■ |
| New Construction | ■ | □ |"""


class TestAnswersUnderHeads:
    def test_each_question_has_its_answer(self):
        """The page of an appraisal report: the questions came first, then a line '☐ ☑' for each of them."""
        assert _text(_form) == _TABLE

    def test_boxes_far_apart_are_lines_of_their_own(self):
        assert _text(lambda pdf: _form(pdf, step=60)) == _TABLE

    def test_a_form_in_one_half_of_the_page(self):
        def draw(pdf):
            _form(pdf)
            for row, (name, value) in enumerate((("Attachment Type", "Detached"), ("Units", "4"), ("Special Tax", "No"))):
                pdf.drawString(330, 700 - row * 14, name)
                pdf.drawString(460, 700 - row * 14, value)

        text = _text(draw)

        assert _TABLE in text and "Special Tax" in text.replace(_TABLE, "")

    def test_a_question_on_two_lines(self):
        def draw(pdf):
            _heads(pdf, 330, 713)
            pdf.drawString(60, 700, "Homeowner responsible for all exterior")
            pdf.drawString(60, 689, "maintenance of the dwelling")
            _answers(pdf, 330, 700, "■□")
            pdf.drawString(60, 670, "New Construction")
            _answers(pdf, 330, 670, "□■")
            pdf.drawString(60, 640, "Ownership Rights")

        text = _text(draw)

        assert ("| Homeowner responsible for all exterior maintenance of the dwelling | ■ | □ |\n| New Construction | □ | ■ |" in text)
        assert text.endswith("Ownership Rights")

    def test_a_single_question(self):
        def draw(pdf):
            pdf.drawString(60, 740, "Appraisal")
            _heads(pdf, 330, 713)
            pdf.drawString(60, 700, "Was a report used in lieu of an inspection?")
            _answers(pdf, 330, 700, "□■")

        assert "| | Yes | No |\n| --- | --- | --- |\n| Was a report used in lieu of an inspection? | □ | ■ |" in _text(draw)

    def test_three_heads(self):
        def draw(pdf):
            _heads(pdf, 330, 713, ("Yes", "No", "N/A"), step=40)
            pdf.drawString(60, 700, "Was the contract analysed?")
            _answers(pdf, 330, 700, "□□■", step=40)

        assert "| | Yes | No | N/A |\n| --- | --- | --- | --- |\n| Was the contract analysed? | □ | □ | ■ |" in _text(draw)

    def test_two_forms_one_under_the_other_keep_their_heads(self):
        def draw(pdf):
            _form(pdf)
            _heads(pdf, 254, 633)
            pdf.drawString(60, 620, "Is the present use the best one?")
            _answers(pdf, 254, 620, "■□")

        text = _text(draw)

        assert text.count("| | Yes | No |") == 2 and _TABLE in text and "| Is the present use the best one? | ■ | □ |" in text


class TestWhatIsLeftAlone:
    """An answer written beside another question is worse than one that stands alone."""

    @pytest.mark.parametrize("skip", [0, 2, 3])
    def test_a_row_without_a_question(self, skip):
        assert "| □ |" not in _text(lambda pdf: _form(pdf, skip=skip))

    def test_lines_between_the_rows_that_could_belong_to_either_question(self):
        def draw(pdf):
            _heads(pdf, 330, 713)
            for row in range(5):
                pdf.drawString(60, 700 - row * 12, f"Line {row} of the questions")
            for row in (0, 2, 4):
                _answers(pdf, 330, 700 - row * 12, "□■")

        text = _text(draw)

        assert "Line 0 of the questions Line 1" not in text and "Line 1 of the questions Line 2" not in text

    @pytest.mark.parametrize("heads", [("Yes",), ("Yes", "Yes"), ("1", "2")])
    def test_heads_that_do_not_fit_the_boxes(self, heads):
        def draw(pdf):
            _heads(pdf, 330, 713, heads, step=40)
            pdf.drawString(60, 700, "Was the contract analysed?")
            _answers(pdf, 330, 700, "□■", step=40)

        assert "| □ |" not in _text(draw)

    def test_boxes_before_their_questions(self):
        def draw(pdf):
            _heads(pdf, 200, 713)
            for row, question in enumerate(_QUESTIONS):
                pdf.drawString(60, 700 - row * 14, f"No. {row}")
                _answers(pdf, 200, 700 - row * 14, "□■")
                pdf.drawString(253, 700 - row * 14, question)

        text = _text(draw)

        assert "No. 1 | □ | ■ | Condominium |" in text and "| No. 1 | □ | ■ |\n" not in text

    def test_a_line_across_the_columns(self):
        def draw(pdf):
            _heads(pdf, 330, 713)
            for row in (0, 2):
                pdf.drawString(60, 700 - row * 14, f"Question {row}")
                _answers(pdf, 330, 700 - row * 14, "□■")
            pdf.drawString(200, 686, "If yes, describe the condition of the building in detail")

        assert "| Question 0 | □ | ■ |" not in _text(draw)

    def test_a_column_of_values_between_the_question_and_its_boxes(self):
        def draw(pdf):
            _form(pdf, left=180, x=330)
            for row in range(4):
                pdf.drawString(60, 700 - row * 14, f"Building {row}")

        assert "| Condominium | ■ | □ |\n| Cooperative" not in _text(draw)
