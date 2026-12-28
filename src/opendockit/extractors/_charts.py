"""OOXML charts and SmartArt as data, shared by PPTX, DOCX, HWPX and Excel.

- A chart (`c:chartSpace`) uses the same XML in PPTX, DOCX and HWPX (`Chart/chart*.xml`). It goes in as a table of its
  values, not as a picture: an LLM reads numbers rather than bar shapes. The new chart kinds (`cx:chartSpace`) use the
  same XML in PPTX and DOCX.
- SmartArt uses the same data part (`dgm:dataModel`) in PPTX and DOCX.
"""

from bisect import bisect_right
from collections.abc import Callable, Iterable, Iterator
from datetime import datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation, Overflow
from itertools import islice
import posixpath
import re
from types import ModuleType

from lxml import etree

from opendockit._compat import sum
from opendockit.extractors._lists import MAX_LEVEL, cell_level_mark
from opendockit.extractors._notation import omitted_rows_warning
from opendockit.extractors._package import _PACKAGE_RELATIONSHIPS, _relationships_of, _resolve_target, decimal_int, named_part, parse_part
from opendockit.markdown import TableGrid, render_table, solid_length


_C = "http://schemas.openxmlformats.org/drawingml/2006/chart"
_CX = "http://schemas.microsoft.com/office/drawing/2014/chartex"
_A = "http://schemas.openxmlformats.org/drawingml/2006/main"
_DGM = "http://schemas.openxmlformats.org/drawingml/2006/diagram"


_SMARTART_LAYOUT_POINTS = {"pres", "parTrans", "sibTrans", "doc"}
# Charts drawn from pairs of horizontal and vertical values. They have no category axis.
_XY_CHARTS = {"scatterChart", "bubbleChart"}
# Name put in front of an axis title. Charts with value axes only (c:valAx — scatter, bubble) tell X from Y by the axis position
# (c:axPos).
_AXIS_LABELS = {"catAx": "Category axis", "dateAx": "Category axis", "valAx": "Value axis", "serAx": "Series axis"}
_HORIZONTAL_AXIS_POSITIONS = {"b", "t"}
# Text erased before looking for date/time letters in a display format: quoted text, bracketed sections (color, locale, condition;
# elapsed time [h] is kept), and the one character after a backslash, fill or repeat.
# Deliberate: a bracketed section holds no `[` (here and in `_FORMAT_TOKEN`). A `[` with no `]` was scanned to the end of the format
# from every `[`, for every chart point (a 20,000-character format on 40 points took 6 seconds)
# (Pinned by: test_audit_core.py::TestChartFormatWithManyOpenBrackets).
_FORMAT_LITERALS = re.compile(r'"[^"]*"|\[(?![hms]+\])[^\[\]]*\]|[\\_*].')
_LAST_DATE_SERIAL = 2_958_465  # 9999-12-31
# Largest point index a chart can write (`_point_index`; xsd:unsignedInt)
_MAX_POINT_INDEX = 2**32 - 1
# Digits a whole chart value is always written with in full (`_whole_number`)
_WHOLE_DIGITS = 21
# Longest display format that is applied (the longest Excel accepts). A format is read again for every point of a chart, so a
# 20,000-character format on 8,000 points (a 40 KB file) took 30 seconds. With a longer format the value stays as written, as with
# any format that is not handled (Pinned by: test_audit_core.py::TestChartFormatWithManyOpenBrackets).
_MAX_FORMAT_CHARS = 255
# Levels of multi-level categories (c:multiLvlStrRef) that are joined into a label: the innermost ones, in the order of the file.
# Real charts have two or three; every point joins every level, so 16,000 levels of one point each (a 125 KB file) took 11.7 s and
# 1 GB. The outer levels past them are left out (Pinned by: test_audit_core.py::TestChartCategoriesOfManyLevels).
_MAX_CATEGORY_LEVELS = 8
# Empty cells a chart's value table may hold. A row is built for every point index of any series, with a cell for every series,
# so series that each use their own point indexes make a table of series × points cells, nearly all empty: 300 series of 200
# points (a 186 KB PPTX) built 18 million cells, 20.6 s and 1.5 GB. Empty cells have no text, so the character limit never stops
# them; past this many the remaining rows are left out with a warning (Pinned by:
# test_office_table_char_limit.py::TestChartSeriesOnTheirOwnPoints).
_MAX_EMPTY_VALUE_CELLS = 1_000_000
# Tokens of one section of a value display format (`_unit_format`): quoted text, the one character after a backslash, a currency
# symbol ([$₩-412]), other brackets (color, condition), fill/spacing (`*x`, `_x`), digit placeholders (0 # ? , .), any other character.
_FORMAT_TOKEN = re.compile(r'"([^"]*)"|\\(.)|\[\$([^\[\]-]*)(?:-[^\[\]]*)?\]|(\[[^\[\]]*\])|[_*].|([0#?,.])|(.)', re.DOTALL)
_FORMAT_COLORS = re.compile(r"\[(?:black|blue|cyan|green|magenta|red|white|yellow|color\s*\d{1,2})\]", re.IGNORECASE)
# Symbols Excel shows as literal text even without quotes. Formats with other characters (date y/m/d, exponent E, text @, % …)
# are not handled.
_FORMAT_PLAIN_LITERALS = frozenset("$-+()/: ")
# Upper bound on the magnitude of a value a format is applied to. Beyond it, exponent notation as in `_number` is better.
_UNIT_FORMAT_LIMIT = Decimal("1e15")
# Text of a text box inside a chart (c:userShapes → chart drawing part). Used to lay a unit ('(단위: 억원)', "unit: 100M KRW") or a
# source over the chart.
_CHART_DRAWING = "http://schemas.openxmlformats.org/drawingml/2006/chartDrawing"
_RELATIONSHIP_ID = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"


# ---- Charts ------------------------------------------------------------------------------------------------------

def render_chart(chart_space: etree._Element, table: Callable[[list[list[str]]], str] = render_table,
                 text_boxes: Callable[[str], list[str]] | None = None, room: int | None = None,
                 warnings: list[str] | None = None) -> str:
    """`c:chartSpace` → "[Chart] title" + axis title line + lines of the text boxes inside the chart + value table. `table` turns the
    value table's rows into text (`embedded_table` inside a table cell). `text_boxes` maps a relationship id of the chart part to
    the lines of the text boxes in that part (none if missing or unreadable). `room` is the number of characters the output can
    still take before it is over the character limit (None: no limit); the value rows stop once their cell text passes it
    (`_value_rows`). Rows left out because the value table holds too many empty cells are reported in `warnings`
    (`_MAX_EMPTY_VALUE_CELLS`).

    Category-axis charts (bar, line, pie …) merge every chart in the plot area (the bars + lines of a combo chart) into one row per
    category. Scatter and bubble charts have no categories, so each series puts its X/Y(/size) value pairs in rows
    (Pinned by: test_office.py::TestPptx::test_scatter_chart_values_are_kept, test_combo_chart_keeps_series_of_every_plot).
    Axis titles go on one line right under the title. Charts whose unit ("단위: 억원") is only in an axis title are common
    (Pinned by: test_office.py::TestChartAxes::test_axis_titles_are_kept_under_the_chart_title).
    Text boxes laid over the chart (c:userShapes) go one per line under the axis titles. The unit was lost in charts where
    '(단위: 억원)' is only in a text box
    (Pinned by: test_office_chart_units_and_ole.py::TestChartUserShapes).
    """
    chart = chart_space.find(f"{{{_C}}}chart")
    if chart is None:
        return ""
    title_element = chart.find(f"{{{_C}}}title")
    title = _title_text(title_element) if title_element is not None else ""

    category_series, xy_series = [], []
    plot_area = chart.find(f"{{{_C}}}plotArea")
    for plot in plot_area if plot_area is not None else []:
        name = etree.QName(plot).localname if isinstance(plot.tag, str) else ""
        if not name.endswith("Chart"):
            continue
        for series in plot.iterchildren(f"{{{_C}}}ser"):
            if name in _XY_CHARTS:
                xy_series.append((_series_order(series), series))
            else:
                category_series.append((_series_order(series), series, _shown_value_format(plot, series, plot_area)))

    # Series order is c:order regardless of the chart kind (in a combo chart bars and lines may alternate).
    category_series.sort(key=lambda item: item[0])
    xy_series = [series for _, series in sorted(xy_series, key=lambda item: item[0])]

    head = "\n".join(line for line in (f"[Chart] {title}".strip(), _axis_titles(plot_area),
                                       *_user_shape_lines(chart_space, text_boxes)) if line)
    tables = [_category_table([series for _, series, _ in category_series], table,
                              _is_flagged(chart_space.find(f"{{{_C}}}date1904")), _date_axis_format(plot_area),
                              [shown for _, _, shown in category_series], room, warnings),
              _xy_table(xy_series, table, room)]
    return "\n\n".join(part for part in (head, *tables) if part)


def related_text_boxes(part: object) -> Callable[[str], list[str]]:
    """Relationship id of a python-docx / python-pptx part → lines of the text boxes in the target part (`text_boxes` of
    `render_chart`). No lines for broken or external relationships.

    The lines are kept on the target part and go away with it: a part that many charts name is read once. It was parsed
    again for every chart, so 400 charts on one part of 480,000 empty elements, a 281 KB document, took 12 s (deliberate.
    Pinned by: test_office_chart_units_and_ole.py::TestTextBoxesSharedByCharts)."""
    def lines(relationship: str) -> list[str]:
        try:
            target = part.rels[relationship].target_part
            data = getattr(target, "blob", None)
        except (KeyError, ValueError, AttributeError):
            return []
        if "_converter_text_boxes" not in target.__dict__:
            target._converter_text_boxes = text_box_lines(data)
        return target._converter_text_boxes

    return lines


def package_text_boxes(load_part: Callable[[str], bytes | None], name: str,
                       once: Callable[[str, Callable[[], list[str]]], list[str]]) -> Callable[[str], list[str]]:
    """Relationship id of the archive part `name` (`<folder>/_rels/<name>.rels`) → lines of the text boxes in the target part
    (`text_boxes` for HWPX and XLSX charts). `load_part` maps a name inside the archive to bytes. No lines if the relationships part
    is missing or broken, or the relationship is external. `once` gives what was read before for a target of this document, or
    reads it: a part that many charts name is read once, as in `related_text_boxes` (400 charts on one part of a million empty
    elements, a 252 KB workbook, took 25 s)."""
    def lines(relationship: str) -> list[str]:
        data = load_part(_relationships_of(name))
        root = parse_part(data) if data else None
        for element in root.iter(f"{{{_PACKAGE_RELATIONSHIPS}}}Relationship") if root is not None else []:
            if element.get("Id") == relationship and element.get("TargetMode") != "External":
                target = _resolve_target(posixpath.dirname(name), element.get("Target", ""))
                return once(target, lambda: text_box_lines(load_part(named_part(target, lambda part: load_part(part) is not None))))
        return []

    return lines


def text_box_lines(data: bytes | None) -> list[str]:
    """Paragraph text of the text boxes in a chart drawing part. The same text only once. An empty list if the part is missing or
    broken."""
    drawing = parse_part(data) if data else None
    if drawing is None:
        return []
    lines = (line for body in drawing.iter(f"{{{_CHART_DRAWING}}}txBody") for paragraph in body.iter(f"{{{_A}}}p")
             for line in drawing_paragraph_lines(paragraph))
    return list(dict.fromkeys(lines))


def _user_shape_lines(chart_space: etree._Element, text_boxes: Callable[[str], list[str]] | None) -> list[str]:
    """Lines of the text boxes in the chart drawing part (r:id of c:userShapes). An empty list if there is no such reference."""
    reference = chart_space.find(f"{{{_C}}}userShapes")
    relationship = reference.get(_RELATIONSHIP_ID) if reference is not None else None
    return text_boxes(relationship) if text_boxes is not None and relationship else []


def embedded_table(outer: TableGrid) -> Callable[[list[list[str]]], str]:
    """A `table` (`render_chart`, `render_chartex`) that hands the value table of a chart inside a table cell to the outer table:
    rows → inner `TableGrid` → `outer.embed` placeholder. Putting Markdown table text in the cell made a mess of `\\|` and `<br>` —
    this is the same path as a table inside a table (DOCX, HWPX.
    Pinned by: test_office_cells_and_notes.py::TestDocxObjectsInsideTableCells, test_hwp_heads_and_shapes.py::TestChartInsideATableCell)."""
    def table(rows: list[list[str]]) -> str:
        grid = TableGrid()
        for row_index, row in enumerate(rows):
            for col_index, text in enumerate(row):
                grid.place(row_index, col_index, text)
        return outer.embed(grid)

    return table


def render_chartex(chart_space: etree._Element, table: Callable[[list[list[str]]], str] = render_table,
                   room: int | None = None, warnings: list[str] | None = None) -> str:
    """`cx:chartSpace` (the new chart kinds: waterfall, treemap, sunburst, histogram, funnel …) → "[Chart] title" + value table
    (`table`, `room` and `warnings`, same as in `render_chart`).

    The category names (cx:strDim) and first numeric dimension (cx:numDim) of the data (cx:data) a series (cx:series) points to go
    one row per category, the levels of multi-level categories joined as in `_points`. If no value is found at all the result
    is an empty string — the caller uses the fallback picture (mc:Fallback)
    (Pinned by: test_office.py::TestPptxLayoutAndEmbeddedObjects).
    """
    data = {element.get("id", ""): element for element in chart_space.iter(f"{{{_CX}}}data")}
    names, values = [], []
    categories: dict[int, str] = {}
    for series in chart_space.iter(f"{{{_CX}}}series"):
        reference = series.find(f"{{{_CX}}}dataId")
        source = data.get(reference.get("val", "") if reference is not None else "")
        column = _chartex_points(source.find(f"{{{_CX}}}numDim")) if source is not None else {}
        if not column:
            continue
        names.append(_chartex_text(series.find(f"{{{_CX}}}tx")) or f"Series {len(names) + 1}")
        values.append(column)
        for index, label in _chartex_categories(source.find(f"{{{_CX}}}strDim")).items():
            categories.setdefault(index, label)

    if not values:
        return ""
    title = _chartex_text(chart_space.find(f"{{{_CX}}}chart/{{{_CX}}}title/{{{_CX}}}tx"))
    return f"[Chart] {title}".strip() + "\n\n" + _value_table(names, categories, values, table, room, warnings)


def _chartex_points(dimension: etree._Element | None) -> dict[int, str]:
    """First-level (cx:lvl) values of cx:strDim / cx:numDim as {point index: text}. Unlike `c:pt`, the text sits directly under cx:pt."""
    level = dimension.find(f"{{{_CX}}}lvl") if dimension is not None else None
    if level is None:
        return {}
    return {index: point.text or "" for point in level.iterchildren(f"{{{_CX}}}pt")
            if (index := _point_index(point.get("idx"))) is not None}


def _chartex_categories(dimension: etree._Element | None) -> dict[int, str]:
    """Category names of cx:strDim as {point index: text}, the levels (cx:lvl, innermost first, as many as `_points` reads)
    joined outer → inner as for c:multiLvlStrRef: a treemap's 'North Delhi', a sunburst's 'App Network issues'. With the
    innermost level only, the same reason under three channels came out three times with nothing to tell them apart
    (Pinned by: test_office.py::TestPptxLayoutAndEmbeddedObjects::test_chartex_categories_of_several_levels_are_joined)."""
    if dimension is None:
        return {}
    levels = [{index: point.text or "" for point in level.iterchildren(f"{{{_CX}}}pt")
               if (index := _point_index(point.get("idx"))) is not None}
              for level in islice(dimension.iterchildren(f"{{{_CX}}}lvl"), _MAX_CATEGORY_LEVELS)]
    if len(levels) < 2:
        return levels[0] if levels else {}
    return _joined_levels(levels)


def _chartex_text(text: etree._Element | None) -> str:
    """Text of cx:tx: the cell reference cache (cx:v) or rich text (a:t; a line break a:br becomes a space)."""
    if text is None:
        return ""
    pieces = [" " if node.tag == f"{{{_A}}}br" else node.text or ""
              for node in text.iter(f"{{{_CX}}}v", f"{{{_A}}}t", f"{{{_A}}}br")]
    return " ".join("".join(pieces).split())


def _axis_titles(plot_area: etree._Element | None) -> str:
    """Titles of the visible axes on one line, "Category axis: 기준월 / Value axis: 단위: 억원". The title of a deleted axis (c:delete)
    is not on screen, so it is left out."""
    if plot_area is None:
        return ""
    axes = [(etree.QName(child).localname, child) for child in plot_area if isinstance(child.tag, str)]
    axes = [(name, axis) for name, axis in axes if name in _AXIS_LABELS]
    has_only_value_axes = all(name == "valAx" for name, _ in axes)

    titles = []
    for name, axis in axes:
        title_element = axis.find(f"{{{_C}}}title")
        title = _title_text(title_element) if title_element is not None else ""
        if not title or _is_flagged(axis.find(f"{{{_C}}}delete")):
            continue
        label = _AXIS_LABELS[name]
        if has_only_value_axes:
            position = axis.find(f"{{{_C}}}axPos")
            is_horizontal = position is not None and position.get("val") in _HORIZONTAL_AXIS_POSITIONS
            label = "X axis" if is_horizontal else "Y axis"
        titles.append(f"{label}: {title}")
    # The X axis is written before the Y axis (in the file the value axes are in creation order). The same title on a secondary axis
    # appears only once.
    return " / ".join(dict.fromkeys(sorted(titles, key=lambda title: title.startswith("Y axis"))))


def _is_flagged(element: etree._Element | None) -> bool:
    """True/false elements such as c:delete and c:date1904. An element that is present without val is true (the schema default)."""
    return element is not None and element.get("val", "1") not in ("0", "false")


def _date_axis_format(plot_area: etree._Element | None) -> str:
    """Display format of the date axis (c:dateAx). Used only when the category cache has no date format."""
    number_format = plot_area.find(f"{{{_C}}}dateAx/{{{_C}}}numFmt") if plot_area is not None else None
    return number_format.get("formatCode", "") if number_format is not None else ""


def _category_table(series_list: list[etree._Element], table: Callable[[list[list[str]]], str], date1904: bool,
                    axis_format: str, shown_formats: list[str], room: int | None, warnings: list[str] | None) -> str:
    if not series_list:
        return ""
    # The label of a category is that of the first series that has one
    owners: dict[int, _Points] = {}
    for series in series_list:
        labels = _category_labels(series.find(f"{{{_C}}}cat"), date1904, axis_format)
        for index in labels:
            owners.setdefault(index, labels)
    categories = _Points(owners, lambda index, labels: labels.get(index))
    values = [_value_points(series.find(f"{{{_C}}}val"), shown)
              for series, shown in zip(series_list, shown_formats, strict=True)]
    names = [_series_name(series, number) for number, series in enumerate(series_list, start=1)]
    return _value_table(names, categories, values, table, room, warnings)


class _Points:
    """Points of a series {point index: text} whose display text (`show`: date, percentage, unit …) is worked out only when the
    point is read (`get`). Worked out for every cached point up front, a chart of 1,000,000 points spent seconds on values that
    the character limit then left unwritten (Pinned by: test_office_table_char_limit.py::TestChartValuesPastTheLimit)."""

    __slots__ = ("_points", "_show")

    def __init__(self, points: dict[int, object], show: Callable[[int, object], str] | None = None) -> None:
        self._points = points
        self._show = show

    def __iter__(self) -> Iterator[int]:
        return iter(self._points)

    def get(self, index: int, missing: str = "") -> str:
        if index not in self._points:
            return missing
        value = self._points[index]
        return self._show(index, value) if self._show is not None else value


def _value_table(names: list[str], categories: dict[int, str] | _Points, values: list[dict[int, str]] | list[_Points],
                 table: Callable[[list[list[str]]], str], room: int | None, warnings: list[str] | None = None) -> str:
    """One row per category, one column per series. Rows are built only from the indexes of points that really exist — trusting
    ptCount, a single number would make a huge table. The rows stop once they hold `_MAX_EMPTY_VALUE_CELLS` empty cells, and the
    rows left out are reported in `warnings` (`_value_rows`)."""
    indexes = sorted(set(categories).union(*values))
    rows = ([categories.get(index, str(index + 1)), *(_number(column.get(index, "")) for column in values)] for index in indexes)
    return table([["Category", *names], *_value_rows(rows, room, len(indexes), warnings)])


def _value_rows(rows: Iterable[list[str]], room: int | None, total: int | None = None,
                warnings: list[str] | None = None) -> list[list[str]]:
    """The value rows of a chart, up to the first row at which their cell text (`solid_length`) passes `room` — the characters the
    output can still take before it is over the character limit. Every cell read is written, so a chart stopped there is over the
    limit as the full one is, and `exceeded` stays exact (the header row is not counted: it undercounts).

    A chart had no limit of its own: the slide or block it sits in was counted only once the whole table had been built, so
    1,000,000 cached points (a 5 MB PPTX) took 9 s and 2.5 GB. Deliberate: `max_chars` is the only volume limit, as for table rows,
    so there is no fixed cap on points (Pinned by: test_office_table_char_limit.py::TestChartValuesPastTheLimit).

    With `total` (the number of rows `rows` gives), the rows also stop once they hold more than `_MAX_EMPTY_VALUE_CELLS` empty
    cells, which the character limit cannot see, and the rows left out are reported in `warnings` with the table grid's warning
    (`omitted_rows_warning`). Only empty cells are bounded: a table of values is still read to the character limit, however
    many points it has (Pinned by: test_office_table_char_limit.py::TestChartSeriesOnTheirOwnPoints)."""
    if room is None and total is None:
        return list(rows)
    kept, counted, empty = [], 0, 0
    for row in rows:
        if total is not None and empty > _MAX_EMPTY_VALUE_CELLS:
            if warnings is not None:
                warnings.append(omitted_rows_warning(total - len(kept)))
            break
        kept.append(row)
        if total is not None:
            empty += row.count("")
        if room is not None:
            counted += sum(solid_length(cell) for cell in row if cell)
            if counted > room:
                break
    return kept


def _category_labels(element: etree._Element | None, date1904: bool, axis_format: str) -> _Points:
    """Category names {point index: text}. Text (c:strRef) is left as is; numbers (c:numRef, c:numLit) become a date when the display
    format is a date, and are otherwise tidied like values. Date categories came out as Excel serial numbers (46023.0)
    (Pinned by: test_office.py::TestChartAxes::test_date_categories_are_shown_as_dates)."""
    points = _points(element)
    cache = next(element.iter(f"{{{_C}}}numCache", f"{{{_C}}}numLit"), None) if element is not None else None
    if cache is None:
        return _Points(points)
    cache_format = cache.findtext(f"{{{_C}}}formatCode") or ""
    return _Points(points, lambda _, value: _format_date(value, cache_format, date1904) or _format_date(value, axis_format, date1904)
                   or _number(value))


def _sheet_format() -> ModuleType:
    """`_sheet_format`, imported when a chart needs it: it loads the readers of spreadsheets, which a DOCX or a PPTX does not
    otherwise need (Pinned by: test_converter.py::TestExtractorsImportedOnFirstUse)."""
    from opendockit.extractors import _sheet_format

    return _sheet_format


def _format_date(value: str, format_code: str, date1904: bool) -> str | None:
    """Excel serial number → `2026-01-01` (`2026-01-01 09:30` when the format shows a time, `09:30` when it shows only a time). None
    if the format is not a date format or the value cannot be a date. A format without a day gives `2026-01`, year only `2026`. The
    literal look of the format ('년', '월', weekday names) is not imitated — it is the same ISO notation as the spreadsheet
    extractor's dates."""
    if len(format_code) > _MAX_FORMAT_CHARS:
        return None
    letters = set(_FORMAT_LITERALS.sub("", format_code).lower())
    has_time = bool(letters & {"h", "s"})
    has_date = bool(letters & {"y", "d"}) or ("m" in letters and not has_time)
    try:
        serial = float(value)
    except ValueError:
        return None
    # The 1904 system starts 1,462 days later, so its last date has a serial that much smaller. Checked against the 1900 limit only,
    # 9999-12-31 of the 1900 system overflowed and the document was rejected as corrupted
    # (Pinned by: test_audit_core.py::TestChartDateCategoryPastTheLastDate).
    if not (has_date or has_time) or not 0 <= serial <= _LAST_DATE_SERIAL - (1462 if date1904 else 0):
        return None

    # The base date of the 1900 system is 1899-12-30 (Excel counts the nonexistent 1900-02-29, so dates before it are one day late).
    epoch = datetime(1904, 1, 1) if date1904 else datetime(1899, 12, 30 if serial >= 60 else 31)
    if not has_date and "[" in format_code and _sheet_format()._is_elapsed_format(format_code):
        # Elapsed time adds up past a day, as in a cell (`_sheet_format._elapsed_text`): 1.5 under `[h]:mm` is `36:00`. It came
        # out as the time of day, `12:00` (Pinned by: test_office.py::TestChartAxes::test_elapsed_time_values_add_up_past_a_day).
        return _sheet_format()._elapsed_text(timedelta(days=serial), format_code)
    moment = epoch + timedelta(seconds=round(serial * 86_400))
    time = moment.strftime("%H:%M:%S" if moment.second else "%H:%M")
    if not has_date:
        return time
    if has_time:
        return f"{moment.date().isoformat()} {time}"

    # A format that shows no day (d) or weekday (aaa) gives `YYYY-MM`, and `YYYY` when there is no month either. Appending a day 1
    # that is not there made it read as a value known to the day — the same rule as Excel cell dates (`_sheet_format._date_text`)
    # (Pinned by: test_office.py::TestChartAxes::test_date_categories_are_shown_as_dates).
    if letters & {"d", "a"}:
        return moment.date().isoformat()
    return f"{moment.year:04d}-{moment.month:02d}" if "m" in letters else f"{moment.year:04d}"


def _xy_table(series_list: list[etree._Element], table: Callable[[list[list[str]]], str], room: int | None) -> str:
    if not series_list:
        return ""
    has_size = any(series.find(f"{{{_C}}}bubbleSize") is not None for series in series_list)
    header = ["Series", "X", "Y", *(["Size"] if has_size else [])]

    def rows() -> Iterator[list[str]]:
        for number, series in enumerate(series_list, start=1):
            name = _series_name(series, number)
            x_values, y_values = _value_points(series.find(f"{{{_C}}}xVal")), _value_points(series.find(f"{{{_C}}}yVal"))
            sizes = _value_points(series.find(f"{{{_C}}}bubbleSize"))
            for index in sorted(set(x_values) | set(y_values)):
                row = [name, _number(x_values.get(index, str(index + 1))), _number(y_values.get(index, ""))]
                if has_size:
                    row.append(_number(sizes.get(index, "")))
                yield row

    return table([header, *_value_rows(rows(), room)])


def _points(element: etree._Element | None) -> dict[int, str]:
    """Cached values of c:cat / c:val / c:xVal / c:yVal as {point index: text}.

    Multi-level categories (c:multiLvlStrRef) list their levels (c:lvl) innermost first, and an outer level has a value only at the
    first point of a group (it carries on until the next value). They are joined outer → inner with spaces, giving "2024 상반기". With
    only the innermost level there was no telling which year '상반기' (first half) / '하반기' (second half) belonged to
    (Pinned by: test_office.py::TestChartAxes::test_multi_level_categories_join_the_outer_levels).
    """
    if element is None:
        return {}
    levels = [_level_points(level) for level in islice(element.iter(f"{{{_C}}}lvl"), _MAX_CATEGORY_LEVELS)]
    if len(levels) < 2:
        return levels[0] if levels else _level_points(element)
    return _joined_levels(levels)


def _joined_levels(levels: list[dict[int, str]]) -> dict[int, str]:
    """The labels of multi-level categories, innermost level first, joined outer → inner with spaces; an outer level's value
    carries on until its next one (`_points`, `_chartex_categories`)."""
    points = {}
    outer_levels = [(sorted(level), level) for level in reversed(levels[1:])]
    for index in sorted(set().union(*levels)):
        labels = []
        for starts, level in outer_levels:
            position = bisect_right(starts, index)
            labels.append(level[starts[position - 1]] if position else "")
        labels.append(levels[0].get(index, ""))
        points[index] = " ".join(label for label in labels if label)
    return points


def _level_points(container: etree._Element) -> dict[int, str]:
    points = {}
    for point in container.iter(f"{{{_C}}}pt"):
        index = _point_index(point.get("idx"))
        value = point.find(f"{{{_C}}}v")
        if index is not None and value is not None:
            points.setdefault(index, value.text or "")
    return points


def _point_index(value: str | None) -> int | None:
    """Point index (`idx` of c:pt / cx:pt, an unsigned 32-bit number). None when it is not decimal digits or is past that range: a
    point that cannot exist is left out. An index of exactly 4,300 digits passed `decimal_int`, and the category written for it
    (`index + 1`) could not be turned into text, so the document was rejected (Pinned by:
    test_office_robustness.py::TestHugeNumbersInOfficeDocuments::test_chart_point_index_past_the_unsigned_range_is_left_out)."""
    index = decimal_int(value, None)
    return index if index is not None and index <= _MAX_POINT_INDEX else None


def _value_points(element: etree._Element | None, shown_format: str = "") -> _Points:
    """Values of c:val / c:xVal / c:yVal / c:bubbleSize as {point index: text}. When the display format (c:formatCode of the cache,
    or the formatCode of the c:pt when it differs per point) is a percentage, `25.3%` is written (decimal places as in the format).
    It went out as 0.253 and was not read as 25.3% (Pinned by:
    test_office.py::TestChartAxes::test_values_with_a_percent_format_are_shown_as_percentages). A simple number format with a text
    unit gives `1,200억원` (`_format_units`); other formats leave the value as is. When the cache format is General (or absent),
    `shown_format` (the format of the data labels / value axis, `_shown_value_format`) is used instead.
    """
    points = _points(element)
    cache = next(element.iter(f"{{{_C}}}numCache", f"{{{_C}}}numLit"), None) if element is not None else None
    if cache is None:
        return _Points(points)
    cache_format = cache.findtext(f"{{{_C}}}formatCode") or ""
    if cache_format.strip().lower() in ("", "general"):
        cache_format = shown_format or cache_format
    formats = {index: point.get("formatCode") for point in cache.iterchildren(f"{{{_C}}}pt")
               if point.get("formatCode") and (index := _point_index(point.get("idx"))) is not None}
    if not cache_format and not formats:
        return _Points(points)
    return _Points(points, lambda index, value: _format_value(value, formats.get(index, cache_format)))


def _shown_value_format(plot: etree._Element, series: etree._Element, plot_area: etree._Element) -> str:
    """Format in which the values of a category-axis chart series are shown on screen: the format of the visible data labels
    (c:dLbls — the series' own, otherwise the chart's), otherwise the format of the visible value axis (c:valAx — found through the
    chart's c:axId). A format that follows the source cell format (sourceLinked) and deleted labels/axes give an empty string.

    In charts whose unit is only in the label/axis format and not in the value cache (the cache is General), 1200 came out without a
    unit. Deliberate: used only when the cache format is General (`_value_points`) — the cache format is the source cell's format
    (Pinned by: test_office_chart_units_and_ole.py::TestChartUnitsOnLabelsAndValueAxis).
    """
    labels = series.find(f"{{{_C}}}dLbls")
    labels = plot.find(f"{{{_C}}}dLbls") if labels is None else labels
    if labels is not None and not _is_flagged(labels.find(f"{{{_C}}}delete")) \
            and _is_flagged(labels.find(f"{{{_C}}}showVal")):
        own = _own_number_format(labels)
        if own:
            return own

    # The value axis format (`0%`) of a 100% stacked chart is the scale of the cumulative share, not the format of the values — 1200
    # would become 120000%.
    grouping = plot.find(f"{{{_C}}}grouping")
    if grouping is not None and grouping.get("val") == "percentStacked":
        return ""
    axis_ids = {axis.get("val") for axis in plot.iterchildren(f"{{{_C}}}axId")}
    for axis in plot_area.iterchildren(f"{{{_C}}}valAx"):
        axis_id = axis.find(f"{{{_C}}}axId")
        if axis_id is not None and axis_id.get("val") in axis_ids and not _is_flagged(axis.find(f"{{{_C}}}delete")):
            return _own_number_format(axis)
    return ""


def _own_number_format(element: etree._Element) -> str:
    """Format of c:numFmt (an empty string for a sourceLinked format, which follows the source cell format)."""
    number_format = element.find(f"{{{_C}}}numFmt")
    if number_format is None or number_format.get("sourceLinked", "0").strip().lower() in ("1", "true"):
        return ""
    return number_format.get("formatCode", "")


def _format_value(value: str, format_code: str) -> str:
    """`25.3%` when the display format is a percentage, `1,200억원` for a simple number format with a text unit, otherwise the value
    as is."""
    return _format_percent(value, format_code) or _format_units(value, format_code) or value


def _format_units(value: str, format_code: str) -> str | None:
    """Value in a number format with a text unit (`#,##0"억원"`, `"₩"#,##0`, `#,##0,"천원"`) → `1,200억원`. None for unhandled formats
    and non-numeric values.

    Charts whose unit is only in the format are common, so 1200 came out without a unit (Pinned by:
    test_office_chart_units_and_ole.py::TestChartValueUnits). Excel formats are not imitated in full: only sections whose literals
    (quotes, backslash, currency symbol [$₩-412], `$-+()/: `) sit only before and after the digit placeholders (0 # ? , .) are
    followed, applying digit grouping (,), division by thousands (trailing ,) and decimal places (0 pads, # only when needed). A
    format with no text unit (`#,##0`) leaves the value as is, as before — rounding to the placeholders would only lose value. A
    negative number puts its absolute value in the second section if there is one, otherwise gets a leading `-`. Conditions
    ([>=1000]), dates, exponents, text (@) and a zero under three or more sections give None. Rounding is half away from zero, as
    in Excel.
    Deliberate: when the second section has no literal showing that the value is negative (its literals equal the first section's
    or the section is empty — `#,##0"억원";[Red]#,##0"억원"`), `-` is added. Colors are discarded, so -300 went out as `300억원` and a
    loss read as a profit — the same rule as Excel cells (`_sheet_format._format_section`)
    (Pinned by: test_office_chart_units_and_ole.py::TestChartNegativeSectionWithoutSign).
    """
    if len(format_code) > _MAX_FORMAT_CHARS:
        return None
    try:
        number = Decimal(value.strip())
    except InvalidOperation:
        return None
    if not number.is_finite() or abs(number) >= _UNIT_FORMAT_LIMIT:
        return None

    # Split the format into tokens and collect them per section (;). A ; inside quotes is a literal.
    sections: list[list[tuple[str, str]]] = [[]]

    for literal, escaped, currency, bracket, digit, other in _FORMAT_TOKEN.findall(format_code):
        if other == ";":
            sections.append([])
        elif bracket:
            sections[-1].append(("skip" if _FORMAT_COLORS.fullmatch(bracket) else "bad", bracket))
        elif digit:
            sections[-1].append(("digit", digit))
        elif other and other not in _FORMAT_PLAIN_LITERALS:
            sections[-1].append(("bad", other))
        else:
            sections[-1].append(("text", literal or escaped or currency or other))

    if number < 0 and len(sections) > 1 and sections[1]:
        marked = _section_literals(sections[1]) not in ("", _section_literals(sections[0]))
        section, sign = sections[1], "" if marked else "-"
    elif number == 0 and len(sections) > 2:
        return None
    else:
        section, sign = sections[0], "-" if number < 0 else ""

    parsed = _unit_section(section)
    if parsed is None:
        return None
    prefix, placeholders, suffix = parsed
    shown = _digits_text(abs(number), placeholders)
    return f"{sign if shown.strip('0.,') else ''}{prefix}{shown}{suffix}" if shown is not None else None


def _section_literals(section: list[tuple[str, str]]) -> str:
    """Literals a section shows around the value (spaces excluded). The `()` of `(#,##0)`, the `△` of `"△"#,##0`, the `-` of `-#,##0`."""
    return "".join("".join(text for kind, text in section if kind == "text").split())


def _unit_section(section: list[tuple[str, str]]) -> tuple[str, str, str] | None:
    """One format section → (leading literals, digit placeholders, trailing literals). None if the digit placeholders are not one
    run, there is an unhandled token, or there is no text unit."""
    parts: list[list[str]] = [[], [], []]  # leading literals, digit placeholders, trailing literals
    position = 0

    for kind, text in section:
        if kind == "bad":
            return None
        if kind == "digit":
            if position == 2:
                return None  # digits appear again after a literal (`0" "0`)
            position = 1
        elif kind == "text" and position == 1:
            position = 2
        if kind != "skip":
            parts[position].append(text)

    prefix, placeholders, suffix = ("".join(part) for part in parts)
    if not any(char in "0#?" for char in placeholders) or not (prefix + suffix).strip("-+() "):
        return None  # a section with only signs/parentheses (`-#,##0`) is not a unit — the value stays as is, like a positive one
    return prefix, placeholders, suffix


def _digits_text(number: Decimal, placeholders: str) -> str | None:
    """Write a value of 0 or more according to the digit placeholders (`#,##0.0#`; each trailing `,` divides by 1000). None if there
    are two decimal points or a `,` in the fraction."""
    scaled = placeholders.rstrip(",")
    whole, _, fraction = scaled.partition(".")
    scale = len(placeholders) - len(scaled) + len(whole) - len(whole.rstrip(","))
    whole = whole.rstrip(",")
    if "." in fraction or "," in fraction:
        return None
    least = sum(1 for char in fraction if char == "0")
    most = sum(1 for char in fraction if char in "0#?")

    try:
        rounded = (number / Decimal(1000) ** scale).quantize(Decimal(1).scaleb(-most), rounding=ROUND_HALF_UP)
    except InvalidOperation:  # a format with dozens of decimal places — use the raw value
        return None

    # In the fraction, drop the zeros of the # places and pad up to the number of 0 places.
    text = f"{rounded:,f}" if "," in whole else f"{rounded:f}"
    if "." in text:
        head, _, tail = text.partition(".")
        tail = tail.rstrip("0").ljust(least, "0")
        text = f"{head}.{tail}" if tail else head
    return text


def _format_percent(value: str, format_code: str) -> str | None:
    """Value in a percent format (`0.0%`) → `25.3%`. None if it is not a percent format or not a number.

    Only the first section of the format is looked at (negative sections, colors and conditions are not imitated; `-` is added). A
    `%` blocked by quotes or a backslash is a literal, so it is not a percentage. Rounding is half away from zero, as in Excel.
    """
    if len(format_code) > _MAX_FORMAT_CHARS:
        return None
    section = _FORMAT_LITERALS.sub("", format_code).split(";")[0]
    if "%" not in section:
        return None
    try:
        number = Decimal(value.strip())
    except InvalidOperation:
        return None
    if not number.is_finite():
        return None

    whole, _, fraction = section.partition(".")
    decimals = sum(1 for char in fraction if char in "0#?")
    try:
        percent = (number * 100).quantize(Decimal(1).scaleb(-decimals), rounding=ROUND_HALF_UP)
    # a format with dozens of decimal places / a value with too many digits (InvalidOperation), or a value whose exponent is at the
    # edge of what a decimal number can hold (Overflow when multiplied) — use the raw value
    # (Pinned by: test_audit_core.py::TestChartValueTooLargeForItsFormat)
    except (InvalidOperation, Overflow):
        return None
    return f"{percent:,f}%" if "," in whole else f"{percent:f}%"


def _series_name(series: etree._Element, number: int) -> str:
    text = series.find(f"{{{_C}}}tx")
    if text is not None:
        name = " ".join("".join(node.text or "" for node in text.iter(f"{{{_C}}}v", f"{{{_A}}}t")).split())
        if name:
            return name
    return f"Series {number}"


def _series_order(series: etree._Element) -> int:
    order = series.find(f"{{{_C}}}order")
    return decimal_int(order.get("val") if order is not None else None, 0)


def _title_text(title: etree._Element) -> str:
    """The title text is only in c:tx (rich text or a cell reference cache). c:txPr is formatting only. Paragraphs and line breaks
    are separated by a space."""
    text = title.find(f"{{{_C}}}tx")
    if text is None:
        return ""
    paragraphs = ["".join(" " if node.tag == f"{{{_A}}}br" else node.text or ""
                          for node in paragraph.iter(f"{{{_A}}}t", f"{{{_A}}}br"))
                  for paragraph in text.iter(f"{{{_A}}}p")]
    paragraphs.extend(node.text or "" for node in text.iter(f"{{{_C}}}v"))
    return " ".join(" ".join(paragraphs).split())


def _number(value: str) -> str:
    """Cached values are strings. A number is written with all its digits. `:g` gives 6 significant digits, so 1234567890 became
    1.23457e+09 (Pinned by: test_office.py::TestPptx::test_chart_values_keep_all_their_digits).

    An integer from 10^15 on is written from its decimal text (`_whole_number`): through a float with 15 significant digits,
    2401189000000000 became 2.401189e+15 and 1234567890123456 lost its last digit (Pinned by: test_office.py::TestPptx::
    test_large_whole_chart_values_keep_all_their_digits)."""
    try:
        number = float(value)
    except ValueError:
        return value
    if number != number or number in (float("inf"), float("-inf")):
        return value
    if number.is_integer() and abs(number) < 1e15:
        return str(int(number))
    return (_whole_number(value) if number.is_integer() else None) or format(number, ".15g")


def _whole_number(value: str) -> str | None:
    """All the digits of an integer value at least 10^15 (`2.401189E+15` → `2401189000000000`). None when the text is not exactly
    an integer, or when its digits would run past both 21 and the number of digits the file wrote (`1E+300` stays `1e+300`)."""
    try:
        number = Decimal(value)
    except InvalidOperation:
        return None
    if not number.is_finite() or number != number.to_integral_value():
        return None
    if number.adjusted() + 1 > max(_WHOLE_DIGITS, len(number.as_tuple().digits)):
        return None
    return f"{number.to_integral_value():f}"


def drawing_paragraph_lines(paragraph: etree._Element) -> list[str]:
    """Lines of a DrawingML paragraph (a:p): split at in-paragraph line breaks (a:br, Shift+Enter), with whitespace collapsed to one
    space per line. Empty lines are dropped.

    Joining only the a:t made '2023' + a:br + '1,500' stick together as '20231,500'. Places written on one line (SmartArt items,
    chart titles) join the lines with a space; places where each line becomes a block (text boxes inside a chart, DOCX shape text)
    use the lines as they are — the same rule as XLSX text boxes (`_xlsx_parts._text_body`) and PPTX text boxes
    (Pinned by: test_office_drawing_line_breaks.py::TestLineBreaksInsideDrawingParagraphs).
    """
    pieces = ["\n" if node.tag == f"{{{_A}}}br" else node.text or ""
              for node in paragraph.iter(f"{{{_A}}}t", f"{{{_A}}}br")]
    lines = (" ".join(line.split()) for line in "".join(pieces).split("\n"))
    return [line for line in lines if line]


# ---- SmartArt ----------------------------------------------------------------------------------------------------

def render_smartart(data_model: etree._Element, *, in_cell: bool = False) -> str:
    """Carry the text of a SmartArt (diagram) over as a nested list. Inside a table cell (`in_cell`) lower levels use
    `cell_level_mark` instead of indentation — leading spaces of a line in a cell are erased and the levels went flat
    (Pinned by: test_office_cells_and_notes.py::TestDocxObjectsInsideTableCells).

    The text is not in the body XML but in the data part (diagrams/data*.xml). It consists of points (dgm:pt) and parent→child
    connections (dgm:cxn), so we walk down from the document root (type="doc") in connection order (srcOrd). Layout-only points
    (pres) and connector points are left out
    (Pinned by: test_office.py::test_smartart_text_is_extracted_as_nested_list, test_chart_and_smartart_are_kept).
    With a chain of 1,500 connections the recursion exceeded its limit and the whole document was rejected. A stack follows the same
    order (everything under an earlier sibling is written before the next sibling)
    (Pinned by: test_office.py::TestOneOddValueDoesNotRejectTheDocument::test_smartart_with_a_very_deep_chain_is_read_without_recursion).
    """
    kinds: dict[str, str] = {}
    texts: dict[str, list[str]] = {}
    for point in data_model.iter(f"{{{_DGM}}}pt"):
        model_id = point.get("modelId", "")
        kinds[model_id] = point.get("type", "node")
        paragraphs = (" ".join(drawing_paragraph_lines(paragraph)) for paragraph in point.iter(f"{{{_A}}}p"))
        texts[model_id] = [paragraph for paragraph in paragraphs if paragraph]
    children: dict[str, list[tuple[int, str]]] = {}
    for connection in data_model.iter(f"{{{_DGM}}}cxn"):
        if connection.get("type", "parOf") == "parOf":
            order = connection.get("srcOrd", "0")
            children.setdefault(connection.get("srcId", ""), []).append((decimal_int(order, 0),
                                                                         connection.get("destId", "")))

    # Walk down from the document root in connection order. (point, depth) pairs are pushed on the stack in reverse so they pop in
    # the same order as recursion, and whether a point was already written is checked on pop (the same moment as with recursion).
    roots = [model_id for model_id, kind in kinds.items() if kind == "doc"]
    stack = [(child, 0) for root in reversed(roots) for _, child in sorted(children.get(root, []), reverse=True)]
    lines: list[str] = []
    visited: set[str] = set()
    while stack:
        child, depth = stack.pop()
        if child in visited or kinds.get(child) in _SMARTART_LAYOUT_POINTS:
            continue
        visited.add(child)
        indent = cell_level_mark(min(depth, MAX_LEVEL)) if in_cell else "  " * min(depth, MAX_LEVEL)
        lines.extend(f"{indent}- {text}" for text in texts.get(child, []))
        next_depth = depth + 1 if texts.get(child) else depth
        stack.extend((grandchild, next_depth) for _, grandchild in sorted(children.get(child, []), reverse=True))

    # Points with no or broken connection info are appended in order of appearance (the side that loses no text).
    lines.extend(f"- {text}" for model_id, kind in kinds.items()
                 if kind == "node" and model_id not in visited for text in texts[model_id])
    return "\n".join(lines)
