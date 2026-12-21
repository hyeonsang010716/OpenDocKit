"""The LangChain loader / parser and the LlamaIndex reader (`opendockit.integrations`)."""

from io import BytesIO
from pathlib import Path
import sys

import openpyxl
import pytest

from opendockit import ConvertOptions, CorruptedDocumentError, DocumentTooLargeError, convert_file
from opendockit.integrations._documents import needs_decoding, text_options
from tests import builder
from tests.test_converter import WritingPipe


try:   # the adapters raise ImportError with the install command; `importorskip` skips only on ModuleNotFoundError
    from opendockit.integrations import langchain, llama_index
except ImportError:
    pytest.skip("needs the langchain and llamaindex extras", allow_module_level=True)


def _scanned_pdf() -> bytes:
    """One page that is a picture from edge to edge, with no text layer."""
    from io import BytesIO

    from reportlab.lib.pagesizes import A4
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfgen import canvas

    buffer = BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=A4)
    width, height = A4
    pdf.drawImage(ImageReader(BytesIO(builder.png_bytes(600, 800, seed=21))), 0, 0, width=width, height=height)
    pdf.save()
    return buffer.getvalue()


@pytest.fixture
def files(tmp_path: Path) -> dict[str, Path]:
    """One document per kind of section: sheets, slides, pages, and a document without units."""
    documents = {"book.xlsx": builder.xlsx_bytes(), "deck.pptx": builder.pptx_bytes(), "paper.pdf": builder.pdf_bytes(pages=2),
                 "report.docx": builder.docx_bytes(), "notice.hwpx": builder.hwpx_bytes()}
    for name, data in documents.items():
        (tmp_path / name).write_bytes(data)
    return {name: tmp_path / name for name in documents}


class TestPicturesAreNotDecodedForText:
    """The adapters hand on text: the pictures were decoded and thrown away. The text is the same without."""

    @pytest.mark.parametrize(("name", "decoded"), [
        ("a.hwpx", False), ("A.DOCX", False), ("a.pptx", False), ("a.md", False),
        ("a.pdf", True), ("a.png", True), ("a", True), (None, True), ("a.unknown", True),
    ])
    def test_decoding_is_told_by_the_name(self, name, decoded):
        assert needs_decoding(name) is decoded

    def test_the_text_is_the_same(self, tmp_path):
        for name, data in (("a.docx", builder.docx_with_images()), ("a.pdf", builder.pdf_with_images())):
            (tmp_path / name).write_bytes(data)
            document = langchain.OpenDocKitLoader(tmp_path / name).load()[0]

            assert document.page_content == convert_file(tmp_path / name).text and "[Image]" in document.page_content


class TestLangChainLoader:
    def test_one_document_per_file_by_default(self, files):
        """Two files, default mode: one Document each, holding the full Markdown, with the path as `source` and the format."""
        documents = langchain.OpenDocKitLoader([files["report.docx"], files["book.xlsx"]]).load()

        assert [document.metadata["format"] for document in documents] == ["docx", "xlsx"]
        assert [document.metadata["source"] for document in documents] == [str(files["report.docx"]), str(files["book.xlsx"])]
        assert documents[0].page_content.startswith("# 1장 개요")
        assert "## Sheet: " in documents[1].page_content
        assert "section_index" not in documents[0].metadata

    def test_sections_mode_gives_a_document_per_sheet_slide_and_page(self, files):
        """A workbook, a deck and a PDF in `sections` mode. Each piece says which unit it is in its metadata (for a citation such
        as "page 2"), and a sheet or slide also starts with the heading the full text gives it, so that it reads alone."""
        sheets = langchain.OpenDocKitLoader(files["book.xlsx"], mode="sections").load()
        slides = langchain.OpenDocKitLoader(str(files["deck.pptx"]), mode="sections").load()
        pages = langchain.OpenDocKitLoader(files["paper.pdf"], mode="sections").load()

        assert [(d.metadata["section_kind"], d.metadata["section_index"]) for d in sheets][:1] == [("sheet", 1)]
        assert all(d.page_content.startswith(f"## Sheet: {d.metadata['section_title']}") for d in sheets)
        assert [d.metadata["section_index"] for d in slides] == list(range(1, len(slides) + 1)) and len(slides) > 1
        assert all(d.page_content.startswith(f"## Slide {d.metadata['section_index']}") for d in slides)
        assert [(d.metadata["section_kind"], d.metadata["section_index"]) for d in pages] == [("page", 1), ("page", 2)]
        assert not any("<!-- Page" in d.page_content for d in pages)   # the page number is metadata, not text
        assert pages[0].metadata["page_count"] == "2"

    def test_a_long_document_is_read_whole_without_options(self, tmp_path):
        """The limit of `ConvertOptions` (500,000) is for a service that refuses a longer document: a loader cut the book
        there and indexed the rest away."""
        book = tmp_path / "book.txt"
        book.write_text("word " * 120_000 + "END", encoding="utf-8")

        document = langchain.OpenDocKitLoader(book).load()[0]

        assert document.page_content.endswith("END") and "exceeded" not in document.metadata
        assert langchain.OpenDocKitParser().parse(langchain.Blob.from_path(book))[0].page_content == document.page_content

    def test_a_document_cut_by_max_chars_is_logged(self, files, caplog):
        with caplog.at_level("WARNING", logger="opendockit.integrations"):
            langchain.OpenDocKitLoader(files["report.docx"], options=ConvertOptions(max_chars=40)).load()

        assert [record.getMessage() for record in caplog.records] == [
            f"{files['report.docx']} is longer than max_chars (40) and was cut: the rest is missing."]

    def test_document_without_units_is_one_piece_in_either_mode(self, files):
        for name in ("report.docx", "notice.hwpx"):
            whole = langchain.OpenDocKitLoader(files[name]).load()
            split = langchain.OpenDocKitLoader(files[name], mode="sections").load()
            assert len(whole) == len(split) == 1 and whole[0].page_content == split[0].page_content

    def test_metadata_values_are_plain_scalars(self, files):
        """Vector stores reject lists and nested values in metadata. Warnings are one string (a line per warning) and are there
        only when there are any; `exceeded` only when the limit stopped the conversion."""
        limited = langchain.OpenDocKitLoader(files["paper.pdf"], options=ConvertOptions(max_chars=40)).load()[0]
        plain = langchain.OpenDocKitLoader(files["report.docx"]).load()[0]

        assert limited.metadata["exceeded"] is True and len(limited.page_content) <= 40
        assert "exceeded 40 characters" in limited.metadata["warnings"]
        assert "exceeded" not in plain.metadata and "warnings" not in plain.metadata
        for document in (limited, plain):
            assert all(isinstance(value, (str, int, bool)) for value in document.metadata.values())

    @pytest.mark.parametrize("mode", ["single", "sections"])
    def test_file_without_any_text_gives_no_document_and_a_logged_warning(self, tmp_path, caplog, mode):
        """A scanned PDF: every page is a picture. Read page by page there is no piece; read whole there would be a Document
        holding nothing but `<!-- Page 1 -->`, which is not content either. A file missing from an index without a word is
        the failure nobody notices, and the converter's warning has no Document to travel on — it is logged, with the path."""
        scan = tmp_path / "scan.pdf"
        scan.write_bytes(_scanned_pdf())

        with caplog.at_level("WARNING", logger="opendockit.integrations"):
            assert langchain.OpenDocKitLoader(scan, mode=mode).load() == []
        messages = [record.getMessage() for record in caplog.records]
        assert len(messages) == 1 and str(scan) in messages[0] and "image description (OCR)" in messages[0]

    @pytest.mark.parametrize("mode", ["single", "sections"])
    def test_pictures_without_a_description_give_no_document(self, tmp_path, caplog, mode):
        """A picture file, or a multi-page TIFF, read without a describer is nothing but `[Image]` placeholders: a Document of
        them is no more content than one of page markers. A placeholder with alt text says something and is kept, and so is a
        page with text around its picture."""
        from io import BytesIO

        from PIL import Image

        frames = [Image.new("RGB", (60, 40), color) for color in ("red", "green")]
        buffer = BytesIO()
        frames[0].save(buffer, "TIFF", save_all=True, append_images=frames[1:])
        (tmp_path / "pic.png").write_bytes(builder.png_bytes())
        (tmp_path / "scan.tiff").write_bytes(buffer.getvalue())
        (tmp_path / "pics.pdf").write_bytes(builder.pdf_with_images())
        (tmp_path / "alt.docx").write_bytes(builder.docx_with_images())

        with caplog.at_level("WARNING", logger="opendockit.integrations"):
            for name in ("pic.png", "scan.tiff"):
                assert langchain.OpenDocKitLoader(tmp_path / name, mode=mode).load() == []
        messages = [record.getMessage() for record in caplog.records]
        assert len(messages) == 2 and all("The file holds only pictures" in message for message in messages)
        assert "[Image]" in langchain.OpenDocKitLoader(tmp_path / "pics.pdf", mode=mode).load()[0].page_content
        assert "[Image: " in langchain.OpenDocKitLoader(tmp_path / "alt.docx", mode=mode).load()[0].page_content

    @pytest.mark.parametrize("mode", ["single", "sections"])
    def test_sheet_of_pictures_gives_no_document(self, tmp_path, caplog, mode):
        """On a sheet with two or more pictures each is preceded by its cell, `(cell C2)`, which says no more than the
        `[Image]` after it: a sheet of pictures only was handed on as `## Sheet: …` + those lines."""
        import re

        from tests.test_spreadsheet import _picture, _xlsx_with_drawing

        media = {"image1.png": builder.png_bytes(seed=3), "image2.png": builder.png_bytes(seed=4)}
        data = builder.zip_with(_xlsx_with_drawing(_picture(1, "rId1") + _picture(4, "rId2"), media),
                                edit={"xl/worksheets/sheet1.xml": lambda xml: re.sub("<sheetData>.*</sheetData>", "<sheetData/>", xml)})
        (tmp_path / "photos.xlsx").write_bytes(data)
        assert "(cell D2)" in convert_file(tmp_path / "photos.xlsx").text

        with caplog.at_level("WARNING", logger="opendockit.integrations"):
            assert langchain.OpenDocKitLoader(tmp_path / "photos.xlsx", mode=mode).load() == []
        assert "The file holds only pictures" in caplog.records[-1].getMessage()

    @pytest.mark.parametrize(("text", "says_something"), [
        ("(cell C2)\n\n[Image]\n\n(cell C5)\n\n[Image]", False),
        ("[Chart]\n\n[Video]\n\n[OLE object]\n\n<!-- Page 2 -->", False),
        ("(cell C2: 제품A)\n\n[Image]", True),
        ("[Chart] 매출\n\n[Image]", True),
        ("[Image: 조직도]", True),
    ])
    def test_what_says_nothing_on_its_own(self, text, says_something):
        """A placeholder for content that was not read, a picture's bare cell and a page marker say nothing; a cell with the
        text of its row, a chart with its title and a picture with alt text do."""
        from opendockit.integrations._documents import _says_something

        assert _says_something(text) is says_something

    def test_slide_that_is_only_a_title_is_kept(self, tmp_path):
        """A deck of divider slides: titles and nothing else. The title lives in the slide's heading, not in its text, so the
        slides used to vanish in `sections` mode (and the log said no text was extracted). A titled slide is a piece; a slide
        with neither title nor text is not."""
        from io import BytesIO

        from pptx import Presentation

        deck = Presentation()
        for title in ("Agenda", None, "Results"):
            slide = deck.slides.add_slide(deck.slide_layouts[5])
            if title:
                slide.shapes.title.text = title
        buffer = BytesIO()
        deck.save(buffer)
        (tmp_path / "dividers.pptx").write_bytes(buffer.getvalue())

        documents = langchain.OpenDocKitLoader(tmp_path / "dividers.pptx", mode="sections").load()

        assert [document.page_content for document in documents] == ["## Slide 1: Agenda", "## Slide 3: Results"]
        assert [document.metadata["section_index"] for document in documents] == [1, 3]

    def test_sections_past_the_character_limit_give_no_piece(self, tmp_path):
        """Past the cut a slide keeps its title and loses its body, which made it a title-only slide: a 20-slide deck cut in
        the heading of slide 17 gave title pieces for slides 17-20 that the text never reaches. A slide that is only a title
        inside the text (slide 1) is still a piece, a slide cut in its body is the part the text has, and a slide cut in its
        heading is no piece."""
        from io import BytesIO

        from pptx import Presentation

        deck = Presentation()
        for number in range(1, 21):
            slide = deck.slides.add_slide(deck.slide_layouts[5 if number == 1 else 1])
            slide.shapes.title.text = f"Title {number}"
            if number > 1:
                slide.placeholders[1].text = "word " * 10
        buffer = BytesIO()
        deck.save(buffer)
        (tmp_path / "deck.pptx").write_bytes(buffer.getvalue())

        def cut(limit: int) -> tuple[list, str]:
            options = ConvertOptions(max_chars=limit)
            whole = langchain.OpenDocKitLoader(tmp_path / "deck.pptx", options=options).load()[0]
            assert whole.metadata["exceeded"]
            return langchain.OpenDocKitLoader(tmp_path / "deck.pptx", mode="sections", options=options).load(), whole.page_content

        documents, text = cut(1200)

        assert "Title 18" not in text
        assert documents[0].page_content == "## Slide 1: Title 1"
        assert [document.metadata["section_index"] for document in documents] == list(range(1, 18))
        assert text.endswith(documents[-1].page_content) and documents[-1].page_content.endswith("word word")
        assert all(document.page_content in text for document in documents)

        documents, text = cut(text.index("## Slide 17") + len("## Sli"))

        assert [document.metadata["section_index"] for document in documents] == list(range(1, 17))

    def test_lazy_load_converts_a_file_only_when_it_is_reached(self, files, tmp_path):
        """The second path does not exist: the first Document still comes out, and the error is raised when the second is asked for."""
        loader = langchain.OpenDocKitLoader([files["report.docx"], tmp_path / "missing.docx"])
        iterator = loader.lazy_load()

        assert next(iterator).metadata["format"] == "docx"
        with pytest.raises(FileNotFoundError):
            next(iterator)

    def test_file_that_cannot_be_converted_raises_the_conversion_error(self, tmp_path):
        broken = tmp_path / "broken.docx"
        broken.write_bytes(b"PK\x03\x04 not a real package")
        with pytest.raises(CorruptedDocumentError):
            langchain.OpenDocKitLoader(broken).load()

    def test_unknown_mode_is_rejected_when_the_loader_is_made(self, files):
        with pytest.raises(ValueError, match="'single', 'sections' or 'chunks'"):
            langchain.OpenDocKitLoader(files["report.docx"], mode="pages")

    def test_blob_parser_reads_bytes_and_keeps_the_blob_metadata(self, files):
        """A `Blob` built from bytes with a path hint and its own metadata: the format comes from the content, the blob's
        metadata stays, and the parser's is added to it."""
        from langchain_core.document_loaders import Blob

        blob = Blob.from_data(files["deck.pptx"].read_bytes(), path="uploads/quarterly.bin", metadata={"tenant": "acme"})
        documents = langchain.OpenDocKitParser(mode="sections").parse(blob)

        assert len(documents) > 1
        assert documents[0].metadata["tenant"] == "acme" and documents[0].metadata["format"] == "pptx"
        assert documents[0].metadata["source"] == "uploads/quarterly.bin"

    @pytest.mark.skipif(sys.platform == "win32", reason="named pipes are POSIX")
    def test_loader_reads_a_pipe_only_up_to_the_size_limit(self, tmp_path):
        """The loader goes through `convert_file`, which reads a file without a reported size (a pipe) only up to
        `max_file_bytes` instead of to its end."""
        pipe = WritingPipe(tmp_path / "upload.txt", total=64 * 1024 * 1024)

        with pytest.raises(DocumentTooLargeError):
            langchain.OpenDocKitLoader(pipe.path, options=ConvertOptions(max_file_bytes=1024)).load()

        assert pipe.finish() < 8 * 1024 * 1024

    @pytest.mark.skipif(sys.platform == "win32", reason="named pipes are POSIX")
    def test_parser_reads_a_blob_only_up_to_the_size_limit(self, tmp_path):
        """A blob backed by a file was read whole (`as_bytes`) before the size limit refused it."""
        from langchain_core.document_loaders import Blob

        pipe = WritingPipe(tmp_path / "upload.txt", total=64 * 1024 * 1024)

        with pytest.raises(DocumentTooLargeError):
            langchain.OpenDocKitParser(options=ConvertOptions(max_file_bytes=1024)).parse(Blob.from_path(pipe.path))

        assert pipe.finish() < 8 * 1024 * 1024

    def test_parser_reads_a_blob_of_text(self):
        """A blob holding text (not bytes) is still read: only blobs backed by a file are streamed."""
        from langchain_core.document_loaders import Blob

        documents = langchain.OpenDocKitParser().parse(Blob.from_data("plain note", path="note.txt"))

        assert [document.page_content for document in documents] == ["plain note"]


class TestChunksMode:
    """`mode="chunks"`: the pieces of `ConversionResult.chunks` as Documents, the same from every adapter."""

    def test_the_documents_are_the_chunks_of_the_file(self, files):
        for name in ("report.docx", "book.xlsx", "deck.pptx", "paper.pdf", "notice.hwpx"):
            chunks = convert_file(files[name]).chunks(80)
            documents = langchain.OpenDocKitLoader(files[name], mode="chunks", max_length=80).load()

            assert [document.page_content for document in documents] == [chunk.text for chunk in chunks]
            assert [(document.metadata["start"], document.metadata["end"]) for document in documents] == [(c.start, c.end) for c in chunks]
            assert [document.metadata.get("headings", "") for document in documents] == [" > ".join(chunk.path) for chunk in chunks]
            assert all(isinstance(value, (str, int, bool)) for document in documents for value in document.metadata.values())

    def test_the_page_slide_or_sheet_is_named_as_in_sections_mode(self, files):
        keys = ("section_kind", "section_index", "section_title", "format", "source")
        for name in ("book.xlsx", "deck.pptx", "paper.pdf", "report.docx"):
            def units(mode: str) -> set:
                return {tuple(document.metadata.get(key) for key in keys) for document in langchain.OpenDocKitLoader(files[name], mode=mode).load()}

            assert units("chunks") and units("chunks") <= units("sections")

    def test_the_parser_and_the_reader_give_the_same(self, files):
        options = {"mode": "chunks", "max_length": 60, "length": lambda text: len(text) / 2}
        expected = langchain.OpenDocKitLoader(files["report.docx"], **options).load()
        blob = langchain.Blob.from_path(files["report.docx"])
        parsed = langchain.OpenDocKitParser(**options).parse(blob)
        read = llama_index.OpenDocKitReader(**options).load_data(files["report.docx"])

        assert len(expected) > 1 and max(len(document.page_content) for document in expected) > 60
        assert [(d.page_content, d.metadata) for d in parsed] == [(d.page_content, d.metadata) for d in expected]
        assert [(d.text, d.metadata) for d in read] == [(d.page_content, d.metadata) for d in expected]

    def test_what_is_in_the_text_is_not_put_before_it_again(self, files):
        from llama_index.core.schema import MetadataMode

        for document in llama_index.OpenDocKitReader(mode="chunks").load_data(files["report.docx"]):
            for mode in (MetadataMode.EMBED, MetadataMode.LLM):
                assert not any(f"{key}:" in document.get_content(mode) for key in ("headings", "start", "end"))

    def test_a_file_without_text_gives_none_and_is_logged(self, tmp_path, caplog):
        (tmp_path / "empty.txt").write_text(" \n")

        with caplog.at_level("WARNING", logger="opendockit.integrations"):
            assert langchain.OpenDocKitLoader(tmp_path / "empty.txt", mode="chunks").load() == []
        assert "gave no text" in caplog.text

    @pytest.mark.parametrize("make", [lambda **options: langchain.OpenDocKitLoader("a.pdf", **options), langchain.OpenDocKitParser,
                                      llama_index.OpenDocKitReader])
    def test_what_cannot_work_is_refused_when_it_is_made(self, make):
        with pytest.raises(ValueError, match="for mode='chunks'"):
            make(mode="sections", max_length=500)
        with pytest.raises(ValueError, match="for mode='chunks'"):
            make(length=len)
        with pytest.raises(ValueError, match="at least 1"):
            make(mode="chunks", max_length=0)


class TestChunksOfPictures:
    """A sheet that holds only a picture says nothing: `chunks` gave a Document of its name and `[Image]`."""

    @staticmethod
    def _book(tmp_path: Path, *, words: bool) -> Path:
        book = openpyxl.load_workbook(BytesIO(builder.xlsx_with_image()))
        for row in book.worksheets[0]["A1:Z60"]:
            for cell in row:
                cell.value = None
        if words:
            book.create_sheet("Words")["A1"] = "words"
        path = tmp_path / "book.xlsx"
        book.save(path)
        return path

    @pytest.mark.parametrize("mode", ["single", "sections", "chunks"])
    def test_alone_it_gives_no_document_and_a_logged_warning(self, tmp_path, mode, caplog):
        langchain = pytest.importorskip("opendockit.integrations.langchain")
        with caplog.at_level("WARNING", logger="opendockit.integrations"):
            assert langchain.OpenDocKitLoader(self._book(tmp_path, words=False), mode=mode).load() == []
        assert "gave no text and was left out" in caplog.text

    @pytest.mark.parametrize("mode", ["sections", "chunks"])
    def test_beside_another_it_is_left_out(self, tmp_path, mode):
        langchain = pytest.importorskip("opendockit.integrations.langchain")
        documents = langchain.OpenDocKitLoader(self._book(tmp_path, words=True), mode=mode).load()

        assert [document.metadata["section_title"] for document in documents] == ["Words"]


class TestLlamaIndexReader:
    def test_load_data_gives_documents_with_the_same_pieces_as_the_loader(self, files):
        """Same cut and same metadata as the LangChain loader, so an index built with either cites the same units."""
        reader = llama_index.OpenDocKitReader(mode="sections")
        documents = reader.load_data(files["book.xlsx"])
        expected = langchain.OpenDocKitLoader(files["book.xlsx"], mode="sections").load()

        assert [document.text for document in documents] == [document.page_content for document in expected]
        assert [document.metadata for document in documents] == [document.metadata for document in expected]

    def test_extra_info_is_merged_into_the_metadata(self, files):
        document = llama_index.OpenDocKitReader().load_data(files["report.docx"], extra_info={"file_name": "report.docx", "team": "ops"})[0]

        assert document.metadata["team"] == "ops" and document.metadata["format"] == "docx"

    def test_works_as_a_file_extractor_of_simple_directory_reader(self, files, tmp_path):
        """The way LlamaIndex users plug a reader in: by extension. A Hangul file and a workbook in one folder."""
        from llama_index.core import SimpleDirectoryReader

        reader = llama_index.OpenDocKitReader(mode="sections")
        documents = SimpleDirectoryReader(input_files=[str(files["notice.hwpx"]), str(files["book.xlsx"])],
                                          file_extractor={".hwpx": reader, ".xlsx": reader}).load_data()

        formats = {document.metadata["format"] for document in documents}
        assert formats == {"hwpx", "xlsx"}
        assert all(document.metadata["file_name"] in ("notice.hwpx", "book.xlsx") for document in documents)

    def test_warnings_and_the_path_are_kept_out_of_the_text_that_is_embedded(self, tmp_path):
        """The warnings are one line per warning, and LlamaIndex puts every metadata value in front of each node it embeds and
        sends to the LLM: a workbook with 80 hidden sheets had 5,269 characters of warnings, and `SentenceSplitter` refused
        it ('Metadata length (1132) is longer than chunk size (1024)'). They stay in the metadata, for filtering."""
        from io import BytesIO

        from llama_index.core import SimpleDirectoryReader
        from llama_index.core.node_parser import SentenceSplitter
        from llama_index.core.schema import MetadataMode
        import openpyxl

        book = openpyxl.Workbook()
        book.active.append(["region", "sales"])
        for index in range(80):
            book.create_sheet(f"Hidden breakdown {index}").sheet_state = "hidden"
        buffer = BytesIO()
        book.save(buffer)
        (tmp_path / "book.xlsx").write_bytes(buffer.getvalue())

        documents = llama_index.OpenDocKitReader(mode="sections").load_data(tmp_path / "book.xlsx")
        through_directory = SimpleDirectoryReader(input_files=[str(tmp_path / "book.xlsx")],
                                                  file_extractor={".xlsx": llama_index.OpenDocKitReader()}).load_data()

        assert documents[0].metadata["warnings"].count("\n") >= 79
        for document in (*documents, *through_directory):
            embedded, prompted = document.get_content(MetadataMode.EMBED), document.get_content(MetadataMode.LLM)
            assert "warnings:" not in embedded and "warnings:" not in prompted
            assert "source:" not in embedded and f"source: {tmp_path / 'book.xlsx'}" in prompted
            assert "modified:" not in embedded and "modified:" in prompted   # which of two versions is newer is for the LLM
            assert "section_index: 1" in prompted or document.metadata.get("section_index") is None
        assert len(SentenceSplitter(chunk_size=1024).get_nodes_from_documents(documents)) == 1
        assert "file_name" in through_directory[0].excluded_embed_metadata_keys   # the directory reader adds its own

    def test_unknown_mode_is_rejected(self):
        with pytest.raises(ValueError, match="'single', 'sections' or 'chunks'"):
            llama_index.OpenDocKitReader(mode="pages")

    def test_file_system_given_by_the_directory_reader_is_used(self, files):
        """`SimpleDirectoryReader(fs=...)` passes its fsspec file system to the reader. The file here exists only in an
        in-memory file system: ignoring `fs` read the local disk, found nothing, and the directory reader skipped the file."""
        import fsspec
        from llama_index.core import SimpleDirectoryReader

        memory = fsspec.filesystem("memory")
        memory.pipe("/inbox/book.xlsx", files["book.xlsx"].read_bytes())
        try:
            documents = SimpleDirectoryReader("/inbox", fs=memory, raise_on_error=True,
                                              file_extractor={".xlsx": llama_index.OpenDocKitReader(mode="sections")}).load_data()
        finally:
            memory.rm("/inbox", recursive=True)

        assert documents and {document.metadata["format"] for document in documents} == {"xlsx"}

    def test_lazy_loading_gives_the_same_documents(self, files):
        reader = llama_index.OpenDocKitReader(mode="sections")

        assert [d.text for d in reader.lazy_load_data(files["book.xlsx"])] == [d.text for d in reader.load_data(files["book.xlsx"])]

    def test_file_from_a_file_system_is_read_only_up_to_the_size_limit(self):
        """Read through `fs.open(...).read()`, a file over `max_file_bytes` was held in memory whole before it was refused."""
        class Endless:
            handed = 0

            def __enter__(self):
                return self

            def __exit__(self, *_):
                return False

            def read(self, size=-1):
                assert size >= 0, "never read to the end"
                Endless.handed += size
                return b"a" * size

        class FileSystem:
            def open(self, path, mode):
                return Endless()

        with pytest.raises(DocumentTooLargeError):
            llama_index.OpenDocKitReader(options=ConvertOptions(max_file_bytes=1024)).load_data("bucket/upload.txt", fs=FileSystem())

        assert Endless.handed == 1025


class TestToDocuments:
    """The documents of a result converted another way, as the loaders give them: a describer or a refiner is a paid call
    that the loaders never make (docs/decisions/integrations.md)."""

    @pytest.mark.parametrize("mode", ["single", "sections", "chunks"])
    def test_the_documents_of_the_loaders(self, files, mode):
        for path in files.values():
            result = convert_file(path, text_options(path.name))
            loaded = langchain.OpenDocKitLoader(path, mode=mode).load()
            made = langchain.to_documents(result, path, mode=mode)
            assert [(d.page_content, d.metadata) for d in made] == [(d.page_content, d.metadata) for d in loaded]
            read = llama_index.OpenDocKitReader(mode=mode).load_data(path, extra_info={"team": "ops"})
            built = llama_index.to_documents(result, str(path), mode=mode, extra_info={"team": "ops"})
            assert [(d.text, d.metadata, d.excluded_embed_metadata_keys, d.excluded_llm_metadata_keys) for d in built] == \
                [(d.text, d.metadata, d.excluded_embed_metadata_keys, d.excluded_llm_metadata_keys) for d in read]

    def test_what_a_vision_model_wrote_is_in_them(self, tmp_path):
        import asyncio

        from opendockit import aconvert

        class Describer:
            async def describe(self, image):
                return "A bar chart of sales by region."

        result = asyncio.run(aconvert(builder.docx_with_images(), "a.docx", describer=Describer()))
        documents = langchain.to_documents(result, "a.docx", mode="chunks")
        nodes = llama_index.to_documents(result)

        assert any("A bar chart of sales by region." in d.page_content for d in documents)
        assert documents[0].metadata["source"] == "a.docx"
        assert "A bar chart of sales by region." in nodes[0].text and "source" not in nodes[0].metadata

    def test_the_modes_are_checked(self, files):
        result = convert_file(files["report.docx"])
        with pytest.raises(ValueError, match="'single', 'sections' or 'chunks'"):
            langchain.to_documents(result, mode="pages")
        with pytest.raises(ValueError, match="for mode='chunks'"):
            llama_index.to_documents(result, mode="single", max_length=500)
