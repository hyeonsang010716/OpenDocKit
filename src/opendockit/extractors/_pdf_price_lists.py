"""Price lists without rules (a menu, a fee schedule, a list of services): items down the left, each with its price or
prices on its own line far to the right, and lines of description under an item. Read line by line the prices came
apart from their items, one column after the text; read as a table each price stays with its item.

Runs after the other searches for tables, on the lines they left: a statement or a table of figures they read is not
looked at again.
"""

from bisect import bisect_left, bisect_right
from dataclasses import replace
import re
from statistics import median

from opendockit._compat import sum
from opendockit.extractors._pdf_model import _Line, _original_lines_of, _Page, _Table
from opendockit.markdown import render_table


# One amount: a currency sign or code and a number, or a number with decimals ('£11.95', '€ 6,50', '$40.50', '12.00')
_AMOUNT = r"(?:[$€£¥₩]\s?\d[\d,.']*|\d[\d,.']*\s?(?:€|EUR|USD|GBP|CHF|kr)|\d{1,3}(?:[.,]\d{3})*[.,]\d{2})"
_PRICES = re.compile(rf"\s*{_AMOUNT}(?:\s+{_AMOUNT}){{0,3}}\s*")
_ONE = re.compile(_AMOUNT)
_WORD = re.compile(r"[^\W\d_]{2}")
# Rows of a list at least, the share of its prices that hold a currency sign or decimals at least (a column of page
# numbers or years is no price list), and how far apart the edges of a column may be (points)
_ROWS_MIN = 3
_PRICED_SHARE = 0.6
_EDGE = 3.0
# How far below the line above a line of description starts at most, and how far it may be set in (line heights)
_DESCRIPTION_GAP = 1.5
_DESCRIPTION_INDENT = 4.0
# Lines of a page at most for the search (as `_pdf_record_tables`), and lines looked at to place the prices at most
_PAGE_LINES_MAX = 1500
# A header over the prices stands this many line heights above the first item at most
_HEADER_REACH = 2.5
# How far apart the pieces of an item may stand (line heights)
_PIECE_GAP = 3.0
# Words of an item line at most: an item names a thing, it is no paragraph
_ITEM_WORDS_MAX = 12


def _extract_price_lists(page: _Page) -> None:
    """Make tables of the price lists of the page and take their lines out of the body flow (Pinned by:
    test_pdf_price_lists.py)."""
    if page.simple or not _ROWS_MIN * 2 <= len(page.lines) <= _PAGE_LINES_MAX:
        return
    lines = sorted(page.lines, key=lambda line: (line.top, line.x0))
    tops = [line.top for line in lines]
    tallest = max((line.height for line in lines if line.height == line.height), default=0.0)
    rows = []
    pieces: dict[int, list[_Line]] = {}
    for value in lines:
        if not _PRICES.fullmatch(value.text):
            continue
        middle = (value.top + value.bottom) / 2
        near = lines[bisect_left(tops, middle - tallest):bisect_right(tops, middle)]
        beside = [line for line in near if line is not value and line.x1 < value.x0 - value.height
                  and line.top <= middle <= line.bottom and not _PRICES.fullmatch(line.text)]
        if beside:
            # the text right before the prices, and the pieces of the row that go on to its left ('6.' before 'pokój')
            chain = [max(beside, key=lambda line: line.x1)]
            for line in sorted(beside, key=lambda line: -line.x1):
                if line is not chain[-1] and chain[-1].x0 - line.x1 <= chain[-1].height * _PIECE_GAP and line.x1 <= chain[-1].x0 + 1:
                    chain.append(line)
            chain.reverse()
            item = chain[-1] if len(chain) == 1 else replace(chain[-1], x0=chain[0].x0, text=" ".join(line.text for line in chain),
                                                              top=min(line.top for line in chain), bottom=max(line.bottom for line in chain))
            pieces[id(item)] = chain
            rows.append((item, value))
    groups: dict[tuple[float, float], list[tuple[_Line, _Line]]] = {}
    for item, value in rows:
        key = next((key for key in groups if abs(key[0] - item.x0) <= _EDGE and abs(key[1] - value.x1) <= _EDGE),
                   (item.x0, value.x1))
        groups.setdefault(key, []).append((item, value))
    taken: set[int] = set()
    outliers: list[tuple[_Line, _Line]] = []
    order = {id(value): index for index, (_, value) in enumerate(sorted(rows, key=lambda row: row[1].top))}
    for group in groups.values():
        group = sorted(group, key=lambda row: row[0].top)
        # the rows of a list follow each other: a priced row of another column between two of them makes a statement of
        # several levels ('Income' over 'Event Registration' over 'Total Income'), which the other searches read
        places = [order[id(value)] for _, value in group]
        if places[-1] - places[0] != len(places) - 1:
            continue
        for run in (runs := _runs(group, lines, tops, taken, pieces)):
            table, used = _price_table(run, lines, tops, taken, pieces)
            if table is not None:
                page.tables.append(table)
                taken.update(id(original) for line in used for original in _original_lines_of(line))
        kept = {id(row[0]) for run in runs for row in run}
        if kept and any(id(line) in taken for row in group for line in (row[1],)):
            outliers += [row for row in group if id(row[0]) not in kept and len(pieces[id(row[0])]) == 1]
    if taken:
        listed = [line for line in page.lines if id(line) in taken]
        page.listed_chars = (page.listed_chars[0] + sum(len(line.text) for line in listed),
                             page.listed_chars[1] + sum(len(line.text) for line in listed if line.bold))
        page.lines = [line for line in page.lines if id(line) not in taken]
        # a row left out of its list for being set otherwise (a title with its price) is one line, as the rows of its
        # list would have made it (`_join_row_fragments`); each row once, the page's lines rebuilt once
        present = {id(line) for line in page.lines}
        swaps: dict[int, _Line] = {}
        dropped: set[int] = set()
        for item, value in outliers:
            if id(item) in swaps or id(item) not in present or id(value) not in present or id(value) in dropped:
                continue
            originals = tuple(original for piece in pieces[id(item)] for original in (*piece.joined, piece))
            swaps[id(item)] = replace(item, text=f"{item.text} {value.text}", x1=value.x1, parts=(), fine_parts=(),
                                      joined=(*originals, *value.joined, value))
            dropped.add(id(value))
        if swaps:
            page.lines = [swaps.get(id(line), line) for line in page.lines if id(line) not in dropped]


def _between(lines: list[_Line], tops: list[float], top: float, bottom: float, x0: float, x1: float) -> list[_Line]:
    """The lines starting between `top` and `bottom` that reach into the band from `x0` to `x1`."""
    return [line for line in lines[bisect_right(tops, top):bisect_left(tops, bottom)] if line.x1 > x0 and line.x0 < x1]


def _runs(group: list[tuple[_Line, _Line]], lines: list[_Line], tops: list[float], taken: set[int],
          pieces: dict[int, list[_Line]]) -> list[list[tuple[_Line, _Line]]]:
    """The group cut where something other than the description of the item above stands between two rows: a section
    title ('Mains' centred over the list, or in another weight), a name set more boldly than the items (the price stood
    on its description line). None when a line set as the items are stands between two of them without a price. The
    rows whose item is set otherwise than most (a title with a price over the list) are left out."""
    sizes = sorted(item.size for item, _ in group)
    common_size = sizes[len(sizes) // 2]
    bold = sum(1 for item, _ in group if item.bold) * 2 > len(group)
    runs: list[list[tuple[_Line, _Line]]] = [[]]
    right = max(value.x1 for _, value in group)
    for index, (item, value) in enumerate(group):
        if abs(item.size - common_size) > 1.0 or item.bold != bold:
            runs.append([])
            continue
        if runs[-1]:
            above, _ = runs[-1][-1]
            members = {id(line) for row in runs[-1] for line in (*pieces[id(row[0])], row[1])} | {id(line) for line in pieces[id(item)]}
            between = [line for line in _between(lines, tops, above.top + 0.5, item.top - 0.5, above.x0 - above.height, right)
                       if id(line) not in members and id(line) not in taken and line is not value]
            foreign = [line for line in between if not _describes(line, above)]
            described = [line for line in between if _describes(line, above)]
            if described and not foreign:
                last = max(described, key=lambda line: line.bottom)
                previous = max((line.bottom for line in described if line.bottom < last.top), default=above.bottom)
                if item.top - last.bottom < (last.top - previous) * 0.75:
                    return []  # it hangs on the next item: the first line of its name, not a description of this one
            # a line set as the items are, in their column, with no price: an item without one, or the first line of a
            # name whose price stands at its last - the rows cannot be told apart, and the list stays text
            if any(abs(line.size - above.size) <= 0.3 and line.bold == above.bold and line.italic == above.italic
                   and abs(line.x0 - above.x0) <= above.height for line in foreign):
                return []
            if foreign:
                runs.append([])
        runs[-1].append((item, value))
    return [run for run in runs if len(run) >= _ROWS_MIN]


def _describes(line: _Line, item: _Line) -> bool:
    """Whether a line under an item can be its description: in its column, set in from it a little at most, and less
    prominent - smaller, or as large but not bold under a bold item, or slanted under an upright one."""
    if _PRICES.fullmatch(line.text) or not item.x0 - item.height <= line.x0 <= item.x0 + item.height * _DESCRIPTION_INDENT:
        return False
    if line.size < item.size - 0.3:
        return True
    return abs(line.size - item.size) <= 0.3 and ((item.bold and not line.bold) or (line.italic and not item.italic))


def _price_table(group: list[tuple[_Line, _Line]], lines: list[_Line], tops: list[float], taken: set[int],
                 pieces: dict[int, list[_Line]]) -> tuple[_Table | None, list[_Line]]:
    if len(group) < _ROWS_MIN or any(id(line) in taken for item, value in group for line in (*pieces[id(item)], value)):
        return None, []
    prices = [price for _, value in group for price in _ONE.findall(value.text)]
    if sum(1 for price in prices if re.search(r"[$€£¥₩]|EUR|USD|GBP|CHF|kr|[.,]\d{2}$", price)) < len(prices) * _PRICED_SHARE:
        return None, []
    items = [item.text.strip() for item, _ in group]
    # the items are things, named in words and mostly by different names: not a unit repeated down a column ('ACRES'),
    # not formulas ('= 1.68')
    if sum(1 for text in items if _WORD.search(text)) < len(items) or len(set(items)) < len(items) * 0.7:
        return None, []
    if _ticks(prices):
        return None, []
    counts = [len(_ONE.findall(value.text)) for _, value in group]
    width = max(set(counts), key=counts.count)
    if counts.count(width) < len(counts) * 0.7 or any(len(item.text.split()) > _ITEM_WORDS_MAX for item, _ in group):
        return None, []
    height = median(item.height for item, _ in group)
    gaps = [below[0].top - above[0].bottom for above, below in zip(group, group[1:], strict=False)]
    if gaps and max(gaps) > max(median(gaps) * 3, height * 6):
        return None, []  # two lists, or a list and a later one: each is found on its own (`_ROWS_MIN`)
    value_left = min(value.x0 for _, value in group)

    def description(item: _Line, value: _Line, until: float, most: int) -> list[_Line]:
        """The lines right under an item that describe it, each under the one before, `most` at most. Below the price a
        line may reach under the price column; beside it, it may not."""
        found, bottom = [], item.bottom
        for line in _between(lines, tops, item.top + 0.5, until - 0.5, item.x0 - height, value_left):
            beside = line.x1 >= value_left and line.top < value.bottom - 0.5
            if len(found) >= most or id(line) in taken or beside or line.top - bottom > height * _DESCRIPTION_GAP:
                break
            if not _describes(line, item):
                break
            found.append(line)
            bottom = line.bottom
        return found

    notes = [description(item, value, group[index + 1][0].top, len(lines)) for index, (item, value) in enumerate(group[:-1])]
    # every line between two rows that describes the item above is in its cell, or the list is no list this search reads
    # (a description it would leave behind came apart from its item)
    for (item, value), (after, _), described in zip(group, group[1:], notes, strict=False):
        between = [line for line in _between(lines, tops, item.top + 0.5, after.top - 0.5, item.x0 - height, value_left)
                   if id(line) not in taken and line is not value and _describes(line, item)]
        if len(between) != len(described):
            return None, []
    # under the last item as many lines at most as under any other: a note under the list ('All prices include VAT')
    last, last_value = group[-1]
    notes.append(description(last, last_value, last.bottom + height * _DESCRIPTION_GAP * (max(map(len, notes), default=0) + 1),
                             max(map(len, notes), default=0)))
    grid, used = [], []
    for (item, value), described in zip(group, notes, strict=True):
        cell = "\n".join([item.text, *(line.text for line in described)])
        amounts = _ONE.findall(value.text)
        grid.append([cell, *amounts, *[""] * (width - len(amounts))][:width + 1])
        used += [*pieces[id(item)], value, *described]
    header = _header(group, lines, width, height, taken)
    if header is not None:
        cells, header_lines = header
        grid.insert(0, cells)
        used += header_lines
    taken_lines = {id(line) for line in used}
    return _Table(top=min(line.top for line in used), bottom=max(line.bottom for line in used),
                  x0=min(line.x0 for line in used), x1=max(line.x1 for line in used),
                  text=render_table(grid), rows=grid, spans=()), [line for line in lines if id(line) in taken_lines]


def _ticks(prices: list[str]) -> bool:
    """Whether the numbers step evenly up or down (the scale of a chart, '$2.0', '$1.0', '$0.0'): no prices."""
    numbers = []
    for price in prices:
        digits = re.sub(r"[^\d.,]", "", price).replace(",", ".")
        try:
            numbers.append(float(digits if digits.count(".") <= 1 else digits.replace(".", "", digits.count(".") - 1)))
        except ValueError:
            return False
    steps = {round(b - a, 6) for a, b in zip(numbers, numbers[1:], strict=False)}
    return len(numbers) >= 3 and len(steps) == 1 and 0 not in steps


def _header(group: list[tuple[_Line, _Line]], lines: list[_Line], width: int, height: float,
            taken: set[int]) -> tuple[list[str], list[_Line]] | None:
    """The header over the prices: short pieces right above the first item, as many as its prices, over the price column
    (the name of the list on the item side, at the same height, goes with them)."""
    first, value = group[0]
    above = [line for line in lines if id(line) not in taken and first.top - height * _HEADER_REACH <= line.top < first.top - 1]
    if not above:
        return None
    left = min(value.x0 for _, value in group) - height * 2
    right = max(value.x1 for _, value in group) + height
    over = [line for line in above if left <= (line.x0 + line.x1) / 2 <= right and not _PRICES.fullmatch(line.text)]
    words = " ".join(line.text for line in sorted(over, key=lambda line: line.x0)).split()
    if len(words) != width or any(len(word) > 12 or not re.search(r"[^\W\d_]", word) for word in words):
        return None
    name = [line for line in above if abs(line.x0 - first.x0) <= height and line.x1 < value.x0]
    return [name[-1].text if name else "", *words], over + name[-1:]
