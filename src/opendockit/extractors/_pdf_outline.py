"""The outline (bookmarks) of a PDF: the author's own list of headings. A line whose text is the title of an entry that
points at its page is a heading at the entry's depth (`_outline_titles`, `_mark_outline_headings`), as the tag tree is
trusted for tables only where the page agrees with it. Where the title of the document stands over the outline the depth is
counted from under it, and the headings the outline leaves out take their levels from those it names
(`_pdf_paragraphs._levels_beside_the_outline`).

The outline and the named destinations are walked by hand, each object once and a bounded number in all: pdfminer's
`get_outlines` and `lookup_name` follow `/Next`, `/First` and `/Kids` without remembering where they have been, and an
outline that points back at itself never ends.
"""

import bisect
import math
import re
import unicodedata

from pdfminer.pdftypes import PDFObjRef, resolve1
from pdfminer.psparser import PSLiteral
from pdfminer.utils import decode_text

from opendockit.extractors._pdf_formula_text import _as_shown, _goes_on_small
from opendockit.extractors._pdf_model import _Line


# Outline entries and named destinations read at most, and the depth of an entry kept as a heading level at most
_ENTRIES_MAX = 2000
_NAMES_MAX = 20000
_NODES_MAX = 5000
_KIDS_LOOKED_AT = 50000
_DEPTH_MAX = 6
# A title is matched over this many consecutive lines at most (a title wrapped in its column)
_TITLE_LINES_MAX = 3
# Titles shorter than this (letters and digits) say too little to find a line by ('1', 'A')
_TITLE_MIN = 3
# The number of a section before its title on the page, which the outline's title leaves out: '2.6.', '4', 'III.3.3',
# 'B.1', 'A.', 'C)', '1)', '(2)', the Roman numeral signs, '가.'. A letter or a Roman number alone needs its dot or
# bracket ('A Study of', 'I Love'), and the title after it starts with a letter or a digit ('45 %' is no number).
_SECTION_NUMBER = re.compile(r"\s*(?:\d{1,3}(?:\.\d{1,3})*\.?|\(?\d{1,3}\)|[IVXLC]{1,6}(?:\.\d{1,3})+\.?|[IVXLC]{1,6}\."
                             r"|[A-Z](?:\.\d{1,3})+\.?|[A-Z][.)]|[\u2160-\u216b]\.?|[가나다라마바사아자차카타파하][.)])"
                             r"\s+(?=\w)")


def _squeezed(text: str) -> str:
    return "".join(char for char in unicodedata.normalize("NFKC", _as_shown(text)) if char.isalnum()).casefold()


def _outline_titles(document: object, pages: list[object]) -> dict[int, list[tuple[int, str, float | None, int]]]:
    """Page index → [(depth from 1, squeezed title, top of the destination in the page's coordinates or None, entry
    number)] of the outline entries that point at a page of the document (`pages`, pdfplumber pages). Empty when the
    document has no outline or it cannot be read."""
    page_ids = [page.page_obj.pageid for page in pages]
    try:
        root = resolve1(document.catalog.get("Outlines"))
    except Exception:  # noqa: BLE001 — a document whose catalog cannot be read has no outline to use
        return {}
    if not isinstance(root, dict):
        return {}
    index = {page_id: number for number, page_id in enumerate(page_ids)}
    names: dict[str, object] | None = None
    found: dict[int, list[tuple[int, str, float | None, int]]] = {}
    seen: set[int] = set()
    stack: list[tuple[object, int]] = [(root.get("First"), 1)]
    entries = 0
    while stack and entries < _ENTRIES_MAX:
        reference, depth = stack.pop()
        while reference is not None and entries < _ENTRIES_MAX:
            if isinstance(reference, PDFObjRef):
                if reference.objid in seen:
                    break
                seen.add(reference.objid)
            try:
                entry = resolve1(reference)
            except Exception:  # noqa: BLE001 — an entry that cannot be read ends its level
                break
            if not isinstance(entry, dict):
                break
            entries += 1
            try:
                title = _squeezed(decode_text(resolve1(entry.get("Title")))) if isinstance(resolve1(entry.get("Title")), bytes) else ""
                destination = _destination(entry)
                if isinstance(destination, (bytes, str, PSLiteral)):
                    if names is None:
                        names = _named_destinations(document)
                    key = destination.name if isinstance(destination, PSLiteral) else destination
                    key = key.decode("latin-1") if isinstance(key, bytes) else key
                    destination = resolve1(names.get(key))
                    if isinstance(destination, dict):
                        destination = resolve1(destination.get("D"))
                page = _page_of(destination, index)
                top = _destination_top(destination, pages[page]) if page is not None else None
            except Exception:  # noqa: BLE001 — an entry whose title or target cannot be read is left out
                title, page, top = "", None, None
            if page is not None and len(title) >= _TITLE_MIN:
                found.setdefault(page, []).append((min(depth, _DEPTH_MAX), title, top, entries))
            if entry.get("First") is not None and depth < 64:
                stack.append((entry.get("First"), depth + 1))
            reference = entry.get("Next")
    return found


def _destination(entry: dict) -> object:
    destination = resolve1(entry.get("Dest"))
    if destination is None:
        action = resolve1(entry.get("A"))
        if isinstance(action, dict) and getattr(resolve1(action.get("S")), "name", None) == "GoTo":
            destination = resolve1(action.get("D"))
    return destination


def _page_of(destination: object, index: dict[int, int]) -> int | None:
    """The page index an explicit destination `[page /XYZ …]` points at, or None."""
    if isinstance(destination, list) and destination and isinstance(destination[0], PDFObjRef):
        return index.get(destination[0].objid)
    return None


def _destination_top(destination: list, page: object) -> float | None:
    """The top a `/XYZ` or `/FitH` destination points at, in the coordinates of the page's characters; None for another
    kind, a rotated page or a top that is not a number."""
    kind = getattr(resolve1(destination[1]), "name", None) if len(destination) > 1 else None
    at = 3 if kind == "XYZ" else 2 if kind in ("FitH", "FitBH") else None
    if at is None or len(destination) <= at or page.page_obj.rotate % 360:
        return None
    value = resolve1(destination[at])
    box = page.page_obj.mediabox
    if not isinstance(value, (int, float)) or not (isinstance(box, (list, tuple)) and len(box) == 4):
        return None
    top = float(box[3]) - float(value) + float(page.mediabox[1])
    return top if math.isfinite(top) else None


def _named_destinations(document: object) -> dict[str, object]:
    """Name → destination of the document's `/Dests` dictionary (PDF 1.1) and `/Names /Dests` tree, each node once and
    `_NAMES_MAX` names, `_NODES_MAX` nodes and `_KIDS_LOOKED_AT` kids at most: a tree whose nodes share one long array
    of kids pointing back at them grew with every node (an independent review)."""
    found: dict[str, object] = {}
    try:
        catalog = document.catalog
        old = resolve1(catalog.get("Dests"))
        if isinstance(old, dict):
            for key in list(old)[:_NAMES_MAX]:
                found[str(key)] = old[key]
        names = resolve1(catalog.get("Names"))
        tree = resolve1(names.get("Dests")) if isinstance(names, dict) else None
    except Exception:  # noqa: BLE001 — what was read is kept
        return found
    seen: set[int] = set()
    queued: set[int] = set()
    stack = [tree]
    visited = looked_at = 0
    while stack and len(found) < _NAMES_MAX and visited < _NODES_MAX and looked_at < _KIDS_LOOKED_AT:
        node = stack.pop()
        visited += 1
        if isinstance(node, PDFObjRef):
            if node.objid in seen:
                continue
            seen.add(node.objid)
        try:
            node = resolve1(node)
            if not isinstance(node, dict):
                continue
            pairs = resolve1(node.get("Names"))
            if isinstance(pairs, list):
                for key, value in zip(pairs[0::2], pairs[1::2], strict=False):
                    key = resolve1(key)
                    if isinstance(key, bytes):
                        found[key.decode("latin-1")] = value
            kids = node.get("Kids")
            if isinstance(kids, PDFObjRef):
                if kids.objid in seen:
                    continue  # an array of kids already looked at: resolved again for every node that shares it
                seen.add(kids.objid)
            kids = resolve1(kids)
            if isinstance(kids, list):
                for kid in kids[:max(0, _KIDS_LOOKED_AT - looked_at)]:
                    looked_at += 1
                    if isinstance(kid, PDFObjRef):
                        if kid.objid in seen or kid.objid in queued:
                            continue
                        queued.add(kid.objid)
                    stack.append(kid)
        except Exception:  # noqa: BLE001 — a node that cannot be read is left out
            continue
    return found


def _mark_outline_headings(lines: list[_Line], titles: list[tuple[int, str, float | None, int]]) -> None:
    """Set the outline depth and entry on the lines whose text, alone or with the next one or two lines, is the title of
    an outline entry of their page (Pinned by: test_pdf_outline.py). A line that starts with the number of its section
    ('2.6. Statistical Analysis') holds the title the outline gives without it ('Statistical Analysis'): of 4,160 titles of
    real outlines, 52 stood on their own line after their number and were written as body text. Such a place is taken
    only when the title stands nowhere on the page without a number, so a numbered list that names the sections ('1.
    Background') never takes a title from the heading that has it (Pinned by: test_pdf_outline.py::TestNumberedTitles).

    Of the places a title stands on the page, the one taken is the one nearest the top the entry points at, and without
    one the largest, then the boldest: a running head over the page holds the title of its section in small print, and a
    lead-in names the parts that follow. A place that starts in small letters goes on with a sentence ('left for the /
    discussion.') and is none. Each line is looked up once for each of the three lengths, with the titles in a table:
    along the lines that follow it down the page, and along the lines read after it, which hold a title set beside the
    text whose lines the other column comes between down the page (Pinned by: test_pdf_outline.py::TestTitlesInAColumn)."""
    if not titles or not lines:
        return
    ordered = sorted(lines, key=lambda line: (line.top, line.x0))
    texts = [_squeezed(line.text) for line in ordered]
    wanted = {title for _, title, _, _ in titles}
    prefixes = sorted(wanted)
    place_of: dict[int, int] = {}  # where each line is down the page and in the order read, made at the first title found
    read_at: dict[int, int] = {}
    places: dict[str, list[tuple[int, ...]]] = {}
    numbered: dict[str, list[tuple[int, ...]]] = {}
    for start in range(len(ordered)):
        if not texts[start] or _goes_on_small(ordered[start].text):
            continue
        number = _SECTION_NUMBER.match(ordered[start].text)
        following = tuple(range(start, min(start + _TITLE_LINES_MAX, len(ordered))))
        read = []
        if _starts_a_title(texts[start], prefixes) or (
                number is not None and _starts_a_title(_squeezed(ordered[start].text[number.end():]), prefixes)):
            if not read_at:
                place_of.update((id(line), index) for index, line in enumerate(ordered))
                read_at.update((id(line), index) for index, line in enumerate(lines))
            at = read_at[id(ordered[start])]
            read = [place_of[id(line)] for line in lines[at:at + _TITLE_LINES_MAX]]
        for run in dict.fromkeys((following, tuple(read))):
            if not run:
                continue
            joined, unnumbered = "", None
            for count, index in enumerate(run, 1):
                if not texts[index]:
                    break
                joined += texts[index]
                if number is not None:
                    unnumbered = _squeezed(ordered[start].text[number.end():]) if count == 1 else unnumbered + texts[index]
                if joined in wanted:
                    places.setdefault(joined, []).append(run[:count])
                if unnumbered and unnumbered in wanted:
                    numbered.setdefault(unnumbered, []).append(run[:count])
    for depth, title, top, entry in titles:
        free = [place for place in dict.fromkeys(places.get(title, ()))
                if not any(ordered[index].outline_level for index in place)]
        free = free or [place for place in dict.fromkeys(numbered.get(title, ()))
                        if not any(ordered[index].outline_level for index in place)]
        if not free:
            continue
        def rank(place: tuple[int, ...], top: float | None = top) -> tuple:
            first = ordered[place[0]]
            if top is not None:
                return (abs(first.top - top), 0, 0, place)
            return (0, -max(ordered[index].size for index in place), not first.bold, place)
        for index in min(free, key=rank):
            ordered[index].outline_level, ordered[index].outline_entry = depth, entry


def _starts_a_title(text: str, prefixes: list[str]) -> bool:
    """Whether some title of `prefixes` (sorted) starts with `text`: only then are the lines read after it looked at."""
    at = bisect.bisect_left(prefixes, text)
    return bool(text) and at < len(prefixes) and prefixes[at].startswith(text)
