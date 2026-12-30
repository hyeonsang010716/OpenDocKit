"""Text of a PDF page that nobody sees on it: white on white, wholly transparent, or drawn in the mode that puts no ink down."""

from collections.abc import Callable
from itertools import islice

import pypdfium2 as pdfium

from opendockit.extractors._pdf_artifacts import _is_sideways, _is_tilted, _view_box
from opendockit.extractors._pdf_model import _PDFIUM_LOCK, _BoxIndex, _fill_colour
from opendockit.extractors._pdf_pdfminer import _UNDRAWN


# The page as pdfium draws it (an RGB picture) and how many pixels a point is, or None when it is not to be drawn
_Drawn = Callable[[], tuple[object, float] | None]

_LIGHT = 0.9  # every part of the colour of a text that may not be seen on white paper
_SCALE = 2.0  # pixels for a point
_MAX_PIXELS = 8_000_000
_FLAT = 16  # of 255: parts of a place whose colours are no further apart look the same
_BAND = (0.15, 0.75)  # of the size, up from the foot of a character's box: where its letters are, clear of the rules of a table
_WITNESSES = 60  # ordinary characters asked whether they stand where the picture shows something
_AGREE = 0.8  # of them do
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
            if not 0 < width * height * _SCALE * _SCALE <= _MAX_PIXELS:
                return None
            bitmap = page.render(scale=_SCALE)
            try:
                return bitmap.to_pil().convert("RGB"), _SCALE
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
    a text is kept without asking, as is the text layer of a scan. Nothing goes on a page whose ordinary text does not stand where
    the picture shows it, nor on one with form fields, which are drawn apart.
    Known accepted gaps: text covered by a shape or a picture, text in the colour of a dark ground, and tiny text are kept.
    Pinned by: test_pdf_unseen_text.py."""
    if draw is None or getattr(page.page_obj, "fields_in_place", None):
        return set()
    shift = float(page.mediabox[0])  # pdfplumber moves x by it
    undrawn = {(text, round(x0 + shift, 1), y0) for text, x0, y0 in getattr(page.layout, _UNDRAWN, ())}
    doubtful = [char for char in page.chars if char["text"].strip() and _may_be_unseen(char, undrawn)
                and all(abs(char[edge]) < _FAR for edge in ("x0", "x1", "top", "bottom"))]
    if not doubtful:
        return set()
    grounds = _BoxIndex([(image["x0"], image["top"], image["x1"], image["bottom"]) for image in page.images]
                        + [(shape["x0"], shape["top"], shape["x1"], shape["bottom"])
                           for shape in (*page.rects, *page.curves) if shape.get("fill") and not _is_light(shape)])
    doubtful = [char for char in doubtful if not grounds.holds(char)]
    drawn = draw() if doubtful else None
    if drawn is None:
        return set()
    picture, scale = drawn
    view = _view_box(page)
    if (abs(picture.width - (view[2] - view[0]) * scale) > scale * 2
            or abs(picture.height - (view[3] - view[1]) * scale) > scale * 2):
        return set()

    def flat(char: dict) -> bool:
        return _is_flat(picture, scale, view, char)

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
        if all(map(flat, run)):
            unseen.update(map(id, run))
    return unseen


def _may_be_unseen(char: dict, undrawn: set[tuple[str, float, float]]) -> bool:
    return _is_light(char) or (char["text"], round(char["x0"], 1), round(char["y0"], 1)) in undrawn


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


def _is_flat(picture: object, scale: float, view: tuple[float, float, float, float], char: dict) -> bool:
    """Whether the picture has one colour where the letter of the character is, as far as it is on the page: past its edge nothing is
    seen."""
    size = char["bottom"] - char["top"]
    if _is_sideways(char) or _is_tilted(char):
        top, bottom = char["top"], char["bottom"]
    else:
        top, bottom = char["bottom"] - _BAND[1] * size, char["bottom"] - _BAND[0] * size
    box = (max(int((char["x0"] - view[0]) * scale), 0), max(int((top - view[1]) * scale), 0),
           min(int((char["x1"] - view[0]) * scale) + 1, picture.width), min(int((bottom - view[1]) * scale) + 1, picture.height))
    return box[0] >= box[2] or box[1] >= box[3] or all(high - low < _FLAT for low, high in picture.crop(box).getextrema())
