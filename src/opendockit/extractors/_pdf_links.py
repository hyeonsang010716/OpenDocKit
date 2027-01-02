"""Links of a PDF page: the web addresses of its link annotations, set on the lines whose text they cover
(`ConvertOptions.keep_links`). The text is written `[text](address)` where the paragraphs are rendered
(`_pdf_paragraphs._linked`), through the rules every other reader follows (`_inline`).

The links are found right after the page is read, from the same page object, and touch nothing of how its lines are made:
a link is only a mark on a line. The annotations are read by hand, one level deep (`_link_boxes`): pdfplumber's
`page.hyperlinks` resolves every key of every annotation all the way down, and a few kilobytes of objects that each point
twice to the next took it exponential time (an independent review; the form reader avoids it for the same reason).
"""

from bisect import bisect_left, bisect_right
from functools import lru_cache
import math
import re
from urllib.parse import unquote

from pdfminer.pdftypes import resolve1
from pdfminer.psparser import PSLiteral

from opendockit.extractors._inline import LINK_OPEN, before_mark, link_close, link_target, resolve_inline
from opendockit.extractors._pdf_chars import _text_from_chars
from opendockit.extractors._pdf_formulas import _as_written, _letters_read
from opendockit.extractors._pdf_model import _Line
from opendockit.extractors._pdf_wide_spacing import _WIDE


# The annotations of a page looked at, at most; a page with more web links than `_LINKS_MAX` keeps none (an index or a
# generated catalogue). Characters looked at while placing the links of a page, at most: past it the rest keep no link.
_ANNOTATIONS_MAX = 2000
_LINKS_MAX = 500
_LINK_WORK = 200_000
# Links of one text in a table whose order is checked, at most; characters of table text searched for link texts, at most
_ORDERED_MAX = 200
_TABLE_WORK = 2_000_000
# A line belongs to a link's rectangle when this share of its height at least lies in it
_LINE_IN_RECTANGLE = 0.5
# The characters the inline marks are made of (`_inline`): text of the document that holds them could open a link
_MARK_CHARACTERS = re.compile("[\x0e-\x14\x16-\x18]")


def _name(value: object) -> str | None:
    value = resolve1(value)
    return value.name if isinstance(value, PSLiteral) else None


def _link_boxes(page: object) -> list[tuple[tuple[float, float, float, float], str]]:
    """((x0, top, x1, bottom) in the coordinates of the page's characters, vetted address) of each web link annotation of
    an unrotated page, duplicates once. Only `/Subtype /Link` with an `/A` action of `/S /URI` and a string `/URI`."""
    try:
        if page.page_obj.rotate % 360:
            return []
        box = page.page_obj.mediabox
        references = resolve1(page.page_obj.annots)
    except Exception:  # noqa: BLE001 — the page is read without its links
        return []
    if not isinstance(references, list) or not (isinstance(box, list | tuple) and len(box) == 4):
        return []
    try:
        media_x0, media_y1 = float(box[0]), float(box[3])
        drawn = getattr(page, "as_drawn", page)  # a page with its text on its side stands turned (`_pdf_sideways`)
        left, top = float(drawn.mediabox[0]), float(drawn.mediabox[1])
    except (TypeError, ValueError):
        return []
    found: dict[tuple[float, float, float, float], str] = {}
    for reference in references[:_ANNOTATIONS_MAX]:
        try:
            annotation = resolve1(reference)
            if not isinstance(annotation, dict) or _name(annotation.get("Subtype")) != "Link":
                continue
            action = resolve1(annotation.get("A"))
            if not isinstance(action, dict) or _name(action.get("S")) != "URI":
                continue
            address = resolve1(action.get("URI"))
            address = address.decode("utf-8") if isinstance(address, bytes) else address
            url = link_target(address) if isinstance(address, str) else None
            rect = resolve1(annotation.get("Rect"))
            # a run of dots would be shortened as a leader where the page is written (`_shortened_leaders`)
            if not url or "..." in url or not isinstance(rect, list) or len(rect) != 4:
                continue
            x0, x1 = sorted(float(resolve1(value)) for value in rect[0::2])
            y0, y1 = sorted(float(resolve1(value)) for value in rect[1::2])
        except Exception:  # noqa: BLE001 — one annotation that cannot be read is left out, the others are still read
            continue
        corners = (x0 - media_x0 + left, media_y1 - y1 + top, x1 - media_x0 + left, media_y1 - y0 + top)
        if all(math.isfinite(value) for value in corners) and corners[2] > corners[0] and corners[3] > corners[1]:
            found.setdefault(corners if drawn is page else page.turned(corners), url)
    return [] if len(found) > _LINKS_MAX else list(found.items())


def _attach_links(page: object, lines: list[_Line]) -> list[tuple[str, str, float, float, float, float]]:
    """Set on each line of `lines` (read from `page`) the (text, address, start) of the web links whose rectangles cover
    part of it: the text is the characters of the line whose middle lies in the rectangle, `start` where that text stands
    in the line's text (the occurrence nearest to the rectangle's place). A link whose text the line does not hold, or
    whose text shows its own address (`_shows_its_address`), is left out (Pinned by: test_pdf_links.py::TestLinks).

    Gives back each link found as (text, address, x0, x1 of its characters, top, bottom of its line): the page keeps them
    (`_Page.link_entries`), so that a line made later from these lines and a table cell get their links too
    (`relink_lines`, `link_table_text`)."""
    entries: list[tuple[str, str, float, float, float, float]] = []
    links = _link_boxes(page)
    if not links:
        return entries
    chars = sorted((char for char in _letters_read(page) if char.get("text") and math.isfinite(char["top"] + char["bottom"])),
                   key=lambda char: (char["top"] + char["bottom"]) / 2)
    middles = [(char["top"] + char["bottom"]) / 2 for char in chars]
    work = 0
    placed: set[int] = set()  # the links found on a line
    shown: list[tuple[str, float, float]] = []  # (address, top, bottom) of the links whose text shows their address
    for line in lines:
        height = line.bottom - line.top
        if not height > 0:
            continue
        own = None
        found = []
        for number, ((x0, top, x1, bottom), url) in enumerate(links):
            covered = min(bottom, line.bottom) - max(top, line.top)
            if covered < height * _LINE_IN_RECTANGLE or x1 <= line.x0 or x0 >= line.x1:
                continue
            if own is None:
                own = chars[bisect_left(middles, line.top):bisect_right(middles, line.bottom)]
                own = [char for char in own if line.x0 - 1 <= (char["x0"] + char["x1"]) / 2 <= line.x1 + 1]
            work += len(own)
            if work > _LINK_WORK:
                return entries
            inside = [char for char in own if x0 <= (char["x0"] + char["x1"]) / 2 <= x1]
            inside = _as_written(page, inside)
            text = _text_from_chars(inside).strip() if inside else ""
            start, text = _place_in(line, text, x0) if text else (-1, text)
            if start >= 0:
                placed.add(number)
                _note_at_the_ends(line, text, url, start)
            if start >= 0 and _shows_its_address(text, url):
                shown.append((url, line.top, line.bottom))
            elif start >= 0:
                found.append((text, url, start))
                entries.append((text, url, min(char["x0"] for char in inside), max(char["x1"] for char in inside),
                                line.top, line.bottom))
        if found:
            line.links = _without_overlaps(found)  # overlapping links: the first keeps its text
    # A link over no line of the page: its characters were taken before lines were made (the cells of a ruled table are
    # read from the characters). It is kept with the characters under it, one line of them, for the table it is in.
    for number, ((x0, top, x1, bottom), url) in enumerate(links):
        if number in placed:
            continue
        under = chars[bisect_left(middles, top):bisect_right(middles, bottom)]
        work += len(under)
        if work > _LINK_WORK:
            break
        inside = [char for char in under if x0 <= (char["x0"] + char["x1"]) / 2 <= x1]
        if not inside or max(char["bottom"] for char in inside) - min(char["top"] for char in inside) > 2 * max(
                char["bottom"] - char["top"] for char in inside):
            continue  # nothing under it, or more than one line of text: no single place to write it
        inside = _as_written(page, inside)
        text = _text_from_chars(inside).strip()
        lowest, highest = min(char["top"] for char in inside), max(char["bottom"] for char in inside)
        if text and _shows_its_address(text, url):
            shown.append((url, lowest, highest))
        elif text:
            entries.append((text, url, min(char["x0"] for char in inside), max(char["x1"] for char in inside),
                            lowest, highest))
    return _without_address_pieces(entries, shown) if shown else entries


# Characters a page draws for others of an address: the tilde of TeX, the dashes set for a hyphen
_AS_IN_AN_ADDRESS = str.maketrans({"\u223c": "~", "\u02dc": "~", "\u2010": "-", "\u2011": "-", "\u2013": "-", "\u2212": "-"})
# What an address may be written without ('github.com/a', '10.1000/182'), and the mark of a sentence its link may take along
_LEFT_OUT = re.compile(r"(?i)https?://(?:(?:dx\.)?doi\.org/|www\.)?")
_AFTER_AN_ADDRESS = ".,;:)]"
_ADDRESS_MAX = 2000


@lru_cache(maxsize=256)
def _forms_of(url: str) -> tuple[str, ...]:
    """The ways a page may write the address `url` out, to be compared with `_as_address`. An address longer than `_ADDRESS_MAX` is
    not looked at."""
    if len(url) > _ADDRESS_MAX:
        return ()
    whole = [form for address in dict.fromkeys((url, unquote(url))) for form in (
        address, re.sub(r"(?i)^https?://", "", address), _LEFT_OUT.sub("", address, count=1))]
    return tuple(dict.fromkeys(_as_address(form).rstrip("/") for form in whole))


def _as_address(text: str) -> str:
    return text.translate(_AS_IN_AN_ADDRESS).casefold()


def addresses_over_lines(lines: list[_Line]) -> tuple[set[int], set[tuple[int, int]]]:
    """The lines (by number) that go on with the address the line before them ends in, and the pieces, each by its line and its
    place in it, of the addresses the lines write out to their end.

    The page breaks a long address after a slash or a full stop, and each piece has a link of its own to the whole address.
    That says it, and nothing is guessed: the pieces, put together from the first, are how the address begins, letter for
    letter, and they write it to its end. Short of it nothing changes: the link of the last piece has the address whole.
    Cut, 'https://github.com/' and 'a/b' named another page and none (Pinned by:
    test_pdf_links.py::TestAddressesOverLines)."""
    going_on: set[int] = set()
    whole: set[tuple[int, int]] = set()
    pieces: list[tuple[int, int]] = []  # of the address being written, with its text so far and where it leads
    written = url = ""
    for number, line in enumerate(lines):
        piece = _piece_at(line, 0)
        longer = text = ""
        if written and piece and piece[1] == url:
            # The line may end in one character more, the full stop the address is broken after (`_note_at_the_ends`)
            text = line.text if len(line.text) == len(piece[0]) + 1 else piece[0]
            longer = _goes_on(written, text, url)
            if not longer:
                text = piece[0]
                longer = _goes_on(written, text, url)
        if longer:
            pieces.append((number, 0))
            if longer in _forms_of(url):
                whole.update(pieces)
                going_on.update(line for line, _ in pieces[1:])
            written = written + text if text == line.text else ""
        else:
            written = ""
        if not written and (last := _piece_at(line, -1)):
            written, url = last
            pieces = [(number, len(line.text) - len(written))]
    return going_on, whole


def address_runs_on(lines: list[_Line], line: _Line) -> bool:
    """Whether `line` begins with the next piece of the address the last of `lines`, a paragraph, ends in: it is of the paragraph. The
    address is read from its beginning: 'Soup' and 'Salad' set apart, both with the address of '/soupsalad', are two headings."""
    below = _piece_at(line, 0)
    written = ""
    for above in reversed(lines) if below else ():
        piece = _piece_at(above, -1)
        if not piece or piece[1] != below[1] or len(written) > len(below[1]):
            return False
        written = piece[0] + written
        if _goes_on(written, below[0], below[1]):
            return True
        if piece[0] != above.text:
            return False
    return False


def _goes_on(written: str, piece: str, url: str) -> str:
    """What is written of the address `url` once `piece` follows `written`, as `_forms_of` writes it; '' when the two together
    are not how it begins. The mark of a sentence after an address is no part of it."""
    longer = _as_address(written + piece)
    forms = _forms_of(url)
    if not any(form.startswith(longer.rstrip("/")) for form in forms):
        longer = longer.rstrip(_AFTER_AN_ADDRESS)
        if longer.rstrip("/") not in forms:
            return ""
    return longer.rstrip("/")


def _piece_at(line: _Line, end: int) -> tuple[str, str] | None:
    """The (text, address) of the link the line begins (`end` 0) or ends with (-1), while the line still has that text there."""
    link = line.end_links[end] if line.end_links else None
    return link if link and (line.text.endswith(link[0]) if end else line.text.startswith(link[0])) else None


def _note_at_the_ends(line: _Line, text: str, url: str, start: int) -> None:
    """Note a link the line begins or ends with (`_Line.end_links`). One character after the link, at the end of the line, is
    taken with it: TeX sets the full stop an address is broken after outside the box of its link."""
    first, last = line.end_links or (None, None)
    if start == 0 and first is None:  # (of two links over one place the first is written: `_without_overlaps`)
        first = text, url
    if len(line.text) - 1 <= start + len(text):
        last = line.text[start:], url
    line.end_links = (first, last) if first or last else ()


def _without_address_pieces(entries: list[tuple[str, str, float, float, float, float]],
                            shown: list[tuple[str, float, float]]) -> list[tuple[str, str, float, float, float, float]]:
    """The links the page keeps for lines made later and for table cells, less the pieces of an address written out over
    several lines: an address a narrow cell cut ('https://fondatio' / 'n-' / 'terresolidaire.o' / 'rg/quest-ce-' / 'que-')
    is one link drawn line by line, and the pieces that hold no dot or slash ('n-', 'que-') do not show their address by
    themselves (`_shows_its_address`). A link whose text stands in its address and whose line follows, with no line
    between, a line of the same link that shows the address is such a piece: in a cell it put a piece of the address
    between brackets. The links set on the lines themselves keep such a piece: the address cut by a line break in running
    text is whole only in the link of its last piece, and some pages give no other (Pinned by:
    test_pdf_links.py::TestAddressWrittenOut)."""
    pieces = sorted([(top, bottom, url, -1) for url, top, bottom in shown]
                    + [(entry[4], entry[5], entry[1], index) for index, entry in enumerate(entries)])
    ends: dict[str, float] = {}
    dropped: set[int] = set()
    for top, bottom, url, index in pieces:
        follows = url in ends and -(bottom - top) / 2 <= top - ends[url] <= bottom - top
        if index < 0:
            ends[url] = bottom
        elif follows and _within_address(entries[index][0], url):
            dropped.add(index)
            ends[url] = bottom
    return [entry for index, entry in enumerate(entries) if index not in dropped]


def _within_address(text: str, url: str) -> bool:
    squeezed = re.sub(r"\W+", "", text).lower()
    return bool(squeezed) and squeezed in _letters_of(url)


@lru_cache(maxsize=16)
def _letters_of(url: str) -> str:
    return re.sub(r"\W+", "", unquote(url)).lower()


def _without_overlaps(found: list[tuple[str, str, int]]) -> tuple[tuple[str, str, int], ...]:
    """The links of a line in their order, of overlapping ones the first."""
    kept, end = [], 0
    for link in sorted(found, key=lambda link: link[2]):
        if link[2] >= end:
            kept.append(link)
            end = link[2] + len(link[0])
    return tuple(kept)


def relink_lines(lines: list[_Line], entries: list[tuple[str, str, float, float, float, float]]) -> None:
    """Give the lines without links the links of the page (`entries`, from `_attach_links`) that lie on them: a line made
    later from the lines the links were set on — a row of pieces joined (`_pdf_row_joins`), cells joined, a line split into
    pieces — was made without them, and a row of five links in a footer lost all five. A link belongs to a line when the
    middle of its line lies inside the line's height and its characters inside its width; its text is placed in the line's
    text as `_attach_links` places it (Pinned by: test_pdf_links.py::TestLinksOfLinesMadeLater)."""
    if not entries:
        return
    entries = sorted(entries, key=lambda entry: (entry[4] + entry[5]) / 2)
    middles = [(entry[4] + entry[5]) / 2 for entry in entries]
    for line in lines:
        if line.links or not line.text:
            continue
        nearby = entries[bisect_left(middles, line.top - 1):bisect_right(middles, line.bottom + 1)]
        placed = [(url, *_place_in(line, text, x0)) for text, url, x0, x1, _, _ in nearby
                  if line.x0 - 1 <= x0 and x1 <= line.x1 + 1]
        found = [(text, url, start) for url, start, text in placed if start >= 0]
        if found:
            line.links = _without_overlaps(found)


def _in_cells(links: list[tuple[str, str, float, float, float, float]], cells: tuple[tuple[int, float, float, float, float], ...],
              from_the_right: bool) -> list[tuple[str, str, float, float, float, float]] | None:
    """The links in the order a ruled table writes them, from the cell each lies in (`cells`: row written in, x0, top, x1,
    bottom): by row, in a row by cell from the left (or the right), in a cell by line as `_in_cell_order` orders them —
    links of one line whose middles differ a little (two fonts on one baseline) were swapped when ordered by height
    (an independent review). None when a link lies in no cell or in more than one."""
    by_cell: dict[tuple[float, float], list[tuple[str, str, float, float, float, float]]] = {}
    for entry in links:
        x, y = (entry[2] + entry[3]) / 2, (entry[4] + entry[5]) / 2
        holding = [cell for cell in cells if cell[1] <= x <= cell[3] and cell[2] <= y <= cell[4]]
        if len(holding) != 1:
            return None
        row, x0, _, x1, _ = holding[0]
        by_cell.setdefault((row, -x1 if from_the_right else x0), []).append(entry)
    ordered = []
    for key in sorted(by_cell):
        ordered += _in_cell_order(by_cell[key], from_the_right, check=False)
    return ordered


def _in_cell_order(links: list[tuple[str, str, float, float, float, float]],
                   from_the_right: bool, *, check: bool = True) -> list[tuple[str, str, float, float, float, float]] | None:
    """The links in the order a table writes its cells: rows from the top, a row being links whose lines overlap by half
    their height, and in a row from the left (or the right). None when that order is not certain: of two links to
    different addresses, one higher on the page and further right (left, from the right) may stand in the same row of the
    table as the other — a cell of two lines puts its second line lower than the first line of the next cell — and the
    table writes the left one first (an independent review). With `check` off (the links of one cell) the order is given
    as found."""
    rows: list[list[tuple[str, str, float, float, float, float]]] = []
    for entry in sorted(links, key=lambda entry: (entry[4] + entry[5]) / 2):
        middle = (entry[4] + entry[5]) / 2
        if rows and middle - (rows[-1][0][4] + rows[-1][0][5]) / 2 <= (rows[-1][0][5] - rows[-1][0][4]) / 2:
            rows[-1].append(entry)
        else:
            rows.append([entry])
    rows = [sorted(row, key=lambda entry: entry[2], reverse=from_the_right) for row in rows]
    if check and len({entry[1] for entry in links}) > 1:
        if len(links) > _ORDERED_MAX:
            return None
        sign = -1 if from_the_right else 1
        for index, row in enumerate(rows):
            for entry in row:
                for later in (entry for below in rows[index + 1:] for entry in below):
                    if later[1] != entry[1] and sign * (later[2] - entry[2]) < 0:
                        return None
    return [entry for row in rows for entry in row]


# A link's text inside a table: where it stands, not inside a word, a link already written, an address written out or the markup of an HTML table
def _occurrences(text: str, linked: str, *, inside_marks: bool = False) -> list[tuple[int, int]]:
    """Where the text of a link (`linked`) stands in the text of a table. When it stands nowhere as it is, it is looked for
    without its spaces, and there an East Asian character beside it is no part of its word: these scripts write their words
    without a space between (Pinned by: test_pdf_wide_spacing.py::TestLinksOfALine). With `inside_marks` the text is one struck
    through (`_pdf_strikes`), which may begin or end inside a word at a sign."""
    written = [match.span() for match in
               re.finditer(r"\[[^\]\n]*\]\([^)\n]*\)|<[^<>\n]*>|&#?\w+;|(?i:https?://|www\.)[^\s|<]+", text)]
    starts = [start for start, _ in written]

    def is_free(start: int) -> bool:
        before = bisect_right(starts, start) - 1
        return before < 0 or start >= written[before][1]

    before, after = r"(?<![\w\[])", r"(?![\w\]])"
    if inside_marks:  # beside a sign ('%', '[') a letter is another word, and brackets are those of the text
        before, after = r"(?<!\w)" if re.match(r"\w", linked) else "", r"(?!\w)" if re.search(r"\w\Z", linked) else ""
    found = [match.span() for match in re.finditer(before + re.escape(linked) + after, text) if is_free(match.start())]
    if found:
        return found
    return [(start, end) for start, end in _spans_without_spaces(text, linked, always=inside_marks) if is_free(start)
            and not _is_one_word(text[start - 1:start], text[start]) and not _is_one_word(text[end - 1], text[end:end + 1])]


def _is_one_word(left: str, right: str) -> bool:
    """Whether two neighbouring characters are parts of one word, or the bracket of a link already written stands there."""
    if left == "[" or right == "]":
        return True
    return bool(re.match(r"\w\w", left + right)) and not (_WIDE.match(left) and _WIDE.match(right))


def link_table_text(text: str, box: tuple[float, float, float, float],
                    entries: list[tuple[str, str, float, float, float, float]], *, from_the_right: bool = False,
                    cells: tuple[tuple[int, float, float, float, float], ...] = ()) -> str:
    """The written text of a table (`box`: x0, top, x1, bottom) with the links of the page that lie in it written in its
    cells. Tables are made from characters, lines and pieces in many ways, so the links are placed in the text written:
    each link's text is looked for in it, and the links of one text are placed only when the table holds that text as many
    times as there are links with it, in the order the table writes its cells — rows from the top (links whose lines
    overlap by half their height are one row, though their tops differ a little), and in a row from the left, or from the
    right in a table written from the right. A text the table holds more often or less often, or whose links to
    different addresses have no certain order, is left as text. In a ruled table whose rows are known (`cells`, from
    `_pdf_paragraphs._link_cells`) the order is that of the cells the links lie in (`_in_cells`), certain; elsewhere it
    is guessed from the links' places and left out when not certain (`_in_cell_order`). Links whose text holds the characters of
    the inline marks are left out, and table text past `_TABLE_WORK` characters searched keeps the rest as text
    (Pinned by: test_pdf_links.py::TestLinksInTables)."""
    places = _places_in_table(text, box, entries, from_the_right, cells)
    if not places:
        return text
    pieces, position = [], 0
    in_html = text.startswith("<table")  # its text is not Markdown: an escape would be shown
    # of two links starting at one place the longer, as on a line (`_without_overlaps` keeps the first found)
    for start, linked, url in sorted(places, key=lambda place: (place[0], -len(place[1]))):
        if start < position:
            continue
        before = text[position:start]
        written = resolve_inline(f"{LINK_OPEN}{linked}{link_close(url)}", emphasis=False)
        if written != linked and written.startswith("[") and not in_html:
            before = before_mark(before, "[")
        pieces += [before, written]
        position = start + len(linked)
    pieces.append(text[position:])
    return "".join(pieces)


def _places_in_table(text: str, box: tuple[float, float, float, float],
                     entries: list[tuple[str, str, float, float, float, float]], from_the_right: bool,
                     cells: tuple[tuple[int, float, float, float, float], ...], *,
                     inside_marks: bool = False) -> list[tuple[int, str, str]]:
    """Where the entries that lie in a table stand in its written text, as (start, text, address): `link_table_text`."""
    x0, top, x1, bottom = box
    inside = [entry for entry in entries
              if x0 - 1 <= entry[2] and entry[3] <= x1 + 1 and top - 1 <= (entry[4] + entry[5]) / 2 <= bottom + 1]
    by_text: dict[str, list[tuple[str, str, float, float, float, float]]] = {}
    for entry in dict.fromkeys(inside):  # a link recorded twice is one link
        by_text.setdefault(entry[0], []).append(entry)
    places: list[tuple[int, str, str]] = []
    work = 0
    for linked, links in by_text.items():
        work += len(text)
        if work > _TABLE_WORK:
            break
        by_cells = None
        if cells and len(links) <= _ORDERED_MAX:
            work += len(links) * len(cells)
            by_cells = _in_cells(links, cells, from_the_right) if work <= _TABLE_WORK else None
        ordered = by_cells or _in_cell_order(links, from_the_right)
        if ordered is None or _MARK_CHARACTERS.search(linked):
            continue
        found = _occurrences(text, linked, inside_marks=inside_marks)
        if len(found) == len(ordered):
            places += [(start, text[start:end], entry[1]) for (start, end), entry in zip(found, ordered, strict=True)]
    return places


def _place_in(line: _Line, text: str, x0: float) -> tuple[int, str]:
    """Where `text` stands in the line's text, and as what: of its occurrences the one nearest to the share of the line's
    width left of the link (`x0`). -1 when the line does not hold it. A space of `text` that was taken out of the line as
    character spacing is not asked for (`_spans_without_spaces`; Pinned by: test_pdf_wide_spacing.py::TestLinksOfALine,
    test_pdf_character_spacing.py::TestAWordSetApart::test_a_link_over_the_word_stays)."""
    found = [match.span() for match in re.finditer(re.escape(text), line.text)] or _spans_without_spaces(line.text, text, always=True)
    if not found:
        return -1, text
    width = line.x1 - line.x0
    expected = (x0 - line.x0) / width * len(line.text) if width > 0 else 0.0
    start, end = min(found, key=lambda span: abs(span[0] - expected))
    return start, line.text[start:end]


def _spans_without_spaces(text: str, linked: str, *, always: bool = False) -> list[tuple[int, int]]:
    """Where `linked`, read from the characters of a link, stands in `text` when the spaces of both are left out: beside an
    East Asian character a space may have been taken out of the text (`_without_spacing_gaps`). None for a text without such
    a character, unless `always`. A pattern with a space that may be missing at every letter took quadratic time on a repeated letter."""
    letters = linked.replace(" ", "")
    if not letters or not (always or _WIDE.search(letters)):
        return []
    places = [place for place, letter in enumerate(text) if letter != " "]
    squeezed = text.replace(" ", "")
    spans, start = [], squeezed.find(letters)
    while start >= 0:
        spans.append((places[start], places[start + len(letters) - 1] + 1))
        start = squeezed.find(letters, start + len(letters))
    return spans


# Text that is an address: a scheme, 'www.', or a word with a dot or a slash and no space ('appen.com', '2013/258.')
_ADDRESS_START = re.compile(r"(?i)(?:https?:|www\.|mailto:)")
_ADDRESS_LIKE = re.compile(r"\S*[./]\S*")


def _shows_its_address(text: str, url: str) -> bool:
    """Whether the text of a link is its address, or part of it, set on the page: it starts as an address does ('http',
    'www.'), or it is one word holding a dot or a slash whose letters and digits all stand in the address ('appen.com',
    the first line of an address a line break cut, '2013/258.' with the full stop of its sentence). Written as a link the
    address would stand twice. A word of the text ('report' for '…/annual-report.pdf', 'GitHub') is a link."""
    if _ADDRESS_START.match(text):
        return True
    return bool(_ADDRESS_LIKE.fullmatch(text)) and _within_address(text, url)


# What stands between two lines of a paragraph, in characters: a line break or two, and a mark
_BETWEEN_LINES = 8
# The hyphens a line may end in (`_pdf_paragraphs._HYPHENS`)
_LINE_HYPHENS = ("-", "\u2010")
# One line break and the spaces around it: what stands between two lines of one paragraph (a blank line ends one)
_WRAP = re.compile(r"[ \t]*\n[ \t]*")
# What an item of a list begins with: a bullet, a number ('2.', '1.2', '(2)', '[2]'), a letter or a small Roman
# number in brackets ('b)', '(iv)'), a Korean letter ('\uac00.'), a number in a circle. Not a letter and a full stop: lines of a
# list of references begin with initials ('J. Smith'); not a dash, which a sentence goes on after
_ITEM_START = re.compile(
    r"(?:[-*+\u00b7\u2022\u203b\u25a0-\u25ff\u2713\u2714\u27a2]|\d{1,3}(?:\.\d{1,3})*[.)]|\d{1,3}(?:\.\d{1,3})+"
    r"|\((?:\d{1,3}|[A-Za-z]|[ivxIVX]{1,4}|[\uac00-\ud7a3])\)|(?:[A-Za-z]|[ivxIVX]{1,4}|[\uac00-\ud7a3])\)|[\uac00-\ud7a3]\.|\[\d{1,3}\])\s"
    r"|[\u2460-\u24ff\u2776-\u2793]")


def _mark_links(text: str, lines: list[_Line]) -> str:
    """`text` (a paragraph written from `lines`) with the text of each link of the lines between the marks of a link
    (`LINK_OPEN` … `link_close`). Each line's text is found after the one before it and its links at their places in it;
    a link whose line or text is not found there is left out. The document's own characters that make the marks are taken
    out first, so its text cannot open a link.

    A link that runs over the end of a line is one link: where the text up to a line break and the text after it have one
    address, a space is written for the break, and `resolve_inline` makes one link of the two. The page broke the line,
    not the writer; closed and opened again at each line, an entry of a list of references was cut by its address once a
    line. A break found to end a paragraph is a blank line here and stays (`_pdf_paragraphs._ends_its_paragraph`), and so
    does one before what begins as an item of a list (`_ITEM_START`). Known accepted gap: lines the writer broke that
    fill the width as wrapped ones do (verse, an address of mail, a menu) become one line inside their link (Pinned by:
    test_pdf_links.py::TestLinksOverLines).

    The pieces of an address written out over the lines are no links: the address stands there (`addresses_over_lines`)."""
    text = _MARK_CHARACTERS.sub("", text)
    if not any(line.links for line in lines):
        return text
    pieces, position = [], 0
    passed = 0  # where the text of the line before ends
    address = None  # of the link written last
    _, whole = addresses_over_lines(lines)
    for number, line in enumerate(lines):
        own = _MARK_CHARACTERS.sub("", line.text)
        if not line.links:
            # Passed over where it stands next: a word of it may be the whole of a later line, whose link it took
            at = text.find(own, passed, passed + len(own) + _BETWEEN_LINES)
            if at >= 0 and not re.search(r"\w", text[passed:at]):
                passed = at + len(own)
            continue
        at = text.find(own, passed)
        # The hyphen a line ended in went with the line break when it divided a word (`_pdf_paragraphs._hyphenated_word`)
        divided = at < 0 and own[-1:] in _LINE_HYPHENS
        if divided:
            at = text.find(own[:-1], passed)
        if at < 0:
            continue
        passed = at + len(own) - divided
        cursor = at
        for linked, url, start in line.links:
            if (number, start) in whole:
                continue  # a piece of an address that is written out whole
            linked = _MARK_CHARACTERS.sub("", linked)
            where = at + start - len(_MARK_CHARACTERS.findall(line.text[:start]))
            if divided and where + len(linked) == at + len(own):
                linked = linked[:-1]  # the link ran to the end of the line, hyphen and all
            if where < cursor or not linked or text[where:where + len(linked)] != linked:
                continue
            between = text[position:where] if position <= where else ""
            if url == address and _WRAP.fullmatch(between) and not _ITEM_START.match(text, where):
                between = " "
            pieces.append(between)
            pieces.append(f"{LINK_OPEN}{linked}{link_close(url)}")
            position = cursor = where + len(linked)
            address = url
    pieces.append(text[position:])
    return "".join(pieces)
