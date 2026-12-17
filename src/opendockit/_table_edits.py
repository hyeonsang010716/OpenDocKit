"""The table corrections a vision model proposes for a page: cut the page into blocks, check each correction, write it.

The model sees the picture of a page and its text in numbered blocks, and answers with edits: "these blocks are this
table". Nothing it writes is trusted (`corrected`): an edit may change where the text of its blocks stands and nothing
else, and whatever fails a check leaves the text of the rules as it was. The checks read the correction as it will
stand in the document, after it was written again by `TableGrid` like every other table, so nothing the writing does is
out of their sight. No network and no model here (`opendockit.refine` has those).
"""

from collections import Counter
from collections.abc import Iterable, Iterator, Sequence
import json
import re
from typing import NamedTuple, TypeAlias
import unicodedata

from opendockit._compat import sum
from opendockit._table_content import HEADING, Cell, Part, lost_and_added, old_forms, plain, same_content, without_emphasis
from opendockit.markdown import TableGrid, clean_text, code_fences


# A word of a page and where it stands: its text, left, top, right, bottom (`PagePicture.words`)
Word: TypeAlias = tuple[str, float, float, float, float]

Box: TypeAlias = tuple[float, float, float, float]


class Edit(NamedTuple):
    blocks: tuple[int, ...]
    markdown: str


# A correction that would draw a larger grid, or whose spans cover more, is not looked at: no page holds one, and an answer
# of a few characters (`rowspan="99999"`) must not cost more than its length
_MAX_GRID = 20_000
# Cells of one table that are compared with one another (`_out_of_order`): each with each
_MAX_PLACED = 1_500
# A cell longer than this is not looked through for two joined ones (`_cells_joined`)
_MAX_JOINED = 400
# How far two boxes may reach into one another and still stand side by side, in points
_SLACK = 1.0
# Words of the page compared for the places of the cells of one table (`_spot`)
_MAX_STEPS = 300_000
# A value that stands more often on a page than this is not looked for at each (`_nowhere_near`)
_MAX_COPIES = 200
# Cells that may stand apart from their table (`_together`)
_MAX_APART = 3
# How often one block is tried: what an answer of a thousand edits for it would cost
_MAX_TRIES = 2
# The words of a mistake that are named (`Mistake`)
_MAX_NAMED = 60
_TABLE_PART = re.compile(r"<(/?)(table|thead|tbody|tfoot|tr|th|td)\b([^<>]*)>", re.IGNORECASE)
_SPAN = re.compile(r"""\s*(col|row)span\s*=\s*(?:"(\d{1,5})"|'(\d{1,5})'|(\d{1,5}))""", re.IGNORECASE)
_BREAK = re.compile(r"<br\s*/?>", re.IGNORECASE)
_BAR = re.compile(r"(?<!\\)\|")
# The number of an item, which may be written with its name
_ITEM_NUMBER = re.compile(r"\(?\d{1,3}[.)]")
_RULE_CELL = re.compile(r"\s*:?-+:?\s*")
_ENTITY = re.compile(r"&(?:#\d{1,7}|#[xX][0-9a-fA-F]{1,6}|[a-zA-Z][a-zA-Z0-9]{1,31});")


def split_blocks(text: str) -> list[tuple[int, int]]:
    """Where the blocks of a section are: runs of lines between blank lines, a fenced code block as one."""
    lines = text.split("\n")
    fenced = {line for first, last in code_fences(lines, tildes=False).blocks for line in range(first, last + 1)}
    found, start, at = [], None, 0
    for number, line in enumerate([*lines, ""]):
        if line.strip() or (number in fenced and start is not None):
            start = at if start is None else start
            end = at + len(line)
        elif start is not None:
            found.append((start, end))
            start = None
        at += len(line) + 1
    return found


def read_answer(answer: str) -> list[Edit] | None:
    """The edits in a model's answer, which is asked to be one JSON object and may come in a code fence or after a sentence.
    None when there is none to read; an edit of another form is left out."""
    start, end = answer.find("{"), answer.rfind("}")
    if start < 0 or end < start:
        return None
    try:
        # strict=False: a line break inside a string that the model did not escape
        edits = json.loads(answer[start:end + 1], strict=False)["edits"]
    except (ValueError, KeyError, TypeError, RecursionError):
        return None
    if not isinstance(edits, list):
        return None
    return [Edit(tuple(edit["blocks"]), edit["markdown"]) for edit in edits
            if isinstance(edit, dict) and isinstance(edit.get("markdown"), str) and isinstance(edit.get("blocks"), list)
            and edit["blocks"] and all(type(block) is int for block in edit["blocks"])]


class Mistake(NamedTuple):
    """An edit whose text is not that of its blocks: the words it lost, and those that are not in them."""

    blocks: tuple[int, ...]
    missing: tuple[str, ...]
    added: tuple[str, ...]


class Applied(NamedTuple):
    text: str
    taken: list[Edit]
    mistakes: list[Mistake]
    # Where each block of the old text stands in `text`: one that went into an edit, where the whole of the edit does
    places: dict[int, tuple[int, int]]


def apply_edits(text: str, edits: Iterable[Edit], words: Sequence[Word], untouchable: re.Pattern[str]) -> Applied:
    """`text` with the edits that pass the checks, each in the place of the first of its blocks; every other character of it
    stays. Of those refused, `mistakes` has the ones whose text was wrong. A block that holds `untouchable` (the placeholder of
    a picture) is in no edit: moved or dropped, the description of the picture would go elsewhere
    (Pinned by: test_table_edits.py::TestApply::test_a_block_with_a_picture_is_left_alone)."""
    places = split_blocks(text)
    used: set[int] = set()
    new: dict[int, str] = {}
    home: dict[int, int] = {}   # the first block of the edit each block went into
    taken: list[Edit] = []

    def text_of(blocks: Iterable[int]) -> str:
        return "\n\n".join(text[slice(*places[block])] for block in blocks)

    def take(blocks: list[int], markdown: str) -> bool:
        old = text_of(blocks)
        written = None if untouchable.search(old) else corrected(old, markdown, words)
        if written is None:
            return False
        taken.append(Edit(tuple(blocks), markdown))
        used.update(blocks)
        new.update(dict.fromkeys(blocks, ""))
        new[blocks[0]] = written
        home.update(dict.fromkeys(blocks, blocks[0]))
        return True

    refused = []
    tries: Counter[int] = Counter()
    for edit in edits:
        blocks = sorted(set(edit.blocks))
        if len(blocks) != len(edit.blocks) or blocks[0] < 0 or blocks[-1] >= len(places) or used.intersection(blocks):
            continue
        tries.update(blocks)
        if max(tries[block] for block in blocks) > _MAX_TRIES:
            continue
        if not take(blocks, edit.markdown):
            refused.append((blocks, edit.markdown))
    # Two tables side by side are often cut into blocks that hold a part of each: an edit then has text of the blocks of the
    # other. Together they hold what their blocks do (Pinned by: test_table_edits.py::TestApply::test_two_edits_that_share_their_text)
    refused = [(blocks, markdown) for blocks, markdown in refused if not used.intersection(blocks)]
    together = sorted({block for blocks, _ in refused for block in blocks})
    if len(refused) > 1 and len(together) == sum(len(blocks) for blocks, _ in refused):
        if take(together, "\n\n".join(markdown for _, markdown in sorted(refused, key=lambda edit: edit[0]))):
            refused = []
    mistakes = [mistake for blocks, markdown in refused
                if not untouchable.search(old := text_of(blocks)) and (mistake := _mistake(blocks, old, markdown)) is not None]
    if not new:
        return Applied(text, [], mistakes, dict(enumerate(places)))
    out, at, length = [], 0, 0
    stands: dict[int, tuple[int, int]] = {}
    for block, (start, end) in enumerate(places):
        if block not in new:
            stands[block] = (length + start - at, length + end - at)
            continue
        out += [text[at:start], new[block]]
        length += start - at + len(new[block])
        if new[block]:
            stands[block] = (length - len(new[block]), length)
            at = end
        else:   # the block went into another: the blank lines after it go with it
            at = places[block + 1][0] if block + 1 < len(places) else len(text)
    written = "".join([*out, text[at:]])
    cut = len(written) - len(written.lstrip("\n"))
    stands = {block: (max(start - cut, 0), max(end - cut, 0)) for block, (start, end) in stands.items()}
    return Applied(written.strip("\n"), taken, mistakes, {**stands, **{block: stands[first] for block, first in home.items()}})


def _mistake(blocks: list[int], old: str, markdown: str) -> Mistake | None:
    """What is wrong with the text of a refused edit; None when it was refused for something else."""
    before, proposed = _parts(old), _parts(_readable(old, markdown))
    if before is None or proposed is None:
        return None
    written = _write(proposed, old)
    after = _parts(written)
    if after is None or same_content(before, after):
        return None
    missing, added = lost_and_added(before, after)
    return Mistake(tuple(blocks), tuple(missing[:_MAX_NAMED]), tuple(added[:_MAX_NAMED]))


def corrected(old: str, markdown: str, words: Sequence[Word] = ()) -> str | None:
    """`markdown`, a correction of `old`, as it is to stand in the document; None when it is refused.

    It is refused unless it holds every character, link, number and mark of `old`, adds nothing but the copies of merged
    cells, and leaves the cells of a row apart; when it says the same table over again; and when its cells stand on the page in
    another order than in its rows and columns
    (Pinned by: test_table_edits.py::TestRefused)."""
    before = _parts(old)
    proposed = _parts(_readable(old, markdown))
    if before is None or proposed is None or not any(isinstance(part, list) for part in (*before, *proposed)):
        return None
    written = _write(proposed, old)
    after = _parts(written)
    if after is None or not same_content(before, after):
        return None
    if _cells_joined(before, after) or _same_tables(before, after):
        return None
    if any(_out_of_order(table, words) for table in after if isinstance(table, list)):
        return None
    return written


def _readable(old: str, markdown: str) -> str:
    """The answer without what models add to the form of a text and not to its words: a comment, and emphasis."""
    markdown = _without_comments(old, markdown)
    if "&nbsp;" not in old:
        markdown = markdown.replace("&nbsp;", " ")   # an empty cell, or a space
    return "\n".join(line if line in old else without_emphasis(line) for line in markdown.split("\n"))


def _without_comments(old: str, markdown: str) -> str:
    out, at = [], 0
    while (start := markdown.find("<!--", at)) >= 0 and (end := markdown.find("-->", start)) >= 0:
        out.append(markdown[at:start])
        if markdown[start:end + 3] in old:
            out.append(markdown[start:end + 3])
        at = end + 3
    return "".join([*out, markdown[at:]])


# ---- Reading tables ------------------------------------------------------------------------------------------------

def _parts(markdown: str) -> list[Part] | None:
    """The text as runs of lines and tables, in order. None when it holds a table in no form that is read here: a row
    outside a table, a table in a table, a tag that is not closed or has an attribute other than a span."""
    parts: list[Part] = []
    lines: list[str] = []

    def end_text() -> None:
        if any(line.strip() for line in lines):
            parts.append("\n".join(lines).strip("\n"))
        lines.clear()

    at = 0
    while (opening := _TABLE_PART.search(markdown, at)) is not None:
        closing = _TABLE_PART.search(markdown, opening.end())
        while closing is not None and closing[2].lower() != "table":
            closing = _TABLE_PART.search(markdown, closing.end())
        if opening[1] or opening[2].lower() != "table" or closing is None or not closing[1]:
            return None
        table = _html_table(markdown[opening.start():closing.end()])
        before = _bar_tables(markdown[at:opening.start()], lines, parts, end_text)
        if table is None or not before:
            return None
        end_text()
        parts.append(table)
        at = closing.end()
    if not _bar_tables(markdown[at:], lines, parts, end_text):
        return None
    end_text()
    return parts


def _bar_tables(markdown: str, lines: list[str], parts: list[Part], end_text: object) -> bool:
    """Read a text without HTML tables: its Markdown tables go to `parts`, its other lines to `lines`. False when a row
    stands in no table."""
    texts = markdown.split("\n")
    index = 0
    while index < len(texts):
        row = _bar_cells(texts[index])
        if row is None:
            lines.append(texts[index])
            index += 1
            continue
        end_text()
        rows = []
        while index < len(texts) and (row := _bar_cells(texts[index])) is not None:
            rows.append(row)
            index += 1
        if len(rows) > 1 and len(rows[1]) == len(rows[0]) and all(_RULE_CELL.fullmatch(cell) for cell in rows[1]):
            del rows[1]
        elif len(rows) < 2 or len({len(row) for row in rows}) > 1:
            # Some models leave the rule under the header out. Rows of one width are a table without it; one row, or rows
            # of several widths, are not (Pinned by: test_table_edits.py::TestRead::test_a_table_without_its_rule)
            return False
        if sum(map(len, rows)) > _MAX_GRID:
            return False
        parts.append([Cell(number, col, 1, 1, cell) for number, cells in enumerate(rows) for col, cell in enumerate(cells)])
    return True


def _bar_cells(line: str) -> list[str] | None:
    line = line.strip()
    if not line.startswith("|") or len(line) < 2:
        return None
    body = line[1:-1] if line.endswith("|") and not line.endswith("\\|") else line[1:]
    return [_BREAK.sub("\n", cell).strip().replace("\\|", "|") for cell in _BAR.split(body)]


def _html_table(html: str) -> list[Cell] | None:
    """The cells of one HTML table. Only the tags of a table are read as tags; whatever else a cell holds is its text, as it
    is in the tables of the converter, where `<name>` is a word."""
    cells: list[Cell] = []
    taken: set[tuple[int, int]] = set()
    row, col, start, spans = -1, 0, None, (1, 1)
    for tag in _TABLE_PART.finditer(html):
        name, closes = tag[2].lower(), bool(tag[1])
        if start is None and (name not in ("td", "th") or closes) and html[tag.end():tag.end() + 1_000].lstrip()[:1] not in ("<", ""):
            return None   # text between the cells
        if name in ("td", "th"):
            if closes:
                if start is None:
                    return None
                while (row, col) in taken:
                    col += 1
                height, width = spans
                covered = {(row + down, col + over) for down in range(height) for over in range(width)}
                if covered & taken:   # two cells on one spot: one of them would be lost
                    return None
                taken |= covered
                cells.append(Cell(row, col, height, width, _BREAK.sub("\n", html[start:tag.start()]).strip()))
                col, start = col + width, None
            elif start is not None or row < 0:
                return None
            else:
                found = _spans(tag[3])
                if found is None or found[0] * found[1] + len(taken) > _MAX_GRID:
                    return None
                start, spans = tag.end(), found
        elif start is not None or tag[3].strip():
            return None
        elif name == "tr" and not closes:
            row, col = row + 1, 0
    return cells if cells and start is None else None


def _spans(attributes: str) -> tuple[int, int] | None:
    """(rows, columns) of a cell by its attributes; None when it has another one."""
    spans = {"row": 1, "col": 1}
    for match in _SPAN.finditer(attributes):
        spans[match[1].lower()] = max(int(match[2] or match[3] or match[4]), 1)
    return None if _SPAN.sub("", attributes).strip(" /\n\t") else (spans["row"], spans["col"])


def _write(parts: list[Part], old: str) -> str:
    """The parts as the converter writes them: its tables in the one form that `outline` and `chunks` read, its words as in
    `old`, and the lines headings that were."""
    as_before = old_forms(_parts(old) or [])
    headings = {match[1].strip(): line for line in old.split("\n") if (match := HEADING.fullmatch(line))}
    out = []
    for part in parts:
        if isinstance(part, str):
            lines = [match[1] if (match := HEADING.fullmatch(line)) else line for line in as_before(part).split("\n")]
            out.append("\n".join(headings.get(line.strip(), line) for line in lines))
        else:
            grid = TableGrid()
            for cell in part:
                grid.place(cell.row, cell.col, as_before(cell.text), row_span=cell.rows, col_span=cell.cols)
            out.append(grid.render())
    return clean_text("\n\n".join(out))


# ---- The checks ----------------------------------------------------------------------------------------------------

def _solid(text: str) -> str:
    return "".join(plain(text).split())


def _cells_joined(before: list[Part], after: list[Part]) -> bool:
    """Whether fewer cells are left because two that stood side by side or one above the other are one now, or because most of
    the table is text.

    Models write the name and the telephone number of the contact table of a press release into one cell, as the page draws it,
    and an office with the division under it: what belongs to which person is lost. A note or a line beside the table that was
    read into it may leave it (Pinned by: test_table_edits.py::TestCells)."""
    old, new = _cell_texts(before), _cell_texts(after)
    if 2 * len(new) < len(old):
        return True
    pairs = set()
    for part in before:
        if isinstance(part, list):
            at = _grid(part)
            pairs |= {(text, other) for (row, col), text in at.items() for spot in ((row, col + 1), (row + 1, col))
                      if text and (other := at.get(spot)) and other != text and not _ITEM_NUMBER.fullmatch(text)}
    known = {text for pair in pairs for text in pair}
    for text in new - old:
        if len(text) <= _MAX_JOINED:
            for cut in range(1, len(text)):
                if text[:cut] in known and any((text[:cut], text[cut:end]) in pairs for end in range(cut + 1, len(text) + 1)):
                    return True
    return False


def _cell_texts(parts: list[Part]) -> set[str]:
    return {solid for part in parts if isinstance(part, list) for cell in part if (solid := _solid(cell.text))}


def _same_tables(before: list[Part], after: list[Part]) -> bool:
    """Whether both hold the same tables value for value, so that the correction only says the merged cells otherwise. Without
    this, a model that prefers another form rewrote right tables of every press release, and a few of them worse."""
    old, new = ([_grid(part) for part in parts if isinstance(part, list)] for parts in (before, after))
    return bool(old) and len(old) == len(new) and all(map(_same_grid, old, new))


def _grid(table: list[Cell]) -> dict[tuple[int, int], str]:
    return {(cell.row + down, cell.col + over): _solid(cell.text)
            for cell in table for down in range(cell.rows) for over in range(cell.cols)}


def _same_grid(old: dict[tuple[int, int], str], new: dict[tuple[int, int], str]) -> bool:
    def same(at: tuple[int, int]) -> bool:
        one, other = old[at], new[at]
        if one == other:
            return True
        beside = {grid.get(spot) for grid in (old, new) for spot in ((at[0] - 1, at[1]), (at[0], at[1] - 1))}
        return not (one and other) and (one or other) in beside
    return old.keys() == new.keys() and all(map(same, old))


def _out_of_order(table: list[Cell], words: Sequence[Word]) -> bool:
    """Whether the cells stand on the page elsewhere than in the table: one to the right of another that the table has on its
    left, above one it has below, or with the cells of another column or row than its own. Letters and numbers cannot tell that
    a model wrote the values of one column under the name of the next, which happened (docs/decisions/tables-by-model.md).

    Only what stands once in the table and once on the page has a place
    (Pinned by: test_table_edits.py::TestRefused::test_two_values_exchanged, test_a_value_in_a_blank_cell)."""
    page = _Page(words)
    if any(page.parted(line) for cell in table for line in cell.text.split("\n")):
        return True
    placed = _placed(table, page)
    if page.spent:
        return True
    placed = _together(placed)
    if any(unicodedata.bidirectional(char) in ("R", "AL") for cell in table for char in cell.text):
        # Written from right to left, a table may be answered in either direction
        mirrored = [(cell, (-box[2], box[1], -box[0], box[3])) for cell, box in placed]
        return (_misplaced(placed) and _misplaced(mirrored)) or _nowhere_near(table, placed, page)
    return _misplaced(placed) or _nowhere_near(table, placed, page)


def _placed(table: list[Cell], page: "_Page") -> list[tuple[Cell, Box]]:
    """The cells with the places they stand at. A cell of several lines, whose words do not follow one another on the page, has
    the places of its words, and so has one of several numbers, which may be of several columns
    (Pinned by: test_table_edits.py::TestRefused::test_cells_of_two_lines_exchanged)."""
    parts = [[flat for word in plain(cell.text).split() if (flat := _flat(word))] for cell in table]
    texts = ["".join(words) for words in parts]
    whole, single = Counter(texts), Counter(word for words in parts for word in words)
    placed = []
    for cell, text, words in zip(table, texts, parts, strict=True):
        numbers = sum(any(char.isdigit() for char in word) for word in words)
        if numbers < 2 and whole[text] == 1 and (box := page.spot(text)) is not None:
            placed.append((cell, box))
        elif len(words) > 1:
            placed += [(cell, box) for word in words if single[word] == 1 and (box := page.spot(word)) is not None]
        elif whole[text] == 1 and (box := page.spot(text)) is not None:
            placed.append((cell, box))
    return placed[:_MAX_PLACED]


def _together(placed: list[tuple[Cell, Box]]) -> list[tuple[Cell, Box]]:
    """Without the cells that stand apart from all others, by more than any two of the others do: the words of a title found
    again in the text under the table (Pinned by: test_table_edits.py::TestRefused::test_a_title_found_elsewhere)."""
    for _ in range(_MAX_APART):
        apart = next((index for axis in (0, 1) if (index := _far_end(placed, axis)) is not None), None)
        if apart is None:
            break
        placed = placed[:apart] + placed[apart + 1:]
    return placed


def _far_end(placed: list[tuple[Cell, Box]], axis: int) -> int | None:
    """The first or the last cell along an axis when nothing else is as far from its neighbours."""
    if len(placed) < 4:
        return None
    order = sorted(range(len(placed)), key=lambda index: placed[index][1][axis])
    gaps, end = [], placed[order[0]][1][axis + 2]
    for index in order[1:]:
        box = placed[index][1]
        gaps.append(box[axis] - end)
        end = max(end, box[axis + 2])
    for gap, others, index in ((gaps[-1], gaps[:-1], order[-1]), (gaps[0], gaps[1:], order[0])):
        box = placed[index][1]
        if gap > 2 * max(0.0, *others) and gap > 2 * (box[3] - box[1]):
            return index
    return None


def _misplaced(placed: list[tuple[Cell, Box]]) -> bool:
    for cell, box in placed:
        for other, its in placed:
            if ((cell.col + cell.cols <= other.col and box[0] >= its[2] - _SLACK)
                    or (cell.row + cell.rows <= other.row and box[1] >= its[3] - _SLACK)):
                return True
    return _beside_its_own(placed, 0) or _beside_its_own(placed, 1) or _beside_another_label(placed)


def _nowhere_near(table: list[Cell], placed: list[tuple[Cell, Box]], page: "_Page") -> bool:
    """Whether a value that stands several times on the page stands nowhere at the height of its row and under its column, as the
    cells with a place show them (Pinned by: test_table_edits.py::TestRefused::test_a_value_that_stands_twice). A row reaches
    from its first line to its last: a value often stands between the two lines of its name."""
    rows: dict[int, list[Box]] = {}
    cols: dict[int, list[Box]] = {}
    for cell, box in placed:
        if cell.rows == 1:
            rows.setdefault(cell.row, []).append(box)
        if cell.cols == 1:
            cols.setdefault(cell.col, []).append(box)
    heights, widths = ({number: _around(boxes) for number, boxes in lines.items()} for lines in (rows, cols))
    known = {(cell.row, cell.col) for cell, _ in placed}
    for cell in table:
        if (cell.rows, cell.cols) != (1, 1) or not cell.col or cell.row not in rows or len(cols.get(cell.col, ())) < 2:
            continue
        if (cell.row, cell.col) in known or cell.text[:1].isalpha():   # a title of several lines: `March 31, 2010`
            continue
        for word in plain(cell.text).split():
            boxes = page.places(_flat(word)) if any(char.isdigit() for char in word) else ()
            if 1 < len(boxes) <= _MAX_COPIES and not any(
                    _level(box, heights[cell.row], 1) and _level(box, widths[cell.col], 0) for box in boxes):
                return True
    return page.spent


def _around(boxes: list[Box]) -> Box:
    return (min(box[0] for box in boxes), min(box[1] for box in boxes), max(box[2] for box in boxes), max(box[3] for box in boxes))


def _level(one: Box, other: Box, axis: int) -> bool:
    return one[axis] < other[axis + 2] - _SLACK and other[axis] < one[axis + 2] - _SLACK


def _beside_its_own(placed: list[tuple[Cell, Box]], axis: int) -> bool:
    """Whether a cell stands with the cells of another column (`axis` 0) or row (1) and with none of its own: a value put into
    a blank cell beside its place. A name may stand at the height of the second of its rows, so for the rows the first column is
    not looked at. Two cells of a column are asked for: one can be set off by itself."""
    lines: dict[int, list[tuple[Cell, Box]]] = {}
    for cell, box in placed:
        if (cell.rows if axis else cell.cols) == 1:
            lines.setdefault(cell.row if axis else cell.col, []).append((cell, box))
    for number, line in lines.items():
        for cell, box in line:
            if axis and cell.col == 0:
                continue
            own = [its for other, its in line if other is not cell]
            if len(own) > 1 - axis and not any(_level(box, its, axis) for its in own):
                if any(sum(_level(box, its, axis) for _, its in others) > 1 - axis for at, others in lines.items() if at != number):
                    return True
    return False


def _beside_another_label(placed: list[tuple[Cell, Box]]) -> bool:
    """Whether a value stands at the height of the name of another row and not at that of its own: the values of a line written
    on the empty heading above it (Pinned by: test_table_edits.py::TestRefused::test_values_on_the_heading_above)."""
    names: dict[int, list[Box]] = {}
    for cell, box in placed:
        if cell.col == 0 and cell.rows == 1:
            names.setdefault(cell.row, []).append(box)
    for cell, box in placed:
        if cell.col and cell.rows == 1 and cell.row in names and any(char.isdigit() for char in cell.text):
            if not _level(box, _around(names[cell.row]), 1):
                if any(_level(box, its, 1) for row, boxes in names.items() if row != cell.row for its in boxes):
                    return True
    return False


def _flat(text: str) -> str:
    return re.sub(r"[\s*\\]", "", unicodedata.normalize("NFKC", text))


class _Page:
    """Where the words of a page stand."""

    def __init__(self, words: Sequence[Word]) -> None:
        self._words = words
        self._starts: dict[str, list[int]] = {}
        for number, word in enumerate(words):
            self._starts.setdefault(word[0], []).append(number)
        self._pairs: dict[tuple[str, str], list[int]] = {}
        for number, (word, after) in enumerate(zip(words, words[1:], strict=False)):
            self._pairs.setdefault((word[0], after[0]), []).append(number)
        self._steps = 0
        self._found: dict[str, list[Box]] = {}

    @property
    def spent(self) -> bool:
        return self._steps > _MAX_STEPS

    def parted(self, line: str) -> bool:
        """Whether a mark that stands alone, a bracket or `$` or `%`, is written beside a number and stands on the page beside
        neither of its neighbours in the cell: `( 500 )` and `980` are not `500` and `( 980 )`
        (Pinned by: test_table_edits.py::TestRefused::test_marks_of_another_number). One neighbour is enough: `600h` may have
        `+ Stage` on the line below it (test_a_mark_that_begins_the_next_line)."""
        words = [flat for word in plain(line).split() if (flat := _flat(word))]
        for at, mark in enumerate(words):
            beside = [pair for pair in ((at - 1, at), (at, at + 1)) if 0 <= pair[0] and pair[1] < len(words)]
            if any(char.isalnum() for char in mark) or not all(word in self._starts for pair in beside for word in (words[pair[0]], words[pair[1]])):
                continue
            if any(char.isdigit() for pair in beside for end in pair for char in words[end]):
                if not any((words[one], words[other]) in self._pairs for one, other in beside):
                    return True
        return False

    def spot(self, text: str) -> Box | None:
        """The box of `text` where it stands; None when it does not, or more than once."""
        boxes = self.places(text)
        return boxes[0] if len(boxes) == 1 else None

    def places(self, text: str) -> list[Box]:
        """The boxes of `text` where it stands as whole words in a row; none when the search has cost too much (`spent`): a page
        of one word over and over (Pinned by: test_table_edits.py::TestHostileAnswers::test_a_page_of_one_word)."""
        if text not in self._found:
            self._found[text] = self._search(text)
        return self._found[text]

    def _beginnings(self, text: str) -> Iterator[int]:
        """Where a first word of `text` stands with a second one after it. By the first alone, each `$ 1,250` of a statement was
        tried at every `$` (Pinned by: test_table_edits.py::TestHostileAnswers::test_a_mark_in_every_cell)."""
        for end in range(1, min(len(text), 100) + 1):
            if end == len(text):
                yield from self._starts.get(text, ())
            elif text[:end] in self._starts:
                for after in range(end + 1, min(len(text), end + 100) + 1):
                    yield from self._pairs.get((text[:end], text[end:after]), ())

    def _search(self, text: str) -> list[Box]:
        found, words = [], self._words
        for first in self._beginnings(text):
            length, last = 0, first
            while last < len(words) and length < len(text) and text.startswith(words[last][0], length):
                length += len(words[last][0])
                last += 1
            self._steps += last - first + 1
            if self.spent:
                return []
            if length == len(text):
                run = words[first:last]
                found.append((min(w[1] for w in run), min(w[2] for w in run), max(w[3] for w in run), max(w[4] for w in run)))
        return found


def page_words(words: Iterable[dict]) -> tuple[Word, ...]:
    """The words of a pdfplumber page (`extract_words`) as `_out_of_order` looks for them."""
    return tuple((flat, word["x0"], word["top"], word["x1"], word["bottom"]) for word in words if (flat := _flat(word["text"])))
