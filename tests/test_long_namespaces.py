"""A namespace whose name is too long to be read (`_xml.refuse_long_namespaces`). lxml writes the name out every time it is
asked the name of an element, and a part states it once: an ODT of 2.7 KB, 100,000 elements in a namespace of a million
letters, took 27 s, a DOCX of 39 KB 32 s."""

from io import BytesIO
import re
import zipfile

import openpyxl
import pytest

from opendockit import convert
from opendockit.exceptions import DocumentTooLargeError
from opendockit.extractors import _openpyxl_reading, _xlsx_parts, _xml
from opendockit.extractors._xml import (
    binds_a_long_namespace,
    end_of_piece,
    hides_its_namespaces,
    markup_budget,
    may_declare_long,
    refuse_long_namespaces,
)
from tests import builder
from tests.test_converter import _epub_bytes
from tests.test_xlsx_markup_budget import _with_strings
from tests.test_zip_limits import _odt_bytes
from tests.timing import allowed, fastest


_TOO_LONG = "The document has an XML namespace whose name is too long to convert."
_LONGEST = 1024
_ROOT = re.compile(rb"<(?![?!])[^\s/>]+")


def _name(length: int) -> bytes:
    return (b"urn:" + b"n" * length)[:length]


def _edited(data: bytes, part: str, edit) -> bytes:
    buffer = BytesIO()
    with zipfile.ZipFile(BytesIO(data)) as source, zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as target:
        assert part in source.namelist()
        for name in source.namelist():
            target.writestr(name, edit(source.read(name)) if name == part else source.read(name))
    return buffer.getvalue()


def _declaring(data: bytes, part: str, length: int) -> bytes:
    """The document with a namespace of that length bound on the root of `part`."""
    def edit(xml: bytes) -> bytes:
        end = _ROOT.search(xml).end()
        return xml[:end] + b' xmlns:q9="' + _name(length) + b'"' + xml[end:]

    return _edited(data, part, edit)


def _xlsx_bytes() -> bytes:
    """With shared strings, a comment and a chart."""
    return _with_strings(b"<si><t>seen</t></si>")


def _refused(data: bytes, filename: str) -> bool:
    try:
        convert(data, filename)
    except DocumentTooLargeError as exc:
        assert str(exc) == _TOO_LONG
        return True
    return False


_PARTS = [
    (builder.docx_bytes, "a.docx", "word/document.xml"),
    (builder.docx_bytes, "a.docx", "word/styles.xml"),
    (builder.docx_bytes, "a.docx", "word/_rels/document.xml.rels"),
    (builder.docx_bytes, "a.docx", "_rels/.rels"),
    (builder.docx_bytes, "a.docx", "[Content_Types].xml"),
    (builder.pptx_bytes, "a.pptx", "ppt/slides/slide1.xml"),
    (builder.pptx_bytes, "a.pptx", "ppt/slideMasters/slideMaster1.xml"),
    (builder.pptx_bytes, "a.pptx", "ppt/slides/_rels/slide1.xml.rels"),
    (builder.pptx_bytes, "a.pptx", "[Content_Types].xml"),
    (_xlsx_bytes, "a.xlsx", "xl/worksheets/sheet1.xml"),
    (_xlsx_bytes, "a.xlsx", "xl/sharedStrings.xml"),
    (_xlsx_bytes, "a.xlsx", "xl/styles.xml"),
    (_xlsx_bytes, "a.xlsx", "xl/workbook.xml"),
    (_xlsx_bytes, "a.xlsx", "xl/_rels/workbook.xml.rels"),
    (_xlsx_bytes, "a.xlsx", "[Content_Types].xml"),
    (_xlsx_bytes, "a.xlsx", "docProps/core.xml"),
    (_xlsx_bytes, "a.xlsx", "xl/comments/comment1.xml"),
    (_xlsx_bytes, "a.xlsx", "xl/drawings/drawing1.xml"),
    (_xlsx_bytes, "a.xlsx", "xl/charts/chart1.xml"),
    (builder.hwpx_bytes, "a.hwpx", "Contents/section0.xml"),
    (_odt_bytes, "a.odt", "content.xml"),
    (_epub_bytes, "a.epub", "a.xhtml"),
    (_epub_bytes, "a.epub", "c.opf"),
]


class TestEveryFormat:
    @pytest.mark.parametrize(("build", "filename", "part"), _PARTS)
    def test_part_that_binds_a_name_too_long_is_refused(self, build, filename, part):
        assert _refused(_declaring(build(), part, _LONGEST + 1), filename)

    @pytest.mark.parametrize(("build", "filename", "part"), _PARTS)
    def test_longest_name_allowed_changes_nothing(self, build, filename, part):
        assert convert(_declaring(build(), part, _LONGEST), filename).text == convert(build(), filename).text

    def test_xml_spreadsheet(self):
        def workbook(length: int, declaration: bytes = b'<?xml version="1.0"?>', text: bytes = b"seen") -> bytes:
            return (declaration + b'<Workbook xmlns="urn:schemas-microsoft-com:office:spreadsheet" '
                    b'xmlns:ss="urn:schemas-microsoft-com:office:spreadsheet" xmlns:q="' + _name(length)
                    + b'"><Worksheet ss:Name="S"><Table><Row><Cell><Data ss:Type="String">' + text
                    + b"</Data></Cell></Row></Table></Worksheet></Workbook>")

        unknown = b'<?xml version="1.0" encoding="x-unknown"?>'   # no parser reads it, and the text is decoded
        korean = "한글 문서입니다".encode("cp949")   # not UTF-8, so the text is decoded and parsed again

        assert "seen" in convert(workbook(_LONGEST), "a.xls").text
        assert "한글 문서입니다" in convert(workbook(_LONGEST, text=korean), "a.xls").text
        assert _refused(workbook(_LONGEST + 1), "a.xls")
        assert _refused(workbook(_LONGEST + 1, text=korean), "a.xls")
        assert "seen" in convert(workbook(_LONGEST, unknown), "a.xls").text
        assert _refused(workbook(_LONGEST + 1, unknown), "a.xls")
        # UTF-16 that says so nowhere, which no parser reads either
        assert "seen" in convert(workbook(_LONGEST, b"").decode().encode("utf-16-le"), "a.xls").text
        assert _refused(workbook(_LONGEST + 1, b"").decode().encode("utf-16-le"), "a.xls")

    def test_xml_spreadsheet_is_decoded_as_it_came(self):
        """The mark of UTF-8 and the white space before it are part of what tells the encoding."""
        workbook = ('<?xml version="1.0"?><Workbook xmlns="urn:schemas-microsoft-com:office:spreadsheet" '
                    'xmlns:ss="urn:schemas-microsoft-com:office:spreadsheet"><Worksheet ss:Name="S"><Table><Row><Cell>'
                    '<Data ss:Type="String">Caf\u00e9 na\u00efve@</Data></Cell></Row></Table></Worksheet></Workbook>')
        broken = b"\xef\xbb\xbf" + workbook.encode().replace(b"@", b"\xff")

        assert "Caf\u00e9 na\u00efve" in convert(broken, "a.xls").text
        assert "Caf\u00e9 na\u00efve" in convert(("\n" + workbook.split("?>", 1)[1]).encode("utf-16-le"), "a.xls").text

    def test_chapter_whose_name_is_written_as_named_characters(self):
        """`&hearts;`, which XML does not know, is written as a number before the chapter is parsed."""
        def book(count: int) -> bytes:
            return _edited(_epub_bytes(), "a.xhtml", lambda xml: re.sub(
                rb"<html", b'<html xmlns:q="' + b"&hearts;" * count + b'"', xml, count=1))

        assert _refused(book(_LONGEST // 3 + 1), "a.epub")
        assert convert(book(_LONGEST // 3), "a.epub").text == convert(_epub_bytes(), "a.epub").text

    def test_drawing_of_form_controls_that_declares_once_its_tags_are_out(self):
        """The tags inside a text box are taken out of the drawing before it is parsed: `<a<i> xmlns` is no declaration
        until then."""
        def drawing(length: int) -> bytes:
            return (b'<xml xmlns:v="urn:schemas-microsoft-com:vml"><v:textbox><a<i> xmlns:q="' + _name(length)
                    + b'"/<i>></v:textbox></xml>')

        with markup_budget(100_000):
            assert _xlsx_parts._vml_root(drawing(_LONGEST))[0][0].nsmap["q"]
            with pytest.raises(DocumentTooLargeError):
                _xlsx_parts._vml_root(drawing(_LONGEST + 1))

    def test_part_nobody_parses_is_not_looked_at(self):
        data = _declaring(builder.docx_bytes(), "word/theme/theme1.xml", 5000)

        assert convert(data, "a.docx").text == convert(builder.docx_bytes(), "a.docx").text


def _refuses(xml: bytes) -> bool:
    with markup_budget(100_000):
        try:
            refuse_long_namespaces(xml)
        except DocumentTooLargeError:
            return True
    return False


_LONG, _SHORT = _name(_LONGEST + 1).decode(), _name(_LONGEST).decode()
_WAYS = {
    "default namespace": '<a xmlns="{}"/>',
    "in single quotes": "<a xmlns:q='{}'/>",
    "white space around the sign": '<a xmlns:q \n\t = \r\n "{}"/>',
    "much white space": "<a xmlns:q" + " " * 5000 + "=" + "\n" * 5000 + '"{}"/>',
    "much white space after the sign": "<a xmlns:q=" + " " * 64 + '"{}"/>',
    "long prefix": "<a xmlns:" + "p" * 3000 + '="{}"/>',
    "prefix of other letters": '<a xmlns:\uc774\ub984="{}"/>',
    "deep inside": "<a><b><c/></b><d e='>'><f g='1' xmlns:q=\"{}\"/></d></a>",
    "a quote of the other kind in the name": '<a xmlns:q="\'{}"/>',
    "entity": '<!DOCTYPE a [<!ENTITY e "{}">]><a xmlns="urn:&e;"/>',
    "entity of entities": '<!DOCTYPE a [<!ENTITY d "{}"><!ENTITY e "&d;">]><a xmlns="urn:&e;"/>',
    "default attribute": '<!DOCTYPE a [<!ATTLIST a xmlns CDATA "{}">]><a/>',
    "declaration out of a parameter entity": '<!DOCTYPE a [<!ENTITY % e "&#60;!ATTLIST a xmlns CDATA \'{}\'>">%e;]><a/>',
    "document type after comments": '<?xml version="1.0"?><!-- > <a> --><?p > <b> ?>\n<!DOCTYPE a [<!ATTLIST a xmlns CDATA "{}">]><a/>',
    "document type after a long comment": "<!--" + "-x" * 5000 + '--><!DOCTYPE a [<!ATTLIST a xmlns CDATA "{}">]><a/>',
}


class TestWaysToBindALongName:
    @pytest.mark.parametrize("way", _WAYS)
    def test_is_found(self, way):
        xml = _WAYS[way]
        if way.startswith("entity") and not _names_hold_entities():
            pytest.skip("this libxml2 does not put entities into the name of a namespace")

        assert _refuses(xml.replace("{}", _LONG).encode())
        if "entity" not in way and "quote of the other" not in way:   # those put more in front of the name
            assert not _refuses(xml.replace("{}", _SHORT).encode())

    @pytest.mark.parametrize("encoding", ["utf-16", "utf-16-le", "utf-16-be", "utf-8-sig"])
    @pytest.mark.parametrize("letter", ["n", "\u2222"])   # U+2222 is two quotes as bytes of UTF-16
    def test_in_another_encoding(self, encoding, letter):
        def part(length: int) -> bytes:
            return f'<?xml version="1.0"?><a xmlns:q="{letter * length}"/>'.encode(encoding)

        size = len(letter.encode())
        assert _refuses(part(_LONGEST // size + 1))
        assert not _refuses(part(_LONGEST // size))

    @pytest.mark.parametrize("encoding", ["iso-2022-jp", "ISO-2022-KR"])
    def test_encoding_whose_bytes_do_not_show_the_quotes(self, encoding):
        """U+3042 is `$"` in ISO-2022-JP, a quote that ends nothing."""
        letter = "\u3042"
        declared = f'<?xml version="1.0" encoding="{encoding}"?>'
        if not _reads((declared + "<a/>").encode(encoding)):
            pytest.skip("this libxml2 does not read the encoding")

        assert _refuses((declared + f'<a xmlns:q="{letter * 1100}"/>').encode(encoding))
        assert not _refuses((declared + f'<a xmlns:q="{letter * 300}"/>').encode(encoding))

    def test_encoding_that_writes_a_quote_as_letters(self):
        def part(length: int) -> bytes:
            return b'<?xml version="1.0" encoding="UTF-7"?><a xmlns:q=+ACI-' + b"n" * length + b"+ACI-/>"

        if not _reads(part(5)):
            pytest.skip("this libxml2 does not read the encoding")

        assert _refuses(part(_LONGEST + 1))
        assert not _refuses(part(_LONGEST))

    @pytest.mark.parametrize("encoding", ["UTF-16LE", "UTF-16BE", "UTF-32LE", "UCS-4LE"])
    def test_encoding_that_begins_after_the_declaration(self, encoding):
        """libxml2 reads a declaration in ASCII and the rest in the encoding it states."""
        def part(length: int) -> bytes:
            return (b'<?xml version="1.0" encoding="' + encoding.encode() + b'"'
                    + f'?><a xmlns:q="{"n" * length}"/>'.encode(encoding.replace("UCS-4", "UTF-32")))

        if not _reads(part(5)):
            pytest.skip("this libxml2 does not read the encoding")

        assert _refuses(part(_LONGEST + 1))
        assert not _refuses(part(_LONGEST))

    def test_character_of_johab_that_holds_an_equals_sign(self):
        letter = next(character for character in map(chr, range(0x4E00, 0x9FA6))
                      if character.encode("johab", "ignore")[1:] == b"=")

        def part(length: int) -> bytes:
            return f'<?xml version="1.0" encoding="johab"?><a xmlns:{letter}="{"n" * length}"/>'.encode("johab")

        assert hides_its_namespaces(part(5))
        if _reads(part(5)):
            assert _refuses(part(_LONGEST + 1))
            assert not _refuses(part(_LONGEST))

    @pytest.mark.parametrize("start", [
        b"<a", b"\xef\xbb\xbf<a", b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\r\n<a',
        b"<?xml version='1.0' encoding='utf-8'?><p:a"])
    def test_start_that_shows_the_names(self, start):
        from opendockit.extractors._xml import _SHOWS_ITS_NAMES, _declares_a_type, _hides_names

        assert _SHOWS_ITS_NAMES.match(start)
        assert not _hides_names(start)
        assert not _declares_a_type(start + b">")

    @pytest.mark.parametrize("start", [
        b"<!DOCTYPE a", b'<?xml version="1.0" encoding="UTF-8"?><!DOCTYPE a', b'<?xml version="1.0" encoding="UTF-7"?><a',
        b"<!-- c --><!DOCTYPE a", b"<?p?><!DOCTYPE a", b"<\x00a\x00", b"\x00<\x00a", b"\xff\xfe<\x00a\x00", b"\x4c\x6f\xa7\x94"])
    def test_start_that_does_not_show_them(self, start):
        from opendockit.extractors._xml import _SHOWS_ITS_NAMES

        assert not _SHOWS_ITS_NAMES.match(start)

    def test_after_what_is_not_well_formed(self):
        """The drawing of the form controls is read on after an error."""
        assert _refuses(f'<a><b></c><d xmlns="{_LONG}"/></a>'.encode())

    def test_nothing_outside_a_conversion(self):
        refuse_long_namespaces(f'<a xmlns="{_LONG}"/>'.encode())


def _reads(xml: bytes) -> bool:
    try:
        return _xml.etree.fromstring(xml) is not None
    except _xml.etree.XMLSyntaxError:
        return False


def _names_hold_entities() -> bool:
    root = _xml.etree.fromstring(b'<!DOCTYPE a [<!ENTITY e "x">]><a xmlns="urn:&e;"/>', _xml.etree.XMLParser(resolve_entities=False))
    return root.tag == "{urn:x}a"


class TestTextThatQuotesADeclaration:
    """The bytes are only a first look: text may hold the same letters, and the parser tells the two apart."""

    _QUOTED = "xmlns='" + "and so on " * 200

    def test_in_a_part_read_whole(self):
        assert not _refuses(f"<a>{self._QUOTED}</a>".encode())
        assert not _refuses(f"<a><![CDATA[<b {self._QUOTED}'/>]]></a>".encode())
        assert not _refuses(f"<a><!-- <b {self._QUOTED}'/> --></a>".encode())

    @pytest.mark.parametrize("counted", [True, False])
    def test_in_a_workbook(self, counted, monkeypatch):
        if counted:   # every part is, however small the workbook
            monkeypatch.setattr("opendockit.extractors.spreadsheet.markup_within", lambda size: False)
        workbook = openpyxl.Workbook()
        workbook.active.append([self._QUOTED, 1])
        for row in range(3000):
            workbook.active.append([f"row {row}", row])
        buffer = BytesIO()
        workbook.save(buffer)
        text = convert(buffer.getvalue(), "a.xlsx").text

        assert self._QUOTED.strip() in text
        assert "| row 2999 | 2999 |" in text

    def test_of_a_document(self):
        data = _edited(builder.docx_bytes(), "word/document.xml", lambda xml: xml.replace(
            b"<w:body>", f"<w:body><w:p><w:r><w:t>{self._QUOTED}</w:t></w:r></w:p>".encode(), 1))

        assert self._QUOTED.strip() in convert(data, "a.docx").text


class TestSheets:
    """Sheets and shared strings are read in pieces."""

    @staticmethod
    def _workbook(rows: int, more: bytes) -> bytes:
        """A sheet of `rows` rows with `more` after them."""
        cells = b"".join(b'<row r="%d"><c r="A%d"><v>%d</v></c></row>' % (row, row, row) for row in range(1, rows + 1))
        return _edited(_xlsx_bytes(), "xl/worksheets/sheet1.xml", lambda xml: (
            b'<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>' + cells + b"</sheetData>"
            + more + b"</worksheet>"))

    @pytest.mark.parametrize("counted", [True, False])
    @pytest.mark.parametrize("quick", [True, False])
    @pytest.mark.parametrize("shift", [0, 400, 900, 1300])
    def test_name_far_into_a_sheet(self, counted, quick, shift, monkeypatch):
        """Wherever the reads of the readers cut it."""
        monkeypatch.setattr(_openpyxl_reading, "QUICK_ROWS", quick)
        if counted:
            monkeypatch.setattr("opendockit.extractors.spreadsheet.markup_within", lambda size: False)
        space = b" " * shift
        long, short = (b"<x " + space + b'xmlns:q="' + _name(length) + b'"/>' for length in (_LONGEST + 1, _LONGEST))

        assert _refused(self._workbook(3000, long * 40), "a.xlsx")
        assert "2999" in convert(self._workbook(3000, short * 40), "a.xlsx").text

    @pytest.mark.parametrize("size", [1, 7, 100, 1000, 1536, 4096])
    def test_declaration_across_reads_of_any_size(self, size):
        for before in range(0, 40, 13):
            source = _openpyxl_reading._PartSource(BytesIO(b"<a>" + b"t" * before + b'<b xmlns:q="' + _name(_LONGEST + 1) + b'"/></a>'))
            with pytest.raises(DocumentTooLargeError):
                while source.read(size):
                    pass

    def test_source_is_left_where_it_was(self):
        xml = f"<a>{'t' * 100}{TestTextThatQuotesADeclaration._QUOTED}{'u' * 5000}</a>".encode()
        source = _openpyxl_reading._PartSource(BytesIO(xml))
        read = b""
        while piece := source.read(700):
            read += piece

        assert read == xml

    def test_sheet_in_utf_16(self):
        data = self._workbook(3, b"")
        wide = _edited(data, "xl/worksheets/sheet1.xml", lambda xml: xml.decode().replace(
            "<worksheet ", f'<worksheet xmlns:q="{_LONG}" ').encode("utf-16"))

        assert _refused(wide, "a.xlsx")

    @pytest.mark.parametrize("before", ["<!--" + "c" * 10_100_000 + "-->", "<" + "e" * 60_000 + "/>"], ids=["comment", "name"])
    def test_after_what_only_expat_reads(self, before):
        """libxml2 reads a comment of ten million letters and a name of 50,000 at most."""
        assert _refused(self._workbook(3, before.encode() + f'<x xmlns:q="{_LONG}"/>'.encode()), "a.xlsx")

    def test_encoding_only_expat_reads(self):
        """With the codecs of Python."""
        xml = f'<?xml version="1.0" encoding="mac-latin2"?><a xmlns:q="{_LONG}"/>'.encode()

        assert binds_a_long_namespace((xml,))

    def test_workbook_that_is_read_from_a_repaired_copy(self):
        """What openpyxl refuses is read once more with something left out, and a refusal of ours was taken for one of those."""
        data = _edited(self._workbook(3, f'<x xmlns:q="{_LONG}"/>'.encode()), "xl/workbook.xml", lambda xml: re.sub(
            rb"<workbookView[^>]*>", b'<workbookView windowWidth="abc"/>', xml))

        assert _refused(data, "a.xlsx")

    def test_default_attribute_of_a_sheet(self):
        data = _edited(self._workbook(3, b""), "xl/worksheets/sheet1.xml", lambda xml: (
            f'<!DOCTYPE worksheet [<!ATTLIST x xmlns:q CDATA "{_LONG}">]>'.encode() + xml.replace(b"</worksheet>", b"<x/></worksheet>")))

        assert _refused(data, "a.xlsx")


@pytest.mark.parametrize(("head", "hides"), [
    (b"", True), (b"  ", True), (b"<", True), (b"<!", True), (b"<!DOC", True), (b"<!DOCTYPE a>", True), (b"<!-- <a> ", True),
    (b"<?xml ", True), (b"<?xml version='1.0'?>", True), (b"<a", False), (b"<!-- --><a/>", False), (b"\xef\xbb\xbf<a/>", False),
    (b"<?xml version='1.0'?>\n<a/>", False), (b"<?xml version='1.0' encoding='cp949'?><a/>", False),
    (b"<?xml version='1.0' encoding='UTF-7'?><a/>", True), (b"<?xml version='1.0' encoding='hz'?><a/>", True)])
def test_what_the_start_of_a_part_tells(head, hides):
    """A read may end anywhere: what does not show yet is taken for hidden."""
    assert hides_its_namespaces(head) is hides


def test_every_match_fits_what_is_kept_of_a_piece():
    """A declaration cut by the end of a read is looked for in the end of that read and the next one together."""
    space, prefix = b" " * 63, b"p" * 255
    declaration = b"xmlns:" + prefix + space + b"=" + space + b'"' + _name(_LONGEST + 1)

    assert may_declare_long(declaration)
    assert not may_declare_long(declaration[:-1])
    for cut in range(1, len(declaration), 50):
        assert may_declare_long(declaration[cut:], end_of_piece(b"x" * 5000 + declaration[:cut]))


@pytest.mark.timing
class TestTime:
    def test_search_does_not_grow_faster_than_the_part(self):
        for unit in (b"xmlns:", b"xmlns", b'xmlns="', b"xmlns='xmlns=\"", b"xmlns:" + b"p" * 250, b"xmlns" + b" " * 60 + b"=",
                     b"<!--", b"<?", b'xmlns:a="' + b"n" * 1020):
            part = b"<a>" + unit * (400_000 // len(unit))
            assert fastest(lambda part=part * 4: _refuses(part)) < 10 * fastest(lambda part=part: _refuses(part)) + 0.05, unit

    @pytest.mark.parametrize(("build", "filename", "part"), _PARTS)
    def test_document_of_a_few_kilobytes(self, build, filename, part):
        def edit(xml: bytes) -> bytes:
            start, end = _ROOT.search(xml).end(), xml.rindex(b"</")
            return xml[:start] + b' xmlns:q9="' + b"n" * 1_000_000 + b'"' + xml[start:end] + b"<q9:x/>" * 100_000 + xml[end:]

        data = _edited(build(), part, edit)

        assert fastest(lambda: _refused(data, filename), runs=1) < allowed(1.0)


def test_parser_builds_no_tree_and_stops():
    given = []

    def pieces():
        for piece in (b"<a>", b"<b/>" * 100, f'<c xmlns="{_LONG}"/>'.encode(), b"<d/>", b"</a>"):
            given.append(piece)
            yield piece

    assert binds_a_long_namespace(pieces())
    assert len(given) == 3
