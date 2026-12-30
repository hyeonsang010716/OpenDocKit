"""A colour space pdfminer cannot read costs a page its colour at most, not its tables, headings and accents."""

from io import BytesIO

import pdfplumber
import pytest

from opendockit import convert


def _pdf(space: str, profile: str = "", paint: str = "/C0 cs 0 0 0 1 scn") -> bytes:
    """A page with a heading, a sentence and a ruled table, painted in the colour space `space`."""
    rules = " ".join(f"72 {y} m 372 {y} l S" for y in (600, 620, 640)) + " " + " ".join(
        f"{x} 600 m {x} 640 l S" for x in (72, 222, 372))
    texts = [(24, 72, 740, "Annual report"), (11, 72, 700, "The harvest of the year was the best of the decade so far."),
             (11, 76, 626, "Fruit"), (11, 226, 626, "Tonnes"), (11, 76, 606, "Apples"), (11, 226, 606, "120")]
    content = f"{paint} {rules} " + " ".join(f"BT /F1 {size} Tf {x} {y} Td ({text}) Tj ET" for size, x, y, text in texts)
    objects = ["<< /Type /Catalog /Pages 2 0 R >>", "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
               "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R /Resources "
               f"<< /Font << /F1 5 0 R >> /ColorSpace << /C0 {space} >> >> >>",
               f"<< /Length {len(content)} >>\nstream\n{content}\nendstream",
               "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
               f"<< /Length 4 {profile} >>\nstream\nnone\nendstream", "4",
               "<< /N 3 /Length 4 >>\nstream\nnone\nendstream"]
    data, offsets = b"%PDF-1.4\n", []
    for number, body in enumerate(objects, 1):
        offsets.append(len(data))
        data += f"{number} 0 obj\n{body}\nendobj\n".encode()
    table = "".join(f"{offset:010d} 00000 n \n" for offset in offsets)
    return data + (f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n{table}trailer << /Size {len(objects) + 1} /Root 1 0 R >>\n"
                   f"startxref\n{len(data)}\n%%EOF").encode()


@pytest.mark.parametrize(("space", "profile"), [
    ("[/ICCBased 6 0 R]", "/N 4"),
    ("[/ICCBased 6 0 R]", "/Alternate /DeviceCMYK /Range [0 1 0 1 0 1 0 1]"),
    ("[/ICCBased 6 0 R]", "/Range [0 1 0 1 0 1 0 1]"),
    ("[/ICCBased 6 0 R]", "/N 7 0 R"),
    ("[/ICCBased 6 0 R]", "/N [4]"),
    ("[/ICCBased 6 0 R]", "/Alternate [/ICCBased 6 0 R]"),
    ("[/ICCBased 6 0 R]", ""),
    ("[/ICCBased 99 0 R]", ""),
    ("[/ICCBased]", ""),
    ("[]", ""),
], ids=["sound", "alternate", "range", "count elsewhere", "count in a list", "names itself", "nothing said", "no profile", "no entry", "empty"])
def test_a_page_keeps_its_structure_whatever_its_colour_space(space: str, profile: str) -> None:
    result = convert(_pdf(space, profile), "a.pdf")
    assert not result.warnings
    assert "\n# Annual report\n" in result.text
    assert "| Fruit | Tonnes |" in result.text and "| Apples | 120 |" in result.text


def _colour(profile: str, paint: str) -> object:
    with pdfplumber.open(BytesIO(_pdf("[/ICCBased 6 0 R]", profile, f"/C0 cs {paint} scn"))) as pdf:
        (colour,) = {char["non_stroking_color"] for char in pdf.pages[0].chars}
    return colour


@pytest.mark.parametrize(("profile", "paint"), [
    ("/N 4", "0.1 0.2 0.3 0.4"),
    ("/Alternate /DeviceCMYK", "0.1 0.2 0.3 0.4"),
    ("/Alternate [/CalRGB << /WhitePoint [1 1 1] >>]", "0.1 0.2 0.3"),
    ("/Alternate [/ICCBased 8 0 R]", "0.1 0.2 0.3"),
    ("/Range [0 1 0 1 0 1 0 1]", "0.1 0.2 0.3 0.4"),
    ("/N 7 0 R", "0.1 0.2 0.3 0.4"),
    ("/N 7 0 R /Alternate /DeviceRGB", "0.1 0.2 0.3 0.4"),  # the number itself comes first
])
def test_a_colour_has_as_many_numbers_as_the_profile_components(profile: str, paint: str) -> None:
    assert _colour(profile, paint) == tuple(map(float, paint.split()))


@pytest.mark.parametrize("profile", ["", "/N 2", "/N 5"])
def test_a_colour_nobody_can_read_is_not_taken_for_white(profile: str) -> None:
    """The black of a print profile, its last number read as a grey, was white; large white letters that cross other text
    are left out as a watermark."""
    assert _colour(profile, "0 0 0 1") != _colour("/N 1", "1")
