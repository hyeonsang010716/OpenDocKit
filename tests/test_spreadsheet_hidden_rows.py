"""Rows and columns hidden in a sheet are converted like the others, with a warning that says how many (`_HiddenCells`)."""

from io import BytesIO
import struct
import zipfile

import openpyxl
import pytest

from opendockit import ConvertOptions, convert
from opendockit.extractors import _openpyxl_reading, spreadsheet
from opendockit.extractors._sheet_layout import _hidden_with_a_value
from tests import builder
from tests.test_core_sheet_layouts import _form
from tests.test_odf import _package
from tests.timing import fastest


ROWS = [["Item", "Cost", "Price"], ["Pen", "1", "2"], ["Ink", "3", "4"], ["Cap", "5", "6"]]


def _xlsx(rows=(3,), columns=("B",), values=ROWS, change=None) -> bytes:
    workbook = openpyxl.Workbook()
    sheet = workbook.active
    sheet.title = "Prices"
    for row in values:
        sheet.append(row)
    for row in rows:
        sheet.row_dimensions[row].hidden = True
    for column in columns:
        sheet.column_dimensions[column].hidden = True
    if change:
        change(sheet)
    buffer = BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def _xls(rows=(2,), columns=(1,)) -> bytes:
    records = b"".join(builder.xls_record(0x007D, struct.pack("<HHHHHH", column, column, 2560, 15, 1, 0)) for column in columns)
    records += b"".join(builder.xls_record(0x0208, struct.pack("<HHHHHHI", row, 0, 3, 255, 0, 0, 0x20)) for row in rows)
    return builder.xls_bytes([("Prices", ROWS, records)])


def _xml(row='ss:Hidden="1"', column='<Column/><Column ss:Hidden="1"/>') -> bytes:
    body = "".join(f"<Row {row if index == 2 else ''}>" + "".join(f'<Cell><Data ss:Type="String">{value}</Data></Cell>' for value in values)
                   + "</Row>" for index, values in enumerate(ROWS))
    return ('<?xml version="1.0"?><Workbook xmlns="urn:schemas-microsoft-com:office:spreadsheet" '
            f'xmlns:ss="urn:schemas-microsoft-com:office:spreadsheet"><Worksheet ss:Name="Prices"><Table>{column}{body}</Table>'
            "</Worksheet></Workbook>").encode()


def _ods(row='table:visibility="filter"', columns='<table:table-column/><table:table-column table:visibility="collapse"/>') -> bytes:
    body = "".join(f"<table:table-row {row if index == 2 else ''}>" + "".join(
        f'<table:table-cell office:value-type="string"><text:p>{value}</text:p></table:table-cell>' for value in values)
        + "</table:table-row>" for index, values in enumerate(ROWS))
    return _package("spreadsheet", f'<table:table table:name="Prices">{columns}{body}</table:table>')



def _said(rows: int, columns: int, *names: str) -> list[str]:
    sheets = ", ".join(f"'{name}'" for name in names or ("Prices",))
    return [f"{rows} hidden row(s) and {columns} hidden column(s) were converted like the visible ones, in {len(names) or 1} sheet(s): {sheets}."]


BOTH = _said(1, 1)


def _hidden(result) -> list[str]:
    return [warning for warning, code in zip(result.warnings, result.warning_codes, strict=True) if code == "hidden_included"]


@pytest.mark.parametrize(("data", "name"), [(_xlsx(), "a.xlsx"), (_xls(), "a.xls"), (_xml(), "a.xls"), (_ods(), "a.ods")],
                         ids=["xlsx", "xls", "xml", "ods"])
def test_hidden_rows_and_columns_are_kept_and_named(data, name):
    result = convert(data, name)

    assert "| Ink | 3 | 4 |" in result.text
    assert _hidden(result) == BOTH


@pytest.mark.parametrize(("data", "name"), [
    (_xlsx((), ()), "a.xlsx"), (_xls((), ()), "a.xls"), (_xml("", ""), "a.xls"), (_ods("", ""), "a.ods"),
    (_xlsx((9,), ("H",)), "a.xlsx"), (_xls((9,), (7,)), "a.xls"), (_xml('ss:Hidden="0"', '<Column ss:Index="8" ss:Hidden="1"/>'), "a.xls"),
    (_ods('table:visibility="visible"', '<table:table-column table:number-columns-repeated="7"/>'
          '<table:table-column table:visibility="collapse"/>'), "a.ods")],
    # An XLSX holds the second it was written in: with pytest 8.3, the oldest allowed, its bytes are the name of the test, and
    # parallel workers that built it in two different seconds did not agree on the names (the run ended before its first test).
    ids=[f"{kind}-{hidden}" for hidden in ("nothing-hidden", "hidden-without-a-value") for kind in ("xlsx", "xls", "xml", "ods")])
def test_nothing_is_said_where_nothing_with_a_value_is_hidden(data, name):
    assert _hidden(convert(data, name)) == []


@pytest.mark.parametrize("reader", ["native", "quick", "openpyxl"])
@pytest.mark.parametrize("streamed", [False, True])
def test_every_way_an_xlsx_is_read(monkeypatch, reader, streamed):
    monkeypatch.setattr(_openpyxl_reading, "NATIVE_ROWS", reader == "native")
    monkeypatch.setattr(_openpyxl_reading, "QUICK_ROWS", reader != "openpyxl")
    if streamed:
        monkeypatch.setattr(spreadsheet, "_MAX_MERGED_CELLS", 1)
    data = _xlsx(change=lambda sheet: sheet.merge_cells("E8:G9"))

    assert _hidden(convert(data, "a.xlsx")) == BOTH


def test_columns_are_counted_from_the_first_used_one():
    data = _xlsx((), ("D",), [["", "", *row] for row in ROWS], lambda sheet: [sheet.cell(row, column).__setattr__("value", None)
                                                                             for row in range(1, 5) for column in (1, 2)])

    assert _hidden(convert(data, "a.xlsx")) == _said(0, 1)


def test_ods_columns_are_counted_from_the_first_used_one():
    data = _ods("", '<table:table-column table:visibility="collapse"/>')
    empty = builder.zip_with(data, edit={"content.xml": lambda xml: xml.replace("<table:table-row >", "<table:table-row ><table:table-cell/>")})

    assert _hidden(convert(empty, "a.ods")) == []


def test_value_of_a_merged_cell_repeated_into_a_hidden_row_is_not_counted():
    data = _xlsx((3,), (), [["Item", "Cost"], ["Pen", "1"], [None, None], ["Cap", "5"]], lambda sheet: sheet.merge_cells("A2:A3"))

    assert _hidden(convert(data, "a.xlsx")) == []


def test_hidden_sheet_says_only_that_it_was_left_out():
    def change(sheet):
        sheet.parent.create_sheet("Shown")["A1"] = "seen"
        sheet.parent.active = 1
        sheet.sheet_state = "hidden"

    assert convert(_xlsx(change=change), "a.xlsx").warning_codes == ["hidden_content"]
    assert _hidden(convert(_xlsx(change=change), "a.xlsx", ConvertOptions(include_hidden_sheets=True))) == BOTH


@pytest.mark.timing
def test_ranges_of_hidden_columns_that_overlap_are_gone_through_once():
    rows = [["x"] * 2_000]

    def warned(count: int) -> float:
        return fastest(lambda: _hidden_with_a_value(rows, (), [(0, 2_000)] * count))

    assert warned(20_000) < 60 * max(warned(1), 0.0002)


def test_repeated_hidden_row_of_an_ods_is_counted_as_often_as_it_is_written():
    data = _ods('table:visibility="collapse" table:number-rows-repeated="3"', "")

    assert _hidden(convert(data, "a.ods")) == _said(3, 0)


def _part(change, data=None) -> bytes:
    """The workbook with the XML of its sheet changed."""
    return builder.zip_with(_xlsx() if data is None else data, edit={"xl/worksheets/sheet1.xml": change})


def _columns(stated: str):
    return lambda xml: xml[:xml.index("<cols>")] + f"<cols>{stated}</cols>" + xml[xml.index("</cols>") + 7:]


@pytest.mark.parametrize(("stated", "columns"), [
    ('<col min="1" max="3" hidden="1"/>', 3), ('<col min="2" max="2" hidden="true"/>', 1), ('<col min="2" max="2" hidden="0"/>', 0),
    ('<col min="x" max="2" hidden="1"/><col min="3" max="3" hidden="1"/>', 1), ('<col hidden="1"/>', 0),
    ('<col min="1" max="2" hidden="1"/><col min="2" max="3" hidden="1"/>', 3), ('<col min="2" max="99999999999999999999" hidden="1"/>', 2)])
def test_columns_as_an_xlsx_states_them(stated, columns):
    assert _hidden(convert(_part(_columns(stated)), "a.xlsx")) == _said(1, columns)


@pytest.mark.parametrize("encoding", ["utf-16", "utf-16-le", "utf-16-be"])
def test_sheet_in_utf_16(encoding):
    data = _xlsx()
    with zipfile.ZipFile(BytesIO(data)) as archive:
        xml = archive.read("xl/worksheets/sheet1.xml").decode()
    data = builder.zip_with(data, add={"xl/worksheets/sheet1.xml": f'<?xml version="1.0" encoding="UTF-16"?>{xml}'.encode(encoding)})

    assert _hidden(convert(data, "a.xlsx")) == BOTH


def test_columns_after_the_rows_begin_are_no_columns():
    data = _part(lambda xml: xml.replace("</c></row>", '</c></row><cols><col min="1" max="3" hidden="1"/></cols>', 1), _xlsx((3,), ()))

    assert _hidden(convert(data, "a.xlsx")) == _said(1, 0)


@pytest.mark.parametrize("streamed", [False, True])
def test_rows_are_known_by_their_numbers(monkeypatch, streamed):
    if streamed:
        monkeypatch.setattr(spreadsheet, "_MAX_MERGED_CELLS", 1)
    values = [["Item"], [None], [None], [None], ["Pen"], ["Ink"]]

    def change(sheet):
        sheet.merge_cells("E8:G9")
        other = sheet.parent.create_sheet("Other")
        for value in ("a", "b", "c", "d", "e"):
            other.append([value])

    assert _hidden(convert(_xlsx((2, 3, 5), (), values, change), "a.xlsx")) == _said(1, 0)


def test_rows_with_other_settings_are_not_hidden():
    xlsx = _part(lambda xml: xml.replace('<row r="2"', '<row r="2" ht="30" customHeight="1" hidden="0"').replace('<row r="4"', '<row r="4" ht="30"'))
    plain = builder.xls_record(0x0208, struct.pack("<HHHHHHI", 1, 0, 3, 600, 0, 0, 0x40))

    assert _hidden(convert(xlsx, "a.xlsx")) == BOTH
    assert _hidden(convert(builder.xls_bytes([("Prices", ROWS, plain)]), "a.xls")) == []


def test_xls_columns_are_counted_from_the_first_used_one():
    def hidden(column: int) -> list[str]:
        records = builder.xls_record(0x007D, struct.pack("<HHHHHH", column, column, 2560, 15, 1, 0))
        return _hidden(convert(builder.xls_bytes([("Prices", [["", "", *row] for row in ROWS], records)]), "a.xls"))

    assert [hidden(column) for column in (0, 1, 2, 4)] == [[], [], _said(0, 1), _said(0, 1)]


@pytest.mark.parametrize(("row", "column", "rows", "columns"), [
    ("", '<Column ss:Hidden="1" ss:Span="1"/>', 0, 2), ('ss:Hidden="true"', "", 1, 0), ("", '<Column ss:Index="3" ss:Hidden="true"/>', 0, 1)])
def test_xml_spreadsheet_states(row, column, rows, columns):
    assert _hidden(convert(_xml(row, column), "a.xls")) == _said(rows, columns)


@pytest.mark.parametrize("own", ["", '<Cell ss:Index="150"><Data ss:Type="String">far</Data></Cell>'])
def test_xml_row_that_only_a_merge_reaches_is_not_counted(own):
    """Also where its own value is past the column limit."""
    data = ('<?xml version="1.0"?><Workbook xmlns="urn:schemas-microsoft-com:office:spreadsheet" '
            'xmlns:ss="urn:schemas-microsoft-com:office:spreadsheet"><Worksheet ss:Name="Prices"><Table>'
            '<Row><Cell ss:MergeDown="1"><Data ss:Type="String">tall</Data></Cell><Cell><Data ss:Type="String">b</Data></Cell></Row>'
            f'<Row ss:Hidden="1">{own}</Row></Table></Worksheet></Workbook>').encode()

    assert _hidden(convert(data, "a.xls")) == []


def test_ods_row_whose_own_value_is_past_the_limit_is_not_counted():
    row = ('<table:table-row table:visibility="collapse"><table:table-cell table:number-columns-repeated="150"/>'
           '<table:table-cell office:value-type="string"><text:p>far</text:p></table:table-cell></table:table-row>')
    data = _package("spreadsheet", '<table:table table:name="Prices"><table:table-row><table:table-cell office:value-type="string" '
                    f'table:number-rows-spanned="2"><text:p>tall</text:p></table:table-cell></table:table-row>{row}</table:table>')

    assert _hidden(convert(data, "a.ods")) == []


def test_ods_repeated_columns_and_later_rows():
    columns = '<table:table-column table:visibility="collapse" table:number-columns-repeated="2"/>'
    rows = "".join(f'<table:table-row {hidden}><table:table-cell office:value-type="string"><text:p>{text}</text:p></table:table-cell>'
                   f'<table:table-cell office:value-type="string"><text:p>{text}</text:p></table:table-cell></table:table-row>'
                   for text, hidden in (("a", 'table:visibility="filter"'), ("b", ""), ("c", 'table:visibility="filter"')))
    data = _package("spreadsheet", f'<table:table table:name="Prices">{columns}{rows}</table:table>')

    assert _hidden(convert(data, "a.ods")) == _said(2, 2)


def test_form_read_whole_is_counted_whole():
    """A form on a grid past the column limit gets its text read again with every column (`_GridForms`)."""
    def change(sheet):
        sheet.sheet_format.defaultColWidth = 0.88
        sheet["EU5"] = "far"

    xlsx = convert(_xlsx((5,), ("GB",), _form(), change), "a.xlsx")
    columns = builder.xls_record(0x007D, struct.pack("<HHHHHH", 0, 182, 192, 15, 0, 0))
    columns += builder.xls_record(0x007D, struct.pack("<HHHHHH", 183, 183, 192, 15, 1, 0))
    xls = convert(builder.xls_bytes([("Prices", [[value or "" for value in row] for row in _form()], columns)]), "a.xls")

    assert "far" in xlsx.text
    assert xlsx.warnings == _said(1, 1)
    assert "丙" in xls.text
    assert xls.warnings == _said(0, 1)


def test_many_sheets_have_one_warning():
    """One a sheet pushed the warnings of a damaged cell and of a cut sheet out of the 200 a result lists."""
    def change(sheet):
        for number in range(205):
            other = sheet.parent.create_sheet(f"S{number}")
            other["A1"] = "x"
            other.row_dimensions[1].hidden = True
        other.cell(1, 150, "far")

    result = convert(_xlsx(change=change), "a.xlsx")

    assert sorted(result.warning_codes) == ["content_limit", "hidden_included"]
    assert _hidden(result)[0].startswith("206 hidden row(s) and 1 hidden column(s) were converted like the visible ones, in 206 sheet(s): 'Prices', 'S0',")
    assert _hidden(result)[0].endswith("'S8' and 196 more.")


def test_attributes_of_streamed_rows_are_let_go(monkeypatch):
    """Kept while the sheet was drawn, those of 300,000 rows took 40 MB."""
    monkeypatch.setattr(spreadsheet, "_MAX_MERGED_CELLS", 1)
    kept = []
    original = spreadsheet._append_sheet
    monkeypatch.setattr(spreadsheet, "_append_sheet", lambda *args: (
        kept.append(_openpyxl_reading._READING.get().row_attributes), original(*args)))

    convert(_xlsx(change=lambda sheet: sheet.merge_cells("E8:G9")), "a.xlsx")

    assert kept == [{}]
