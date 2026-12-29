"""Currency signs of a table without a grid that stand apart from their amounts."""

from io import BytesIO

import pytest

from opendockit import ConvertOptions, convert


def _statement(rows: list[list[str]], names: tuple[str, ...] = (), sign_left: bool = True) -> bytes:
    """Rows of a name and amounts set flush right; the sign of an amount written as '$|1,234' stands at the left edge of its
    column, and behind the amount before it when `sign_left` is false."""
    from reportlab.pdfgen import canvas

    buffer = BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=(612, 792))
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


def test_the_names_are_carried_to_the_next_page():
    """The pieces of the rows, which the next page is fitted with, are joined as the cells are."""
    from reportlab.pdfgen import canvas

    buffer = BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=(612, 792))
    for page in range(2):
        pdf.setFont("Helvetica", 10)
        rows = [("Item", "2025", "2024")] * (not page) + [(f"Cost {page} {line}", f"{82 + line},300", f"{71 + line},000") for line in range(40)]
        for line, (label, *amounts) in enumerate(rows):
            y = 740 - line * 16
            pdf.drawString(60, y, label)
            for end, amount in zip((330, 425), amounts, strict=True):
                pdf.drawRightString(end, y, amount)
                if line == 1 - page or line == len(rows) - 1:
                    pdf.drawString(end - 58, y, "$")
        pdf.showPage()
    pdf.save()
    text = _text(buffer.getvalue())
    assert "| Item | 2025 | 2024 |\n| --- | --- | --- |\n| Cost 1 0 | $ 82,300 | $ 71,000 |" in text


def test_names_over_groups_of_columns_stay_over_them():
    from reportlab.pdfgen import canvas

    buffer = BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=(612, 792))
    pdf.setFont("Helvetica", 10)
    ends = (270, 360, 450, 540)
    for middle, left, right, name in ((286, 212, 360, "Three months"), (466, 392, 540, "Nine months")):
        pdf.drawCentredString(middle, 716, name)
        pdf.line(left, 712, right, 712)
    for end, year in zip(ends, ("2025", "2024", "2025", "2024"), strict=True):
        pdf.drawRightString(end, 700, year)
    for line, (label, *amounts) in enumerate([("Sales", "112,887", "109,633", "108,803", "99,100"), ("Costs", "82,314", "71,050", "60,345", "51,000"),
                                              ("Net", "30,573", "38,583", "48,458", "48,100")]):
        pdf.drawString(60, 684 - line * 16, label)
        for end, amount in zip(ends, amounts, strict=True):
            pdf.drawRightString(end, 684 - line * 16, amount)
            if line != 1:
                pdf.drawString(end - 58, 684 - line * 16, "$")
    pdf.save()
    text = _text(buffer.getvalue())
    assert '<th colspan="2">Three months</th><th colspan="2">Nine months</th>' in text
    assert "<td>$ 112,887</td><td>$ 109,633</td>" in text


def test_a_column_of_shares_before_the_amounts():
    """The signs are in the first row and the total alone, as no currency behind its amount is."""
    rows = [["Balance in 2021", "2,479", "$|8,719", "$|16,893"], ["Net income", "—", "—", "9,752"], ["Stock plans", "35", "281", "281"],
            ["Dividends", "—", "—", "(399)"], ["Balance in 2022", "2,514", "$|9,000", "$|26,527"]]
    assert "| Balance in 2021 | 2,479 | $ 8,719 | $ 16,893 |" in _text(_statement(rows))


def _behind(rows: list[list[str]]) -> bytes:
    """Rows whose amounts have their sign behind them, in a column of its own."""
    from reportlab.pdfgen import canvas

    buffer = BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=(612, 792))
    pdf.setFont("Helvetica", 10)
    for line, (label, *values) in enumerate(rows):
        pdf.drawString(60, 700 - line * 16, label)
        for column, value in enumerate(values):
            number, _, sign = value.partition("|")
            pdf.drawRightString(300 + column * 110, 700 - line * 16, number)
            pdf.drawString(316 + column * 110, 700 - line * 16, sign)
    pdf.save()
    return buffer.getvalue()


@pytest.mark.parametrize("last", [("1.100,00|\u20ac", "71,00|\u20ac", "9,50|\u20ac"), ("12", "30", "7"), ("19 %", "7 %", "19 %")])
def test_a_currency_behind_its_amount_does_not_go_to_the_next_value(last: tuple[str, ...]):
    rows = [["Umsatz", "1.204,00|\u20ac", last[0]], ["Kosten", "82,00|\u20ac", last[1]], ["Steuer", "10,00|\u20ac", last[2]]]
    text = _text(_behind(rows))
    assert not any(f"\u20ac {value.partition('|')[0]}" in text for value in last)


def test_long_runs_of_spaces_take_no_time():
    from opendockit.extractors._pdf_sign_columns import _behind as behind

    assert behind("1" + " " * 100_000 + "x") is None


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
        [["Japan", "¥", "149.20"], ["Germany", "€", "0.92"]],  # the currency is the value
        [["Costs", "€", "19 %"], ["Sales", "€", "7 %"]],
    ])
    def test_columns(self, rows: list[list[str]]):
        from opendockit.extractors._pdf_sign_columns import _is_of_signs

        assert not _is_of_signs(rows, 1)
