"""Currency signs of a table without a grid that stand apart from their amounts."""

from io import BytesIO

import pytest

from opendockit import ConvertOptions, convert


def _statement(rows: list[list[str]], names: tuple[str, ...] = (), sign_left: bool = True, pages: int = 1) -> bytes:
    """Rows of a name and amounts set flush right; the sign of an amount written as '$|1,234' stands at the left edge of its
    column, and behind the amount before it when `sign_left` is false."""
    from reportlab.pdfgen import canvas

    buffer = BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=(612, 792))
    for _ in range(pages):
        pdf.setFont("Helvetica", 10)
        pdf.drawString(60, 740, "The table below sets out the figures of the group for the years that ended in December.")
        ends = [330 + 95 * column for column in range(len(rows[0]) - 1)]
        for end, name in zip(ends, names, strict=False):
            pdf.drawRightString(end, 700, name)
        for line, (label, *amounts) in enumerate(rows):
            y = 684 - line * 16
            pdf.drawString(60, y, label)
            for end, amount in zip(ends, amounts, strict=True):
                sign, _, number = amount.rpartition("|")
                pdf.drawRightString(end, y, number)
                pdf.drawString(end - (58 if sign_left or end == ends[0] else 90), y, sign)
        pdf.showPage()
    pdf.save()
    return buffer.getvalue()


_ROWS = [["Products", "$|112,887", "$|109,633", "$|108,803"], ["Services", "82,314", "71,050", "60,345"],
         ["Licences", "1,204", "—", "(530)"], ["Total margin", "$|196,405", "$|180,683", "$|168,618"]]


def _text(data: bytes) -> str:
    return convert(data, "statement.pdf", options=ConvertOptions(page_markers=False)).text


def test_signs_at_the_left_edge_of_a_column_are_in_the_cells_of_their_amounts():
    text = _text(_statement(_ROWS))
    assert "| Products | $ 112,887 | $ 109,633 | $ 108,803 |" in text
    assert "| Services | 82,314 | 71,050 | 60,345 |" in text


def test_the_names_of_the_columns_come_into_the_table():
    """A column of signs has no name, and names are put over a table only when every column has one."""
    text = _text(_statement(_ROWS, ("2025", "2024", "2023")))
    assert "| | 2025 | 2024 | 2023 |\n| --- | --- | --- | --- |\n| Products | $ 112,887 |" in text


def test_a_sign_read_behind_the_amount_before_it_is_of_the_next():
    text = _text(_statement(_ROWS, sign_left=False))
    assert "| Products | $ 112,887 | $ 109,633 | $ 108,803 |" in text
    assert "| Total margin | $ 196,405 | $ 180,683 | $ 168,618 |" in text


@pytest.mark.parametrize("sign", ["€", "£", "US$", "₩"])
def test_other_currencies(sign: str):
    from opendockit.extractors._pdf_sign_columns import _is_of_signs

    assert _is_of_signs([["Sales", sign, "1,204"], ["Costs", "", "530"], ["Total", sign, "(674)"]], 1)


def test_two_pages_of_one_table():
    text = _text(_statement(_ROWS, pages=2))
    assert text.count("$ 112,887") == 2
    assert "| $ |" not in text


class TestLeftAsTheyAre:
    @pytest.mark.parametrize("row", [
        ["Assets", "207,607 €", "202,128 €"],  # the currency behind its amount
        ["Assets", "$ 1", "0.92 €", "1,300"],  # several currencies: whose the sign is cannot be told
        ["Assets", "1,204", "530 $", "674"],  # no sign before the first
        ["Assets", "$ 1,204 $", "to be decided"],  # no amount follows
    ])
    def test_signs_behind_amounts(self, row: list[str]):
        from opendockit.extractors._pdf_sign_columns import _give_signs_back

        rows = [list(row)]
        assert _give_signs_back(rows) == set()
        assert rows == [row]

    @pytest.mark.parametrize("rows", [
        [["Item", "$", "% of sales"], ["Costs", "$", "12"]],  # a name of a column
        [["Costs", "$", ""], ["Sales", "$", "12"]],  # nothing beside it
        [["Costs", "", "5"], ["Sales", "", "12"]],  # an empty column
        [["Costs", "x", "5"], ["Sales", "$", "12"]],
    ])
    def test_columns(self, rows: list[list[str]]):
        from opendockit.extractors._pdf_sign_columns import _is_of_signs

        assert not _is_of_signs(rows, 1)
