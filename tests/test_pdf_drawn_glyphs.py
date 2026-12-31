"""The characters past U+00FF of a figure by matplotlib: forms with the outline of a glyph, named after it."""

from io import BytesIO

from pdfminer.layout import LTChar
import pdfplumber
import pytest

from opendockit import ConvertOptions, convert
from opendockit.extractors._pdf_drawn_glyphs import _outline, _place_in_its_string
from tests.test_pdf_fonts import _page_pdf


_BOX = "-1021 -463 1794 1233"  # that of DejaVu Sans
_BAR = "\n106 355 m\n732 355 l\n732 272 l\n106 272 l\n106 355 l\nh\nf"  # its minus sign
_SIGMA = "\n347 476 m\n297 476 255 458 222 422 c\n138 207 l\n600 207 l\nh\nf"


def _form(outline: str = _BAR, box: str = _BOX, extra: str = "") -> bytes:
    head = f"<< /Type /XObject /Subtype /Form /BBox [{box}] {extra} /Length {len(outline)} >>"
    return f"{head}\nstream\n{outline}\nendstream".encode()


def _text(content: str, name: str = "F1-DejaVuSans-minus", form: bytes | None = None) -> str:
    page = _page_pdf(content.encode(), {b"F1": b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"},
                     {5: form or _form()})
    page = page.replace(b"/Resources <<", b"/Resources << /XObject << /%s 5 0 R >>" % name.encode(), 1)
    assert name.encode() in page
    return convert(page, "a.pdf", ConvertOptions(page_markers=False)).text


def _shown(text: str, name: str, at: float, x: float = 72, y: float = 700, before: float = 0) -> str:
    """A string as matplotlib writes it: the text first, `before` from its start, then the picture `at` from it."""
    return (f"q 1 0 0 1 {x} {y} cm BT /F1 10 Tf {before} 0 Td ({text}) Tj ET"
            f" q 0.01 0 0 0.01 {at} 0 cm /{name} Do Q Q ")


def _number(x: float = 72, y: float = 700, text: str = "1.5", name: str = "F1-DejaVuSans-minus",
            before: float = 8.4) -> str:
    return _shown(text, name, 0, x, y, before)


def test_the_minus_sign_of_a_number_is_read():
    assert _text(_number()) == "\u22121.5"


def test_each_number_of_an_axis_keeps_its_sign():
    """Drawn from right to left: the sign belongs to the characters right behind it."""
    content = _number(200, text="1") + _number(150, text="2") + _number(100, text="3")

    assert sorted(_text(content).split()) == ["\u22121", "\u22122", "\u22123"]


@pytest.mark.parametrize("glyph, character", [("sigma", "\u03c3"), ("uni03BC", "\u03bc"), ("arrowup", "\u2191"),
                                              ("lessequal", "\u2264"), ("endash", "\u2013")])
def test_the_name_says_the_character(glyph, character):
    name = f"F1-DejaVuSans-Oblique-{glyph}"

    assert _text(_shown("ab = 5", name, 11.1), name, _form(_SIGMA)).replace(" ", "") == f"ab{character}=5"


def test_the_minus_of_an_exponent_is_part_of_it():
    exponent = "q 1 0 0 1 83.12 703.8 cm BT /F1 7 Tf 5.9 0 Td (1) Tj ET q 0.007 0 0 0.007 0 0 cm /Helvetica-minus Do Q Q "

    assert _text("BT /F1 10 Tf 72 700 Td (10) Tj ET " + exponent, "Helvetica-minus") == "10^{\u22121}"


def test_a_glyph_named_by_its_number_is_a_minus_by_its_shape():
    """Times New Roman names no glyph: the bar at the height of the minus sign is one, the en dash and a letter are not known."""
    name = "F1-times-uni000000ed"
    bar = "544 313 m\n18 313 l\n18 353 l\n544 353 l\n544 313 l\nh\nf"
    dash = "505 206 m\n0 206 l\n0 249 l\n505 249 l\n505 206 l\nh\nf"

    assert _text(_number(name=name, before=5.6), name, _form(bar)) == "\u22121.5"
    assert _text(_number(name=name), name, _form(dash)) == "1.5"
    assert _text(_number(name=name), name, _form(_SIGMA)) == "1.5"


def test_a_long_bar_of_a_font_without_names_is_an_em_dash():
    name = "F1-lato-uni00000b1c"

    assert "\u2212" not in _text(_number(name=name), name, _form("0 290 m\n800 290 l\n800 350 l\n0 350 l\nh\nf"))
    assert "\u2212" not in _text(_number(name=name), name, _form("0 500 m\n500 500 l\n500 540 l\n0 540 l\nh\nf"))  # too high
    assert "\u2212" not in _text(_number(name=name), name, _form("0 200 m\n500 200 l\n500 500 l\n0 500 l\nh\nf"))  # a box
    assert "\u2212" not in _text(_number(name=name), name, _form("0 330 m\n500 330 l\n400 370 l\nh\nf"))  # no bar


@pytest.mark.parametrize("glyph, character", [("mu", "\u03bc"), ("Delta", "\u0394")])
def test_the_greek_letters_whose_names_are_given_to_other_signs(glyph, character):
    """Arial names its Greek letter `mu`, which the list of Adobe gives to the micro sign: matplotlib writes that as text."""
    name = f"F1-Arial-{glyph}"

    assert _text(_shown("3 m", name, 5.5), name, _form(_SIGMA)).replace(" ", "") == f"3{character}m"


def test_a_letter_made_of_parts():
    """matplotlib before 3.4 moves each part of a letter with an accent to its place."""
    parts = "\nq 1 0 0 1 0 0 cm\n106 0 m\n500 0 l\n500 700 l\nh\nf\nQ\nq 1 0 0 1 100 200 cm\n106 600 m\n300 600 l\n300 700 l\nh\nf\nQ"

    assert _text(_shown(" 5", "F1-DejaVuSans-Ccaron", 0), "F1-DejaVuSans-Ccaron", _form(parts)).replace(" ", "") == "\u010c5"


def test_a_picture_that_is_not_read_does_not_hold_the_next_one_back():
    """'x <glyph 5> 4 σ = 1': the first picture is of a font without names."""
    content = ("q 1 0 0 1 72 700 cm BT /F1 10 Tf 0 0 Td (x) Tj 14 0 Td (4) Tj 14 0 Td (= 1) Tj ET"
               " q 0.01 0 0 0.01 6 0 cm /F1-DejaVuSans-uni00000005 Do Q q 0.01 0 0 0.01 20 0 cm /F1-DejaVuSans-sigma Do Q Q")
    fonts = {b"F1": b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"}
    page = _page_pdf(content.encode(), fonts, {5: _form(_SIGMA)}).replace(
        b"/Resources <<", b"/Resources << /XObject << /F1-DejaVuSans-uni00000005 5 0 R /F1-DejaVuSans-sigma 6 0 R >>", 1)
    page = page.replace(b"5 0 obj", b"6 0 obj\n" + _form(_SIGMA) + b"\nendobj\n5 0 obj", 1)

    assert "4\u03c3" in convert(page, "a.pdf", ConvertOptions(page_markers=False)).text.replace(" ", "")


@pytest.mark.parametrize("glyph", ["A", "mu1", "nothing", "space", "f_f_i", "uniFFFD", "uniE000", "u200B", "uni0301"])
def test_only_one_visible_character_past_latin_1_is_read(glyph):
    name = f"F1-DejaVuSans-{glyph}"

    assert _text(_number(name=name), name, _form(_SIGMA)) == "1.5"


@pytest.mark.parametrize("name", ["icon-heart", "F9-Icons-heart"])
def test_a_drawing_beside_no_font_of_its_name_is_no_character(name):
    assert _text(_number(name=name), name, _form(_SIGMA)) == "1.5"


@pytest.mark.parametrize("name, form", [
    ("Fm1", _form()),
    ("F1-DejaVuSans-A", _form()),                                   # matplotlib writes it as text
    ("F1-DejaVuSans-nothing", _form()),
    ("F1-a-minus", _form(box="0 0 1794 1233")),                      # a drawing, not the box of a font
    ("F1-a-minus", _form(box="-10 -10 100 100")),
    ("F1-a-minus", _form(box="-10 -9000 100 9000")),
    ("F1-a-minus", _form("0 0 m 9 9 l S")),                          # a line, not an outline that is filled
    ("F1-a-minus", _form("0 0 m 9 9 l f 7")),
    ("F1-a-minus", _form("0 0 m 9 9 l f " * 2000)),
    ("F1-a-minus", _form("0 0 m " + "9" * 400 + " 9 l f")),
    ("F1-a-minus", _form("BT /F1 10 Tf (x) Tj ET")),
    ("F1-a-minus", _form(extra="/Resources << /Font << >> /ProcSet [/PDF] >>")),
    ("F1-a-minus", _form(extra="/Matrix [2 0 0 2 0 0]")),
])
def test_other_forms_are_no_characters(name, form):
    text = _text(_number(name=name), name, form)

    assert "\u2212" not in text and "1.5" in text


def test_a_broken_form_does_not_cost_the_page():
    assert _text(_number(), form=_form(box="a b")) == "1.5"
    assert _text("q 0 0 0 0 0 0 cm /F1-DejaVuSans-minus Do Q " + _shown("ok", "none", 0)) == "ok"


def _placed(*drawn: tuple[str, float, float, float]) -> str:
    """The characters (text, x, y, size) in the order they are left in, the last one put in its place."""
    items = []
    for text, x, y, size in drawn:
        item = LTChar.__new__(LTChar)
        item._text, item.matrix, item.adv, item.size = text, (1, 0, 0, 1, x, y), 0.6 * size, size
        items.append(item)
    items.insert(_place_in_its_string(items), items.pop())
    return "".join(item.get_text() for item in items)


def test_the_place_of_a_picture_in_its_string():
    assert _placed(("1", 6, 0, 10), ("0", 12, 0, 10), ("3", 18, 4, 7), ("-", 0, 0, 10)) == "-103"  # past an exponent
    assert _placed(("1", 6, 0, 10), ("2", 24, 0, 10), ("-", 0, 0, 10)) == "-12"  # past the hole of another picture
    assert _placed(("1", 6, 14, 10), ("2", 6, 0, 10), ("-", 0, 0, 10)) == "1-2"  # not past the line above
    assert _placed(("1", 60, 0, 10), ("2", 6, 0, 10), ("-", 0, 0, 10)) == "1-2"  # nor past the next number
    assert _placed(("a", 0, 0, 10), ("b", 12, 0, 10), ("-", 6, 0, 10)) == "a-b"


def test_the_parts_of_an_outline_are_moved():
    assert _outline(b"q 1 0 0 1 100 200 cm 1 2 m 3 4 l f Q 5 6 m f") == [(101, 202), (103, 204), (5, 6)]
    assert _outline(b"1 2 m Q f") is None


def test_the_character_has_the_lines_of_the_text_beside_it():
    page = _page_pdf(_number().encode(), {b"F1": b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"}, {5: _form()})
    page = page.replace(b"/Resources <<", b"/Resources << /XObject << /F1-DejaVuSans-minus 5 0 R >>", 1)
    with pdfplumber.open(BytesIO(page)) as document:
        sign, digit = document.pages[0].chars[:2]

    assert (sign["text"], digit["text"]) == ("\u2212", "1")
    assert (sign["top"], sign["bottom"]) == pytest.approx((digit["top"], digit["bottom"]))
    assert sign["fontname"] == digit["fontname"]
