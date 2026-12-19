"""The limit on what a ZIP document may decompress to (`max_uncompressed_bytes`) against archives whose central directory
does not say what their members hold."""

from io import BytesIO
import random
import struct
import tracemalloc
import zipfile
import zlib

import pytest

from opendockit import ConvertOptions, convert
from opendockit.detect import detect_format
from opendockit.exceptions import CorruptedDocumentError, DocumentTooLargeError
from opendockit.extractors import _package, zipfile_decompresses
from opendockit.extractors._package import fits_uncompressed
from opendockit.extractors.legacy import _guard_converted_zip
from tests import builder
from tests.test_converter import _epub_bytes, _odt_bytes


MB = 1 << 20
_MAIN_PARTS = [
    (builder.docx_bytes, "word/document.xml", "a.docx"),
    (builder.pptx_bytes, "ppt/slides/slide1.xml", "a.pptx"),
    (builder.xlsx_bytes, "xl/worksheets/sheet1.xml", "a.xlsx"),
    (builder.hwpx_bytes, "Contents/section0.xml", "a.hwpx"),
    (_odt_bytes, "content.xml", "a.odt"),
    (_epub_bytes, "a.xhtml", "a.epub"),
]


def _with_member(data: bytes, name: str, megabytes: int, *, method: int = zipfile.ZIP_DEFLATED, head: bytes = b"") -> bytes:
    """A copy of the archive whose member `name` is `head` and then `megabytes` MB of the letter A."""
    buffer = BytesIO()
    with zipfile.ZipFile(BytesIO(data)) as source, zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as target:
        for other in source.namelist():
            if other != name:
                target.writestr(other, source.read(other))
        info = zipfile.ZipInfo(name)
        info.compress_type = method
        with target.open(info, "w") as part:
            part.write(head)
            for _ in range(megabytes):
                part.write(b"A" * MB)
    return buffer.getvalue()


def _stating(data: bytes, name: str, size: int) -> bytes:
    """The archive with the size of member `name` in the central directory set to `size`. The local header keeps the true one:
    zipfile reads the directory only."""
    with zipfile.ZipFile(BytesIO(data)) as archive:
        directory = archive.start_dir
    raw = name.encode()
    entry = directory
    while True:
        entry = data.index(b"PK\x01\x02", entry)
        length = struct.unpack_from("<H", data, entry + 28)[0]
        if data[entry + 46:entry + 46 + length] == raw:
            break
        entry += 46
    return data[:entry + 24] + struct.pack("<I", size) + data[entry + 28:]


def _peak(action) -> int:
    tracemalloc.start()
    try:
        action()
        return tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()


def _archive(*members: tuple[str, bytes, int]) -> bytes:
    buffer = BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, content, method in members:
            archive.writestr(name, content, compress_type=method)
    return buffer.getvalue()


def _entries_over(stream: bytes, lengths: list[int], *, directory_at: int = 0) -> bytes:
    """An archive written by hand: one deflated member `x.xml` that states 10 bytes, and an entry of the directory for each
    of `lengths`, the compressed size it states. `directory_at` is added to where the end record says the directory starts."""
    name = b"x.xml"
    local = struct.pack("<4sHHHHHIIIHH", b"PK\x03\x04", 20, 0, 8, 0, 0, 0, len(stream), 10, len(name), 0) + name + stream
    directory = b"".join(
        struct.pack("<4sHHHHHHIIIHHHHHII", b"PK\x01\x02", 20, 20, 0, 8, 0, 0, 0, length, 10, len(name), 0, 0, 0, 0, 0, 0) + name
        for length in lengths)
    end = struct.pack("<4sHHHHIIH", b"PK\x05\x06", 0, 0, len(lengths), len(lengths), len(directory), len(local) + directory_at, 0)
    return local + directory + end


def test_a_full_last_chunk_finishes_the_member(monkeypatch):
    """A reader needs no further input after it has produced the last full chunk of a picture."""
    payload = b"Z" * _package._CHECK_CHUNK
    archive = BytesIO()
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as target:
        target.writestr("BinData/image.bmp", payload)
        info = target.getinfo("BinData/image.bmp")
    original = zlib.decompressobj

    class Reader:
        def __init__(self, window):
            self.stream = original(window)

        def decompress(self, data, size):
            assert not self.stream.eof
            return self.stream.decompress(data, size)

        def __getattr__(self, name):
            return getattr(self.stream, name)

    monkeypatch.setattr(zlib, "decompressobj", Reader)
    assert b"".join(_package._member_pieces(archive.getbuffer(), info)) == payload


class TestSizesTheDirectoryUnderstates:
    """zipfile cuts a member to the size the central directory states after it has decompressed all the member holds. A
    document of 2 MB that stated 100 bytes for a part of 1.9 GB passed the check on the directory and took 1.9 GB in
    `archive.read`, in python-docx, python-pptx and openpyxl as in our own readers."""

    @pytest.mark.parametrize(("build", "member", "filename"), _MAIN_PARTS)
    def test_document_is_refused_before_a_reader_opens_it(self, build, member, filename):
        data = _stating(_with_member(build(), member, 24), member, 100)
        outcome = []

        def run():
            with pytest.raises(DocumentTooLargeError) as raised:
                convert(data, filename, ConvertOptions(max_uncompressed_bytes=8 * MB))
            outcome.append(str(raised.value))

        peak = _peak(run)

        assert outcome == ["The document becomes too large when decompressed."]
        assert peak < 6 * MB  # the part is 24 MB: counted in pieces, never held

    def test_size_the_directory_states_is_still_refused_first(self):
        data = _with_member(builder.docx_bytes(), "word/document.xml", 3)

        assert fits_uncompressed(data, 2 * MB) is False

    def test_limit_is_on_what_the_members_really_give_together(self):
        first, second = b"<a>" + b"x" * (2 * MB), b"<b>" + b"y" * (3 * MB)
        data = _archive(("one.xml", first, zipfile.ZIP_DEFLATED), ("two.xml", second, zipfile.ZIP_DEFLATED),
                        ("three.bin", b"z" * 1000, zipfile.ZIP_STORED))
        understated = _stating(_stating(data, "one.xml", 10), "two.xml", 10)
        total = len(first) + len(second) + 1000

        assert fits_uncompressed(understated, total) is True
        assert fits_uncompressed(understated, total - 1) is False

    def test_small_document_is_not_decompressed_to_be_checked(self, monkeypatch):
        """Deflate gives 1,032 bytes for one at most: the members of an ordinary document cannot pass the limit whatever
        the directory says, and the check costs what it did."""
        monkeypatch.setattr(_package, "_inflated_size", lambda *_: pytest.fail("a member was decompressed"))

        for build, _, filename in _MAIN_PARTS:
            assert convert(build(), filename).text

    def test_larger_honest_document_still_converts(self):
        picture = bytes(range(256)) * 4096  # 1 MB that deflate shrinks to a few KB: its bound alone passes a limit of 8 MB
        data = _with_member(builder.docx_bytes(), "word/media/extra.bin", 0, head=picture)

        result = convert(data, "a.docx", ConvertOptions(max_uncompressed_bytes=8 * MB))

        assert result.text == convert(builder.docx_bytes(), "a.docx").text

    def test_only_the_members_that_matter_are_decompressed(self, monkeypatch):
        """Largest first, and no further than it takes for the bounds of the others to fit."""
        data = _archive(("big.bin", random.Random(0).randbytes(MB), zipfile.ZIP_DEFLATED), ("small.xml", b"B" * 1000, zipfile.ZIP_DEFLATED))
        read = []
        counted = _package._inflated_size
        monkeypatch.setattr(_package, "_inflated_size", lambda view, info, most: read.append(info.filename) or counted(view, info, most))

        assert fits_uncompressed(data, 6 * MB) is True
        assert read == ["big.bin"]

    def test_stream_that_breaks_counts_for_what_it_gave(self):
        """12 MB, then a block of a type deflate does not have: zipfile gives up there too, after it has decompressed them."""
        deflater = zlib.compressobj(9, zlib.DEFLATED, -zlib.MAX_WBITS)
        stream = deflater.compress(b"A" * (12 * MB)) + deflater.flush(zlib.Z_SYNC_FLUSH) + b"\x06" + bytes(16)
        data = _entries_over(stream, [len(stream)])
        with pytest.raises(zlib.error), zipfile.ZipFile(BytesIO(data)) as archive:
            archive.read("x.xml")
        with zipfile.ZipFile(BytesIO(data)) as archive:
            info = archive.getinfo("x.xml")

        counted = _package._inflated_size(memoryview(data), info, 64 * MB)

        assert 11 * MB <= counted <= 12 * MB  # all but the piece it broke in
        assert fits_uncompressed(data, 8 * MB) is False
        assert fits_uncompressed(data, 12 * MB) is True

    def test_member_without_a_local_header_gives_nothing(self):
        data = bytearray(_with_member(builder.docx_bytes(), "word/media/extra.bin", 4))
        with zipfile.ZipFile(BytesIO(bytes(data))) as archive:
            offset = archive.getinfo("word/media/extra.bin").header_offset
        data[offset:offset + 4] = b"XXXX"

        assert fits_uncompressed(_stating(bytes(data), "word/media/extra.bin", 10), 2 * MB) is True

    def test_password_protected_member_is_not_read(self):
        data = bytearray(_stating(_with_member(builder.docx_bytes(), "word/media/extra.bin", 24), "word/media/extra.bin", 100))
        entry = data.index(b"PK\x01\x02", data.rindex(b"word/media/extra.bin") - 46)
        data[entry + 8] |= 1

        assert fits_uncompressed(bytes(data), 8 * MB) is True  # zipfile refuses it before a byte is decompressed

    def test_file_libreoffice_writes_is_checked_the_same_way(self):
        data = _stating(_with_member(builder.docx_bytes(), "word/document.xml", 24), "word/document.xml", 100)

        with pytest.raises(DocumentTooLargeError):
            _guard_converted_zip(data, ConvertOptions(max_uncompressed_bytes=8 * MB))


class TestOtherCompressionMethods:
    """zipfile gives the bzip2, LZMA and Zstandard decompressors no limit on what comes out, in `read(n)` either: a part of
    1.6 KB that detection reads took 3 GB. The document formats use stored and deflated members only."""

    _METHODS = [zipfile.ZIP_BZIP2, zipfile.ZIP_LZMA, *([93] if zipfile_decompresses(93) else [])]  # Zstandard: Python 3.14

    @pytest.mark.parametrize("method", _METHODS)
    @pytest.mark.parametrize(("build", "member", "filename"), _MAIN_PARTS)
    def test_document_with_such_a_member_is_refused_unread(self, build, member, filename, method):
        data = _stating(_with_member(build(), member, 24, method=method), member, 100)
        outcome = []

        def run():
            with pytest.raises(CorruptedDocumentError) as raised:
                convert(data, filename)
            outcome.append(str(raised.value))

        peak = _peak(run)

        assert outcome == ["The document's archive structure is corrupted."]
        assert peak < 6 * MB

    @pytest.mark.parametrize("method", _METHODS)
    @pytest.mark.parametrize("member", ["mimetype", "_rels/.rels"])
    def test_detection_does_not_decompress_one(self, member, method):
        data = _stating(_with_member(builder.docx_bytes(), member, 24, method=method), member, 40)

        peak = _peak(lambda: detect_format(data, "a.docx"))

        assert peak < 6 * MB

    def test_methods_are_asked_of_zipfile(self):
        """Not a list of ours: a method a later Python learns to read is refused, not taken for one zipfile refuses."""
        assert [zipfile_decompresses(method) for method in (0, 8, 12, 14, 9, 99)] == [True, True, True, True, False, False]

    def test_method_zipfile_does_not_know_is_no_reason_to_refuse(self):
        """Refused by zipfile before it reads: the readers skip that member, as they did."""
        data = bytearray(_archive(("a.xml", b"<a/>", zipfile.ZIP_DEFLATED)))
        entry = data.index(b"PK\x01\x02")
        data[entry + 10:entry + 12] = struct.pack("<H", 99)

        assert fits_uncompressed(bytes(data), MB) is True


class TestMembersOverEachOther:
    """Entries of the directory that point at the same bytes: what one gives is counted for each, and decompressed once."""

    @staticmethod
    def _entries_over_one_stream(count: int, megabytes: int, *, lengths_differ: bool = False) -> bytes:
        stream = zlib.compress(b"A" * (megabytes * MB), 9)[2:-4]
        return _entries_over(stream, [len(stream) - (index if lengths_differ else 0) for index in range(count)])

    def test_same_stream_is_decompressed_once_and_counted_each_time(self, monkeypatch):
        data = self._entries_over_one_stream(50, 1)
        calls = []
        counted = _package._inflated_size
        monkeypatch.setattr(_package, "_inflated_size", lambda view, info, most: calls.append(1) or counted(view, info, most))

        assert fits_uncompressed(data, 50 * MB) is True
        assert len(calls) == 1
        assert fits_uncompressed(data, 50 * MB - 1) is False

    def test_entries_that_overlap_are_a_corrupted_archive(self):
        """Each with another length, so each is another stream to read: stopped once more has been read than two files hold."""
        data = self._entries_over_one_stream(500, 1, lengths_differ=True)

        with pytest.raises(zipfile.BadZipFile):
            fits_uncompressed(data, 100 * MB)
        with pytest.raises(CorruptedDocumentError):
            _guard_converted_zip(data, ConvertOptions(max_uncompressed_bytes=100 * MB))


class TestMembersZipfileCannotReach:
    def test_member_before_the_start_of_the_file_is_not_counted(self):
        """An end record that says the directory starts later than it does moves the members back, here to 100 bytes before
        the file. zipfile cannot seek there. Counted from the end of the file, as a negative index reads, the count of such
        a member never ended: `convert` did not return."""
        stream = zlib.compress(b"A" * MB, 9)[2:-4]
        data = _entries_over(stream, [len(stream)], directory_at=100)
        with zipfile.ZipFile(BytesIO(data)) as archive:
            assert archive.getinfo("x.xml").header_offset == -100
            with pytest.raises(ValueError):
                archive.read("x.xml")

        assert fits_uncompressed(data, 200_000) is True

    def test_compressed_bytes_that_end_early_end_the_count(self):
        stream = zlib.compress(b"A" * MB, 9)[2:-4]
        data = _entries_over(stream[:len(stream) // 2], [len(stream) + 5000])

        assert fits_uncompressed(data, 200_000) is False  # half of the megabyte came out
        assert fits_uncompressed(data, MB) is True


class TestBytesAfterTheEndOfTheStream:
    """The compressed size of a member can cover bytes after its DEFLATE stream: a public HWPX file keeps the CRC-32 and the size of
    each picture there, as gzip does. Once the stream had ended, zlib handed those bytes back each time they were fed to it, and the
    loop fed them again for ever: `convert` did not return, and its memory grew. Python 3.13.18 and 3.14.11 no longer hand them
    back; 3.12.16 and 3.14.7 do."""

    @pytest.fixture(autouse=True)
    def _no_read_past_the_end(self, monkeypatch):
        """The loop gave nothing while it ran, so a test could not have stopped it: feeding a stream that has ended fails instead."""
        original = zlib.decompressobj

        class Reader:
            def __init__(self, *args):
                self.stream = original(*args)

            def decompress(self, *args):
                assert not self.stream.eof, "a stream that has ended was fed again"
                return self.stream.decompress(*args)

            def __getattr__(self, name):
                return getattr(self.stream, name)

        monkeypatch.setattr(zlib, "decompressobj", Reader)

    @staticmethod
    def _trailer(payload: bytes) -> bytes:
        return struct.pack("<II", zlib.crc32(payload), len(payload))

    @pytest.mark.parametrize("size", [MB - 1, MB, MB + 1, 2 * MB, 3 * MB + 5])
    def test_member_is_counted_to_the_end_of_its_stream(self, size):
        payload = b"A" * size
        stream = zlib.compress(payload, 9)[2:-4] + self._trailer(payload)
        data = _entries_over(stream, [len(stream)])

        assert fits_uncompressed(data, size) is True
        assert fits_uncompressed(data, size - 1) is False

    def test_document_with_such_a_picture_is_converted(self):
        payload = random.Random(1).randbytes(600_000) + b"A" * (2 * MB)  # past the size under which nothing is decompressed
        member = zlib.compress(payload, 9)[2:-4] + self._trailer(payload)
        buffer = BytesIO()
        with zipfile.ZipFile(BytesIO(builder.hwpx_bytes("<hp:p><hp:run><hp:t>본문</hp:t></hp:run></hp:p>"))) as source, \
                zipfile.ZipFile(buffer, "w") as target:
            for name in source.namelist():
                target.writestr(name, source.read(name))
            target.writestr("BinData/image1.bmp", member)
            # Written as it is, then named a deflated member in the directory and in its local header: zipfile refuses a member
            # whose two headers name different methods (from Python 3.14.11 on)
            picture = target.getinfo("BinData/image1.bmp")
            picture.compress_type, picture.file_size, picture.CRC = zipfile.ZIP_DEFLATED, len(payload), zlib.crc32(payload)
        written = bytearray(buffer.getvalue())
        struct.pack_into("<H", written, picture.header_offset + 8, zipfile.ZIP_DEFLATED)
        struct.pack_into("<III", written, picture.header_offset + 14, zlib.crc32(payload), len(member), len(payload))
        data = bytes(written)
        with zipfile.ZipFile(BytesIO(data)) as archive:
            assert archive.read("BinData/image1.bmp") == payload

        assert convert(data, "a.hwpx").text == "본문"
