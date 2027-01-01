"""The grid of the authors of a paper is written author by author, not as a table (docs/decisions/pdf-borderless.md)."""

from io import BytesIO
from types import SimpleNamespace

import pytest

from opendockit import convert
from opendockit.extractors._pdf_author_grid import (
    _author_rows,
    _centres,
    _Free,
    _leaves_lines_of_authors,
    _lines_alike,
    _lists_the_authors,
    _names_of_the_run,
    _names_under,
    _rows_under,
    _take_author_grids,
)
from opendockit.extractors._pdf_model import _Line, _Table
from opendockit.extractors._pdf_paragraphs import _authors_text, _end_of_the_authors_over, _position_in_column
from tests.test_pdf_images import _image


_BODY = ("We study how the rows of a table are read from a page, and show that the rules of its",
         "grid say more than the places of its words. The method is tried on four thousand pages",
         "of reports and papers, and the errors that are left are counted by their kind and cause.",
         "A second experiment repeats the count on pages that were written by other programs.")
_TITLE = "Reading the rows of a table from its rules"
_MARY = ("Mary Smith", "Institute of Documents", "mary.smith@example.org")
_JOHN = ("John Doe", "Paper Laboratory", "john.doe@example.org")
_JANE = ("Jane Roe", "University of Pages", "jane.roe@example.org")
_LI = ("Li Wei", "School of Tables", "li.wei@example.org")
_ANA = ("Ana Lima", "College of Rows", "ana.lima@example.org")
_TABLE = "| Mary Smith | John Doe | Jane Roe |"


def _paper(*rows: tuple[tuple[str, ...], ...], title: tuple[str, float] | None = (_TITLE, 17.0), opener: str | None = "ABSTRACT",
           beside: str = "", left: bool = False, name_size: float = 12.0, link: str = "", row_gap: float = 10.0,
           moved: tuple[str, float] = ("", 0.0), under: tuple[str, ...] = (), line_size: float = 10.0) -> str:
    """The first page of a paper as it is converted: the title, rows of authors (each author her lines, the name first and
    in `name_size`, the others in `line_size`), the authors of a row set about centres that share the width of the page
    evenly, or from a left edge each with `left`, `row_gap` points between two rows; the line `moved[0]` stands `moved[1]`
    points to the right of its centre. Right under the last row come the lines `under`, about the middle of the page; then
    the opener of the abstract (with `beside` in the next column, at its height) and two paragraphs."""
    from reportlab.pdfgen import canvas

    buffer = BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=(595, 842))
    top = 770.0
    if title:
        pdf.setFont("Helvetica-Bold", title[1])
        pdf.drawCentredString(297, top, title[0])
        top -= 34
    for authors in rows:
        for column, author in enumerate(authors):
            centre, at = 595 * (2 * column + 1) / (2 * len(authors)), top
            for place, line in enumerate(author):
                pdf.setFont("Helvetica", name_size if not place else line_size)
                if left:
                    pdf.drawString(centre - 70, at, line)
                else:
                    pdf.drawCentredString(centre + (moved[1] if line == moved[0] else 0.0), at, line)
                if link and not place:
                    width = pdf.stringWidth(line, "Helvetica", name_size)
                    pdf.linkURL(link, (centre - width / 2, at - 2, centre + width / 2, at + 10))
                at -= 12
        top -= 12 * max(len(author) for author in authors) + row_gap
    pdf.setFont("Helvetica", 10.0)
    for place, line in enumerate(under):
        pdf.drawCentredString(297, top + row_gap - 12 * place, line)
    top -= 6 + 12 * len(under)
    if opener is not None:
        pdf.setFont("Helvetica-Bold", 10)
        pdf.drawString(54, top, opener)
        if beside:
            pdf.drawString(320, top, beside)
        top -= 16
    for _ in range(2):
        pdf.setFont("Helvetica", 10)
        for line in _BODY:
            pdf.drawString(54, top, line)
            top -= 13
        top -= 10
    pdf.save()
    return convert(buffer.getvalue(), "a.pdf").text


def _blocks(*authors: tuple[str, ...]) -> str:
    return "".join("\n".join(author) + "\n\n" for author in authors)


class TestTheGridOfAuthors:
    def test_each_author_is_a_block_of_her_lines(self):
        text = _paper((_MARY, _JOHN, _JANE))

        assert f"# {_TITLE}\n\n{_blocks(_MARY, _JOHN, _JANE)}## ABSTRACT" in text
        assert "|" not in text

    def test_the_rows_of_authors_are_read_from_the_top(self):
        text = _paper((_MARY, _JOHN, _JANE), (_LI, _ANA, ("Omar Haddad", "School of Tables", "omar.haddad@example.org")))

        assert _blocks(_MARY, _JOHN, _JANE, _LI, _ANA) + "Omar Haddad\n" in text
        assert "|" not in text

    def test_an_author_with_a_line_more_keeps_her_last_line(self):
        """The address of the first is broken over two lines. As a table, her institute stood in the row of the addresses
        of the others, and her last line, alone at its height, came after all the authors."""
        mary = ("Mary Smith", "mary.smith@documents-", "institute.example.org", "Institute of Documents")
        john = ("John Doe", "john.doe@example.org", "Paper Laboratory")
        jane = ("Jane Roe", "jane.roe@example.org", "University of Pages")

        assert f"# {_TITLE}\n\n{_blocks(mary, john, jane)}## ABSTRACT" in _paper((mary, john, jane))

    def test_the_authors_left_over_stand_under_the_row_about_centres_of_their_own(self):
        """Three authors in a row and the two that are left under them, between their columns: they were read as the heads
        of the two columns of the page, the fifth author after everything the first column holds."""
        text = _paper((_MARY, _JOHN, _JANE), (_LI, _ANA))

        assert f"# {_TITLE}\n\n{_blocks(_MARY, _JOHN, _JANE, _LI, _ANA)}## ABSTRACT" in text
        assert "|" not in text

    def test_one_author_left_over(self):
        text = _paper((_MARY, _JOHN, _JANE), (_LI,))

        assert f"# {_TITLE}\n\n{_blocks(_MARY, _JOHN, _JANE, _LI)}## ABSTRACT" in text

    def test_three_rows_of_authors(self):
        omar = ("Omar Haddad", "School of Tables", "omar.haddad@example.org")
        text = _paper((_MARY, _JOHN, _JANE), (_LI, _ANA), (omar,))

        assert f"# {_TITLE}\n\n{_blocks(_MARY, _JOHN, _JANE, _LI, _ANA, omar)}## ABSTRACT" in text

    def test_authors_left_over_without_an_address(self):
        text = _paper((_MARY, _JOHN, _JANE), (_LI[:2], _ANA[:2]))

        assert f"# {_TITLE}\n\n{_blocks(_MARY, _JOHN, _JANE, _LI[:2], _ANA[:2])}## ABSTRACT" in text

    def test_the_heads_of_the_columns_under_the_grid_are_no_row_of_it(self):
        """'ABSTRACT' beside the head of the next column stood in the last row of the table."""
        text = _paper((_MARY, _JOHN, _JANE), beside="ACM Reference Format:")

        assert f"# {_TITLE}\n\n{_blocks(_MARY, _JOHN, _JANE)}" in text
        assert "|" not in text
        assert text.index("jane.roe@example.org") < text.index("ABSTRACT") < text.index("ACM Reference Format:")

    def test_names_as_large_as_their_lines(self):
        assert f"# {_TITLE}\n\n{_blocks(_MARY, _JOHN, _JANE)}## ABSTRACT" in _paper((_MARY, _JOHN, _JANE), name_size=10.0)

    def test_the_link_of_a_name_is_kept(self):
        text = _paper((_MARY, _JOHN, _JANE), link="https://example.org/mary")

        assert "[Mary Smith](https://example.org/mary)\nInstitute of Documents\nmary.smith@example.org\n\n" in text

    def test_a_line_that_holds_a_break_is_kept(self):
        """The lines of an author were cut from the cells of the table at '<br>': the letters of one written in a line were lost."""
        text = _paper((("Mary Smith", "Institute <br> of Documents", "mary.smith@example.org"), _JOHN, _JANE))

        assert "Mary Smith\nInstitute <br> of Documents\nmary.smith@example.org\n\n" in text

    def test_an_institute_as_large_as_the_names_begins_no_author(self):
        """Name and institute in one size, the place and the address smaller: the institute reads as names too."""
        placed = tuple((name, institute, "City of Paper", mail) for name, institute, mail in (_MARY, _JOHN, _JANE))
        text = _paper(tuple((name, mail, institute, "City of Paper") for name, institute, _, mail in placed), line_size=12.0)

        assert "Mary Smith\nmary.smith@example.org\nInstitute of Documents\nCity of Paper\n\nJohn Doe\n" in text

    def test_a_line_that_begins_with_a_mark_of_a_block_is_text(self):
        text = _paper((("Mary Smith", "# 12 High Street", "mary.smith@example.org"), ("John Doe", "# 14 High Street", "john.doe@example.org"), _JANE))

        assert "Mary Smith\n\\# 12 High Street\nmary.smith@example.org\n\n" in text


_PLACED = tuple((name, institute, "City of Paper", "Land of Ink") for name, institute, _ in (_MARY, _JOHN, _JANE))


class TestTheSignOfAuthors:
    """An address of mail in two columns, or names larger than their lines over an abstract."""

    def test_names_no_larger_than_their_lines_without_an_address(self):
        assert _TABLE in _paper(_PLACED, name_size=10.0)

    def test_authors_without_an_address_over_an_abstract(self):
        assert f"# {_TITLE}\n\n{_blocks(*_PLACED)}## ABSTRACT" in _paper(_PLACED)

    @pytest.mark.parametrize("opener", [None, "Contact"])
    def test_authors_with_addresses_and_no_abstract(self, opener):
        text = _paper((_MARY, _JOHN, _JANE), opener=opener)

        assert f"# {_TITLE}\n\n{_blocks(_MARY, _JOHN, _JANE)}" in text
        assert "|" not in text

    @pytest.mark.parametrize("opener", [None, "Contact"])
    def test_neither(self, opener):
        assert _TABLE in _paper(_PLACED, opener=opener)

    def test_an_address_in_one_column_and_no_abstract(self):
        assert _TABLE in _paper((_MARY, (*_JOHN[:2], "City of Paper"), (*_JANE[:2], "City of Paper")), opener=None)


class TestAuthorsListedAcross:
    """Authors written one after the other, a comma after each, in lines that begin at the same places by chance."""

    _FIRST = ((86, "Jane Landmark,", "1"), (177, "Martin Cruiser,", "2"), (270, "Paul C. M. Urwin,", "1"), (379, "Gerald Huls,", "2,3"))
    _SECOND = ((86, "Esther van Rossum,", "1"), (190, "Irma Jordan,", "1"), (268, "and Hans J. P. M. Keller", "1"))

    def _convert(self, *, comma: str = ",") -> str:
        """Two lines of names over a paragraph, each name with its mark 8 points over its line, drawn from the last to the first."""
        from reportlab.pdfgen import canvas

        buffer = BytesIO()
        pdf = canvas.Canvas(buffer, pagesize=(600, 842))
        pdf.setFont("Times-Bold", 18)
        pdf.drawString(50, 640, _TITLE)
        placed = [(x, 580 - 14 * row, name.replace(",", comma), mark) for row, line in enumerate((self._FIRST, self._SECOND))
                  for x, name, mark in line]
        for x, y, name, mark in reversed(placed):
            pdf.setFont("Times-Roman", 12)
            pdf.drawString(x, y, name)
            end = x + pdf.stringWidth(name, "Times-Roman", 12)
            pdf.setFont("Times-Roman", 8)
            pdf.drawString(end + 1, y + 8, mark)
        pdf.setFont("Times-Roman", 9)
        for row, line in enumerate(_BODY):
            pdf.drawString(86, 540 - 11 * row, line)
        pdf.save()
        return convert(buffer.getvalue(), "a.pdf").text

    def test_they_are_no_table(self):
        text = self._convert()

        assert "| --- |" not in text
        assert all(name.rstrip(",") in text for _, name, _ in (*self._FIRST, *self._SECOND))

    def test_names_without_commas_stay_a_table(self):
        assert "| --- |" in self._convert(comma="")

    def test_what_is_asked_of_the_pieces(self):
        names = (("Mary Smith,", 100, 60, 12), ("John Doe,", 250, 60, 12)), (("Jane Roe", 100, 60, 12),)
        marks = (("1", 140, 4, 8), ("2,3", 290, 9, 8))

        assert _lists_the_authors(_run(marks, *names))
        assert not _lists_the_authors(_run(marks, names[0]))  # two names are too few
        assert not _lists_the_authors(_run(marks, *names, (("Total of the year 2024,", 100, 60, 12),)))
        assert not _lists_the_authors(_run(marks))
        assert not _lists_the_authors(_run((("1998", 180, 20, 12),), *names))  # the values of a table


class TestTablesThatStay:
    """Each lacks one thing the grid of authors has and is written as the table it was."""

    def test_no_line_over_it(self):
        assert _TABLE in _paper((_MARY, _JOHN, _JANE), title=None)

    def test_a_line_over_it_that_is_not_larger_by_two_points(self):
        assert _TABLE in _paper((_MARY, _JOHN, _JANE), title=(_TITLE, 13.9))
        assert "|" not in _paper((_MARY, _JOHN, _JANE), title=(_TITLE, 14.0))

    def test_columns_set_from_their_left_edges(self):
        assert _TABLE in _paper((_MARY, _JOHN, _JANE), left=True)


class TestLinesUnderTheGridThatStay:
    def test_a_line_of_an_author_off_the_centre_of_her_name_leaves_the_table(self):
        """The address of the third author of a paper stood six points off the centre of her name: the grid ended over the
        row of the addresses, and the addresses of two authors were written on one line under the names of the next row."""
        assert _TABLE in _paper((_MARY, _JOHN, _JANE), moved=("jane.roe@example.org", 8.0))
        assert "|" not in _paper((_MARY, _JOHN, _JANE), moved=("jane.roe@example.org", 3.0))

    def test_the_affiliations_of_all_authors_under_them_are_none_of_the_middle_one(self):
        wide = "College of Rows and Tables, University of Pages and Documents, City of Paper"

        assert f"{_blocks(_MARY, _JOHN, _JANE)}{wide}\n\n## ABSTRACT" in _paper((_MARY, _JOHN, _JANE), under=(wide,))

    def test_a_note_under_the_authors_is_none_of_the_middle_one(self):
        text = _paper((_MARY, _JOHN, _JANE), under=("* Equal contribution",))

        assert f"{_blocks(_MARY, _JOHN, _JANE)}* Equal contribution\n\n## ABSTRACT" in text

    def test_a_row_of_names_too_far_under_it(self):
        """A row of authors begins within one and a half sizes of its names under the row over it."""
        near = _paper((_MARY, _JOHN, _JANE), (_LI, _ANA), row_gap=16.0)
        far = _paper((_MARY, _JOHN, _JANE), (_LI, _ANA), row_gap=30.0)

        assert _blocks(_JANE, _LI, _ANA) in near
        assert _blocks(_MARY, _JOHN, _JANE) in far and _blocks(_JANE, _LI) not in far

    def test_a_line_under_it_that_is_no_name(self):
        text = _paper((_MARY, _JOHN, _JANE), (("Accepted in the spring", "of the year after"),))

        assert _blocks(_MARY, _JOHN, _JANE) in text
        assert "Accepted in the spring\nof the year after" not in text


def _line(text: str, centre: float, width: float, size: float, top: float, **more: object) -> _Line:
    return _Line(top=top, bottom=top + size, x0=centre - width / 2, x1=centre + width / 2, text=text, size=size, **more)


def _run(*rows: tuple[tuple[str, float, float, float], ...]) -> list[list[_Line]]:
    """Rows of pieces, each (text, centre, width, size), 12 points apart from a top of 100."""
    return [[_line(text, centre, width, size, 100.0 + 12 * index) for text, centre, width, size in row] for index, row in enumerate(rows)]


def _page(run: list[list[_Line]], *more: _Line, title: float = 17.0, opener: str = "Contents", foot: float = 300.0) -> SimpleNamespace:
    """A page of a line of the size `title` over the run, the pieces of the run, `more` lines, and the line `opener` at
    `foot`."""
    lines = [_Line(top=60.0, bottom=77.0, x0=100.0, x1=500.0, text=_TITLE, size=title), *[piece for row in run for piece in row], *more,
             _Line(top=foot, bottom=foot + 10.0, x0=54.0, x1=120.0, text=opener, size=10.0)]
    return SimpleNamespace(lines=lines, tables=[])


_NAMES = (("Mary Smith", 110.0, 60.0, 12.0), ("John Doe", 297.0, 50.0, 12.0), ("Jane Roe", 484.0, 50.0, 12.0))
_MAILS = (("mary.smith@example.org", 110.0, 110.0, 10.0), ("john.doe@example.org", 297.0, 100.0, 10.0), ("jane.roe@example.org", 484.0, 100.0, 10.0))
_PLACES = (("City of Paper", 110.0, 80.0, 10.0), ("City of Rows", 297.0, 70.0, 10.0), ("City of Ink", 484.0, 56.0, 10.0))
_FIRST = ((0, 0), (0, 1), (0, 2))
_AUTHORS = (("Mary Smith", "mary.smith@example.org"), ("John Doe", "john.doe@example.org"), ("Jane Roe", "jane.roe@example.org"))


class TestTheRowsOfAGrid:
    def test_the_grid_and_where_its_authors_begin(self):
        second = (("Li Wei", 110.0, 40.0, 12.0), ("Ana Lima", 297.0, 50.0, 12.0))
        run = _run(_NAMES, _MAILS, second, (("li.wei@example.org", 110.0, 90.0, 10.0), ("ana.lima@example.org", 297.0, 100.0, 10.0)))

        assert _author_rows(_page(run), run) == (4, (*_FIRST, (2, 0), (2, 1)))

    def test_two_rows_of_authors_with_names_as_large_as_their_lines_stay_a_table(self):
        """Nothing says where the second author of a column begins: each column was one block, the authors in the order
        first, fourth, second, fifth."""
        names = tuple((text, centre, width, 10.0) for text, centre, width, _ in _NAMES)
        run = _run(names, _MAILS, names, _MAILS)

        assert _author_rows(_page(run), run) == (0, ())
        assert _author_rows(_page(run[:2]), run[:2]) == (2, _FIRST)

    @pytest.mark.parametrize(("size", "begins"), [(11.7, True), (11.6, False)])
    def test_an_author_begins_at_a_piece_of_the_size_of_the_names(self, size, begins):
        run = _run(_NAMES, _MAILS, (("Li Wei", 110.0, 40.0, size),), (("School of Tables", 110.0, 90.0, 10.0),))

        assert _author_rows(_page(run), run) == (4, (*_FIRST, (2, 0)) if begins else _FIRST)

    @pytest.mark.parametrize(("size", "begins"), [(11.6, True), (11.7, False)])
    def test_an_author_begins_under_a_smaller_line_of_her_column(self, size, begins):
        """A name under a line as large as the names goes on with it: a name of two lines, or the institute under it."""
        over = tuple(("Institute of Documents", centre, 100.0, size) for _, centre, _, _ in _NAMES)
        run = _run(_NAMES, _MAILS, over, (("Li Wei", 110.0, 40.0, 12.0),))

        assert _author_rows(_page(run), run) == (4, (*_FIRST, (3, 0)) if begins else _FIRST)

    def test_a_name_under_a_name_begins_no_author(self):
        run = _run(_NAMES, (("Fuentes Smith", 110.0, 80.0, 12.0),), _MAILS)

        assert _author_rows(_page(run), run) == (3, _FIRST)

    def test_the_line_over_a_name_is_the_last_of_her_column(self):
        """No line of the third column stands in the row over the name; the last one over it is smaller. Under the second
        author of the first column a name goes on with her."""
        run = _run(_NAMES, _MAILS, (("Second Floor", 110.0, 60.0, 10.0),), (("Li Wei", 110.0, 40.0, 12.0), ("Ana Lima", 484.0, 50.0, 12.0)),
                   (("Wei Chen", 110.0, 50.0, 12.0),))

        assert _author_rows(_page(run), run) == (5, (*_FIRST, (3, 0), (3, 2)))

    def test_an_author_has_one_line_with_an_address(self):
        """A column of addresses, one to a row, is a list of people."""
        run = _run(_NAMES, _MAILS, (("mary@example.com", 110.0, 80.0, 10.0),))
        other = _run(_NAMES, _MAILS, (("City of Paper", 110.0, 80.0, 10.0),))

        assert _author_rows(_page(run), run) == (0, ())
        assert _author_rows(_page(other), other) == (3, _FIRST)

    def test_each_author_of_a_column_has_her_address(self):
        second = (("Li Wei", 110.0, 40.0, 12.0), ("School of Tables", 297.0, 80.0, 10.0))
        run = _run(_NAMES, _MAILS, second, (("li.wei@example.org", 110.0, 90.0, 10.0),), (("wei@example.com", 110.0, 80.0, 10.0),))

        assert _author_rows(_page(run[:4]), run[:4]) == (4, (*_FIRST, (2, 0)))
        assert _author_rows(_page(run), run) == (0, ())

    def test_an_address_set_as_large_as_the_names_begins_no_author(self):
        """The addresses of mail of a paper were set in a typewriter face of the size of the names, under the lines of the
        affiliations: each was written after the authors as a block of its own."""
        inst = tuple(("Institute of Documents", centre, 100.0, 10.0) for _, centre, _, _ in _NAMES)
        mails = tuple((text, centre, width, 12.0) for text, centre, width, _ in _MAILS)
        run = _run(_NAMES, inst, mails)

        assert _author_rows(_page(run), run) == (3, _FIRST)

    def test_an_author_begins_beside_a_line_of_her_neighbour(self):
        """The second author of a column begins at the height of the last line of the column beside hers."""
        second = (("Li Wei", 110.0, 40.0, 12.0), ("Second Floor", 297.0, 60.0, 10.0))
        run = _run(_NAMES, _MAILS, second, (("li.wei@example.org", 110.0, 90.0, 10.0),))

        assert _author_rows(_page(run), run) == (4, (*_FIRST, (2, 0)))

    @pytest.mark.parametrize(("centre", "kept"), [(114.0, 3), (114.1, 2), (106.0, 3), (105.9, 2)])
    def test_the_grid_ends_before_a_row_that_is_not_about_the_centres(self, centre, kept):
        run = _run(_NAMES, _MAILS, (("Institute of Documents", centre, 100.0, 10.0),))

        assert _author_rows(_page(run), run)[0] == kept

    def test_an_affiliation_that_reads_as_names_begins_no_author(self):
        run = _run(_NAMES, (("Paper Laboratory", 110.0, 80.0, 10.0), *_MAILS[1:]), _MAILS[:1])

        assert _author_rows(_page(run), run) == (3, _FIRST)

    def test_two_names_in_one_cell_begin_one_author(self):
        """A name broken over two lines of its cell, which a run holds as one row."""
        run = _run(_NAMES, _MAILS)
        run.append([_line("Li Wei", 110.0, 40.0, 12.0, 124.0), _line("Wei Lin", 110.0, 44.0, 12.0, 136.0)])

        assert _author_rows(_page(run), run) == (3, (*_FIRST, (2, 0)))

    def test_the_authors_of_a_row_are_listed_from_the_left(self):
        run = _run(_NAMES, _MAILS, (("Ana Lima", 297.0, 50.0, 12.0), ("Li Wei", 110.0, 40.0, 12.0)))

        assert _author_rows(_page(run), run) == (3, (*_FIRST, (2, 0), (2, 1)))

    def test_the_rows_under_one_that_is_off_the_centres_are_none_of_the_grid(self):
        """A name of the size of the names in the row that is off begins no author either."""
        run = _run(_NAMES, _MAILS, (("Li Wei", 200.0, 40.0, 12.0),), (("Institute of Documents", 110.0, 100.0, 10.0),))

        assert _author_rows(_page(run), run) == (2, _FIRST)

    def test_lines_smaller_by_less_than_the_slack_are_as_large_as_the_names(self):
        mails = tuple((text, centre, width, 11.8) for text, centre, width, _ in _MAILS)
        run = _run(_NAMES, mails, (("Li Wei", 110.0, 40.0, 12.0),))

        assert _author_rows(_page(run), run) == (3, _FIRST)

    def test_one_row_about_the_centres_is_no_grid(self):
        run = _run(_NAMES, (("mary.smith@example.org", 120.0, 110.0, 10.0), *_MAILS[1:]))

        assert _author_rows(_page(run), run) == (0, ())

    @pytest.mark.parametrize(("widths", "kept"), [((72.1, 62.1, 50.0), 2), ((72.0, 62.1, 50.0), 0), ((72.1, 62.0, 50.0), 0)])
    def test_lines_about_a_centre_begin_at_different_places_in_two_columns(self, widths, kept):
        """The widths of the lines under names 60, 50 and 50 points wide: half the difference is the way between their left
        edges."""
        mails = tuple((text, centre, width, 10.0) for (text, centre, _, _), width in zip(_MAILS, widths, strict=True))
        run = _run(_NAMES, mails)

        assert _author_rows(_page(run), run)[0] == kept

    def test_lines_that_begin_where_the_names_do_are_set_from_the_left(self):
        """Lines 7.8 points wider than the names over them and begun at their left edge are 3.9 points off their centres:
        their right edges are apart, their left edges are not."""
        mails = tuple((text, centre + 3.9, width + 7.8, 10.0) for text, centre, width, _ in _NAMES[:2])
        run = _run(_NAMES, (*mails, _MAILS[2]))

        assert [piece.x0 for piece in run[1][:2]] == [piece.x0 for piece in run[0][:2]]
        assert _author_rows(_page(run, opener="Abstract"), run) == (0, ())

    def test_the_addresses_of_two_authors_of_one_column_are_in_one_column(self):
        row = (("mary.smith@example.org", 110.0, 110.0, 10.0), ("Paper Laboratory", 297.0, 100.0, 10.0), ("University of Pages", 484.0, 100.0, 10.0))
        run = _run(_NAMES, row, (("Li Wei", 110.0, 40.0, 12.0),), (("li.wei@example.org", 110.0, 90.0, 10.0),))

        assert _author_rows(_page(run), run) == (0, ())
        assert _author_rows(_page(run, opener="Abstract"), run) == (4, (*_FIRST, (2, 0)))

    def test_a_line_of_the_grid_opens_no_abstract(self):
        run = _run(_NAMES, (_PLACES[0], ("Abstract", 297.0, 70.0, 10.0), _PLACES[2]))

        assert _author_rows(_page(run), run) == (0, ())
        assert _author_rows(_page(run, opener="Abstract"), run) == (2, _FIRST)

    def test_a_line_that_ends_with_the_word_opens_no_abstract(self):
        run = _run(_NAMES, _PLACES)

        assert _author_rows(_page(run, opener="The extended abstract:"), run) == (0, ())

    @pytest.mark.parametrize(("mails", "kept"), [(2, 2), (1, 0)])
    def test_an_address_stands_in_two_columns(self, mails, kept):
        row = tuple((text if place < mails else "Institute of Documents", centre, width, 10.0) for place, (text, centre, width, _) in enumerate(_MAILS))
        run = _run(_NAMES, row)

        assert _author_rows(_page(run), run)[0] == kept
        assert _author_rows(_page(run, opener="Abstract"), run)[0] == 2

    def test_two_addresses_in_one_column_are_one(self):
        row = (("mary.smith@example.org", 110.0, 110.0, 10.0), ("Paper Laboratory", 297.0, 100.0, 10.0), ("University of Pages", 484.0, 100.0, 10.0))
        run = _run(_NAMES, row, (("mary@example.com", 110.0, 80.0, 10.0),))

        assert _author_rows(_page(run), run) == (0, ())

    def test_neither_an_address_nor_an_abstract(self):
        run = _run(_NAMES, _PLACES)

        assert _author_rows(_page(run), run) == (0, ())
        assert _author_rows(_page(run, opener="Abstract"), run) == (2, _FIRST)

    @pytest.mark.parametrize(("sizes", "kept"), [
        ((10.0, 10.0, 10.0), 2), ((12.0, 10.0, 10.0), 2), ((12.0, 12.0, 10.0), 0), ((12.0, 12.0, 12.0), 0), ((12.0, 11.7, 10.0), 0),
    ])
    def test_over_an_abstract_most_lines_under_the_names_are_smaller(self, sizes, kept):
        """Of the lines that begin no author. One smaller cell in a table set in one size is no sign of names set larger;
        the second line of a name of two lines is as large as the first."""
        places = tuple((text, centre, width, size) for (text, centre, width, _), size in zip(_PLACES, sizes, strict=True))
        run = _run(_NAMES, places)

        assert _author_rows(_page(run, opener="Abstract"), run)[0] == kept

    def test_a_piece_joined_from_lines_is_a_cell_of_a_table(self):
        """A cell whose text goes on in a second line: the labels of a picture, each over its question."""
        run = _run(_NAMES, _MAILS)
        parts = (_line("john.doe@", 297.0, 50.0, 10.0, 112.0), _line("example.org", 297.0, 60.0, 10.0, 124.0))
        wrapped = _run(_NAMES, _MAILS)
        wrapped[1][1] = _Line(top=112.0, bottom=134.0, x0=267.0, x1=327.0, text="john.doe@<br>example.org", size=10.0, joined=parts)

        assert _author_rows(_page(run), run) == (2, _FIRST)
        assert _author_rows(_page(wrapped), wrapped) == (0, ())

    def test_half_of_the_lines_smaller_is_not_most_of_them(self):
        large = tuple((text, centre, width, 12.0) for text, centre, width, _ in _PLACES)
        cities = (("Berlin", 110.0, 40.0, 10.0), ("Paris", 297.0, 36.0, 10.0), ("Rome", 484.0, 30.0, 10.0))
        run, more = _run(_NAMES, large, cities), _run(_NAMES, large, cities, _PLACES)

        assert _author_rows(_page(run, opener="Abstract"), run) == (0, ())
        assert _author_rows(_page(more, opener="Abstract"), more) == (4, _FIRST)

    def test_a_name_under_a_smaller_line_is_none_of_the_lines_counted(self):
        run = _run(_NAMES, _PLACES, (("Li Wei", 110.0, 40.0, 12.0),), (("School of Tables", 110.0, 90.0, 10.0),))
        mailed = _run(_NAMES, _MAILS, tuple((text, centre, width, 12.0) for text, centre, width, _ in _PLACES))

        assert _author_rows(_page(run, opener="Abstract"), run) == (4, (*_FIRST, (2, 0)))
        assert _author_rows(_page(mailed, opener="Abstract"), mailed) == (3, _FIRST)

    @pytest.mark.parametrize(("size", "kept"), [(11.6, 2), (11.7, 0), (12.0, 0)])
    def test_over_an_abstract_the_names_are_larger_than_their_lines(self, size, kept):
        """The heads of a table read as names as well ('Speaker Name', 'Home Institution'), in the size of its rows."""
        places = tuple((text, centre, width, size) for text, centre, width, _ in _PLACES)
        mails = tuple((text, centre, width, size) for text, centre, width, _ in _MAILS)
        run, mailed = _run(_NAMES, places), _run(_NAMES, mails)

        assert _author_rows(_page(run, opener="Abstract"), run)[0] == kept
        assert _author_rows(_page(mailed, opener="Abstract"), mailed)[0] == 2

    @pytest.mark.parametrize(("title", "kept"), [(14.0, 2), (13.9, 0)])
    def test_the_title_is_larger_than_the_names_by_two_points(self, title, kept):
        run = _run(_NAMES, _MAILS)

        assert _author_rows(_page(run, title=title), run)[0] == kept

    @pytest.mark.parametrize(("bottom", "kept"), [(101.0, 2), (101.1, 0)])
    def test_the_title_stands_over_the_grid(self, bottom, kept):
        run = _run(_NAMES, _MAILS)
        page = _page(run)
        page.lines[0] = _Line(top=bottom - 17.0, bottom=bottom, x0=100.0, x1=500.0, text=_TITLE, size=17.0)

        assert _author_rows(page, run)[0] == kept

    @pytest.mark.parametrize(("opener", "kept"), [("Abstract", 2), ("ABSTRACT", 2), ("   Abstract", 2), ("Abstract\u2014We study tables.", 2),
                                                  ("Contents", 0), ("Abstracts of the papers", 0)])
    def test_a_line_under_the_grid_opens_an_abstract(self, opener, kept):
        run = _run(_NAMES, _PLACES)

        assert _author_rows(_page(run, opener=opener), run)[0] == kept

    @pytest.mark.parametrize(("top", "kept"), [(121.0, 2), (120.9, 0)])
    def test_the_opener_stands_under_the_grid(self, top, kept):
        """The grid ends at 122."""
        run = _run(_NAMES, _PLACES)
        page = _page(run)
        page.lines[-1] = _Line(top=top, bottom=top + 10.0, x0=54.0, x1=120.0, text="Abstract", size=10.0)

        assert _author_rows(page, run)[0] == kept

    def test_the_opener_among_the_rows_that_are_cut(self):
        """'ABSTRACT' beside 'ACM Reference Format:', one line of the page with a gap in it, was a row of the run."""
        run = _run(_NAMES, _PLACES, (("ABSTRACT", 80.0, 52.0, 10.0), ("ACM Reference Format:", 370.0, 100.0, 10.0)))
        page = _page(run[:2], opener="ABSTRACT ACM Reference Format:")

        assert _author_rows(page, run) == (2, _FIRST)

    @pytest.mark.parametrize(("names", "kept"), [(("Mary Smith", "John Doe", "Jane Roe"), 2), (("MARY SMITH", "JOHN DOE", "JANE ROE"), 2),
                                                 (("Mary Smith^1", "John Doe*", "Jane Roe"), 2),
                                                 (("Mary Smith", "John Doe", "Site of the west"), 0), (("Mary Smith", "John Doe", "42"), 0)])
    def test_every_piece_of_the_first_row_reads_as_names(self, names, kept):
        first = tuple((name, centre, width, 12.0) for name, (_, centre, width, _) in zip(names, _NAMES, strict=True))
        run = _run(first, _MAILS)

        assert _author_rows(_page(run), run)[0] == kept

    def test_one_column_is_no_grid(self):
        run = _run(_NAMES[:1], _MAILS[:1])

        assert _author_rows(_page(run), run) == (0, ())

    def test_a_piece_longer_than_names_are_is_not_read(self):
        long = " and ".join(["Mary Smith"] * 70)
        assert len(long) == 1045
        run = _run((_NAMES[0], _NAMES[1], (long, 484.0, 50.0, 12.0)), _MAILS)
        short = _run((_NAMES[0], _NAMES[1], (long[:995], 484.0, 50.0, 12.0)), _MAILS)

        assert _author_rows(_page(run), run) == (0, ())
        assert _author_rows(_page(short), short) == (2, _FIRST)

    def test_the_columns_are_counted_from_the_left(self):
        """The pieces of a row as a run may hold them, not from the left."""
        run = _run((_NAMES[2], _NAMES[0], _NAMES[1]), _MAILS)

        assert _author_rows(_page(run), run) == (2, _FIRST)
        assert _centres(run[0]) == [110.0, 297.0, 484.0]

    def test_a_place_that_is_no_number_raises_nothing(self):
        nan = float("nan")
        run = _run(_NAMES, _MAILS)
        run[1][1] = _Line(top=nan, bottom=nan, x0=nan, x1=nan, text="john.doe@example.org", size=nan)
        page = _page(run)

        assert _author_rows(page, run) == (0, ())
        run[0][1] = _Line(top=nan, bottom=nan, x0=nan, x1=nan, text="John Doe", size=nan)
        assert _take_author_grids(page, [run], set()) == [run]

    def test_two_names_about_one_centre_are_no_grid(self):
        """Each was in the column of the first, the column of the second held no line, and measuring it raised ValueError:
        the whole document was reported corrupted."""
        names = (("Mary Smith", 110.0, 60.0, 12.0), ("John Doe", 113.0, 50.0, 12.0), ("Jane Roe", 484.0, 50.0, 12.0))
        run = _run(names, _MAILS)

        assert _author_rows(_page(run), run) == (0, ())
        assert _centres(run[0]) == []
        assert _centres(_run(_NAMES)[0]) == [110.0, 297.0, 484.0]

    @pytest.mark.parametrize(("centre", "found"), [(114.1, True), (114.0, False)])
    def test_names_are_apart_by_more_than_the_slack_of_a_centre(self, centre, found):
        assert bool(_centres([_line("Mary Smith", 110.0, 60.0, 12.0, 100.0), _line("John Doe", centre, 50.0, 12.0, 100.0)])) == found


class TestTheLinesUnderAGrid:
    """The grid of `_NAMES` over `_MAILS` ends at 122; a line of 10 points right under it begins within 5 points of that."""

    @staticmethod
    def _under(*lines: _Line, names: float | None = 12.0, last: tuple = _MAILS) -> list[list[str]]:
        run = _run(_NAMES, last)
        return [[line.text for line in row] for row in _rows_under(_Free(list(lines), set()), run[-1], [110.0, 297.0, 484.0], names)]

    @pytest.mark.parametrize(("top", "taken"), [(124.0, True), (127.0, True), (127.1, False), (117.0, True), (116.9, False)])
    def test_a_line_right_under_the_last_row(self, top, taken):
        """Within half its own size, whatever the largest line of the page."""
        large = _line("A title far under it", 297.0, 200.0, 20.0, 500.0)

        assert self._under(_line("City of Paper", 110.0, 70.0, 10.0, top)) == ([["City of Paper"]] if taken else [])
        assert self._under(_line("City of Paper", 110.0, 70.0, 10.0, top), large) == ([["City of Paper"]] if taken else [])

    def test_a_row_begins_under_the_lowest_line_of_the_row_over_it(self):
        last = [_line("Paper Laboratory", 110.0, 90.0, 10.0, 112.0), _line("City of Rows", 297.0, 80.0, 10.0, 120.0)]
        free = _Free([_line("City of Paper", 110.0, 70.0, 10.0, 131.0)], set())

        assert len(_rows_under(free, last, [110.0, 297.0, 484.0], 12.0)) == 1

    @pytest.mark.parametrize(("widths", "taken"), [
        ((80, 100, 100, 100, 60), 5), ((80, 100, 100, 100, 100, 60), 1), ((100, 100, 100, 100), 0), ((100,) * 30, 0),
        ((100, 100, 100, 97.8, 100, 100, 100), 7), ((100, 100, 100, 99.0), 0), ((60, 100, 100, 100, 100, 100, 100), 1),
    ])
    def test_lines_of_one_width_are_a_paragraph(self, widths, taken):
        """The rows end before four lines one under another that begin at one place and end at one place."""
        lines = [_line("of the rows of a table", 110.0, width, 10.0, 124.0 + 12 * place) for place, width in enumerate(widths)]
        free = _Free(lines, {17})
        run = _run(_NAMES, _MAILS)

        assert _rows_under(free, run[-1], [110.0, 297.0, 484.0], 12.0) == [[line] for line in lines[:taken]]
        assert free.used == {17, *map(id, lines[:taken])}

    def test_a_paragraph_under_one_author_ends_the_lines_of_all(self):
        """Counted for each author: beside the lines of the others, and not across them."""
        left = [_line("of the rows of a table", 110.0, 100.0, 10.0, 124.0 + 12 * place) for place in range(5)]
        right = [_line("School of Tables", 484.0, 60.0 + 10 * place, 10.0, 124.0 + 12 * place) for place in range(5)]
        mixed = [_line("of the rows", (110.0, 297.0)[place % 2], 100.0, 10.0, 124.0 + 12 * place) for place in range(2)]
        run = _run(_NAMES, _MAILS)

        assert _rows_under(_Free([*left[:3], *right], set()), run[-1], [110.0, 297.0, 484.0], 12.0) == [
            [left[0], right[0]], [left[1], right[1]], [left[2], right[2]], [right[3]], [right[4]]]
        assert _rows_under(_Free([*left, *right], set()), run[-1], [110.0, 297.0, 484.0], 12.0) == []
        assert _rows_under(_Free([*left, *right], set()), run[-1], [136.0, 297.0, 458.0], 12.0) == []
        swapped = [_line(line.text, 594.0 - (line.x0 + line.x1) / 2, line.x1 - line.x0, 10.0, line.top) for line in (*left, *right)]
        assert _rows_under(_Free(swapped, set()), run[-1], [110.0, 297.0, 484.0], 12.0) == []
        assert _rows_under(_Free(mixed, set()), run[-1], [110.0, 297.0, 484.0], 12.0) == [[mixed[0]]]

    @pytest.mark.parametrize(("moved", "count"), [
        ((0.0, 0.0), 3), ((1.0, -1.0), 3), ((-1.0, 1.0), 3), ((1.1, 0.0), 1), ((0.0, 1.1), 1), ((-1.1, 0.0), 1), ((0.0, -1.1), 1),
    ])
    def test_two_lines_are_alike_by_both_their_ends(self, moved, count):
        over = _line("Northwestern Polytechnical", 110.0, 100.0, 10.0, 124.0)
        line = _Line(top=136.0, bottom=146.0, x0=over.x0 + moved[0], x1=over.x1 + moved[1], text="University", size=10.0)

        assert _lines_alike(line, (over, 2)) == count
        assert _lines_alike(line, None) == 1

    def test_the_lines_under_one_another(self):
        lines = [_line("City of Paper", 110.0, 70.0, 10.0, 124.0), _line("Land of Ink", 110.0, 60.0, 10.0, 136.0), _line("far", 110.0, 20.0, 10.0, 160.0)]

        assert self._under(*lines) == [["City of Paper"], ["Land of Ink"]]

    def test_the_lines_of_a_row_from_the_left(self):
        lines = [_line("City of Rows", 484.0, 70.0, 10.0, 124.0), _line("City of Paper", 110.0, 70.0, 10.0, 124.0)]

        assert self._under(*lines) == [["City of Paper", "City of Rows"]]

    @pytest.mark.parametrize(("centre", "taken"), [(114.0, True), (114.1, False), (200.0, False)])
    def test_a_line_about_no_centre_ends_the_grid(self, centre, taken):
        lines = [_line("City of Rows", 484.0, 70.0, 10.0, 124.0), _line("City of Paper", centre, 70.0, 10.0, 124.0)]

        assert bool(self._under(*lines)) == taken

    def test_a_line_under_a_column_that_ended_higher(self):
        """The last row holds no line of the second author: a line under her column is no line of hers."""
        last = (_MAILS[0], _MAILS[2])

        assert self._under(_line("City of Paper", 297.0, 70.0, 10.0, 124.0), last=last) == []
        assert self._under(_line("City of Paper", 110.0, 70.0, 10.0, 124.0), last=last) == [["City of Paper"]]

    def test_a_line_under_a_line_taken_goes_on(self):
        lines = [_line("City of Paper", 110.0, 70.0, 10.0, 124.0), _line("Land of Ink", 110.0, 60.0, 10.0, 136.0),
                 _line("Land of Rows", 297.0, 60.0, 10.0, 136.0)]

        assert self._under(*lines) == [["City of Paper"]]

    @pytest.mark.parametrize(("size", "taken"), [(11.6, True), (11.7, False), (12.0, False)])
    def test_a_line_as_large_as_the_names_is_none_of_an_author(self, size, taken):
        assert bool(self._under(_line("City of Paper", 110.0, 70.0, size, 124.0))) == taken

    def test_where_the_names_are_no_larger_any_size_goes_on(self):
        assert self._under(_line("City of Paper", 110.0, 70.0, 12.0, 124.0), names=None) == [["City of Paper"]]

    def test_a_line_no_higher_than_a_point_is_taken_once(self):
        """By its place it stands right under itself: the search went on without end."""
        flat = _Line(top=124.0, bottom=124.5, x0=75.0, x1=145.0, text="City of Paper", size=10.0)

        assert self._under(flat) == [["City of Paper"]]

    def test_the_opener_of_an_abstract_is_no_line_of_an_author(self):
        assert self._under(_line("Abstract", 297.0, 40.0, 10.0, 124.0)) == []

    @pytest.mark.parametrize(("centre", "width", "taken"), [
        (297.0, 186.9, True), (297.0, 187.0, False), (299.0, 183.0, False), (295.0, 183.0, False), (299.0, 182.0, True), (295.0, 182.0, True)])
    def test_a_line_ends_before_the_middle_between_two_centres(self, centre, width, taken):
        """Between 110 and 297 the middle is at 203.5, between 297 and 484 at 390.5."""
        assert bool(self._under(_line("College of Rows and Tables", centre, width, 10.0, 124.0))) == taken

    def test_the_first_and_the_last_column_end_at_no_middle_on_their_outer_side(self):
        assert self._under(_line("College of Rows and Tables", 110.0, 186.0, 10.0, 124.0)) == [["College of Rows and Tables"]]
        assert self._under(_line("College of Rows and Tables", 484.0, 186.0, 10.0, 124.0)) == [["College of Rows and Tables"]]
        assert self._under(_line("College of Rows and Tables", 110.0, 188.0, 10.0, 124.0)) == []
        assert self._under(_line("College of Rows and Tables", 484.0, 188.0, 10.0, 124.0)) == []

    def test_under_one_author_a_line_of_any_width_goes_on(self):
        name = [_line("Li Wei", 297.0, 40.0, 12.0, 100.0)]
        wide = _line("The Hong Kong University of Science and Technology at Guangzhou", 297.0, 500.0, 10.0, 114.0)

        assert [[line.text for line in row] for row in _rows_under(_Free([wide], set()), name, [297.0], 12.0)] == [[wide.text]]

    @pytest.mark.parametrize(("text", "taken"), [
        ("^1 College of Rows", False), ("* Equal contribution", False), ("\u2020 Corresponding author", False), ("  \u2217 City of Paper", False),
        ("\u00b9College of Rows", False), ("City of Paper*", True), ("1 College Road", True)])
    def test_a_line_that_begins_with_the_mark_of_a_note_is_no_line_of_an_author(self, text, taken):
        assert bool(self._under(_line(text, 297.0, 90.0, 10.0, 124.0))) == taken

    def test_a_line_with_a_gap_in_it_is_no_line_of_an_author(self):
        parts = ((262.0, 290.0, "City"), (310.0, 332.0, "Land"))

        assert self._under(_line("City Land", 297.0, 70.0, 10.0, 124.0, parts=parts)) == []
        assert self._under(_line("City Land", 297.0, 70.0, 10.0, 124.0, parts=parts[:1])) == [["City Land"]]


class TestTheNamesUnderAGrid:
    """Under a grid that ends at 122, with names of 12 points."""

    @staticmethod
    def _names(*lines: _Line) -> list[str]:
        return [line.text for line in _names_under(_Free(list(lines), set()), 122.0, 12.0)]

    @pytest.mark.parametrize(("top", "found"), [(121.0, True), (120.9, False), (140.0, True), (140.1, False)])
    def test_the_names_begin_within_one_and_a_half_sizes(self, top, found):
        assert self._names(_line("Li Wei", 200.0, 40.0, 12.0, top)) == (["Li Wei"] if found else [])

    def test_the_names_of_a_row_from_the_left(self):
        assert self._names(_line("Ana Lima", 400.0, 50.0, 12.0, 130.0), _line("Li Wei", 200.0, 40.0, 12.0, 130.0)) == ["Li Wei", "Ana Lima"]

    def test_a_name_raised_by_its_mark_is_in_the_row(self):
        """A name of 12 points from 130; the one with a mark begins higher and ends as low, and the names begin over its
        middle."""
        marked = _Line(top=124.0, bottom=142.0, x0=380.0, x1=420.0, text="Ana Lima*", size=12.0)

        assert self._names(_line("Li Wei", 200.0, 40.0, 12.0, 130.0), marked) == ["Li Wei", "Ana Lima*"]

    @pytest.mark.parametrize(("top", "found"), [(132.0, ["Li Wei", "Ana Lima"]), (132.1, ["Li Wei"])])
    def test_the_names_of_a_row_begin_over_the_middle_of_the_topmost(self, top, found):
        assert self._names(_line("Li Wei", 200.0, 40.0, 12.0, 126.0), _line("Ana Lima", 400.0, 50.0, 12.0, top)) == found

    def test_the_topmost_line_is_asked(self):
        assert self._names(_line("of the year after", 300.0, 80.0, 10.0, 126.0), _line("Li Wei", 200.0, 40.0, 12.0, 138.0)) == []

    @pytest.mark.parametrize(("size", "found"), [(12.25, True), (11.75, True), (12.35, False), (11.65, False)])
    def test_names_of_the_size_of_the_names(self, size, found):
        assert bool(self._names(_line("Li Wei", 200.0, 40.0, size, 130.0))) == found

    def test_a_line_at_their_height_that_is_no_name(self):
        assert self._names(_line("Li Wei", 200.0, 40.0, 12.0, 130.0), _line("in the spring of 2020", 400.0, 90.0, 12.0, 130.0)) == []

    def test_a_line_with_a_gap_in_it(self):
        parts = ((160.0, 200.0, "Li Wei"), (220.0, 270.0, "Ana Lima"))

        assert self._names(_line("Li Wei Ana Lima", 215.0, 110.0, 12.0, 130.0, parts=parts)) == []
        assert self._names(_line("Li Wei Ana Lima", 215.0, 110.0, 12.0, 130.0, parts=parts[:1])) == ["Li Wei Ana Lima"]


class TestTakingTheGrids:
    @staticmethod
    def _take(run: list[list[_Line]], *more: _Line, others: tuple = ()) -> tuple[SimpleNamespace, list, set[int]]:
        page = _page(run, *more)
        used: set[int] = set()
        return page, _take_author_grids(page, [run, *others], used), used

    def test_the_free_lines_of_a_band(self):
        lines = [_line("c", 100.0, 10.0, 10.0, 30.0), _line("a", 100.0, 10.0, 10.0, 10.0), _line("b", 100.0, 10.0, 12.0, 20.0)]
        used = {id(lines[2])}
        free = _Free(lines, used)

        assert [line.text for line in free.between(10.0, 30.0)] == ["a", "c"]
        assert [line.text for line in free.between(10.1, 29.9)] == []
        assert free.largest == 12.0 and _Free([], set()).largest == 0.0
        used.clear()
        assert [line.text for line in free.between(0.0, 100.0)] == ["a", "b", "c"]

    def test_a_line_whose_place_is_no_number_hides_no_other(self):
        nan = float("nan")
        lost = [_Line(top=nan, bottom=nan, x0=100.0, x1=120.0, text="lost", size=10.0) for _ in range(3)]
        lines = [_line("c", 100.0, 10.0, 10.0, 30.0), lost[0], _line("a", 100.0, 10.0, 10.0, 10.0), lost[1], lost[2],
                 _line("b", 100.0, 10.0, 10.0, 20.0)]

        assert [line.text for line in _Free(lines, set()).between(15.0, 25.0)] == ["b"]
        assert [line.text for line in _Free(lines, set()).between(0.0, 100.0)] == ["a", "b", "c"]

    def test_names_that_are_not_taken_stay_free(self):
        """A name with nothing under it, then asked again as the names under another row."""
        name = _line("Li Wei", 200.0, 40.0, 12.0, 132.0)
        run = _run(_NAMES, _MAILS)
        page, _, used = self._take(run, name)

        assert id(name) not in used and len(used) == 6

    @staticmethod
    def _labels(top: float, lines: tuple = _PLACES) -> list[list[_Line]]:
        """A run that is a grid by its larger names over an abstract alone, from `top` down."""
        heads = (("Visual Grounding", 110.0, 90.0, 12.0), ("Visual Attribute", 297.0, 84.0, 12.0), ("Narrative Reasoning", 484.0, 110.0, 12.0))
        return [[_line(text, centre, width, size, top + 12 * index) for text, centre, width, size in row] for index, row in enumerate((heads, lines))]

    def test_under_authors_with_addresses_a_grid_without_them_is_none(self):
        """The labels over the parts of the picture under the authors, each over a line of its own."""
        run, labels = _run(_NAMES, _MAILS), self._labels(200.0)
        page = _page(run, *labels[0], *labels[1], opener="Abstract")
        used: set[int] = set()

        assert _take_author_grids(page, [labels, run], used) == [labels]
        assert len(page.tables) == 1 and page.tables[0].authors == _AUTHORS and len(used) == 6

    def test_alone_or_over_authors_with_addresses_a_grid_without_them_is_one(self):
        labels = self._labels(200.0)
        page = _page(labels, opener="Abstract")
        over, run = self._labels(76.0), _run(_NAMES, _MAILS)
        both = SimpleNamespace(lines=[_Line(top=40.0, bottom=57.0, x0=100.0, x1=500.0, text=_TITLE, size=17.0), *over[0], *over[1], *run[0], *run[1],
                                      _line("Abstract", 80.0, 50.0, 10.0, 300.0)], tables=[])

        assert _take_author_grids(page, [labels], set()) == [] and len(page.tables) == 1
        assert _take_author_grids(both, [run, over], set()) == [] and len(both.tables) == 2

    def test_under_authors_without_addresses_a_grid_without_them_is_one(self):
        first, second = self._labels(100.0), self._labels(200.0)
        page = _page(first, *second[0], *second[1], opener="Abstract")

        assert _take_author_grids(page, [first, second], set()) == [] and len(page.tables) == 2

    def test_under_two_grids_the_first_with_addresses_a_grid_without_them_is_none(self):
        """What the authors over it gave holds for every grid under them."""
        run, more = _run(_NAMES, _MAILS), _run(_NAMES, _MAILS)
        for row in more:
            for piece in row:
                piece.top, piece.bottom = piece.top + 60.0, piece.bottom + 60.0
        labels = self._labels(240.0)
        page = _page(run, *more[0], *more[1], *labels[0], *labels[1], opener="Abstract")

        assert _take_author_grids(page, [run, more, labels], set()) == [labels] and len(page.tables) == 2

    def test_an_address_in_one_column_is_not_the_addresses_of_the_authors(self):
        """Counted by columns, two at least, as the sign of a grid is."""
        lines = (("press@example.org", 110.0, 90.0, 10.0), ("or call us", 297.0, 60.0, 10.0), ("at any time", 484.0, 70.0, 10.0))
        twice = (("press@example.org", 110.0, 90.0, 10.0), ("desk@example.org", 297.0, 60.0, 10.0), ("at any time", 484.0, 70.0, 10.0))
        run = _run(_NAMES, _MAILS)
        for under, left in ((lines, 1), (twice, 0)):
            labels = self._labels(200.0, under)
            page = _page(run, *labels[0], *labels[1], opener="Abstract")

            assert len(_take_author_grids(page, [run, labels], set())) == left

    def test_runs_without_a_grid_are_returned_as_they_are(self):
        run = _run(_NAMES, tuple((text.replace("@", " at "), centre, width, size) for text, centre, width, size in _MAILS))
        page = _page(run)
        runs = [run]

        assert _take_author_grids(page, runs, set()) is runs
        assert page.tables == []

    def test_the_grid_is_a_table_of_authors_and_its_lines_are_used(self):
        run = _run(_NAMES, _MAILS)
        page, left, used = self._take(run)

        assert left == []
        assert [(table.rows, table.authors) for table in page.tables] == [
            ([["Mary Smith", "John Doe", "Jane Roe"], [text for text, _, _, _ in _MAILS]], _AUTHORS)]
        assert used == {id(piece) for row in run for piece in row}
        assert (page.tables[0].top, page.tables[0].bottom, page.tables[0].x0, page.tables[0].x1) == (100.0, 122.0, 55.0, 534.0)
        assert page.tables[0].text.startswith("| Mary Smith | John Doe | Jane Roe |\n")

    def test_the_table_has_no_columns_and_no_lines_for_the_steps_that_join_tables(self):
        run = _run(_NAMES, _MAILS)
        page, _, _ = self._take(run)

        assert (page.tables[0].spans, page.tables[0].lines) == ((), [])

    def test_the_pieces_of_a_cell_are_its_lines(self):
        run = _run(_NAMES, _MAILS)
        run[1][:1] = [_line("mary.smith@documents-", 110.0, 110.0, 10.0, 112.0), _line("institute.example.org", 110.0, 100.0, 10.0, 124.0)]
        page, _, _ = self._take(run)

        assert page.tables[0].rows[1] == ["mary.smith@documents-<br>institute.example.org", "john.doe@example.org", "jane.roe@example.org"]
        assert page.tables[0].authors[0] == ("Mary Smith", "mary.smith@documents-", "institute.example.org")

    def test_a_line_of_an_author_is_kept_as_it_stands(self):
        run = _run(_NAMES, _MAILS)
        run[1][0] = _line("mary<br>smith@example.org", 110.0, 110.0, 10.0, 112.0)
        page, _, _ = self._take(run)

        assert page.tables[0].authors[0] == ("Mary Smith", "mary<br>smith@example.org")

    def test_an_author_ends_at_the_next_name_of_her_column(self):
        """The authors in the order of their names, by rows and in a row from the left; a column without a line in a row."""
        run = _run(_NAMES, (_MAILS[0], ("Paper Laboratory", 297.0, 90.0, 10.0), _MAILS[2]),
                   (("Li Wei", 110.0, 40.0, 12.0), _MAILS[1]), (("li.wei@example.org", 110.0, 90.0, 10.0), ("Ana Lima", 297.0, 50.0, 12.0)),
                   (("ana.lima@example.org", 297.0, 100.0, 10.0), ("City of Ink", 484.0, 56.0, 10.0)))
        page, _, _ = self._take(run)

        assert page.tables[0].authors == (
            ("Mary Smith", "mary.smith@example.org"), ("John Doe", "Paper Laboratory", "john.doe@example.org"),
            ("Jane Roe", "jane.roe@example.org", "City of Ink"), ("Li Wei", "li.wei@example.org"), ("Ana Lima", "ana.lima@example.org"))

    def test_the_rows_cut_from_the_run_are_not_used(self):
        run = [*_run(_NAMES, _MAILS), [_line("ABSTRACT", 80.0, 52.0, 10.0, 150.0), _line("ACM Reference Format:", 370.0, 100.0, 10.0, 150.0)]]
        page, left, used = self._take(run)

        assert left == [] and len(page.tables[0].rows) == 2
        assert not {id(piece) for piece in run[2]} & used

    @pytest.mark.parametrize(("top", "taken"), [(127.1, True), (127.0, False), (124.0, False), (110.0, False)])
    def test_a_row_of_the_run_right_under_the_grid_that_is_off_its_centres_leaves_the_table(self, top, taken):
        """The grid ends at 122: a line of 10 points that begins within 5 points under it is the next line of an author. A
        grid is taken whole or not at all, and what was used before stays used."""
        run = [*_run(_NAMES, _MAILS), [_line("City of Paper", 110.0, 70.0, 10.0, top), _line("City of Rows", 304.0, 70.0, 10.0, top)]]
        page = _page(run)
        used = {17}
        left = _take_author_grids(page, [run], used)

        assert (len(page.tables), left, used - {id(piece) for row in run[:2] for piece in row}) == ((1, [], {17}) if taken else (0, [run], {17}))
        assert len(used) == (7 if taken else 1)

    def test_a_grid_that_is_left_takes_nothing_with_it(self):
        """The line under the first author was taken before the row off the centres was met."""
        run = [*_run(_NAMES, _MAILS), [_line("City of Paper", 110.0, 70.0, 10.0, 136.0), _line("City of Rows", 304.0, 70.0, 10.0, 136.0)]]
        between = _line("Land of Ink", 110.0, 60.0, 10.0, 124.0)
        page, left, used = self._take(run, between)

        assert (page.tables, left, used) == ([], [run], set())

    def test_a_row_right_under_the_authors_under_the_grid_leaves_the_table(self):
        """The lines taken end with those of the last row of authors, at 156."""
        names = [_line("Li Wei", 200.0, 40.0, 12.0, 132.0), _line("Ana Lima", 390.0, 50.0, 12.0, 132.0)]
        under = [_line("li.wei@example.org", 200.0, 90.0, 10.0, 146.0), _line("ana.lima@example.org", 390.0, 100.0, 10.0, 146.0)]
        last = [_line("City of Paper", 200.0, 70.0, 10.0, 158.0), _line("City of Rows", 397.0, 70.0, 10.0, 158.0)]
        run = [*_run(_NAMES, _MAILS), names, under, last]
        page, left, used = self._take(run)

        assert (page.tables, left, used) == ([], [run], set())

    def test_a_table_made_before_the_grid_is_none_of_its_lines(self):
        run = [*_run(_NAMES, _MAILS), [_line("ABSTRACT", 80.0, 52.0, 10.0, 150.0), _line("ACM Reference Format:", 370.0, 100.0, 10.0, 150.0)]]
        page = _page(run)
        page.tables.append(_Table(top=690.0, text="", bottom=700.0, x0=0.0, x1=0.0))

        assert _take_author_grids(page, [run], set()) == [] and len(page.tables) == 2

    def test_a_grid_that_is_left_leaves_the_one_before_it(self):
        first = _run(_NAMES, _MAILS)
        second = [[_line(text, centre, width, size, 400.0 + 12 * index) for text, centre, width, size in row] for index, row in enumerate((_NAMES, _MAILS))]
        second.append([_line("City of Paper", 110.0, 70.0, 10.0, 424.0), _line("City of Rows", 304.0, 70.0, 10.0, 424.0)])
        page = _page(first, *[piece for row in second for piece in row], foot=600.0)
        used: set[int] = set()

        assert _take_author_grids(page, [second, first], used) == [second]
        assert len(page.tables) == 1 and used == {id(piece) for row in first for piece in row}

    def test_a_row_of_names_of_the_run_that_is_not_taken_leaves_the_table(self):
        """Names far under the grid, or with nothing under them, in the table as it was: written as text, the names of a
        row stood on one line."""
        names = [_line("Li Wei", 200.0, 40.0, 12.0, 160.0), _line("Ana Lima", 390.0, 50.0, 12.0, 160.0)]
        run = [*_run(_NAMES, _MAILS), names]
        page, left, used = self._take(run)

        assert (page.tables, left, used) == ([], [run], set())

    def test_a_row_of_the_run_that_the_next_row_of_authors_took_is_no_row_left(self):
        names = [_line("Li Wei", 200.0, 40.0, 12.0, 132.0), _line("Ana Lima", 390.0, 50.0, 12.0, 132.0)]
        under = [_line("li.wei@example.org", 200.0, 90.0, 10.0, 146.0), _line("ana.lima@example.org", 390.0, 100.0, 10.0, 146.0)]
        run = [*_run(_NAMES, _MAILS), names, under]
        page, left, used = self._take(run)

        assert left == [] and [table.authors for table in page.tables] == [
            _AUTHORS, (("Li Wei", "li.wei@example.org"), ("Ana Lima", "ana.lima@example.org"))]
        assert len(used) == 10

    def test_the_rows_of_a_run_under_those_left(self):
        """One row with a line that is not used may be left, when it is no row of names and does not stand right under
        the lines taken, which end at 122."""
        names = [_line("Li Wei", 200.0, 40.0, 12.0, 300.0), _line("Ana Lima", 390.0, 50.0, 12.0, 300.0)]
        heads = [_line("ABSTRACT", 80.0, 52.0, 10.0, 150.0), _line("300 pages", 370.0, 100.0, 10.0, 150.0)]
        more = [_line("Keywords", 80.0, 52.0, 10.0, 400.0)]
        split = _line("Omar Haddad and more", 300.0, 200.0, 12.0, 300.0)
        piece = _Line(top=300.0, bottom=312.0, x0=200.0, x1=260.0, text="Omar Haddad", size=12.0, source=split)

        assert _leaves_lines_of_authors([], set(), 122.0) is False
        assert _leaves_lines_of_authors([heads], set(), 122.0) is False
        assert _leaves_lines_of_authors([heads], {id(heads[0])}, 122.0) is False
        assert _leaves_lines_of_authors([heads, more], set(), 122.0) is True
        assert _leaves_lines_of_authors([heads, more], {id(more[0])}, 122.0) is False
        assert _leaves_lines_of_authors([heads, more], {id(more[0]), *map(id, heads)}, 122.0) is False
        assert _leaves_lines_of_authors([names], set(), 122.0) is True
        assert _leaves_lines_of_authors([names], {id(names[0])}, 122.0) is True
        assert _leaves_lines_of_authors([names, heads], set(map(id, names)), 122.0) is False
        assert _leaves_lines_of_authors([[names[0], heads[1]]], set(), 122.0) is False
        assert _leaves_lines_of_authors([[piece]], set(), 122.0) is True
        assert _leaves_lines_of_authors([[piece]], {id(piece)}, 122.0) is False
        assert _leaves_lines_of_authors([[piece]], {id(split)}, 122.0) is False
        assert _leaves_lines_of_authors([[_line("300 pages", 200.0, 50.0, 10.0, 127.0), _line("in all", 390.0, 50.0, 12.0, 128.1)]], set(), 122.0) is True
        assert _leaves_lines_of_authors([[_line("300 pages", 200.0, 50.0, 10.0, 127.1), _line("in all", 390.0, 50.0, 12.0, 128.1)]], set(), 122.0) is False

    def test_a_table_that_goes_on_under_the_grid_in_its_run_leaves_the_table(self):
        """Its rows, further under the authors than a line of theirs, were written as lines of text."""
        rows = [[_line(text, centre, 40.0, 10.0, top) for text, centre in pair] for top, pair in (
            (140.0, (("Day", 80.0), ("Room", 370.0))), (152.0, (("Monday", 80.0), ("A 12", 370.0))))]
        run = [*_run(_NAMES, _MAILS), *rows]
        page, left, used = self._take(run)

        assert (page.tables, left, used) == ([], [run], set())
        assert self._take(run[:3])[1] == []

    def test_the_line_of_an_author_under_the_run_is_a_row_of_the_table(self):
        run = _run(_NAMES, _MAILS)
        city = _line("City of Paper", 110.0, 70.0, 10.0, 124.0)
        page, _, used = self._take(run, city)

        assert page.tables[0].rows[2] == ["City of Paper", "", ""]
        assert id(city) in used

    def test_the_authors_under_the_grid_are_a_table_of_their_own(self):
        run = _run(_NAMES, _MAILS)
        under = [_line("Li Wei", 200.0, 40.0, 12.0, 132.0), _line("Ana Lima", 390.0, 50.0, 12.0, 132.0),
                 _line("li.wei@example.org", 200.0, 90.0, 10.0, 146.0), _line("College of Rows", 390.0, 80.0, 10.0, 146.0),
                 _line("City of Rows", 390.0, 60.0, 10.0, 158.0)]
        page, _, used = self._take(run, *under)

        assert [(table.rows, table.authors) for table in page.tables[1:]] == [
            ([["Li Wei", "Ana Lima"], ["li.wei@example.org", "College of Rows"], ["", "City of Rows"]],
             (("Li Wei", "li.wei@example.org"), ("Ana Lima", "College of Rows", "City of Rows")))]
        assert {id(line) for line in under} <= used

    def test_lines_no_higher_than_a_point_are_taken_once(self):
        """The names of the next row and the line under them, by their places, stand under the grid again and again."""
        run = _run(_NAMES, _MAILS)
        name = _Line(top=131.0, bottom=131.2, x0=180.0, x1=220.0, text="Li Wei", size=12.0)
        under = _Line(top=131.5, bottom=131.6, x0=160.0, x1=240.0, text="School of Tables", size=10.0)
        page, _, _ = self._take(run, name, under)

        assert [table.rows for table in page.tables[1:]] == [[["Li Wei"], ["School of Tables"]]]

    def test_the_last_row_of_the_run_is_no_row_under_it(self):
        """Its lines, no higher than a point, stand right under themselves."""
        run = _run(_NAMES, _MAILS)
        for piece in run[1]:
            piece.bottom = piece.top + 0.5
        page, _, _ = self._take(run)

        assert len(page.tables) == 1 and len(page.tables[0].rows) == 2

    def test_the_line_a_last_row_was_split_from_is_no_row_under_it(self):
        """The line the pieces of the last row were cut from, no higher than a point, stands about the middle centre."""
        run = _run(_NAMES, _MAILS)
        whole = _Line(top=112.0, bottom=112.5, x0=55.0, x1=539.0, text="one line of three addresses", size=10.0)
        run[1] = [_Line(top=112.0, bottom=112.5, x0=piece.x0, x1=piece.x1, text=piece.text, size=10.0, source=whole) for piece in run[1]]
        page, _, used = self._take(run, whole)

        assert len(page.tables[0].rows) == 2 and id(whole) in used

    def test_a_name_right_under_a_column_begins_a_row_of_authors(self):
        """As large as the names, it is no further line of the author over it."""
        run = _run(_NAMES, _MAILS)
        page, _, _ = self._take(run, _line("Li Wei", 110.0, 40.0, 12.0, 124.0), _line("li.wei@example.org", 110.0, 90.0, 10.0, 138.0))

        assert [table.rows for table in page.tables[1:]] == [[["Li Wei"], ["li.wei@example.org"]]]
        assert len(page.tables[0].rows) == 2

    def test_a_line_as_large_as_the_names_under_names_is_no_line_of_theirs(self):
        """Two lines of the size of the names under the authors: a second title, or the name of a meeting."""
        run = _run(_NAMES, _MAILS)
        page, _, used = self._take(run, _line("Li Wei", 297.0, 40.0, 12.0, 132.0), _line("Deep Learning", 297.0, 80.0, 12.0, 146.0))

        assert len(page.tables) == 1 and len(used) == 6

    def test_a_run_with_a_piece_of_a_line_taken_is_left_out(self):
        run = _run(_NAMES, _MAILS)
        city = _line("City of Paper", 110.0, 70.0, 10.0, 124.0)
        piece = _Line(top=124.0, bottom=134.0, x0=75.0, x1=95.0, text="City", size=10.0, source=city)
        other = [[piece, _line("Paper", 300.0, 30.0, 10.0, 124.0)], [_line("a", 85.0, 10.0, 10.0, 400.0), _line("b", 300.0, 10.0, 10.0, 400.0)]]
        page, left, _ = self._take(run, city, others=(other,))

        assert left == [] and page.tables[0].rows[2] == ["City of Paper", "", ""]

    def test_names_with_nothing_under_them_are_left(self):
        run = _run(_NAMES, _MAILS)
        name = _line("Li Wei", 200.0, 40.0, 12.0, 132.0)
        page, _, used = self._take(run, name)

        assert len(page.tables) == 1 and id(name) not in used

    def test_a_grid_taken_as_the_authors_under_another_is_not_taken_again(self):
        """The two authors left over stand in a run of their own, with their addresses: a grid by themselves."""
        run = _run(_NAMES, _MAILS)
        under = [[_line("Li Wei", 200.0, 40.0, 12.0, 132.0), _line("Ana Lima", 390.0, 50.0, 12.0, 132.0)],
                 [_line("li.wei@example.org", 200.0, 90.0, 10.0, 146.0), _line("ana.lima@example.org", 390.0, 100.0, 10.0, 146.0)]]
        page = _page(run, *under[0], *under[1])

        for runs in ([run, under], [under, run]):
            page.tables = []
            assert _take_author_grids(page, runs, set()) == []
            assert [table.rows[0] for table in page.tables] == [["Mary Smith", "John Doe", "Jane Roe"], ["Li Wei", "Ana Lima"]]

    def test_where_the_names_are_no_larger_a_line_of_their_size_goes_on(self):
        names = tuple((text, centre, width, 10.0) for text, centre, width, _ in _NAMES)
        run = _run(names, _MAILS)
        page, _, _ = self._take(run, _line("City of Paper", 110.0, 70.0, 10.0, 124.0))

        assert page.tables[0].rows[2] == ["City of Paper", "", ""]

    def test_names_as_large_as_their_lines_have_no_authors_under_them(self):
        names = tuple((text, centre, width, 10.0) for text, centre, width, _ in _NAMES)
        run = _run(names, _MAILS)
        under = [_line("Li Wei", 200.0, 40.0, 10.0, 132.0), _line("li.wei@example.org", 200.0, 70.0, 8.0, 144.0)]
        page, _, _ = self._take(run, *under)

        assert len(page.tables) == 1

    def _small(self, *rest: list[_Line], more: tuple[_Line, ...] = ()) -> tuple[SimpleNamespace, list, set[int]]:
        """Names as large as their lines over their addresses, and `rest` as the rows of the run under them."""
        names = tuple((text, centre, width, 10.0) for text, centre, width, _ in _NAMES)
        run = [*_run(names, _MAILS), *rest]
        page = _page(run, *more)
        used: set[int] = set()
        return page, _take_author_grids(page, [run], used), used

    def test_names_as_large_as_their_lines_have_under_them_the_authors_of_the_run(self):
        """Two authors under three, about centres of their own, further under them than names set larger are looked for."""
        names = [_line("Li Wei", 200.0, 40.0, 10.0, 150.0), _line("Ana Lima", 390.0, 50.0, 10.0, 150.0)]
        under = [_line("School of Tables", 200.0, 90.0, 10.0, 162.0), _line("ana.lima@example.org", 390.0, 100.0, 10.0, 162.0)]
        page, left, used = self._small(names[::-1], under)

        assert left == [] and len(used) == 10
        assert [table.authors for table in page.tables[1:]] == [(("Li Wei", "School of Tables"), ("Ana Lima", "ana.lima@example.org"))]

    def test_the_row_of_authors_after_the_next_of_a_run(self):
        rows = [[_line("Li Wei", 200.0, 40.0, 10.0, 150.0)], [_line("li.wei@example.org", 200.0, 90.0, 10.0, 162.0)],
                [_line("Ana Lima", 300.0, 50.0, 10.0, 190.0)], [_line("ana.lima@example.org", 300.0, 100.0, 10.0, 202.0)]]
        page, left, _ = self._small(*rows)

        assert left == [] and [table.authors for table in page.tables[1:]] == [
            (("Li Wei", "li.wei@example.org"),), (("Ana Lima", "ana.lima@example.org"),)]

    def test_names_of_the_run_with_nothing_under_them_leave_the_table(self):
        page, left, used = self._small([_line("Li Wei", 200.0, 40.0, 10.0, 150.0), _line("Ana Lima", 390.0, 50.0, 10.0, 150.0)])

        assert (page.tables, len(left), used) == ([], 1, set())

    def test_the_next_row_of_a_run_is_its_first_with_a_line_that_is_not_taken(self):
        free = _Free([], set())
        names = [_line("Li Wei", 200.0, 40.0, 10.0, 150.0), _line("Ana Lima", 390.0, 50.0, 10.0, 150.0)]
        other = [_line("Wei Chen", 200.0, 50.0, 10.0, 190.0)]

        assert _names_of_the_run(free, [names[::-1], other]) == names
        assert _names_of_the_run(free, []) == []
        free.used.update(map(id, names))
        assert _names_of_the_run(free, [names, other]) == other
        free.used.clear()
        free.used.add(id(names[0]))
        assert _names_of_the_run(free, [names, other]) == []

    @pytest.mark.parametrize("more", [{"text": "School of Tables, Room 300"}, {"parts": ((365.0, 380.0, "Ana"), (395.0, 415.0, "Lima"))},
                                      {"source": _Line(top=150.0, bottom=160.0, x0=100.0, x1=415.0, text="Li Wei Ana Lima", size=10.0)}])
    def test_a_row_of_the_run_that_holds_no_names_of_whole_lines(self, more):
        names = [_line("Li Wei", 200.0, 40.0, 10.0, 150.0), _line(**{"text": "Ana Lima", "centre": 390.0, "width": 50.0, "size": 10.0, "top": 150.0} | more)]

        assert _names_of_the_run(_Free([], set()), [names]) == []
        assert _names_of_the_run(_Free([], set()), [[names[0], _line("Ana Lima", 390.0, 50.0, 10.0, 150.0, parts=((365.0, 415.0, "Ana Lima"),))]]) != []

    def test_a_run_that_holds_a_line_taken_is_left_out(self):
        run = _run(_NAMES, _MAILS)
        under = [_line("Li Wei", 200.0, 40.0, 12.0, 132.0), _line("Ana Lima", 390.0, 50.0, 12.0, 132.0),
                 _line("School of Tables", 200.0, 90.0, 10.0, 146.0), _line("College of Rows", 390.0, 80.0, 10.0, 146.0)]
        apart = [[_line("Year", 100.0, 30.0, 10.0, 400.0), _line("Count", 300.0, 30.0, 10.0, 400.0)],
                 [_line("2020", 100.0, 30.0, 10.0, 412.0), _line("7", 300.0, 10.0, 10.0, 412.0)]]
        page, left, _ = self._take(run, *under, others=([under[:2], under[2:]], apart))

        assert left == [apart]
        assert len(page.tables) == 2

    def test_a_piece_split_from_a_line_uses_its_line(self):
        whole = _line("Mary Smith John Doe Jane Roe", 297.0, 440.0, 12.0, 100.0)
        names = [_Line(top=100.0, bottom=112.0, x0=centre - width / 2, x1=centre + width / 2, text=text, size=12.0, source=whole)
                 for text, centre, width, _ in _NAMES]
        run = [names, _run(_NAMES, _MAILS)[1]]
        page = _page(run, whole)
        used: set[int] = set()
        _take_author_grids(page, [run], used)

        assert id(whole) in used


class TestTheAuthorsAsTheyAreWritten:
    @staticmethod
    def _table(*authors: tuple[str, ...]) -> _Table:
        return _Table(top=0.0, text="", bottom=0.0, x0=0.0, x1=0.0, rows=[["Mary Smith", "John Doe"]], authors=authors)

    def test_a_table_that_is_no_grid_of_authors(self):
        assert _authors_text(self._table()) == ""

    def test_each_author_is_a_block_of_her_lines(self):
        table = self._table(("Mary Smith", "m@example.org"), ("John Doe", "Paper Laboratory", "j@example.org"))

        assert _authors_text(table) == "Mary Smith\nm@example.org\n\nJohn Doe\nPaper Laboratory\nj@example.org"

    def test_a_mark_of_a_block_is_escaped(self):
        assert _authors_text(self._table(("Mary Smith", "# 12 High Street"))) == "Mary Smith\n\\# 12 High Street"


_LEFT = ("We study how the rows of a table are read", "from a page, and show that the rules of its",
         "grid say more than the places of its words.", "The method is tried on four thousand pages",
         "of reports and of papers, and the errors that", "are left are counted by their kind and cause.")
_RIGHT = ("A second experiment repeats the count on", "pages that were written by other programs,",
          "and a third one on pages that were scanned.", "The pages of the first were made by hand.")


def _paper_in_columns(*rows: tuple[tuple[str, ...], ...], picture: float | None = 0.0, name_size: float = 12.0) -> str:
    """The first page of a paper in two columns as it is converted: the title, rows of authors about the centres of
    the first row (a shorter row fills them from the left), then the abstract in the left column and, in the right one,
    a picture `picture` points under the head of the left column (None: over the authors, under the title) with its
    caption and text under it."""
    from reportlab.pdfgen import canvas

    buffer = BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=(595, 842))
    pdf.setFont("Helvetica-Bold", 17.0)
    pdf.drawCentredString(297, 770.0, _TITLE)
    top = 736.0 if picture is not None else 650.0
    if picture is None:
        pdf.drawImage(_image(400, 160), 320, 670.0, 220, 80)
    for authors in rows:
        for column, author in enumerate(authors):
            for place, line in enumerate(author):
                pdf.setFont("Helvetica", 10.0 if place else name_size)
                pdf.drawCentredString(595 * (2 * column + 1) / (2 * len(rows[0])), top - 12 * place, line)
        top -= 12 * max(len(author) for author in authors) + 10
    top -= 10
    pdf.setFont("Helvetica-Bold", 10)
    pdf.drawString(54, top, "ABSTRACT")
    pdf.setFont("Helvetica", 10)
    for place, line in enumerate(_LEFT * 3):
        pdf.drawString(54, top - 16 - 13 * place, line)
    under = top + 10
    if picture is not None:
        pdf.drawImage(_image(400, 160), 320, top + 10 - picture - 80, 220, 80)
        pdf.drawString(320, top - picture - 84, "Figure 1: The rows of a table and its rules.")
        under = top - picture - 110
    for place, line in enumerate(_RIGHT * 3):
        pdf.drawString(320, under - 13 * place, line)
    pdf.save()
    return convert(buffer.getvalue(), "a.pdf").text


class TestAPictureUnderTheAuthors:
    @pytest.mark.parametrize("rows", [((_MARY, _JOHN, _JANE),), ((_MARY, _JOHN, _JANE), (_LI, _ANA)), ((_MARY, _JOHN, _JANE), (_LI,))])
    @pytest.mark.parametrize("picture", [0.0, 40.0])
    def test_a_picture_at_the_head_of_the_right_column_stays_over_its_caption(self, rows, picture):
        """The title over the authors was the paragraph of its column over it, and it went right under the authors,
        before the whole left column."""
        text = _paper_in_columns(*rows, picture=picture)
        order = [text.index(part) for part in (_TITLE, "Mary Smith", rows[-1][-1][-1], "ABSTRACT", _LEFT[-1], "[Image]", "Figure 1:", _RIGHT[-1])]

        assert order == sorted(order)
        assert text.count("[Image]") == 1 and "|" not in text

    def test_two_pictures_side_by_side_over_both_columns_stay_together(self):
        """Nothing that is read before it stands beside the right one: both follow the authors, over their caption."""
        from reportlab.pdfgen import canvas

        buffer = BytesIO()
        pdf = canvas.Canvas(buffer, pagesize=(595, 842))
        pdf.setFont("Helvetica-Bold", 17.0)
        pdf.drawCentredString(297, 770.0, _TITLE)
        for column, author in enumerate((_MARY, _JOHN, _JANE)):
            for place, line in enumerate(author):
                pdf.setFont("Helvetica", 10.0 if place else 12.0)
                pdf.drawCentredString(595 * (2 * column + 1) / 6, 736.0 - 12 * place, line)
        pdf.drawImage(_image(400, 160), 54, 600.0, 230, 84)
        pdf.drawImage(_image(400, 160, seed=5), 320, 600.0, 230, 84)
        pdf.setFont("Helvetica", 10)
        pdf.drawString(54, 584.0, "Figure 1: The rows of a table.")
        pdf.setFont("Helvetica-Bold", 10)
        pdf.drawString(54, 556.0, "ABSTRACT")
        pdf.setFont("Helvetica", 10)
        for place, line in enumerate(_LEFT * 3):
            pdf.drawString(54, 540.0 - 13 * place, line)
        for place, line in enumerate(_RIGHT * 3):
            pdf.drawString(320, 556.0 - 13 * place, line)
        pdf.save()
        text = convert(buffer.getvalue(), "a.pdf").text
        order = [text.index(part) for part in ("jane.roe@example.org", "[Image]", "Figure 1:", "ABSTRACT", _LEFT[-1], _RIGHT[0])]

        assert order == sorted(order)
        assert text.count("[Image]") == 2 and text.rindex("[Image]") < text.index("Figure 1:") and "|" not in text

    def test_a_picture_over_the_authors_stays_over_them(self):
        text = _paper_in_columns((_MARY, _JOHN, _JANE), picture=None)
        order = [text.index(part) for part in (_TITLE, "[Image]", "Mary Smith", "jane.roe@example.org", "ABSTRACT", _LEFT[-1], _RIGHT[0])]

        assert order == sorted(order)
        assert "|" not in text

    def test_where_the_authors_over_a_picture_end(self):
        """Of the authors that end over it, the lowest; the authors of a further row have none over them."""
        first = _Table(top=100.0, text="", bottom=150.0, x0=60.0, x1=540.0, authors=(("Mary Smith",),))
        second = _Table(top=160.0, text="", bottom=200.0, x0=60.0, x1=300.0, authors=(("Li Wei",),))
        authors, text = [first, second], [(205.0, 600.0, 54.0, 280.0)]

        assert _end_of_the_authors_over(authors, (210.0, 320.0, 540.0, 290.0), text) == 200.0
        assert _end_of_the_authors_over(authors[::-1], (210.0, 320.0, 540.0, 290.0), text) == 200.0
        assert _end_of_the_authors_over(authors, (200.0, 320.0, 540.0, 290.0), text) == 200.0
        assert _end_of_the_authors_over(authors, (199.9, 320.0, 540.0, 290.0), text) == 150.0
        assert _end_of_the_authors_over(authors, (120.0, 320.0, 540.0, 290.0), text) == float("-inf")
        assert _end_of_the_authors_over([], (210.0, 320.0, 540.0, 290.0), text) == float("-inf")
        assert _end_of_the_authors_over(authors, (160.0, 60.0, 300.0, 200.0), [(150.0, 600.0, 10.0, 50.0)]) == float("-inf")
        assert _end_of_the_authors_over(authors, (160.0, 60.0, 300.0, 200.1), [(150.0, 600.0, 10.0, 50.0)]) == 150.0
        assert _end_of_the_authors_over(authors, (160.0, 60.0, 300.1, 200.0), [(150.0, 600.0, 10.0, 50.0)]) == 150.0
        assert _end_of_the_authors_over(authors, (160.0, 60.1, 300.0, 200.0), [(150.0, 600.0, 10.0, 50.0)]) == 150.0

    @pytest.mark.parametrize(("box", "end"), [
        ((205.0, 600.0, 54.0, 280.0), 200.0), ((205.0, 600.0, 54.0, 320.0), 200.0), ((205.0, 600.0, 54.0, 320.1), float("-inf")),
        ((205.0, 600.0, 545.0, 590.0), float("-inf")), ((60.0, 212.5, 54.0, 280.0), float("-inf")), ((60.0, 212.6, 54.0, 280.0), 200.0),
        ((287.5, 600.0, 54.0, 280.0), float("-inf")), ((287.4, 600.0, 54.0, 280.0), 200.0), ((230.0, 240.0, 54.0, 280.0), 200.0),
    ])
    def test_the_authors_are_the_floor_of_a_picture_with_text_on_its_left(self, box, end):
        """Text beside it that is read before it (`box` = top, bottom, x0, x1 of a paragraph). A picture over both columns,
        or with the text on its right, follows the authors as it did."""
        authors = [_Table(top=160.0, text="", bottom=200.0, x0=60.0, x1=300.0, authors=(("Li Wei",),))]

        assert _end_of_the_authors_over(authors, (210.0, 320.0, 540.0, 290.0), [box]) == end
        assert _end_of_the_authors_over(authors, (210.0, 320.0, 540.0, 290.0), []) == float("-inf")
        assert _end_of_the_authors_over(authors, (210.0, 320.0, 540.0, 290.0), [(700.0, 710.0, 54.0, 280.0), box]) == end

    def test_a_table_that_is_no_grid_of_authors_is_no_floor_of_a_picture(self):
        """Over a picture at the head of the right column stands a table of the left one: the picture follows the title
        over both, as it did."""
        from reportlab.pdfgen import canvas

        def page(authors: bool) -> str:
            buffer = BytesIO()
            pdf = canvas.Canvas(buffer, pagesize=(595, 842))
            pdf.setFont("Helvetica-Bold", 17.0)
            pdf.drawCentredString(297, 770.0, _TITLE)
            for column, lines in enumerate((_MARY, _JOHN, _JANE) if authors else (("Day", "Monday", "Friday"), ("Room", "A 12", "B 7"), ("Hour", "9", "14"))):
                for place, line in enumerate(lines):
                    pdf.setFont("Helvetica", 10.0 if place else 12.0)
                    pdf.drawCentredString(595 * (2 * column + 1) / 6, 736.0 - 12 * place, line)
            pdf.setFont("Helvetica-Bold", 10)
            pdf.drawString(54, 680.0, "ABSTRACT")
            pdf.setFont("Helvetica", 10)
            for place, line in enumerate(_LEFT * 3):
                pdf.drawString(54, 664.0 - 13 * place, line)
            pdf.drawImage(_image(400, 160), 320, 610.0, 220, 80)
            pdf.drawString(320, 596.0, "Figure 1: The rows of a table and its rules.")
            for place, line in enumerate(_RIGHT * 3):
                pdf.drawString(320, 570.0 - 13 * place, line)
            pdf.save()
            return convert(buffer.getvalue(), "a.pdf").text

        text, paper = page(authors=False), page(authors=True)

        assert "| Day | Room | Hour |" in text and "|" not in paper
        assert text.index("[Image]") < text.index("ABSTRACT") < text.index("Figure 1:")
        assert paper.index("ABSTRACT") < paper.index(_LEFT[-1]) < paper.index("[Image]") < paper.index("Figure 1:")

    def test_the_paragraphs_over_the_authors_are_none_of_the_column(self):
        """`floor` is where the authors end: 150."""
        items = [(60.0, "title", False), (100.0, "authors", True), (160.0, "left", False), (300.0, "caption", False), (330.0, "right", False)]
        spans = [(100.0, 500.0), (60.0, 540.0), (54.0, 280.0), (320.0, 540.0), (320.0, 540.0)]

        assert _position_in_column(items, spans, 170.0, 320.0, 540.0) == 2
        assert _position_in_column(items, spans, 170.0, 320.0, 540.0, 150.0) == 3
        assert _position_in_column(items, spans, 310.0, 320.0, 540.0, 150.0) == 4
        assert _position_in_column(items, spans, 170.0, 320.0, 540.0, 60.0) == 2
        assert _position_in_column(items, spans, 170.0, 320.0, 540.0, 60.1) == 3
        assert _position_in_column(items[:3], spans[:3], 170.0, 320.0, 540.0, 150.0) == 3


class TestTheTimeOfAGrid:
    @pytest.mark.timing
    def test_a_grid_of_many_columns_is_read_in_time(self):
        """Each piece asked every centre for its column, and each column every piece for its lines: with 3,000 names in
        a row, the cube of their number."""
        from time import perf_counter

        names = tuple(("Mary Smith", 30.0 * place, 20.0 + place % 2, 12.0) for place in range(3000))
        mails = tuple(("mary.smith@example.org", 30.0 * place, 40.0, 10.0) for place in range(3000))
        places = tuple(("City of Paper", 30.0 * place, 26.0 - 9 * (place % 2), 10.0) for place in range(3000))
        run = _run(names, mails, *[places] * 29)
        page = _page(run, opener="Abstract")
        start = perf_counter()

        assert _take_author_grids(page, [run], set()) == []
        assert len(page.tables[0].rows) == 31 and len(page.tables[0].authors) == 3000
        assert perf_counter() - start < 5.0

    @pytest.mark.timing
    def test_a_page_of_lines_under_a_grid_is_read_in_time(self):
        """Each row under a grid is looked for among the lines that begin about its place, not among all of the page."""
        run = _run(_NAMES, _MAILS)
        lines = [_line("School of Tables", 110.0, 60.0 + 10 * (place % 3), 10.0, 124.0 + 12 * place) for place in range(40_000)]
        page = _page(run, *lines, foot=1e6)
        from time import perf_counter

        used: set[int] = set()
        start = perf_counter()

        assert _take_author_grids(page, [run], used) == []
        assert len(used) == 40_006
        assert perf_counter() - start < 5.0

    @pytest.mark.timing
    def test_a_page_of_rows_of_authors_is_read_in_time(self):
        """Every line of the page was asked for each row of authors under the grid: 20,000 rows of one author."""
        from time import perf_counter

        run = _run(_NAMES, _MAILS)
        under = [line for place in range(20000) for line in (_line("Li Wei", 200.0, 40.0, 12.0, 132.0 + 30 * place),
                                                              _line("li.wei@example.org", 200.0, 90.0, 10.0, 146.0 + 30 * place))]
        page = _page(run, *under, foot=1e6)
        start = perf_counter()

        assert _take_author_grids(page, [run], set()) == []
        assert len(page.tables) == 20001
        assert perf_counter() - start < 5.0
