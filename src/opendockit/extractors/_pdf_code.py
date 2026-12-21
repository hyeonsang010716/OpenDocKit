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
# How often a page is looked at again because a listing on it broke, before it is read without any
_LOOKS_MAX = 3

_CJK = re.compile(r"[\u1100-\u11ff\u3040-\u30ff\u3400-\u9fff\uac00-\ud7a3\uff66-\uff9f]")
# The prompt of a session: what the program answers under it is part of the listing
_PROMPT = re.compile(r"(?:>>> ?\S|\$ [a-z./~][\w./~-]*|(?:[\w.-]+@[\w.-]+[^$#\n]{0,40}|\[[^\]\n]{1,60}\])[$#] [a-z./~]"
                     r"|[A-Z]:\\[^>\n]{0,80}> ?\S|PS [A-Z]:|In \[\d+\]: \S)")
# What a line of code looks like and a line of text does not
_STATEMENT = re.compile(r"""
    (?:def|class)\s\w+\s*[(:]                                             # Python
    |(?:async\s+)?(?:if|elif|while|for|with|except|match|case)\b.*:$
    |(?:else|try|finally):$
    |@\w[\w.]*(?:\(.*\))?$
    |(?:import\s+[\w.{*'"]|from\s+[\w.]+\s+import\s)[^.!?]*;?$
    |(?:return|raise|yield|await|throw|goto|del|assert)\b[^.!?]*[;)\]}'"\w]$
    |(?:let|const|var|function|func|fn|public|private|protected|static|struct|enum|interface|namespace|package|typedef|void|int|char
        |double|float|bool|auto|unsigned|extern)\s+[\w*&<>\[\]:.]+.*[;{(=,)}]$
    |(?:if|for|while|switch|catch|foreach|else\s+if|\}\s*else)\s*\(.*[;{)]$
    |\}?\s*(?:else|do|try|finally)\s*\{$
    |\#\s*(?:include|define|ifdef|ifndef|endif|pragma)\b
    |\#!\s*/
    |</?[A-Za-z][\w:.-]*(?:\s+[\w:.@-]+\s*=\s*["'{][^<>]*)?\s*/?>             # markup
    |<[!?][A-Za-z-]
    |\\(?:begin|end|usepackage|documentclass|includegraphics|newcommand|section|label|cite)\b\s*[\[{]
    |(?:SELECT\s.+|INSERT\s+INTO\s.+|UPDATE\s.+\sSET\s.*|DELETE\s+FROM\s.+|(?:CREATE|ALTER|DROP)\s+(?:TABLE|INDEX|VIEW|DATABASE|FUNCTION)\s.*)$
    |(?:sudo\s+)?(?:git|pip3?|npm|npx|yarn|apt(?:-get)?|yum|dnf|brew|docker|kubectl|curl|wget|cd|mkdir|chmod|chown|cp|mv|rm|ls|cat|echo
        |export|python3?|java|javac|gcc|make|cmake|cargo|systemctl|ssh|scp|tar|rpm|conda|uv)\s+(?:-{1,2}\w|[./~$"'<\w][\w./~$:=@<>-]*)[^?!]*$
    |"[\w$.-]+"\s*:\s*[\[{"'\d\-tfn]                                         # JSON
    |-\s+[\w.-]+:(?:\s|$)
    |[}\])]+[;,)]*$                                                       # closing brackets alone
    |[A-Za-z_$][\w.$\[\]'"]*\s*(?:=|\+=|-=|\*=|/=|:=|<-|==|=>)\s*[^\s=].*    # an assignment
    |[A-Za-z_$][\w$]*(?:(?:\.|::|->)[A-Za-z_$][\w$]*)*\([^()]*(?:\([^()]*\)[^()]*)*\)\s*[;:{,]?$   # a call
    """, re.VERBOSE)
# Signs that stand in code more than in text, anywhere in the line: they count only in a block that holds a statement
_SIGNS = re.compile(r"[;{]$|::|\w->\w|=>|&&|\|\||[!=]=|\w\(\)|\w\.\w+\("
                    r"|\s--?[a-z][\w-]*(?:\s|=|$)|^\s*(?:#|//|/\*|\*/|\.\.\. |\.\.\.$)|^\s*[\w.-]+:(?:\s\S|$)"
                    r"|\[['\"\w]+\]|^\s*[\"'(\[{]")
# A line of a file of settings (YAML); a block of nothing else, on more than one indentation, is one
_SETTING = re.compile(r"(?:- )?[a-z_][\w.-]*:(?: \S.*)?$|- \S")
# What a comment or a text in quotes opens with
_OPENS_TEXT = re.compile(r"#|//|/\*|--|<!--|['\"%;]")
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
    """The lines of a page by their middle, so that a block looks at the lines beside it and not at the whole page."""

    def __init__(self, lines: list[_Line]) -> None:
        self._lines = sorted(lines, key=lambda line: line.top + line.bottom)
        self._middles = [(line.top + line.bottom) / 2 for line in self._lines]

    def beside(self, block: _Block) -> list[_Line]:
        top = min(line.top for line in block.rows[0])
        return self._lines[bisect_left(self._middles, top):bisect_right(self._middles, block.bottom)]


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


def _as_typed(chars: list[dict], fixed: dict[str, float]) -> tuple[float, float, str] | None:
    """The pitch of a line, where its first character stands and its text with every space it shows, or None for a line that is
    not set in a font of fixed pitch as a whole. A comment in Korean may come from another font: a font of fixed pitch often has
    no such letters. The number of the line, set in another font before it, is no part of the text (`_line_numbers`)."""
    if not fixed:
        return None
    ink = sorted((char for char in chars if char["text"].strip()), key=lambda char: char["x0"])
    start = _after_line_number(ink, fixed)
    ink = ink[start:]
    # From the first character outside ASCII on, a comment may be set in another font as a whole
    other = next((index for index, char in enumerate(ink) if not char["text"].isascii()), len(ink))
    ascii_ink = ink[:other]
    if not ascii_ink or not all(char["fontname"] in fixed and char.get("upright", True) for char in ascii_ink):
        return None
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
    return pitch, ink[0]["x0"], "".join(parts)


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
                 and (not body_size or line.size <= body_size * _SIZE_MAX_RATIO)
                 and _squeezed(line.text) not in titles.get(page.number, ())]
        if lines:
            by_height = _ByHeight(page.lines)
            found.append((page, [(block, numbers, _reads_as_code(block)) for block in _blocks(page, lines, by_height)
                                 if (numbers := _line_numbers(by_height, block)) is not None]))
    if not any(sure for _, blocks in found for _, _, sure in blocks):
        return
    code_pitches = _pitches_of_code([(block, sure) for _, blocks in found for block, _, sure in blocks])
    number = 0
    for page, blocks in found:
        for block, numbers, sure in blocks:
            if sure or (len(block.rows) > 1 and round(block.pitch, 1) in code_pitches and not _mostly_cjk(_rows_of(block))):
                number += 1
                page.listings[number] = ([*(line for row in block.rows for line in row), *numbers], _written(block, number))
        if page.listings:
            page.lines_as_read = page.lines
            page.lines = _with_listings(page)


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
    """Whether some line of a listing became part of something else (a table, a line joined to the text beside it): such a
    listing is none, and the page has to be looked at again without it.

    Deliberate: half a code block is worse than none, and the lines cannot be put back after the fact: the table that took
    one of them was built of the lines made for the listing. After `_LOOKS_MAX` looks none of the listings of the page is
    tried again: a page with a thousand of them would be read a thousand times (Pinned by: test_pdf_code.py::TestBrokenListings)."""
    present = {id(line) for line in page.lines}
    broken = [number for number, (_, written) in page.listings.items() if any(id(line) not in present for line in written)]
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
        pitch, left, _ = line.typed
        middle, height = (line.top + line.bottom) / 2, line.height
        for block in reversed(open_blocks):
            row = block.rows[-1]
            steps = (left - block.left) / block.pitch
            if abs(pitch - block.pitch) > block.pitch * _WIDTH_SPREAD:
                continue
            on_grid = abs(steps - round(steps)) <= _GRID_TOLERANCE
            if abs(middle - (row[-1].top + row[-1].bottom) / 2) <= height * 0.3:
                if not on_grid:
                    continue
                if line.x0 < max(piece.x1 for piece in row) - pitch / 2:
                    continue
                row.append(line)
                break
            if (middle - (row[-1].top + row[-1].bottom) / 2 <= height * (_LINE_STEP_MAX if on_grid else _NEXT_LINE_MAX)
                    and not _between(others, tops, block.bottom, line.top, min(block.left, line.x0), max(block.right, line.x1))):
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
            line.typed = (block.pitch, line.x0, line.text)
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
    height = block.rows[0][0].height
    beside: set[int] = set()
    numbered: list[tuple[int, int, _Line | None]] = []  # (line of the block, its number, the line that is the number alone)
    for at, row in enumerate(block.rows):
        first = row[0].text.split(maxsplit=1)
        if first and _LINE_NUMBER.match(first[0]) and not row[0].typed[2].startswith(first[0]):
            numbered.append((at, int(first[0]), None))
    joined = len(numbered)
    for line in by_height.beside(block):
        if id(line) in own:
            continue
        middle = (line.top + line.bottom) / 2
        at = bisect_left(middles, middle - height * 0.25)
        if at < len(middles) and middles[at] <= middle + height * 0.25:
            if 0 <= block.left - line.x1 <= block.pitch * _NUMBER_GAP_MAX and _LINE_NUMBER.match(line.text.strip()):
                numbered.append((at, int(line.text.strip()), line))
            else:
                beside.add(at)
    numbered.sort(key=lambda entry: entry[0])
    counted = len(numbered) > 1 and all(after[1] - before[1] == after[0] - before[0] > 0 for before, after in pairwise(numbered))
    alone = [line for _, _, line in numbered if line is not None]
    if counted and alone:  # one under the other, as the numbers of lines are
        counted = min(max(ends) - min(ends) for ends in ([line.x0 for line in alone], [line.x1 for line in alone])) <= _NUMBERS_APART_MAX
    if not counted:
        if joined:
            return None  # figures before the lines that number nothing: they are not left out
        beside.update(at for at, _, _ in numbered)
    return (alone if counted else []) if len(beside) * 2 <= len(middles) else None


def _rows_of(block: _Block) -> list[str]:
    """The lines of a block as they are typed, with their indentation and the spaces between their pieces."""
    texts = []
    for row in block.rows:
        text, end = "", block.left
        for piece in row:
            _, left, typed = piece.typed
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
    if _PROMPT.match(lines[0]):
        return True
    if len(lines) > 2 and len({len(text) - len(line) for text, line in zip(texts, lines, strict=True)}) > 1 and all(map(_SETTING.match, lines)):
        return True
    statements = [bool(_STATEMENT.match(line) or _PROMPT.match(line)) for line in lines]
    if len(lines) == 1:
        return statements[0] and not block.rows[0][0].bold
    signs = sum(1 for line, statement in zip(lines, statements, strict=True) if statement or _SIGNS.search(line))
    return any(statements) and signs >= max(2, len(lines) * _CODE_LINES_MIN)


def _written(block: _Block, number: int) -> list[_Line]:
    """One line for each line of the listing, with what stands in the code block for it (`_Line.code`): a blank line where the
    listing leaves one."""
    texts = _rows_of(block)
    middles = [statistics.median((line.top + line.bottom) / 2 for line in row) for row in block.rows]
    steps = [after - before for before, after in pairwise(middles)]
    usual = min((step for step in steps if step > 0), default=0.0)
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
