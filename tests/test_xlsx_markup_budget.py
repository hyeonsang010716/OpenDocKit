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
from opendockit.exceptions import CorruptedDocumentError, DocumentTooLargeError
from opendockit.extractors import _openpyxl_reading, _xml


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
    def test_rows_and_strings_are_not_charged(self, monkeypatch):
        """The sheets and the shared strings are streamed: a sheet is as long as its data."""
        monkeypatch.setattr(_xml, "_FEWEST_TAGS", 100_000)  # more than two reads of a part hold (256 KB each at most)

        text = convert(_workbook(rows=20_000), "a.xlsx").text

        assert "row 20000" in text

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
            "A chart was left out because it holds too much markup to read.") == 1

    def test_chart_within_the_budget_is_read(self):
        result = convert(_with(_workbook(), "xl/charts/chart1.xml", self._POINT, 100), "a.xlsx")

        assert "[Chart] Totals" in result.text
        assert not any("left out" in warning for warning in result.warnings)


def _sheet_with(data: bytes, old: bytes, new: bytes) -> bytes:
    buffer = BytesIO()
    with zipfile.ZipFile(BytesIO(data)) as source, zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as target:
        for name in source.namelist():
            xml = source.read(name)
            if name == "xl/worksheets/sheet1.xml":
                assert old in xml
                xml = xml.replace(old, new, 1)
            target.writestr(name, xml)
    return buffer.getvalue()


_SHAPES = {
    "row of empty cells": (b"</sheetData>", b'<row r="9">' + b"<c/>" * 120_000 + b"</row></sheetData>"),
    "elements before the rows": (b"<sheetData>", b"<a/>" * 120_000 + b"<sheetData>"),
    "elements among the rows": (b"<sheetData>", b"<sheetData>" + b"<a/>" * 120_000),
    "elements after the rows": (b"</sheetData>", b"</sheetData>" + b"<a/>" * 120_000),
    "runs in one cell": (b"</sheetData>", b'<row r="9"><c t="inlineStr"><is>' + b"<r/>" * 120_000 + b"</is></c></row></sheetData>"),
    "attributes on one cell": (b"</sheetData>", b'<row r="9"><c ' + b" ".join(b'a%d=""' % index for index in range(450_000))
                               + b"/></row></sheetData>"),
    "rows that end the rows again and again": (
        b"</sheetData>", b"</sheetData>" + b"".join(b'<sheetData><row r="%d"/></sheetData>' % row + b"<a/>" * 30_000
                                                      for row in range(7, 11))),
}


class TestStretchOfASheet:
    """A sheet is as long as its data, and no stretch of it that a reader holds as one tree may pass the budget: one row,
    or what stands before, between and after the rows."""

    @pytest.fixture(autouse=True)
    def budget_of_100000_tags(self, monkeypatch):
        monkeypatch.setattr(_xml, "_FEWEST_TAGS", 100_000)  # more than two reads of a part hold (256 KB each at most)

    @pytest.mark.parametrize("shape", _SHAPES)
    @pytest.mark.parametrize("prolog", [b"", b"<!DOCTYPE worksheet>"], ids=["read quickly", "read by openpyxl's parser"])
    def test_stretch_past_the_budget_refuses_the_workbook(self, shape, prolog):
        old, new = _SHAPES[shape]
        data = _sheet_with(_sheet_with(_workbook(), old, new), b"<worksheet", prolog + b"<worksheet")

        with pytest.raises(DocumentTooLargeError) as raised:
            convert(data, "a.xlsx")

        assert str(raised.value) == _TOO_MUCH

    @pytest.mark.parametrize("prolog", [b"", b"<!DOCTYPE worksheet>"], ids=["read quickly", "read by openpyxl's parser"])
    def test_long_sheet_of_short_stretches_is_read(self, prolog):
        """Each row is let go of as it is read: 20,000 rows are 140,000 tags and no stretch is more than a row."""
        data = _sheet_with(_workbook(rows=20_000), b"<worksheet", prolog + b"<worksheet")

        assert "row 20000" in convert(data, "a.xlsx").text

    @pytest.mark.parametrize("prolog", [b"", b"<!DOCTYPE worksheet>"], ids=["read quickly", "read by openpyxl's parser"])
    def test_merges_of_a_streamed_sheet_are_not_a_stretch(self, prolog):
        """A streamed sheet has no use for its merges and lets go of each as it comes
        (test_spreadsheet.py::TestManySmallMergeRanges)."""
        merges = b"<mergeCells>" + b"".join(b'<mergeCell ref="A%d:B%d"/>' % (row, row) for row in range(10, 120_010)) + b"</mergeCells>"
        data = _sheet_with(_sheet_with(_workbook(), b"</sheetData>", b"</sheetData>" + merges), b"<worksheet", prolog + b"<worksheet")

        assert "row 5" in convert(data, "a.xlsx").text


class TestStretchIsCountedAsItsReaderReadsIt:
    def test_rows_read_quickly_are_forgotten_by_their_number(self, monkeypatch):
        """The readers that let go of every row say nothing a row: the number of the last row is looked at. Without
        that the sheet is still read, by the reader after them, which is slower."""
        monkeypatch.setattr(_xml, "_FEWEST_TAGS", 100_000)
        monkeypatch.setattr(_openpyxl_reading, "_openpyxl_rows", lambda *_: pytest.fail("handed to openpyxl's parser"))
        if _openpyxl_reading._native is not None:   # where the native reader is installed, it is the one that reads
            monkeypatch.setattr(_openpyxl_reading, "_quick_rows", lambda *_: pytest.fail("handed to the reader after it"))

        assert "row 20000" in convert(_workbook(rows=20_000), "a.xlsx").text

    def test_part_read_again_from_its_start_is_counted_from_nothing(self):
        """A reader that hands the part back has read some of it: the next one starts the count again."""
        class Parser:
            row_counter = 0

        source = _openpyxl_reading._SheetSource(BytesIO(b"<a/>" * 60), Parser(), (100, 400))
        source.read()
        source.seek(0)

        assert source.read() == b"<a/>" * 60

    def test_no_reader_reads_a_sheet_in_an_encoding_that_hides_its_tags(self):
        """The `<` of a sheet are counted as bytes: in EBCDIC a `<` is another byte, and expat does not take it."""
        with zipfile.ZipFile(BytesIO(_workbook())) as archive:
            sheet = archive.read("xl/worksheets/sheet1.xml")
        body = sheet[sheet.index(b"<worksheet"):].decode("ascii").encode("cp500")
        data = _sheet_with(_workbook(), sheet, b'<?xml version="1.0" encoding="cp500"?>' + body)

        with pytest.raises(CorruptedDocumentError):
            convert(data, "a.xlsx")


class TestWorkbookTooSmallToCount:
    """A workbook has no more tags than bytes: one whose parts are fewer bytes together than the budget has tags is not
    counted at all."""

    @staticmethod
    def _charged(monkeypatch, budget: int) -> int:
        monkeypatch.setattr(_xml, "_FEWEST_TAGS", budget)
        charged = []
        spend = _xml.spend_markup

        def noted(tags, others):
            charged.append(tags)
            spend(tags, others)

        monkeypatch.setattr(_xml, "spend_markup", noted)
        convert(_workbook(), "a.xlsx")
        return sum(charged)

    def test_only_what_is_parsed_before_its_size_is_known_is_charged(self, monkeypatch):
        parts = sum(info.file_size for info in zipfile.ZipFile(BytesIO(_workbook())).infolist())
        counted = self._charged(monkeypatch, parts - 1)
        monkeypatch.undo()

        assert self._charged(monkeypatch, parts + 200) < counted
