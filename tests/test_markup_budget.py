"""The budget of tags a document may have trees built from (`_xml.markup_budget`): markup without text is counted by neither
`max_chars` nor, in any useful way, `max_uncompressed_bytes`."""

from io import BytesIO
import struct
import zipfile
import zlib

import pytest

from opendockit import ConvertOptions, convert
from opendockit.exceptions import DocumentTooLargeError
from opendockit.extractors import _html_base, _package, _xml
from opendockit.extractors._xml import charge_markup, is_plain, markup_budget, markup_left, tags_allowed
from tests import builder
from tests.test_converter import _epub_bytes
from tests.test_zip_limits import _MAIN_PARTS, _peak


MB = 1 << 20
_SMALL = ConvertOptions()


@pytest.fixture(autouse=True)
def budget_of_65536_tags(monkeypatch):
    """A sixteenth of the real budget, so that the documents of these tests stay small. python-docx's own styles are 24,000."""
    monkeypatch.setattr(_xml, "_FEWEST_TAGS", 65_536)
    monkeypatch.setattr(_xml, "_BYTES_PER_TAG", 1 << 40)

_TOO_MUCH = "The document has too much markup to convert."


def _with_part(data: bytes, name: str, content: bytes) -> bytes:
    buffer = BytesIO()
    with zipfile.ZipFile(BytesIO(data)) as source, zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as target:
        for other in source.namelist():
            if other != name:
                target.writestr(other, source.read(other))
        target.writestr(name, content)
    return buffer.getvalue()


def _padded(data: bytes, name: str, filler: bytes) -> bytes:
    """The document with `filler` put before the end tag of the root element of part `name`."""
    with zipfile.ZipFile(BytesIO(data)) as archive:
        part = archive.read(name)
    end = part.rindex(b"</")
    return _with_part(data, name, part[:end] + filler + part[end:])


class TestMarkupWithoutText:
    """A million empty elements are 4 MB of a part and a few KB of a file; as a tree with the readers' objects on it they
    took 150 MB to 1 GB and up to 70 s, and a document may hold seventy times as many within `max_uncompressed_bytes`."""

    @pytest.mark.parametrize(("build", "member", "filename"), _MAIN_PARTS[:2] + _MAIN_PARTS[3:])
    def test_document_over_the_budget_is_refused(self, build, member, filename):
        data = _padded(build(), member, b"<x/>" * 100_000)

        with pytest.raises(DocumentTooLargeError) as raised:
            convert(data, filename, _SMALL)

        assert str(raised.value) == _TOO_MUCH

    def test_budget_is_a_million_tags_and_grows_with_a_larger_decompression_limit(self, monkeypatch):
        """Not smaller under a lower limit: the tags of an ordinary document do not shrink with the bytes a service allows."""
        monkeypatch.undo()

        assert tags_allowed(ConvertOptions().max_uncompressed_bytes) == 1_024_000
        assert tags_allowed(8 * MB) == 1_000_000
        assert tags_allowed(4096 * MB) == 8_388_608

    @pytest.mark.parametrize(("build", "member", "filename"), _MAIN_PARTS[:2] + _MAIN_PARTS[3:])
    def test_document_within_the_budget_reads_as_it_did(self, build, member, filename):
        data = _padded(build(), member, b"<x/>" * 10_000)

        assert convert(data, filename).text == convert(build(), filename).text

    def test_tags_of_all_parts_count_together(self, monkeypatch):
        # where html5lib builds the tree of a chapter (Windows) an element counts twice toward the nodes of that tree
        monkeypatch.setattr(_html_base, "TREE_BUILDER", "lxml")
        book = _epub_bytes()
        with zipfile.ZipFile(BytesIO(book)) as archive:
            package = archive.read("c.opf").replace(b"</manifest>", b'<item id="b" href="b.xhtml" media-type="application/xhtml+xml"/></manifest>')
            package = package.replace(b"</spine>", b'<itemref idref="b"/></spine>')
        chapter = b'<html xmlns="http://www.w3.org/1999/xhtml"><body><p>text</p>' + b"<br/>" * 40_000 + b"</body></html>"
        one = _with_part(_with_part(book, "c.opf", package), "a.xhtml", chapter)
        two = _with_part(one, "b.xhtml", chapter)

        convert(one, "a.epub", _SMALL)
        with pytest.raises(DocumentTooLargeError, match=_TOO_MUCH):
            convert(two, "a.epub", _SMALL)

    def test_chapter_read_as_html_is_counted_too(self):
        # not well-formed, so the HTML parser reads it, as UTF-7 by its `meta`, where `+ADw-p+AD4-` is `<p>`
        chapter = b"<html><head>" + b" " * 2000 + b'<meta charset="utf-7"></head><body>' + b"+ADw-p+AD4-" * 100_000
        assert chapter.count(b"<") < 10
        data = _with_part(_epub_bytes(), "a.xhtml", chapter)

        with pytest.raises(DocumentTooLargeError, match=_TOO_MUCH):
            convert(data, "a.epub", _SMALL)

    def test_rows_of_a_workbook_are_not_charged(self):
        """Its sheets are streamed and are as long as their data; the parts a tree is built of, and a stretch of a sheet
        that is one tree, have the budget (test_xlsx_markup_budget.py)."""
        with zipfile.ZipFile(BytesIO(builder.xlsx_bytes())) as archive:
            sheet = archive.read("xl/worksheets/sheet1.xml")
        rows = b"".join(b'<row r="%d"><c r="A%d"><v>1</v></c></row>' % (row, row) for row in range(1000, 41_000))
        data = _with_part(builder.xlsx_bytes(), "xl/worksheets/sheet1.xml", sheet.replace(b"</sheetData>", rows + b"</sheetData>"))

        assert convert(data, "a.xlsx").text.startswith(convert(builder.xlsx_bytes(), "a.xlsx").text.rstrip()[:40])

    def test_elements_after_the_rows_of_a_sheet_are_charged(self):
        """Inside one element, which every reader holds until it ends."""
        data = _padded(builder.xlsx_bytes(), "xl/worksheets/sheet1.xml", b"<y>" + b"<x/>" * 100_000 + b"</y>")

        with pytest.raises(DocumentTooLargeError, match=_TOO_MUCH):
            convert(data, "a.xlsx")

    def test_elements_of_the_root_after_the_rows_are_let_go_of_one_by_one(self):
        """openpyxl's parser holds none of them once read (test_xlsx_markup_budget.py::TestPartsAfterTheRows)."""
        data = _padded(builder.xlsx_bytes(), "xl/worksheets/sheet1.xml", b"<x/>" * 100_000)

        assert convert(data, "a.xlsx").text == convert(builder.xlsx_bytes(), "a.xlsx").text

    def test_nothing_is_counted_outside_a_conversion(self):
        charge_markup(b"<x/>" * 5_000_000)

        assert markup_left() is None

    def test_budget_ends_with_the_conversion(self):
        with markup_budget(10):
            charge_markup(b"<a><b/></a>")
            assert markup_left() == (7, 40)
            with pytest.raises(DocumentTooLargeError, match=_TOO_MUCH):
                charge_markup("<x>" * 8)
        assert markup_left() is None


class TestPackagesCountedBeforeTheyAreOpened:
    """python-docx and python-pptx parse every part when they open a package: its tags are counted first, from the archive."""

    @pytest.mark.parametrize(("build", "member", "filename"), _MAIN_PARTS[:2])
    def test_refused_without_the_part_in_memory(self, build, member, filename):
        data = _padded(build(), member, b"<x/>" * 1_500_000)  # 6 MB, 6 KB compressed
        outcome = []

        def run():
            with pytest.raises(DocumentTooLargeError) as raised:
                convert(data, filename)
            outcome.append(str(raised.value))

        peak = _peak(run)

        assert outcome == [_TOO_MUCH]
        assert peak < 10 * MB  # 5 MB when it is the first conversion of the process

    def test_small_document_is_not_read_to_be_counted(self, monkeypatch):
        """No more tags than bytes: the stated sizes of an ordinary document fit the budget, and counting costs nothing."""
        monkeypatch.undo()
        monkeypatch.setattr(_package, "_member_markup", lambda *_: pytest.fail("a part was read"))

        assert convert(builder.docx_bytes(), "a.docx").text
        assert convert(builder.pptx_bytes(), "a.pptx").text

    def test_picture_counts_nothing_whatever_bytes_it_holds(self):
        picture = b"\x89PNG\r\n\x1a\n" + b"<" * (3 * MB)
        data = _with_part(builder.docx_bytes(), "word/media/extra.png", picture)

        assert convert(data, "a.docx", _SMALL).text == convert(builder.docx_bytes(), "a.docx").text

    def test_markup_counts_whatever_its_name_says(self):
        """A library chooses the reader of a part by its content type, not by its name."""
        data = _with_part(builder.docx_bytes(), "word/media/extra.png", b"<a>" + b"<x/>" * 100_000 + b"</a>")

        with pytest.raises(DocumentTooLargeError, match=_TOO_MUCH):
            convert(data, "a.docx", _SMALL)

    def test_parts_are_counted_from_the_largest_until_the_rest_fits(self, monkeypatch):
        monkeypatch.undo()
        data = _padded(builder.docx_bytes(), "word/document.xml", b"<x/>" * 4_000 + b" " * (5 * MB // 4))
        read = []
        counted = _package._member_markup
        monkeypatch.setattr(_package, "_member_markup", lambda view, info: read.append(info.filename) or counted(view, info))

        convert(data, "a.docx")

        assert read == ["word/document.xml"]

    def test_part_is_counted_as_far_as_zipfile_cuts_it(self):
        info = zipfile.ZipInfo("x.xml")
        info.compress_type = zipfile.ZIP_STORED
        buffer = BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            archive.writestr(info, b"<a>" + b"<x/>" * 1000 + b"</a>")
        data = buffer.getvalue()
        with zipfile.ZipFile(BytesIO(data)) as archive:
            stated = archive.getinfo("x.xml")
        stated.file_size = 3 + 4 * 10

        assert _package._member_markup(memoryview(data), stated) == (11, 0)  # `<a>` and ten of the thousand


class TestTagsThatEndAnElement:
    """A public DOCX of 990,788 elements, and a PPTX of 980,475, convert in 3 s and were refused for their 1.4 to 1.6 million `<`."""

    @pytest.mark.parametrize(("build", "member", "filename"), _MAIN_PARTS[:2])
    def test_they_cost_nothing_in_docx_and_pptx(self, build, member, filename):
        # python-docx's own parts hold 24,000 tags, python-pptx's fewer
        data = _padded(build(), member, b"<x></x>" * 36_000)

        assert convert(data, filename).text == convert(build(), filename).text

    @pytest.mark.parametrize(("build", "member", "filename"), _MAIN_PARTS[:2])
    def test_elements_past_the_budget_are_refused(self, build, member, filename):
        with pytest.raises(DocumentTooLargeError, match=_TOO_MUCH):
            convert(_padded(build(), member, b"<x></x>" * 66_000), filename)

    @staticmethod
    def _cost(part: bytes) -> tuple[int, int]:
        data = _with_part(builder.docx_bytes(), "word/extra.xml", part)
        with zipfile.ZipFile(BytesIO(data)) as archive:
            return _package._member_markup(memoryview(data), archive.getinfo("word/extra.xml"))

    def test_only_what_opens_is_counted(self):
        # the two elements, the comment and the CDATA section
        assert self._cost(b'<a b="1">&lt;<c/><!-- </ --><![CDATA[</]]></a>') == (4, 2)

    @pytest.mark.parametrize("size", [1, 2, 3, 5])
    def test_a_tag_cut_between_two_pieces_is_counted_the_same(self, monkeypatch, size):
        part = b"<a>" + b"<b>1</b><c/>" * 1_000 + b"</a>"
        monkeypatch.setattr(_package, "_member_pieces",
                            lambda data, info: (part[at:at + size] for at in range(0, len(part), size)))

        assert self._cost(part) == (2_001, 0)

    @pytest.mark.parametrize("ends_early", [False, True])
    def test_a_part_shorter_than_its_head_is_counted_the_same(self, monkeypatch, ends_early):
        part = b"<a><b>1</b></a>"
        if ends_early:
            monkeypatch.setattr(_package, "_member_pieces", lambda data, info: iter([part[:11]]))

        assert self._cost(part) == (2, 0)

    @pytest.mark.parametrize("encoding", ["utf-16-be", "utf-16-le", "utf-32-be", "utf-32-le"])
    @pytest.mark.parametrize("mark", ["", "\ufeff"])
    def test_a_name_that_looks_like_one_in_utf16_is_counted(self, encoding, mark):
        """`<` and U+2F01 are the bytes 00 3C 2F 01 in UTF-16. The first name is longer than what a part is judged on, so
        that no zero stands there once the byte order mark is off."""
        name = "\u2f01"
        part = (mark + f"<{name * 4_000}>" + f"<{name}/>" * 5_000 + f"</{name * 4_000}>").encode(encoding)

        assert self._cost(part)[0] >= 5_001

    @pytest.mark.parametrize("cut", [-1, None])
    @pytest.mark.parametrize("times", [100, 5_000])
    def test_a_zero_anywhere_in_the_part_counts(self, monkeypatch, cut, times):
        """Also when the last piece has none, and in a part that ends before it is judged."""
        part = ("<a>" + "<\u2f01/>" * times + "</a>").encode("utf-16-be")
        monkeypatch.setattr(_package, "_member_pieces", lambda data, info: iter([part[:cut], part[cut:]] if cut else [part[:-1]]))

        assert self._cost(part)[0] >= times + 1


class TestEncodingsThatHideTheTag:
    """The markup is counted as bytes. UTF-7 writes `<` as `+ADw-` too, and libxml2 reads it; EBCDIC has it at another byte:
    a part that states an encoding outside the plain ones costs its whole size."""

    @staticmethod
    def _declared(encoding: str, gap: bytes = b" ") -> bytes:
        return b'<?xml version="1.0"' + gap + b'encoding="' + encoding.encode() + b'"?><a/>'

    @pytest.mark.parametrize("encoding", ["UTF-7", "utf-7", "unicode-1-1-utf-7", "IBM037", "cp037", "cp500", "cp875", "cp1026",
                                          "cp1047", "cp1140", "cp65000", "IBM500", "SCSU", "x-unknown", ""])
    def test_encoding_that_may_hide_it_is_not_plain(self, encoding):
        assert not is_plain(self._declared(encoding))

    @pytest.mark.parametrize("encoding", ["UTF-8", "utf-16", "UTF-16LE", "ISO-8859-1", "ISO_8859-1", "windows-1252", "cp1252", "cp949",
                                          "EUC-KR", "ks_c_5601-1987", "UHC", "johab", "Shift_JIS", "MS_Kanji", "GB18030", "EUC-CN",
                                          "Big5", "Big5-HKSCS", "TIS-620", "IBM866", "macintosh", "KOI8-RU", "us-ascii", "l1"])
    def test_encoding_that_extends_ascii_is_plain(self, encoding):
        assert is_plain(self._declared(encoding))

    def test_declaration_in_utf16_is_read(self):
        assert not is_plain(self._declared("UTF-7").decode().encode("utf-16"))
        assert is_plain(self._declared("UTF-16").decode().encode("utf-16"))

    def test_white_space_inside_the_declaration_does_not_hide_the_encoding(self):
        """As much as its writer likes is allowed there. A declaration that does not end in the part's head hides it."""
        assert not is_plain(self._declared("UTF-7", gap=b" " * 2000))
        assert not is_plain(self._declared("UTF-8", gap=b"\t" * 5000)[:_xml.HEAD_BYTES])
        assert is_plain(self._declared("UTF-8", gap=b" " * 2000))

    def test_only_the_declaration_states_the_encoding(self):
        assert is_plain(b'<?xml version="1.0"?><math><annotation encoding="application/x-tex">x</annotation></math>')
        assert is_plain(b'<math><annotation encoding="UTF-7">x</annotation></math>')

    def test_ebcdic_start_is_not_plain(self):
        assert not is_plain("<?xml version='1.0'?>".encode("cp037"))

    def test_part_without_a_declaration_is_plain(self):
        assert is_plain(b"\xef\xbb\xbf<a><b/></a>")

    @pytest.mark.parametrize(("build", "member", "filename"), _MAIN_PARTS[:2] + _MAIN_PARTS[3:5])
    def test_utf7_behind_a_long_declaration_is_refused_by_its_size(self, build, member, filename):
        hidden = self._declared("UTF-7", gap=b" " * 2000)[:-4] + b"<a>" + b"+ADw-x/+AD4-" * 100_000 + b"</a>"
        data = _with_part(build(), member, hidden)
        assert hidden.count(b"<") < 10

        with pytest.raises(DocumentTooLargeError, match=_TOO_MUCH):
            convert(data, filename, _SMALL)


class TestNodesNoTagIntroduces:
    """Attributes and entity references are nodes of the tree too: 200,000 elements of 52 attributes each took 2.6 GB, three
    million references to an empty entity 500 to 740 MB, with a fifth of the tags a document may have, or ten."""

    @pytest.mark.parametrize(("build", "member", "filename"), _MAIN_PARTS[:2] + _MAIN_PARTS[3:])
    def test_attributes_have_a_budget(self, build, member, filename):
        data = _padded(build(), member, (b"<x " + b'a="1" ' * 52 + b"/>") * 6_000)  # 6,000 tags, 312,000 attributes

        with pytest.raises(DocumentTooLargeError) as raised:
            convert(data, filename)

        assert str(raised.value) == _TOO_MUCH

    @pytest.mark.parametrize(("build", "member", "filename"), _MAIN_PARTS[:2] + _MAIN_PARTS[3:5])
    def test_entity_references_have_a_budget(self, build, member, filename):
        with zipfile.ZipFile(BytesIO(build())) as archive:
            part = archive.read(member)
        root = part.index(b"<", part.index(b"?>") + 2) if part.startswith(b"<?xml") else 0
        end = part.rindex(b"</")
        data = _with_part(build(), member, part[:root] + b'<!DOCTYPE d [<!ENTITY abc "">]>' + part[root:end] + b"&abc;" * 300_000 + part[end:])

        with pytest.raises(DocumentTooLargeError, match=_TOO_MUCH):
            convert(data, filename)

    def test_budget_is_four_for_each_tag(self):
        with markup_budget(10):
            charge_markup(b'<a b="1" c="2">&amp;</a>')
            assert markup_left() == (8, 37)
            with pytest.raises(DocumentTooLargeError, match=_TOO_MUCH):
                charge_markup("=" * 38)


class TestContentTheArchiveCountCannotSee:
    def test_white_space_before_the_root_does_not_hide_a_part(self):
        """libxml2 reads on to the root however far it is. Looked for in the first piece only, a part behind 2,000 spaces
        was taken for a picture."""
        data = _with_part(builder.docx_bytes(), "word/extra.xml", b" " * 3 * MB + b"<a>" + b"<x/>" * 100_000 + b"</a>")

        with pytest.raises(DocumentTooLargeError, match=_TOO_MUCH):
            convert(data, "a.docx")

    def test_package_opened_again_from_a_copy_is_counted_for_the_copy(self):
        with markup_budget(100_000):
            _package.charge_package_markup(builder.docx_bytes())  # the document as it is fits
            first = _with_part(builder.docx_bytes(), "x.xml", b"<a>" + b"<x/>" * 2_000_000 + b"</a>")
            with pytest.raises(DocumentTooLargeError, match=_TOO_MUCH):
                _package.charge_package_markup(first)
        with markup_budget(100_000):
            copy = _with_part(builder.docx_bytes(), "x.xml", b"<a>" + b"<x/>" * 40_000 + b"</a>" + b" " * MB)
            _package.charge_package_markup(copy)
            once = markup_left()
            _package.charge_package_markup(copy)  # not charged twice
            assert markup_left() == once
            with pytest.raises(DocumentTooLargeError, match=_TOO_MUCH):  # and not free either
                _package.charge_package_markup(_with_part(copy, "x.xml", b"<a>" + b"<x/>" * 200_000 + b"</a>" + b" " * MB))

    @pytest.mark.parametrize("form", ["tag first", "letter first", "mht"])
    def test_imported_html_is_counted_where_it_is_parsed(self, form):
        """Imported content (w:altChunk) is read by the HTML reader from the bytes of its part: a chunk that starts with a
        letter is no markup to the count of the archive, and neither is the MIME message of an `afchunk.mht`."""
        from tests.test_office import _docx_with_chunks, _mht

        html = ("x" if form == "letter first" else "") + "<html><body>" + "<p>a</p>" * 100_000 + "</body></html>"
        chunk = ("afchunk.mht", "message/rfc822", _mht(html)) if form == "mht" else ("chunk1.html", "text/html", html.encode())
        data = _docx_with_chunks('<w:altChunk r:id="rIdChunk"/>', {"rIdChunk": chunk})

        with pytest.raises(DocumentTooLargeError, match=_TOO_MUCH):
            convert(data, "a.docx")

    def test_imported_html_is_charged_once(self, monkeypatch):
        """Not for the count of the archive and again where it is parsed, and not for each front part of a large page
        (`html._extract_front`): a chunk of half the budget was refused that the whole conversion reads."""
        from tests.test_office import _docx_with_chunks

        monkeypatch.undo()
        html = b"<html><body>" + b"<p>word</p>" * 260_000 + b"</body></html>"  # 520,000 tags of 1,024,000; 2.9 million characters
        data = _docx_with_chunks('<w:altChunk r:id="rIdChunk"/>', {"rIdChunk": ("chunk1.html", "text/html", html)})

        result = convert(data, "a.docx")

        assert result.exceeded and "word" in result.text

    def test_part_is_judged_on_its_head_not_its_first_piece(self):
        """A deflate stream written to give four bytes first, `<?xm`, then 64 KB of empty blocks: no declaration yet, and
        the UTF-7 it goes on to state was not seen. 12 million tags were read at a count of one."""
        rest = b'l version="1.0" encoding="UTF-7"?><a>' + b"+ADw-x/+AD4-" * 1000 + b"</a>"
        deflater = zlib.compressobj(9, zlib.DEFLATED, -zlib.MAX_WBITS)
        stream = b"\x00\x04\x00\xfb\xff<?xm" + b"\x00\x00\x00\xff\xff" * 13_108 + deflater.compress(rest) + deflater.flush()
        size, crc = 4 + len(rest), zlib.crc32(b"<?xm" + rest)
        name = b"x.xml"
        local = struct.pack("<4sHHHHHIIIHH", b"PK\x03\x04", 20, 0, 8, 0, 0, crc, len(stream), size, len(name), 0) + name + stream
        entry = struct.pack("<4sHHHHHHIIIHHHHHII", b"PK\x01\x02", 20, 20, 0, 8, 0, 0, crc, len(stream), size, len(name), 0, 0, 0, 0, 0, 0) + name
        data = local + entry + struct.pack("<4sHHHHIIH", b"PK\x05\x06", 0, 0, 1, 1, len(entry), len(local), 0)
        with zipfile.ZipFile(BytesIO(data)) as archive:
            assert archive.read("x.xml") == b"<?xm" + rest
            info = archive.getinfo("x.xml")
        assert len(next(_package._member_pieces(memoryview(data), info))) == 4

        assert _package._member_markup(memoryview(data), info) == (size, size)

    def test_small_imported_html_reads_as_it_did(self):
        from tests.test_office import _docx_with_chunks

        data = _docx_with_chunks('<w:altChunk r:id="rIdChunk"/>', {"rIdChunk": ("chunk1.html", "text/html", b"x<p>imported</p>")})

        assert "imported" in convert(data, "a.docx").text


class TestOnlyWhatIsParsedIsCounted:
    def test_chapters_after_the_character_limit_cost_nothing(self):
        """An EPUB stops reading chapters at `max_chars`: a long book is cut there, as it was, however many tags follow."""
        book = _epub_bytes()
        with zipfile.ZipFile(BytesIO(book)) as archive:
            package = archive.read("c.opf").replace(b"</manifest>", b'<item id="b" href="b.xhtml" media-type="application/xhtml+xml"/></manifest>')
            package = package.replace(b"</spine>", b'<itemref idref="b"/></spine>')
        first = b'<html xmlns="http://www.w3.org/1999/xhtml"><body><p>' + b"word " * 400 + b"</p></body></html>"
        rest = b'<html xmlns="http://www.w3.org/1999/xhtml"><body><p>more</p>' + b"<br/>" * 100_000 + b"</body></html>"
        data = _with_part(_with_part(_with_part(book, "c.opf", package), "a.xhtml", first), "b.xhtml", rest)

        result = convert(data, "a.epub", ConvertOptions(max_chars=500))

        assert result.exceeded
        assert "more" not in result.text
