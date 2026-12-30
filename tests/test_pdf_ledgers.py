"""Lists of transactions without a grid, as the statements of banks and cards print them."""

from types import SimpleNamespace

import pytest

from opendockit import convert
from opendockit.extractors import pdf as pdf_extractor
from opendockit.extractors._pdf_ledgers import _entries, _extract_ledgers, _Piece, _places, _Row
from tests.test_pdf import _FONT, _korean_pdf


_ENDS = (430.0, 500.0, 560.0)


def _page(entries, *, heads=("Date", "Description", "Withdrawals", "Deposits", "Balance"), dates=45.0, words=100.0, top=700.0,
          left_heads=False, more=None, at=lambda count: 0, raised=0.0, gap=15) -> bytes:
    """A list with a line for each of the texts of an entry (date, texts, amounts); an amount is None where there is none. The
    amounts stand on the line `at` gives for a number of lines, `raised` over it."""
    def draw(pdf, index):
        pdf.setFont(_FONT, 9)
        pdf.drawString(45, 760, "Transaction history of the account")
        pdf.drawString(dates, top, heads[0])
        pdf.drawString(words, top, heads[1])
        for end, head in zip(_ENDS, heads[2:], strict=False):
            if left_heads:
                pdf.drawString(end - 60, top, head)
            else:
                pdf.drawRightString(end, top, head)
        y = top
        for date, texts, amounts in entries:
            y -= gap
            pdf.drawString(dates, y, date)
            for end, amount in zip(_ENDS, amounts, strict=False):
                if amount:
                    pdf.drawRightString(end + 8 * amount.endswith((")", "-")), y - 11 * at(len(texts)) + raised, amount)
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

    def test_a_title_right_over_the_names_is_none_of_them(self):
        def more(pdf, y):
            pdf.drawString(45, 713, "Checking")

        assert "| Date | Description |" in convert(_page(_ENTRIES, more=more), "a.pdf").text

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
            pdf.drawString(378, 700, "Debit")
            pdf.drawString(420, 700, "Credit")

        text = convert(_page(entries, heads=("Date", "Description"), more=more), "a.pdf").text

        assert "BLUE HERON DUMP SITE #2 | 49.03" not in text

    @pytest.mark.parametrize("last", ["1,195.00-", "(1,195.00)"])
    def test_an_empty_column_and_an_amount_that_hangs_out_of_its_own(self, last):
        """As many places where an amount ends as names, for one ends past the others: the empty column is still the empty one."""
        entries = [(date, texts, (None, amounts[0] or amounts[1], "1,540.36")) for date, texts, amounts in _ENTRIES]
        entries[2] = (*entries[2][:2], (None, "1,167.01", last))

        assert _table(entries) in convert(_page(entries), "a.pdf").text

    def test_a_long_description_under_the_name_of_an_empty_column(self):
        entries = [(date, texts, (None, amounts[0] or amounts[1], None)) for date, texts, amounts in _ENTRIES]
        entries[1] = ("08/17", ["TRANSFER TO THE ACCOUNT OF ELISE VARONA AT ANOTHER BANK IN TOWN", "NAME"], (None, "210.61", None))

        text = convert(_page(entries, left_heads=True), "a.pdf").text

        assert _table(entries) in text

    def test_amounts_on_the_last_line(self):
        entries = [(f"08/{17 + number}", texts, amounts) for number, (_, texts, amounts) in enumerate(_ENTRIES)]

        assert _table(entries) in convert(_page(entries, at=lambda count: count - 1), "a.pdf").text

    @pytest.mark.parametrize("case", [
        pytest.param({"raised": 4.0}, id="amounts that stand higher than their row"),
        pytest.param({"at": lambda count: count - 1}, id="amounts on the last line and a date once for a day"),
        pytest.param({"at": lambda count: (count - 1) / 2}, id="amounts at the middle of the lines"),
    ])
    def test_amounts_that_may_be_of_the_row_above(self, case):
        text = convert(_page(_ENTRIES, **case), "a.pdf").text

        assert "| 08/17 | CARD PURCHASE<br>BLUE HERON DUMP SITE #2" not in text and "BLUE HERON DUMP SITE #2<br>TRANSFER" not in text

    def test_dates_and_amounts_at_the_middle_of_the_lines(self):
        """The first line of each description stands over its date: it goes with the row below, not with the one above."""
        def more(pdf, y):
            for number in range(5):
                pdf.drawString(100, 706 - 40 - number * 40, f"FIRST LINE {number}")
        entries = [(f"08/{17 + number}", ["", f"SECOND LINE {number}"], ("1.00", None, None)) for number in range(5)]

        text = convert(_page(entries, gap=29, more=more), "a.pdf").text

        assert "SECOND LINE 0<br>FIRST LINE 1" not in text

    def test_a_subtotal_under_a_note_without_an_amount(self):
        entries = [*_ENTRIES, ("08/21", ["NOTE"], (None, None, None)), ("", ["Subtotal"], ("396.20", "1,441.39", None))]

        assert "NOTE<br>Subtotal" not in convert(_page(entries), "a.pdf").text

    def test_a_title_between_two_rows(self):
        """Set as far from the row above as the rows are from each other, or not where the words begin."""
        for x, y in ((100, 0), (130, 4)):
            def more(pdf, foot, x=x, y=y):
                pdf.drawString(x, foot - 15 + y, "Card ending 1234")

            text = convert(_page(_ENTRIES, more=more), "a.pdf").text

            assert _table(_ENTRIES) in text and "Card ending 1234" in text.split("2,796.16 |")[1]

    def test_a_list_of_one_line_a_row_is_left_to_the_other_searches(self):
        page = SimpleNamespace(simple=False, tables=[], lines=[])
        _capture(_page([(f"08/{17 + number}", texts[:1], amounts) for number, (_, texts, amounts) in enumerate(_ENTRIES)]), page)

        _extract_ledgers(page)

        assert page.tables == []

    def test_a_description_that_runs_into_the_amounts(self):
        def more(pdf, y):
            pdf.drawString(330, 700 - 15 - 11, "REFERENCE 550914 TERMINAL 77")

        assert not self._is_read(_page(_ENTRIES, more=more))

    def test_an_amount_printed_twice(self):
        def more(pdf, y):
            pdf.drawRightString(_ENDS[0] + 1, 700 - 15 - 0.8, "49.99")

        assert not self._is_read(_page(_ENTRIES, more=more))

    @pytest.mark.parametrize("case", ["no date", "few amounts", "two dates in one text", "a paragraph under the names"])
    def test_a_list_that_is_no_ledger(self, case):
        heads = ("Date", "Description", "Withdrawals", "Deposits", "Balance")
        if case == "no date":
            entries = [("", texts, amounts) for _, texts, amounts in _ENTRIES]
        elif case == "two dates in one text":
            entries = [(f"08/{17 + number} 08/{18 + number}", texts, amounts) for number, (_, texts, amounts) in enumerate(_ENTRIES)]
            heads = ("Date", "Value", "", "Withdrawals", "Deposits", "Balance")
        elif case == "few amounts":
            entries = [*_ENTRIES[:4], *(("08/21", [f"NOTE {number}"], (None, None, None)) for number in range(4))]
        else:
            entries = [("", [f"the line {number} of a text" for number in range(6)], (None, None, None)), *_ENTRIES]
        page = SimpleNamespace(simple=False, tables=[], lines=[])
        _capture(_page(entries, heads=heads[:2] + heads[-3:], more=lambda pdf, y: len(heads) > 5 and pdf.drawString(150, 700, "Text")), page)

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


class TestWhichLinesBelongTogether:
    """`_entries` on rows of 8pt: (top, date, words, whether it has an amount)."""

    @staticmethod
    def _entries(rows: list[tuple[int, str, str, bool]]) -> list[tuple[str, int, bool]] | None:
        body = []
        for top, date, words, amount in rows:
            row = _Row([SimpleNamespace(top=float(top), bottom=top + 8.0)], [_Piece(100.0, 200.0, words)] * bool(words))
            row.date = _Piece(45.0, 70.0, date) if date else None
            row.amounts = [_Piece(400.0, 430.0, "1.00")] * amount
            body.append(row)
        found = _entries(body)
        return found and [(entry.date, len(entry.texts), bool(entry.amounts)) for entry in found]

    @pytest.mark.parametrize("rows", [
        pytest.param([(0, "", "a", False), (10, "1", "b", True), (20, "", "c", False), (30, "2", "d", True)], id="a line over the first date"),
        pytest.param([(0, "1", "a", True), (14, "", "b", False), (24, "2", "c", True)], id="a line nearer to the row below"),
        pytest.param([(0, "1", "a", True), (10, "", "b", False), (24, "", "", True), (38, "2", "c", True)], id="amounts alone"),
        pytest.param([(0, "1", "a", False), (10, "", "b", True), (24, "2", "c", True), (38, "3", "d", True)], id="one row ends with its amount"),
        pytest.param([(0, "1", "a", False), (10, "", "b", True), (24, "2", "c", False), (34, "", "d", True), (48, "", "e", True)],
                     id="rows that end with their amount, one without a date"),
        pytest.param([(0, "1", "a", False), (10, "", "b", True), (24, "2", "c", False), (34, "", "d", True), (48, "3", "e", True),
                      (58, "", "f", False)], id="rows that begin and rows that end with their amount"),
    ])
    def test_in_doubt_none(self, rows):
        assert self._entries(rows) is None

    def test_the_rest_of_a_row_takes_no_amount(self):
        """Its amount was on the page before."""
        assert self._entries([(0, "", "a", False), (14, "", "b", True), (24, "", "c", False), (38, "2", "d", True)]) == [
            ("", 1, False), ("", 2, True), ("2", 1, True)]


class TestWhichNameAColumnHas:
    """`_places` for names at 0-40, 50-90 and 100-140."""

    @pytest.mark.parametrize(("pieces", "names"), [
        pytest.param([(60, 90), (110, 140)], [1, 2], id="under their names"),
        pytest.param([(60, 90), (85, 99)], [1, 1], id="two that stand over each other are one column"),
        pytest.param([(92, 99)], [1], id="behind the name"),
        pytest.param([(84, 105)], None, id="over the end of one name and the start of the next"),
        pytest.param([(50, 65), (70, 90)], None, id="two columns under one name"),
        pytest.param([(85, 120)], [2], id="more under the next name"),
    ])
    def test_amounts(self, pieces, names):
        heads = [_Piece(x, x + 40.0, "name") for x in (0.0, 50.0, 100.0)]
        found = [_Piece(float(x0), float(x1), "1.00") for x0, x1 in pieces]

        placed = _places(found, heads, range(1, 3), behind=True)

        assert (placed and [placed[id(piece)] for piece in found]) == names


def _capture(data: bytes, page: SimpleNamespace) -> None:
    """The lines of the page as the reader of the lists is given them."""
    def keep(given):
        page.lines = list(given.lines)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(pdf_extractor, "_extract_ledgers", keep)
        convert(data, "a.pdf")
    assert page.lines
