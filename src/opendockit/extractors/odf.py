"""OpenDocument (ODT, ODS, ODP) → Markdown.

An ODF package is a ZIP: `content.xml` holds the body (`office:text`, `office:spreadsheet` or `office:presentation`) and the
automatic styles, `styles.xml` the named styles, list styles and master pages (headers and footers), `meta.xml` the document
properties, and `META-INF/manifest.xml` says whether the parts are encrypted. Everything is read with `zipfile` + `lxml`;
decisions are recorded in docs/decisions/odf.md.

The three formats share one renderer (`_Renderer`): paragraphs, lists, tables, frames and notes are the same elements in all of them.
"""

from base64 import b64decode
import binascii
from bisect import bisect_right
from collections.abc import Iterator
from dataclasses import dataclass, replace
from datetime import datetime
from io import BytesIO
from itertools import groupby
import operator
import re
import sys
from urllib.parse import unquote
import zipfile
import zlib

from lxml import etree

from opendockit._compat import sum
from opendockit.exceptions import CorruptedDocumentError, EncryptedDocumentError
from opendockit.extractors._charts import _value_rows, embedded_table
from opendockit.extractors._code_styles import CodeParagraphs, code_style
from opendockit.extractors._inline import (
    LINK_OPEN,
    SUBSCRIPT,
    SUPERSCRIPT,
    Highlight,
    highlight_of,
    link_close,
    link_target,
    mark_emphasis,
    mark_highlight,
    mark_script,
    mark_strike,
    merge_emphasis_marks,
    resolve_inline,
    resolve_scripts,
    resolve_strikes,
    rgb_of,
)
from opendockit.extractors._lists import cell_level_mark, format_number, is_placeholder_only, paragraph_head
from opendockit.extractors._mathml import MATH_IGNORED, base_child, binomials, has_bar, literal, mathml_structure, text_leaf
from opendockit.extractors._notation import TableBudget, chars_left, comment_line, format_dutmal, note_table, omitted_rows_warning
from opendockit.extractors._package import decimal_int
from opendockit.extractors._properties import moment

# Splitting a sheet into tables, title rows and merge filling are the spreadsheet extractor's rules. They are imported as they are
# (private names, nothing edited there) so that an ODS sheet and the XLSX it was saved from come out the same — an exception to the
# dependency direction, like DOCX altChunk → html (docs/decisions/odf.md.
# Pinned by: test_odf.py::TestSpreadsheet::test_two_tables_on_one_sheet_are_split_like_xlsx).
from opendockit.extractors._sheet_format import format_cell
from opendockit.extractors._sheet_layout import _append_sheet, _collect_rows, _HiddenCells, _warn_once
from opendockit.extractors._symbols import SYMBOL_GLYPHS, has_other_meanings, symbol_font_text
from opendockit.extractors._xml import charge_markup, thread_parser
from opendockit.markdown import CellHeading, TableGrid, join_blocks, merged_copy, render_table, solid_length
from opendockit.models import ConvertOptions, Extraction, Section, SectionKind, name_in_warning


_OFFICE = "urn:oasis:names:tc:opendocument:xmlns:office:1.0"
_TEXT = "urn:oasis:names:tc:opendocument:xmlns:text:1.0"
_TABLE = "urn:oasis:names:tc:opendocument:xmlns:table:1.0"
_DRAW = "urn:oasis:names:tc:opendocument:xmlns:drawing:1.0"
_STYLE = "urn:oasis:names:tc:opendocument:xmlns:style:1.0"
_FO = "urn:oasis:names:tc:opendocument:xmlns:xsl-fo-compatible:1.0"
_SVG = "urn:oasis:names:tc:opendocument:xmlns:svg-compatible:1.0"
_PRESENTATION = "urn:oasis:names:tc:opendocument:xmlns:presentation:1.0"
_CHART = "urn:oasis:names:tc:opendocument:xmlns:chart:1.0"
_META = "urn:oasis:names:tc:opendocument:xmlns:meta:1.0"
_DC = "http://purl.org/dc/elements/1.1/"
_XLINK = "http://www.w3.org/1999/xlink"
_MATH = "http://www.w3.org/1998/Math/MathML"

_P, _H, _SPAN, _A = f"{{{_TEXT}}}p", f"{{{_TEXT}}}h", f"{{{_TEXT}}}span", f"{{{_TEXT}}}a"
_S, _TAB, _LINE_BREAK = f"{{{_TEXT}}}s", f"{{{_TEXT}}}tab", f"{{{_TEXT}}}line-break"
_LIST, _LIST_ITEM, _LIST_HEADER = f"{{{_TEXT}}}list", f"{{{_TEXT}}}list-item", f"{{{_TEXT}}}list-header"
_NOTE, _NOTE_BODY = f"{{{_TEXT}}}note", f"{{{_TEXT}}}note-body"
_RUBY, _RUBY_BASE, _RUBY_TEXT = f"{{{_TEXT}}}ruby", f"{{{_TEXT}}}ruby-base", f"{{{_TEXT}}}ruby-text"
_SEQUENCE = f"{{{_TEXT}}}sequence"
_SECTION = f"{{{_TEXT}}}section"
_NUMBER = f"{{{_TEXT}}}number"
_HIDDEN_TEXT, _HIDDEN_PARAGRAPH, _IS_HIDDEN = f"{{{_TEXT}}}hidden-text", f"{{{_TEXT}}}hidden-paragraph", f"{{{_TEXT}}}is-hidden"
_CHANGE = f"{{{_TEXT}}}change"
_TEXT_STYLE_NAME, _OUTLINE_LEVEL = f"{{{_TEXT}}}style-name", f"{{{_TEXT}}}outline-level"
_TABLE_ELEMENT, _ROW = f"{{{_TABLE}}}table", f"{{{_TABLE}}}table-row"
_CELL, _COVERED = f"{{{_TABLE}}}table-cell", f"{{{_TABLE}}}covered-table-cell"
_ROWS_REPEATED, _COLS_REPEATED = f"{{{_TABLE}}}number-rows-repeated", f"{{{_TABLE}}}number-columns-repeated"
_ROWS_SPANNED, _COLS_SPANNED = f"{{{_TABLE}}}number-rows-spanned", f"{{{_TABLE}}}number-columns-spanned"
_FRAME, _TEXT_BOX, _IMAGE, _OBJECT = f"{{{_DRAW}}}frame", f"{{{_DRAW}}}text-box", f"{{{_DRAW}}}image", f"{{{_DRAW}}}object"
_PAGE, _GROUP, _DRAW_LINK = f"{{{_DRAW}}}page", f"{{{_DRAW}}}g", f"{{{_DRAW}}}a"
_DRAW_PREFIX = f"{{{_DRAW}}}"
_ANNOTATION = f"{{{_OFFICE}}}annotation"
# A comment on a slide as LibreOffice writes it: OpenDocument 1.2 has no comment for a `draw:page`, so Impress puts its own
# element there, with the children of `office:annotation` (`slide`).
_SLIDE_ANNOTATION = "{http://openoffice.org/2009/office}annotation"
_HREF = f"{{{_XLINK}}}href"
_XML_ID = "{http://www.w3.org/XML/1998/namespace}id"
_CLASS, _PLACEHOLDER = f"{{{_PRESENTATION}}}class", f"{{{_PRESENTATION}}}placeholder"
_NOTES = f"{{{_PRESENTATION}}}notes"
_STYLE_NAME, _PARENT_STYLE, _FAMILY = f"{{{_STYLE}}}name", f"{{{_STYLE}}}parent-style-name", f"{{{_STYLE}}}family"

# Wrappers around table rows (header rows, row groups of an outline). Rows are read through them in document order.
_ROW_GROUPS = frozenset(f"{{{_TABLE}}}{name}" for name in ("table-header-rows", "table-rows", "table-row-group"))
_COLUMN = f"{{{_TABLE}}}table-column"
_VISIBILITY = f"{{{_TABLE}}}visibility"
_NOT_SHOWN = frozenset(("collapse", "filter"))   # a row or column hidden by hand or in a closed group, and a row a filter leaves out
_COLUMN_GROUPS = frozenset(f"{{{_TABLE}}}{name}" for name in ("table-header-columns", "table-columns", "table-column-group"))
# Wrappers around body blocks: sections and the generated indexes (a table of contents keeps its entries as paragraphs inside
# `text:index-body`). Their `…-source` children are the index settings, not content, and are not descended into.
_BLOCK_WRAPPERS = frozenset(f"{{{_TEXT}}}{name}" for name in (
    "section", "index-body", "index-title", "table-of-content", "illustration-index", "table-index", "object-index", "user-index",
    "alphabetical-index", "bibliography"))
_NUMBERED_PARAGRAPH = f"{{{_TEXT}}}numbered-paragraph"
_DIGITS = re.compile(r"[0-9]+")
# Inline elements whose text is not document content: the page number fields hold the number cached at the last save, and the
# citation of a note is replaced by `[^n]`.
_SKIPPED_INLINE = frozenset(f"{{{_TEXT}}}{name}" for name in ("page-number", "page-count", "note-citation", "script"))
# Placeholders of a slide or notes page that are not content (the same ones the PPTX extractor leaves out).
_SKIPPED_CLASSES = frozenset(("header", "footer", "date-time", "page-number", "page", "notes", "handout"))
_HEADERS = tuple(f"{{{_STYLE}}}{name}" for name in ("header", "header-first", "header-left"))
_FOOTERS = tuple(f"{{{_STYLE}}}{name}" for name in ("footer", "footer-first", "footer-left"))

_xml_parser = thread_parser(resolve_entities=False, no_network=True, remove_comments=True, remove_pis=True)
# ODF collapses white space in paragraph text (runs of spaces, tabs and line ends count as one space); real spaces, tabs and line
# breaks are the elements `text:s`, `text:tab` and `text:line-break`. Indented XML otherwise became line breaks inside a sentence.
_XML_SPACE = re.compile(r"[ \t\r\n]+")
_HEADING_STYLE = re.compile(r"Heading_20_([1-9])")
_TIME_VALUE = re.compile(r"PT(\d+)H(\d+)M(\d+)(?:[.,]\d+)?S")

# ---- Bounds on values written in the file (docs/decisions/odf.md) ------------------------------------------------
# Nesting of blocks (sections, lists, tables in cells, text boxes, groups) and of inline elements (spans in spans). Deeper content
# is kept as plain text. Rendering recurses, so without a bound a crafted file ended in a RecursionError
# (Pinned by: test_odf.py::TestHostileInput::test_deeply_nested_elements_keep_their_text_without_recursing).
_MAX_DEPTH = 40
# `text:s text:c="…"`: spaces are collapsed to one by the converter anyway, so only a few are written.
_MAX_SPACES = 8
# A position or repeat count far beyond any real sheet. Counts are clamped to it so that arithmetic stays on small integers.
_FAR = 1 << 40
# A repeated row or cell that has text is written out this many times at most …
_MAX_REPEAT = 10_000
# … and all repeated copies of one document together may add this many characters at most. `number-rows-repeated="1000000"` on a
# row with text is a few bytes in the file; expanded without a bound it was gigabytes of output when `max_chars` is None
# (Pinned by: test_odf.py::TestHostileInput::test_repeated_rows_with_text_are_cut_short_with_a_warning).
_REPEAT_BUDGET = 5_000_000
# In a table of a text document or a slide every copy of a cell is a cell of the grid, with or without text, so the copies are
# bounded by their number too: a row of one letter and 500 empty cells, repeated 10,000 times, was 5 million grid cells — 13 s
# and 2.7 GB from a file of a few hundred bytes
# (Pinned by: test_odf.py::TestHostileInput::test_repeated_row_of_many_cells_in_a_text_table_is_bounded_by_cell_count).
_REPEAT_CELLS = 200_000
# The same for the rows of a sheet, where a cell is cheaper (text in a list, no grid) and long runs of equal rows are real:
# the copies of a document may add this many cells, empty ones included. One character in column CV of a row repeated
# 10,000 times is 10,000 characters of the text budget and a million cells: 500 such rows (2 KB) ran for a minute with the
# default options and for ten without a character limit
# (Pinned by: test_odf.py::TestHostileInput::test_repeated_sheet_rows_are_bounded_by_cell_count).
_REPEAT_SHEET_CELLS = 2_000_000
# Columns of a sheet beyond this are not materialized whatever `max_sheet_cols` says (the widest sheet LibreOffice and Excel have).
_MAX_COLUMNS = 16_384

# `style:num-format` of a numbered list level → number shape of `_lists.format_number`. LibreOffice writes the letter and Korean
# formats as the start of the sequence ("가, 나, 다, ..."), so the first character decides.
_NUMBER_SHAPES = {"1": "DIGIT", "a": "LATIN_SMALL", "A": "LATIN_CAPITAL", "i": "ROMAN_SMALL", "I": "ROMAN_CAPITAL",
                  "가": "GANADA", "ㄱ": "HANGUL_JAMO", "①": "CIRCLED_DIGIT", "㉮": "CIRCLED_HANGUL_SYLLABLE",
                  "㉠": "CIRCLED_HANGUL_JAMO", "일": "HANGUL_PHONETIC", "一": "IDEOGRAPH"}


@dataclass(frozen=True, slots=True)
class _Context:
    """Where the content being rendered will end up."""

    in_cell: bool = False   # inside a table cell: list levels are marked with `cell_level_mark`, headings are plain text
    in_note: bool = False   # inside a footnote or speaker notes: a table is flattened to one line (`note_table`)
    plain: bool = False     # no emphasis and no links (slide titles, sheet cells, speaker notes, chart text)
    quote: bool = False     # speaker notes: list levels are marked without a bullet, like the PPTX extractor
    grid: TableGrid | None = None   # the table whose cell is being read (a nested table is handed to it)
    # a block of a cell of a layout box, a one-column table of the body: a heading is remembered as one (`OdfRenderer._table`)
    box: bool = False


_BODY = _Context()
_PLAIN = _Context(plain=True)
_SHEET_CELL = _Context(in_cell=True, plain=True)
_TITLE = _Context(in_cell=True, plain=True, quote=True)
_SPEAKER_NOTES = _Context(in_cell=True, in_note=True, plain=True, quote=True)


@dataclass(slots=True)
class _Run:
    """A piece of paragraph text with the formatting in effect."""

    text: str
    bold: bool = False
    italic: bool = False
    script: str = ""        # SUPERSCRIPT / SUBSCRIPT / ""
    strike: bool = False
    href: str | None = None     # the address of the link the text is in, already vetted by `_inline.link_target`
    highlight: Highlight | None = None  # `_inline.highlight_of`


@dataclass(slots=True)
class _Block:
    """Something inside a paragraph that stands as a block of its own (a picture, a text box, a chart)."""

    text: str


class _Formula(str):
    """The `$…$` text of a formula object, told apart from other frame content so that it can stay inline."""

    __slots__ = ()


@dataclass(frozen=True, slots=True)
class _ListLevel:
    kind: str = "bullet"    # "bullet", "number" or "none" (a level that shows no label)
    shape: str = "DIGIT"
    prefix: str = ""
    suffix: str = "."
    start: int = 1
    display: int = 1        # how many levels the label shows, its own and those above it (`text:display-levels`)


_DEFAULT_LEVEL = _ListLevel()
# (bold, italic, script, strike, bold of East Asian text, italic of East Asian text, background, colour); None = the style does not say, so the
# enclosing text decides (for the East Asian pair: the Western value is used).
_Look = tuple[bool | None, bool | None, str | None, bool | None, bool | None, bool | None, str | None, str | None]
_NO_LOOK: _Look = (None,) * 8
_PLAIN_LOOK: _Look = (False, False, "", False, None, None, None, None)
# What a paragraph of code may hold beside its text (`_Renderer.code_text`)
_WRITES_NOTHING = frozenset(f"{{{_TEXT}}}{tag}" for tag in ("soft-page-break", "bookmark", "bookmark-start", "bookmark-end"))
_INDENT_MAX = 120   # the most spaces one element writes there: more than in a sentence (`_MAX_SPACES`), as they are the indentation
_PIECES_MAX = 20_000
_AUTOMATIC_STYLES = f"{{{_OFFICE}}}automatic-styles"
# Hangul, kana, Han characters and full-width forms: the text ODF formats with the `…-asian` properties.
_EAST_ASIAN = re.compile("[\u1100-\u11ff\u2e80-\u9fff\ua960-\ua97f\uac00-\ud7ff\uf900-\ufaff\uff00-\uffef]")


class _Styles:
    """The styles the renderer looks at: character formatting of text styles, the title paragraph style, list styles, hidden
    sheets and hidden slides. Named styles come from styles.xml, automatic ones from the part being rendered."""

    def __init__(self) -> None:
        self._text: dict[str, tuple[str | None, _Look]] = {}    # text style → (parent, own formatting)
        self._resolved: dict[str, _Look] = {}
        self._hidden: dict[str, bool] = {}   # text style → hides its text (`text:display="none"`), when the style says so
        self._paragraph_parents: dict[str, str | None] = {}
        self._code: dict[str | None, tuple[str, bool] | None] = {}   # paragraph style → what `code` says of it, once looked up
        self._automatic: set[str] = set()   # the paragraph styles that hold the direct formatting of paragraphs
        self._lists: dict[str, dict[int, _ListLevel]] = {}
        self.hidden_tables: set[str] = set()
        self.hidden_pages: set[str] = set()
        self._date_codes: dict[str, str | None] = {}   # date or time style → its format in the codes of a workbook (`_date_code`)
        self._fonts: dict[str, str] = {}   # text style → the font it names, in lower case
        self._symbol_fonts: dict[str | None, str | None] = {}   # text style → its symbol font, once looked up (`symbol_font`)
        self._positive_styles: dict[str, str | None] = {}   # another data style → the style it shows a value above zero in
        self._cell_styles: dict[str, tuple[str | None, str | None]] = {}   # cell style → (parent, data style)

    def add(self, container: etree._Element | None) -> None:
        """Read `office:styles` or `office:automatic-styles`."""
        for node in container if container is not None else ():
            tag = node.tag
            if not isinstance(tag, str):
                continue
            name = node.get(_STYLE_NAME)
            if name is None:
                continue
            if tag == f"{{{_TEXT}}}list-style":
                self._lists[name] = _list_levels(node)
            elif tag == _DATE_STYLE or tag == _TIME_STYLE:
                self._date_codes[name] = _date_code(node)
            elif tag.startswith(_NUMBER_STYLES):
                self._positive_styles[name] = _style_of_a_date(node)
            elif tag == f"{{{_STYLE}}}style":
                family = node.get(_FAMILY)
                if family == "text":
                    properties = node.find(f"{{{_STYLE}}}text-properties")
                    self._text[name] = (node.get(_PARENT_STYLE), _own_look(properties))
                    font = (properties.get(_FONT_FAMILY) or properties.get(_FONT_NAME)) if properties is not None else None
                    if font is not None:
                        self._fonts[name] = font.strip("'\" ").lower()
                    self._symbol_fonts.clear()
                    display = properties.get(f"{{{_TEXT}}}display") if properties is not None else None
                    if display is not None:
                        self._hidden[name] = display == "none"
                    self._resolved.clear()
                elif family == "paragraph":
                    self._paragraph_parents[name] = node.get(_PARENT_STYLE)
                    if container.tag == _AUTOMATIC_STYLES:
                        self._automatic.add(name)
                elif family == "table-cell":
                    self._cell_styles[name] = (node.get(_PARENT_STYLE), node.get(_DATA_STYLE))
                elif family == "table":
                    properties = node.find(f"{{{_STYLE}}}table-properties")
                    if properties is not None and properties.get(f"{{{_TABLE}}}display") == "false":
                        self.hidden_tables.add(name)
                elif family == "drawing-page":
                    properties = node.find(f"{{{_STYLE}}}drawing-page-properties")
                    if properties is not None and properties.get(f"{{{_PRESENTATION}}}visibility") == "hidden":
                        self.hidden_pages.add(name)

    def look(self, name: str | None) -> _Look:
        """Formatting of a text style with what it inherits from its parents. The chain is followed 16 styles at most (a style that
        names itself as parent would otherwise never end)."""
        if name is None or name not in self._text:
            return _NO_LOOK
        if name not in self._resolved:
            look: _Look = _NO_LOOK
            current: str | None = name
            for _ in range(16):
                if current is None or current not in self._text:
                    break
                current, own = self._text[current]
                look = tuple(have if have is not None else inherited for have, inherited in zip(look, own, strict=True))
            self._resolved[name] = look
        return self._resolved[name]

    @property
    def has_date_formats(self) -> bool:
        """Whether any date or time style of the document can be written as a workbook format (`date_format`)."""
        return any(code is not None for code in self._date_codes.values())

    def date_format(self, name: str | None) -> str | None:
        """The format of the dates of a cell style, in the codes of a workbook (`yyyy-mm-dd`): that of its data style, or of the
        nearest parent that has one (16 styles at most). None when the style shows no date or shows one this reader cannot
        write in those codes."""
        current = name
        for _ in range(16):
            if current is None or current not in self._cell_styles:
                return None
            current, data_style = self._cell_styles[current]
            if data_style is not None:
                # The format of a workbook that ends in `;@` ('m/d/yy;@', every date of Excel's own list) is saved by
                # LibreOffice as a style for text that hands a number to the date style (`_style_of_a_date`): the cell
                # kept the text the sheet shows, `09/11/06`, where the XLSX of the same workbook is `2006-09-11`
                # (Pinned by: test_odf.py::TestSpreadsheetDates::test_a_date_format_with_a_section_for_text).
                return self._date_codes.get(data_style if data_style in self._date_codes else self._positive_styles.get(data_style))
        return None

    def symbol_font(self, name: str | None) -> str | None:
        """The symbol font a text style writes its characters in (Symbol, Wingdings, Webdings …), from the style or the
        nearest parent that names a font (16 styles at most); None for any other font."""
        if not self._fonts:
            return None   # no text style names a font: nothing to look up for any span
        if name in self._symbol_fonts:
            return self._symbol_fonts[name]
        current, found = name, None
        for _ in range(16):
            if current is None or current not in self._text:
                break
            font = self._fonts.get(current)
            if font is not None:
                found = font if font in SYMBOL_GLYPHS or has_other_meanings(font) else None
                break
            current = self._text[current][0]
        self._symbol_fonts[name] = found
        return found

    def hides(self, name: str | None) -> bool:
        """Whether a text style hides its text (`text:display="none"`, the character attribute 'Hidden'), from the style or the
        nearest parent that says so (16 styles at most)."""
        current = name
        for _ in range(16):
            if current is None or current not in self._text:
                return False
            if current in self._hidden:
                return self._hidden[current]
            current = self._text[current][0]
        return False

    def code(self, name: str | None) -> tuple[str, bool] | None:
        """(paragraph style, whether its name says code) when a paragraph style is one for code (`_code_styles`), else None. The
        style is the named one: LibreOffice gives lines of one listing automatic styles of their own."""
        if name not in self._code:
            named = self._paragraph_parents.get(name) if name in self._automatic else name
            sure = code_style(named, self._paragraph_parents.get)
            self._code[name] = None if named is None or sure is None else (named, sure)
        return self._code[name]

    def heading_level(self, name: str | None) -> int:
        """Heading level a paragraph style stands for when the paragraph is a `text:p`: 1 for the 'Title' style, n for the
        built-in 'Heading n' styles (LibreOffice names them `Heading_20_n`), also for styles derived from them; 0 otherwise.
        The chain of parents is followed 16 styles at most."""
        for _ in range(16):
            if name is None:
                return 0
            if name == "Title":
                return 1
            match = _HEADING_STYLE.fullmatch(name)
            if match:
                return min(int(match.group(1)), 6)
            name = self._paragraph_parents.get(name)
        return 0

    def list_level(self, name: str | None, level: int) -> _ListLevel:
        return self._lists.get(name or "", {}).get(level, _DEFAULT_LEVEL)

    def has_list(self, name: str | None) -> bool:
        """Is `name` a list style the document defines?"""
        return bool(name) and name in self._lists

    def shown_depth(self, name: str | None, level: int) -> int:
        """Indentation of a list level: the number of levels above it that show a label. Impress writes the unbulleted first level
        of a text box as a list level without a label, and its bullets one level down are the top level of what is shown."""
        levels = self._lists.get(name or "", {})
        return sum(1 for above in range(level) if levels.get(above, _DEFAULT_LEVEL).kind != "none")


# A list label that Markdown would read as the mark of a block: `#` … `######` (a heading) or one starting with `>` (a quote)
_BLOCK_MARK_LABEL = re.compile(r"#{1,6}(?=\s|$)|>")


def _label_text(label: str) -> str:
    """A list label as text at the head of a line. A label is text of the document, never structure: `#` or `>` written as the
    label (a `text:number`, or the prefix of a number style) turned the paragraph into a heading or a block quote, so the mark
    is escaped (`\\#`, `\\>`). A dash stays: a bullet is what it shows
    (Pinned by: test_odf.py::TestTextDocument::test_list_label_that_is_a_heading_or_quote_mark_stays_text)."""
    return f"\\{label}" if _BLOCK_MARK_LABEL.match(label) else label


def _own_look(properties: etree._Element | None) -> _Look:
    if properties is None:
        return _NO_LOOK
    weight, asian_weight = properties.get(f"{{{_FO}}}font-weight"), properties.get(f"{{{_STYLE}}}font-weight-asian")
    slant, asian_slant = properties.get(f"{{{_FO}}}font-style"), properties.get(f"{{{_STYLE}}}font-style-asian")
    position = (properties.get(f"{{{_STYLE}}}text-position") or "").split()
    line = properties.get(f"{{{_STYLE}}}text-line-through-style")
    script: str | None = None
    if position:
        first = position[0]
        if first == "super" or (first[:1].isdigit() and first.rstrip("%").strip("0.") != ""):
            script = SUPERSCRIPT
        elif first == "sub" or first.startswith("-"):
            script = SUBSCRIPT
        else:
            script = ""
    return (_is_bold(weight), _is_italic(slant), script, None if line is None else line != "none",
            _is_bold(asian_weight), _is_italic(asian_slant), properties.get(f"{{{_FO}}}background-color"),
            properties.get(f"{{{_FO}}}color"))


def _is_bold(weight: str | None) -> bool | None:
    return None if weight is None else weight == "bold" or (weight.isdecimal() and len(weight) == 3 and weight >= "600")


def _is_italic(slant: str | None) -> bool | None:
    return None if slant is None else slant in ("italic", "oblique")


def _run(text: str, look: _Look, href: str | None) -> "_Run":
    """A run with the formatting that applies to its text. ODF keeps bold and italic separately for Western and East Asian text
    (`fo:font-weight` / `style:font-weight-asian`), and LibreOffice may set only the one for the script the text is in — a bold
    Korean word had only the Asian property, so reading the Western one alone lost the emphasis of Korean documents
    (Pinned by: test_odf.py::TestInlineFormatting::test_bold_korean_text_is_read_from_the_asian_font_properties)."""
    bold, italic, script, strike, asian_bold, asian_italic, background, color = look
    if (asian_bold is not None or asian_italic is not None) and _EAST_ASIAN.search(text):
        bold = bold if asian_bold is None else asian_bold
        italic = italic if asian_italic is None else asian_italic
    return _Run(text, bool(bold), bool(italic), script or "", bool(strike), href,
                highlight_of(rgb_of(background), rgb_of(color)))


def _list_levels(style: etree._Element) -> dict[int, _ListLevel]:
    """Levels of a `text:list-style`, keyed from 0. A numbered level without a number format shows no label."""
    levels: dict[int, _ListLevel] = {}
    for node in style:
        tag = node.tag
        if not isinstance(tag, str) or not tag.startswith(f"{{{_TEXT}}}list-level-style-"):
            continue
        level = decimal_int(node.get(f"{{{_TEXT}}}level"), 0)
        if not 1 <= level <= _MAX_DEPTH:
            continue
        if tag.endswith("-number"):
            number_format = node.get(f"{{{_STYLE}}}num-format") or ""
            if not number_format:
                levels[level - 1] = _ListLevel(kind="none")
                continue
            start = decimal_int(node.get(f"{{{_TEXT}}}start-value"), 1)
            levels[level - 1] = _ListLevel("number", _NUMBER_SHAPES.get(number_format[0], "DIGIT"),
                                           node.get(f"{{{_STYLE}}}num-prefix") or "", node.get(f"{{{_STYLE}}}num-suffix") or "",
                                           min(max(start, 0), _FAR),
                                           min(max(decimal_int(node.get(f"{{{_TEXT}}}display-levels"), 1), 1), level))
        else:
            levels[level - 1] = _DEFAULT_LEVEL
    return levels


class _Package:
    """The parts of the ODF archive. A part that is missing, too large or cannot be decompressed reads as None, so one broken
    picture or sub-document costs only itself."""

    def __init__(self, archive: zipfile.ZipFile, limit: int) -> None:
        self._archive = archive
        self._infos = {info.filename: info for info in archive.infolist()}
        self._limit = limit
        self._pictures: dict[str, bytes | None] = {}

    def has(self, name: str) -> bool:
        return name in self._infos

    def read(self, name: str) -> bytes | None:
        info = self._infos.get(name)
        if info is None or info.is_dir() or info.file_size > self._limit:
            return None
        try:
            with self._archive.open(info) as part:
                # zipfile hands the length to zlib as a C ssize_t (`hwp._read_stream_to_end`)
                data = part.read(min(self._limit + 1, sys.maxsize))
        except (zipfile.BadZipFile, zlib.error, EOFError, OSError, RuntimeError, NotImplementedError, ValueError):
            return None
        return data if len(data) <= self._limit else None

    def xml(self, name: str) -> etree._Element | None:
        data = self.read(name)
        return _parse(data) if data is not None else None

    def linked(self, href: str | None) -> str | None:
        """Name of the part an `xlink:href` points to, or None for a link out of the package (external pictures are never fetched)."""
        if not href:
            return None
        name = href.removeprefix("./")
        if "://" in name or name.startswith(("/", "#")) or ".." in name.split("/"):
            return None
        # Word, Excel and PowerPoint name the folder of an object with a slash at its end (`Object 1/`), LibreOffice without one:
        # every formula and chart of a document they saved was lost without a warning (Pinned by: test_odf.py::TestObjects::
        # test_object_folder_named_with_a_slash_as_office_writes_it).
        name = name.rstrip("/")
        if name in self._infos or f"{name}/content.xml" in self._infos:
            return name
        return unquote(name)

    def picture(self, href: str | None) -> bytes | None:
        """A picture part is decompressed once however many frames show it; the same bytes object is handed on, so the converter
        decodes it once as well."""
        name = self.linked(href)
        if name is None:
            return None
        if name not in self._pictures:
            self._pictures[name] = self.read(name) or None
        return self._pictures[name]


def _parse(data: bytes) -> etree._Element | None:
    charge_markup(data)
    try:
        return etree.fromstring(data, parser=_xml_parser())
    except (etree.XMLSyntaxError, ValueError):
        return None


def _rows(table: etree._Element) -> Iterator[etree._Element]:
    """The `table:table-row` elements of a table in document order, through the header-row and row-group wrappers. Walks with a
    stack, not recursion (row groups nest)."""
    stack = [iter(table)]
    while stack:
        for node in stack[-1]:
            if node.tag == _ROW:
                yield node
            elif node.tag in _ROW_GROUPS and len(stack) < _MAX_DEPTH:
                stack.append(iter(node))
                break
        else:
            stack.pop()


def _is_one_column(table: etree._Element) -> bool:
    """Whether every row of a table holds one cell, written once: a layout box (`OdfRenderer._table`)."""
    rows = 0
    for row in _rows(table):
        cells = [cell for cell in row if cell.tag == _CELL or cell.tag == _COVERED]
        if len(cells) != 1 or cells[0].tag != _CELL or _repeat(cells[0], _COLS_REPEATED) != 1 or _repeat(row, _ROWS_REPEATED) != 1:
            return False
        rows += 1
    return rows > 0


def _first_used_column(table: etree._Element) -> int:
    """Number of columns before the leftmost cell of a sheet that holds a value (0 when there is none). The column limit counts
    from there, as for XLSX and XLS (`spreadsheet._first_used_column`): a small table that starts at column GW is not 'beyond
    column 100' (Pinned by: test_odf.py::TestSpreadsheet::test_column_limit_counts_from_the_first_used_column).
    Each row is read only up to its first value or up to the best column found so far."""
    best = _FAR
    value_type = f"{{{_OFFICE}}}value-type"
    for row in _rows(table):
        column = 0
        for cell in row:
            tag = cell.tag
            if tag != _CELL and tag != _COVERED:
                continue
            if column >= best:
                break
            if tag == _CELL and (cell.get(value_type) is not None or cell.find(_P) is not None):
                best = column
                break
            column += _repeat(cell, _COLS_REPEATED)
    return best if best < _FAR else 0


def _top_level_blocks(body: etree._Element) -> Iterator[etree._Element]:
    """The blocks of a text document, looking through sections and indexes, so that the character limit is checked per paragraph
    even when the whole document sits in one section. Hidden sections are left out."""
    stack = [iter(body)]
    while stack:
        for node in stack[-1]:
            if node.tag in _BLOCK_WRAPPERS and len(stack) < _MAX_DEPTH:
                if not _is_hidden_section(node):
                    stack.append(iter(node))
                    break
            else:
                yield node
        else:
            stack.pop()


def _is_caption(paragraph: etree._Element) -> bool:
    """Whether a paragraph is numbered by a sequence field of its own (`text:sequence`, 'Figure 1'), not one in a frame, a note or
    a comment inside it."""
    for field in paragraph.iter(_SEQUENCE):
        parent = field.getparent()
        while (parent is not None and parent is not paragraph and etree.QName(parent).namespace != _DRAW
               and parent.tag not in (_NOTE, _ANNOTATION)):
            parent = parent.getparent()
        if parent is paragraph:
            return True
    return False


def _is_hidden_section(node: etree._Element) -> bool:
    """A section hidden for good (`text:display="none"`) or by a condition that held when the file was saved (LibreOffice
    writes `text:is-hidden="true"` on a conditional section only while it is hidden). See `_is_hidden`."""
    if node.tag != _SECTION:
        return False
    display = node.get(f"{{{_TEXT}}}display")
    return display == "none" or (node.get(f"{{{_TEXT}}}condition") is not None and node.get(_IS_HIDDEN) == "true")


def _is_hidden(paragraph: etree._Element) -> bool:
    """Whether a paragraph is hidden by a hidden-paragraph field whose condition held when the file was saved.

    Hidden text is not text of the document, as in DOCX (w:vanish) and RTF (`\\v`): characters in a text style with
    `text:display="none"`, `text:hidden-text` and `text:hidden-paragraph` fields with `text:is-hidden="true"`, and conditional
    sections that are hidden. They came out as body text, so a hidden draft value read like a valid one (Pinned by:
    test_odf.py::TestHiddenText). Known accepted gap: a condition is not evaluated — the state saved in the file is used — and
    hiding set on a paragraph style is not followed (as in DOCX).
    """
    return any(child.tag == _HIDDEN_PARAGRAPH and child.get(_IS_HIDDEN) == "true" for child in paragraph)


def _takes_a_number_when_empty(paragraph: etree._Element) -> bool:
    """Whether an empty paragraph of a list item is shown with its label: not a hidden paragraph (`_is_hidden`) and not the mark
    a tracked deletion leaves (`text:change`), the way DOCX counts an empty numbered paragraph but not a deleted one."""
    return not _is_hidden(paragraph) and next(paragraph.iter(_CHANGE), None) is None


def _repeat(node: etree._Element, attribute: str) -> int:
    return min(max(decimal_int(node.get(attribute), 1), 1), _FAR)


def _flat_text(node: etree._Element) -> str:
    return " ".join("".join(node.itertext()).split())


_WORD_ENDS = frozenset((_P, _H, _TAB, _LINE_BREAK, _S))


def _words(node: etree._Element) -> str:
    """`_flat_text` with a space where the text has a tab, a line break, a space written as an element, or a new
    paragraph: the two lines of a comment, and the items of a list in one, read `its sourceplease` and `onetwo` (Pinned
    by: test_odf.py::TestTextDocument::test_the_lines_and_the_items_of_a_comment_stay_apart)."""
    pieces: list[str] = []
    for event, element in etree.iterwalk(node, events=("start", "end", "comment", "pi")):
        if event == "start":
            pieces.append((" " if element.tag in _WORD_ENDS else "") + (element.text or ""))
        elif element is not node:
            pieces.append(element.tail or "")   # after an element, a comment or a processing instruction
    return " ".join("".join(pieces).split())


def _mathml_latex(node: etree._Element, depth: int) -> str:
    """Presentation MathML as one LaTeX-style line: scripts, fractions, radicals, limits, fences and matrices; unknown elements
    have their children joined. The same rules as `_html_math._mathml_latex` (which works on a parsed HTML tree), so an equation reads
    the same from HTML and from ODF. Deeper than `_MAX_DEPTH` only the characters are joined."""
    tag = node.tag
    if not isinstance(tag, str):
        return ""
    name = tag.rsplit("}", 1)[-1]
    if name in MATH_IGNORED:
        return ""
    if depth >= _MAX_DEPTH:
        return literal("".join("".join(node.itertext()).split()))
    children = [child for child in node if isinstance(child.tag, str)]
    parts = [_mathml_latex(child, depth + 1) for child in children]
    if not parts:
        if name == "mtext":
            return text_leaf(node.text or "")
        return literal(" ".join((node.text or "").split()))   # mi, mn, mo, ms
    if name == "semantics":
        return parts[0]   # the first child is the presentation form, the rest are annotations
    if name == "mspace":
        return " "
    fence = (node.get("open", "("), (node.get("separators") or ",").strip()[:1], node.get("close", ")")) if name == "mfenced" else None
    elements = [base_child(child, _math_name, _math_elements) for child in children]
    structure = mathml_structure(name, parts, fence, elements,  # scripts, fractions, radicals, fences, matrices (`_mathml`)
                                 bar=has_bar(node.get("linethickness")))
    return "".join(binomials(parts)) if structure is None else structure


def _number_text(value: float) -> str:
    return str(int(value)) if value.is_integer() and abs(value) < 1e15 else format(value, ".15g")


_NUMBER_NS = "urn:oasis:names:tc:opendocument:xmlns:datastyle:1.0"
_DATE_STYLE, _TIME_STYLE = f"{{{_NUMBER_NS}}}date-style", f"{{{_NUMBER_NS}}}time-style"
_NUMBER_STYLES = f"{{{_NUMBER_NS}}}"
_FONT_FAMILY, _FONT_NAME = f"{{{_FO}}}font-family", f"{{{_STYLE}}}font-name"
_STYLE_MAP, _MAP_CONDITION, _MAP_APPLIES = f"{{{_STYLE}}}map", f"{{{_STYLE}}}condition", f"{{{_STYLE}}}apply-style-name"
_DATA_STYLE = f"{{{_STYLE}}}data-style-name"
_DEFAULT_CELL_STYLE = f"{{{_TABLE}}}default-cell-style-name"
_CELL_STYLE = f"{{{_TABLE}}}style-name"
_VALUE_TYPE, _DATE_VALUE = f"{{{_OFFICE}}}value-type", f"{{{_OFFICE}}}date-value"
_OFFICE_VALUE = f"{{{_OFFICE}}}value"
_LONG, _TEXTUAL = f"{{{_NUMBER_NS}}}style", f"{{{_NUMBER_NS}}}textual"
# The parts of a date or time style → the code of a workbook format for it, (short, long).
_DATE_PARTS = {"year": ("yy", "yyyy"), "day": ("d", "dd"), "day-of-week": ("ddd", "dddd"), "hours": ("h", "hh"),
               "minutes": ("m", "mm"), "seconds": ("s", "ss")}


# A condition of a `style:map` on the value of the cell, and the serial numbers of the first and the last day a workbook
# can hold (1900-01-01, 9999-12-31): a condition that holds for both holds for every date.
_VALUE_CONDITION = re.compile(r"value\(\)(<=|>=|!=|<|>|=)(-?[0-9]+(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?)")
_COMPARISONS = {"<": operator.lt, "<=": operator.le, ">": operator.gt, ">=": operator.ge, "=": operator.eq, "!=": operator.ne}
_DATE_SERIALS = (1.0, 2958465.0)


def _style_of_a_date(style: etree._Element) -> str | None:
    """The style a data style that is none for dates (`number:text-style`, `number:number-style`) shows a date in: that
    of its first `style:map` whose condition holds for every date (`value()>0`, `value()<=1.7976931348623157E+308`). None
    when it has none, or when the first condition that may hold does not hold for every date: which style applies then
    depends on the day."""
    for rule in style.iterchildren(_STYLE_MAP):
        match = _VALUE_CONDITION.fullmatch((rule.get(_MAP_CONDITION) or "").replace(" ", ""))
        if match is None:
            return None
        holds = [_COMPARISONS[match.group(1)](serial, float(match.group(2))) for serial in _DATE_SERIALS]
        if all(holds):
            return rule.get(_MAP_APPLIES)
        if any(holds):
            return None
    return None


def _date_code(style: etree._Element) -> str | None:
    """A `number:date-style` or `number:time-style` as the format code a workbook writes for it ('dd/mm/yy', 'yyyy"년" m"월"'),
    so that a date of a sheet is written by the rule of the XLSX reader (`_sheet_format.format_cell`). None for a style with a
    part those codes have no letter for (an era, a quarter, a week number), for hours that run past the day, and for minutes
    that stand beside neither hours nor seconds (the code would read as months)."""
    if style.get(f"{{{_NUMBER_NS}}}truncate-on-overflow") == "false":
        return None
    codes: list[str] = []
    parts: set[str] = set()
    for part in style:
        tag = part.tag
        if not isinstance(tag, str) or not tag.startswith(f"{{{_NUMBER_NS}}}"):
            continue   # style:text-properties, style:map
        kind = tag[len(_NUMBER_NS) + 2:]
        long = part.get(_LONG) == "long"
        if kind == "text":
            literal = part.text or ""
            codes.append("".join(f"\\{char}" for char in literal) if len(literal) <= 64 else "")
        elif kind == "month":
            codes.append(("mmm", "mmmm")[long] if part.get(_TEXTUAL) == "true" else ("m", "mm")[long])
        elif kind == "am-pm":
            codes.append("AM/PM")
        elif kind in _DATE_PARTS:
            codes.append(_DATE_PARTS[kind][long])
            if kind == "seconds" and part.get(f"{{{_NUMBER_NS}}}decimal-places", "0") != "0":
                return None
        else:
            return None
        parts.add(kind)
    if "minutes" in parts and not parts & {"hours", "seconds"}:
        return None
    return "".join(codes) if parts - {"text"} else None


# What the content of a document that holds a date cell must contain: the name of the attribute its value is stored in
# (`office:date-value`, whatever prefix its namespace has). Looked for once in the bytes, before any sheet is searched.
_DATE_CELL_MARK = b"date-value"
# The most date cells of a sheet that are remembered one by one (`_date_cells_of`).
_MAX_DATE_CELLS = 200_000
_DATE_CELLS = etree.XPath("(.//t:table-cell[@o:value-type='date'])[position() <= $most]", namespaces={"t": _TABLE, "o": _OFFICE})


def _date_cells_of(table: etree._Element) -> frozenset[etree._Element] | None:
    """The cells of a sheet that hold a date, found by one search of the sheet. None when there are more than
    `_MAX_DATE_CELLS`: then every cell is asked.

    Deliberate: the cells are not asked one by one what they hold, and a sheet is searched only when the bytes of the content
    name a date cell at all (`_DATE_CELL_MARK`) and the document has a date format. Asking each displayed cell for its value
    type cost 8% of the time a sheet takes (240,000 cells without a date: 1.08 s → 1.19 s), and so did the search (80 ms); a
    look through the bytes costs nothing that can be measured, so a workbook without dates takes what it took."""
    cells = _DATE_CELLS(table, most=_MAX_DATE_CELLS + 1)
    return frozenset(cells) if len(cells) <= _MAX_DATE_CELLS else None


def _sheet_columns(table: etree._Element) -> Iterator[tuple[int, int, etree._Element]]:
    """The `table:table-column` elements of a sheet, each with its first column and the end of its run (0-based, the end not in
    it). They stand in the table, in header columns or in groups (walked without recursion), before the rows."""
    column = 0
    stack = [iter(table)]
    while stack:
        for node in stack[-1]:
            tag = node.tag
            if tag == _COLUMN:
                end = min(column + _repeat(node, _COLS_REPEATED), _FAR)
                yield column, end, node
                column = end
            elif tag in _COLUMN_GROUPS and len(stack) < _MAX_DEPTH:
                stack.append(iter(node))
                break
            elif tag == _ROW or tag in _ROW_GROUPS:
                return
        else:
            stack.pop()


def _column_cell_styles(table: etree._Element) -> tuple[list[int], list[str | None]]:
    """The default cell style of the columns of a sheet, as (first column of each run, its style): LibreOffice writes the style
    of a cell only where it differs from that of its column, so a column formatted as dates holds date cells without a style.
    A run past the last one has none."""
    starts: list[int] = []
    names: list[str | None] = []
    for first, _, column in _sheet_columns(table):
        starts.append(first)
        names.append(column.get(_DEFAULT_CELL_STYLE))
    return starts, names


def _stored_value(cell: etree._Element) -> str:
    """Text for a cell that has a value but no `text:p` (files written by other programs than LibreOffice): the stored value in a
    plain form. A cell LibreOffice wrote always has its displayed text."""
    kind = cell.get(f"{{{_OFFICE}}}value-type")
    if kind in ("float", "currency", "percentage"):
        try:
            value = float(cell.get(f"{{{_OFFICE}}}value", ""))
        except ValueError:
            return ""
        # Multiplied before the test for a finite number: 1e308 passed it and came out as 'inf%' (Pinned by: test_audit_office.py::
        # TestOdsPercentageBeyondTheLargestNumber::test_stored_percentage_that_overflows_is_left_empty_like_an_infinite_value).
        if kind == "percentage":
            value *= 100
        if value != value or value in (float("inf"), float("-inf")):
            return ""
        return f"{_number_text(round(value, 10))}%" if kind == "percentage" else _number_text(value)
    if kind == "date":
        return (cell.get(f"{{{_OFFICE}}}date-value") or "").removesuffix("T00:00:00").replace("T", " ")
    if kind == "time":
        value = cell.get(f"{{{_OFFICE}}}time-value") or ""
        match = _TIME_VALUE.fullmatch(value)
        return f"{int(match.group(1)[:9]):02d}:{int(match.group(2)[:9]):02d}:{int(match.group(3)[:9]):02d}" if match else value
    if kind == "boolean":
        return "TRUE" if cell.get(f"{{{_OFFICE}}}boolean-value") == "true" else "FALSE"
    if kind == "string":
        return cell.get(f"{{{_OFFICE}}}string-value") or ""
    return ""


def _cell_reference(row: int, column: int) -> str:
    """A1-style name of a cell (0-based row and column) for a comment line. Empty beyond the sheet sizes real programs have."""
    if row >= 1 << 21 or column >= _MAX_COLUMNS:
        return ""
    letters = ""
    column += 1
    while column:
        column, remainder = divmod(column - 1, 26)
        letters = chr(ord("A") + remainder) + letters
    return f"{letters}{row + 1}"


class _Renderer:
    def __init__(self, package: _Package, options: ConvertOptions, extraction: Extraction, styles: _Styles) -> None:
        self._package = package
        self._options = options
        self._extraction = extraction
        self.styles = styles
        self.notes: list[str] = []          # `[^n]: text` definitions, in the order of reference
        self._note_count = 0
        self.comments: list[str] = []       # `> Comment(author): text` lines
        self.omitted_rows = 0               # rows dropped by the table grid cell limit (`TableGrid.omitted_rows`)
        self._repeat_budget = _REPEAT_BUDGET
        self._repeat_cells = _REPEAT_CELLS
        self._sheet_cells = _REPEAT_SHEET_CELLS
        self._column_styles: tuple[list[int], list[str | None]] = ([], [])   # of the sheet being read (`_column_cell_styles`)
        self.first_column = 0   # of the sheet being read: its leading empty columns, dropped from the rows
        self._date_cells: frozenset[etree._Element] | None = frozenset()     # of the sheet being read (`_date_cells_of`)
        self.dates_written = False   # the document has a date format and its content names a date cell (`_DATE_CELL_MARK`)
        self._objects: dict[str, etree._Element | None] = {}   # embedded sub-documents by folder name, parsed once
        self._formulas: dict[str, list[str]] = {}   # … and a formula converted once
        self._charts: dict[str, etree._Element | None] = {}   # … and its chart element found once (None when it has none)
        # Number counters of a list (level → last number given), shared by the lists nested in it. By list style for
        # `text:continue-numbering`, and by `xml:id` for `text:continue-list` (`_list_counters`).
        self._counters: dict[str, dict[int, int]] = {}
        self._list_ids: dict[str, tuple[dict[int, int], str | None]] = {}
        # A presentation numbers the paragraphs of each text as Impress does (`_list_counters`): the counters of each text
        # (text box, shape, table cell), by the element that holds its lists
        self.presentation = False
        self._text_counters: dict[etree._Element, _TextCounters] = {}
        self.frames: list[etree._Element] = []          # frames found in sheet cells (charts, pictures), for after the rows
        self._warned: set[str] = set()  # the messages `_warn_once` gave, so that a repeated one is not looked up in the warnings

    def _warn_once(self, message: str) -> None:
        """`_sheet_layout._warn_once`, looking each message up in the warnings only the first time: for every repeated cell read
        short, a sheet after the warnings of 40,000 hidden sheets went through all of them again
        (Pinned by: test_odf.py::TestHostileInput::test_a_repeated_warning_is_looked_up_once)."""
        if message not in self._warned:
            self._warned.add(message)
            _warn_once(self._extraction.warnings, message)

    # ---- Inline text ---------------------------------------------------------------------------------------------

    def _inline(self, node: etree._Element, look: _Look, href: str | None,
                pieces: list[_Run | _Block], context: _Context, depth: int) -> None:
        """Collect the content of a paragraph (or of an element inside one) as runs and blocks."""
        if node.text:
            pieces.append(_run(_XML_SPACE.sub(" ", node.text), look, href))
        for child in node:
            tag = child.tag
            if tag == _S:
                pieces.append(_run(" " * min(max(decimal_int(child.get(f"{{{_TEXT}}}c"), 1), 1), _MAX_SPACES), look, href))
            elif tag == _TAB:
                pieces.append(_run("\t", look, href))
            elif tag == _LINE_BREAK:
                pieces.append(_run("\n", look, href))
            elif tag == _NOTE:
                reference = self._note(child, context, depth)
                if reference:
                    pieces.append(_Run(reference))
            elif tag == _ANNOTATION:
                self._comment(child)
            elif tag in _SKIPPED_INLINE or not isinstance(tag, str):
                pass
            elif tag == _HIDDEN_TEXT and child.get(_IS_HIDDEN) == "true":
                pass   # a hidden-text field whose condition held when the file was saved shows nothing (`_is_hidden`)
            elif tag == _NUMBER:
                # The label of a numbered heading as it was shown ('1.'). It is a label, so a space follows it: glued on, a
                # heading read '# 1.Intro'. In any other element it is a cached copy of a label the list style gives anyway
                # (Pinned by: test_odf.py::TestTextDocument::test_heading_number_label_is_kept_apart_from_the_text).
                label = _flat_text(child) if node.tag == _H else ""
                if label:
                    pieces.append(_run(f"{label} ", look, href))
            elif depth >= _MAX_DEPTH:
                pieces.append(_run(_XML_SPACE.sub(" ", "".join(child.itertext())), look, href))
            elif tag == _SPAN and self.styles.hides(child.get(_TEXT_STYLE_NAME)):
                pass   # hidden characters (`_is_hidden`); the text after the span is still read below
            elif tag == _SPAN:
                own = self.styles.look(child.get(_TEXT_STYLE_NAME))
                inner = tuple(have if have is not None else outer for have, outer in zip(own, look, strict=True))
                first = len(pieces)
                self._inline(child, inner, href, pieces, context, depth + 1)
                font = self.styles.symbol_font(child.get(_TEXT_STYLE_NAME))
                if font is not None:
                    # A character of a symbol font is its number in the font, in the private use area: read by the table
                    # of that font. Left to the shared table, which holds the meanings of Wingdings, the alpha of Symbol
                    # (what LibreOffice writes for the `w:sym` of Word) was dropped: `angle \u03b1 \u2265 30` came out
                    # `angle 30` (Pinned by: test_odf.py::TestTextDocument::test_a_character_of_a_symbol_font).
                    for piece in pieces[first:]:
                        if isinstance(piece, _Run):
                            piece.text = symbol_font_text(font, piece.text)
            elif tag == _A:
                # Only web and mail addresses are links (`_inline.link_target`); a bookmark or a file keeps its text only.
                self._inline(child, look, link_target(child.get(_HREF)) or href, pieces, context, depth + 1)
            elif tag == _RUBY:
                base, annotation = child.find(_RUBY_BASE), child.find(_RUBY_TEXT)
                text = format_dutmal(_flat_text(base) if base is not None else "", _flat_text(annotation) if annotation is not None else "")
                pieces.append(_run(text, look, href))
            elif tag.startswith(_DRAW_PREFIX):
                # A formula stays in the sentence it is part of; pictures, text boxes, tables and charts stand as blocks.
                pieces.extend(_Run(block, href=href) if isinstance(block, _Formula) else _Block(block)
                              for block in self._shape(child, context, depth + 1))
            else:
                # Fields (dates, cross-references, sequence numbers of captions), bookmarks and the like: their text is what was shown.
                self._inline(child, look, href, pieces, context, depth + 1)
            if child.tail:
                pieces.append(_run(_XML_SPACE.sub(" ", child.tail), look, href))

    def _format(self, runs: list[_Run], context: _Context, emphasis: bool) -> str:
        """Runs → Markdown text. The runs only announce where a link, bold or italic starts and ends (the temporary marks of
        `_inline`); merging runs, placing white space, whole-block and part-of-word emphasis, link text and escaping are the
        shared rules of `_inline.resolve_inline` (docs/decisions/inline-formatting.md), in the order docx.py applies them, so that
        an ODT and the DOCX it was saved from read the same
        (Pinned by: test_odf.py::TestInlineFormatting::test_paragraph_that_is_bold_as_a_whole_is_left_unmarked).
        Runs that follow each other with the same address are one link. With both options off, and in plain contexts (slide
        titles, sheet cells, speaker notes), no marks are written at all."""
        links = self._options.keep_links and not context.plain
        marks = self._options.keep_emphasis and not context.plain
        highlights = self._options.keep_highlights and not context.plain
        parts = []
        for target, linked in groupby(runs, key=lambda run: run.href if links else None):
            text = "".join(mark_highlight(_marked(run, marks), run.highlight if highlights else None) for run in linked)
            parts.append(f"{LINK_OPEN}{text}{link_close(target)}" if target else text)
        text = "".join(parts)
        if not (links or marks or highlights):
            return resolve_scripts(resolve_strikes(text))
        return resolve_inline(resolve_scripts(resolve_strikes(merge_emphasis_marks(text))), emphasis=emphasis)

    def _paragraph(self, node: etree._Element, context: _Context, depth: int, *, emphasis: bool = True) -> list[str]:
        """A paragraph as blocks: its text, then the pictures, text boxes, tables and charts anchored in it as blocks of their
        own, in the order they are anchored. Written in place, a picture anchored as a character inside a sentence cut the
        sentence into two paragraphs around it, where the DOCX of the same document reads the sentence whole and the picture
        after it (Pinned by: test_odf.py::TestTextDocument::test_picture_inside_a_sentence_goes_after_its_paragraph).
        Only in a caption — a paragraph numbered by a sequence field (`text:sequence`, what Insert Caption writes) — do the
        blocks anchored before its text stay in front of it: LibreOffice's captioned figure is a paragraph holding the
        picture, then 'Figure 1: …', and with every block after the text the caption came before its picture
        (Pinned by: test_odf.py::TestTextDocument::test_caption_written_after_its_picture_stays_after_it). In any other
        paragraph they go after it too, as in DOCX: kept in front of a list item's text, they took its label
        (Pinned by: test_odf.py::TestTextDocument::test_list_item_that_starts_with_a_picture_keeps_its_label)."""
        pieces: list[_Run | _Block] = []
        self._inline(node, _PLAIN_LOOK, None, pieces, context, depth)
        lead = 0
        if _is_caption(node):
            lead = next((index for index, piece in enumerate(pieces) if isinstance(piece, _Run) and piece.text.strip()),
                        len(pieces))
        runs = [piece for piece in pieces if isinstance(piece, _Run)]
        text = "\n".join(line.strip() for line in self._format(runs, context, emphasis).split("\n")).strip("\n")
        blocks = [piece.text for piece in pieces[:lead] if isinstance(piece, _Block) and piece.text]
        if text:
            blocks.append(text)
        blocks.extend(piece.text for piece in pieces[lead:] if isinstance(piece, _Block) and piece.text)
        return blocks

    def code_text(self, node: etree._Element) -> tuple[str, bool, str] | None:
        """(style, whether its name says code, text with its spaces) of a paragraph set in a style for code (`_code_styles`) that
        holds nothing but text, None for any other."""
        style = self.styles.code(node.get(_TEXT_STYLE_NAME)) if node.tag == _P else None
        if style is None or self.styles.heading_level(node.get(_TEXT_STYLE_NAME)):
            return None
        parts: list[str] = []
        if not self._plain_text(node, parts, 0):
            return None
        # White space of the file is one space across the elements, and none at the ends; that of the elements is `\xa0` until here
        return *style, re.sub(" {2,}", " ", "".join(parts)).strip(" ").replace("\xa0", " ")

    def _plain_text(self, node: etree._Element, parts: list[str], depth: int) -> bool:
        """Collect the text of a paragraph or a span as it is typed; False when it holds anything else than text, spaces, tabs and
        line breaks (a picture, a note, a field), or a struck, raised or hidden span, or more elements than a line of code has."""
        parts.append(_XML_SPACE.sub(" ", node.text or ""))
        for child in node:
            if len(parts) > _PIECES_MAX:
                return False
            tag = child.tag
            if tag == _S:
                parts.append("\xa0" * min(max(decimal_int(child.get(f"{{{_TEXT}}}c"), 1), 1), _INDENT_MAX))
            elif tag == _TAB:
                parts.append("\t")
            elif tag == _LINE_BREAK:
                parts.append("\n")
            elif tag in (_SPAN, _A) and depth < _MAX_DEPTH:
                name = child.get(_TEXT_STYLE_NAME) if tag == _SPAN else None
                look = self.styles.look(name)
                if look[2] or look[3] or self.styles.hides(name) or self.styles.symbol_font(name) or not self._plain_text(child, parts, depth + 1):
                    return False
            elif tag not in _WRITES_NOTHING:
                return False
            parts.append(_XML_SPACE.sub(" ", child.tail or ""))
        return True

    def _note(self, node: etree._Element, context: _Context, depth: int) -> str:
        """A footnote or endnote: `[^n]` in the text and `[^n]: text` at the end of the document. Numbered in the order of
        reference, footnotes and endnotes together (the same as DOCX). With `include_footnotes` off the mark is left out as well —
        a mark without its text is noise."""
        body = node.find(_NOTE_BODY)
        if not self._options.include_footnotes or context.in_note or body is None or depth >= _MAX_DEPTH:
            return ""
        inside = replace(context, in_cell=True, in_note=True, quote=False, grid=None)
        text = " ".join(" ".join(self._blocks(body, inside, depth + 1)).split())
        if not text:
            return ""
        self._note_count += 1
        self.notes.append(f"[^{self._note_count}]: {text}")
        return f"[^{self._note_count}]"

    def _comment(self, node: etree._Element, cell: str = "") -> None:
        """A comment (`office:annotation`) → a comment line at the end of the document, sheet or slide, as the other formats do."""
        author = node.find(f"{{{_DC}}}creator")
        text = " ".join(_words(child) for child in node if child.tag in (_P, _LIST))
        if text.strip():
            self.comments.append(comment_line(author.text or "" if author is not None else "", text, cell=cell))

    # ---- Blocks --------------------------------------------------------------------------------------------------

    def _blocks(self, parent: etree._Element, context: _Context, depth: int) -> list[str]:
        if depth >= _MAX_DEPTH:
            text = _flat_text(parent)
            return [text] if text else []
        blocks: list[str] = []
        for child in parent:
            blocks.extend(self.block(child, context, depth))
        return blocks

    def block(self, node: etree._Element, context: _Context, depth: int = 0) -> list[str]:
        tag = node.tag
        if (tag == _P or tag == _H) and _is_hidden(node):
            return []
        if context.box:
            # Only the blocks of the cell itself: what is inside a list, a section or a frame of it is read as in any cell
            inner = replace(context, box=False)
            level = (self.styles.heading_level(node.get(_TEXT_STYLE_NAME)) if tag == _P
                     else min(max(decimal_int(node.get(_OUTLINE_LEVEL), 1), 1), 6) if tag == _H else 0)
            if not level:
                return self.block(node, inner, depth)
            blocks = self._paragraph(node, inner, depth, emphasis=False)
            for index, block in enumerate(blocks):
                if not is_placeholder_only(block):
                    blocks[index] = CellHeading.of(block, level, " ".join(block.split()))
                    break
            return blocks
        if tag == _P:
            # A paragraph in the 'Title' or a 'Heading n' style is a heading even when it is not a `text:h` (LibreOffice writes the
            # title, and headings whose outline level was removed, as `text:p`).
            level = 0 if context.in_cell or context.in_note or context.plain else self.styles.heading_level(node.get(_TEXT_STYLE_NAME))
            return self._heading(node, context, depth, level) if level else self._paragraph(node, context, depth)
        if tag == _H:
            return self._heading(node, context, depth, min(max(decimal_int(node.get(_OUTLINE_LEVEL), 1), 1), 6))
        if tag == _LIST:
            return self._list(node, context, depth, node.get(_TEXT_STYLE_NAME), 0)
        if tag == _TABLE_ELEMENT:
            return self._table(node, context, depth)
        if tag == _NUMBERED_PARAGRAPH:
            return self._numbered_paragraph(node, context, depth)
        if tag in _BLOCK_WRAPPERS:
            return [] if _is_hidden_section(node) else self._blocks(node, context, depth + 1)
        if isinstance(tag, str) and tag.startswith(_DRAW_PREFIX):
            return self._shape(node, context, depth)
        return []

    def _heading(self, node: etree._Element, context: _Context, depth: int, level: int) -> list[str]:
        """`text:h` → `#` by outline level (1-6). No emphasis inside a heading (links are kept). Inside a table cell, a note or a
        slide title it is not a heading — a `#` there is not one — but a paragraph, emphasized like any other (as in DOCX). The
        'Title' paragraph style is a level-1 heading as in DOCX."""
        if context.in_cell or context.in_note or context.plain:
            return self._paragraph(node, context, depth)
        blocks = self._paragraph(node, context, depth, emphasis=False)
        for index, block in enumerate(blocks):
            if not is_placeholder_only(block):
                blocks[index] = f"{'#' * level} {' '.join(block.split())}"
                break
        return blocks

    def _list(self, node: etree._Element, context: _Context, depth: int, style: str | None, level: int,
              counters: dict[int, int] | None = None) -> list[str]:
        """`text:list` → `- ` / `1. ` items, two spaces of indentation per level. A nested list takes the style of the outermost
        list unless it names its own. Whether a level is bulleted, numbered or shows no label comes from the list style.

        The counters belong to the outermost list and are shared by the lists nested in it, whatever style those name: an item
        restarts the numbers of the levels below it. Kept per style, a nested list with a style of its own counted on under
        the next item and in the next list ('2. B' followed by 'c) b1'
        Pinned by: test_odf.py::TestTextDocument::test_nested_list_with_its_own_style_restarts_under_each_item)."""
        if counters is None:
            counters, style = self._list_counters(node, style)
        blocks: list[str] = []
        for item in node:
            if item.tag != _LIST_ITEM and item.tag != _LIST_HEADER:
                continue
            headed = item.tag == _LIST_HEADER   # a list header is a paragraph of the list without a label
            start = decimal_int(item.get(f"{{{_TEXT}}}start-value"), None)
            pending: str | None = None   # the label an empty first paragraph took, for the item's next paragraph with text
            for child in item:
                if child.tag == _LIST:
                    if level + 1 < _MAX_DEPTH and depth + 1 < _MAX_DEPTH:
                        blocks.extend(self._list(child, context, depth + 1, child.get(_TEXT_STYLE_NAME) or style, level + 1,
                                                 counters))
                    else:
                        blocks.append(_flat_text(child))
                    continue
                rendered = self.block(child, context, depth + 1)
                if not rendered and not headed and child.tag in (_P, _H) and _takes_a_number_when_empty(child):
                    # LibreOffice draws the label of an item whose paragraph is empty, as Word does (DOCX counts it too): the
                    # number is taken here and the empty paragraph is not written. Not counted, '3. 셋' after an empty item
                    # came out as '2.' (Pinned by: test_odf.py::TestTextDocument::test_empty_list_item_still_takes_its_number).
                    pending = self._item_head(style, level, counters, start, context)
                    headed = True
                elif rendered and pending is not None and child.tag == _P:
                    rendered[0] = pending + rendered[0]
                    pending = None
                elif rendered and not headed and child.tag in (_P, _H):
                    as_heading = not (context.in_cell or context.in_note or context.plain)
                    # A heading that carries its label (`text:number`, not empty) shows that label in its text already
                    # (`_inline`): the item is counted and no second label is written, also where the heading is a plain
                    # paragraph (a cell, a note) — that gave '1. 1. H'
                    # (Pinned by: test_odf.py::TestTextDocument::test_heading_number_label_is_kept_apart_from_the_text).
                    carries = child.tag == _H and any(_flat_text(number) for number in child.iterchildren(_NUMBER))
                    if child.tag == _H and as_heading and rendered[0].startswith("#"):
                        # A numbered heading in a list counts as an item and shows its number after the `#` ('# 2. 결론'); a
                        # label written before the `#` would undo the heading
                        # (Pinned by: test_odf.py::TestTextDocument::test_heading_in_a_numbered_list_counts_as_an_item).
                        label = self._item_head(style, level, counters, start, context, heading=True)
                        if label and not carries:
                            hashes, _, text = rendered[0].partition(" ")
                            rendered[0] = f"{hashes} {label} {text}"
                    elif carries:
                        self._item_head(style, level, counters, start, context)
                    else:
                        rendered[0] = self._item_head(style, level, counters, start, context) + rendered[0]
                    headed = True
                blocks.extend(rendered)
        return [block for block in blocks if block]

    def _numbered_paragraph(self, node: etree._Element, context: _Context, depth: int) -> list[str]:
        """`text:numbered-paragraph`: a paragraph with a list label but no `text:list` around it, at `text:level` of its list
        style. It counts like an item of the list its `text:list-id` names (else it continues the last list of its style), and its
        label is the `text:number` it carries when that is not empty — read as a plain wrapper, the label was lost
        (Pinned by: test_odf.py::TestTextDocument::test_numbered_paragraph_keeps_its_label). On an Arabic level of the style the
        label gives the value (its last number: '1.2.' is item 2, 'Step 3:' item 3) and is written '2.', as every Arabic list
        level is whatever prefix and suffix its style has; on a bullet level the paragraph keeps `- `.

        Without a list style the document defines (no `text:style-name`, or a name that is not a list style) there is no list:
        the label the paragraph carries is the head of its text ('Art. 1 first') and a paragraph without one is a paragraph.
        Treated like a list of an unknown style, the label was dropped and a bullet nobody wrote took its place
        (Pinned by: test_odf.py::TestTextDocument::test_numbered_paragraph_without_a_list_style_keeps_the_label_it_carries)."""
        if depth + 1 >= _MAX_DEPTH:  # Pinned by: test_odf.py::TestTextDocument::test_numbered_paragraphs_nested_past_the_depth_limit
            return self._blocks(node, context, depth + 1)
        style = node.get(_TEXT_STYLE_NAME)
        # `text:level` is 1 to 10 (Pinned by: test_odf.py::TestTextDocument::test_numbered_paragraph_level_is_kept_within_the_ten_levels)
        level = min(max(decimal_int(node.get(f"{{{_TEXT}}}level"), 1), 1), 10) - 1
        continued = self._list_ids.get(node.get(f"{{{_TEXT}}}list-id") or "")
        if continued is not None:
            counters, style = continued[0], style or continued[1]
        else:
            counters = self._counters.setdefault(style or "", {})
            if node.get(f"{{{_TEXT}}}list-id"):
                self._list_ids[node.get(f"{{{_TEXT}}}list-id")] = (counters, style)
        number = node.find(_NUMBER)
        cached = " ".join(_flat_text(number).split()) if number is not None else ""
        listed = self.styles.has_list(style)
        start = decimal_int(node.get(f"{{{_TEXT}}}start-value"), None)
        spec = self.styles.list_level(style, level)
        digits = _DIGITS.findall(cached) if listed and spec.shape == "DIGIT" else []
        if digits:
            # Arabic numbers are written '1.' like list items; the label gives the value.
            start, cached = start if start is not None else decimal_int(digits[-1], None), ""
        blocks: list[str] = []
        labelled = False
        for child in node:
            if child.tag == _NUMBER:
                continue
            rendered = self.block(child, context, depth + 1)
            if rendered and not labelled and child.tag in (_P, _H):
                labelled = True
                heading = child.tag == _H and rendered[0].startswith("#")
                head = self._item_head(style, level, counters, start, context, heading=heading) if listed else ""
                if child.tag == _H and any(_flat_text(inner) for inner in child.iterchildren(_NUMBER)):
                    head = ""   # the heading shows the label it carries (`_inline`)
                elif not listed:
                    head = f"{_label_text(cached)} " if cached else ""
                elif cached and head and spec.kind == "number" and not context.quote:
                    head = f"{_label_text(cached)} " if heading else paragraph_head(
                        _label_text(cached), self.styles.shown_depth(style, level), in_cell=context.in_cell, heading=False)
                if heading and head:
                    hashes, _, text = rendered[0].partition(" ")
                    rendered[0] = f"{hashes} {head.strip()} {text}"
                else:
                    rendered[0] = head + rendered[0]
            blocks.extend(rendered)
        if not labelled and listed and any(child.tag in (_P, _H) and _takes_a_number_when_empty(child) for child in node):
            self._item_head(style, level, counters, start, context)   # an empty numbered paragraph is counted, as a list item is
        return [block for block in blocks if block]

    def _list_counters(self, node: etree._Element, style: str | None) -> tuple[dict[int, int], str | None]:
        """The counters of an outermost list, and its style. A list starts again unless the file says it continues:
        `text:continue-list` names the list it continues by its `xml:id` (and lends it its style when it names none), and
        `text:continue-numbering` continues the last list of the same style. A `text:continue-list` naming no list read earlier
        continues the last list of the same style, as before (Pinned by:
        test_odf.py::TestTextDocument::test_continue_list_continues_the_list_it_names).

        A presentation numbers the paragraphs of each text (text box, shape, table cell) as Impress draws them, whatever
        `text:list` they are in: Impress counts the paragraphs of a text box, as PowerPoint does, and writes a new `text:list`
        wherever the level changes, so `1. a) b) 2. 3.` was read as `1. a) b) 1. 2.`. A paragraph counts on from the one
        before it at its level when both show the same kind of number with the same prefix and suffix and the one before
        does not start lower; otherwise it takes the start of its own level. A paragraph outside any list and a deeper one are
        passed over, a shallower one or one at its level with a bullet, no label or another number restarts it, and only
        `text:continue-numbering="false"` restarts a list on its own: another text never continues it. Each rule is what
        LibreOffice Impress 26.2 draws for the same file (`_item_head`. Pinned by:
        test_odf.py::TestPresentation::test_lists_of_a_text_are_numbered_as_impress_draws_them)."""
        if self.presentation:
            counters = self._text_counters.setdefault(node.getparent(), _TextCounters())
            if node.get(f"{{{_TEXT}}}continue-numbering") == "false":
                counters.restart(_first_level(node))
            return counters, style
        continued = self._list_ids.get(node.get(f"{{{_TEXT}}}continue-list") or "")
        if continued is not None:
            counters, style = continued[0], style or continued[1]
        elif node.get(f"{{{_TEXT}}}continue-numbering") == "true" or node.get(f"{{{_TEXT}}}continue-list") is not None:
            counters = self._counters.setdefault(style or "", {})
        else:
            counters = {}
        self._counters[style or ""] = counters
        list_id = node.get(_XML_ID)
        if list_id:
            self._list_ids[list_id] = (counters, style)
        return counters, style

    def _item_head(self, style: str | None, level: int, counters: dict[int, int], start: int | None, context: _Context, *,
                   heading: bool = False) -> str:
        """The label of a list item. Every item restarts the numbers of the levels below it. With `heading`, the bare number
        of a numbered level (empty for bullets): the label of a heading."""
        for deeper in [key for key in counters if key > level]:
            del counters[deeper]
        spec = self.styles.list_level(style, level)
        shown = self.styles.shown_depth(style, level)
        if context.quote and not heading:
            return cell_level_mark(shown)
        text = counters if isinstance(counters, _TextCounters) else None   # a text of a presentation (`_list_counters`)
        shown_before = text.shown.pop(level, None) if text is not None else None
        if text is not None and spec.kind != "number":
            text.pop(level, None)   # a bullet or a level without a label ends the numbers at its level
        if spec.kind == "none" or (heading and spec.kind == "bullet"):
            return ""
        if spec.kind == "bullet":
            return paragraph_head("-", shown, in_cell=context.in_cell, heading=False)
        if start is not None:
            value = min(start, _FAR)
        elif text is not None:
            counts_on = (level in text and shown_before is not None and shown_before.start >= spec.start
                         and (shown_before.shape, shown_before.prefix, shown_before.suffix) == (spec.shape, spec.prefix, spec.suffix))
            value = text[level] + 1 if counts_on else spec.start
        else:
            value = counters.get(level, spec.start - 1) + 1
        counters[level] = value
        if text is not None:
            text.shown[level] = spec
        if heading and spec.display > 1:
            return self._numbers_of_levels(style, level, spec, counters)
        # Arabic numbers are always written '1.' so that Markdown reads an ordered list; other shapes keep the file's prefix and suffix.
        number = f"{value}." if spec.shape == "DIGIT" else _label_text(f"{spec.prefix}{format_number(value, spec.shape)}{spec.suffix}")
        return number if heading else paragraph_head(number, shown, in_cell=context.in_cell, heading=False)

    def _numbers_of_levels(self, style: str | None, level: int, spec: _ListLevel, counters: dict[int, int]) -> str:
        """The label of a heading whose level shows the numbers of the levels above it (`text:display-levels`, what
        LibreOffice writes for the 1 / 1.1 / 1.1.1 of Word's headings): those numbers and its own, a full stop between
        them, each in the shape of its level; a level above that is no number is left out, one not counted yet is
        counted from the number it starts at. The heading of section 2.1.1 was labelled '1.', its own number alone, where the DOCX of
        the same document reads '2.1.1' (Pinned by: test_odf.py::TestTextDocument::
        test_a_numbered_heading_shows_the_numbers_of_the_levels_above_it)."""
        numbers = []
        for shown in range(level - spec.display + 1, level + 1):
            above = self.styles.list_level(style, shown)
            if above.kind == "number":
                # A level passed over (a heading 3 right under a heading 1) is counted from where it starts, and stays
                # counted, as LibreOffice numbers it: `2.1.1` and then `2.2`, not `2.1` again.
                numbers.append(format_number(counters.setdefault(shown, above.start), above.shape))
        return _label_text(f"{spec.prefix}{'.'.join(numbers)}{spec.suffix}")

    # ---- Tables --------------------------------------------------------------------------------------------------

    def _copies(self, repeat: int, length: int, cells: int = 0) -> int:
        """How many times a repeated row or cell with `length` characters of text is written (`_MAX_REPEAT`, `_REPEAT_BUDGET`).
        Repeats of empty rows and cells are never written out — they only move the position. `cells` is the number of grid cells
        one copy adds (tables of text documents and slides; `_REPEAT_CELLS`)."""
        if repeat <= 1 or length <= 0:
            return 1
        copies = min(repeat, _MAX_REPEAT, 1 + self._repeat_budget // length)
        if cells:
            copies = min(copies, 1 + self._repeat_cells // cells)
            self._repeat_cells -= (copies - 1) * cells
        self._repeat_budget -= (copies - 1) * length
        return copies

    def _table(self, table: etree._Element, context: _Context, depth: int) -> list[str]:
        """A table of a text document or a slide → `TableGrid`. `table:number-columns-spanned` / `number-rows-spanned` are passed
        on as spans (the grid repeats a vertically merged value and decides between Markdown and HTML); a
        `table:covered-table-cell` only takes up its position.

        A table of the body with one cell in every row is a layout box, written as paragraphs: the blocks of its cells are
        kept, so that a heading among them is written as a heading (`TableGrid.unfolded`). In the text of a cell it was a line
        among lines, and a title the author had marked as one came out as text, as in DOCX (Pinned by:
        test_headings_in_boxes.py::TestHeadingsInBoxes)."""
        grid = TableGrid()
        # A top-level table checks the character limit cell by cell and stops reading rows once it is exceeded.
        budget = None if context.grid is not None or context.in_cell or context.in_note else TableBudget(self._extraction, self._options)
        box = budget is not None and not context.plain and _is_one_column(table)
        box_cells: list[list[str]] = []
        inside = replace(context, in_cell=True, grid=grid, box=box)
        row_at = 0
        stopped = cut = False
        for row in _rows(table):
            cells: list[tuple[int, str | None, int, int]] = []
            column = 0
            for cell in row:
                repeat = _repeat(cell, _COLS_REPEATED)
                if cell.tag == _COVERED:
                    cells.append((min(column + repeat, _MAX_COLUMNS) - 1, None, 1, 1))
                elif cell.tag == _CELL:
                    cell_blocks = self._blocks(cell, inside, depth + 1) if len(cell) else []
                    if box:
                        box_cells.append(cell_blocks)
                    text = "\n".join(cell_blocks)
                    copies = self._copies(repeat, len(text), 1) if text else 1
                    cut = cut or (bool(text) and copies < repeat)
                    spans = decimal_int(cell.get(_ROWS_SPANNED), 1), decimal_int(cell.get(_COLS_SPANNED), 1)
                    cells.extend((column + copy, text if copy == 0 else merged_copy(text), *spans) for copy in range(copies))
                else:
                    continue
                column = min(column + repeat, _FAR)
            repeat = _repeat(row, _ROWS_REPEATED)
            copies = self._copies(repeat, sum(len(text) for _, text, _, _ in cells if text), len(cells))
            cut = cut or copies < repeat and any(text for _, text, _, _ in cells)
            for copy in range(copies):
                grid.reach(row_at, 0)   # a row whose cells are all covered by spans from above is still a row of the table
                for column, text, row_span, col_span in cells:
                    if text is None:
                        grid.reach(row_at, column)
                        continue
                    if copy:
                        text = merged_copy(text)
                    # A cell on a position an earlier span already covers (a file without its covered cells) moves to the next
                    # free position instead of losing its text.
                    placed = grid.place_or_next(row_at, column, text, row_span=row_span, col_span=col_span)
                    if budget is not None and budget.add(row_at, column, text, row_span=placed[0], col_span=placed[1]):
                        stopped = True
                        break
                row_at += 1
                if stopped:
                    break
            if stopped:
                break
        if cut:
            self._warn_once(f"A table row or cell repeated more than {_MAX_REPEAT:,} times (or beyond the repeat budget) was cut short.")

        # A table inside a note is one line; a table inside a table is drawn in place by the outer table (`TableGrid.embed`).
        if context.in_note:
            return [note_table(grid.rows(), self._options.max_chars)]
        if context.grid is not None:
            return [context.grid.embed(grid)]
        if context.in_cell:
            return [grid.flatten(self._options.max_chars)]
        rendered = grid.render(room=budget.room if budget is not None else None)
        self.omitted_rows += grid.omitted_rows()
        return grid.unfolded(rendered, box_cells) if box else [rendered]

    # ---- Frames, pictures, embedded objects ----------------------------------------------------------------------

    def _shape(self, node: etree._Element, context: _Context, depth: int, *, chart_values: bool = True) -> list[str]:
        """A drawing element: a frame (text box, picture, table, embedded object), a group, or a shape with text in it."""
        if depth >= _MAX_DEPTH:
            text = _flat_text(node)
            return [text] if text else []
        tag = node.tag
        if tag == _FRAME:
            return self._frame(node, context, depth, chart_values=chart_values)
        if tag == _GROUP or tag == _DRAW_LINK:
            return [block for child in node if isinstance(child.tag, str) and child.tag.startswith(_DRAW_PREFIX)
                    for block in self._shape(child, context, depth + 1, chart_values=chart_values)]
        return self._blocks(node, context, depth + 1)

    def _frame(self, frame: etree._Element, context: _Context, depth: int, *, chart_values: bool = True) -> list[str]:
        """The children of a `draw:frame` are alternative forms of one object (a table and its preview picture, a chart and its
        replacement picture), so the first one that gives content is used and the rest are left out. An empty placeholder of a
        slide layout ("Click to add text") is nothing."""
        if frame.get(_PLACEHOLDER) == "true":
            return []
        for child in frame:
            tag = child.tag
            if tag == _TEXT_BOX:
                blocks = self._blocks(child, context, depth + 1)
            elif tag == _TABLE_ELEMENT:
                blocks = self._table(child, context, depth + 1)
            elif tag == _OBJECT:
                blocks = self._object(child, context, chart_values)
            elif tag == _IMAGE:
                blocks = self._picture(child, frame)
            else:
                continue
            blocks = [block for block in blocks if block.strip()]
            if blocks:
                return blocks
        return []

    def _picture(self, image: etree._Element, frame: etree._Element) -> list[str]:
        if not self._options.extract_images:
            return []
        data = self._package.picture(image.get(_HREF))
        if data is None:
            embedded = image.find(f"{{{_OFFICE}}}binary-data")
            if embedded is not None and embedded.text:
                try:
                    data = b64decode(embedded.text)
                except (binascii.Error, ValueError):
                    data = None
        if not data:
            return []
        alt = next((child.text for name in ("title", "desc") for child in frame.iterchildren(f"{{{_SVG}}}{name}") if child.text), None)
        return [self._extraction.add_image(data, alt=alt)]

    def _object(self, node: etree._Element, context: _Context, chart_values: bool) -> list[str]:
        """An embedded object is a sub-document in a folder of the package. A chart gives `[Chart] title` and its value table; a
        formula gives the text LibreOffice Math keeps beside the MathML. Anything else (and a broken sub-document) gives nothing,
        and the frame falls back to its replacement picture."""
        name = self._package.linked(node.get(_HREF))
        root = None
        if name:
            # A sub-document is read and parsed once however many frames point at it, and its values are written at the first
            # of them only: 100 frames on one chart of 20,000 rows (a 10 KB file) took 17 s and 650 MB
            # (Pinned by: test_odf.py::TestHostileInput::test_object_referenced_many_times_is_parsed_once_and_written_once).
            if name in self._objects:
                chart_values = False
            else:
                self._objects[name] = self._package.xml(f"{name}/content.xml")
            root = self._objects[name]
        linked = name if root is not None else None   # the sub-document itself is used, not an object written in place
        if root is None:
            root = next((child for child in node if isinstance(child.tag, str)), None)   # an object written in place
            if root is None:
                return []
        if root.tag == f"{{{_MATH}}}math":
            if not name:
                return self._formula(root)
            if name not in self._formulas:
                self._formulas[name] = self._formula(root)
            return list(self._formulas[name])
        # Whether the sub-document holds a chart is found once: one that is neither a chart nor a formula was searched again for
        # every frame — 2 million elements and 3,000 frames took 15 s (Pinned by: test_audit_office.py::
        # TestOdfObjectThatIsNotAChart::test_many_frames_on_a_large_object_do_not_search_it_again).
        if linked in self._charts:
            chart = self._charts[linked]
        else:
            chart = next(root.iter(f"{{{_CHART}}}chart"), None)
            if linked:
                self._charts[linked] = chart
        return self._chart(chart, context, chart_values) if chart is not None else []

    def _formula(self, math: etree._Element) -> list[str]:
        """A LibreOffice Math object → `$LaTeX$` from its presentation MathML, the notation the other formats use for equations.
        When the MathML gives nothing, the StarMath text kept beside it ('a over b') is written as it is — not LaTeX, but the
        formula is not lost (Pinned by: test_odf.py::TestObjects::test_formula_becomes_latex,
        test_formula_without_readable_mathml_keeps_its_starmath_text)."""
        latex = " ".join(_mathml_latex(math, 0).split())
        if not latex:
            annotation = next(math.iter(f"{{{_MATH}}}annotation"), None)
            latex = " ".join((annotation.text or "").split()) if annotation is not None else ""
        return [_Formula(f"${latex}$")] if latex else []

    def _chart(self, chart: etree._Element, context: _Context, values: bool) -> list[str]:
        """`[Chart] title` and the chart's own copy of its values (`table:table` in the chart sub-document), as the PPTX extractor
        writes a chart. In a sheet only the title is written: the values are the cells of that sheet."""
        titles = [_flat_text(node) for name in ("title", "subtitle") for node in chart.iterchildren(f"{{{_CHART}}}{name}")]
        head = "[Chart] " + " — ".join(title for title in titles if title)
        table = chart.find(_TABLE_ELEMENT)
        # A point without a value is written as the number `NaN` (LibreOffice): an empty cell, as in the chart of the PPTX of
        # the same deck, and not the word (Pinned by: test_odf.py::TestObjects::test_a_point_without_a_value_is_an_empty_cell).
        # Microsoft Office writes the values without their text, so such a cell is its stored value, as in a sheet: the table
        # had its labels and no number (Pinned by: test_odf.py::TestObjects::test_chart_values_without_text_are_the_stored_values).
        found = (["" if cell.get(_OFFICE_VALUE) == "NaN" and cell.get(_VALUE_TYPE) == "float"
                  else " ".join(_flat_text(child) for child in cell if child.tag == _P) or _stored_value(cell)
                  for cell in row if cell.tag == _CELL]
                 for row in _rows(table)) if values and table is not None else iter(())
        found = (row for row in found if any(row))
        header = next(found, None)
        if header is None:
            return [head.strip()]
        # The value rows below the header row stop once their text passes the characters the output can still take
        # (`_charts._value_rows`, as for DOCX, PPTX, XLSX and HWPX charts). Every flow is charged with the characters counted so
        # far, and those are all written before it: headers and footers are read before the body (a footer is counted after it),
        # notes and speaker notes are written after the text they are read in, so the cut text is the front of the full conversion
        # (Pinned by: test_office_table_char_limit.py::TestChartValuesPastTheLimit::test_odf_chart_stops_at_the_limit,
        # test_odf_cut_chart_is_the_front_of_the_full_conversion).
        room = chars_left(self._extraction, self._options)
        rows = [header, *_value_rows(found, room)]
        if not rows[0][0] and len(rows) > 1:
            rows[0][0] = "Category"
        if context.in_note:
            return [head.strip(), note_table(rows)]
        return [head.strip(), (embedded_table(context.grid) if context.grid is not None else render_table)(rows)]

    # ---- Text document -------------------------------------------------------------------------------------------

    def headers_and_footers(self, styles_root: etree._Element | None, master_styles: _Styles) -> tuple[list[str], list[str]]:
        """Header and footer text of the master pages (styles.xml), each distinct text once. Page-number fields are left out."""
        found: tuple[dict[str, None], dict[str, None]] = ({}, {})
        masters = styles_root.find(f"{{{_OFFICE}}}master-styles") if styles_root is not None else None
        body_styles, self.styles = self.styles, master_styles
        try:
            for master in masters if masters is not None else ():
                for part in master:
                    if part.tag in _HEADERS + _FOOTERS and part.get(f"{{{_STYLE}}}display") != "false":
                        text = join_blocks(self._blocks(part, _BODY, 1))
                        if text:
                            found[part.tag in _FOOTERS][text] = None
        finally:
            self.styles = body_styles
        return list(found[0]), list(found[1])

    # ---- Spreadsheet ---------------------------------------------------------------------------------------------

    def sheet_rows(self, table: etree._Element, name: str,
                   across: dict[int, list[tuple[int, int, str]]], hidden: list[int]) -> Iterator[tuple[str, ...]]:
        """Rows of a sheet as the spreadsheet helpers take them (`_collect_rows`): one tuple of displayed cell text per row, `()`
        for a gap of empty rows. Works like `xml_spreadsheet._xml_sheet_rows`: a vertical merge is repeated in the rows below that have
        content, and a horizontal merge in a row that has text to its left is reported in `across` (index of the yielded row →
        (first column, end column, value)) to be filled after the tables are split. The yielded rows that are hidden are
        reported in `hidden`.

        Repeats cost nothing unless they hold text: `number-columns-repeated` on empty cells and `number-rows-repeated` on empty
        rows only move the position (every LibreOffice sheet ends with a million-row repeat), a cell with text is repeated up to the
        column limit, and a row with text is written out within `_MAX_REPEAT` and `_REPEAT_BUDGET` with a warning when cut
        (Pinned by: test_odf.py::TestSpreadsheet::test_trailing_repeats_of_empty_rows_and_cells_cost_nothing,
        TestHostileInput::test_repeated_rows_with_text_are_cut_short_with_a_warning).
        """
        limit = min(self._options.max_sheet_cols, _MAX_COLUMNS)
        self._column_styles = _column_cell_styles(table)
        self._date_cells = _date_cells_of(table) if self.dates_written else frozenset()
        dated = self._date_cells is None or bool(self._date_cells)
        sheet_cell = self._sheet_cell_of_a_dated_sheet if dated else self._sheet_cell
        offset = self.first_column = _first_used_column(table)   # leading empty columns: dropped from the rows and not counted against the limit
        merged_down: dict[int, tuple[str, int, int]] = {}   # column → (value, last sheet row, last column spanned horizontally)
        row_number = yielded = 0
        gap = cut = False
        for row in _rows(table):
            repeat = _repeat(row, _ROWS_REPEATED)
            values: dict[int, str] = {}
            spans: list[tuple[int, int, str]] = []
            merged_left: int | None = None   # leftmost column merged down into this row, found once at its first text cell
            column = -offset
            for cell in row:
                tag = cell.tag
                if tag != _CELL and tag != _COVERED:
                    continue
                columns = _repeat(cell, _COLS_REPEATED)
                text = sheet_cell(cell, row_number, column + offset) if tag == _CELL and (len(cell) or cell.attrib) else ""
                if column < 0:
                    text = ""   # left of the first used column there is no value; the call above only notes comments and drawings
                if text and column < limit:
                    wanted = min(columns, limit - column)
                    copies = self._copies(wanted, len(text))
                    if copies < wanted:
                        self._warn_once(f"Sheet '{name_in_warning(name)}': a repeated cell was read fewer times than written.")
                    for copy in range(copies):
                        values[column + copy] = text
                    if copies == 1:
                        # Both tests are constant time per cell: a set difference or a pass over the merges for every cell made
                        # a wide row quadratic (Pinned by: test_odf.py::TestHostileInput::test_wide_sheet_row_converts_in_linear_time).
                        if merged_left is None:
                            merged_left = min((left for left, (_, last_row, _) in merged_down.items() if last_row >= row_number),
                                              default=_FAR)
                        labelled = len(values) > 1 or merged_left < column
                        last = min(column + max(decimal_int(cell.get(_COLS_SPANNED), 1), 1), limit) - 1 if labelled else column
                        if last > column:
                            spans.append((column + 1, last + 1, text))
                        row_span = decimal_int(cell.get(_ROWS_SPANNED), 1)
                        if row_span > 1:
                            merged_down[column] = (text, row_number + min(row_span, _FAR) - 1, last)
                    if column + columns > limit:
                        values.setdefault(limit, text)   # text beyond the column limit: only raises the 'columns excluded' warning
                elif text:
                    values.setdefault(limit, text)
                column = min(column + columns, _FAR)

            if not values:
                gap = yielded > 0
                row_number = min(row_number + repeat, _FAR)
                continue
            # The copies of a row are bounded by the cells they add as well as by their text (`_REPEAT_SHEET_CELLS`).
            # The width of a copy includes what merges add to it: a value merged down from an earlier row, and the columns a
            # horizontal merge is repeated over (Pinned by: test_odf.py::TestHostileInput::test_repeated_sheet_rows_are_bounded_by_cell_count).
            width = 1 + max(max(values), max(merged_down, default=0), max((last for _, _, last in merged_down.values()), default=0),
                            max((end for _, end, _ in spans), default=0))
            copies = self._copies(min(repeat, 1 + self._sheet_cells // width), sum(len(text) for text in values.values()))
            self._sheet_cells -= (copies - 1) * width
            if copies < repeat and not cut:
                # Said once per sheet, for the first row that was cut: a warning per row was 500 warnings for 500 row elements.
                cut = True
                self._extraction.warnings.append(f"Sheet '{name_in_warning(name)}': a row repeated {repeat:,} times was read {copies:,} times only.")
            if gap:
                yield ()
                yielded += 1
                gap = False
            if row.get(_VISIBILITY) in _NOT_SHOWN and min(values) < limit:
                hidden.extend(range(yielded, yielded + copies))
            for copy in range(copies):
                filled, row_spans = dict(values), list(spans)
                for merged_column, (text, last_row, last) in list(merged_down.items()):
                    if last_row < row_number + copy:
                        del merged_down[merged_column]
                    elif merged_column not in filled:
                        filled[merged_column] = text
                        if last > merged_column:
                            row_spans.append((merged_column + 1, last + 1, text))
                if row_spans:
                    across[yielded] = row_spans
                yield tuple(filled.get(index, "") for index in range(max(filled) + 1))
                yielded += 1
            row_number = min(row_number + repeat, _FAR)

    def _sheet_cell(self, cell: etree._Element, row: int, column: int) -> str:
        """Text of a sheet cell as displayed: the `text:p` content is the formatted value LibreOffice stored ('$120k', '46.4%'),
        so number formats are not interpreted — but for a date, which is written from its stored value (`_date_text`).
        Comments and drawings anchored to the cell (frames, and shapes with text in them) are noted for the end of the sheet."""
        lines: list[str] = []
        displayed = False
        for child in cell:
            tag = child.tag
            if tag == _P:
                displayed = True
                if _is_hidden(child):
                    continue   # a hidden paragraph shows nothing in the cell either (Pinned by: test_odf.py::TestHiddenText)
                if len(child):
                    lines.extend(self._paragraph(child, _SHEET_CELL, 1))
                elif child.text:   # the usual cell: one paragraph of plain text
                    lines.append(_XML_SPACE.sub(" ", child.text).strip())
            elif tag == _ANNOTATION:
                self._comment(child, _cell_reference(row, column))
            elif isinstance(tag, str) and tag.startswith(_DRAW_PREFIX):
                self.frames.append(child)
        return "\n".join(lines) if displayed else _stored_value(cell)

    def _sheet_cell_of_a_dated_sheet(self, cell: etree._Element, row: int, column: int) -> str:
        """`_sheet_cell` for a sheet that holds date cells: a date cell of one line is written from its stored value
        (`_date_text`). A sheet without one is read by `_sheet_cell` itself (`sheet_rows` chooses), so nothing is asked of its
        cells: a look at every displayed cell, even into an empty set, was 1% of the time of a sheet."""
        text = self._sheet_cell(cell, row, column)
        dates = self._date_cells
        if text and "\n" not in text and (cell in dates if dates is not None else cell.get(_VALUE_TYPE) == "date"):
            return self._date_text(cell, column) or text
        return text

    def _date_text(self, cell: etree._Element, column: int) -> str | None:
        """The date of a date cell written by the rule of the XLSX reader, from the value the cell stores and the format of its
        style: `2024-01-05` whatever the order the sheet shows the day and the month in, `2024-01` for a month and a year,
        the time kept where the format shows one. None — the displayed text stays — when the style of the cell is not found
        or shows no date this reader can write, or the value is no date.

        Deliberate: for dates the displayed text is not what is written. `05/01/24` is the fifth of January in one locale and
        the first of May in another, the cell stores which, and the XLSX the same workbook is saved as came out `2024-01-05`
        (the rule of the row above this one in odf.md is that the two come out the same). The style of a cell is its own, else
        the default of its row, else that of its column: LibreOffice leaves the cells of a column formatted as dates without a
        style of their own (Pinned by: test_odf.py::TestSpreadsheetDates)."""
        style = cell.get(_CELL_STYLE)
        if style is None:
            row = cell.getparent()
            style = row.get(_DEFAULT_CELL_STYLE) if row is not None else None
        if style is None:
            starts, names = self._column_styles
            run = bisect_right(starts, column) - 1
            style = names[run] if run >= 0 else None
        code = self.styles.date_format(style)
        if code is None:
            return None
        try:
            moment = datetime.fromisoformat(cell.get(_DATE_VALUE, ""))
        except ValueError:
            return None
        if moment.tzinfo is not None:
            return None
        return format_cell(moment, code) or None

    def sheet_objects(self, table: etree._Element) -> list[str]:
        """Charts (`[Chart] title`), pictures and the text of shapes of a sheet, after its cells, then the cell comments. A drawing
        is anchored to a cell or to the page (`table:shapes`), and a shape with text is not always a frame — a text box drawn in
        Excel arrives as `draw:custom-shape` (Pinned by: test_odf.py::TestSpreadsheet::test_text_in_a_drawn_shape_follows_the_cells).
        """
        shapes = table.find(f"{{{_TABLE}}}shapes")
        anchored = [child for child in shapes if isinstance(child.tag, str) and child.tag.startswith(_DRAW_PREFIX)] if shapes is not None else []
        blocks = [block for drawing in (*self.frames, *anchored) for block in self._shape(drawing, _PLAIN, 1, chart_values=False)
                  if block.strip()]
        blocks.append("\n".join(self.comments))
        self.frames, self.comments = [], []
        return blocks

    # ---- Presentation --------------------------------------------------------------------------------------------

    def slide(self, page: etree._Element) -> tuple[str | None, str]:
        """One `draw:page` → (title, text). The title is the text of the title placeholder (`presentation:class="title"`) and is not
        repeated in the text. Shapes follow in document order; speaker notes and comments come last."""
        title_frame = next((child for child in page.iterchildren(_FRAME) if child.get(_CLASS) == "title"), None)
        title = " ".join(" ".join(self._frame(title_frame, _TITLE, 1)).split()) if title_frame is not None else ""
        if page.get(f"{{{_DRAW}}}style-name") in self.styles.hidden_pages:
            title = f"{title} (hidden)" if title else "(hidden)"   # the same mark as a hidden PPTX slide

        blocks: list[str] = []
        for child in page:
            tag = child.tag
            if child is title_frame or not isinstance(tag, str):
                continue
            # Only `office:annotation` was read here, and no presentation holds one: every comment of a deck saved by
            # LibreOffice was dropped without a warning (Pinned by: test_odf.py::TestPresentation::
            # test_comments_of_a_slide_as_libreoffice_writes_them_follow_the_slide)
            if tag == _ANNOTATION or tag == _SLIDE_ANNOTATION:
                self._comment(child)
            elif tag.startswith(_DRAW_PREFIX) and child.get(_CLASS) not in _SKIPPED_CLASSES:
                blocks.extend(self._shape(child, _BODY, 1))
        notes = self._speaker_notes(page.find(_NOTES)) if self._options.include_speaker_notes else ""
        comments, self.comments = "\n".join(self.comments), []
        return title or None, join_blocks([*blocks, notes, comments])

    def _speaker_notes(self, notes: etree._Element | None) -> str:
        """`> Speaker notes: …`, the form the PPTX extractor writes. The notes are the notes placeholder and any text box added to
        the notes page; the slide thumbnail, page number, header and footer placeholders are not notes. List levels are shown
        with `cell_level_mark` because leading spaces of a quote line are lost."""
        lines: list[str] = []
        for frame in notes if notes is not None else ():
            if frame.tag == _FRAME and frame.get(_CLASS) in (None, "notes"):
                lines.extend(line for block in self._frame(frame, _SPEAKER_NOTES, 1) for line in block.splitlines() if line.strip())
        return "> Speaker notes: " + "\n> ".join(lines) if lines else ""


class _TextCounters(dict[int, int]):
    """The number counters of a text of a presentation (level → last number given, `_Renderer._list_counters`), with how
    the paragraph that gave each one shows its number."""

    def __init__(self) -> None:
        super().__init__()
        self.shown: dict[int, _ListLevel] = {}

    def restart(self, level: int) -> None:
        """The numbers of `level` and the levels below it start again."""
        for key in [key for key in self if key >= level]:
            del self[key]


def _first_level(node: etree._Element) -> int:
    """The level, in its list, of the first paragraph of a `text:list` (0: an item of the list itself), past the items
    that hold only a nested list."""
    level = 0
    while level < _MAX_DEPTH:
        item = next((child for child in node if child.tag in (_LIST_ITEM, _LIST_HEADER)), None)
        first = next((child for child in item if isinstance(child.tag, str)), None) if item is not None else None
        if first is None or first.tag != _LIST:
            break
        node, level = first, level + 1
    return level


def _marked(run: _Run, emphasis: bool) -> str:
    """The text of a run inside the temporary marks of `_inline`: script innermost, then strikethrough, emphasis outermost
    (`**~~1,000~~**`, `**H_2O**`), the order docx.py uses."""
    text = mark_script(run.text, run.script) if run.script else run.text
    text = mark_strike(text) if run.strike else text
    return mark_emphasis(text, run.bold, run.italic) if emphasis else text


# ---- Entry points ------------------------------------------------------------------------------------------------

_BODIES = {"text": f"{{{_OFFICE}}}text", "spreadsheet": f"{{{_OFFICE}}}spreadsheet", "presentation": f"{{{_OFFICE}}}presentation"}


def extract_odt(data: bytes, options: ConvertOptions) -> Extraction:
    return _extract(data, options, "text")


def extract_ods(data: bytes, options: ConvertOptions) -> Extraction:
    return _extract(data, options, "spreadsheet")


def extract_odp(data: bytes, options: ConvertOptions) -> Extraction:
    return _extract(data, options, "presentation")


def _extract(data: bytes, options: ConvertOptions, kind: str) -> Extraction:
    try:
        archive = zipfile.ZipFile(BytesIO(data))
    except zipfile.BadZipFile as exc:
        raise CorruptedDocumentError("The OpenDocument archive structure is corrupted.") from exc

    with archive:
        package = _Package(archive, options.max_uncompressed_bytes)
        # An encrypted package lists the key derivation of every part in the manifest; the parts themselves are then not XML.
        if b"encryption-data" in (package.read("META-INF/manifest.xml") or b""):
            raise EncryptedDocumentError("The OpenDocument file is password-protected. Please remove the password and upload it again.")
        content = package.read("content.xml")
        root = _parse(content) if content is not None else None
        body = root.find(f"{{{_OFFICE}}}body") if root is not None else None
        if body is None:
            raise CorruptedDocumentError("The content of the OpenDocument file (content.xml) is missing or corrupted.")

        extraction = Extraction()
        # Parts outside the body may be broken and the body is still read. Without styles.xml the named styles are unknown: numbered
        # lists come out bulleted, the title is a paragraph and headers and footers are lost — hence the warning
        # (Pinned by: test_odf.py::TestBrokenParts::test_broken_styles_part_keeps_the_body_with_a_warning).
        styles_root = package.xml("styles.xml")
        if styles_root is None and package.has("styles.xml"):
            extraction.warnings.append("The style information (styles.xml) could not be read, so the document was converted "
                                       "without list numbering, title and header/footer information.")
        named = styles_root.find(f"{{{_OFFICE}}}styles") if styles_root is not None else None
        styles = _Styles()
        styles.add(named)
        styles.add(root.find(f"{{{_OFFICE}}}automatic-styles"))
        renderer = _Renderer(package, options, extraction, styles)
        renderer.dates_written = styles.has_date_formats and _DATE_CELL_MARK in content

        # The body decides, not the mimetype: a text body in a package that calls itself a spreadsheet is still read as text.
        found = next((name for name in (kind, *_BODIES) if body.find(_BODIES[name]) is not None), None)
        if found is None:
            raise CorruptedDocumentError("The OpenDocument file has no text, spreadsheet or presentation content.")
        content_root = body.find(_BODIES[found])
        if found == "text":
            _extract_text(renderer, content_root, styles_root, named, extraction, options)
        elif found == "spreadsheet":
            _extract_sheets(renderer, content_root, extraction, options)
        else:
            _extract_slides(renderer, content_root, extraction, options)
        if renderer.omitted_rows:
            extraction.warnings.append(omitted_rows_warning(renderer.omitted_rows))
        extraction.metadata.update(_metadata(package.xml("meta.xml")))
    return extraction


def _extract_text(renderer: _Renderer, body: etree._Element, styles_root: etree._Element | None, named: etree._Element | None,
                  extraction: Extraction, options: ConvertOptions) -> None:
    blocks: list[str] = []
    headers: list[str] = []
    footers: list[str] = []
    if options.include_headers_footers and styles_root is not None:
        # The automatic styles of styles.xml belong to the master pages; those of content.xml may use the same names for other looks.
        master_styles = _Styles()
        master_styles.add(named)
        master_styles.add(styles_root.find(f"{{{_OFFICE}}}automatic-styles"))
        headers, footers = renderer.headers_and_footers(styles_root, master_styles)
        # Headers are written before the body and footers after it, and each is counted at its place: counted with the headers, a
        # footer made the body stop short and the cut text was not the front of the full conversion (Pinned by:
        # test_odf.py::TestCharacterLimit::test_footer_is_counted_after_the_body).
        extraction.count(sum(solid_length(text) for text in headers), options)

    # Read per top-level block and count characters; once the limit is exceeded the rest of the document is not read. Tracked
    # deletions live in `text:tracked-changes` at the top of the body, which is not a block, so deleted text never comes out
    # (Pinned by: test_odf.py::TestTextDocument::test_tracked_deletion_is_left_out_and_insertion_kept).
    listings = CodeParagraphs()
    for node in _top_level_blocks(body):
        if extraction.exceeded and not listings.reads_on(extraction, options):
            break
        rendered = renderer.block(node, _BODY)
        written = listings.paragraph(renderer.code_text(node), rendered, len(blocks))
        blocks.extend(rendered)
        extraction.count(written, options)
    listings.write(blocks, headers)
    extraction.count(sum(solid_length(text) for text in footers), options)
    text = join_blocks([*headers, *blocks, *footers, "\n".join(renderer.notes), "\n".join(renderer.comments)])
    extraction.sections.append(Section(SectionKind.DOCUMENT, 1, text))


def _extract_sheets(renderer: _Renderer, body: etree._Element, extraction: Extraction, options: ConvertOptions) -> None:
    hidden_cells = _HiddenCells(extraction)
    for index, table in enumerate(body.iterchildren(_TABLE_ELEMENT), start=1):
        name = table.get(f"{{{_TABLE}}}name") or f"Sheet{index}"
        if table.get(f"{{{_TABLE}}}style-name") in renderer.styles.hidden_tables and not options.include_hidden_sheets:
            extraction.warnings.append(f"Hidden sheet '{name_in_warning(name)}' was excluded.")
            continue
        spans: dict[int, list[tuple[int, int, str]]] = {}
        room = chars_left(extraction, options)
        hidden: list[int] = []
        rows = _collect_rows(renderer.sheet_rows(table, name, spans, hidden), options, name, extraction)
        hidden_cells.count(name, rows, hidden, [
            (first - renderer.first_column, end - renderer.first_column) for first, end, column in _sheet_columns(table)
            if column.get(_VISIBILITY) in _NOT_SHOWN])
        across = {id(rows[row]): found for row, found in spans.items() if row < len(rows)}
        drawn = renderer.sheet_objects(table)
        _append_sheet(extraction, name, rows, [] if extraction.exceeded else drawn, across, room, options)
        if extraction.exceeded:
            break
    hidden_cells.warn()
    extraction.metadata["sheet_count"] = str(len(extraction.sections))


def _extract_slides(renderer: _Renderer, body: etree._Element, extraction: Extraction, options: ConvertOptions) -> None:
    renderer.presentation = True
    for index, page in enumerate(body.iterchildren(_PAGE), start=1):
        title, text = renderer.slide(page)
        extraction.sections.append(Section(SectionKind.SLIDE, index, text, title=title))
        if extraction.count(solid_length(text), options):
            break
    extraction.metadata["slide_count"] = str(len(extraction.sections))


def _metadata(meta: etree._Element | None) -> dict[str, str]:
    """Title, author and last change from meta.xml (`dc:title`; `meta:initial-creator`, else `dc:creator`; `dc:date`). A broken
    meta.xml gives none."""
    metadata: dict[str, str] = {}
    properties = meta.find(f"{{{_OFFICE}}}meta") if meta is not None else None
    if properties is None:
        return metadata
    for key, tags in (("title", (f"{{{_DC}}}title",)), ("author", (f"{{{_META}}}initial-creator", f"{{{_DC}}}creator"))):
        for tag in tags:
            node = properties.find(tag)
            text = " ".join((node.text or "").split()) if node is not None else ""
            if text:
                metadata[key] = text
                break
    if modified := moment(properties.findtext(f"{{{_DC}}}date")):
        metadata["modified"] = modified
    return metadata


def _math_name(node: etree._Element) -> str:
    return node.tag.rsplit("}", 1)[-1]


def _math_elements(node: etree._Element) -> list[etree._Element]:
    return [child for child in node if isinstance(child.tag, str)]
