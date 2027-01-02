"""Running heads that change with the chapter go from the text, where they stand on a few pages in a row."""

from io import BytesIO

import pytest

from opendockit import ConvertOptions, convert
from opendockit.extractors._pdf_model import _Line
from opendockit.extractors._pdf_running_heads import _Runs


_TEXT = "The keeper of {} wrote down the height of the water twice a day, and the mean of the two was sent on to"
_PLACES = [first + second for first in ("Ald", "Bram", "Cold", "Dun", "East", "Farn", "Glen") for second in ("by", "ford", "ham", "ley", "ton", "wick")]
_CHAPTERS = ("Harbours and Their Keepers", "Lighthouses of the North", "Islands without a Name", "Currents and Shoals")


def _pdf(pages, lines=12) -> bytes:
    """Pages of (text, x, top, size) pieces, each over `lines` lines of text that are no line of another page."""
    from reportlab.pdfgen import canvas

    buffer = BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=(595, 842), invariant=1)
    for number, pieces in enumerate(pages):
        for text, x, top, size in pieces:
            pdf.setFont("Times-Roman", size)
            pdf.drawString(x, 842 - top, text)
        pdf.setFont("Times-Roman", 10)
        for line in range(lines):
            pdf.drawString(50, 842 - 150 - 12 * line, _TEXT.format(_PLACES[(number * 12 + line) % len(_PLACES)]) + f" {number * 12 + line}")
        pdf.showPage()
    pdf.save()
    return buffer.getvalue()


def _text(pages, **options) -> str:
    return convert(_pdf(pages), "book.pdf", ConvertOptions(**options)).text


def _book(head, pages=5, chapters=_CHAPTERS):
    """The pages of each chapter under `head`(chapter, page): the title of the chapter is set large on the first of them."""
    return [[(name, 50, 110, 18)] if page == 0 else head(name, page) for name in chapters for page in range(pages)]


class TestHeadsOfChapters:
    def test_they_go_and_the_titles_stay(self):
        text = _text(_book(lambda name, page: [(name, 200, 40, 9)]))

        assert [text.count(name) for name in _CHAPTERS] == [1] * 4
        assert all(f"# {name}" in text for name in _CHAPTERS)

    def test_in_pieces_with_the_number_of_the_page(self):
        text = _text(_book(lambda name, page: [("Chapter", 50, 40, 10), (name, 200, 40, 10), (str(page + 90), 530, 40, 10)]))

        assert [text.count(name) for name in _CHAPTERS] == [1] * 4

    def test_in_pieces_over_a_row_in_pieces(self):
        """The number of the page tells a running head from the names of the columns under it."""
        pages = _book(lambda name, page: [(name, 200, 40, 9), (str(page + 90), 530, 40, 9), ("Port", 50, 62, 9), (f"{_PLACES[page]}", 400, 62, 9)])

        assert _text(pages).count(_CHAPTERS[1]) == 1

    def test_one_for_the_left_pages_and_one_for_the_right(self):
        text = _text(_book(lambda name, page: [(name if page % 2 else f"Anna Marsh on {name.split()[0]}", 200, 40, 9)], pages=9))

        assert [text.count(name) for name in _CHAPTERS] == [1] * 4
        assert text.count("Anna Marsh on ") == 1    # written once, outside the text: her name stands nowhere else

    def test_at_the_foot(self):
        assert _text(_book(lambda name, page: [(name, 200, 815, 9)])).count(_CHAPTERS[1]) == 1

    def test_with_the_setting_off_they_stay(self):
        assert _text(_book(lambda name, page: [(name, 200, 40, 9)]), remove_repeated_page_lines=False).count(_CHAPTERS[1]) == 5


class TestWhatStays:
    def test_a_line_on_three_pages_in_a_row(self):
        assert _text(_book(lambda name, page: [(name, 200, 40, 9)], pages=4)).count(_CHAPTERS[1]) == 4

    def test_a_line_of_every_third_page(self):
        """Forms of three pages bound together: the title of each is on its first page alone."""
        pages = [[("Request for a Berth", 200, 40, 10)] if page % 3 == 0 and page < 15 else [] for page in range(40)]

        assert _text(pages).count("Request for a Berth") == 5

    def test_a_line_at_another_height_on_each_page(self):
        pages = [[("See the note above", 50, 40 + 10 * (page % 3), 10)] if page < 6 else [] for page in range(20)]

        assert _text(pages).count("See the note above") == 6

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


class TestThePageLimit:
    """What may still be taken out does not count against `max_chars`, and what cannot be is counted two pages later."""

    @staticmethod
    def _told(pages, limit=None):
        runs, found = _Runs(), []
        for number, text in enumerate(pages, start=1):
            if text is None:
                continue
            lines = [_Line(0.0, 10.0, 50.0, 200.0, piece, 10.0) for piece in text]
            found.append([line.text for line in runs.told(number, (limit or len(pages)) - number, text, lines, [True] * len(lines))])
        return found

    def test_a_line_is_told_when_its_run_has_ended(self):
        assert self._told([["a"], ["b"], ["c"]], limit=90) == [[], [], ["a"]]

    def test_a_run_of_four_is_never_told(self):
        assert self._told([["a"], ["a"], ["b"], ["a"], ["a"], [], [], []], limit=90) == [[], [], [], [], ["b"], [], [], []]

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
