"""What every adapter hands on: the text and metadata of a conversion result, whole, one piece per section or cut for search.

Kept free of any framework so that the LangChain loader, the LlamaIndex reader and the MCP server cut a document the same
way and name things the same.
"""

from collections.abc import Callable, Iterator
import logging
import re
from typing import Literal, TypeAlias

from opendockit.chunks import check_max_length
from opendockit.converter import section_heading
from opendockit.detect import IMAGE_EXTENSIONS, SUPPORTED_EXTENSIONS, extension_of
from opendockit.models import ConversionResult, ConvertOptions, Section, SectionKind


Mode: TypeAlias = Literal["single", "sections", "chunks"]
MODES: tuple[str, ...] = ("single", "sections", "chunks")
CHUNK_LENGTH = 1000
_LOG = logging.getLogger("opendockit.integrations")
# What says nothing on its own (`_says_something`): a placeholder for content that was not read — a picture with no alt text or
# description, a chart, video or OLE object the converter could not read —, the bare cell of a sheet picture (`(cell C2)`; with
# the text of its row, `(cell C2: 제품A)`, it says something), and a page marker. A sheet of pictures only gave a Document of
# `(cell C2)` and `[Image]` lines (Pinned by: test_integrations.py::TestLangChainLoader::
# test_pictures_without_a_description_give_no_document).
_NOTHING_SAID = re.compile(r"\[(?:Image|Chart|Video|OLE object)\]|\(cell [A-Z]+\d+\)|<!-- Page \d+ -->")


# Where the conversion of one file stops unless the caller gives options. The default of `ConvertOptions` (500,000) is for a
# service that refuses a longer document; these adapters have nobody to refuse it to, and the rest of a long book was left
# out of the index with nothing but a metadata key to say so. The same number as for LightRAG and Open WebUI
# (Pinned by: test_integrations.py::TestLangChainLoader::test_a_long_document_is_read_whole_without_options).
MAX_CHARS = 10_000_000
_WITHOUT_DECODING = SUPPORTED_EXTENSIONS - {".pdf"}

def needs_decoding(filename: str | None) -> bool:
    """Whether the pictures of a file have to be decoded for its text alone. Not where the format says itself that a picture
    is there: only the placeholder is written, and decoding the pictures was most of the time (a HWPX of photographs took
    ten times as long). A PDF, read without decoding, has no `[Image]` marks, and a picture file is refused, so those and
    a name that does not tell are read as before. Told by the name because the content is looked at in the worker; a PDF
    under another name loses its marks, no text
    (Pinned by: test_integrations.py::TestPicturesAreNotDecodedForText)."""
    extension = extension_of(filename)
    return extension in IMAGE_EXTENSIONS or extension not in _WITHOUT_DECODING


def text_options(filename: str | None) -> ConvertOptions:
    """The options of an adapter that hands on text and was given none."""
    return ConvertOptions(max_chars=MAX_CHARS, decode_images=needs_decoding(filename))


def check_mode(mode: str, max_length: int | None = None, length: Callable[[str], int] | None = None) -> None:
    """Refuse what cannot work when the adapter is made, not at the first file."""
    if mode not in MODES:
        raise ValueError(f"mode must be 'single', 'sections' or 'chunks', not {mode!r}")
    if mode != "chunks" and (max_length is not None or length is not None):
        raise ValueError("max_length and length are for mode='chunks'")
    if max_length is not None:
        check_max_length(max_length)


def pieces(result: ConversionResult, source: str | None, mode: Mode, max_length: int | None = None,
           length: Callable[[str], int] | None = None) -> Iterator[tuple[str, dict[str, str | int | bool]]]:
    """`(text, metadata)` for the whole document (`single`), for every page, slide or sheet that has text (`sections`), or for
    every piece of `ConversionResult.chunks` (`chunks`), which `max_length` and `length` are handed to.

    Metadata values are plain strings, integers and booleans, because vector stores reject anything else: the warnings are
    one string with a line per warning. A piece of a slide or sheet starts with the heading the full text gives it
    (`## Sheet: Sales`), so the piece says what it is when it is read alone; a page has no heading (its number is metadata).
    (Pinned by: test_integrations.py::TestLangChainLoader::test_metadata_values_are_plain_scalars,
    test_sections_mode_gives_a_document_per_sheet_slide_and_page.)
    """
    base: dict[str, str | int | bool] = {"format": result.format.value, **result.metadata}
    if source:
        base["source"] = source
    if result.warnings:
        base["warnings"] = "\n".join(result.warnings)
    if result.exceeded:
        base["exceeded"] = True
        # The metadata says it to whoever looks; an indexing job does not
        # (Pinned by: test_integrations.py::TestLangChainLoader::test_a_document_cut_by_max_chars_is_logged)
        _LOG.warning("%s is longer than max_chars (%s) and was cut: the rest is missing.", source or "A document",
                     f"{result.options.max_chars:,}")

    # What there is to hand on: sections with text, and slides that are only a title (a divider or agenda slide — its title
    # is its content). A scanned PDF has neither: read whole it is nothing but page markers, so it gives no piece in either
    # mode rather than a Document of `<!-- Page 1 -->` lines.
    # Over the character limit only the sections the cut text reaches are handed on: a slide past the cut keeps its title
    # and looks like a slide that is only a title, so a 20-slide deck cut after slide 16 gave pieces for slides 17-20
    # (Pinned by: test_integrations.py::TestLangChainLoader::test_sections_past_the_character_limit_give_no_piece).
    reached = result.sections if result.reached_sections is None else result.sections[:result.reached_sections]
    # A piece of nothing but bare picture placeholders says as little: a picture file, or a scan, with no describer gave a
    # Document of `[Image]` (Pinned by: test_integrations.py::TestLangChainLoader::
    # test_pictures_without_a_description_give_no_document). A placeholder with alt text or a description is kept.
    kept = [section for section in reached if _holds_text(section)]
    count = 0
    if mode == "chunks":
        titles = {(section.kind, section.index): section.title for section in result.sections}
        # A sheet of pictures gave a Document of its name and `[Image]`
        # (Pinned by: test_integrations.py::TestChunksOfPictures)
        silent = titles.keys() - {(section.kind, section.index) for section in kept}
        for chunk in result.chunks(CHUNK_LENGTH if max_length is None else max_length, length=length or len):
            if (chunk.section_kind, chunk.section_index) in silent:
                continue
            metadata = {**base, "start": chunk.start, "end": chunk.end}
            if chunk.path:
                metadata["headings"] = " > ".join(chunk.path)
            if chunk.section_kind is not SectionKind.DOCUMENT:
                metadata |= {"section_kind": chunk.section_kind.value, "section_index": chunk.section_index}
                if title := titles.get((chunk.section_kind, chunk.section_index)):
                    metadata["section_title"] = title
            count += 1
            yield chunk.text, metadata
    elif mode == "single" or all(section.kind is SectionKind.DOCUMENT for section in result.sections):
        # A document without physical units is one piece either way.
        if kept and _says_something(result.text):
            count = 1
            yield result.text, base
    else:
        for section in kept:
            heading = section_heading(section)
            metadata = {**base, "section_kind": section.kind.value, "section_index": section.index}
            if section.title:
                metadata["section_title"] = section.title
            count += 1
            yield "\n\n".join(part for part in (heading, section.text) if part), metadata
    if not count:
        # A file that gives no piece would otherwise be missing from the index without a word — a scanned PDF read page by
        # page, an empty workbook. The warnings have nowhere to travel, so they are logged
        # (Pinned by: test_integrations.py::TestLangChainLoader::test_file_without_any_text_gives_no_document_and_a_logged_warning).
        _LOG.warning("%s gave no text and was left out: %s", source or "A document",
                     " ".join(result.warnings) or "No text was extracted.")


def holds_text(result: ConversionResult) -> bool:
    """Is there anything to index in the document, besides marks for what was not read?"""
    return any(map(_holds_text, result.sections))


def _holds_text(section: Section) -> bool:
    return _says_something(section.text) or (section.kind is SectionKind.SLIDE and bool(section.title))


def _says_something(text: str) -> bool:
    """Is there text besides bare placeholders, picture cells and page markers (`_NOTHING_SAID`)?"""
    return bool(_NOTHING_SAID.sub("", text).strip())
