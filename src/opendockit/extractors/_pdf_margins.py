"""What repeats on every page: headers, footers, page numbers and side captions, found by comparing the edge rows of the
pages, and the body font size and line gap of the document.
"""

from collections import Counter, defaultdict
from collections.abc import Iterator
from copy import copy
from dataclasses import dataclass
from itertools import count, pairwise
import math
import re

from opendockit._compat import sum
from opendockit.extractors._pdf_aligned_tables import _aligned_table_runs
from opendockit.extractors._pdf_footnotes import _TYPED_RULE, _note_start
from opendockit.extractors._pdf_formula_text import _goes_on_small
from opendockit.extractors._pdf_label_values import _label_value_rows
from opendockit.extractors._pdf_model import (
    _CAPTION_GAP_RATIO,
    _DIGITS,
    _HEADING_MIN_RATIO,
    _HEADING_SIZE_RATIO,
    _MARGIN_RATIO,
    _REPEAT_RATIO,
    _SIDE_REPEAT_RATIO,
    _TABLE_ROW_TOLERANCE,
    _in_margin,
    _Line,
    _LineGap,
    _original_lines_of,
    _Page,
    _Table,
    _visual_rows,
)
from opendockit.extractors._pdf_running_heads import _RUN_PAGES, _RUN_STEP, _heads_of_chapters, _names_the_chapter, _Row
from opendockit.markdown import solid_length


# Piece that looks like a page number ("3", "- 3 -", "3 / 10", "Page 3", "3쪽"). For a margin line with several pieces at the same
# height, only the digits of this piece are ignored; the rest must match character for character to count as a repeat.
# Each optional part carries the white space after it, so no two runs of optional white space are neighbours: with
# `\s*(?:/…)?\s*(?:쪽|페이지)?\s*`, a digit followed by a long run of white space and then anything else was tried in every way
# of sharing the white space out (cubic). The texts matched are the same (Pinned by: test_audit_pdf_tail.py::TestPageNumberShape).
_PAGE_NUMBER = re.compile(r"^[-–(\[]?\s*(?:(?:page|p\.)\s*)?\d{1,4}\s*(?:/\s*\d{1,4}\s*)?(?:(?:쪽|페이지)\s*)?[-–)\]]?$", re.IGNORECASE)
# A page number in roman numerals, as front matter is numbered ('iii', '- iv -', 'Page xii'): a valid numeral from 1 to 399 in
# one case (no 'd' or 'm', so that words such as 'mix' or 'dim' are not one), with what `_PAGE_NUMBER` allows around a number.
# The shape alone is no evidence: 'X', 'V', 'L', '(i)' are marks, grades, sizes and clause markers far more often than bare digits
# are, so a piece of this shape is a page number only where it counts on with the pages (`_counting_roman_numerals`)
_ROMAN_PAGE_NUMBER = re.compile(r"^[-–(\[]?\s*(?:(?:[Pp]age|PAGE|[Pp]\.)\s*)?((?=[ivxlc]+\b)c{0,3}(?:xc|xl|l?x{0,3})(?:ix|iv|v?i{0,3})"
                                r"|(?=[IVXLC]+\b)C{0,3}(?:XC|XL|L?X{0,3})(?:IX|IV|V?I{0,3}))\s*[-–)\]]?$")
# Token that can be a page number (_page_number_blind): without its digits only punctuation, a page word or a single Latin letter
# remains ('3', '3/10', '3쪽', 'p.3', '2024-01-05', 'A-1'). A value with a unit ('12건') is not one.
_PAGE_WORDS = frozenset({"page", "p", "pp", "of", "쪽", "페이지", "면", "頁"})
# The words a page count is written with besides those ('Page 3 of 10 pages', '총 5쪽 중 3쪽', `_is_page_count`)
_PAGE_COUNT_WORDS = _PAGE_WORDS | {"pages", "총", "중"} | {
    # 'Seite 2/6', 'Página 3', 'Pagina 3', 'Strona 3', 'Sida 3', 'Blz. 3', 'Стр. 3': a questionnaire kept 'Seite 2/6' beside
    # its order line at the foot of every page (Pinned by: test_pdf_page_numbers.py::TestPageCountsInOtherLanguages)
    "seite", "seiten", "página", "páginas", "pagina", "pagine", "pág", "pag", "strona", "strony", "sida", "blz", "sayfa",
    "стр", "страница"}
# The word between the number of a page and the number of pages in those languages ('3 de 10', '3 von 10', '3 sur 10',
# '3 di 10', '3 van 10', '3 av 10', '3 из 10'): a page count only between two numbers, the second no smaller than the first
# and of three digits at most. By itself each is a word of dates and values ('Di 12' is a Tuesday, 'van 2020', 'de 37'),
# and counted like 'of' it took the dates out of the foot of a weekly report
# (Pinned by: test_pdf_page_numbers.py::TestPageCountsInOtherLanguages::test_a_word_for_of_names_a_count_only_between_two_numbers)
_PAGE_OF_WORDS = frozenset({"de", "von", "sur", "di", "van", "av", "из"})
_PAGE_TOTAL_DIGITS = 3
# A page number proven by its counting (`_remove_counted_page_numbers`): on this many pages at least, and at one height of
# the page within this share of the page height
_COUNTED_PAGES_MIN = 4
_COUNTED_HEIGHT_TOLERANCE = 0.02
# ... in the top or the bottom of the page: this share of its height from either end (the margin band is `_MARGIN_RATIO`, 0.1)
_COUNTED_BAND = 0.15
# ... and one of this many pieces of its row at most (a row of thousands of numbers is no place for a page number)
_COUNTED_ROW_PIECES = 4
# The values of the roman numeral letters (`_roman_value`)
_ROMAN_VALUES = {"i": 1, "v": 5, "x": 10, "l": 50, "c": 100}
# Roman numerals count on with the pages when at least `_ROMAN_RUN` of one shape, each at most `_ROMAN_PAGE_REACH` pages from
# the next, are their page number plus one offset (`_counting_roman_numerals`). A reach of 2 lets numbers printed on one side of
# the page only ('i', 'iii', 'v') count; a run of 3 keeps marks that only alternate ('(i)', '(ii)', '(i)') out
_ROMAN_PAGE_REACH = 2
_ROMAN_RUN = 3
# A list or clause number stands at the start of its line right before its text; a page number stands at the outer edge or the
# centre, away from the running head. A roman numeral beside other text is taken on its own only when no fragment of its row
# starts within this share of the page width to its right (`_stands_apart`)
_PAGE_NUMBER_APART = 0.25
# Token that is a value, not a page number: a thousands comma ('3,450,000'), a percent or currency sign, a decimal joining two
# digit groups with one dot ('6.8'). A date written with dots ('2024.01.05') has three digit groups and is not a decimal.
_VALUE_TOKEN = re.compile(r"\d,\d{3}(?!\d)|[%‰₩$€£¥]|^\D*\d+\.\d+\D*$")
_NON_WORD = re.compile(r"[\W_]+")
# How much larger than its running head the title of a document is set at least (`_spare_the_titles`)
_TITLE_OVER_ITS_COPIES = 1.2
_SAME_SIZE = 0.5   # points between two lines of one size, at most
# A word of a repeated line (`_keep_the_first_copy`): two letters or digits or more of any script. A number is one, so that a
# case number or the number of a form can be what a line alone says
_WORD = re.compile(r"[^\W_]{2,}")
# A number written in parts ('4711/22', '01/23/2017', 'OSP-0499-10', '3331-7800'): four digits or more, with a mark between two
# letters or digits. It says something as a whole (`_identifiers`)
# (each run is taken whole from its first character: a word of a million letters is looked at once)
_IN_PARTS = re.compile(r"(?<![^\W_])[^\W_]++(?:[-/.:][^\W_]++)++")
_IDENTIFIER_DIGITS = 4
_IDENTIFIERS_MAX = 64   # of a document that are looked for in its text
# Tokens of a piece set beside its copies (`_Piece.set_beside`): a longer piece says nothing
_COUNTED_TOKENS = 64
# A word of a repeated line is held by the text left also where it stands inside a longer word for a reason of the language,
# and not by chance (`_keep_the_first_copy`): as the start of a word with an ending of `_ENDING` characters at most, when it
# has `_STEM` characters ('Hafenbericht' in 'Hafenberichts') or is Hangul, whose endings run to `_HANGUL_ENDING` syllables
# ('사업계획서' in '사업계획서에서는'); anywhere, when its script is written without spaces (`_UNSPACED`: '年度报告' in
# '本年度报告显示'), for `_UNSPACED_WORDS` words at most, each being looked for in every word of such a script. Looked for
# anywhere in every script, 'multi' was found in 'multiple' and 'li' in most words, and titles that say something went
_UNSPACED = re.compile(r"[\u3040-\u30ff\u3400-\u9fff\uf900-\ufaff]")
_HANGUL = re.compile(r"[\uac00-\ud7a3]")
_STEM = 5
_ENDING = 2
_HANGUL_ENDING = 4
_UNSPACED_WORDS = 64
# A word of letters: a piece that holds none (a date, a telephone number) says nothing by itself (`_Piece.says`)
_LETTERS = re.compile(r"[^\W\d_]{2,}")
_COUNTED_TOKENS = 64
_TOKEN = re.compile(r"\S+")


# When a row shaped like the margin row also appears this many times at the same position in the body of the same page, it is a
# column's values, not a header or footer.
_DATA_REPEATS = 2
# A line the document marks as no part of its content (`/Artifact`: a header, a footer, a page number) is a repeated line
# when it stands on this many pages, wherever on the page; and only on a page where such lines hold less than one part in
# `_MARKED_SHARE_MAX` of the characters (`_marked_lines`).
_MARKED_PAGES_MIN = 2
_MARKED_SHARE_MAX = 2
# Marked rows are one block when each starts within this many line heights under the one before (`_marked_blocks`)
_MARKED_BLOCK_GAP = 1.0


# The lines of a title that is all the text a document has outside its ruled tables (`_body_font_size`)
_TITLE_LINES_MAX = 2
# A size larger than the most frequent one that sets the text of a document (`_size_of_the_text`): its paragraphs of
# `_TEXT_LINES_MIN` lines or more, of `_TEXT_LINE_CHARS` characters on average, stand on `_TEXT_PAGES_MIN` pages and hold
# `_TEXT_SHARE_MIN` of the characters
_TEXT_LINES_MIN = 4
_TEXT_LINE_CHARS = 30
_TEXT_PAGES_MIN = 3
_TEXT_SHARE_MIN = 0.2
# The line gap of one size (`_typical_line_gap`) is known from so many lines that go on, with so much of them at one gap
_GOING_ON_MIN = 20
_GOING_ON_SHARE = 1 / 3
# A text set wider than its document (`_mark_texts_set_wider`): no further apart than so many heights, its lines in step within this
# share of the size, and so many of them seen to go on in small letters
_SET_WIDER_MAX = 1.2
_IN_STEP = 0.08
_SEEN_TO_GO_ON = 2
# The widest gap a sentence goes on over, in line heights; the least width of a full line and how far apart two lines of a
# column start at most, in text sizes; and how many other lines show the edge they run to
_WIDER_GAP_MAX = 0.75
_FULL_LINE_MIN = 15.0
_SAME_LEFT = 0.5
_LINES_AT_THE_EDGE = 3
_AN_ADDRESS = re.compile(r"\S*(?:@|://|[^\W_]\.[^\W_])")  # 'www.example.org' under the address of an office: its own line
_AN_ITEM = re.compile(r"\s*(?:\(?(?:[A-Za-z]|\d{1,3}|[ivxIVX]{1,5})[.)]|\d{1,3}(?:\.\d{1,3})+\.?|\[\d{1,3}\]|[A-Z]:|o"
                      r"|[\u2022\u25cf\u25cb\u25e6\u25aa\u25ab\u25a0\u25a1\u25c6\u25c7\u25ba\u25b6\u27a2\u27a4\u2713\u2714*\u2013\u2014-])\s"
                      r"|\s*[\u2460-\u24ff]")
_A_PART = re.compile(r"\s*[A-Z][a-z]+ \d{1,3}\b")  # "Article 2", "Step 3": an item after the end of a sentence
_INDENT_MAX = 4.0  # sizes


def _body_font_size(pages: list[_Page]) -> float:
    """Body font size of the document = the most frequent size of its lines weighted by character count (0.5pt steps).

    The lines are the text outside ruled tables. Where the most frequent size of the lines is also their largest, is the
    size of no more than `_TITLE_LINES_MAX` lines of the whole document, each standing over a ruled table of its page,
    and the cells of the ruled tables hold more characters in their most frequent size, a smaller one, than those lines
    do, that smaller size is the body: on a slide, a form or a list whose text stands in a ruled table the lines left
    are its title, which was the body by this count and so no heading.

    Deliberate: the cells do not count otherwise. Counted always, a report whose tables hold more characters than its
    paragraphs took the size of its tables for the body and its paragraphs' short lines for headings (the heading score
    of the Korean development documents fell from 0.84 to 0.80). Counted wherever the lines have nothing larger than
    their body, a report with bold headings at the size of its text, a letter and an invoice, each with tables in
    smaller print, got a heading for every short line, and a page number or a source note that was the only line under a
    table became one (an independent review; docs/decisions/pdf.md.
    Pinned by: test_pdf_rules_off_axis.py::TestBodySizeOfAPageThatIsATable).

    A larger size that sets paragraphs on several pages is the body before the most frequent one (`_size_of_the_text`)."""
    weights: Counter[float] = Counter()
    cells: Counter[float] = Counter()
    for page in pages:
        cells.update(page.cell_sizes)
        for line in page.lines:
            if line.size:
                weights[round(line.size * 2) / 2] += len(line.text)
    if not weights:
        return 0.0
    body, count = weights.most_common(1)[0]
    if body >= max(weights) and cells:
        size, held = cells.most_common(1)[0]
        titles = [(page, line) for page in pages for line in page.lines if line.size and round(line.size * 2) / 2 == body]
        if (size < body and held > count and len(titles) <= _TITLE_LINES_MAX
                and all(any(table.top >= line.bottom - 1 for table in page.tables) for page, line in titles)):
            return size
    return _size_of_the_text(pages, body, weights.total()) or body


def _size_of_the_text(pages: list[_Page], body: float, characters: int) -> float | None:
    """The size, large enough to be that of a heading over `body`, that sets the text of the document all the same: paragraphs
    of it stand on several pages that hold more of it than of any other size (an introduction in larger print over the columns of
    a magazine does not), and hold a good part of the characters. None when there is no such size.

    Deliberate: a paper whose appendix prints its prompts and listings holds more characters in their small print than in its
    text. That print was the body, and each line of the text that stood by itself was a heading: 230 headings for 48 (Pinned
    by: test_pdf_text_and_small_print.py)."""
    held: Counter[float] = Counter()
    on: dict[float, set[int]] = {}
    for page in pages:
        sizes_here: Counter[float] = Counter()
        for line in page.lines:
            sizes_here[round(line.size * 2) / 2] += len(line.text)
        for paragraph in _runs_of_text(page.lines):
            size = round(paragraph[0].size * 2) / 2
            held[size] += sum(len(line.text) for line in paragraph)
            if sizes_here[size] == max(sizes_here.values()):
                on.setdefault(size, set()).add(page.number)
    sizes = [size for size, count in held.items() if size >= body * _HEADING_SIZE_RATIO and len(on.get(size, ())) >= _TEXT_PAGES_MIN
             and count >= characters * _TEXT_SHARE_MIN]
    return max(sizes, key=lambda size: held[size], default=None)


def _runs_of_text(lines: list[_Line]) -> Iterator[list[_Line]]:
    """The lines that follow one another at one size as those of a paragraph do, none of them bold."""
    run: list[_Line] = []
    for line in (*lines, None):
        if (run and line is not None and not line.bold and abs(line.size - run[-1].size) < 0.3
                and -2 <= line.top - run[-1].bottom < line.height * 1.2):
            run.append(line)
            continue
        if len(run) >= _TEXT_LINES_MIN and sum(len(one.text) for one in run) >= _TEXT_LINE_CHARS * len(run):
            yield run
        run = [line] if line is not None and line.size and not line.bold else []


def _typical_line_gap(pages: list[_Page]) -> _LineGap:
    """Typical line gap of the document = the most frequent value of (gap between consecutive lines of the same font
    size ÷ line height) (0.05 steps).

    Measuring as a ratio of the height lets the line spacing of headings (large font) and of body text be judged by
    one criterion.

    A document may set two texts: a paper its own, and prompts and listings in small print closer together. By the gap of
    the small print, where that is the more frequent, the paragraphs of the text came apart at every line. A size has a gap of
    its own where the common one would take its lines apart (`_LineGap.allowed`) and it is seen between lines that surely go
    on, a full line and one that starts with a small letter. Any two lines, or a narrower gap:
    the entries of a list of figures were joined, and the lines of a
    title and the values of a table came apart (Pinned by: test_pdf_text_and_small_print.py).
    """
    ratios: Counter[float] = Counter()
    going_on: dict[float, Counter[float]] = {}
    for page in (page for page in pages if not page.simple):
        for previous, line in zip(page.lines, page.lines[1:], strict=False):
            gap = line.top - previous.bottom
            same_size = abs(previous.size - line.size) <= 0.1 * max(previous.size, line.size, 1.0)
            if same_size and 0 <= gap <= previous.height * 1.5:
                ratio = round(gap / previous.height * 20) / 20
                ratios[ratio] += 1
                if line.text[:1].islower() and len(previous.text) >= _TEXT_LINE_CHARS:
                    going_on.setdefault(round(line.size * 2) / 2, Counter())[ratio] += 1
    common = ratios.most_common(1)[0][0] if ratios else 0.0
    of_size = {}
    for size, counted in going_on.items():
        gap, times = counted.most_common(1)[0]
        apart = gap * size > _LineGap(common, {}).allowed(size, size)
        if apart and times >= _GOING_ON_MIN and times >= counted.total() * _GOING_ON_SHARE:
            of_size[size] = gap
    return _LineGap(common, of_size)


def _mark_texts_set_wider(pages: list[_Page], line_gap: _LineGap, body_size: float) -> None:
    """Marks the lines that go on with the line above them (`_Line.goes_on`) in a text set wider than the rest of its document.

    The line gap is measured once for the document (`_typical_line_gap`), and for a size with many such lines. One letter, notice or
    article of a newsletter set wider than the others came out as a paragraph for each line. The lines of a title, larger than the
    body or bold, stay as they were, and an item of a list is a paragraph of its own (Pinned by:
    test_pdf_text_and_small_print.py::TestATextSetWiderThanItsDocument)."""
    for page in (page for page in pages if not page.simple):
        run: list[_Line] = []
        for line in (*page.lines, None):
            if run and line is not None and _in_step(run, line):
                run.append(line)
                continue
            if (len(run) > _SEEN_TO_GO_ON and not run[0].bold and run[0].size < body_size * _HEADING_SIZE_RATIO
                    and run[1].top - run[0].bottom > line_gap.allowed(run[0].size, run[0].height) and _is_running_text(run)):
                for above, below in pairwise(run):
                    # under a numbered line only what surely goes on in it: the line may be a title
                    below.goes_on = (not _AN_ITEM.match(below.text) and (not _AN_ITEM.match(above.text) or _goes_on_small(below.text))
                                     and not (_A_PART.match(below.text) and above.text.rstrip()[-1:] in ".;:"))
            # (the last line of a run may be the first of the next, at another gap)
            run = [] if line is None else [run[-1], line] if run and _in_step(run[-1:], line) else [line]


def _mark_sentences_over_wider_gaps(pages: list[_Page], line_gap: _LineGap, body_size: float) -> None:
    """Marks the line a sentence of running text goes on in (`_Line.goes_on`) over a gap a little wider than usual.

    A formula in a line moves the next one away by a few tenths of a point more than lines of a paragraph are apart, and
    the sentence was cut into two paragraphs. The line above ends in a small letter or a comma and is a full one: it runs
    to an edge that other lines of its column run to as well, so that the first word of the next line, which begins with
    a small letter at the same left edge, had no room in it (`_is_full`).

    Deliberate: a title (larger than the body, or bold) is left as it is, since how many lines it has decides whether it
    is one, and so are an item of a list and a line that
    opens with an address. Entries in small letters, one a line, end and begin like a sentence, but at
    no common edge (Pinned by: test_pdf_text_and_small_print.py::TestASentenceOverAWiderGap)."""
    for page in (page for page in pages if not page.simple):
        for above, below in pairwise(page.lines):
            size = above.size
            if (not size or abs(size - below.size) > 0.3 or above.bold or below.bold or size >= body_size * _HEADING_SIZE_RATIO
                    or abs(above.x0 - below.x0) > size * _SAME_LEFT or above.x1 - above.x0 < size * _FULL_LINE_MIN):
                continue
            end = above.text.rstrip()[-1:]
            if (line_gap.allowed(size, above.height) < below.top - above.bottom <= above.height * _WIDER_GAP_MAX
                    and (end.islower() or end == ",") and _goes_on_small(below.text)
                    and not _AN_ITEM.match(below.text) and not _AN_ADDRESS.match(below.text)
                    and _is_full(above, below, page.lines)):
                below.goes_on = True


def _is_full(above: _Line, below: _Line, lines: list[_Line]) -> bool:
    """Whether `above` left no room for the first word of `below`, by the edge the lines of its column run to: three other
    lines or more that start where it does end within that word of its end, and none farther."""
    word = (below.x1 - below.x0) * (len(below.text.split(maxsplit=1)[0]) + 1) / len(below.text)
    others = [line.x1 for line in lines if line is not above and line is not below
              and abs(line.x0 - above.x0) <= above.size * _SAME_LEFT and abs(line.size - above.size) <= 0.3]
    return (max((*others, below.x1)) - above.x1 < word
            and sum(above.x1 - end < word for end in others) >= _LINES_AT_THE_EDGE)


def _is_running_text(run: list[_Line]) -> bool:
    """Whether sentences go on from line to line: twice or more a line ends in a small letter or a comma, with no room left for the
    first word of the next, which begins in a small letter. In a list of names or terms in small letters most lines leave room."""
    if sum(len(line.text) for line in run) < _TEXT_LINE_CHARS * len(run):
        return False
    right = max(line.x1 for line in run)
    full = short = 0
    for above, below in pairwise(run):
        end = above.text.rstrip()[-1:]
        if (end.islower() or end == ",") and _goes_on_small(below.text) and not _AN_ITEM.match(below.text):
            word = len(below.text.split(maxsplit=1)[0]) + 1
            if right - above.x1 < (below.x1 - below.x0) * word / len(below.text):
                full += 1
            else:
                short += 1
    return full >= _SEEN_TO_GO_ON and full > short


def _in_step(run: list[_Line], line: _Line) -> bool:
    """Whether a line follows those of `run` at their size and distance, and starts within an indent of the last one."""
    last = run[-1]
    if not last.size or abs(last.size - line.size) > 0.3 or not 0 < line.top - last.bottom <= last.height * _SET_WIDER_MAX:
        return False
    if last.bold != line.bold or not any(map(str.isalnum, line.text)):  # a title over the text; a line typed of dashes
        return False
    pitch = line.bottom - last.bottom
    return (abs(line.x0 - last.x0) <= last.size * _INDENT_MAX and line.x0 < last.x1 and last.x0 < line.x1
            and (len(run) == 1 or abs(pitch - (last.bottom - run[-2].bottom)) <= last.size * _IN_STEP))


def _remove_repeated_margins(pages: list[_Page]) -> None:
    """Remove the lines at the top and bottom edges of pages that repeat on half or more of the pages.

    Fragments at the same height (a row) are treated as one unit. Looking at each fragment separately removed the
    fragments of a header row repeated on every page of a borderless table spanning several pages, and the amounts and
    dates of bottom rows differing only in digits. So (1) rows grouped into a borderless table are excluded from the
    candidates, (2) the comparison that ignores digits is applied only to single-fragment margin lines, and for a row
    of several fragments only the digits of page-number-shaped fragments (and, in the margin, of page counts) are ignored
    and the rest must match character for character (Pinned by: test_pdf.py::TestRepeatedMarginsAndBorderlessTables).

    Kinds of lines that are body text but look repeated are also excluded from the candidates (the pinning tests are
    in the same class).
    - Rows grouped as a 'label  value' two-column layout (`_label_value_rows`): the value (a bare number) of a row
      reaching down into the margin area was removed as a page number ('해지 건수 5' → '해지 건수'), and when rows
      differing only in the value were on every page the whole row was removed
      (test_label_value_rows_in_the_margin_area_keep_their_values).
    - Lines attached to a ruled table outside the margin (`_caption_lines`): in a document whose pages are mostly a
      table, '(단위: 백만원)' above the table and the note below it fell into the top and bottom two rows of the page
      and were removed on every page
      (test_caption_lines_attached_to_a_ruled_table_are_not_removed_as_repeated_lines). Edge rows outside the margin
      are not excluded from the candidates wholesale — a header or page number placed outside the margin would remain
      (public paper and book PDFs, test_repeated_header_outside_the_margin_area_is_still_removed).
    - Values of a body column (`_is_column_value`): a row whose text, the same except for digits, also appears in the
      body of that page (outside the margin and edge rows) at the same position (left edge or right edge)
      `_DATA_REPEATS` times or more. A header or page number appears once per page. A single column (owner names)
      pushed onto following pages by overflowing the print width has the same value at the top and bottom of every
      page, so the edge values were removed (402 of 6,000), and in a number column the values in the margin area were
      removed like page numbers
      (test_values_of_a_one_column_list_at_the_page_edges_are_not_removed_as_repeated_lines).
      The position is checked as well so that the page number of a page with the same number in figure tick labels
      does not remain (public paper PDF).
    - A footnote rule typed as a line of em dashes with a note right under it (`_pdf_footnotes._TYPED_RULE`): with a
      one-line note on most pages it is a bottom row at the same height, and its removal left the notes unlinked.
    """
    if len(pages) < _MARKED_PAGES_MIN:
        return
    title_size = _body_font_size(pages) * _HEADING_MIN_RATIO
    numbered = _counting_roman_numerals(pages, title_size)

    def margin_keys(page: _Page) -> dict[str, list[_Line]]:
        # Rows in the margin area + the top and bottom two rows of the page. Slide-style PDFs have the header outside the margin.
        rows = _visual_rows(page.lines)
        edge = {id(line) for row in _edge_rows(rows) for line in row}
        cells = [line for run in _aligned_table_runs(page) for row in run for line in row]
        # A cell joined from several lines stands for its original lines, which are the ones in `page.lines`: unprotected,
        # the first line of a wrapped cell in the top row of a table repeated on every page was removed and the table fell
        # apart (Pinned by: test_audit_pdf_tail.py::TestJoinedCellLinesAtThePageTop::
        # test_wrapped_first_cell_survives_on_every_page).
        protected = {id(original) for line in cells for original in _original_lines_of(line)}
        protected.update(id(line) for row in _label_value_rows(rows, page.width) for line in row)
        # A footnote rule typed as a line of em dashes with a note right under it: on pages with a one-line note it is one of
        # the bottom two rows, and removed as repeated it left every such page unlinked, where a drawn rule is not a line
        # (Pinned by: test_pdf_footnotes.py::TestLinked::test_typed_rule_at_the_same_height_on_every_page,
        # TestLeftAsIs::test_repeated_line_of_dashes_without_notes_is_still_removed).
        protected.update(id(row[0]) for row, below in zip(rows, rows[1:], strict=False)
                         if len(row) == 1 and _TYPED_RULE.fullmatch(row[0].text.strip()) and _note_start(below[0].text))
        captions = _caption_lines(page)
        body: dict[str, list[list[_Line]]] = {}  # Text with digits masked → body rows (outside the margin and edge rows)
        for row in rows:
            if id(row[0]) not in edge and not all(_in_margin(line, page) for line in row):
                body.setdefault(_row_shape(row), []).append(row)
        keys: dict[str, list[_Line]] = {}
        for row in rows:
            if any(id(line) in protected for line in row):
                continue
            in_margin = all(_in_margin(line, page) for line in row)
            if not in_margin and (id(row[0]) not in edge or any(id(line) in captions for line in row)):
                continue
            # Only a margin or edge row is compared with the body rows of its shape: comparing every row made a page of many
            # lines of one shape quadratic (Pinned by: test_pdf.py::TestRepeatedMarginsAndBorderlessTables::
            # test_only_margin_and_edge_rows_are_compared_with_the_body_column)
            if _is_column_value(row, body.get(_row_shape(row), ())):
                continue
            keys.setdefault(_row_key(row, in_margin, title_size, numbered), []).extend(row)

            # Page number fragments are also considered on their own. Even if other fragments at the same height (a
            # header differing on odd and even pages, line numbers of a proof) differ from page to page, the page
            # number is removed. The criterion is the same as for a single-fragment line (digits ignored in the
            # margin, character for character at the edge outside the margin). So is a roman numeral that counts with the
            # pages (`numbered`, margin only) and stands apart from the text to its right (`_stands_apart`): front matter has
            # a running head that changes from section to section beside 'i' … 'viii', and only the row's own repetition
            # kept those at the top of every page (Pinned by:
            # test_roman_page_numbers_beside_running_heads_that_change_are_removed). A clause or question number ('ii',
            # '(ii)') right before its text, one per page in the margin, counts with the pages just as well and stays
            # (Pinned by: test_roman_letters_that_do_not_count_with_the_pages_are_kept,
            # test_roman_clause_numbers_right_before_their_text_are_kept).
            for line in row:
                if _PAGE_NUMBER.match(line.text) or (in_margin and id(line) in numbered and _stands_apart(line, row, page)):
                    keys.setdefault(_row_key([line], in_margin, title_size, numbered), []).append(line)
        return keys

    per_page = [margin_keys(page) if len(pages) >= 3 and not page.simple else {} for page in pages]
    repeated = _repeated_keys(per_page)
    # A book has different headers and footers on even and odd pages ('2 자유 문화' / '해적질 3'), so neither reaches
    # half of all pages. They are also counted separately per page parity and, if repeated on 2/3 or more of those
    # pages, removed from those pages
    # (Pinned by: test_pdf.py::TestRepeatedMarginsAndBorderlessTables::
    # test_book_footers_alternating_by_page_side_inside_the_crop_box_are_removed,
    # test_margin_line_on_a_minority_of_one_page_side_is_kept).
    sides = {side: _repeated_keys([keys for page, keys in zip(pages, per_page, strict=True) if page.number % 2 == side],
                                  _SIDE_REPEAT_RATIO)
             for side in (0, 1)}
    # and the title of the chapter, which changes with it and reaches neither
    heads = _heads_of_chapters(pages, per_page, title_size)
    removed = [repeated | sides[page.number % 2] for page in pages]
    _take_out_the_heads(pages, per_page, removed, heads, title_size)
    _spare_the_titles(pages, per_page, removed, title_size)
    _keep_the_first_copy(pages, per_page, removed, numbered)
    for page, keys, gone in zip(pages, per_page, removed, strict=True):
        drop = _dropped(keys, gone)
        page.lines = [line for line in page.lines if id(line) not in drop]
    # What the document itself marks as no part of its content, among the lines the rule above left
    _leave_out_marked_copies(pages, [_marked_blocks(page, numbered) for page in pages])


@dataclass
class _MarkedPiece:
    """A piece of a marked row (`_marked_blocks`): its line, whether it is shaped like the number of its page or a page
    count, and the text it is compared by — as it is, and with the digits of its number masked."""

    line: _Line
    counts: bool
    exact: str
    masked: str


def _marked_blocks(page: _Page, numbered: set[int] | frozenset) -> list[list[list[_MarkedPiece]]]:
    """The rows of a page that the document marks as no part of its content (`_Line.marked`: every piece of the row is in
    `/Artifact`), in blocks of the rows that stand one under another, each row the pieces it is compared by.

    Deliberate: the text of a marked row is compared as it is, down to its digits and the addresses of its links; only a
    piece that is a page number or a page count is compared without its digits (`_is_page_number`, `_is_page_count`), and
    only while its numbers count on with the pages (`_leave_out_marked_copies`). 'Annex 1 to decree 14' and 'Annex 2
    to decree 14', 'Total due 300 EUR' and 'Total due 400 EUR', marked on one page each, are two lines and no copies.
    A row with a piece that is not marked beside its marked ones is no row of the page's furniture: the labels of a
    form set as artifacts beside its values stay. Marked rows one under another (`_MARKED_BLOCK_GAP`) are one block,
    compared as a whole: 'Statement of Functional Expenses' over 'For the Year Ended June 30, 2019' is the title of its
    page, though the first line stands over the page of 2020 and the second under 'Statement of Activities' — row by
    row both were copies and the page had no title (Pinned by: test_pdf_marked_page_lines.py::TestWhatIsACopy)."""
    if page.simple or not any(line.marked for line in page.lines):
        return []
    blocks: list[list[list[_MarkedPiece]]] = []
    below = 0.0  # the bottom of the last row of the block
    for row in sorted(_visual_rows(page.lines), key=lambda row: min(line.top for line in row)):
        if not all(line.marked for line in row):
            continue
        pieces = []
        for line in row:
            exact = " ".join(line.text.split()) + "".join(f" <{address}>" for _, address, _ in line.links)
            number = _is_page_number(line, numbered)
            counts = number or _is_page_count(line.text)
            masked = _page_number_mask(line.text) if number else _page_number_blind(line.text) if counts else exact
            pieces.append(_MarkedPiece(line, counts, exact, masked))
        top = min(line.top for line in row)
        if not blocks or top - below > _MARKED_BLOCK_GAP * max(line.height for line in row):
            blocks.append([])
        blocks[-1].append(pieces)
        below = max(line.bottom for line in row)
    return blocks


def _block_key(block: list[list[_MarkedPiece]], exact: frozenset[int] | set[int] = frozenset()) -> str:
    """The text a marked block is compared by: its pieces, the ones at the places `exact` and those that count no pages
    as they are, the others with their numbers masked."""
    place = count()
    return "\n".join("\t".join(piece.masked if piece.counts and next(place) not in exact else piece.exact for piece in row)
                     for row in block)


_NUMBER = re.compile(r"\d+")
# The numbers of pages count on by this much a page at most (`_counts_on`): the slides of a handout, several a page,
# are numbered one by one
_COUNT_STEP_MAX = 16
_COUNT_RESTARTS = 4


def _counts_on(written: list[tuple[int, str]]) -> bool:
    """Do the numbers of a piece, each with the page it stands on, in the order of the pages, count on with them? One
    of the numbers it is written with ('2018/03', '25.05.2021 | Seite 2', 'Page 3 of 10') grows from each to the
    next, by no more than `_COUNT_STEP_MAX` a page, and stays or grows by one on one page (its number at the top and
    at the foot; the two slides of a page of a handout — the numbers along the axis of a chart, marked on page after
    page, go their own way: '2', '3', '18', '19'), but for one step in `_COUNT_RESTARTS` at most, where the numbers
    start again (two forms of ten pages in one file). '300' and '400', or numbers that go up and down, count nothing. A
    piece without digits is a roman numeral, proven before it comes here (`_counting_roman_numerals`)."""
    numbers = [(page, [int(number) for number in _NUMBER.findall(text)]) for page, text in written]
    width = len(numbers[0][1])
    if width == 0:
        return True
    if any(len(values) != width for _, values in numbers):
        return False
    for place in range(width):
        steps = [(page - before, values[place] - before_values[place])
                 for (before, before_values), (page, values) in zip(numbers, numbers[1:], strict=False)]
        fits = sum(1 <= step <= _COUNT_STEP_MAX * pages if pages else step in (0, 1) for pages, step in steps)
        # (one step in `_COUNT_RESTARTS` may break the count: the numbers start again with each part of a document)
        if any(step for _, step in steps) and (len(steps) - fits) * _COUNT_RESTARTS <= len(steps):
            return True
    return False


def _leave_out_marked_copies(pages: list[_Page], marked: list[list[list[list[_MarkedPiece]]]]) -> None:
    """A row the document marks as no part of its content (`_marked_blocks`) and that stands on `_MARKED_PAGES_MIN` pages
    or more, wherever on them, is written once: its first copy stays the lines of its page that it is, where it stands,
    and every later copy is left out when its page is written (`_Line.gone`). A piece of it that is the number of its
    page, a different one from page to page, is left out on every page.

    The rule of the margins needs three pages and the top or bottom rows; the mark says what those only guess: a title
    four lines deep over each page stands below the margin rows, and a letter of two pages has no third to prove a
    repeat. Deliberate:

    - The first copy stays whole and in place, on whatever page: its lines are the heading, the link and the numbers
      they were. Kept by its new words, as the rows of the margins are (`_keep_the_first_copy`), a title of three lines
      lost the middle one, a telephone number and a date went with every copy, the title of a newsletter was no heading
      any more and its link was lost.
    - A copy is left out when its page is written, not taken from the lines before the page is read: without it the
      columns, tables and headings of 7 of 337 real documents were read otherwise (the end of a left column after the
      right one).
    - Only on a page where the marked lines are the lesser part (`_marked_lines`); the rows of another page stay and
      count as copies.
    - A copy that the rule of the margins removed is that rule's, and no line when this one looks: the first of the
      copies it left (on a page where the row stood lower) stays. That rule writes a first copy only for the words the
      text left does not hold, and it holds them in those copies: leaving them all out lost the name of a certificate
      from seven pages.
    - A piece shaped like a page number is one piece by piece, not block by block, and only where its numbers differ
      and count on with the pages (`_counts_on`): the year under a title, the same on every page, stays with the first
      copy though 'Page 3' stands under it; an amount set apart from its label ('Total due in euro', '300' on one page
      and '400' on the next) is what the line says, and the two are no copies.

    Known accepted gaps: a marked line inside a table stays; a marked footnote that stands on two pages leaves its
    reference on the second; the labels of a form marked so above their values, not beside them, go from the second
    page; a number set apart that happens to count on with the pages (the year under a title, '2019' on one page and
    '2020' on the next) is read as their number. Pinned by: test_pdf_marked_page_lines.py."""
    if len(pages) < _MARKED_PAGES_MIN or not any(marked):
        return
    # What each number-shaped piece reads on each page, under the text of its block without those numbers
    written: dict[str, dict[int, list[tuple[int, str]]]] = {}
    for page, blocks in zip(pages, marked, strict=True):
        for block in blocks:
            places = written.setdefault(_block_key(block), {})
            counting = (piece for row in block for piece in row if piece.counts)
            for place, piece in enumerate(counting):
                places.setdefault(place, []).append((page.number, piece.exact))
    # ... and the places where the numbers differ without counting the pages: text, compared as it is
    data = {loose: {place for place, texts in places.items()
                    if len({text for _, text in texts}) > 1 and not _counts_on(texts)}
            for loose, places in written.items()}
    keys = [[_block_key(block, data[_block_key(block)]) for block in blocks] for blocks in marked]
    on_pages = Counter(key for page_keys in keys for key in set(page_keys))
    if not any(number >= _MARKED_PAGES_MIN for number in on_pages.values()):
        return
    # The pieces that read differently among the copies of a block: the numbers of their pages
    texts: dict[tuple[str, int], set[str]] = {}
    for blocks, page_keys in zip(marked, keys, strict=True):
        for block, key in zip(blocks, page_keys, strict=True):
            for place, piece in enumerate(piece for row in block for piece in row):
                if piece.counts:
                    texts.setdefault((key, place), set()).add(piece.exact)
    seen: set[str] = set()
    for page, blocks, page_keys in zip(pages, marked, keys, strict=True):
        if not blocks:
            continue
        believed = bool(_marked_lines(page))
        for block, key in zip(blocks, page_keys, strict=True):
            if on_pages[key] < _MARKED_PAGES_MIN or not believed:
                continue
            for place, piece in enumerate(piece for row in block for piece in row):
                piece.line.gone = key in seen or (piece.counts and len(texts[key, place]) > 1)
        # blocks of one text on a page are copies together: the first page that holds them keeps them all
        seen.update(key for key in page_keys if on_pages[key] >= _MARKED_PAGES_MIN)


def _marked_lines(page: _Page, rim: list[_Line] | None = None) -> list[_Line]:
    """The lines of a page that the document marks as no part of its content (`_Line.marked`: a header, a footer, a page
    number in `/Artifact`), when they are the lesser part of what the page holds.

    Deliberate: a page whose text is mostly marked so is not believed. A program that tags nothing wraps the whole content
    of a page in one artifact, and every line of its body that stands on two pages (a label of a form, the head of a
    table) would go as a header does (Pinned by: test_pdf_marked_page_lines.py::TestPagesNotBelieved).

    With `rim`, the lines of the page the rule of the margins may still remove, the answer is for a page not yet through
    that rule (the count of the characters for the limit, `pdf._countable_chars`): the marked lines when the page may be
    believed after it — at the most when every marked line of the rim goes and no other. Asked of the page as it was
    read, a page with long marked rows in its margins was not believed, its marked lines counted, and then believed
    once those rows were gone: text under the limit was cut
    (Pinned by: test_pdf_marked_page_lines.py::TestTheLimitCountsNoMarkedLine)."""
    if page.simple:
        return []
    marked = [line for line in page.lines if line.marked]
    if not marked:
        return []
    held = sum(len(line.text) - line.text.count(" ") for line in marked)
    # with the ruled tables of the page: on a page that is one table the header is every line there is
    whole = sum(len(line.text) - line.text.count(" ") for line in page.lines) + sum(solid_length(table.text) for table in page.tables)
    going = sum(len(line.text) - line.text.count(" ") for line in rim or () if line.marked)
    return marked if (held - going) * _MARKED_SHARE_MAX < whole - going else []


def _remove_counted_page_numbers(pages: list[_Page]) -> None:
    """Remove the page numbers that the margins did not show (`_remove_repeated_margins`) and their counting does.

    A page number outside the margin band is left by that rule down to its digits, so that 'Chapter 1', 'Chapter 2' at the
    head of their pages stay; 'Page 4/30' at 89% of the height of thirty small pages stayed on each of them, and so did
    'Page 2 of 9' over a three-line footer and '-3-' beside a case number (28 of 233 real documents of four pages or more
    that still held a repeated line). What a chapter number does not do is count with the pages: a piece

    - that is shaped like a page number (`_PAGE_NUMBER`) or is a page count (`_is_page_count`), below the size of a
      heading (`_HEADING_SIZE_RATIO`),
    - in the top or the bottom `_COUNTED_BAND` of its page, in a row of `_COUNTED_ROW_PIECES` pieces at most with no
      piece starting within a quarter of the page width to its right (`_stands_apart`), no cell of a table without rules
      and no value of a label,
    - whose first number is the number of its page plus one and the same amount on `_REPEAT_RATIO` of the pages or more
      (`_COUNTED_PAGES_MIN` at least), at one height of that end of the page (`_COUNTED_HEIGHT_TOLERANCE`),

    is the page number. Deliberate: only at the two ends of the page. Without that limit the title of a chart, the year of
    an annual page, a step '3/6', the number of a form field and an invoice number, each alone in its row in the middle
    of pages that count with it, were removed (an independent review). Known accepted gaps: such a number standing in the
    top or bottom band at body size is removed (the year over each page of a six-year report); a count with its total
    first ('8 / 3'), a roman numeral and a number at heading size stay; numbers set at heights more than the tolerance
    apart on odd and even pages go from the side that has more of them.
    Pinned by: test_pdf_page_numbers.py::TestPageNumbersThatCount."""
    if len(pages) < _COUNTED_PAGES_MIN:
        return
    heading_size = _body_font_size(pages) * _HEADING_SIZE_RATIO
    counted: dict[tuple[int, bool], list[tuple[_Page, _Line]]] = {}
    for page in pages:
        if page.simple or not page.height or not math.isfinite(page.height):
            continue
        rows, kept = None, None
        for line in page.lines:
            head = line.top / page.height <= _COUNTED_BAND
            text = line.text.strip()
            if (not (head or line.bottom / page.height >= 1 - _COUNTED_BAND) or (heading_size and line.size >= heading_size)
                    or not (_PAGE_NUMBER.match(text) or _is_page_count(text))):
                continue
            if rows is None:
                visual = _visual_rows(page.lines)
                rows = {id(piece): row for row in visual for piece in row}
                kept = _table_and_label_pieces(page, visual)
            row = rows.get(id(line), [line])
            digits = _DIGITS.search(text)
            if (digits is not None and id(line) not in kept and len(row) <= _COUNTED_ROW_PIECES
                    and (len(row) == 1 or _stands_apart(line, row, page))):
                counted.setdefault((int(digits.group()) - page.number, head), []).append((page, line))
    needed = max(_COUNTED_PAGES_MIN, len(pages) * _REPEAT_RATIO)
    for found in counted.values():
        heights = sorted(line.top / page.height for page, line in found)
        middle = heights[len(heights) // 2]
        level = [(page, line) for page, line in found if abs(line.top / page.height - middle) <= _COUNTED_HEIGHT_TOLERANCE]
        if len({page.number for page, _ in level}) < needed:
            continue
        gone = {id(line) for _, line in level}
        for page in {id(page): page for page, _ in level}.values():
            page.lines = [line for line in page.lines if id(line) not in gone]


# The number of a page as a running line names it: with a word for the page ('Page 3', 'Pg 3', 'p. 3', '3쪽') or the number of all
# pages behind it ('44 / 46', 'Página 11 de 11'). 'P3' without its dot is a priority, a pump or a problem
_NAMED_NUMBER = (r"(?P<count>(?P<before>(?:(?:page|pg|p[aá]g(?:ina)?|seite|strona|sida|blz|sayfa|стр(?:аница)?)[.:]?|p\.)\s*)?"
                 r"(?P<number>\d{1,4})(?:(?:\s*/\s*|\s+(?:of|de|von|sur|di|van|av|из)\s+)(?P<total>\d{1,4}))?"
                 r"(?P<behind>\s*(?:쪽|페이지|頁|页|ページ))?)")
# ... which is the whole line, or stands at its beginning or end, set off from the other words by a sign or a wide space (two spaces
# between the pieces of a row): in 'Clause text of page 5.' and 'Question 3 of 20' it belongs to the words
_LINE_OF_THE_PAGE = tuple(re.compile(pattern, re.IGNORECASE) for pattern in (
    rf"[(\[]?{_NAMED_NUMBER}[)\]]?$", rf"[(\[]?{_NAMED_NUMBER}[)\]]?(?:\s*[|•·,]|\s+[-–—]\s|\s{{2}})(?=.*[^\W\d_]{{2}})",
    rf"(?=.*[^\W\d_]{{2}}).*(?:[|•·,]\s*|\s[-–—]\s*|\s{{2}}|\s[(\[]){_NAMED_NUMBER}[)\]]?$"))
_RUNNING_LINE_MAX = 300   # characters of a line that is looked at
# What sets a count off from the words of its line, at the end of what stands before it and at the start of what stands behind it
_SET_OFF_BEFORE = re.compile(r"\s*(?:[|•·,]|(?<=\s)[-–—])?\s*$")
_SET_OFF_BEHIND = re.compile(r"\s*(?:[|•·,]|[-–—](?=\s))?\s*")
_MONTHS = 12


def _remove_counted_running_lines(pages: list[_Page], lowest: list[float]) -> None:
    """Remove a running line with the number of the page among its words ('Wort Gottes - 15/15', 'Copyright 2021 … Pg 6'), which
    neither the margins (`_remove_repeated_margins`: words beside a number are compared with it) nor the shape of its pieces
    (`_remove_counted_page_numbers`) showed. `lowest` is where the text of each page ended before those two.

    That a number counts with the pages is no proof beside words: 'Task 1', 'Task 2' and 'Frage 1', 'Frage 2' are the titles of the
    slides they stand on, 'Monthly report - 3/2021' is a month and 'Invoice, 19/2021' an invoice. So the line has to say what the
    number is, set off from the other words (`_number_of_the_page`): a word for the page and the number of all pages; or the word
    alone, where the number is not past that of the page in the file ('teacher's guide, page 43' on page 1 is another book); or the
    number of all pages alone, where the number is that of the page and the total that of the pages of the file (but for twelve
    beside words, the months of a year), in the last row of the page as it was read. The
    rest of the row is the same on `_REPEAT_RATIO` of the pages or more (`_COUNTED_PAGES_MIN` at least), at one height of one end
    of the page (`_COUNTED_BAND`, `_COUNTED_HEIGHT_TOLERANCE`). Without both the word and the total it is no row of a table
    without rules or of a label and its value, and below the size of a heading unless it is the count and nothing else; at the
    head of the page it always is below that size.

    What the line says besides the count stays once, unless a line left is the same (`_keep_what_it_says`), and a line that is all
    the text of its page stays. Known accepted gaps: 'Exercise - 3 / 8' at body size on the last line of each page of a file of
    exactly eight goes, 'Exercise' stays once; so does a line at the head whose words belong to its page ('PAGE 3 - FOUR PANELS').
    What stays: a line whose number nothing names ('RAG-38'), an extract whose pages are numbered from a later one with the word
    alone, a line at another height on each page, and lines on fewer than half of the pages. Pinned by:
    test_pdf_page_numbers.py::TestRunningLinesThatCount."""
    if len(pages) < _COUNTED_PAGES_MIN:
        return
    heading_size = _body_font_size(pages) * _HEADING_SIZE_RATIO
    counted: dict[tuple[str, int, bool], list[tuple[int, list[_Line], str]]] = {}
    for index, page in enumerate(pages):
        if page.simple or not page.height or not math.isfinite(page.height):
            continue
        rows, kept = _visual_rows(page.lines), None
        for row in rows:
            head = row[0].top / page.height <= _COUNTED_BAND
            if not (head or row[0].bottom / page.height >= 1 - _COUNTED_BAND) or len(row) > _COUNTED_ROW_PIECES \
                    or sum(len(line.text) for line in row) > _RUNNING_LINE_MAX:
                continue
            text = "  ".join(line.text.strip() for line in row)
            found = _number_of_the_page(text)
            if found is None or (len(row) > 1 and not _stands_apart(row[0] if found.start("count") <= 1 else row[-1], row, page)):
                continue
            offset, word = int(found["number"]) - page.number, bool(found["before"] or found["behind"])
            rest = _beside_the_count(text, found)
            large = heading_size and max(line.size for line in row) >= heading_size
            if not (word and found["total"]):
                last = not head and max(line.bottom for line in row) >= lowest[index]
                # (a total alone: the number is that of the page, the total that of the pages, and '3/12' beside words is a month)
                if offset > 0 if word else (not last or offset or int(found["total"]) != pages[-1].number
                                            or (rest and pages[-1].number == _MONTHS)):
                    continue
                kept = _table_and_label_pieces(page, rows) if kept is None else kept
                if (large and rest) or any(id(line) in kept for line in row):
                    continue
            if not (head and large):
                start, end = found.span("number")
                counted.setdefault((f"{text[:start]}\0{text[end:]}", offset, head), []).append((index, row, rest))
    needed = max(_COUNTED_PAGES_MIN, len(pages) * _REPEAT_RATIO)
    said: dict[str, tuple[int, bool]] = {}   # what a line says besides its count: the first page it goes from, and is it at its head
    for (_, _, head), found_rows in counted.items():
        heights = sorted(row[0].top / pages[index].height for index, row, _ in found_rows)
        middle = heights[len(heights) // 2]
        level = [(index, row, rest) for index, row, rest in found_rows
                 if abs(row[0].top / pages[index].height - middle) <= _COUNTED_HEIGHT_TOLERANCE]
        if len({index for index, _, _ in level}) < needed:
            continue
        for index, row, rest in level:
            page, gone = pages[index], {id(line) for line in row}
            left = [line for line in page.lines if id(line) not in gone]
            if page.tables or any(not line.gone for line in left):
                page.lines = left
                if rest:
                    said[rest] = min(said.get(rest, (index, head)), (index, head))
    if said:
        _keep_what_it_says(pages, said)


def _beside_the_count(text: str, found: re.Match[str]) -> str:
    """What a line says besides its count (`_number_of_the_page`), as it is written: only what sets the count off goes with it, one
    sign, or the brackets right around it. The '(' of '(draft)' and the '-' of '-20 °C' are the words' own."""
    before, behind = text[:found.start("count")], text[found.end("count"):]
    if (before[-1:], behind[:1]) in (("(", ")"), ("[", "]")):
        before, behind = before[:-1], behind[1:]
    before, behind = _SET_OFF_BEFORE.sub("", before, count=1), _SET_OFF_BEHIND.sub("", behind, count=1)
    return " ".join(f"{before} {behind}".split())


def _keep_what_it_says(pages: list[_Page], said: dict[str, tuple[int, bool]]) -> None:
    """Notes on its page (`head_lines`, `foot_lines`) once what each removed line says besides its count, unless a line that is left
    is the same. Deliberate: more is kept than by `_keep_the_first_copy`, which takes a number or one word beside a count for
    nothing and a line whose words stand anywhere in the text for said. 'Contract 4711/22 | Page 3 of 8' was gone with its
    contract, 'Annex B' for an 'annex' in a sentence, 'Invoice' from beside its number (two independent reviews)."""
    folded = {rest.casefold(): rest for rest in said}
    for page in pages:
        for text in (*(line.text for line in page.lines if not line.gone), *page.head_lines, *page.foot_lines):
            if len(text) <= _RUNNING_LINE_MAX * 2:
                folded.pop(" ".join(text.split()).casefold(), None)
    for rest in sorted(folded.values(), key=lambda rest: said[rest][0]):
        index, head = said[rest]
        (pages[index].head_lines if head else pages[index].foot_lines).append(rest)


def _number_of_the_page(text: str) -> re.Match[str] | None:
    """The match of the number that a line names as the number of a page (`_NAMED_NUMBER`): by a word for the page, by the number
    of all pages behind it, no smaller than itself, or by both."""
    for pattern in _LINE_OF_THE_PAGE:
        found = pattern.match(text)
        if found and (found["before"] or found["behind"] or found["total"]):
            return found if not found["total"] or int(found["number"]) <= int(found["total"]) else None
    return None


def _table_and_label_pieces(page: _Page, rows: list[list[_Line]]) -> set[int]:
    """The ids of the pieces that are cells of a table without rules or stand in a row of a label and its value. They count with the
    pages where each page holds the next ones ('해지 건수 5' on page 5): what `_remove_repeated_margins` keeps for being such a row is
    kept (Pinned by: test_pdf.py::TestRepeatedMarginsAndBorderlessTables::
    test_label_value_rows_in_the_margin_area_keep_their_values)."""
    kept = {id(original) for run in _aligned_table_runs(page) for cells in run for cell in cells for original in _original_lines_of(cell)}
    kept.update(id(piece) for row in _label_value_rows(rows, page.width) for piece in row)
    return kept


# The rows a table in the margin may have to be the running head or foot of its page: a title beside a page number, at most
# over a second line.
_MARGIN_TABLE_ROWS = 2


def _remove_repeated_margin_tables(pages: list[_Page]) -> None:
    """Remove the small tables in the top and bottom margin of pages that repeat on half or more of the pages.

    Deliberate: a running head set as a table — the title of the report in one cell and the page number in the other,
    with a fill or a rule around them, as Word and Publisher set it — is a table of one row to every table reader, and
    its text is in no line of the page. So the rule for repeated lines never saw it, and it was written on every page
    as a table of its own ('| 4 | PUBLIC HOUSING PROGRAMS … |' sixteen times in a report of seventeen pages, eighteen
    times in a journal article).

    A table goes when it lies wholly in the margin area (`_MARGIN_RATIO`), has no more than `_MARGIN_TABLE_ROWS` rows,
    and its cells — in any order, since the number changes sides with the page, and blind to the numbers that can be a
    page number (`_page_number_blind`) — stand in the margin of `_REPEAT_RATIO` of the pages (at least 3). Like a
    repeated line, the first copy is noted on its page (`head_lines`, `foot_lines`) when it holds a word that stands
    nowhere in the text left (Pinned by: test_pdf.py::TestRepeatedMarginTables)."""
    if len(pages) < 3:
        return

    def in_margin(table: _Table, page: _Page) -> bool:
        _, top, _, bottom = page.text_view or (0.0, 0.0, page.width, page.height)
        band = (bottom - top) * _MARGIN_RATIO
        return table.bottom <= top + band or table.top >= bottom - band

    def number(cell: str) -> bool:
        # A page number of two digits can come out of its cell with a space between them ('1 0')
        return bool(_PAGE_NUMBER.match("".join(cell.split())))

    def key(table: _Table) -> str:
        return "\x1f".join(sorted("#" if number(cell) else blind for row in table.rows for cell in row
                                  if (blind := _page_number_blind(cell.strip()))))

    per_page = [{id(table): key(table) for table in page.tables
                 if 0 < len(table.rows) <= _MARGIN_TABLE_ROWS and in_margin(table, page)} if not page.simple else {}
                for page in pages]
    counts = Counter(found for keys in per_page for found in set(keys.values()) if found)
    repeated = {found for found, count in counts.items() if count >= max(3, len(pages) * _REPEAT_RATIO)}
    if not repeated:
        return
    first: dict[str, tuple[_Page, _Table]] = {}
    for page, keys in zip(pages, per_page, strict=True):
        gone = {identity for identity, found in keys.items() if found in repeated}
        for table in page.tables:
            if id(table) in gone:
                first.setdefault(keys[id(table)], (page, table))
        page.tables = [table for table in page.tables if id(table) not in gone]
    held = {word for page in pages for text in _left(page, set()) for word in _words(text)}
    for page, table in first.values():
        said = " ".join(text for row in table.rows for cell in row
                        if (text := cell.strip()) and not number(text))
        new = _words(said) - held
        if new:
            held |= new
            _, top, _, bottom = page.text_view or (0.0, 0.0, page.width, page.height)
            (page.head_lines if (table.top + table.bottom) / 2 < (top + bottom) / 2 else page.foot_lines).append(said)


def _take_out_the_heads(pages: list[_Page], per_page: list[dict[str, list[_Line]]], removed: list[set[str]],
                        heads: list[tuple[str, list[_Row]]], title_size: float) -> None:
    """Take the running heads of chapters from the lines of their pages, but for those that go as repeated lines anyway
    (`removed`).

    Deliberate: the first copy of a head stays where its chapter does not name it (`_names_the_chapter`): on the pages the
    head is on, or in a title on the two before. Asked by single words and of the whole document, as for a repeated line
    (`_keep_the_first_copy`), a file of customers with a list of their names on its first page said on no page whose it
    is. A head that is met again more than `_RUN_PAGES` pages later is asked again: other customers stood between (Pinned
    by: test_pdf_running_heads.py::TestTheFirstCopy)."""
    gone: defaultdict[int, set[int]] = defaultdict(set)
    met: dict[str, int] = {}    # a head → the last page it is on so far
    first: list[tuple[str, list[_Row]]] = []
    for text, rows in heads:
        taken = [row for row in rows if not {id(line) for line in row.lines} <= _dropped(per_page[row.page], removed[row.page])]
        for row in taken:
            gone[row.page].update(id(line) for line in row.lines)
        if taken and rows[0].page - met.get(text, -_RUN_PAGES - 1) > _RUN_PAGES:
            first.append((text, rows))
        met[text] = rows[-1].page
    for index, drop in gone.items():
        pages[index].lines = [line for line in pages[index].lines if id(line) not in drop]
    for text, rows in first:
        start, end = rows[0].page, rows[-1].page + 1
        before = ([line for line in page.lines if line.size >= title_size] for page in pages[max(0, start - _RUN_STEP):start])
        if _lettered(text) and not any(_names_the_chapter(text, lines) for lines in (*before, *(page.lines for page in pages[start:end]))):
            (pages[start].head_lines if rows[0].upper else pages[start].foot_lines).append(text)


def _spare_the_titles(pages: list[_Page], per_page: list[dict[str, list[_Line]]], removed: list[set[str]], title_size: float) -> None:
    """Take the title of a document out of the copies of a repeated line, where the other copies are its running head.

    Deliberate: a line of title size is compared with the lines of its own text (`_row_key`), and a paper has its title in
    large letters at the top of its first page and in small ones over the third, the fifth…: the title went as one of
    the copies, and its words stood nowhere. It is the copy on the first page that has the line, at least of title size
    and `_TITLE_OVER_ITS_COPIES` times as large as the largest on every other page: a name as large on a second page (each
    invoice of a file, each chapter, the head of every page with the same name small at its foot) is a running head
    still. And nothing on its page is larger: the name of the journal or of its section ('Review') over the title of a
    paper is a head too. A copy of the line stands for it in `per_page`, where the other pieces of its row keep their
    places (Pinned by: test_pdf_title_and_running_head.py)."""
    if not title_size:
        return
    sizes: dict[tuple[str, str], dict[int, float]] = {}  # of a repeated line: the largest size it has on each page
    for index, (keys, gone) in enumerate(zip(per_page, removed, strict=True)):
        for key in gone.intersection(keys):
            for line in keys[key]:
                found = sizes.setdefault((key, line.text), {})
                found[index] = max(found.get(index, 0.0), line.size)
    for (key, text), found in sizes.items():
        first = min(found)
        others = max((size for index, size in found.items() if index != first), default=found[first])
        if found[first] < max(title_size, others * _TITLE_OVER_ITS_COPIES) or not _LETTERS.search(text):
            continue
        if found[first] < max(line.size for line in pages[first].lines if _LETTERS.search(line.text)) - _SAME_SIZE:
            continue
        per_page[first][key] = [copy(line) if line.text == text and line.size == found[first] else line for line in per_page[first][key]]


def _dropped(keys: dict[str, list[_Line]], gone: set[str]) -> set[int]:
    """The ids of the lines of a page that go as repeated. Made for a page when it is needed and not kept: the sets of
    every page held at once were the largest thing in memory for a document of many repeated pieces."""
    return {id(line) for key in gone for line in keys.get(key, ())}


def _keep_the_first_copy(pages: list[_Page], per_page: list[dict[str, list[_Line]]], removed: list[set[str]],
                         numbered: set[int] | frozenset) -> None:
    """Notes on its page (`head_lines`, `foot_lines`) the first copy of each repeated line that holds a word the text
    left does not hold. The line itself goes from the body flow with its other copies: left among the lines of its
    page, the two pieces of a head row above a paper set in two columns came out between the two lines of its title.

    Deliberate: every copy of a repeated line used to go, the first too. In a document that is one long list or table
    the title stands in the page header and nowhere else ('LISTADO DE PERSONAS CON MONTOS A DEVOLVER' over 217 pages of
    names), and it went with the page numbers: the rows came out with nothing saying what they are rows of. So did the
    name of the journal, the period of a report, a case number, the title and the sample number of a certificate of
    five pages: of 1,310 real documents of three pages or more, 281 lost words found nowhere else in their text.

    A piece stays, once, when what it says (`_Piece.says`: nothing for a page number, and no number that counts with
    the pages) holds a word (`_WORD`), or a number written in parts taken whole (`_identifiers`), that stands nowhere in
    the text left on any page — its lines, tables, text read sideways and form values — and in no piece kept before it.
    Taken word by word, the number of 'Form OSP-0499-10' was said by an 'OSP', a '0499' and a '10' of the text. For a word,
    nowhere means not inside a longer word for a reason of
    the language either (`_STEM`, `_UNSPACED`): a script written without spaces has the head inside a clause
    ('年度报告' in '本年度报告显示'), and an inflected language has it with an ending. The running head of a
    book or a paper is its title, the title of the chapter or
    the names of the authors, whose words the body has: it goes as before. A piece is noted on the first page that
    has it and has text left: a scan whose only text is the stamp of the scanner on every page stays without text,
    and says so. What stays is written before the text of its page when it stood in the upper half of what is seen
    of the page, after it otherwise (Pinned by: test_pdf.py::TestRepeatedLineKeptOnce)."""
    if not any(removed):
        return
    has_text = []
    for page, keys, gone in zip(pages, per_page, removed, strict=True):
        drop = _dropped(keys, gone)
        has_text.append(bool(page.tables) or any(id(line) not in drop for line in page.lines))
    pieces: dict[tuple[str, int], _Piece] = {}  # each piece of a repeated line, its copies set beside the first as they come
    for index, (keys, gone) in enumerate(zip(per_page, removed, strict=True)):
        for key in gone:
            for place, line in enumerate(keys.get(key, ())):
                piece = pieces.get((key, place))
                if piece is None:
                    piece = pieces[key, place] = _Piece(line)
                piece.set_beside(line)
                if piece.home is None and has_text[index]:
                    piece.home = (index, line)
    saying = [(piece.home, text) for piece in pieces.values() if piece.home is not None and (text := piece.says(numbered))]
    if not saying:
        return
    # What stands beside a count with one word of letters is kept for its number alone (`_Piece.says`)
    by_number = {id(home[1]) for home, text in saying if home[1].text != text and len(_lettered(text)) < 2}
    wanted = {word for home, text in saying if id(home[1]) not in by_number for word in _words(text)}
    whole = set(sorted({number for _, text in saying for number in _identifiers(text)})[:_IDENTIFIERS_MAX])
    # A word is held by the text left as a word of its own, or inside a longer one for a reason of the language (`_STEM`,
    # `_UNSPACED`). One pass, a word of the text at a time: a line can be the whole text of a document
    stems = {word for word in wanted if not _UNSPACED.search(word) and (len(word) >= _STEM or _HANGUL.search(word))}
    unspaced = sorted(word for word in wanted if _UNSPACED.search(word))[:_UNSPACED_WORDS]
    longest = max(map(len, wanted), default=0) + _HANGUL_ENDING
    for page, keys, gone in zip(pages, per_page, removed, strict=True):
        for text in _left(page, _dropped(keys, gone)) if wanted or whole else ():
            if whole:
                whole -= _identifiers(text)
            for match in _WORD.finditer(text) if wanted else ():
                start, end = match.span()
                for held in [other for other in unspaced if text.find(other, start, end) >= 0]:
                    wanted.discard(held)
                    unspaced.remove(held)
                if end - start > longest:
                    continue  # longer than any word looked for with its ending: not copied out of the text
                word = text[start:end].casefold()
                wanted.discard(word)
                for ending in range(1, min(_HANGUL_ENDING, len(word) - 1) + 1) if stems else ():
                    stem = word[:-ending]
                    if stem in stems and (ending <= _ENDING or _HANGUL.search(stem)):
                        wanted.discard(stem)
    kept, others = [], []
    for home, text in sorted(saying, key=lambda said: (said[0][0], said[0][1].top, said[0][1].x0)) if wanted or whole else ():
        new = wanted.intersection(_words(text)) if id(home[1]) not in by_number else set()
        (kept if new else others).append((home, text))
        wanted -= new  # the same words at the head and at the foot of the page stay once
        whole -= _identifiers(text) if new else set()
    # Lines are only added for the numbers: chosen in one go with the words, a line kept for its number took the place of one
    # that says more
    for home, text in others:
        if not whole.isdisjoint(numbers := _identifiers(text)):
            whole -= numbers
            kept.append((home, text))
    for (index, line), text in sorted(kept, key=lambda said: (said[0][0], said[0][1].top, said[0][1].x0)):
        page = pages[index]
        _, top, _, bottom = page.text_view or (0.0, 0.0, page.width, page.height)
        (page.head_lines if (line.top + line.bottom) / 2 < (top + bottom) / 2 else page.foot_lines).append(text)


def _left(page: _Page, drop: set[int]) -> Iterator[str]:
    """The text left on a page once the lines `drop` are gone."""
    for line in page.lines:
        if id(line) not in drop:
            yield line.text
    for table in page.tables:
        yield table.text
    yield from page.sideways
    yield from page.tilted
    yield from page.form_values


def _lettered(text: str) -> set[str]:
    """The words of letters of a text besides the words a page is counted with: without one a piece says nothing (a
    date printed on every page, a telephone number)."""
    return {word.casefold() for word in _LETTERS.findall(text)} - _PAGE_COUNT_WORDS


def _identifiers(text: str) -> set[str]:
    """The numbers of a text that are written in parts (`_IN_PARTS`), whole and without case."""
    return {number.casefold() for number in _IN_PARTS.findall(text) if sum(map(str.isdigit, number)) >= _IDENTIFIER_DIGITS}


def _words(text: str) -> set[str]:
    """The words of a text as they are compared (`_WORD`), without case."""
    return {word.casefold() for word in _WORD.findall(text)}


class _Piece:
    """One piece of a repeated line over its copies: the first copy, the places where another copy has another token,
    and the first copy on a page with text left (`home`)."""

    __slots__ = ("alike", "differ", "first", "home", "tokens")

    def __init__(self, first: _Line) -> None:
        self.first = first
        self.tokens: list[str] | None = None  # of the first copy, split when a copy differs
        self.differ: set[int] = set()
        self.alike = True  # every copy has as many tokens as the first, and no more than `_COUNTED_TOKENS`
        self.home: tuple[int, _Line] | None = None

    def set_beside(self, line: _Line) -> None:
        if line.text == self.first.text or not self.alike:
            return
        if self.tokens is None:
            self.tokens = self.first.text.split()
        row = line.text.split()
        if len(row) != len(self.tokens) or len(row) > _COUNTED_TOKENS:
            self.alike = False
            return
        self.differ.update(place for place, token in enumerate(row) if token != self.tokens[place])

    def says(self, numbered: set[int] | frozenset) -> str:
        """What the piece says on every page: the text to keep, or '' when it says nothing. The text is always one
        stretch of the piece as it is written: taking words out of the middle of it wrote 'Bank England Quarterly
        Bulletin' for 'Bank of England Quarterly Bulletin 3'.

        A page number says nothing (`_is_page_number`, `_is_page_count`). A piece whose copies are the same says its
        text when it holds a word besides the words a page is counted with ('PAGE' standing apart from its number). In
        a piece whose copies differ from page to page what differs is the number of the page. It is taken with what
        belongs to it: on either side the page words and marks (`_is_count_mark`), after it the word that joins it to
        a total and the total ('von 10', '/ 10'). The piece says what stands before that or after it,
        when that is two words or more, or one and a number written in parts (`_identifiers`): 'ACME Corp - Page 3 of 6' says
        'ACME Corp', 'Contract 4711/22 | Page 3' its contract, 'Seite 3 von 10' nothing. A piece with text on both sides of its
        count, one that differs in two places with words between, one of more than
        `_COUNTED_TOKENS` tokens and copies of different numbers of tokens say nothing."""
        first = self.first
        if not self.alike or _is_page_number(first, numbered) or _is_page_count(first.text):
            return ""
        if not self.differ:
            return first.text if _lettered(first.text) else ""
        tokens = self.tokens or []
        start, end = min(self.differ), max(self.differ) + 1
        if any(_WORD.search(tokens[place]) and not _DIGITS.search(tokens[place])
               for place in range(start, end) if place not in self.differ):
            return ""
        while start > 0 and _is_count_mark(tokens[start - 1]):
            start -= 1
        while end < len(tokens):
            if _is_count_mark(tokens[end]):
                end += 1
            elif end + 1 < len(tokens) and tokens[end].isalpha() and _DIGITS.search(tokens[end + 1]):
                end += 2  # the word that joins the number to a total, and the total: 'von 10'
            elif _NON_WORD.sub("", tokens[end]).isdigit() and end - 1 not in self.differ and _is_count_mark(tokens[end - 1]):
                end += 1  # the total after a mark or a page word: '/ 10', 'of 10'
            else:
                break
        if start > 0 and end < len(tokens):
            return ""
        rest = " ".join(tokens[:start] or tokens[end:])
        lettered = len(_lettered(rest))
        return rest if lettered >= 2 or (lettered and _identifiers(rest)) else ""


def _is_count_mark(token: str) -> bool:
    """Whether a token beside a page number is part of the count whatever stands around it: a page word, or a mark
    without letter or digit (a dash, a bar). A number is not: before the count it is a year or an ISSN ('Annual Report
    2024 - Page 3' says 'Annual Report 2024'), and taken with it the stretch ended on 'Juni', 'ISSN', 'No.'."""
    bare = _NON_WORD.sub("", token)
    return not bare or bare.casefold() in _PAGE_COUNT_WORDS


def _row_shape(row: list[_Line]) -> str:
    """The text of a row with digits masked. Rows of the same shape differing only in value ('12,345' and '67,890')
    count as one kind."""
    return "\t".join(_DIGITS.sub("#", line.text) for line in row)


def _is_column_value(row: list[_Line], alike: list[list[_Line]] | tuple) -> bool:
    """Whether `row` is a value of a body column: at least `_DATA_REPEATS` of the body rows of the same shape (`alike`)
    share its left edge or right edge."""
    aligned = sum(1 for other in alike if abs(other[0].x0 - row[0].x0) <= _TABLE_ROW_TOLERANCE
                  or abs(other[-1].x1 - row[-1].x1) <= _TABLE_ROW_TOLERANCE)
    return aligned >= _DATA_REPEATS


def _repeated_keys(per_page: list[dict[str, list[_Line]]], ratio: float = _REPEAT_RATIO) -> set[str]:
    """The keys of repeated lines that appear on `ratio` or more of the pages (at least 3 pages)."""
    counts = Counter(key for keys in per_page for key in keys)
    return {key for key, count in counts.items() if count >= max(3, len(per_page) * ratio)}


def _caption_lines(page: _Page) -> set[int]:
    """The ids of the lines attached above and below a ruled table at line spacing (`_CAPTION_GAP_RATIO`) — table
    title, unit, notes. Only lines overlapping the table horizontally are considered, stopping where the gap opens up
    in the direction away from the table."""
    attached: set[int] = set()
    for table in page.tables:
        beside = sorted((line for line in page.lines if line.x0 < table.x1 and table.x0 < line.x1), key=lambda line: line.top)
        edge = table.top
        for line in reversed([line for line in beside if line.top < table.top]):
            if edge - line.bottom > line.height * _CAPTION_GAP_RATIO:
                break
            attached.add(id(line))
            edge = min(edge, line.top)

        edge = table.bottom
        for line in (line for line in beside if line.bottom > table.bottom):
            if line.top - edge > line.height * _CAPTION_GAP_RATIO:
                break
            attached.add(id(line))
            edge = max(edge, line.bottom)
    return attached


def _edge_rows(rows: list[list[_Line]]) -> list[list[_Line]]:
    """The top two rows and the bottom two rows of the page (from a list of rows ordered top to bottom)."""
    return rows[:2] + rows[max(len(rows) - 2, 2):]


def _row_key(row: list[_Line], in_margin: bool, title_size: float, numbered: set[int] | frozenset = frozenset()) -> str:
    """The text of a row used for the repetition check. A single-fragment margin line ignores digits, and an edge line
    outside the margin must match down to the digits — so that chapter titles like "제1장", "제2장" are not removed.
    With several fragments, only the digits of page-number-shaped fragments are ignored.

    Even a margin line must match down to the digits if it is at least title size (`title_size` = body size ×
    `_HEADING_MIN_RATIO`) and not page-number-shaped. Page titles placed in the top margin band ('2025년 3월 영업
    실적') differed only in digits and were removed on every page (Pinned by: test_pdf.py::
    TestRepeatedMarginsAndBorderlessTables::test_large_page_titles_that_differ_only_in_a_number_are_kept).

    In a margin row of several fragments a fragment that is a page count (`_is_page_count`: 'Page 3 of 6', '5쪽 중 3쪽') has its
    page numbers ignored too: with only page-number-shaped fragments masked, 'Company … Page 3 of 6' differed on every page and
    stayed at the foot of each (Pinned by: test_pdf.py::TestRepeatedMarginsAndBorderlessTables::
    test_page_count_beside_other_footer_text_is_removed). Any other fragment must match down to the digits. Masking every
    fragment as a single-fragment line is masked made rows that differ only in a number or a date the same — 'Invoice No. 1001'
    beside 'Date: 2024-03-10', 'Subtotal 12 items' beside 'Carried forward 340' — and removed them from every page (Pinned by:
    test_margin_rows_that_differ_only_in_numbers_or_dates_are_kept in the same class). A single-fragment line keeps the wider
    rule: a running header mixing a date and a page number is one fragment, and the cost is the recorded gap of a body line
    that differs only in a page-number token.

    A roman numeral is masked only in the margin and only when it is one of `numbered` (`_counting_roman_numerals`).
    """
    numbered = numbered if in_margin else frozenset()
    if len(row) == 1:
        line = row[0]
        is_title = bool(title_size) and line.size >= title_size and not _is_page_number(line, numbered)
        if not in_margin or is_title:
            return line.text
        return _page_number_mask(line.text) if _is_page_number(line, numbered) else _page_number_blind(line.text)
    return "\t".join(_page_number_mask(line.text) if _is_page_number(line, numbered)
                     else _page_number_blind(line.text)
                     if in_margin and not (title_size and line.size >= title_size) and _is_page_count(line.text)
                     else line.text for line in row)


def _is_page_count(text: str) -> bool:
    """Is the fragment a page count written out with words ('Page 3 of 10', '3 of 10', '총 5쪽 중 3쪽')? Every token is a
    page-number token (`_page_number_token`), a page word (`_PAGE_COUNT_WORDS`) or punctuation, and one of them names the page
    ('page', 'of', '3쪽', 'p.3'). 'Continued on page 2' or 'Question 1 of 20' carries other words and is not one. A word for 'of'
    in another language names a count only between two numbers (`_between_page_numbers`)."""
    named = False
    tokens = text.split()
    for place, token in enumerate(tokens):
        word = _NON_WORD.sub("", token).lower()
        if word in _PAGE_COUNT_WORDS:
            named = True
        elif word in _PAGE_OF_WORDS:
            if not _between_page_numbers(tokens, place):
                return False
            named = True
        elif _page_number_token(token):
            named = named or _NON_WORD.sub("", _DIGITS.sub("", token)).lower() in _PAGE_COUNT_WORDS
        elif word:
            return False
    return named and _DIGITS.search(text) is not None


def _between_page_numbers(tokens: list[str], place: int) -> bool:
    """Does the word at `place` stand between the number of a page and the number of pages (`_PAGE_OF_WORDS`): a whole
    number before it and one after it that is no smaller and has `_PAGE_TOTAL_DIGITS` digits at most?"""
    if not 0 < place < len(tokens) - 1:
        return False
    before, after = _NON_WORD.sub("", tokens[place - 1]), _NON_WORD.sub("", tokens[place + 1])
    return (before.isdecimal() and after.isdecimal() and len(after) <= _PAGE_TOTAL_DIGITS and int(before) <= int(after))


def _is_page_number(line: _Line, numbered: set[int] | frozenset) -> bool:
    """Is the piece a page number: shaped like one in digits (`_PAGE_NUMBER`), or a roman numeral among `numbered`?"""
    return bool(_PAGE_NUMBER.match(line.text)) or id(line) in numbered


def _stands_apart(line: _Line, row: list[_Line], page: _Page) -> bool:
    """Does no other fragment of the row start within `_PAGE_NUMBER_APART` of the page width to the right of `line`? A page
    number beside its running head is on the far side of the row, or the head is; a list number is right before its text."""
    reach = page.width * _PAGE_NUMBER_APART
    return not any(other is not line and line.x1 <= other.x0 < line.x1 + reach for other in row)


def _counting_roman_numerals(pages: list[_Page], title_size: float) -> set[int]:
    """The ids of the margin lines below title size that are roman page numbers (`_ROMAN_PAGE_NUMBER`): numerals of one shape
    (case and what is around it) that count on with the pages, as page numbers do — at least `_ROMAN_RUN` of them, each at
    most `_ROMAN_PAGE_REACH` pages from the next, whose value minus their page number is the same ('ii', 'iii', 'iv' on pages
    4, 5 and 6).

    Only digits were page-number-shaped, so the 'i', 'ii', 'iii' of a book's front matter stayed at the foot of every page
    (Pinned by: test_pdf.py::TestRepeatedMarginsAndBorderlessTables::test_roman_page_numbers_are_removed). Taking every piece of
    that shape for a page number removed marks, sizes, grades and clause markers repeated in the margin ('X' and 'V' marks
    beside the top and bottom statements of a page, 'Size' beside 'L' or 'XL', a 'C' in the middle of a result row, '(ii)'
    beside its clause) and section labels 'I' to 'VI' in a large font
    (Pinned by: test_roman_letters_that_do_not_count_with_the_pages_are_kept in the same class). Known accepted gaps: section
    labels below title size alone in the margin, one per page counting with the pages, cannot be told from upper-case page
    numbers and are removed; front matter of only two numbered pages ('i', 'ii', then '1') keeps its numbers.
    """
    runs: dict[tuple[tuple[str, str, bool], int], dict[int, list[_Line]]] = {}  # (shape, value − page) → page → its lines
    for page in pages:
        if page.simple:
            continue
        for line in page.lines:
            roman = _ROMAN_PAGE_NUMBER.match(line.text)
            if roman is not None and roman.group(1) and not (title_size and line.size >= title_size) and _in_margin(line, page):
                shape = (line.text[:roman.start(1)], line.text[roman.end(1):], roman.group(1).islower())
                offset = _roman_value(roman.group(1)) - page.number
                runs.setdefault((shape, offset), {}).setdefault(page.number, []).append(line)
    numbered: set[int] = set()
    for by_page in runs.values():
        run: list[int] = []
        for number in [*sorted(by_page), None]:
            if run and (number is None or number - run[-1] > _ROMAN_PAGE_REACH):
                if len(run) >= _ROMAN_RUN:
                    numbered.update(id(line) for page_number in run for line in by_page[page_number])
                run = []
            if number is not None:
                run.append(number)
    return numbered


def _roman_value(numeral: str) -> int:
    """The value of a valid roman numeral ('xiv' → 14)."""
    values = [_ROMAN_VALUES[letter] for letter in numeral.lower()]
    return sum(-value if value < after else value for value, after in zip(values, [*values[1:], 0], strict=True))


def _page_number_mask(text: str) -> str:
    """A page-number-shaped piece with its number masked: its digits, or its roman numeral."""
    roman = None if _PAGE_NUMBER.match(text) else _ROMAN_PAGE_NUMBER.match(text)
    return text[:roman.start(1)] + "#" + text[roman.end(1):] if roman is not None and roman.group(1) else _DIGITS.sub("#", text)


def _page_number_blind(text: str) -> str:
    """The text with '#' masking only the digits of tokens that can be a page number. If the whole text is
    page-number-shaped (`_PAGE_NUMBER`), all of its digits are masked.

    A token is masked only when what remains after removing the digits is punctuation only, a page word
    (`_PAGE_WORDS`) or a single ASCII letter ('3', '3/10', '3쪽', 'p.3', '2024-01-05', 'A-1'). Masking every digit of a
    margin line removed single-fragment value lines differing only in digits from page to page ('소계 12건',
    '소계 7건') as repeated lines. A running header mixing a date and page count ('2024-01-05 보고서 3쪽') has all its
    tokens masked and is still removed (Pinned by: test_pdf.py::
    TestRepeatedMarginsAndBorderlessTables::test_margin_lines_with_a_count_that_differs_per_page_are_kept).

    Value-shaped tokens (`_VALUE_TOKEN`: '3,450,000', '6.8%', '₩1,234', '1.5') are not masked even though they have
    nothing but punctuation besides digits. '실지급액: 3,450,000', '전기이월 잔액: 1,000,000' and '증감률 6.8%' placed
    in the margin of every page were removed as repeated lines (Pinned by:
    test_margin_lines_with_amounts_or_rates_that_differ_per_page_are_kept in the same class).
    """
    if _PAGE_NUMBER.match(text):
        return _DIGITS.sub("#", text)

    return _TOKEN.sub(lambda match: _DIGITS.sub("#", match.group()) if _page_number_token(match.group()) else match.group(), text)


def _page_number_token(token: str) -> bool:
    """Can the token be a page number: it has digits, is not a value (`_VALUE_TOKEN`), and without its digits only
    punctuation, a page word (`_PAGE_WORDS`) or a single ASCII letter remains."""
    if not _DIGITS.search(token) or _VALUE_TOKEN.search(token):
        return False
    rest = _NON_WORD.sub("", _DIGITS.sub("", token)).lower()
    return not rest or rest in _PAGE_WORDS or (len(rest) == 1 and rest.isascii())
