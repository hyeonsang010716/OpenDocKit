"""Cutting the text of a conversion result into pieces for search (`ConversionResult.chunks`).

A splitter that counts characters cuts a table away from its header and a paragraph from the headings it stands under, and
what is left says numbers without saying of what. The pieces made here are cut between the blocks of the text
(`outline.blocks`) where they can be; a piece of a table has the header of the table, and each piece begins with the
headings it stands under. Nothing here runs unless it is asked for.
"""

from bisect import bisect_left, bisect_right
from collections.abc import Callable, Iterator
import math
import re
from typing import NamedTuple, Protocol, TypeAlias
import unicodedata

from opendockit._compat import sum
from opendockit.markdown import without_highlights
from opendockit.models import Chunk, ConversionResult, DocumentFormat, SectionKind
from opendockit.outline import Block, with_paths


Length: TypeAlias = Callable[[str], int]
Part: TypeAlias = tuple[str, int, int]   # what is written of a block, and from where to where in the block it is from

# What says nothing on its own: a placeholder for content that was not read, the bare cell of a sheet picture, a mark
_NOTHING_SAID = re.compile(r"\[(?:Image|Chart|Video|OLE object)\]|\(cell [A-Z]+\d+\)|<!-- Text read from image -->")
_LETTER = re.compile(r"[^\W\d_]")
# A line in brackets over a table: its unit or a date, of what the line above it names
_IN_BRACKETS = re.compile(r"[*_]{0,3}(?:\(.*\)|\[[^\]]*\]|\uff08.*\uff09|\u3014.*\u3015|\u3008.*\u3009|\uff1c.*\uff1e)[*_]{0,3}")
_LIST_ITEM = re.compile(r"[-*+\u2022\u00b7\u25cb\u3147]\s")
_NUMBER_ONLY = re.compile(r"(?:Slide|Sheet) \d+")   # the heading of a slide or a sheet without a title
# Where running text is cut, the best place first: after a line, a sentence, a word. The lines of a PDF end where the page
# did, mostly inside a sentence, so there only the lines before an item of a list come first
_SENTENCE = r"(?<=[.!?…])[\"'”’)\]]*\s+|(?<=[。！？])[」』”’）]*"
_LINE, _WORD = re.compile(r"\n|<br>"), re.compile(r"(?<!<mark)\s+")
_ENDS = (_LINE, re.compile(_SENTENCE), _WORD)
_WRAPPED_ENDS = (re.compile(rf"\n(?=[ \t]*(?:[-*+•]|\d{{1,9}}[.)])[ \t])|<br>|{_SENTENCE}"), _LINE, _WORD)
_UNIT = re.compile(r"<br>|<mark[^>]{0,14}>|</mark>|&#?\w{1,10};")   # not cut inside
_HIGHLIGHT = re.compile(r"<mark[^>]{0,14}>|</mark>")
_JOINERS = "\u200d\ufe0f"   # zero width joiner, variation selector
_FENCE = re.compile(r"`{3,}|~{3,}")
_BAR = re.compile(r"(?<!\\)\|")
_HTML_TAG = re.compile(r'<(/?)(table|tr|t[dh])((?: (?:row|col)span="\d+")*)>')
_SPAN = re.compile(r'(row|col)span="(\d+)"')
_LONGEST_HEADER = 3   # rows of an HTML table that are taken for its header, when its first cells reach over them


def chunks(result: ConversionResult, max_length: int, length: Length) -> list[Chunk]:
    """`ConversionResult.chunks`."""
    check_max_length(max_length)
    # A common estimate of tokens is a fraction of the characters
    return list(_Packer(result, max_length, length if length is len else lambda text: math.ceil(length(text))).pack())


def check_max_length(max_length: int) -> None:
    if isinstance(max_length, bool) or not isinstance(max_length, int):
        raise TypeError(f"max_length must be an integer (got {max_length!r}).")
    if max_length < 1:
        raise ValueError(f"max_length must be at least 1 (got {max_length!r}).")


class _Piece(NamedTuple):
    """What one chunk holds of one block: `text`, from `start` to `end` in the text of the result."""

    text: str
    start: int
    end: int
    block: Block
    path: tuple[Block, ...]   # the headings it stands under


class _Packer:
    """Fills one chunk after another with the blocks of the text, in order.

    A heading waits until the content under it comes. It is then written in the chunk the content goes into: among the
    content of a chunk that was begun, or in the headings a new chunk begins with. One with no content under it, or too
    long to be written over a piece, is given as content of its own, so nothing of the text is in no chunk.
    """

    def __init__(self, result: ConversionResult, max_length: int, length: Length) -> None:
        self._result = result
        self._text = result.text
        self._max = max_length
        # A `<mark>` typed in a text of Markdown is no highlight kept by a reader
        self._cutter = _Cutter(length, _WRAPPED_ENDS if result.format is DocumentFormat.PDF else _ENDS,
                               highlights=result.options.keep_highlights and result.format is not DocumentFormat.MARKDOWN)
        self._length = length
        self._blank = length("\n\n")
        self._line_end = length("\n")
        self._pieces: list[_Piece] = []    # what the chunk being filled holds
        self._used = 0                     # its length, with the headings it begins with
        self._titled = False               # it begins with a title written nowhere before
        self._waiting: list[_Piece] = []   # the headings since the last content
        self._above: list[_Piece] = []     # the texts right above the block at hand, with nothing else between
        self._contexts: dict[tuple[int, ...], tuple[tuple[Block, ...], int]] = {}

    def pack(self) -> Iterator[Chunk]:
        for block, path in with_paths(self._result):
            if self._pieces and block.section != self._pieces[0].block.section:
                yield from self._close()
            if block.kind == "marker":
                continue
            piece = _Piece(self._text[block.start:block.end], block.start, block.end, block, path)
            if self._above and self._above[-1].block.section != block.section:
                self._above = []
            if block.kind == "heading":
                self._waiting.append(piece)
            else:
                yield from self._add(piece)
            self._above = [*self._above[-1:], piece] if block.kind == "text" else []
        yield from self._close()
        yield from self._give_waiting(())

    def _add(self, piece: _Piece) -> Iterator[Chunk]:
        size = self._length(piece.text)
        caption = self._caption(piece)
        room = self._room(piece.path) - self._caption_size(caption)
        if self._pieces:
            left = self._max - self._used - self._blank - self._waiting_size()
            begun = self._used <= self._max // 2
            # A new heading begins a new chunk once this one is half full (docs/decisions/chunks.md)
            if size <= left and (begun or not self._waiting):
                self._append(piece, size)
                return
            if size > room and begun and left >= self._max // 2 - self._blank:
                # Too long for any chunk: what is above it stays with its beginning
                yield from self._add_parts(piece, left, caption)
                return
            taken = self._take(caption)
            yield from self._close()
            if taken:
                for line in caption:
                    yield from self._add(line)
                yield from self._add(piece)
                return
        if self._begins_with_headings(piece, size):
            return
        yield from self._give_waiting(piece.path)
        if size <= room:
            self._append(*self._under(caption, piece, size))
        else:
            yield from self._add_parts(piece, room, caption)

    def _caption(self, table: _Piece) -> list[_Piece]:
        """The short line right above a table, which names it or gives its unit, and the one above a line in brackets. They take at
        most an eighth of a chunk (Pinned by: test_chunks.py::TestTables::test_each_part_of_a_table_has_its_caption)."""
        lines: list[_Piece] = []
        if table.block.kind not in ("table", "html_table"):
            return lines
        left = self._max // 8
        for line in reversed(self._above):
            left -= self._length(line.text)
            if left < 0 or not _is_caption(line.text) or lines and _LIST_ITEM.match(without_highlights(line.text)):
                break
            lines.insert(0, line)
            left -= self._blank
            if not _IN_BRACKETS.fullmatch(without_highlights(line.text)):
                break
        return lines

    def _caption_size(self, caption: list[_Piece]) -> int:
        return sum([self._length(line.text) + self._blank for line in caption])

    def _take(self, caption: list[_Piece]) -> bool:
        """Take the caption of a table out of the chunk being filled, to go into the next one with the table."""
        first = len(self._pieces) - len(caption)
        if not caption or self._waiting or first < 1 or self._pieces[first:] != caption:
            return False
        lines = first
        while first and self._pieces[first - 1].block.kind == "heading":
            first -= 1
        if not first:   # nothing but headings is above it: the next chunk would be this one again
            return False
        self._waiting = self._pieces[first:lines]
        del self._pieces[first:]
        return True

    def _under(self, caption: list[_Piece], part: _Piece, size: int) -> tuple[_Piece, int]:
        """A part of a table with the caption written over it, unless the chunk being filled ends in the caption, and its length."""
        if not caption or caption[-1] in self._pieces[-1:]:
            return part, size
        return part._replace(text="\n\n".join([*(line.text for line in caption), part.text])), size + self._caption_size(caption)

    def _add_parts(self, piece: _Piece, first: int, caption: list[_Piece]) -> Iterator[Chunk]:
        """The block in parts. Each part of a table that is in a chunk without the caption begins with it."""
        parts = _parts(piece, self._cutter, first, self._room(piece.path) - self._caption_size(caption),
                       authored=self._result.format is DocumentFormat.MARKDOWN)
        for text, start, end in parts:
            size = self._length(text)
            if self._pieces and size > first:
                taken = self._take(caption)
                yield from self._close()
                if taken:
                    for line in caption:
                        yield from self._add(line)
                    if self._used + self._blank + size > self._max:   # a heading with nothing under it came with them
                        yield from self._close()
                yield from self._give_waiting(piece.path)
            part = piece._replace(text=text, start=piece.start + start, end=piece.start + end)
            self._append(*self._under(caption, part, size))
            first = 0   # each part after the first is a chunk of its own

    def _begins_with_headings(self, piece: _Piece, size: int) -> bool:
        """Begin a chunk with the waiting headings as content, where some of them have nothing under them and all fits."""
        if not self._waiting or any(heading.block.section != piece.block.section for heading in self._waiting):
            return False
        written = self._context(piece.path)[0]
        if all(heading.block in written for heading in self._waiting):
            return False
        above = self._waiting[0].path
        if self._waiting_size() + size > self._room(above):
            return False
        first, *self._waiting = self._waiting
        self._begin(first, self._length(first.text))
        self._append(piece, size)
        return True

    def _begin(self, piece: _Piece, size: int) -> None:
        context = self._context(piece.path)[1]
        self._used = size + (context + self._blank if context else 0)
        self._pieces.append(piece)

    def _append(self, piece: _Piece, size: int) -> None:
        """Put `piece` into the chunk being filled, or begin one with it."""
        if self._pieces:
            for heading in self._waiting:
                self._used += self._blank + self._length(heading.text)
            self._pieces += self._waiting
            self._used += self._blank + size
            self._pieces.append(piece)
        else:
            self._titled = any(map(_says_something, self._waiting))
            self._begin(piece, size)
        self._waiting = []

    def _waiting_size(self) -> int:
        size = 0
        for heading in self._waiting:
            size += self._length(heading.text) + self._blank
        return size

    def _give_waiting(self, path: tuple[Block, ...]) -> Iterator[Chunk]:
        """Give the waiting headings that a chunk beginning under `path` does not begin with: they have nothing under them."""
        written = self._context(path)[0]
        alone = [heading for heading in self._waiting if heading.block not in written]
        self._waiting = [heading for heading in self._waiting if heading.block in written]
        together: list[_Piece] = []
        used = 0
        for heading in filter(_says_something, alone):
            size = self._length(heading.text)
            room = self._room(heading.path)
            if together and (used + self._blank + size > self._room(together[0].path) or together[0].block.section != heading.block.section):
                yield self._chunk(together)
                together = []
            if size <= room:
                used = used + self._blank + size if together else size
                together.append(heading)
                continue
            for text, start, end in _parts(heading, self._cutter, room, room, authored=False):
                yield self._chunk([heading._replace(text=text, start=heading.start + start, end=heading.start + end)])
        if together:
            yield self._chunk(together)

    def _room(self, path: tuple[Block, ...]) -> int:
        """How much a chunk that begins under `path` can hold."""
        size = self._context(path)[1]
        return self._max - (size + self._blank if size else 0)

    def _context(self, path: tuple[Block, ...]) -> tuple[tuple[Block, ...], int]:
        """The headings written before a chunk that begins under `path`, and their length. They take at most a third of it:
        past that the outermost are left out, which say the least of it."""
        key = tuple(heading.start for heading in path)
        if key not in self._contexts:
            first, size = len(path), 0
            while first:
                line = self._length(_headings(path[first - 1:first])) + (self._line_end if size else 0)
                if size + line > self._max // 3:
                    break
                first, size = first - 1, size + line
            kept = path[first:]
            self._contexts[key] = kept, size
        return self._contexts[key]

    def _close(self) -> Iterator[Chunk]:
        pieces, titled = self._pieces, self._titled
        self._pieces, self._used, self._titled = [], 0, False
        if pieces and (titled or any(map(_says_something, pieces))):
            yield self._chunk(pieces)

    def _chunk(self, pieces: list[_Piece]) -> Chunk:
        first = pieces[0]
        text = "\n\n".join(piece.text for piece in pieces)
        context = self._context(first.path)[0]
        content = [piece.path for piece in pieces if piece.block.kind != "heading"] or [(*piece.path, piece.block) for piece in pieces]
        shared = 0
        while all(len(path) > shared and path[shared] is content[0][shared] for path in content):
            shared += 1
        section = None if first.block.section is None else self._result.sections[first.block.section]
        return Chunk(f"{_headings(context)}\n\n{text}" if context else text,
                     tuple(heading.title for heading in content[0][:shared]), first.start, pieces[-1].end,
                     section.kind if section else SectionKind.DOCUMENT, section.index if section else 1)


def _headings(path: tuple[Block, ...]) -> str:
    return "\n".join(f"{'#' * heading.level} {heading.title}" for heading in path)


def _says_something(piece: _Piece) -> bool:
    if piece.block.kind == "heading":
        return piece.block.rank > 0 or not _NUMBER_ONLY.fullmatch(piece.block.title)   # rank 0: the converter wrote it
    return bool(_NOTHING_SAID.sub("", piece.text).strip())


def _is_caption(text: str) -> bool:
    """Whether a text can name a table or give its unit: one line with a letter in it, or a per cent sign alone, and no picture."""
    text = without_highlights(text)
    if "\n" in text or text.startswith("![") or not _NOTHING_SAID.sub("", text).strip():
        return False
    return bool(_LETTER.search(text)) or "%" in text and not any(map(str.isdigit, text))


class _Cutter:
    """Cuts running text into spans of a measured length."""

    def __init__(self, length: Length, ends: tuple[re.Pattern[str], ...], *, highlights: bool = False) -> None:
        self.length = length
        self._ends = ends
        self._highlights = highlights
        self._tags = length('<mark class="red">\\</mark>') if highlights else 0

    def least(self, text: str) -> int:
        """The least room to begin `text` in: a piece of a highlight is to hold more words than tags."""
        return self._tags * 3 if self._highlights and "<mark" in text else 0

    def spans(self, text: str, first: int, room: int, *, blank: str = r"\s*") -> Iterator[tuple[int, int]]:
        """(start, end) of pieces of at most `room` (the first of at most `first`), without the white space between them.
        `blank` matches what may be left out at the beginning of one."""
        skipped = re.compile(blank)
        start, limit = 0, first
        while (start := skipped.match(text, start).end()) < len(text):
            end = self._end(text, start, limit)
            written = len(text[start:end].rstrip())
            if written:
                yield start, start + written
            start, limit = end, room

    def texts(self, text: str, first: int, room: int, *, blank: str = r"\s*") -> Iterator[Part]:
        """What stands in each of the `spans` of `text`, and where. A highlight (`ConvertOptions.keep_highlights`) that is cut is
        closed at the cut and opened again after it: a piece with half of the tags said of nothing, or of all that follows it,
        that it is highlighted. Where there is little room for more than the tags, they are left out
        (Pinned by: test_highlights.py::TestChunks)."""
        least = self.least(text)
        if not least:
            yield from ((text[start:end], start, end) for start, end in self.spans(text, first, room, blank=blank))
            return
        if room < least:
            yield from self._without_tags(text, first, room, blank)
            return
        opened = ""
        for start, end in self.spans(text, (first if first >= least else room) - self._tags, room - self._tags, blank=blank):
            piece = text[start:end]
            before = opened
            for tag in _HIGHLIGHT.findall(piece):
                opened = "" if tag == "</mark>" else tag
            if before:
                piece = piece[len("</mark>"):].lstrip() if piece.startswith("</mark>") else before + piece
            if opened:
                if piece.endswith(opened):
                    piece = piece[:-len(opened)].rstrip()
                else:   # a lone backslash would escape the tag
                    piece += "\\</mark>" if (len(piece) - len(piece.rstrip("\\"))) % 2 else "</mark>"
            if piece:
                yield piece, start, end

    def _without_tags(self, text: str, first: int, room: int, blank: str) -> Iterator[Part]:
        ends = [0]   # of the words before, between and after the tags, in the text without them
        shifts = [0]   # how many characters of tags stand before each
        for tag in _HIGHLIGHT.finditer(text):
            shifts.append(shifts[-1] + len(tag[0]))
            ends.append(tag.end() - shifts[-1])
        words = _HIGHLIGHT.sub("", text)
        for start, end in self.spans(words, first, room, blank=blank):
            yield words[start:end], start + shifts[bisect_right(ends, start) - 1], end + shifts[bisect_left(ends, end) - 1]

    def _end(self, text: str, start: int, limit: int) -> int:
        reach = self._reach(text, start, limit)
        if reach == len(text):
            return reach
        half = start + (reach - start) // 2
        for places in self._ends:
            # White space that stands after what fits is not written
            ends = [match.end() for match in places.finditer(text, half, reach + 1)
                    if match.end() > half and len(text[half:match.end()].rstrip()) <= reach - half]
            if ends:
                return ends[-1]
        for unit in _UNIT.finditer(text, max(start + 1, reach - 18), reach + 18):
            if unit.start() < reach < unit.end():
                return unit.start()
        for end in range(reach, max(start, reach - 16), -1):   # nor between a letter and its marks
            if not _joined(text, end):
                reach = end
                break
        signs = reach - start - len(text[start:reach].rstrip("\\"))
        return reach - 1 if signs % 2 and reach > start + 1 else reach   # not between a backslash and what it escapes

    def _reach(self, text: str, start: int, limit: int) -> int:
        """The furthest end at which `text[start:end]` is at most `limit` long; one character on at the least."""
        if self.length is len:
            return min(start + max(limit, 1), len(text))
        fits, step = start, max(limit, 1)
        while (end := min(fits + step, len(text))) > fits and self.length(text[start:end]) <= limit:
            fits, step = end, step * 2
        if fits == len(text):
            return fits
        over = end
        while over - fits > 1:
            middle = (fits + over) // 2
            fits, over = (middle, over) if self.length(text[start:middle]) <= limit else (fits, middle)
        return max(fits, start + 1)


def _joined(text: str, end: int) -> bool:
    """Whether the characters on both sides of `end` are one for a reader: a letter and its accent, the parts of a Korean
    syllable or of an emoji."""
    after = text[end]
    return bool(unicodedata.combining(after)) or "\u1160" <= after <= "\u11ff" or after in _JOINERS or text[end - 1] == "\u200d"


def _parts(piece: _Piece, cutter: _Cutter, first: int, room: int, *, authored: bool) -> Iterator[Part]:
    """A block too long for one chunk, in parts of at most `room`, the first of at most `first`."""
    text, kind = piece.text, piece.block.kind
    if kind == "code":
        yield from _code_parts(text, cutter, first, room)
    elif kind == "table":
        yield from _table_parts(_BarTable(text, cutter, room), cutter, first, room)
    elif kind == "html_table" and not authored:
        yield from _table_parts(_HtmlTable(text, cutter, room), cutter, first, room)
    else:
        yield from cutter.texts(text, first, room)


def _code_parts(text: str, cutter: _Cutter, first: int, room: int) -> Iterator[Part]:
    """A block of code in parts that are each fenced as it is."""
    opening, _, body = text.partition("\n")
    body, _, closing = body.rpartition("\n")
    if not closing.lstrip(" \t>").startswith(("```", "~~~")):   # the text was cut at the limit inside it
        body, closing = text[len(opening) + 1:], opening[:len(opening) - len(opening.lstrip(" \t>"))] + _FENCE.search(opening)[0]
    fences = cutter.length(f"{opening}\n\n{closing}")
    if fences > room // 2:
        yield from ((text[start:end], start, end) for start, end in cutter.spans(text, first, room, blank=r"\n*"))
        return
    offset = len(opening) + 1
    for start, end in cutter.spans(body, first - fences, room - fences, blank=r"\n*"):
        yield f"{opening}\n{body[start:end]}\n{closing}", offset + start, offset + end


class _Table(Protocol):
    """A table as rows that can be written in parts. The rows are asked for in order."""

    first: int             # the first row that is not in the header
    places: list[tuple[int, int]]   # from where to where in the block each row is

    def wrap(self, rows: list[str]) -> str: ...          # the rows as a table, with the header
    def row(self, index: int) -> str: ...                # as it is written
    def opening(self, index: int) -> str: ...            # as the first row of a part
    def cells(self, index: int) -> list[str]: ...        # what its cells hold
    def own(self, index: int) -> list[str]: ...          # the same without the cells of rows above that reach over it
    def render(self, index: int, cells: list[str]) -> str: ...   # the row with other contents in its cells


def _table_parts(table: _Table, cutter: _Cutter, first: int, room: int) -> Iterator[Part]:
    """Whole rows as long as they fit, each part with the header. A row that does not fit alone is cut inside its cells."""
    length, line_end = cutter.length, cutter.length("\n")
    frame = length(table.wrap([])) + line_end
    index, start, limit = table.first, 0, first
    while index < len(table.places):
        rows: list[str] = []
        used = frame
        while index < len(table.places):
            row = table.row(index) if rows else table.opening(index)
            used += length(row) + line_end
            if used > limit:
                break
            rows.append(row)
            index += 1
        if rows:
            yield table.wrap(rows), start, table.places[index - 1][1]
        elif limit >= room:
            if index == table.first > 0 and _is_frame(table, index, cutter, room, frame):
                # The row is written without the header, so that is given before it: no other row may come to hold it
                yield table.wrap([]), start, table.places[index - 1][1]
                start = table.places[index][0]
            for text in _cut_row(table, index, cutter, room, frame):
                yield text, start, table.places[index][1]
                start = table.places[index][0]
            index += 1
        else:
            limit = room   # nothing was written
            continue
        limit = room
        start = table.places[index][0] if index < len(table.places) else start


def _is_frame(table: _Table, index: int, cutter: _Cutter, room: int, frame: int) -> bool:
    """Whether the header, the bars and the tags take so much that the text of the row is written without them."""
    return frame + cutter.length(table.render(index, [""] * len(table.cells(index)))) > room // 2


def _cut_row(table: _Table, index: int, cutter: _Cutter, room: int, frame: int) -> Iterator[str]:
    """A row longer than a chunk, as rows that each hold the next of its text in the cell it is from, and the first cell
    again when it is short: it mostly names the row."""
    length = cutter.length
    cells = table.cells(index)
    empty = [""] * len(cells)
    if _is_frame(table, index, cutter, room, frame):
        text = "\n".join(filter(None, table.own(index)))
        yield from (part for part, _, _ in cutter.texts(text, room, room))
        return
    frame += length(table.render(index, empty))
    name = cells[0] if len(cells) > 1 and length(cells[0]) <= room // 8 else ""
    alone = room - frame - length(name)
    held, used = list(empty), frame
    fresh = True   # nothing in `held` that was not written before
    for column, cell in enumerate(cells):
        size = length(cell)
        if not cell:
            continue
        if not fresh and size > room - used and (size <= alone or room - used < max(room // 4, cutter.least(cell))):
            yield table.wrap([table.render(index, held)])
            held, used, fresh = [name, *empty[1:]], room - alone, True
        if size <= room - used:
            held[column], used, fresh = cell, used + size, False
            continue
        for number, (part, _, _) in enumerate(cutter.texts(cell, room - used, alone, blank=r"(?:\s|<br>)*")):
            if number:
                yield table.wrap([table.render(index, held)])
                held, used = [name, *empty[1:]], room - alone
            held[column] = part.removesuffix("<br>")
            used, fresh = used + length(held[column]), False
    if not fresh:
        yield table.wrap([table.render(index, held)])


def _line_places(lines: list[str]) -> list[tuple[int, int]]:
    places, start = [], 0
    for line in lines:
        places.append((start, start + len(line)))
        start += len(line) + 1
    return places


class _BarTable:
    def __init__(self, text: str, cutter: _Cutter, room: int) -> None:
        lines = text.split("\n")
        self.places = _line_places(lines)
        self._rows = [line.lstrip(" \t>") for line in lines]
        if not self._rows[0].startswith("|") and _BAR.search(self._rows[0]) and self._rows[1].startswith("|"):
            self._rows[0] = self._rows[0][self._rows[0].index("|"):]   # behind the mark of a list item
        self._header = "\n".join(self._rows[:2])
        self.first = 2
        if cutter.length(self._header) > room // 2 or len(lines) == 2:
            self._header, self.first = "", 0
            del self._rows[1], self.places[1]   # the rule under it

    def wrap(self, rows: list[str]) -> str:
        return "\n".join([self._header, *rows] if self._header else rows)

    def row(self, index: int) -> str:
        return self._rows[index]

    opening = row

    def cells(self, index: int) -> list[str]:
        row = self._rows[index].strip().removeprefix("|")
        if row.endswith("|") and not row.endswith("\\|"):
            row = row[:-1]
        return [cell.strip() for cell in _BAR.split(row)]

    own = cells

    def render(self, index: int, cells: list[str]) -> str:
        return "| " + " | ".join(cells) + " |"


class _Cell(NamedTuple):
    tag: str
    columns: int
    rows: int
    text: str


class _HtmlTable:
    """A table the converter wrote in HTML. A cell that reaches over rows of two parts is written in both, with the rows it has
    there, so the cells after it stay in their columns. Their texts take at most a quarter of a part, and past that the cells
    are empty. Known accepted gap: where more cells reach over a row than a part has room for, they are left out
    (Pinned by: test_chunks.py::TestTables::test_tall_cells_do_not_multiply_the_text, TestTime)."""

    def __init__(self, text: str, cutter: _Cutter, room: int) -> None:
        lines = text.split("\n")
        closed = lines[-1].lstrip(" \t>").startswith("</") or len(lines) == 1
        self.places = _line_places(lines)[1:len(lines) - closed]
        self._rows = [line.lstrip(" \t>") for line in lines[1:len(lines) - closed]]
        self._repeated = room // 4
        self._most = max(room // 8, 8)
        self._crowded = False
        self._length = cutter.length
        self._over: dict[int, tuple[_Cell, int]] = {}   # column → the cell that reaches over it and the first row it does not
        self._next = 0                                  # the row the columns are known up to
        self._last: tuple[int, list[_Cell]] = -1, []    # the row asked for last and its cells
        self.first = 0
        self._header: list[str] = []
        top = _html_cells(self._rows[0]) if self._rows else []
        if top and all(cell.tag == "th" for cell in top):
            count = max(cell.rows for cell in top)
            count = count if count <= _LONGEST_HEADER and count < len(self._rows) else 1
            # A cell that reaches below the header is written again in the first row of each part (`opening`)
            header = [_html_row([cell._replace(rows=min(cell.rows, count - index)) for cell in _html_cells(row)])
                      for index, row in enumerate(self._rows[:count])]
            if len(self._rows) > count and cutter.length("\n".join(header)) <= room // 2:
                self._header, self.first = header, count

    def wrap(self, rows: list[str]) -> str:
        return "\n".join(["<table>", *self._header, *rows, "</table>"])

    def row(self, index: int) -> str:
        return self._rows[index]

    def opening(self, index: int) -> str:
        cells, reached = self._with_those_over(index)
        self._last = index, cells   # it is asked for again for each part when the row is cut
        return _html_row(cells) if reached else self._rows[index]

    def cells(self, index: int) -> list[str]:
        return [_flat(cell.text) for cell in self._opened(index)]

    def render(self, index: int, cells: list[str]) -> str:
        return _html_row([cell._replace(rows=1, text=text) for cell, text in zip(self._opened(index), cells, strict=True)])

    def own(self, index: int) -> list[str]:
        return [_flat(cell.text) for cell in _html_cells(self._rows[index])]

    def _opened(self, index: int) -> list[_Cell]:
        if self._last[0] != index:
            self.opening(index)
        return self._last[1]

    def _with_those_over(self, index: int) -> tuple[list[_Cell], bool]:
        """The cells of a row with those of rows above that reach over it, in the order of their columns."""
        while self._next < index and not self._crowded:
            for column, cell in self._placed(self._next):
                if cell.rows > 1:
                    text = cell.text if self._length(cell.text) <= self._repeated else ""   # measured once when it is long
                    self._over[column] = cell._replace(text=text), self._next + cell.rows
            self._next += 1
            if len(self._over) > self._most:
                self._crowded, self._over = True, {}
        placed = self._placed(index)
        over, left = [], self._repeated
        for column, (cell, end) in sorted(self._over.items()):
            size = self._length(cell.text)
            fits = size <= left
            left -= size if fits else 0
            over.append((column, cell._replace(rows=end - index, text=cell.text if fits else "")))
        return [cell for _, cell in sorted([*over, *placed], key=lambda place: place[0])], bool(over)

    def _placed(self, index: int) -> list[tuple[int, _Cell]]:
        self._over = {column: (cell, end) for column, (cell, end) in self._over.items() if end > index}
        placed, column = [], 0
        for cell in _html_cells(self._rows[index]):
            while column in self._over:
                column += self._over[column][0].columns
            placed.append((column, cell))
            column += cell.columns
        return placed


def _html_cells(row: str) -> list[_Cell]:
    """The cells of a row the converter wrote; a table in one is part of its text."""
    cells: list[_Cell] = []
    depth = start = 0
    opened: re.Match[str] | None = None
    for tag in _HTML_TAG.finditer(row):
        closing, name, spans = tag.groups()
        if name == "table":
            depth += -1 if closing else 1
        elif depth or name == "tr":
            continue
        elif not closing:
            opened, start = tag, tag.end()
        elif opened is not None:
            cells.append(_html_cell(opened, row[start:tag.start()]))
            opened = None
    if opened is not None:   # the text was cut at the limit inside it
        cells.append(_html_cell(opened, row[start:]))
    return cells


def _html_cell(tag: re.Match[str], text: str) -> _Cell:
    spans = {name: int(number) for name, number in _SPAN.findall(tag[3])}
    return _Cell(tag[2], spans.get("col", 1), spans.get("row", 1), text)


def _html_row(cells: list[_Cell]) -> str:
    return "<tr>" + "".join(
        f"<{cell.tag}" + (f' rowspan="{cell.rows}"' if cell.rows > 1 else "") + (f' colspan="{cell.columns}"' if cell.columns > 1 else "")
        + f">{cell.text}</{cell.tag}>" for cell in cells) + "</tr>"


def _flat(text: str) -> str:
    """The text of a cell that has to be cut, the rows of a table in it as lines."""
    if "<table>" not in text:
        return text
    lines = _HTML_TAG.sub(lambda tag: "<br>" if tag[2] != "td" and tag[2] != "th" else " " if tag[1] else "", text)
    return re.sub(r"(?:\s*<br>\s*)+", "<br>", lines).removeprefix("<br>").removesuffix("<br>").strip()
