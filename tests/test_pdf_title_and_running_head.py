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


def _pages(*pages: list[tuple[float, float, str, float]]) -> str:
    """Pages of text with these lines besides: (x, y from the top, text, size)."""
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    buffer = BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=A4)
    for number, lines in enumerate(pages):
        for x, y, text, size in lines:
            pdf.setFont("Times-Bold", size)
            pdf.drawString(x, A4[1] - y, text)
        pdf.setFont("Times-Roman", 10)
        for place in range(30):
            pdf.drawString(72, A4[1] - 130 - 12 * place, _BODY[(place + number) % len(_BODY)])
        pdf.showPage()
    pdf.save()
    return convert(buffer.getvalue(), "a.pdf").text


_NAME = "Nordwind Logistics"


@pytest.mark.parametrize("pages", [
    [[(72, 50, _NAME, 12.5), (480, 50, f"Page {number}", 10)] for number in range(1, 6)],   # beside the number of the page
    [[(72, 50, _NAME, 16), (72, 800, _NAME, 8)]] * 5,                                       # small at the foot of the page
    [[(72, 50, _NAME, 18 if number % 3 == 0 else 8)] for number in range(6)],               # over each invoice of a file
    [[(72, 50, _NAME, 8 if number != 2 else 18)] for number in range(5)],                   # not the first of its copies
])
def test_the_name_of_a_company_is_a_running_head(pages):
    text = _pages(*pages)

    assert text.count(_NAME) == 1 and f"# {_NAME}" not in text


def test_the_other_pieces_of_its_row_stay_on_its_page():
    row = [(72, "Handbook of Mills"), (270, "Zephyr Foundation"), (430, "Kestrel Edition")]
    first = [(x, 50 if x > 72 else 50 + 6.5, text, 9 if x > 72 else 18) for x, text in row]

    text = _pages(first, *[[(x, 50, text, 9) for x, text in row]] * 4)

    page = text.partition("<!-- Page 2 -->")[0]
    assert all(page.count(piece) == text.count(piece) == 1 for _, piece in row) and "# Handbook of Mills" in page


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
