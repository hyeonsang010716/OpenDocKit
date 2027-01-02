"""The title of a document is no copy of its running head (`_pdf_margins._spare_the_titles`)."""

from io import BytesIO

import pytest

from opendockit import convert
from tests.test_pdf_headings import _BODY


_TITLE = "On the Flow of Water in Narrow Channels"


def _paper(head_sizes: list[float], *, title_size: float = 17, top: float = 70, under: str = "") -> str:
    """Pages of text with the title as their running head in these sizes (0: none), and over the first page as its title;
    `under`: a larger line under it."""
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    buffer = BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=A4)
    for number, size in enumerate(head_sizes):
        if number == 0:
            pdf.setFont("Times-Bold", title_size)
            pdf.drawString(72, A4[1] - top, _TITLE)
            if under:
                pdf.setFont("Times-Bold", 22)
                pdf.drawString(72, A4[1] - top - 30, under)
        elif size:
            pdf.setFont("Times-Bold", size)
            pdf.drawString(72, A4[1] - 50, _TITLE)
        pdf.setFont("Times-Roman", 10)
        for place in range(30):
            pdf.drawString(72, A4[1] - 130 - 12 * place, f"{_BODY[(place + number) % len(_BODY)]}")
        pdf.showPage()
    pdf.save()
    return convert(buffer.getvalue(), "a.pdf").text


@pytest.mark.parametrize("sizes", [[0, 0, 7, 0, 7], [0, 7, 7, 7]])
@pytest.mark.parametrize("top", [60, 110])
def test_the_title_stays_and_its_running_heads_go(sizes, top):
    text = _paper(sizes, top=top)

    assert text.count(_TITLE) == 1 and f"# {_TITLE}\n" in text


def test_a_head_as_large_on_every_page_is_a_running_head():
    """It stays once, as the first copy of every line whose words stand nowhere else, and is no heading."""
    text = _paper([0, 17, 17, 17], top=50)

    assert text.count(_TITLE) == 1 and f"# {_TITLE}" not in text


def test_a_head_a_little_smaller_than_the_first_is_a_running_head():
    text = _paper([0, 15.5, 15.5, 15.5], top=50)

    assert text.count(_TITLE) == 1 and f"# {_TITLE}" not in text


def test_the_name_of_the_journal_over_the_title_is_a_running_head():
    """Larger on the first page than over the others, and smaller than the title under it."""
    text = _paper([0, 8, 8, 8], title_size=13, top=50, under="Rivers and Mills")

    assert "# Rivers and Mills" in text and text.count(_TITLE) == 1 and f"# {_TITLE}" not in text
