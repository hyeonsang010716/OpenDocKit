"""DOCX → Markdown.

python-docx is used only to open the package and find parts; the body is read by walking the XML directly. `Paragraph.text` does not
handle text boxes, tracked insertions (w:ins) or footnote references, and `_Row.cells` does not tell horizontal merges from vertical ones.
"""

from bisect import bisect_left, bisect_right
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, replace
import re
from typing import TypeAlias
import unicodedata

from docx.opc.constants import CONTENT_TYPE as CT
from docx.opc.constants import RELATIONSHIP_TYPE as RT
from docx.opc.exceptions import PackageNotFoundError
from docx.oxml.exceptions import InvalidXmlError
from docx.package import Package
from docx.parts.document import DocumentPart
from lxml import etree

from opendockit._compat import sum
from opendockit.exceptions import CorruptedDocumentError, UnsupportedFormatError
from opendockit.extractors import load
from opendockit.extractors._alternate_content import settle_alternate_content
from opendockit.extractors._charts import embedded_table, related_text_boxes, render_chart, render_chartex, render_smartart
from opendockit.extractors._code_styles import CodeParagraphs, code_style
from opendockit.extractors._converted import drops_clock_fields, is_clock_field
from opendockit.extractors._docx_parts import (
    _indent_values,
    _load_numbering,
    _load_styles,
    _number_levels,
    _NumberList,
    _outline_to_heading,
    _Style,
    _styles_root,
)
from opendockit.extractors._docx_runs import (
    _A,
    _CHART,
    _CHARTEX,
    _DIAGRAM,
    _MC,
    _O,
    _V,
    _VANISH,
    _children,
    _custom_mark,
    _drawing_alt,
    _drawing_lines,
    _embed_markdown_tables,
    _half_points,
    _Inline,
    _inside_fallback,
    _int_attr,
    _is_deleted_paragraph,
    _is_drop_cap,
    _is_on,
    _is_read_box,
    _keep_filled_placeholders,
    _neighbour_block,
    _next_is_paragraph,
    _NoteLabels,
    _paragraph_text,
    _placeholder_texts,
    _plain_run_text,
    _shows_placeholder,
    _w,
    _word_art_text,
)
from opendockit.extractors._inline import (
    link_target,
    plain_inline,
    resolve_inline,
)
from opendockit.extractors._lists import HAND_TYPED_BULLET, Numbering, cell_level_mark, is_placeholder_only, list_item_prefix
from opendockit.extractors._look_headings import TitlesByLook
from opendockit.extractors._mtef import charged, is_equation, ole_equation_latex
from opendockit.extractors._notation import (
    COMMENT_TARGET_MAX,
    OLE_PLACEHOLDER,
    TableBudget,
    comment_line,
    note_table,
    omitted_rows_warning,
    unread_ole_warning,
)
from opendockit.extractors._package import (
    ZIP_MEMBER_ERRORS,
    core_properties,
    has_password_protected_part,
    main_document_part,
    main_part_types,
    open_package,
    parse_part,
    related_part,
    transitional_package,
)
from opendockit.extractors._xml import refund_part
from opendockit.markdown import (
    CellHeading,
    TableGrid,
    clean_characters,
    copy_below,
    escape_block_marks,
    join_blocks,
    solid_length,
)
from opendockit.models import ConvertOptions, Extraction, Section, SectionKind, renumber_image_markers


_R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"


# Object inside a paragraph → (the r: attribute pointing at the part, renderer). Rendering uses the same `_charts` and `_omml` as PPTX.
_OBJECT_RENDERERS = {f"{{{_CHART}}}chart": ("id", render_chart), f"{{{_CHARTEX}}}chart": ("id", render_chartex),
                     f"{{{_DIAGRAM}}}relIds": ("dm", render_smartart)}
_HEADING_NAME = re.compile(r"^(?:heading|제목)\s*([1-9])$", re.IGNORECASE)
_TITLE_NAMES = {"title", "제목"}
# Word styles such as "List Bullet 2" and "List Number 3" express the level by the digit at the end of the name, not by the level (ilvl).
_LIST_STYLE_LEVEL = re.compile(r"^List (?:Bullet|Number|Continue|Paragraph)\s+(\d)$", re.IGNORECASE)
# A paragraph longer than this, or one containing a line break, is body text even with a heading style or outline level (same value as
# HWP/HWPX. Pinned by: test_office.py::
# TestDocxListDepthCheckBoxesAndLongHeadings::test_long_paragraph_with_an_outline_level_is_not_a_heading).
_HEADING_MAX_CHARS = 120
# Hand-typed list marks without numbering (the continuation text in `_DocxRenderer._render_paragraph`). Only those Markdown reads as a
# list item.
_HAND_TYPED_ITEM = re.compile(r"[-*]\s")
# Indents equal within this much (twips, about 0.09 cm) are the same level. Some documents store the same position as 1599 and 1600.
_INDENT_TOLERANCE = 50
# Character-unit indent (w:leftChars, 1/100 character) to twips: one 10pt character cell = 200 twips. Used only to compare levels.
_TWIPS_PER_CHAR_HUNDREDTH = 2


# Header/footer kinds: default, first page, even pages
# (Pinned by: test_office.py::TestDocxObjects::test_first_page_and_even_page_headers_are_read).
_HEADER_FOOTER_KINDS = {"header": ("header", "first_page_header", "even_page_header"),
                        "footer": ("footer", "first_page_footer", "even_page_footer")}


_HTML_CHUNK_TYPES = {"text/html", "application/xhtml+xml"}


_MHT_CHUNK_TYPES = {"message/rfc822", "multipart/related", "application/x-mimearchive"}
_TEXT_CHUNK_TYPES = {"text/plain"}


# Character styles whose runs are emphasized: the built-in styles Word names Strong and Emphasis (the name in styles.xml is the
# English one in every language edition) → (bold, italic). Other styles are not followed (`_run_emphasis`).
_EMPHASIS_STYLE_NAMES = {"strong": (True, False), "emphasis": (False, True)}


# Blocks read in order in the body, cells and text boxes: paragraph, table, imported content
_BLOCK_TAGS = (_w("p"), _w("tbl"), _w("altChunk"))
# What a paragraph holds that is read after its text (`_render_paragraph`): text boxes, shape text, legacy WordArt
_TEXT_BOX = _w("txbxContent")
_SHAPE_TEXT = f"{{{_A}}}txBody"
_WORD_ART = f"{{{_V}}}textpath"


@dataclass(slots=True)
class _ListItem:
    """Preceding item remembered so that the levels of consecutive list items can be aligned by indent (`_DocxRenderer._list_depth`)."""

    num_id: str
    indent: int | None  # left indent on screen (twips). None if it is written nowhere
    depth: int  # the level that was output
    offset: int  # output level − level counted from ilvl. The next item of the same list inherits it


@dataclass(slots=True)
class _Joined:
    """The paragraphs whose mark was deleted, read so far and joined to the next paragraph (`_DocxRenderer._render_paragraph`).
    The text is kept as pieces and joined once, when the chain ends."""

    paragraph: etree._Element  # the last one read; the next paragraph joins only if it is the block right after it
    pieces: list[str]  # the text of each one as written, with the temporary link and emphasis marks
    visible: bool  # whether any piece holds a character that cleaning keeps
    after: list[str]  # their charts, SmartArt and text boxes, written after the joined paragraph
    text_chars: int = 0  # characters of the pieces charged to the limit (`_DocxRenderer.held_chars`)
    after_chars: int = 0  # characters of `after` (`_DocxRenderer.chain_stops`)


# How far past the character limit everything written since the last count may go, nested tables included, before imported
# content and SmartArt are no longer written (`_DocxRenderer._far_past_the_limit`). Only a ceiling on work that the cut throws
# away: well beyond what one block of a real document writes.
_FAR_PAST_THE_LIMIT = 100_000


# A paragraph written as a block of the body: (its place in the blocks, the paragraph, its text with its temporary marks)
_BodyParagraph: TypeAlias = tuple[int, etree._Element, str]
_W_P = _w("p")
_W_T = _w("t")
_MARK_CHARACTERS = frozenset("*_~\\<")  # (what emphasis, a strike, an escape or a script is written with: `heading_text`)


class _DocxRenderer:
    def __init__(self, document: object, options: ConvertOptions, extraction: Extraction) -> None:
        self._options = options
        self._part = document.part
        self._main_part = document.part
        self._extraction = extraction
        self.unread_chunks = 0  # count of imported content no extractor can read (RTF, embedded Word documents …). Reported as a warning
        self._equation_budget: dict = {}  # equation text written so far (`_mtef.charged`)
        self.unread_ole = 0  # count of OLE objects (w:object) left as a bare placeholder with no preview picture. Reported as a warning
        self.omitted_rows = 0  # count of rows dropped by the table grid cell limit (`TableGrid.omitted_rows`). Reported as a warning
        self.placeholders = _placeholder_texts(self._part)  # glossary docPart name → placeholder text (`_keep_filled_placeholders`)
        self._styles = _load_styles(document)
        self._default_style = next((style for style in self._styles.values() if style.default), None)
        styles_root = _styles_root(document)
        default_size = (styles_root.find(f"{_w('docDefaults')}/{_w('rPrDefault')}/{_w('rPr')}/{_w('sz')}")
                        if styles_root is not None else None)
        self._default_size = _half_points(default_size, 0) or 20  # document default font size. If absent, Word uses 10pt (20 half-points)
        self._number_lists = _load_numbering(document)
        # There is one counter per number definition (abstractNum). Numbered lists (numId) already seen in the body are noted separately.
        self._numberings: dict[str, Numbering] = {}
        self._base_starts: dict[str, list[int]] = {}  # abstractNum id → the start of each level as its counter began
        self._started_lists: set[str] = set()
        # Footnote / endnote parts (kind → (part, root)) and the references seen in the body with their labels. Only notes with
        # something to write take a label (`_written_notes`)
        self.note_parts = _note_parts(document, self.placeholders) if options.include_footnotes else {}
        self.notes = _NoteLabels(self._written_notes())
        # Tables being rendered. A table inside a cell is handed to the table at the top of the stack (markdown.TableGrid.embed)
        self._grids: list[TableGrid] = []
        # The table of the body being rendered as a block of its own, until it is looked at (`render_top_block`), and the
        # paragraphs of each cell of the layout box being read — None outside one (`_render_table`)
        self._top_table: etree._Element | None = None
        self._box_cells: list[list[str]] | None = None
        self._chunks: dict[object, Extraction] = {}  # imported-content part → its conversion (`_chunk_blocks`)
        self._chart_titles: dict[object, str] = {}  # chart part already written → its `[Chart] title` line (`_object_block`)
        self._smartart: dict[tuple[object, bool], str] = {}  # (SmartArt data part, inside a cell) → its text (`_object_block`)
        # The character limit inside one block of the body, one header or footer part: the top-level table being read (its
        # cells are counted as they are read) and the characters of the imported content, SmartArt and charts written since the
        # last count (`_room`)
        self._budget: TableBudget | None = None
        self._pending = 0
        # What was written since the last count, split by whether a table budget will count it (`_far_past_the_limit`): outside
        # any table and in a cell of the top-level table (given back with the cell, whose text the budget counts), and inside a
        # table nested in a cell (a placeholder in the cell text, which counts as nothing, so never given back)
        self._direct_pending = 0
        self._nested_written = 0
        self._drop_cap: tuple[etree._Element, str] | None = None  # (drop-cap paragraph, its text). Prepended to the very next paragraph
        # Paragraphs whose mark was deleted, joined to the very next paragraph (`_render_paragraph`)
        self._joined: _Joined | None = None
        self._finishing = False  # the paragraph ending a chain the body stops in is read for its properties only (`finish_joined`)
        # Preceding list items not yet closed. Cells, headers and text boxes count separately (`_list_depth`)
        self._list_items: list[_ListItem] = []
        self._list_offsets: dict[str, int] = {}  # list (numId) → the offset the last item of that list used (`_ListItem.offset`)
        # For the headings told by their look (`_look_headings`): whether the body uses a heading style anywhere, and the last
        # paragraph of the body written as a block of its own outside any table, with whether it is a list item
        self.styled_heading = False
        # (paragraph, no title for what it is — a list item, paragraphs joined over a deleted mark or under a drop cap —, its
        # text with its marks, its text without them)
        self.last_paragraph: tuple[etree._Element, bool, str, str] | None = None
        self._in_text_box = 0  # text boxes being read: their headings are not the document's (`styled_heading`)
        # The style of the paragraph last read, None when it is written with another (its mark is deleted, a drop cap)
        self._own_style: _Style | None = None
        self._code_styles: dict[str, bool | None] = {}  # style id → what `_code_styles.code_style` says of it
        self._bold_styles: dict[str, bool | None] = {}  # style id → bold as the style gives it (`_style_bold`)
        # Links and emphasis to keep. None when both options are off — the paragraph text is then read exactly as before
        self.inline: _Inline | None = None
        if options.keep_links or options.keep_emphasis or options.keep_highlights:
            emphasis_styles = {style_id: _EMPHASIS_STYLE_NAMES[style.name.strip().lower()] for style_id, style in self._styles.items()
                               if style.name.strip().lower() in _EMPHASIS_STYLE_NAMES}
            self.inline = _Inline(self._hyperlink_target if options.keep_links else None, options.keep_emphasis, emphasis_styles,
                                  options.keep_highlights)

    def _hyperlink_target(self, hyperlink: etree._Element) -> str | None:
        """Address of a w:hyperlink: the target of its external relationship in the part being read (body, header, footnote …),
        with the bookmark (w:anchor) appended as the fragment. None for a jump inside the document (no r:id), a broken or internal
        relationship, and an address that is not kept (`_inline.link_target`)."""
        relation = hyperlink.get(f"{{{_R}}}id")
        relationship = self._part.rels.get(relation) if relation else None
        if relationship is None or not relationship.is_external:
            return None
        address = relationship.target_ref
        bookmark = hyperlink.get(_w("anchor"))
        return link_target(f"{address}#{bookmark}" if bookmark and "#" not in address else address)

    def render_container(self, container: etree._Element) -> list[str]:
        return [block for element in _children(container, *_BLOCK_TAGS) for block in self.render_block(element)]

    def render_story(self, part: object, container: etree._Element) -> list[str]:
        """Content of a part other than the body, such as a header or footer. Relationship ids of pictures and charts are looked up in
        that part. Looked up in the body part, a different part with the same id was registered as the picture
        (Pinned by: test_office.py::TestDocxObjects::test_header_picture_comes_from_the_header_part)."""
        saved = self._pending, self._direct_pending, self._nested_written
        self._pending = self._direct_pending = self._nested_written = 0
        try:
            with self.in_part(part), self._own_lists():
                return self.render_container(container)
        finally:
            self._pending, self._direct_pending, self._nested_written = saved

    def render_top_block(self, element: etree._Element) -> list[str]:
        """One block of the body. The caller counts its characters once it is rendered, so what was written before is in
        `Extraction.chars` and the characters written since the last count start again (`_room`)."""
        self._pending = self._direct_pending = self._nested_written = 0
        # A table that is a block of the body itself can be a layout box (`_render_table`); one in a cell, a text box, a
        # header or a note is not looked at
        self._top_table = element if element.tag == _w("tbl") else None
        try:
            return self.render_block(element)
        finally:
            self._top_table = None

    def _room(self) -> int | None:
        """Characters the output can still take (None: no limit), below the characters already counted, those of the cells read
        from the top-level table and those of the imported content, SmartArt and charts written since. A header, footer or note
        is checked against its own characters only, as a table there is (`_render_table`).

        The paragraphs, cells and text boxes of one block are all rendered before the block is counted, and one imported part or
        SmartArt writes its whole content at every reference: 200 references to a 400 K-character chunk from the text boxes of
        one paragraph or the blocks of one cell, or 200 frames of one SmartArt, built 80 M characters before anything was cut.
        Once nothing is left, further imported content and SmartArt outside tables are not written (`_cut_before_it`): the
        text is already past the limit before them, so the cut text is the same (Pinned by: test_office_table_char_limit.py::
        TestRepeatedContentPastTheLimit). Inside a table only `_far_past_the_limit` stops them."""
        if self._options.max_chars is None:
            return None
        return self._options.max_chars - self._counted() - self._pending

    def _counted(self) -> int:
        """The characters already counted that the text being rendered comes after: those of the cells read from the top-level
        table (`TableBudget.counted`), else those counted before this block of the body (`Extraction.chars`) — none in a
        header, footer or note part, which is checked against its own characters only (`_room`)."""
        if self._budget is not None:
            return self._budget.counted
        return self._extraction.chars if self._part is self._main_part else 0

    def _far_past_the_limit(self) -> bool:
        """Whether the text is more than `_FAR_PAST_THE_LIMIT` characters past the limit, counting what was written since the
        last count inside the tables nested in cells as well, which `_room` leaves out: then imported content and SmartArt are
        not written any more (`_chunk_blocks`, `_smartart_block`). Every character is counted once and only if it is written,
        as `Extraction.count` asks: a cell of the top-level table is in its budget once read, and a nested table is a
        placeholder there that counts as nothing (Known accepted gap, that of `TableBudget`: content in bottom rows the grid
        cell limit drops, past 5 million cells, is counted all the same).

        `_room` gives back at the end of each cell what was written in it, as the cell's text is counted then, but a table nested
        in a cell is a placeholder in that text and counts as nothing, so 200 references to a 400 K-character chunk from the
        cells of a table inside a cell built 80 M characters (10 s, 1.7 GB) under a 5,000-character limit (Pinned by:
        test_office_table_char_limit.py::TestRepeatedContentPastTheLimit::
        test_docx_chunk_references_inside_nested_tables_stop_far_past_the_limit).
        Deliberate: this is only a ceiling on the work past the limit, far beyond the text that can still be written; outside
        tables `_room` decides (`_cut_before_it`). Content left out inside a table changes how the whole table is drawn (an empty column
        is dropped, a nested table that becomes a box is unfolded, a table with no nested table left is Markdown instead of
        HTML), so the text before the cut changes too: left out as soon as the nested content passed the limit, the cut text
        was not the front of the full conversion at about a third of all limits of documents with nested tables
        (Pinned by: test_office_table_char_limit.py::TestRepeatedContentPastTheLimit::
        test_cut_text_is_the_front_of_the_full_text_at_every_limit_with_nested_tables)."""
        if self._options.max_chars is None:
            return False
        return self._counted() + self._direct_pending + self._nested_written > self._options.max_chars + _FAR_PAST_THE_LIMIT

    def _cut_before_it(self) -> bool:
        """Whether the text is cut before the imported content or SmartArt about to be written, which is then left out
        (`_chunk_blocks`, `_smartart_block`): no room is left (`_room`), or the text is far past the limit
        (`_far_past_the_limit`). Inside a table, top-level or nested, only the second is checked, as `_far_past_the_limit`
        says: what is left out of a cell changes how the whole table is drawn. Checked against `_room` in a cell, a chunk
        holding a table, left out after the text before it passed the limit, no longer made the table HTML (Pinned by:
        test_office_table_char_limit.py::TestRepeatedContentPastTheLimit::
        test_content_left_out_of_a_cell_does_not_change_how_the_table_is_drawn), and as a top-level cell is counted only once
        it is read, what it wrote before a table nested in it left out what was inside that table, which came out empty
        (Pinned by: test_office_table_char_limit.py::TestRepeatedContentPastTheLimit::
        test_content_before_a_nested_table_does_not_leave_out_what_is_inside_it)."""
        if not self._grids:
            room = self._room()
            if room is not None and room < 0:
                return True
        return self._far_past_the_limit()

    def _chunk_options(self) -> ConvertOptions:
        """The options imported content is converted with: those of the document, with the limit `_FAR_PAST_THE_LIMIT` further
        (`_chunk_blocks`)."""
        limit = self._options.max_chars
        return self._options if limit is None else replace(self._options, max_chars=limit + _FAR_PAST_THE_LIMIT)

    def _written(self, text: str) -> str:
        """`text` of imported content, SmartArt or a chart, charged to the characters written since the last count (`_room`)."""
        length = solid_length(text)
        self._pending += length
        if len(self._grids) > 1:  # inside a table nested in a cell (`_far_past_the_limit`)
            self._nested_written += length
        else:
            self._direct_pending += length
        return text

    @contextmanager
    def in_part(self, part: object) -> Iterator[None]:
        """While relationship ids of pictures and charts are looked up in `part` (a header or footnote part)."""
        previous, self._part = self._part, part
        try:
            yield
        finally:
            self._part = previous

    @contextmanager
    def _own_lists(self) -> Iterator[None]:
        """While rendering content that counts list levels separately from the body (cells, headers, text boxes), the body's preceding
        items are set aside. When a margin paragraph in there closed the body's preceding items, the level of the body items after it
        was lost (Pinned by: test_office.py::
        TestDocxListDepthCheckBoxesAndLongHeadings::test_text_box_in_a_list_item_does_not_close_the_items_before_it)."""
        saved = self._list_items, self._list_offsets
        self._list_items, self._list_offsets = [], {}
        try:
            yield
        finally:
            self._list_items, self._list_offsets = saved

    def render_block(self, element: etree._Element) -> list[str]:
        """One paragraph, table or imported content (w:altChunk)."""
        if element.tag == _w("p"):
            return self._render_paragraph(element)
        if element.tag == _w("altChunk"):
            return self._chunk_blocks(element)
        table = self._render_table(element)
        return table if isinstance(table, list) else [table]

    def _chunk_blocks(self, chunk: etree._Element) -> list[str]:
        """Read the part referenced by imported content (w:altChunk) with the extractor matching its content type and put the result in
        place: the HTML extractor for HTML, XHTML and MHT, the text extractor for plain text. Only paragraphs and tables were walked,
        so it was dropped without a warning, and a document from a generator (html-docx-js and the like) whose whole body is one
        afchunk.mht came out empty. Types no extractor can read (RTF, embedded Word documents) are counted and reported as a warning.
        Pictures of the chunk are registered again as pictures of this document (Pinned by: test_office.py::TestDocxImportedChunks)."""
        relation = chunk.get(f"{{{_R}}}id")
        part = self._part.related_parts.get(relation) if relation else None
        blob = getattr(part, "blob", None)
        if not blob:  # broken relationship or empty part
            return []
        if self._cut_before_it():
            return []

        content_type = part.content_type.split(";")[0].strip().lower()
        # A part is converted once however many w:altChunk point at it; each reference still writes its content. It was
        # converted again per reference, and a chunk that gives no text never moves the character count: 20 references to 2 MB
        # of empty <div> took 60 s (Pinned by: test_audit_office.py::TestDocxChunkPartReferencedManyTimes).
        # It is converted with the limit moved `_FAR_PAST_THE_LIMIT` further (`_chunk_options`): inside a table cell its Markdown
        # tables are read back into tables nested in the cell (`_embed_markdown_tables`), and what is written in a table stops
        # only at that ceiling (`_cut_before_it`). With the document's own limit, a chunk table stopped at it
        # (`markdown.TableGrid.render(room=...)`) and came back as a header row without its rule line, which is not read back as
        # a table: the cell lost its nested table, the outer table its HTML drawing, and the cut text was not the front of the
        # full conversion. The work stays bounded by the ceiling
        # (Pinned by: test_office_table_char_limit.py::TestRepeatedContentPastTheLimit::
        # test_a_chunk_table_in_a_cell_is_not_cut_at_the_limit_of_the_document).
        if part in self._chunks:
            imported = self._chunks[part]
        elif content_type in _HTML_CHUNK_TYPES or (content_type in _MHT_CHUNK_TYPES and is_mhtml(blob)):
            # Charged to the markup budget where its HTML is parsed, decoded (`_html_base.parse_html`): not also for what the
            # count of the archive saw of it (Pinned by: test_markup_budget.py::TestContentTheArchiveCountCannotSee).
            refund_part(str(part.partname).lstrip("/"))
            imported = extract_html(blob, self._chunk_options())
        elif content_type in _TEXT_CHUNK_TYPES:
            imported = extract_text(blob, self._chunk_options())
        else:
            self.unread_chunks += 1
            return []
        self._chunks[part] = imported

        # The chunk's placeholders carry numbers local to the chunk. They must be rewritten in one pass so that a rewritten number is
        # not rewritten again.
        markers = {image.id: self._extraction.add_image(image.data, kind=image.kind, alt=image.alt) for image in imported.images}
        text = imported.sections[0].text if imported.sections else ""
        text = renumber_image_markers(text, markers)
        self._extraction.warnings.extend(warning for warning in imported.warnings if warning not in self._extraction.warnings)
        if self._grids:
            # Inside a table cell: a Markdown table of the chunk is handed to the outer table, like a chart inside a cell. The table
            # text went into the cell and became a mess of `\|` and `<br>` (Pinned by:
            # test_office.py::TestDocxImportedChunks::test_table_of_an_html_chunk_inside_a_table_cell_keeps_its_rows_and_columns).
            text = _embed_markdown_tables(text, embedded_table(self._grids[-1]))
        return [self._written(text)] if text.strip() else []

    def _render_paragraph(self, paragraph: etree._Element) -> list[str]:
        # A paragraph wrapped by an empty content control is placeholder text ("여기를 클릭하세요", "Click here"). Some wrap a cell, so
        # it is left out here rather than in `_children` — leaving out the whole cell shifts the columns (Pinned by:
        # test_office.py::TestDocxStruckDeletedAndSymbolRuns::test_placeholder_text_of_an_empty_content_control_is_left_out). If it is
        # a numbered paragraph its number is still counted (the same as a numbered paragraph with empty text). Not counting it pulled
        # the following numbers forward (Pinned by: test_office_revisions_and_numbering.py::TestDocxPlaceholderNumberedParagraph).
        if any(_shows_placeholder(ancestor) for ancestor in paragraph.iterancestors(_w("sdt"))):
            self._own_style = None
            if not _is_deleted_paragraph(paragraph):
                self._list_prefix(paragraph, self._paragraph_style(paragraph))
            return []

        objects: list[str] = []

        def add_object(element: etree._Element) -> bool:
            objects.append(self._object_block(element))
            return bool(objects[-1])

        # When footnotes are not included, the reference marks in the body are left out too. Only `[^1]` remained, with no content to
        # point at — HWP/HWPX leave them out too (Pinned by:
        # test_office.py::TestOfficeReadingOrderAndListMarks::test_note_marks_are_left_out_when_footnotes_are_not_included).
        notes = self.notes if self._options.include_footnotes else None
        finishing, self._finishing = self._finishing, False
        raw = "" if finishing else _paragraph_text(paragraph, notes, self.image_marker, add_object, self._paragraph_size(paragraph),
                                                  self.inline)
        # A paragraph whose mark was deleted by tracked changes is one with the paragraph after it in the final version: the two
        # are joined as written, so the space between them stays where it was typed, and the joined one takes the properties of
        # the mark that is left. Written apart, a sentence joined with Track Changes on stayed cut in two
        # (Pinned by: test_office_revisions_and_numbering.py::TestDocxDeletedParagraphMark).
        # The text of a chain of them is kept as pieces and joined once, at its end, and whether it is empty is decided from each
        # new piece alone: joined and searched again at every link, a chain of 40,000 such paragraphs (160 KB) took 104 s
        # (Pinned by: test_office_revisions_and_numbering.py::TestDocxDeletedParagraphMarkChain).
        joined, self._joined = self._joined, None
        if joined is None or _neighbour_block(paragraph, after=False) is not joined.paragraph:
            joined = _Joined(paragraph, [], False, [])
        dropped = self._drop_cap is not None
        if dropped:  # joined once per drop cap
            raw = self._after_drop_cap(paragraph, "".join([*joined.pieces, raw]).lstrip())
            joined.pieces.clear()
            joined.text_chars = 0
        joined.pieces.append(raw)
        joined.visible = joined.visible or self._shows_text(raw)
        # Empty is decided on the text as cleaning leaves it (`clean_characters`: zero-width space, soft hyphen, BOM, direction
        # marks, private-use and control characters removed): `resolve_inline` takes the invisible ones out of a formatted run, so
        # a list paragraph holding only one in bold had no text left for its item, and the whole document was rejected;
        # unformatted, it wrote a bare number, or a bare `#` for a heading. Decided on a list of its own, a private-use character
        # or a C1 control still wrote them (Pinned by:
        # test_inline_formatting.py::TestInvisibleCharacters::test_paragraph_of_invisible_characters_is_empty).
        blank = not joined.visible
        # Charts, SmartArt and text boxes go after the paragraph text as separate blocks; those of the paragraphs joined to this
        # one go after the joined paragraph, as each went after its own paragraph before (Pinned by:
        # test_office_revisions_and_numbering.py::TestDocxDeletedParagraphMark::test_text_box_goes_after_the_joined_paragraph).
        after = [block for block in objects if block]
        # Those of a chain far past the limit are not built at all: they would all go past the cut (`_past_the_cut`)
        boxes = not finishing and not self._past_the_cut(joined, paragraph)
        # Text boxes, then shape text, then WordArt, each in document order — found in one pass over the paragraph: three passes
        # over every paragraph of a table-heavy document cost a tenth of its conversion
        found: dict[str, list[etree._Element]] = {_TEXT_BOX: [], _SHAPE_TEXT: [], _WORD_ART: []}
        for element in (paragraph.iter(_TEXT_BOX, _SHAPE_TEXT, _WORD_ART) if boxes else ()):
            found[element.tag].append(element)
        # The lists of the body are set aside only when there is a text box to read: setting them aside and putting them
        # back for every paragraph, almost none of which holds one, was a fiftieth of the time of a paragraph
        if found[_TEXT_BOX]:
            self._in_text_box += 1
            try:
                with self._own_lists():
                    after.extend(
                        block
                        for box in found[_TEXT_BOX]
                        if _is_read_box(box, paragraph)
                        for block in self.render_container(box)
                    )
            finally:
                self._in_text_box -= 1
        # The text of a shape pasted from PowerPoint (lc:lockedCanvas) is not w:t but the a:t of a:txBody. It goes after the paragraph
        # like a text box (Pinned by: test_office.py::TestDocxFieldsAndRuns::test_text_of_a_pasted_drawing_shape_is_kept).
        after.extend(
            line
            for body in found[_SHAPE_TEXT]
            if _is_read_box(body, paragraph)
            for line in _drawing_lines(body)
        )
        # The text of legacy WordArt (VML v:textpath) is not element text but the string attribute. It is read only in the body — the
        # same shape in a header is a watermark laid on every page ('초안' (draft), '대외비' (confidential))
        # (Pinned by: test_office.py::TestDocxLegacyWordArt).
        if self._part is self._main_part and boxes:
            arts = (_word_art_text(path) for path in found[_WORD_ART] if _is_read_box(path, paragraph))
            after.extend(art for art in arts if art)

        # A numbered paragraph with empty text still counts its number (no item is emitted). Otherwise the following numbers are pulled
        # forward. A paragraph deleted by tracked changes and the original position of a moved paragraph (w:moveFrom) are not in the
        # final version and are not counted (Pinned by: test_office.py::TestDocxNumbering::
        # test_empty_numbered_paragraph_still_counts, test_numbered_paragraph_moved_away_by_tracked_change_does_not_count).
        style = self._paragraph_style(paragraph)
        deleted_mark = _is_deleted_paragraph(paragraph)
        self._own_style = None if dropped or deleted_mark or len(joined.pieces) > 1 else style
        # A bookmark or comment range between the two paragraphs does not keep them apart (Pinned by:
        # test_office_revisions_and_numbering.py::TestDocxDeletedParagraphMark::test_range_marker_between_does_not_keep_them_apart)
        following = _neighbour_block(paragraph, after=True)
        joins_next = deleted_mark and not blank and following is not None and following.tag == _w("p")
        list_prefix = None if (blank and deleted_mark) or joins_next else self._list_prefix(paragraph, style)
        if joins_next:
            joined.paragraph = paragraph
            joined.after.extend(after)
            joined.text_chars += self._lower_count(raw)
            joined.after_chars += sum(solid_length(block) for block in after)
            self._joined = joined
            return []
        after[:0] = [] if finishing else joined.after
        if blank:
            return after
        marked = "".join(joined.pieces).strip()
        # `marked` still holds the temporary link and emphasis marks. Everything that decides what the paragraph is (empty, a
        # heading, too long for a heading) looks at the text without them, so those decisions are the same with the options off.
        text = plain_inline(marked).strip() if self.inline is not None else marked
        plain = text
        if _is_drop_cap(paragraph) and _next_is_paragraph(paragraph):
            self._drop_cap = (paragraph, marked)
            self._own_style = None
            return after

        # A heading-style paragraph inside a table cell gets no heading mark. The cell text became '## 추진 배경' (a '## ' heading) —
        # HWP/HWPX do not treat it as a heading inside a cell either (Pinned by: test_office.py::TestOfficeReadingOrderAndListMarks::
        # test_heading_style_inside_a_table_cell_gets_no_heading_mark).
        # Body text longer than 120 characters with a heading style or outline level is not treated as a heading. The whole of it
        # became '## ' (Pinned by: test_office.py::
        # TestDocxListDepthCheckBoxesAndLongHeadings::test_long_paragraph_with_an_outline_level_is_not_a_heading). Line breaks (w:br)
        # are not considered (unlike HWP/HWPX, deliberate) — hand-inserted line breaks are common in cover titles and chapter titles,
        # and real headings fell to body text (test_title_and_heading_with_a_manual_line_break_stay_headings). Line breaks in heading
        # text are joined with a space below.
        is_body = self._grids or len(text) > _HEADING_MAX_CHARS
        heading = None if is_body else self._heading_level(paragraph, style)
        # In a cell of a layout box (`_render_table`) the paragraph is written as in any cell, and remembers the heading it is
        # for when the box is unfolded (`markdown.CellHeading`)
        in_box = self._box_cells is not None and len(self._grids) == 1 and len(text) <= _HEADING_MAX_CHARS
        box_heading = (self._heading_level(paragraph, style) if in_box and not is_placeholder_only(text) else None) or 0
        title = resolve_inline(marked, emphasis=False).strip() if box_heading and self.inline is not None else text
        # A heading-style paragraph (or one with an outline level) holding nothing but a picture is no heading: its number is
        # counted above, but neither the heading mark nor the number is written, as HWP/HWPX do (`_lists.is_placeholder_only`).
        # Taken for a heading, the picture became a block of its own under a bare '#' (or '# 1.')
        # (Pinned by: test_office.py::TestDocxHeadingHoldingOnlyAPicture).
        picture_only = bool(heading) and is_placeholder_only(text)
        if self.inline is not None:
            # A heading keeps its links but is not emphasized — the heading styles are bold themselves, and a title typed in bold
            # is a heading, not an emphasis. Bold or italic over a whole paragraph (a label line, a header cell) is how the
            # paragraph is styled and is left unmarked (`_inline.resolve_inline`. Pinned by:
            # test_inline_formatting.py::TestDocxEmphasis::test_heading_is_not_emphasized, TestWholeBlocks).
            text = resolve_inline(marked, emphasis=not heading).strip()
        if (heading or box_heading) and self._part is self._main_part and not self._in_text_box:
            self.styled_heading = True
        if picture_only:
            self._list_items.clear()
            return [text, *after]
        if heading:
            self._list_items.clear()
            # A heading with an auto number keeps the number in front of the heading text (a bullet is dropped). Returning right at
            # the heading decision dropped the number, and the number was not counted either, so the following numbers shifted
            # (Pinned by: test_office.py::TestReportedGaps::test_docx_numbered_heading_keeps_its_number).
            number = (list_prefix or "").strip()
            number = "" if number == "-" else number.removeprefix("- ")
            return [f"{'#' * heading} {number + ' ' if number else ''}{' '.join(text.split())}", *after]
        # A `#` or a `>` typed at the start of a line of a paragraph that is no heading is text, as in a PDF, a Hangul document
        # and a slide (`markdown.escape_block_marks`): the comment of a command (`# Point to your OLS config`) came out as a
        # heading and `> 21 days` as a quote. Of 300 real documents, 5 hold such a line. Not in a cell: a row of a table is
        # one line that starts with `|`, or HTML, where a backslash is a backslash (Pinned by: test_docx_typed_marks.py).
        if not self._grids and ("#" in text or ">" in text):
            text = escape_block_marks(text)

        def written(block: str) -> str:
            """The paragraph as written here, remembering its heading in a layout box."""
            if not box_heading:
                return block
            number = (list_prefix or "").strip()
            number = "" if number == "-" else number.removeprefix("- ")
            return CellHeading.of(block, box_heading, f"{number + ' ' if number else ''}{' '.join(title.split())}")

        if not self._grids and self._box_cells is None and self._part is self._main_part and not self._in_text_box:
            self.last_paragraph = (paragraph, bool(list_prefix) or dropped or len(joined.pieces) > 1, marked, plain)
        if list_prefix:
            return [written(self._list_item_lines(list_prefix, text)), *after]

        # A paragraph with a hand-typed '- ' that is continuation text not closing the preceding items is emitted as a list line one
        # level below the remaining item. It came out at column 0 and read like a top-level item right after a deep item (Pinned by:
        # test_office.py::TestDocxListDepthCheckBoxesAndLongHeadings::
        # test_hand_typed_dash_paragraph_continuing_an_item_is_indented_under_it). '- ' lines joined by a line break (w:br) are each
        # indented as well and the other lines are left as they are (continuation lines of the preceding item). Deliberately only
        # '- ' and '* ' lines — for other lines `clean_text` removes the leading spaces (to prevent a code block), and Markdown does
        # not read them as a list anyway.
        self._close_list_items(self._paragraph_indent(paragraph, style) or 0)
        if self._list_items and not self._grids and _HAND_TYPED_ITEM.match(text):
            indent = "  " * (self._list_items[-1].depth + 1)
            lines = (line.strip() for line in text.split("\n"))
            text = "\n".join(indent + line if _HAND_TYPED_ITEM.match(line) else line for line in lines)
        return [written(text), *after]

    def _shows_text(self, text: str) -> bool:
        """Whether paragraph text as read (`_paragraph_text`) holds a character that cleaning keeps, the temporary link and
        emphasis marks left out."""
        plain = (plain_inline(text) if self.inline is not None else text).strip()
        # A letter, digit, punctuation mark or symbol is never removed: only text that starts otherwise is cleaned to tell
        return bool(plain) and (unicodedata.category(plain[0])[0] in "LNPS" or bool(clean_characters(plain).strip()))

    def _lower_count(self, text: str) -> int:
        """The characters of a piece of paragraph text as read that are certain to be written (`solid_length` without the
        temporary marks), one less when it starts with a mark or a Hangul vowel or final consonant: that one and the last
        character of the piece before may become one when the joined text is normalized, and the count must never be larger
        than the real one (`Extraction.count`)."""
        plain = plain_inline(text) if self.inline is not None else text
        first = plain.lstrip()[:1]
        joins_before = bool(first) and (unicodedata.category(first).startswith("M") or "ᅠ" <= first <= "ᇿ")
        return max(solid_length(plain) - joins_before, 0)

    def _past_the_cut(self, joined: _Joined, paragraph: etree._Element) -> bool:
        """Whether the text boxes, pasted shapes and WordArt of a paragraph of a chain held in the body are left unbuilt: the text
        counted, the text held and the boxes held are `_FAR_PAST_THE_LIMIT` past the limit already, and these go after all of
        them. Not counted toward the cut (`held_chars`), the boxes of a chain were all built and held: 30,000 links of two
        characters, each with a text box of 4,000, read 120 million characters in 7.4 s and 942 MB (Pinned by:
        test_office_revisions_and_numbering.py::TestDocxDeletedParagraphMarkChain::test_text_boxes_of_a_chain_stop_it_past_the_limit)."""
        limit = self._options.max_chars
        if limit is None or joined.paragraph is paragraph or self._grids or self._budget is not None \
                or self._part is not self._main_part:
            return False
        return self._extraction.chars + joined.after_chars > limit + _FAR_PAST_THE_LIMIT

    def held_chars(self) -> int:
        """Characters charged to the limit for the text of the paragraphs whose mark was deleted that are held until the
        paragraph they are joined to is read. The body counts them as they are read, so a chain of them far past the limit
        stops reading the body (`finish_joined`). Their text boxes, charts and SmartArt are not charged until the chain ends:
        they are written after the whole joined paragraph, so they never bring the cut into its text."""
        joined = self._joined
        return 0 if joined is None else joined.text_chars

    def chain_stops(self) -> bool:
        """Whether the body stops inside the chain of paragraphs whose mark was deleted it holds (`finish_joined`): its text is
        `_FAR_PAST_THE_LIMIT` past the limit, or its text boxes are and its text is too long for a heading. Read on to its end
        short of that, as the cut must be the front of the full text; text boxes are not built past the limit
        (`_past_the_cut`), so reading on costs the text of the links only."""
        joined, limit = self._joined, self._options.max_chars
        if joined is None or limit is None:
            return False
        counted = self._extraction.chars
        return counted > limit + _FAR_PAST_THE_LIMIT or (counted + joined.after_chars > limit + _FAR_PAST_THE_LIMIT
                                                         and joined.text_chars > _HEADING_MAX_CHARS)

    def holds_chain(self) -> bool:
        return self._joined is not None

    def held_box_chars(self) -> int:
        """Characters of the text boxes, charts and SmartArt held for the chain of paragraphs whose mark was deleted."""
        return 0 if self._joined is None else self._joined.after_chars

    def finish_joined(self) -> list[str]:
        """When the body stops inside a chain of paragraphs whose mark was deleted (`chain_stops`): the text held so far as the
        paragraph that ends the chain, which is read for its heading level and number only. Its own text, the links between and
        all the text boxes held are left out: they come after the text held, so what is written is the front of the full text,
        and the text held is too long for a heading, as the whole one is. Known accepted gap: whether bold or italic covers the
        whole paragraph, which then is left unmarked, is decided on the text held."""
        joined = self._joined
        if joined is None:
            return []
        end = joined.paragraph  # held because the block after it is a paragraph (`_render_paragraph`)
        while _is_deleted_paragraph(end) and (following := _neighbour_block(end, after=True)) is not None \
                and following.tag == _w("p"):
            end = following
        joined.paragraph = _neighbour_block(end, after=False)
        self._finishing = True
        try:
            return self.render_top_block(end)
        finally:
            self._finishing = False

    def _list_item_lines(self, prefix: str, text: str) -> str:
        """Text of a list-item paragraph. Lines separated by a line break (w:br) are not joined with spaces.

        Hand-typed sub-bullet lines were merged into one line and became a 600-character item (a real review request form). The first
        line is the item; a line starting with a bullet such as '- ', '* ', '·', '○' is an item one level down ('- ' is prepended if
        missing — for the same reason as `list_item_prefix`); the other lines are left as lines continuing the line before (leading
        spaces are removed by `clean_text` — the same as line breaks in a paragraph outside a list). Empty lines break the list, so
        they are dropped. Inside a cell the lines become `<br>` and sub-items are marked with `cell_level_mark` (Pinned by:
        test_office.py::TestDocxListDepthCheckBoxesAndLongHeadings::test_line_breaks_inside_a_list_item_keep_their_lines).
        """
        lines = [" ".join(line.split()) for line in text.split("\n") if line.strip()]
        if self._grids:
            sub = cell_level_mark(len(prefix) - len(prefix.lstrip("└─")) + 1)  # length of the level mark heading the item = level
        else:
            sub = " " * (len(prefix) - len(prefix.lstrip(" ")) + 2)

        rendered = [prefix + lines[0]]
        for line in lines[1:]:
            if _HAND_TYPED_ITEM.match(line):
                line = sub + line
            elif HAND_TYPED_BULLET.match(line):
                line = f"{sub}- {line}"
            rendered.append(line)
        return "\n".join(rendered)

    def _after_drop_cap(self, paragraph: etree._Element, text: str) -> str:
        """If the paragraph right before is a drop cap, prepend its text to this paragraph's text.

        A drop cap (w:framePr whose w:dropCap is drop or margin) is stored as a separate paragraph holding only the first letter.
        Emitted separately, '올' and '해 우리 회사는 …' (one word split after its first letter) became different paragraphs
        (Pinned by: test_office.py::TestOfficeReadingOrderAndListMarks::test_drop_cap_is_joined_to_the_paragraph_it_starts).
        """
        pending, self._drop_cap = self._drop_cap, None
        if pending is None or paragraph.getprevious() is not pending[0]:
            return text
        return pending[1] + text

    def _render_table(self, table: etree._Element) -> str | list[str]:
        """For a vertical merge, the continuation cells (vMerge continue) are counted and passed on as the row span of the starting
        cell. TableGrid renders by the same rules as the other formats — Markdown repeats only the text on every row and puts picture
        placeholders only in the top cell (Pinned by: test_office.py::TestReportedGaps::
        test_docx_picture_in_a_vertically_merged_cell_is_placed_once), an HTML table uses rowspan
        (test_docx_table_with_horizontal_and_vertical_merges_keeps_both_spans). Repeating the text of the cell above directly put the
        repeated value into the HTML table instead of a rowspan."""
        # (row, column, column span, whether it is a continuation cell, tc)
        cells: list[tuple[int, int, int, bool, etree._Element]] = []
        # A row deleted with Track Changes on (w:trPr/w:del) is not in the final version and is left out, as tracked deletions are
        # everywhere else; the rows left are numbered without it, so a merge whose start is kept and runs across it stays tied. Kept,
        # the struck-out row of a contract came out as a row of the final table (Pinned by: test_office_revisions_and_numbering.py::
        # TestDocxDeletedTableRow).
        # A merge that starts in a deleted row still covers the rows left below it: Word keeps a merged cell's content when a row
        # of it goes, and the cell spans what is left. Its first row left becomes its start, with the text of the deleted start
        # cell. Numbered without the deleted row and nothing more, its continuation cells were tied to the unrelated cell above
        # the deleted row and wrote that cell's text (`Seoul` for `Busan`), or, in the first row, came out empty (Pinned by:
        # test_office_revisions_and_numbering.py::TestDocxDeletedTableRow::test_merge_starting_in_a_deleted_row_keeps_its_text).
        # Start column → (column span, start cell) of the merges whose start lies in the deleted rows just read
        carried: dict[int, tuple[int, etree._Element]] = {}
        row_index = 0
        for row in _children(table, _w("tr")):
            deleted = _is_deleted_row(row)
            row_cells: list[tuple[int, int, int, bool, etree._Element]] = []
            # A span below 1 and a negative number of skipped columns are not used as they are: gridSpan="0" put the next cell on
            # the same column (its text was lost) and a negative value moved cells to the left of their row
            # (Pinned by: test_audit_office.py::TestDocxGridSpanBelowOne).
            col = max(_int_attr(row.find(f"{_w('trPr')}/{_w('gridBefore')}"), 0), 0)
            for cell in _children(row, _w("tc")):
                properties = cell.find(_w("tcPr"))
                span = max(_int_attr(properties.find(_w("gridSpan")) if properties is not None else None, 1), 1)
                # A continuation cell of the legacy horizontal merge (w:hMerge) is added to the column span of the cell before it.
                # Kept separate, the merge became an empty cell (Pinned by:
                # test_office.py::TestDocxStruckDeletedAndSymbolRuns::test_legacy_horizontal_merge_extends_the_starting_cell).
                merge = properties.find(_w("hMerge")) if properties is not None else None
                if merge is not None and merge.get(_w("val"), "continue") == "continue" and row_cells:
                    row_cells[-1] = (*row_cells[-1][:2], row_cells[-1][2] + span, *row_cells[-1][3:])
                    col += span
                    continue
                merge = properties.find(_w("vMerge")) if properties is not None else None
                row_cells.append((row_index, col, span, merge is not None and merge.get(_w("val"), "continue") == "continue", cell))
                col += span
            if deleted:
                # A merge carried on is one this row continues over any of its columns; one this row starts is carried from here
                still: dict[int, tuple[int, etree._Element]] = {}
                for _, col, span, continues, cell in row_cells:
                    found = _carried_over(carried, col, span) if continues else None
                    if found is not None:
                        still[found[0]] = found[1]
                    elif not continues and _starts_merge(cell):
                        still[col] = (span, cell)
                carried = still
                continue
            for _, col, span, continues, cell in row_cells:
                # The first row left of a merge carried from deleted rows starts it with the deleted start cell's text, at the
                # same width or another: tied to the row above the deleted rows, a cell of another width took the text of the
                # unrelated cell there (Pinned by: test_office_revisions_and_numbering.py::TestDocxDeletedTableRow::
                # test_merge_starting_in_a_deleted_row_keeps_its_text_at_another_width)
                found = _carried_over(carried, col, span) if continues else None
                cells.append((row_index, col, span, False, found[1][1]) if found is not None
                             else (row_index, col, span, continues, cell))
            carried = {}
            row_index += 1

        # A continuation cell with no cell above any of its columns (in the first row, or below the columns a row skips with
        # w:gridBefore) continues no merge and is an ordinary cell. It took the text of the missing cell above (none), so its own
        # text was lost without a warning — a column of such cells vanished with its text (Pinned by:
        # test_office.py::TestMergeFlagsWithoutAStartingCell).
        cells = _orphans_made_ordinary(cells)

        # Continuation cells are tied into a row span only when they are as wide as the starting cell. Tying cells of a different
        # width made the span go down at the starting cell's width and cover the neighbouring cell
        # (test_docx_vertical_merge_whose_width_changes_keeps_the_neighbour_cell). A cell that could not be tied repeats the text of
        # the cell above, looked up by the columns that cell covers (`_text_above`).
        grid = TableGrid()
        # The top-level table checks the character limit while reading its cells (`_notation.TableBudget`). The text of an inner table
        # is not counted as cell text of the outer table (it undercounts). A header or footer table is checked against its own
        # characters only: headers are read after the body but written before it, so with the body's characters charged to it a
        # header table stopped after its first row and the text returned was not the front of the full conversion (Pinned by:
        # test_office_table_char_limit.py::TestCharacterLimitInsideOneTable::
        # test_header_table_is_not_cut_by_the_characters_of_the_body). Left unchecked, a header table of 200,000 rows was rendered to
        # the end (39 s) — its text is part of the output, so a table that passes the limit alone is over wherever it is written
        # (Pinned by: test_office_table_char_limit.py::TestCharacterLimitInsideOneTable::
        # test_header_table_longer_than_the_limit_stops_reading_rows).
        budget = None if self._grids else TableBudget(self._extraction if self._part is self._main_part else Extraction(), self._options)
        outer = self._grids[-1] if self._grids else None
        # A table of the body with one cell in every row is a layout box, written as paragraphs: the paragraphs of its cells
        # are kept as they are read, so that one in a heading style is written as a heading (`TableGrid.unfolded`). In the
        # text of a cell it was a line among lines, and a title the author had marked as one came out as text.
        box = table is self._top_table and bool(cells) and all(col == 0 and not continues for _, col, _, continues, _ in cells) \
            and len({row for row, *_ in cells}) == len(cells)
        self._top_table = None
        # (a table inside a cell of the box is not one: the box's own paragraphs are taken up again after it)
        outer_box, box_cells = self._box_cells, [] if box else None
        self._box_cells = box_cells
        self._grids.append(grid)
        if budget is not None:
            saved, self._budget = self._budget, budget
        try:
            self._place_cells(grid, cells, budget)
        finally:
            self._grids.pop()
            self._box_cells = outer_box
            if budget is not None:
                self._budget = saved
        # A table inside a table is rendered in place by the outer table
        # (Pinned by: test_quality.py::test_docx_nested_table_keeps_its_rows_and_columns).
        if outer is not None:
            return outer.embed(grid)
        rendered = grid.render(room=budget.room if budget is not None else None)
        self.omitted_rows += grid.omitted_rows()
        return grid.unfolded(rendered, box_cells) if box_cells is not None else rendered

    def _place_cells(self, grid: TableGrid, cells: list[tuple[int, int, int, bool, etree._Element]],
                     budget: TableBudget | None) -> None:
        """Once `budget` says the limit is exceeded, the remaining cells are not read — the document is over the limit anyway, so the
        character-count verdict is the same."""
        continuing = {(row, col): span for row, col, span, is_continuation, _ in cells if is_continuation}
        # (row, column) → text shown in that cell (copy_below). A continuation cell has that of the cell right above
        shown: dict[tuple[int, int], str] = {}
        # Row → the start columns, end columns and shown texts of its cells read so far, in column order (`_text_above`)
        placed: dict[int, tuple[list[int], list[int], list[str]]] = {}
        for row, col, span, is_continuation, cell in cells:
            if is_continuation:
                # A covered cell is inside the table too — the last row is not removed even when all of it is covered (TableGrid.reach)
                grid.reach(row, col)
                if (row, col) not in shown:
                    shown[row, col] = _text_above(placed.get(row - 1), col, span)
                    grid.place(row, col, shown[row, col], col_span=span)
                    if budget is not None:
                        # Only takes up the slot. The copy of the upper cell's text is not counted (it undercounts); the drawing
                        # stops writing copies at the limit (`TableBudget.room`)
                        budget.add(row, col, "", col_span=span)
                _note_placed(placed, row, col, span, shown[row, col])
                continue

            text = self._cell_text(cell)
            row_span = 1
            shown[row, col] = copy_below(text)
            _note_placed(placed, row, col, span, shown[row, col])
            while continuing.get((row + row_span, col)) == span:
                shown[row + row_span, col] = shown[row, col]
                row_span += 1
            row_span, span = grid.place(row, col, text, row_span=row_span, col_span=span)
            if budget is not None and budget.add(row, col, text, row_span=row_span, col_span=span):
                break

    def _cell_text(self, cell: etree._Element) -> str:
        # A table inside a table comes back as a placeholder handed to the outer table (`_render_table`). List levels inside a cell
        # are counted per cell. The cell text is counted by the table budget once it is read, so what its imported content,
        # SmartArt and charts charged to the characters written since the last count is given back then (`_room`). What they
        # wrote inside a table nested in the cell is not in that text and stays in `_nested_written` (`_far_past_the_limit`).
        pending, direct = self._pending, self._direct_pending
        try:
            with self._own_lists():
                lines = [line for element in _children(cell, *_BLOCK_TAGS) for line in self.render_block(element)]
        finally:
            self._pending, self._direct_pending = pending, direct
        lines = [line for line in lines if line.strip()]
        if self._box_cells is not None and len(self._grids) == 1:
            self._box_cells.append(lines)
        return "\n".join(lines)

    def image_marker(self, element: etree._Element) -> str:
        """Register the image part referenced by a:blip (r:embed) / v:imagedata (r:id). Relationships of other parts such as headers
        are skipped. An OLE object (w:object) gets its preview picture, or a placeholder if that cannot be registered (`_ole_marker`)."""
        if element.tag == _w("object"):
            return self._ole_marker(element)
        blob = self._image_blob(element)
        if not blob:
            return ""
        return f" {self._extraction.add_image(blob, alt=_drawing_alt(element))} "

    def _image_blob(self, element: etree._Element) -> bytes | None:
        """Bytes of the picture a:blip (r:embed) / v:imagedata (r:id) points at in the part being read. None when pictures are not
        extracted, the picture is only linked or its relationship is broken."""
        if not self._options.extract_images:
            return None
        rel_id = element.get(f"{{{_R}}}embed") or element.get(f"{{{_R}}}id")
        part = self._part.related_parts.get(rel_id) if rel_id else None
        return getattr(part, "blob", None) or None

    def _written_notes(self) -> set[tuple[str, str]]:
        """The notes (kind, id) that will have content below the body (`_NoteLabels`). Decided with the same walk that writes the
        notes (`_paragraph_text` over the paragraphs `_note_block` reads), with a probe in place of the picture registration: an
        OLE object (its preview or placeholder) and, when pictures are extracted, a picture that can be read count as content.
        Deleted, moved-away and hidden content, compatibility copies and objects that are not OLE objects (an ActiveX control)
        therefore count exactly when they are written — searched for separately, they left a mark with no definition (Pinned by:
        test_office_symbols_fields_notes.py::TestDocxNoteReferenceWithoutContent,
        test_office_robustness.py::TestDocxNoteWithOnlyUnwrittenContent)."""
        def probe(element: etree._Element) -> str:
            if element.tag == _w("object"):
                return OLE_PLACEHOLDER
            return "picture" if self._image_blob(element) else ""

        written = set()
        for kind, (part, root) in self.note_parts.items():
            with self.in_part(part):
                for note in root.iterchildren(_w(kind)):
                    paragraphs = (paragraph for paragraph in note.iter(_w("p")) if not _inside_fallback(paragraph))
                    if any(_paragraph_text(paragraph, None, probe).strip() for paragraph in paragraphs):
                        written.add((kind, note.get(_w("id"), "")))
        return written

    def _ole_marker(self, element: etree._Element) -> str:
        """Preview picture (v:imagedata / a:blip) of an OLE object (a pasted Excel sheet or document). When image extraction is off or
        there is no preview, `[OLE object]` is left and counted, as for HWP/HWPX. It vanished with neither a trace nor a warning
        (Pinned by: test_office_chart_units_and_ole.py::TestOfficeOleObjectPlaceholders). The object's content is not read,
        except an equation's (Equation Editor 3.0, MathType), which is written as LaTeX like an Office equation
        (`_mtef`; Pinned by: test_mtef.py::TestInDocuments)."""
        latex = self._ole_equation(element)
        if latex:
            return f" ${latex}$ "
        preview = next(element.iter(f"{{{_A}}}blip", f"{{{_V}}}imagedata"), None)
        marker = self.image_marker(preview) if preview is not None else ""
        if marker.strip():
            return marker
        self.unread_ole += 1
        return f" {OLE_PLACEHOLDER} "

    def _ole_equation(self, element: etree._Element) -> str | None:
        """The LaTeX of an equation object (o:OLEObject or w:objectEmbed whose ProgID is an equation's), or None."""
        embedded = next(element.iter(f"{{{_O}}}OLEObject", _w("objectEmbed")), None)
        if embedded is None or not is_equation(embedded.get("ProgID") or embedded.get(_w("progId"))):
            return None
        rel_id = embedded.get(f"{{{_R}}}id")
        part = self._part.related_parts.get(rel_id) if rel_id else None
        blob = getattr(part, "blob", None)
        if not blob:
            return None
        # read once per part: two thousand objects naming one part parsed it two thousand times (43 s for 39 KB)
        cached = part.__dict__.get("_converter_equation", False)
        if cached is False:
            cached = part.__dict__["_converter_equation"] = ole_equation_latex(blob)
        return charged(self._equation_budget, cached)

    def _object_block(self, element: etree._Element) -> str:
        """Chart (c:chart, cx:chart) or SmartArt (dgm:relIds) inside a paragraph → a separate block. An empty string if the part
        cannot be read."""
        attribute, render = _OBJECT_RENDERERS[element.tag]
        relation = element.get(f"{{{_R}}}{attribute}")
        part = self._part.related_parts.get(relation) if relation else None
        # A chart part is read once however many frames point at it, and its values are written at the first of them only; the
        # later frames give `[Chart] title` (the rule for ODF objects). The part was parsed and rendered again for every frame
        # (Pinned by: test_audit_office.py::TestChartPartReferencedByManyFrames).
        if part in self._chart_titles:
            return self._written(self._chart_titles[part])
        if render is render_smartart:
            return self._smartart_block(part)
        blob = getattr(part, "blob", None)
        root = parse_part(blob) if blob else None
        if root is None:
            return ""
        # Text boxes inside a chart (c:userShapes) are found through the chart part's relationships
        # (Pinned by: test_office_chart_units_and_ole.py::TestChartUserShapes).
        extra = {"text_boxes": related_text_boxes(part)} if render is render_chart else {}
        # The value rows of a chart stop once their text passes the characters the output can still take (`_room`). A chart in
        # a header, footer or note is checked against its own characters only, as a table there is (`_render_table`) (Pinned by:
        # test_office_table_char_limit.py::TestChartValuesPastTheLimit::test_docx_chart_stops_at_the_limit,
        # test_header_chart_is_not_cut_by_the_characters_of_the_body).
        extra["room"] = self._room()
        extra["warnings"] = self._extraction.warnings
        # Inside a table cell: a chart's value table is handed to the outer table (like a table inside a table). The Markdown table
        # text went into the cell and became a mess of `\|` and `<br>` (Pinned by: test_office_cells_and_notes.py::
        # TestDocxObjectsInsideTableCells).
        text = render(root, embedded_table(self._grids[-1]), **extra) if self._grids else render(root, **extra)
        # Remember the title line written at the first frame
        self._chart_titles[part] = text.split("\n", 1)[0]
        return self._written(text)

    def _smartart_block(self, part: object) -> str:
        """Text of a SmartArt data part. It is read and rendered once per part (once inside a table cell, where lower levels are
        shown with `cell_level_mark`, and once outside — Pinned by: test_office_cells_and_notes.py::
        TestDocxObjectsInsideTableCells); every frame still writes it, as every reference to an imported part does
        (`_chunk_blocks`). The part was parsed and rendered again for every frame, and once the output is past the character
        limit nothing more is written (`_cut_before_it`. Pinned by: test_office_table_char_limit.py::TestRepeatedContentPastTheLimit)."""
        if self._cut_before_it():
            return ""
        key = (part, bool(self._grids))
        if key not in self._smartart:
            blob = getattr(part, "blob", None)
            root = parse_part(blob) if blob else None
            self._smartart[key] = render_smartart(root, in_cell=bool(self._grids)) if root is not None else ""
        return self._written(self._smartart[key])

    def _paragraph_style(self, paragraph: etree._Element) -> _Style | None:
        style_ref = paragraph.find(f"{_w('pPr')}/{_w('pStyle')}")
        style_id = style_ref.get(_w("val")) if style_ref is not None else None
        return self._styles.get(style_id) if style_id else None

    def _paragraph_size(self, paragraph: etree._Element) -> int:
        """Paragraph font size (half-points): found from the paragraph style (the default paragraph style if there is none) by
        following basedOn; otherwise the document default."""
        style = self._paragraph_style(paragraph) or self._default_style
        seen = 0
        while style is not None and seen < 10:
            if style.size:
                return style.size
            style = self._styles.get(style.based_on) if style.based_on else None
            seen += 1
        return self._default_size

    def code_text(self, paragraph: etree._Element) -> tuple[str, bool, str] | None:
        """(style, whether its name says code, text with its spaces) of the paragraph last read when it is set in a style for code
        (`_code_styles`) and holds nothing but text, None for any other."""
        if self._own_style is None:
            return None
        style_id = self._own_style.style_id
        if style_id not in self._code_styles:
            self._code_styles[style_id] = code_style(style_id, lambda name: self._styles[name].based_on if name in self._styles else None,
                                                     lambda name: self._styles[name].name if name in self._styles else "")
        sure = self._code_styles[style_id]
        if sure is None or self._list_reference(paragraph, self._own_style)[0] is not None \
                or self._heading_level(paragraph, self._own_style) is not None:
            return None
        text = _plain_run_text(paragraph)
        return None if text is None else (style_id, sure, text)

    def _style_bold(self, style: _Style | None) -> bool | None:
        """Bold as the style gives it, following basedOn; None when no style of the chain says."""
        if style is None:
            return None
        if style.style_id in self._bold_styles:
            return self._bold_styles[style.style_id]
        found = self._bold_styles[style.style_id] = self._style_chain_bold(style)
        return found

    def _style_chain_bold(self, style: _Style | None) -> bool | None:
        seen = 0
        while style is not None and seen < 10:
            if style.bold is not None:
                return style.bold
            style = self._styles.get(style.based_on) if style.based_on else None
            seen += 1
        return None

    def heading_text(self, paragraph: _BodyParagraph, written: str) -> str:
        """The text of a paragraph of the body as a heading writes it: its links kept, not emphasized. The paragraph
        `written` as body text with no mark of emphasis, a strike or an escape is that text already (its bold over the
        whole of it is not written either), and is not read again."""
        if not _MARK_CHARACTERS.intersection(written):
            return " ".join(written.split())
        text = resolve_inline(paragraph[2], emphasis=False) if self.inline is not None else paragraph[2]
        return " ".join(text.split())

    def wholly_bold(self, paragraph: _BodyParagraph) -> bool:
        """Whether every character the paragraph shows is bold: as its run sets it, or else as its character style or its
        paragraph style gives it (`_look_headings`). Unlike emphasis (`_run_emphasis`) the styles are followed: a style of
        its own made bold is how a document without heading styles marks its titles. Text boxes are not its text."""
        element = paragraph[1]
        style_bold = self._style_bold(self._paragraph_style(element) or self._default_style) or False
        # what is not shown is not its text: a text box, tracked deletions, the place moved text came from, hidden runs
        wrapped = next(element.iter(_TEXT_BOX, *_UNSHOWN_WRAPPERS), None) is not None
        shown = False
        for text in element.iter(_W_T):
            if not (text.text or "").strip() or (wrapped and any(ancestor.tag == _TEXT_BOX or ancestor.tag in _UNSHOWN_WRAPPERS
                                                                 for ancestor in _ancestors_below(text, element))):
                continue
            properties = text.getparent().find(_w("rPr"))
            if properties is not None and _is_on(properties.find(_w("vanish"))):
                continue
            direct = properties.find(_w("b")) if properties is not None else None
            if direct is not None:
                bold = _is_on(direct)
            else:
                named = properties.find(_w("rStyle")) if properties is not None else None
                own = self._style_bold(self._styles.get(named.get(_w("val"), ""))) if named is not None else None
                bold = style_bold if own is None else own
            if not bold:
                return False
            shown = True
        return shown

    def _heading_level(self, paragraph: etree._Element, style: _Style | None) -> int | None:
        direct = paragraph.find(f"{_w('pPr')}/{_w('outlineLvl')}")
        if direct is not None:
            return _outline_to_heading(_int_attr(direct, 9))

        # Apple Pages names its first heading level 'Heading' (then 'Heading 2', 'Heading 3'). Only the paragraph's own style is
        # taken by that name: in LibreOffice 'Heading' is the parent of Title, Subtitle and Contents Heading, and followed through
        # basedOn it made every subtitle a heading (Pinned by: test_office.py::TestOfficeReadingOrderAndListMarks::
        # test_heading_style_of_apple_pages_is_a_heading_but_not_its_children)
        if style is not None and style.name.strip().lower() == "heading" and style.outline_level is None:
            return 1
        seen = 0
        while style is not None and seen < 10:
            match = _HEADING_NAME.match(style.name.strip())
            if match:
                return min(int(match.group(1)), 6)
            if style.name.strip().lower() in _TITLE_NAMES:
                return 1
            if style.outline_level is not None:
                return _outline_to_heading(style.outline_level)
            style = self._styles.get(style.based_on) if style.based_on else None
            seen += 1
        return None

    def _list_reference(self, paragraph: etree._Element, style: _Style | None) -> tuple[str | None, int]:
        """Numbered list (numId) and level of a paragraph. What is written directly on the paragraph comes first; otherwise the style's.

        If the paragraph's w:numPr has only a level (ilvl) and no numId, the list is the style's and the level the paragraph's
        (Pinned by: test_office.py::TestDocxNumbering::test_list_level_without_a_list_id_takes_the_list_of_the_paragraph_style).
        The numbering of a style is looked up through the inherited styles (basedOn) as well. The level of a style's numbering is not
        the ilvl written on the style but the level in the number definition that points at that style (w:lvl/w:pStyle) (Word's
        heading numbering). Without that lookup the number is dropped and the following numbers shift
        (Pinned by: test_office.py::TestDocxNumbering::test_style_numbering_is_inherited_through_based_on).
        """
        num_pr = paragraph.find(f"{_w('pPr')}/{_w('numPr')}")
        num_id_element = num_pr.find(_w("numId")) if num_pr is not None else None
        if num_id_element is not None:
            return num_id_element.get(_w("val")), _int_attr(num_pr.find(_w("ilvl")), 0)
        direct_level = num_pr.find(_w("ilvl")) if num_pr is not None else None

        # The list is that of the nearest style that names one; the level is that of the nearest style that has one, from the
        # paragraph's own style up to that style — a style has the level a number level binds to it (w:lvl/w:pStyle), else
        # the one its own numPr writes. A style based on a numbered one usually writes only its level (`<w:ilvl w:val="1"/>`,
        # the list inherited): looked up with the id of the style that named the list, every such heading was counted at
        # that style's level, so '2.1 Evaluation' under '2 Another heading' came out as '3 Evaluation' and the headings after
        # it counted on from there (Pinned by: test_office.py::TestDocxNumbering::test_level_of_a_style_based_on_a_numbered_style).
        derived: list[_Style] = []
        seen = 0
        while style is not None and seen < 10:
            if style.num_id:
                number_list = self._number_lists.get(style.num_id)
                bound = number_list.style_levels if number_list else {}
                level = next((bound.get(nearer.style_id, nearer.ilvl) for nearer in (*derived, style)
                              if nearer.style_id in bound or nearer.ilvl is not None), 0)
                return style.num_id, _int_attr(direct_level, level)
            derived.append(style)
            # A level that names a style with no numPr of its own (w:lvl/w:pStyle, ECMA-376 17.9.23) does not number it
            # (**deliberate**): real documents keep such links after the numbering was switched off (Heading 1 named by a level of
            # a heading numbering since removed), and numbered by it, `서론` came out as `# 1. 서론` and the list sharing the
            # definition skipped the numbers taken. Known accepted gap: a document that relies on such a link alone loses those
            # numbers (Pinned by: test_office.py::TestDocxNumbering::test_style_named_only_by_a_numbering_level_stays_unnumbered)
            style = self._styles.get(style.based_on) if style.based_on else None
            seen += 1
        return None, 0

    def _numbering(self, num_id: str, number_list: _NumberList) -> Numbering:
        """Counter of a numbered list. Lists pointing at the same number definition (abstractNum) share one counter and count on.

        Word restarts a level only when a list with a start-number override (startOverride) first appears. With a separate counter per
        numId, lists without an override restarted from 1 as well
        (Pinned by: test_office.py::TestDocxNumbering::test_lists_sharing_a_definition_continue_counting_until_a_start_override).
        The number text and number format are swapped in per paragraph for those of its list (w:num) — a list that overrides a level
        definition wholesale (w:lvlOverride/w:lvl) shares only the counter and keeps its own look. The start number is left at the
        value already reflected in the counter
        (Pinned by: test_office.py::TestDocxNumbering::test_level_override_with_its_own_definition_replaces_the_level).
        The start of a level with a start override is that list's own: kept in the shared definition, it became the start of that
        level for every list after it, so the sub-items of the first list under a later item began at `c)`, the override of
        another list (Pinned by: test_office.py::TestDocxNumbering::test_start_override_of_one_list_is_not_the_start_of_another).
        """
        abstract_id = number_list.abstract_id
        if abstract_id not in self._numberings:
            self._numberings[abstract_id] = Numbering(_number_levels(number_list.levels), mark="%")
            self._base_starts[abstract_id] = [level.start for level in self._numberings[abstract_id].levels]
        numbering = self._numberings[abstract_id]
        numbering.levels = [replace(own, start=number_list.restarts.get(index, base))
                            for index, (own, base) in enumerate(zip(_number_levels(number_list.levels),
                                                                    self._base_starts[abstract_id], strict=True))]
        if num_id not in self._started_lists:
            self._started_lists.add(num_id)
            for level in number_list.restarts:
                for restarted in [key for key in numbering.counters if key >= level]:
                    del numbering.counters[restarted]
        return numbering

    def _list_prefix(self, paragraph: etree._Element, style: _Style | None) -> str | None:
        num_id, ilvl = self._list_reference(paragraph, style)
        if not num_id or num_id == "0":
            return None
        # When there is no number definition (no numbering.xml, no w:num matching the numId) or the level is not in the definition,
        # Word draws no number. It was treated as a bullet and an ordinary paragraph became a `- ` item (Pinned by:
        # test_office_revisions_and_numbering.py::TestDocxNumberReferenceWithoutADefinition).
        number_list = self._number_lists.get(num_id)
        ilvl = min(max(ilvl, 0), 8)
        if number_list is None or ilvl not in number_list.levels:
            return None

        # The number format is taken from the actual level (ilvl) of the number definition; the indentation also reflects the level
        # in the style name.
        depth = ilvl
        level_match = _LIST_STYLE_LEVEL.match(style.name.strip()) if style is not None else None
        if level_match:
            depth = min(max(depth, int(level_match.group(1)) - 1), 8)

        depth = self._list_depth(num_id, depth, self._paragraph_indent(paragraph, style, number_list, ilvl))
        # Leading spaces of a line inside a cell are removed when the table is built (`markdown._clean_cell`). The level is marked
        # with `└ ` / `└─ ` as in HWP/HWPX (Pinned by:
        # test_office.py::TestDocxListDepthCheckBoxesAndLongHeadings::test_list_levels_inside_a_table_cell_are_marked_like_hwp).
        indent = cell_level_mark(depth) if self._grids else "  " * depth

        # Bullet and no-number levels pass through the counter too, so that deeper levels restart from 1. Skipping them made a number
        # under a bullet item continue from the number of the earlier item (Pinned by: test_office.py::TestDocxNumbering::
        # test_bullet_at_a_shallower_level_restarts_the_deeper_numbers).
        number_format = number_list.levels[ilvl][0]
        number = self._numbering(num_id, number_list).advance(ilvl)
        if number_format == "bullet":
            return f"{indent}- "
        # A no-number level (numFmt none) has an empty number for that level (`format_number` "NONE"), so when nothing remains in
        # the number text it is an unmarked paragraph. It was treated as a bullet and an explanatory paragraph under a number became
        # a `- ` item (Pinned by: test_office.py::TestDocxNumbering::
        # test_level_without_a_number_format_is_a_plain_paragraph).
        if not number:
            return None
        return f"{indent}{number} " if self._grids else list_item_prefix(number, depth)

    def _list_depth(self, num_id: str, depth: int, indent: int | None) -> int:
        """Output level of a list item. While the same list (numId) continues it is the level counted from ilvl as is (shifted by
        the same amount as the preceding item); where the list changes, the item is slotted in among the preceding items by its
        on-screen indent: the same level as a preceding item with the same indent, one level below it for a more indented item.

        A document that builds sub-items as a different numbered list (bullet items of numId2 under '1.1 지표명' (indicator name) of
        numId1) has ilvl 0 on those items, so they came out as top-level items and the hierarchy seen in Word was lost (real
        agreement proposals and review request forms. Pinned by: test_office.py::
        TestDocxListDepthCheckBoxesAndLongHeadings::test_item_of_another_list_nests_under_the_item_it_is_indented_from).
        Within one list the indent is not consulted, so the output of a single list does not change. If the indent is written
        nowhere, only the level is used.

        A list that comes back beside an item of another list with the same indent returns to the offset that list used before (it
        never gets deeper than the item beside it). Merely inheriting the level of the item beside it made a numbered list and a
        bullet list alternating at the same indent get one level deeper with every chapter (Pinned by:
        test_alternating_lists_at_the_same_indent_do_not_staircase).
        """
        items = self._list_items
        previous = items[-1] if items else None
        while indent is not None and items and items[-1].indent is not None and items[-1].indent > indent + _INDENT_TOLERANCE:
            items.pop()
        anchor = items[-1] if items and items[-1].indent is not None and indent is not None else None
        is_beside = anchor is not None and abs(anchor.indent - indent) <= _INDENT_TOLERANCE

        shown = depth
        if previous is not None and previous.num_id == num_id:
            shown = depth + previous.offset
        elif is_beside and num_id in self._list_offsets:
            shown = min(depth + self._list_offsets[num_id], anchor.depth)
        elif anchor is not None:
            shown = anchor.depth if is_beside else anchor.depth + 1
        shown = min(max(shown, 0), 8)

        if is_beside:
            items.pop()
        items.append(_ListItem(num_id, indent, shown, shown - depth))
        self._list_offsets[num_id] = shown - depth
        return shown

    def _close_list_items(self, indent: int) -> None:
        """Preceding items closed by a non-list paragraph: the items indented further than that paragraph. A paragraph indented to
        line up with an item's text is continuation text of that item and does not close it — closing it moved the next sub-item up a
        level (hand-typed '- …' paragraphs in real documents). Body text at the margin closes everything
        (Pinned by: test_office.py::TestDocxListDepthCheckBoxesAndLongHeadings::
        test_indentation_counts_the_paragraph_and_style_indents_and_body_text_ends_the_nesting). An item with indent 0 is closed by a
        margin paragraph too — compared by indent it could not be closed, and a hand-typed '- ' paragraph at the margin became an item
        under it (Pinned by: test_margin_dash_paragraph_after_a_list_without_indent_stays_at_column_0)."""
        items = self._list_items
        if indent <= 0:
            items.clear()
        while items and (items[-1].indent is None or items[-1].indent > indent + _INDENT_TOLERANCE):
            items.pop()

    def _paragraph_indent(self, paragraph: etree._Element, style: _Style | None, number_list: _NumberList | None = None,
                          ilvl: int = 0) -> int | None:
        """On-screen left indent of a paragraph (twips). Each attribute is overridden in the order style (inherited ones first) →
        number level definition → paragraph. A character-unit value (leftChars), when not 0, takes precedence — documents in which
        the paragraph's leftChars="0" turns off the leftChars of the List Paragraph style are common. None if it is written nowhere."""
        chain = []
        while style is not None and len(chain) < 10:
            chain.append(style.indent)
            style = self._styles.get(style.based_on) if style.based_on else None

        values: dict[str, int] = {}
        for indent in reversed(chain):
            values.update(indent)
        if number_list is not None:
            values.update(number_list.indents.get(ilvl, {}))
        values.update(_indent_values(paragraph.find(f"{_w('pPr')}/{_w('ind')}")))
        if values.get("chars"):
            return values["chars"] * _TWIPS_PER_CHAR_HUNDREDTH
        return values.get("left")


# The readers of imported content (w:altChunk) are imported when a document holds some. Imported with this module, every DOCX
# loaded the HTML reader and BeautifulSoup for a part few documents have (Pinned by: test_converter.py::
# TestExtractorsImportedOnFirstUse::test_docx_does_not_load_the_readers_of_other_formats).
# They are imported under the lock every import on first use shares (`extractors.load`).
def _ancestors_below(element: etree._Element, top: etree._Element) -> Iterator[etree._Element]:
    """The ancestors of `element` up to `top`, without it."""
    for ancestor in element.iterancestors():
        if ancestor is top:
            return
        yield ancestor


def extract_html(data: bytes, options: ConvertOptions) -> Extraction:
    return load("opendockit.extractors.html").extract_html(data, options)


def extract_text(data: bytes, options: ConvertOptions) -> Extraction:
    return load("opendockit.extractors.text").extract_text(data, options)


def is_mhtml(data: bytes) -> bool:
    return load("opendockit.extractors._html_mail").is_mhtml(data)


def _open_main_part(data: bytes, warnings: list[str]) -> tuple[DocumentPart | None, Exception | None]:
    """The main part of the package, or None (with what opening raised) when there is no Word document in it: the package or its
    main part does not open, the main part is not a document part, or its root is not w:document. A w:document without w:body
    (optional in the schema) is an empty document, as a deck without a slide list is an empty deck: `extract_docx` gives it an
    empty body in memory. Both raised from inside the body walk (Pinned by: test_audit_office.py::TestDocxMainPartWithoutABody).

    A relationship without a Type is kept by python-docx, which opens the package as it is, and the parts looked up by type
    were not found behind it: the styles or the numbering were dropped without a word, and the headings and list items came
    out as plain text. One whose target has the content type of such a part takes that part's type, unless another
    relationship of the same part has it already (Pinned by: test_office_robustness.py::TestIncompleteRelationship::
    test_docx_relationship_without_a_type_takes_the_type_of_its_part)."""
    try:
        part = main_document_part(open_package(Package.open, data, warnings))
    except (PackageNotFoundError, KeyError, ValueError) as exc:
        return None, exc
    if not isinstance(part, DocumentPart):
        return None, None
    _type_untyped_relationships(part.package)
    if part.document.element.tag != _w("document"):
        return None, None
    return part, None


def _strict_main_part(data: bytes, warnings: list[str]) -> DocumentPart | None:
    """The main part of the Transitional copy of a Strict Open XML package (`_package.transitional_package`). Raises the advice to
    save the document again when even the copy holds no Word document."""
    try:
        part, _ = _open_main_part(transitional_package(data), warnings)
    except ZIP_MEMBER_ERRORS:
        part = None
    if part is None and has_password_protected_part(data):
        # A part the copy left out because it carries the ZIP password bit: corrupted as for a Transitional document, so the
        # converter reports the password, not advice to save again that the password stops (Pinned by:
        # test_office_revisions_and_numbering.py::TestStrictOpenXmlOfficeDocuments::test_password_protected_strict_docx_is_encrypted)
        raise CorruptedDocumentError("The DOCX document structure could not be read.")
    if part is None:
        raise UnsupportedFormatError("This Word document in the Strict Open XML format could not be read. "
                                     "Please save the file again in Word as 'Word Document (.docx)'.")
    return part


def extract_docx(data: bytes, options: ConvertOptions) -> Extraction:
    # If opening fails because of one part that is missing or is not XML, only that part is detached and the package is opened again
    # (`_package.open_package`, one warning).
    # A Strict Open XML document (`is_strict_package`) is read from its Transitional copy (`_strict_main_part`) without being
    # opened as it is first: opened, its main part is not found, and the attempt held, through what it raised, the package it
    # had opened with every part read, until the cycle collector let it go (a 170 MB picture: 533 MB against 352 MB for the
    # Transitional document, or a collection of the whole heap per document). Looking costs reading the package relationships,
    # a small part (Pinned by: test_office_revisions_and_numbering.py::TestStrictOpenXmlOfficeDocuments::
    # test_strict_package_is_not_opened_before_the_copy, test_transitional_document_is_not_copied).
    # A package that names a main part with both types is opened as it is, since python-docx follows the Transitional one, and
    # read from its copy when that finds no Word document there (a part in Strict names is none): taken as Strict, a
    # Transitional document that also gave a part the Strict type was refused; taken as Transitional, a Strict one that also
    # gave its document the Transitional type was corrupted (Pinned by: test_office_revisions_and_numbering.py::
    # TestStrictOpenXmlOfficeDocuments::test_transitional_document_with_a_strict_relationship_is_read_as_it_is,
    # test_strict_document_with_a_transitional_relationship_is_read_from_its_copy). Only such a package pays the cost above:
    # the package opened as it is stays until the cycle collector lets it go. Known accepted gap: when the Transitional
    # relationship comes first and names something else than the document, the copy follows it too and the document is refused.
    extraction = Extraction()
    warnings: list[str] = []
    strict, transitional = main_part_types(data)
    if strict and not transitional:
        part, error = _strict_main_part(data, warnings), None
    else:
        part, error = _open_main_part(data, warnings)
        if strict and part is None:
            warnings = []  # those of the package opened as it is
            part, error = _strict_main_part(data, warnings), None
    if part is None:
        raise CorruptedDocumentError("The DOCX document structure could not be read.") from error
    extraction.warnings.extend(warnings)
    document = part.document
    if document.element.body is None:
        etree.SubElement(document.element, _w("body"))
    # Each part that holds text is settled before anything is read of it: of alternate content the branch that is shown is left
    # to read (`settle_alternate_content`; Pinned by: test_office_alternate_content.py::TestDocxAlternateContent)
    settle_alternate_content(document.element.body)
    renderer = _DocxRenderer(document, options, extraction)
    _keep_filled_placeholders(document.element.body, renderer.placeholders)
    # The body is read paragraph by paragraph and table by table while counting characters. Once the limit is exceeded, the rest of
    # the body is not read.
    body: list[str] = []
    titles = TitlesByLook(renderer.wholly_bold)  # (`_look_headings`)
    listings = CodeParagraphs()
    # Paragraphs whose mark was deleted are held until the paragraph they are joined to is read, and their text is counted as
    # it is read (`held_chars`): counted only once written, a chain of them past the limit was read to its end (Pinned by:
    # test_office_revisions_and_numbering.py::TestDocxDeletedParagraphMarkChain::test_chain_past_the_limit_stops_reading).
    # Past the limit the chain is still read to its end, and stops only `_FAR_PAST_THE_LIMIT` further (`chain_stops`):
    # stopped at the limit, the paragraph ending the chain was joined straight onto the text read, so the cut text skipped the
    # links between ("Do sign the contract" for "Do not sign the contract.") and a joined text short of the heading length
    # became a heading the whole one is not (Pinned by: test_office_revisions_and_numbering.py::TestDocxDeletedParagraphMarkChain::
    # test_cut_text_is_the_front_of_the_full_text_at_every_limit).
    for element in _children(document.element.body, *_BLOCK_TAGS):
        held = renderer.held_chars()
        rendered = renderer.render_top_block(element)
        last = renderer.last_paragraph
        # (none once a heading style is seen: they would not be written)
        if rendered and last is not None and last[0] is element and not renderer.styled_heading:
            titles.add(len(body), (len(body), element, last[2]), last[3], last[1])
        written_chars = listings.paragraph(renderer.code_text(element) if element.tag == _W_P else None, rendered, len(body))
        body.extend(rendered)
        exceeded = extraction.count(written_chars + renderer.held_chars() - held, options)
        if renderer.holds_chain():
            if renderer.chain_stops():
                # The text boxes held are counted, as they are in the full text, whether the text held is past the limit or not
                extraction.count(renderer.held_box_chars(), options)
                body.extend(renderer.finish_joined())
                break
        elif exceeded and not listings.reads_on(extraction, options):
            break

    # A document with no heading style marks its titles by their look (Pinned by: test_docx_headings_by_look.py)
    if not renderer.styled_heading:
        for title in titles.titles:
            body[title[0]] = "## " + renderer.heading_text(title, body[title[0]])
    blocks = []
    written = 0  # characters of the text written so far (`solid_length`, never more than the real count): headers, body, footers
    if options.include_headers_footers:
        text, written = _header_footer_text(document, renderer, "header", options, written)
        blocks.append(text)
    listings.write(body, blocks)
    blocks.append(join_blocks(body))
    if options.include_headers_footers:
        blocks.append(_header_footer_text(document, renderer, "footer", options, written + extraction.chars)[0])
    if options.include_footnotes and renderer.notes.labels:
        blocks.append(_notes(document, renderer))
    blocks.append(_comments(document))
    if renderer.unread_chunks:
        extraction.warnings.append(f"{renderer.unread_chunks} imported content item(s) (altChunk: RTF, embedded Word documents, etc.) "
                                   "could not be converted.")
    if renderer.unread_ole:
        extraction.warnings.append(unread_ole_warning(renderer.unread_ole))
    if renderer.omitted_rows:
        extraction.warnings.append(omitted_rows_warning(renderer.omitted_rows))
    inserted, deleted = _open_changes(document.element.body)
    if inserted or deleted:
        extraction.warnings.append(f"The document has tracked changes that were neither accepted nor rejected ({inserted} insertion(s), {deleted} "
                                   "deletion(s)): the text is that with every change accepted.")

    extraction.metadata.update(core_properties(part.package))
    extraction.sections.append(Section(SectionKind.DOCUMENT, 1, join_blocks(blocks)))
    return extraction


def _even_and_odd_headers(document: object) -> bool:
    """Whether the settings part turns on even-page headers and footers (w:evenAndOddHeaders). Read from the part's bytes:
    python-docx `settings` asks a settings relationship that points back at the document part for its settings again, without
    end (`_package.related_part`; a missing or unreadable settings part is off)."""
    try:
        part = related_part(document.part, RT.SETTINGS)
    except KeyError:
        return False
    blob = getattr(part, "blob", None)
    root = parse_part(blob) if blob else None
    return root is not None and root.tag == _w("settings") and _is_on(root.find(_w("evenAndOddHeaders")))


def _header_footer_text(document: object, renderer: _DocxRenderer, kind: str, options: ConvertOptions,
                        written: int) -> tuple[str, int]:
    """(the text of the headers or footers of the document, `written` plus its characters). `written` is the number of
    characters of the text that comes before it in the output.

    Once the text written so far is over the character limit, the remaining parts are not rendered: the output is cut inside
    what is already there, whatever they hold. Each header table is checked against its own characters only
    (`_DocxRenderer.render_table`), so 40 header parts and 40 footer parts with a table just under the limit each were all
    rendered to the end (74 s; 2.5 s now). Only text that is kept is counted — a part whose text repeats an earlier one is
    dropped, and that is known only once it is rendered
    (Pinned by: test_office_table_char_limit.py::TestHeaderPartsPastTheLimit)."""
    seen: list[str] = []
    # A part referenced by several sections is rendered once. Rendering it per section and dropping the copies by their text kept
    # every copy whose text differed: a numbered paragraph counted on ('1. Company', '2. Company' …) and a picture was registered
    # once per section (Pinned by: test_audit_office.py::TestDocxHeaderSharedBySections).
    rendered: set[object] = set()
    # A first-page header shows only in a section with w:titlePg, an even-page one only with w:evenAndOddHeaders in the settings
    # (ECMA-376 17.10.1). Word keeps those parts when the option is unticked and never shows them again, and they were read as if
    # shown: 'Default header\n\nOld cover-page header\n\nBody'. A section without a header of a kind it shows inherits the one of
    # the section before it, whether that section shows it or not (Pinned by: test_audit_office.py::
    # TestDocxHeaderOfAPageKindThatIsOff).
    even_pages = _even_and_odd_headers(document)
    latest: dict[str, object] = {}  # kind attribute → the header of the last section that has its own
    for section in document.sections:
        title_page = _is_on(section._sectPr.find(_w("titlePg")))
        for attribute in _HEADER_FOOTER_KINDS[kind]:
            story = getattr(section, attribute)
            if not story.is_linked_to_previous:
                latest[attribute] = story
            if (attribute.startswith("first_page") and not title_page) or (attribute.startswith("even_page") and not even_pages):
                continue
            story = latest.get(attribute)
            if story is None:
                continue
            # A header detached because its part is missing (`_package.repair_package`, KeyError) and a reference without r:id
            # (python-docx InvalidXmlError, any of the default, first-page and even-page kinds) skip only that header. The reference
            # without r:id rejected the whole document as corrupted (Pinned by:
            # test_audit_office.py::TestDocxHeaderReferenceWithoutARelationship::test_only_that_header_is_skipped).
            try:
                part = story.part
            except (KeyError, InvalidXmlError):
                continue
            # A reference whose relationship points at a part that is not a header (a picture) has no content to read. Asking for
            # it raised AttributeError and rejected the whole document (Pinned by:
            # test_audit_office.py::TestDocxHeaderReferenceToAPartThatIsNotAHeader::test_only_that_header_is_skipped).
            element = getattr(part, "element", None)
            if element is None or part in rendered:
                continue
            if options.max_chars is not None and written > options.max_chars:
                return join_blocks(seen), written
            rendered.add(part)
            settle_alternate_content(element)
            _keep_filled_placeholders(element, renderer.placeholders)
            text = join_blocks(renderer.render_story(part, element))
            if text and text not in seen:
                seen.append(text)
                written += solid_length(text)
    return join_blocks(seen), written


def _notes(document: object, renderer: _DocxRenderer) -> str:
    """Content of the footnotes/endnotes referenced in the body (`renderer.notes`), in order of reference. Pictures are found through
    the relationships of the footnote part and registered — they were dropped with no placeholder (HWPX footnotes keep pictures.
    Pinned by: test_office_robustness.py::TestDocxFootnoteBoxesAndPictures::
    test_picture_in_a_footnote_is_registered_from_the_footnote_part)."""
    texts: dict[tuple[str, str], str] = {}
    for kind, (part, root) in renderer.note_parts.items():
        with renderer.in_part(part):
            for note in root.iterchildren(_w(kind)):
                # A note the body never references is not written, so it is not rendered either: its picture was registered as a
                # picture of the document with no placeholder anywhere (Pinned by: test_audit_office.py::
                # TestDocxFootnoteNobodyReferences::test_picture_in_an_unreferenced_footnote_is_not_registered).
                if (kind, note.get(_w("id"), "")) not in renderer.notes.labels:
                    continue
                body = " ".join(_note_block(block, renderer.image_marker, renderer.inline)
                                for block in _children(note, _w("p"), _w("tbl")))
                texts[kind, note.get(_w("id"), "")] = body.strip()
    return "\n".join(f"[^{label}]: {texts[ref]}" for ref, label in renderer.notes.labels.items() if texts.get(ref))


# Content type of a part that is looked up by its relationship type → that type (`_type_untyped_relationships`)
_TYPE_OF_CONTENT = {
    CT.WML_STYLES: RT.STYLES, CT.WML_NUMBERING: RT.NUMBERING, CT.WML_FOOTNOTES: RT.FOOTNOTES, CT.WML_ENDNOTES: RT.ENDNOTES,
    CT.WML_COMMENTS: RT.COMMENTS, CT.WML_SETTINGS: RT.SETTINGS, CT.WML_FONT_TABLE: RT.FONT_TABLE, CT.OFC_THEME: RT.THEME,
    CT.WML_WEB_SETTINGS: RT.WEB_SETTINGS,
}


def _type_untyped_relationships(package: object) -> None:
    """Give a relationship without a Type the type of the part it points at, when that part is one looked up by type
    (`_TYPE_OF_CONTENT`) and no other relationship of the same part has that type. Any other relationship without a Type
    (a picture, a header, found by its Id) is left as it is. Each part is visited once."""
    seen: set[int] = set()
    sources = [package]
    while sources:
        relationships = sources.pop().rels.values()
        types = {relationship.reltype for relationship in relationships}
        for relationship in relationships:
            if relationship.is_external:
                continue
            target = relationship.target_part
            missing = _TYPE_OF_CONTENT.get(target.content_type) if not relationship.reltype else None
            if missing is not None and missing not in types:
                relationship._reltype = missing  # fingerprinted in test_library_patches.py (RELIED_ON)
                types.add(missing)
            if id(target) not in seen:
                seen.add(id(target))
                sources.append(target)


def _note_parts(document: object, placeholders: dict[str, str]) -> dict[str, tuple[object, etree._Element]]:
    """Footnote and endnote parts: kind → (part, parsed root, with filled placeholders kept). An external relationship or a broken
    part skips only that set of notes. Even the body was rejected as a 'corrupted document' (same rule as charts and SmartArt.
    Pinned by: test_office.py::TestOneOddValueDoesNotRejectTheDocument::test_docx_broken_or_external_footnotes_part_keeps_the_body)."""
    found = {}
    for kind in ("footnote", "endnote"):
        part = next((rel.target_part for rel in document.part.rels.values()
                     if not rel.is_external and (rel.reltype or "").endswith(f"/{kind}s")), None)
        root = parse_part(part.blob) if part is not None else None
        if root is not None:
            settle_alternate_content(root)
            _keep_filled_placeholders(root, placeholders)
            found[kind] = (part, root)
    if found:
        _drop_custom_marks(document.element, found)
    return found


def _drop_custom_marks(body: etree._Element, note_parts: dict[str, tuple[object, etree._Element]]) -> None:
    """Take the custom mark (`_custom_mark`) off the start of the note it marks. Word writes that mark into the note as text where
    `w:footnoteRef` would stand, so it came out as '[^1]: * Estimated.'. Only a note without w:footnoteRef / w:endnoteRef whose
    first paragraph starts with exactly the mark text of its first reference, not followed by a letter or digit, loses it;
    a mark made of a symbol (w:sym) stays in the note, an accepted gap (Pinned by:
    test_office_symbols_fields_notes.py::TestDocxCustomNoteMark)."""
    marks: dict[tuple[str, str], str] = {}
    for reference in body.iter(_w("footnoteReference"), _w("endnoteReference")):
        mark = "".join(piece.text or "" for piece in _custom_mark(reference) if piece.tag == _w("t"))
        kind = "footnote" if reference.tag == _w("footnoteReference") else "endnote"
        if mark.strip():
            marks.setdefault((kind, reference.get(_w("id"), "")), mark.strip())
    if not marks:
        return
    for kind, (_part, root) in note_parts.items():
        for note in root.iterchildren(_w(kind)):
            mark = marks.get((kind, note.get(_w("id"), "")))
            paragraph = next(note.iter(_w("p")), None) if mark else None
            if paragraph is None or next(note.iter(_w("footnoteRef"), _w("endnoteRef")), None) is not None:
                continue
            taken: list[tuple[etree._Element, str]] = []  # (w:t, what is left of it once the mark is taken off)
            for piece in paragraph.iter(_w("t")):
                text = (piece.text or "") if taken else (piece.text or "").lstrip()
                if not text:
                    continue
                if mark.startswith(text):
                    taken.append((piece, ""))
                    mark = mark[len(text):]
                elif text.startswith(mark) and not text[len(mark):len(mark) + 1].isalnum():
                    # The mark ends where a word could: a note that does not repeat the mark 'a' kept 'bout' of 'about'
                    taken.append((piece, text[len(mark):]))
                    mark = ""
                else:
                    break
                if not mark:
                    break
            if not mark:
                for piece, rest in taken:
                    piece.text = rest


_W14_PARA_ID = "{http://schemas.microsoft.com/office/word/2010/wordml}paraId"
_W15 = "http://schemas.microsoft.com/office/word/2012/wordml"


def _comments(document: object) -> str:
    """Comments (word/comments.xml) in part order as `> Comment(author, on "range"): text` lines (`_notation.comment_line`). A reply
    (a comment with a paraIdParent in commentsExtended) is `> Reply(author): text`. Comments were dropped wholesale without a warning
    (Pinned by: test_office_comments.py::TestDocxComments). A broken or external part skips only the comments (same rule as
    footnotes). Of two relationships of one type the first is read (`_package.related_part`)."""
    related: dict[str, object] = {}
    for rel in document.part.rels.values():
        if not rel.is_external:
            related.setdefault((rel.reltype or "").rsplit("/", 1)[-1], rel.target_part)
    root = parse_part(related["comments"].blob) if "comments" in related else None
    if root is None:
        return ""
    settle_alternate_content(root)
    extended = parse_part(related["commentsExtended"].blob) if "commentsExtended" in related else None
    replies = {entry.get(f"{{{_W15}}}paraId") for entry in extended.iter(f"{{{_W15}}}commentEx")
               if entry.get(f"{{{_W15}}}paraIdParent")} if extended is not None else set()
    targets = _comment_targets(document.element.body)

    lines = []

    for comment in root.iterchildren(_w("comment")):
        paragraphs = [paragraph for paragraph in comment.iter(_w("p")) if not _inside_fallback(paragraph)]
        text = " ".join(_paragraph_text(paragraph, None) for paragraph in paragraphs)
        if not text.strip():
            continue
        reply = bool(paragraphs) and paragraphs[-1].get(_W14_PARA_ID) in replies
        target = "" if reply else targets.get(comment.get(_w("id"), ""), "")
        lines.append(comment_line(comment.get(_w("author"), ""), text, target, reply=reply))
    return "\n".join(lines)


# Wrappers whose content the body does not show (`_comment_targets`)
_UNSHOWN_WRAPPERS = frozenset((_w("del"), _w("moveFrom")))
# Tracked changes, and whether what they hold is in the final version (`_open_changes`)
_CHANGES = {_w("ins"): True, _w("moveTo"): True, _w("del"): False, _w("moveFrom"): False}


def _comment_targets(body: etree._Element) -> dict[str, str]:
    """Comment id → the body range the comment is attached to (the text from commentRangeStart to commentRangeEnd). Per range only
    as much as will be shown (`COMMENT_TARGET_MAX` + 1 characters) is collected, and a range that is full is not looked at again —
    even with many overlapping ranges, each text is not appended to every range. Empty text (`<w:t/>`) does not extend a range and
    is not scanned — with many ranges lacking an end mark, every empty text scanned them all, which took quadratic time (Pinned by:
    test_office_comments.py::TestDocxComments::test_many_open_ranges_over_empty_runs_take_linear_time). What the body does not show
    is left out, as in `_paragraph_text`: deleted text (w:del), the original position of moved text (w:moveFrom), hidden runs
    (w:vanish), deleted table rows (w:trPr/w:del) and compatibility copies (mc:Fallback) — the moved-away words were quoted as the
    commented range (Pinned by: test_office_comments.py::TestDocxComments::test_moved_away_and_hidden_text_is_not_part_of_the_range,
    test_office_revisions_and_numbering.py::TestDocxDeletedTableRow::test_text_of_a_deleted_row_is_not_quoted_as_a_commented_range)."""
    targets: dict[str, list[str]] = {}
    open_ranges: dict[str, int] = {}  # range being collected → number of characters collected
    clock_texts = _clock_field_texts(body)  # left out as in `_paragraph_text`
    fallback = 0  # depth inside compatibility copies: nothing in there counts, range marks included
    hidden = 0  # depth inside deleted, moved-away and hidden content: its text does not count, its range marks do

    for event, element in etree.iterwalk(body, events=("start", "end")):
        tag = element.tag
        if tag == f"{{{_MC}}}Fallback":
            fallback += 1 if event == "start" else -1
        elif (tag in _UNSHOWN_WRAPPERS or (tag == _w("r") and _is_on(element.find(_VANISH)))
              or (tag == _w("tr") and _is_deleted_row(element))):
            hidden += 1 if event == "start" else -1
        elif event != "start" or fallback:
            continue
        elif tag == _w("commentRangeStart"):
            comment_id = element.get(_w("id"), "")
            targets.setdefault(comment_id, [])
            open_ranges[comment_id] = 0
        elif tag == _w("commentRangeEnd"):
            open_ranges.pop(element.get(_w("id"), ""), None)
        elif tag in (_w("t"), _w("tab"), _w("br"), _w("p")) and open_ranges and not hidden and element not in clock_texts:
            piece = element.text or "" if tag == _w("t") else " "
            if not piece:
                continue
            for comment_id in list(open_ranges):
                targets[comment_id].append(piece)
                open_ranges[comment_id] += len(piece)
                if open_ranges[comment_id] > COMMENT_TARGET_MAX:
                    del open_ranges[comment_id]
    return {comment_id: "".join(pieces) for comment_id, pieces in targets.items()}


def _clock_field_texts(body: etree._Element) -> set[etree._Element]:
    """The text elements of the results of the DATE and TIME fields that `_paragraph_text` leaves out of a document LibreOffice
    converted (`_converted`), so that the range of a comment does not quote them: it held the day of the conversion (Pinned by:
    test_legacy.py::TestClockFields::test_a_commented_range_does_not_quote_a_date_field). Empty when the document is not one."""
    if not drops_clock_fields():
        return set()
    texts: set[etree._Element] = set()
    fields: list[tuple[str | None, list[str], list[bool]]] = []  # each open field: its lock, its instruction, [clock result]
    clock_results = 0  # open fields whose result is a clock's: counted, as the stack can be deep
    for element in body.iter(_w("fldChar"), _w("instrText"), _w("t"), _w("fldSimple")):
        tag = element.tag
        kind = element.get(_w("fldCharType")) if tag == _w("fldChar") else None
        if kind == "begin":
            fields.append((element.get(_w("fldLock")), [], []))
        elif tag == _w("instrText") and fields and not fields[-1][2]:
            fields[-1][1].append(element.text or "")
        elif kind == "separate" and fields and not fields[-1][2]:
            fields[-1][2].append(is_clock_field("".join(fields[-1][1]), fields[-1][0]))
            clock_results += fields[-1][2][0]
        elif kind == "end" and fields:
            clock_results -= fields.pop()[2] == [True]
        elif tag == _w("fldSimple") and is_clock_field(element.get(_w("instr"), ""), element.get(_w("fldLock"))):
            texts.update(element.iter(_w("t")))
        elif tag == _w("t") and clock_results:
            texts.add(element)
    return texts


def _open_changes(body: etree._Element) -> tuple[int, int]:
    """How many insertions and deletions of the body were neither accepted nor rejected: those that hold a text or a picture, and
    whole rows of a table; a moved text is one of each. A change of an end of a paragraph or of a format alone is none, and a
    compatibility copy (mc:Fallback) says its changes a second time.
    Pinned by: test_docx_open_changes.py"""
    counts = {True: 0, False: 0}
    for change in body.iter(*_CHANGES):
        if (change.getparent().tag == _w("trPr") or any(
                item.text or item.tag == _w("drawing") for item in change.iter(_w("t"), _w("delText"), _w("drawing")))) and not any(
                    ancestor.tag == f"{{{_MC}}}Fallback" for ancestor in change.iterancestors()):
            counts[_CHANGES[change.tag]] += 1
    return counts[True], counts[False]


def _is_deleted_row(row: etree._Element) -> bool:
    """A table row deleted with Track Changes on (w:trPr/w:del)."""
    return row.find(f"{_w('trPr')}/{_w('del')}") is not None


def _carried_over(carried: dict[int, tuple[int, etree._Element]], col: int, span: int
                  ) -> tuple[int, tuple[int, etree._Element]] | None:
    """The merge carried from deleted rows (start column → (span, start cell)) that covers any of the columns `col` to
    `col + span`, with its start column."""
    for start, (width, cell) in carried.items():
        if start < col + span and col < start + width:
            return start, (width, cell)
    return None


def _starts_merge(cell: etree._Element) -> bool:
    """Whether `cell` starts a vertical merge (w:vMerge w:val="restart")."""
    merge = cell.find(f"{_w('tcPr')}/{_w('vMerge')}")
    return merge is not None and merge.get(_w("val"), "continue") == "restart"


def _final_rows(table: etree._Element) -> list[etree._Element]:
    """The rows of `table` in the final version: those deleted with Track Changes on are left out (`_is_deleted_row`)."""
    return [row for row in _children(table, _w("tr")) if not _is_deleted_row(row)]


def _note_block(block: etree._Element, image_marker: Callable[[etree._Element], str], inline: _Inline | None = None) -> str:
    """A paragraph inside a footnote (including the paragraphs of text boxes in it) or a table → one line. A table puts ' / '
    between cells and '; ' between rows (`_notation.note_table`, same as HWP/HWPX). Joining all cell paragraphs with spaces produced
    '출처: 환경부 구분 값 A 10' (Pinned by: test_office_symbols_fields_notes.py::TestDocxTableInsideFootnote). The compatibility
    copy of a text box (the VML in mc:Fallback) is skipped as in the body (`_inside_fallback`) — the same text appeared twice
    (Pinned by: test_office_robustness.py::TestDocxFootnoteBoxesAndPictures::test_text_box_in_a_footnote_is_read_once)."""
    def text(container: etree._Element) -> str:
        # Links and emphasis are kept as in the body (sources are usually cited with a link in a footnote)
        return " ".join(" ".join(resolve_inline(_paragraph_text(p, None, image_marker, inline=inline)).split())
                        for p in container.iter(_w("p")) if not _inside_fallback(p))

    if block.tag == _w("tbl"):
        return note_table([text(cell) for cell in _children(row, _w("tc"))] for row in _final_rows(block))
    return text(block)


def _note_placed(placed: dict[int, tuple[list[int], list[int], list[str]]], row: int, col: int, span: int, text: str) -> None:
    """Record a cell of `row` (read in column order) with the text it shows, for the continuation cells of the next row."""
    starts, ends, texts = placed.setdefault(row, ([], [], []))
    starts.append(col)
    ends.append(col + span)
    texts.append(text)


def _text_above(above: tuple[list[int], list[int], list[str]] | None, col: int, span: int) -> str:
    """Text shown in the first cell of the row above that covers one of the columns `col` … `col + span - 1` ("" when none does),
    for a continuation cell that could not be tied into a row span.

    Looked up by the starting column only, a continuation under the second column of a two-column cell found nothing and came
    out empty, while the one under the first column repeated the text (Pinned by: test_office.py::TestReportedGaps::
    test_docx_continuations_under_every_column_of_a_wider_cell_repeat_its_text, test_docx_wider_continuation_repeats_the_first_cell_above_it).
    The cells above are found by bisecting their starts, as in `_orphans_made_ordinary`: a span is never walked column by column."""
    if above is None:
        return ""
    starts, ends, texts = above
    index = bisect_right(starts, col) - 1  # the last cell above that starts at or left of this cell's first column
    if index < 0 or ends[index] <= col:
        index += 1  # that one ends before this cell: the next one, when it starts under this cell
        if index >= len(starts) or starts[index] >= col + span:
            return ""
    return texts[index]


def _orphans_made_ordinary(cells: list[tuple[int, int, int, bool, etree._Element]]) -> list[tuple[int, int, int, bool, etree._Element]]:
    """`cells` with each continuation cell that has no cell above any of its columns turned into an ordinary cell. The cells of a
    row come in column order and do not overlap, so the columns a row fills are found by bisecting its starts — a span written
    in the file (gridSpan="1000000000") is never walked column by column."""
    starts: dict[int, list[int]] = {}
    ends: dict[int, list[int]] = {}
    for row, col, span, _, _ in cells:
        starts.setdefault(row, []).append(col)
        ends.setdefault(row, []).append(col + span)

    def filled_above(row: int, col: int, span: int) -> bool:
        above = starts.get(row - 1, [])
        last = bisect_left(above, col + span) - 1  # the last cell above that starts left of this cell's end
        return last >= 0 and ends[row - 1][last] > col

    return [(row, col, span, continues and filled_above(row, col, span), cell) for row, col, span, continues, cell in cells]
