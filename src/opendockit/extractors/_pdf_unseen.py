"""Text of a PDF page that nobody sees on it: white on white, wholly transparent, or drawn in the mode that puts no ink down."""

from collections.abc import Callable
from itertools import islice

from pdfminer.pdftypes import resolve1
import pypdfium2 as pdfium

from opendockit._compat import sum
from opendockit.extractors._pdf_artifacts import _view_box
from opendockit.extractors._pdf_model import _PDFIUM_LOCK, _BoxIndex, _fill_colour
from opendockit.extractors._pdf_pdfminer import _UNDRAWN


# The page as pdfium draws it (an RGB picture) and how many pixels a point is, or None when it is not to be drawn
_Drawn = Callable[[], tuple[object, float] | None]

_LIGHT = 0.9  # every part of the colour of a text that may not be seen on white paper
_SCALE = 2.0  # pixels for a point, fewer on a large page
_MAX_PIXELS = 8_000_000
_MAX_LOOKED_AT = 40_000_000  # pixels of the places looked at on one page
# Colour spaces whose numbers say how light a colour is: 1 is all the ink of a /Separation
_SPACES = frozenset({"DeviceGray", "DeviceRGB", "DeviceCMYK", "CalGray", "CalRGB", "ICCBased", "G", "RGB", "CMYK"})
_GROUND = 217  # of 255: every part of the ground a pale text cannot be seen on
_FLAT = 16  # of 255: parts of a place whose colours are no further apart look the same
_BAND = (0.15, 0.75)  # of the size, up from the foot of a character's box: where its letters are, clear of the rules of a table
_WITNESSES = 60  # ordinary characters asked whether they stand where the picture shows something
_AGREE = 0.8  # of them do
_MAX_INK = 100  # times the area of the page: all its letters together (20,000 letters of 1,100pt took pdfium 12 seconds)
_MAX_PAIRS = 50_000_000  # of a text asked about and a shape on the page
_MAX_RESOURCES = 500  # of a page looked through for a shading (`_is_dear_to_draw`)
_FAR = 1e6  # pt: a character with an edge past it (or at no number) is not judged


def _drawn_page(open_page: Callable[[], tuple[pdfium.PdfDocument, int] | None]) -> _Drawn:
    """A function that draws the page once. `open_page` gives the document and pdfium's number of the page, None when pdfium must
    not open it."""
    drawn: list[tuple[object, float] | None] = []

    def draw() -> tuple[object, float] | None:
        if not drawn:
            drawn.append(_draw(open_page()))
        return drawn[0]

    return draw


def _draw(place: tuple[pdfium.PdfDocument, int] | None) -> tuple[object, float] | None:
    if place is None:
        return None
    document, index = place
    with _PDFIUM_LOCK:
        try:
            page = document[index]
        except pdfium.PdfiumError:
            return None
        try:
            width, height = page.get_size()
            scale = min(_SCALE, (_MAX_PIXELS / max(width * height, 1.0)) ** 0.5)
            if scale < 1:
                return None
            bitmap = page.render(scale=scale)
            try:
                return bitmap.to_pil().convert("RGB"), scale
            finally:
                bitmap.close()
        except pdfium.PdfiumError:
            return None
        finally:
            page.close()


def _unseen_chars(page: object, draw: _Drawn | None) -> set[int]:
    """ids of the characters of the page that cannot be seen on it.

    What nobody sees came out as text of the document: 53,000 characters of an advertisement under a page of three lines, the
    errors a spreadsheet hides in white ('#NUM!'), orders to the model that reads the text. Every other format leaves hidden
    text out.

    A colour alone does not tell: white text is what a dark header is written in. So the page is drawn, and a text goes only when
    the picture has one flat colour in the place of each of its letters. Drawing is dear, so it is done only for a page with text
    that is nearly white, transparent, or in the mode without ink (`_UNDRAWN`), with no picture and no darker shape under it: such
    a text is kept without asking, as is the text layer of a scan. A pale text goes only from a pale ground: from a dark one it
    would stand out, so pdfium could not draw it (a font that is neither in the file nor on the machine), and the text that is
    read may not depend on the machine. Nothing goes on a page whose ordinary text does not stand where the picture shows it.
    Known accepted gaps: text covered by a shape or a picture, text in the colour of a dark ground, and tiny text are kept.
    Pinned by: test_pdf_unseen_text.py."""
    if draw is None:
        return set()
    shift = float(page.mediabox[0])  # pdfplumber moves x by it
    undrawn = {_place(x0 + shift, y0) for x0, y0 in getattr(page.layout, _UNDRAWN, ()) if abs(x0) < _FAR and abs(y0) < _FAR}
    doubtful = [char for char in page.chars if char["text"].strip() and _may_be_unseen(char, undrawn)]
    boxes = [(image["x0"], image["top"], image["x1"], image["bottom"]) for image in page.images] if doubtful else []
    if doubtful:
        boxes += [(shape["x0"], shape["top"], shape["x1"], shape["bottom"])
                  for shape in (*page.rects, *page.curves) if shape.get("fill") and not _is_light(shape)]
    if not doubtful or len(boxes) * len(doubtful) > _MAX_PAIRS:
        return set()
    grounds = _BoxIndex(boxes)
    doubtful = [char for char in doubtful if not grounds.holds(char)]
    drawn = draw() if doubtful and not _is_dear_to_draw(page) else None
    if drawn is None:
        return set()
    picture, scale = drawn
    view = _view_box(page)
    if (abs(picture.width - (view[2] - view[0]) * scale) > scale * 2
            or abs(picture.height - (view[3] - view[1]) * scale) > scale * 2):
        return set()

    places: dict[tuple[int, int, int, int], tuple[int, int] | None] = {}
    left = _MAX_LOOKED_AT

    def ground(char: dict) -> tuple[int, int] | None:
        """The darkest part of the colour where the character is, and how far apart the colours are; None: not looked at."""
        nonlocal left
        box = _box_in_picture(picture, scale, view, char)
        if box not in places:
            area = max(box[2] - box[0], 0) * max(box[3] - box[1], 0)
            left -= area
            extrema = picture.crop(box).getextrema() if area and left >= 0 else ((255, 255),)  # past the edge nothing is seen
            places[box] = (min(low for low, _ in extrema), max(high - low for low, high in extrema)) if left >= 0 else None
        return places[box]

    def flat(char: dict) -> bool:
        found = ground(char)
        return found is not None and found[1] < _FLAT

    def hidden(char: dict) -> bool:
        return flat(char) and (ground(char)[0] >= _GROUND or _is_undrawn(char, undrawn))

    asked = {id(char) for char in doubtful}
    witnesses = [flat(char) for char in islice(
        (char for char in page.chars if char["text"].isalnum() and id(char) not in asked and not _may_be_unseen(char, undrawn)
         and view[0] <= char["x0"] and char["x1"] <= view[2] and view[1] <= char["top"] and char["bottom"] <= view[3]), _WITNESSES)]
    if witnesses.count(False) < _AGREE * len(witnesses) or not witnesses and getattr(page, "rotation", 0) % 360:
        return set()
    if not witnesses:
        # the page has no other text: without ink it is the text layer of a scan whose picture is not there, all there is of it
        doubtful = [char for char in doubtful if _is_light(char)]
    unseen: set[int] = set()
    for run in _runs(doubtful):
        if all(map(hidden, run)):
            unseen.update(map(id, run))
    return unseen


def _may_be_unseen(char: dict, undrawn: set[tuple[int, int]]) -> bool:
    if not all(abs(char[edge]) < _FAR for edge in ("x0", "x1", "top", "bottom")):
        return False
    return _is_light(char) and char.get("ncs") in _SPACES or _is_undrawn(char, undrawn)


def _place(x: float, y: float) -> tuple[int, int]:
    return round(x * 10), round(y * 10)


def _is_undrawn(char: dict, undrawn: set[tuple[int, int]]) -> bool:
    """Whether the character was drawn in a mode without ink: told by its place, which rounding may move by one."""
    if not undrawn:
        return False
    x, y = _place(char["x0"], char["y0"])
    return any((x + dx, y + dy) in undrawn for dx in (0, -1, 1) for dy in (0, -1, 1))


def _is_dear_to_draw(page: object) -> bool:
    """Whether the letters of the page are many times as large as it, or it may paint with a shading computed for each pixel
    (/ShadingType 1): twenty of them in 5 KB took pdfium three minutes. Asked of the resources of the page and of its forms and
    patterns."""
    if sum((char["x1"] - char["x0"]) * (char["bottom"] - char["top"]) for char in page.chars) > _MAX_INK * page.width * page.height:
        return True
    waiting, seen = [page.page_obj.resources], 0
    while waiting:
        resources = resolve1(waiting.pop())
        if not isinstance(resources, dict):
            continue
        for name in ("Shading", "Pattern", "XObject"):
            entries = resolve1(resources.get(name))
            for entry in entries.values() if isinstance(entries, dict) else ():
                seen += 1
                if seen > _MAX_RESOURCES:
                    return True
                entry = resolve1(entry)
                entry = getattr(entry, "attrs", entry)
                if not isinstance(entry, dict):
                    continue
                shading = resolve1(entry.get("Shading")) if name == "Pattern" else entry
                shading = getattr(shading, "attrs", shading)
                if isinstance(shading, dict) and resolve1(shading.get("ShadingType")) == 1:
                    return True
                if "Resources" in entry:
                    waiting.append(entry["Resources"])
    return False


def _is_light(obj: dict) -> bool:
    colour = _fill_colour(obj.get("non_stroking_color"))
    return colour is not None and min(colour) >= _LIGHT


def _runs(chars: list[dict]) -> list[list[dict]]:
    """The characters in the pieces they were drawn in: each follows the one before on its line, within the size of a letter."""
    runs: list[list[dict]] = []
    for char in chars:
        last = runs[-1][-1] if runs else None
        if last is not None and abs(last["bottom"] - char["bottom"]) <= 1 and -1 <= char["x0"] - last["x1"] <= char["size"]:
            runs[-1].append(char)
        else:
            runs.append([char])
    return runs


def _box_in_picture(picture: object, scale: float, view: tuple[float, float, float, float], char: dict) -> tuple[int, int, int, int]:
    """Where in the picture the letter of the character is, as far as it is on the page."""
    size = char["bottom"] - char["top"]
    top, bottom = char["bottom"] - _BAND[1] * size, char["bottom"] - _BAND[0] * size
    return (max(int((char["x0"] - view[0]) * scale), 0), max(int((top - view[1]) * scale), 0),
            min(int((char["x1"] - view[0]) * scale) + 1, picture.width), min(int((bottom - view[1]) * scale) + 1, picture.height))
