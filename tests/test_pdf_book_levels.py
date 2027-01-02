"""The levels of the headings of a book: the sizes of its cover take none of them."""

from io import BytesIO
from types import SimpleNamespace

from opendockit import convert
from opendockit.extractors._pdf_book_levels import _levels_in_a_book


_TEXT = "The samples of {} were measured twice by each of the two readers, who did not know of the other at"
_COVER = [[("The Law of the Sea", 30), ("A History in Ten Parts", 24), ("Anna Marsh", 20)], [("The Law of the Sea", 26), ("Harbour Press", 22)]]
_CHAPTERS = ("Harbours", "Lighthouses", "Islands")
_PLACES = [first + second for first in ("Ald", "Bram", "Cold", "Dun", "East", "Farn") for second in ("by", "ford", "ham", "ley", "ton", "wick")]


def _write(pages, *, size=10.0, lines=12) -> list[tuple[int, str]]:
    """The headings of a PDF. A page is a list of (title, size) with no text, or of (title, size, None) each over its text."""
    from reportlab.pdfgen import canvas

    buffer = BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=(595, 842), invariant=1)
    places = iter(_PLACES * 40)
    for page in pages:
        top = 70.0
        for title, height, *text in page:
            top += 2 * height
            pdf.setFont("Times-Roman", height)
            pdf.drawString(50, 842 - top, title)
            top += height + 8
            pdf.setFont("Times-Roman", size)
            for _ in range(lines if text else 0):
                pdf.drawString(50, 842 - top, _TEXT.format(next(places)) + " " + next(places))
                top += 12
        pdf.showPage()
    pdf.save()
    text = convert(buffer.getvalue(), "book.pdf").text
    return [(len(line) - len(line.lstrip("#")), line.lstrip("# ")) for line in text.split("\n") if line.startswith("#")]


def _book(*sizes, chapters=_CHAPTERS):
    """A page for each chapter, and one for its sections: the sizes of the chapters, the sections and what stands under them."""
    pages = []
    for name in chapters:
        titles = [(f"{kind} {name}", size, None) for kind, size in zip(("On", "The Oldest", "Repairs of the"), sizes, strict=False)]
        pages += [titles[:1], [*titles[1:], (f"{('', 'The Lost', 'Paint of the')[len(sizes) - 1]} {name}".strip(), sizes[-1], None)]]
    return pages


def _levels_of(*pages):
    """Size → level, for pages that each hold headings of these sizes. The pages behind the first two hold text."""
    text = [SimpleNamespace(size=10.0, x0=50.0, x1=350.0)] * 8
    made = [SimpleNamespace(lines=text if at > 1 else []) for at in range(len(pages))]
    headings = [(page, (float(size), False)) for page, sizes in zip(made, pages, strict=True) for size in sizes]
    ranked = sorted({key for _, key in headings}, reverse=True)
    return {size: level for (size, _), level in _levels_in_a_book(made, headings, ranked, 10.0).items()}


def _levels(heads, *starts):
    return [sorted({level for level, name in heads if name.startswith(start)}) for start in starts]


class TestTheSizesOfTheCover:
    def test_take_no_level_from_the_chapters(self):
        heads = _write(_COVER + _book(18, 14))

        assert heads[0] == (1, "The Law of the Sea")
        assert _levels(heads, "On ", "The Oldest", "The Lost") == [[2], [3], [3]]

    def test_a_third_size_is_told_from_the_second(self):
        assert _levels(_write(_COVER + _book(18, 15, 13)), "On ", "The Oldest", "Repairs", "Paint") == [[2], [3], [4], [4]]

    def test_the_levels_stop_at_the_fourth(self):
        pages = [[(f"On {name}", 20, None), (f"The Oldest {name}", 17, None)] for name in _CHAPTERS]
        pages = [page for name, first in zip(_CHAPTERS, pages, strict=True)
                 for page in (first, [(f"Repairs of {name}", 15, None), (f"Paint of {name}", 13, None)])]

        assert _levels(_write(_COVER + pages), "On ", "The Oldest", "Repairs", "Paint") == [[2], [3], [4], [4]]

    def test_a_size_met_once_in_the_book_takes_none(self):
        """It stands one level under the next larger size, and the sizes smaller than it where they stood without it."""
        assert _levels_of([30], [26], [18], [16, 14], [14], [18], [14]) == {30: 1, 26: 2, 18: 2, 16: 3, 14: 3}
        assert _levels_of([30], [26], [18, 16], [14], [18, 16], [14], [14]) == {30: 1, 26: 2, 18: 2, 16: 3, 14: 4}

    def test_a_size_met_once_is_not_under_a_smaller_one(self):
        """The smallest size stands under no other most of the time, and has the level of the chapters."""
        assert _levels_of([30], [26], [12, 12], [12, 18], [18, 16]) == {30: 1, 26: 2, 18: 2, 16: 2, 12: 2}

    def test_a_few_lines_on_the_back_of_the_title_page_do_not_begin_the_text(self):
        pages = [_COVER[0], [("Harbour Press", 22, None)], _COVER[1], *_book(18, 14)]

        assert _levels(_write(pages), "On ", "The Oldest") == [[2], [3]]

    def test_chapters_as_large_as_the_title_stand_beside_it(self):
        assert _levels(_write(_COVER + _book(30, 14)), "The Law", "On ", "The Oldest")[1:] == [[1], [2]]


class TestSizesInTheBook:
    def test_a_smaller_size_never_stands_over_a_larger_one(self):
        """Names set small in the list of authors stand right under its title, as the sections, larger than they, do under a subtitle."""
        assert _levels_of([30], [26], [18, 11, 11, 11], [18, 16, 14, 14], [18, 16, 14, 11]) == {30: 1, 26: 2, 18: 2, 16: 3, 14: 4, 11: 4}

    def test_a_size_stands_under_the_one_it_most_often_follows(self):
        assert _levels_of([30], [26], [18, 16, 14], [18, 14, 14], [18, 14, 16]) == {30: 1, 26: 2, 18: 2, 16: 3, 14: 3}


class TestOtherDocuments:
    def test_sizes_of_the_first_page_of_an_article_are_ranked(self):
        pages = [[("Journal of Harbours", 26), ("The Law of the Sea", 20, None)], *_book(16, 13)]

        assert _levels(_write(pages), "Journal", "The Law", "On ", "The Oldest") == [[1], [2], [3], [3]]

    def test_one_page_before_the_text_is_no_cover_of_a_book(self):
        assert _levels(_write(_COVER[:1] + _book(18, 14)), "On ", "The Oldest") == [[3], [3]]

    def test_slides_have_no_text_to_stand_before(self):
        pages = [[("A Talk on the Sea", 40), ("Anna Marsh", 30)], [("Plan", 26, None)],
                 *([(f"On {name}", 24, None), (f"The Oldest {name}", 18, None)] for name in _CHAPTERS)]

        assert _levels(_write(pages, lines=3), "On ", "The Oldest") == [[3], [3]]
