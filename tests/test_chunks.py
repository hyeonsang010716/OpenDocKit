"""`ConversionResult.chunks`: the text cut for search. Rows of a table keep its header, every piece has its headings, and
nothing of the text is in no chunk."""

from collections import Counter
from dataclasses import replace
import random
import re

import pytest

from opendockit import Chunk, ConversionResult, ConvertOptions, DocumentFormat, Section, SectionKind, convert
from opendockit.outline import blocks
from tests import builder
from tests.timing import fastest


_TAG = re.compile(r'<(/?)(table|tr|t[dh])(?: (?:row|col)span="\d+")*>')
_HEADER = "| Name | Budget | Spent |\n| --- | --- | --- |"


def _document(text: str, format: DocumentFormat = DocumentFormat.DOCX, **fields) -> ConversionResult:
    return ConversionResult(format, text, [Section(SectionKind.DOCUMENT, 1, text)], **fields)


def _html(page: str, **options) -> ConversionResult:
    return convert(page.encode(), "a.html", ConvertOptions(**options))


def _rows(count: int) -> str:
    return "\n".join(f"| Team {number} | {number * 7} | {number * 3} |" for number in range(count))


def _letters(text: str) -> Counter[str]:
    return Counter(re.findall(r"[^\W_]", _TAG.sub(" ", text).replace("<br>", " ")))


def _check(result: ConversionResult, size: int, length=len) -> list[Chunk]:
    """What holds of every result: no chunk is too long, they are in order, no tag is left open, and each letter of each
    block is in the chunks that are from there."""
    chunks = result.chunks(size, length=length)
    for chunk in chunks:
        assert length(chunk.text) <= size
        assert 0 <= chunk.start < chunk.end <= len(result.text)
    assert [chunk.start for chunk in chunks] == sorted(chunk.start for chunk in chunks)
    for block in blocks(result):
        if block.kind == "marker" or result.text[block.start:block.end] == "[Image]":
            continue
        if block.kind == "heading":
            assert any(block.title in chunk.text for chunk in chunks) or len(block.title) > size // 4
            continue
        held = "\n".join(chunk.text for chunk in chunks if chunk.start < block.end and chunk.end > block.start)
        text = result.text[block.start:block.end]
        if result.exceeded and block.end == len(result.text):
            text = re.sub(r"<[^<>]*$", "", text)   # a tag the limit cut
        assert not _letters(text) - _letters(held)
    return chunks


def _grid(table: str) -> list[list[str]]:
    """The rows of an HTML table with each cell in every column and row it reaches over."""
    over: dict[int, tuple[str, int]] = {}
    grid = []
    for row in re.findall(r"<tr>(.*)</tr>", table):
        cells = re.findall(r'<t[dh]((?: \w+="\d+")*)>(.*?)</t[dh]>', row)
        line: dict[int, str] = {}
        column = 0
        for spans, text in cells:
            while column in over:
                column += 1
            span = {name: int(number) for name, number in re.findall(r'(\w+)="(\d+)"', spans)}
            for at in range(column, column + span.get("colspan", 1)):
                line[at] = text
                if span.get("rowspan", 1) > 1:
                    over[at] = text, span["rowspan"]
            column += span.get("colspan", 1)
        line.update({at: text for at, (text, _) in over.items()})
        over = {at: (text, rows - 1) for at, (text, rows) in over.items() if rows > 1}
        grid.append([line.get(at, "") for at in range(max(line, default=-1) + 1)])
    return grid


class TestWhole:
    def test_a_short_document_is_one_chunk(self):
        result = _document("# A\n\ntext\n\n| a | b |\n| --- | --- |\n| 1 | 2 |")

        assert result.chunks() == [Chunk(result.text, ("A",), 5, len(result.text), SectionKind.DOCUMENT, 1)]

    @pytest.mark.parametrize("text", ["", "[Image]", "[Image]\n\n[Chart]"])
    def test_what_says_nothing_is_no_chunk(self, text):
        assert _document(text).chunks() == []

    @pytest.mark.parametrize("size", [0, -1])
    def test_a_size_below_one_is_refused(self, size):
        with pytest.raises(ValueError, match="at least 1"):
            _document("a").chunks(size)

    @pytest.mark.parametrize("size", [True, 10.0, "10", None])
    def test_a_size_that_is_no_integer_is_refused(self, size):
        with pytest.raises(TypeError, match="integer"):
            _document("a").chunks(size)

    @pytest.mark.parametrize("name", ["docx", "pptx", "xlsx", "hwpx"])
    @pytest.mark.parametrize("size", [60, 120, 1000])
    def test_documents(self, name, size):
        result = convert(getattr(builder, f"{name}_bytes")(), f"a.{name}")
        before = result.text

        assert _check(result, size)
        assert result.text == before

    def test_random_documents(self):
        pick = random.Random(7)
        parts = ["# A", "## B b", "### C", "text. " * 30, "short", "가나다라 마바사. " * 20, "x" * 300, "[Image]", "- a\n- b", "> ## Q\n>\n> said",
                 "```\ncode\n\n# no\n```", f"{_HEADER}\n{_rows(12)}", f"{_HEADER}\n| {'long ' * 60} | 1<br>2 | {'b' * 90} |",
                 "<table>\n<tr><th>a</th><th>b</th></tr>\n<tr><td rowspan=\"2\">c</td><td>d</td></tr>\n<tr><td>" + "e f " * 50 + "</td></tr>\n</table>"]
        for _ in range(400):
            _check(_document("\n\n".join(pick.choices(parts, k=pick.randint(1, 12)))), pick.choice((40, 90, 200, 1000)))


class TestHeadings:
    def test_each_chunk_begins_with_its_headings(self):
        text = ("word " * 30).strip()
        result = _document(f"# A\n\n## B\n\n{text}\n\n{text}\n\n## C\n\n{text}")

        assert [(chunk.text, chunk.path) for chunk in result.chunks(200)] == [
            (f"# A\n## B\n\n{text}", ("A", "B")), (f"# A\n## B\n\n{text}", ("A", "B")), (f"# A\n## C\n\n{text}", ("A", "C"))]

    def test_the_path_is_what_all_of_it_stands_under(self):
        assert [chunk.path for chunk in _document("# A\n\n## B\n\nb\n\n## C\n\nc").chunks()] == [("A",)]

    def test_a_heading_goes_with_what_is_under_it(self):
        """It is not left at the end of the chunk before."""
        first, second = _document(f"# A\n\n{'a ' * 90}\n\n# B\n\n{'b ' * 40}").chunks(200)

        assert "# B" not in first.text
        assert second.text.startswith("# B\n\nb")

    def test_a_heading_at_the_foot_of_a_page_goes_over_the_next(self):
        result = ConversionResult(DocumentFormat.PDF, "<!-- Page 1 -->\n\none\n\n# A\n\n<!-- Page 2 -->\n\ntwo", [
            Section(SectionKind.PAGE, 1, "one\n\n# A"), Section(SectionKind.PAGE, 2, "two")])

        assert [(chunk.text, chunk.section_kind, chunk.section_index) for chunk in result.chunks()] == [
            ("one", SectionKind.PAGE, 1), ("# A\n\ntwo", SectionKind.PAGE, 2)]

    def test_headings_with_nothing_under_them_are_kept(self):
        assert [chunk.text for chunk in _document("# A\n\n# B\n\ntext\n\n# C").chunks()] == ["# A\n\n# B\n\ntext", "# C"]

    def test_headings_one_after_another_are_together(self):
        assert [chunk.text for chunk in _check(_document("\n\n".join(f"# Part {n}" for n in range(20))), 60)][:1] == [
            "# Part 0\n\n# Part 1\n\n# Part 2\n\n# Part 3\n\n# Part 4\n\n# Part 5"]

    def test_a_slide_with_a_title_and_a_picture_is_a_chunk(self):
        result = ConversionResult(DocumentFormat.PPTX, "## Slide 1: Our plan\n\n[Image]\n\n## Slide 2\n\n[Image]", [
            Section(SectionKind.SLIDE, 1, "[Image]", "Our plan"), Section(SectionKind.SLIDE, 2, "[Image]")])

        assert [chunk.text for chunk in result.chunks()] == ["## Slide 1: Our plan\n\n[Image]"]

    def test_a_heading_begins_a_new_chunk_once_one_is_half_full(self):
        result = _document(f"# A\n\n{'a ' * 60}\n\n# B\n\nb\n\n# C\n\n{'c ' * 20}")

        assert [chunk.path for chunk in result.chunks(230)] == [("A",), ()]
        assert len(result.chunks(300)) == 1

    def test_a_title_that_reads_like_the_number_of_a_slide(self):
        assert [chunk.text for chunk in _document("# Plan\n\n## Sheet 1\n\n## Slide 4").chunks()] == ["# Plan\n\n## Sheet 1\n\n## Slide 4"]

    def test_headings_take_at_most_a_third(self):
        """The outermost are left out, and then are in a chunk of their own."""
        chunks = _check(_document(f"# {'a' * 50}\n\n## B\n\n{'word ' * 40}"), 100)

        assert chunks[0].text == f"# {'a' * 50}"
        assert all(chunk.text.startswith("# a") for chunk in _document(f"# {'a' * 28}\n\n{'word ' * 60}").chunks(100))
        assert _document(f"# {'a' * 25}\n\n## {'b' * 12}\n\ntext").chunks(100)[0].text.startswith("# ")
        assert all(chunk.text.startswith("## b") for chunk in _document(f"# {'a' * 25}\n\n## {'b' * 12}\n\n{'word ' * 60}").chunks(100)[1:])
        assert all(chunk.text.startswith("## B\n\nword") and chunk.path == ("a" * 50, "B") for chunk in chunks[1:])


class TestTables:
    def test_each_piece_has_the_header(self):
        result = _document(f"# T\n\n{_HEADER}\n{_rows(40)}")
        chunks = _check(result, 300)

        assert len(chunks) > 2
        assert all(chunk.text.startswith(f"# T\n\n{_HEADER}\n| Team ") for chunk in chunks)
        assert "\n".join(line for chunk in chunks for line in chunk.text.split("\n")[4:]) == _rows(40)

    def test_what_is_above_a_long_table_stays_with_its_beginning(self):
        assert _document(f"(unit: won)\n\n{_HEADER}\n{_rows(40)}").chunks(300)[0].text.startswith(f"(unit: won)\n\n{_HEADER}\n| Team 0 ")

    def test_a_row_too_long_is_cut_in_its_cells_under_its_name(self):
        chunks = _check(_document(f"{_HEADER}\n| Team 1 | {'one two ' * 40}| 5 |"), 200)

        assert len(chunks) > 2
        assert all(chunk.text.startswith(f"{_HEADER}\n| Team 1 | ") for chunk in chunks)
        assert all("one two" in chunk.text for chunk in chunks[:-1])

    def test_a_header_there_is_no_room_for_is_written_once(self):
        """Also where it would have fitted without the row that comes first."""
        for header, size in (("name " * 20, 120), ("n " * 20, 100)):
            chunks = _check(_document(f"| {header}| b |\n| --- | --- |\n| {'z ' * 80}| w |\n| x | y |"), size)
            assert header.split()[0] in chunks[0].text

    def test_html_pieces_are_whole_tables(self):
        body = "".join(f'<tr><td rowspan="2">Team {n}</td><td>a{n}</td><td><table><tr><td>in</td></tr></table></td></tr>\n<tr><td>b{n}</td><td>2</td></tr>\n'
                       for n in range(20))
        header = '<tr><th rowspan="2">Name</th><th colspan="2">Budget</th></tr>\n<tr><td>x</td><td>y</td></tr>\n'
        chunks = _check(_document(f"<table>\n{header}{body}</table>"), 400)

        assert len(chunks) > 3
        for chunk in chunks:
            assert chunk.text.startswith(f"<table>\n{header}<tr><td") and chunk.text.endswith("</tr>\n</table>")
            assert len(re.findall(r"<(?:table|tr|t[dh])\b", chunk.text)) == len(re.findall(r"</(?:table|tr|t[dh])>", chunk.text))

    def test_a_cell_over_rows_of_two_pieces_is_in_both(self):
        """So the cells after it stay in their columns."""
        rows = "".join(f"<tr><td>{'item ' * 8}{n}</td></tr>\n" for n in range(1, 8))
        text = f'<table>\n<tr><th>Team</th><th>Item</th></tr>\n<tr><td rowspan="8">Sales</td><td>item 0</td></tr>\n{rows}</table>'
        chunks = _check(_document(text), 250)

        assert len(chunks) > 2
        for chunk in chunks:
            assert re.search(r'<td(?: rowspan="\d+")?>Sales</td><td>item', chunk.text.split("\n")[2])

    def test_every_value_stays_in_its_row_and_column(self):
        """Also where a cell of the header reaches below it: the name of a person stood beside the work of another."""
        pick = random.Random(5)
        for _ in range(300):
            columns, rows = pick.randint(2, 5), pick.randint(8, 25)
            taken: set[tuple[int, int]] = set()
            lines = []
            for row in range(rows):
                line = ""
                column = 0
                while column < columns:
                    if (row, column) in taken:
                        column += 1
                        continue
                    down, across = pick.choice((1, 1, 1, 2, 3, 6)), pick.choice((1, 1, 1, 2))
                    down = min(down, rows - row)
                    if column + across > columns or (row, column + across - 1) in taken:
                        across = 1
                    taken |= {(row + y, column + x) for y in range(down) for x in range(across)}
                    tag = "th" if not row else "td"
                    line += (f"<{tag}" + (f' rowspan="{down}"' if down > 1 else "") + (f' colspan="{across}"' if across > 1 else "")
                             + f">v{row}.{column}</{tag}>")
                    column += across
                lines.append(f"<tr>{line}</tr>")
            text = "<table>\n" + "\n".join(lines) + "\n</table>"
            whole = _grid(text)
            chunks = _check(_document(text), 420)
            assert len(chunks) > 1 or len(text) <= 420
            for chunk in chunks:
                assert all(not line or line in whole for line in _grid(chunk.text))

    def test_the_header_comes_back_after_a_row_there_was_no_room_for(self):
        """One long first row took the header from all the pieces after it."""
        header = f"| {'name ' * 24}| b |\n| --- | --- |"
        chunks = _check(_document(f"{header}\n| {'z ' * 160}| w |\n" + "| x | y |\n" * 40 + "| x | y |"), 310)

        assert chunks[0].text.startswith(header)
        assert all(chunk.text.startswith(header) for chunk in chunks if "| x | y |" in chunk.text)

    def test_the_caption_goes_with_its_table(self):
        table = f"{_HEADER}\n{_rows(30)}"
        chunks = _check(_document(f"# A\n\n{'word ' * 60}.\n\nTable 1: Teams\n\n{table}"), 900)

        assert [chunk.text.split("\n\n", 1)[1][:15] for chunk in chunks] == ["word word word ", "Table 1: Teams\n"]
        assert chunks[1].text == f"# A\n\nTable 1: Teams\n\n{table}"

    def test_a_caption_under_headings_with_nothing_under_them(self):
        """The table does not fit with all of that: the caption stays with them, is not taken over for ever, and is over the table too."""
        chunks = _check(_document(f"# {'a' * 30}\n\n# {'b' * 30}\n\nTable 1\n\n{_HEADER}\n{_rows(5)}"), 200)

        assert [chunk.text.count("Table 1") for chunk in chunks] == [1, 1]

    @pytest.mark.parametrize("table", [f"{_HEADER}\n{_rows(40)}", "<table>\n<tr><th>Team</th><th>Sum</th></tr>\n" + "\n".join(
        f"<tr><td>Team {n}</td><td>{n * 7}</td></tr>" for n in range(40)) + "\n</table>"])
    def test_each_part_of_a_table_has_its_caption(self, table: str):
        """The unit of the numbers was in the first part alone."""
        chunks = _check(_document(f"# A\n\n{'word ' * 40}.\n\nTable 1: Teams\n\n(unit: won)\n\n{table}\n\nThe end."), 400)
        parts = [chunk for chunk in chunks if "Team " in chunk.text]

        assert len(parts) > 2 and "Table 1" not in chunks[0].text
        assert all(chunk.text.startswith(f"# A\n\nTable 1: Teams\n\n(unit: won)\n\n{table[:8]}") for chunk in parts)
        assert [chunk.text.count("(unit: won)") for chunk in parts] == [1] * len(parts)

    def test_the_parts_of_a_row_have_the_caption_too(self):
        chunks = _check(_document(f"(unit: won)\n\n{_HEADER}\n| Team 1 | {'one two ' * 80}| 5 |"), 200)

        assert len(chunks) > 3 and all(chunk.text.startswith(f"(unit: won)\n\n{_HEADER}\n| Team 1 |") for chunk in chunks)

    def test_a_table_that_fits_only_without_its_caption_is_cut(self):
        table = f"{_HEADER}\n{_rows(20)}"
        chunks = _check(_document(f"{'word ' * 60}.\n\nTable 1: Teams\n\n{table}"), len(table) + 5)

        assert len(chunks) == 3 and all(chunk.text.startswith("Table 1: Teams\n\n") for chunk in chunks[1:])

    @pytest.mark.parametrize("above", ["229", "45 %", "- 12 -", "\u00a5355,025", "---", "\u2022", "[Image]", "![logo](a.png)", "one line\nand another", "a long sentence of the text over it " * 2,
                                       "Table 1\n\n# Next", "Table 1\n\n```\ncode\n```"])
    def test_what_is_no_caption_is_not_written_again(self, above: str):
        chunks = _check(_document(f"{above}\n\n{_HEADER}\n{_rows(40)}"), 400)

        assert len(chunks) > 2 and all(chunk.text.startswith((_HEADER, f"# Next\n\n{_HEADER}")) for chunk in chunks[1:])

    def test_only_a_line_in_brackets_brings_the_one_above_it(self):
        chunks = _check(_document(f"Some words.\n\nTable 1: Teams\n\n{_HEADER}\n{_rows(40)}"), 400)

        assert len(chunks) > 2 and all(chunk.text.startswith("Table 1: Teams\n\n") for chunk in chunks[1:])

    @pytest.mark.parametrize("unit", ["(unit: won)", "[won]", "**(won)**", "\uff08\u5358\u4f4d\uff1a\u5186\uff09", "\uff1c\u5186\uff1e", "(%)"])
    def test_a_unit_brings_the_name_above_it(self, unit: str):
        chunks = _check(_document(f"2. Teams\n\n{unit}\n\n{_HEADER}\n{_rows(40)}"), 400)

        assert len(chunks) > 2 and all(chunk.text.startswith(f"2. Teams\n\n{unit}\n\n") for chunk in chunks)

    @pytest.mark.parametrize(("above", "line"), [
        ("- Rescues rose by a tenth", "(unit: won)"), ("Rescues rose by a tenth", "\u3010Rescues\u3011"), ("229", "(unit: won)"),
        ("Rescues", "[a](http://x)"), ("Rescues", "%")])
    def test_what_is_not_brought_by_the_line_under_it(self, above: str, line: str):
        chunks = _check(_document(f"{above}\n\n{line}\n\n{_HEADER}\n{_rows(40)}"), 400)

        assert len(chunks) > 2 and all(chunk.text.startswith(f"{line}\n\n{_HEADER}") for chunk in chunks[1:])

    def test_a_caption_with_headings_above_it_goes_with_them(self):
        """Where the first row does not fit under them any more."""
        text = f"{'word ' * 30}.\n\n# A\n\n(unit: won)\n\n{_HEADER}\n| {'z ' * 110}| 1 | 2 |\n{_rows(20)}"
        chunks = _check(_document(text), 400)

        assert "(unit" not in chunks[0].text and "# A" not in chunks[0].text
        assert all(chunk.text.startswith(f"# A\n\n(unit: won)\n\n{_HEADER}") for chunk in chunks[1:])
        assert text[chunks[1].start:].startswith("(unit: won)")

    def test_a_heading_with_nothing_under_it_is_not_lost_with_the_caption(self):
        text = f"{'word ' * 30}.\n\n# Alone\n\n# B\n\n(unit: won)\n\n{_HEADER}\n| {'z ' * 110}| 1 | 2 |\n{_rows(20)}"

        assert any("# Alone" in chunk.text for chunk in _check(_document(text), 400))

    def test_the_blank_line_between_the_two_lines_counts(self):
        for length, both in ((37, True), (38, False)):
            chunks = _check(_document(f"{'x' * length}\n\n(unit: won)\n\n{_HEADER}\n{_rows(40)}"), 400)
            assert all(("xxx" in chunk.text) is both for chunk in chunks[1:])

    def test_a_line_of_an_eighth_of_a_chunk_is_a_caption_and_a_longer_one_is_not(self):
        for length, count in ((50, 0), (51, 1)):
            chunks = _check(_document(f"{'x' * length}\n\n{_HEADER}\n{_rows(40)}"), 400)
            assert sum("xxx" not in chunk.text for chunk in chunks[1:]) == count * (len(chunks) - 1)

    def test_the_two_lines_take_no_more_than_one_may(self):
        chunks = _check(_document(f"{'name ' * 8}\n\n(unit: won)\n\n{_HEADER}\n{_rows(40)}"), 400)

        assert len(chunks) > 2 and all(chunk.text.startswith("(unit: won)\n\n") for chunk in chunks[1:])

    def test_the_caption_on_another_page_is_not_of_the_table(self):
        pages = ["(unit: won)", f"{_HEADER}\n{_rows(40)}"]
        result = ConversionResult(DocumentFormat.PDF, "\n\n".join(f"<!-- Page {n} -->\n\n{page}" for n, page in enumerate(pages, 1)),
                                  [Section(SectionKind.PAGE, n, page) for n, page in enumerate(pages, 1)])

        assert sum("(unit: won)" in chunk.text for chunk in _check(result, 400)) == 1

    @pytest.mark.parametrize("rows", range(1, 30))
    def test_a_table_of_any_length_has_its_caption(self, rows: int):
        for before in (0, 10, 30, 60):
            chunks = _check(_document(f"# A\n\n{'word ' * before}.\n\n(unit: won)\n\n{_HEADER}\n{_rows(rows)}"), 400)
            assert all("(unit: won)" in chunk.text for chunk in chunks if "Team " in chunk.text)

    def test_tall_cells_do_not_multiply_the_text(self):
        tall = "".join(f'<td rowspan="61">{str(n) * 100}</td>' for n in range(9))
        rows = "\n".join(f"<tr><td>v{n}</td></tr>" for n in range(60))
        text = f"<table>\n<tr>{tall}<td>w</td></tr>\n{rows}\n</table>"

        assert len("".join(chunk.text for chunk in _check(_document(text), 1000))) < 4 * len(text)

    def test_a_row_written_as_text_has_its_own_cells_only(self):
        """Those of rows above that reach over it are in the pieces of their row."""
        tall = "".join(f'<td rowspan="4">tall{n}</td>' for n in range(8))
        rows = "\n".join(f"<tr><td>{f'low{n} ' * 50}</td></tr>" for n in range(3))
        chunks = _check(_document(f"<table>\n<tr>{tall}<td>w</td></tr>\n{rows}\n</table>"), 120)

        assert not any("tall" in chunk.text and "low" in chunk.text for chunk in chunks)

    def test_a_table_in_a_cell_that_is_cut_becomes_lines(self):
        inner = "<table><tr><td>a</td><td>1</td></tr>" + "<tr><td>bb</td><td>22</td></tr>" * 20 + "</table>"
        chunks = _check(_document(f"<table>\n<tr><td>x</td><td>{inner}</td></tr>\n</table>"), 150)

        assert chunks[0].text.startswith("<table>\n<tr><td>x</td><td>a 1<br>bb 22<br>bb 22")
        assert all(chunk.text.count("<table>") == 1 for chunk in chunks)

    def test_a_cell_is_not_cut_at_an_escaped_bar(self):
        chunks = _check(_document(f"| a | c |\n| --- | --- |\n| {'x ' * 40}\\| y | 2 |"), 70)

        assert all(len(re.findall(r"(?<!\\)\|", line)) == 3 for chunk in chunks for line in chunk.text.split("\n"))

    def test_backslashes(self):
        chunks = _check(_document("\\" * 1001), 100)

        assert len(chunks) == 11
        assert all(len(chunk.text) % 2 == 0 for chunk in chunks[:-1])


class TestPlaces:
    def test_the_content_is_from_there(self):
        """And from nowhere else: the words of each piece, each written once in the document."""
        words = iter(f"w{number}" for number in range(10_000))
        prose = " ".join(next(words) for _ in range(90))
        bars = f"| {next(words)} | {next(words)} |\n| --- | --- |\n" + "\n".join(f"| {next(words)} | {next(words)} |" for _ in range(40))
        tags = "<table>\n" + "\n".join(f"<tr><td>{next(words)}</td><td>{next(words)}</td></tr>" for _ in range(30)) + "\n</table>"
        code = "```\n" + "\n".join(next(words) for _ in range(60)) + "\n```"
        result = _document("\n\n".join((prose, bars, tags, code)))
        header = set(re.findall(r"w\d+", bars.split("\n")[0]))
        chunks = _check(result, 200)

        assert len(chunks) > 12
        assert all(one.end <= other.start for one, other in zip(chunks, chunks[1:], strict=False))
        for chunk in chunks:
            assert set(re.findall(r"w\d+", result.text[chunk.start:chunk.end])) == set(re.findall(r"w\d+", chunk.text)) - (
                header if chunk.start > result.text.index(bars) else set())


    def test_parts_of_one_row_have_its_place(self):
        text = f"{_HEADER}\n| a | 1 | 2 |\n| {'long ' * 60}| 3 | 4 |\n| {'more ' * 60}| 5 | 6 |"
        rows = [(text.index("| long"), text.index("\n| more")), (text.index("| more"), len(text))]
        chunks = _check(_document(text), 150)

        assert chunks[0].end == rows[0][0] - 1
        assert {(chunk.start, chunk.end) for chunk in chunks[1:]} == set(rows)

        first, *others = _check(_document(f"{_HEADER}\n| {'long ' * 60}| 3 | 4 |"), 150)
        assert first.start == 0
        assert {chunk.start for chunk in others} == {len(_HEADER) + 1}


class TestText:
    def test_cut_after_a_sentence(self):
        chunks = _document("One two three four. " * 20).chunks(100)

        assert all(chunk.text.endswith("four.") for chunk in chunks)

    def test_cut_after_a_korean_or_japanese_sentence(self):
        assert all(chunk.text.endswith("。") for chunk in _document("これは文です。" * 40).chunks(50))

    def test_the_lines_of_a_pdf_are_no_ends(self):
        """They end where the page did. Items of a list do."""
        text = "One two three four\nfive six. Seven eight\nnine ten. " * 12
        items = "- one two three four\n- five six seven\n" * 12

        assert all(chunk.text.endswith(".") for chunk in _check(_document(text.strip(), DocumentFormat.PDF), 100))
        assert all(chunk.text.startswith("- ") for chunk in _check(_document(items.strip(), DocumentFormat.PDF), 100))

    @pytest.mark.parametrize("unit", ["<br>", "&lt;", "e\u0301", "\u1112\u1161\u11ab", "\U0001f469\u200d\U0001f680", "\\*"])
    def test_not_cut_inside_what_is_one(self, unit):
        for size in range(40, 48):
            for chunk in _check(_document(f"x{unit * 80}"), size):
                assert not chunk.text.removeprefix("x").replace(unit, "")

    def test_code_is_fenced_in_each_piece(self):
        chunks = _check(_document("```\n" + "x = 1\n\n    y = 2\n" * 40 + "```"), 120)

        assert all(re.fullmatch(r"```\n[^`]+\n```", chunk.text) for chunk in chunks)

    def test_code_cut_at_the_limit_is_fenced_too(self):
        result = _html("<pre>" + "x = 1\n" * 60 + "</pre>", max_chars=200)

        assert result.exceeded
        assert all(re.fullmatch(r"```\n[^`]+\n```", chunk.text) for chunk in result.chunks(80))

    def test_every_cut_of_a_table_is_in_chunks(self):
        page = ("<p>a</p><table><tr><th colspan=2>Budget</th></tr>"
                + "<tr><td>c</td><td><table><tr><th colspan=2>x</th></tr><tr><td>3</td><td>4</td></tr></table></td></tr>" * 4 + "</table>")
        whole = _html(page).text
        assert "<table>" in whole
        for limit in range(1, len(whole)):
            _check(_html(page, max_chars=limit), 100)


class TestLength:
    def test_another_measure(self):
        def words(text: str) -> int:
            return len(re.findall(r"\w+|[^\w\s]", text))

        chunks = _check(_document(f"# A\n\n{'one two three. ' * 100}\n\n{_HEADER}\n{_rows(40)}"), 60, words)

        assert min(words(chunk.text) for chunk in chunks[:-1]) > 30

    def test_a_measure_that_is_a_fraction(self):
        chunks = _document(f"# A\n\n{'word ' * 600}\n\n{_HEADER}\n{_rows(90)}").chunks(100, length=lambda text: len(text) / 4)

        assert 300 < max(len(chunk.text) for chunk in chunks) <= 400

    @pytest.mark.parametrize("size", [1, 2, 5])
    def test_a_size_nothing_fits_in_ends(self, size):
        result = _document(f"# A\n\ntext of some words\n\n{_HEADER}\n{_rows(3)}\n\n```\ncode\n```\n\n<table>\n<tr><td>a</td></tr>\n</table>")

        assert result.chunks(size)

    def test_a_text_that_was_replaced(self):
        result = replace(_document("# A\n\ntext"), text="# B\n\nother")

        assert [(chunk.text, chunk.path) for chunk in result.chunks()] == [("# B\n\nother", ("B",))]


@pytest.mark.timing
class TestTime:
    @pytest.mark.parametrize("part", [
        "a", "word ", "\n", "# a\n\n", "## a\n\n### b\n\n", ".", "!\"", " ", "<br>", "\\", "| a | b |\n", "|", "> ", "```\n", "<tr><td>a</td></tr>\n", "[Image]\n\n"])
    @pytest.mark.parametrize("frame", ["{}", "| a | b |\n| --- | --- |\n| {} | c |", "<table>\n<tr><td>{}</td></tr>\n</table>",
                                       "<table>\n<tr>" + '<td rowspan="999">t</td>' * 300 + "</tr>\n{}</table>",
                                       "<table>\n<tr><td rowspan=\"9999\">a</td><td>b</td></tr>\n{}</table>"])
    @pytest.mark.parametrize("length", [len, lambda text: text.count("a") + len(text) // 3 + 1], ids=["characters", "counted"])
    def test_linear(self, part, frame, length):
        small, large = (_document(frame.format(part * (size // len(part)))) for size in (30_000, 240_000))

        assert fastest(lambda: large.chunks(300, length=length)) < 8 * 3 * fastest(lambda: small.chunks(300, length=length)) + 0.1

    @pytest.mark.parametrize("line", ["1234567890", "(", "[", "*", "![", "[Image", "\uff08 "])
    def test_a_long_line_above_a_table(self, line: str):
        """The question whether it is a number tried each of its digits as the first."""
        def table(count: int) -> ConversionResult:
            return _document(f"{line * (count // len(line))} won\n\n{_HEADER}\n{_rows(3)}")

        for size in (300, 10 ** 7):
            small, large = table(20_000), table(160_000)
            assert fastest(lambda: large.chunks(size)) < 8 * 3 * fastest(lambda: small.chunks(size)) + 0.1

    def test_many_tall_cells(self):
        """Each row would have been written with all the cells that reach over it."""
        def table(count: int) -> ConversionResult:
            rows = "<tr><td>b</td></tr>\n" * count
            return _document(f"<table>\n<tr>{f'<td rowspan={chr(34)}{count + 1}{chr(34)}>t</td>' * count}</tr>\n{rows}</table>")

        small, large = table(500), table(4000)
        assert fastest(lambda: large.chunks(300)) < 8 * 3 * fastest(lambda: small.chunks(300)) + 0.1
