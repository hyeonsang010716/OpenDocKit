"""The characters past U+00FF of a figure by matplotlib: forms with the outline of a glyph, named after it."""

import pytest

from opendockit import ConvertOptions, convert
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


@pytest.mark.parametrize("name, form", [
    ("Fm1", _form()),
    ("F1-DejaVuSans-A", _form()),                                   # matplotlib writes it as text
    ("F1-DejaVuSans-nothing", _form()),
    ("fig-minus", _form(box="0 0 1794 1233")),                      # a drawing, not the box of a font
    ("fig-minus", _form(box="-10 -10 100 100")),
    ("fig-minus", _form("0 0 m 9 9 l S")),                          # a line, not an outline that is filled
    ("fig-minus", _form("BT /F1 10 Tf (x) Tj ET")),
    ("fig-minus", _form(extra="/Resources << /Font << >> /ProcSet [/PDF] >>")),
    ("fig-minus", _form(extra="/Matrix [2 0 0 2 0 0]")),
])
def test_other_forms_are_no_characters(name, form):
    assert "\u2212" not in _text(_number(name=name), name, form)


def test_a_broken_form_does_not_cost_the_page():
    assert _text(_number(), form=_form(box="a b")) == "1.5"
    assert _text("q 0 0 0 0 0 0 cm /F1-DejaVuSans-minus Do Q " + _shown("ok", "none", 0)) == "ok"
