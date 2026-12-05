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
          "xl/drawings/drawing1.xml", "xl/comments/comment1.xml", "xl/drawings/commentsDrawing1.vml",
          "xl/worksheets/_rels/sheet1.xml.rels"]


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

    def test_chart_of_too_many_attributes_is_left_out(self):
        point = self._POINT.replace(b' idx="1"', b' idx="1" ' + b" ".join(b'a%d=""' % index for index in range(20)))

        result = convert(_with(_workbook(), "xl/charts/chart1.xml", point, 600), "a.xlsx")   # 2,400 tags, 13,200 attributes

        assert "[Chart]" not in result.text
        assert result.warnings.count("A chart was left out because it holds too much markup to read.") == 1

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
    "elements before the rows": (b"<sheetData>", b"<a/>" * 120_000 + b"<sheetData>"),
    "elements among the rows": (b"<sheetData>", b"<sheetData>" + b"<a/>" * 120_000),
    "elements after the rows": (b"</sheetData>", b"</sheetData>" + b"<a/>" * 120_000),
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
        b"</sheetData>", b"</sheetData>" + _MANY.replace(b"</mergeCells>", b"<mergeCell/>" * 300_000 + b"</mergeCells>") + b"<a "
        + b" ".join(b'a%d=""' % index for index in range(380_000)) + b"/>"),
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

    def test_merges_of_a_streamed_sheet_are_let_go_of_by_the_quick_reader(self, monkeypatch):
        """Refused by it, the sheet is read all the same, by openpyxl's parser."""
        monkeypatch.setattr(_xml, "_FEWEST_TAGS", 100_000)
        monkeypatch.setattr(_openpyxl_reading, "NATIVE_ROWS", False)
        monkeypatch.setattr(_openpyxl_reading, "_openpyxl_rows", lambda *_: pytest.fail("handed to openpyxl's parser"))
        merges = b"<mergeCells>" + b"".join(b'<mergeCell ref="A%d:B%d"/>' % (row, row) for row in range(10, 120_010)) + b"</mergeCells>"

        assert "row 5" in convert(_sheet_with(_workbook(), b"</sheetData>", b"</sheetData>" + merges), "a.xlsx").text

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
                                        b"<si><a>" + b"<b/>" * 120_000 + b"</a></si>"],
                             ids=["runs of one string", "elements among the strings", "elements inside a string"])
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
