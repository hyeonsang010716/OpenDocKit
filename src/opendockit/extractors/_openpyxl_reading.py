"""What is changed in openpyxl while an XLSX is read, so that one odd cell, style or part does not reject the workbook.

Importing this module replaces functions of openpyxl's readers. Each replacement behaves as the original unless this
package is reading (`_READING`, a context variable), so other use of openpyxl in the same process is unaffected.
"""

from collections.abc import Callable, Iterable, Iterator
from contextvars import ContextVar
import copy
from dataclasses import dataclass, field
from datetime import date
import math
import re
import sys

from lxml import etree
import openpyxl
from openpyxl.cell.rich_text import CellRichText
from openpyxl.cell.text import Text
from openpyxl.chartsheet import Chartsheet
from openpyxl.formula.tokenizer import Token, TokenizerError
from openpyxl.formula.translate import Translator, TranslatorError
from openpyxl.packaging import manifest as _openpyxl_manifest
from openpyxl.packaging import relationship as _openpyxl_relationship
from openpyxl.packaging.relationship import RelationshipList
from openpyxl.reader import drawings as _openpyxl_drawings_reader
from openpyxl.reader import excel as _openpyxl_excel_reader
from openpyxl.reader import workbook as _openpyxl_workbook_reader
from openpyxl.styles.cell_style import CellStyleList
from openpyxl.styles.numbers import BUILTIN_FORMATS, BUILTIN_FORMATS_MAX_SIZE
from openpyxl.utils.cell import column_index_from_string, coordinate_to_tuple, range_boundaries
from openpyxl.utils.datetime import from_excel, from_ISO8601
from openpyxl.worksheet import _reader as _openpyxl_sheet_reader
from openpyxl.worksheet._read_only import ReadOnlyWorksheet
from openpyxl.worksheet.merge import MergeCell, MergeCells
from openpyxl.xml.constants import SHEET_MAIN_NS
from openpyxl.xml.functions import iterparse as _openpyxl_iterparse

from opendockit.exceptions import DocumentTooLargeError
from opendockit.extractors._codecs import lent_by_windows
from opendockit.extractors._package import _xml_parser, named_part, parse_tree
from opendockit.extractors._sheet_format import _format_within_length, _is_date_number_format, _is_elapsed_format
from opendockit.extractors._xlsx_styles import StylesNotWritten, display_formats_only, is_number, styles_excel_takes
from opendockit.extractors._xml import (
    NAMESPACE_TOO_LONG,
    TOO_MUCH_MARKUP,
    binds_a_long_namespace,
    charge_kept_markup,
    end_of_piece,
    hides_its_namespaces,
    markup_left,
    may_declare_long,
    refuse_long_namespaces,
)


# When the value of a date-formatted cell is outside the date range (9999-12-31), openpyxl turns it into a '#VALUE!' error cell and
# emits a UserWarning per cell. Excel merely shows that cell as '####'; the value is still the number. Only while this module is
# reading an XLSX (`_RAW_OUT_OF_RANGE_SERIALS`) does the date conversion of openpyxl's sheet parser return the original number — the
# number is shown, as for XLS (`_xls_value`). It is a context variable, so other openpyxl use in the same process (other threads and
# tasks) is unaffected. Deliberate: a name in the parser's private module is swapped out. This conversion is the only place where the
# parser can see the number in the cell XML (Pinned by: test_spreadsheet.py::TestDateCellsOutsideTheDateRange). Negative serials
# are also returned as numbers instead of being converted to dates — they became not a date but a nonexistent day such as 1899-12-25.
# Whether one is shown as a time or as the original number is decided by `format_cell` (Pinned by: TestNegativeDateSerials).
_RAW_OUT_OF_RANGE_SERIALS: ContextVar[bool] = ContextVar("raw_out_of_range_serials", default=False)


def _from_excel_keeping_out_of_range(value: object, *args: object, **kwargs: object) -> object:
    if _RAW_OUT_OF_RANGE_SERIALS.get() and not kwargs.get("timedelta") and isinstance(value, (int, float)) and value < 0:
        return value
    try:
        return from_excel(value, *args, **kwargs)
    except (OverflowError, ValueError):
        if _RAW_OUT_OF_RANGE_SERIALS.get():
            return value
        raise


_openpyxl_sheet_reader.from_excel = _from_excel_keeping_out_of_range


@dataclass(frozen=True, slots=True)
class _CellPicture:
    """Value of a 'Place in cell' picture cell: the picture file path (inside the package) and its alt text.

    It is turned into text when the row is read (`_cell_text`)."""

    path: str
    alt: str | None = None


@dataclass(slots=True)
class _CellReading:
    """State that openpyxl's sheet parser uses for each cell while this module reads an XLSX (`_READING`).

    `style_count` is the number of cell formats after the styles part is applied, `rich_values` maps a cell's vm (value-metadata
    index, 1-based) → the visible text or a `_CellPicture`, and `picture_text` is the function that turns an in-cell picture into
    a placeholder (present only while a sheet is being read).
    """

    rich_values: dict[str, object] = field(default_factory=dict)
    style_count: int | None = None
    malformed: int = 0  # cells left as their raw text because they do not fit the format (blank for a shared-string index)
    unread_rich: int = 0  # in-cell picture / data-type cells whose value was not found (blank instead of the error value)
    picture_text: Callable[[_CellPicture], str] | None = None
    row_numbers: list[int] | None = None  # row numbers of the streamed sheet being read, in the order read (`_streamed_rows`)
    row_attributes: dict[str, dict[str, str]] = field(default_factory=dict)  # of the streamed sheet being read: row number → attributes
    hidden_rows: dict[int, set[int]] = field(default_factory=dict)  # `id` of a fully loaded sheet → its hidden rows, where it has any
    part_results: dict[tuple[str, ...], object] = field(default_factory=dict)  # what a part gave, kept for this workbook (`_once_per_part`)
    sheet_parts: dict[int, str] = field(default_factory=dict)  # `id` of a sheet object → path of its part (`_sheets_noting_parts`)
    # the conversion's budget of markup as it stood when the workbook was opened: what one stretch of a sheet may hold (`_SheetSource`)
    markup_room: tuple[int, int] | None = field(default_factory=markup_left)
    streamed: bool = False  # the workbook is read by streaming, which has no use for merges (`_parse_cells_and_merges`)
    unread_sheets: list[tuple[str, str]] = field(default_factory=list)  # (name, state) of sheets openpyxl passed over (`_sheets_noting_parts`)
    # number-format id → what `_cell_text` needs to know of that format, for the workbook being read (`spreadsheet._cell_style`)
    cell_styles: dict[int, object] = field(default_factory=dict)
    styles_by_id: dict[object, object] = field(default_factory=dict)  # cell-format index → the same, for streamed cells
    struck_fonts: frozenset[int] = frozenset()  # indexes of the workbook's fonts that are struck through (`spreadsheet._strike_cells`)
    struck_styles: frozenset[int] = frozenset()  # cell-format indexes with such a font, for streamed cells
    styles_reduced: bool = False  # openpyxl was given the styles reduced to their display formats (`_StylesExcelTakes`)
    formats_lost: bool = False  # and a display format was lost in that


# Deliberate: the cell interpretation of openpyxl's sheet parser (`WorkSheetParser.parse_cell`) and the place that knows the number
# of cell formats (`apply_stylesheet`) are wrapped only while this module reads an XLSX (the same context-variable approach as the
# `from_excel` replacement above, so other openpyxl use is unaffected). When the value or an attribute of a single cell broke the
# format ('1,5' or 'NaN' in a numeric cell, the boolean 'true', a non-ISO date, an out-of-range style or shared-string index),
# openpyxl rejected the whole document. Excel and LibreOffice open it. Full load and streaming both interpret cells in this one
# function, so both paths are fixed the same way
# (Pinned by: test_spreadsheet_cell_values_and_controls.py::TestOneMalformedCellValue).
_READING: ContextVar[_CellReading | None] = ContextVar("xlsx_cell_reading", default=None)
_parse_cell = _openpyxl_sheet_reader.WorkSheetParser.parse_cell
_apply_stylesheet = _openpyxl_excel_reader.apply_stylesheet
_ISO_DATE_ONLY = re.compile(r"\d{4}-\d{2}-\d{2}")


def _tolerant_parse_cell(parser: object, element: object) -> dict:
    """Call `WorkSheetParser.parse_cell`; a malformed cell becomes its raw text, an in-cell picture or data type (vm) its value."""
    reading = _READING.get()
    if reading is None:
        return _parse_cell(parser, element)
    counter = parser.col_counter
    try:
        if element.get("t") == "s" and (element.findtext(_openpyxl_sheet_reader.VALUE_TAG) or "").lstrip().startswith("-"):
            # A list takes -1 for its last item: the cell showed the last shared string of the workbook, and nothing said
            # its index points to no text (Pinned by: test_spreadsheet_cell_values_and_controls.py::
            # TestOneMalformedCellValue::test_a_shared_string_index_below_zero_points_to_no_text).
            raise IndexError
        cell = _checked(_parse_cell(parser, element))
    except (TranslatorError, TokenizerError):
        # A formula openpyxl cannot read or cannot move to this cell (a shared formula whose reference moves off the sheet).
        # It rejected the whole workbook; the cell is left blank, as when values are read (`_unresolved_formulas`)
        # (Pinned by: test_audit_spreadsheet.py::TestSharedFormulasThatCannotBeMoved).
        parser.col_counter = counter
        cell = {**_raw_cell(parser, element), "value": None, "data_type": "n"}
        cell.pop("malformed")
    except (ValueError, IndexError, TypeError, OverflowError):
        parser.col_counter = counter  # restore the column counted before the failure and count again
        cell = _raw_cell(parser, element)
        reading.malformed += cell.pop("malformed")

    # A missing cell format (out-of-range or empty index) is the default format — openpyxl rejected it with IndexError/TypeError
    # when creating the cell
    style = cell["style_id"]
    if not isinstance(style, int) or style < 0 or (reading.style_count is not None and style >= reading.style_count):
        cell["style_id"] = 0

    # 'Place in cell' picture and data-type cells are written as the `#VALUE!` error value + vm (the real value is in xl/richData).
    # A value that cannot be found is left blank
    # (Pinned by: test_spreadsheet_cell_values_and_controls.py::TestPicturesAndDataTypesPlacedInCells)
    value_metadata = element.get("vm")
    if value_metadata is not None:
        rich = reading.rich_values.get(value_metadata.strip())
        if rich is not None:
            cell["value"], cell["data_type"] = rich, "s"
        elif cell["data_type"] == "e":
            cell["value"], cell["data_type"] = None, "n"
            reading.unread_rich += 1

    # openpyxl reads only the date of an ISO date and time joined by a space ('2024-01-05 13:00:00')
    # (Pinned by: test_spreadsheet_cell_values_and_controls.py::TestIsoDateCellsWithoutAFormat)
    if element.get("t") == "d" and type(cell["value"]) is date:
        text = (element.findtext(_openpyxl_sheet_reader.VALUE_TAG) or "").strip()
        if not _ISO_DATE_ONLY.fullmatch(text):
            try:
                cell["value"] = from_ISO8601(text.replace(" ", "T", 1)) or cell["value"]
            except ValueError:
                pass
    if reading.struck_styles and cell["style_id"] in reading.struck_styles and type(cell["value"]) is str:
        inline = element.find(_openpyxl_sheet_reader.INLINE_STRING)
        if inline is not None and inline.find(_STRING_RUN) is not None:
            cell["value"] = JoinedRuns(cell["value"])
    return cell


class JoinedRuns(str):
    """The text of an inline string whose runs were not kept (a streamed sheet), in a cell with a struck font. Which of its
    characters are struck is not known, so none is marked: a valid run would read as withdrawn (Pinned by:
    test_spreadsheet_strikethrough.py::TestXlsx::test_runs_that_are_not_known_are_not_marked)."""

    __slots__ = ()


def _checked(cell: dict) -> dict:
    """The cell openpyxl parsed, or ValueError when its number cannot be shown."""
    value = cell["value"]
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError  # `1E+400` becomes infinity: it came out as 'inf', or a date format rejected the whole document with OverflowError
    if isinstance(value, int) and not isinstance(value, bool) and abs(value) > sys.float_info.max:
        # Digits without `.` or `E` are read as an int, so 400 nines passed the check above and every number format
        # (General too) rejected the whole document when turning it into a float
        # (Pinned by: test_audit_spreadsheet_fixes.py::TestIntegerTooLargeForAFloat).
        raise ValueError
    return cell


def _raw_cell(parser: object, element: object) -> dict:
    """A cell openpyxl could not interpret: if only its cell-format index is non-numeric, drop that and interpret it again. Otherwise
    use the text exactly as written in the file (the booleans 'true'/'false' become booleans; a shared-string index has no text to
    point to, so it is blank). `malformed` is the number of cells left as raw text (0 or 1)."""
    if not is_number(element.get("s", "0")):
        stripped = copy.deepcopy(element)  # small, since it is a single cell. The original element belongs to the parser, so it is left untouched
        stripped.attrib.pop("s", None)
        counter = parser.col_counter
        try:
            # The value is checked as on the first reading: with a malformed format index too, '1E400' came out as 'inf' and 400
            # digits rejected the whole workbook (Pinned by: test_audit_spreadsheet_fixes.py::TestMalformedFormatAndValue)
            return {**_checked(_parse_cell(parser, stripped)), "malformed": 0}
        except (ValueError, IndexError, TypeError, OverflowError):
            parser.col_counter = counter

    reference = element.get("r")
    try:
        if not reference:
            # `r` may be left out. openpyxl's coordinate_to_tuple raises UnboundLocalError on an empty reference, which rejected
            # the whole workbook (Pinned by: test_audit_spreadsheet_fixes.py::TestCellsWithoutAReference)
            raise ValueError
        row, column = coordinate_to_tuple(reference)
        parser.col_counter = column
    except (ValueError, TypeError, IndexError):
        parser.col_counter += 1
        row, column = parser.row_counter, parser.col_counter

    # An inline string may have only its character formatting malformed — the text is carried over as is, so it is not a cell left
    # as raw text
    # (Pinned by: test_spreadsheet_damaged_parts.py::TestMalformedTextRunProperties::test_inline_string_with_a_malformed_run_is_read_as_its_text)
    data_type = element.get("t", "n")
    inline = element.find(_openpyxl_sheet_reader.INLINE_STRING)
    style = int(element.get("s")) if is_number(element.get("s")) else 0
    if data_type == "inlineStr" and inline is not None:
        return {"row": row, "column": column, "value": _plain_string(inline), "data_type": "s", "style_id": style,
                "malformed": 0}

    text = element.findtext(_openpyxl_sheet_reader.VALUE_TAG)
    if data_type == "s" or text is None:
        value = None
    elif data_type == "b" and text.strip().lower() in ("true", "false"):
        value = text.strip().lower() == "true"
    else:
        value = text
    return {"row": row, "column": column, "value": value, "data_type": "s" if isinstance(value, str) else "n",
            "style_id": style, "malformed": 1}


_STRING_ITEM = f"{{{SHEET_MAIN_NS}}}si"
_STRING_TEXT, _STRING_RUN = f"{{{SHEET_MAIN_NS}}}t", f"{{{SHEET_MAIN_NS}}}r"


def _plain_string(element: etree._Element) -> str:
    """Just the text of a shared string `<si>` or inline string `<is>` (no formatting or phonetic `rPh`), as openpyxl `Text.content`."""
    pieces = [child.text or "" for child in element if child.tag == _STRING_TEXT]
    pieces += [run.findtext(_STRING_TEXT) or "" for run in element if run.tag == _STRING_RUN]
    return "".join(pieces)


def _single_text(element: object) -> str | None:
    """The text of a shared string `<si>` or inline string `<is>` that is one plain `<t>` and nothing else, or None for any
    other string. Most strings are like that, and for them openpyxl's readers give the text with `x005F_` removed, rich text or
    not; building openpyxl's objects for each one took about a tenth of the time a sheet of text took to read
    (Pinned by: test_spreadsheet_fast_cells.py::TestPlainStrings)."""
    if element.attrib or len(element) != 1:
        return None
    child = element[0]
    if child.tag != _STRING_TEXT or len(child):
        return None
    return child.text or ""


_parse_richtext_string = _openpyxl_sheet_reader.parse_richtext_string


def _quick_richtext_string(element: object) -> object:
    """openpyxl's `parse_richtext_string` for the inline string of a cell (`<is>`), taking a plain `<t>` straight to its text
    while this module is reading (`_single_text`)."""
    if _READING.get() is not None:
        text = _single_text(element)
        if text is not None:
            return text.replace("x005F_", "")
    return _parse_richtext_string(element)


_openpyxl_sheet_reader.parse_richtext_string = _quick_richtext_string


def _rich_or_plain(text: CellRichText) -> CellRichText | str:
    """Like openpyxl `read_rich_text`, return a string that is a single unformatted text as str."""
    if len(text) == 0:
        return ""
    return text[0] if len(text) == 1 and isinstance(text[0], str) else text


def _tolerant_string_table(original: Callable[..., list], rich: bool) -> Callable[..., list]:
    """Replace openpyxl's shared-string table readers (`read_string_table`, `read_rich_text`) only while this module is reading. When
    a character-format attribute of one string was outside the spec (`color rgb="#FF0000"`, `sz val="10,5"`), openpyxl rejected the
    whole table, and so the whole document. Excel and LibreOffice open it. Only that string drops its formatting and is read as
    text — the text is unchanged, so there is no warning
    (Pinned by: test_spreadsheet_damaged_parts.py::TestMalformedTextRunProperties). Strings already read are taken out of the
    tree, which openpyxl kept whole until the table ended (Pinned by: test_audit_spreadsheet_fixes.py::TestSheetScansKeepNoTree)."""
    def read(source: object) -> list:
        if _READING.get() is None:
            return original(source)

        _refuse_a_codec_only_windows_has(source)
        strings: list = []
        table = None  # the root `<sst>`: strings already read are removed from it, so the parsed tree does not grow with the table
        # One string, or what stands between two, is a tree like a row of a sheet: 25 million runs in one `<si>`, a
        # 4 KB file, passed 3 GB (Pinned by: test_xlsx_markup_budget.py::TestStretchOfTheSharedStrings)
        source = part_source(source)
        bounded = source if isinstance(source, _SheetSource) else None
        for event, node in _openpyxl_iterparse(_WithoutEntities(source), events=("start", "end")):
            if event == "start":
                table = node if table is None else table
                continue
            if node.tag != _STRING_ITEM:
                continue
            text = _single_text(node)
            if text is not None:
                text = text.replace("x005F_", "")  # what openpyxl's readers below give for it
            else:
                try:
                    text = _rich_or_plain(CellRichText.from_tree(node)) if rich else Text.from_tree(node).content
                except (ValueError, TypeError, IndexError, OverflowError):
                    text = _plain_string(node)
                if not rich:
                    text = text.replace("x005F_", "")  # same as openpyxl
            node.clear()
            strings.append(text)
            if table is not None and len(table) and table[-1] is node:
                del table[:]
                if bounded is not None:
                    bounded.released()
        return strings

    return read


class _StylesExcelTakes:
    """The archive as openpyxl's `apply_stylesheet` reads it, which is one part: the styles, with their alternate content
    settled (`styles_excel_takes`), or reduced to display formats where they cannot be written that way, and from the
    first time `reduced` is set."""

    def __init__(self, archive: object) -> None:
        self._archive = archive
        self.written = False  # what was given is a copy written here, with all the styles hold
        self.reduced = False
        self.formats_lost = False

    def read(self, name: str) -> bytes:
        data = self._archive.read(name)
        refuse_long_namespaces(data)
        if not self.reduced:
            try:
                taken = styles_excel_takes(data)
            except StylesNotWritten:
                self.reduced = True
            else:
                self.written = taken is not data
                return taken
        # Not charged to the budget of markup: openpyxl read these styles before, whatever they held
        styles, self.formats_lost = display_formats_only(etree.fromstring(data, parser=_xml_parser()))
        return styles

    def __getattr__(self, name: str) -> object:
        return getattr(self._archive, name)  # whatever else a later openpyxl asks of the archive


def _apply_stylesheet_noting_styles(archive: object, workbook: openpyxl.Workbook) -> None:
    """openpyxl's `apply_stylesheet` on the styles as Excel takes them.

    Deliberate: whatever is wrong with a copy written here, the styles are applied once more, reduced to display formats,
    and the workbook is read on. The parser refuses a copy (a start tag that grew past what it reads), and openpyxl an
    entry that stood in alternate content, which it passed over before: the workbook was converted, with every later
    format in the wrong place. Reading the whole workbook again from outside, as for styles openpyxl rejects by
    themselves, refused some of these: with a second defect in the workbook only one of the two was repaired, and its
    parts were charged twice to the budget of markup
    (Pinned by: test_office_alternate_content.py::TestXlsxStylesNotWritten)."""
    reading = _READING.get()
    if reading is None:
        _apply_stylesheet(archive, workbook)
        return
    styles = _StylesExcelTakes(archive)
    refused = False
    try:
        _apply_and_note(styles, workbook, reading)
    except MemoryError:
        raise
    except Exception:  # of a copy written here, any failure means: the styles as openpyxl can take them
        if not styles.written:
            raise
        refused = True
    if refused:  # out of the handler, which keeps what was made of the copy
        styles.reduced = True
        _apply_and_note(styles, workbook, reading)
    reading.styles_reduced, reading.formats_lost = styles.reduced, styles.formats_lost


def _apply_and_note(styles: _StylesExcelTakes, workbook: openpyxl.Workbook, reading: _CellReading) -> None:
    _apply_stylesheet(styles, workbook)
    reading.style_count = len(workbook._cell_styles)
    _numbers_under_literal_codes(workbook)
    _elapsed_styles_as_durations(workbook)


def _style_format(workbook: openpyxl.Workbook, index: int) -> str:
    """The number format of cell style `index` (IndexError or TypeError for a style or format id that is not defined)."""
    format_id = workbook._cell_styles[index].numFmtId
    return (BUILTIN_FORMATS.get(format_id, "General") if format_id < BUILTIN_FORMATS_MAX_SIZE
            else workbook._number_formats[format_id - BUILTIN_FORMATS_MAX_SIZE])


def _numbers_under_literal_codes(workbook: openpyxl.Workbook) -> None:
    """Have openpyxl's sheet parser keep the number of a cell whose format holds a date code only inside a literal, as the
    format is read in one pass (`_is_date_number_format`): `0\\"" screen"` is a number of inches, and openpyxl took the `s` of
    ` screen"` for seconds, so 27 came out as `1900-01-27`
    (Pinned by: test_spreadsheet.py::TestEscapedQuoteBeforeAQuotedLiteral). The same formats as `_cell_text` sees."""
    for index in list(workbook._date_formats):
        try:
            number_format = _style_format(workbook, index)
        except (IndexError, TypeError):
            continue
        if not _is_date_number_format(_format_within_length(number_format)):
            workbook._date_formats.discard(index)


def _elapsed_styles_as_durations(workbook: openpyxl.Workbook) -> None:
    """Have openpyxl's sheet parser make a duration of every date cell under an elapsed format, not only the ones it knows.

    openpyxl knows `[h]`, `[hh]`, `[m]`, `[mm]`, `[s]` and `[ss]`; a cell under `[hhh]:mm` or `[mmm]:ss` came as a date, and
    turning that date back into a serial lost the day Excel counts for its non-existent 1900-02-29: 60 under `[hhh]:mm` was
    `1416:00`, where `[h]:mm` gives `1440:00`. The duration is now made from the serial as for `[h]:mm`
    (Pinned by: test_spreadsheet.py::TestElapsedTime::test_elapsed_format_openpyxl_does_not_know_is_measured_from_the_serial).
    The same formats as `_cell_text` sees (`_format_within_length`); a format id that is not defined is left to the parser.
    """
    durations = workbook._timedelta_formats
    for index in workbook._date_formats:
        try:
            number_format = _style_format(workbook, index)
        except (IndexError, TypeError):
            continue
        if _is_elapsed_format(_format_within_length(number_format)):
            durations.add(index)


_parse_row = _openpyxl_sheet_reader.WorkSheetParser.parse_row


def _tolerant_parse_row(parser: object, row: object) -> tuple[int, list]:
    """Call `WorkSheetParser.parse_row`; when the row number is not an integer (`r="abc"`, `r="1.5"`), read it as an unnumbered row
    (the one after the previous row). Cells are placed by their own address (`r="A2"`), so nothing is lost. The whole document used
    to be rejected
    (Pinned by: TestOneMalformedCellValue::test_row_number_that_is_not_a_whole_number_is_ignored)."""
    try:
        return _consecutive(_parse_row(parser, row))
    except ValueError:
        if _READING.get() is None:
            raise
    del row.attrib["r"]
    return _consecutive(_parse_row(parser, row))


def _consecutive(parsed: tuple[int, list]) -> tuple[int, list]:
    """While a streamed sheet is being read (`_streamed_rows`), hand the row to openpyxl under the next consecutive number and
    keep the number written in the file in `_CellReading.row_numbers`. openpyxl's streaming yields an empty row for every row
    number the file skips; rows 4,999 apart never reached the 5,000-empty-row stop, so a 14 KB file with 2,000 rows made ten
    million empty rows (7.6 s, 2.6 GB). A row whose number is not above the previous one gets number 0, which openpyxl drops, as
    it dropped that row before (Pinned by: test_audit_spreadsheet.py::TestStreamedRowsFarApart)."""
    reading = _READING.get()
    if reading is None or reading.row_numbers is None:
        return parsed
    number, cells = parsed
    if number < 1 or (reading.row_numbers and number <= reading.row_numbers[-1]):
        return 0, cells
    reading.row_numbers.append(number)
    return len(reading.row_numbers), cells


_TRUE = frozenset(("1", "true", "t"))   # as openpyxl reads a true value


def hidden_row_numbers(attributes: dict[str, dict[str, str]]) -> set[int]:
    """The rows that are hidden, of the attributes openpyxl's parser keeps of rows (row number → attributes): by hand, by a
    filter or in a closed outline, which Excel writes the same."""
    return {int(number) for number, stated in attributes.items() if "hidden" in stated and stated["hidden"].lower() in _TRUE}


def _row_dimensions_noting_hidden_rows(original: Callable[..., None]) -> Callable[..., None]:
    """The settings of rows are left out as in `_skipped_while_reading`, except that a row is hidden (`_HiddenCells`)."""
    def bind(reader: object) -> None:
        reading = _READING.get()
        if reading is None:
            original(reader)
        elif found := hidden_row_numbers(reader.parser.row_dimensions):
            reading.hidden_rows[id(reader.ws)] = found

    return bind


def _skipped_while_reading(original: Callable[..., object]) -> Callable[..., object]:
    """Row and column settings such as row height and column width are not used by the conversion. They are not interpreted while
    this module is reading — a single `<col min="0">` or `<row ht="abc">` used to reject the whole document
    (Pinned by: TestOneMalformedCellValue::test_malformed_row_or_column_setting_is_ignored)."""
    def skipped(reader: object, *args: object) -> object:
        return None if _READING.get() is not None else original(reader, *args)

    return skipped


class MovedFormula:
    """A shared formula moved to one of the cells that point at it (`<f t="shared" si="0"/>`), written out only when the cell is
    read (`text`). openpyxl moves it for every such cell while loading and `_unresolved_formulas` did so for every cell up front,
    each time in time proportional to the formula: 8,000 cells pointing at one 8,000-character formula (88 KB) took 12 s (46 s
    when values were read), while the output reached the character limit after 60 rows
    (Pinned by: test_audit_spreadsheet.py::TestLongSharedFormulas). Whether the formula can be moved to the cell at all is known
    from its references (`SharedFormula.moves_off_the_sheet`), so a cell it cannot be moved to is still blank from the start."""

    __slots__ = ("_moved", "_reference", "_shared")

    def __init__(self, shared: "SharedFormula", reference: str | None) -> None:
        self._shared, self._reference = shared, reference
        self._moved: str | None = None

    def text(self) -> str | None:
        """The formula moved to the cell (`=A2+B2`), or None when it cannot be moved after all. Moved once."""
        if self._moved is None:
            try:
                self._moved = self._shared.translator.translate_formula(self._reference)
            except (TranslatorError, ValueError, TypeError, IndexError):
                return None
        return self._moved


class SharedFormula:
    """One shared formula (`si`) and the bounds of its relative references, read once from its tokens: the smallest row, and the
    smallest and largest column, that moving it shifts. openpyxl's `Translator` fails a move that takes a row to 0 or less or a
    column outside A–ZZZ; the same test is made here without moving anything."""

    __slots__ = ("translator", "_rows", "_columns", "_broken", "_empty")

    def __init__(self, translator: Translator) -> None:
        self.translator = translator
        self._rows: list[int] = []
        self._columns: list[int] = []
        self._broken = False
        self._empty: bool | None = None
        tokens = translator.get_tokens()
        if tokens and tokens[0].type != Token.LITERAL:
            for token in tokens:
                if token.type == Token.OPERAND and token.subtype == Token.RANGE:
                    self._note_range(token.value)
        self._rows = [min(self._rows)] if self._rows else []
        self._columns = [min(self._columns), max(self._columns)] if self._columns else []

    def _note_range(self, text: str) -> None:
        """`Translator.translate_range`, noting the parts it would move instead of moving them."""
        _, text = Translator.strip_ws_name(text)
        match = Translator.ROW_RANGE_RE.match(text)
        if match is not None:
            self._note_row(match.group(1))
            self._note_row(match.group(2))
            return
        match = Translator.COL_RANGE_RE.match(text)
        if match is not None:
            self._note_column(match.group(1))
            self._note_column(match.group(2))
            return
        if ":" in text:
            for piece in text.split(":"):
                self._note_range(piece)
            return
        match = Translator.CELL_REF_RE.match(text)
        if match is not None:
            self._note_column(match.group(1))
            self._note_row(match.group(2))

    def _note_row(self, text: str) -> None:
        if not text.startswith("$"):
            self._rows.append(int(text))

    def _note_column(self, text: str) -> None:
        if not text.startswith("$"):
            try:
                self._columns.append(column_index_from_string(text))
            except ValueError:
                self._broken = True

    def moves_to_nothing(self) -> bool:
        """Whether the formula, wherever it is moved, is only its `=` (a formula with no tokens). Worked out once."""
        if self._empty is None:
            self._empty = not self.translator.translate_formula()[1:]
        return self._empty

    def moves_off_the_sheet(self, reference: str | None) -> bool:
        """Whether moving the formula to the cell at `reference` fails (`Translator.translate_formula` raises TranslatorError).
        No reference moves nothing, as in `translate_formula`."""
        row_shift = column_shift = 0
        if reference:
            row, column = coordinate_to_tuple(reference)
            row_shift, column_shift = row - self.translator.row, column - self.translator.col
        if self._rows and self._rows[0] + row_shift <= 0:
            return True
        if self._columns and not (1 <= self._columns[0] + column_shift and self._columns[1] + column_shift <= _LAST_COLUMN):
            return True
        return self._broken


_LAST_COLUMN = 18_278  # ZZZ, the last column `get_column_letter` writes


def _parse_formula_moving_later(parser: object, element: object) -> object:
    """`WorkSheetParser.parse_formula`, which gives a cell pointing at a shared formula its `MovedFormula` instead of moving the
    formula there (while this module is reading). A move that would fail raises TranslatorError here, as openpyxl's does."""
    formula = element.find(_openpyxl_sheet_reader.FORMULA_TAG)
    if _READING.get() is None or formula.get("t") != "shared" or formula.get("si") not in parser.shared_formulae:
        return _parse_formula(parser, element)
    translator = parser.shared_formulae[formula.get("si")]
    known = parser.__dict__.setdefault("_opendockit_shared", {})  # translator id → its SharedFormula, for this sheet
    shared = known.get(id(translator))
    if shared is None:
        shared = known[id(translator)] = SharedFormula(translator)
    reference = element.get("r")
    if shared.moves_off_the_sheet(reference):
        raise TranslatorError("Formula out of range")
    return MovedFormula(shared, reference)


_parse_formula = _openpyxl_sheet_reader.WorkSheetParser.parse_formula
_openpyxl_sheet_reader.WorkSheetParser.parse_formula = _parse_formula_moving_later
_openpyxl_sheet_reader.WorkSheetParser.parse_cell = _tolerant_parse_cell
_openpyxl_sheet_reader.WorkSheetParser.parse_row = _tolerant_parse_row
_openpyxl_sheet_reader.WorkSheetParser.parse_column_dimensions = _skipped_while_reading(
    _openpyxl_sheet_reader.WorkSheetParser.parse_column_dimensions)
_openpyxl_sheet_reader.WorksheetReader.bind_col_dimensions = _skipped_while_reading(
    _openpyxl_sheet_reader.WorksheetReader.bind_col_dimensions)
_openpyxl_sheet_reader.WorksheetReader.bind_row_dimensions = _row_dimensions_noting_hidden_rows(
    _openpyxl_sheet_reader.WorksheetReader.bind_row_dimensions)
_openpyxl_excel_reader.apply_stylesheet = _apply_stylesheet_noting_styles
_openpyxl_excel_reader.read_string_table = _tolerant_string_table(_openpyxl_excel_reader.read_string_table, rich=False)
_openpyxl_excel_reader.read_rich_text = _tolerant_string_table(_openpyxl_excel_reader.read_rich_text, rich=True)
# For an out-of-range index openpyxl's style list prints '-99999 is out of range' to standard output and raises IndexError. That
# clutters server logs, so only the print is removed — `redirect_stdout` is process-wide and would also hide the output of concurrent
# conversions. The exception is the same (re-read by `_repaired_copies`. Pinned by:
# test_spreadsheet_damaged_parts.py::TestNamedStyleOutOfRange::test_out_of_range_style_number_prints_nothing)
CellStyleList.__getitem__ = lambda self, index: self.xf[index]


# The conversion uses only cells (`row`) and merges (`mergeCells`) from sheet XML. The rest — the table-definition list, hyperlinks,
# data validation, conditional formatting, auto filter, tab color (sheetPr), page breaks, protection, views, print settings,
# extensions — is merely parsed by openpyxl and attached to the sheet object, yet when one of those values was outside the spec
# (`dataValidation type="foo"`, `tabColor rgb="red"`, `hyperlink ref=""`) both full load and streaming rejected the whole document.
# Excel opens it (Pinned by: test_office_round44.py::TestSheetPartsTheConverterDoesNotUse). Hyperlink addresses are not converted
# (`_drawing_blocks`).
_SHEET_PARTS_LEFT_UNREAD = frozenset(
    getattr(_openpyxl_sheet_reader, name) for name in (
        "COL_TAG", "PROT_TAG", "EXT_TAG", "CF_TAG", "LEGACY_TAG", "ROW_BREAK_TAG", "COL_BREAK_TAG", "CUSTOM_VIEWS_TAG",
        "PRINT_TAG", "MARGINS_TAG", "PAGE_TAG", "HEADER_TAG", "FILTER_TAG", "VALIDATION_TAG", "PROPERTIES_TAG", "VIEWS_TAG",
        "FORMAT_TAG", "SCENARIOS_TAG", "TABLE_TAG", "HYPERLINK_TAG"))
_parse_sheet = _openpyxl_sheet_reader.WorkSheetParser.parse


class _WithoutEntities:
    """A part as expat is given it, refused when it declares an entity.

    openpyxl reads sheets and shared strings with the standard library's parser unless defusedxml is installed, which
    it is not with opendockit, and that parser expands the entities a part declares, up to a hundred times the part: one
    entity of 25,000 empty cells named 880 times, a 2.4 KB workbook, passed 3 GB, and a sheet that declared one was read
    where defusedxml was installed and a corrupted document where it was not. No workbook declares one. The bytes
    `<!ENTITY` are looked for in what is read, as it is read, in UTF-16 too; the readers that use libxml2 do not expand
    entities (Pinned by: test_xlsx_markup_budget.py::TestDeclaredEntities)."""

    __slots__ = ("_source", "_tail", "_marks")
    _MARKS = (b"<!ENTITY",)
    _WIDE_MARKS = ("<!ENTITY".encode("utf-16-le"), "<!ENTITY".encode("utf-16-be"))

    def __init__(self, source: object) -> None:
        self._source = source
        self._tail = b""
        self._marks = None

    def read(self, size: int = -1) -> bytes:
        chunk = self._source.read(size)
        if self._marks is None:
            self._marks = self._WIDE_MARKS if b"\x00" in chunk[:4] or chunk[:2] in (b"\xff\xfe", b"\xfe\xff") else self._MARKS
        seen = self._tail + chunk
        for mark in self._marks:
            if mark in seen:
                raise ValueError("The part declares an entity.")
        self._tail = seen[-16:]
        return chunk


_ASKED_READ = 1 << 16   # bytes of a part read at a time to ask about its namespaces (`_PartSource._look_at_names`)


class _PartSource:
    """A streamed part as its readers read it, refused when it binds a namespace to a name too long, as
    `_xml.refuse_long_namespaces` refuses one read whole (Pinned by: test_long_namespaces.py::TestSheets)."""

    __slots__ = ("_source", "_names_known", "_end")

    def __init__(self, source: object) -> None:
        self._source = source
        self._names_known = False   # that every name was found short enough
        self._end = None            # of the read before, for a declaration that goes on in the next

    def read(self, size: int = -1) -> bytes:
        chunk = self._source.read(size)
        if not self._names_known:
            self._look_at_names(chunk)
        return chunk

    def _look_at_names(self, chunk: bytes) -> None:
        """Where what is read may bind such a name, or cannot show it, a parser that builds nothing is given the part from
        its start, once: the text of a cell may quote a declaration."""
        before = self._end or b""
        if may_declare_long(chunk, before) or (self._end is None and hides_its_namespaces(chunk)):
            place = self._source.tell()
            self._source.seek(0)
            if binds_a_long_namespace(iter(lambda: self._source.read(_ASKED_READ), b"")):
                raise DocumentTooLargeError(NAMESPACE_TOO_LONG)
            self._source.seek(place)
            self._names_known = True
        self._end = end_of_piece(chunk, before)

    def seek(self, *args: object) -> object:
        self._end = None
        return self._source.seek(*args)

    def __getattr__(self, name: str) -> object:
        return getattr(self._source, name)


class _SheetSource(_PartSource):
    """The part of a sheet as its readers read it, refusing the workbook when one stretch of it that no reader lets go of
    holds more markup than the conversion's whole budget (`_xml.markup_budget`).

    A sheet is streamed, so it is as long as its data and is not charged. One row is a tree all the same, and so is
    whatever stands between two rows: a sheet whose one row was 25 million empty cells (100 MB of the part, a 106 KB file)
    passed 3 GB, and so would 25 million elements of any name under the root. What is read is counted as it is handed to
    the parser, a `<` a tag and a `=` an attribute as `charge_markup` counts them, and forgotten when the reader has let
    go of what it built: `row` holds the number of the last row read, which the readers that let go of every row change
    with it (`_native_rows`, `_quick_rows`), so they pay nothing a row; `_openpyxl_rows` says so itself (`released`).
    `_quick_rows` stops the forgetting once the rows have ended (`frozen`): the rest of the sheet is one stretch, of
    which only the merges of a streamed sheet are let go (`let_go`). The bytes are counted in whatever encoding the part
    is: the readers read UTF-8, and expat besides it only encodings that write a `<` as that byte (UTF-16, a code page
    that agrees with ASCII). A refusal is handed to the next reader like any other failure of the one before, so a
    sheet is refused when the last of them refuses it. The longest row of 458 real workbooks is 65,537 tags and the
    longest rest 50,009
    (Pinned by: test_xlsx_markup_budget.py::TestStretchOfASheet)."""

    __slots__ = ("_parser", "_room", "_least", "_tags", "_others", "_pending", "_bytes", "_last", "_row",
                 "by_row_number", "frozen")

    def __init__(self, source: object, parser: object, room: tuple[int, int]) -> None:
        super().__init__(source)
        self._parser = parser
        self._room = room
        self._least = min(room)
        self.by_row_number = False
        self._start()

    def _start(self) -> None:
        self._tags = self._others = 0
        self._pending: list[bytes] = []   # what was read and not counted yet
        self._bytes = 0                   # of everything read and not forgotten
        self._last = b""
        self._row = None
        self.frozen = False

    def read(self, size: int = -1) -> bytes:
        chunk = super().read(size)
        if self.by_row_number and not self.frozen and self._parser.row_counter != self._row:
            # Rows of the read before this one have been let go of. What that read held after the last of them has
            # not: all of it is kept, so the count runs high by one read and never low. Forgotten with the rows, a
            # sheet whose rows end in a read of 256 KB (the native reader's) was let 64,000 tags past the budget
            # that the reader after it refuses at.
            self._row = self._parser.row_counter
            self._tags = self._others = 0
            self._pending = [self._last]
            self._bytes = len(self._last)
        self._last = chunk
        self._pending.append(chunk)
        self._bytes += len(chunk)
        # A stretch of fewer bytes than the budgets has no more tags or attributes than they allow, and is not
        # counted: every stretch of an ordinary sheet. Counting each read cost a sheet of a million rows 0.7 %
        if self._bytes > self._least:
            self._settle()
            if self._tags > self._room[0] or self._others > self._room[1]:
                raise DocumentTooLargeError(TOO_MUCH_MARKUP)
        return chunk

    def _settle(self) -> None:
        """Count what was read and not counted yet."""
        for piece in self._pending:
            self._tags += piece.count(b"<")
            self._others += piece.count(b"=")
        self._pending.clear()

    def holds_a_read(self) -> bool:
        """Whether anything has been read since the count was last forgotten."""
        return self._bytes > 0

    def released(self) -> None:
        """Everything read so far has been let go of."""
        self._tags = self._others = self._bytes = 0
        self._pending.clear()

    def released_before_the_last_read(self) -> None:
        """Everything read before the last read has been let go of: the reader holds the root and what it has read last,
        of which the parser may have built more than it has handed over. Said where an element of the root has ended and
        every element of the root before it is gone: the rest of a sheet after its rows is parts of it one after the
        other, and counted as one stretch, 200,000 conditional formats (a workbook of 1.7 MB, read in 0.4 s and 76 MB)
        refused the workbook
        (Pinned by: test_xlsx_markup_budget.py::TestPartsAfterTheRows).

        Known accepted gap: expat, openpyxl's parser, holds reads back unparsed while it waits for the end of a long
        token, and parses them only once the input has grown enough; an element of the root that ends among them makes
        this forget reads the next element was built from. What is forgotten was counted and within the budget, so the
        tree holds less than twice it (185,000 elements at a budget of 100,000, behind an attribute of 3.8 MB). So does
        `released` at the end of a row."""
        self._tags = self._others = 0
        self._pending = [self._last]
        self._bytes = len(self._last)

    def let_go(self, elements: int = 1) -> None:
        """That many elements read after the rows have been let go of. Their attributes stay counted: taken off as
        one each, six million elements that had none paid for ten million attributes on one that followed."""
        if self._pending:
            self._settle()
        self._tags = max(0, self._tags - elements)

    def seek(self, *args: object) -> object:
        self._start()
        return super().seek(*args)


def part_source(source: object, parser: object = None) -> _PartSource:
    """The source to read a part of the workbook being read from."""
    room = _READING.get().markup_room
    return _PartSource(source) if room is None else _SheetSource(source, parser, room)


def _bounded(parser: object) -> None:
    """Put `_SheetSource` around the part `parser` reads, or `_PartSource` where the workbook is too small to count."""
    if not isinstance(parser.source, _PartSource):
        parser.source = part_source(parser.source, parser)


def _parse_cells_and_merges(parser: object) -> Iterator[tuple[int, list]]:
    """While this module is reading, make `WorkSheetParser.parse` read only cells and merges (`_SHEET_PARTS_LEFT_UNREAD`). A row
    that has been read is also taken out of the tree — openpyxl only empties it, so one empty element per row stayed in memory
    until the sheet ended (Pinned by: test_audit_spreadsheet_fixes.py::TestSheetScansKeepNoTree).

    The rows are read by the native reader where it is installed (`_native_rows`), otherwise or where it hands the part back
    by `_quick_rows`, and where that hands it back here: each gives exactly what the next one would, and each that takes over
    reads the part from its start, the rows already given being skipped."""
    reading = _READING.get()
    if reading is None:
        yield from _parse_sheet(parser)
        return

    if reading.streamed:
        reading.row_attributes = parser.row_dimensions   # filled in as the rows are read
    _bounded(parser)
    bounded = isinstance(parser.source, _SheetSource)
    given = 0
    # Formulas read as written keep state across cells (shared formulas), so those sheets stay with openpyxl's parser
    readers = [] if not parser.data_only else [
        reader for reader, used in ((_native_rows, NATIVE_ROWS and _native is not None), (_quick_rows, QUICK_ROWS)) if used]
    counts = reading.malformed, reading.unread_rich
    numbers = None if reading.row_numbers is None else len(reading.row_numbers)
    for reader in readers:
        if bounded:
            parser.source.by_row_number = True
        rows = reader(parser, reading)
        skipped = given
        try:
            for row in rows:
                if skipped:
                    skipped -= 1
                    continue
                given += 1
                yield row
            return
        except MemoryError:
            raise
        except Exception:  # noqa: BLE001 — handed back (or refused): the next reader reads the part as it always was
            pass
        finally:
            rows.close()
        # Read again from the start: what the rows read so far counted and noted is undone, as they are read again
        reading.malformed, reading.unread_rich = counts
        if numbers is not None:
            del reading.row_numbers[numbers:]
        if parser.source.seekable():  # a source that cannot be rewound was handed back before anything was read from it
            parser.source.seek(0)
        parser.row_counter = parser.col_counter = 0

    for row in _openpyxl_rows(parser, reading):
        if given:
            given -= 1
            continue
        yield row


def _native_rows(parser: object, reading: _CellReading) -> Iterator[tuple[int, list]]:
    """The rows `_quick_rows` gives, read by the native reader (`opendockit_xlsx_core`), which takes on fewer shapes still and
    hands the part back for anything else (`HandedBack`). It gives the cells; the row numbers are kept here as `parse_row`
    keeps them."""
    source = parser.source
    if type(parser.shared_strings) is not list or not _plain_prolog(source):
        raise _HandedBack
    for item in _native.sheet_rows(source, parser.shared_strings, reading.style_count, parser.date_formats,
                                   parser.timedelta_formats, _openpyxl_sheet_reader.from_excel, parser.epoch, parser.rich_text):
        if item[0] == "row":
            _, number, extra, cells = item
            parser.row_counter = number
            parser.col_counter = cells[-1]["column"] if cells else 0
            if extra is not None:
                parser.row_dimensions[str(number)] = extra
            yield _consecutive((number, cells))
        elif not reading.streamed:
            parser.merged_cells = _readable_merge_references(item[1])
        elif isinstance(source, _SheetSource):
            source.let_go(len(item[1]))  # nothing is built of the merges of a streamed sheet


def _openpyxl_rows(parser: object, reading: _CellReading) -> Iterator[tuple[int, list]]:
    """The rows of the sheet as openpyxl's parser reads them, through the replacements of this module."""
    _refuse_a_codec_only_windows_has(parser.source)
    source = parser.source if isinstance(parser.source, _SheetSource) else None
    if source is not None:
        source.by_row_number = False  # a row is let go of only where it is the last of `<sheetData>`: said below
    data = None  # `<sheetData>`: rows already read are removed from it, so the parsed tree does not grow with the sheet
    merges = None  # `<mergeCells>` of a streamed sheet: emptied the same way, as its merges are not used
    root = None
    depth = 0
    for event, element in _openpyxl_sheet_reader.iterparse(_WithoutEntities(parser.source), events=("start", "end")):
        if event == "start":
            depth += 1
            if root is None:
                root = element
            if element.tag == _openpyxl_sheet_reader.DATA_TAG and data is None:
                data = element
            elif element.tag == _openpyxl_sheet_reader.MERGE_TAG and reading.streamed:
                merges = element
            continue
        depth -= 1
        if element.tag == _MERGE_CELL_TAG and merges is not None:
            if source is not None:
                source.let_go(len(merges))  # what is deleted: a merge inside another element of `<mergeCells>` is not
            del merges[:]
            continue
        if element.tag == _openpyxl_sheet_reader.ROW_TAG:
            row = parser.parse_row(element)
            element.clear()
            if data is not None and len(data) and data[-1] is element:
                del data[:]
                if source is not None:
                    source.released()
            yield row
        elif element.tag == _openpyxl_sheet_reader.MERGE_TAG:
            # Streaming does not use merges, so they are neither kept in the tree nor turned into objects: a sheet streamed
            # because it has too many merge ranges spent 3 s and 200 MB on 490,000 of them
            # (Pinned by: test_spreadsheet.py::TestManySmallMergeRanges).
            if not reading.streamed:
                parser.merged_cells = _readable_merges(element)
            element.clear()
            merges = None
        elif element.tag in _SHEET_PARTS_LEFT_UNREAD:
            element.clear()
        if depth == 1:
            # An element of the root has ended and has been read: neither it nor any before it is used again, as
            # `_quick_rows` does not keep them either (`_SheetSource.released_before_the_last_read`)
            del root[:]
            if element is data:   # held here too, with what followed its last row
                del data[:]
            if source is not None:
                source.released_before_the_last_read()


# Whether sheets are read by the native reader and by `_quick_rows` (False leaves them to the next reader; the tests compare them).
NATIVE_ROWS = True
QUICK_ROWS = True
try:
    # The native sheet reader, installed with opendockit where a wheel exists. Without it the same rows are read, more slowly.
    import opendockit_xlsx_core as _native
except ImportError:  # pragma: no cover — depends on the platform
    _native = None


class _HandedBack(Exception):
    """`_quick_rows` leaves the sheet to openpyxl's parser."""


# Reading a sheet through openpyxl's parser took most of the time an XLSX took to convert: its pull parser hands every start and
# end of every element to Python, and every cell goes through `parse_cell` and the replacement above, about 6 µs a cell, five
# times what the value is worth. `_quick_rows` has libxml2 hand over only whole rows and reads the cells of the usual shapes
# itself; any other cell or row goes through the same functions as before, so the rows are exactly those openpyxl's parser
# gives (Pinned by: test_spreadsheet_quick_rows.py). A part it does not take on — a document type declaration (entities), an
# XML declaration other than version 1.0 in UTF-8, anything libxml2 cannot read — is left to openpyxl's parser from the start,
# which reads it as it always did.
_MERGE_CELL_TAG = f"{{{SHEET_MAIN_NS}}}mergeCell"
_ROW_TAGS = (_openpyxl_sheet_reader.ROW_TAG, _openpyxl_sheet_reader.MERGE_TAG, _MERGE_CELL_TAG, *_SHEET_PARTS_LEFT_UNREAD)
_QUICK_TAGS = (*_ROW_TAGS, _openpyxl_sheet_reader.DATA_TAG)
_CONTAINER_TAGS = frozenset((_openpyxl_sheet_reader.DATA_TAG, _openpyxl_sheet_reader.MERGE_TAG))  # `<sheetData>`, `<mergeCells>`
_XML_DECLARATION = re.compile(rb"<\?xml\s[^>]*?\?>")
_DECLARED = re.compile(rb"""(version|encoding)\s*=\s*["']([^"']*)["']""")
_ROOT_START = re.compile(rb"<(?![?!])")
_PROLOG_PEEK = 64 * 1024
_CELL_TAG = f"{{{SHEET_MAIN_NS}}}c"
_VALUE_TAG = _openpyxl_sheet_reader.VALUE_TAG
_INLINE_TAG = _openpyxl_sheet_reader.INLINE_STRING
_PLAIN_REFERENCE = re.compile(r"([A-Z]{1,3})([0-9]+)")
_TYPES_READ = frozenset(("n", "s", "str", "b", "e", "inlineStr"))


def _plain_prolog(source: object) -> bool:
    """Whether the part starts as `_quick_rows` reads it: at most an XML declaration of version 1.0 in UTF-8 before the root,
    and no document type declaration. The source is left at its start."""
    if not source.seekable():
        return False
    head = source.read(_PROLOG_PEEK)
    source.seek(0)
    root = _ROOT_START.search(head)
    if root is None or b"<!DOCTYPE" in head[:root.start()] or head.startswith((b"\xff\xfe", b"\xfe\xff")):
        return False
    declaration = _XML_DECLARATION.match(head.removeprefix(b"\xef\xbb\xbf"))
    if declaration is None:
        return True
    declared = {name.decode(): value.decode("ascii", "replace") for name, value in _DECLARED.findall(declaration.group())}
    return declared.get("version", "1.0") == "1.0" and declared.get("encoding", "utf-8").lower() in ("utf-8", "utf8")


def _refuse_a_codec_only_windows_has(source: object) -> None:
    """Raise the `LookupError` expat raises on Linux and macOS when the XML declaration of the part names an encoding whose
    codec only Windows lends Python (`lent_by_windows`).

    openpyxl's parser is expat, which reads an encoding it does not know itself through Python's codecs. A sheet or a string
    table declaring `encoding="cp20866"` was read as KOI8-R on Windows under Python 3.14 and was a corrupted document on every
    other system, and one declaring `encoding="ansi"` was read in the machine's own code page on Windows
    (Pinned by: test_codecs.py::TestSpreadsheetParts). The source is left at its start; one that cannot be rewound is not
    looked at, as `_plain_prolog` does not look at it."""
    if not getattr(source, "seekable", lambda: False)():
        return
    head = source.read(_PROLOG_PEEK)
    source.seek(0)
    declaration = _XML_DECLARATION.match(head.removeprefix(b"\xef\xbb\xbf"))
    if declaration is None:
        return
    encoding = dict(_DECLARED.findall(declaration.group())).get(b"encoding")
    if encoding is not None and lent_by_windows(encoding.decode("ascii", "replace")):
        raise LookupError("The part declares an encoding that Python has on Windows only.")


def _quick_rows(parser: object, reading: _CellReading) -> Iterator[tuple[int, list]]:
    """The rows `_openpyxl_rows` gives, read with libxml2 (see above). Raises `_HandedBack` for a part it does not take on."""
    source = parser.source
    if not _plain_prolog(source):
        raise _HandedBack
    columns: dict[str, int] = {}
    quick_cell = _quick_cell
    bounded = source if isinstance(source, _SheetSource) else None
    for _, element in etree.iterparse(source, events=("end",), tag=_QUICK_TAGS, resolve_entities=False, no_network=True,
                                      remove_comments=True, remove_pis=True):
        tag = element.tag
        if tag == _openpyxl_sheet_reader.ROW_TAG:
            number = element.get("r")
            if number is not None and not (number.isascii() and number.isdigit()):
                row = parser.parse_row(element)  # a row number openpyxl reads otherwise (`1.5`, `abc`)
            else:
                attributes = element.attrib
                parser.row_counter = int(number) if number is not None else parser.row_counter + 1
                parser.col_counter = 0
                if len(attributes) > (number is not None) + ("spans" in attributes) and \
                        {key for key in attributes if not key.startswith("{")} - {"r", "spans"}:
                    parser.row_dimensions[str(parser.row_counter)] = dict(attributes)
                row = _consecutive((parser.row_counter, [quick_cell(parser, reading, cell, columns, number)
                                                            for cell in element]))
            yield row
        elif tag == _openpyxl_sheet_reader.MERGE_TAG:
            if not reading.streamed:
                parser.merged_cells = _readable_merges(element)
        elif tag == _MERGE_CELL_TAG:
            if not reading.streamed:
                continue  # kept for `<mergeCells>`, read when it ends (a streamed sheet's are emptied as they come)
            if bounded is not None and (parent := element.getparent()) is not None \
                    and parent.tag == _openpyxl_sheet_reader.MERGE_TAG:
                bounded.let_go()  # deleted below, where it is a child of `<mergeCells>`
        elif tag == _openpyxl_sheet_reader.DATA_TAG:
            if bounded is not None:
                bounded.frozen = True  # the rows have ended: what follows is one stretch
            continue
        element.clear()
        # The elements read before it are let go only where they are rows, merges or parts of the sheet: inside a cell, an
        # `<extLst>` (which `CT_Cell` allows) or another part ends before its cell does, and letting go of what came before it
        # took the cell's `<v>`, so the cell came out empty where openpyxl's parser reads its value (Pinned by:
        # test_spreadsheet_quick_rows.py::TestSameRowsAsOpenpyxlsParser::test_a_part_inside_a_cell_leaves_the_cell_as_it_is)
        parent = element.getparent()
        if parent is not None and (parent.tag in _CONTAINER_TAGS or parent.getparent() is None):
            while element.getprevious() is not None:
                del parent[0]
            if bounded is not None and parent.getparent() is None:
                bounded.released_before_the_last_read()   # the root holds this element only, emptied
        elif bounded is not None and tag == _openpyxl_sheet_reader.ROW_TAG:
            # A row that is not let go of (inside another element, inside a cell) still changes the number of the last
            # row, by which what was read is forgotten: from here on nothing is. Rows inside a `<foo>` with 100,000
            # elements between them, a 105 KB file, passed 3 GB
            bounded.frozen = True


def _quick_cell(parser: object, reading: _CellReading, element: object, columns: dict[str, int], row_text: str | None) -> dict:
    """The cell `_tolerant_parse_cell` gives for `element`, read directly when it has one of the usual shapes; any other cell is
    read by `_tolerant_parse_cell` itself. `row_text` is the row number as written on the row, if it is one."""
    written_type = element.get("t")
    reference = element.get("r")
    style = element.get("s")
    data_type = "n" if written_type is None else written_type
    # An attribute besides r, s and t may be the value-metadata index of an in-cell picture or data type (`vm`)
    others = len(element.attrib) - (written_type is not None) - (reference is not None) - (style is not None)
    if data_type not in _TYPES_READ or element.tag != _CELL_TAG or (others and element.get("vm") is not None):
        return _tolerant_parse_cell(parser, element)
    if reference:
        # The column letters of a reference ending in the row's own number were checked when first seen
        column = columns.get(reference[:-len(row_text)]) if row_text and reference.endswith(row_text) else None
        if column is not None:
            row = parser.row_counter
        else:
            match = _PLAIN_REFERENCE.fullmatch(reference)
            if match is None:
                return _tolerant_parse_cell(parser, element)
            letters = match.group(1)
            column = columns.get(letters)
            if column is None:
                column = columns[letters] = column_index_from_string(letters)
            row = int(match.group(2))
    else:
        row, column = parser.row_counter, parser.col_counter + 1
    if style is None:
        style_id = 0
    elif style.isascii() and style.isdigit() and (reading.style_count is None or int(style) < reading.style_count):
        style_id = int(style)
    else:
        return _tolerant_parse_cell(parser, element)

    try:
        if data_type == "inlineStr":
            inline = element.find(_INLINE_TAG)
            if inline is None:
                return _tolerant_parse_cell(parser, element)
            text = _single_text(inline)
            if text is None:
                return _tolerant_parse_cell(parser, element)
            value, data_type = (text.replace("x005F_", "") if parser.rich_text else text), "s"
        else:
            value = None  # the text of the first `<v>`, as `findtext` gives it (an empty one is no value)
            for child in element:
                if child.tag == _VALUE_TAG:
                    value = child.text or None
                    break
            if value is not None:
                if data_type == "n":
                    value = float(value) if "." in value or "E" in value or "e" in value else int(value)
                    if type(value) is float and not math.isfinite(value) or \
                            type(value) is int and abs(value) > sys.float_info.max:
                        return _tolerant_parse_cell(parser, element)
                    if style_id in parser.date_formats:
                        data_type = "d"
                        value = _openpyxl_sheet_reader.from_excel(value, parser.epoch,
                                                                  timedelta=style_id in parser.timedelta_formats)
                        if type(value) is float and not math.isfinite(value):
                            return _tolerant_parse_cell(parser, element)
                elif data_type == "s":
                    if not value.isdigit():  # a sign, a blank: `_tolerant_parse_cell` says what such an index is
                        return _tolerant_parse_cell(parser, element)
                    value = parser.shared_strings[int(value)]
                elif data_type == "b":
                    value = bool(int(value))
                elif data_type == "str":
                    data_type = "s"
    except Exception:  # noqa: BLE001 — a value of another shape: `_tolerant_parse_cell` reads it as it always did
        return _tolerant_parse_cell(parser, element)
    parser.col_counter = column
    return {"row": row, "column": column, "value": value, "data_type": data_type, "style_id": style_id}


def _readable_merges(element: etree._Element) -> MergeCells:
    """Carry over from the merge list only the merges usable as a cell range (with `ref` as the only attribute). A single reversed
    range (`B3:A2`), row 0 (`A0:A2`), column name without a row (`abc`) or unknown attribute (`foo="1"`) used to reject the whole
    document. Only that merge is dropped, without a warning — the value is still in its cell
    (Pinned by: test_office_round45.py::TestMalformedMergeRange, test_core_spreadsheet.py::TestMergeReferenceWithoutRows)."""
    return _readable_merge_references((child.get("ref") or "") if child.tag == _MERGE_CELL_TAG else "" for child in element)


def _readable_merge_references(references: Iterable[str]) -> MergeCells:
    """`_readable_merges` of the `ref` of each child of the merge list ("" for a child that is not a merge)."""
    merges = []
    for reference in references:
        reference = reference.strip()
        try:
            min_col, min_row, max_col, max_row = range_boundaries(reference) if reference else (None,) * 4
        except (ValueError, TypeError):
            continue
        if None in (min_col, min_row, max_col, max_row) or not 1 <= min_col <= max_col or not 1 <= min_row <= max_row:
            continue
        merges.append(MergeCell(ref=reference))
    return MergeCells(mergeCell=merges)


# Of the parts attached to a sheet, comments, drawings (charts and pictures) and pivot tables are removed from the relationship list
# only while this module is reading, so that openpyxl does not parse them. Comments are read by `_xlsx_comments`, charts and
# pictures by `_drawing_blocks`, directly from the ZIP (`sheet._images`, `_charts` and cell comments are not used), and a pivot
# table's values are already in the cells. A single `authorId="x"` or broken XML in comments, `legendPos val="right"` in a chart, or
# missing `cacheId` in a pivot table used to reject the whole document
# (Pinned by: test_office_round43.py::TestPartsTheConverterReadsItself, test_office_round44.py)
_RELATIONS_LEFT_UNREAD = frozenset((
    _openpyxl_excel_reader.COMMENTS_NS, _openpyxl_excel_reader.SpreadsheetDrawing._rel_type,
    _openpyxl_excel_reader.TableDefinition.rel_type))
_get_dependents = _openpyxl_excel_reader.get_dependents


def _dependents_with_named_parts(archive: object, filename: str) -> object:
    """openpyxl's relationships of a part; while reading, a percent-encoded target that names no part as written is replaced by
    the part its decoded form names (`_package.named_part`). openpyxl looks a target up as written: the sheet behind
    `worksheets/sh%65et1.xml` was left out of the workbook without a warning
    (Pinned by: test_office_robustness.py::TestPercentEncodedTargets::test_xlsx_part_is_read)."""
    relations = _get_dependents(archive, filename)
    if _READING.get() is None:
        return relations

    def exists(name: str) -> bool:
        try:
            archive.getinfo(name)
        except KeyError:
            return False
        return True

    for relation in relations:
        if relation.TargetMode != "External" and relation.target and "%" in relation.target:
            relation.target = named_part(relation.target, exists)
    return relations


def _dependents_left_to_openpyxl(archive: object, filename: str) -> object:
    """The relationships of a sheet openpyxl follows. While reading, a relationship part that is not XML gives none: what a sheet
    points to (comments, drawings, form controls, pivot tables) is read by the converter or not at all, so one broken
    `sheet1.xml.rels` no longer rejects the whole workbook — `extract_xlsx` warns and leaves those parts out
    (Pinned by: test_spreadsheet_damaged_parts.py::TestDamagedSheetRelationships). The workbook's own relationships go through
    `_dependents_with_named_parts` and still reject it: without them no sheet can be found."""
    if _READING.get() is None:
        return _dependents_with_named_parts(archive, filename)
    try:
        relations = _dependents_with_named_parts(archive, filename)
    except etree.XMLSyntaxError:
        return RelationshipList()

    kept = RelationshipList()
    for relation in relations:
        if relation.Type not in _RELATIONS_LEFT_UNREAD:
            kept.append(relation)
    return kept


_openpyxl_sheet_reader.WorkSheetParser.parse = _parse_cells_and_merges
_openpyxl_excel_reader.get_dependents = _dependents_left_to_openpyxl
_openpyxl_workbook_reader.get_dependents = _dependents_with_named_parts


# The conversion uses only the title (`metadata["title"]`) from the document properties. When openpyxl could not read a single
# created date, printed date or custom property value (the date-only `2024-01-05` that W3CDTF allows, `0000-00-00T00:00:00Z`, `abc`
# in a `vt:i4`, broken XML) it rejected the whole document. A DOCX or PPTX with the same core.xml was read. While reading, custom
# properties are not read, and when the document properties cannot be read only the title is looked up directly (no warning, same as
# `_package.core_properties` for DOCX/PPTX. Pinned by: test_office_round45.py::TestDocumentPropertiesTheConverterDoesNotNeed).
_read_properties = _openpyxl_excel_reader.ExcelReader.read_properties
_CORE_TITLE = "{http://purl.org/dc/elements/1.1/}title"


def _properties_or_title(reader: _openpyxl_excel_reader.ExcelReader) -> None:
    if _READING.get() is None:
        _read_properties(reader)
        return

    try:
        _read_properties(reader)
    except (ValueError, TypeError, SyntaxError, AttributeError, OverflowError):
        try:
            root = parse_tree(reader.archive.read(_openpyxl_excel_reader.ARC_CORE))
        except etree.XMLSyntaxError:
            return
        reader.wb.properties.title = root.findtext(_CORE_TITLE)


def _chartsheet_without_parts(reader: _openpyxl_excel_reader.ExcelReader, sheet: object, rel: object) -> None:
    """While reading, a chart sheet only gets its name put in the sheet list. openpyxl reads view/print settings and the drawing
    relationship from chart sheet XML, but the chart is read by `_drawing_blocks` directly from the ZIP. On a chart sheet without a
    relationships file (.rels) (one openpyxl created without a chart) openpyxl raised AttributeError and the whole document was
    rejected (Pinned by: test_office_round45.py::TestChartSheetWithoutRelationships)."""
    if _READING.get() is None:
        _read_chartsheet(reader, sheet, rel)
        return

    chartsheet = Chartsheet(parent=reader.wb)
    chartsheet.title = sheet.name
    chartsheet.sheet_state = sheet.state  # as openpyxl does for a worksheet; its own read leaves a chart sheet visible
    reader.wb._add_sheet(chartsheet)


_read_chartsheet = _openpyxl_excel_reader.ExcelReader.read_chartsheet


def _sheets_noting_parts(parser: _openpyxl_workbook_reader.WorkbookParser) -> Iterator[tuple[object, object]]:
    """openpyxl's walk over the workbook's sheet list (`WorkbookParser.find_sheets`); while reading, every sheet object the reader
    adds for an entry is noted with the path of that entry's part (`_CellReading.sheet_parts`).

    A fully loaded sheet does not know its part, so it was looked up by its name in workbook.xml. openpyxl renames a sheet whose
    name repeats another one (case ignored: `Data`, `data` → `Data`, `data1`), so the renamed sheet found no part (no pictures,
    charts or comments) or the part of another sheet, and the hidden state of one went to both
    (Pinned by: test_audit_spreadsheet.py::TestSheetsWithTheSameName). An entry that adds no sheet is one whose part openpyxl did
    not find; it is noted with its state (`_CellReading.unread_sheets`) so that the sheet is not gone without a word
    (Pinned by: test_spreadsheet.py::TestMissingPartRelationships::test_sheet_whose_part_is_missing_is_named)."""
    reading = _READING.get()
    for sheet, rel in _find_sheets(parser):
        count = len(parser.wb._sheets)
        yield sheet, rel
        if reading is not None and len(parser.wb._sheets) > count:
            reading.sheet_parts[id(parser.wb._sheets[-1])] = str(rel.target)
        elif reading is not None:
            reading.unread_sheets.append((str(sheet.name), str(sheet.state or "visible")))


_find_sheets = _openpyxl_workbook_reader.WorkbookParser.find_sheets


# The pivot caches of a workbook (the source data of its pivot tables, kept a second time) are not read while this module is
# reading. openpyxl asks for them at every sheet, whether the sheet has a pivot table or not, and turns each definition and
# its records into objects; the conversion uses none of it - a pivot table's values are in the cells, and its part is already
# taken off the sheet's relationships (`_RELATIONS_LEFT_UNREAD`). One element openpyxl cannot read there rejected the whole
# workbook: `<fieldGroup><discretePr>`, which Excel writes for a field grouped by hand
# (Pinned by: test_spreadsheet_pivot_caches.py::TestPivotCachesAreNotRead).
_pivot_caches = _openpyxl_workbook_reader.WorkbookParser.pivot_caches


def _no_pivot_caches_while_reading(parser: _openpyxl_workbook_reader.WorkbookParser) -> dict:
    return {} if _READING.get() is not None else _pivot_caches.fget(parser)


# A streamed sheet looks for `<dimension>` when it is opened (`ReadOnlyWorksheet._get_size`). Without one, openpyxl's search runs to
# the end of `<sheetData>`, so the whole sheet was parsed once for nothing: a 13 MB workbook (600,000 rows) took 16.7 s instead of
# 3.7 s. The range is discarded before the rows are read anyway (`reset_dimensions`, `_streamed_rows`), so while this module is
# reading it is not looked for (Pinned by: test_audit_spreadsheet_fixes.py::TestStreamedSheetWithoutADimension).
_get_streamed_size = ReadOnlyWorksheet._get_size


def _size_unless_reading(sheet: ReadOnlyWorksheet) -> None:
    if _READING.get() is None:
        _get_streamed_size(sheet)


# openpyxl builds a tree of each of these parts whole: the content types, the core properties, the workbook and its
# relationships, the relationships of a sheet; and would of the comments, drawings and charts it is
# kept from while this module reads (`_RELATIONS_LEFT_UNREAD`). Each is charged to the conversion's budget
# of markup before it is parsed, where it is parsed, whatever the package calls the part: a workbook of 106 KB with one
# such part of 100 MB of empty elements passed 3 GB. Not the stylesheet, which has a bound of its own that reduces it
# and does not refuse the workbook (`spreadsheet._stylesheet_too_large`); not the sheets and the shared strings, which are
# streamed (Pinned by: test_xlsx_markup_budget.py)
def _charged(original: Callable[..., object]) -> Callable[..., object]:
    def fromstring(source: object, *args: object, **kwargs: object) -> object:
        if _READING.get() is not None and isinstance(source, (bytes, bytearray, str)):
            charge_kept_markup(source if not isinstance(source, str) else source.encode("utf-8", "surrogatepass"))
        return original(source, *args, **kwargs)

    return fromstring


for _module in (_openpyxl_excel_reader, _openpyxl_workbook_reader, _openpyxl_drawings_reader, _openpyxl_relationship, _openpyxl_manifest):
    _module.fromstring = _charged(_module.fromstring)
ReadOnlyWorksheet._get_size = _size_unless_reading
_openpyxl_excel_reader.ExcelReader.read_properties = _properties_or_title
_openpyxl_excel_reader.ExcelReader.read_custom = _skipped_while_reading(_openpyxl_excel_reader.ExcelReader.read_custom)
_openpyxl_excel_reader.ExcelReader.read_chartsheet = _chartsheet_without_parts
_openpyxl_workbook_reader.WorkbookParser.find_sheets = _sheets_noting_parts
_openpyxl_workbook_reader.WorkbookParser.pivot_caches = property(_no_pivot_caches_while_reading)
