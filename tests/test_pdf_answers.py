"""The answers of a form (boxes with Yes and No) at the right end of a row are read with the question at its left end (`_pdf_answers`)."""

import io
from types import SimpleNamespace

import pytest
from reportlab.pdfgen import canvas

from opendockit import ConvertOptions, convert
from opendockit.extractors._pdf_answers import _read_answers_with_questions
from tests.timing import fastest


QUESTIONS = ["Have you ever kept bees in a garden?", "Did you sell honey in the last year?", "Do your neighbours know about the hives?",
             "Has a swarm left one of the hives?", "Were the hives moved in the winter?", "Do you want to be visited in May?"]

_REST = {"bold": False, "gone": False, "code": None, "links": (), "strikes": ()}


def _convert(draw):
    stream = io.BytesIO()
    pdf = canvas.Canvas(stream, pagesize=(595, 842))
    pdf.setFont("Helvetica", 10)
    draw(pdf)
    pdf.save()
    return convert(stream.getvalue(), "form.pdf", ConvertOptions(page_markers=False)).text


def _box(pdf, x, y, ticked=False):
    pdf.rect(x, y - 1, 9, 9)
    if ticked:
        pdf.line(x + 1, y, x + 8, y + 7)
        pdf.line(x + 1, y + 7, x + 8, y)


def _answers(pdf, y, ticked, x=440, labels=("Yes", "No")):
    for number, label in enumerate(labels):
        _box(pdf, x + number * 60, y, ticked == number)
        pdf.drawString(x + 14 + number * 60, y, label)


def _form(pdf, questions=QUESTIONS, x=440):
    for number, question in enumerate(questions):
        y = 740 - number * 34
        pdf.drawString(50, y, f"{number + 1}. {question}")
        _answers(pdf, y, number % 2, x)


def _with(number, yes, no):
    return f"{QUESTIONS[number]} {yes} Yes {no} No"


def test_answers_at_the_right_end_of_a_row_are_read_with_their_question():
    text = _convert(_form)
    for number in range(len(QUESTIONS)):
        assert _with(number, *("\u2610\u2611" if number % 2 else "\u2611\u2610")) in text


def test_answers_stand_behind_the_last_line_of_a_question_in_two_lines():
    def draw(pdf):
        for number, y in enumerate((740, 690, 640, 590)):
            pdf.drawString(50, y, f"{number + 1}. Have you ever kept bees in a garden or on the roof")
            pdf.drawString(62, y - 12, "of a house that is not your own?")
            _answers(pdf, y, number % 2)

    text = " ".join(_convert(draw).split())
    assert text.count("of a house that is not your own? \u2611 Yes \u2610 No") == 2
    assert text.count("of a house that is not your own? \u2610 Yes \u2611 No") == 2


def test_a_question_goes_on_with_a_line_that_begins_with_a_number():
    """'43.b. - 43.c.?' begins like an item, but further in than the number of its question."""
    def draw(pdf):
        for number, y in enumerate((740, 690, 640)):
            pdf.drawString(50, y, f"{number + 1}. Have you ever kept any of the bees described in Items")
            pdf.drawString(68, y - 12, "43.b. - 43.c.?")
            _answers(pdf, y, 1)

    assert " ".join(_convert(draw).split()).count("described in Items 43.b. - 43.c.? \u2610 Yes \u2611 No") == 3


def test_the_next_item_is_not_the_second_line_of_a_question():
    """Nor are the answers of one row joined to it and those of the next left: some of these questions end near them, some do not."""
    def draw(pdf):
        for number, y in enumerate((740, 727, 714, 701)):
            pdf.drawString(50, y, f"{number + 1}. {QUESTIONS[number][:-1]}")
            _answers(pdf, y, number % 2, x=280)

    text = " ".join(_convert(draw).split())
    answers = ("\u2611 Yes \u2610 No", "\u2610 Yes \u2611 No")
    for number in range(4):
        assert f"{QUESTIONS[number][:-1]} {answers[number % 2]}" in text


def test_boxes_behind_their_labels_stay_a_line_of_their_own_behind_the_question():
    """In one line 'Yes \u2610 No \u2612' does not say which of the two is ticked."""
    def draw(pdf):
        for number, y in enumerate((740, 690, 640, 590)):
            pdf.drawString(50, y, f"{number + 1}. Have you ever kept bees in a garden or on the roof")
            pdf.drawString(62, y - 12, "of a house that is not your own?")
            for x, label, ticked in ((420, "Yes", number % 2 == 0), (490, "No", number % 2 == 1)):
                pdf.drawString(x, y, label)
                _box(pdf, x + 22, y, ticked)

    lines = [line for line in _convert(draw).split("\n") if line.strip()]
    ends = [at for at, line in enumerate(lines) if line == "of a house that is not your own?"]
    assert len(ends) == 4
    for number, at in enumerate(ends):
        assert lines[at + 1].startswith("Yes " + ("\u2610" if number % 2 else "\u2611"))


def test_two_questions_in_one_row_have_their_own_answers():
    def draw(pdf):
        for number, y in enumerate((740, 690, 640, 590)):
            pdf.drawString(50, y, "May we write to you")
            pdf.drawString(50, y - 12, "about the hives?")
            _answers(pdf, y, number % 2, x=150)
            pdf.drawString(282, y, "May we call you?")
            _answers(pdf, y, 1 - number % 2, x=390)

    text = " ".join(_convert(draw).split())
    yes, no = "\u2611 Yes \u2610 No", "\u2610 Yes \u2611 No"
    for first, second in ((yes, no), (no, yes)):
        assert text.count(f"about the hives? {first}") == 2 and text.count(f"May we call you? {second}") == 2


def test_words_behind_the_last_answer_stay_with_it():
    """They make the line longer than an answer is; left out, the last answer alone stood after all the questions."""
    def draw(pdf):
        for number, y in enumerate((740, 690, 640, 590)):
            pdf.drawString(50, y, "Have you ever kept bees in a garden")
            pdf.drawString(50, y - 12, "or on the roof of a house?")
            _answers(pdf, y, number % 2, x=300)
            pdf.drawString(392, y, "If No, go to the next page of the form")

    text = " ".join(_convert(draw).split())
    assert text.count("a house? \u2611 Yes \u2610 No If No, go to the next page of the form") == 2


def test_a_question_of_one_word_is_read_as_those_over_and_under_it():
    """'Married?' alone may be anything; among questions whose answers stand under each other its answers would be all that is left behind."""
    def draw(pdf):
        for number, y in enumerate((740, 690, 640, 590)):
            if number == 2:
                pdf.drawString(50, y, "Married?")
            else:
                pdf.drawString(50, y, "Have you ever kept bees in a garden or on the roof")
                pdf.drawString(50, y - 12, "of a house that is not your own?")
            _answers(pdf, y, number % 2)

    assert "Married? \u2611 Yes \u2610 No" in " ".join(_convert(draw).split())


def test_answers_of_a_list_read_as_a_table_stay_in_it():
    """Taken out of some of its rows first, the table was gone: the answers are looked at after the tables."""
    def draw(pdf):
        for number, (question, y) in enumerate(zip(("Name sold year country lost:", "Hive paid:", "Doctor travelled letter house:", "Year abroad hive:",
                                                    "Swarm signed travelled:"), range(740, 600, -18), strict=False)):
            pdf.drawString(50, y, question)
            _answers(pdf, y, number % 2, x=380)

    assert "| Hive paid: | \u2610 Yes | \u2611 No |" in _convert(draw)


@pytest.mark.parametrize("kind", ["another field", "one box", "a title over the answers", "a grid"])
def test_what_is_no_answer_to_the_words_before_it_is_left(kind):
    def draw(pdf):
        if kind == "another field":  # far away, and the words before it end as no question does
            pdf.drawString(50, 700, "Name of the keeper")
            _answers(pdf, 700, 0)
        elif kind == "one box":
            pdf.drawString(50, 700, "Have you ever kept bees?")
            _answers(pdf, 700, 0, labels=("Yes",))
        elif kind == "a title over the answers":
            pdf.drawString(50, 700, "Have you ever kept bees?")
            pdf.drawString(430, 714, "Is the garden your own?")
            _answers(pdf, 700, 0)
        else:
            pdf.drawString(50, 700, "Have you ever kept bees?")
            _answers(pdf, 700, 0, x=200)
            _answers(pdf, 700, 1, x=440)

    assert ("Name of the keeper" if kind == "another field" else "Have you ever kept bees?") in _convert(draw).split("\n")


@pytest.mark.timing
def test_a_page_with_thousands_of_answers_at_one_height_is_not_searched():
    """2,000 questions in one row took ten seconds."""
    def page(count):
        lines = []
        for number in range(count):
            for text, x0, top in (("Have you ever kept bees in the garden", 0, 0), ("or on the roof of it?", 5, 12), ("\u2610 Yes", 300, 0), ("\u2611 No", 350, 0)):
                lines.append(SimpleNamespace(text=text, x0=x0 + 600 * number, x1=x0 + 600 * number + 30, top=top, bottom=top + 10, height=10, size=10,
                                             parts=(), fine_parts=(), words=(), space_at_end=None, **_REST))
        return SimpleNamespace(simple=False, lines=lines)

    few = page(4)
    _read_answers_with_questions(few)
    assert [line.text for line in few.lines[1::2]] == ["or on the roof of it? \u2610 Yes \u2611 No"] * 4
    many = page(4000)
    assert fastest(lambda: _read_answers_with_questions(many)) < 1.0


def _line(text, x0, top, x1=None, size=10.0):
    return SimpleNamespace(text=text, x0=x0, x1=x0 + 5 * len(text) if x1 is None else x1, top=top, bottom=top + size, height=size, size=size,
                           parts=("a",), fine_parts=("a",), words=("a",), space_at_end=True, **_REST)


def _read(lines, simple=False):
    page = SimpleNamespace(simple=simple, lines=[_line(*line) if isinstance(line, tuple) else line for line in lines])
    _read_answers_with_questions(page)
    return [line.text for line in page.lines]


YES, NO = ("\u2610 Yes", 300, 0), ("\u2611 No", 350, 0)


@pytest.mark.parametrize(("lines", "last"), [
    # A question that does not end as one: near its answers, and far from them
    ([("Name of the keeper of the bees", 100, 0, 260), YES, NO], 0),
    ([("Name of the keeper of the bees", 0, 0, 150), YES, NO], None),
    # Two runs of answers beside one line are a grid
    ([("Have you ever kept bees?", 0, 0), YES, NO, ("\u2610 Yes", 600, 0), ("\u2610 No", 650, 0)], None),
    # The line before the answers holds a box of its own
    ([("\u2610 I have never kept any bees.", 0, 0), YES, NO], None),
    # The lines a question goes on with, and those it does not
    ([("Have you ever kept bees or", 0, 0), YES, NO, ("sold their honey?", 0, 12)], 1),
    ([("Have you ever kept bees?", 0, 0), YES, NO, ("If so, go on", 0, 12)], 0),
    ([("Have you ever kept bees.", 0, 0), YES, NO, ("See the notes", 0, 12, None, 7.0)], 0),
    ([("Have you ever kept bees.", 0, 0), YES, NO, ("\u2610 in a garden", 0, 12)], 0),
    ([("Have you ever kept bees.", 40, 0), YES, NO, ("If so, go on", 20, 12)], 0),
    ([("1. Have you ever kept bees.", 0, 0), YES, NO, ("2. Name", 0, 12)], 0),
    ([("1. Have you ever done what is told in", 0, 0), YES, NO, ("43.b. - 43.c.?", 15, 12)], 1),
    ([("Have you ever left the", 0, 0), YES, NO, ("U.S. armed forces?", 0, 12)], 1),
    ([("Have you ever kept bees.", 0, 0), YES, NO, ("Did you ever sell honey?", 0, 12), ("\u2610 Yes", 300, 12), ("\u2611 No", 350, 12)], 0),
    # Words over the answers that are not of the question
    ([("Have you ever kept bees?", 0, 0), ("Is the garden yours?", 290, -14), YES, NO], None),
    ([("Have you ever kept bees?", 0, 0), ("Answer all the questions of this page before you sign it, please, and use a pen", 0, -14), YES, NO], 0),
])
def test_where_the_answers_are_put(lines, last):
    words = [line[0] for line in lines if line[0][0] not in "\u2610\u2611" or len(line[0]) > 6]
    texts = _read(lines)
    joined = [text for text in texts if text.endswith("\u2610 Yes \u2611 No")]
    if last is None:
        assert sorted(texts) == sorted(line[0] for line in lines)
    else:
        assert joined[0] == f"{words[last]} \u2610 Yes \u2611 No"


def test_one_word_alone_is_no_question():
    assert _read([("Nationality:", 200, 0), YES, NO]) == ["Nationality:", YES[0], NO[0]]


def test_words_between_two_answers_end_their_run():
    lines = [("May we write to you?", 0, 0), YES, NO, ("or by phone?", 370, 0), ("\u2611 Yes", 440, 0), ("\u2610 No", 480, 0)]
    assert _read(lines)[0] == "May we write to you? \u2610 Yes \u2611 No"


def test_a_page_with_hundreds_of_lines_at_one_height_is_no_form():
    lines = [("Have you ever kept bees?", 0, 0), YES, NO]
    assert len(_read([*lines, *[("word", 1000 + 30 * number, 0) for number in range(300)]])) == 303
    assert len(_read([*lines, *[("word", 1000 + 30 * number, 0) for number in range(200)]])) == 201


def test_what_was_read_from_the_line_before_goes_with_its_old_text():
    line = _line("Have you ever kept bees?", 0, 0)
    _read([line, _line(*YES), _line(*NO)])
    assert (line.parts, line.fine_parts, line.words, line.space_at_end) == ((), (), (), None)


def test_pages_read_with_simple_extraction_and_tall_letters_are_left():
    lines = [("Have you ever kept bees?", 0, 0), YES, NO]
    assert _read(lines, simple=True) == [line[0] for line in lines]
    assert _read([(text, x0, top, None, 31.0) for text, x0, top in lines]) == [line[0] for line in lines]


def test_two_questions_that_end_in_one_line_keep_all_their_answers():
    lines = [SimpleNamespace(text=text, x0=x0, x1=x1, top=top, bottom=top + 10, height=10, size=10, parts=(), fine_parts=(), words=(), space_at_end=None, **_REST)
             for text, x0, x1, top in (("Have you ever kept", 0, 100, 0), ("Yes \u2610 No \u2611", 110, 180, 0), ("Did you ever sell", 250, 350, 0),
                                       ("Yes \u2611 No \u2610", 360, 430, 0), ("bees, or honey, or anything else that was made in a hive?", 0, 340, 12))]
    page = SimpleNamespace(simple=False, lines=lines)
    _read_answers_with_questions(page)
    assert sorted(line.text for line in page.lines) == sorted(line.text for line in lines)


def test_boxes_printed_before_their_questions_stay_there():
    """In two columns the boxes of the second question stand right behind the first one, and said the opposite of its own."""
    def draw(pdf):
        for number, y in enumerate((740, 690, 640, 590)):
            for x, ticked, question in ((40, number % 2, "Have you ever had hay fever?"), (310, 1 - number % 2, "Do you smoke a pipe?")):
                _answers(pdf, y, ticked, x=x)
                pdf.drawString(x + 110, y, question)

    text = _convert(draw)
    assert "hay fever?" in text and "hay fever? \u2610" not in text and "hay fever? \u2611" not in text


def test_a_list_of_options_beside_a_text_stays_a_list():
    def draw(pdf):
        text = ["The keeper of the hives must tell the", "county about each hive in the garden.", "A hive that is moved is told again.",
                "Those who sell honey need a permit", "and must keep a book of what is sold.", "No fee is due in the first year."]
        for number, line in enumerate(text):
            pdf.drawString(50, 740 - number * 14, line)
        pdf.drawString(300, 740, "How did you hear of us?")
        for number, labels in enumerate((("Phone", "Email"), ("Fax", "Letter"), ("Visit", "Web"), ("Paper", "Radio"))):
            _answers(pdf, 726 - number * 14, 5, x=300, labels=labels)

    lines = _convert(draw).split("\n")
    assert "A hive that is moved is told again." in lines and "Those who sell honey need a permit" in lines


def test_a_heading_is_not_joined_to_the_boxes_beside_it():
    def draw(pdf):
        for number, y in enumerate((740, 640, 540)):
            pdf.setFont("Helvetica-Bold", 14)
            pdf.drawString(50, y, f"Part {'ABC'[number]}. The keeper of the hives")
            pdf.setFont("Helvetica", 10)
            _answers(pdf, y, 0, labels=("New", "Changed"))
            for line in range(4):
                pdf.drawString(50, y - 20 - 13 * line, "The keeper of the hives must tell the county about each hive in the garden.")

    lines = [line for line in _convert(draw).split("\n") if line]
    at = lines.index("# Part A. The keeper of the hives")
    assert lines[at + 1:at + 3] == ["\u2611 New", "\u2610 Changed"]


FAR_YES, FAR_NO = ("\u2610 Yes", 300, 40), ("\u2611 No", 350, 40)  # the same answers in another row


@pytest.mark.parametrize(("lines", "expected"), [
    # The line below has something of its own where the answers stand: it is the next item
    ([("Smoke detectors in all of the rooms", 0, 0, 280), YES, NO, ("Date of the visit", 0, 12), ("3 May", 300, 12)], "Smoke detectors in all of the rooms"),
    ([("Smoke detectors in all of the rooms", 0, 0, 280), YES, NO, ("or the cellar?", 0, 12), ("3 May", 500, 12)], "or the cellar?"),
    # Options no other row has: beside a line of a text, and beside a question of two lines
    ([("The book is shown", 100, -12, 260), ("when it is asked for.", 100, 0, 260), YES, NO], None),
    ([("The book is shown", 100, 0, 260), ("when it is asked for.", 100, 12, 260), YES, NO], None),
    ([("Is the book shown", 100, 0, 260), ("when it is asked for?", 100, 12, 260), YES, NO], "when it is asked for?"),
    ([("Name:", 100, -12, 260), ("when it is asked for.", 100, 0, 260), YES, NO], "when it is asked for."),
    ([("The book is shown", 100, -12, 260), ("when it is asked for.", 100, 0, 260), YES, NO,
      ("Have you ever kept bees?", 100, 40, 260), FAR_YES, FAR_NO], "when it is asked for."),
    # The runs under one that stands under a title of its own
    ([("Is the garden yours?", 290, -14), ("Have you ever kept bees?", 0, 0), YES, NO, ("Have you sold their honey?", 0, 20), ("\u2610 Yes", 300, 20),
      ("\u2611 No", 350, 20)], None),
    ([("Is the garden yours?", 290, -14), ("Have you ever kept bees?", 0, 0), YES, NO, ("Have you sold their honey?", 0, 40), FAR_YES, FAR_NO],
     "Have you sold their honey?"),
    # ... and not the runs of another column
    ([("Is the garden yours?", 290, -14), ("Have you ever kept bees?", 0, 0), YES, NO, ("Did you sell any?", 500, 20), ("\u2610 Yes", 600, 20),
      ("\u2611 No", 650, 20)], "Did you sell any?"),
    # The next question, whose answers stand farther right
    ([("Have you ever kept bees.", 0, 0), YES, NO, ("Did you ever sell honey.", 0, 12), ("\u2610 Yes", 500, 12), ("\u2611 No", 550, 12)], "Have you ever kept bees."),
    # Answers at the middle of a question of two lines
    ([("Have you ever kept bees or", 0, 0), ("\u2610 Yes", 300, 5), ("\u2611 No", 350, 5), ("sold their honey?", 0, 10)], "sold their honey?"),
    # Boxes printed before their question, beside one that is answered in writing; read as one line with it; and in three columns
    ([("Who keeps the hives?", 0, 0), YES, NO, ("Do you smoke a pipe?", 400, 0)], None),
    ([("Who keeps the hives?", 0, 0), YES, NO, ("Do you smoke a pipe?", 400, 0), ("\u2610 Yes", 520, 0), ("\u2611 No", 560, 0),
      ("Do you sell honey?", 600, 0)], None),
    # Words behind the answers that are about them, that are nearer to nothing, and a question with its own answers
    ([("Have you ever kept bees?", 0, 0), YES, NO, ("If No, go to the next page", 400, 0)], "Have you ever kept bees?"),
    ([("Have you ever kept bees?", 0, 0), YES, NO, ("Do you smoke a pipe?", 440, 0)], "Have you ever kept bees?"),
    ([("Have you ever kept bees?", 160, 0), YES, NO, ("Do you smoke a pipe?", 400, 0)], "Have you ever kept bees?"),
    ([("Have you ever kept bees?", 0, 0), YES, NO, ("Do you smoke a pipe?", 400, 0), ("\u2610 Yes", 520, 0), ("\u2611 No", 560, 0)], "Have you ever kept bees?"),
    ([("Have you ever kept bees?", 0, 0), YES, NO, ("go to 7", 400, 0), ("Where do they stand?", 0, 40), FAR_YES, FAR_NO, ("go to 9", 400, 40)],
     "Have you ever kept bees?"),
    ([("Have you ever kept bees?", 0, 0), YES, NO, ("(skip the next page)", 400, 0)], "Have you ever kept bees?"),
    # The answers of the next column, near enough to be of the same run
    ([("Have you ever kept bees?", 0, 0), YES, NO, ("\u2611 Yes", 400, 0), ("\u2610 No", 440, 0), ("Do you smoke a pipe?", 480, 0)], "Have you ever kept bees?"),
    # Answers that repeat, beside the lines of a text
    ([("The book is shown", 100, 0, 260), YES, NO, *[("and it is kept", 100, 12 * number, 260) for number in range(1, 6)], ("\u2610 Yes", 300, 48),
      ("\u2611 No", 350, 48)], None),
    ([("4. The book is shown", 100, 0, 260), YES, NO, *[("and it is kept", 100, 12 * number, 260) for number in range(1, 6)], ("\u2610 Yes", 300, 48),
      ("\u2611 No", 350, 48)], "and it is kept"),
    ([("4.", 80, 0), ("The book is shown", 100, 0, 260), YES, NO, *[("and it is kept", 100, 12 * number, 260) for number in range(1, 6)],
      ("\u2610 Yes", 300, 90), ("\u2611 No", 350, 90), ("It is kept", 100, 90, 260)], "and it is kept"),
    # A head over the answers of all the rows, and a question over those of the first
    ([("Tick one box", 290, -14), ("Have you ever kept bees?", 0, 0), YES, NO, ("Have you sold their honey?", 0, 40), FAR_YES, FAR_NO],
     "Have you ever kept bees?"),
    # Options with a question say nothing about the answers under them, which stand far from words that are no question
    ([("Sex of the queen:", 0, -40), ("\u2610 male", 300, -40), ("\u2610 female", 350, -40), ("Name of the keeper", 0, 0), YES, NO,
      ("Name of the county", 0, 40), FAR_YES, FAR_NO], None),
])
def test_lists_texts_and_items_beside_answers(lines, expected):
    joined = [text.removesuffix(" \u2610 Yes \u2611 No") for text in _read(lines) if text.endswith("\u2610 Yes \u2611 No")]
    assert joined[:1] == ([] if expected is None else [expected])


def test_struck_text_and_links_of_an_answer_go_with_it():
    line, yes, no = _line("Have you ever kept bees? ", 0, 0), _line(*YES), _line(" \u2611 No", 350, 0)
    line.links, no.links, no.strikes = (("bees", "https://example.org/b", 19),), (("No", "https://example.org/n", 3),), (("No", 3),)
    _read([line, yes, no])
    assert line.text == "Have you ever kept bees? \u2610 Yes \u2611 No"
    assert [(text, line.text[place:place + len(text)]) for text, _, place in line.links] == [("bees", "bees"), ("No", "No")]
    assert [(text, line.text[place:place + len(text)]) for text, place in line.strikes] == [("No", "No")]


@pytest.mark.parametrize("change", [{"gone": True}, {"code": (0, "Have you ever kept bees?")}, {"bold": True}, {"size": 12.0}])
def test_lines_known_by_their_own_text_keep_it(change):
    line = _line("Have you ever kept bees?", 0, 0)
    vars(line).update(change)
    others = [("A text of the page", 0, 100 + 20 * number) for number in range(3)]
    assert _read([line, ("Under it", 0, 60), *others, _line(*YES), _line(*NO)])[0] == "Have you ever kept bees?"


def test_a_question_does_not_go_on_in_another_weight():
    bold = _line("Part B", 0, 12)
    bold.bold = True
    assert _read([("Have you ever kept bees.", 0, 0), YES, NO, bold])[0] == "Have you ever kept bees. \u2610 Yes \u2611 No"


def test_a_question_goes_on_in_another_weight_where_it_is_the_same_sentence():
    for text in ("anywhere in the world", "In the World?"):
        below = _line(text, 0, 12)
        below.bold = True
        assert f"{text} \u2610 Yes \u2611 No" in _read([("Have you ever kept bees", 0, 0), YES, NO, below, ("Do they sting?", 0, 40), FAR_YES, FAR_NO])


def test_answers_do_not_go_behind_a_line_that_is_read_after_the_next_question():
    lines = [("Have you ever kept bees", 0, 0), YES, NO, ("Do you sell honey?", 0, 40), FAR_YES, FAR_NO, ("in the last year?", 0, 12)]
    assert _read(lines)[:2] == ["Have you ever kept bees \u2610 Yes \u2611 No", "Do you sell honey? \u2610 Yes \u2611 No"]


def test_a_question_read_in_one_line_with_the_box_before_it():
    """'No' is known from the other rows; what follows it are three words or more, and so no answer in two words."""
    lines = [("Who keeps the hives?", 0, 0), YES, ("\u2611 No Do you smoke?", 350, 0), ("Do you sell honey?", 0, 40), FAR_YES, FAR_NO]
    assert "Who keeps the hives?" in _read(lines)
    lines[2] = ("\u2611 No answer given", 350, 0)
    assert "Who keeps the hives? \u2610 Yes \u2611 No answer given" in _read(lines)


def test_answers_far_apart_or_with_words_between_them_are_no_run():
    question = ("Have you ever kept bees?", 0, 0)
    assert "Have you ever kept bees?" in _read([question, YES, ("\u2611 No", 900, 0)])
    assert "Have you ever kept bees? \u2610 Yes \u2611 No" in _read([question, YES, NO, ("or", 380, 0), ("\u2610 perhaps", 400, 0)])


def test_the_question_ends_before_the_next_one_that_goes_on_right_under_it():
    lines = [("Have you ever kept bees", 0, 0), YES, NO, ("in the garden.", 0, 12), ("Did you sell honey.", 0, 24), ("\u2610 Yes", 500, 24), ("\u2611 No", 550, 24)]
    assert _read(lines)[1] == "in the garden. \u2610 Yes \u2611 No"


def test_a_line_over_question_and_answers_is_no_part_of_the_question():
    lines = [("Tell us all that you know of the hives and of the honey, and where they stand now", 100, -12, 520), ("The keeper of them", 100, 0, 260), YES, NO]
    assert _read(lines)[1] == "The keeper of them \u2610 Yes \u2611 No"


def test_a_number_that_stands_beside_its_item_makes_it_a_question():
    """The lines of such an item can be as many as those of a text."""
    def lines(number):
        return [(number, 80, 0, 90), ("The keeper has told the county", 100, 0, 260), YES, NO, *[("where all of the hives stand", 100, 12 * n, 260) for n in range(1, 5)],
                ("5.", 80, 90, 90), ("The hives stand in a garden.", 100, 90, 260), FAR_YES, FAR_NO]

    assert not any("\u2610" in text and "hives" in text for text in _read(lines("so")))
    assert "where all of the hives stand \u2610 Yes \u2611 No" in _read(lines("4."))


def _column_with(behind):
    """Six questions with their answers at the right, and words behind the answers of some rows."""
    lines = []
    for number in range(6):
        top = 40 * number
        lines += [(f"Who keeps hive {number} in winter?", 0, top), ("\u2610 Yes", 300, top), ("\u2611 No", 350, top)]
        if number in behind:
            lines.append((behind[number], 400, top))
    return lines


@pytest.mark.parametrize("behind, joined", [
    ({1: "Since when:", 4: "Which one:"}, True),
    ({n: f"go to {n}" for n in range(6)}, True),
    ({n: f"Pain in the {place}" for n, place in enumerate(("eye", "ear", "eye", "back", "ear", "knee"))}, False),
    # Words that name an answer or stand in brackets do not take single rows out of a column of boxes before their words
    (dict(enumerate(("Fever?", "Is there no heating?", "(women) Pregnant?", "Asthma?", "Cough?", "Pain?"))), False),
])
def test_answers_under_each_other_are_treated_alike(behind, joined):
    texts = _read(_column_with(behind))
    assert [f"Who keeps hive {number} in winter? \u2610 Yes \u2611 No" in texts for number in range(6)] == [joined] * 6
