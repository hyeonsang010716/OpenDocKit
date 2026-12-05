"""A workbook has the conversion's budget of markup for the parts a tree is built of. It had none: a file of 106 KB with
one such part of 100 MB of empty elements (the workbook part, a relationships part, the content types, the core
properties, a drawing, the comments, a legacy drawing, a chart) passed 3 GB."""

from io import BytesIO
import zipfile

import openpyxl
from openpyxl.chart import BarChart, Reference
from openpyxl.comments import Comment
import pytest

from opendockit import convert
from opendockit.exceptions import DocumentTooLargeError
from opendockit.extractors import _xml


_TOO_MUCH = "The document has too much markup to convert."


@pytest.fixture(autouse=True)
def budget_of_3000_tags(monkeypatch):
    monkeypatch.setattr(_xml, "_FEWEST_TAGS", 3000)
    monkeypatch.setattr(_xml, "_BYTES_PER_TAG", 1 << 40)


def _workbook(rows: int = 5) -> bytes:
    """A sheet of `rows` rows with a comment and a chart: its parts are the ones openpyxl and the reader build trees of."""
    workbook = openpyxl.Workbook()
    sheet = workbook.active
    for row in range(1, rows + 1):
        sheet.append([f"row {row}", row])
    sheet["A1"].comment = Comment("a note", "me")
    chart = BarChart()
    chart.title = "Totals"
    chart.add_data(Reference(sheet, min_col=2, min_row=1, max_row=5))
    sheet.add_chart(chart, "D2")
    buffer = BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def _with(data: bytes, part: str, filler: bytes, count: int, *, add: dict[str, bytes] | None = None) -> bytes:
    """The workbook with `filler` `count` times before the end tag of the root of `part`."""
    buffer = BytesIO()
    with zipfile.ZipFile(BytesIO(data)) as source, zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as target:
        assert part in source.namelist()
        for name in source.namelist():
            xml = source.read(name)
            if name == part:
                end = xml.rstrip().rfind(b"</")
                xml = xml[:end] + filler * count + xml[end:]
            target.writestr(name, xml)
        for name, content in (add or {}).items():
            target.writestr(name, content)
    return buffer.getvalue()


_TREES = ["xl/workbook.xml", "xl/_rels/workbook.xml.rels", "_rels/.rels", "[Content_Types].xml", "docProps/core.xml",
          "xl/drawings/drawing1.xml", "xl/comments/comment1.xml", "xl/drawings/commentsDrawing1.vml",
          "xl/worksheets/_rels/sheet1.xml.rels"]


class TestPartsATreeIsBuiltOf:
    @pytest.mark.parametrize("part", _TREES)
    def test_part_of_too_many_elements_refuses_the_workbook(self, part):
        with pytest.raises(DocumentTooLargeError) as raised:
            convert(_with(_workbook(), part, b"<a/>", 5000), "a.xlsx")

        assert str(raised.value) == _TOO_MUCH

    @pytest.mark.parametrize("part", _TREES)
    def test_part_within_the_budget_reads_as_it_did(self, part):
        plain = convert(_workbook(), "a.xlsx")

        # a comment, which is a `<` and no element (openpyxl takes one in a relationships part for a relationship)
        filler = b"\n" if part.endswith(".rels") else b"<!-- c -->"

        assert convert(_with(_workbook(), part, filler, 300), "a.xlsx").text == plain.text

    def test_part_read_by_several_questions_is_charged_once(self, monkeypatch):
        """The workbook part and its relationships are read by a handful of questions and by openpyxl: charged for each,
        a workbook of a fifth of the budget was refused."""
        plain = convert(_workbook(), "a.xlsx")

        assert convert(_with(_workbook(), "xl/workbook.xml", b"<!-- c -->", 2000), "a.xlsx").text == plain.text


class TestPartsNoTreeIsBuiltOf:
    def test_rows_and_strings_are_not_charged(self):
        """The sheets and the shared strings are streamed: a sheet is as long as its data."""
        text = convert(_workbook(rows=4000), "a.xlsx").text

        assert "row 4000" in text

    def test_records_of_a_pivot_cache_are_not_parsed(self):
        """A million tags in a real workbook, and nothing reads them. They were parsed to look for pictures they cannot
        name, having no relationships."""
        records = b'<pivotCacheRecords xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">' + b"<r><n v=\"1\"/></r>" * 5000 + b"</pivotCacheRecords>"
        relation = (b'<Relationship Id="rId99" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/'
                    b'pivotCacheRecords" Target="pivotCache/pivotCacheRecords1.xml"/>')
        data = _with(_workbook(), "xl/worksheets/_rels/sheet1.xml.rels", relation.replace(b"pivotCache/", b"../pivotCache/"), 1,
                     add={"xl/pivotCache/pivotCacheRecords1.xml": records})

        assert convert(data, "a.xlsx").text == convert(_workbook(), "a.xlsx").text


class TestChartTooLargeToRead:
    """The chart of a long column has more tags than any text document: 200,000 scatter points are 1.6 million. It is left
    out with a warning and the workbook is read; its values are in the sheet."""

    _POINT = b'<c:pt xmlns:c="http://schemas.openxmlformats.org/drawingml/2006/chart" idx="1"><c:v>1</c:v></c:pt>'

    def test_chart_is_left_out_with_a_warning(self):
        result = convert(_with(_workbook(), "xl/charts/chart1.xml", self._POINT, 2000), "a.xlsx")

        assert "row 5" in result.text
        assert "[Chart]" not in result.text
        assert result.warnings.count(
            "A chart was left out because it holds too much markup to read; its values are in the sheet it was drawn from.") == 1

    def test_chart_within_the_budget_is_read(self):
        result = convert(_with(_workbook(), "xl/charts/chart1.xml", self._POINT, 100), "a.xlsx")

        assert "[Chart] Totals" in result.text
        assert not any("left out" in warning for warning in result.warnings)
