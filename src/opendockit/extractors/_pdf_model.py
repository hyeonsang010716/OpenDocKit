"""What the PDF modules share: the line, table, page and paragraph records, the thresholds used by more than one stage, and
small helpers for boxes and fill colours.
"""

from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from functools import lru_cache
import math
import re
import threading

from pdfminer.utils import decode_text
from pdfplumber.page import CroppedPage
from pdfplumber.utils import clip_obj, get_bbox_overlap, obj_to_bbox

from opendockit._compat import sum


# A page with more text pieces than this is read without text-box grouping (boxes_flow). Grouping takes time and memory with the
# square of the number of text boxes, so a single page of 4,700 scattered characters used 54 seconds and 3.2GB (0.4 seconds without
# grouping). Over 993 pages of public PDFs the maximum is 1,900 and the median 92
# (Pinned by: test_pdf.py::test_page_of_thousands_of_scattered_text_pieces_is_read_without_box_grouping). The number is measured by
# joining pdfium's text pieces into line pieces (`_text_line_pieces`) — Chrome places Hangul character by character, so when counted
# as pieces an ordinary two-column paper page (about 2,900 characters) went over the limit and the column order got mixed
# (Pinned by: test_pdf_resource_limits.py::TestGlyphByGlyphText). The limit value is the owner's decision and stays as it is.
_MAX_GROUPED_TEXT_PIECES = 2_000


# Bullets in the Symbol and Wingdings fonts come out as private use area characters (a PDF exported from a Word list). These are
# the ones markdown._SYMBOL_FONT_GLYPHS later converts to Unicode symbols.
_SYMBOL_BULLETS = "\uf0b7\uf06c\uf0a1\uf0a7\uf06e\uf071\uf075\uf076\uf0a8\uf0d8\uf0e0\uf0e8\uf0f0\uf0fc\uf0fe\uf02d"
_LONE_BULLET = re.compile(rf"^[•●○◦▪▫■□◆◇►▶➢✓✔※\-–·*{_SYMBOL_BULLETS}]$")


_BARE_NUMBER = re.compile(r"^\d{1,3}$")


def _is_a_formula(text: str) -> bool:
    """Whether the text of a character is a formula in LaTeX (`_pdf_formulas`)."""
    return len(text) > 2 and text[0] == text[-1] == "$"


def _is_word_char(text: str) -> bool:
    """Whether a text starts with a letter or a digit, of whatever script.

    Deliberate: asked for a Latin letter, a Hangul syllable or a Han character, the lines of every other script — Cyrillic,
    Greek, kana, Arabic, Hebrew, Devanagari — had no letter in them: a bold line was not seen to be bold, a short line
    was no heading, and the pieces one line was drawn in were not joined, so a Russian or Greek document came out without
    a single heading and a Japanese sentence with its pieces out of order. A number that is not a digit ('¼', '²', '①',
    'Ⅳ') is a sign as before (Pinned by: test_pdf_scripts.py)."""
    first = text[:1]
    return first.isalpha() or first.isdecimal()


def _word_chars(text: str) -> int:
    """How many characters of a text are letters or digits (`_is_word_char`)."""
    return sum(1 for letter in text if letter.isalpha() or letter.isdecimal())


_NO_UNICODE = re.compile(r"\(cid:\d+\)")


def _has_letter(text: str) -> bool:
    """Whether a text holds a letter of a word, of whatever script (not a number or a symbol): a bold '2024' or '12.5%'
    alone is a value, not a heading. A character without a Unicode, which pdfminer writes as '(cid:13)', is none."""
    return any(letter.isalpha() for letter in (_NO_UNICODE.sub("", text) if "(cid:" in text else text))


# Line starting with a bullet symbol. First-level bullets in a slide PDF have large text and were mistaken for headings.
_BULLET_START = re.compile(rf"^[•●○◦▪▫■□◆◇►▶➢✓✔※\-–―·*{_SYMBOL_BULLETS}]")
# Minimum font size ratio (relative to the body) for a heading. The level (#, ##, ###) is assigned not by the ratio but by the rank
# of the heading size within the document.
_HEADING_MIN_RATIO = 1.2
# Minimum font size ratio (relative to the body) for a paragraph to be a heading by its size alone (`_is_heading`). Lower than
# `_HEADING_MIN_RATIO`, which the reading-order rules use to tell a title from the column body: a subheading set 12.5pt over a
# 10.5pt body (1.19) is a heading too. Pinned by: test_pdf_headings.py::TestHeadingSizes.
_HEADING_SIZE_RATIO = 1.15
# From this ratio of the body size a heading may be three lines (`_heading_shaped`): the title of a cover
# (Pinned by: test_pdf_headings.py::TestTitlesOfThreeLines)
_TITLE_SIZE_RATIO = 2.0
# A heading set in a bold face at about the body size (`_is_bold_heading`): its size is at least this ratio of the body size (a
# smaller bold line is a caption or a table label, not a heading).
_BOLD_HEADING_MIN_RATIO = 0.97
# Share of a line's letters and digits drawn in a bold face for the line to count as bold (`_Line.bold`).
_BOLD_LINE_RATIO = 0.8
# A document whose body lines are bold this often (by characters) sets its body in a bold face, so a bold line tells nothing there.
_BOLD_BODY_MAX_RATIO = 0.3
# Font names of a bold face ('Brill-Bold', 'Arial,BoldItalic', 'NanumGothicExtraBold', 'Helvetica-Black', 'FrutigerLT-Heavy',
# 'MinionPro-Semibold', 'Garamond-Demi'), with the short names of TeX fonts ('NimbusRomNo9L-Medi', 'CMBX12', 'CMSSBX10').
# 'Medium' and 'Book' are body weights.
# 'Demi' counts only as a word of the name and not as 'DemiLight', a light weight common in Korean fonts
# ('NotoSansCJKkr-DemiLight'), nor inside a word ('Academica').
# Names that say bold without the word: the faces of journal typesetters end in '.B' or '.BI' ('AdvOT85fe19e1.B',
# 'AdvTTaf7f9f4f.B'), and the bold EC fonts of TeX are 'SFBX1000', 'SFBI1200', 'SFBL', 'SFSX' and 'SFXC' with their
# size, as 'CMBX12' is of Computer Modern. Linux Libertine and Biolinum, the fonts of the papers of the ACM, say it by a
# letter: 'LinBiolinumTB', 'LinLibertineTBI', the half bold 'LinLibertineTZ' (T of Type 1, O of OpenType). '-MediItal' is
# bold in Nimbus Roman and the plain weight in 'URWChanceryL-MediItal'. Hancom's heavy
# faces ('H2hdrM', HY헤드라인M) are left out on purpose: Korean releases set the labels of boxes in them, and reading them
# as bold wrote those as headings (Pinned by: test_pdf_headings.py::TestBoldFontNames).
_BOLD_FONT = re.compile(r"(?i:bold|black|heavy)|Demi(?!(?i:light))|[-,_ ](?i:demi)(?!(?i:light))"
                        r"|(?i:[-,]bd\b|[-,]bd[a-z]|-medi\b|-mediita\b|no9l-mediital\b|^cmbx|^cmssbx|^cmb\d)"
                        r"|\.BI?$|^SF(?:BX|BI|BL|SX|XC)\d|^Lin(?:Libertine|Biolinum)[TO]?[BZ][IO]?(?![A-Za-z])")
# A figure label alone ('Diagram 4', 'Figure 6', 'Table 3.1', '그림 2'), the badge of a caption set in a box (`_is_caption_box`)
# The number is digits, one capital letter ('Figure A.1') or a Roman number ('Table IV'): a word like 'Tablet', 'Maps' or 'Images' is no label.
_CAPTION_LABEL = re.compile(r"(?:(?i:fig(?:ure)?\.?|diagram|chart|graph|table|exhibit|photo|image|map)|그림|표|도표|사진|차트)\s*"
                            r"(?:[0-9]{1,3}|[A-Z]\b|[IVX]{1,4}\b)(?:[.\-][0-9]{1,3})*[.:]?")
# Text of a caption or a note label: a bold 'Figure 3.' or 'Source:' at the body size is not a heading.
# '주' only as the label of a note ('주:', '주1)', '주)'): '주 52시간 근무제' (a week of 52 hours) is a heading. A Roman number
# is in capitals ('Table IV'), so 'Box i…' is no caption.
_CAPTION_START = re.compile(r"^(?:(?i:fig(?:ure)?|table|tab|chart|graph|diagram|map|source|sources|note|notes|exhibit|box|photo|image)"
                            r"|그림|표|도표|사진|출처|자료)\s*(?:[\d.:)\-]|[ⅠⅡⅢⅣⅤ]|[IVX]+\b)|^주\s*\d*\s*[):]")
# Borderless table: taken as a table only when at least 3 consecutive lines each have 3 or more short pieces (at most this ratio of
# the page width) at the same height (tolerance in pt) and the pieces sit on the column boundaries of the first line. A two-column
# layout (2 pieces) and long sentence lines are not tables.
_TABLE_ROW_TOLERANCE = 2.5
# The same between a fragment in the font of another script and a number or Latin text beside it (`_visual_rows`): the two
# fonts put their first lines up to 0.56 of the size apart (Bengali beside a number), which leaves 0.44 of it shared
_SCRIPT_ROW_OVERLAP_RATIO = 0.4
_ROW_OVERLAP_RATIO = 0.5  # vertical overlap for pieces with offset tops to count as one row (vs. the lower line height, staggered in `_visual_rows`)
_TABLE_CELL_MAX_RATIO = 0.25


# Cell holding only a numeric value ('1,500', '-3.2%', '(120)', '△45'). When a row without any such cell follows rows with values,
# it is the header row of a new table.
_NUMBER_CELL = re.compile(r"^[(△▲▼+\-−–]?\d[\d,.]*%?\)?$")
# Maximum cell text length of a header row to be repeated on a table continued onto the next page (`_carry_table_headers`). The
# body cell on the previous page of a frame box filling every slide's page (layout caught as a ruled table) was put on as a header.
_HEADER_CELL_MAX_CHARS = 30


_SPACED_CHAR = re.compile(r"[가-힣一-鿿]")


# Right-aligned numeric value joined as '항목 값' (item, value) even beyond the gap bound above (`_right_aligned_numbers`):
# '3,000,000', '₩1,200', '(120)', '15.3%', '2025.03.31', '1,200원', '12건', and the unit values of a product specification table
# '220V', '1.5kW', '60L/일', '52dB', '45kg', '0.5㎡', '6개월' (Pinned by:
# test_pdf_forms_and_amounts.py::TestFarRightAmounts::test_right_aligned_values_with_units_stay_beside_their_items).
_FAR_UNIT = (r"%|원|천원|만원|백만원|억원|건|명|개|회|일|시간|점|년|개월|월|주|분|초|대|매|부|권|층|세|"
             r"[kKmM]?(?:V|W|Wh|A|Hz)|VA|kVA|dB|[mk]?g|t|[mck]?m[23²³]?|[mM]?L|ℓ|℃|°C|"
             r"[㎜㎝㎞㎏㎎㎖㎗㎘㎡㎥㎾㎽㎸㏈]")
_FAR_VALUE = re.compile(rf"^[(△▲▼+\-−–₩$€£¥]{{0,2}}\d[\d,.]*(?:(?:{_FAR_UNIT})(?:/(?:{_FAR_UNIT}|h|s))?)?\)?$")


# Re-reading two columns mixed paragraph by paragraph (_read_paragraph_columns_in_turn): the minimum number of wide lines for a
# column (on the side with more), and the gap (multiple of the line height) within which a line that came back counts as continuing
# directly below the column. A blank line between paragraphs or the space above a subheading does not exceed it; a picture or table
# separating the two columns does.
_COLUMN_LINES_MIN = 5


# Maximum gap between a separately placed list number and the first line of its item (relative to the number's line height,
# `_marker_rows`). The hanging indent of a Word list (0.25 inch = 18pt) fits within it at a 10pt font.
_MARKER_GAP_RATIO = 3.0


# Side length (pt) of a rectangle taken as a check box, and the maximum distance between the box and its label (a line starting to
# the right of the box or ending to its left) (relative to the larger of the box width and the label's character size,
# `_mark_checkboxes`). 14pt between an 8pt box and a 10pt label is common.
_CHECKBOX_SIDE = (5.0, 16.0)
_CHECKBOX_GAP_RATIO = 2.0
# Distance a check mark may spill outside the box (relative to the box width). A hand-drawn X or an angled stroke goes 1–3pt past
# the box corners.
_CHECKBOX_MARK_OVERFLOW_RATIO = 0.3


_DIGITS = re.compile(r"\d+")


# Candidate area for headers and footers (ratio of the page height) and the share of pages needed to count as repeated.
_MARGIN_RATIO = 0.1
_REPEAT_RATIO = 0.5
# Ratio when odd and even pages are counted separately. At one half, the title (always on odd pages) and signature block (always on
# even pages) of a batch of four-page forms were removed. The left/right page headers of books and journals are on 78–100% of those
# pages (Pinned by: test_pdf.py::TestRepeatedMarginsAndBorderlessTables::
# test_batched_four_page_forms_keep_their_titles_and_signature_lines).
_SIDE_REPEAT_RATIO = 2 / 3
# Maximum gap (relative to the line height) for the line above or below a ruled table to count as belonging to that table (title,
# unit, note). Narrower than one skipped line.
_CAPTION_GAP_RATIO = 1.5


_FILL_WHITE_MIN = 0.95  # white if all fill colour components (0–1) are at least this (`_is_mark_fill`)


# Shaded table (`_with_shaded_rows`): only a filled rectangle with both sides longer than this (pt) is cell shading (thinner ones
# are ruling lines drawn as fills).
_SHADE_MIN_SIDE = 2.0
# Shading is any colour that is not white to the eye of the author: the stripes of web tables are as light as 0.976 (#f9f9f9).
# The marks keep `_FILL_WHITE_MIN`: a box on such a ground is an empty one (Pinned by: test_pdf_light_stripes.py)
_SHADE_WHITE_MIN = 0.99


# Minimum size to crop out as a picture (pt, about 1.4cm). A smaller image is an icon or bullet.
_MIN_FIGURE_POINTS = 40


# pdfium (the PDFium C library) is not thread-safe. Every pdfium call in the process (opening a document, rendering, text, closing)
# is serialized with this lock. Without it the process died with SIGSEGV/SIGTRAP when several PDFs were converted at once in a
# thread pool (Pinned by: test_pdf.py::test_concurrent_pdf_conversion_in_threads_does_not_crash). Objects are closed inside the
# lock rather than left to garbage collection.
_PDFIUM_LOCK = threading.RLock()


# The family of a font and the colour it is drawn in
_Face = tuple[str, tuple[float, ...]]


@dataclass(slots=True)
class _Line:
    top: float
    bottom: float
    x0: float
    x1: float
    text: str
    size: float
    # Pieces of the line split where it is at least `_CELL_GAP_RATIO` × the character size apart ((x0, x1, text), left → right).
    # Filled only when the text read from the pieces equals the line text. Used only to split a piece in which pdfminer merged
    # neighbouring cells inside a borderless table (`_split_merged_cells`).
    parts: tuple[tuple[float, float, str], ...] = ()
    # In addition to `parts`, pieces also split where it is at least `_UNSPACED_GAP_RATIO` × the character size apart without a
    # space character. Used only when splitting lines in which no table was found and searching again (`_split_line_table_runs`).
    fine_parts: tuple[tuple[float, float, str], ...] = ()
    # The original lines merged into this line (cell text wrapped onto two lines, `_with_centred_wrapped_cells`). They are removed
    # from the body flow together when it moves into a table.
    joined: tuple["_Line", ...] = ()
    # If this line is a piece (`parts`) of another line, that original line. Used to remove the original line of a piece moved into
    # a table from the body flow.
    source: "_Line | None" = None
    # A line of the notes under a footnote rule, and the line that starts one note (`[^n]: …`), on a page whose footnotes were
    # linked (`_pdf_footnotes._link_footnotes`). The notes are paragraphs of their own, one per note (`_continues`).
    footnote: bool = False
    footnote_start: bool = False
    # At least `_BOLD_LINE_RATIO` of the line's letters are drawn in a bold face (`_BOLD_FONT`). A heading set in bold at about
    # the body size is told from the body only by this (`_is_bold_heading`); lines built from other lines leave it False,
    # but a number or bullet joined to its item, which has the weight of the item (`_pdf_row_joins._join_row_fragments`).
    bold: bool = False
    # The number of the title the line is part of, told by the style it is set in (`_pdf_title_styles`); 0 for none
    title_run: int = 0
    # Whether the line is set in a slanted face (`_is_italic_line`)
    italic: bool = False
    # The family of the font and the colour its letters are drawn in (`_pdf_heading_face._face_of`)
    face: _Face | None = None
    # The depth of the outline entry whose title this line is, or is part of (`_pdf_outline`); 0 for none
    outline_level: int = 0
    # The number of that outline entry, so that two titles of one depth side by side stay two
    outline_entry: int = -1
    # The (text, address, place in the text) of the web links over the line (`_pdf_links._attach_links`)
    links: tuple[tuple[str, str, int], ...] = ()
    # The (text, address) of the link the line begins with and of the one it ends with, also of one that is not written
    # because its text is the address (`_pdf_links._attach_links`): an address set over two lines is told by them
    # (`_pdf_links.addresses_over_lines`)
    end_links: tuple[tuple[str, str] | None, ...] = ()
    # The (text, place in the text) of the struck-through text of the line (`_pdf_strikes._attach_strikes`)
    strikes: tuple[tuple[str, int], ...] = ()
    # Whether the last glyph drawn on the line is a space: True when it is, False when the line draws its spaces as glyphs and
    # ends without one, None when it draws none or was built from other lines. A generator that writes the space a line was
    # broken at leaves none where it broke the line inside a word (`_pdf_paragraphs._breaks_inside_a_word`).
    space_at_end: bool | None = None
    # The letters of the line as it was read from the page, those a font of formulas draws, and its digits (`_letters_of`);
    # 0 for a line built from other lines, whose own lines are counted instead (`_pdf_aligned_tables._set_in_math_fonts`)
    letters: int = 0
    math_letters: int = 0
    digits: int = 0
    # The signs a font of the large signs of formulas draws on the line (`_BIG_SIGN_FONT`); 0 for a line built from others
    big_signs: int = 0
    # The first word of the line and how wide its characters stand on the page (`_first_word`); None where the line reads
    # from the right, was built from other lines, or does not begin with the characters its text begins with. Says whether
    # the word would have fit on the line above (`_pdf_paragraphs._ends_its_paragraph`).
    first_word: tuple[str, float] | None = None
    # The words of the line and where they stand ((x0, x1, text), left → right), kept for a line under a level rule, which may
    # be the header of a table (`_pdf_header_bands`); empty for any other line and where they are not certain (`_word_places`)
    words: tuple[tuple[float, float, str], ...] = ()
    # A line of a table of contents: an entry with its page number or a line among the entries
    # (`_pdf_row_joins._mark_the_entries`). No heading.
    among_entries: bool = False
    # A line of the title of a paper (`_pdf_paragraphs._mark_the_title`): a heading however long it is.
    title: bool = False
    # Every character of the line stands in what the document marks as no part of its content (`/Artifact`): a header, a
    # footer, a page number (`_pdf_margins._marked_keys`). Lines built from other lines leave it False.
    marked: bool = False
    # A marked line that repeats on another page: not written with its page (`_pdf_margins._remove_repeated_margins`). It stays
    # among the lines, so that the columns, the tables and the headings of the page are read as they were with it.
    gone: bool = False
    # Stands where the running heads of chapters stand on the other pages (`_pdf_running_heads`), and was not taken out: no title
    at_a_head: bool = False
    # The line begins within its own height of the sign of an ORCID that links to an author (`_pdf_marks._mark_after_a_sign`): it
    # is taken to go on with the authors of a paper, and is no heading.
    after_a_sign: bool = False
    # The line above goes on in this one, though they stand further apart than the lines of the document do: both are of a text
    # set wider (`_pdf_margins._mark_texts_set_wider`)
    goes_on: bool = False
    # A line set in a font of fixed pitch: its pitch, where its first character stands, its text with every space it shows and
    # the number printed before it (`_pdf_code._as_typed`). None for any other line.
    typed: tuple[float, float, str, str] | None = None
    # A line of a listing of code (`_pdf_code._mark_code`): the number of the listing in the document and the line as the
    # code block holds it, after the blank lines over it
    code: tuple[int, str] | None = None

    @property
    def height(self) -> float:
        return max(self.bottom - self.top, 1.0)


# The tag of what a document marks as no part of its content (`/Artifact BMC … EMC`, PDF 32000-1 14.8.2.2): the header and
# the footer of a page, its number, a watermark.
_ARTIFACT = "Artifact"


def _is_marked_line(chars: list[dict]) -> bool:
    """`_Line.marked` of a line drawn with the characters `chars`: all that can be seen of it is marked an artifact."""
    seen = [char for char in chars if char.get("text", "").strip()]
    return bool(seen) and all(char.get("tag") == _ARTIFACT for char in seen)


# Blanks no line is broken at: the words on either side of one were fitted into their line together
_NO_BREAK_BLANKS = frozenset("\u00a0\u202f\u2007")


def _first_word(chars: list[dict], text: str) -> tuple[str, float] | None:
    """`_Line.first_word` of a line of `text` drawn with the characters `chars`: the characters farthest left that spell
    its first word, with the words a blank of `_NO_BREAK_BLANKS` ties to it ('10 000 euros', 'v Praze': the line above
    was broken before all of them). They are the first of `chars` where the line was drawn from left to right, which is
    asked first: a search through every character of every line is time a page of text does not have."""
    words = text.split()
    if not words:
        return None
    run = _spelling(chars, words)
    if run is None:
        run = _spelling(sorted((char for char in chars if char.get("text")), key=lambda char: char["x0"]), words)
    if run is None:
        return None
    return words[0], max(char["x1"] for char in run) - min(char["x0"] for char in run)


# Marks French sets a blank before, which no line begins with
_TIED_MARKS = frozenset(":;!?%\u00bb")
# How many words after the first may be tied to it
_TIED_WORDS_MAX = 3


def _tied_by_habit(words: list[str], word: int) -> bool:
    """Whether a writer keeps `words[word]` on one line with the word after it, where the blank between them arrives
    as a plain space and cannot say so: a word of one small letter ('v Praze', 'a pak': the prepositions and
    conjunctions Czech, Slovak and Polish never leave at the end of a line), a number before a group of three digits
    ('10 000'), and any word before a mark French sets a blank before ('trop ?').

    Deliberate, narrow: every word of two letters or fewer, every number and every abbreviation tied as well took the
    cuts out of built French and English text and lost true ends on real documents, where a line begins with the
    number of its clause (docs/decisions/pdf-flow.md). Pinned by:
    test_pdf_paragraph_ends.py::TestALineThatStopsShort::test_words_a_writer_keeps_together_are_measured_together."""
    if word >= _TIED_WORDS_MAX:
        return False
    first, after = words[word], words[word + 1]
    return (len(first) == 1 and first.islower()) or (
        first.isdigit() and len(after.rstrip(".,;:)")) == 3 and after[:3].isdigit()) or after in _TIED_MARKS


def _spelling(chars: list[dict], words: list[str]) -> list[dict] | None:
    """The first characters of `chars` when they stand from left to right and spell the first of `words`, and the words
    after it for as long as a blank no line is broken at ties each to the one before (`_first_word`); None otherwise."""
    taken: list[dict] = []
    spelled, reached, word = "", -math.inf, 0
    for char in chars:
        drawn = char.get("text", "")
        if not drawn:
            continue
        if char["x0"] < reached:
            return None  # not drawn in order
        reached = char["x0"]
        if len(spelled) >= len(words[word]):  # a word is spelled: is the next one tied to it?
            if spelled != words[word] or word + 1 == len(words) or not (
                    drawn in _NO_BREAK_BLANKS or _tied_by_habit(words, word)):
                break
            word, spelled = word + 1, ""
        if not drawn.isspace():  # a page may draw no blank at all between its words
            taken.append(char)
            spelled += drawn
        elif spelled:
            return None  # a blank inside the word
    return taken if spelled == words[word] else None


def _space_at_end(chars: list[dict]) -> bool | None:
    """`_Line.space_at_end` of a line drawn with the characters `chars`."""
    if not chars:
        return None
    if max(chars, key=lambda char: char["x0"]).get("text") == " ":
        return True
    return False if any(char.get("text") == " " for char in chars) else None


# The subset prefix of a font name ('ABCDEF+'), and what some writers put after the name of the face: a '+' and a number
# or a tag ('WarnockPro-Bold+20', 'Noto-Sans-Bold+0', 'LANPJU+TimesNewRomanDHMZ-Bold+RVWMRH')
_SUBSET_PREFIX = re.compile(r"^[A-Z]{6}\+")
_NAME_SUFFIX = re.compile(r"\+[A-Za-z0-9]{1,8}$")


@lru_cache(maxsize=1024)
def _named_like(pattern: re.Pattern[str], fontname: str) -> bool:
    """Whether the name of a font says a face (`_BOLD_FONT`, `_ITALIC_FONT`): asked of the name without its subset prefix
    and without what a writer put after a '+' behind it, and of what stands after the last '+' as it always was.

    Deliberate: only the text after the last '+' was read, so a bold face named 'WarnockPro-Bold+20' was the face '20'
    and its headings were body text. Both readings are asked, so no name that said a face stops saying it
    (Pinned by: test_pdf_headings.py::TestBoldFontNames)."""
    name = _SUBSET_PREFIX.sub("", fontname)
    return bool(pattern.search(_NAME_SUFFIX.sub("", name)) or pattern.search(fontname.rpartition("+")[2]))


def _is_set_in(face: re.Pattern[str], chars: list[dict]) -> bool:
    """Whether at least `_BOLD_LINE_RATIO` of the letters and digits of `chars` are drawn in a font of this name. A formula, which is
    one character (`_pdf_formulas`), counts by the letters and digits in it: 'if $c > d$ then' with its two words in bold is a
    line of an algorithm, not a title (Pinned by: test_pdf_formulas.py::TestWhereFormulasStand::test_words_in_bold_around_a_formula)."""
    counted = found = 0
    for char in chars:
        text = char.get("text", "")
        if _is_a_formula(text):
            many = sum(match.lastgroup in ("letter", "digit") for match in _IN_A_FORMULA.finditer(text))
        else:
            many = int(_is_word_char(text))
        if many:
            counted += many
            found += many if _named_like(face, str(char.get("fontname", ""))) else 0
    return bool(counted) and found >= counted * _BOLD_LINE_RATIO


def _is_bold_line(chars: list[dict]) -> bool:
    """Whether at least `_BOLD_LINE_RATIO` of the letters and digits (`_is_word_char`) of a line's characters are drawn in a bold
    face (`_BOLD_FONT`, asked of the name by `_named_like`)."""
    return _is_set_in(_BOLD_FONT, chars)


# Font names of a slanted face ('Times-Italic', 'TimesNewRomanPS-ItalicMT', 'Helvetica-Oblique', 'Arial,BoldItalic'), with the
# short names of TeX fonts: 'NimbusRomNo9L-ReguItal' (the italic of every paper set in Times by LaTeX), 'NimbusMonL-ReguObli',
# 'LMRomanSlant10-Regular', 'Regu-Slant_167', 'CMTI10', 'CMBXTI10', 'CMSL10', 'CMSSI10', 'SFTI1000', 'SFBI1200' and those of Linux Libertine
# and Biolinum ('LinLibertineTI', 'LinBiolinumTBO'; 'LinLibertineO' is the upright of the OpenType fonts)
_ITALIC_FONT = re.compile(r"(?i:italic|oblique)|-It\b|-BoldIt\b|(?:[a-z]|-)(?:Ital|Obli)\b|Slant"
                          r"|^CM(?:BX)?(?:TI|SL)\d|^CM(?:SLTT|ITT|SSI)\d|^SF(?:TI|SL|BI|BL|IT|SI|ST)\d"
                          r"|^Lin(?:Libertine|Biolinum)(?:[TO]?[BZ]?I|T[BZ]?O|OBO)(?![A-Za-z])")


def _is_italic_line(chars: list[dict]) -> bool:
    """Whether at least `_BOLD_LINE_RATIO` of the letters and digits of a line are drawn in a slanted face (`_ITALIC_FONT`)."""
    return _is_set_in(_ITALIC_FONT, chars)


# Fonts that draw the letters of a formula: the math italic, the symbols (calligraphic capitals) and the alphabets (blackboard,
# fraktur, script) of TeX and of the fonts made for it, as the name starts after the subset prefix ('ABCDEF+CMMI10',
# 'LMMathItalic10-Regular', 'NewTXMI', 'rtxmi', 'LibertineMathMI7')
_MATH_LETTER_FONT = re.compile(r"CMMI|CMBSY|CMSY|LMMath(?:Italic|Symbols)|LibertineMath(?:MI|SY)|NewTX(?:MI|SY)|ntx(?:mi|sy)|r?tx(?:mi|sy)"
                               r"|MSBM|EUFM|EUSM|RSFS")


# Fonts of TeX that draw the large signs of a formula: the sum and the integral, the root, the braces over a row, and the
# brackets as high as what they hold, those of a matrix in pieces
_BIG_SIGN_FONT = re.compile(r"(?:TeX-)?[Cc][Mm][Ee][Xx]|LMMathExtension|r?txex|NewTXEX|ntxex|MathDesign-\S*Extension")
# The wide accents of those fonts (`\widehat`, `\widetilde`; codes 98 to 103), as a document without a map of its characters
# gives them, as the letters of these codes and as accents: a mark on a letter, which names a row of a table of estimates.
# LuaLaTeX writes a variation selector after the accent, for its width
_WIDE_ACCENTS = frozenset((*(f"(cid:{code})" for code in range(98, 104)), *"bcdefg", "\u0302", "\u0303", "\u02c6", "\u02dc"))
_VARIATION_SELECTORS = re.compile("[\ufe00-\ufe0f]")


@lru_cache(maxsize=1024)
def _draws_formula_letters(fontname: str) -> bool:
    """Whether the name of a font, after its subset prefix, starts with the name of a font of formulas (`_MATH_LETTER_FONT`)."""
    return bool(_MATH_LETTER_FONT.match(_SUBSET_PREFIX.sub("", fontname)))


@lru_cache(maxsize=1024)
def _draws_big_signs(fontname: str) -> bool:
    """Whether the name of a font, after its subset prefix, starts with the name of a font of large signs (`_BIG_SIGN_FONT`)."""
    return bool(_BIG_SIGN_FONT.match(_SUBSET_PREFIX.sub("", fontname)))


# What a formula written in LaTeX as one character (`_pdf_formulas`) is made of: words, large signs, other commands, letters, digits
_IN_A_FORMULA = re.compile(r"\\text\{[^}]*\}|(?P<big>\\(?:sum|prod|coprod|o?int|sqrt|big[a-z]+)(?![a-z]))|\\(?:math[a-z]+|frac|overline|operatorname)"
                           r"|(?P<letter>\\[A-Za-z]+|[A-Za-z])|(?P<digit>\d)")


def _letters_of(chars: list[dict]) -> tuple[int, int, int, int]:
    """The letters of a line's characters, how many of them a font of formulas draws (`_draws_formula_letters`) or are
    mathematical letters (U+1D400 to U+1D7FF, the italic and bold letters of the OpenType math fonts), its digits, and the
    large signs of a formula (`_draws_big_signs`), whatever character the document says they are, but for the accents of
    those fonts (`_WIDE_ACCENTS`), which count as nothing."""
    letters = math = digits = big = 0
    for char in chars:
        text = char.get("text", "")
        if _is_a_formula(text):
            kinds = Counter(found.lastgroup for found in _IN_A_FORMULA.finditer(text))
            letters, math = letters + kinds["letter"], math + kinds["letter"]
            digits, big = digits + kinds["digit"], big + kinds["big"]
            continue
        if _draws_big_signs(str(char.get("fontname", ""))):
            big += _VARIATION_SELECTORS.sub("", text) not in _WIDE_ACCENTS
            continue
        if text.isalpha():
            letters += 1
            math += "\U0001d400" <= text <= "\U0001d7ff" or _draws_formula_letters(str(char.get("fontname", "")))
        elif text.isdigit():
            digits += 1
    return letters, math, digits, big


def _original_lines_of(line: _Line) -> tuple[_Line, ...]:
    """The line, the line it was split from (`source`), the lines joined into it (`joined`) and the lines those were split
    from: every line of the body flow it stands for.

    A cell joined from pieces split from one line ('Dept' and '45,896' of a right-aligned cell beside a left-aligned one,
    which pdfminer read as one line) lists the pieces in `joined`, not their line: only the pieces were removed, so the
    line stayed in the body flow and its text came out twice (Pinned by:
    test_audit_pdf_tail.py::TestJoinedPiecesOfASplitLine)."""
    found = [line, *line.joined]
    return tuple(found + [original.source for original in found if original.source is not None])


@dataclass(slots=True)
class _Table:
    top: float
    text: str
    bottom: float
    x0: float
    x1: float
    # The cell text the table was built from (first row is the header row) and each column's horizontal range (x0, x1). Consulted
    # when repeating the header row on a table continued onto the next page (`_carry_table_headers`). An empty tuple for a table
    # whose column ranges could not be determined.
    rows: list[list[str]] = field(default_factory=list)
    spans: tuple[tuple[float, float], ...] = ()
    # Line pieces of each row of a borderless table. Used to re-fit a continued table to the columns of the previous table (an
    # empty list for a ruled table).
    lines: list[list[_Line]] = field(default_factory=list)
    # Cell boxes of a ruled table (x0, top, x1, bottom) and each row's vertical range (top, bottom). Consulted when placing a
    # picture inside a cell in that cell (`_place_images_in_cells`). An empty tuple if the number of row ranges does not match the
    # number of rows.
    cells: tuple[tuple[float, float, float, float], ...] = ()
    bands: tuple[tuple[float, float], ...] = ()
    # The cells that cover more than one row or column, as (row, column, rows, columns) in `rows`: the cell boxes of a ruled
    # table, when one of them covers more than one column (`_pdf_ruled_tables._merged_cells`), or the spans the tree of a
    # tagged table states (`_pdf_tagged_tables._trusted_cells`); the table is written with them while one still covers more
    # than one column (`_spanned_text`). `text` stays the table without them, which the page's characters are counted from.
    merges: tuple[tuple[int, int, int, int], ...] = ()
    # A ruled table whose two-level header was merged into its top row (`_merge_split_header`): that top row as it was
    # merged, then the two rows as they were found. `merges` are then in those two rows and the rows under the top one,
    # and the table is written with them while its top row is still the one merged (`_spanned_text`).
    unmerged_header: tuple[tuple[str, ...], ...] = ()
    # Top coordinate of each text line of a cell holding a picture (index into `cells`). If it matches the number of lines of the
    # cell text, the picture is placed between the lines at that height.
    cell_lines: dict[int, tuple[float, ...]] = field(default_factory=dict)
    # Ruled table continued from a ruled table on the previous page. The top row is a title only when it is a horizontally merged
    # cell (`_carry_table_headers`, `_table_text`).
    continued: bool = False
    # Columns of a ruled table whose bottom cell has no bottom border (a vertically merged cell split at the page end,
    # `_open_below_columns`). Its text is continued in the empty top cell of the next page's table (`_carry_open_cells`).
    open_below: tuple[int, ...] = ()
    # The columns are in the order the document states (the structure tree of a tagged PDF), not in that of the page.
    stated: bool = False
    # The table is read from right to left: `rows` and `spans` keep the order of the page, its text is written with the
    # rightmost column first (`_pdf_paragraphs._read_tables_from_the_right`, `_table_text`).
    from_the_right: bool = False
    # A displayed formula set in the fonts of formulas, found as a borderless table (`_pdf_aligned_tables._set_in_math_fonts`):
    # it keeps its place and its lines as a table does, and is written as its rows, one line each (`_formula_text`)
    formula: bool = False
    # The rows are told by the space between them, wider than between the lines of a cell (`_pdf_wrapped_rows`)
    rows_by_space: bool = False
    # The grid of the authors of a paper, found as a borderless table (`_pdf_author_grid._take_author_grids`): the lines
    # of each author, in the order of the authors. It keeps its place as a table does, has no `spans` and no `lines`,
    # and is written author by author (`_authors_text`)
    authors: tuple[tuple[str, ...], ...] = ()
    # Whether the frame of a ruled table is drawn on past the top of the page and past its bottom: a program that prints a web page
    # draws the whole table on each of its pages (`_pdf_striped_tables._drawn_past_the_page`, `_carry_table_headers`)
    drawn_on: tuple[bool, bool] = (False, False)
    # Whether its first row is set in another font than the other rows, as the names of the columns are on a web page
    names_in_their_font: bool = False
    # Whether its first row was read from the lines over it (`_pdf_names_over_cells`): it is no part of a table on the page before
    names_from_over_it: bool = False


@dataclass(frozen=True, slots=True)
class _ValueInPlace:
    """The value of a form field that is read where it stands on the page (`_pdf_form_drawing`)."""
    place: int   # in the `/Annots` of the page
    box: tuple[float, float, float, float]   # x0, top, x1, bottom
    value: str   # without its spaces
    text: str   # the line it would have in `_Page.form_values`


@dataclass(slots=True)
class _Page:
    number: int
    width: float
    height: float
    lines: list[_Line]
    tables: list[_Table]
    has_images: bool
    # Visible area (x0, top, x1, bottom) = MediaBox ∩ CropBox. Character and picture coordinates are relative to the MediaBox, but
    # pdfium draws only this area.
    view: tuple[float, float, float, float]
    # (x0, top, x1, bottom, original width in pixels / displayed width in pt)
    figures: list[tuple[float, float, float, float, float]] = field(default_factory=list)
    # The lines (by `id`) of the would-be headings that stand in a row of labels (`_pdf_paragraphs._label_runs`) or in a
    # chart (`drawings`), found by `_heading_levels` for `_render_page`
    labels: frozenset[int] = frozenset()
    # The listings of code on the page by their number: the lines each was read as and the lines made of them
    # (`_pdf_code._mark_code`), and the lines of the page before any was put in
    listings: dict[int, tuple[list[_Line], list[_Line]]] = field(default_factory=dict)
    lines_as_read: list[_Line] = field(default_factory=list)
    # The level of each heading whose section number gives its depth ('2.1' one below '2'), by the `id` of its first
    # line (`_pdf_paragraphs._levels_by_section_numbers`), found by `_heading_levels` for `_render_page`
    numbered_levels: dict[int, int] = field(default_factory=dict)
    # How many levels the headings of the outline stand under the depth it gives them: 1 where the title of the document
    # stands over the outline (`_pdf_paragraphs._levels_beside_the_outline`), found by `_heading_levels` for `_render_page`
    outline_shift: int = 0
    # The lines (by `id`) that are the numbered title of a section at the size of the text, each with its level
    # (`_pdf_paragraphs._numbered_lines`, found once for the document by `_heading_levels`: the numbers go on over pages).
    section_heads: dict[int, int] = field(default_factory=dict)
    # The ids of the first lines of titles in `section_heads` that are the whole of a paragraph of several lines
    # (`_pdf_skipped_sections`)
    whole_titles: set[int] = field(default_factory=set)
    # The names of sections in `section_heads` set smaller than the body, by the same ids (`_pdf_section_names`): not counted in `headings`
    small_names: set[int] = field(default_factory=set)
    # The letters that number slanted titles anywhere in a document whose sections have Roman numbers ('A.' and 'B.' under
    # 'II. MODEL', the style of the IEEE; `_letters_under_roman_numbers`). Empty in any other document
    section_letters: frozenset[str] = frozenset()
    # The headings `_render_page` wrote, and how many of them the bookmarks of the document name (`Extraction.headings_stated`)
    headings: int = 0
    headings_stated: int = 0
    # Has many curves that look like characters converted to outlines (_OUTLINE_MIN_POINTS).
    has_outlines: bool = False
    # Rows of letters drawn as outlines stand between the margins of a page with little text (`_pdf_figures._has_outlined_rows`).
    outlined_text: bool = False
    # Page read with pdfium's simple extraction. It has no line positions or font sizes, so it is left out of header removal and
    # line gap statistics.
    simple: bool = False
    # Separately placed text (_repair_placed_runs): the (real character width, space width) determined on this page. If they could
    # not be determined but a font looks like such text, pending — the page is read again once another page of the same document
    # yields the values.
    placement_fit: tuple[float, float] | None = None
    placement_pending: bool = False
    # Paragraphs read by turning text drawn rotated by 90 degrees within the page (an identifier in the margin, a table set
    # sideways). Left out of the body flow and the table and header checks and placed at the end of the page (_sideways_paragraphs).
    sideways: list[str] = field(default_factory=list)
    # Paragraphs of text set at any other angle, read along their own direction (`_tilted_paragraphs`) and written
    # after the sideways text. One that stands on many pages (a stamp across every page) is kept on the first
    # (`pdf._tilted_once`).
    tilted: list[str] = field(default_factory=list)
    # The first copy of the lines repeated on every page that say what the rest of the text does not, at the head and at the
    # foot of the page (`_pdf_margins._keep_the_first_copy`). Left out of the body flow like every repeated line, and written
    # before and after the text of the page.
    head_lines: list[str] = field(default_factory=list)
    foot_lines: list[str] = field(default_factory=list)
    # The names of the journals the page cites with a volume or a DOI (`_pdf_paper_title._journals_cited`)
    journals: frozenset[str] = frozenset()
    # Page of a document whose text layer does not hold the body (_untrusted_text_layer_pages). The whole page is handed over as
    # an image even though it has characters. So is a page that has lost its text (`lost_text`).
    text_untrusted: bool = False
    # Glyphs of the page its fonts give no Unicode for, and whether it has lost its text so (`_pdf_unmapped._unmapped_glyphs`).
    unmapped: int = 0
    lost_text: bool = False
    # Values entered into form fields ('field name: value' lines, _form_values). They are in the widget annotations, not the page
    # content, so they are placed separately at the end of the page.
    form_values: list[str] = field(default_factory=list)
    # The values of form fields read where they stand on the page instead (`_pdf_form_drawing`)
    values_in_place: list[_ValueInPlace] = field(default_factory=list)
    # The web links found on the page's lines as it was read: (text, address, x0, x1 of the text, top, bottom of its line)
    # (`_pdf_links._attach_links`), for the lines and tables made from those lines later
    link_entries: list[tuple[str, str, float, float, float, float]] = field(default_factory=list)
    # The struck-through texts of the page and where else they stand (`_pdf_strikes._attach_strikes`)
    strike_entries: list[tuple] = field(default_factory=list)
    # Visible area against which the margins of repeated lines are measured (_text_view). None means the whole page (rotated
    # pages, simple-extraction pages).
    text_view: tuple[float, float, float, float] | None = None
    # The characters in the cells of the page's ruled tables, counted by their size in half points (`_body_font_size`)
    cell_sizes: dict[float, int] = field(default_factory=dict)
    # Characters, and bold ones, of the body lines a price list took into a table (`_pdf_price_lists`): still body text
    # when the document is asked whether it sets its body in bold (`_bold_body`)
    listed_chars: tuple[int, int] = (0, 0)
    # Number of characters removed as hidden text (outside the visible area, size 0, copies, watermarks) on a page without a single
    # line. Decides whether to swap in pdfium's simple extraction.
    hidden_chars: int = 0
    # The letters of a pale slanted stamp that was left out of such a page (`_pdf_artifacts._stamped`)
    stamped: str = ""
    # Number of characters of the page that were drawn outside their clipping path and dropped as they were read
    # (`_pdf_pdfminer._outside_its_clip`), and of those nobody sees (`_pdf_unseen`): pdfium reads them, so they are not text
    # pdfminer missed.
    clipped_chars: int = 0
    # Whether text that cannot be seen on the page was left out (`_pdf_unseen`)
    has_unseen: bool = False
    # Page where most visible characters have zero width, so pdfminer cannot tell character order or spacing (_unmeasured).
    unmeasured: bool = False
    # Page with no text, pictures or vectors at all that has a content stream which failed to decode (_has_undecodable_contents).
    undecodable: bool = False
    # The words of the page and where they stand (`PagePicture.words`), kept under `ConvertOptions.page_pictures`
    words: tuple[tuple[str, float, float, float, float], ...] = ()
    # pdfium's number of the page (`_PdfiumPages`): None for pdfminer's number less one, -1 when pdfium must not open the page.
    pdfium_index: int | None = None
    # ids of the lines of columns of prose that were found as a borderless table and dropped (`_reads_as_prose_columns`). They
    # are not joined into one line per row as table-like rows (`_table_like_rows`), which would merge the columns line by line.
    prose_lines: set[int] = field(default_factory=set)
    # Thin horizontal ruling lines of the page (height, left end, right end; top → bottom, `_thin_rules`). Used to join the
    # multi-line header of a three-line table (`_join_ruled_header_lines`) and to cut a borderless table at its bottom border
    # (`_cut_at_closing_rule`).
    rules: list[tuple[float, float, float]] = field(default_factory=list)
    # Filled shapes of the size of a letter standing in the lines of text where no character stands
    # (`_pdf_artifacts._letter_shapes`): text the page draws as outlines, which is missing from what was read.
    letter_shapes: int = 0
    # The lines of the page are laid out from right to left (`_pdf_bidi._page_reading`).
    leftwards: bool = False
    # A sheet that holds two pages side by side, its lines put in the order of the two pages
    # (`_pdf_reading_order._two_pages_on_a_sheet`). `_read_alternating_sides_in_turn` leaves it alone.
    two_pages: bool = False
    # A page of vertical writing or with its text on its side, read turned (`_pdf_vertical._TurnedPage`,
    # `_pdf_sideways._SidewaysPage`): the visible area and the boxes
    # of `figures` on the page as it was, where the pictures are cut out. Everything else here is in the coordinates of the
    # turned page.
    before_turning: tuple[tuple[float, float, float, float], list[tuple[float, float, float, float]]] | None = None
    on_its_head: bool = False  # ... turned by half a circle: its margins and columns are those of a page as it is drawn
    # The tables the structure tree of a tagged PDF states on this page (`_pdf_tagged_tables._TaggedTable`), with the text and
    # the box of each cell. Made into tables where the page agrees with them (`_extract_tagged_tables`).
    tagged: list = field(default_factory=list)
    # Filled rectangles (top, bottom, left end, right end, `_shade_bands`). Used to join the wrapped line of a striped table's last
    # row to that row (`_table_runs`).
    bands: list[tuple[float, float, float, float]] = field(default_factory=list)
    # Vertical lines of the page (x, top, bottom; `_pdf_banded_tables._upright_rules`). A region between horizontal rules
    # that one of them stands in or beside is a box or a grid, not a table drawn with horizontal rules only.
    uprights: list[tuple[float, float, float]] = field(default_factory=list)
    # The curves and bent lines drawn on the page (`_pdf_drawings._open_strokes`). Labels they run between are those of a chart.
    strokes: list = field(default_factory=list)
    # The cells (x0, top, x1, bottom) of the charts and diagrams that were found as tables (`_pdf_drawings._is_drawing`)
    drawings: list[tuple[float, float, float, float]] = field(default_factory=list)
    # The embedded drawings (x0, top, x1, bottom) that the document calls a figure (`_pdf_drawings._named_figures`)
    named_figures: list[tuple[float, float, float, float]] = field(default_factory=list)
    # A '^' character is drawn on the page. The raised numbers of the line text are written with '^' (`_scripted_text`), so on
    # such a page a typed '^1' cannot be told from a raised 1 and footnotes are not linked (`_pdf_footnotes._link_footnotes`).
    literal_carets: bool = False
    # A raised number that the line texts do not show as raised: a raised or small digit `_scripted_text` left as plain text
    # (`_raised_digits_unshown`), or a digit clearly smaller than the other characters of the table cells or of the sideways text
    # (`_small_digits`). It could be the mark of a note that the body does not show, so footnotes are not linked
    # (`_pdf_footnotes._link_footnotes`).
    unshown_marks: bool = False


@dataclass(frozen=True, slots=True)
class _LineGap:
    """The usual gap between two lines of a paragraph ÷ the line height: of the document, and of a size (in half points) that is
    set wider (`_pdf_margins._typical_line_gap`)."""

    common: float
    of_size: dict[float, float]

    def allowed(self, size: float, height: float) -> float:
        """The widest gap (pt) under a line of this size and height that leaves the next one in its paragraph."""
        return height * (self.of_size.get(round(size * 2) / 2, self.common) or 0.5) * 1.5 + 1.0


@dataclass(slots=True)
class _Paragraph:
    lines: list[_Line] = field(default_factory=list)

    @property
    def top(self) -> float:
        return self.lines[0].top


def _fill_colour(colour: object) -> tuple[float, ...] | None:
    """A numeric fill colour as grey or RGB components (0–1; CMYK converted to RGB), or None for an unknown colour such as a
    pattern. pdfminer gives a DeviceGray colour ('0.85 g', '/DeviceGray cs 0.85 sc') as a bare number, the others as tuples:
    a grey fill tested as a tuple only was no shading, and a zebra table filled in grey fell apart into one table per shaded
    row (Pinned by: test_pdf_shaded_tables.py::TestShadedTables::test_zebra_rows_shaded_in_device_grey_stay_one_table)."""
    if isinstance(colour, (int, float)):
        colour = (colour,)
    if not isinstance(colour, (tuple, list)) or not colour or not all(isinstance(value, (int, float)) for value in colour):
        return None
    if len(colour) == 4:
        cyan, magenta, yellow, black = colour
        return tuple((1 - value) * (1 - black) for value in (cyan, magenta, yellow))
    return tuple(colour)


def _is_white(colour: object) -> bool:
    """Whether the fill colour is white or close to it (a numeric colour, `_fill_colour`, of `_FILL_WHITE_MIN` or more). An
    unknown colour such as a pattern is not white."""
    components = _fill_colour(colour)
    return components is not None and min(components) >= _FILL_WHITE_MIN


def _bbox(obj: dict) -> tuple[float, float, float, float]:
    return obj["x0"], obj["top"], obj["x1"], obj["bottom"]


def _is_shade(colour: object, white: float = _SHADE_WHITE_MIN) -> bool:
    """Whether a fill colour counts as cell shading: a numeric grey, RGB or CMYK colour (`_fill_colour`) that is not white
    (`white` or more in every part)."""
    components = _fill_colour(colour)
    return components is not None and min(components) < white


def _box_area(box: tuple[float, float, float, float]) -> float:
    return (box[2] - box[0]) * (box[3] - box[1])


def _encloses(outer: tuple[float, ...], inner: tuple[float, ...]) -> bool:
    return (outer[0] - 1 <= inner[0] and outer[1] - 1 <= inner[1]
            and inner[2] <= outer[2] + 1 and inner[3] <= outer[3] + 1)


# Scripts written without spaces between words: Han and kana, which break a line after any character, and Thai, Lao,
# Burmese and Khmer, which break it after a word
_BREAKS_ANYWHERE = re.compile("[\u3040-\u30ff\u3400-\u9fff]")
_UNSPACED = re.compile("[\u0e00-\u0eff\u1000-\u109f\u1780-\u17ff]")


def _runs_on(above: str, below: str) -> bool:
    """Whether the line `below` goes on from the line `above` with nothing between them: both in a script written
    without spaces between words, where a line is broken inside running text. Joined by a space as the lines of a cell
    are, '皮' and '膚の色' read '皮 膚の色'."""
    if not above or not below:
        return False
    return bool((_BREAKS_ANYWHERE.match(above[-1]) or _UNSPACED.match(above[-1]))
                and (_BREAKS_ANYWHERE.match(below[0]) or _UNSPACED.match(below[0])))


def _in_another_script(text: str) -> bool:
    """Whether a text holds a letter of a script other than the Latin one (Hangul, Han, kana, Devanagari, Thai, Arabic …):
    such text is set in a font of its own, whose letters stand at another height than the digits and Latin letters
    beside them."""
    return any(letter >= "\u0370" and letter.isalpha() for letter in text)


def _visual_rows(lines: list[_Line], staggered: bool = False) -> list[list[_Line]]:
    """Group line fragments at the same height into one row (top to bottom, left to right within a row). Same height =
    top coordinates within `_TABLE_ROW_TOLERANCE`.

    With `staggered`, a fragment whose top is out of step is also grouped if it has the same font size as the topmost
    fragment of the row and overlaps it vertically by at least `_SCRIPT_ROW_OVERLAP_RATIO` of the smaller line height — only
    between a fragment holding a letter of a script other than the Latin one and one that holds none (`_in_another_script`;
    asked for Hangul or Han only, the numbers beside the Hindi, Thai, Bengali, Tamil, Khmer, Burmese and Amharic cells of
    a table were rows of their own and the table of seven of the nineteen script twins was not found, Pinned by:
    test_pdf_scripts.py::TestTablesOfEveryScript). A generator that top-aligns table cells
    (LibreOffice) has a different ascent per font, so the baselines and glyph boxes of the Hangul cells and number
    cells of the same row were 4.5–5pt out of step (11pt font). Looking at the top alone, '사원' and '3,200,000'
    became different rows and the borderless table scattered column by column. Two consecutive lines do not overlap by
    as much as half even at 100% line spacing. Used only for the second search for borderless tables
    (`_aligned_table_runs`); without the character-type condition, staggered fragments of equations in a paper became
    a table (Pinned by: test_pdf.py::TestRepeatedMarginsAndBorderlessTables::
    test_borderless_table_row_is_grouped_when_fonts_put_the_cells_at_different_heights).
    """
    def same_row(first: _Line, line: _Line) -> bool:
        if abs(line.top - first.top) <= _TABLE_ROW_TOLERANCE:
            return True
        overlap = min(first.bottom, line.bottom) - line.top
        return (staggered and bool(first.size) and abs(first.size - line.size) <= 0.5
                and _in_another_script(first.text) != _in_another_script(line.text)
                and overlap >= min(first.height, line.height) * _SCRIPT_ROW_OVERLAP_RATIO)

    rows: list[list[_Line]] = []
    for line in sorted(lines, key=lambda line: (line.top, line.x0)):
        # A fragment at the height of one that joined the row out of step is in the row too: of two cells set in the
        # font of the script, the second overlapped the number that opens the row a hair less than the first
        if rows and (same_row(rows[-1][0], line) or (staggered and any(
                abs(line.top - member.top) <= _TABLE_ROW_TOLERANCE for member in rows[-1][1:]))):
            rows[-1].append(line)
        else:
            rows.append([line])
    return [sorted(row, key=lambda line: line.x0) for row in rows]


def _in_margin(line: _Line, page: _Page) -> bool:
    """Whether the line is in the top or bottom margin area of the page (`_MARGIN_RATIO` of the height of the visible
    area). A print PDF has more paper outside the trim line (CropBox), so measured by the paper height a footer inside
    the trim line fell outside the margin. When the visible area equals the paper, the result is the same as before."""
    _, top, _, bottom = page.text_view or (0.0, 0.0, page.width, page.height)
    band = (bottom - top) * _MARGIN_RATIO
    return line.bottom <= top + band or line.top >= bottom - band


class _BoxIndex:
    """An index of boxes (x0, top, x1, bottom) split into height bands. `holds(obj)` is equivalent to
    `_inside_any(obj, boxes)`.

    On a page with 7,500 cells every character scanned all the cells and one page took tens of seconds (Pinned by:
    test_pdf_resource_limits.py::TestManyCellsOnOnePage). Boxes taller than `_MAX_BANDS` bands (cells reaching far off
    the page) and boxes with non-finite coordinates are not put into bands and are always scanned — making bands for
    the full height of every cell made a 1.6KB PDF use 13GB (Pinned by: TestCellsReachingFarOffThePage)."""

    _BAND = 16.0
    _MAX_BANDS = 128  # 2,048pt — every cell inside a page fits into bands

    def __init__(self, boxes: list[tuple[float, float, float, float]]) -> None:
        self._bands: dict[int, list[tuple[float, float, float, float]]] = {}
        self._tall: list[tuple[float, float, float, float]] = []
        for box in boxes:
            if not (math.isfinite(box[1]) and math.isfinite(box[3])) or box[3] - box[1] > self._BAND * self._MAX_BANDS:
                self._tall.append(box)
                continue
            for band in range(math.floor(box[1] / self._BAND), math.floor(box[3] / self._BAND) + 1):
                self._bands.setdefault(band, []).append(box)

    def holds(self, obj: dict) -> bool:
        center_y = (obj["top"] + obj["bottom"]) / 2
        band = math.floor(center_y / self._BAND) if math.isfinite(center_y) else None
        return _inside_any(obj, self._bands.get(band, [])) or _inside_any(obj, self._tall)

    def near(self, box: tuple[float, float, float, float]) -> list[tuple[float, float, float, float]]:
        """The boxes that may overlap `box` vertically: those in the bands it covers and the tall ones, each once. Every box
        is returned when `box` itself is too tall for bands or not finite."""
        if not (math.isfinite(box[1]) and math.isfinite(box[3])) or box[3] - box[1] > self._BAND * self._MAX_BANDS:
            found = [other for boxes in self._bands.values() for other in boxes]
        else:
            found = [other for band in range(math.floor(box[1] / self._BAND), math.floor(box[3] / self._BAND) + 1)
                     for other in self._bands.get(band, ())]
        return list({id(other): other for other in [*found, *self._tall]}.values())


def _inside_any(obj: dict, boxes: list[tuple[float, float, float, float]]) -> bool:
    center_x = (obj["x0"] + obj["x1"]) / 2
    center_y = (obj["top"] + obj["bottom"]) / 2
    return any(x0 <= center_x <= x1 and top <= center_y <= bottom for x0, top, x1, bottom in boxes)


class _PointGrid:
    """Items by the 64pt grid cell of one point of theirs (`point(item)` gives its x and y). `within(x0, top, x1, bottom)`
    gives every item whose point lies in that closed rectangle, and some others besides: the caller applies its own exact
    test, so only whether an item is given matters, not the order. Items whose point is not a finite number are always
    given, and so is every item for a rectangle with a side that is not finite, that is turned inside out or that spans more
    than `_MAX_CELLS` grid cells. Flooring a coordinate divided by the cell size keeps the order of coordinates, so the
    cells searched hold every point in the rectangle.

    A picture in each cell of a ruled grid had every cell scan all the characters of the page, and every check box all the
    characters of its page (Pinned by: test_pdf_images.py::TestManyPicturesInRuledCells,
    test_audit_pdf_head.py::TestManySquaresOnOnePage::test_marks_are_those_of_scanning_every_character_and_line)."""

    _CELL = 64.0
    _MAX_CELLS = 4096

    def __init__(self, items: list, point: Callable[[object], tuple[float, float]]) -> None:
        self._items = items
        self._cells: dict[tuple[int, int], list] = {}
        self._odd: list = []
        for item in items:
            x, y = point(item)
            if math.isfinite(x) and math.isfinite(y):
                self._cells.setdefault((math.floor(x / self._CELL), math.floor(y / self._CELL)), []).append(item)
            else:
                self._odd.append(item)

    def within(self, x0: float, top: float, x1: float, bottom: float) -> list:
        if not all(math.isfinite(value) for value in (x0, top, x1, bottom)) or x1 < x0 or bottom < top:
            return self._items
        first_column, last_column = math.floor(x0 / self._CELL), math.floor(x1 / self._CELL)
        first_row, last_row = math.floor(top / self._CELL), math.floor(bottom / self._CELL)
        # Counted as integers: `len()` of a range of more than `sys.maxsize` cells (a cell 1e21pt wide) raised OverflowError
        # and rejected the document (Pinned by: test_pdf_images.py::TestManyPicturesInRuledCells::test_huge_cell_is_read)
        if (last_column - first_column + 1) * (last_row - first_row + 1) > self._MAX_CELLS:
            return self._items
        columns, rows = range(first_column, last_column + 1), range(first_row, last_row + 1)
        return [*self._odd, *(item for column in columns for row in rows for item in self._cells.get((column, row), ()))]


def _info_text(value: bytes) -> str:
    """Decode the bytes of a document information string. The standard is UTF-16BE (BOM) or PDFDocEncoding, but some
    generators write a Korean title as raw UTF-8 or CP949 bytes, which read as PDFDocEncoding became 'íŁœê¸• ì€œëª©'
    (Pinned by: test_pdf.py::TestInfoStrings). If there are high bytes, strict UTF-8 and then strict EUC-KR yielding
    Hangul are tried in that order, and if neither works it is PDFDocEncoding. Latin PDFDocEncoding text almost always
    fails both decodings (a space after 'é', etc.). Accepting the CP949 extension characters as well turned 'Opiełka'
    (ł = 0x9B) into 'Opie쌽a'."""
    if value.startswith((b"\xfe\xff", b"\xff\xfe")):
        return value.decode("utf-16", errors="replace")
    if value.startswith(b"\xef\xbb\xbf"):
        return value[3:].decode("utf-8", errors="replace")  # UTF-8 of PDF 2.0
    if any(byte >= 0x80 for byte in value):
        for encoding in ("utf-8", "euc_kr"):
            try:
                text = value.decode(encoding)
            except UnicodeDecodeError:
                continue
            if encoding == "utf-8" or any("가" <= char <= "힣" for char in text):
                return text
    return decode_text(value)


# Table finder settings. By default pdfplumber discards lines shorter than 1pt before joining them. A dotted cell border is drawn
# as hundreds of short 0.4pt lines, so left as is the border disappeared and cells merged (23 names crowded into one cell, and
# values and rows went out of step). If they are not discarded, joining (default 3pt) turns the dotted line into one line.
_TABLE_SETTINGS = {"edge_min_length_prefilter": 0}


def _text_by_middle(page: object) -> tuple[list[float], list[dict]]:
    """The page's non-blank characters in order of their vertical middle (page order where the middles are equal), as (list of
    middles, list of characters). Built once per page (`_closed_at_open_ends`, `_join_soft_wraps`). A character whose middle
    is not a number is inside no box and is left out."""
    def build() -> tuple[list[float], list[dict]]:
        placed = [((char["top"] + char["bottom"]) / 2, char) for char in page.chars if char["text"].strip()]
        ordered = sorted((item for item in placed if item[0] == item[0]), key=lambda item: item[0])
        return [middle for middle, _ in ordered], [char for _, char in ordered]

    return _page_index(page, "text", build)


def _page_index(page: object, name: str, build: Callable[[], object]) -> object:
    """The list `name` of the page, built with `build` the first time it is asked for (`_verticals_by_x`, `_text_by_middle`,
    `_sideways_by_middle`). The lists are kept on the page object together with the page's objects they were built from: a
    page that has been read again (`page.close()` releases its objects) gets new lists. `_real_tables` drops them when it is
    done (`_dropping_page_indexes`)."""
    held = page.__dict__.get("_page_indexes")
    if held is None or held[0] is not page.objects:
        held = page.__dict__["_page_indexes"] = (page.objects, {})
    if name not in held[1]:
        held[1][name] = build()
    return held[1][name]


class _ObjectBands:
    """The page's objects of every kind by 64pt height band (`_cropped`). `overlapping(box)` gives, per kind and in page
    order, every object that can overlap the box vertically: those in the bands the box covers, and those taller than
    `_MAX_BANDS` bands, turned inside out or with a top or bottom that is not finite, which are always given. None for a box
    whose top or bottom is not finite, that is turned inside out or that covers more than `_MAX_BOX_BANDS` bands."""

    _BAND = 64.0
    _MAX_BANDS = 128
    _MAX_BOX_BANDS = 4096

    def __init__(self, objects: dict[str, list[dict]]) -> None:
        self._objects = objects
        self._bands: dict[str, dict[int, list[int]]] = {}
        self._always: dict[str, list[int]] = {}
        for kind, items in objects.items():
            bands, always = self._bands.setdefault(kind, {}), self._always.setdefault(kind, [])
            for position, obj in enumerate(items):
                top, bottom = obj["top"], obj["bottom"]
                if not (math.isfinite(top) and math.isfinite(bottom)) or top > bottom or bottom - top > self._BAND * self._MAX_BANDS:
                    always.append(position)
                    continue
                for band in range(math.floor(top / self._BAND), math.floor(bottom / self._BAND) + 1):
                    bands.setdefault(band, []).append(position)

    def overlapping(self, box: tuple[float, float, float, float]) -> dict[str, list[dict]] | None:
        top, bottom = box[1], box[3]
        if not (math.isfinite(top) and math.isfinite(bottom)) or top > bottom:
            return None
        first, last = math.floor(top / self._BAND), math.floor(bottom / self._BAND)
        if last - first + 1 > self._MAX_BOX_BANDS:  # counted as integers, as in `_PointGrid.within`
            return None
        covered = range(first, last + 1)
        found = {}
        for kind, items in self._objects.items():
            bands = self._bands[kind]
            positions = {*self._always[kind], *(position for band in covered for position in bands.get(band, ()))}
            found[kind] = [items[position] for position in sorted(positions)]
        return found


def _region_on_page(page: object, left: float, top: float, right: float,
                    bottom: float) -> tuple[float, float, float, float] | None:
    """The region (left, top, right, bottom) grown by 1pt on every side and cut to the page's box, the box a table is searched
    again in. None when no part of the region with an area lies on the page: its cut box would be turned inside out (or not a
    number), and pdfplumber's crop raises on it. Characters of a page turned with /Rotate are not filtered to the visible area
    (`_text_view`), so rules and text drawn past the page edge make tables that lie wholly off the page; one such table made the
    crop raise and the whole document fail as corrupted, every page lost (Pinned by: test_pdf_rotated_pages.py::
    TestTablesOffThePage)."""
    page_left, page_top, page_right, page_bottom = page.bbox
    box = (max(left - 1, page_left), max(top - 1, page_top), min(right + 1, page_right), min(bottom + 1, page_bottom))
    if not (box[0] < box[2] and box[1] < box[3]):
        return None
    return box


def _cropped(page: object, box: tuple[float, float, float, float]) -> object:
    """The page cropped to `box` for a table to be searched again in it (`_crop_for_table_search`), cropped from a
    page holding only the objects that can overlap the box (`_ObjectBands`, built once per page as one of the page's lists
    for its tables, `_page_index`). The crop keeps only objects overlapping the box, in page order; the objects left out
    overlap it nowhere, so the cropped page holds the same objects in the same order. A table grown from shaded bands
    cropped the whole page once per table, so a page of 400 separate shaded tables took 14 seconds (Pinned by:
    test_pdf_shaded_tables.py::TestManySeparateShadedTables::test_cropped_page_holds_the_objects_of_a_crop_of_the_whole_page,
    test_many_shaded_tables_take_linear_time)."""
    near = _page_index(page, "object_bands", lambda: _ObjectBands(page.objects)).overlapping(box)
    if near is None:
        return _crop_for_table_search(page, box)
    subset = page.filter(lambda obj: True)
    subset._objects = near  # as pdfplumber's own `dedupe_chars` hands a derived page its objects (RELIED_ON of test_library_patches.py)
    return _crop_for_table_search(subset, box)


def _crop_for_table_search(page: object, box: tuple[float, float, float, float]) -> object:
    """`page.crop(box)`, except that a character whose vertical centre lies above or below the box is kept whole instead of
    being clipped to it. Everything else is clipped as pdfplumber clips it: the rules, rectangles and curves the table finder
    needs, and the characters on the rows of the box.

    Clipping a character that crosses the top or bottom of the box moves its centre into the box. A caption set tight above a
    table (its box, not its glyph, across the top rule or the shading) then had its centre inside the top cell of the table
    found again, so the cell took its text, while the body, which tells cell text from body text by the centre of the
    character as it is on the page (`_BoxIndex.holds`), kept it as well: the line came out twice (Pinned by:
    test_pdf.py::TestTextTightAgainstATable). Kept whole, it stays on its own line above the table, as the body sees it.
    A character crossing a side of the box is still clipped (deliberate): it is part of a word whose other characters are in
    the edge cell, which the body leaves out as a fragment of cell text (`_part_outside_cells`), so the cell is where it is
    read. Keeping every character whole, or only those whose centre lies in the box, lost that part of the word ('W' of
    'Word10'; 21 more words lost over 200 random documents of the word fuzz test) (Pinned by:
    test_pdf.py::TestTextTightAgainstATable::test_word_across_the_side_of_an_open_sided_table_stays_whole)."""
    top, bottom = box[1], box[3]

    def crop(objects: list[dict], _: tuple) -> list[dict]:
        kept = []
        for obj in objects:
            if obj.get("object_type") == "char" and not top <= (obj["top"] + obj["bottom"]) / 2 <= bottom:
                if get_bbox_overlap(obj_to_bbox(obj), box) is not None:
                    kept.append(obj)
            elif (clipped := clip_obj(obj, box)) is not None:
                kept.append(clipped)
        return kept

    return CroppedPage(page, box, crop_fn=crop)


_TABLE_MIN_ROWS = 3
_TABLE_MIN_COLUMNS = 3


# Gap for a line to count as wrapped cell text in a borderless table (_continues_cell): at most this multiple of this table's gap
# between rows, and narrower than the row gap by at least this multiple of the line height. Line spacing inside a cell is clearly
# narrower than row spacing. The staggered lines of a list with tightly packed rows (2pt gap) are not wrapped lines.
_WRAP_GAP_RATIO = 0.6
# The 'narrower by at least this multiple of the line height' side of the condition above. In a Chrome table (4px cell padding) the
# gap between rows is 12.7pt at a 12pt line height and the gap of a wrapped line 6pt, so the difference (6.7pt) fell short of 0.6×
# (7.2pt) and the wrapped line became a row of its own (Pinned by: test_pdf_table_columns.py::TestWideWrappedFirstColumn).
# For a list with a 2pt gap the difference is far below even 0.5×, so it is still filtered out.
_WRAP_GAP_MIN_RATIO = 0.5
