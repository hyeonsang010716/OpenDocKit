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
from opendockit.extractors import _openpyxl_reading, _xlsx_parts, _xml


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


def _with_strings(strings: bytes) -> bytes:
    """`_workbook()` with a table of shared strings, which holds `strings` (openpyxl reads the table whether or not a
    cell names a string of it)."""
    main = b"http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    data = _with(_workbook(), "[Content_Types].xml", b'<Override PartName="/xl/sharedStrings.xml" ContentType="application/'
                 b'vnd.openxmlformats-officedocument.spreadsheetml.sharedStrings+xml"/>', 1)
    return _with(data, "xl/_rels/workbook.xml.rels", b'<Relationship Id="rId77" Type="http://schemas.openxmlformats.org/'
                 b'officeDocument/2006/relationships/sharedStrings" Target="sharedStrings.xml"/>', 1,
                 add={"xl/sharedStrings.xml": b'<sst xmlns="' + main + b'">' + strings + b"</sst>"})


_TREES = ["xl/workbook.xml", "xl/_rels/workbook.xml.rels", "_rels/.rels", "[Content_Types].xml", "docProps/core.xml",
          "xl/drawings/drawing1.xml", "xl/worksheets/_rels/sheet1.xml.rels"]
# Parts a reader can do without: left out where they do not fit, the workbook is read (`TestPartsLeftOutWhenTheyDoNotFit`)
_LEFT_OUT = ["xl/comments/comment1.xml", "xl/drawings/commentsDrawing1.vml"]
_COMMENTS_LEFT_OUT = "The cell comments of sheet 'Sheet' were left out because they hold too much markup to read."
_CONTROLS_LEFT_OUT = "The form controls of a sheet were left out because their drawing holds too much markup to read."


class TestPartsATreeIsBuiltOf:
    @pytest.mark.parametrize("part", _TREES)
    def test_part_of_too_many_elements_refuses_the_workbook(self, part):
        with pytest.raises(DocumentTooLargeError) as raised:
            convert(_with(_workbook(), part, b"<a/>", 5000), "a.xlsx")

        assert str(raised.value) == _TOO_MUCH

    @pytest.mark.parametrize("part", _TREES)
    def test_part_of_too_many_attributes_refuses_the_workbook(self, part):
        """2,500 elements are within the 3,000 tags; their 12,500 attributes are past the 12,000."""
        with pytest.raises(DocumentTooLargeError) as raised:
            convert(_with(_workbook(), part, b'<a b="" c="" d="" e="" f=""/>', 2500), "a.xlsx")

        assert str(raised.value) == _TOO_MUCH

    @pytest.mark.parametrize("part", _TREES + _LEFT_OUT)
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


class TestPartsLeftOutWhenTheyDoNotFit:
    """The comments of a sheet and the drawing of its form controls are left out where they hold more markup than the
    conversion has left to look at; the rest of the workbook is read. 45,000 comments as Excel writes them, or the drawing
    of 40,000 comments, refused a workbook whose cells read in 2 s."""

    @pytest.mark.parametrize("filler", [b"<a/>", b'<a b="" c="" d="" e="" f=""/>'], ids=["elements", "attributes"])
    def test_comments_are_left_out_with_a_warning(self, filler):
        result = convert(_with(_workbook(), "xl/comments/comment1.xml", filler, 5000 if filler == b"<a/>" else 2500), "a.xlsx")

        assert "row 5" in result.text and "a note" not in result.text
        assert result.warnings.count(_COMMENTS_LEFT_OUT) == 1
        assert "a note" in convert(_workbook(), "a.xlsx").text

    def test_threaded_comments_are_left_out_with_a_warning(self):
        threaded = (b'<ThreadedComments xmlns="http://schemas.microsoft.com/office/spreadsheetml/2018/threadedcomments">'
                    b'<threadedComment ref="B2" id="{1}" personId="{9}"><text>threaded note</text></threadedComment>%s'
                    b"</ThreadedComments>")
        relation = (b'<Relationship Id="rId77" Type="http://schemas.microsoft.com/office/2017/10/relationships/threadedComment" '
                    b'Target="../threadedComments/threadedComment1.xml"/>')

        def workbook(count: int) -> bytes:
            return _with(_workbook(), "xl/worksheets/_rels/sheet1.xml.rels", relation, 1,
                         add={"xl/threadedComments/threadedComment1.xml": threaded % (b"<a/>" * count)})

        assert "threaded note" in convert(workbook(10), "a.xlsx").text
        result = convert(workbook(5000), "a.xlsx")
        assert "row 5" in result.text and "threaded note" not in result.text
        assert result.warnings.count(_COMMENTS_LEFT_OUT) == 1

    def test_part_left_out_leaves_the_others_their_allowance(self):
        """What does not fit is not taken: the comments of the next sheet, which do, are read."""
        workbook = openpyxl.Workbook()
        first = workbook.active
        first.title = "Sheet"
        second = workbook.create_sheet("Other")
        for sheet, note in ((first, "first note"), (second, "second note")):
            sheet["A1"] = f"{sheet.title} value"
            sheet["A1"].comment = Comment(note, "me")
        buffer = BytesIO()
        workbook.save(buffer)

        result = convert(_with(buffer.getvalue(), "xl/comments/comment1.xml", b"<a/>", 2000), "a.xlsx")   # 2,000 of 3,000

        assert "first note" in result.text and "second note" in result.text
        result = convert(_with(buffer.getvalue(), "xl/comments/comment1.xml", b"<a/>", 5000), "a.xlsx")
        assert "first note" not in result.text and "second note" in result.text
        assert result.warnings == [_COMMENTS_LEFT_OUT]

    def test_drawing_that_is_read_takes_from_the_allowance(self):
        """2,000 tags each fit; together they do not, and the comments, read after the drawing, are left out."""
        data = _with(_with(_workbook(), "xl/drawings/commentsDrawing1.vml", b'<a t="radio"/>', 2000), "xl/comments/comment1.xml",
                     b"<a/>", 2000)

        assert convert(data, "a.xlsx").warnings == [_COMMENTS_LEFT_OUT]

    def test_drawing_that_names_no_control_is_not_parsed(self, monkeypatch):
        """The drawing of the comments is three times their markup and holds no control: parsed, it took the allowance
        they fitted, and 50,000 comments written by openpyxl were left out."""
        monkeypatch.setattr(_xlsx_parts, "_vml_root", lambda _: pytest.fail("parsed"))
        data = _with(_with(_workbook(), "xl/drawings/commentsDrawing1.vml", b"<a/>", 2000), "xl/comments/comment1.xml", b"<a/>", 2000)

        result = convert(data, "a.xlsx")

        assert "a note" in result.text and result.warnings == []

    @pytest.mark.parametrize("written", ["letters", "character reference", "entities", "UTF-16"])
    def test_drawing_that_may_name_a_control_is_read(self, written):
        kind = {"character reference": b"&#67;heckbox", "entities": b"&a;&b;"}.get(written, b"Checkbox")
        box = (b'<v:shape xmlns:v="urn:schemas-microsoft-com:vml" xmlns:x="urn:schemas-microsoft-com:office:excel">'
               b'<x:ClientData ObjectType="' + kind + b'"><x:Checked>1</x:Checked></x:ClientData></v:shape>')
        data = _with(_workbook(), "xl/drawings/commentsDrawing1.vml", box, 1)
        if written in ("entities", "UTF-16"):
            with zipfile.ZipFile(BytesIO(data)) as source:
                parts = {name: source.read(name) for name in source.namelist()}
            vml = parts["xl/drawings/commentsDrawing1.vml"]
            if written == "entities":   # neither holds the name
                vml = b'<!DOCTYPE xml [<!ENTITY a "Check"><!ENTITY b "box">]>' + vml
            else:
                vml = ('<?xml version="1.0" encoding="UTF-16"?>' + vml.decode().split("?>", 1)[-1]).encode("utf-16")
            buffer = BytesIO()
            with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as target:
                for name, content in parts.items():
                    target.writestr(name, vml if name == "xl/drawings/commentsDrawing1.vml" else content)
            data = buffer.getvalue()

        assert "\u2612" in convert(data, "a.xlsx").text

    def test_drawing_of_comments_is_left_out_without_a_warning(self):
        """It holds no form control: nothing is lost."""
        result = convert(_with(_workbook(), "xl/drawings/commentsDrawing1.vml", b"<a/>", 5000), "a.xlsx")

        assert "row 5" in result.text and "a note" in result.text
        assert result.warnings == []

    def test_drawing_that_may_hold_a_form_control_is_left_out_with_a_warning(self):
        box = (b'<v:shape xmlns:v="urn:schemas-microsoft-com:vml" xmlns:x="urn:schemas-microsoft-com:office:excel">'
               b'<x:ClientData ObjectType="Checkbox"><x:Checked>1</x:Checked></x:ClientData></v:shape>')

        result = convert(_with(_workbook(), "xl/drawings/commentsDrawing1.vml", box + b"<a/>" * 5000, 1), "a.xlsx")

        assert "row 5" in result.text
        assert result.warnings == [_CONTROLS_LEFT_OUT]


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

    def test_chart_of_too_many_attributes_is_left_out(self):
        point = self._POINT.replace(b' idx="1"', b' idx="1" ' + b" ".join(b'a%d=""' % index for index in range(20)))

        result = convert(_with(_workbook(), "xl/charts/chart1.xml", point, 600), "a.xlsx")   # 2,400 tags, 13,200 attributes

        assert "[Chart]" not in result.text
        assert result.warnings.count("A chart was left out because it holds too much markup to read.") == 1

    def test_warning_is_given_once_for_several_charts(self):
        workbook = openpyxl.Workbook()
        sheet = workbook.active
        for row in range(1, 6):
            sheet.append([f"row {row}", row])
        for anchor in ("D2", "D20"):
            chart = BarChart()
            chart.add_data(Reference(sheet, min_col=2, min_row=1, max_row=5))
            sheet.add_chart(chart, anchor)
        buffer = BytesIO()
        workbook.save(buffer)
        data = _with(_with(buffer.getvalue(), "xl/charts/chart1.xml", self._POINT, 2000), "xl/charts/chart2.xml", self._POINT, 2000)

        assert convert(data, "a.xlsx").warnings.count("A chart was left out because it holds too much markup to read.") == 1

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


# more merges than a sheet is loaded whole with (50,000)
_MANY = b"<mergeCells>" + b"".join(b'<mergeCell ref="A%d:B%d"/>' % (row, row) for row in range(10, 60_010)) + b"</mergeCells>"

_SHAPES = {
    "row of empty cells": (b"</sheetData>", b'<row r="9">' + b"<c/>" * 120_000 + b"</row></sheetData>"),
    # inside one element of the root, which the readers hold until it ends (elements of the root one after another
    # are let go of as they end: `TestPartsAfterTheRows`)
    "elements before the rows": (b"<sheetData>", b"<foo>" + b"<a/>" * 120_000 + b"</foo><sheetData>"),
    "elements among the rows": (b"<sheetData>", b"<sheetData>" + b"<a/>" * 120_000),
    "elements after the rows": (b"</sheetData>", b"</sheetData><foo>" + b"<a/>" * 120_000 + b"</foo>"),
    "runs in one cell": (b"</sheetData>", b'<row r="9"><c t="inlineStr"><is>' + b"<r/>" * 120_000 + b"</is></c></row></sheetData>"),
    "attributes on one cell": (b"</sheetData>", b'<row r="9"><c ' + b" ".join(b'a%d=""' % index for index in range(450_000))
                               + b"/></row></sheetData>"),
    # what follows is in a place no reader lets go of: the count must not forget it as if one had
    "rows inside another element": (
        b"</sheetData>", b"</sheetData><foo>" + b"".join(b"<a/>" * 30_000 + b'<row r="%d"><c><v>1</v></c></row>' % row
                                                           for row in range(7, 12)) + b"</foo>"),
    "rows inside a cell": (
        b"</sheetData>", b'<row r="9"><c t="inlineStr"><is>' + b"".join(b"<a/>" * 30_000 + b'<row r="%d"/>' % row
                                                                          for row in range(10, 15)) + b"</is></c></row></sheetData>"),
    # the merges of a streamed sheet are let go of as they come, where they are the children of their list (`_MANY`
    # makes the sheet a streamed one)
    "merges outside their list": (b"</sheetData>", b"</sheetData><foo>" + b"<mergeCell/>" * 120_000 + b"</foo>" + _MANY),
    "merges inside a cell": (
        b"</sheetData>", b'<row r="9"><c t="inlineStr"><is>' + b"<mergeCell/>" * 120_000 + b"</is></c></row></sheetData>" + _MANY),
    "merges one element deeper in their list": (
        b"</sheetData>", b"</sheetData>" + _MANY.replace(b"</mergeCells>", b"<foo>" + b"<mergeCell/>" * 120_000 + b"</foo></mergeCells>")),
    # 60,000 attributes of the merges and 380,000 after them are more than 400,000: letting go of an attribute for
    # each merge, the 300,000 that have none paid for the element after them
    "merges without attributes, then an element of attributes": (
        b"</sheetData>", b"</sheetData>" + _MANY.replace(b"</mergeCells>", b"<mergeCell/>" * 300_000 + b"<a "
                                                          + b" ".join(b'a%d=""' % index for index in range(380_000)) + b"/></mergeCells>")),
    "rows that end the rows again and again": (
        b"</sheetData>", b"</sheetData><foo>" + b"".join(b'<sheetData><row r="%d"/></sheetData>' % row + b"<a/>" * 30_000
                                                           for row in range(7, 11)) + b"</foo>"),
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


class TestPartsAfterTheRows:
    """The parts of a sheet after its rows are elements of the root one after another, and a reader holds none once the
    next has ended: counted as one stretch, 200,000 conditional formats (a workbook of 1.7 MB that main read in 0.4 s
    and 76 MB) refused the workbook."""

    _FORMATS = b"".join(b'<conditionalFormatting sqref="A%d"><cfRule type="cellIs" priority="%d" operator="greaterThan">'
                        b"<formula>%d</formula></cfRule></conditionalFormatting>" % (row, row, row) for row in range(1, 40_001))

    @pytest.fixture(autouse=True)
    def budget_of_100000_tags(self, monkeypatch):
        monkeypatch.setattr(_xml, "_FEWEST_TAGS", 100_000)   # 40,000 formats are 240,000 tags

    def test_conditional_formats_are_read_quickly(self, monkeypatch):
        monkeypatch.setattr(_openpyxl_reading, "NATIVE_ROWS", False)
        monkeypatch.setattr(_openpyxl_reading, "_openpyxl_rows", lambda *_: pytest.fail("handed to openpyxl's parser"))

        result = convert(_sheet_with(_workbook(), b"</sheetData>", b"</sheetData>" + self._FORMATS), "a.xlsx")

        assert result.text == convert(_workbook(), "a.xlsx").text

    @pytest.mark.parametrize("parts", [_FORMATS, b"<a/>" * 120_000], ids=["conditional formats", "unknown elements"])
    def test_parts_are_read_by_openpyxls_parser(self, parts):
        data = _sheet_with(_sheet_with(_workbook(), b"</sheetData>", b"</sheetData>" + parts), b"<worksheet",
                           b"<!DOCTYPE worksheet><worksheet")

        assert convert(data, "a.xlsx").text == convert(_workbook(), "a.xlsx").text

    def test_openpyxls_parser_holds_none_of_them_once_read(self, monkeypatch):
        """What it lets go of, it takes out of the tree: said and not done, the count would be wrong and the tree grow."""
        roots = []
        iterparse = _openpyxl_reading._openpyxl_sheet_reader.iterparse

        def noting_the_root(source, events):
            for event, element in iterparse(source, events=events):
                if not roots:
                    roots.append(element)
                yield event, element

        monkeypatch.setattr(_openpyxl_reading._openpyxl_sheet_reader, "iterparse", noting_the_root)
        data = _sheet_with(_sheet_with(_workbook(), b"</sheetData>", b"</sheetData>" + b"<a/>" * 20_000), b"<worksheet",
                           b"<!DOCTYPE worksheet><worksheet")

        assert "row 5" in convert(data, "a.xlsx").text
        assert roots[0].tag.endswith("worksheet") and len(roots[0]) == 0

    def test_openpyxls_parser_holds_nothing_after_the_last_row_once_the_rows_end(self, monkeypatch):
        """`<sheetData>` is held by the reader as well as by the root, with what follows its last row."""
        monkeypatch.setattr(_openpyxl_reading, "NATIVE_ROWS", False)
        monkeypatch.setattr(_openpyxl_reading, "QUICK_ROWS", False)
        held = []
        iterparse = _openpyxl_reading._openpyxl_sheet_reader.iterparse

        def noting_the_rows(source, events):
            for event, element in iterparse(source, events=events):
                if event == "start" and element.tag.endswith("}sheetData"):
                    held.append(element)
                yield event, element

        monkeypatch.setattr(_openpyxl_reading._openpyxl_sheet_reader, "iterparse", noting_the_rows)
        data = _sheet_with(_workbook(), b"</sheetData>", b"<x/>" * 20_000 + b"</sheetData>")

        assert "row 5" in convert(data, "a.xlsx").text
        assert len(held[0]) == 0

    def test_native_reader_hands_them_to_the_reader_after_it(self):
        """It builds nothing of them, but cannot tell them from what it builds: refused by it, the sheet is read by the
        quick reader."""
        if _openpyxl_reading._native is None:
            pytest.skip("the native reader is not installed")

        result = convert(_sheet_with(_workbook(), b"</sheetData>", b"</sheetData>" + self._FORMATS), "a.xlsx")

        assert result.text == convert(_workbook(), "a.xlsx").text

    def test_quick_reader_keeps_counting_what_it_does_not_let_go_of(self, monkeypatch):
        """Elements of the root it is not asked about stay until one it is asked about ends: several `<sheetData>` with
        elements between them, which it ends again and again, are one stretch."""
        monkeypatch.setattr(_openpyxl_reading, "NATIVE_ROWS", False)

        def refused(*_):
            raise DocumentTooLargeError(_TOO_MUCH)

        monkeypatch.setattr(_openpyxl_reading, "_openpyxl_rows", refused)
        shape = b"".join(b'<sheetData><row r="%d"/></sheetData>' % row + b"<a/>" * 30_000 for row in range(7, 11))

        with pytest.raises(DocumentTooLargeError):
            convert(_sheet_with(_workbook(), b"</sheetData>", b"</sheetData>" + shape), "a.xlsx")

    def test_openpyxls_parser_lets_go_of_what_it_has_read_last_only_with_the_read(self):
        """The last read may hold what the parser built ahead: it stays counted."""
        source = _openpyxl_reading._SheetSource(BytesIO(b"<a/>" * 150), None, (100, 400))
        source.read(360)
        source.released_before_the_last_read()

        with pytest.raises(DocumentTooLargeError):
            source.read(360)


class TestStretchIsCountedAsItsReaderReadsIt:
    def test_rows_read_quickly_are_forgotten_by_their_number(self, monkeypatch):
        """The readers that let go of every row say nothing a row: the number of the last row is looked at. Without
        that the sheet is still read, by the reader after them, which is slower."""
        monkeypatch.setattr(_xml, "_FEWEST_TAGS", 100_000)
        monkeypatch.setattr(_openpyxl_reading, "_openpyxl_rows", lambda *_: pytest.fail("handed to openpyxl's parser"))
        if _openpyxl_reading._native is not None:   # where the native reader is installed, it is the one that reads
            monkeypatch.setattr(_openpyxl_reading, "_quick_rows", lambda *_: pytest.fail("handed to the reader after it"))

        assert "row 20000" in convert(_workbook(rows=20_000), "a.xlsx").text

    def test_merges_of_a_streamed_sheet_are_let_go_of_by_the_quick_reader(self, monkeypatch):
        """Refused by it, the sheet is read all the same, by openpyxl's parser."""
        monkeypatch.setattr(_xml, "_FEWEST_TAGS", 100_000)
        monkeypatch.setattr(_openpyxl_reading, "NATIVE_ROWS", False)
        monkeypatch.setattr(_openpyxl_reading, "_openpyxl_rows", lambda *_: pytest.fail("handed to openpyxl's parser"))
        merges = b"<mergeCells>" + b"".join(b'<mergeCell ref="A%d:B%d"/>' % (row, row) for row in range(10, 120_010)) + b"</mergeCells>"

        assert "row 5" in convert(_sheet_with(_workbook(), b"</sheetData>", b"</sheetData>" + merges), "a.xlsx").text

    def test_merges_of_a_streamed_sheet_are_let_go_of_by_the_native_reader(self, monkeypatch):
        if _openpyxl_reading._native is None:
            pytest.skip("the native reader is not installed")
        monkeypatch.setattr(_xml, "_FEWEST_TAGS", 100_000)
        monkeypatch.setattr(_openpyxl_reading, "_quick_rows", lambda *_: pytest.fail("handed to the reader after it"))
        # it builds the list of them before it hands it over, so a list past the budget is refused by it: 60,000 here,
        # and 70,000 tags after them that it skips, few to each of its reads (256 KB), which may run past the list
        rest = b"<foo>" + (b"<a>" + b"x" * 60 + b"</a>") * 35_000 + b"</foo>"

        assert "row 5" in convert(_sheet_with(_workbook(), b"</sheetData>", b"</sheetData>" + _MANY + rest), "a.xlsx").text

    @pytest.mark.parametrize("shape", ["merges outside their list", "merges inside a cell", "merges one element deeper in their list"])
    def test_quick_reader_lets_go_of_no_merge_it_keeps(self, monkeypatch, shape):
        monkeypatch.setattr(_xml, "_FEWEST_TAGS", 100_000)
        monkeypatch.setattr(_openpyxl_reading, "NATIVE_ROWS", False)

        def refused(*_):
            raise DocumentTooLargeError(_TOO_MUCH)

        monkeypatch.setattr(_openpyxl_reading, "_openpyxl_rows", refused)

        with pytest.raises(DocumentTooLargeError):
            convert(_sheet_with(_workbook(), *_SHAPES[shape]), "a.xlsx")

    def test_letting_go_gives_no_credit(self):
        """A merge in the read that held the last row has been forgotten with the rows: let go of again, every read
        added its tags to what the rest of the sheet may hold."""
        source = _openpyxl_reading._SheetSource(BytesIO(b"<a/>" * 150), None, (100, 400))
        source.released()
        source.let_go(100)

        with pytest.raises(DocumentTooLargeError):
            source.read()

    def test_what_the_read_before_held_is_kept_when_rows_are_forgotten(self):
        """The rows of the read before have been let go of, what it held after the last of them has not: forgotten
        with them, a sheet whose rows end in a read was let a read's tags past the budget (the native reader's reads
        are 256 KB)."""
        class Parser:
            row_counter = 0

        parser = Parser()
        source = _openpyxl_reading._SheetSource(BytesIO(b"<a/>" * 120), parser, (100, 400))
        source.by_row_number = True
        source.read(240)
        parser.row_counter = 7

        with pytest.raises(DocumentTooLargeError):
            source.read(240)

    def test_stretch_of_fewer_bytes_than_the_budget_is_within_it(self):
        """It is not counted, which is every stretch of an ordinary sheet; counted when the next read takes it past."""
        source = _openpyxl_reading._SheetSource(BytesIO(b"<a/>" * 20 + b"text" * 20 + b"<a/>" * 81), None, (100, 400))

        assert source.read(160) == b"<a/>" * 20 + b"text" * 20
        with pytest.raises(DocumentTooLargeError):
            source.read()

    def test_read_before_counts_toward_the_bytes_of_the_stretch(self):
        class Parser:
            row_counter = 0

        parser = Parser()
        source = _openpyxl_reading._SheetSource(BytesIO(b"<" * 110), parser, (100, 400))
        source.by_row_number = True
        source.read(90)
        parser.row_counter = 7

        with pytest.raises(DocumentTooLargeError):
            source.read(20)

    def test_stretch_is_counted_once_it_has_more_bytes_than_the_smaller_budget(self):
        source = _openpyxl_reading._SheetSource(BytesIO(b"<" * 150), None, (100, 400))

        with pytest.raises(DocumentTooLargeError):
            source.read()

    def test_what_was_let_go_of_before_it_was_counted_is_not_counted_later(self):
        source = _openpyxl_reading._SheetSource(BytesIO(b"<" * 60 + b"<" * 60 + b"text" * 20), None, (100, 400))
        source.read(60)
        source.released()
        source.read(60)

        assert source.read() == b"text" * 20

    def test_merges_let_go_of_before_they_were_counted_are_taken_off(self):
        source = _openpyxl_reading._SheetSource(BytesIO(b"<" * 200), None, (100, 400))
        source.read(100)
        source.let_go(100)

        assert source.read(100) == b"<" * 100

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

    def test_sheets_and_strings_of_a_small_workbook_are_read_as_they_are(self, monkeypatch):
        monkeypatch.setattr(_xml, "_FEWEST_TAGS", 10_000_000)
        monkeypatch.setattr(_openpyxl_reading._SheetSource, "__init__", lambda *_: pytest.fail("a small workbook is counted"))

        assert "row 5" in convert(_with_strings(b"<si><t>one</t></si>"), "a.xlsx").text

    def test_only_what_is_parsed_before_its_size_is_known_is_charged(self, monkeypatch):
        parts = sum(info.file_size for info in zipfile.ZipFile(BytesIO(_workbook())).infolist())
        counted = self._charged(monkeypatch, parts - 1)
        monkeypatch.undo()

        assert self._charged(monkeypatch, parts + 200) < counted


class TestStretchOfTheSharedStrings:
    """The strings are streamed like the rows: one string, or what stands between two, is a tree. One `<si>` of 25 million
    runs, a 99 KB file, passed 2 GB."""

    @pytest.fixture(autouse=True)
    def budget_of_100000_tags(self, monkeypatch):
        monkeypatch.setattr(_xml, "_FEWEST_TAGS", 100_000)

    @pytest.mark.parametrize("filler", [b"<si>" + b"<r/>" * 120_000 + b"</si>", b"<a/>" * 120_000,
                                        b"<si><a>" + b"<b/>" * 120_000 + b"</a></si>",
                                        b"<foo>" + b"<si><t>x</t></si>" * 30_000 + b"</foo>"],
                             ids=["runs of one string", "elements among the strings", "elements inside a string",
                                  "strings inside another element, which are not let go of"])
    def test_stretch_past_the_budget_refuses_the_workbook(self, filler):
        with pytest.raises(DocumentTooLargeError) as raised:
            convert(_with_strings(b"<si><t>one</t></si>" + filler), "a.xlsx")

        assert str(raised.value) == _TOO_MUCH

    def test_long_table_of_short_strings_is_read(self):
        """Each string is let go of as it is read: 40,000 strings are 120,000 tags and no stretch is more than one."""
        assert "row 5" in convert(_with_strings(b"<si><t>more</t></si>" * 40_000), "a.xlsx").text


class TestDeclaredEntities:
    """openpyxl reads sheets and strings with expat unless defusedxml is installed, which opendockit does not ask for, and
    expat expands the entities a part declares: one of 25,000 empty cells named 880 times, a 2.4 KB workbook, passed
    3 GB. A part that declares one is not read, whichever is installed."""

    _ENTITY = b'<!DOCTYPE x [<!ENTITY e "seven">]>'

    @pytest.mark.parametrize(("part", "root"), [("xl/worksheets/sheet1.xml", b"<worksheet"), ("xl/sharedStrings.xml", b"<sst")])
    def test_part_that_declares_an_entity_is_not_read(self, monkeypatch, part, root):
        buffer = BytesIO()
        with zipfile.ZipFile(BytesIO(_with_strings(b"<si><t>one</t></si>"))) as source, zipfile.ZipFile(buffer, "w") as target:
            for name in source.namelist():
                xml = source.read(name)
                if name == part:
                    assert xml.count(root) == 1
                    xml = xml.replace(root, self._ENTITY + root)
                target.writestr(name, xml)

        # as in an installation without defusedxml, which is the default one
        from xml.etree.ElementTree import iterparse
        monkeypatch.setattr(_openpyxl_reading._openpyxl_sheet_reader, "iterparse", iterparse)
        monkeypatch.setattr(_openpyxl_reading, "_openpyxl_iterparse", iterparse)

        with pytest.raises(CorruptedDocumentError):
            convert(buffer.getvalue(), "a.xlsx")

    def test_workbook_with_a_table_of_strings_is_read(self):
        """The workbook the test above changes."""
        assert convert(_with_strings(b"<si><t>one</t></si>"), "a.xlsx").text == convert(_workbook(), "a.xlsx").text

    def test_document_type_without_entities_is_read(self):
        data = _sheet_with(_workbook(), b"<worksheet", b"<!DOCTYPE worksheet><worksheet")

        assert convert(data, "a.xlsx").text == convert(_workbook(), "a.xlsx").text

    @pytest.mark.parametrize("encoding", ["utf-8", "utf-16-le", "utf-16-be", "utf-16"])
    @pytest.mark.parametrize("size", [5, 7, 64])
    def test_declaration_is_seen_in_any_encoding_expat_reads_and_across_reads(self, encoding, size):
        part = ('<!DOCTYPE x [ <!ENTITY e "seven">]><x>&e;</x>').encode(encoding)
        source = _openpyxl_reading._WithoutEntities(BytesIO(part))

        with pytest.raises(ValueError):
            while source.read(size):
                pass

    @pytest.mark.parametrize("space", [b" ", b"\t", b"\n", b"\r"])
    def test_declaration_is_seen_whatever_space_follows_it(self, space):
        source = _openpyxl_reading._WithoutEntities(BytesIO(b"<!DOCTYPE x [<!ENTITY" + space + b'e "seven">]><x>&e;</x>'))

        with pytest.raises(ValueError):
            source.read()

    def test_part_without_one_is_handed_on_as_it_is(self):
        part = b"<x><!-- ENTITY --><y>!ENTITY</y></x>"
        source = _openpyxl_reading._WithoutEntities(BytesIO(part))

        assert b"".join(iter(lambda: source.read(5), b"")) == part


class TestSheetLookedAtForItsFormulas:
    """A sheet is read a second time for its formulas (a workbook written by a library that does not calculate), a cell
    at a time: what stands between two cells is a tree there too. 16 million empty rows after a formula took 2 GB."""

    _SHEET = (b'<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>'
              b'<row r="1"><c r="A1"><f>1+1</f><v>0</v></c></row>%s</sheetData>%s</worksheet>')

    @staticmethod
    def _cells(xml: bytes, room: tuple[int, int] | None) -> list[int]:
        """How many rows the tree held as each cell was handed over."""
        from opendockit.extractors import spreadsheet

        reading = _openpyxl_reading._CellReading()
        reading.markup_room = room
        token = _openpyxl_reading._READING.set(reading)
        try:
            return [len(cell.getparent().getparent()) for cell in spreadsheet._sheet_cells(BytesIO(xml))]
        finally:
            _openpyxl_reading._READING.reset(token)

    def test_rows_without_a_cell_are_let_go_of(self):
        xml = self._SHEET % (b"<row/>" * 20_000 + b'<row r="9"><c r="A9"><v>1</v></c></row>', b"")

        # the first cell is handed over when libxml2 has built what it read after it; the last with the row before it
        assert self._cells(xml, (10_000, 40_000))[-1] == 2

    def test_tree_holds_no_more_than_the_cell_it_hands_over(self):
        """Each cell is emptied, and the rows and cells before it are taken out up to the root: the tree holds what
        libxml2 has read ahead, whatever the length of the sheet (20,000 rows are 140,000 elements)."""
        from opendockit.extractors import spreadsheet

        rows = b"".join(b'<row r="%d"><c r="A%d"><v>%d</v></c><c r="B%d"><v>1</v></c></row>' % (row, row, row, row)
                        for row in range(2, 20_000))
        held = [sum(1 for _ in cell.getroottree().getroot().iter())
                for cell in spreadsheet._sheet_cells(BytesIO(self._SHEET % (rows, b"")))]

        assert len(held) == 39_997 and max(held) < 5000

    def test_stretch_past_the_budget_refuses_the_workbook(self):
        xml = self._SHEET % (b"", b"<a/>" * 30_000)

        with pytest.raises(DocumentTooLargeError) as raised:
            self._cells(xml, (10_000, 40_000))

        assert str(raised.value) == _TOO_MUCH

    def test_sheet_of_a_small_workbook_is_not_counted(self):
        xml = self._SHEET % (b"", b"<a/>" * 30_000)

        assert self._cells(xml, None) == [1]


class TestPartsLookedAtAndDropped:
    """The reader asks one part many questions and parses it for each, and openpyxl builds its own objects of the same
    parts: charged together, a workbook of 120,000 hyperlinks on two sheets was refused, and so was one with a pivot
    table of 560,000 row items, which nothing reads."""

    @staticmethod
    def _linked(links: int) -> bytes:
        workbook = openpyxl.Workbook()
        sheet = workbook.active
        for row in range(1, links + 1):
            sheet.cell(row=row, column=1, value=row).hyperlink = "https://example.com/p?" + "&".join(
                f"k{index}={row}" for index in range(8))
        buffer = BytesIO()
        workbook.save(buffer)
        return buffer.getvalue()

    def test_relationships_of_a_sheet_are_charged_once_to_each_reader(self):
        """400 links with 8 parameters are 7,600 `=` and `&` of the 12,000 a budget of 3,000 tags allows: read by this
        reader and by openpyxl, each from its own allowance."""
        with zipfile.ZipFile(BytesIO(self._linked(400))) as archive:
            relations = archive.read("xl/worksheets/_rels/sheet1.xml.rels")
        assert 6000 < relations.count(b"=") + relations.count(b"&") < 12_000

        assert convert(self._linked(400), "a.xlsx").text.rstrip().endswith("400")

    def test_relationships_past_the_budget_refuse_the_workbook(self):
        with pytest.raises(DocumentTooLargeError):
            convert(self._linked(700), "a.xlsx")

    def test_part_that_embeds_nothing_is_not_parsed_for_its_pictures(self):
        """A pivot table has relationships, to its cache, and no picture."""
        table = (b'<pivotTableDefinition xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><rowItems>'
                 + b'<i><x v="1"/></i>' * 5000 + b"</rowItems></pivotTableDefinition>")
        relation = (b'<Relationship Id="rId98" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/'
                    b'pivotTable" Target="../pivotTables/pivotTable1.xml"/>')
        cache = (b'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" '
                 b'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/pivotCacheDefinition" '
                 b'Target="../pivotCache/pivotCacheDefinition1.xml"/></Relationships>')
        data = _with(_workbook(), "xl/worksheets/_rels/sheet1.xml.rels", relation, 1,
                     add={"xl/pivotTables/pivotTable1.xml": table, "xl/pivotTables/_rels/pivotTable1.xml.rels": cache})

        assert convert(data, "a.xlsx").text == convert(_workbook(), "a.xlsx").text


class TestPicturesCountedInThePartsThatEmbedThem:
    """A part is parsed for the pictures it embeds only when its bytes can name one (`r:embed`)."""

    _EMBED = b'<x xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" r:embed="rId55"/>'

    def _counted(self, drawing) -> int:
        from opendockit.extractors._xlsx_parts import _picture_reference_bytes

        relation = (b'<Relationship Id="rId55" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" '
                    b'Target="../media/picture.bin"/>')
        data = _with(_with(_workbook(), "xl/drawings/drawing1.xml", self._EMBED, 3), "xl/drawings/_rels/drawing1.xml.rels",
                     relation, 1, add={"xl/media/picture.bin": b"p" * 1000})
        buffer = BytesIO()
        with zipfile.ZipFile(BytesIO(data)) as source, zipfile.ZipFile(buffer, "w") as target:
            for name in source.namelist():
                xml = source.read(name)
                target.writestr(name, drawing(xml) if name == "xl/drawings/drawing1.xml" else xml)
        with zipfile.ZipFile(BytesIO(buffer.getvalue())) as archive:
            return _picture_reference_bytes(archive)

    @staticmethod
    def _body(xml: bytes) -> str:
        return xml[xml.index(b"<", xml.index(b"?>")) if xml.startswith(b"<?xml") else 0:].decode("utf-8")

    def test_every_reference_is_counted(self):
        assert self._counted(lambda xml: xml) == 3000

    def test_reference_far_into_the_part_is_counted(self):
        """The name is looked for in the whole part, not its start."""
        assert self._counted(lambda xml: xml.replace(b"<x xmlns:r", b"<!--" + b"c" * 20_000 + b"--><x xmlns:r", 1)) == 3000

    def test_part_in_utf_16_is_parsed(self):
        """Its bytes do not hold the name."""
        assert self._counted(lambda xml: self._body(xml).encode("utf-16")) == 3000

    def test_part_in_an_encoding_that_hides_letters_is_parsed(self):
        def utf_7(xml: bytes) -> bytes:
            hidden = self._body(xml).replace("r:embed", "r:+AGUAbQBiAGUAZA-")   # `embed`, as UTF-7 may write it
            assert "embed" not in hidden
            return b'<?xml version="1.0" encoding="UTF-7"?>' + hidden.encode("ascii")

        counted = self._counted(utf_7)
        if counted == 0:   # a part that does not parse counts nothing
            pytest.skip("this libxml2 does not read UTF-7")
        assert counted == 3000


class TestChartsHaveAnAllowanceOfTheirOwn:
    """A chart that is read took its tags from the budget of the other parts: one of 125,000 points left none for the
    drawing of the next sheet, and the workbook was refused where a larger chart was left out and the workbook read."""

    _POINT = TestChartTooLargeToRead._POINT   # four `<` each

    def test_chart_near_the_budget_leaves_the_other_parts_theirs(self):
        with zipfile.ZipFile(BytesIO(_workbook())) as archive:
            chart = archive.read("xl/charts/chart1.xml").count(b"<")
        points = (3000 - chart) // 4   # fewer than four tags are left of the allowance

        result = convert(_with(_workbook(), "xl/charts/chart1.xml", self._POINT, points), "a.xlsx")

        assert "[Chart] Totals" in result.text
        assert "a note" in result.text
        assert not any("left out" in warning for warning in result.warnings)

    def test_charts_past_the_allowance_together_are_left_out(self):
        workbook = openpyxl.Workbook()
        sheet = workbook.active
        for row in range(1, 6):
            sheet.append([f"row {row}", row])
        for title, anchor in (("First", "D2"), ("Second", "D20")):
            chart = BarChart()
            chart.title = title
            chart.add_data(Reference(sheet, min_col=2, min_row=1, max_row=5))
            sheet.add_chart(chart, anchor)
        buffer = BytesIO()
        workbook.save(buffer)
        data = _with(_with(buffer.getvalue(), "xl/charts/chart1.xml", self._POINT, 400), "xl/charts/chart2.xml", self._POINT, 401)

        result = convert(data, "a.xlsx")

        assert "[Chart] First" in result.text
        assert "[Chart] Second" not in result.text
        assert result.warnings.count("A chart was left out because it holds too much markup to read.") == 1


class TestEveryPartOpenpyxlBuildsIsCharged:
    """openpyxl parses with the `fromstring` of each of its modules: each is charged (`_openpyxl_reading._charged`)."""

    @pytest.mark.parametrize("module", ["_openpyxl_excel_reader", "_openpyxl_workbook_reader", "_openpyxl_drawings_reader",
                                        "_openpyxl_external_link", "_openpyxl_relationship", "_openpyxl_manifest"])
    def test_parse_of_each_module_is_charged(self, module):
        parse = getattr(_openpyxl_reading, module).fromstring
        token = _openpyxl_reading._READING.set(_openpyxl_reading._CellReading())
        try:
            with _xml.markup_budget(100):
                parse(b"<a>" + b"<b/>" * 90 + b"</a>")
                with pytest.raises(DocumentTooLargeError):
                    parse(b"<a>" + b"<b/>" * 90 + b"</a>")
        finally:
            _openpyxl_reading._READING.reset(token)
