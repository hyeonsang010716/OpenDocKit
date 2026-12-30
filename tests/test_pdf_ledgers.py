"""Lists of transactions without a grid, as the statements of banks and cards print them."""

from types import SimpleNamespace

import pytest

from opendockit import convert
from opendockit.extractors import pdf as pdf_extractor
from opendockit.extractors._pdf_ledgers import _extract_ledgers
from tests.test_pdf import _FONT, _korean_pdf


_ENDS = (430.0, 500.0, 560.0)


def _page(entries, *, heads=("Date", "Description", "Withdrawals", "Deposits", "Balance"), dates=45.0, words=100.0, top=700.0,
          left_heads=False, more=None) -> bytes:
    """A list with a line for each of the texts of an entry (date, texts, amounts); an amount is None where there is none."""
    def draw(pdf, index):
        pdf.setFont(_FONT, 9)
        pdf.drawString(45, 760, "Transaction history of the account")
        pdf.drawString(dates, top, heads[0])
        pdf.drawString(words, top, heads[1])
        for end, head in zip(_ENDS, heads[2:], strict=False):
            if left_heads:
                pdf.drawRightString(end - 40, top, head)
            else:
                pdf.drawRightString(end, top, head)
        y = top
        for date, texts, amounts in entries:
            y -= 15
            pdf.drawString(dates, y, date)
            for end, amount in zip(_ENDS, amounts, strict=False):
                if amount:
                    pdf.drawRightString(end, y, amount)
            for number, text in enumerate(texts):
                y -= 11 * bool(number)
                pdf.drawString(words, y, text)
        if more:
            more(pdf, y)

    return _korean_pdf(draw)


_ENTRIES = [
    ("08/17", ["CARD PURCHASE", "BLUE HERON DUMP SITE #2"], ("49.03", None, None)),
    ("08/17", ["TRANSFER", "NAME-ELISE VARONA", "ID-XNT2TO6TXY"], ("210.61", None, "1,540.36")),
    ("08/18", ["DEPOSIT"], (None, "1,167.01", None)),
    ("", ["CARD PURCHASE", "PELICAN COFFEE CART #05"], ("10.48", None, None)),
    ("", ["TRANSFER FROM TOMAS VIRELLA"], (None, "274.38", "2,971.27")),
    ("08/20", ["CARD PURCHASE", "PALM ROW NURSERY #03"], ("175.11", None, "2,796.16")),
]


def _table(entries, heads=("Date", "Description", "Withdrawals", "Deposits", "Balance")) -> str:
    rows = [[date, "<br>".join(texts), *(amount or "" for amount in amounts)] for date, texts, amounts in entries]
    return "\n".join("| " + " | ".join(row) + " |" for row in [heads, ["---"] * len(heads), *rows]).replace("|  |", "| |").replace("|  |", "| |")


class TestListsOfTransactions:
    @pytest.mark.parametrize("left_heads", [False, True])
    def test_every_transaction_is_a_row(self, left_heads):
        """Descriptions on one to three lines, a date once for the rows of a day, and few amounts in each column. The names of the
        columns stand over the amounts or to the left of them."""
        assert _table(_ENTRIES) in convert(_page(_ENTRIES, left_heads=left_heads), "a.pdf").text

    @pytest.mark.parametrize("dates", [
        ("2026-08-17", "2026-08-18"), ("17.08.", "18.08."), ("17.08.2026", "18.08.2026"), ("Aug 17", "Aug 18"), ("17 Aug", "18 Aug"),
        ("8/17/26", "8/18/26")])
    def test_dates_of_many_forms(self, dates):
        entries = [(dict(zip(("08/17", "08/18"), dates, strict=True)).get(date, date), texts, amounts) for date, texts, amounts in _ENTRIES[:5]]

        assert _table(entries) in convert(_page(entries), "a.pdf").text

    def test_amounts_without_decimals(self):
        """The won and the yen have no decimals: a small amount is one where the others end at the same place."""
        heads = ("거래일자", "적요", "출금액", "입금액", "잔액")
        entries = [
            ("2026.08.17", ["체크카드", "서울식당 본점"], ("12,000", "0", "1,238,000")),
            ("2026.08.17", ["이자"], ("0", "120", "1,238,120")),
            ("2026.08.18", ["타행이체", "김민수"], ("50,000", "0", "1,188,120")),
            ("2026.08.19", ["급여", "주식회사 바다"], ("0", "2,400,000", "3,588,120")),
        ]

        assert _table(entries, heads) in convert(_page(entries, heads=heads), "a.pdf").text

    def test_the_opening_balance_and_the_total_are_rows(self):
        entries = [("Opening balance", [], (None, None, "1,800.00")), *_ENTRIES, ("Total", [], ("445.23", "1,441.39", None))]

        assert _table(entries) in convert(_page(entries), "a.pdf").text

    def test_the_rest_of_a_row_of_the_page_before(self):
        entries = [("", ["CARD PURCHASE", "VINEYARD OFFICE SUPPLY #28"], (None, None, None)), *_ENTRIES]

        assert _table(entries) in convert(_page(entries), "a.pdf").text

    def test_names_on_two_lines(self):
        def more(pdf, y):
            pdf.drawRightString(_ENDS[2], 710, "Ending daily")

        text = convert(_page(_ENTRIES, more=more), "a.pdf").text

        assert "| Date | Description | Withdrawals | Deposits | Ending daily Balance |" in text

    def test_a_page_with_amounts_in_one_column(self):
        """The other columns are empty on this page: the amounts belong to the name over them."""
        entries = [(date, texts, (None, amounts[0] or amounts[1], None)) for date, texts, amounts in _ENTRIES]

        assert _table(entries) in convert(_page(entries), "a.pdf").text

    def test_text_under_the_list_stays_text(self):
        def more(pdf, y):
            pdf.drawString(45, y - 15, "Totals do not include fees charged on the last day.")
            pdf.drawString(45, y - 60, "Questions? Call the number on your card.")

        text = convert(_page(_ENTRIES, more=more), "a.pdf").text

        assert _table(_ENTRIES) + "\n\nTotals do not include" in text and "\n\nQuestions?" in text


class TestWhatIsLeftAlone:
    @staticmethod
    def _is_read(data: bytes) -> bool:
        return _table(_ENTRIES).split("\n")[-1] in convert(data, "a.pdf").text

    def test_a_list_without_names_over_its_columns(self):
        assert not self._is_read(_page(_ENTRIES, heads=("", "", "", "", "")))

    def test_a_word_among_the_amounts(self):
        """What is neither text of the transaction nor an amount leaves the lines as they are."""
        def more(pdf, y):
            pdf.drawRightString(_ENDS[1], 700 - 15, "pending")

        assert not self._is_read(_page(_ENTRIES, more=more))

    def test_amounts_that_end_anywhere(self):
        """More ends than names: they are no columns."""
        def more(pdf, y):
            for number in range(3):
                pdf.drawRightString(340 + number * 17, 700 - 15 - number * 4, "7.10")

        assert not self._is_read(_page(_ENTRIES, more=more))

    def test_names_that_stand_between_two_columns(self):
        """One column of amounts under two names, neither over it nor before it alone: which one it is cannot be told."""
        entries = [(date, texts, (amounts[0] or "1.00", None, None)) for date, texts, amounts in _ENTRIES]
        def more(pdf, y):
            pdf.drawString(425, 700, "Fees")

        text = convert(_page(entries, heads=("Date", "Description", "Withdrawals"), more=more), "a.pdf").text

        assert "BLUE HERON DUMP SITE #2 | 49.03" not in text

    def test_a_description_that_runs_into_the_amounts(self):
        def more(pdf, y):
            pdf.drawString(330, 700 - 15 - 11, "REFERENCE 550914 TERMINAL 77")

        assert not self._is_read(_page(_ENTRIES, more=more))

    def test_an_amount_printed_twice(self):
        def more(pdf, y):
            pdf.drawRightString(_ENDS[0] + 1, 700 - 15 - 0.8, "49.99")

        assert not self._is_read(_page(_ENTRIES, more=more))

    @pytest.mark.parametrize("case", ["no date", "few amounts", "a paragraph under the names"])
    def test_a_list_that_is_no_ledger(self, case):
        if case == "no date":
            entries = [("", texts, amounts) for _, texts, amounts in _ENTRIES]
        elif case == "few amounts":
            entries = [*_ENTRIES[:4], *(("08/21", [f"NOTE {number}"], (None, None, None)) for number in range(4))]
        else:
            entries = [("", [f"the line {number} of a text" for number in range(6)], (None, None, None)), *_ENTRIES]
        page = SimpleNamespace(simple=False, tables=[], lines=[])
        _capture(_page(entries), page)

        _extract_ledgers(page)

        assert page.tables == []

    def test_a_list_ends_before_a_wide_gap(self):
        def more(pdf, y):
            for number in range(3):
                pdf.drawString(45, y - 80 - number * 15, f"08/2{5 + number}")
                pdf.drawRightString(_ENDS[1], y - 80 - number * 15, f"77.0{number}")

        page = SimpleNamespace(simple=False, tables=[], lines=[])
        _capture(_page(_ENTRIES, more=more), page)

        _extract_ledgers(page)

        assert len(page.tables) == 1 and len(page.tables[0].rows) == 7 and any("77.00" in line.text for line in page.lines)


def _capture(data: bytes, page: SimpleNamespace) -> None:
    """The lines of the page as the reader of the lists is given them."""
    def keep(given):
        page.lines = list(given.lines)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(pdf_extractor, "_extract_ledgers", keep)
        convert(data, "a.pdf")
    assert page.lines
