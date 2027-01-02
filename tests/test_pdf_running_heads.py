"""Running heads that change with the chapter go from the text, where they stand on a few pages in a row."""

from io import BytesIO

import pytest

from opendockit import ConvertOptions, convert
from opendockit.extractors._pdf_model import _Line
from opendockit.extractors._pdf_running_heads import _Runs


_TEXT = "The keeper of {} wrote down the height of the water twice a day, and the mean of the two was sent on to"
_PLACES = [first + second for first in ("Ald", "Bram", "Cold", "Dun", "East", "Farn", "Glen") for second in ("by", "ford", "ham", "ley", "ton", "wick")]
_CHAPTERS = ("Harbours and Their Keepers", "Lighthouses of the North", "Islands without a Name", "Currents and Shoals")


def _pdf(pages, lines=12, width=200, bare=()) -> bytes:
    """Pages of (text, x, top, size) pieces, each over `lines` lines of text that are no line of another page, of `width`
    characters at most. The pages `bare` have two."""
    from reportlab.pdfgen import canvas

    buffer = BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=(595, 842), invariant=1)
    for number, pieces in enumerate(pages):
        for text, x, top, size in pieces:
            pdf.setFont("Times-Roman", size)
            pdf.drawString(x, 842 - top, text)
        pdf.setFont("Times-Roman", 10)
        for line in range(2 if number in bare else lines):
            said = _TEXT.format(_PLACES[(number * 12 + line) % len(_PLACES)])[:width]
            pdf.drawString(50, 842 - 150 - 12 * line, said + f" {number * 12 + line}")
        pdf.showPage()
    pdf.save()
    return buffer.getvalue()


def _text(pages, **options) -> str:
    return convert(_pdf(pages), "book.pdf", ConvertOptions(**options)).text


def _book(head, pages=5, chapters=_CHAPTERS):
    """The pages of each chapter under `head`(chapter, number of the page): the title of the chapter is set large on the first."""
    return [[(name, 50, 110, 18)] if page == 0 else head(name, at * pages + page) for at, name in enumerate(chapters) for page in range(pages)]


def _part(pieces, pages=5, before=2, after=10):
    """A part of a document of text: `pieces`(page of the part)."""
    return [[] for _ in range(before)] + [pieces(page) for page in range(pages)] + [[] for _ in range(after)]


class TestHeadsOfChapters:
    def test_they_go_and_the_titles_stay(self):
        text = _text(_book(lambda name, page: [(name, 200, 40, 9)]))

        assert [text.count(name) for name in _CHAPTERS] == [1] * 4
        assert all(f"# {name}" in text for name in _CHAPTERS)

    def test_in_pieces_with_the_number_of_the_page(self):
        text = _text(_book(lambda name, number: [(name.split()[0], 50, 40, 10), (name, 200, 40, 10), (str(number + 90), 530, 40, 10)]))

        # the title, and the head once: it says more than the title
        assert [text.count(name) for name in _CHAPTERS] == [2] * 4

    @pytest.mark.parametrize("form", ["{number}   {name}", "{name} | {number}", "{name}   {roman}"])
    def test_in_one_piece_with_the_number_of_the_page(self, form):
        roman = ["i", "ii", "iii", "iv", "v", "vi", "vii", "viii", "ix", "x", "xi", "xii", "xiii", "xiv", "xv", "xvi", "xvii", "xviii", "xix", "xx", "xxi"]
        text = _text(_book(lambda name, number: [(form.format(name=name, number=number + 31, roman=roman[number]), 200, 40, 9)]))

        assert [text.count(name) for name in _CHAPTERS] == [1] * 4

    def test_one_for_the_left_pages_and_one_for_the_right(self):
        text = _text(_book(lambda name, page: [(name if page % 2 else f"Anna Marsh on {name.split()[0]}", 200, 40, 9)], pages=9))

        assert [text.count(name) for name in _CHAPTERS] == [1] * 4
        # once in each chapter, outside the text: its pages do not say her name
        assert [text.count(f"Anna Marsh on {name.split()[0]}") for name in _CHAPTERS] == [1] * 4

    def test_a_little_higher_on_the_left_pages(self):
        text = _text(_book(lambda name, number: [(name, 200, 40 + 2 * (number % 2), 9)]))

        assert [text.count(name) for name in _CHAPTERS] == [1] * 4

    def test_at_the_foot(self):
        assert _text(_book(lambda name, page: [(name, 200, 815, 9)])).count(_CHAPTERS[1]) == 1

    def test_at_the_head_and_at_the_foot_of_one_page(self):
        text = _text(_book(lambda name, page: [(name, 200, 40, 9), (name, 200, 815, 9)]))

        assert [text.count(name) for name in _CHAPTERS] == [1] * 4

    def test_with_the_setting_off_they_stay(self):
        assert _text(_book(lambda name, page: [(name, 200, 40, 9)]), remove_repeated_page_lines=False).count(_CHAPTERS[1]) == 5


class TestTheFirstCopy:
    def test_the_first_stays_where_its_chapter_does_not_name_it(self):
        """A file of customers: the list on its first page does not say whose the pages after it are."""
        names = ("Anna Marsh", "Ben Cole", "Carla Dent", "David Firth")
        pages = [[(f"Customer: {name}", 50, 60 + 16 * at, 10) for at, name in enumerate(names)]]
        text = _text(pages + [[(f"Customer: {name}", 50, 40, 10)] for name in names for _ in range(4)])

        assert [text.count(f"Customer: {name}") for name in names] == [2] * 4    # in the list, and over the first page
        assert text.index(f" {5 * 12}") > text.rindex("Customer: Ben Cole") > text.index(f" {5 * 12 - 1}")

    def test_the_first_is_that_of_the_first_chapter(self):
        """Written once for each text, where it is first met: at the foot of its page if it stood there."""
        heads = ("The Trust of Ports", "The Trust of Ports", "The Trust of Lights", "The Trust of Lights")
        text = _text([[] if page < 2 else [(head, 200, 815, 9)] for head in heads for page in range(6)])

        assert text.count(heads[0]) == text.count(heads[1]) == 1
        assert text.index(f" {3 * 12 - 1}\n") < text.index(heads[0]) < text.index("<!-- Page 4 -->")

    def test_one_that_goes_as_a_repeated_line_is_kept_once(self):
        pages = [[("The Trust of Ports", 200, 40, 9)]] * 12 + [[("The Trust of Lights", 200, 40, 9)]] * 6

        assert _text(pages).count("The Trust of Ports") == 1

    def test_the_word_of_the_number_of_a_page_is_not_kept(self):
        text = _text(_book(lambda name, number: [(f"{number + 1} | {name if number < 15 else 'Page'}", 200, 40, 9)]))

        assert "Page" not in text.replace("<!-- Page", "")

    @pytest.mark.parametrize("bar", ["|", "-"])
    def test_it_is_written_without_the_bar_beside_the_number(self, bar):
        text = _text(_book(lambda name, number: [(f"{number + 1} {bar} The Trust of {name.split()[0]}", 200, 40, 9)]))

        assert f"\nThe Trust of {_CHAPTERS[0].split()[0]}\n" in text

    def test_it_is_written_again_when_others_stood_between(self):
        names = ("Anna Marsh", "Ben Cole", "Carla Dent", "Anna Marsh", "Dora Finch")
        text = _text([[(f"Case of {name}", 50, 40, 10)] for name in names for _ in range(5)])

        assert text.count("Case of Anna Marsh") == 2
        assert text.count("Case of Ben Cole") == 1

    @pytest.mark.parametrize("head", ["Group {}", "Kept by the height {}", "Wrote down the water {}"])
    def test_words_met_here_and_there_do_not_say_it(self, head):
        """Each page has the words of the head in its sentences, and not the letter that tells the parts apart."""
        text = _text([[(head.format(letter), 50, 40, 10), (f"Of this group a man of {_PLACES[page]} kept the height of the water, and wrote it down", 50, 400, 10)]
                      for letter in "ABCD" for page in range(5)])

        assert [text.count(head.format(letter)) for letter in "ABCD"] == [1] * 4

    def test_a_sentence_that_holds_it_does_not_say_it(self):
        pages = [[(head, 50, 40, 10), (f"In {_PLACES[page]} they hold the book {head.lower()} from the master, and may not read a word of it", 50, 400, 10),
                  (f"and the book of the crew of {_PLACES[page]} is {head.lower()}", 50, 424, 10)]
                 for head in ("Confidential", "Withdrawn", "Repealed", "Forbidden") for page in range(5)]
        text = _text(pages)

        assert [text.count(head) for head in ("Confidential", "Withdrawn", "Repealed", "Forbidden")] == [1] * 4

    def test_the_rows_of_a_list_do_not_say_it(self):
        """The head is the longer half of each row."""
        pages = [[(head, 50, 40, 10), (f"{_PLACES[page]}, in coils of a hundred fathoms", 50, 420, 10)]
                 for head in ("Chains", "In coils of a hundred", "Lamps", "Tar") for page in range(5)]

        assert _text(pages).count("In coils of a hundred") == 1

    def test_a_title_after_its_number_says_it(self):
        pages = [[(f"Chapter {at + 1}. {name}", 50, 110, 18)] if page == 0 else [(name, 200, 40, 9)] for at, name in enumerate(_CHAPTERS) for page in range(5)]

        assert [_text(pages).count(name) for name in _CHAPTERS] == [1] * 4

    def test_a_title_on_a_later_page_of_the_run_says_it(self):
        pages = [[(name, 200, 40, 9)] + ([(name, 50, 110, 18)] if page == 3 else []) for name in _CHAPTERS for page in range(5)]

        assert [_text(pages).count(name) for name in _CHAPTERS] == [1] * 4

    def test_a_title_in_two_lines_says_it(self):
        pages = _book(lambda name, number: [(name, 200, 40, 9)])
        pages[0] = [("Harbours and", 50, 90, 18), ("Their Keepers", 50, 112, 18)]

        assert " ".join(_text(pages).split()).count(_CHAPTERS[0]) == 1


class TestWhatStays:
    def test_a_line_on_three_pages_in_a_row(self):
        assert _text(_book(lambda name, page: [(name, 200, 40, 9)], pages=4)).count(_CHAPTERS[1]) == 4

    def test_the_head_of_a_short_section_is_no_title(self):
        """It stays over its one page, where the heads of the others stand, and is set as the titles of sections are."""
        from reportlab.pdfgen import canvas

        buffer = BytesIO()
        pdf = canvas.Canvas(buffer, pagesize=(595, 842), invariant=1)
        sections = [(f"The ports of {_PLACES[at]}", 1 if at % 3 == 2 else 6) for at in range(18)]
        row = 0
        for name, pages in sections:
            for page in range(pages):
                pdf.setFont("Times-Italic", 9)
                pdf.drawString(50, 800, name)
                if page == 0:
                    pdf.setFont("Times-Italic", 10)
                    pdf.drawString(50, 770, name)
                pdf.setFont("Times-Roman", 10)
                for line in range(12):
                    pdf.drawString(50, 745 - 12 * line, _TEXT.format(_PLACES[row % len(_PLACES)]) + f" {row}.")
                    row += 1
                pdf.showPage()
        pdf.save()
        lines = convert(buffer.getvalue(), "book.pdf").text.split("\n")

        assert [sum(line.startswith("#") and line.endswith(name) for line in lines) for name, _ in sections] == [1] * 18
        # the title, and its head where it is short
        assert [sum(line.endswith(name) for line in lines) for name, _ in sections] == [2 if pages == 1 else 1 for _, pages in sections]

    def test_a_line_of_every_third_page(self):
        """Forms of three pages bound together: the title of each is on its first page alone."""
        pages = [[("Request for a Berth", 200, 40, 10)] if page % 3 == 0 and page < 15 else [] for page in range(40)]

        assert _text(pages).count("Request for a Berth") == 5

    def test_a_line_at_another_height_on_each_page(self):
        pages = [[("See the note above", 50, 40 + 10 * (page % 3), 10)] if page < 6 else [] for page in range(20)]

        assert _text(pages).count("See the note above") == 6

    def test_lines_that_follow_each_other_at_other_heights(self):
        pages = _book(lambda name, number: [(name, 200, 40 + 6 * (number // 5), 9)])

        assert [_text(pages).count(name) for name in _CHAPTERS] == [5] * 4

    def test_the_titles_of_slides_that_follow_each_other(self):
        pages = [[(_CHAPTERS[page // 5], 50, 50, 20)] for page in range(20)]

        assert [_text(pages).count(name) for name in _CHAPTERS] == [5] * 4

    def test_labels_that_count_with_the_pages_of_a_book(self):
        """Their numbers are met beside one text alone, and beside another once by chance."""
        pages = [[(name, 200, 40, 9)] for name in _CHAPTERS[:3] for _ in range(6)]
        labels = [f"Question {number}" for number in range(1, 6)]
        text = _text(pages + [[(label, 200, 40, 9)] for label in labels] + [[("Annex 6", 200, 40, 9)]])

        assert [text.count(label) for label in labels] == [1] * 5

    def test_a_line_that_moves_down_from_page_to_page(self):
        pages = _book(lambda name, number: [(name, 200, 34 + 3 * (number % 5), 9)])

        assert [_text(pages).count(name) for name in _CHAPTERS] == [5] * 4

    @pytest.mark.parametrize(("lines", "width", "left"), [(7, 200, 5), (8, 200, 1), (12, 24, 5), (12, 60, 1)])
    def test_what_running_text_is(self, lines, width, left):
        """Eight lines as wide as those of a column: the rows of a list are shorter."""
        data = _pdf(_book(lambda name, number: [(name, 200, 40, 9)]), lines=lines, width=width)

        assert [convert(data, "book.pdf").text.count(name) for name in _CHAPTERS] == [left] * 4

    def test_a_page_in_four_may_be_without_running_text(self):
        pages = _book(lambda name, number: [(name, 200, 40, 9)])
        few, many = ({at * 5 + page for at in range(4) for page in bare} for bare in ((2,), (2, 4)))

        assert convert(_pdf(pages, bare=few), "book.pdf").text.count(_CHAPTERS[1]) == 1
        assert convert(_pdf(pages, bare=many), "book.pdf").text.count(_CHAPTERS[1]) == 5

    def test_the_top_row_of_a_table_over_the_text(self):
        """It changes with the part and stands over running text, and is a row of the table."""
        pages = [[piece for top, row in ((40, ("Port", name.split()[0], "Depth")), (54, (_PLACES[page], "Marsh", f"{page}.5 m")),
                                         (68, (_PLACES[page + 9], "Cole", f"{page}.9 m")))
                  for piece in zip(row, (50, 250, 450), (top,) * 3, (9,) * 3, strict=True)] for name in _CHAPTERS for page in range(5)]
        text = _text(pages)

        assert [text.count(name.split()[0]) for name in _CHAPTERS] == [5] * 4

    @pytest.mark.parametrize("top", [None, 30, 815])
    def test_lessons_that_count_with_the_numbers_of_the_pages(self, top):
        heads = [f"Lesson {number}" for number in range(1, 9)] + ["Answers to the lessons"] * 6 + ["List of the words"] * 6
        text = _text([[(head, 50, 50, 10)] + ([(str(at), 290, top, 9)] if top else []) for at, head in enumerate(heads, start=1)])

        assert [text.count(head) for head in heads[:8]] == [1] * 8

    def test_lessons_at_the_foot_under_heads_with_the_number_of_the_page(self):
        feet = [f"Lesson {number}" for number in range(1, 9)] + ["Answers to the lessons"] * 6 + ["List of the words"] * 6
        text = _text([[(f"{_CHAPTERS[at // 5]} | {at + 1}", 50, 40, 9), (foot, 50, 815, 9)] for at, foot in enumerate(feet)])

        assert [text.count(foot) for foot in feet[:8]] == [1] * 8

    def test_lessons_over_exercises_of_the_same_number(self):
        heads = [(f"Lesson {number}", f"Exercise {number}") for number in range(11, 18)] + [("Answers to the lessons", "")] * 6 + [("List of words", "")] * 6
        text = _text([[(head, 50, 50, 10), (foot, 50, 815, 9)] for head, foot in heads])

        assert all(text.count(said) == 1 for pair in heads[:7] for said in pair)

    def test_the_title_that_slides_share(self):
        pages = [[("Results of the Survey", 50, 50, 20)] if page < 6 else [(f"Slide on {_PLACES[page]}", 50, 50, 20)] for page in range(20)]

        assert _text(pages).count("Results of the Survey") == 6

    @pytest.mark.parametrize("word", ["Table 3 (continued)", "Table 3 cont.", "Tableau 3 (suite)", "Tabelle 3 (Fortsetzung)", "Tabla 3 (continuación)"])
    def test_the_title_of_a_table_that_goes_on(self, word):
        pages = [[(word, 50, 40, 9), ("Port", 50, 60, 9)] if page < 6 else [] for page in range(20)]
        text = _text(pages)

        assert text.count(word) == 6
        assert sum(line.split() == ["Port"] for line in text.split("\n")) + text.count(f"{word} Port") >= 6

    def test_the_names_of_the_columns_of_a_list(self):
        pages = [[piece for top, row in ((40, ("Port", "Keeper", "Depth")), (56, (_PLACES[page], "Marsh", f"{page}.5 m")))
                  for piece in zip(row, (50, 250, 450), (top,) * 3, (9,) * 3, strict=True)] if page < 6 else [] for page in range(20)]

        assert _text(pages).count("Keeper") == 6


    @pytest.mark.parametrize("label", ["Question {}", "Invoice No. {}", "Article {}", "Room {}"])
    def test_labels_that_count_with_the_pages(self, label):
        """They stand as a number of the page would, and are the titles of what is under them."""
        text = _text(_part(lambda page: [(label.format(page + 1), 50, 50, 10)]))

        assert [text.count(label.format(number + 1)) for number in range(5)] == [1] * 5

    def test_the_numbers_of_a_form(self):
        text = _text(_part(lambda page: [("Number of crew", 50, 60, 10), (str(700 + 3 * page), 250, 60, 10)]))

        assert [str(700 + 3 * page) in text for page in range(5)] == [True] * 5

    def test_a_document_of_labels(self):
        """Four labels, each on four pages in a row, and nothing else: no page holds running text."""
        pages = [[(f"Jar of {_PLACES[page // 4]} honey", 50, 60, 12)] for page in range(16)]

        assert convert(_pdf(pages, lines=0), "labels.pdf").text.count("honey") == 16

    def test_the_parts_of_a_price_list(self):
        """Each part under its name, one after the other at one height, over rows that are no running text."""
        from reportlab.pdfgen import canvas

        buffer = BytesIO()
        pdf = canvas.Canvas(buffer, pagesize=(595, 842), invariant=1)
        for page in range(20):
            pdf.setFont("Times-Roman", 10)
            pdf.drawString(50, 790, _CHAPTERS[page // 5])
            for row in range(20):
                pdf.drawString(50, 760 - 14 * row, f"{_PLACES[(page * 20 + row) % 42]} rope {page * 20 + row}")
            pdf.showPage()
        pdf.save()

        assert [convert(buffer.getvalue(), "prices.pdf").text.count(name) for name in _CHAPTERS] == [5] * 4

    def test_one_text_on_a_few_pages(self):
        """A head follows another: the instruction over the pages of one part is none."""
        assert _text(_part(lambda page: [("Tick one box only on this page", 50, 50, 10)])).count("Tick one box only") == 5

    def test_heads_on_less_than_half_of_the_pages(self):
        pages = _book(lambda name, number: [(name, 200, 40, 9)], chapters=_CHAPTERS[:2])

        assert _text(pages + [[] for _ in range(12)]).count(_CHAPTERS[1]) == 5
        assert _text(pages + [[] for _ in range(6)]).count(_CHAPTERS[1]) == 1


class TestThePageLimit:
    """What may still be taken out does not count against `max_chars`, and what cannot be is counted two pages later."""

    @staticmethod
    def _told(pages, limit=None, over_text=True):
        runs, found = _Runs(), []
        for number, text in enumerate(pages, start=1):
            if text is None:
                continue
            lines = [_Line(20.0 * at, 20.0 * at + 10, 50.0, 200.0, piece, 10.0) for at, piece in enumerate(text)]
            found.append([line.text for line in runs.told(number, (limit or len(pages)) - number, [[line] for line in lines], set(map(id, lines)), over_text)])
        return found

    def test_a_line_is_told_when_its_run_has_ended(self):
        assert self._told([["a"], ["b"], ["c"]], limit=90) == [[], [], ["a"]]

    def test_a_run_of_four_is_never_told(self):
        assert self._told([["a"], ["a"], ["b"], ["a"], ["a"], [], [], []], limit=90) == [[], [], [], [], ["b"], [], [], []]

    def test_a_run_on_pages_without_running_text_is_told(self):
        assert self._told([["a"]] * 4 + [[], [], []], limit=90, over_text=False) == [[], [], [], [], [], ["a"] * 4, []]

    def test_running_text_on_one_page_of_a_run_is_enough(self):
        runs, line = _Runs(), _Line(40.0, 50.0, 50.0, 200.0, "a", 10.0)

        assert not any(runs.told(number, 90, [[line]] if number < 5 else [], {id(line)}, number == 1) for number in range(1, 9))

    def test_a_run_without_running_text_before_pages_that_were_not_read(self):
        assert self._told([["a"]] * 4 + [None, None, None, ["a"]], limit=90, over_text=False)[-1] == ["a"] * 4

    def test_a_line_that_may_go_by_another_rule_is_never_told(self):
        runs, line = _Runs(), _Line(40.0, 50.0, 50.0, 200.0, "a", 10.0)

        assert not any(runs.told(number, 90, [[line]] if number < 3 else [], set(), True) for number in range(1, 9))

    def test_a_number_at_either_end_is_none_of_the_text(self):
        """Any number here: whether it is that of the page is known at the end, and a line that may go is not counted."""
        assert self._told([["a 1"], ["a ii"], ["3 a"], ["a 9"], [], [], []], limit=90) == [[]] * 7

    def test_a_row_in_other_pieces_on_the_next_page(self):
        runs, told = _Runs(), []
        for number in range(1, 8):
            row = [(50.0, "The ports"), (150.0, "of Aldby")] if number % 2 else [(50.0, "The ports of Aldby")]
            lines = [_Line(40.0, 50.0, x0, x0 + 80, piece, 10.0) for x0, piece in row] if number < 5 else []
            told += runs.told(number, 90, [lines] if lines else [], set(map(id, lines)), True)

        assert told == []

    def test_a_numbered_chapter_with_the_number_of_the_page_on_either_side(self):
        assert self._told([["2 3 Harbours"], ["3 Harbours 3"], ["4 3 Harbours"], ["3 Harbours 5"], [], [], []], limit=90) == [[]] * 7

    def test_all_are_told_when_too_few_pages_are_left(self):
        assert self._told([["a"], ["a"], ["a"]]) == [["a"], ["a"], ["a"]]

    def test_pages_that_were_not_read_end_a_run(self):
        assert self._told([["a"], ["a"], None, None, None, ["a"], ["a"]], limit=90) == [[], [], ["a", "a"], []]

    def test_heads_that_go_do_not_count(self):
        """Counted, those on the pages from the middle on stopped a book that is under the limit."""
        names = [f"The Ports of {place}" for place in _PLACES[:20]]
        data = _pdf(_book(lambda name, page: [(" ".join([name] * 18), 50, 40, 3)], chapters=names), lines=1)
        length = len(convert(data, "book.pdf").text)

        assert not convert(data, "book.pdf", ConvertOptions(max_chars=length)).exceeded
        assert convert(data, "book.pdf", ConvertOptions(max_chars=length - 1)).exceeded
