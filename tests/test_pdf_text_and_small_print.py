"""A PDF whose small print holds more characters than its text: a paper with its prompts and listings in the appendix."""

from io import BytesIO
from types import SimpleNamespace

import pytest
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

from opendockit import convert
from opendockit.extractors._pdf_margins import _body_font_size, _mark_sentences_over_wider_gaps, _typical_line_gap
from opendockit.extractors._pdf_model import _Line, _LineGap


_TEXT = [
    "The slides of a deck are read one after the other, and what each of them",
    "says is set beside what the others say, so that a change of one is seen",
    "wherever it matters and nothing that was agreed before is lost on the way",
    "to the last of them. We ask for this in every step, since a deck that is",
    "right in its parts may be wrong as a whole, which is seen too late when",
    "only the parts were looked at by those who made them in the first place.",
]
_PRINT = "You are given one slide of a deck and a list of its parts, and answer with the name of each part and no more."


def _paper(text_pages: int = 3, print_pages: int = 5, size: float = 11.0, leading: float = 1.24) -> str:
    """Pages of paragraphs at `size`, `leading` times the size apart, under a heading; then pages of small print set close."""
    buffer = BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=A4)
    for number in range(text_pages):
        y = 780.0
        pdf.setFont("Times-Bold", 14)
        pdf.drawString(72, y, f"{number + 1} The part of the work")
        y -= 30
        pdf.setFont("Times-Roman", size)
        for _ in range(4):
            for line in _TEXT:
                pdf.drawString(72, y, line)
                y -= size * leading
            y -= size
        pdf.showPage()
    for _ in range(print_pages):
        pdf.setFont("Helvetica", 8)
        for index in range(70):
            pdf.drawString(72, 780 - index * 8.6, _PRINT)
        pdf.showPage()
    pdf.save()
    return convert(buffer.getvalue(), "a.pdf").text


def _headings(text: str) -> list[str]:
    return [line.lstrip("# ") for line in text.splitlines() if line.startswith("#")]


@pytest.mark.parametrize("leading", [1.24, 1.6])
def test_the_text_of_a_paper_is_no_heading_beside_more_small_print(leading):
    """Its lines came apart at the gap of the small print, and each that stood by itself was a heading."""
    text = _paper(leading=leading)

    assert _headings(text) == ["1 The part of the work", "2 The part of the work", "3 The part of the work"]
    assert text.count("\n".join(_TEXT)) == 12


def _line(size: float, top: float, characters: int, *, bold: bool = False) -> SimpleNamespace:
    return SimpleNamespace(size=size, bold=bold, text="a" * characters, top=top, bottom=top + size, height=size)


def _body(large: list[SimpleNamespace], pages: int, print_lines: int = 0, small: int = 40) -> float:
    """The body size of a document with `large` lines on some pages, small print under them, and four pages of small print."""
    under = [_line(8.0, 400 + 9 * row, 100) for row in range(print_lines)]
    return _body_font_size([SimpleNamespace(number=number, tables=[], cell_sizes={}, lines=lines) for number, lines in enumerate(
        [[*large, *under]] * pages + [[_line(8.0, 50 + 9 * row, 100) for row in range(small)]] * 4)])


def _paragraph(lines: int = 4, characters: int = 60, size: float = 11.0, *, bold: bool = False) -> list[SimpleNamespace]:
    """Paragraphs of so many lines until there are 60 lines."""
    return [_line(size, 50 + 13 * row + 30 * (row // lines), characters, bold=bold) for row in range(60)]


def test_the_larger_size_is_the_body_when_it_sets_the_text():
    assert _body(_paragraph(), 3) == 11.0
    assert _body(_paragraph(), 2) == 8.0                     # on two pages: a letter that goes with it
    assert _body(_paragraph(), 3, small=200) == 8.0          # little of the document
    assert _body(_paragraph(), 3, print_lines=50) == 8.0     # over more small print on each page: the introduction of an article
    assert _body(_paragraph(3), 3) == 8.0                    # no paragraph: titles
    assert _body(_paragraph(characters=25), 3) == 8.0        # a list
    assert _body(_paragraph(bold=True), 3) == 8.0
    assert _body(_paragraph(size=9.0), 3) == 8.0             # no size of a heading over the small print


def _gaps(*texts: tuple[float, float, str, int]) -> _LineGap:
    """The line gaps of a document of lines (size, gap in points, text, how many)."""
    return _typical_line_gap([SimpleNamespace(simple=False, lines=[
        SimpleNamespace(size=size, height=size, text=text, top=row * (size + gap), bottom=row * (size + gap) + size)
        for row in range(count)]) for size, gap, text, count in texts])


_GOES_ON = "goes on in the line under it as a text does"


@pytest.mark.parametrize(("size", "gap", "text", "count", "own"), [
    (11.0, 4.4, _GOES_ON, 40, True), (11.0, 4.4, _GOES_ON, 22, True), (11.0, 4.4, _GOES_ON, 20, False),
    (11.0, 4.4, "Figure 2 of the list, and the page it is on", 40, False),   # entries, each of which begins anew
    (11.0, 4.4, "a short entry", 40, False),
    (11.0, 1.1, _GOES_ON, 40, False),                                        # held together by the common gap
    (11.0, 0.0, _GOES_ON, 40, False)])
def test_a_size_has_a_gap_of_its_own_between_lines_that_go_on(size, gap, text, count, own):
    """The entries of a list of figures stand wider apart than its text is set, and are no paragraph."""
    gaps = _gaps((8.0, 0.4, _GOES_ON, 90), (size, gap, text, count))

    assert gaps.common == 0.05 and gaps.of_size == ({size: 0.4} if own else {})


def test_a_gap_seen_among_many_others_is_none_of_the_size():
    others = [(11.0, 4.4 + step * 1.1, _GOES_ON, 22) for step in range(4)]

    assert _gaps((8.0, 0.4, _GOES_ON, 190), *others).of_size == {}


def test_small_print_set_solid_leaves_the_text_as_it_was():
    """No gap is an unknown one, which counts as half a line: a small gap of its own took the lines of the text apart."""
    assert _gaps((8.0, 0.0, _GOES_ON, 90), (11.0, 1.1, _GOES_ON, 40)).of_size == {}


class TestATextSetWiderThanItsDocument:
    """One notice of a newsletter whose lines stand further apart than those of the other articles."""

    _NOTICE = ["The market opens again in the first week of May, and those who want to",
               "sell there are asked to write to the office before the end of this month,",
               "so that the places can be given out in time. Nobody has to pay for it, and",
               "the tables are lent to all who ask for them when they write."]

    @staticmethod
    def _read(lines: list[str], leading: float = 1.55, size: float = 11.0, after: dict[int, float] | None = None,
              bold: tuple[int, ...] = ()) -> list[str]:
        """The blocks that `lines` come out as, set `leading` sizes apart (more after some of them) under a page of close text."""
        buffer = BytesIO()
        pdf = canvas.Canvas(buffer, pagesize=A4)
        pdf.setFont("Times-Roman", 11)
        for paragraph in range(5):
            for index, line in enumerate(_TEXT):
                pdf.drawString(72, 790 - paragraph * 90 - index * 12.7, line)
        y = 310.0
        for index, line in enumerate(lines):
            pdf.setFont("Times-Bold" if index in bold else "Times-Roman", size)
            pdf.drawString(72, y, line)
            y -= size * leading + (after or {}).get(index, 0)
        pdf.save()
        blocks = convert(buffer.getvalue(), "a.pdf").text.split("\n\n")
        start = next(index for index, block in enumerate(blocks) if lines[0] in block)
        return blocks[start:]

    def test_its_lines_are_one_paragraph(self):
        assert self._read(self._NOTICE) == ["\n".join(self._NOTICE)]

    def test_its_paragraphs_stay_apart(self):
        """The gap between them is wider than that of its lines, which says so where the last line is a full one."""
        full = self._NOTICE[:3]

        assert self._read(full * 2, after={2: 4}) == ["\n".join(full)] * 2

    def test_the_lines_of_a_title_stay_as_they_were(self):
        """Joined, a title of three lines that go on in small letters read as a sentence and was no heading."""
        title = ["Directions of arrival in the latest data from the", "original surface detectors of the north and the", "galaxies near to them"]

        assert [line for block in self._read(title, size=17) for line in block.splitlines()] == [f"# {line}" for line in title]

    def test_a_numbered_title_at_the_size_of_the_text_stays_one(self):
        """As the first line of the paragraph under it, it was no heading."""
        assert self._read(["1. SCOPE OF THE AGREEMENT", *self._NOTICE]) == ["# 1. SCOPE OF THE AGREEMENT", "\n".join(self._NOTICE)]

    def test_a_bold_title_stays_one(self):
        """Over the text, and in several lines: joined to a line above without a full stop, or to its own lines, it was no heading."""
        read = self._read([*self._NOTICE[:3], "Bills", *self._NOTICE], bold=(3,))
        title = ["What the landlord and the tenant have to know of the", "rent and of the ways in which it is paid by those", "who live in the house"]

        assert read == ["\n".join(self._NOTICE[:3]), "# Bills", "\n".join(self._NOTICE)]
        assert self._read(title, bold=(0, 1, 2)) == [f"# {line}" for line in title]

    @pytest.mark.parametrize("mark", ["{letter})", "o", "1.{number}", "[{number}]", "\u2022"])
    def test_the_items_of_a_list_stay_apart(self, mark):
        texts = ["the request in writing of at least one tenth of the members of it", "the demand of those who look through the books of the year",
                 "the decision of a trustee whom a court has named for the society", "the wish of the board, which it writes down with its reasons"]
        items = [f"{mark.format(letter='abcd'[index], number=index + 1)} {text}" for index, text in enumerate(texts)]

        read = self._read(items)

        assert len(read) == 4 and all(text in block for text, block in zip(texts, read, strict=True))

    def test_the_articles_of_a_contract_stay_apart(self):
        articles = [["Article 1 The tenant pays the rent on the first day of each month and", "does so without any cost to the landlord, into the account that is named."],
                    ["Article 2 The tenant keeps the rooms clean and tells the landlord of all", "damage as soon as it is seen, in writing, and lets those in who see to it."]]

        assert self._read(sum(articles, [])) == ["\n".join(article) for article in articles]

    def test_entries_in_small_letters_stay_apart(self):
        """The lines of a list of terms end and begin in small letters too, but most leave room for the first word of the next."""
        terms = ["allowance: what is paid for the way to the work and back", "bond: a sum held until the flat is given back", "fee: what the office asks for its work",
                 "lease: the paper that both sides sign", "notice: the letter that ends a lease, sent in time"]

        assert self._read(terms) == terms

    def test_lines_that_do_not_go_on_stay_apart(self):
        """Entries, one a line: nothing says that one goes on in the next."""
        entries = [f"Entry number {number} of the register, with the name of its owner" for number in range(5)]

        assert self._read(entries) == entries


class TestASentenceOverAWiderGap:
    """A formula in a line moves the next one away by a few tenths of a point more than lines of a paragraph are apart."""

    _ABOVE = "the map is defined for each pair of points, and we take here the"
    _BELOW = "example of the operator that was defined in the section before."

    @staticmethod
    def _goes_on(above: str = _ABOVE, below: str = _BELOW, *, gap: float = 6.0, size: float = 10.0, left: float = 72.0, end: float = 540.0,
                 x0: float | None = None, x1: float = 540.0, bold: tuple[bool, bool] = (False, False), others: tuple[float, ...] = (540.0, 538.0, 541.0),
                 below_size: float | None = None) -> bool:
        lines = [_Line(100.0 + index * 12, 110.0 + index * 12, left, other, "Some other line of the same column.", size) for index, other in enumerate(others)]
        pair = [_Line(300.0, 310.0, left, end, above, size), _Line(310.0 + gap, 320.0 + gap, left if x0 is None else x0, x1, below, below_size or size)]
        pair[0].bold, pair[1].bold = bold
        _mark_sentences_over_wider_gaps([SimpleNamespace(simple=False, lines=[*lines, *pair])], _LineGap(0.2, {}), 10.0)
        return pair[1].goes_on

    @pytest.mark.parametrize("above", [_ABOVE, "in which the first of them is the smallest one of all the numbers,"])
    def test_a_sentence_goes_on_in_small_letters(self, above):
        assert self._goes_on(above)

    def test_its_last_line_may_be_short(self):
        assert self._goes_on(below="example of it.", x1=140.0)

    def test_lines_as_near_as_usual_are_not_asked(self):
        assert not self._goes_on(gap=2.0)

    def test_a_gap_of_most_of_a_line_is_one_between_paragraphs(self):
        assert not self._goes_on(gap=8.0)

    @pytest.mark.parametrize("above", ["the operator was defined in the section before this one.", "the operators are defined in the section before as:"])
    def test_a_line_that_ends_a_sentence(self, above):
        assert not self._goes_on(above)

    @pytest.mark.parametrize("below", ["The operator was defined before.", "h. disrupting the activities of the day", "b) disrupting the activities of the day",
                                       "www.example.org", "office@example.org is the address"])
    def test_a_new_sentence_an_item_and_an_address(self, below):
        assert not self._goes_on(below=below)

    def test_a_line_set_in(self):
        assert not self._goes_on(x0=90.0)

    @pytest.mark.parametrize("bold", [(True, True), (False, True), (True, False)])
    def test_lines_in_bold(self, bold):
        """How many lines a title has decides whether it is one."""
        assert not self._goes_on(bold=bold)

    def test_lines_larger_than_the_body(self):
        assert not self._goes_on(size=14.0)

    def test_a_line_of_another_size(self):
        """A caption or a note under the text."""
        assert not self._goes_on(below_size=9.0)

    def test_a_narrow_line(self):
        """Labels and cells."""
        assert not self._goes_on(left=420.0)

    def test_an_entry_that_leaves_room_for_the_next_word(self):
        """Entries in small letters, one a line, end and begin like a sentence."""
        assert not self._goes_on(end=400.0)

    def test_an_edge_no_other_line_shows(self):
        assert not self._goes_on(others=(540.0, 400.0, 410.0, 380.0))
