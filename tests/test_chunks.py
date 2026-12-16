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

    def test_headings_take_at_most_a_third(self):
        """The outermost are left out, and then are in a chunk of their own."""
        chunks = _check(_document(f"# {'a' * 50}\n\n## B\n\n{'word ' * 40}"), 100)

        assert chunks[0].text == f"# {'a' * 50}"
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

    def test_a_cell_is_not_cut_at_an_escaped_bar(self):
        chunks = _check(_document(f"| a | c |\n| --- | --- |\n| {'x ' * 40}\\| y | 2 |"), 70)

        assert all(len(re.findall(r"(?<!\\)\|", line)) == 3 for chunk in chunks for line in chunk.text.split("\n"))

    def test_backslashes(self):
        chunks = _check(_document("\\" * 1001), 100)

        assert len(chunks) == 11
        assert all(len(chunk.text) % 2 == 0 for chunk in chunks[:-1])


class TestText:
    def test_cut_after_a_sentence(self):
        chunks = _document("One two three four. " * 20).chunks(100)

        assert all(chunk.text.endswith("four.") for chunk in chunks)

    def test_cut_after_a_korean_or_japanese_sentence(self):
        assert all(chunk.text.endswith("。") for chunk in _document("これは文です。" * 40).chunks(50))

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
                                       "<table>\n<tr><td rowspan=\"9999\">a</td><td>b</td></tr>\n{}</table>"])
    @pytest.mark.parametrize("length", [len, lambda text: text.count("a") + len(text) // 3 + 1], ids=["characters", "counted"])
    def test_linear(self, part, frame, length):
        small, large = (_document(frame.format(part * (size // len(part)))) for size in (30_000, 240_000))

        assert fastest(lambda: large.chunks(300, length=length)) < 8 * 3 * fastest(lambda: small.chunks(300, length=length)) + 0.1
