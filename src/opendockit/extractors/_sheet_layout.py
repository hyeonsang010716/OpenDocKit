"""From the rows of one sheet to its Markdown, shared by XLSX, XLS, XML Spreadsheet, CSV and ODS: collecting rows within the
limits, indent-level marks, merged cells repeated over the cells they cover, splitting a sheet into its tables and notes,
header rows, and the comments of the cells.
"""

from bisect import bisect_left, bisect_right
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, replace
from itertools import islice, zip_longest
import re

from openpyxl.utils.cell import get_column_letter

from opendockit._compat import sum
from opendockit.extractors._inline import mark_script, mark_strike, resolve_scripts, resolve_strikes
from opendockit.extractors._lists import cell_level_mark
from opendockit.extractors._notation import comment_line
from opendockit.extractors._sheet_format import _format_value
from opendockit.markdown import clean_characters, join_blocks, render_table, solid_length
from opendockit.models import IMAGE_MARKER, ConvertOptions, Extraction, Section, SectionKind, name_in_warning


# Upper bound on the number of cells covered by merge ranges in a full load (same as the merged-cell total limit of
# markdown.TableGrid). openpyxl creates a cell object for every covered position: a 4.8KB file with a single merge range
# (A1:CV20000) took 8.8s and 800MB. Above the limit the workbook is streamed, which does not read merges. Hyperlink ranges, which
# openpyxl expanded the same way, are no longer parsed while reading, so they are not counted. XLS uses the same limit.
_MAX_MERGED_CELLS = 500_000
# Cells spanned by a horizontal merge: row (`id(row)`) → [(column after the first cell, end column (exclusive), value)].
# Filled in only on data rows, after the table is split (`_fill_across`).
_Across = dict[int, list[tuple[int, int, str]]]


# Sheets where hundreds of thousands of empty rows holding only formatting follow one another are common. A streamed sheet is taken
# to have ended after this many consecutive empty rows, with a warning. Full load, XLS and CSV read to the end because their row
# count is tied to the file size — a totals row after 5,000 empty rows used to vanish without a warning
# (Pinned by: test_spreadsheet.py::TestEmptyRowGaps).
_EMPTY_ROW_STOP = 5_000


# Leading whitespace of the first text cell of a row (used as indentation). A full-width space counts as two.
_LEADING_SPACES = re.compile(r"[ \t\xa0\u3000]*")
# A label with spaced-out letters ('합   계', '구 분', '총\u3000계' — "total", "category", "grand total"): each character is separated by
# spaces. Deliberate: labels with wide gaps between words ('  매출  원가') are not considered — the leading spaces of sub-accounts
# would be discarded too.
_SPACED_LABEL = re.compile(r"\S(?:[ \t\xa0\u3000]+\S)+")
# Maximum level of the indent-level mark (`_level_marked`).
_MAX_INDENT_LEVEL = 5
# Indent-level mark (`_lists.cell_level_mark`) — removed from the first row (header row) of a table (`_header_without_level_mark`).
_LEVEL_MARK = re.compile(r"└─* ")


class StruckText(str):
    """The text of a cell with struck-through characters. As a string it is the text without the marks, and `marked` is the same
    text with them (`~~100~~500`).

    Deliberate: everything that lays out a sheet (header rows, notes, a new table, a side-by-side table, indentation, the character
    limit) reads the bare text, so a sheet with struck cells is cut into the same tables as the same sheet without, and one with
    none is not touched. Marked from the start, `~~1,200~~` was no number any more and a header no header. The marks are written
    when the sheet is drawn (`_drawn`, `_drawn_table`); a step that makes a new string of the text only loses them
    (Pinned by: test_spreadsheet_strikethrough.py::TestLayoutIsThatOfTheBareText)."""

    __slots__ = ("marked",)

    marked: str

    def __new__(cls, text: str, marked: str) -> "StruckText":
        self = super().__new__(cls, text)
        self.marked = marked
        return self


def struck_text(text: str, joined: str | None = None, formatted: Callable[[str], str] | None = None) -> str:
    """`text`, the text of a cell, as a `StruckText`: wholly struck, or as in `joined`, its runs put together (`marked_run`) with
    the temporary marks still in them, to which `formatted` applies the number format as it was applied to `text`. `text` itself
    when nothing that can be seen is struck, or when it holds a picture."""
    if not text.strip() or IMAGE_MARKER.search(text):
        return text
    marked = resolve_strikes(marked_run(text, None, True) if joined is None else joined)
    if "~~" not in marked:
        return text
    marked = resolve_scripts(marked)
    return StruckText(text.strip(), (formatted(marked) if formatted is not None else marked).strip())


def marked_run(text: str, script: str | None, struck: bool) -> str:
    """A run of a cell that holds struck text, with the temporary marks. Its characters are cleaned first: a run of nothing but
    characters that cleaning removes left an empty `~~~~`, and the temporary marks are control characters, which a cell may
    hold. A `~` at the edge of the run is escaped: `~3/5` struck came out as `~~~3/5~~`, which no reader takes for struck."""
    text = _EDGE_TILDES.sub(lambda match: match.group().replace("~", "\\~"), clean_characters(text))
    text = mark_script(text, script) if script else text
    return mark_strike(text) if struck else text


_EDGE_TILDES = re.compile(r"^[^\S\n]*~+|(?<!~)~+[^\S\n]*$", re.MULTILINE)


def _drawn(value: str) -> str:
    """The text of a cell as it is written: with the marks of its struck characters."""
    return value.marked if type(value) is StruckText else value


def _drawn_table(rows: list[list[str]], room: int | None) -> str:
    """`render_table` of rows that may hold struck text: the title rows are found on the bare text (a title above numbers, a
    note of the unit), and the cells are written with their marks."""
    if not any(StruckText in map(type, row) for row in rows):
        return render_table(rows, room=room)
    return render_table(rows, room=room, written=[[_drawn(value) for value in row] for row in rows])


def _level_marked(text: str, raw: str, indent: float) -> str:
    """Add the indent-level mark (`└ `, `└─ `, `_lists.cell_level_mark` — the same mark as list levels inside table cells) to the
    first text cell of a row (`text`, original text `raw`). Level = cell indent (`indent`) + one per two leading spaces (a single
    space is one too; a full-width space is two).

    Sub-accounts in financial statements and budgets are shown by indentation or leading spaces; both were discarded, so '매출원가'
    (cost of sales) and its sub-item '재료비' (materials) read as the same level. Text that looks like a number (an amount stored as
    text) and the second and later cells of a row are left alone — leading spaces in an amount cell are for alignment
    (common to XLSX, XLS and XML, Pinned by: test_spreadsheet.py::TestIndentedLabels).
    The leading spaces of a label with spaced-out letters (`_SPACED_LABEL` — '   합   계', '  구 분') are not indentation either but
    centering done with spaces. Totals rows and headers became sub-items (`└ 합 계`)
    (Pinned by: test_core_spreadsheet.py::TestLeadingSpacesThatAreNotIndentation).
    """
    leading = _LEADING_SPACES.match(raw).group()
    spaces = 0 if _SPACED_LABEL.fullmatch(raw.strip()) else len(leading) + leading.count("\u3000")
    level = int(indent) + (max(spaces // 2, 1) if spaces else 0)
    if level <= 0 or _NUMBER_LIKE.fullmatch(text.strip()):
        return text
    mark = cell_level_mark(min(level, _MAX_INDENT_LEVEL))
    return StruckText(mark + text, mark + text.marked) if type(text) is StruckText else mark + text.strip()


def _collect_rows(rows: object, options: ConvertOptions, sheet_name: str, extraction: Extraction) -> list[list[str]]:
    """Collect rows. Stops at the row where the character limit (`max_chars`) is exceeded — the remaining hundreds of thousands of
    rows are not read to the end.

    Deliberate: rows are not cut by row count. The only size limit is the character count (a 2,390-row sheet hit a 2,000-row limit
    and lost 390 rows). Merge filling maps by row number, so empty rows keep their place too. The tables, columns and title rows
    of a sheet cut here are decided on the rows collected, so its cut text can lay out otherwise than the front of its full text
    (Pinned by: test_audit_spreadsheet.py::TestSheetDrawingStopsAtTheLimit::test_cut_sheet_lays_out_on_the_rows_read).
    """
    width = options.max_sheet_cols
    collected: list[list[str]] = []
    # Warned once per sheet: looked up in the warnings for every row past the column limit, 120,000 such rows after the warnings
    # of 40,000 hidden sheets took 42 s (Pinned by: test_audit_spreadsheet.py::TestWarningsLookedUpOncePerSheet)
    warned = False
    for raw in rows:
        # Pinned by: test_audit_spreadsheet.py::TestSheetDrawingStopsAtTheLimit::test_sparse_rows_cost_their_cells
        # Rows of text (as XLSX and XLS rows arrive) are stripped directly: what `_format_value` gives a string
        values = [value.strip() if type(value) is str else "" if value is None else value if type(value) is StruckText
                  else _format_value(value) for value in raw]
        if not any(values):
            collected.append([])
            continue

        if not warned and any(values[width:]):
            _warn_once(extraction.warnings, _columns_warning(sheet_name, width))
            warned = True
        collected.append(values[:width])
        if extraction.count(sum(_cell_length(value) for value in values[:width] if value), options):
            break
    return collected


# Sheets the warning of `_HiddenCells` names; the others are counted.
_HIDDEN_SHEETS_NAMED = 10


class _HiddenCells:
    """How many of the rows and columns converted are hidden in the program that made the workbook (XLSX, XLS, Excel 2003 XML,
    ODS), for one warning.

    Deliberate: hidden rows and columns are converted like the others, since a filter or a closed outline hides what a reader may
    ask for, and the warning is what tells their values from those a person sees. Only those with a value are counted, before
    merged cells are repeated into them. The workbook has one warning and not one a sheet: a result lists 200 warnings of a
    reader, and 200 filtered sheets pushed out what was said of damaged and cut ones
    (Pinned by: test_spreadsheet_hidden_rows.py)."""

    __slots__ = ("_counts", "_extraction", "_hidden", "_whole")

    def __init__(self, extraction: Extraction) -> None:
        self._extraction = extraction
        self._hidden: tuple[Iterable[int], list[tuple[int, int]]] = ((), [])   # of the sheet being read
        self._counts: dict[int, tuple[str, int, int]] = {}   # index of the section → name of the sheet, rows, columns
        self._whole: dict[int, tuple[str, int, int]] = {}   # the same for a form read again with every column (`_GridForms`)

    def count(self, name: str, rows: list[list[str]], hidden_rows: Iterable[int], hidden_columns: list[tuple[int, int]]) -> None:
        """Count those of the sheet that is appended next. `hidden_rows` are indexes into `rows`, `hidden_columns` ranges of columns
        (0-based, the end not in it)."""
        self._hidden = hidden_rows, hidden_columns
        self._counts[len(self._extraction.sections)] = (name, *_hidden_with_a_value(rows, hidden_rows, hidden_columns))

    def count_whole(self, name: str, rows: list[list[str]]) -> None:
        """Count those of the sheet appended last again, of its rows with every column."""
        self._whole[len(self._extraction.sections) - 1] = (name, *_hidden_with_a_value(rows, *self._hidden))

    def take_whole(self, section: int) -> None:
        """The text with every column took the place of that section."""
        self._counts[section] = self._whole.get(section, self._counts.get(section, ("", 0, 0)))

    def warn(self) -> None:
        found = [counted for counted in self._counts.values() if counted[1] or counted[2]]
        if not found:
            return
        names = ", ".join(f"'{name_in_warning(name)}'" for name, _, _ in found[:_HIDDEN_SHEETS_NAMED])
        if len(found) > _HIDDEN_SHEETS_NAMED:
            names += f" and {len(found) - _HIDDEN_SHEETS_NAMED:,} more"
        self._extraction.warnings.append(
            f"{sum(rows for _, rows, _ in found):,} hidden row(s) and {sum(columns for _, _, columns in found):,} hidden column(s) were "
            f"converted like the visible ones, in {len(found):,} sheet(s): {names}.")


def _hidden_with_a_value(rows: list[list[str]], hidden_rows: Iterable[int], hidden_columns: list[tuple[int, int]]) -> tuple[int, int]:
    held = sum(1 for index in hidden_rows if index < len(rows) and any(rows[index]))
    if not hidden_columns:
        return held, 0
    width = max(map(len, rows), default=0)
    hidden: set[int] = set()
    reach = 0   # ranges may overlap: a column is gone through once, however many of them hold it
    for first, end in sorted(hidden_columns):
        hidden.update(range(max(first, reach), min(end, width)))
        reach = max(reach, end)
    columns: set[int] = set()
    for row in rows if hidden else ():
        columns.update(column for column, value in enumerate(row) if value and column in hidden)
    return held, len(columns)


def _cell_length(value: str) -> int:
    """`solid_length` of the text of a cell. A line of nothing but quote marks counts: a cell is written in a table row or as a
    paragraph of its own, and neither drops such a line. Not counted, a CSV of 200,000 rows of `>` under a wide header was read
    to the end and every row drawn, 4.2 s and 856 MB, growing with the rows (Pinned by:
    test_audit_spreadsheet.py::TestSheetDrawingStopsAtTheLimit::test_quote_mark_rows_count_toward_the_limit). A cell holding a
    picture keeps the rule: its line is dropped when the picture is.
    """
    return solid_length(value, quote_lines=">" in value and IMAGE_MARKER.search(value) is not None)


class _Budget:
    """What the drawing of one sheet may still write before the output is certain to be over the character limit (None: no
    limit): the limit minus the characters counted before the sheet's rows were read (`_notation.chars_left`). The blocks of the
    sheet are charged with their `solid_length` in output order, and each table is drawn with what is left
    (`render_table(room=...)`); once it is used up nothing more of the sheet is written."""

    __slots__ = ("left",)

    def __init__(self, left: int | None) -> None:
        self.left = left

    def spend(self, block: str) -> bool:
        """Charge `block`, written at this point of the sheet. True once the budget is used up."""
        if self.left is None:
            return False
        self.left -= solid_length(block)
        return self.left < 0


def _until_long_empty_gap(rows: Iterator[tuple[int, tuple[str, ...]]], sheet_name: str,
                          warnings: list[str]) -> Iterator[tuple[int, tuple[str, ...]]]:
    """Yield the (row number, row) pairs of a streamed sheet only up to a run of `_EMPTY_ROW_STOP` empty rows, and warn when
    stopping there. Row numbers the file skips count as empty rows of the run and are yielded as one empty row however many
    they are — a run of empty rows renders the same as a single one (`_sheet_text`), as in a full load (`_with_blank_gaps`)
    (Pinned by: test_audit_spreadsheet.py::TestStreamedRowsFarApart)."""
    empty_streak = previous = 0
    for number, row in rows:
        skipped = max(number - previous - 1, 0)
        run = empty_streak + skipped + (0 if any(row) else 1)  # empty rows up to and including this row
        if run >= _EMPTY_ROW_STOP:
            warnings.append(f"Sheet '{name_in_warning(sheet_name)}': {_EMPTY_ROW_STOP:,} consecutive empty rows were found, "
                            f"so nothing was read from row {previous - empty_streak + 1:,} on.")
            return
        if skipped:
            yield previous + 1, ()
        empty_streak, previous = (0 if any(row) else run), number
        yield number, row


def _append_sheet(extraction: Extraction, name: str, rows: list[list[str]], drawn: list[str] | None = None,
                  across: _Across | None = None, room: int | None = None, options: ConvertOptions | None = None) -> None:
    """Add the section of one sheet. `room` is `_notation.chars_left` taken before the sheet's rows were read (`_Budget`); the
    sheet's drawing is then counted as well, so that a later sheet has only what is left of the limit: the rows were counted by
    their cell text, but a vertically merged value is written on every row it covers. Counted by the cells alone, every sheet of
    a workbook could draw up to the whole limit."""
    index = len(extraction.sections) + 1
    budget = _Budget(room)
    text = join_blocks([_sheet_text(rows, across, budget), *(drawn or [])])
    extraction.sections.append(Section(SectionKind.SHEET, index, text, title=name))
    if room is not None and options is not None and options.max_chars is not None and budget.left is not None:
        # The characters before the sheet (the limit minus `room`) and what its drawing wrote, when that is more than counted
        extraction.count(max(options.max_chars - budget.left - extraction.chars, 0), options)


# The widest a form on a grid is read (`_GridForms`): the columns an XLS sheet has. Every row of it is built up to its last cell.
_GRID_COLUMNS = 256
# The mean width, in characters, of the columns of a grid. The columns of the real forms are 0.75 to 0.88 wide and those of every
# other sheet past 100 columns 4.7 and more; a column of two characters holds no word of a table.
_GRID_COLUMN_WIDTH = 2
# What a section adds to the text of its sheet: `## Sheet: ` and the blank lines around it, with room to spare.
_HEADING_CHARS = 32


class _GridForms:
    """Forms drawn on a grid of narrow columns (common in Japan) that go past the column limit: a form of 184 columns less than a
    character wide, holding text in 58 of them, lost the fields at its right end with a 'columns excluded' warning. Such a sheet
    holds a value in no more columns than `max_sheet_cols`, within `_GRID_COLUMNS` narrow columns (`_GRID_COLUMN_WIDTH`).

    Deliberate: the sheet is read within the limit first, as any other, and what it gives without the limit takes its place only
    when the whole document was read and stays within half of `max_chars`. Raising the limit itself pushed later sheets and rows
    of wide data sheets past `max_chars`. The width is asked because a note far to the right of an ordinary table is no form: read
    whole, its title became the header row and two tables became one
    (Pinned by: test_core_sheet_layouts.py::TestFormsOnAGrid)."""

    __slots__ = ("_extraction", "_found", "_options", "_room", "hidden")

    def __init__(self, extraction: Extraction, options: ConvertOptions) -> None:
        self._extraction, self._options = extraction, options
        self.hidden = _HiddenCells(extraction)   # counted again for a text that takes the place of a cut one
        self._room = None if options.max_chars is None else options.max_chars // 2   # characters the texts found may still take
        self._found: list[tuple[int, str]] = []   # (index of the section, its text with every column)

    def add(self, rows: list[list[str]], used_columns: Callable[[], set[int]], widths: Callable[[], Callable[[int], float]],
            read: Callable[[ConvertOptions, Extraction], tuple[list[list[str]], _Across]], drawn: list[str]) -> None:
        """Look at the sheet just appended. `rows` are its rows as cut, `used_columns` gives the columns that hold a value (asked
        only of a sheet that fills the limit), `widths` what gives the width of one of them in characters (asked last), and `read`
        reads the rows again under the options it is handed."""
        limit, room = self._options.max_sheet_cols, self._room
        if (self._extraction.exceeded or max(map(len, rows), default=0) < limit
                or (room is not None and len(self._extraction.sections[-1].text) > room)):
            return
        columns = used_columns()
        span = range(min(columns), max(columns) + 1) if columns else range(0)
        if (len(columns) > limit or not limit < len(span) <= _GRID_COLUMNS
                or not sum(map(widths(), span)) <= _GRID_COLUMN_WIDTH * len(span)):
            return
        scratch = Extraction()   # what reading the rows again counts and warns of was counted and said the first time
        try:
            whole, across = read(replace(self._options, max_sheet_cols=len(span), max_chars=room), scratch)
        except (ArithmeticError, AttributeError, LookupError, TypeError, ValueError):
            return   # a damaged cell past the limit: the document converted without it and still does
        if scratch.exceeded:
            return
        text = join_blocks([_sheet_text(whole, across, _Budget(room)), *drawn])
        self._found.append((len(self._extraction.sections) - 1, text))
        if self._room is not None:
            self._room -= len(text)

    def settle(self) -> None:
        """Put the texts found in their places once every sheet was read."""
        sections, warnings, allowed = self._extraction.sections, self._extraction.warnings, self._options.max_chars
        if not self._found or self._extraction.exceeded:
            return
        names = [name_in_warning(section.title or "") for section in sections]
        length = sum(len(section.text) + len(section.title or "") + _HEADING_CHARS for section in sections)
        for index, text in self._found:
            excluded = _columns_warning(sections[index].title or "", self._options.max_sheet_cols)
            longer = length + len(text) - len(sections[index].text)
            # No warning: the cells past the limit hold spaces only, and nothing was cut. Two sheets a warning names alike share
            # it: without it, nothing would tell that the other one was cut
            if excluded not in warnings or names.count(names[index]) > 1 or (allowed is not None and longer > allowed // 2):
                continue
            sections[index].text, length = text, longer
            self.hidden.take_whole(index)
            warnings.remove(excluded)


def _columns_warning(sheet_name: str, width: int) -> str:
    return f"Sheet '{name_in_warning(sheet_name)}': columns beyond column {width} were excluded."


# Cell text that looks like a number: sign, currency, thousands separators, decimals, percent, parenthesised negatives, a quantity
# unit appended at the end (`_UNIT_SUFFIX`), dates (2024-01-02) and times (9:30). Used to decide header rows (`_looks_like_header`).
# Units: values of number formats with a unit appended (`#,##0"원"`, `0"명"`) looked like text, so the header of the second table
# was not recognised as a header and was merged into the first table
# (Pinned by: test_core_spreadsheet.py::TestTablesWithUnitFormats). Deliberate: words common in column names ('1월', '2024년',
# '1차') such as 월, 년, 일, 차, 회, 분기 are not included — if a header looks like a number the new table is missed.
# The whitespace after the currency sign belongs to the sign (`(?:[₩$€¥£]\s*)?`): as `\s*[₩$€¥£]?\s*` a sign followed by N spaces
# and no digit was split between the two runs in N² ways (Pinned by: test_audit_spreadsheet.py::TestNumberLikeText).
_UNIT_SUFFIX = r"(?:\s?(?:[천만억조]|백만|십억)?원|\s?(?:명|건|개|대|톤|%p|kg|㎏|천|만|억|백만))?"
_NUMBER_LIKE = re.compile(r"[-+−▲▼△(]?\s*(?:[₩$€¥£]\s*)?\d[\d,]*(?:\.\d+)?\s*%?" + _UNIT_SUFFIX + r"\)?"
                          r"|\d{4}[-./]\d{1,2}[-./]\d{1,2}\b.*|-?\d{1,3}:\d{2}(?::\d{2})?")
# Years, common in headers (`구분 | 2023 | 2024`). Treated as header cells even though they look like numbers.
_YEAR = re.compile(r"(?:19|20)\d{2}")
# Number of rows below a header candidate in which to look for number cells.
_HEADER_PROBE_ROWS = 5


def _sheet_text(rows: list[list[str]], across: _Across | None = None, budget: _Budget | None = None) -> str:
    """Turn the rows of a sheet (or CSV) into Markdown. When a block separated by empty rows is a new table the tables are split,
    and one-cell text blocks between or after tables (titles, notes) are kept as paragraphs (`_sheet_segments`). If there is
    nowhere to split, the whole sheet is one table as before.

    Deliberate: a single empty row alone does not split. A single table with empty rows before the total or between groups is
    common. In a report layout, the '2. 인원' table below the '1. 매출' table became data rows of the first table, so the header
    '부서 | 정원 | 현원' ended up in the columns '사업부 | 1월 | …'
    (Pinned by: test_spreadsheet.py::TestSeveralTablesInOneSheet). `across` holds the horizontal merges to fill into the data rows
    of each table (`_fill_across`). With a `budget` the blocks stop once it is used up (`_Budget`): which blocks and tables the
    sheet has is still decided on all its rows, so what is written is the front of the sheet drawn to the end.
    """
    budget = budget or _Budget(None)
    left = min((next(column for column, value in enumerate(row) if value) for row in rows if any(row)), default=0)
    segments = _sheet_segments(rows, left)
    if segments is None:
        _fill_across(rows, across)
        return join_blocks(_table_blocks(rows, across, budget))

    parts = []

    for is_table, segment in segments:
        lead = _leading_note_rows(segment, left) if is_table else len(segment)
        for row in segment[:lead]:
            parts.append(_note_text(row))
            if budget.spend(parts[-1]):
                return join_blocks(parts)
        if lead < len(segment):
            _fill_across(segment[lead:], across)
            parts.extend(_table_blocks(segment[lead:], across, budget))
            if budget.left is not None and budget.left < 0:
                break
    return join_blocks(parts)


def _table_blocks(rows: list[list[str]], across: _Across | None, budget: _Budget) -> list[str]:
    """Render one table (a block separated by empty rows). Summary cells to the right of the header row become a paragraph above
    the table (`_header_summary`), and side-by-side tables whose every row is separated by empty columns are rendered separately
    (`_side_by_side`). The blocks stop once `budget` is used up; each table is drawn with what is left of it."""
    summary, rows = _header_summary(rows)
    blocks = [summary] if summary else []
    if blocks and budget.spend(summary):
        return blocks
    # Pinned by: test_audit_spreadsheet.py::TestSheetDrawingStopsAtTheLimit
    for table in _side_by_side(rows, across):
        blocks.append(_drawn_table(_header_without_level_mark(table), budget.left))
        if budget.spend(blocks[-1]):
            break
    return blocks


def _header_row(rows: list[list[str]]) -> int | None:
    """Index of the table's header row: the first row with two or more filled cells. One-cell rows above it are title rows
    (`render_table` moves them into paragraphs above the table)."""
    return next((index for index, row in enumerate(rows) if sum(1 for value in row if value) >= 2), None)


def _is_number_or_formula(value: str) -> bool:
    text = value.strip()
    return text.startswith("=") or (_NUMBER_LIKE.fullmatch(text) is not None and _YEAR.fullmatch(text) is None)


def _header_summary(rows: list[list[str]]) -> tuple[str, list[list[str]]]:
    """If the right end of the header row — the columns that are empty in every data row below — holds a number or formula (a
    '총원 | 26' placed next to the header), detach those cells and return them as paragraph text. Otherwise return empty text and
    the rows unchanged.

    The summary value became a column name, as in '| 본부 | 팀 | 인원 | 총원 | 26 |'
    (Pinned by: test_core_sheet_layouts.py::TestSummaryCellsRightOfTheHeader). Deliberate: an empty column without a number or
    formula ('비고') and year column names ('2023') stay column names, and this applies only when the remaining header looks like a
    header (`_looks_like_header`) — the heading cells of a quotation ('수신 | … | 견적일 | 2024-03-05') are not a table.
    """
    index = _header_row(rows)
    data = [row for row in rows[index + 1:] if any(row)] if index is not None else []
    if not data:
        return "", rows

    width = _width(data)
    header = rows[index]
    extra = [value for value in header[width:] if value]
    if not any(map(_is_number_or_formula, extra)) or not _looks_like_header(tuple(header[:width]), data[:_HEADER_PROBE_ROWS]):
        return "", rows
    return " ".join(_drawn(value).strip() for value in extra), [*rows[:index], header[:width], *rows[index + 1:]]


def _side_by_side(rows: list[list[str]], across: _Across | None) -> list[list[list[str]]]:
    """If the column groups into which empty columns divide every row (header included) are each a table standing on its own
    (`_is_side_table`), cut the rows per group into several tables; otherwise `[rows]`.

    Two tables placed side by side with an empty column between them were merged into one table and their rows paired up — '김대리'
    was read as the person in charge of the Seoul branch (Pinned by: test_core_sheet_layouts.py::TestSideBySideTables).
    Deliberately narrow: every group must have two or more columns, the group's header row (`_header_row`) must have two or more
    cells that are all non-numeric text, and the data cells of the first column must contain a non-numeric name for it to be a
    table. A group with numbers only (right of a spacer column between '1월 | 2월'), a one-column group and an empty column spanned
    by a horizontal merge belong to the same table. Known accepted gap: a single table with name columns on both sides and a spacer
    column ('성명 | 부서 | | 비상연락 | 관계') is split as well — the row order is unchanged, so the pairing survives by position.
    """
    filled = [row for row in rows if any(row)]
    width = _width(filled)
    covered = {column for row in filled for first, end, _ in (across or {}).get(id(row), []) for column in range(first, end)}
    # Column by column (`zip_longest`): looked up row by row for every column, a sheet of 100,000 rows with one cell in column CV
    # took 2.6 s here
    columns = islice(zip_longest(*filled, fillvalue=""), width)
    used = [column in covered or any(values) for column, values in enumerate(columns)]
    groups: list[tuple[int, int]] = []

    for column, is_used in enumerate(used):
        if not is_used:
            continue
        if groups and groups[-1][1] == column:
            groups[-1] = (groups[-1][0], column + 1)
        else:
            groups.append((column, column + 1))
    if len(groups) < 2:
        return [rows]

    tables = [[row[start:end] for row in filled if any(row[start:end])] for start, end in groups]
    return tables if all(map(_is_side_table, tables)) else [rows]


def _is_side_table(rows: list[list[str]]) -> bool:
    """Whether one group of side-by-side tables is a table standing on its own (`_side_by_side`): two or more columns, a header of
    two or more non-numeric text cells, a non-numeric name in the first column."""
    index = _header_row(rows)
    if _width(rows) < 2 or index is None or any(map(_is_number_or_formula, filter(None, rows[index]))):
        return False
    return any(row and row[0] and not _is_number_or_formula(row[0]) for row in rows[index + 1:])


def _header_without_level_mark(rows: list[list[str]]) -> list[list[str]]:
    """Remove the indent-level mark (`_level_marked`) from the first text cell of the table's first non-empty row (the header).

    A header is not a sub-item. A header cell centred with spaces ('  구분') or given an indent format became '└ 구분'
    (Pinned by: test_core_spreadsheet.py::TestLeadingSpacesThatAreNotIndentation). The rows are not modified; a changed list is
    returned.
    """
    index = next((index for index, row in enumerate(rows) if any(row)), None)
    if index is None:
        return rows
    header = list(rows[index])
    first = next(column for column, value in enumerate(header) if value)
    mark = _LEVEL_MARK.match(header[first])
    if mark is None:
        return rows
    text = header[first]
    bare = text[mark.end():]
    if type(text) is StruckText:
        # The mark stands before the strike, or inside it when it was typed in the cell
        before, found, after = text.marked.partition(mark.group())
        if found and before in ("", "~~"):
            bare = StruckText(bare, before + after)
    header[first] = bare
    return [*rows[:index], header, *rows[index + 1:]]


def _sheet_segments(rows: list[list[str]], left: int) -> list[tuple[bool, list[list[str]]]] | None:
    """Group the blocks separated by empty rows into (is a table, rows) segments. None if there is only one segment (nowhere to
    split).

    A one-cell text block (a block of `_is_note_row` rows only) is a paragraph when a new table follows or the sheet ends, and rows
    of the table when the same table continues. A table block is a new table only when `_starts_new_table` holds.
    """
    blocks: list[list[list[str]]] = [[]]

    for row in rows:
        if any(row):
            blocks[-1].append(row)
        elif blocks[-1]:
            blocks.append([])
    blocks = [block for block in blocks if block]
    if len(blocks) < 2:
        return None

    segments: list[tuple[bool, list[list[str]]]] = []
    table: list[list[str]] | None = None
    notes: list[list[str]] = []
    # The header (first row after the leading title rows) and the column count of the current table, kept up to date as blocks
    # are added instead of being worked out again from the whole table for every block. Worked out again, a sheet of 300,000
    # one-row blocks took 226 s (Pinned by: test_audit_spreadsheet.py::TestManyEmptyRowBlocks).
    header: tuple[str, ...] = ()
    width = 0

    for block in blocks:
        if all(_is_note_row(row, left) for row in block):
            notes.extend(block)
            continue
        if table is not None and not _starts_new_table(header, width, block, left, titled=bool(notes)):
            table.extend([*notes, *block])
            width = max(width, _width(block))  # a one-cell row in between is never wider than the table
            notes = []
            continue
        if table is not None:
            segments.append((True, table))
        if notes:
            segments.append((False, notes))
        table, notes = list(block), []
        body = block[_leading_note_rows(block, left):]
        header, width = _trimmed(body[0]), _width(body)

    if table is None:
        return None
    segments.append((True, table))
    if notes:
        segments.append((False, notes))
    return segments if len(segments) > 1 else None


def _is_note_row(row: list[str], left: int) -> bool:
    """A row in which only the cell in the sheet's leftmost column (`left`) is filled and its text is not a number or formula (a
    table title, or a note such as '※ 단위: 백만원'). A total number standing alone, or a single cell in another column (a value of
    that column), is a row of the table."""
    filled = [(column, value) for column, value in enumerate(row) if value]
    if len(filled) != 1 or filled[0][0] != left:
        return False
    text = filled[0][1].strip()
    return not text.startswith("=") and _NUMBER_LIKE.fullmatch(text) is None


def _leading_note_rows(rows: list[list[str]], left: int) -> int:
    count = 0
    while count < len(rows) and _is_note_row(rows[count], left):
        count += 1
    return count


def _note_text(row: list[str]) -> str:
    return _drawn(next(value for value in row if value)).strip()


def _starts_new_table(header: tuple[str, ...], width: int, block: list[list[str]], left: int, titled: bool) -> bool:
    """Whether the block `block` after an empty row is a new table different from the preceding one (header row `header`, `width`
    columns without its leading title rows). True when the
    block's first table row (after its leading title rows) equals the preceding table's header, or when it looks like a header
    (`_looks_like_header`) and either a title precedes it (inside the block or as the one-cell block right before, `titled`) or
    the column count differs.

    Deliberate: even if it looks like a header, no split happens without a title when the column count is the same — a data row
    with text ('결시') in a number column that comes after an empty row cannot be told apart from a header. Known accepted gap: a
    text-only table (one without number columns) is split only when the headers are equal.
    """
    lead = _leading_note_rows(block, left)
    body = block[lead:]
    first = _trimmed(body[0])
    if first == header:
        return True
    if not _looks_like_header(first, body[1:1 + _HEADER_PROBE_ROWS]):
        return False
    return titled or lead > 0 or _width(body) != width


def _trimmed(row: list[str]) -> tuple[str, ...]:
    values = list(row)
    while values and not values[-1]:
        values.pop()
    return tuple(values)


def _width(rows: list[list[str]]) -> int:
    return max((len(_trimmed(row)) for row in rows), default=0)


def _looks_like_header(row: tuple[str, ...], below: list[list[str]]) -> bool:
    """A row with two or more filled cells, all non-numeric text (years count as text), where at least one of those text cells has
    a number in its column in the rows below."""
    filled = [(column, value.strip()) for column, value in enumerate(row) if value]
    if len(filled) < 2 or any(_NUMBER_LIKE.fullmatch(value) and not _YEAR.fullmatch(value) for _, value in filled):
        return False
    return any(column < len(other) and _NUMBER_LIKE.fullmatch(other[column].strip()) is not None
               for column, _ in filled for other in below)


@dataclass
class _SheetRows:
    """Sheet row number (1-based) → cell texts of the row as read. `offset` is the number of leading empty columns removed from
    the rows (`_first_used_column`)."""

    rows: dict[int, list[str]]
    offset: int = 0

    def values(self, row: int) -> list[str]:
        return self.rows.get(row) or []

    @staticmethod
    def address(row: int, column: int) -> str:
        return f"{get_column_letter(min(max(column, 1), 16384))}{row}"

    def place(self, row: int, column: int) -> str:
        """`cell C2: 제품A` — the cell address and the first text cell of that row other than that cell (one that does not look like
        a number). Tables carry no row/column numbers, so the address alone does not tell which row it is. Just the address if the
        row was not read or has no text cell."""
        values, index = self.values(row), column - 1 - self.offset
        label = next((value for position, value in enumerate(values)
                      if value and position != index and not _NUMBER_LIKE.fullmatch(value)), "")
        return f"cell {self.address(row, column)}: {label}" if label else f"cell {self.address(row, column)}"

    def target(self, row: int, column: int) -> str:
        """The text of the commented cell and the first text cell of its row: `2월: 120`. Just the cell text if that cell is the
        first text cell."""
        values, index = self.values(row), column - 1 - self.offset
        value = values[index] if 0 <= index < len(values) else ""
        label = next((cell for position, cell in enumerate(values)
                      if cell and position != index and not _NUMBER_LIKE.fullmatch(cell)), "")
        if label and next((position for position, cell in enumerate(values) if cell), index) >= index:
            label = ""  # the commented cell is the first text cell of the row
        return f"{label}: {value}" if label and value else value or label


# (row, column (1-based), author, text, replies [(author, text)])
_CellComment = tuple[int, int, str, str, list[tuple[str, str]]]


def _comment_block(comments: list[_CellComment], row_at: _SheetRows, extraction: Extraction, options: ConvertOptions) -> str:
    """Turn cell comments, in cell order (top→bottom, left→right), into `> Comment(author, cell E5, on "row text: cell text"): text`
    lines (`_notation.comment_line`).

    Comments were dropped without a warning, so review remarks could not be seen (same direction as DOCX/PPTX/HWPX comments; they
    are placed at the end of the sheet. Pinned by:
    test_spreadsheet_notes_pictures_and_times.py::TestXlsxCellComments, TestXlsCellComments). Excel writes the author as an
    `author:` line in front of the comment text, so that is removed. The text counts toward the character limit (whether it was
    exceeded is reported by `extraction.count`).
    """
    lines = []

    for row, column, author, text, replies in sorted(comments, key=lambda comment: comment[:2]):
        text = text.strip()
        if author and text.startswith(f"{author}:"):
            text = text[len(author) + 1:]
        if not text.strip():
            continue
        lines.append(comment_line(author, text, row_at.target(row, column), cell=row_at.address(row, column)))
        lines.extend(comment_line(name, reply, reply=True) for name, reply in replies if reply.strip())

    block = "\n".join(lines)
    if block:
        extraction.count(solid_length(block), options)
    return block


_CHECKED, _UNCHECKED = "☒", "☐"  # same characters as DOCX form fields, HWPX check boxes and HTML


def _fill_merges(sheet: object, rows: list[list[str]], numbers: list[int], width: int, offset: int = 0) -> _Across:
    """`numbers` holds the sheet row number of each row in rows (ascending). If the top row of a merge is not in rows there is no
    value either. `offset` is the number of leading empty columns removed from the rows (`_first_used_column`) — a merge starting
    in those columns has an empty first cell and no value to fill."""
    across: _Across = {}
    # Merges of upper rows first — a left cell filled earlier by a vertical merge also serves as the label cell of a horizontal
    # merge (`_repeat_merge`)
    for merged in sorted(sheet.merged_cells.ranges, key=lambda merged: (merged.min_row, merged.min_col)):
        top = bisect_left(numbers, merged.min_row)
        if top < len(numbers) and numbers[top] == merged.min_row and merged.min_col > offset:
            _repeat_merge(rows, top, bisect_right(numbers, merged.max_row), merged.min_col - 1 - offset,
                          min(merged.max_col - offset, width), across)
    return across


def _repeat_merge(rows: list[list[str]], top: int, bottom: int, left: int, right: int, across: _Across) -> None:
    """Repeat a vertical merge value in the rows below (`_repeat_down`), and for a horizontal merge with text to its left in the
    same row collect the spanned cells in `across`.

    `top`/`left` are 0-based; `bottom`/`right` are exclusive row/column numbers (`right` is already cut at the column limit).
    Horizontally spanned cells are not filled here — table splitting and title-row detection (`_sheet_text`) see the rows as
    before, and filling happens afterwards in data rows only (`_fill_across`).
    """
    _repeat_down(rows, top, bottom, left)
    if right <= left + 1 or top >= len(rows) or left >= len(rows[top]) or not rows[top][left] or not any(rows[top][:left]):
        return
    for row_index in range(top, min(bottom, len(rows))):
        if rows[row_index]:
            across.setdefault(id(rows[row_index]), []).append((left + 1, right, rows[top][left]))


def _repeat_down(rows: list[list[str]], top: int, bottom: int, left: int) -> None:
    """Repeat a vertical merge value in the rows below (same rule as markdown.TableGrid).

    `top`/`left` are 0-based; `bottom` is an exclusive row number. A short row that has no cells up to the merge column (XLS reads
    each row only up to that row's cells) is extended to that column — the top row has a value there, so it is within the column
    limit.
    """
    if top >= len(rows) or left >= len(rows[top]) or not rows[top][left]:
        return
    value = rows[top][left]
    for row_index in range(top + 1, min(bottom, len(rows))):
        row = rows[row_index]
        if not row:
            continue
        if left >= len(row):
            row.extend([""] * (left + 1 - len(row)))
        if not row[left]:
            row[left] = value


def _fill_across(table: list[list[str]], across: _Across | None) -> None:
    """Repeat the horizontal merge values of a table (the rows of one table split out of a sheet) over the spanned cells. Only when
    every spanned column is a column that has text in a row above (header and so on).

    A merge spanning March–April with '육아휴직' in a data row was left in the first cell only, so the other month read as blank
    (Pinned by: test_core_spreadsheet.py::TestHorizontalMergesInDataRows). Deliberately narrow: the first row of the table (header
    or title row) has no row above it and is not filled; merges that start in the leftmost column or have nothing to their left
    (table title, group name '[개발팀]') are not collected (`_repeat_merge`); and merges spanning into unnamed columns (a
    quotation's '합계금액 | 일금 … 원정' spanning into empty columns) are not filled — repeating a value in cells without a column
    name is noise. This is done after table splitting so that the filled cells do not change the shape of the table.
    """
    if not across:
        return
    named: set[int] = set()

    for row in table:
        filled = {column for column, value in enumerate(row) if value}
        for first, end, value in across.get(id(row), []):
            if not all(column in named for column in range(first, end)):
                continue
            if end > len(row):
                row.extend([""] * (end - len(row)))
            for column in range(first, end):
                row[column] = row[column] or value
        named |= filled


def _warn_once(warnings: list[str], message: str) -> None:
    if message not in warnings:
        warnings.append(message)
