"""The grid of the authors of a paper, which is found as a table without rules (`_take_author_grids`)."""

from bisect import bisect_left, bisect_right

from opendockit._compat import sum
from opendockit.extractors._pdf_bylines import _ABSTRACT_OPENER, _MAIL, _NAME_MARK, _NAMES_LENGTH_MAX, _read_names
from opendockit.extractors._pdf_model import _Line, _original_lines_of, _Page, _Table
from opendockit.markdown import render_table


# A line of an author stands about the centre of her name: its middle is this many points off at most
_CENTRE_SLACK = 4.0

# Lines set about one centre begin at different places: by more than this many points in a column
_EDGE_SPREAD = 6.0

# The title over the authors is larger than their names by this many points at least
_TITLE_LARGER_BY = 2.0

# The name of an author is as large as the largest line of the grid, within this many points
_NAME_SIZE_SLACK = 0.3

# The next line of an author begins within this many of its sizes of the bottom of the line over it
_NEXT_LINE_GAP = 0.5

# The names of the next row of authors begin at most this many of their sizes under the row over them
_NEXT_ROW_GAP = 1.5

# The authors written one after the other across the page are this many at least before they are no table
_LISTED_AUTHORS_MIN = 3

# This many lines one under another that begin at one place and end at one place (`_ONE_WIDTH`) are a paragraph
_PARAGRAPH_LINES = 4
_ONE_WIDTH = 1.0


class _Free:
    """The lines of a page that are not used yet (`used`, by their ids; a line taken is added to it), found by where
    they begin: each search looks at the lines of its band only, so a page of thousands of lines under a grid is not read
    once for every row of it (Pinned by: test_pdf_author_grid.py::TestTheTimeOfAGrid). A line whose place is no number
    is under no row, and is left out: among the others it would break the order they are searched in."""

    def __init__(self, lines: list[_Line], used: set[int]) -> None:
        self.used = used
        self._lines = sorted((line for line in lines if line.top == line.top), key=lambda line: line.top)
        self._tops = [line.top for line in self._lines]
        self.largest = max((line.size for line in lines), default=0.0)

    def between(self, low: float, high: float) -> list[_Line]:
        """The free lines that begin from `low` to `high`."""
        return [line for line in self._lines[bisect_left(self._tops, low):bisect_right(self._tops, high)] if id(line) not in self.used]


def _take_author_grids(page: _Page, runs: list[list[list[_Line]]], used: set[int]) -> list[list[list[_Line]]]:
    """The grids of the authors of a paper among the runs of aligned rows of a page (`runs`, `_author_rows`), each made a
    table that is written author by author (`_Table.authors`, `_pdf_paragraphs._authors_text`): the runs that are
    left, with the lines taken added to `used`.

    Such a grid is no table. Its rows are the lines of the authors as they happen to stand at one height, so an author
    with a line more than her neighbour ('rebecca@mercedes-' over 'benz.com') had her affiliation in the row of their
    addresses; and its lines are read down, not across. What the run left out is taken with it:

    - the lines right under it that go on about its centres (`_rows_under`): the last line of the author with a line
      more, which stood after all the authors as a paragraph of its own;
    - each row of authors under it (`_next_row`): three authors stand in a row, and the one or two that are left about
      centres of their own under them. They were read as the heads of the two columns of the page, the fifth author
      after everything the first column holds. Each such row is a table of its own, and a grid whose lines were taken
      so is not taken again. Where the names are no larger than their lines, such a row is the next row of the run
      (`_names_of_the_run`): the size does not tell names from the date of the paper or the name of a meeting.

    The table has no columns to measure (`_Table.spans`) and no lines of its rows (`_Table.lines`): the steps that join
    tables, carry a header or put the lines over a table into it leave it alone. A run that holds a line taken is left
    out, and the rows of it that the grid ends before are text.

    Deliberate: a grid is taken whole or not at all. Where the run goes on with lines of authors that were not taken
    (`_leaves_lines_of_authors`), nothing is taken and the run stays the table it was: without their grid those lines
    were written across, the addresses of two authors on one line under the wrong names.

    Deliberate: no line is taken twice (`_Free`). By their places alone, a line no higher than a point (a font that
    states no height) stood right under itself, and the search for the lines under a row went on without end. Pinned
    by: test_pdf_author_grid.py.

    Deliberate: the authors of a paper are set alike. Under a grid whose authors give their addresses of mail, a run
    that gives none in two columns is no grid of authors: the labels over the parts of the picture under the authors
    ('Visual Grounding', 'Narrative Reasoning', each over the question it stands for) were written as three authors.
    Of 17 papers with two grids or more, none has one without addresses under one with them (Pinned by:
    test_pdf_author_grid.py::TestTakingTheGrids::test_under_authors_with_addresses_a_grid_without_them_is_none)."""
    grids = [(run, kept, starts) for run in runs for kept, starts in [_author_rows(page, run)] if kept]
    if not grids:
        return runs
    free = _Free(page.lines, used)
    addressed = False
    for run, kept, starts in sorted(grids, key=lambda grid: grid[0][0][0].top):
        gives = _columns_with_an_address(run[:kept]) >= 2
        if any(_is_taken(piece, used) for row in run[:kept] for piece in row) or (addressed and not gives):
            continue
        addressed = gives
        before, made = set(used), len(page.tables)
        _take(page, free, run[:kept], starts, run[kept:])
        if _leaves_lines_of_authors(run[kept:], used, max(table.bottom for table in page.tables[made:])):
            del page.tables[made:]
            used.intersection_update(before)
    return [run for run in runs if not any(_is_taken(piece, used) for row in run for piece in row)]


def _lists_the_authors(run: list[list[_Line]]) -> bool:
    """Whether a run of aligned rows is the authors of a paper one after the other, a comma after each: every piece with a
    letter reads as names (`_reads_as_names`) and ends with a comma but the last, and the others are set smaller than the
    names (`_NAME_SIZE_SLACK`), as their raised marks are. Figures as large as the names beside them are the values of a table.

    Where two lines of such names begin at the same places, they were the rows of a table, and the raised marks between them,
    which stand higher, were its first row: '1', '2', '2,3' over the names.
    Pinned by: test_pdf_author_grid.py::TestAuthorsListedAcross."""
    names = [piece for row in run for piece in sorted(row, key=lambda line: line.x0) if any(map(str.isalpha, piece.text))]
    smallest = min((piece.size for piece in names), default=0.0)
    return (len(names) >= _LISTED_AUTHORS_MIN and all(piece.text.rstrip().endswith(",") for piece in names[:-1])
            and all(map(_reads_as_names, names))
            and all(piece.size < smallest - _NAME_SIZE_SLACK for row in run for piece in row
                    if not any(map(str.isalpha, piece.text))))


def _columns_with_an_address(rows: list[list[_Line]]) -> int:
    """In how many columns of a grid of authors, about the centres of its first row, an address of mail stands."""
    centres = _centres(rows[0])
    return len({_column(piece, centres) for row in rows for piece in row if _MAIL.search(piece.text)})


def _take(page: _Page, free: _Free, rows: list[list[_Line]], starts: tuple[tuple[int, int], ...], rest: list[list[_Line]]) -> None:
    """Make the tables of one grid of authors: that of its `rows` with the lines right under them, and one for each row
    of authors under it (`rest`: the rows of the run under the grid)."""
    centres = _centres(rows[0])
    largest = max(piece.size for row in rows for piece in row)
    named = any(piece.size < largest - _NAME_SIZE_SLACK for row in rows for piece in row)
    free.used.update(id(original) for row in rows for piece in row for original in _original_lines_of(piece))
    rows = rows + _rows_under(free, rows[-1], centres, largest if named else None)
    while rows:
        page.tables.append(_table_of(rows, centres, starts))
        rows, centres = _next_row(free, max(piece.bottom for piece in rows[-1]), largest, None if named else rest)
        starts = tuple((0, column) for column in range(len(centres)))


def _leaves_lines_of_authors(rest: list[list[_Line]], used: set[int], bottom: float) -> bool:
    """Whether the rows of a run under its grid of authors (`rest`) go on with lines of authors, or of a table, that
    were not taken. Of the rows with a line that is not `used`, one may be left, the heads of the two columns of text
    under the authors ('ABSTRACT' beside 'ACM Reference Format:'), unless it stands right under the lines taken, which
    end at `bottom` (`_NEXT_LINE_GAP`: a line of an author that is off the centre of her name), or reads as names all
    through (a row of authors about centres of their own, where the names are no larger than their lines or have
    nothing under them). Two rows or more are a table that goes on under the authors."""
    left = [row for row in rest if not all(_is_taken(piece, used) for piece in row)]
    if len(left) != 1:
        return bool(left)
    return all(map(_reads_as_names, left[0])) or any(piece.top - bottom <= piece.size * _NEXT_LINE_GAP for piece in left[0])


def _next_row(free: _Free, bottom: float, size: float, rest: list[list[_Line]] | None) -> tuple[list[list[_Line]], list[float]]:
    """The next row of authors under a grid that ends at `bottom`, whose names are of `size`: its names and the rows of
    their lines (`_rows_under`), all taken, with the centres of the names; ([], []) when there is none. Names with no
    line under them are none and are not taken: a line of that size under the authors is the date of the paper or the
    name of a meeting as well. `rest` is None where the names are larger than their lines, and they are found by their
    size (`_names_under`); where they are not, it holds the rows of the run under the grid, the names are the next of
    them (`_names_of_the_run`), and their lines may be as large as they are."""
    names = _names_under(free, bottom, size) if rest is None else _names_of_the_run(free, rest)
    centres = _centres(names)
    free.used.update(map(id, names))
    under = _rows_under(free, names, centres, size if rest is None else None) if centres else []
    if under:
        return [names, *under], centres
    free.used.difference_update(map(id, names))
    return [], []


def _is_taken(piece: _Line, used: set[int]) -> bool:
    """Whether a piece of a run is taken: itself, or the line it was split from."""
    return any(id(original) in used for original in _original_lines_of(piece))


def _names_of_the_run(free: _Free, rest: list[list[_Line]]) -> list[_Line]:
    """The names of the next row of authors among the rows of a run under its grid (`rest`): the first row with a line
    that is not taken, when each piece of it is a whole line of the page, free, without a gap in it, and reads as names;
    [] otherwise."""
    row = next((row for row in rest if not all(_is_taken(piece, free.used) for piece in row)), [])
    if all(piece.source is None and id(piece) not in free.used and len(piece.parts) <= 1 and _reads_as_names(piece) for piece in row):
        return sorted(row, key=lambda line: line.x0)
    return []


def _centres(names: list[_Line]) -> list[float]:
    """The centres of the names of a row of authors, from the left; [] when two of them stand about one centre, and so
    in one column: the other column held no line then, and measuring it raised ValueError, reporting the whole document
    corrupted (Pinned by: test_pdf_author_grid.py::TestTheRowsOfAGrid::test_two_names_about_one_centre_are_no_grid)."""
    centres = sorted((piece.x0 + piece.x1) / 2 for piece in names)
    return centres if all(right - left > _CENTRE_SLACK for left, right in zip(centres, centres[1:], strict=False)) else []


def _column(piece: _Line, centres: list[float]) -> int | None:
    """The column a piece stands in: the first whose centre (`centres`, from the left) its middle is at, within
    `_CENTRE_SLACK`."""
    middle = (piece.x0 + piece.x1) / 2
    column = bisect_left(centres, middle - _CENTRE_SLACK)
    return column if column < len(centres) and centres[column] <= middle + _CENTRE_SLACK else None


def _reads_as_names(piece: _Line) -> bool:
    """Whether a piece reads as the names of people, loosely too (`_pdf_bylines._read_names`; no piece longer than the
    names of a paper are, `_NAMES_LENGTH_MAX`, is read)."""
    return len(piece.text) <= _NAMES_LENGTH_MAX and _read_names(piece.text).loosely


def _author_rows(page: _Page, run: list[list[_Line]]) -> tuple[int, tuple[tuple[int, int], ...]]:
    """Whether a run of aligned rows is the grid of the authors of a paper: how many of its rows belong to the grid, and
    the cells (row, column) at which an author begins; (0, ()) when it is none. All of this is asked:

    - every piece of the first row reads as names (`_reads_as_names`);
    - the rows under it are set about the centres of those names (`_column`): the grid ends before the first row that
      is not (the heads of the two columns of text under it, 'ABSTRACT' beside 'ACM Reference Format:');
    - in two columns at least the lines begin at different places (`_EDGE_SPREAD`), as lines set about a centre do;
    - no piece is joined from several lines (`_Line.joined`): a cell whose text goes on in a second line is a cell of
      a table, and each line of an author is a row of its own (of 200 grids found in 189 papers, the one with such a
      piece is the labels of a picture);
    - a line larger than the names stands over the grid (the title; `_TITLE_LARGER_BY`);
    - an address of mail stands in two columns at least, or the names are set larger than the lines under them (of the
      pieces that begin no author, more are smaller than the names than are not: a name of two lines, three names one
      under another) and a line that opens an abstract stands under the grid (`_pdf_bylines._ABSTRACT_OPENER`);
    - no author has two lines with an address (`_blocks`).

    Deliberate: the last two are the sign that the names are authors. A paper with a picture across its first page has
    its abstract on the next one, and some set no addresses: either half is enough. With neither, the first row reads
    as names in lists of donors, the tree of a family, the people who sign a balance sheet and the speakers of a
    meeting, each under a larger line: tables that stay tables. Two capitals make a name for `_read_names`, so the
    heads of a table read as names as well ('Speaker Name', 'Home Institution'): without addresses the larger names are
    asked, as every grid without addresses met has them, and a column of addresses, one to a row, is a list of people
    and no author (Pinned by: test_pdf_author_grid.py::TestTablesThatStay).

    An author begins at each name of the first row and at each piece under it that is as large as the names, reads as
    names too and stands under a smaller line of its column: the second row of authors of a run. Asking the size alone
    made an author of each address of mail set in a typewriter face as large as the names, and of the university set
    as large as the name over it (Pinned by: test_pdf_author_grid.py::TestTheRowsOfAGrid)."""
    centres = _centres(run[0]) if all(map(_reads_as_names, run[0])) else []
    kept = 0
    for row in run:
        if any(_column(piece, centres) is None for piece in row):
            break
        kept += 1
    if not kept:
        return 0, ()
    inside = [piece for row in run[:kept] for piece in row]
    if any(piece.joined for piece in inside):
        return 0, ()
    columns: list[list[_Line]] = [[] for _ in centres]
    for piece in inside:
        columns[_column(piece, centres)].append(piece)
    spread = sum(max(piece.x0 for piece in column) - min(piece.x0 for piece in column) > _EDGE_SPREAD for column in columns)
    top, bottom = min(piece.top for piece in inside), max(piece.bottom for piece in inside)
    largest = max(piece.size for piece in inside)
    if spread < 2 or not any(line.bottom <= top + 1 and line.size >= largest + _TITLE_LARGER_BY for line in page.lines):
        return 0, ()
    starts = _starts(run[:kept], centres, largest)
    if any(sum(bool(_MAIL.search(piece.text)) for piece in block) > 1 for block in _blocks(run[:kept], centres, starts)):
        return 0, ()
    if _columns_with_an_address(run[:kept]) < 2:
        under = [piece.text for row in run[kept:] for piece in row] + [line.text for line in page.lines if line.top >= bottom - 1]
        smaller = sum(piece.size < largest - _NAME_SIZE_SLACK for piece in inside)
        if 2 * smaller <= len(inside) - len(starts) or not any(_ABSTRACT_OPENER.match(text.strip()) for text in under):
            return 0, ()
    return kept, starts


def _starts(rows: list[list[_Line]], centres: list[float], largest: float) -> tuple[tuple[int, int], ...]:
    """The cells (row, column) of a grid of authors at which an author begins, in the order of the authors: each piece
    of the first row, and each piece as large as the names (`largest`) that reads as names and stands under a smaller
    line of its column."""
    starts: set[tuple[int, int]] = set()
    over: dict[int | None, _Line] = {}
    for index, row in enumerate(rows):
        for piece in row:
            column = _column(piece, centres)
            if not index or (over[column].size < largest - _NAME_SIZE_SLACK <= piece.size and _reads_as_names(piece)):
                starts.add((index, column))
        over.update((_column(piece, centres), piece) for piece in row)
    return tuple(sorted(starts))


def _blocks(rows: list[list[_Line]], centres: list[float], starts: tuple[tuple[int, int], ...]) -> list[list[_Line]]:
    """The lines of each author of a grid, in the order of `starts`: the pieces of her column from her name down to the
    next name of the column."""
    cells: list[list[list[_Line]]] = [[[] for _ in centres] for _ in rows]
    for index, row in enumerate(rows):
        for piece in row:
            cells[index][_column(piece, centres)].append(piece)
    ends: dict[tuple[int, int], int] = {}
    below = [len(rows)] * len(centres)
    for row, column in reversed(starts):
        ends[row, column], below[column] = below[column], row
    return [[piece for index in range(row, ends[row, column]) for piece in cells[index][column]] for row, column in starts]


def _rows_under(free: _Free, last: list[_Line], centres: list[float], names: float | None) -> list[list[_Line]]:
    """The rows of free lines that go on under the row `last` of a grid of authors, each taken: a row begins right under
    the row over it (`_NEXT_LINE_GAP`) and holds nothing but lines of the authors of the row over it (`_goes_on`).

    Deliberate: the rows end before `_PARAGRAPH_LINES` lines of one width under one author. The lines of an author are
    set about her centre each as wide as its words, and the full lines of a paragraph under her are about that centre
    too, as those of a column are about its middle: the paragraph was written as lines of hers, before the authors
    after her. Of 205 authors with lines taken under a grid, in 188 papers, none has three such lines and 11 have two
    (Pinned by: test_pdf_author_grid.py::TestTheLinesUnderAGrid::test_lines_of_one_width_are_a_paragraph)."""
    rows: list[list[_Line]] = []
    alike: dict[int | None, tuple[_Line, int]] = {}
    while True:
        bottom = max(piece.bottom for piece in last)
        above = {_column(piece, centres) for piece in last}
        reach = free.largest * _NEXT_LINE_GAP
        row = sorted((line for line in free.between(bottom - reach, bottom + reach) if abs(line.top - bottom) <= line.size * _NEXT_LINE_GAP),
                     key=lambda line: line.x0)
        if not row or not all(_goes_on(line, centres, above, names) for line in row):
            return rows
        free.used.update(map(id, row))
        rows.append(row)
        last = row
        alike = {_column(line, centres): (line, _lines_alike(line, alike.get(_column(line, centres)))) for line in row}
        longest = max(count for _, count in alike.values())
        if longest >= _PARAGRAPH_LINES:
            free.used.difference_update(id(line) for found in rows[-longest:] for line in found)
            return rows[:-longest]


def _lines_alike(line: _Line, over: tuple[_Line, int] | None) -> int:
    """How many lines one under another, down to `line`, begin at one place and end at one place: one more than the
    count of the line `over` it when the two do, else one."""
    if over is None or abs(line.x0 - over[0].x0) > _ONE_WIDTH or abs(line.x1 - over[0].x1) > _ONE_WIDTH:
        return 1
    return over[1] + 1


def _goes_on(line: _Line, centres: list[float], above: set[int | None], names: float | None) -> bool:
    """Whether a line right under a row of a grid of authors is a further line of one of them: it stands about a centre
    of the grid (`centres`) whose author has a line in the row over it (`above`) and ends before the middle between
    that centre and the next on either side; it holds no gap (`_Line.parts`), opens no abstract, begins with no mark of
    a note (`_pdf_bylines._NAME_MARK`), and is smaller than the names (`names`; None where the names are no larger than
    their lines).

    Deliberate: the middle and the mark. The affiliations of all the authors, set under them across the page each
    after its number ('^1 College of Computer Science ...'), stand about the centre of the middle author and went into
    her block, before the author after her (Pinned by: test_pdf_author_grid.py::TestTheLinesUnderAGrid)."""
    column = _column(line, centres)
    if column is None or column not in above:
        return False
    left = (centres[column - 1] + centres[column]) / 2 if column else float("-inf")
    right = (centres[column] + centres[column + 1]) / 2 if column + 1 < len(centres) else float("inf")
    text = line.text.strip()
    return (left < line.x0 and line.x1 < right and len(line.parts) <= 1 and not _ABSTRACT_OPENER.match(text)
            and not _NAME_MARK.match(text) and (names is None or line.size < names - _NAME_SIZE_SLACK))


def _names_under(free: _Free, bottom: float, size: float) -> list[_Line]:
    """The names of the next row of authors under a grid that ends at `bottom`: the topmost free line that begins
    within `_NEXT_ROW_GAP` under it and the lines that begin over its middle, when each is of the `size` of the names,
    without a gap in it, and reads as names; [] otherwise. A name with a raised mark begins higher than the others of its
    row."""
    band = free.between(bottom - 1, bottom + size * _NEXT_ROW_GAP)
    if not band:
        return []
    row = [line for line in band if line.top <= (band[0].top + band[0].bottom) / 2]
    if all(abs(line.size - size) <= _NAME_SIZE_SLACK and len(line.parts) <= 1 and _reads_as_names(line) for line in row):
        return sorted(row, key=lambda line: line.x0)
    return []


def _table_of(rows: list[list[_Line]], centres: list[float], starts: tuple[tuple[int, int], ...]) -> _Table:
    """The table of a grid of authors: a column for each of `centres`, a row for each of `rows`, the pieces of a cell
    each a line of it, and the lines of each author that begins at a cell of `starts` (`_Table.authors`)."""
    cells: list[list[list[str]]] = [[[] for _ in centres] for _ in rows]
    for index, row in enumerate(rows):
        for piece in row:
            cells[index][_column(piece, centres)].append(piece.text)
    grid = [["<br>".join(cell) for cell in row] for row in cells]
    pieces = [piece for row in rows for piece in row]
    authors = tuple(tuple(piece.text for piece in block) for block in _blocks(rows, centres, starts))
    return _Table(top=min(piece.top for piece in pieces), text=render_table(grid), bottom=max(piece.bottom for piece in pieces),
                  x0=min(piece.x0 for piece in pieces), x1=max(piece.x1 for piece in pieces), rows=grid, authors=authors)
