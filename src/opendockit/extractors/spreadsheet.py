"""XLSX → one Markdown table per sheet, with the pictures, charts, text boxes, comments and form controls of the sheet."""

from bisect import bisect_right
import codecs
from collections import Counter, deque
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
import html
from io import BytesIO
from itertools import islice
import re
import zipfile
from zipfile import BadZipFile

from lxml import etree
import openpyxl
from openpyxl.cell.read_only import ReadOnlyCell
from openpyxl.cell.rich_text import CellRichText, TextBlock
from openpyxl.chartsheet import Chartsheet
from openpyxl.formula.tokenizer import TokenizerError
from openpyxl.formula.translate import Translator, TranslatorError
from openpyxl.styles.numbers import BUILTIN_FORMATS
from openpyxl.utils.cell import coordinate_to_tuple, range_boundaries
from openpyxl.utils.datetime import from_excel, to_excel
from openpyxl.utils.exceptions import InvalidFileException
from openpyxl.worksheet.formula import ArrayFormula, DataTableFormula

from opendockit._compat import sum
from opendockit.exceptions import CorruptedDocumentError, DocumentTooLargeError, UnsupportedFormatError
from opendockit.extractors._codecs import portable_codec
from opendockit.extractors._inline import SUBSCRIPT, SUPERSCRIPT, mark_script, resolve_scripts
from opendockit.extractors._moves import take_out
from opendockit.extractors._notation import chars_left
from opendockit.extractors._openpyxl_reading import (
    _RAW_OUT_OF_RANGE_SERIALS,
    _READING,
    _TRUE,
    JoinedRuns,
    MovedFormula,
    SharedFormula,
    _CellPicture,
    _CellReading,
    _SheetSource,
    hidden_row_numbers,
    part_source,
)
from opendockit.extractors._package import (
    ZIP_MEMBER_ERRORS,
    decimal_int,
    main_part_types,
    members_named_as_referenced,
    named_part,
    parse_tree,
    transitional_package,
    workbook_properties,
)
from opendockit.extractors._sheet_format import (
    _ELAPSED_FORMAT,
    _format_value,
    _format_within_length,
    _is_elapsed_format,
    _is_weekday_only,
    _shows_date,
    format_cell,
)
from opendockit.extractors._sheet_layout import (
    _MAX_MERGED_CELLS,
    _Across,
    _append_sheet,
    _collect_rows,
    _comment_block,
    _fill_merges,
    _GridForms,
    _level_marked,
    _SheetRows,
    _until_long_empty_gap,
    marked_run,
    struck_text,
)
from opendockit.extractors._xlsx_parts import (
    _RELATIONSHIP_ID,
    _RELATIONSHIPS,
    _SPREADSHEET_MAIN,
    _STRICT_SPREADSHEET_MAIN,
    _cell_picture_text,
    _drawing_blocks,
    _picture_reference_bytes,
    _related,
    _relations_damaged,
    _rich_values,
    _workbook_path,
    _xlsx_comments,
    _xlsx_people,
)
from opendockit.extractors._xlsx_styles import display_formats_only, is_format_id, is_number, number_formats_stylesheet
from opendockit.extractors._xml import look_at_parts_once, markup_within
from opendockit.models import ConvertOptions, Extraction, name_in_warning, quiet_warnings


# When the sheet XML (uncompressed) totals at most this size, the workbook is fully loaded. Only a full load carries merged-cell
# information; workbooks with many cells are streamed (read_only) to protect memory (fully loading a 130k-row, 60MB sheet takes
# 3.6s and 570MB).
# Deliberate: the split is by sheet XML size, not file size. A workbook with pictures is large because of the pictures, so splitting
# by file size sent it to streaming even with only a few rows of cells, losing merges and pictures
# (Pinned by: test_image.py::test_xlsx_that_is_large_only_because_of_its_picture_keeps_merges_and_picture).
_FULL_LOAD_MAX_SHEET_BYTES = 20 * 1024 * 1024


# In a full load openpyxl turns the pivot caches the workbook points to (definition + records) entirely into objects. The conversion
# does not use those values, yet a 2.8MB file with 9MB of records took 14s and 1.5GB (its sheet XML was 18MB, so the size threshold
# did not catch it). When the uncompressed sizes total more than this, the workbook is streamed, which does not read pivot caches
# (1MB ≈ 1.5s). Since the caches are not read in a full load either (`_openpyxl_reading._no_pivot_caches_while_reading`)
# the rule is kept for what it saves on the sheet: that file streamed takes 1.4 s and 409 MB, read in full 2.7 s and 658 MB,
# and of 472 workbooks none converts differently without the rule
# (Pinned by: test_office.py::TestReportedGaps::test_xlsx_with_a_large_pivot_cache_is_streamed).
_MAX_PIVOT_CACHE_BYTES = 1024 * 1024
_PIVOT_CACHE_DEFINITION = "/pivotCacheDefinition"
# Upper bound on the number of merge ranges in a full load, beside the bound on the cells they cover (`_MAX_MERGED_CELLS`). openpyxl
# also spends about 40 µs on each range whatever its size (it creates the range and sets borders on its edge cells): 100,000
# one-cell merges, which cover only 100,000 cells, took 4 s and 490,000 of them 20 s and 558 MB. Above the bound the workbook is
# streamed, as above the cell bound. 50,000 ranges take about as long as the slowest full load the cell bound lets through (one
# merge of 500,000 cells, about 2 s) (Pinned by: test_spreadsheet.py::TestManySmallMergeRanges).
_MAX_MERGE_RANGES = 50_000
# Merge ranges in sheet XML (`<mergeCell ref="A1:B2"/>`). An element name cannot be written another way in XML, but an attribute
# value can vary in quotes, whitespace and character references, so attributes are skipped one at a time to find ref, and the value
# is decoded with html.unescape. Hyperlink ranges are not counted: they are not parsed while reading (`_SHEET_PARTS_LEFT_UNREAD`),
# so they cost nothing, and counting them streamed the sheet and lost its merges
# (Pinned by: test_office.py::TestXlsx::test_huge_hyperlink_range_is_read_without_expanding_it).
_MERGE_REF = re.compile(rb"<(?:[\w.-]+:)?mergeCell\b(?:\s+[\w:.-]+\s*=\s*(?:\"[^\"]*\"|'[^']*'))*?\s+ref\s*=\s*(?:\"([^\"]*)\"|'([^']*)')")


# Formula cells (<f>) in sheet XML, and formula cells stored together with their computed result (<v>value</v>).
# The inside of a tag never runs past the next `<` (`[^<>]*`, in these patterns and in `_VIEW_SETTINGS`, `_SHEET_STATE` and
# `_CONTROL_ELEMENT`): with `[^>]*` every unclosed tag was scanned to the end of the part, so a 4.7 KB file whose sheet is `<c `
# 80,000 times took 50 s (Pinned by: test_audit_spreadsheet.py::TestUnclosedTagsInSheetXml).
_FORMULA = re.compile(rb"<(?:\w+:)?f[\s>/]")
_FORMULA_WITH_RESULT = re.compile(rb"(?:</(?:\w+:)?f>|<(?:\w+:)?f\b[^<>]*/>)\s*<(?:\w+:)?v>[^<]")
# A formula cell stored without a result: no `<v>` after the formula, or an empty one. A formula computed to an empty string
# (`t="str"` with an empty `<v>`) does have a result.
_FORMULA_WITHOUT_RESULT = re.compile(
    rb"<(?:\w+:)?c\b(?![^<>]*\bt\s*=\s*[\"']str[\"'])[^<>]*>\s*<(?:\w+:)?f\b(?:[^<>]*/>|[^<>]*>[^<]*</(?:\w+:)?f>)\s*"
    rb"(?:<(?:\w+:)?v\s*/>|<(?:\w+:)?v>\s*</(?:\w+:)?v>)?\s*</(?:\w+:)?c>")


def extract_xlsx(data: bytes, options: ConvertOptions) -> Extraction:
    # The UserWarning openpyxl emits for each part it cannot read (data validation and conditional formatting of the Excel x14
    # extension, no default style, etc.) is suppressed only while reading. Notices irrelevant to the conversion result cluttered the
    # caller's stderr. Streaming (read_only) emits them while rows are being read, so the whole extraction is wrapped, not just the
    # load. Afterwards the warning settings are unchanged — `models.quiet_warnings` instead of the thread-unsafe catch_warnings
    # (Pinned by: test_core_spreadsheet.py::TestOpenpyxlWarnings).
    token = _RAW_OUT_OF_RANGE_SERIALS.set(True)
    look_at_parts_once()
    reading = _READING.set(_CellReading())
    try:
        with quiet_warnings((UserWarning, r"openpyxl\.")):
            return _extract_xlsx(data, options)
    finally:
        _READING.reset(reading)
        _RAW_OUT_OF_RANGE_SERIALS.reset(token)


def _extract_xlsx(data: bytes, options: ConvertOptions) -> Extraction:  # noqa: C901
    # Parts stored in another case than their references name them are read under those names: openpyxl and the part readers
    # look a part up as named (Pinned by: test_office_robustness.py::TestTargetInAnotherCase::test_xlsx_parts_in_another_case).
    data = members_named_as_referenced(data) or data
    # A workbook Excel saved as 'Strict Open XML Spreadsheet' differs in its namespaces and relationship types only: it is read
    # from a copy that uses the Transitional names, as a Strict DOCX is (`_package.transitional_package`). A package that names
    # its workbook with the Transitional type too is read as it is. Where the copy cannot be made, or its workbook still has the
    # Strict name, the advice to save the file again is given as before (`_without_repeated_sheets`)
    # (Pinned by: test_spreadsheet.py::TestStrictOpenXmlWorkbook).
    strict, transitional = main_part_types(data)
    if strict and not transitional:
        try:
            data = transitional_package(data)
        except ZIP_MEMBER_ERRORS:
            pass
    data, repeated = _without_repeated_sheets(data)
    with zipfile.ZipFile(BytesIO(data)) as archive:
        # A workbook whose parts are fewer bytes together than the budget of markup has tags left needs no count
        # (Pinned by: test_xlsx_markup_budget.py::TestWorkbookTooSmallToCount)
        if markup_within(sum(info.file_size for info in archive.infolist())):
            _READING.get().markup_room = None
        # openpyxl reads the sheets the workbook's sheet list points to through relationships, wherever they are stored. Looking
        # only under `xl/worksheets/`, a sheet at `xl/ws/sheet1.xml` dodged every check below: one merge A1:CV20000 was fully
        # loaded (9 s, 1.5 GB) (Pinned by: test_audit_spreadsheet.py::TestSheetStoredAtAnotherPath).
        listed = _listed_sheet_parts(archive)
        # Only sheet XML counts: relationship parts and other files kept under `xl/worksheets/` are not sheets, yet they were
        # counted toward the size threshold and scanned for formulas and merges
        # (Pinned by: test_audit_spreadsheet_fixes.py::TestOnlySheetPartsAreMeasured).
        sheets = [info for info in archive.infolist()
                  if info.filename in listed or _is_sheet_xml_name(info.filename)]
        sheet_names = [info.filename for info in sheets]
        large = sum(info.file_size for info in sheets) > _FULL_LOAD_MAX_SHEET_BYTES
        # In a full load openpyxl decompresses a picture again for every reference (a 56KB file pointing to one picture 40 times used
        # 1.2GB) and creates a cell object for every position a merge covers (a 4.8KB file with one merge used 800MB). When that
        # much exceeds the limit, the workbook is streamed, which reads each picture once and does not read merges. Many small
        # merge ranges cost as much as one large one (`_MAX_MERGE_RANGES`)
        # (Pinned by: test_image.py::TestResourceBounds::test_xlsx_picture_referenced_many_times_is_read_once,
        # test_xlsx_picture_reference_count_cannot_be_dodged, test_office.py::TestXlsx::test_huge_merged_range_is_read_without_expanding_it,
        # test_spreadsheet.py::TestManySmallMergeRanges).
        read_only = (large or _picture_reference_bytes(archive) > options.max_uncompressed_bytes
                     or _too_many_merges(archive, sheet_names)
                     or _pivot_cache_bytes(archive) > _MAX_PIVOT_CACHE_BYTES)
        # A workbook large enough for its sheet XML to be big was saved by Excel, so it contains results. The sheet XML is not
        # scanned a second time. Small workbooks that are streamed because of pictures or merges are checked
        # (Pinned by: test_office.py::TestXlsx::test_formula_check_still_runs_when_pictures_force_streaming).
        formulas_only, unresolved = (False, set()) if large else _formulas_without_results(archive, sheet_names)
        # A 0 written in the result slot by a library that does not calculate is not a result. Sheets are scanned only when the
        # producing program's mark is present, so this is checked even when the sheet XML is large — libraries that write big
        # export files (POI SXSSF) produce exactly this shape.
        placeholder_zeros = (not formulas_only and _written_without_calculation(archive)
                             and _only_zero_results(archive, sheet_names))
        formulas_only = formulas_only or placeholder_zeros
        reading = _READING.get()
        reading.streamed = read_only
        reading.rich_values = _rich_values(archive, set(archive.namelist()))
        styles_too_large = _stylesheet_too_large(archive)
    styles_reduced = formats_lost = formats_cut = False
    if styles_too_large:
        data, formats_cut = _with_bounded_number_formats(data)
    try:
        # rich_text: read superscript/subscript/strikethrough on part of the characters in a cell (streaming gives those of
        # shared strings, and plain text for inline ones).
        workbook = _load_workbook(BytesIO(data), read_only=read_only, data_only=not formulas_only, rich_text=True)
    except (InvalidFileException, BadZipFile) as exc:
        raise CorruptedDocumentError("The XLSX document structure could not be read.") from exc
    except KeyError as exc:
        # The part itself is missing (e.g. a sheet the workbook points to). openpyxl does not follow a sheet's table, hyperlink and
        # drawing relationships while reading (`_SHEET_PARTS_LEFT_UNREAD`, `_RELATIONS_LEFT_UNREAD`), so a broken relationship does
        # not end up here — broken pictures and charts are left out by `_drawing_blocks` with a warning
        # (Pinned by: test_spreadsheet.py::TestMissingPartRelationships)
        raise CorruptedDocumentError("The XLSX document structure could not be read.") from exc
    except (TypeError, ValueError, IndexError, OverflowError) as exc:
        # openpyxl rejects a stylesheet that violates the spec with TypeError (empty <fill>, unknown attribute), ValueError (a value
        # outside the allowed list — wrapped as 'could not read stylesheet'), IndexError (a missing font/fill/border index in a
        # named style) or OverflowError (fillId/xfId above 2³¹). Instead of telling them apart by message,
        # read once more with a stylesheet reduced to display formats. Only the styles changed, so if it succeeds the cause was the
        # styles, and if it fails again the document is rejected with the first exception
        # (Pinned by: test_spreadsheet.py::TestDamagedStylesheet, test_spreadsheet_damaged_parts.py::TestNamedStyleOutOfRange).
        # If that is still rejected, read a copy without the view/print settings the result does not use (`_repaired_copies`).
        workbook = None

        for copy, styles_reduced, formats_lost in _repaired_copies(data):
            try:
                workbook = _load_workbook(BytesIO(copy), read_only=read_only, data_only=not formulas_only, rich_text=True)
            except (MemoryError, DocumentTooLargeError):
                raise  # keep the cause so the server can report 'document too large' (docs/server.md, resource limits)
            except Exception:  # noqa: BLE001 — any failure means: try the next repaired copy
                continue
            data = copy
            break
        if workbook is None:
            raise CorruptedDocumentError("The XLSX document structure could not be read.") from exc

    if reading.styles_reduced:  # where they are applied, for what stands in their alternate content
        styles_reduced, formats_lost = True, formats_lost or reading.formats_lost
    extraction = Extraction()
    if repeated:
        extraction.warnings.append("The workbook points to the same sheet more than once, so it was read only once.")
    # openpyxl passes over a sheet whose part is not in the file, so its whole content was gone without a word (a hidden one is
    # left out anyway) (Pinned by: test_spreadsheet.py::TestMissingPartRelationships::test_sheet_whose_part_is_missing_is_named).
    for name, state in reading.unread_sheets:
        if state == "visible" or options.include_hidden_sheets:
            extraction.warnings.append(f"Sheet '{name_in_warning(name)}' was left out because its part is missing from the file.")
    if styles_too_large:
        extraction.warnings.append("The workbook's style table is unusually large, so only number and date display formats were read."
                                   + (" Some display formats could not be kept, so dates and amounts may appear as numbers."
                                      if formats_cut else ""))
    if styles_reduced:
        extraction.warnings.append("Some cell style information is corrupted, so some display formats could not be read. "
                                   "Dates and amounts may appear as numbers."
                                   if formats_lost else
                                   "Some cell style information is corrupted, so only number and date display formats were kept.")
    pictures: dict[str, bytes] = {}  # picture file path → content. The same picture is read only once, even across sheets
    if placeholder_zeros:
        extraction.warnings.append("All formula results are stored as 0 (the file was made by a program that does not calculate), "
                                   "so the formulas were copied as written "
                                   "(opening and re-saving the file in Excel converts them to values).")
    elif formulas_only:
        extraction.warnings.append("Formula results are not stored in the file, so the formulas were copied as written "
                                   "(opening and re-saving the file in Excel converts them to values).")
    forms = _GridForms(extraction, options)
    try:
        with zipfile.ZipFile(BytesIO(data)) as archive:
            names = set(archive.namelist())
            people = _xlsx_people(archive, names)
            stated = workbook_properties(archive)
            reading.picture_text = lambda picture: _cell_picture_text(picture, archive, names, pictures, extraction, options)
            # Chart sheets (Excel F11) are not in `workbook.worksheets`, so a workbook whose source sheet is hidden gave an empty
            # result. They are kept in sheet order (Pinned by: test_spreadsheet.py::TestChartSheets). `workbook[name]` scans the
            # sheets on every lookup, which is quadratic in the sheet count, so the list is used
            for sheet in workbook._sheets:
                if sheet.sheet_state != "visible" and not options.include_hidden_sheets:
                    extraction.warnings.append(f"Hidden sheet '{name_in_warning(sheet.title)}' was excluded.")
                    continue

                path = str(getattr(sheet, "_worksheet_path", None) or reading.sheet_parts.get(id(sheet), "")).lstrip("/")
                # A broken relationship part of the sheet leaves out only what it leads to; the cells are read
                # (Pinned by: test_spreadsheet_damaged_parts.py::TestDamagedSheetRelationships)
                if _relations_damaged(archive, names, path):
                    extraction.warnings.append(f"The relationship part of sheet '{name_in_warning(sheet.title)}' is corrupted, so its comments, "
                                               "pictures, charts and form controls were left out.")
                if isinstance(sheet, Chartsheet):
                    _append_sheet(extraction, sheet.title, [], _drawing_blocks(archive, names, path, pictures, extraction, options))
                    if extraction.exceeded:
                        break
                    continue

                # The column limit counts from the first used column (`_first_used_column`). Streamed sheets and sheets with
                # formula cells lacking a value count from column A (known accepted gap)
                offset = 0 if read_only or path in unresolved else _first_used_column(sheet)
                cells = (_streamed_rows(sheet, options.max_sheet_cols) if read_only
                         else _loaded_rows(sheet, options.max_sheet_cols, offset))
                if path in unresolved and not formulas_only:
                    formulas = _unresolved_formulas(archive.read(path), options.max_sheet_cols)
                    cells = _with_formulas(cells, formulas, sheet.title, extraction.warnings)
                if read_only:
                    cells = _until_long_empty_gap(cells, sheet.title, extraction.warnings)
                room = chars_left(extraction, options)
                numbers: list[int] = []  # which row of the sheet each row in rows is (for filling merges)
                rows = _collect_rows(_noting_numbers(cells, numbers), options, sheet.title, extraction)
                forms.hidden.count(sheet.title, rows, _hidden_rows(sheet, numbers, reading, read_only),
                                   _hidden_columns(archive, path, offset))
                across: _Across = {}
                if not read_only:
                    across = _fill_merges(sheet, rows, numbers, options.max_sheet_cols, offset)
                row_at = _SheetRows(dict(zip(numbers, rows, strict=False)), offset)  # text of the row a picture or comment sits on
                if not read_only:
                    rows = _with_blank_gaps(rows, numbers)

                drawn = [] if extraction.exceeded else _drawing_blocks(archive, names, path, pictures, extraction, options,
                                                                       row_at)
                if not extraction.exceeded:
                    drawn.append(_sheet_comments(archive, names, path, people, sheet.title, row_at, extraction, options))
                _append_sheet(extraction, sheet.title, rows, drawn, across, room, options)
                if extraction.exceeded:
                    break
                if not read_only and path not in unresolved:
                    _look_for_a_grid(forms, archive, path, sheet, rows, offset, drawn)
        forms.settle()
        forms.hidden.warn()
    finally:
        reading.picture_text = None
        workbook.close()

    if reading.malformed:
        extraction.warnings.append(f"{reading.malformed:,} malformed cell value(s) were copied as the text written in the file "
                                   "(a shared-string index that points to no text is left blank).")
    if reading.unread_rich:
        extraction.warnings.append(f"{reading.unread_rich:,} in-cell picture or data-type value(s) could not be found and were left blank.")
    extraction.metadata["sheet_count"] = str(len(extraction.sections))
    if workbook.properties.title:
        extraction.metadata["title"] = workbook.properties.title
    extraction.metadata.update(stated)
    return extraction


def _sheet_comments(archive: zipfile.ZipFile, names: set[str], path: str, people: dict[str, str], title: str, row_at: _SheetRows,
                    extraction: Extraction, options: ConvertOptions) -> str:
    """The comment lines of one sheet (`_comment_block`), with a warning for comments that could not be read."""
    comments, damaged, left_out = _xlsx_comments(archive, names, path, people)
    if damaged:
        extraction.warnings.append(
            f"The cell comment part of sheet '{name_in_warning(title)}' is corrupted, so its comments could not be read.")
    if left_out:
        extraction.warnings.append(f"The cell comments of sheet '{name_in_warning(title)}' were left out "
                                   "because they hold too much markup to read.")
    return _comment_block(comments, row_at, extraction, options)


def _look_for_a_grid(forms: _GridForms, archive: zipfile.ZipFile, path: str, sheet: object, rows: list[list[str]], offset: int,
                     drawn: list[str]) -> None:
    """Hand a fully loaded sheet just appended to `_GridForms.add`."""
    def used_columns() -> set[int]:
        columns = set()
        for (_, column), cell in sheet._cells.items():
            if isinstance(cell.value, _CellPicture):
                return set()   # reading a cell that holds a picture registers the picture, so such a sheet is read once only
            if cell.value is not None:
                columns.add(column)
        return columns

    def read(options: ConvertOptions, scratch: Extraction) -> tuple[list[list[str]], _Across]:
        numbers: list[int] = []
        cells = _noting_numbers(_loaded_rows(sheet, options.max_sheet_cols, offset), numbers)
        whole = _collect_rows(cells, options, sheet.title, scratch)
        forms.hidden.count_whole(sheet.title, whole)
        across = _fill_merges(sheet, whole, numbers, options.max_sheet_cols, offset)
        return _with_blank_gaps(whole, numbers), across

    forms.add(rows, used_columns, lambda: _column_widths(archive, path), read, drawn)


# The start of a sheet part that is read for the widths of its columns, which stand before its cells: 256 of them, each with an
# element of its own, take a third of it.
_COLUMNS_HEAD_BYTES = 64 * 1024


def _column_widths(archive: zipfile.ZipFile, path: str) -> Callable[[int], float]:
    """The width in characters of a column (1-based) of a sheet, from the start of its part: openpyxl's reading of the columns
    is turned off, as one it cannot read rejected the workbook (`_openpyxl_reading`). One `<col>` states the width of the columns
    from `min` to `max`. A column without one, a hidden one (no narrow column) or one that cannot be read has the default of the
    sheet, else Excel's."""
    default = 8.43
    stated: list[tuple[int, int, float]] = []
    parser = etree.XMLPullParser(events=("start",), tag=("{*}sheetFormatPr", "{*}col"), resolve_entities=False, no_network=True)
    try:
        with archive.open(path) as part:
            parser.feed(part.read(_COLUMNS_HEAD_BYTES))
        for _, element in parser.read_events():
            if element.tag.endswith("sheetFormatPr"):
                default = float(element.get("defaultColWidth") or default)
            elif element.get("hidden") not in ("1", "true"):
                stated.append((int(element.get("min", "")), int(element.get("max", "")), float(element.get("width") or default)))
    except (*ZIP_MEMBER_ERRORS, etree.XMLSyntaxError, ValueError):
        return lambda column: 8.43
    stated.sort()
    starts = [first for first, _, _ in stated]

    def width_of(column: int) -> float:
        at = bisect_right(starts, column) - 1
        return stated[at][2] if at >= 0 and column <= stated[at][1] else default

    return width_of


def _hidden_rows(sheet: object, numbers: list[int], reading: _CellReading, streamed: bool) -> list[int]:
    """Which of the rows read from a sheet, whose numbers are `numbers`, are hidden (`_HiddenCells`)."""
    if streamed:
        hidden = hidden_row_numbers(reading.row_attributes)
        reading.row_attributes = {}   # those of 300,000 rows with a height took 40 MB while the sheet was drawn
    else:
        hidden = reading.hidden_rows.get(id(sheet))
    return [index for index, number in enumerate(numbers) if number in hidden] if hidden else []


_ROWS_START = re.compile(rb"s\0?h\0?e\0?e\0?t\0?D\0?a\0?t\0?a")   # `<sheetData>`, also in UTF-16
_HIDDEN_STATED = re.compile(rb"h\0?i\0?d\0?d\0?e\0?n")


def _hidden_columns(archive: zipfile.ZipFile, path: str, offset: int) -> list[tuple[int, int]]:
    """The hidden columns of a sheet, counted from the first that is read (`_HiddenCells`), from the start of its part, where they
    stand before the rows. A column whose numbers cannot be read is passed over."""
    try:
        with archive.open(path) as part:
            head = part.read(_COLUMNS_HEAD_BYTES)
        if (rows := _ROWS_START.search(head)) is not None:
            head = head[:rows.start()]
        if _HIDDEN_STATED.search(head) is None:
            return []
        parser = etree.XMLPullParser(events=("start",), tag="{*}col", resolve_entities=False, no_network=True)
        parser.feed(head)
        found = [element for _, element in parser.read_events() if element.get("hidden", "").lower() in _TRUE]
    except (KeyError, *ZIP_MEMBER_ERRORS, etree.XMLSyntaxError):
        return []
    ranges = ((decimal_int(element.get("min"), 0), decimal_int(element.get("max"), 0)) for element in found)
    return [(first - 1 - offset, last - offset) for first, last in ranges if first and last]


def _load_workbook(source: BytesIO, **options: bool) -> openpyxl.Workbook:
    """openpyxl load. The UserWarning etc. that openpyxl emits for a workbook without a default style (made by Apache POI) is
    suppressed by `extract_xlsx` while reading — openpyxl uses a default style instead, so the conversion is unaffected. The cell
    interpretation counts start from zero on every re-read."""
    reading = _READING.get()
    if reading is not None:
        reading.malformed = reading.unread_rich = 0
        reading.unread_sheets.clear()
        reading.hidden_rows.clear()   # by the `id` of a sheet, which a sheet of this reading may have again
        reading.cell_styles.clear()  # a repaired copy may carry other formats under the same ids
        reading.styles_by_id.clear()
    # The links to other workbooks, with the cells of those that Excel keeps in them, are not read: nothing here uses them.
    # openpyxl builds each part once for every reference to it: 3,000 references to one of 20,000 cells, a workbook of
    # 4 KB, took 280 s (Pinned by: test_audit_spreadsheet.py::TestPartsReferencedManyTimes)
    workbook = openpyxl.load_workbook(source, keep_links=False, **options)
    if reading is not None:
        reading.struck_fonts = frozenset(index for index, font in enumerate(workbook._fonts) if font.strike)
        reading.struck_styles = frozenset(index for index, style in enumerate(workbook._cell_styles)
                                          if style.fontId in reading.struck_fonts) if reading.struck_fonts else frozenset()
    return workbook


def _without_repeated_sheets(data: bytes) -> tuple[bytes, bool]:
    """When workbook.xml points to the same sheet part more than once, make a copy with the second and later ones removed.

    openpyxl re-reads the sheet from the start for every `<sheet>`, so a 44KB file pointing to the same sheet 1000 times used 23s
    and 2.6GB. The character limit is only judged after loading finishes, so this is fixed before loading
    (Pinned by: test_office.py::TestXlsx::test_sheet_listed_many_times_is_read_once).
    """
    with zipfile.ZipFile(BytesIO(data)) as archive:
        names = set(archive.namelist())
        workbook_path = _workbook_path(archive, names)
        if workbook_path not in names:
            return data, False
        try:
            root = parse_tree(archive.read(workbook_path))
        except etree.XMLSyntaxError:
            return data, False  # openpyxl rejects it for the same reason
        if root.tag == f"{{{_STRICT_SPREADSHEET_MAIN}}}workbook":
            # A workbook in the Strict names that was not read from its Transitional copy (`_extract_xlsx`: the package names
            # the workbook with the Transitional type as well, or the copy could not be made). openpyxl found no sheets at
            # all, so an empty result went out as a 'success' without a warning
            # (Pinned by: test_spreadsheet.py::TestStrictOpenXmlWorkbook::test_strict_names_under_a_transitional_relationship_are_refused).
            raise UnsupportedFormatError("Excel documents in the Strict Open XML format are not supported. "
                                         "Re-save the file in Excel as 'Excel Workbook (.xlsx)'.")
        targets = _related(archive, names, workbook_path)
        seen: set[str] = set()
        repeated = []
        for sheet in root.iter(f"{{{_SPREADSHEET_MAIN}}}sheet"):
            target = targets.get(sheet.get(_RELATIONSHIP_ID, ""), sheet.get(_RELATIONSHIP_ID, ""))
            if target in seen:
                repeated.append(sheet)
            seen.add(target)
        if not repeated:
            return data, False

        for sheet in repeated:
            take_out(sheet)
        workbook = etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)
        buffer = BytesIO()
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as copy:
            for info in archive.infolist():
                copy.writestr(info.filename, workbook if info.filename == workbook_path else archive.read(info))
    return buffer.getvalue(), True


_STYLES_PATH = "xl/styles.xml"  # openpyxl reads only this path, without following relationships


def _with_number_formats_only(data: bytes) -> tuple[bytes, bool] | None:
    """A copy whose styles part is reduced to display formats (`display_formats_only`), and whether any display format was
    unreadable and dropped. None when it cannot be replaced."""
    with zipfile.ZipFile(BytesIO(data)) as archive:
        try:
            root = parse_tree(archive.read(_STYLES_PATH))
        except (KeyError, etree.XMLSyntaxError):
            return None
    styles, lost = display_formats_only(root)
    return _with_styles(data, styles), lost


def _with_styles(data: bytes, styles: bytes) -> bytes:
    """A copy of the workbook whose styles part is `styles`."""
    buffer = BytesIO()
    with zipfile.ZipFile(BytesIO(data)) as archive, zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as copy:
        for info in archive.infolist():
            copy.writestr(info.filename, styles if info.filename == _STYLES_PATH else archive.read(info))
    return buffer.getvalue()


# openpyxl turns every entry of the styles part into objects while loading, on the full-load and streaming paths alike: a 283 KB
# file with one cell and 1,000,000 cell formats took 7.8 s and 2.3 GB (0.7 s, 350 MB with the bound), 1,000,000 dxf 21 s, and
# 200,000 number formats, fonts, fills, borders, named styles, table styles or colours each cost 140–420 MB.
# The conversion uses only the display format of each cell format (`_format_id`; fonts of whole cells are not read), so when the
# styles part has more entries (`_STYLE_ENTRY`) or elements than the bounds below, it is replaced before loading by a stylesheet
# of display formats only (`_with_bounded_number_formats`), read without building a tree. Excel allows about 64,000 cell formats
# and 1,024 fonts, so the entry bound leaves room for a workbook at Excel's limits with as many named styles. Elements count
# children too: one font with 1,000,000 `<b/>` took 145 MB
# (Pinned by: test_spreadsheet.py::TestOversizedStylesheet).
_MAX_STYLE_ENTRIES = 131_072
_MAX_STYLE_ELEMENTS = 1_000_000
# Cell formats kept in the replaced stylesheet. A cell pointing past them has the General format (the warning says so).
_MAX_CELL_FORMATS = 65_536
_STYLE_ENTRY = re.compile(
    rb"<(?:[\w.-]+:)?(?:numFmt|font|fill|border|xf|cellStyle|dxf|tableStyle|tableStyleElement|rgbColor|color)[\s/>]")
# The attributes of a tag in the styles part. A quoted value may hold `>` (`formatCode="[>100]0"`)
_STYLE_ATTRIBUTES = rb"((?:\s+[\w:.-]+\s*=\s*(?:\"[^\"]*\"|'[^']*'))*)"
_STYLE_ATTRIBUTE = re.compile(rb"([\w:.-]+)\s*=\s*(?:\"([^\"]*)\"|'([^']*)')")


_XML_ENCODING = re.compile(rb"""^<\?xml[^>]*?\sencoding\s*=\s*["']([A-Za-z][\w.:-]*)["']""")
# The first bytes of an XML document written without a byte order mark in an encoding that does not keep ASCII as is (XML 1.0
# Appendix F), checked after the marks (`codecs.BOM_UTF32_LE` begins with `codecs.BOM_UTF16_LE`).
_XML_WIDE_STARTS = ((codecs.BOM_UTF32_LE, "utf-32"), (codecs.BOM_UTF32_BE, "utf-32"), (codecs.BOM_UTF16_LE, "utf-16"),
                    (codecs.BOM_UTF16_BE, "utf-16"), (b"<\x00\x00\x00", "utf-32-le"), (b"\x00\x00\x00<", "utf-32-be"),
                    (b"<\x00?\x00", "utf-16-le"), (b"\x00<\x00?", "utf-16-be"))


def _styles_codec(head: bytes) -> str | None:
    """The codec of a styles part that is not UTF-8, from its first bytes: a byte order mark or the first characters of a part
    in UTF-16 or UTF-32, or the encoding its XML declaration names. None for UTF-8 and for an encoding Python does not know
    (lxml refuses that part anyway). openpyxl reads a part in UTF-16 like any other, while the byte patterns of the bound look
    for ASCII: a UTF-16 part of 900,000 cell formats was never counted and took 6.5 s and 1.8 GB, and one over the element bound
    lost every display format in the replaced stylesheet (Pinned by: test_spreadsheet.py::TestOversizedStylesheet::
    test_styles_part_in_utf16_is_bounded_with_its_formats). A codec only Windows has (`portable_codec`: `encoding="ansi"`, and
    from Python 3.14 `encoding="cp20866"`) is one Python does not know, as on every other system (Pinned by:
    test_codecs.py::TestSpreadsheetStyles)."""
    wide = next((name for start, name in _XML_WIDE_STARTS if head.startswith(start)), None)
    if wide is not None:
        return wide
    declared = _XML_ENCODING.match(head.removeprefix(codecs.BOM_UTF8))
    if declared is None:
        return None
    name = portable_codec(declared.group(1).decode("ascii"))
    if name is None:
        return None
    # A declaration of UTF-16 or UTF-32 on bytes that are not is not followed (the part is read as ASCII, as libxml2 reads it)
    return None if name == "utf-8" or name.startswith(("utf-16", "utf-32")) else name


def _stylesheet_too_large(archive: zipfile.ZipFile) -> bool:
    """Whether the styles part has more entries or elements than `_MAX_STYLE_ENTRIES` / `_MAX_STYLE_ELEMENTS`. It is decompressed
    and counted in chunks (turned into UTF-8 first when written in another encoding, `_styles_codec`); a tag straddling a chunk
    boundary is counted with the next chunk. A missing or unreadable part is left to openpyxl, as before."""
    entries = elements = 0
    tail = b""
    decoder = None
    try:
        with archive.open(_STYLES_PATH) as stream:
            while True:
                raw = stream.read(1 << 20)
                if decoder is None:
                    codec = _styles_codec(raw[:256])
                    decoder = codecs.getincrementaldecoder(codec)(errors="replace") if codec else False
                chunk = decoder.decode(raw, final=not raw).encode() if decoder else raw
                text = tail + chunk
                cut = text.rfind(b"<", max(0, len(text) - 64)) if raw else -1
                body, tail = (text, b"") if cut < 0 else (text[:cut], text[cut:])
                entries += len(_STYLE_ENTRY.findall(body))
                elements += body.count(b"<") - body.count(b"</")
                if entries > _MAX_STYLE_ENTRIES or elements > _MAX_STYLE_ELEMENTS:
                    return True
                if not raw:
                    return False
    except (KeyError, *ZIP_MEMBER_ERRORS):
        return False


def _style_tags(xml: bytes, name: bytes, start: int, end: int) -> Iterator[dict[bytes, str]]:
    """The attributes of each `<name …>` tag in `xml[start:end]`, decoded, one per tag in order. A tag whose attributes are damaged
    gives the ones before the damage, so the positions of the tags after it do not shift."""
    pattern = re.compile(rb"<(?:[\w.-]+:)?" + name + rb"(?=[\s/>])" + _STYLE_ATTRIBUTES)
    for match in pattern.finditer(xml, start, end):
        yield {attribute.group(1): html.unescape((attribute.group(2) if attribute.group(2) is not None else attribute.group(3))
                                                 .decode("utf-8", errors="replace"))
               for attribute in _STYLE_ATTRIBUTE.finditer(match.group(1))}


def _style_section(xml: bytes, name: bytes) -> tuple[int, int] | None:
    """Where the inside of the first `<name>` element of the styles part lies (up to its closing tag, or the end of the part)."""
    opening = re.compile(rb"<(?:[\w.-]+:)?" + name + rb"(?=[\s/>])" + _STYLE_ATTRIBUTES + rb"\s*(/?)>").search(xml)
    if opening is None or opening.group(2):
        return None
    closing = re.compile(rb"</(?:[\w.-]+:)?" + name + rb"\s*>").search(xml, opening.end())
    return opening.end(), len(xml) if closing is None else closing.start()


def _with_bounded_number_formats(data: bytes) -> tuple[bytes, bool]:
    """A copy whose styles part is replaced by a stylesheet of display formats only, read from the part without building a tree:
    the first `_MAX_CELL_FORMATS` cell formats (their numFmtId) and the display formats they use. Also whether a cell format was
    dropped or the display format it points to could not be read (such cells get the General format)."""
    with zipfile.ZipFile(BytesIO(data)) as archive:
        xml = archive.read(_STYLES_PATH)
    codec = _styles_codec(xml[:256])
    if codec:
        xml = xml.decode(codec, errors="replace").encode()
    # Deliberate: styles that hold the word `AlternateContent`, wherever it stands, give no cell a display format. An
    # alternate content among the cell formats or the number formats, or around their list, holds one for each of its
    # branches, and which of them counts cannot be told without a tree; telling a tag from the word by pattern was
    # tried, and a closing tag written in a comment made the list of the wrong branch be read with no warning
    # (Pinned by: test_office_alternate_content.py::TestXlsxStylesAlternateContent)
    unplaced = b"AlternateContent" in xml
    cell_formats: list[str] = []
    lost = unplaced  # also where the first list of cell formats, that of a branch, holds none
    section = _style_section(xml, b"cellXfs")
    for attributes in _style_tags(xml, b"xf", *section) if section else ():
        if len(cell_formats) == _MAX_CELL_FORMATS:
            lost = True
            break
        number = attributes.get(b"numFmtId")
        lost = lost or (number is not None and not is_format_id(number))
        cell_formats.append(str(int(number)) if is_format_id(number) and not unplaced else "0")
    used = set(cell_formats)
    formats: dict[str, str] = {}
    section = _style_section(xml, b"numFmts")
    # Only the first `_MAX_CELL_FORMATS` display formats are read, as for the cell formats: 4,000,000 of them (448 KB) took 5.8 s
    # here (Excel allows about 250 of its own)
    for attributes in islice(_style_tags(xml, b"numFmt", *section), _MAX_CELL_FORMATS) if section else ():
        number = attributes.get(b"numFmtId")
        number = str(int(number)) if is_number(number) else None
        if number in used and number not in formats and attributes.get(b"formatCode"):
            formats[number] = attributes[b"formatCode"]
    section = _style_section(xml, b"dxfs")
    differential = sum(1 for _ in islice(_style_tags(xml, b"dxf", *section), _MAX_CELL_FORMATS)) if section else 0
    return _with_styles(data, number_formats_stylesheet(list(formats.items()), cell_formats, differential)), lost


def _repaired_copies(data: bytes) -> Iterator[tuple[bytes, bool, bool]]:
    """Copies to retry a workbook that openpyxl rejected with TypeError, ValueError or IndexError (copy, whether styles were reduced,
    whether display formats were lost). In order: a stylesheet reduced to display formats (`_with_number_formats_only`), then one
    without view/print settings (`_without_view_settings`)."""
    reduced = _with_number_formats_only(data)
    if reduced is not None:
        yield reduced[0], True, reduced[1]
    cleaned = _without_view_settings(data)
    if cleaned is not None:
        yield cleaned, False, False


# View, print and calculation settings unrelated to values, formats and merges (the workbook's window layout, calculation options and
# defined names; a sheet's window, default row height, margins and print setup). Each occurs once, at a fixed position at the front
# or back of its part. Defined names (print areas, named ranges) are not used by the conversion. The search for a closing tag does
# not cross an opening tag of the same name — with many unclosed opening tags it would scan to the end every time, taking quadratic
# time
# (Pinned by: test_core_spreadsheet.py::TestMalformedViewAndPrintSettings::test_unclosed_settings_take_linear_time).
_VIEW_SETTINGS = re.compile(
    rb"<((?:[\w.-]+:)?(?:bookViews|calcPr|definedNames|sheetViews|sheetFormatPr|pageMargins|pageSetup|printOptions))\b"
    rb"(?:[^<>]*/>|(?:(?!<\1\b).)*?</\1\s*>)", re.DOTALL)
# Sheet state in the workbook's sheet list (`<sheet … state="VeryHidden">`). A single value with the wrong letter case made openpyxl
# reject the whole document.
_SHEET_STATE = re.compile(rb"(<(?:[\w.-]+:)?sheet\b[^<>]*?\sstate\s*=\s*)(\"[^\"]*\"|'[^']*')")
_SHEET_STATES = {"visible": b"visible", "hidden": b"hidden", "veryhidden": b"veryHidden"}


def _without_view_settings(data: bytes) -> bytes | None:
    """A copy with the view, print and calculation settings (`_VIEW_SETTINGS`) removed from the workbook and sheet parts and the sheet
    state corrected to its spec name. None when there is nothing to fix.

    When a single attribute of those was malformed (`pageMargins top="abc"`, `workbookView tabRatio="x"`, `definedName foo="1"`)
    openpyxl rejected the whole document. The result does not use these settings, so nothing is lost by removing them and there is
    no warning. Sheet state is read case-insensitively and an unknown value is treated as hidden (the side that does not reveal
    hidden content — the hidden-sheet warning reports it). A sheet's settings are not interpreted by openpyxl while reading
    (`_SHEET_PARTS_LEFT_UNREAD`)(Pinned by: test_core_spreadsheet.py::TestMalformedViewAndPrintSettings,
    test_office_round45.py::TestWorkbookListOddities).
    """
    def sheet_state(match: re.Match[bytes]) -> bytes:
        value = match.group(2)[1:-1].decode("utf-8", errors="replace").strip().lower()
        return match.group(1) + b'"' + _SHEET_STATES.get(value, b"hidden") + b'"'

    rewritten: dict[str, bytes] = {}
    with zipfile.ZipFile(BytesIO(data)) as archive:
        names = set(archive.namelist())
        workbook_path = _workbook_path(archive, names)
        for name in sorted(names):
            if name != workbook_path and not (name.startswith(("xl/worksheets/", "xl/chartsheets/")) and name.endswith(".xml")):
                continue
            xml = archive.read(name)
            cleaned = _VIEW_SETTINGS.sub(b"", xml)
            if name == workbook_path:
                cleaned = _SHEET_STATE.sub(sheet_state, cleaned)
            if cleaned != xml:
                rewritten[name] = cleaned
        if not rewritten:
            return None

        buffer = BytesIO()
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as copy:
            for info in archive.infolist():
                copy.writestr(info.filename, rewritten.get(info.filename) or archive.read(info))
    return buffer.getvalue()


def _is_sheet_xml_name(name: str) -> bool:
    """Whether a ZIP entry is sheet XML at the usual place (`xl/worksheets/sheet1.xml`, not `xl/worksheets/_rels/…`)."""
    return name.startswith("xl/worksheets/") and name.endswith(".xml") and "/" not in name.removeprefix("xl/worksheets/")


def _listed_sheet_parts(archive: zipfile.ZipFile) -> set[str]:
    """Paths of the parts the workbook's sheet list points to through relationships. The relationship type is not looked at —
    openpyxl reads whatever part a `<sheet>` points to as a sheet. Empty when the workbook part or its relationships cannot be
    read (openpyxl rejects the document for the same reason)."""
    names = set(archive.namelist())
    workbook_path = _workbook_path(archive, names)
    try:
        root = parse_tree(archive.read(workbook_path))
        targets = _related(archive, names, workbook_path)
    except (KeyError, etree.XMLSyntaxError):
        return set()
    return {targets.get(sheet.get(_RELATIONSHIP_ID, ""), "") for sheet in root.iter(f"{{{_SPREADSHEET_MAIN}}}sheet")}


def _formulas_without_results(archive: zipfile.ZipFile, sheet_names: list[str]) -> tuple[bool, set[str]]:
    """(whether the workbook has formulas but not a single stored result, the sheet parts that appear to have formula cells without
    a result).

    Excel writes the computed result next to every formula when saving. Files made by libraries (openpyxl etc.) write only the
    formula, so reading values only (`data_only=True`) leaves all those cells blank. Such files are read as formulas and shown with
    a warning. If there is even one result the file was saved by Excel, so values are read — for a formula computed to an empty
    string an empty result is normal
    (Pinned by: test_office.py::test_formulas_without_stored_results_are_shown_as_formulas, test_formulas_with_stored_results_show_the_results).
    A workbook whose values are read can also contain formulas without results (a template saved by Excel into which a library
    wrote more formulas). For such sheets `_unresolved_formulas` fills in just those cells with the formula.
    """
    has_formula = has_result = False
    unresolved = set()

    for name in sheet_names:
        xml = archive.read(name)
        has_result = has_result or _FORMULA_WITH_RESULT.search(xml) is not None
        if _FORMULA_WITHOUT_RESULT.search(xml):
            unresolved.add(name)
        has_formula = has_formula or name in unresolved or _FORMULA.search(xml) is not None
    return has_formula and not has_result, unresolved


_EXTENDED_PROPERTIES = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/extended-properties"


def _written_without_calculation(archive: zipfile.ZipFile) -> bool:
    """Whether the workbook carries the mark of a library that does not calculate formulas and writes 0 in the result slot.

    Apache POI writes 'Apache POI' as Application in the document properties (docProps/app.xml); xlsxwriter writes 'Microsoft
    Excel' as Application but adds a recalculate-on-open flag (`<calcPr fullCalcOnLoad="1"/>`). Excel and LibreOffice save
    computed results, so they do not use these marks. A 0 in a file without a mark is trusted as a computed value (a total of 0
    is normal in an empty form).
    """
    names = set(archive.namelist())
    workbook_path = _workbook_path(archive, names)
    try:
        workbook = parse_tree(archive.read(workbook_path))
    except (KeyError, etree.XMLSyntaxError):
        return False
    calculation = workbook.find(f"{{{_SPREADSHEET_MAIN}}}calcPr")
    if calculation is not None and calculation.get("fullCalcOnLoad", "").strip().lower() in ("1", "true"):
        return True

    path = "docProps/app.xml"
    if "_rels/.rels" in names:
        try:
            package = parse_tree(archive.read("_rels/.rels"))
        except etree.XMLSyntaxError:
            return False
        path = next((named_part(relationship.get("Target", "").lstrip("/"), names.__contains__)
                     for relationship in package.iter(_RELATIONSHIPS) if relationship.get("Type") == _EXTENDED_PROPERTIES), path)
    try:
        properties = parse_tree(archive.read(path))
    except (KeyError, etree.XMLSyntaxError):
        return False
    return "apache poi" in (properties.findtext("{*}Application") or "").lower()


def _only_zero_results(archive: zipfile.ZipFile, sheet_names: list[str]) -> bool:
    """Whether there are formula cells and every stored result is the number 0 (cells without a result and empty-text results are
    not counted). A single non-zero result, or a text, boolean or error result, means the file was calculated — stop there. Sheet
    XML is scanned by streaming (even a large sheet uses no memory)."""
    zeros = 0
    for name in sheet_names:
        if not _has_formula(archive, name):
            continue  # do not XML-parse large export sheets without formulas (a 111MB sheet without formulas: 3.4s → 0.3s)
        with archive.open(name) as stream:
            for cell in _sheet_cells(stream):
                if cell.find("{*}f") is None:
                    continue
                value = cell.findtext("{*}v")
                if value is None or not value.strip():
                    continue
                if cell.get("t", "n") != "n" or _float_or_none(value) != 0:
                    return False
                zeros += 1
    return zeros > 0


def _sheet_cells(source: object) -> Iterator[etree._Element]:
    """The `<c>` elements of sheet XML, one at a time. Once the caller has looked at a cell it is emptied and removed from the tree
    together with the rows before it.

    Emptying the cell alone left an empty element per cell and row in the tree: a 13 MB workbook (223 MB of sheet XML, 600,000 rows)
    grew by 948 MB in the zero-result check, which was meant to read the sheet without keeping it
    (Pinned by: test_audit_spreadsheet_fixes.py::TestSheetScansKeepNoTree).
    """
    # What stands between two cells is a tree here too, and the rows without a cell are let go of as the cells are
    # (16 million empty rows after a formula took 2 GB, 25 million other elements more than 3 GB): a stretch of it
    # may hold what a stretch of the sheet may when its rows are read (`_SheetSource`)
    # (Pinned by: test_xlsx_markup_budget.py::TestSheetLookedAtForItsFormulas)
    if _READING.get() is not None:
        source = part_source(source)
    bounded = source if isinstance(source, _SheetSource) else None
    cleared = None   # the parent of the last cell, when nothing above it was left to take off
    for _, element in etree.iterparse(source, tag=("{*}c", "{*}row"), resolve_entities=False, no_network=True):
        is_cell = element.tag[-1] == "c"   # of the two names asked for, the one that ends so
        if is_cell:
            yield element
        element.clear(keep_tail=False)
        parent = element.getparent()
        if is_cell and parent is not None and parent is cleared:
            # the parser has stayed inside the parent since the cell before: only what stands before this cell in it is new
            while element.getprevious() is not None:
                del parent[0]
        else:
            node = element
            while (above := node.getparent()) is not None:
                while node.getprevious() is not None:
                    del above[0]
                node = above
            cleared = parent if is_cell else None
        if bounded is not None and bounded.holds_a_read():   # nothing to forget between two reads: a cell of 120 rows of
            bounded.released()                               # 16,000 cost the check 10 % (1.9 million calls)


def _has_formula(archive: zipfile.ZipFile, name: str) -> bool:
    """Whether the sheet XML has a formula cell (`<f`). It is decompressed and searched in chunks (for a tag straddling a chunk
    boundary, the end of the previous chunk is prepended)."""
    tail = b""
    with archive.open(name) as stream:
        while chunk := stream.read(1 << 20):
            if _FORMULA.search(tail + chunk):
                return True
            tail = chunk[-16:]
    return False


def _float_or_none(text: str) -> float | None:
    try:
        return float(text)
    except ValueError:
        return None


def _unresolved_formulas(xml: bytes, max_cols: int) -> dict[int, dict[int, str]]:
    """Formula cells stored without a computed result in a sheet whose values are read: row → column → formula text
    (`=SUM(A1:A3)`). Only cells within the column limit are collected.

    If there is even one result only values are read (`data_only=True`), so formula cells without a result became blank without a
    warning. The workbook is not loaded a second time as formulas; just those cells are looked up in the sheet XML. A formula
    computed to an empty string (`t="str"` with an empty `<v>`) does have a result. A shared formula has its text only in the first
    cell, so for the other cells it is rewritten for their own position (as when openpyxl reads formulas)
    (Pinned by: test_spreadsheet.py::TestFormulasPartlyWithoutResults).
    """
    shared: dict[str | None, tuple[str, str]] = {}  # shared formula index (si) → (formula, address of the first cell)
    # A shared formula read once for all the cells pointing at it (None: it cannot be read), each cell moved only when its row is
    # read (`MovedFormula`, Pinned by: test_audit_spreadsheet.py::TestLongSharedFormulas)
    readers: dict[str | None, SharedFormula | None] = {}
    formulas: dict[int, dict[int, str | MovedFormula]] = {}

    for cell in _sheet_cells(BytesIO(xml)):
        formula = cell.find("{*}f")
        if formula is None:
            continue
        value, reference = cell.find("{*}v"), cell.get("r", "")
        if reference:
            text: str | MovedFormula = formula.text or ""
            try:
                if formula.get("t") == "dataTable":
                    # Shown as when formulas are read as written (`_data_table_formula`)
                    # (Pinned by: test_spreadsheet.py::TestDataTableFormulas::test_data_table_without_a_result_beside_results).
                    text = _data_table_formula(dict(formula.attrib))[1:]
                elif formula.get("t") == "shared" and text:
                    shared[formula.get("si")] = (text, reference)
                    readers.pop(formula.get("si"), None)
                elif formula.get("t") == "shared" and formula.get("si") in shared:
                    text = _moved_formula(shared, readers, formula.get("si"), reference)
                row, column = coordinate_to_tuple(reference)
            except (ValueError, TypeError, IndexError, TranslatorError, TokenizerError):
                # The cell address or the formula cannot be read, or a shared formula cannot be moved to this cell (a reference
                # moved off the sheet). Left blank — TranslatorError used to reject the whole workbook
                # (Pinned by: test_audit_spreadsheet.py::TestSharedFormulasThatCannotBeMoved).
                text = ""
            computed = cell.get("t") == "str" or (value is not None and value.text)
            if text and not computed and column <= max_cols:
                formulas.setdefault(row, {})[column] = text if isinstance(text, MovedFormula) else f"={text}"
    return formulas


def _moved_formula(shared: dict[str | None, tuple[str, str]], readers: dict[str | None, SharedFormula | None], index: str | None,
                   reference: str) -> MovedFormula | str:
    """The shared formula `index` moved to the cell at `reference`, to be written when its row is read; "" when it cannot be read
    or moved there. Raises what `Translator` raises for a formula or address it cannot read."""
    if index not in readers:
        first, origin = shared[index]
        try:
            readers[index] = SharedFormula(Translator(f"={first}", origin=origin))
        except (ValueError, TypeError, IndexError, TokenizerError):
            readers[index] = None
    reader = readers[index]
    if reader is None or reader.moves_off_the_sheet(reference) or reader.moves_to_nothing():
        return ""
    return MovedFormula(reader, reference)


def _with_formulas(rows: Iterator[tuple[int, tuple[str, ...]]], formulas: dict[int, dict[int, str | MovedFormula]], sheet_name: str,
                   warnings: list[str]) -> Iterator[tuple[int, tuple[str, ...]]]:
    """Fill the blanks of (row number, row) that are formula cells without a result with the formula text, and warn. Formulas of a
    row that did not arrive because it has no cells are inserted as a row at that position."""
    count = sum(len(columns) for columns in formulas.values())
    if count:
        warnings.append(f"Sheet '{name_in_warning(sheet_name)}': {count:,} formula(s) with no stored result were copied as written "
                        "(opening and re-saving the file in Excel converts them to values).")

    pending = deque(sorted(formulas))

    for number, row in rows:
        while pending and pending[0] < number:
            missing = pending.popleft()
            yield missing, _filled_with_formulas((), formulas[missing])
        if pending and pending[0] == number:
            row = _filled_with_formulas(row, formulas[pending.popleft()])
        yield number, row
    for missing in pending:
        yield missing, _filled_with_formulas((), formulas[missing])


def _filled_with_formulas(row: tuple[str, ...], columns: dict[int, str | MovedFormula]) -> tuple[str, ...]:
    values = [*row, *[""] * (max(columns) - len(row))]
    for column, formula in columns.items():
        values[column - 1] = values[column - 1] or (formula.text() or "" if isinstance(formula, MovedFormula) else formula)
    return tuple(values)


def _noting_numbers(rows: Iterator[tuple[int, tuple[str, ...]]], numbers: list[int]) -> Iterator[tuple[str, ...]]:
    """From (row number, row) yield only the row and record the number in `numbers`, in order. Even if reading stops midway, the
    number of rows yielded equals the number of numbers recorded."""
    for number, row in rows:
        numbers.append(number)
        yield row


def _with_blank_gaps(rows: list[list[str]], numbers: list[int]) -> list[list[str]]:
    """In fully loaded rows (only rows that have cells), insert one empty row wherever the row number skips. An empty row is where
    tables within a sheet are split (`_sheet_text`). It does not insert as many as the rows skipped — so that a sheet with one cell
    on the very last row does not create a million empty rows."""
    spaced: list[list[str]] = []
    previous = 0

    for number, row in zip(numbers, rows, strict=False):
        if previous and number > previous + 1:
            spaced.append([])
        spaced.append(row)
        previous = number
    return spaced


def _first_used_column(sheet: object) -> int:
    """Number of columns before the leftmost column holding a value in a fully loaded sheet (0-based). 0 when there is no value.

    Counting the column limit (`max_sheet_cols`) from column A made the last 4 columns of a 10-column table starting at column CQ
    disappear with a warning. The limit guards the width of a table, so it counts from the first used column
    (Pinned by: test_core_sheet_layouts.py::TestColumnLimitFromTheFirstUsedColumn). The columns to its left are all empty, so they
    are removed from the rows — so that rows do not grow by the number of leading empty cells.
    """
    return min((column for (_, column), cell in sheet._cells.items() if cell.value is not None), default=1) - 1


def _loaded_rows(sheet: object, max_cols: int, offset: int = 0) -> Iterator[tuple[int, tuple[str, ...]]]:
    """Collect only the cells present in the file of a fully loaded sheet, as (row number, row). Rows without cells are not yielded —
    merge filling matches by row number.

    `iter_rows()` creates a new cell object for every empty position up to the last row and column and attaches it to the sheet.
    One far column holding only formatting produced rows × columns of them, so a 4.9KB file used 17s and 3.3GB at 2000 columns.
    Values beyond the column limit will be discarded, so only the first such value is placed at position limit+1, just so that the
    exceeded warning fires (Pinned by: test_office.py::TestXlsx::test_full_load_does_not_create_cells_for_empty_positions,
    test_rows_are_never_wider_than_the_column_limit). `offset` is the number of leading empty columns to drop (`_first_used_column`).
    """
    by_row: dict[int, dict[int, object]] = {}
    for (row, column), cell in sheet._cells.items():
        if column <= offset:
            continue
        if column - offset <= max_cols:
            by_row.setdefault(row, {})[column - offset] = cell
        elif cell.value is not None:
            by_row.setdefault(row, {}).setdefault(max_cols + 1, cell)

    # 50 sheets (28KB) each with one cell on the very last row (1,048,576) created empty rows one by one and took 28s. Only rows
    # that exist are yielded
    # (Pinned by: test_spreadsheet.py::TestXlsxRowsFarApart).
    # The row is filled in from the cells it has: built position by position, one cell in column CV made 100 calls per row
    reading = _READING.get()
    struck_fonts = reading.struck_fonts if reading is not None else frozenset()
    for row in sorted(by_row):
        cells = by_row[row]
        ordered: list[object] = [None] * max(cells)
        texts = [""] * len(ordered)
        for column in sorted(cells):
            ordered[column - 1] = cells[column]
            texts[column - 1] = _cell_text(cells[column])
        if struck_fonts:
            _strike_cells(cells, texts, struck_fonts)
        yield row, _with_xlsx_level_mark(ordered, texts)


_TEXT_OF_RUNS = (CellRichText, JoinedRuns)


def _strike_cells(cells: dict[int, object], texts: list[str], struck_fonts: frozenset[int]) -> None:
    """Mark the texts of the cells whose font is struck through (`StruckText`). A cell of rich text was marked run by run
    (`_struck_runs`). Excel strikes what was withdrawn, so without the mark a cancelled row read as a valid one
    (Pinned by: test_spreadsheet_strikethrough.py::TestXlsx)."""
    for column, cell in cells.items():
        if cell._style.fontId in struck_fonts and texts[column - 1] and type(cell.value) not in _TEXT_OF_RUNS:
            texts[column - 1] = struck_text(texts[column - 1])


def _struck_runs(cell: object, text: str, number_format: str | None) -> str:
    """`text`, the text of a rich-text cell, with the marks of its struck runs (`StruckText`). A run with a font of
    its own is struck when that font says so; one without has the font of the cell."""
    reading = _READING.get()
    of_cell = reading is not None and _font_id(cell) in reading.struck_fonts
    runs = [(piece, bool(piece.font.strike) if isinstance(piece, TextBlock) else of_cell) for piece in cell.value]
    if not any(struck for _, struck in runs):
        return text
    joined = "".join(marked_run(*_run_text(piece), struck) for piece, struck in runs)
    return struck_text(text, joined, lambda marked: format_cell(marked, number_format))


def _streamed_rows(sheet: object, max_cols: int) -> Iterator[tuple[int, tuple[str, ...]]]:
    """Rows of a streamed sheet. Like `_loaded_rows`, it builds only up to column limit + 1 cells.

    A streamed sheet reads only up to the <dimension> range in the sheet head, and some generators write this value wrongly (A1:A1),
    so the rest vanished without a warning. The range is discarded and the actual rows are read to the end
    (Pinned by: test_office.py::TestXlsx::test_streamed_sheet_ignores_a_wrong_dimension).
    Without a range, openpyxl pads every row with empty cells up to that row's last cell (16,384 cells per row from a single XFD
    column). So before parsed cells are made into a row (`_get_row`, on this sheet object only) those beyond the limit are filtered
    out, and only the first such value is moved to position limit+1, just so that the exceeded warning fires.
    openpyxl sets the row width from the last cell written, so the cells are passed on sorted by column
    (Pinned by: test_office.py::TestXlsx::test_streamed_row_keeps_cells_written_out_of_order).
    """
    def bounded_row(cells: list[dict], min_col: int = 1, max_col: int | None = None, values_only: bool = False) -> tuple:
        kept = sorted((cell for cell in cells if cell["column"] <= max_cols), key=_column_of)
        overflow = next((cell for cell in cells if cell["column"] > max_cols and cell["value"] is not None), None)
        if overflow is not None:
            kept.append({**overflow, "column": max_cols + 1})
        return _placed_cells(kept, min_col, max_col)

    sheet.reset_dimensions()
    sheet._get_row = bounded_row  # fingerprinted in test_library_patches.py (RELIED_ON)
    # Rows arrive under the number written in the file (`_consecutive`). Empty rows written in the file arrive too; row numbers
    # the file skips are not made into rows here (`_until_long_empty_gap` counts them and puts one empty row in their place).
    reading = _READING.get()
    numbers = None
    if reading is not None:
        numbers = reading.row_numbers = []
    try:
        for index, row in enumerate(sheet.iter_rows()):
            number = index + 1 if numbers is None else numbers[index]
            yield number, _streamed_row_texts(sheet, row, reading)
    finally:
        if reading is not None:
            reading.row_numbers = None


def _column_of(cell: dict) -> int:
    return cell["column"]


def _placed_cells(cells: list[dict], min_col: int, max_col: int | None) -> tuple:
    """The row openpyxl's `ReadOnlyWorksheet._get_row` makes of the parsed cells, with each cell left as what the parser gave
    (None where there is no cell): its `ReadOnlyCell` is made only when it is needed (`_streamed_row_texts`). Making one for
    every cell of a streamed sheet was a fifth of the time the sheet took."""
    if not cells and not max_col:
        return ()
    max_col = max_col or cells[-1]["column"]
    placed: list[dict | None] = [None] * (max_col + 1 - min_col)
    for cell in cells:
        if min_col <= cell["column"] <= max_col:
            placed[cell["column"] - min_col] = cell
    return tuple(placed)


def _streamed_row_texts(sheet: object, row: tuple, reading: _CellReading | None) -> tuple[str, ...]:
    """The texts of a streamed row (`_placed_cells`): what `_cell_text` gives for the `ReadOnlyCell` of each cell, with the
    indent mark of `_with_xlsx_level_mark`."""
    texts = ["" if cell is None else _parsed_cell_text(sheet, cell, reading) for cell in row]
    if reading is not None and reading.struck_styles:
        for index, cell in enumerate(row):   # as `_strike_cells`
            if cell is not None and cell["style_id"] in reading.struck_styles and type(cell["value"]) not in _TEXT_OF_RUNS:
                texts[index] = struck_text(texts[index])
    first = next((index for index, text in enumerate(texts) if text), None)
    if first is not None:
        texts[first] = _level_mark(ReadOnlyCell(sheet, **row[first]), texts[first])
    return tuple(texts)


def _parsed_cell_text(sheet: object, cell: dict, reading: _CellReading | None) -> str:
    """`_cell_text` of the `ReadOnlyCell` openpyxl makes of a parsed cell, made only for the values `_cell_text` takes the long
    way for."""
    value = cell["value"]
    if value is None:
        return ""
    kind = type(value)
    if reading is not None and ((kind is str and cell["data_type"] != "e") or kind is float or kind is int or kind is datetime):
        style_id = cell["style_id"]
        style = reading.styles_by_id.get(style_id, _UNKNOWN_STYLE)
        if style is _UNKNOWN_STYLE:
            style = reading.styles_by_id[style_id] = _cell_style(ReadOnlyCell(sheet, **cell), reading)
        if style is not None:
            text = _styled_text(value, kind, style)
            return text if text is not None else _full_cell_text(ReadOnlyCell(sheet, **cell))
    return _cell_text(ReadOnlyCell(sheet, **cell))


_UNKNOWN_STYLE = object()


def _with_xlsx_level_mark(cells: list[object] | tuple[object, ...], texts: list[str]) -> tuple[str, ...]:
    """Add the indent-level mark to the first text cell of a row (`_level_marked`). Cell indent is `alignment.indent` (both full
    load and streaming)."""
    first = next((index for index, text in enumerate(texts) if text), None)
    if first is not None:
        texts[first] = _level_mark(cells[first], texts[first])
    return tuple(texts)


def _level_mark(cell: object, text: str) -> str:
    """The text of the first text cell of a row with its indent-level mark (`_with_xlsx_level_mark`)."""
    value = _plain_value(cell.value)
    if isinstance(value, str):
        alignment = getattr(cell, "alignment", None)
        return _level_marked(text, value, getattr(alignment, "indent", 0) or 0)
    return text


# Built-in date/time format ids of East Asian locales. openpyxl does not know the format strings of these ids, treats them as General
# and returns the serial number (45365) as is. What an id actually looks like differs per locale (Korean, Chinese, Japanese), so it
# is not imitated; the value decides between date, time, and date and time
# (Pinned by: test_spreadsheet.py::TestEastAsianBuiltinDateFormats).
_EAST_ASIAN_DATE_FORMAT_IDS = frozenset((*range(27, 37), *range(50, 59)))


# Wrong strings in openpyxl's built-in format table → the strings of ECMA-376 Part 1 §18.8.30. 44 (the accounting format of Excel's
# 'Currency' cell style) lacked the section separators (;) and came out as `$1,234,567.5000000000@`. The other ids such as 37–43
# are the same as the table or look the same. The replacement is by string, not by id, so it applies to both fully loaded and
# streamed cells, and files that redefine the same id as a numFmt are untouched. Not applicable to XLS, where xlrd's table is
# correct (Pinned by: test_spreadsheet.py::TestBuiltinAccountingFormat).
_BUILTIN_FORMAT_FIXES = {
    BUILTIN_FORMATS[44]: '_("$"* #,##0.00_);_("$"* \\(#,##0.00\\);_("$"* "-"??_);_(@_)',
}


@dataclass(frozen=True, slots=True)
class _CellStyle:
    """What `_cell_text` needs to know of one number format of the workbook being read, found once per format id.

    `number_format` is the format as `_full_cell_text` applies it; `elapsed`: a date under it is a duration; `special`: a number
    under it needs the workbook's epoch (East Asian date ids, weekday-only formats)."""

    number_format: str | None
    elapsed: bool
    special: bool


def _cell_text(cell: object) -> str:
    """The text of a cell. The common values — text, numbers and dates — take a short path that looks up their format once per
    format id of the workbook (`_cell_style`) and gives the same text as `_full_cell_text`: going through every check for each
    cell was half the time a sheet took to convert (Pinned by: test_spreadsheet_fast_cells.py)."""
    if cell is None:
        return ""
    value = cell.value
    kind = type(value)
    if value is None:
        return ""
    # An error value (`t="e"`) is text the long way leaves without its format
    if (kind is str and cell.data_type != "e") or kind is float or kind is int or kind is datetime:
        reading = _READING.get()
        style = None if reading is None else _cell_style(cell, reading)
        if style is not None:
            text = _styled_text(value, kind, style)
            if text is not None:
                return text
    return _full_cell_text(cell)


def _styled_text(value: object, kind: type, style: _CellStyle) -> str | None:
    """`_full_cell_text` of a text, number or date under `style`, or None when it takes the long way after all."""
    if kind is str:
        text = _unescape_xstring(value)
        number_format = style.number_format
        return text.strip() if not number_format or "@" not in number_format else format_cell(text, number_format)
    if kind is datetime:
        return None if style.elapsed else format_cell(value, style.number_format)
    return None if style.special else format_cell(value, style.number_format)


def _cell_style(cell: object, reading: _CellReading) -> _CellStyle | None:
    """The `_CellStyle` of the cell's number format, or None when its format id cannot be read (the full path decides)."""
    format_id = _format_id(cell)
    if type(format_id) is not int:
        return None
    style = reading.cell_styles.get(format_id)
    if style is None:
        number_format = _number_format(cell)
        number_format = _BUILTIN_FORMAT_FIXES.get(number_format, number_format)
        style = reading.cell_styles[format_id] = _CellStyle(
            number_format, _is_elapsed_format(number_format),
            format_id in _EAST_ASIAN_DATE_FORMAT_IDS or _is_weekday_only(number_format))
    return style


def _full_cell_text(cell: object) -> str:
    value = _plain_value(cell.value)
    if isinstance(value, _CellPicture):
        reading = _READING.get()
        return reading.picture_text(value) if reading is not None and reading.picture_text is not None else ""
    if cell.data_type == "e" and isinstance(value, str):
        # Excel shows an error value (`t="e"`, a formula's cached `#N/A` too) without its number format; put into the text
        # section like text it came out as `#N/A 님` under `@" 님"`. Known by the cell type, so a text cell reading `#N/A` keeps
        # its format (Pinned by: test_spreadsheet.py::TestTextSections::test_xlsx_error_value_is_shown_without_its_format).
        return value
    number_format = _number_format(cell)
    number_format = _BUILTIN_FORMAT_FIXES.get(number_format, number_format)
    if isinstance(value, (date, time)) and _is_elapsed_format(number_format):
        # An ISO date cell (`t="d"`) arrives as a date whatever its format; under an elapsed format it is the duration from the
        # workbook's epoch, as for a serial. A number cell under an elapsed format openpyxl does not know (`[hhh]:mm`) is made a
        # duration from its serial while reading (`_elapsed_styles_as_durations`): through its date it lost its days (36 hours
        # shown as `12:00:00`, Pinned by: test_spreadsheet.py::TestElapsedTime::test_elapsed_format_openpyxl_does_not_know_is_a_duration)
        # and then Excel's 1900-02-29 (60 → `1416:00`). A date-only ISO cell (`t="d"`, a date) is that day at midnight, as in
        # `format_cell` (Pinned by: test_spreadsheet_cell_values_and_controls.py::TestIsoDateCellsWithAFormat).
        value = from_excel(to_excel(value, cell.parent.parent.epoch), timedelta=True)
    elif isinstance(value, timedelta) and number_format and _ELAPSED_FORMAT.search(number_format) \
            and not _is_elapsed_format(number_format):
        # openpyxl looks for an elapsed section in the raw first section, quoted text included, so a date under
        # `yyyy-mm-dd" [h]"` came as a duration and went out as `yyyy-00-dd [h]`. It is the serial number again: a date, a time
        # below 1, the number when negative (`format_cell`) (Pinned by: test_spreadsheet.py::TestElapsedSectionsInsideFormatLiterals).
        # Only a duration openpyxl made from such a format: a real duration (an ISO `PT36H` of a `t="d"` cell) stays one
        # (Pinned by: test_spreadsheet.py::TestElapsedSectionsInsideFormatLiterals::test_an_iso_duration_stays_a_duration).
        # A serial past the last date (9999-12-31) is the number, as under a plain date format: OverflowError rejected the whole
        # workbook (Pinned by: test_spreadsheet.py::TestElapsedSectionsInsideFormatLiterals::test_xlsx_serial_past_the_last_date_is_the_number).
        serial = to_excel(value)
        try:
            value = serial if serial < 0 else from_excel(serial, cell.parent.parent.epoch)
        except (OverflowError, ValueError):
            value = serial
    if _is_serial_zero_shown_as_date(value, number_format):
        return "0"
    if isinstance(value, (int, float)) and not isinstance(value, bool) and _format_id(cell) in _EAST_ASIAN_DATE_FORMAT_IDS:
        return _serial_date_text(value, cell.parent.parent.epoch)
    if isinstance(value, (int, float)) and not isinstance(value, bool) and value >= 0 and _is_weekday_only(number_format):
        # openpyxl does not take `aaa` for a date format. The serial becomes a date shown in the format, as `dddd` and XLS show
        # it (the day only): through `_serial_date_text` 45000.25 went out as '2023-03-15 06:00:00', and 45000.999999 rounded
        # to the next day (Pinned by: test_audit_spreadsheet_fixes.py::TestWeekdayFormatWithATime). A negative serial and one
        # past the calendar stay the number, as in XLS. Serial 0 is the number 0, as under any format that shows a date
        # (`_is_serial_zero_shown_as_date`, which sees only the midnight openpyxl makes for a date format): it came out as
        # `00:00:00` (Pinned by: test_audit_spreadsheet_fixes.py::TestWeekdayFormatWithATime::test_serial_zero_is_the_number).
        if value == 0:
            return "0"
        try:
            value = from_excel(value, cell.parent.parent.epoch)
        except (OverflowError, ValueError):
            pass
    text = format_cell(value, number_format)
    return _struck_runs(cell, text, number_format) if type(cell.value) is CellRichText else text


def _number_format(cell: object) -> str | None:
    """The display format of a cell. An undefined format id (164 missing from numFmts, an id outside the built-in range) is None
    (General format).

    openpyxl rejected such an id with IndexError when reading the cell format, making the whole document 'corrupted'. Excel opens
    it with the General format
    (Pinned by: test_core_spreadsheet.py::TestUndefinedNumberFormatId).
    """
    try:
        return _format_within_length(getattr(cell, "number_format", None))
    except IndexError:
        return None


def _is_serial_zero_shown_as_date(value: object, number_format: str | None) -> bool:
    """Whether this is serial 0 under a format that shows a date (openpyxl gives 0 as midnight `time(0)`).

    Excel shows this cell as '1900-01-00' (a nonexistent day). Emitting '00:00:00' would read as a time value and change the
    meaning. The original number 0 is shown — these are mostly date cells of empty forms and formula cells that returned 0. A 0
    under a time-only format is midnight and stays as is. XLS (`_xls_value`) is the same. Known accepted gap: 0 in the 1904 date
    system (1904-01-01) is also shown as 0 (Pinned by: test_spreadsheet.py::TestDateCellsOutsideTheDateRange).
    """
    return value == time(0) and isinstance(value, time) and bool(number_format) and _shows_date(number_format)


def _format_id(cell: object) -> int | None:
    """The number-format id of the cell style. It is in `_style` for fully loaded cells and in `style_array` for streamed cells."""
    try:
        style = cell._style if hasattr(cell, "_style") else cell.style_array
        return style.numFmtId
    except (AttributeError, IndexError, KeyError):
        return None


def _font_id(cell: object) -> int | None:
    """The font index of the cell style, found as in `_format_id`, for a loaded or a streamed cell (Pinned by:
    test_spreadsheet_strikethrough.py::TestXlsx::test_a_streamed_sheet_is_marked_too)."""
    try:
        style = cell._style if hasattr(cell, "_style") else cell.style_array
        return style.fontId
    except (AttributeError, IndexError, KeyError):
        return None


def _serial_date_text(value: float, epoch: datetime) -> str:
    """Excel serial → a time below 1, a date for an integer, otherwise date and time. A negative stays the original number (it would
    be a nonexistent day, `_negative_serial_text`)."""
    if value < 0:
        return _format_value(value)
    try:
        converted = from_excel(value, epoch)
    except (OverflowError, ValueError):
        return _format_value(value)
    if isinstance(converted, datetime) and float(value).is_integer():
        return converted.date().isoformat()
    return _format_value(converted)


def _plain_value(value: object) -> object:
    """When formulas are read as written, an array formula or a data table arrives as an object. Turn it into the formula text. Rich text (text
    whose font changes within the cell) is joined into one text with only the superscript/subscript pieces marked — joined as plain
    text, m² became m2
    (Pinned by: test_spreadsheet.py::TestSuperscriptInCells)."""
    if isinstance(value, CellRichText):
        return resolve_scripts("".join(_rich_piece(piece) for piece in value))
    if isinstance(value, MovedFormula):
        value = value.text()
    if isinstance(value, str):
        return _unescape_xstring(value)
    if isinstance(value, DataTableFormula):
        return _data_table_formula(dict(value))
    return value.text if isinstance(value, ArrayFormula) else value


def _data_table_formula(attributes: dict[str, str]) -> str:
    """The formula of a What-If data table (`<f t="dataTable" r1="A1" …/>`) as Excel shows it, `=TABLE(row input, column input)`.

    It has no formula text, only attributes: when formulas were read as written, openpyxl's object came out as
    `<openpyxl.worksheet.formula.DataTableFormula object at 0x…>`, a different text on every run
    (Pinned by: test_spreadsheet.py::TestDataTableFormulas). A two-variable table (`dt2D`) has the row input in `r1` and the
    column input in `r2`; a one-variable table has its one input in `r1`, the row input when `dtr` is set and the column input
    otherwise. An input cell that was deleted (`del1`, `del2`) is `#REF!`, as Excel shows it.
    """
    def flag(name: str) -> bool:
        return str(attributes.get(name, "")).strip().lower() in ("1", "true")

    first = "#REF!" if flag("del1") else str(attributes.get("r1") or "").strip()
    if flag("dt2D"):
        second = "#REF!" if flag("del2") else str(attributes.get("r2") or "").strip()
        return f"=TABLE({first},{second})"
    return f"=TABLE({first},)" if flag("dtr") else f"=TABLE(,{first})"


_VERTICAL_ALIGN_SCRIPTS = {"superscript": SUPERSCRIPT, "subscript": SUBSCRIPT}


def _rich_piece(piece: object) -> str:
    text, mark = _run_text(piece)
    return mark_script(text, mark) if mark else text


def _run_text(piece: object) -> tuple[str, str | None]:
    """The text of a run and its script mark."""
    if not isinstance(piece, TextBlock):
        return _unescape_xstring(str(piece)), None
    return _unescape_xstring(piece.text), _VERTICAL_ALIGN_SCRIPTS.get(getattr(piece.font, "vertAlign", None))


# OOXML strings (ST_Xstring) write characters that cannot appear in XML as `_xHHHH_`. Excel only writes control characters
# (0000–001F) and `_x005F_`, the underscore put in front of a literal `_xHHHH_`.
_XSTRING_ESCAPE = re.compile(r"_x(005[Ff]|00[01][0-9A-Fa-f])_")


def _unescape_xstring(text: str) -> str:
    """Turn the `_xHHHH_` notation in cell text back into characters (shared strings, inlineStr and formula result text alike).
    openpyxl does not decode it when reading.

    Excel writes the CR of an in-cell line break (CR LF) as `_x000D_`, giving `1차 출고_x000D_<br>2차 출고`. The CR is merged into a
    single line break. A vertical tab (`_x000B_`, a line break pasted from another program) is a line break too — removed as a
    control character, it glued words together as in `제시1)PACS`
    (same rule as PPTX. Pinned by: test_spreadsheet.py::test_vertical_tab_escape_in_a_cell_becomes_a_line_break).
    Notation that is not a control character (`_x0041_`) is not written by Excel, so it is left literally.
    Known accepted gap: openpyxl removes `_x005F_` beforehand in shared strings and rich text (`Text.content`). On that path a
    literal `_x000D_` (`_x005F_x000D_` in the file) cannot be told from a real CR, so it is read as a line break. Only inlineStr
    cells read by streaming still have `_x005F_`, so they are restored literally
    (Pinned by: test_spreadsheet.py::TestEscapedCharactersInStrings).
    """
    if "_x" not in text:
        return text
    unescaped = _XSTRING_ESCAPE.sub(lambda match: chr(int(match.group(1), 16)), text)
    return unescaped.replace("\r\n", "\n").replace("\r", "\n").replace("\v", "\n")


def _too_many_merges(archive: zipfile.ZipFile, sheet_names: list[str]) -> bool:
    """Whether the merge ranges of the sheets cover more than `_MAX_MERGED_CELLS` cells or are more than `_MAX_MERGE_RANGES`
    ranges — either way a full load costs too much (stops once a cap is exceeded)."""
    cells = ranges = 0
    for area in _merge_areas(archive, sheet_names):
        cells += area
        ranges += 1
        if cells > _MAX_MERGED_CELLS or ranges > _MAX_MERGE_RANGES:
            return True
    return cells > _MAX_MERGED_CELLS or ranges > _MAX_MERGE_RANGES


def _merge_areas(archive: zipfile.ZipFile, sheet_names: list[str]) -> Iterator[int]:
    """The number of cells each usable merge range of the sheets covers, one range at a time."""
    for name in sheet_names:
        xml = archive.read(name)
        if b"mergeCell" not in xml:
            continue
        for match in _MERGE_REF.finditer(xml):
            reference = html.unescape((match.group(1) or match.group(2) or b"").decode("utf-8", errors="replace"))
            if not reference.strip():
                # `ref=""` — an empty group is None, so decode blew up (Pinned by: test_spreadsheet.py::TestEmptyRangeReferences)
                continue
            try:
                bounds = range_boundaries(reference.strip())
            except (ValueError, TypeError):
                continue
            if None in bounds:
                # A column name without rows (`ref="abc"`) gave None and the subtraction blew up
                # (Pinned by: test_core_spreadsheet.py::TestMergeReferenceWithoutRows)
                continue
            min_col, min_row, max_col, max_row = bounds
            if min_col > max_col or min_row > max_row:
                # A reversed range was counted as negative and cancelled out a large merge (`_readable_merges` discards it.
                # Pinned by: test_office_round45.py::TestMalformedMergeRangeAndTheMergeLimit)
                continue
            yield (max_col - min_col + 1) * (max_row - min_row + 1)


def _pivot_cache_bytes(archive: zipfile.ZipFile) -> int:
    """Total uncompressed size of the pivot cache definitions the workbook points to through relationships and of the parts
    (records) those definitions point to.

    Counted by following relationships as openpyxl does. Counting by path name (`xl/pivotCache/`) would miss caches kept at other
    paths.
    """
    names = set(archive.namelist())
    sizes = {info.filename: info.file_size for info in archive.infolist()}
    # Each is looked at once and counted for every relationship that names it: 4,000 names of one with 4,000 relationships, a
    # workbook of 27 KB, took 14 s (Pinned by: test_audit_spreadsheet.py::TestPartsReferencedManyTimes)
    named = Counter(_related(archive, names, _workbook_path(archive, names), kind=_PIVOT_CACHE_DEFINITION).values())
    return sum(times * (sizes.get(definition, 0) + sum(sizes.get(part, 0) for part in _related(archive, names, definition).values()))
               for definition, times in named.items())
