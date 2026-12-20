"""`metadata["modified"]`: the last change a document states, in every format that states one, and the title and author of the
binary Office formats."""

from io import BytesIO
import re
import struct
import zipfile

import olefile
import openpyxl
import pytest

from opendockit import convert
from opendockit.extractors import _properties, legacy
from opendockit.extractors._ole import OleFile, OleStreams
from opendockit.extractors._properties import moment, property_set
from tests import builder
from tests.test_epub import _epub
from tests.test_hwp import _summary_stream, _wide
from tests.test_odf import _package


_MODIFIED = re.compile(r"(<dcterms:modified[^>]*>)[^<]*(</dcterms:modified>)")
# 2024-03-05T01:20:30Z as a FILETIME
_SAVED = 133540752300000000


def _saved(value: str):
    return {"docProps/core.xml": lambda xml: _MODIFIED.sub(rf"\g<1>{value}\g<2>", xml)}


def _bytes(text: bytes) -> bytes:
    return struct.pack("<I", len(text) + 1) + text + b"\x00"


def _with_summary(data: bytes, *properties: tuple[int, int, bytes]) -> bytes:
    """The OLE file with a summary information of `(number, type, value)`."""
    with olefile.OleFileIO(BytesIO(data)) as ole:
        streams = {"/".join(path): ole.openstream(path).read() for path in ole.listdir()}
    return builder.ole_file({**streams, "\x05SummaryInformation": _summary_stream(list(properties))})


class TestMoment:
    @pytest.mark.parametrize("stated, expected", [
        ("2024-03-05T10:20:30Z", "2024-03-05T10:20:30Z"),
        ("2024-03-05T10:20:30.1234567Z", "2024-03-05T10:20:30Z"),
        ("2024-03-05T10:20:30.123456789", "2024-03-05T10:20:30"),   # OpenDocument: no zone stated, none made up
        ("2024-03-05 10:20:30", "2024-03-05T10:20:30"),
        ("2024-03-05T10:20:30+09:00", "2024-03-05T10:20:30+09:00"),
        ("2024-03-05", "2024-03-05"),
        ("D:20240305102030+09'00'", "2024-03-05T10:20:30+09:00"),
        ("D:20240305102030-03'30", "2024-03-05T10:20:30-03:30"),
        ("D:20240305102030+05:30", "2024-03-05T10:20:30+05:30"),
        ("D:20240305102030Z00'00'", "2024-03-05T10:20:30Z"),
        ("D:20240305102030+00'00'", "2024-03-05T10:20:30Z"),
        ("20240305102030", "2024-03-05T10:20:30"),
        ("D:20240305", "2024-03-05"),
    ])
    def test_a_date_is_written_one_way(self, stated, expected):
        assert moment(stated) == expected

    @pytest.mark.parametrize("stated", [
        None, 7, "", "yesterday", "2024-13-05T10:20:30Z", "2024-02-30", "D:20240305992030Z", "D:2024030510203Z", "2024", "２０２４-03-05",
        "0001-01-01T00:00:00Z", "1601-01-01T00:00:00Z", "1970-01-01T00:00:00Z",   # a date never set, a counter at zero
        "2024-03-05" + " " * 100_000 + "x",
    ])
    def test_what_is_no_date_gives_none(self, stated):
        assert moment(stated) is None


class TestOfficePackages:
    @pytest.mark.parametrize("make, name", [(builder.docx_bytes, "a.docx"), (builder.pptx_bytes, "a.pptx"),
                                            (builder.xlsx_bytes, "a.xlsx")])
    def test_the_last_change_is_metadata(self, make, name):
        data = builder.zip_with(make(), edit=_saved("2024-03-05T01:20:30Z"))

        result = convert(data, name)

        assert result.metadata["modified"] == "2024-03-05T01:20:30Z"
        assert result.text == convert(make(), name).text

    @pytest.mark.parametrize("make, name", [(builder.docx_bytes, "a.docx"), (builder.pptx_bytes, "a.pptx")])
    def test_the_date_a_library_leaves_in_its_template_is_no_change(self, make, name):
        """python-docx and python-pptx write the last change of their own template into every file they make."""
        assert "modified" not in convert(make(), name).metadata

    def test_the_author_of_a_workbook(self):
        book = openpyxl.Workbook()
        book.active["A1"] = "합계"
        book.properties.creator = "김민수"
        buffer = BytesIO()
        book.save(buffer)

        assert convert(buffer.getvalue(), "a.xlsx").metadata["author"] == "김민수"

    def test_a_workbook_that_states_nothing_gives_nothing(self):
        """openpyxl gives it the author 'openpyxl' and the moment of reading, which changes on every run."""
        def bare(xml: str) -> str:
            return re.sub(r"<dc:creator.*?</dc:creator>|<dcterms:(\w+).*?</dcterms:\1>", "", xml)

        result = convert(builder.zip_with(builder.xlsx_bytes(), edit={"docProps/core.xml": bare}), "a.xlsx")

        assert "modified" not in result.metadata and "author" not in result.metadata

    @pytest.mark.parametrize("properties", ["<broken", "<coreProperties>" + "<a/>" * 50_000 + "</coreProperties>"])
    def test_properties_that_do_not_read_cost_nothing_else(self, properties):
        data = builder.zip_with(builder.xlsx_bytes(), edit={"docProps/core.xml": lambda _: properties})

        result = convert(data, "a.xlsx")

        assert result.text == convert(builder.xlsx_bytes(), "a.xlsx").text and "modified" not in result.metadata


class TestOtherPackages:
    def test_opendocument(self):
        data = builder.zip_with(_package("text", "<text:p>본문</text:p>", title="보고서"), edit={
            "meta.xml": lambda xml: xml.replace("<dc:title>", "<dc:date>2024-03-05T10:20:30.5</dc:date><dc:title>")})

        assert convert(data, "a.odt").metadata["modified"] == "2024-03-05T10:20:30"

    def test_hwpx(self):
        data = builder.zip_with(builder.hwpx_bytes(), edit={"Contents/content.hpf": lambda xml: xml.replace(
            "</opf:metadata>", '<opf:meta name="CreatedDate" content="text">2008-09-16T00:00:00Z</opf:meta>'
                               '<opf:meta name="ModifiedDate" content="text">2024-03-05T01:20:30Z</opf:meta></opf:metadata>')})

        assert convert(data, "a.hwpx").metadata["modified"] == "2024-03-05T01:20:30Z"

    def test_epub(self):
        data = _epub({"a.xhtml": "<p>본문</p>"}, metadata=(
            '<meta property="dcterms:modified" refines="#part">2001-01-01T00:00:00Z</meta>'
            '<meta property="dcterms:modified">2024-03-05T01:20:30Z</meta>'))

        assert convert(data, "a.epub").metadata["modified"] == "2024-03-05T01:20:30Z"


class TestBinaryOffice:
    _SUMMARY = ((1, 0x02, struct.pack("<I", 932)), (2, 0x1E, _bytes("年次報告".encode("cp932"))),
                (4, 0x1E, _bytes("広島県".encode("cp932"))), (12, 0x40, struct.pack("<Q", 128000000000000000)),
                (13, 0x40, struct.pack("<Q", _SAVED)))
    _STATED = {"title": "年次報告", "author": "広島県", "modified": "2024-03-05T01:20:30Z"}

    @pytest.mark.parametrize("make, name", [
        (lambda: builder.doc_bytes([("Body text.", 0, "\r")]), "a.doc"),
        (lambda: builder.ppt_bytes([("제목", [(1, "내용")], None)]), "a.ppt"),
    ])
    def test_without_libreoffice(self, monkeypatch, make, name):
        monkeypatch.setattr(legacy, "find_soffice", lambda: None)

        plain, stated = convert(make(), name), convert(_with_summary(make(), *self._SUMMARY), name)

        assert stated.metadata == {**plain.metadata, **self._STATED}
        assert stated.text == plain.text and stated.warnings == plain.warnings

    def test_through_libreoffice_the_document_says_when_it_was_changed(self, monkeypatch):
        """What the copy LibreOffice writes says of the author stands, as before; its date is not taken for the document's."""
        copy = builder.zip_with(builder.docx_bytes(), edit={"docProps/core.xml": lambda xml: _MODIFIED.sub(
            r"\g<1>2026-12-21T00:00:00Z\g<2>", xml)})
        monkeypatch.setattr(legacy, "find_soffice", lambda: "/nonexistent/soffice")
        monkeypatch.setattr(legacy, "_run_soffice", lambda *args: copy)
        data = builder.doc_bytes([("Body text.", 0, "\r")])

        silent, stated = convert(data, "a.doc"), convert(_with_summary(data, *self._SUMMARY), "a.doc")

        assert "modified" not in silent.metadata
        assert stated.metadata["modified"] == "2024-03-05T01:20:30Z"
        assert stated.metadata["author"] == silent.metadata["author"] == "python-docx"

    def test_xls(self):
        workbook = builder.xls_bytes([("시트", [["가", "나"]], b"")])
        data = builder.ole_file({"Workbook": workbook, "\x05SummaryInformation": _summary_stream(list(self._SUMMARY))})

        assert convert(data, "a.xls").metadata == {**self._STATED, "sheet_count": "1"}


class TestPropertySet:
    def test_bytes_that_are_no_text_in_the_stated_code_page_are_left_out(self):
        stream = _summary_stream([(1, 0x02, struct.pack("<I", 932)), (2, 0x1E, _bytes(b"\x81")), (4, 0x1E, _bytes(b"Kim"))])

        assert property_set(stream) == {"author": "Kim"}

    @pytest.mark.parametrize("page", [(1, 0x02, struct.pack("<I", 7)), (1, 0x1F, _wide("\x00")), (9, 0x02, struct.pack("<I", 0))])
    def test_a_code_page_that_is_none(self, page):
        assert property_set(_summary_stream([page, (4, 0x1E, _bytes(b"\xb1\xe8"))])) == {}

    @pytest.mark.parametrize("page", [1, 51949])
    def test_a_code_page_only_windows_reads_is_none(self, page):
        """Python lends such a code page from Windows, and one file gave another author there (`_codecs.portable_codec`)."""
        assert property_set(_summary_stream([(1, 0x02, struct.pack("<I", page)), (4, 0x1E, _bytes(b"\xb1\xe8"))])) == {}

    def test_a_number_repeated_with_another_type_does_not_take_the_text_away(self):
        stream = _summary_stream([(2, 0x1F, _wide("\x00제목")), (2, 0x02, struct.pack("<I", 5)), (13, 0x1F, _wide("2024"))])
        assert property_set(stream, "cp949") == {"title": "제목"}

    def test_no_more_of_a_large_stream_is_read(self):
        with OleFile(BytesIO(builder.ole_file({"\x05SummaryInformation": bytes(300_000)}))) as ole:
            assert len(OleStreams(ole, 400_000).read("\x05SummaryInformation", 65_536)) == 65_536

    def test_a_date_out_of_range_is_left_out(self):
        for ticks in (0, 2**64 - 1, 2**63):
            assert property_set(_summary_stream([(13, 0x40, struct.pack("<Q", ticks))])) == {}

    def test_any_cut_of_the_stream_reads(self):
        stream = _summary_stream(list(TestBinaryOffice._SUMMARY))
        for end in range(len(stream)):
            property_set(stream[:end])
            property_set(stream[:end] + b"\xff" * (len(stream) - end))

    def test_only_the_first_bytes_are_read(self, monkeypatch):
        monkeypatch.setattr(_properties, "SUMMARY_MAX_BYTES", 60)
        assert property_set(_summary_stream([(4, 0x1E, _bytes(b"Kim"))])) == {}


def test_the_package_of_the_tests_states_a_date():
    """Guards the edits above: a builder that stops writing the element would leave them without effect."""
    for data in (builder.docx_bytes(), builder.pptx_bytes(), builder.xlsx_bytes()):
        with zipfile.ZipFile(BytesIO(data)) as archive:
            assert _MODIFIED.search(archive.read("docProps/core.xml").decode())
