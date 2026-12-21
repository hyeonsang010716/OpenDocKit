"""Listings of code on a PDF page: found, and written as code blocks with their indentation.

A PDF has no code blocks. A listing is lines of text in a font of fixed pitch, and read as text it lost what the font shows:
the indentation (which is syntax in Python and YAML), the blank lines, the columns of its comments, and a line that starts
with `#` was a heading or got a backslash.

A fixed pitch alone says little: press releases, forms, receipts, court papers and Japanese prose are set in one too. A
block is taken for code only when its lines read as code as well (`_reads_as_code`), and everything that is not taken goes on as
it did: this module changes nothing on a page where it finds no code.
"""

from bisect import bisect_left, bisect_right
from dataclasses import dataclass, replace
from itertools import pairwise
import re
import statistics

from opendockit._compat import sum
from opendockit.extractors._pdf_chars import _drawn_text
from opendockit.extractors._pdf_model import _Line, _Page
from opendockit.extractors._pdf_outline import _squeezed


# How far the widths of the letters of a font of fixed pitch may lie apart, in shares of the character size
_WIDTH_SPREAD = 0.02
# Letters and signs that are narrow in every proportional font. A font is of fixed pitch when some of these and some other
# letters were seen, all equally wide (figures say nothing: they are equally wide in most fonts)
_NARROW = frozenset("ijltfrI.,:;'|()[]!")
_FIGURES = frozenset("0123456789")
_LETTERS_SEEN_MIN = 5
# How far off a whole number of characters a line may start to stand on the grid of its block, in characters
_GRID_TOLERANCE = 0.2
# The largest step from one line of a block to the next, in line heights: two blank lines between functions
_LINE_STEP_MAX = 4.5
# ... and of a line that starts off the grid: LaTeX sets the indentation of a listing in units of its own
_NEXT_LINE_MAX = 1.8
# A line of code is not set larger than the text around it. A command set as a title is
_SIZE_MAX_RATIO = 1.1
# A document whose text itself is set in a font of fixed pitch (a typescript, a memo) shows no code by its font: this share of
# the letters must stand in other fonts
_OTHER_FONTS_MIN = 0.2
# The share of the lines of a block that read as code
_CODE_LINES_MIN = 0.3
_CJK_LETTERS_MAX = 0.4
# The listings that show which font a document sets its code in
_CODE_BLOCKS_MIN = 3
# The longest indentation written, in characters
_INDENT_MAX = 120
# How far from the code the number of a line may end, in characters, and how far apart the numbers may start or end, in points
_NUMBER_GAP_MAX = 6.0
_NUMBERS_APART_MAX = 1.5
# A second column of text: this share of the width of the page, and this many lines of it beside others
_COLUMN_WIDTH_MIN = 0.2
_COLUMN_LINES_MIN = 3
_COLUMNS_MAX = 6
# How far apart two pieces of a line of code may stand that is no comment, in characters
_PIECE_GAP_MAX = 30
# How often a page is looked at again because a listing on it broke, before it is read without any
_LOOKS_MAX = 3

_CJK = re.compile(r"[\u1100-\u11ff\u3040-\u30ff\u3400-\u9fff\uac00-\ud7a3\uff66-\uff9f]")
# The prompt of a session: what the program answers under it is part of the listing
_PROMPT = re.compile(r"(?:>>> ?\S|(?:[\w.-]+@[\w.-]+[^$#\n]{0,40}|\[[^\]\n]{1,60}\])[$#] [a-z./~]"
                     r"|[A-Z]:\\[^>\n]{0,80}> ?\S|PS [A-Z]:|In \[\d+\]: \S)")
_SHELL_PROMPT = re.compile(r"[$%#] (?=[a-z./~])")
# Programs run from a shell, and the first words after them that no sentence has there
_PROGRAM = (r"(?:sudo\s+)?(?:git|pip3?|npm|npx|yarn|apt(?:-get)?|yum|dnf|brew|docker|kubectl|curl|wget|cd|mkdir|chmod|chown|cp|mv|rm|ls|cat|echo"
            r"|export|python3?|java|javac|gcc|make|cmake|cargo|systemctl|ssh|scp|tar|rpm|conda|uv|source|grep|sed|awk|find|ps|kill)")
_COMMAND = re.compile(
    _PROGRAM + r"(?:\s+(?:add|branch|checkout|clean|clone|commit|compose|config|create|diff|exec|fetch|init|install|log|merge|pull|push|rebase"
    r"|remote|reset|run|show|stash|status|sync|tag|uninstall|update|upgrade)\b(?!\s+[a-z]+\s+[a-z]+\s+[a-z]+)"
    r"|\s(?:.*\s)?(?:--?\w|[./~$\"'*<>|&]|[\w-]+[./=:@_]\w).*)")
# A line of code no line of text looks like
_STATEMENT = re.compile(r"""
    def\s\w+\s*\(|class\s(?:[A-Z_]\w*\s*:$|\w+\()                         # Python
    |(?:else|try|finally):$
    |import\s+[\w.]+(?:\s+as\s+\w+)?(?:\s*,\s*[\w.]+(?:\s+as\s+\w+)?)*;?$|import\s*[{*].*
    |from\s+[\w.]+\s+import\s+(?:\w+(?:\s+as\s+\w+)?(?:\s*,\s*\w+(?:\s+as\s+\w+)?)*,?|\*|\(.*)$
    |(?:if|for|while|switch|catch|foreach|else\s+if|\}\s*else)\s*\(.*[;{)]$
    |\}?\s*(?:else|do|try|finally)\s*\{$
    |\#\s*include\s*[<"]|\#(?:define|ifdef|ifndef|endif|pragma)\b|\#!\s*/
    |</[A-Za-z][\w:.-]*>|<[A-Za-z][\w:.-]*(?:\s+[\w:.@-]+\s*=\s*["'{][^<>]*)\s*/?>|<[A-Za-z][\w:.-]*\s*/>|<!--|<!DOCTYPE|<\?\w   # markup
    |\\(?:begin|end|usepackage|documentclass|includegraphics|newcommand|section|label|cite)\b\s*[\[{]
    |SELECT\s+(?:.*[*(?].*|[\w.,"\s]+\sFROM\s+[\w."]+\s*(?:[;,)]|(?:WHERE|JOIN|LEFT|INNER|ORDER|GROUP|LIMIT|AS)\b.*|$)[^\n]*)
    |INSERT\s+INTO\s+\S+\s*(?:\(|VALUES\b).*|UPDATE\s+\S+\s+SET\s+\S+\s*=.*|DELETE\s+FROM\s+\S+(?:;|\s+WHERE\b.*)
    |(?:CREATE|ALTER|DROP)\s+(?:TABLE|INDEX|VIEW|DATABASE|FUNCTION)\s+\S+\s*(?:[;(].*|(?:IF|ADD|ON|AS)\b.*|$)
    |"[\w$.-]+"\s*:\s*[\[{"'\d\-tfn]                                         # JSON
    """, re.VERBOSE)
# A line of code that begins as a sentence may: it is one when what follows is no run of words (`_prose`)
_KEYWORD = re.compile(r"""
    (?:async\s+)?(?:if|elif|while|for|with|except|match|case)\s(?P<head>.+):$
    |(?:return|raise|yield|await|throw|goto|del|assert)\s(?P<value>[^!?]*[;)\]}'"\w])$
    |(?:export\s+)?(?:let|const|var|function|func|fn|public|private|protected|static|struct|enum|interface|namespace|package|typedef|void|int|char
        |double|float|bool|auto|unsigned|extern)\s+(?P<declared>[\w*&<>\[\]:.]+.*[;{(=,)}])$
    |(?:[a-z_$][\w.$]*|[A-Za-z_$][\w$]*[.\[_][\w.$\[\]'"]*|[A-Z])\s*(?:=|\+=|-=|\*=|/=|:=|<-|==|=>)\s*(?P<set>[^\s=].*)   # an assignment
    |[A-Za-z_$][\w$]*(?:(?:\.|::|->)[A-Za-z_$][\w$]*)*\((?P<call>[^()]*(?:\([^()]*\)[^()]*)*)\)\s*[;:{,]?$
    """, re.VERBOSE)
_IN_QUOTES = re.compile(r"\"[^\"]*\"|'[^']*'")
_COMMENT_AT_END = re.compile(r"\s(?:#|//|/\*).*$")
_WORDS_OF_CODE = (r"(?:if|elif|else|and|or|not|in|is|for|from|as|await|new|lambda|return|const|static|final|void|int|char|double|float|bool"
                  r"|boolean|string|unsigned|long|short|public|private|protected|class|struct|enum|abstract|async|function|extends|implements|throws)")
_TWO_WORDS = re.compile(rf"(?<![\w.$-])(?!{_WORDS_OF_CODE}\s)[A-Za-z]{{2,}}\s+(?!{_WORDS_OF_CODE}\b)[A-Za-z]{{2,}}(?![\w(\[.=:-])")
# Four words in a row: a line of text, which a block that holds no statement must not be made of
_SENTENCE = re.compile(r"(?:[A-Za-z]{2,},?\s+){3}[A-Za-z]{2,}")
_MARKS_OF_CODE = re.compile(r"[()\[\]{}=+*<>_\"'|&%]|\w\.\w|\d|\bin\b")
# Signs that stand in code more than in text, anywhere in the line: they count only in a block that holds a statement
_SIGNS = re.compile(r"[;{]$|::|\w->\w|=>|&&|\|\||[!=]=|\s=\s|\w\(\)|\w\.\w+\("
                    r"|\s--?[a-z][\w-]*(?:\s|=|$)|^(?:#|//|/\*|\*/|\.\.\. |\.\.\.$|@\w|[}\])]+[;,)]*$|<\w"
                    r"|(?:return|raise|yield|import|pass|break|continue)\b)"
                    r"|\[['\"\w]+\]|^[\[{]")
# A line of a file of settings (YAML), its key in `key`; a block of nothing else, on more than one indentation, is one
_SETTING = re.compile(r"(?:- )?(?P<key>[a-z_][\w.-]*:)(?: \S.*)?$|- \S")
# A longer line is no statement: the patterns look at every place of it more than once
_STATEMENT_MAX = 400
# What a comment or a text in quotes opens with
_OPENS_TEXT = re.compile(r"#|//|/\*|--|<!--|['\"%;]")
_OPENS_COMMENT = re.compile(r"#|//|/\*|--|<!--|;|%")
_LINE_NUMBER = re.compile(r"\d{1,5}$")


@dataclass
class _Block:
    """Lines of fixed pitch that stand on one grid, one below the other. `rows` holds the pieces of each line."""
    pitch: float
    left: float
    rows: list[list[_Line]]

    @property
    def bottom(self) -> float:
        return max(line.bottom for line in self.rows[-1])

    @property
    def right(self) -> float:
        return max(line.x1 for row in self.rows for line in row)


class _ByHeight:
    """The lines of a page by their middle, so that a block looks at the lines beside it and not at the whole page, and where its
    second column of text begins."""

    def __init__(self, lines: list[_Line], width: float) -> None:
        self._lines = sorted(lines, key=lambda line: line.top + line.bottom)
        self._middles = [(line.top + line.bottom) / 2 for line in self._lines]
        self._columns = self._second_columns(width * _COLUMN_WIDTH_MIN)

    def _second_columns(self, wide: float) -> list[float]:
        """The left edges of the columns of text to the right of another, from left to right."""
        text = [line for line in self._lines if line.x1 - line.x0 >= wide]
        edges: dict[int, list[float]] = {}
        for at, line in enumerate(text):
            for other in text[at + 1:at + 1 + _COLUMNS_MAX]:
                left, right = (line, other) if line.x0 < other.x0 else (other, line)
                if left.x1 < right.x0 and right.typed is None and min(left.bottom, right.bottom) - max(left.top, right.top) > 0:
                    edges.setdefault(round(right.x0 / 6), []).append(right.x0)
        return sorted(min(found) for found in edges.values() if len(found) >= _COLUMN_LINES_MIN)

    def column(self, line: _Line) -> int:
        return bisect_right(self._columns, line.x0 + 3)

    def beside(self, block: _Block, below: float = 0.0) -> list[_Line]:
        """The lines at the height of a block, and `below` it, in its column."""
        top, column = min(line.top for line in block.rows[0]), self.column(block.rows[0][0])
        return [line for line in self._lines[bisect_left(self._middles, top):bisect_right(self._middles, block.bottom + below)]
                if self.column(line) == column]


def _prose(text: str) -> bool:
    """Whether two words stand side by side as in a sentence, outside quotes and comments and other than words of a programming language."""
    return bool(_TWO_WORDS.search(_IN_QUOTES.sub("0", _COMMENT_AT_END.sub("", text))))


def _is_statement(line: str) -> bool:
    """Whether a line is one only code holds. What a sentence may begin with as well (`return the form to the office`, `make sure`,
    `for example:`, `Name = John`) is none (Pinned by: test_pdf_code.py::TestNoListing::test_words_of_code_in_sentences)."""
    if len(line) > _STATEMENT_MAX:
        return False
    if _PROMPT.match(line) or _STATEMENT.match(line) or _COMMAND.match(line):
        return True
    if prompt := _SHELL_PROMPT.match(line):
        rest = line[prompt.end():]
        return bool(_COMMAND.match(rest) or re.match(_PROGRAM + "$", rest) or re.match(r"[./~]|[\w-]+\s+(?:.*\s)?--?\w", rest))
    found = _KEYWORD.match(line)
    if not found:
        return False
    kind, rest = next((kind, text) for kind, text in found.groupdict().items() if text is not None)
    if _prose(rest):
        return kind == "declared" and line.endswith("{")
    if kind == "call":
        return not re.match(r"[A-Z][a-z]+\(\w?\)", line)  # Section(a)
    return kind in ("set", "declared") or bool(_MARKS_OF_CODE.search(rest))


def _fixed_fonts(chars: list[dict]) -> dict[str, float]:
    """The fonts of a page that are of fixed pitch, each with its width in character sizes, by how wide its letters stand on the
    page: a name says it of some fonts only. A proportional font is out at its second letter, so a page pays for one look at
    each character (Pinned by: test_pdf_code.py::TestFixedPitch)."""
    width: dict[str, float] = {}
    seen: dict[str, set[str]] = {}
    out: set[str] = set()
    for char in chars:
        font = char["fontname"]
        if font in out:
            continue
        text = char["text"]
        if len(text) != 1 or not "!" <= text <= "~" or not char["size"] > 0:
            continue
        share = (char["x1"] - char["x0"]) / char["size"]
        if font not in width:
            width[font], seen[font] = share, {text}
        elif abs(share - width[font]) > _WIDTH_SPREAD:
            out.add(font)
        else:
            seen[font].add(text)
    fixed = {font: share for font, share in width.items()
             if font not in out and share > _WIDTH_SPREAD and len(seen[font]) >= _LETTERS_SEEN_MIN
             and seen[font] & _NARROW and seen[font] - _NARROW - _FIGURES}
    # The slanted or bold face of a comment or a keyword shows too few letters on some pages, that of a prompt only `>`: as
    # wide as a fixed one, it is one
    return fixed | {font: share for font, share in width.items() if fixed and font not in out and font not in fixed
                    and any(abs(share - known) <= _WIDTH_SPREAD for known in fixed.values())}


def _after_line_number(ink: list[dict], fixed: dict[str, float]) -> int:
    """How many characters at the start of a line are its number: figures in another font or size than the text a space after
    them; 0 for none."""
    count = 0
    while count < len(ink) and ink[count]["text"] in _FIGURES:
        count += 1
    if not 0 < count <= 5 or count == len(ink):
        return 0
    last, text = ink[count - 1], ink[count]
    other = last["fontname"] != text["fontname"] or abs(last["size"] - text["size"]) > text["size"] * 0.05
    return count if other and text["fontname"] in fixed and text["x0"] - last["x1"] > text["size"] * 0.2 else 0


def _as_typed(chars: list[dict], fixed: dict[str, float]) -> tuple[float, float, str, str] | None:
    """The pitch of a line, where its first character stands, its text with every space it shows and its number, or None for a line that is
    not set in a font of fixed pitch as a whole. A comment in Korean may come from another font: a font of fixed pitch often has
    no such letters. The number of the line, set in another font before it, is no part of the text (`_line_numbers`)."""
    if not fixed:
        return None
    ink = sorted((char if char["text"] != "\xad" else {**char, "text": _drawn_text(char["text"])} for char in chars if char["text"].strip()),
                 key=lambda char: char["x0"])
    start = _after_line_number(ink, fixed)
    number, ink = "".join(char["text"] for char in ink[:start]), ink[start:]
    # From the first character outside ASCII on, a comment may be set in another font as a whole
    other = next((index for index, char in enumerate(ink) if not char["text"].isascii()), len(ink))
    ascii_ink = ink[:other]
    if not ascii_ink or not all(char["fontname"] in fixed and char.get("upright", True) and len(char["text"]) == 1 for char in ascii_ink):
        return None  # `(cid:0)`, a glyph without Unicode, reads as a call
    sizes = [char["size"] for char in ascii_ink]
    if max(sizes) > min(sizes) * 1.05:
        return None  # a raised or lowered sign, small capitals
    pitch = fixed[ascii_ink[0]["fontname"]] * sizes[0]
    if not pitch > 0:
        return None
    parts = [ink[0]["text"]]
    for before, char in pairwise(ink):
        gap = (char["x0"] - before["x1"]) / pitch
        if gap < -0.5:
            return None  # drawn over each other
        parts.append(" " * min(round(gap), _INDENT_MAX) + char["text"])
    return pitch, ink[0]["x0"], "".join(parts), number


def _mark_code(pages: list[_Page], titles: dict[int, set[str]], body_size: float) -> None:
    """The lines of each listing put together, one `_Line` for each line of code (`_Line.code`), in the place of its first line.

    Before the tables without rules are looked for: the columns of the comments of a listing are none
    (Pinned by: test_pdf_code.py::TestListing::test_comments_in_a_column_are_no_table)."""
    typed = sum(line.letters for page in pages for line in page.lines if line.typed)
    letters = sum(line.letters for page in pages for line in page.lines)
    if not typed or letters - typed < letters * _OTHER_FONTS_MIN:
        return
    found: list[tuple[_Page, list[tuple[_Block, list[_Line], bool]]]] = []
    for page in pages:
        if page.simple or page.values_in_place or page.leftwards:
            continue  # the values of a form are often typed
        lines = [line for line in page.lines if line.typed and not line.gone and not line.marked
                 and _shows_all(line) and (not body_size or line.size <= body_size * _SIZE_MAX_RATIO)
                 and _squeezed(line.text) not in titles.get(page.number, ())]
        if lines:
            by_height = _ByHeight(page.lines, page.width)
            found.append((page, [(block, numbers, _reads_as_code(block)) for block in _blocks(page, lines, by_height)
                                 if (numbers := _line_numbers(by_height, block)) is not None]))
    if not any(sure for _, blocks in found for _, _, sure in blocks):
        return
    code_pitches = _pitches_of_code([(block, sure) for _, blocks in found for block, _, sure in blocks])
    number = 0
    for page, blocks in found:
        for block, numbers, sure in blocks:
            if sure or (round(block.pitch, 1) in code_pitches and _may_belong_to_code(_rows_of(block))):
                number += 1
                page.listings[number] = ([*(line for row in block.rows for line in row), *numbers], _written(block, number))
        if page.listings:
            page.lines_as_read = page.lines
            page.lines = _with_listings(page)


def _may_belong_to_code(texts: list[str]) -> bool:
    """Whether a block in the pitch of the code that does not read as code itself may be a listing: no text of another script, not
    mostly sentences, and more than one line or a statement (Pinned by: test_pdf_code.py::TestListing::test_a_quotation_beside_listings)."""
    if _mostly_cjk(texts) or sum(1 for text in texts if _SENTENCE.search(text[:_STATEMENT_MAX])) * 2 >= len(texts):
        return False
    return len(texts) > 1 or _is_statement(texts[0].strip())


def _shows_all(line: _Line) -> bool:
    """Whether the text of a line as it is typed holds everything its text does: a bullet drawn as a shape, a check box and the mark of
    a raised figure are written into the text alone, and a listing would lose them."""
    return "".join(line.text.split()) == "".join((line.typed[3] + line.typed[2]).split())


def _with_listings(page: _Page) -> list[_Line]:
    """The lines of the page as they were read, those of each of its listings replaced by the lines made of them."""
    place = {id(line): index for index, line in enumerate(page.lines_as_read)}
    made: dict[int, list[_Line]] = {}
    gone: set[int] = set()
    for own, written in page.listings.values():
        made[min(place[id(line)] for line in own)] = written
        gone.update(id(line) for line in own)
    return [line for index, old in enumerate(page.lines_as_read)
            for line in (*made.get(index, ()), *(() if id(old) in gone else (old,)))]


def _drop_broken_listings(page: _Page, looks: int) -> bool:
    """Whether some line of a listing became part of something else (a table, a line joined to the text beside it) or got the
    mark of a note: such a
    listing is none, and the page has to be looked at again without it.

    Deliberate: half a code block is worse than none, and the lines cannot be put back after the fact: the table that took
    one of them was built of the lines made for the listing. After `_LOOKS_MAX` looks none of the listings of the page is
    tried again: a page with a thousand of them would be read a thousand times (Pinned by: test_pdf_code.py::TestBrokenListings)."""
    present = {id(line) for line in page.lines}
    broken = [number for number, (_, written) in page.listings.items()
              if any(id(line) not in present or line.text != " ".join(line.code[1].split()) for line in written)]
    for number in broken if looks < _LOOKS_MAX else list(page.listings) if broken else ():
        del page.listings[number]
    return bool(broken)


def _pitches_of_code(blocks: list[tuple[_Block, bool]]) -> set[float]:
    """The pitches a document sets its code in: `_CODE_BLOCKS_MIN` listings or more that read as code, and at least half of the
    lines of every block of that pitch. What such a document sets in it beside them is what a program printed or a file of
    settings, which hold no statement (Pinned by: test_pdf_code.py::TestListing::test_output_beside_listings_is_a_listing)."""
    of_pitch: dict[float, list[tuple[int, bool]]] = {}
    for block, sure in blocks:
        of_pitch.setdefault(round(block.pitch, 1), []).append((len(block.rows), sure))
    return {pitch for pitch, sizes in of_pitch.items()
            if sum(1 for _, sure in sizes if sure) >= _CODE_BLOCKS_MIN
            and sum(rows for rows, sure in sizes if sure) * 2 >= sum(rows for rows, _ in sizes)}


def _blocks(page: _Page, lines: list[_Line], by_height: _ByHeight) -> list[_Block]:
    """The blocks the lines of fixed pitch of a page make, from top to bottom. A line belongs to the block above it when it stands
    on its grid not far under it, or right under it, and with no other text, table or picture between."""
    others = _others(page, lines)
    tops = [top for top, *_ in others]
    blocks: list[_Block] = []
    open_blocks: list[_Block] = []
    for line in sorted(lines, key=lambda line: (line.top + line.bottom, line.x0)):
        pitch, left, *_ = line.typed
        middle, height = (line.top + line.bottom) / 2, line.height
        for block in reversed(open_blocks):
            row = block.rows[-1]
            steps = (left - block.left) / block.pitch
            if abs(pitch - block.pitch) > block.pitch * _WIDTH_SPREAD or by_height.column(line) != by_height.column(row[0]):
                continue
            on_grid = abs(steps - round(steps)) <= _GRID_TOLERANCE
            if abs(middle - (row[-1].top + row[-1].bottom) / 2) <= height * 0.3:
                if not on_grid:
                    continue
                gap = (line.x0 - max(piece.x1 for piece in row)) / pitch
                if gap < -0.5 or (gap > _PIECE_GAP_MAX and not _OPENS_COMMENT.match(line.typed[2])):
                    continue
                row.append(line)
                break
            if (middle - (row[-1].top + row[-1].bottom) / 2 <= height * (_LINE_STEP_MAX if on_grid else _NEXT_LINE_MAX)
                    and not _between(others, tops, block.bottom, line.top, min(block.left, left), max(block.right, line.x1))):
                block.rows.append([line])
                block.left = min(block.left, left)
                break
        else:
            blocks.append(_Block(pitch, left, [[line]]))
            open_blocks.append(blocks[-1])
        open_blocks = [block for block in open_blocks if line.top - block.bottom <= height * _LINE_STEP_MAX][-8:]
    for block in blocks:
        _take_comments(by_height, block)
    return blocks


def _take_comments(by_height: _ByHeight, block: _Block) -> None:
    """The comments that stand on the lines of a block in a font of their own, because that of the code has no Hangul or
    Han letters, put at the end of their lines (Pinned by: test_pdf_code.py::TestListing::test_a_comment_in_another_script_stays_on_its_line)."""
    middles = [(row[0].top + row[0].bottom) / 2 for row in block.rows]
    for line in by_height.beside(block):
        if line.typed is not None or not _CJK.match(line.text.lstrip()[:1]):
            continue
        middle = (line.top + line.bottom) / 2
        at = min(bisect_left(middles, middle - line.height * 0.3), len(middles) - 1)
        row = block.rows[at]
        if (abs(middles[at] - middle) <= line.height * 0.3 and _OPENS_TEXT.search(row[-1].typed[2])
                and -block.pitch <= line.x0 - row[-1].x1 <= block.pitch * 3):
            line.typed = (block.pitch, line.x0, line.text, "")
            row.append(line)


def _others(page: _Page, lines: list[_Line]) -> list[tuple[float, float, float, float]]:
    """(top, bottom, x0, x1) of everything on the page but `lines`, by height."""
    own = {id(line) for line in lines}
    return sorted([*((line.top, line.bottom, line.x0, line.x1) for line in page.lines if id(line) not in own),
                   *((table.top, table.bottom, table.x0, table.x1) for table in page.tables),
                   *((top, bottom, x0, x1) for x0, top, x1, bottom, _ in page.figures if bottom - top < page.height / 2)])


def _between(others: list[tuple[float, float, float, float]], tops: list[float], upper: float, lower: float, left: float,
             right: float) -> bool:
    """Whether something stands between two heights and over the span of a block."""
    first, last = bisect_left(tops, upper - 1), bisect_right(tops, lower)
    return any(x0 < right and left < x1 and (top + bottom) / 2 < lower for top, bottom, x0, x1 in others[first:last])


def _line_numbers(by_height: _ByHeight, block: _Block) -> list[_Line] | None:
    """The numbers printed to the left of the lines of a listing, which are left out as they are in HTML (`_unwrap_line_numbered_code`);
    none for most. None when other text stands on the lines of the block: names of commands beside what they do are the
    column of a table, or the terms of a list."""
    own = {id(line) for row in block.rows for line in row}
    middles = [statistics.median((line.top + line.bottom) / 2 for line in row) for row in block.rows]
    step, height = _line_step(middles) or block.rows[0][0].height * 1.2, block.rows[0][0].height
    if any(line.typed[3] for row in block.rows for line in row[1:]):
        return None  # a figure between two pieces of a line is no number of it
    beside: set[int] = set()
    numbered = [(middles[at], int(row[0].typed[3])) for at, row in enumerate(block.rows) if row[0].typed[3]]
    joined, alone = len(numbered), []
    for line in by_height.beside(block, below=step * 2.5):
        if id(line) in own:
            continue
        middle = (line.top + line.bottom) / 2
        if 0 <= block.left - line.x1 <= block.pitch * _NUMBER_GAP_MAX and _LINE_NUMBER.match(line.text.strip()):
            numbered.append((middle, int(line.text.strip())))  # that of a blank line stands beside no line of the block
            alone.append(line)
            continue
        at = bisect_left(middles, middle - height * 0.25)
        if at < len(middles) and middles[at] <= middle + height * 0.25:
            beside.add(at)
    numbered.sort()
    counted = len(numbered) > 1 and all(0 < after[1] - before[1] <= round((after[0] - before[0]) / step) for before, after in pairwise(numbered))
    if counted and alone:  # one under the other, as the numbers of lines are
        counted = min(max(ends) - min(ends) for ends in ([line.x0 for line in alone], [line.x1 for line in alone])) <= _NUMBERS_APART_MAX
    if not counted:
        if joined:
            return None  # figures before the lines that number nothing: they are not left out
        for line in alone:
            beside.add(min(bisect_left(middles, (line.top + line.bottom) / 2 - height * 0.25), len(middles) - 1))
    return (alone if counted else []) if len(beside) * 2 <= len(middles) else None


def _line_step(middles: list[float]) -> float:
    """The step from one line of a listing to the next, 0 for a single line: the smallest that is no two lines set closer than the others."""
    steps = [after - before for before, after in pairwise(middles) if after > before]
    return min((step for step in steps if step >= statistics.median(steps) * 0.4), default=0.0)


def _rows_of(block: _Block) -> list[str]:
    """The lines of a block as they are typed, with their indentation and the spaces between their pieces."""
    texts = []
    for row in block.rows:
        text, end = "", block.left
        for piece in row:
            _, left, typed, _ = piece.typed
            text += " " * max(1 if text else 0, min(round((left - end) / block.pitch), _INDENT_MAX)) + typed
            end = piece.x1 if piece.x1 > left else left + len(typed) * block.pitch
        texts.append(text)
    return texts


def _mostly_cjk(texts: list[str]) -> bool:
    """Whether the lines hold no letters, or many Hangul, kana and Han ones: a font of these scripts is of fixed pitch by nature."""
    letters = [char for text in texts for char in text if char.isalpha()]
    return not letters or sum(1 for char in letters if _CJK.match(char)) > len(letters) * _CJK_LETTERS_MAX


def _reads_as_code(block: _Block) -> bool:
    """Whether the lines of a block of fixed pitch are code: a session with a prompt, or statements in enough of its lines.

    Deliberate: the words of the lines decide, not the font. Of 647 real PDFs with a font of fixed pitch, 33 hold a block a loose
    test for signs takes and 7 of those are code (Pinned by: test_pdf_code.py::TestNoListing)."""
    texts = _rows_of(block)
    if _mostly_cjk(texts):
        return False
    lines = [text.strip() for text in texts]
    statements = [_is_statement(line) for line in lines]
    if len(lines) == 1:
        return statements[0] and not block.rows[0][0].bold and any(
            sign(lines[0]) for sign in (_MARKS_OF_CODE.search, _COMMAND.match, _SHELL_PROMPT.match, _PROMPT.match))
    if statements[0] and (_PROMPT.match(lines[0]) or _SHELL_PROMPT.match(lines[0])):
        return True
    if len(lines) > 2 and len({len(text) - len(line) for text, line in zip(texts, lines, strict=True)}) > 1:
        settings = [_SETTING.match(line) for line in lines]
        if all(settings) and sum(1 for setting in settings if setting["key"]) * 2 >= len(lines):
            return True
    signs = sum(1 for line, statement in zip(lines, statements, strict=True) if statement or _SIGNS.search(line[:_STATEMENT_MAX]))
    return any(statements) and signs >= max(2, len(lines) * _CODE_LINES_MIN)


def _written(block: _Block, number: int) -> list[_Line]:
    """One line for each line of the listing, with what stands in the code block for it (`_Line.code`): a blank line where the
    listing leaves one."""
    texts = _rows_of(block)
    middles = [statistics.median((line.top + line.bottom) / 2 for line in row) for row in block.rows]
    steps = [after - before for before, after in pairwise(middles)]
    usual = _line_step(middles)
    made = []
    for index, (row, text) in enumerate(zip(block.rows, texts, strict=True)):
        blank = round(steps[index - 1] / usual) - 1 if index and usual else 0
        made.append(replace(row[0], top=min(line.top for line in row), bottom=max(line.bottom for line in row),
                            x0=min(line.x0 for line in row), x1=max(line.x1 for line in row), text=" ".join(text.split()),
                            parts=(), fine_parts=(), letters=sum(line.letters for line in row), digits=sum(line.digits for line in row),
                            bold=False, italic=False, first_word=None, code=(number, "\n" * min(max(blank, 0), 2) + text)))
    return made


def _code_text(lines: list[_Line]) -> str:
    """The code block of a listing."""
    code = "\n".join(line.code[1] for line in lines).strip("\n")
    longest = max((len(run) for run in re.findall(r"`{3,}", code)), default=2)
    fence = "`" * (longest + 1)
    return f"{fence}\n{code}\n{fence}"
