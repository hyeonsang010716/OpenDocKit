"""PDF → Markdown, page by page.

The engine is pdfplumber (pdfminer.six, MIT). Six things that decide the quality are done here directly.

1. **Reading order**: uses the text-box flow order of pdfminer's layout analysis (LAParams). Sorting by y coordinate alone mixes the
   lines of the left and right columns in a two-column document. Two columns that still end up mixed line by line because of wide
   line spacing are put back by the position of their lines (`_read_columns_in_turn`). Conversely, where right-aligned lines between
   left lines (a chat transcript, speaker names) were read as a column, the order is put back to top → bottom
   (`_read_alternating_sides_in_turn`). A centred caption pushed behind a lower line in a single-column flow is moved up to its
   height (`_read_lone_lines_in_place`).
2. **Tables**: finds tables drawn with ruling lines, turns them into Markdown tables, and removes the characters of that area from
   the body (to avoid duplicates). A border around the whole page, an outer box that contains other tables, and a one-column box are
   layout, not tables, and are dropped.
3. **Paragraph recovery**: a PDF has no "paragraphs", only lines. A paragraph is split where the line gap is clearly wider than the
   document's usual line gap or where the font size changes. Line breaks inside a paragraph are kept as they are and not joined with
   a space (deliberate): Korean PDFs often break lines at character level ("파\n악합니다"), so joining with a space would split
   words. In Markdown a single line break stays in the same paragraph.
4. **Headings**: a short paragraph in a font clearly larger than the body is marked with `#`, `##`, `###`.
5. **Noise removal**: removes headers, footers and page numbers repeated over several pages, diagonal watermarks, and the copies of
   'fake bold' text drawn twice on top of itself.
6. **Rotated text**: text drawn rotated by 90 degrees within a page is taken out of the body lines, turned to its reading direction
   and placed at the end of the page.

The values entered into a fillable form (AcroForm) are not in the page content. Those a text or choice field draws are put among
the characters of the page (`_pdf_form_drawing`); the others are placed at the end of the page as 'field name: value'
(`_form_values`).

Images (`extract_images`): for an image page without characters (a scan) and a page whose characters were converted to outlines the
whole page is rendered with pypdfium2 and registered; for other pages the picture areas are. Turning them into text (OCR,
description) is done by describe.py.

Known limitations: a borderless table is recovered as a table only when its columns line up clearly; otherwise it becomes line-by-line
text. A vector chart (lines and shapes, not an image) on a page that has characters cannot be extracted as a picture.
"""

from collections import Counter
from collections.abc import Callable, Collection
from contextvars import ContextVar
import ctypes
from dataclasses import dataclass, field
from io import BytesIO
from itertools import count, islice
import logging
import math
import re
import statistics
import threading
import time

from pdfminer.pdfdocument import PDFDocument
from pdfminer.pdfparser import PDFParser
from pdfminer.pdftypes import (
    PDFObjRef,
    resolve1,
)
from pdfminer.utils import INF as _LAYOUT_INF
import pdfplumber
from pdfplumber.utils import extract_words
from pdfplumber.utils.exceptions import PdfminerException
from pdfplumber.utils.pdfinternals import resolve_and_decode
import pypdfium2 as pdfium
import pypdfium2.raw as pdfium_c

from opendockit._compat import sum
from opendockit._table_edits import page_words
from opendockit.exceptions import CorruptedDocumentError, DocumentTooLargeError, EncryptedDocumentError
from opendockit.extractors import _pdf_cross_reference
from opendockit.extractors._pdf_aligned_tables import _extract_aligned_tables
from opendockit.extractors._pdf_answer_columns import _extract_answer_columns
from opendockit.extractors._pdf_answers import _read_answers_with_questions
from opendockit.extractors._pdf_artifacts import (
    _LETTER_SHAPES_MIN,
    _chars_at_line_level,
    _CopyIndex,
    _has_undecodable_contents,
    _is_sideways,
    _is_tilted,
    _letter_shapes,
    _part_outside_cells,
    _rejoined_copy_lines,
    _sideways_paragraphs,
    _stamped,
    _text_chars_by_middle,
    _text_view,
    _text_without_artifacts,
    _tilted_paragraphs,
    _unmeasured,
    _view_box,
    _without_drawing_artifacts,
    _xobject_owners,
)
from opendockit.extractors._pdf_banded_tables import _extract_banded_tables, _join_parts_between_rules, _upright_rules
from opendockit.extractors._pdf_bidi import _PAGE_READING, _RIGHT_TO_LEFT, _number_set_apart, _page_reading
from opendockit.extractors._pdf_chars import (
    _drawn_text,
    _drop_cap,
    _fixed_pitch_text,
    _fixed_pitches,
    _gap_parts,
    _joined_late_initials,
    _letter_spaced_text,
    _letter_spacings,
    _raised_digits_unshown,
    _scripted_text,
    _small_digits,
    _text_from_chars,
    _word_places,
)
from opendockit.extractors._pdf_code import _as_typed, _drop_broken_listings, _fixed_fonts, _mark_code, _with_listings
from opendockit.extractors._pdf_continued_tables import _carry_table_headers, _join_ruled_header_lines
from opendockit.extractors._pdf_drawings import _named_figures, _open_strokes
from opendockit.extractors._pdf_figures import (
    _LITTLE_TEXT_CHARS,
    _figure_boxes,
    _has_outlined_rows,
    _is_scanned,
    _open_pdfium,
    _page_images,
    _page_picture,
    _PageRenderer,
    _pages_of_unread_pictures,
    _untrusted_text_layer_pages,
)
from opendockit.extractors._pdf_footnotes import _link_footnotes
import opendockit.extractors._pdf_form_drawing  # noqa: F401
from opendockit.extractors._pdf_forms import (
    _annotated_attachments,
    _form_values,
    _has_xfa,
    _list_removed_values,
    _named_attachments,
    _values_in_place,
)
from opendockit.extractors._pdf_formula_text import _FORMULAS
from opendockit.extractors._pdf_formulas import _WRITTEN, _PageOfFormulas, _with_its_formulas
from opendockit.extractors._pdf_glyph_repair import _Glyphs, _pdfium_glyphs, _repair_replacement_chars
from opendockit.extractors._pdf_group_headers import _join_group_headers
from opendockit.extractors._pdf_gutter_tables import _extract_gutter_tables
from opendockit.extractors._pdf_header_bands import _join_headers_between_rules, _may_be_a_header
from opendockit.extractors._pdf_heading_face import _face_of, _mark_lines_in_the_face_of_headings
from opendockit.extractors._pdf_labels_beside_cells import _join_labels_beside_cells
from opendockit.extractors._pdf_ledgers import _extract_ledgers
from opendockit.extractors._pdf_links import _attach_links
from opendockit.extractors._pdf_many_columns import _read_many_columns_in_turn, _set_columns_apart
from opendockit.extractors._pdf_margins import (
    _body_font_size,
    _edge_rows,
    _mark_sentences_over_wider_gaps,
    _mark_texts_set_wider,
    _marked_lines,
    _remove_counted_page_numbers,
    _remove_counted_running_lines,
    _remove_repeated_margin_tables,
    _remove_repeated_margins,
    _typical_line_gap,
)
from opendockit.extractors._pdf_marks import _mark_checkboxes, _mark_circle_bullets
from opendockit.extractors._pdf_model import (
    _DIGITS,
    _MAX_GROUPED_TEXT_PIECES,
    _PDFIUM_LOCK,
    _REPEAT_RATIO,
    _SIDE_REPEAT_RATIO,
    _BoxIndex,
    _first_word,
    _has_letter,
    _in_margin,
    _info_text,
    _is_a_formula,
    _is_bold_line,
    _is_italic_line,
    _is_marked_line,
    _letters_of,
    _Line,
    _Page,
    _space_at_end,
    _visual_rows,
)
from opendockit.extractors._pdf_named_tables import (
    _found_beside,
    _from_the_left,
    _heights_of_named_tables,
    _may_be_of_a_named_table,
    _Named,
    _named_regions,
    _named_tables,
    _still_on_the_page,
)
from opendockit.extractors._pdf_names_above import _join_names_above
from opendockit.extractors._pdf_names_over_cells import _join_names_over_cells
from opendockit.extractors._pdf_outline import _mark_outline_headings, _outline_titles
from opendockit.extractors._pdf_paper_title import _journals_cited
from opendockit.extractors._pdf_paragraphs import (
    _DATES_HEAD_SECTIONS,
    _WORDS,
    _dates_head_sections,
    _heading_levels,
    _keep_proven_line_ends,
    _read_tables_from_the_right,
    _render_page,
    _Words,
)
from opendockit.extractors._pdf_parts_in_step import _join_parts_in_step
from opendockit.extractors._pdf_pdfium_pages import _PAGES_FOLLOWED, _pdfium_slots, _PdfiumPages, _resolved
from opendockit.extractors._pdf_pdfminer import (
    _CELL_CLIPS,
    _CLIPPED,
    _DOCUMENT_FONT_RANGE_ENTRIES,
    _FONT_RANGES_CUT,
    _FORM_NESTING_MAX,
    _INFLATE_BUDGET,
    _LAPARAMS,
    _MAX_DRAWN_OBJECTS,
    _MAX_OPENED_CONTENT_BYTES,
    _REPEATED_FORMS_SKIPPED,
    _TOO_LARGE,
    _charge_page,
    _drawn_objects,  # noqa: F401 — the tests count a page's drawn objects through this module
    _gives_a_code_long_text,
    _InflateBudget,
    _name,
    _page_drawing,
)
from opendockit.extractors._pdf_pieces import _place_xobject_lines, _rejoined_lines
from opendockit.extractors._pdf_placed_runs import _repair_placed_runs
from opendockit.extractors._pdf_price_lists import _extract_price_lists
from opendockit.extractors._pdf_reading_order import (
    _read_alternating_sides_in_turn,
    _read_columns_in_turn,
    _read_halves_of_columns_together,
    _read_lone_lines_in_place,
    _read_sidebar_first,
)
from opendockit.extractors._pdf_record_tables import _extract_record_tables
from opendockit.extractors._pdf_row_joins import _join_leader_entries, _join_row_fragments, _put_raised_numbers_back
from opendockit.extractors._pdf_ruled_tables import (
    _real_tables,
    _ruled_table,
    _TableLookups,
    _with_headers_above,
    _with_open_below,
    _written_cells,
)
from opendockit.extractors._pdf_running_heads import _may_hold_running_text, _Runs
from opendockit.extractors._pdf_shaded_tables import _shade_bands, _thin_rules
from opendockit.extractors._pdf_sideways import _SidewaysPage, _stands_on_its_head, _with_its_text_upright
from opendockit.extractors._pdf_sign_columns import _join_sign_columns
from opendockit.extractors._pdf_strikes import _attach_strikes
from opendockit.extractors._pdf_striped_tables import _drawn_past_the_page
from opendockit.extractors._pdf_symbol_fonts import with_a_mark_of_a_list
from opendockit.extractors._pdf_table_filters import (
    _straighten_rules,
    _without_chart_bars,
    _without_glyph_outlines,
    _without_highlights,
    _without_nested_fills,
    _without_slanted_lines,
    _without_standing_bands,
    _without_unadvanced_spaces,
    _without_unbounded_shapes,
)
from opendockit.extractors._pdf_tagged_tables import (
    _extract_tagged_tables,
    _fields_in_tagged_tables,
    _page_tagged_tables,
    _tagged_tables,
)
from opendockit.extractors._pdf_title_styles import _mark_titles_by_their_style
from opendockit.extractors._pdf_titled_parts import _join_ruled_parts_under_titles
from opendockit.extractors._pdf_typed_ticks import _read_typed_ticks
from opendockit.extractors._pdf_unmapped import _CID, _is_lost_table, _leave_out_lost_pieces, _unmapped_glyphs
from opendockit.extractors._pdf_unseen import _Drawn, _drawn_page, _unseen_chars
from opendockit.extractors._pdf_vertical import _turned_page, _TurnedPage
from opendockit.extractors._pdf_wide_spacing import _without_gaps_in_words, _without_spacing_gaps, _writes_spaces
from opendockit.extractors._properties import moment
from opendockit.markdown import solid_length
from opendockit.models import ConvertOptions, Extraction, Section, SectionKind, name_in_warning


# A page with more drawn objects than this (characters, lines, shapes, images, Form XObjects, including inside forms) is not handed
# to pdfminer but read with pdfium's simple extraction. pdfminer creates a layout object per object, so one figure page of a paper
# with 240,000 Form XObjects (480,000 objects, 280 text pieces) used 65 seconds and 4.6GB. Counting takes a little over a second
# even on that page and stops at the limit. Over 993 pages of public PDFs the maximum is 12,500
# (Pinned by: test_pdf.py::TestDrawingArtifacts::test_page_with_huge_number_of_drawing_objects_is_read_with_pdfium).
_MAX_PAGE_OBJECTS = 50_000
# A page with more characters than this (pdfium's count in the page survey, `_survey_page`) is read with pdfium's simple extraction too,
# with the same warning. pdfminer and pdfplumber keep about 2.5KB per character while reading a page, and a page can draw hundreds of
# characters with one operator, so neither the drawn-object estimate nor `_MAX_PAGE_OBJECTS` saw it: rows of 200 characters at 0.5pt
# took 9.6 seconds and 647MB at 200,000 characters (3.5KB file), 24.6 seconds and 2GB at 800,000 (12.8KB), while pdfium reads the
# latter in 0.17 seconds; the character limit is checked only after a page is read. A dense page of 6pt text in two columns has
# about 21,000 characters, A4 filled edge to edge with 4pt text about 57,000, and a long document printed as one tall page (1,500
# rows of 'label value' pairs, 18,200pt, a test of the label search) 150,000, which pdfminer reads in about 9 seconds and 400MB
# (Pinned by: test_pdf_resource_limits.py::TestPageOfVeryManyCharacters).
_MAX_PAGE_CHARS = 200_000
# A page that makes pdfminer read more tokens of content than this (`_page_drawing`: each content stream as often as listed, each
# form's content as often as drawn, `_content_cost`) is read with pdfium's simple extraction instead, with the warning of pages that
# have too many drawing elements. Operators that paint nothing make no drawn object, and pdfminer takes 2 to 5 microseconds a token:
# a 4.8KB file drawing a form of a million `q Q` (2 million tokens) once took 4.4 seconds, 4 times 17 seconds and 16 times 88 seconds
# inside one page, where the time budget does not look; pdfium reads the 16 times in 1.1 seconds. 2 million tokens are 4 to 9
# seconds, the cost of the slowest pages under the other bounds; a map path of 400,000 segments is 1.2 million (4.3 seconds). Bytes
# were counted first, without white space, but they cost from 0.3 seconds a MB (numbers, inline image data) to 3 (`q Q`), so a page
# with a 5MB inline image and one with that map path lost their tables. Apart from the hostile form of these tests, the largest page
# the PDF tests build reads 450,000 tokens (Pinned by: test_pdf_resource_limits.py::TestContentThatPaintsNothing).
_MAX_READ_CONTENT_TOKENS = 2_000_000
# The annotations walked for the form values of the pages read with simple extraction (`_SimpleFormValues`), over the whole
# document. Those pages are read that way to bound the time a document takes — past the time budget above all — and every
# annotation is a few microseconds of resolving its field: 2,000 pages sharing one array of 20,000 widgets took 127 seconds past a
# time budget of 0 (6 before their values were read there). A form of 1,000 pages of 100 fields is within it
# (Pinned by: test_pdf_form_fields.py::TestFormValuesOnSimpleExtraction::test_values_past_the_annotation_bound_are_not_read).
_MAX_SIMPLE_FORM_ANNOTATIONS = 100_000
# The positions of form widgets among the `/Kids` of their fields, for the document being read (`_pdf_forms._widget_index`): a
# field that every page names is looked up once, not once a page.
_FORM_POSITIONS: ContextVar[dict | None] = ContextVar("pdf_form_positions", default=None)
# The tables the structure tree of the document being read states, by page (`_pdf_tagged_tables._tagged_tables`), under the
# key "tables" once a page has asked for them: the tree is walked once for the document.
_TAGGED_TABLES: ContextVar[dict | None] = ContextVar("pdf_tagged_tables", default=None)
# The programs whose PDFs clip each table cell (`_clips_its_cells`), by the start of the Producer they state.
_CELL_CLIPPING_PRODUCERS = ("Hancom PDF",)
_CROSS_REFERENCE_REBUILT = ("The cross-reference table of the PDF is damaged, so it was rebuilt from the objects in the file "
                            "(some content may be read from an older version of the document).")
# A page whose content adds more pieces to paths than this (`m l c v y h re`, `_path_segments`, as often as drawn) is read with
# pdfium's simple extraction too, with the same warning. pdfminer and pdfplumber keep every point of a path in their objects: one path
# of 100,000 / 200,000 / 400,000 / 600,000 line segments peaked at 248 / 385 / 653 / 942MB (1.4KB a segment; 1, 2, 4 and 6.5
# seconds), one of 100,000 / 200,000 curves at 316 / 535MB (2.2KB a curve), 3,000 / 6,000 paths of 25 curves at 301 / 483MB,
# all under the token bound (600,000 segments are 1.8 million tokens; pdfium reads them in about a second at 290MB). 150,000 pieces
# keep a page's path objects to about 200-330MB; a map path of 100,000 segments and a chart of 3,000 curved paths stay with pdfminer
# (Pinned by: test_pdf_resource_limits.py::TestContentThatPaintsNothing::test_page_of_too_many_path_pieces_is_read_with_pdfium).
_MAX_READ_PATH_SEGMENTS = 150_000
# A page with more text pieces than this whose lines and shapes (paths) number at least half as many (a ruled table of 1,210 cells)
# is also read without text-box grouping (`_is_ruled_grid`). Grouping took 3.6 seconds per page, so a 30-page table document went
# over the time budget from page 18 on and fell back to simple extraction without tables. The cell text moves into the table, so
# there is no order for grouping to decide. Known accepted gap: text outside the table on such a page is read top → bottom
# (no warning) (Pinned by: test_pdf_resource_limits.py::TestLargeRuledGrid).
_GRID_MIN_TEXT_PIECES = 1_000
_ATTACHMENT_NAMES_SHOWN = 10  # number of names written in the attachment warning (beyond that, 'and N more')


_UNGROUPED_LAPARAMS = {**_LAPARAMS, "boxes_flow": None}


# Predefined Unicode CMap name → CIDSystemInfo Ordering (_repair_cid_system_info)
_UNICODE_CMAP = re.compile(r"Uni(KS|JIS|GB|CNS)-")
_CID_ORDERINGS = {"KS": b"Korea1", "JIS": b"Japan1", "GB": b"GB1", "CNS": b"CNS1"}
# Orderings a correctly read CIDSystemInfo of such a font can hold (Japan2 and KR are the newer collections of the same scripts).
_KNOWN_CID_ORDERINGS = frozenset((b"Korea1", b"KR", b"Japan1", b"Japan2", b"GB1", b"CNS1", b"Identity"))


# A spot this far apart (relative to the character size) without a space character is also a cell boundary candidate
# (`_Line.fine_parts`). In Chrome the table cell padding (6px + 6px) is 0.75× a 10pt character and no space character is placed
# between cells. Between words there is either a space character (mostly) or a gap of 0.25–0.5×.
_UNSPACED_GAP_RATIO = 0.6


# Dot leader characters left out of the running character count (`_countable_chars`).
_LEADER_DOTS = re.compile(r"[.·∙・…‥]")


# On a page with 0 characters, the pdfium character count has to exceed this multiple of the hidden character count (outside the
# visible area, size 0, copies) to count as text pdfminer missed.
_HIDDEN_TEXT_RATIO = 1.5
# In a document with an undecoded CID font (`_cmap_or_embedded`), a page where pdfium's character count is larger than this multiple
# of the characters pdfminer read (`_read_chars`) plus `_UNDECODED_MIN_CHARS` is read with pdfium's simple extraction. Only that
# font's text was missing while the text of other fonts remained, so the fallback for pages with 0 characters did not kick in.
_UNDECODED_TEXT_RATIO = 1.25
_UNDECODED_MIN_CHARS = 10


# When there are neither characters nor images but this many curve points, the page is taken as one whose characters were converted
# to outlines (a design PDF) and sent whole. One character's outline is dozens of points, so a few words exceed it, and borders and
# dividers (rectangles, straight lines) are not curves and are not counted
# (Pinned by: test_image.py::test_page_of_vector_outlines_without_text_is_sent_whole_for_ocr, test_page_with_only_a_frame_is_not_sent).
_OUTLINE_MIN_POINTS = 200


def extract_pdf(data: bytes, options: ConvertOptions) -> Extraction:
    """Reads with the decompression limit (`_InflateBudget`) in force. The limit is shared by all of pdfminer's stream decoding
    (`_decode_within_budget`) and by the measuring of page streams before pdfium opens a page (`_charge_page`)."""
    budget = _InflateBudget(options.max_uncompressed_bytes, font_entries=_DOCUMENT_FONT_RANGE_ENTRIES)
    token = _INFLATE_BUDGET.set(budget)
    positions = _FORM_POSITIONS.set({})
    tagged = _TAGGED_TABLES.set({})
    clips = _CELL_CLIPS.set(False)
    _quiet_pdfminer(True)
    try:
        return _extract_pdf(data, options, budget)
    finally:
        _quiet_pdfminer(False)
        _CELL_CLIPS.reset(clips)
        _TAGGED_TABLES.reset(tagged)
        _FORM_POSITIONS.reset(positions)
        _INFLATE_BUDGET.reset(token)


_PDFMINER_LOGGER = logging.getLogger("pdfminer")
_QUIET_LOCK = threading.Lock()
_quiet_state = {"active": 0, "level": logging.NOTSET}


def _quiet_pdfminer(entering: bool) -> None:
    """Raises the pdfminer logger to ERROR during a conversion and restores the original level when the last conversion ends
    (concurrent conversions are counted).

    Deliberate: pdfminer logs a warning such as 'Could not get FontBBox' for every font without a font descriptor, which flooded
    the server's stderr on every conversion. The result is the same, and telling the user is the job of the warnings list. The
    logger level is process-wide, so pdfminer warnings from elsewhere are not visible during a conversion either (known accepted
    gap). Errors and above still come out. Pinned by: test_pdf_resource_limits.py::TestPdfminerLogNoise.
    """
    with _QUIET_LOCK:
        if entering:
            if not _quiet_state["active"]:
                _quiet_state["level"] = _PDFMINER_LOGGER.level
                _PDFMINER_LOGGER.setLevel(logging.ERROR)
            _quiet_state["active"] += 1
        else:
            _quiet_state["active"] -= 1
            if not _quiet_state["active"]:
                _PDFMINER_LOGGER.setLevel(_quiet_state["level"])


def _check_budget(budget: _InflateBudget) -> None:
    """DocumentTooLargeError if the limit was exceeded. Called before an exception wrapped by pdfplumber (PdfminerException) is
    passed on to pdfium's simple extraction — once passed on, pdfium would inflate the same stream whole again."""
    if budget.exceeded:
        raise DocumentTooLargeError(_TOO_LARGE)


class _SimpleFormValues:
    """The form values of the pages read with simple extraction (`_form_values` without lines), while the annotations walked
    for them stay within `_MAX_SIMPLE_FORM_ANNOTATIONS`; past it a page's values are not read and the page is named in a
    warning (`skipped`)."""

    def __init__(self, positions: dict) -> None:
        self._left = _MAX_SIMPLE_FORM_ANNOTATIONS
        self._positions = positions   # the document's (`_pdf_forms._widget_index`)
        self.skipped: list[int] = []

    def __call__(self, page: object) -> list[str]:
        try:
            annotations = resolve1(page.page_obj.annots)
            count = len(annotations) if isinstance(annotations, list) else 0
        except Exception:  # noqa: BLE001 — unreadable annotations: `_form_values` reads nothing either
            count = 0
        if count > self._left:
            self._left = 0
            self.skipped.append(page.page_number)
            return []
        self._left -= count
        return _form_values(page, [], self._positions)


def _extract_pdf(data: bytes, options: ConvertOptions, budget: _InflateBudget) -> Extraction:
    links, words = _KEEP_LINKS.set(options.keep_links), _KEEP_WORDS.set(options.page_pictures)
    formulas = _FORMULAS.set(set())
    try:
        return _extract_pdf_pages(data, options, budget)
    finally:
        _FORMULAS.reset(formulas)
        _KEEP_WORDS.reset(words)
        _KEEP_LINKS.reset(links)


def _extract_pdf_pages(data: bytes, options: ConvertOptions, budget: _InflateBudget) -> Extraction:
    """The pages read one by one (`_PageReader`), the warnings of the reading, the structure looked for over all the pages
    (`_find_structure`), and each page written (`_write_pages`)."""
    extraction = Extraction()
    outline: dict[int, list[tuple[int, str, float | None, int]]] = {}
    simple_form_values = _SimpleFormValues(_FORM_POSITIONS.get())
    try:
        pdf, rebuilt, unreached = _open_pdfplumber(data)
    except PdfminerException as exc:
        _check_budget(budget)
        cause = exc.args[0] if exc.args else exc
        if "password" in type(cause).__name__.lower():
            raise EncryptedDocumentError("The PDF is password-protected. Remove the password and upload it again.") from exc
        pages, total, limit, refused = _read_with_pdfium(data, options, exc, extraction)
        failed = [page.number for page in pages if page.number not in refused]
        dense: set[int] = set()
        crowded = []
    else:
        with pdf:
            if rebuilt:
                extraction.warnings.append(_CROSS_REFERENCE_REBUILT)
            total = len(pdf.pages)
            outline = _outline_titles(pdf.doc, pdf.pages)
            # (counted by their objects: looking through the objects, pdfminer lists a page once for each cross-reference
            # section that names it)
            if unreached is None:
                unreached = _pages_out_of_reach(data, pdf.doc.catalog.get("Pages"), len({page.page_obj.pageid for page in pdf.pages}))
            if unreached:
                extraction.warnings.append(
                    f"{unreached} page(s) of the PDF could not be reached through its page list and were not read.")
            limit = total if options.max_pages is None else min(total, options.max_pages)
            reader = _PageReader(pdf, data, options, budget, extraction, simple_form_values, limit)
            try:
                for page in pdf.pages[:limit]:
                    if reader.read(page):
                        break
                reader.read_pending_pages_again()
            finally:
                reader.close()
            pages, failed, crowded, refused = reader.pages, reader.failed, reader.crowded, reader.refused
            dense = reader.dense | reader.crammed  # the same warning for both
            extraction.metadata.update(_metadata(pdf.metadata, pdf.doc.info))
            # In an XFA form the content is in XML and the page holds only a 'Please wait...' notice, so the notice alone came out
            # as a 'success'. Reported only when not a single entered value was read from the pages — an XFA form that has both
            # page content and AcroForm fields is read normally
            # (Pinned by: test_pdf.py::TestFormFields::test_xfa_form_without_readable_values_is_reported).
            if _has_xfa(pdf) and not any(page.form_values or page.values_in_place for page in pages):
                extraction.warnings.append("This is an XFA form document, so the content of the form may not have been read. "
                                           "Upload a file printed to PDF (saved under another name) instead.")
            _named_attachments(pdf.doc.catalog, reader.attachments)
            if reader.attachments:
                # The name of an attached file is written by whoever made the PDF: on one line and cut (`name_in_warning`)
                names = list(dict.fromkeys(flat for name in reader.attachments.values() if (flat := name_in_warning(name))))
                shown = ", ".join(names[:_ATTACHMENT_NAMES_SHOWN]) + (f" and {len(names) - _ATTACHMENT_NAMES_SHOWN} more"
                                                                     if len(names) > _ATTACHMENT_NAMES_SHOWN else "")
                extraction.warnings.append(f"{len(names)} PDF attachment(s) ({shown}) were not read. Convert attachments separately.")
            if reader.over_budget:
                extraction.warnings.append(f"PDF structure analysis exceeded the time budget ({options.pdf_time_budget:g} s), so the "
                                           f"remaining {reader.over_budget} page(s) were read with simple extraction (no tables or "
                                           "headings).")
    extraction.metadata["page_count"] = str(total)
    _add_reading_warnings(extraction, budget, pages, _PagesReadApart(dense, refused, crowded, failed), simple_form_values)
    if limit < total:
        extraction.warnings.append(f"Of the PDF's {total} page(s), only the first {limit} were converted.")
    untrusted, body_size = _find_structure(pages, outline, options, extraction)
    _write_pages(data, pages, options, extraction, untrusted, body_size)
    return extraction


def _empty_page(page: object, **given: object) -> _Page:
    """A page nobody read, of the size of pdfminer's `page`."""
    return _Page(number=page.page_number, width=float(page.width), height=float(page.height), lines=[], tables=[],
                 has_images=False, view=(0.0, 0.0, float(page.width), float(page.height)), simple=True, **given)


class _PageReader:
    """Reads the pages of a PDF one by one, each the way its size and the time left allow: pdfminer's layout analysis, or
    pdfium's simple extraction for a page past the time budget, a crowded page or one pdfminer fails on, or nobody for a
    page too heavy to open (`refused`). The pages read come in `pages`, in their order; the sets and lists name the pages
    read apart, for the warnings (`_add_reading_warnings`)."""

    def __init__(self, pdf: object, data: bytes, options: ConvertOptions, budget: _InflateBudget, extraction: Extraction,
                 simple_form_values: _SimpleFormValues, limit: int) -> None:
        self.pdf, self.data, self.options, self.budget, self.extraction = pdf, data, options, budget, extraction
        self.simple_form_values = simple_form_values
        self.pages: list[_Page] = []
        self.placement_fit: tuple[float, float] | None = None
        self.fallback: pdfium.PdfDocument | None = None
        self.ungrouped: object | None = None  # pdfplumber document with text-box grouping off (for pages with very many text pieces)
        self.dense: set[int] = set()
        self.crammed: set[int] = set()  # pages found with too much text-box grouping while being read (`_PAGE_GROUPING_COST`)
        self.grids: set[int] = set()  # ruled grid pages (read without text-box grouping, but not reported since cell text goes into the table)
        self.attachments: dict[object, str] = {}  # attachment file specification (object number or held object) → name
        self.started = time.perf_counter()
        self.over_budget = 0
        self.failed: list[int] = []
        self.crowded: list[int] = []  # pages not handed to pdfminer because they have too many drawn objects
        self.refused: list[int] = []  # pages nobody opened: too many drawn objects or bytes of content, forms nested too deeply
        self.tally = _EdgeTally(limit, options.remove_repeated_page_lines)
        self.numbering: _PdfiumPages | None = None  # pdfium's number of each page (`_PdfiumPages`), made when pdfium is opened

    def _past(self, page: object) -> bool:
        return _past_bounds(page, self.budget)

    def _pdfium_index(self, page: object) -> int | None:
        """pdfium's number of the page, pdfium opened first if it is not yet; None: pdfium must not open it."""
        self.fallback = self.fallback or _open_pdfium(self.data)
        self.numbering = self.numbering or _PdfiumPages(self.pdf.doc.catalog.get("Pages"), self.fallback, self._past)
        return self.numbering.index(page.page_obj.pageid, page.page_number - 1)

    def _to_draw(self, page: object) -> tuple[pdfium.PdfDocument, int] | None:
        """pdfium's document and its number of the page, None when it must not open it (`_drawn_page`)."""
        index = self._pdfium_index(page)
        return None if index is None or self.fallback is None else (self.fallback, index)

    def _late(self) -> bool:
        return self.options.pdf_time_budget is not None and time.perf_counter() - self.started > self.options.pdf_time_budget

    def read(self, page: object) -> bool:
        """Reads `page` into `pages`. True once the character limit is exceeded: the remaining pages are not read."""
        index: int | None = None  # pdfium's number of the page; None: pdfium must not open it
        wordy = False  # a font of the page gives a code a long text (`_gives_a_code_long_text`)
        try:
            _charge_page(page, self.budget)
            _annotated_attachments(page.page_obj, self.attachments)
            objects, content, tokens, segments = _page_drawing(page, _MAX_DRAWN_OBJECTS, self.budget.painted, self.budget.forms)
            # pdfium does not open a page one of whose fonts gives a code a long text: its text page holds that
            # text for every glyph. pdfminer reads the page alone, within its bounds (`_MAX_READ_TEXT`)
            wordy = _gives_a_code_long_text(page, self.budget)
            if objects <= _MAX_DRAWN_OBJECTS and content <= _MAX_OPENED_CONTENT_BYTES and not wordy:
                index = self._pdfium_index(page)
            if objects > _MAX_DRAWN_OBJECTS or content > _MAX_OPENED_CONTENT_BYTES:
                # Both pdfium and pdfminer use memory per draw merely by opening the page — hand it to neither
                self.refused.append(page.page_number)
                self.pages.append(_empty_page(page, pdfium_index=-1))
                return False
            late = self._late()
            heavy = tokens > _MAX_READ_CONTENT_TOKENS or segments > _MAX_READ_PATH_SEGMENTS
            if wordy and (late or heavy or objects > _MAX_PAGE_OBJECTS):
                # A page for pdfium's simple extraction that pdfium is not let open: nobody reads it. The drawn
                # objects are those of the estimate here: the count of the survey is pdfium's
                self.refused.append(page.page_number)
                self.pages.append(_empty_page(page, pdfium_index=-1))
                return False
            self._read_opened(page, index, late, heavy)
        except PdfminerException as exc:
            index = self._read_after_pdfminer_failed(page, exc, wordy)
        finally:
            page.close()
        self.pages[-1].pdfium_index = -1 if index is None else index  # the page the renderer draws
        _check_budget(self.budget)  # an exceeded limit swallowed by broad exception handling (font repair, form reading)
        # Page analysis is the slowest part of this extractor. Once the character limit is exceeded, the remaining
        # pages are not read.
        return self.extraction.count(_countable_chars(self.pages[-1], self.tally), self.options)

    def _read_opened(self, page: object, index: int | None, late: bool, heavy: bool) -> None:
        """A page opened: read with simple extraction past the time budget or when crowded, otherwise analysed."""
        pieces, line_pieces, paths, crowded_page = ((0, 0, 0, None) if late or heavy or index is None
                                                    else _survey_page(self.fallback, index))
        if heavy and not late:
            self.crowded.append(page.page_number)
            try:
                self.pages.append(_numbered(_pdfium_page_at(self.fallback, index), page.page_number))
            except pdfium.PdfiumError:  # a page pdfium cannot open is an empty page (see below)
                self.pages.append(_empty_page(page))
            self.pages[-1].form_values = self.simple_form_values(page)  # (see `late` below)
        elif late:
            self.over_budget += 1
            self.extraction.time_limited = True
            try:
                self.pages.append(_numbered(_pdfium_page_at(self.fallback, index), page.page_number))
            except pdfium.PdfiumError:
                # A page pdfium cannot open (pdfminer follows `/Kids`, pdfium trusts `/Count`) is an empty page,
                # not a corrupted document — the pages already read are kept
                # (Pinned by: test_audit_pdf_head.py::TestPageOnlyPdfminerFinds).
                self.pages.append(_empty_page(page))
            # pdfium's characters do not hold the values of a fillable form either: they are read from the
            # page's annotations, as on every path that reads a page with simple extraction. Only the 0-character
            # path kept them, so past the time budget, on a crowded page and on a page pdfminer failed, the
            # entered values were dropped without a warning — and the XFA warning below took an AcroForm with
            # values for one without. Reading the annotations does not lay out the page (the cost the budget
            # avoids), and how many are walked is bounded (`_MAX_SIMPLE_FORM_ANNOTATIONS`); without lines a
            # FreeText annotation has no label (Pinned by: test_pdf_form_fields.py::TestFormValuesOnSimpleExtraction).
            self.pages[-1].form_values = self.simple_form_values(page)
        elif crowded_page is not None:
            self.crowded.append(page.page_number)
            self.pages.append(_numbered(crowded_page, page.page_number))
            self.pages[-1].form_values = self.simple_form_values(page)  # (see `late` above)
        else:
            self._analyse(page, index, pieces, line_pieces, paths)

    def _analyse(self, page: object, index: int | None, pieces: int, line_pieces: int, paths: int) -> None:
        """A page read with pdfminer's layout analysis, or with pdfium's characters when pdfminer sees too few."""
        if line_pieces > _MAX_GROUPED_TEXT_PIECES:
            self.dense.add(page.page_number)
        elif _is_ruled_grid(pieces, paths):
            self.grids.add(page.page_number)
        if page.page_number in self.dense | self.grids:
            self.ungrouped = self.ungrouped or pdfplumber.open(BytesIO(self.data), laparams=_UNGROUPED_LAPARAMS)
        ungrouped_before = self.budget.ungrouped_layouts
        self.budget.new_page()
        token, shown = _PAGE_GLYPHS.set(_pdfium_glyphs(self.fallback, index)), _DRAWN_PAGE.set(_drawn_page(lambda: self._to_draw(page)))
        try:
            read = _read_page_from(self.ungrouped if page.page_number in self.dense | self.grids else self.pdf, page,
                                   self.placement_fit)
        finally:
            _PAGE_GLYPHS.reset(token)
            _DRAWN_PAGE.reset(shown)

        if self.budget.ungrouped_layouts > ungrouped_before:
            # Too much text-box grouping (`_PAGE_GROUPING_COST`). The page was read from `pdf` with the bound
            # in force, so it is read again from there (`crammed` is not in `dense`, which picks `ungrouped`)
            self.crammed.add(page.page_number)
        self.placement_fit = self.placement_fit or read.placement_fit
        undecoded = self.budget.undecoded_fonts and not read.unmeasured and bool(read.lines or read.tables or read.sideways)
        if (not read.lines and not read.tables and not read.sideways) or read.unmeasured or undecoded:
            # On some pages pdfminer silently fails to interpret a font and sees 0 characters. If pdfium
            # finds characters, its result is used. On a scanned page pdfium has no characters either, so
            # it stays an image page. A page without lines because all its characters are hidden text
            # (outside the trim line etc.) is swapped only when pdfium reads clearly more than that
            # (`_HIDDEN_TEXT_RATIO`) — otherwise only the hidden text would come back (Pinned by:
            # test_pdf.py::TestDrawingArtifacts::
            # test_page_whose_text_lies_entirely_outside_the_crop_box_stays_empty). A page whose characters
            # pile up on one spot because their widths are unknown (`_UNMEASURED_RATIO`) is also read by
            # pdfium with the font's own widths. In a document where an undecoded font was met, a page
            # with remaining text is swapped too if pdfium reads clearly more (`_UNDECODED_TEXT_RATIO`,
            # Pinned by: test_pdf_round48.py::TestEmbeddedEncodingCMap).
            self.fallback = self.fallback or _open_pdfium(self.data)
            try:
                simple = _numbered(_pdfium_page_at(self.fallback, index), page.page_number)
            except pdfium.PdfiumError:
                simple = read  # pdfium cannot open the page: the pdfminer result stays (see above)
            floor = ((_read_chars(read) + read.clipped_chars) * _UNDECODED_TEXT_RATIO + _UNDECODED_MIN_CHARS
                     if undecoded
                     else read.hidden_chars * _HIDDEN_TEXT_RATIO)
            if simple is not read and simple.lines and _solid_chars(simple) > floor and not _holds_only(simple, read.stamped):
                simple.has_images, simple.figures, simple.view = read.has_images, read.figures, read.view
                if read.before_turning is not None:  # pdfium's lines are those of the page as it is drawn
                    simple.view, drawn = read.before_turning
                    simple.figures = [(*box, figure[4]) for box, figure in zip(drawn, read.figures, strict=True)]
                # (pdfium does not draw the fields either: none of the values is in its text)
                simple.form_values = (_form_values(page, [], _FORM_POSITIONS.get()) if read.values_in_place
                                      else read.form_values)
                read = simple
                self.failed.append(page.page_number)
        self.pages.append(read)

    def _read_after_pdfminer_failed(self, page: object, exc: PdfminerException, wordy: bool) -> int | None:
        """A page pdfminer cannot read, read with pdfium's simple extraction; pdfium's number of the page it read."""
        # A page pdfminer cannot read (some AES encryption, broken font streams) is read with pdfium's simple
        # extraction instead. Running out of memory is not such a page: pdfplumber wraps every exception
        # (`raise PdfminerException(e)`, the error in `args` and as the context), and a MemoryError wrapped
        # that way was taken for a failed structure analysis — the conversion went on in a process with no
        # memory left and reported a page 'read with simple extraction'. It goes up as it is and `convert`
        # reports too large or too complex
        # (Pinned by: test_converter.py::TestRunningOutOfMemory::test_memory_error_wrapped_by_the_pdf_page_reader).
        link: object = exc
        for _ in range(8):   # pdfplumber wraps once; a few more for a wrapper inside pdfminer
            if isinstance(link, MemoryError):
                raise MemoryError from exc
            if not isinstance(link, BaseException):
                break
            link = link.__context__ or link.__cause__ or (link.args[0] if link.args else None)
        _check_budget(self.budget)
        if wordy:
            # pdfminer gave the page up and pdfium is not let open it: nobody reads it
            index = None
            self.refused.append(page.page_number)
        else:
            index = self._pdfium_index(page)
        try:
            self.pages.append(_numbered(_pdfium_page_at(self.fallback, index), page.page_number))
        except pdfium.PdfiumError:  # neither library reads the page: an empty page (see above)
            self.pages.append(_empty_page(page))
        self.pages[-1].form_values = self.simple_form_values(page)  # (see `late` above)
        if not wordy:
            self.failed.append(page.page_number)
        return index

    def read_pending_pages_again(self) -> None:
        """Reads again the pages whose character width a later page determined."""
        # A page with few characters, such as a cover or table of contents, cannot determine the character width on its
        # own. If a later page determined it, only those pages are read again — while the time budget lasts: past it a
        # page keeps its first reading (its words placed without spaces stay joined). Re-reading ignored the budget, so
        # every pending page was analysed a second time after the budget had sent the remaining pages to plain
        # extraction (Pinned by: test_audit_pdf_text.py::TestPendingPagesAfterTheTimeBudget).
        for index, read in enumerate(self.pages):
            if self.placement_fit is None or not read.placement_pending or self.extraction.exceeded:
                continue
            if self._late():
                self.extraction.time_limited = True
                break
            # A page found crowded with text boxes only while being read (`crammed`) was read from `pdf` and is read
            # from it again, with the grouping cost of the page reset — the same layouts are left ungrouped. Taking it
            # for `dense` sent it to `ungrouped`, which had not been opened, and the whole document failed (Pinned by:
            # test_audit_pdf_text.py::TestTooManyTextBoxes::test_a_crowded_page_read_again_keeps_its_first_reading;
            # the reset: ::test_a_page_read_again_is_not_charged_for_the_forms_of_the_page_read_before_it)
            page = (self.ungrouped if read.number in self.dense | self.grids else self.pdf).pages[read.number - 1]
            ungrouped_before = self.budget.ungrouped_layouts
            self.budget.new_page()
            try:
                token = _PAGE_GLYPHS.set(_pdfium_glyphs(self.fallback, read.pdfium_index))
                shown = _DRAWN_PAGE.set(_drawn_page(lambda page=page: self._to_draw(page)))
                try:
                    self.pages[index] = _read_page(page, self.placement_fit)
                finally:
                    _PAGE_GLYPHS.reset(token)
                    _DRAWN_PAGE.reset(shown)
                self.pages[index].pdfium_index = read.pdfium_index
                self.pages[index].words = read.words
            except PdfminerException:
                pass
            finally:
                page.__dict__.pop(_TEXT_UPRIGHT, None)
                page.close()
            if self.budget.ungrouped_layouts > ungrouped_before:
                self.crammed.add(read.number)  # the warning also when only the second reading met the bound

    def close(self) -> None:
        if self.fallback is not None:
            with _PDFIUM_LOCK:
                self.fallback.close()
        if self.ungrouped is not None:
            self.ungrouped.close()


@dataclass(slots=True)
class _PagesReadApart:
    """The numbers of the pages read otherwise than the rest (`_PageReader`), for the warnings that name them."""

    dense: set[int]
    refused: list[int]
    crowded: list[int]
    failed: list[int]


def _add_reading_warnings(extraction: Extraction, budget: _InflateBudget, pages: list[_Page], apart: _PagesReadApart,
                          simple_form_values: _SimpleFormValues) -> None:
    """The warnings of how the pages were read: which were read with less analysis or not at all, and what of them is
    missing."""
    if budget.font_ranges_cut:
        extraction.warnings.append(_FONT_RANGES_CUT)

    if apart.dense:
        extraction.warnings.append(f"{len(apart.dense)} PDF page(s) ({_page_list(sorted(apart.dense))}) have too many text "
                                   "pieces and were read without text-box reading-order analysis (the order may be off).")
        extraction.note_pages(apart.dense)
    if budget.unruled_pages:
        extraction.warnings.append(f"{len(budget.unruled_pages)} PDF page(s) ({_page_list(sorted(budget.unruled_pages))}) have too "
                                   "many ruling lines, so ruled tables were not looked for on them (their text is read as if the "
                                   "lines were not drawn).")
        extraction.note_pages(budget.unruled_pages)
    if apart.refused:
        extraction.warnings.append(f"{len(apart.refused)} PDF page(s) ({_page_list(apart.refused)}){_REPEATED_FORMS_SKIPPED}")
        extraction.note_pages(apart.refused)
    if apart.crowded:
        extraction.warnings.append(f"{len(apart.crowded)} PDF page(s) ({_page_list(apart.crowded)}) have too many drawing "
                                   "elements and were read with simple extraction (no tables or headings).")
        extraction.note_pages(apart.crowded)
    if apart.failed:
        extraction.warnings.append(f"Structure analysis failed for {len(apart.failed)} PDF page(s) ({_page_list(apart.failed)}), "
                                   "so they were read with simple extraction (no tables or headings).")
        extraction.note_pages(apart.failed)
    if simple_form_values.skipped:
        skipped = simple_form_values.skipped
        extraction.warnings.append(f"The form field values of {len(skipped)} PDF page(s) ({_page_list(skipped)}) read with simple "
                                   "extraction were not read, as the document has too many annotations.")
        extraction.note_pages(skipped)
    outlined = [page.number for page in pages if page.letter_shapes >= _LETTER_SHAPES_MIN]
    if outlined:
        extraction.warnings.append(f"{len(outlined)} PDF page(s) ({_page_list(outlined)}) draw some of their characters as shapes "
                                   "and not as text, so those characters (often digits or Latin letters) are missing.")
        extraction.note_pages(outlined)
    unseen = [page.number for page in pages if page.has_unseen]
    if unseen:
        extraction.warnings.append(f"Text that cannot be seen on the page was left out on {len(unseen)} PDF page(s) ({_page_list(unseen)}).")
        extraction.note_pages(unseen)
    undecodable = [page.number for page in pages if page.undecodable]
    if undecodable:
        extraction.warnings.append(f"The content of {len(undecodable)} PDF page(s) ({_page_list(undecodable)}) could not be decoded "
                                   "(the file may be corrupted).")
        extraction.note_pages(undecodable)


def _find_structure(pages: list[_Page], outline: dict[int, list[tuple[int, str, float | None, int]]], options: ConvertOptions,
                    extraction: Extraction) -> tuple[list[_Page], float]:
    """The structure looked for over the pages read: margins that repeat, tables, reading order, notes, headings the
    outline names. The pages whose text layer is not trusted, and the size of the body text."""
    for page in pages:
        page.journals = _journals_cited(page.lines)
    if options.remove_repeated_page_lines:
        filled = [(page, [*page.lines, *page.tables]) for page in pages if page.values_in_place]
        lowest = [max((block.bottom for block in (*page.lines, *page.tables)), default=0.0) for page in pages]
        _remove_repeated_margins(pages)
        _remove_repeated_margin_tables(pages)
        _remove_counted_page_numbers(pages)
        _remove_counted_running_lines(pages, lowest)
        _tilted_once(pages)
        for page, before in filled:
            _list_removed_values(page, before)
    # Checked before borderless tables are taken out of the body lines. Afterwards the lines of a fragmented text layer move into
    # tables and the character area changes.
    # A page that has lost its text (`_Page.lost_text`) is handed over the same way and named by warnings of its own
    # (`_add_unmapped_warnings`).
    # Without pictures such a page is only named (`_write_pages`). It is not marked, so its text is written as before.
    untrusted = [] if extraction.exceeded else [page for page in _untrusted_text_layer_pages(pages) if not page.lost_text]
    if options.extract_images and not extraction.exceeded:
        for page in [*untrusted, *(page for page in pages if page.lost_text)]:
            page.text_untrusted = True
    # The body size is measured before borderless tables are taken out. Table cell characters are body text too, and in a document
    # where only headings remain afterwards the baseline went wrong.
    body_size = _body_font_size(pages)
    for page in pages:
        before = page.lines if page.values_in_place and page.tagged else []
        _extract_tagged_tables(page)
        _list_removed_values(page, before)
    _mark_code(pages, {number + 1: {title for _, title, _, _ in entries} for number, entries in outline.items()}, body_size)
    for page in pages:
        stated = {title for _, title, _, _ in outline.get(page.number - 1, ())}
        if page.listings:
            _find_order_around_listings(page, stated)
        else:
            _find_tables_and_order(page, stated)
    _carry_table_headers(pages)
    _link_footnotes(pages)
    _keep_proven_line_ends(pages)
    for page in pages:
        # not a line that goes as a header by its mark: the title it holds is looked for in the text of the page
        titles = outline.get(page.number - 1, [])
        if page.before_turning is not None:  # how far down the page as it was drawn says nothing about its lines
            titles = [(level, title, None, entry) for level, title, _, entry in titles]
        _mark_outline_headings([line for line in page.lines if not line.gone and not line.code], titles)
    return untrusted, body_size


def _find_tables_and_order(page: _Page, stated: Collection[str]) -> None:
    """The tables of a page that are drawn without a grid, and its lines in the order they are read. `stated`: the titles
    of the outline on the page."""
    # its names before another search makes a table of them alone
    _join_names_over_cells(page, stated, of=_join_labels_beside_cells(page, stated))
    _join_ruled_parts_under_titles(page, stated)
    _extract_ledgers(page)
    _extract_answer_columns(page)
    named = _named_regions(page)
    columns = [] if any(below is not None for _, below, _, _ in named.regions) else _set_columns_apart(page)
    if columns:
        named = _still_on_the_page(named, page)
    if named.regions:
        _find_tables_around_named_ones(page, named)
    else:
        _find_tables(page)
    # after the regions were looked at: a table the searches found in parts is read whole from its region
    named = _join_names_above(page, stated)
    _join_names_over_cells(page, stated)
    _join_parts_in_step(page, stated)
    if named:
        _join_group_headers(page)  # over the names, which are in the table now
    _read_answers_with_questions(page)
    _read_tables_from_the_right(page)
    in_turn = _read_many_columns_in_turn(page, columns)
    _put_raised_numbers_back(page)
    _join_row_fragments(page)
    if in_turn:
        return
    _read_columns_in_turn(page)
    _read_halves_of_columns_together(page)
    _read_alternating_sides_in_turn(page)
    _read_lone_lines_in_place(page)
    _read_sidebar_first(page)


def _find_tables(page: _Page) -> None:
    _join_leader_entries(page)
    _join_ruled_header_lines(page)
    _extract_gutter_tables(page)
    _extract_aligned_tables(page)
    _join_sign_columns(page)
    _join_parts_between_rules(page)
    _join_group_headers(page)
    _join_headers_between_rules(page)
    _extract_banded_tables(page)
    _extract_record_tables(page)
    _extract_price_lists(page)
    _join_sign_columns(page)  # of the tables the last searches found
    _join_group_headers(page)  # over the tables the last searches found


def _find_tables_around_named_ones(page: _Page, named: _Named) -> None:
    """`_find_tables` for a page with a region between rules that may be a table (`_pdf_named_tables`). Where the searches do
    not find such a table whole it is read from its region, and the searches are taken back and look at the page again
    without its lines: what they had made of them, with lines from beside the region, is then made of those lines alone.
    A table they found elsewhere is kept: with lines gone from the page they may not find it again
    (Pinned by: test_pdf_named_tables.py::TestTheRestOfThePage)."""
    lines, tables, drawings = list(page.lines), list(page.tables), list(page.drawings)
    prose_lines, listed_chars = set(page.prose_lines), page.listed_chars
    # what the searches write on a line or a table is taken back with them
    written_on = [(item, tuple(getattr(item, name) for name in item.__slots__)) for item in (*lines, *tables)]
    _find_tables(page)
    read = _named_tables(page, named)
    if not read:
        return
    kept, of_kept = _found_beside(page, tables, lines, [own for _, own in read])
    for item, state in written_on:
        for name, value in zip(item.__slots__, state, strict=True):
            setattr(item, name, value)
    taken = {id(line) for _, own in read for line in own} | of_kept
    page.lines, page.tables, page.drawings = [line for line in lines if id(line) not in taken], tables, drawings
    page.prose_lines, page.listed_chars = prose_lines, listed_chars
    _find_tables(page)
    page.tables += [*(table for table, _ in read), *kept]
    # the rows a writer shades at the end of a table are a table with rules of their own: they join the one read
    _join_parts_between_rules(page, {id(table) for table, _ in read})
    _join_group_headers(page)
    _from_the_left(page.tables, {id(table) for table, _ in read})


def _find_order_around_listings(page: _Page, stated: Collection[str]) -> None:
    """`_find_tables_and_order` for a page with listings of code. A listing that does not come through it whole is taken out
    and the page looked at again from its lines as they were read (`_pdf_code._drop_broken_listings`)."""
    tables, prose_lines = list(page.tables), set(page.prose_lines)
    listed_chars, two_pages = page.listed_chars, page.two_pages
    # what the steps write on a line or a table is taken back with them
    written_on = [(item, [(name, getattr(item, name)) for name in item.__slots__])
                  for item in (*page.lines_as_read, *page.lines, *page.tables)]
    for looks in count(1):
        _find_tables_and_order(page, stated)
        if not _drop_broken_listings(page, looks):
            return
        for item, state in written_on:
            for name, value in state:
                setattr(item, name, value)
        page.tables, page.prose_lines, page.listed_chars, page.two_pages = list(tables), set(prose_lines), listed_chars, two_pages
        page.lines = _with_listings(page)


def _write_pages(data: bytes, pages: list[_Page], options: ConvertOptions, extraction: Extraction, untrusted: list[_Page],
                 body_size: float) -> None:
    """Each page written as a section, with its pictures, and the warnings of the pages that are pictures."""
    line_gap = _typical_line_gap(pages)
    _mark_lines_in_the_face_of_headings(pages, body_size)
    _mark_titles_by_their_style(pages, body_size)
    _mark_texts_set_wider(pages, line_gap, body_size)
    _mark_sentences_over_wider_gaps(pages, line_gap, body_size)
    # set for this document's headings and pages only, and put back whatever happens (`_dates_head_sections`)
    dates = _DATES_HEAD_SECTIONS.set(_dates_head_sections(pages, body_size, line_gap))
    words = _WORDS.set(_Words(pages))
    scanned = []
    unrendered: list[int] = []  # pages with an untrusted text layer whose whole-page picture was not rendered (picture budget)
    undrawable: list[int] = []  # the same, where the page could not be rendered at all
    left_out: dict[int, int] = {}  # page → its glyphs without a Unicode mapping (`_CID`), which are left out of its text
    unread: list[int] = []  # pages that have lost their text so (`_Page.lost_text`) and are not handed over as a picture
    drawn: list[int] = []  # pages whose text is drawn as shapes (`_Page.outlined_text`) and that are not handed over either
    # Without pictures nobody is handed the pages whose text is in their picture, so they are named: a scan of which the file
    # number alone is text came out as that number, with no warning
    # (Pinned by: test_image.py::TestScansReadWithoutPictures).
    unseen = [] if options.extract_images or extraction.exceeded else _pages_of_unread_pictures(pages, untrusted)
    # Once the limit is exceeded no pictures are rendered (that leads on to image decoding and vision model calls, all of it wasted).
    renderer = None
    try:
        heading_levels = _heading_levels(pages, body_size, line_gap)
        wanted = options.extract_images or options.page_pictures
        renderer = _PageRenderer(data, options) if wanted and not extraction.exceeded else None
        room = _MAX_PAGE_PICTURES_BYTES
        for index, page in enumerate(pages):
            skipped = renderer.skipped if renderer else 0
            images = _page_images(page, renderer, extraction) if renderer and options.extract_images else []
            if page.lost_text:
                _leave_out_lost_pieces(page)
                if not images:
                    unread.append(page.number)
            elif page.text_untrusted and not images:
                (unrendered if renderer.skipped > skipped else undrawable).append(page.number)
            elif page.outlined_text and not images and _is_scanned(page):
                drawn.append(page.number)
            text = _render_page(page, heading_levels, line_gap, images, body_size,
                                pages[index + 1] if index + 1 < len(pages) else None)
            text, unmapped = _CID.subn("", text)
            if unmapped or page.lost_text:
                # (a merged value is written on every row it covers: never more than the page draws)
                left_out[page.number] = page.unmapped if page.lost_text else min(unmapped, page.unmapped or unmapped)
            if (page.has_images or page.has_outlines or page.outlined_text) and not text.strip():
                scanned.append(page.number)
            extraction.sections.append(Section(SectionKind.PAGE, page.number, text))
            if renderer and options.page_pictures and text.strip() and page.words and not _is_scanned(page):
                extraction.page_pictures.append(_page_picture(page, renderer, options.image_max_side, room))
                room -= len(extraction.page_pictures[-1].data)
        extraction.headings_stated = 0 < sum(page.headings for page in pages) == sum(page.headings_stated for page in pages)
    finally:
        _DATES_HEAD_SECTIONS.reset(dates)
        _WORDS.reset(words)
        if renderer:
            renderer.close()

    if renderer and renderer.skipped:
        extraction.warnings.append(f"There are too many pictures, so {renderer.skipped} of them were not extracted as images.")
    if renderer and renderer.undrawn:
        extraction.warnings.append(f"{renderer.undrawn} picture(s) of the PDF were not extracted: it holds a JPEG 2000 picture "
                                   "that stops the PDF renderer when drawn.")
    # Only the pages whose picture was rendered were handed over: with `max_images` low (or 0) the render budget runs out, and
    # those pages kept only their text layer, while the warning said every page was handed over as an image (Pinned by:
    # test_image.py::TestPdfImages::test_untrusted_pages_beyond_the_picture_budget_are_not_said_to_be_handed_over).
    # A page that pdfium could not render is not past the budget: it was named with 'there were too many pictures' as well
    # (Pinned by: test_image.py::TestPdfImages::test_untrusted_page_that_cannot_be_rendered_is_not_blamed_on_the_picture_budget).
    handed = [page.number for page in untrusted if page.text_untrusted
              and page.number not in unrendered and page.number not in undrawable]
    if handed:
        extraction.warnings.append(
            f"{len(handed)} PDF page(s) ({_page_list(handed)}) appear to have no body text in their "
            "text layer (no Hangul and sparse characters), so each whole page was handed over as an image.")
        extraction.note_pages(handed)
    if unrendered:
        extraction.warnings.append(
            f"{len(unrendered)} PDF page(s) ({_page_list(unrendered)}) appear to have no body text in their text layer, but "
            "there were too many pictures to hand them over as images, so only their text layer was read.")
        extraction.note_pages(unrendered)
    if undrawable:
        extraction.warnings.append(
            f"{len(undrawable)} PDF page(s) ({_page_list(undrawable)}) appear to have no body text in their text layer, but "
            "they could not be rendered as images, so only their text layer was read.")
        extraction.note_pages(undrawable)
    if scanned:
        extraction.warnings.append(
            f"{len(scanned)} page(s) ({_page_list(scanned)}) whose text exists only as images are empty because they need OCR.")
        extraction.note_pages(scanned)
    drawn = [number for number in drawn if number not in scanned]  # (a page without any text is named above)
    if drawn:
        extraction.warnings.append(
            f"{len(drawn)} PDF page(s) ({_page_list(drawn)}) have their text drawn as shapes, so it was not read: they need OCR.")
        extraction.note_pages(drawn)
    unseen = [number for number in unseen if number not in scanned and number not in drawn]
    if unseen:
        extraction.warnings.append(
            f"{len(unseen)} PDF page(s) ({_page_list(unseen)}) hold little text besides pictures, and what the pictures show "
            "was not read: they may need OCR.")
        extraction.note_pages(unseen)
    _add_unmapped_warnings(extraction, [page.number for page in pages if page.lost_text and page.number not in unread],
                           [number for number in unread if number not in scanned], left_out)


def _add_unmapped_warnings(extraction: Extraction, handed: list[int], unread: list[int], left_out: dict[int, int]) -> None:
    """The warnings of the pages that have lost their text — handed over as pictures, or read by nobody — and of every glyph
    left out (`left_out`: page → how many)."""
    if handed:
        extraction.warnings.append(
            f"{len(handed)} PDF page(s) ({_page_list(handed)}) have lost much of their text because their fonts give no Unicode "
            "for it, so each whole page was handed over as an image.")
        extraction.note_pages(handed)
    if unread:
        extraction.warnings.append(
            f"{len(unread)} PDF page(s) ({_page_list(unread)}) have lost much of their text because their fonts give no Unicode "
            "for it: they need OCR.")
        extraction.note_pages(unread)
    if left_out:
        extraction.warnings.append(
            f"{sum(left_out.values()):,} character(s) on {len(left_out)} PDF page(s) ({_page_list(sorted(left_out))}) could "
            "not be read because their font gives no Unicode for them.")
        extraction.note_pages(left_out)


def _open_pdfplumber(data: bytes) -> tuple[object, bool, int | None]:
    """Opens the document with pdfplumber and also builds the page list; says whether its cross-reference had to be rebuilt
    (`_with_rebuilt_cross_reference`), and how many pages are out of reach where that is known already
    (`_pages_out_of_reach`; None when the document was opened again). If the page list cannot be built, PdfminerException (same as failing to open the
    document).

    Deliberate: when one page has a malformed page attribute (`/CropBox /Foo`, `/Rotate /Foo`, a box of 3 numbers), pdfplumber
    raises TypeError/IndexError while building the page list, so a whole document that pdfium can read was rejected as a 'corrupted
    document'. pdfplumber builds the page list in one go and that page alone cannot be skipped, so the whole document is read with
    pdfium's simple extraction (Pinned by: test_pdf.py::TestPdfiumFallback::
    test_document_with_a_malformed_page_attribute_is_read_with_pdfium). Not closing it is deliberate — pdfplumber treats the
    BytesIO passed in as an external stream, so all close does is clean up the pages, and in a document with a broken page list
    that can fail again.
    """
    pdf = pdfplumber.open(BytesIO(data), laparams=_LAPARAMS)
    _set_cell_clips(pdf)
    try:
        pages = pdf.pages
    except PdfminerException:
        raise
    except Exception as exc:  # arbitrary exceptions pdfplumber/pdfminer raise on a malformed page attribute
        raise PdfminerException(exc) from exc
    # Deliberate: for a document whose cross-reference offsets are all wrong, pdfplumber returned 0 pages without an exception
    # and the result was empty. Its cross-reference is rebuilt first; if pdfium still finds pages, it is handled like a
    # document that could not be opened
    # (Pinned by: test_pdf.py::TestPdfiumFallback::
    # test_document_whose_cross_reference_offsets_are_all_wrong_is_read_with_its_cross_reference_rebuilt).
    found = len({page.page_obj.pageid for page in pages})
    if found:
        unreached = _pages_out_of_reach(data, pdf.doc.catalog.get("Pages"), found)
        if unreached and _with_rebuilt_cross_reference(pdf, data, found, found + unreached):
            return pdf, True, None
        return pdf, False, unreached
    stated = _pdfium_page_count(data)
    if stated:
        if not _with_rebuilt_cross_reference(pdf, data, 0, stated):
            raise PdfminerException(ValueError("pdfminer found no pages"))
        return pdf, True, None
    return pdf, False, 0


def _set_cell_clips(pdf: object) -> None:
    """Whether the cells of the document's tables are read from their clips (`_clips_its_cells`): not for a Word
    document whose structure tree states its tables, which is read from its tags. Worked out again for a document whose
    cross-reference was rebuilt, which can reach an information dictionary and a tree it could not before."""
    holder = _TAGGED_TABLES.get()
    if holder is not None:
        holder.pop("tables", None)
    _CELL_CLIPS.set(_clips_its_cells(pdf))
    if _CELL_CLIPS.get() == "word" and _states_tables(pdf):
        _CELL_CLIPS.set(False)


def _with_rebuilt_cross_reference(pdf: object, data: bytes, found: int, openable: int) -> bool:
    """Whether the document reads more pages with a cross-reference rebuilt from the objects in the file
    (`_pdf_cross_reference.rebuilt`) after its own sections: more than the `found` and no more than the `openable`
    pages pdfium can open. The document is changed in place, not opened again (opening can be the costly part of a
    damaged file), and put back as it was where nothing is gained. Its own entries come first, so an object they lead
    to is the one read (a newer one in an object stream the scan cannot see), and the rebuilt ones stand in where they
    lead nowhere (Pinned by: test_pdf.py::TestPagesOutOfReach)."""
    document = pdf.doc
    catalog, pages, xref = document.catalog, pdf.__dict__.get("_pages"), None
    try:
        xref = _pdf_cross_reference.rebuilt(data)
        if xref is None:
            return False
        document.xrefs.append(xref)
        if not _resolved(catalog.get("Pages")):
            document.catalog = document.getobj(xref.trailer["Root"].objid)   # the trailer was read apart from the document
        pdf.__dict__.pop("_pages", None)
        if isinstance(document.catalog, dict) and found < len({page.page_obj.pageid for page in pdf.pages}) <= openable:
            _take_rebuilt_information(pdf, xref)
            _set_cell_clips(pdf)
            return True
    except MemoryError:
        raise
    except Exception:  # noqa: BLE001 - a rebuilt cross-reference that does not read leaves the document as it was opened
        pass
    if xref is not None and document.xrefs and document.xrefs[-1] is xref:
        document.xrefs.pop()
    document.catalog = catalog
    document._cached_objs.clear()
    pdf.__dict__.pop("_pages", None)
    if pages is not None:
        pdf._pages = pages  # fingerprinted in test_library_patches.py (RELIED_ON)
    return False


def _take_rebuilt_information(pdf: object, xref: object) -> None:
    """The information dictionary the rebuilt trailer names, where the document read none: its title and the program
    that wrote it, as pdfplumber reads them when it opens a document."""
    document = pdf.doc
    # (pdfminer keeps an empty dictionary for an information dictionary it could not reach)
    if any(document.info) or not isinstance(xref.trailer.get("Info"), PDFObjRef):
        return
    try:
        information = document.getobj(xref.trailer["Info"].objid)
    except Exception:  # noqa: BLE001 - an information dictionary that does not read says nothing, as on opening
        return
    if not isinstance(information, dict):
        return
    document.info.append(information)
    for key, value in information.items():
        try:
            pdf.metadata[key] = resolve_and_decode(value)
        except Exception:  # noqa: BLE001 - a value that does not read is left out, as pdfplumber leaves it
            continue


def _pages_out_of_reach(data: bytes, root: object, found: int) -> int:
    """How many pages pdfium can open at a number where pdfminer reads no page dictionary, in a document of which
    pdfminer found `found` pages: pages that are in the file and not in what is read.

    Deliberate: they are reported, not read, once the cross-reference rebuilt from the objects in the file
    (`_with_rebuilt_cross_reference`) has reached what it can. pdfminer can find some of the pages and say nothing of the rest: a
    linearized document whose link from the section of its first page to the others points nowhere came out as that
    page, eleven more nowhere and no warning; in another a cross-reference section numbered off by one left the
    entries of the page list out of reach and one page of ten was read. Handing such a document to pdfium whole was
    tried and dropped: pdfium would open pages no bound on drawn objects has seen (pdfminer cannot read them to
    estimate), and a form drawing itself twice on such a page took 2GB in three seconds in a document read safely
    before. Nothing else about the reading of such a document changes. A larger count from pdfium is not a page out
    of reach by itself: pdfium numbers a page listed twice twice and pads to a `/Count` that says more than the list
    holds (`_pdfium_slots`).

    pdfium numbers as many pages as the root's `/Count` says, so a document whose count pdfminer reads and has found
    costs nothing: pdfium is not opened. Of the others pdfium is asked about the numbers without a dictionary alone
    (`FPDF_GetPageSizeByIndexF`, which reads the page dictionary and not its content). A page list too long to follow
    is left unreported (Pinned by: test_pdf.py::TestPagesOutOfReach)."""
    root = _resolved(root)
    count = _resolved(root.get("Count")) if isinstance(root, dict) else None
    if isinstance(count, int) and not isinstance(count, bool) and 0 < count <= found:
        return 0
    try:
        document = _open_pdfium(data)
    except pdfium.PdfiumError:
        return 0
    try:
        with _PDFIUM_LOCK:
            stated = len(document)
        if stated <= found:
            return 0
        slots = _pdfium_slots(root)
        if slots is None:
            return 0
        size = pdfium_c.FS_SIZEF()
        with _PDFIUM_LOCK:
            opened = sum(bool(pdfium_c.FPDF_GetPageSizeByIndexF(document.raw, index, ctypes.byref(size)))
                         for index in range(min(stated, _PAGES_FOLLOWED)) if index >= len(slots) or slots[index][1] is None)
        # A root pdfminer cannot read gives no numbering to set pdfium's beside: the pages pdfminer found, it came upon
        # while looking through the objects, and those pdfium opens past that many are the ones out of reach.
        return opened if isinstance(root, dict) else max(0, opened - found)
    finally:
        with _PDFIUM_LOCK:
            document.close()


def _pdfium_page_count(data: bytes) -> int:
    """Number of pages pdfium found. 0 if it cannot open the document."""
    try:
        document = _open_pdfium(data)
    except pdfium.PdfiumError:
        return 0
    with _PDFIUM_LOCK:
        try:
            return len(document)
        finally:
            document.close()


def _tilted_once(pages: list[_Page]) -> None:
    """Keeps a paragraph of text set at an angle that stands on three pages or more, and on half of the pages or more,
    on the first of them alone: a stamp set across every page (`DRAFT`, the name of a firm) is written once, as a line
    repeated at the head of every page is (`_remove_repeated_margins`). A page that holds nothing else keeps its copy:
    four pages of a stamp alone became one page. `remove_repeated_page_lines=False` keeps every copy.
    Pinned by: test_pdf_tilted_text.py::TestStampOnEveryPage"""
    on_pages = Counter(text for page in pages for text in set(page.tilted))
    often = {text for text, count in on_pages.items() if count >= max(3, len(pages) * _REPEAT_RATIO)}
    seen: set[str] = set()
    for page in pages:
        alone = not (page.lines or page.tables or page.sideways or page.form_values)  # a page of nothing but its stamp keeps it
        kept = []
        for text in page.tilted:
            if text in often:
                if text in seen and not alone:
                    continue
                seen.add(text)
            kept.append(text)
        page.tilted = kept


def _solid_chars(page: _Page) -> int:
    """Number of non-space characters in the page's lines."""
    return sum(len(line.text.replace(" ", "")) for line in page.lines)


def _holds_only(page: _Page, stamped: str) -> bool:
    """Whether the lines of the page have no letter that is not one of a stamp left out of it: the page has no other text (Pinned by:
    test_pdf_tilted_text.py::TestAPageWithNothingElse)."""
    return bool(stamped) and not Counter("".join("".join(line.text.split()) for line in page.lines)) - Counter(stamped)


def _read_chars(page: _Page) -> int:
    """Number of non-space characters of a page read with pdfminer (lines, table cells, text read rotated)."""
    return _solid_chars(page) + sum(solid_length(text) for text in [*(table.text for table in page.tables), *page.sideways, *page.tilted])


@dataclass(slots=True)
class _EdgeTally:
    """Counts, while reading, on how many pages the text of the page margin lines (the rim of `_countable_chars`) appeared.
    Repeated-line removal (`_remove_repeated_margins`) removes only lines that appeared on at least `max(3, k × _REPEAT_RATIO)` of
    the k pages read (or `_SIDE_REPEAT_RATIO` of the pages of the same parity). Text that appeared on c pages up to page j is
    counted if, even appearing on every remaining page to the end (page `limit`), it would fall short of that threshold — then it
    is never removed wherever reading stops; the headroom to the threshold shrinks more slowly than the number of remaining pages,
    so looking at the last page alone is enough.

    The text is counted with digits masked as '#' and whitespace removed. The repeat-detection key (`_row_key`) masks only some of
    the digits or leaves them, so lines with the same key also have the same text here — it never counts too much (the `exceeded`
    invariant in docs/decisions/core.md). In a slide-like document with one or two lines per page every line is a margin line and
    was counted as 0 characters, so page analysis ran to the end even far beyond the limit (1,500 pages in 7–11 seconds, Pinned by:
    test_pdf_round48.py::TestEdgeLinesThatCannotRepeatCount). With the setting that does not remove repeated lines (`removes`
    False), margin lines are all counted too."""

    limit: int
    removes: bool = True
    seen: Counter = field(default_factory=Counter)  # text → number of pages it appeared on
    seen_by_side: tuple[Counter, Counter] = field(default_factory=lambda: (Counter(), Counter()))  # even pages, odd pages
    runs: _Runs = field(default_factory=_Runs)

    def unrepeatable(self, number: int, rows: list[list[_Line]], text: bool) -> list[_Line]:
        """The lines among the margin lines of the pages up to `number`, whose own are in `rows`, of which it is known from this page
        on that they cannot be removed: one that may be the running head of a chapter is known two pages later (`_Runs`).
        `text`: whether the page may hold running text."""
        rim = [line for row in rows for line in row]
        if not self.removes:
            return rim
        keys = [_DIGITS.sub("#", "".join(line.text.split())) for line in rim]
        side = number % 2
        for key in set(keys):
            self.seen[key] += 1
            self.seen_by_side[side][key] += 1
        left = self.limit - number
        side_total, side_read = _side_pages(self.limit, side), _side_pages(number, side)
        stays = {id(line) for key, line in zip(keys, rim, strict=True) if self.seen[key] + left < max(3, self.limit * _REPEAT_RATIO)
                 and self.seen_by_side[side][key] + side_total - side_read < max(3, side_total * _SIDE_REPEAT_RATIO)}
        return self.runs.told(number, left, rows, stays, text)


def _side_pages(count: int, side: int) -> int:
    """Number of pages among pages 1–`count` whose page number has the given parity (`side` 0 even, 1 odd)."""
    return (count + side) // 2


def _countable_chars(page: _Page, tally: _EdgeTally | None = None) -> int:
    """Number of characters of the page used for the limit check. Never more than the real count: lines that may later be removed
    as repeated headers/footers or page numbers (the margin area and the top and bottom two lines) and `(cid:n)`, which will be
    removed for lack of a font mapping table, are not counted. A margin line that `tally` has determined cannot be removed is
    counted.

    Dots, middle dots and ellipses (`_LEADER_DOTS`) are not counted either. The dot leaders of a table of contents shrink to a
    single ellipsis only after the whole page text has been collected (`_shortened_leaders`), and some become a dot leader only
    after pieces are joined, so the amount that will shrink cannot be known per piece. When they were counted, a table-of-contents
    document whose result is 2,741 characters was rejected as over a limit of 8,223 characters
    (Pinned by: test_pdf_toc_and_checkboxes.py::
    TestDotLeaderPageNumbers::test_long_dot_leaders_do_not_count_against_the_limit_before_they_are_shortened).

    Text read sideways (`page.sideways`) and form values (`page.form_values`) are counted too — both are always written at the end
    of the page. Left out, a document whose text is all rotated by 90 degrees was analysed page after page far beyond the limit
    until the time budget stopped it (Pinned by: test_audit_pdf_text.py::TestLimitCountsSidewaysTextAndFormValues).
    """
    lines = page.lines
    if not page.simple:
        rows = _visual_rows(lines)
        edge = {id(line) for row in _edge_rows(rows) for line in row}
        rim = [line for line in lines if id(line) in edge or _in_margin(line, page)]
        if tally is None or tally.removes:
            # What the document marks as a header or a footer goes when one more page holds it, wherever it stands
            # (`_pdf_margins._marked_lines`): never counted
            marked = {id(line) for line in _marked_lines(page, rim)}
            lines = [line for line in lines if id(line) not in marked]
            rim = [line for line in rim if id(line) not in marked]
        kept = {id(line) for line in rim}
        lines = [line for line in lines if id(line) not in kept]
        if tally is not None:
            at_the_edges = [[line for line in row if id(line) in kept] for row in rows]
            lines.extend(tally.unrepeatable(page.number, at_the_edges, _may_hold_running_text(page.lines)))
    # (a table of nothing but such glyphs is not written on a page that has lost its text: `_leave_out_lost_pieces`)
    tables = [table.text for table in page.tables if not (page.lost_text and _is_lost_table(table))]
    return sum(solid_length(_LEADER_DOTS.sub("", _CID.sub("", text)))
               for text in [*(line.text for line in lines), *tables, *page.sideways,
                            *page.tilted, *page.form_values])


# Pages in a row that pdfium counts but cannot open, after which the document is taken to end (`_read_with_pdfium`).
_MAX_UNOPENED_PAGES = 64


def _read_with_pdfium(data: bytes, options: ConvertOptions, error: Exception,
                      extraction: Extraction) -> tuple[list[_Page], int, int, list[int]]:
    """When pdfminer cannot open the document at all, reads only the page text with pdfium. If pdfium cannot open it either, the
    document is corrupted.

    As on the normal path, the character count is reported page by page (`Extraction.count`) and the remaining pages are not read
    once the limit is exceeded — without counting, a 200-page document with 300,000 characters per page was read for 122 seconds
    (Pinned by: test_pdf.py::TestPdfiumFallback::
    test_document_pdfminer_cannot_open_stops_reading_pages_once_the_character_limit_is_exceeded). The time budget is not checked —
    the point of the budget is to switch to simple extraction when it is exceeded, and this path is simple extraction from the
    start. The drawn-object and content estimate (`_page_drawing`) is taken from the page tree as pdfminer's parser reads it, for
    the page pdfium opens at each number (`_PdfiumPages`), and a page past it is opened by nobody, as on the normal path (the last
    item: those pages). Known
    accepted gap: when pdfminer cannot read the page tree either, every page goes to pdfium, and the decompression limit is applied
    only to the streams the estimate decodes."""
    try:
        document = _open_pdfium(data)
    except pdfium.PdfiumError as exc:
        if "password" in str(exc).lower():
            raise EncryptedDocumentError("The PDF is password-protected. Remove the password and upload it again.") from exc
        raise CorruptedDocumentError("The PDF structure could not be read.") from error

    try:
        total = len(document)
        limit = total if options.max_pages is None else min(total, options.max_pages)
        root = _page_tree_root(data)
        numbering = None if root is None else _PdfiumPages(root, document, lambda page: _past_bounds(page, _INFLATE_BUDGET.get()))
        pages = []
        refused = []
        unopened = 0
        for index in range(limit):
            if numbering is not None and numbering.refused(index, lambda page: _past_bounds(page, _INFLATE_BUDGET.get())):
                refused.append(index + 1)
                pages.append(_Page(number=index + 1, width=0.0, height=0.0, lines=[], tables=[], has_images=False,
                                   view=(0.0, 0.0, 0.0, 0.0), simple=True, pdfium_index=-1))
                unopened = 0
                continue
            try:
                pages.append(_pdfium_page(document, index))
                unopened = 0
            except pdfium.PdfiumError:
                # A page pdfium counts (it trusts `/Count`) but cannot open is an empty page, as on the normal path, and is
                # listed with the other pages of this path in the structure-failure warning; its size is unknown
                # (Pinned by: test_audit_pdf_head.py::TestPageOnlyPdfminerFinds::test_document_pdfminer_cannot_open_keeps_the_pages_pdfium_opens).
                pages.append(_Page(number=index + 1, width=0.0, height=0.0, lines=[], tables=[], has_images=False,
                                   view=(0.0, 0.0, 0.0, 0.0), simple=True))
                unopened += 1
                if unopened == _MAX_UNOPENED_PAGES:
                    # pdfium counts up to about a million pages that `/Count` promises, and the empty pages add no characters to
                    # stop at: `/Count 1000000` over two pages (1.1 KB) took 105 s and 737 MB. A run this long is the pages
                    # counted past the real ones, so it ends the document, and the run is not kept
                    # (Pinned by: test_audit_pdf_head.py::TestPageOnlyPdfminerFinds::test_a_count_far_past_the_pages_ends_at_the_real_ones).
                    del pages[-unopened:]
                    total = limit = len(pages)
                    break
            if extraction.count(_countable_chars(pages[-1]), options):
                break
        return pages, total, limit, refused
    finally:
        with _PDFIUM_LOCK:
            document.close()


def _past_bounds(page: object, budget: _InflateBudget) -> bool:
    """Whether pdfium must not open `page`: its drawing is past the bounds by which nobody opens a page (`_MAX_DRAWN_OBJECTS`,
    `_MAX_OPENED_CONTENT_BYTES`), or one of its fonts gives a code a long text (`_gives_a_code_long_text`)."""
    objects, content, *_ = _page_drawing(page, _MAX_DRAWN_OBJECTS, budget.painted, budget.forms)
    return objects > _MAX_DRAWN_OBJECTS or content > _MAX_OPENED_CONTENT_BYTES or _gives_a_code_long_text(page, budget)


def _page_tree_root(data: bytes) -> object:
    """The root of the page tree as pdfminer's parser reads it, for a document whose page list it could not build; None when it
    cannot read that either."""
    try:
        return PDFDocument(PDFParser(BytesIO(data))).catalog.get("Pages")
    except DocumentTooLargeError:
        raise
    except Exception:  # noqa: BLE001 — pdfium reads the document as before
        return None


def _pdfium_page_at(document: pdfium.PdfDocument, index: int | None) -> _Page:
    """`_pdfium_page`, or PdfiumError when pdfium must not open the page (`_PdfiumPages.index` gave None)."""
    if index is None:
        raise pdfium.PdfiumError("The page is not opened.")
    return _pdfium_page(document, index)


def _numbered(page: _Page, number: int) -> _Page:
    """`page` (read by pdfium, numbered after pdfium's page number) under pdfminer's page number `number`."""
    page.number = number
    return page


def _pdfium_page(document: pdfium.PdfDocument, index: int) -> _Page:
    with _PDFIUM_LOCK:
        page = document[index]
        try:
            return _simple_page(page, index)
        finally:
            page.close()


def _simple_page(page: pdfium.PdfPage, index: int) -> _Page:
    """Reads only the text of a page opened with pdfium, line by line (no line positions or font sizes). Called inside
    `_PDFIUM_LOCK`.

    Whether there are images is looked for only on a page without text — only the scan check (`_is_scanned`) and the OCR warning
    use it, and on a simple-extraction page with text it is unused because there are no picture positions (`figures`). Finding out
    means walking the page's objects one by one in Python, so a 300-page document sharing a form of 400,000 objects still took 1
    second per page after the time budget was exceeded
    (Pinned by: test_pdf_resource_limits.py::TestSimpleReadingOfPagesWithText).
    """
    width, height = page.get_size()
    textpage = page.get_textpage()
    text = _with_line_end_hyphens(textpage, textpage.get_text_range())
    textpage.close()

    rows = [" ".join(row.split()) for row in text.splitlines() if row.strip()]
    has_images = not rows and any(True for _ in page.get_objects(filter=(pdfium_c.FPDF_PAGEOBJ_IMAGE,), max_depth=3))
    lines = [_Line(top=float(number), bottom=number + 0.9, x0=0.0, x1=1.0, text=row, size=0.0)
             for number, row in enumerate(rows)]
    return _Page(number=index + 1, width=float(width), height=float(height), lines=lines, tables=[],
                 has_images=has_images, view=(0.0, 0.0, float(width), float(height)), simple=True)


# What pdfium writes for the hyphen a line ends in and the line break after it (`_with_line_end_hyphens`)
_LINE_END_HYPHEN = re.compile("[\u0002\ufffe]")


def _with_line_end_hyphens(textpage: pdfium.PdfTextPage, text: str) -> str:
    """`text` of a page as pdfium gives it, with the hyphen of a divided word and the line break after it where it puts one mark for
    the two: U+FFFE, and U+0002 in its older versions.

    They are two lines, as on every other page, and what becomes of the hyphen is asked of the document
    (`_pdf_paragraphs._hyphenated_word`). Left as it was, the mark cut such words in two unseen. pdfium puts U+FFFE for a glyph
    without Unicode too (its older versions write nothing), which is no hyphen: taken for hyphens, the ligatures of a paper
    ('Insuf-', 'cient') and the letters of a Persian page broke its lines. The two are told apart in the order they stand in;
    where their number is another than that of the marks, a page with such glyphs is left alone. The marks left are removed with
    the other characters nobody sees (Pinned by: test_pdf_hyphenated_words.py::TestPagesReadWithoutTheirStructure)."""
    marks = len(_LINE_END_HYPHEN.findall(text))
    if not marks:
        return text
    places = []  # of each character that may be written as a mark: whether it is a hyphen, and its code
    for place in range(textpage.count_chars()):
        hyphen = pdfium_c.FPDFText_IsHyphen(textpage, place) == 1
        code = pdfium_c.FPDFText_GetUnicode(textpage, place)
        if hyphen or code in (0, 0x0002, 0xFFFE):
            places.append((hyphen, code))
    # Which of the glyphs that are no hyphen were written depends on the version and the glyph: all, those with a code, or none
    for unwritten in ((), (0,), (0, 0x0002, 0xFFFE)):
        hyphens = [hyphen for hyphen, code in places if hyphen or code not in unwritten]
        if len(hyphens) == marks:
            break
    else:
        hyphens = [bool(places) and all(hyphen for hyphen, _ in places)] * marks
    found = iter(hyphens)
    return _LINE_END_HYPHEN.sub(lambda mark: "-\n" if next(found) else mark.group(), text)


# pdfium's reading of the page being read (`_pdfium_glyphs`), for the characters pdfminer could not decode
# (`_repair_replacement_chars`). Set around `_read_page` by its callers, so that the tests replacing `_read_page` keep its
# signature and those of `_read_page_from`.
_PAGE_GLYPHS: ContextVar[Callable[[], _Glyphs] | None] = ContextVar("_PAGE_GLYPHS", default=None)
# The page being read as pdfium draws it (`_drawn_page`), for the text that cannot be seen on it. Set in the same places
_DRAWN_PAGE: ContextVar[_Drawn | None] = ContextVar("_DRAWN_PAGE", default=None)


# Whether the pages being read get their web links (`ConvertOptions.keep_links`, set for one document by `_extract_pdf`)
_KEEP_LINKS: ContextVar[bool] = ContextVar("_KEEP_LINKS", default=False)
# Whether they get their words and where these stand (`ConvertOptions.page_pictures`, `_Page.words`)
_KEEP_WORDS: ContextVar[bool] = ContextVar("_KEEP_WORDS", default=False)
# The bytes the pictures of the pages of one document take at most (`ConvertOptions.page_pictures`). A page of text is about
# 0.2 MB, so more than a thousand pages; those past it are named in the warning of `refine_pages` as pages not looked at
_MAX_PAGE_PICTURES_BYTES = 256 * 1024 * 1024


# The page a page with its text on its side was read from (`_pdf_sideways`), noted on it for its links and struck texts
_TEXT_UPRIGHT = "text_upright"


def _read_page_from(source: object, page: object, placement_fit: tuple[float, float] | None) -> _Page:
    """Reads `page` from the `source` document. If that is another document (the one with text-box grouping off), the same page of
    that document is opened, read and closed. The web links are set on the lines from the page that was read
    (`_attach_links`): its characters are laid out already. A page of vertical writing gets neither links nor words: both are places
    on the page as it is drawn, and its lines stand turned."""
    if source is page.pdf:
        read = _read_page(page, placement_fit)
        _attach_what_stands_on(page, read)
        return read
    other = source.pages[page.page_number - 1]
    try:
        read = _read_page(other, placement_fit)
        _attach_what_stands_on(other, read)
        return read
    finally:
        other.close()


def _attach_what_stands_on(page: object, read: _Page) -> None:
    """The links, the struck texts and the words of a page that was read, from the page its lines are of."""
    upright = page.__dict__.pop(_TEXT_UPRIGHT, None)
    if read.before_turning is not None and upright is None:
        return
    read.link_entries = _attach_links(upright or page, read.lines)
    if not _KEEP_LINKS.get():
        # The links told where an address goes on in the next line (`_Line.end_links`)
        read.link_entries = []
        for line in read.lines:
            line.links = ()
    read.strike_entries = _attach_strikes(upright or page, read.lines)
    read.words = _words_of(page)


def _words_of(page: object) -> tuple:
    """The words of a page that was read, from its characters, which are laid out already; none unless they are asked for."""
    if not _KEEP_WORDS.get():
        return ()
    chars = page.chars
    sideways = [char for char in chars if _is_sideways(char)]
    if 2 * len(sideways) > len(chars):
        # A table set across the page: its words as they stand when the page is turned to be read
        # (Pinned by: test_tables.py::TestPagePictures::test_the_words_of_a_table_set_sideways)
        chars = [_turned(char) for char in sideways]
    elif _stands_on_its_head(page):
        chars = [{**char, "x0": -char["x1"], "x1": -char["x0"], "top": -char["bottom"], "bottom": -char["top"], "doctop": -char["bottom"]}
                 for char in chars]
    return page_words(extract_words(chars, x_tolerance=1.5, y_tolerance=2))


def _turned(char: dict) -> dict:
    x0, x1, top, bottom = char["x0"], char["x1"], char["top"], char["bottom"]
    upwards = char["matrix"][1] > 0
    box = (-bottom, -top, x0, x1) if upwards else (top, bottom, -x1, -x0)
    return {**char, "x0": box[0], "x1": box[1], "top": box[2], "bottom": box[3], "doctop": box[2], "upright": True}


def _survey_page(document: pdfium.PdfDocument, index: int) -> tuple[int, int, int, _Page | None]:
    """Surveys a page with pdfium before handing it to pdfminer. (number of text pieces, number of line pieces those pieces join
    into (`_text_line_pieces`), number of line/shape objects, the page read with pdfium if there are too many drawn objects).

    Text pieces (runs of characters continuing on the same line) take a few ms per page. With a generator such as Chrome that
    places every character separately the pieces are almost as many as the characters (13% of the characters for LibreOffice, 71%
    for Chrome Hangul), so the text-box grouping limit is measured in line pieces. Drawn objects are counted down into Form
    XObjects (`_FORM_NESTING_MAX` levels — with pypdfium2's default of 15 levels, 160,000 objects below that went uncounted and on
    to pdfminer) and counting stops the moment `_MAX_PAGE_OBJECTS` is exceeded. Such a page, and one with more than
    `_MAX_PAGE_CHARS` characters, is read right away from the page
    already open — pdfium too spends time and memory per object to open a page (1.7 seconds for a page of 240,000 forms), so it is
    not opened again. The number of lines/shapes (paths) is used to tell ruled grid pages apart (`_is_ruled_grid`).
    """
    with _PDFIUM_LOCK:
        try:
            page = document[index]
        except pdfium.PdfiumError:
            return 0, 0, 0, None
        try:
            try:
                text_page = page.get_textpage()
                try:
                    # pdfium from pypdfium2 5.16.0 on hands out the pieces of text drawn nowhere too (a text matrix that
                    # overflows puts them at NaN): they are no pieces of the page, as when pdfium left them out. Rounding
                    # one raised ValueError and the document was reported corrupted
                    # (Pinned by: test_audit_pdf_text.py::TestCharactersAtNonFinitePositions::test_pieces_drawn_nowhere_are_no_pieces).
                    rects = [rect for number in range(text_page.count_rects())
                             if all(map(math.isfinite, rect := text_page.get_rect(number)))]
                    pieces = len(rects)
                    line_pieces = _text_line_pieces(rects)
                    chars = text_page.count_chars()
                finally:
                    text_page.close()
            except pdfium.PdfiumError:
                pieces = line_pieces = chars = 0
            paths = objects = 0
            for obj in islice(page.get_objects(max_depth=_FORM_NESTING_MAX), _MAX_PAGE_OBJECTS + 1):
                objects += 1
                paths += obj.type == pdfium_c.FPDF_PAGEOBJ_PATH
            crowded = objects > _MAX_PAGE_OBJECTS or chars > _MAX_PAGE_CHARS
            return pieces, line_pieces, paths, _simple_page(page, index) if crowded else None
        except pdfium.PdfiumError:
            return 0, 0, 0, None
        finally:
            page.close()


def _text_line_pieces(rects: list[tuple[float, float, float, float]]) -> int:
    """Number of line pieces that pdfium's text piece boxes ((left, bottom, right, top)) join into: scanning left → right, a box is
    joined to a preceding piece that overlaps it vertically by at least half the height of the lower one and whose horizontal gap
    is at most the height (the larger one). It is an estimate matched to pdfminer's criterion for joining characters into a line
    (horizontal gap at most `char_margin` × the character width), so a line placed character by character is one piece and
    scattered characters stay separate (`_survey_page`). Only the rightmost piece is kept per 2pt-high bucket and neighbouring
    buckets are checked too, so the time is proportional to the number of pieces.
    """
    rightmost: dict[int, list[float]] = {}  # vertical position bucket → rightmost piece in that bucket [left, bottom, right, top]
    count = 0

    for left, bottom, right, top in sorted(rects):
        height = max(top - bottom, 0.1)
        key = round((top + bottom) / 4)
        for near in (key, key - 1, key + 1):
            piece = rightmost.get(near)
            if (piece is not None and min(piece[3], top) - max(piece[1], bottom) >= min(height, piece[3] - piece[1]) * 0.5
                    and left - piece[2] <= max(height, piece[3] - piece[1])):
                piece[2] = max(piece[2], right)
                rightmost[key] = piece
                break
        else:
            count += 1
            rightmost[key] = [left, bottom, right, top]

    return count


def _normalize_page_boxes(page: object) -> None:
    """Puts the MediaBox and CropBox of the pdfminer page into (lower left, upper right) order. Called before layout analysis.

    By the specification a box may be written with any two opposite corners (`[0 842 595 0]`). pdfplumber corrects the page size,
    but pdfminer shifts the characters using the y of the first corner written (842) as the origin, so all characters went below
    the page and were removed as outside the visible area (Pinned by: test_pdf_page_boxes.py::TestReversedPageBoxes). The
    corrected box is the same as the box pdfplumber uses.
    """
    source = page.page_obj
    for name in ("mediabox", "cropbox"):
        box = getattr(source, name, None)
        if (isinstance(box, list | tuple) and len(box) == 4 and all(isinstance(value, int | float) for value in box)
                and (box[0] > box[2] or box[1] > box[3])):
            x0, y0, x1, y1 = box
            setattr(source, name, (min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)))
    # A MediaBox without area (`[0 0 0 0]`, `[0 0 612 0]`) made a page of height 0, so every character lay outside the visible
    # area and was dropped, and pdfium read no more than that, so nothing took its place. Such a page is read as US Letter, the
    # size pdfium shows it at (Pinned by: test_pdf_page_boxes.py::TestEmptyMediaBox). pdfminer places the characters by the
    # MediaBox of its page (a box that is a point away from the origin shifted them off the page); pdfplumber measured the
    # CropBox from the page of height 0, so it is replaced too; a page turned by 90° is Letter on its side, or its picture was
    # cut out of the wrong place (Pinned by: ::test_picture_on_a_turned_page_whose_media_box_has_no_area_is_cut_out_where_it_is).
    # Nothing of the page is read before this, so no cached layout holds characters placed on the page without area.
    media = getattr(source, "mediabox", None)
    if (isinstance(media, list | tuple) and len(media) == 4 and all(isinstance(value, int | float) for value in media)
            and (media[2] - media[0] <= 0 or media[3] - media[1] <= 0)):
        source.mediabox = (0.0, 0.0, 612.0, 792.0)
        width, height = (612.0, 792.0) if getattr(page, "rotation", 0) % 180 == 0 else (792.0, 612.0)
        page.mediabox = page.cropbox = page.bbox = (0.0, 0.0, width, height)


def _is_ruled_grid(pieces: int, paths: int) -> bool:
    """Whether the page has more than `_GRID_MIN_TEXT_PIECES` text pieces and at least half as many lines/shapes (a large ruled
    table with lines drawn for every cell)."""
    return pieces > _GRID_MIN_TEXT_PIECES and paths * 2 >= pieces


def _repair_cid_system_info(page: object) -> None:
    """In an encrypted document, restores the CIDSystemInfo (Registry, Ordering) of a CID font broken by decryption from the name of
    its encoding CMap.

    reportlab writes these strings of the font dictionary unencrypted even in a PDF with only an owner password (copy protection).
    pdfminer 'decrypts' them and with the broken Ordering cannot find the Unicode mapping table, so every character of a
    non-embedded Korean font (UniKS-UCS2-H) became `(cid:n)` and the page was left with only empty tables (pdfium reads by the
    CMap name). Only fonts in an encrypted document whose Registry/Ordering are not `Adobe` plus a known ordering and whose encoding is a
    predefined `Uni(KS|JIS|GB|CNS)-…` CMap are repaired — correctly decrypted values are not touched. The font dictionary of that
    document cached by pdfminer is what gets repaired, so no global state changes. Known limitations: fonts used only inside a Form
    XObject are not looked at, and only RC4 garbles the strings. Under AES, left unencrypted, they are shorter than the 16-byte IV, so
    reading the font raises here and again when the page is read, and pdfium reads that page; written encrypted, as the standard
    asks, they need no repair
    (Pinned by: test_pdf.py::test_copy_protected_pdf_with_a_non_embedded_korean_cid_font_keeps_its_text,
    test_pdf.py::TestEncryptedWithAes::test_copy_protected_pdf_with_a_non_embedded_korean_cid_font_keeps_its_text_through_pdfium,
    test_korean_cid_font_whose_strings_are_encrypted_is_read_with_its_table).
    """
    if page.pdf.doc.decipher is None:
        return
    try:
        fonts = resolve1(resolve1(page.page_obj.resources or {}).get("Font"))
        for font in (resolve1(value) for value in fonts.values()) if isinstance(fonts, dict) else []:
            encoding = _UNICODE_CMAP.match(_name(resolve1(font.get("Encoding")))) if isinstance(font, dict) else None
            for descendant in (resolve1(font.get("DescendantFonts")) or []) if encoding else []:
                descendant = resolve1(descendant)
                info = resolve1(descendant.get("CIDSystemInfo")) if isinstance(descendant, dict) else None
                if isinstance(info, dict) and not _sound_cid_system_info(info):
                    info["Registry"], info["Ordering"] = b"Adobe", _CID_ORDERINGS[encoding.group(1)]
    except Exception:  # noqa: BLE001 — the repair is a bonus. Page reading meets a broken reference itself and handles it
        return


def _sound_cid_system_info(info: dict) -> bool:
    """Registry `Adobe` with a known Ordering. Checking only for printable ASCII let through wrongly decrypted bytes that happened
    to be printable (`b'"w#"Q'`, `b'(|>%Ue'`): the RC4 key comes from the document ID, so the garbage differs from file to file, and
    about 1 file in 400 kept its broken Ordering and lost all of its text (Pinned by:
    test_pdf.py::test_wrongly_decrypted_font_info_that_happens_to_be_printable_is_still_repaired)."""
    return resolve1(info.get("Registry")) == b"Adobe" and resolve1(info.get("Ordering")) in _KNOWN_CID_ORDERINGS


def _clips_its_cells(pdf: object) -> str | bool:
    """The writer of the document when it is one that sets a clipping path around each table cell (`_pdf_clip_tables`):
    "hancom" for Hangul's own PDF export (Producer `Hancom PDF …`), "word" for Microsoft Word, by its own export (Producer
    `Microsoft® Word …`) or through Acrobat's add-in (Creator `Acrobat PDFMaker … for Word`); False for any other."""
    try:
        information = pdf.metadata or {}  # type: ignore[attr-defined]
        producer, creator = information.get("Producer", ""), information.get("Creator", "")
    except Exception:  # noqa: BLE001 — a broken information dictionary says nothing
        return False
    if isinstance(producer, str) and producer.startswith(_CELL_CLIPPING_PRODUCERS):
        return "hancom"
    if ((isinstance(producer, str) and "Microsoft" in producer and "Word" in producer)
            or (isinstance(creator, str) and "PDFMaker" in creator and "Word" in creator)):
        return "word"
    return False


def _states_tables(pdf: object) -> bool:
    """Whether the structure tree of the document states a table: Word tags every table it writes, so a tagged Word
    document is read from its tags, as before, and not from its clips. The tree is kept for the pages (`_tagged_on`)."""
    holder = _TAGGED_TABLES.get()
    try:
        tables = _tagged_tables(pdf.doc)  # type: ignore[attr-defined]
    except Exception:  # noqa: BLE001 — a tree that cannot be read states nothing, as for `_tagged_on`
        return False
    if holder is not None:
        holder["tables"] = tables
    return bool(tables)


def _made_by_word(page: object) -> bool:
    """Whether the document says Microsoft Word wrote it (the Producer or the Creator of its information dictionary)."""
    try:
        information = page.pdf.metadata or {}
    except Exception:  # noqa: BLE001 — a broken information dictionary says nothing
        return False
    return any("Microsoft" in str(information.get(key, "")) and "Word" in str(information.get(key, "")) for key in ("Producer", "Creator"))


# Small capitals are drawn this much smaller than the capitals that start their words, at least and at most
_SMALL_CAPS_RATIO = (0.6, 0.9)


def _small_caps_size(chars: list[dict]) -> float:
    """The size of a line set in small capitals: the size of the capitals that start its words. 0.0 for any other line.

    A heading in small capitals ('3. RECOLLECTION OF NATIONAL INITIATIVES') draws each word's first letter at the size of
    the font and the rest as capitals made smaller: by the median the line had the size of the small capitals, the body's,
    and it was read as the first line of the paragraph under it (benchmark 01030000000147). Taken only where every
    letter is a capital, there are two sizes, `_SMALL_CAPS_RATIO` apart, and every word starts with a larger letter and
    goes on in smaller ones, or is all in larger ones (an initial, 'CCTV') or all in smaller ones (a small word of the
    text, 'OF'), and half the words of two letters or more at least are of the first kind (one is a raised initial over a
    line in capitals, 'T' + 'HE STORY BEGINS')
    (Pinned by: test_pdf_headings.py::TestSmallCapitals)."""
    letters = [char for char in chars if char["text"].isalpha()]
    if len(letters) < 4 or not all(char["text"].isupper() for char in letters):
        return 0.0
    large = max(char["size"] for char in letters)
    small = min(char["size"] for char in letters)
    if not large or not _SMALL_CAPS_RATIO[0] <= small / large <= _SMALL_CAPS_RATIO[1]:
        return 0.0
    if any(abs(char["size"] - large) > 0.1 and abs(char["size"] - small) > 0.1 for char in letters):
        return 0.0
    words: list[list[dict]] = []
    previous = None
    for char in sorted(chars, key=lambda char: char["x0"]):  # the characters of a line come grouped by their size
        if char["text"].isalpha():
            apart = previous is None or not previous["text"].isalpha() or previous["x1"] < char["x0"] - char["size"] * 0.2
            if apart:
                words.append([])
            words[-1].append(char)
        previous = char
    small_capped = 0
    for word in words:
        sizes = [abs(char["size"] - large) <= 0.1 for char in word]
        if all(sizes) or not any(sizes):
            continue  # an initial, a word in full capitals ('CCTV') or one in small letters in the text ('of')
        if not sizes[0] or any(sizes[1:]):
            return 0.0  # a larger letter inside a word
        small_capped += 1
    # most words start large: one ('T' raised before 'HE STORY BEGINS…') is a raised initial over a line in capitals
    spelled = sum(1 for word in words if len(word) > 1)
    return large if small_capped and small_capped * 2 >= spelled else 0.0


def _read_page(page: object, placement_fit: tuple[float, float] | None = None) -> _Page:
    read = _read_page_once(page, placement_fit)
    in_tables = _fields_in_tagged_tables(read)
    if in_tables:
        page.page_obj.fields_left_out = in_tables
        del page._layout
        page.flush_cache()
        read = _read_page_once(page, placement_fit)
    return read


def _read_page_once(page: object, placement_fit: tuple[float, float] | None) -> _Page:
    _normalize_page_boxes(page)
    _repair_cid_system_info(page)
    _repair_replacement_chars(page, _PAGE_GLYPHS.get())  # pdfium's character where pdfminer read U+FFFD
    _read_typed_ticks(page)
    layout_page = page  # the layout of a derived page (FilteredPage) redoes layout analysis from scratch, so read from the original page
    unmeasured = _unmeasured(page.chars)
    drawn_fields = getattr(page.page_obj, "fields_in_place", frozenset())  # set as the layout is made (`_pdf_form_drawing`)
    _PAGE_READING.set(_page_reading(page.chars, _LAPARAMS["word_margin"], _made_by_word(page)))
    _straighten_rules(page)
    unseen = _unseen_chars(page, _DRAWN_PAGE.get())
    page, dropped = _without_drawing_artifacts(page, unseen)
    clipped_chars = getattr(getattr(page, "root_page", page).layout, _CLIPPED, 0)  # drawn outside their clip (`_outside_its_clip`)
    clipped_chars += len(unseen)  # pdfium reads these too
    hidden_chars = sum(1 for char in dropped if char["text"].strip() and id(char) not in unseen) + clipped_chars
    page, as_drawn = _to_be_read(page, layout_page)
    turned = page is not as_drawn
    dropped = [] if turned else dropped
    placement_fit, placement_pending = _repair_placed_runs(page, placement_fit)
    named_figures = [] if turned else _named_figures(layout_page)
    drawings: list[tuple[float, float, float, float]] = []
    label_grids: list[tuple[float, float, float, float]] = []
    strokes = _open_strokes(page)
    searched = _without_glyph_outlines(_without_standing_bands(_without_slanted_lines(_without_unbounded_shapes(page))))
    searched = _without_unadvanced_spaces(_without_highlights(_without_chart_bars(_without_nested_fills(searched))))
    tables = _with_headers_above(page, _real_tables(searched, strokes, drawings, named_figures, label_grids))
    # What is taken out of the body flow is not the whole table area but the characters actually inside cells. Characters where the
    # table finder could not build a cell (e.g. a table continued onto the next page without a bottom border) are not held by any
    # cell, so removing by area would make them vanish silently
    # (Pinned by: test_quality.py::test_pdf_text_inside_a_table_area_is_never_dropped).
    table_boxes = [cell for _, _, cells, _ in tables for cell in _written_cells(cells)]
    in_cells = _BoxIndex(table_boxes).holds  # on a page with thousands of cells, scanning every cell per character is quadratic time
    page_chars = page.chars  # the chars of a filtered page (FilteredPage) are filtered again on every access

    # Slanted characters are not put into body lines (_without_drawing_artifacts). Small ones stay on the page for the table cells
    # and are separated out here. Characters drawn rotated by 90 degrees are also taken out of the body lines and read separately
    # after turning (_sideways_paragraphs). Those inside table cells stay as cell text.
    chars, tilted, sideways, cell_chars = [], [], [], []
    for char in page_chars:
        if not in_cells(char):
            (tilted if _is_tilted(char) else sideways if _is_sideways(char) else chars).append(char)
        else:
            cell_chars.append(char)
    sideways += getattr(page, "other_side", ())
    chars.sort(key=lambda char: char["top"])
    char_tops = [char["top"] for char in chars]
    # The tilted characters that are not text of the page (too large, pale, outside the view) or stay in a cell: a piece
    # of tilted text that holds one of them is not written (`_tilted_paragraphs`)
    tilted_apart = [char for char in (*dropped, *cell_chars) if _is_tilted(char)]
    dropped = sorted([*(char for char in dropped if not in_cells(char)), *tilted, *sideways],
                     key=lambda char: char["top"])
    dropped_tops = [char["top"] for char in dropped]
    copy_index = _CopyIndex(dropped, dropped_tops)
    layout_lines, owners = _layout_lines(page, layout_page)
    prepared = []
    # For lines on the same spot (copies of a line drawn on top of the same text) the characters at that height are picked only
    # once — same reason as `overprinted` below
    in_place: dict[tuple[float, float, float, float], list[dict]] = {}
    shown = _text_view(page)
    text_by_middle = None  # the page's non-blank characters by vertical middle, for the lines inside a cell
    for line, owner in zip(layout_lines, owners, strict=True):
        text = " ".join(line.get("text", "").split())
        if not text:
            continue
        spot = (line["x0"], line["x1"], line["top"], line["bottom"])
        if not all(abs(value) < _LAYOUT_INF for value in spot):
            # A line whose characters sit at a position that is not a finite number (a text matrix overflowing to infinity) is
            # drawn nowhere; pdfminer gives it its 'infinite' box (2**31 - 1). Its characters are already dropped (as outside
            # the view or, on a rotated page, for their position: `_without_drawing_artifacts`), but the layout line kept
            # their text and every copy came out as a body line (Pinned by: test_audit_pdf_text.py::
            # TestCharactersAtNonFinitePositions::test_a_rotated_page_is_read_too — on an upright page `_beyond_view` drops
            # such a line as well). No page reaches that far (14,400pt × UserUnit 75,000).
            continue
        if shown and _beyond_view(line, shown[0]):
            continue
        in_table = in_cells(line)
        if spot in in_place and not in_table:
            prepared.append((line, owner, text, in_place[spot]))
            continue
        level = _chars_at_line_level(line, chars, char_tops)
        if in_table:
            # The line is rebuilt from only the characters outside the cells that were grouped into one line with cell text ('주1)',
            # '원' right up against the table border). Removing the whole line made them vanish, held neither by the cell text nor
            # by the body (Pinned by: test_pdf.py::TestRuledTables::
            # test_text_right_outside_a_cell_on_the_same_line_as_the_cell_text_is_kept).
            text_by_middle = text_by_middle or _text_chars_by_middle(page_chars)
            line = _part_outside_cells(line, level, text_by_middle)
            if line is None:
                continue
            text = line["text"]
        inside = [char for char in level if line["x0"] - 1 <= char["x0"] <= line["x1"] + 1]
        if not in_table:
            in_place[spot] = inside
        prepared.append((line, owner, text, inside))
    # Lines holding the same kept characters over removed copies become one (a word in fake bold on part of a line; Pinned by:
    # test_pdf.py::TestDrawingArtifacts::test_a_word_in_fake_bold_on_part_of_a_line_is_read_once)
    prepared = _rejoined_copy_lines(prepared, lambda line: copy_index.at(line)[0])
    # An initial drawn after its lines is joined to the first of them (Pinned by: test_pdf_reading_order.py::TestDropCaps::
    # test_a_drop_cap_drawn_after_its_lines_is_joined_to_its_word)
    prepared = _joined_late_initials(prepared, lambda line: [char for char in _chars_at_line_level(line, chars, char_tops)
                                                             if line["x0"] - 1 <= char["x0"] <= line["x1"] + 1])
    groups = list({id(inside): inside for *_, inside in prepared}.values())  # each identical group of characters once
    spacings = _letter_spacings(groups)
    spaces_written = _writes_spaces(groups)
    pitches = _fixed_pitches(groups)

    fixed_fonts = _fixed_fonts(chars)
    lines, line_owners = [], []
    rules = _thin_rules(page) if prepared else []
    rule_tops = [top for top, _, _ in rules]
    named_tables = _heights_of_named_tables(rules, [text for _, _, text, _ in prepared], page.height)
    kept_lines: dict[str, list[dict]] = {}  # text → lines already kept (to find copies of a line drawn on top of the same text)
    # A raised number the line texts do not show as raised (see `_Page.unshown_marks`): in a body line, or a small digit in the
    # table cells or the sideways text, where scripts are not marked
    unshown_marks = _small_digits(cell_chars) or _small_digits(sideways)
    # (spot, text) of lines kept with their text unchanged although copies were nearby. A later line with the same spot and text has
    # the same copies, so `_text_without_artifacts` always drops it; it is dropped without scanning the copies again — a 3.2KB PDF
    # that drew the same text 16,000 times on top of itself through a form scanned all the copies for every line and took 52 seconds
    # (Pinned by: test_pdf_resource_limits.py::TestOverprintedCopiesOfOneLine).
    overprinted: set[tuple[float, float, float, float, str]] = set()
    for line, owner, text, inside in prepared:
        spot = (line["x0"], line["x1"], line["top"], line["bottom"], line.get("text", ""))
        if spot in overprinted:
            continue
        # A line with Hebrew or Arabic letters is read from its characters as they stand on the page (`_pdf_bidi._logical`):
        # the text pdfminer built follows the order they were drawn in, which is that of the page for one program and
        # that of reading for another. What follows for scripts, letter spacing and initials reads left to right and is
        # not asked.
        leftwards = _RIGHT_TO_LEFT.search(text) is not None
        if leftwards:
            # Only the characters whose middle is on the line: `inside` reaches a point past both ends, and the first letter
            # of the piece beside the line was read into it a second time
            own = [char for char in inside if line["x0"] <= (char["x0"] + char["x1"]) / 2 <= line["x1"]]
            text = _text_from_chars(own) or text
        elif any(char.get("restored") for char in inside):
            text = _text_from_chars(inside) or text  # the line text pdfminer built lacks the restored spaces
        elif len(text) <= 6 and not _has_letter(text):
            text = _number_set_apart(_text_from_chars(inside)) or text  # '.1' beside an item read from right to left
        if not leftwards:
            text = (_fixed_pitch_text(inside, pitches) or _letter_spaced_text(inside, spacings)
                    or _without_gaps_in_words(inside, _without_spacing_gaps(inside, text, spacings), spaces_written=spaces_written))
        has_copies, shadowed = copy_index.at(line)  # removed characters under the line (`_CopyIndex`)
        if has_copies:
            kept = _text_without_artifacts(line, text, inside, kept_lines, shadowed)
            if kept is None:
                continue
            if kept == text:
                overprinted.add(spot)
            text = kept
        kept_lines.setdefault(text, []).append(line)
        top, bottom = line["top"], line["bottom"]
        if not leftwards:
            text = _scripted_text(inside, text) or text
            unshown_marks = unshown_marks or _raised_digits_unshown(inside, text)
            text, top, bottom = _drop_cap(inside, text) or (text, top, bottom)
        sizes = [char["size"] for char in inside if char["text"].strip()]
        size = _small_caps_size(inside) or (statistics.median(sizes) if sizes else 0.0)
        text = with_a_mark_of_a_list(_drawn_text(text), inside)
        letters, math_letters, digits, big_signs = _letters_of(inside)
        lines.append(_Line(top=top, bottom=bottom, x0=line["x0"], x1=line["x1"], text=text,
                           size=size, parts=_gap_parts(inside, text, size),
                           fine_parts=_gap_parts(inside, text, size, _UNSPACED_GAP_RATIO),
                           bold=_is_bold_line(inside), italic=_is_italic_line(inside), face=_face_of(inside),
                           space_at_end=_space_at_end(inside),
                           marked=_is_marked_line(inside), letters=letters, math_letters=math_letters, digits=digits,
                           big_signs=big_signs,
                           first_word=None if leftwards else _first_word(inside, text),
                           typed=None if leftwards else _as_typed(inside, fixed_fonts),
                           words=() if leftwards or not (_may_be_of_a_named_table(named_tables, top, bottom) or _may_be_a_header(rule_tops, top))
                           else _word_places(inside, text)))
        line_owners.append(owner)
    lines = _place_xobject_lines(lines, line_owners)
    # The squares and dots in the grid of a named figure are parts of the drawing, as they were while the grid was a table
    # (Pinned by: test_pdf_named_figures.py::TestShapesOfAFigure)
    icons = _mark_checkboxes(page, lines, [*(bbox for bbox, _, _, _ in tables), *label_grids], in_cells)
    _mark_circle_bullets(page, lines, [*label_grids, *icons])

    if not lines and chars:
        # A page for which layout analysis could not build lines (rare) is read with simple extraction instead.
        fallback = page.filter(lambda obj: obj.get("object_type") != "char"
                               or not (in_cells(obj) or _is_tilted(obj)))
        for index, text in enumerate((fallback.extract_text() or "").splitlines()):
            if text.strip():
                lines.append(_Line(top=float(index), bottom=float(index) + 0.9, x0=0.0, x1=1.0, text=_drawn_text(text.strip()),
                                   size=0.0))

    text_view = _text_view(page)
    # Text set at any other angle is read the same way, along its own direction (`_tilted_paragraphs`), and written after it
    sideways_text = [_drawn_text(text) for text in _sideways_paragraphs(sideways)]
    # ... on a page that has other text. A page of slanted text alone (a page laid askew, a scan with its text layer) is
    # left without lines, as before, and read by pdfium whole and in its order (Pinned by:
    # test_pdf_tilted_text.py::TestReadAsItIsWritten::test_a_page_of_tilted_text_alone_is_left_to_the_other_reader)
    tilted_text = ([_drawn_text(text) for text in _tilted_paragraphs(tilted, tilted_apart)]
                   if lines or tables or sideways_text else [])
    outline_points = (sum(len(curve.get("pts", ())) for curve in page.curves)
                      if not lines and not tables and not sideways_text else 0)
    blank = not (page.chars or page.images or page.curves or page.rects or page.lines or dropped)
    view, figures, before_turning = _figures_on(page, as_drawn)
    lookups = _TableLookups(page, figures)
    unmapped, lost_text = _unmapped_glyphs(page_chars)
    return _Page(number=page.page_number, width=float(page.width), height=float(page.height), lines=lines,
                 tables=_drawn_past_the_page(page, [_with_open_below(_ruled_table(bbox, rows, boxes, lookups, header), lookups)
                                                    for bbox, rows, boxes, header in tables]),
                 has_images=bool(page.images), view=view, figures=figures,
                 has_outlines=outline_points >= _OUTLINE_MIN_POINTS,
                 outlined_text=bool(lines) and not tables and sum(len(line.text) for line in lines) <= _LITTLE_TEXT_CHARS
                 and _has_outlined_rows(page.curves, view),
                 placement_fit=placement_fit, placement_pending=placement_pending, sideways=sideways_text, tilted=tilted_text,
                 text_view=text_view[0] if text_view else None,
                 cell_sizes=dict(Counter(round(char["size"] * 2) / 2 for char in cell_chars
                                         if char["text"].strip() and char.get("size"))),
                 form_values=_form_values(layout_page, [] if turned else lines, _FORM_POSITIONS.get(),
                                          drawn_fields),
                 values_in_place=[] if turned else _values_in_place(layout_page, drawn_fields, _FORM_POSITIONS.get()),
                 hidden_chars=hidden_chars if not lines and not tables and not sideways_text else 0,
                 stamped=_stamped(tilted) if not lines and not tables and not sideways_text else "",
                 clipped_chars=clipped_chars, has_unseen=bool(unseen), unmapped=unmapped, lost_text=lost_text,
                 undecodable=blank and _has_undecodable_contents(layout_page), unmeasured=unmeasured,
                 rules=rules if lines else [], bands=_shade_bands(page) if lines else [],
                 uprights=_upright_rules(page) if lines else [], strokes=strokes, drawings=drawings, named_figures=named_figures,
                 tagged=_tagged_on(layout_page, page_chars) if lines else [],
                 letter_shapes=_letter_shapes(page.curves, sorted((line.top, line.bottom, line.x0, line.x1) for line in lines),
                                              chars, char_tops) if lines else 0,
                 literal_carets=any("^" in char["text"] and not _is_a_formula(char["text"]) for char in page_chars), unshown_marks=unshown_marks,
                 before_turning=before_turning, on_its_head=getattr(page, "on_its_head", False),
                 leftwards=_PAGE_READING.get().leftwards is True)


def _to_be_read(page: object, layout_page: object) -> tuple[object, object]:
    """The page as it is read and as it was drawn, which are one and the same unless it is turned upright: a page written from top to
    bottom (`_turned_page`), or one with its text on its side (`_with_its_text_upright`, noted on `layout_page`). The formulas of TeX
    are in LaTeX on a page that is not turned (`_with_its_formulas`)."""
    turned = _turned_page(page)
    if turned is page:
        turned = _with_its_text_upright(page)
        if turned is page:
            page = _with_its_formulas(page)
            layout_page.__dict__[_WRITTEN] = page if isinstance(page, _PageOfFormulas) else None  # type: ignore[attr-defined]
            return page, page
        layout_page.__dict__[_TEXT_UPRIGHT] = turned  # type: ignore[attr-defined]
    # which way its lines run shows on the page as it is read
    _PAGE_READING.set(_page_reading(turned.chars, _LAPARAMS["word_margin"], _made_by_word(layout_page)))
    return turned, page


def _layout_lines(page: object, layout_page: object) -> tuple[list[dict], list[int | None]]:
    """The lines of the layout and the Form XObject each was drawn in (`_xobject_owners`), from the page the layout was made
    of. A page with its text on its side has a layout of its own; a page of vertical writing has none."""
    if isinstance(page, _SidewaysPage | _PageOfFormulas):
        layout_page = page
    elif isinstance(page, _TurnedPage):
        layout_page = None
    lines = page.objects.get("textlinehorizontal", [])
    owners = [] if layout_page is None else _xobject_owners(layout_page)
    if len(owners) != len(lines):
        return lines, [None] * len(lines)  # if the order correspondence is not certain, nothing is moved
    return _rejoined_lines(layout_page, lines, owners)


def _figures_on(page: object, as_drawn: object) -> tuple[tuple, list, tuple | None]:
    """The visible area and the pictures of the page being read, and the same as the page was drawn (`_Page.before_turning`)
    where it was turned to be read."""
    view = _view_box(as_drawn)
    figures = _figure_boxes(as_drawn, view)
    if page is as_drawn:
        return view, figures, None
    return (page.turned(view), [(*page.turned(figure[:4]), figure[4]) for figure in figures],
            (view, [figure[:4] for figure in figures]))


def _tagged_on(page: object, chars: list[dict]) -> list:
    """The tagged tables of a pdfplumber page with the text of their cells (`_pdf_tagged_tables`); none outside a
    conversion, for a document without a structure tree, and for a page the tree states no table on."""
    holder = _TAGGED_TABLES.get()
    if holder is None:
        return []
    try:
        if "tables" not in holder:
            holder["tables"] = _tagged_tables(page.pdf.doc)  # type: ignore[attr-defined]
        tables = holder["tables"].get(page.page_obj.pageid)  # type: ignore[attr-defined]
        return _page_tagged_tables(tables, chars) if tables else []
    except Exception:  # noqa: BLE001 — the page is read as one without tags
        return []


def _beyond_view(line: dict, view: tuple[float, float, float, float]) -> bool:
    """Whether a layout line lies where no character kept on the page can belong to it: above or below the visible area, or
    more than 1pt right of it. Every character of such a line is outside the view and dropped (`_without_drawing_artifacts`),
    so the line would be dropped as a copy of removed characters anyway (`_text_without_artifacts`) — but finding that out
    picks the kept characters at its height and scans the removed ones, and 6,000 characters placed apart far right of the
    page (x = 2e9) on one row took that scan for every one of them. The removed ones are indexed now (`_CopyIndex`); the
    kept ones are still picked line by line, so 8,000 characters right of the page on the rows of 40,000 small ones (21KB)
    take 27 seconds without this and 1.9 with (Pinned by: test_audit_pdf_text.py::TestTooManyTextBoxes::
    test_lines_beyond_the_view_are_not_matched_against_the_characters_of_the_page). The left side is not judged: a wide
    kept character starting left of the view could still be centred inside it."""
    return line["bottom"] < view[1] or line["top"] > view[3] or line["x0"] - 1 > view[2]


def _metadata(decoded: dict, infos: list[dict]) -> dict[str, str]:
    """The title, the author and the last change from the document information. String values are decoded again from the original bytes
    (`infos`) instead of the values decoded by pdfplumber (`decoded`)."""
    raw: dict = {}
    for info in infos:
        raw.update(info)

    metadata = {}
    for key, source in (("title", "Title"), ("author", "Author"), ("modified", "ModDate")):
        try:
            value = resolve1(raw.get(source))
        except Exception:  # noqa: BLE001 — like pdfplumber, skip a value that cannot be resolved (reading the document continues)
            value = None
        value = _info_text(value) if isinstance(value, bytes) else decoded.get(source)
        if isinstance(value, bytes):
            value = value.decode("utf-8", errors="replace")
        if isinstance(value, str) and value.strip():
            metadata[key] = value.strip()
    if modified := moment(metadata.pop("modified", None)):
        metadata["modified"] = modified
    return metadata


def _page_list(numbers: list[int]) -> str:
    shown = ", ".join(str(number) for number in numbers[:10])
    return f"{shown} and more" if len(numbers) > 10 else shown
