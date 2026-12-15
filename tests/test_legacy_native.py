"""Word 97-2003 read in Python when LibreOffice is not installed (`legacy.extract_doc_natively`, `_doc_binary`)."""

import struct

import pytest

from opendockit import ConvertOptions, convert
from opendockit.exceptions import UnsupportedFormatError
from opendockit.extractors import legacy
from tests.builder import doc_bytes, ole_container


@pytest.fixture(autouse=True)
def _no_libreoffice(monkeypatch):
    monkeypatch.setattr(legacy, "find_soffice", lambda: None)
    monkeypatch.setattr(legacy, "_run_soffice", lambda *args: pytest.fail("LibreOffice must not be started"))


_REPORT = [("Annual report", 1, "para"), ("The figures\x02 of the year.", 0, "para"), ("Results", 2, "para"),
           ("Region", 0, "cell"), ("Sales", 0, "cell"), ("", 0, "row"), ("North", 0, "cell"), ("150", 0, "cell"), ("", 0, "row"),
           ("After the table.", 0, "para")]


class TestWordDocuments:
    def test_headings_paragraphs_tables_and_notes(self):
        result = convert(doc_bytes(_REPORT, footnotes=("Audited figures.",)), "report.doc")

        assert result.text == ("# Annual report\n\nThe figures[^1] of the year.\n\n## Results\n\n| Region | Sales |\n"
                               "| --- | --- |\n| North | 150 |\n\nAfter the table.\n\n[^1]: Audited figures.")
        assert result.warnings == [legacy.NATIVE_WARNING]

    def test_a_field_is_shown_by_its_result(self):
        text = convert(doc_bytes([("Page \x13 PAGE \\* MERGEFORMAT \x143\x15 of the report", 0, "para")]), "a.doc").text

        assert text == "Page 3 of the report"

    def test_a_field_without_a_result_shows_nothing(self):
        text = convert(doc_bytes([("Before\x13 TC \"entry\" \x15 after", 0, "para")]), "a.doc").text

        assert text == "Before after"

    def test_marks_of_pictures_go_and_line_breaks_stay(self):
        text = convert(doc_bytes([("A picture \x01here\x0bnext line", 0, "para")]), "a.doc").text

        assert text == "A picture here\nnext line"

    def test_a_cell_of_several_paragraphs_is_one_cell(self):
        rows = [("First line", 0, "in"), ("second line", 0, "cell"), ("Other", 0, "cell"), ("", 0, "row")]
        text = convert(doc_bytes(rows), "a.doc").text

        assert "| First line<br>second line | Other |" in text

    def test_word_6_text(self):
        text = convert(doc_bytes([("Plain old text", 0, "para"), ("Second", 0, "para")], word6=True), "a.doc").text

        assert text == "Plain old text\n\nSecond"

    def test_libreoffice_is_used_when_it_is_installed(self, monkeypatch):
        monkeypatch.setattr(legacy, "find_soffice", lambda: "/usr/bin/soffice")
        monkeypatch.setattr(legacy, "_run_soffice", lambda *args: (_ for _ in ()).throw(legacy.ProgramNotStarted()))

        with pytest.raises(UnsupportedFormatError, match="could not be started|LibreOffice"):
            convert(doc_bytes(_REPORT), "a.doc")


class TestHostileDocuments:
    def test_a_file_the_reader_cannot_read_gets_the_install_advice(self):
        data = ole_container({"WordDocument": b"\xec\xa5" + bytes(40), "1Table": b""})

        with pytest.raises(UnsupportedFormatError, match="save the file as DOCX"):
            convert(data, "a.doc")

    def test_a_negative_size_in_the_piece_table_ends(self):
        """A Prc entry of negative size walked back over the stream for ever."""
        data = bytearray(doc_bytes(_REPORT))
        good = doc_bytes(_REPORT)
        # put a Prc entry of size -3 before the piece table: the reader refuses the file instead of looping
        index = good.find(b"\x02\x10\x00\x00\x00")
        assert index > 0
        data[index:index + 3] = b"\x01\xfd\xff"
        with pytest.raises(UnsupportedFormatError):
            convert(bytes(data), "a.doc")

    @pytest.mark.timing
    def test_counts_far_beyond_the_streams_take_no_time(self):
        """A FIB that states millions of characters and a bin table of millions of pages reads what is there."""
        import time

        data = bytearray(doc_bytes(_REPORT))
        lw = 32 + 2 + 28 + 2
        start = data.find(b"\xec\xa5\xc1\x00")
        struct.pack_into("<i", data, start + lw + 12, 2_000_000_000)
        started = time.perf_counter()
        try:
            convert(bytes(data), "a.doc")
        except UnsupportedFormatError:
            pass

        assert time.perf_counter() - started < 5


class TestWhatTheReviewFound:
    def test_rows_whose_marks_keep_their_properties_in_the_data_stream(self):
        """A wide table's row marks hold their TTP in the Data stream (sprmPHugePapx): every row joined into one."""
        rows = [("A", 0, "cell"), ("B", 0, "cell"), ("", 0, "row"), ("C", 0, "cell"), ("D", 0, "cell"), ("", 0, "row")]
        text = convert(doc_bytes(rows, huge_rows=True), "a.doc").text

        assert text == "| A | B |\n| --- | --- |\n| C | D |"

    def test_notes_with_a_mark_typed_by_the_author(self):
        # a brief with seven notes marked `*` lost all of them and kept the stars in its text
        paragraphs = [("The rule\x02 holds.\x02 A third\x02 point.", 0, "para"), ("After * a star.", 0, "para")]
        document = doc_bytes(paragraphs, footnotes=("Typed star.", "Automatic.", "A dagger."), note_marks={0: "*", 2: "\u2020"})

        text = convert(document, "a.doc", ConvertOptions(keep_emphasis=False)).text

        assert "The rule[^1] holds.[^2] A third[^3] point." in text
        assert "After * a star." in text
        assert "[^1]: Typed star." in text
        assert "[^2]: Automatic." in text
        assert "[^3]: A dagger." in text

    def test_a_sign_repeated_before_the_reference_is_the_mark_with_it(self):
        # the one real note marked `**`: the reference is at its second star
        document = bytearray(doc_bytes([("It matters.*\x02 Next.", 0, "para")], footnotes=("* Two stars.",), note_marks={0: "*"}))
        at = bytes(document).index(b"* * Two stars.")
        document[at:at + 14] = b"**  Two stars."

        text = convert(bytes(document), "a.doc").text

        assert "It matters.[^1] Next." in text
        assert "[^1]: Two stars." in text

    @pytest.mark.parametrize(("mark", "written", "note"), [
        # only the first character of a mark of letters or of several signs is taken: the rest could be the next word
        ("*See", "See above.[^1]See also Smith.", "[^1]: See also Jones."),
        ("1.", "See above.[^1]. also Smith.", "[^1]: . also Jones."),
    ])
    def test_a_mark_of_several_characters_loses_only_its_first(self, mark, written, note):
        document = doc_bytes([("See above.\x02 also Smith.", 0, "para")], footnotes=("also Jones.",), note_marks={0: mark})

        text = convert(document, "a.doc").text

        assert written in text
        assert note in text

    def test_a_typed_mark_that_does_not_stand_before_its_note_is_left(self):
        document = bytearray(doc_bytes([("The rule\x02 holds.", 0, "para")], footnotes=("Typed star.",), note_marks={0: "*"}))
        at = bytes(document).index(b"* Typed star.")
        document[at:at + 1] = b"+"

        text = convert(bytes(document), "a.doc").text

        assert "The rule* holds." in text
        assert "[^" not in text

    def test_a_typed_mark_in_a_file_that_says_it_is_longer_than_it_is(self):
        # the count of characters the file states was trusted: a damaged file main read was refused
        document = bytearray(doc_bytes([("The rule\x02 holds.", 0, "para")], footnotes=("Typed star.",), note_marks={0: "*"}))
        fib = bytes(document).index(b"\xec\xa5\xc1\x00")  # the WordDocument stream in its container
        struct.pack_into("<i", document, fib + 32 + 2 + 28 + 2 + 3 * 4, 1000)  # ccpText

        assert "The rule" in convert(bytes(document), "a.doc").text

    def test_a_character_beyond_the_basic_plane_keeps_the_rows_and_notes_in_place(self):
        """A surrogate pair is two CPs: read as one character, every later place moved by one."""
        paragraphs = [("Name \U00020000 here\x02 too", 0, "para"), ("A", 0, "cell"), ("B", 0, "cell"), ("", 0, "row"),
                      ("C", 0, "cell"), ("D", 0, "cell"), ("", 0, "row")]
        text = convert(doc_bytes(paragraphs, utf16=True, footnotes=("Note.",)), "a.doc").text

        assert text.startswith("Name \U00020000 here[^1] too\n\n| A | B |\n| --- | --- |\n| C | D |")

    def test_pieces_over_the_same_cps_are_read_once(self):
        from opendockit.extractors._doc_binary import _pieces

        count = 4
        cps = [0, 100, 0, 100, 0]
        table = (b"\x02" + struct.pack("<I", (count + 1) * 4 + count * 8) + struct.pack(f"<{count + 1}I", *cps)
                 + b"".join(struct.pack("<HIH", 0, 0x40000000 | 0x800, 0) for _ in range(count)))

        assert _pieces(table, (0, len(table))) == [(0, 100, 0x400, True)]

    def test_a_line_starting_with_a_mark_stays_text(self):
        text = convert(doc_bytes([("# not a heading", 0, "para"), ("> not a quote", 0, "para")]), "a.doc").text

        assert text == "\\# not a heading\n\n\\> not a quote"

    def test_word_6_text_in_the_code_page_of_its_language(self):
        data = doc_bytes([("한글 문서", 0, "para")], word6=True, lid=0x0412, encoding="cp949")

        assert convert(data, "a.doc").text == "한글 문서"

    def test_an_instruction_over_a_paragraph_mark_stays_hidden(self):
        paragraphs = [("Before \x13 IF a = b \"yes", 0, "para"), ("still instruction\" \x14result\x15 after", 0, "para")]

        assert convert(doc_bytes(paragraphs), "a.doc").text == "Before\n\nresult after"

    def test_a_field_that_never_closes_hides_three_paragraphs_at_most(self):
        paragraphs = [("Start \x13 BROKEN", 0, "para"), *[(f"line {index}", 0, "para") for index in range(6)]]

        assert "line 5" in convert(doc_bytes(paragraphs), "a.doc").text

    def test_a_byte_windows_1252_leaves_undefined_is_itself(self):
        text = convert(doc_bytes([("Price 100\x81euro", 0, "para")], encoding="latin-1"), "a.doc").text

        assert text == "Price 100\x81euro" or "�" not in text


class TestWhatTheSecondReviewFound:
    def test_a_heading_style_over_a_line_break_is_text(self):
        """A paragraph in a heading style that breaks its line is body text (as in DOCX): its second line cannot start
        a heading or a quote."""
        text = convert(doc_bytes([("Title\x0b# Injected\x0b> quote", 1, "para")]), "a.doc").text

        assert text == "Title\n\\# Injected\n\\> quote"

    def test_pieces_over_the_same_bytes_read_no_more_than_the_stream(self):
        from opendockit.extractors._doc_binary import _text

        word = b"x" * 1000
        pieces = [(index * 1000, (index + 1) * 1000, 0, True) for index in range(500)]
        characters, offsets = _text(word, pieces, 500_000)

        assert len(characters) <= len(word) and len(offsets) == len(characters)

    def test_word_6_pieces_over_the_same_bytes_join_no_more_than_its_text(self):
        """A fast-saved Word 6 file: its pieces are joined only until its text is complete."""
        import tracemalloc

        data = bytearray(doc_bytes([("short text", 0, "para")], word6=True))
        start = data.find(b"\xdc\xa5")
        count = 1500
        table = (b"\x02" + struct.pack("<I", (count + 1) * 4 + count * 8)
                 + struct.pack(f"<{count + 1}I", *[index * 40000 for index in range(count + 1)])
                 + b"".join(struct.pack("<HIH", 0, 0x400, 0) for _ in range(count)))
        word_end = len(data)
        struct.pack_into("<H", data, start + 10, 0x0004)
        # the piece table at the end of the WordDocument stream is not where this container keeps it: built afresh
        word = bytes(data[start:start + 0x400]) + b"short text\r" + bytes(0x200)
        word = bytearray(word)
        struct.pack_into("<II", word, 0x160, len(word), len(table))
        word = bytes(word) + table
        from opendockit.extractors._doc_binary import read_word6

        tracemalloc.start()
        content = read_word6(word)
        peak = tracemalloc.get_traced_memory()[1]
        tracemalloc.stop()

        assert "short text" in content.paragraphs[0].text and peak < 20_000_000
        assert word_end

    def test_a_field_in_a_footnote_over_a_paragraph_mark_stays_hidden(self):
        note = 'a \x13 HYPERLINK "http://x" \\l\r more_instr \x14result\x15 end'
        text = convert(doc_bytes([("See\x02 this.", 0, "para")], footnotes=(note,)), "a.doc").text

        assert text.endswith("[^1]: a result end")


class TestHyperlinks:
    """The result of a HYPERLINK field is a link to the address its instruction names (`_doc_binary._shown_text`)."""

    @staticmethod
    def _text(*paragraphs: tuple[str, int, str], options: ConvertOptions | None = None, **kwargs) -> str:
        return convert(doc_bytes(list(paragraphs), **kwargs), "a.doc", options or ConvertOptions()).text

    def test_the_result_of_a_hyperlink_field_is_a_link(self):
        """Of 254 public government documents 62 hold such fields, 239 in all: each was its text alone."""
        text = self._text(('See \x13 HYPERLINK "http://www.ed.gov/pubs/" \x14the list of publications\x15 for more.', 0, "para"))

        assert text == "See [the list of publications](http://www.ed.gov/pubs/) for more."

    def test_a_bookmark_of_the_address_is_its_fragment_and_a_bookmark_alone_is_no_link(self):
        text = self._text(('\x13 HYPERLINK "http://example.org/a" \\l "part2" \x14Part two\x15 and '
                           '\x13 HYPERLINK \\l "intro" \x14the introduction\x15', 0, "para"))

        assert text == "[Part two](http://example.org/a#part2) and the introduction"

    @pytest.mark.parametrize("address", ["javascript:alert(1)", "file:///etc/passwd", "C:\\\\reports\\\\a.doc"])
    def test_an_address_that_is_not_kept_leaves_the_text(self, address):
        assert self._text((f'\x13 HYPERLINK "{address}" \x14the report\x15', 0, "para")) == "the report"

    def test_a_link_in_a_cell_in_a_heading_and_in_a_note(self):
        link = '\x13 HYPERLINK "http://example.org/x" \x14here\x15'
        text = self._text((f"Title {link}", 1, "para"), (f"Cell {link}", 0, "cell"), ("Other", 0, "cell"), ("", 0, "row"),
                          ("Text\x02", 0, "para"), footnotes=(f"Note {link}",))

        assert "# Title [here](http://example.org/x)" in text
        assert "| Cell [here](http://example.org/x) | Other |" in text
        assert "Note [here](http://example.org/x)" in text

    def test_links_are_text_when_they_are_not_kept(self):
        text = self._text(('\x13 HYPERLINK "http://example.org/x" \x14here\x15', 0, "para"), options=ConvertOptions(keep_links=False))

        assert text == "here"

    def test_a_field_inside_the_result_is_shown_by_its_result_in_the_link(self):
        text = self._text(('\x13 HYPERLINK "http://example.org/x" \x14page \x13 PAGE \x147\x15 of it\x15', 0, "para"))

        assert text == "[page 7 of it](http://example.org/x)"

    def test_a_hyperlink_inside_another_field_is_text(self):
        text = self._text(('\x13 REF a \x14see \x13 HYPERLINK "http://example.org/x" \x14here\x15 now\x15', 0, "para"))

        assert text == "see here now"

    def test_a_link_that_runs_over_a_paragraph_mark_is_text(self):
        text = self._text(('\x13 HYPERLINK "http://example.org/x" \x14first', 0, "para"), ("second\x15 after", 0, "para"))

        assert text == "first\n\nsecond after"

    def test_the_text_of_a_document_cannot_forge_a_link(self):
        """The control characters between which a link is written (`_inline`) are no text of a document."""
        text = self._text(("click \x12here\x13http://evil.example/\x14 now \x0f\x10\x11", 0, "para"), word6=True)

        assert "evil.example" not in text or "](" not in text
        assert not any(ord(char) < 0x20 and char not in "\n\t" for char in text)

    def test_text_that_would_close_the_link_is_escaped(self):
        text = self._text(('\x13 HYPERLINK "http://example.org/x" \x14a](http://evil.example) [b\x15', 0, "para"))

        assert "(http://example.org/x)" in text and "](http://evil.example)" not in text.replace("\\]", "")

    def test_an_instruction_of_any_length_is_read_once(self):
        long = "x" * 6_000
        text = self._text((f'\x13 HYPERLINK "http://example.org/{long}" \x14here\x15', 0, "para"))

        assert text == "here"  # the address is cut with the instruction: no link to half an address

    def test_an_address_without_quotes_cut_with_its_instruction_is_no_link_either(self):
        text = self._text((f'\x13 HYPERLINK http://example.org/{"x" * 6_000} \x14here\x15 and '
                           f'\x13 HYPERLINK {" " * 4_070}http://example.org/abc.exe?real=1 \x14there\x15', 0, "para"))

        assert text == "here and there"

    @pytest.mark.parametrize("result", ["", "\x01", " \x0b "])
    def test_a_link_that_shows_nothing_is_nothing(self, result):
        """A linked picture, an empty result: the marks of the link made a heading of nothing ('##') and an empty note."""
        link = f'\x13 HYPERLINK "http://example.org/x" \x14{result}\x15'
        text = self._text(("Before", 0, "para"), (link, 2, "para"), ("After\x02", 0, "para"), footnotes=(link,))

        assert text == "Before\n\nAfter[^1]"

    @pytest.mark.parametrize("result", ["Chapter one\x0b", "\x0bChapter one", " Chapter one \x0c"])
    def test_a_line_break_at_the_end_of_a_linked_heading_is_outside_the_link(self, result):
        link = f'\x13 HYPERLINK "http://example.org/x" \x14{result}\x15'

        assert self._text((link, 1, "para")) == "# [Chapter one](http://example.org/x)"
        assert self._text((link, 1, "para"), options=ConvertOptions(keep_links=False)) == "# Chapter one"

    def test_a_heading_is_as_long_as_its_text_not_as_its_address(self):
        link = f'\x13 HYPERLINK "http://example.org/{"a" * 300}" \x14Chapter one\x15'

        assert self._text((link, 1, "para")).startswith("# [Chapter one](http://example.org/aaa")

    def test_a_mark_of_a_link_inside_the_result_is_no_text(self):
        """0x12 opens a link between the temporary marks: in the text of a document it is a control character."""
        text = self._text(('\x13 HYPERLINK "http://example.org/x" \x14he\x12re\x0f\x10\x11\x15', 0, "para"))

        assert text == "[here](http://example.org/x)"

    def test_an_address_with_a_space_in_its_host_is_no_link(self):
        """'http:// www.nps.gov/volunteer' in a real document: written as 'http://%20www…' it led nowhere."""
        text = self._text(('\x13 HYPERLINK "http:// www.example.org/volunteer" \x14www.example.org/volunteer\x15 '
                           '\x13 HYPERLINK "http://example.org/my file.pdf" \x14file\x15', 0, "para"))

        assert text == "www.example.org/volunteer [file](http://example.org/my%20file.pdf)"

    def test_links_in_cells_headings_and_notes_are_text_when_they_are_not_kept(self):
        link = '\x13 HYPERLINK "http://example.org/x" \x14here\x15'
        text = self._text((f"Title {link}", 1, "para"), (f"Cell {link}", 0, "cell"), ("Other", 0, "cell"), ("", 0, "row"),
                          ("Text\x02", 0, "para"), footnotes=(f"Note {link}",), options=ConvertOptions(keep_links=False))

        assert "example.org" not in text and "# Title here" in text and "| Cell here | Other |" in text and "Note here" in text

    def test_a_field_inside_the_instruction_makes_no_link(self):
        text = self._text(('\x13 HYPERLINK "http://example.org/\x13 REF a \x14b\x15" \x14here\x15', 0, "para"))

        assert text == "here"

    def test_a_result_of_control_characters_alone_is_no_link(self):
        text = self._text(('a \x13 HYPERLINK "http://example.org/x" \x14\x03\x04\x15 b', 0, "para"))

        assert "](" not in text and "example.org" not in text


def _sprm(code: int, value: int) -> bytes:
    return struct.pack("<HB", code, value)


_BOLD, _ITALIC, _STRUCK, _SCRIPT, _NAMED = 0x0835, 0x0836, 0x0837, 0x2A48, 0x4A30
_NO_BASE = 0x0FFF


def _looks(text: str, *runs: tuple[str, bytes]) -> tuple[tuple[int, int, bytes], ...]:
    """The runs of `text` that hold each of the words given, with its sprms."""
    return tuple((text.index(word), text.index(word) + len(word), sprms) for word, sprms in runs)


def _formatted(text: str, *runs: tuple[str, bytes], options: ConvertOptions | None = None, **document) -> str:
    return convert(doc_bytes([(text, document.pop("istd", 0), "para")], looks=_looks(text, *runs), **document), "a.doc",
                   options or ConvertOptions()).text


class TestCharacterFormatting:
    """Pinned for docs/decisions/legacy-office.md: bold, italic, strike-through and scripts of the native .doc reader."""

    def test_bold_italic_struck_and_scripts(self):
        text = _formatted("A bold word, an italic one, both at once, a struck one, x2 and H2O.",
                          ("bold", _sprm(_BOLD, 1)), ("italic", _sprm(_ITALIC, 1)),
                          ("both at once", _sprm(_BOLD, 1) + _sprm(_ITALIC, 1)), ("struck", _sprm(_STRUCK, 1)),
                          ("2 and", _sprm(_SCRIPT, 1)), ("2O", _sprm(_SCRIPT, 2)))

        assert text == "A **bold** word, an *italic* one, ***both at once***, a ~~struck~~ one, x^{2 and} H_{2O}."

    def test_a_double_strike_is_struck(self):
        assert _formatted("An old price.", ("old", _sprm(0x2A53, 1))) == "An ~~old~~ price."

    def test_runs_of_one_look_side_by_side_are_one_span(self):
        text = "Three bold words here."
        document = doc_bytes([(text, 0, "para")], looks=((6, 10, _sprm(_BOLD, 1)), (10, 16, _sprm(_BOLD, 1))))

        assert convert(document, "a.doc").text == "Three **bold words** here."

    def test_a_run_that_is_the_opposite_of_its_style(self):
        # 0x81: bold where the style is not, plain where the style is bold
        opposite = _sprm(_BOLD, 0x81)
        bold_style = {1: (1, _NO_BASE, _sprm(_BOLD, 1), 0)}

        assert _formatted("A word in it.", ("word", opposite)) == "A **word** in it."
        assert _formatted("Label. The rest of it.", ("The rest of it.", opposite), istd=1, styles=(0, 0),
                          style_looks=bold_style) == "Label. The rest of it."

    def test_the_style_a_style_is_based_on_counts(self):
        styles = {1: (1, _NO_BASE, _sprm(_BOLD, 1), 0), 2: (1, 1, b"", 0)}

        assert _formatted("Label. The rest.", ("The rest.", _sprm(_BOLD, 0x81)), istd=2, styles=(0, 0, 0),
                          style_looks=styles) == "Label. The rest."

    def test_what_the_style_of_the_paragraph_gives_is_no_stress(self):
        # as in DOCX: a caption style that is bold says what the paragraph is
        bold_style = {1: (1, _NO_BASE, _sprm(_BOLD, 1), 0)}

        assert _formatted("Figure 1. A caption with one word set apart.", ("word", _sprm(_ITALIC, 1)), istd=1, styles=(0, 0),
                          style_looks=bold_style) == "Figure 1. A caption with one *word* set apart."

    def test_a_run_as_its_style_has_it_sets_nothing(self):
        bold_style = {1: (1, _NO_BASE, _sprm(_BOLD, 1), 0)}

        assert _formatted("A word in it.", ("word", _sprm(_BOLD, 0x80)), istd=1, styles=(0, 0),
                          style_looks=bold_style) == "A word in it."

    def test_strong_and_emphasis_are_the_character_styles_followed(self):
        styles = {1: (2, _NO_BASE, _sprm(_BOLD, 1), 87), 2: (2, _NO_BASE, _sprm(_ITALIC, 1), 88),
                  3: (2, _NO_BASE, _sprm(_BOLD, 1), 0)}
        named = [struct.pack("<HH", _NAMED, istd) for istd in (0, 1, 2, 3)]

        text = _formatted("A strong word, a stressed one and a styled one.", ("strong", named[1]), ("stressed", named[2]),
                          ("styled", named[3]), styles=(0, 0, 0, 0), style_looks=styles)

        assert text == "A **strong** word, a *stressed* one and a styled one."

    def test_a_run_turns_off_what_strong_gives(self):
        styles = {1: (2, _NO_BASE, _sprm(_BOLD, 1), 87)}
        run = struct.pack("<HH", _NAMED, 1) + _sprm(_BOLD, 0)

        assert _formatted("A strong word.", ("strong", run), styles=(0, 0), style_looks=styles) == "A strong word."

    def test_text_of_two_bytes_a_character(self):
        text = "가격은 굵게 쓴다"

        assert _formatted(text, ("굵게", _sprm(_BOLD, 1)), utf16=True) == "가격은 **굵게** 쓴다"

    def test_a_paragraph_bold_from_end_to_end_is_not_marked(self):
        # the rule of every format (inline-formatting.md): it is how the block is styled
        text = "All of this is bold."

        assert _formatted(text, (text, _sprm(_BOLD, 1))) == text

    def test_a_run_over_two_paragraphs_marks_its_part_of_each(self):
        document = doc_bytes([("First with an end", 0, "para"), ("and a start of the second.", 0, "para")],
                             looks=((14, 23, _sprm(_BOLD, 1)),))

        assert convert(document, "a.doc").text == "First with an **end**\n\n**and a** start of the second."

    def test_cells_and_notes(self):
        paragraphs = [("See the note\x02 here.", 0, "para"), ("Name", 0, "cell"), ("A big value", 0, "cell"), ("", 0, "row")]
        note = "\x02 A note with a stress."
        main = sum(len(text) + 1 for text, _, _ in paragraphs)
        looks = ((paragraphs[0][0].index("note"), paragraphs[0][0].index("note") + 4, _sprm(_ITALIC, 1)),
                 (27, 30, _sprm(_BOLD, 1)), (main + note.index("stress"), main + note.index("stress") + 6, _sprm(_BOLD, 1)))

        text = convert(doc_bytes(paragraphs, footnotes=("A note with a stress.",), looks=looks), "a.doc").text

        assert text == ("See the *note*[^1] here.\n\n| Name | A **big** value |\n| --- | --- |\n\n"
                        "[^1]: A note with a **stress**.")

    def test_a_note_is_read_against_the_style_of_its_paragraph(self):
        # the note text style is bold here, and all of the note but its first words is set back: nothing is stressed
        note = "Label. The rest of the note."
        paragraph = "Text\x02."
        start = len(paragraph) + 1 + 2 + note.index("The rest")
        document = doc_bytes([(paragraph, 0, "para")], footnotes=(note,), styles=(0, 0), footnote_istd=1,
                             style_looks={1: (1, _NO_BASE, _sprm(_BOLD, 1), 0)},
                             looks=((start, start + len("The rest of the note."), _sprm(_BOLD, 0x81)),))

        assert convert(document, "a.doc").text == "Text[^1].\n\n[^1]: Label. The rest of the note."

    def test_a_heading_is_not_emphasized_and_keeps_its_scripts(self):
        text = _formatted("The E=mc2 chapter", ("E=mc", _sprm(_BOLD, 1)), ("2", _sprm(_SCRIPT, 1)), istd=1)

        assert text == "# The E=mc^2 chapter"

    def test_emphasis_that_is_not_kept(self):
        text = _formatted("A bold word and a struck one.", ("bold", _sprm(_BOLD, 1)), ("struck", _sprm(_STRUCK, 1)),
                          options=ConvertOptions(keep_emphasis=False))

        assert text == "A bold word and a ~~struck~~ one."

    def test_a_link_inside_bold_and_bold_inside_a_link(self):
        text = "See \x13 HYPERLINK \"http://example.org/\" \x14the whole page\x15 now."

        assert _formatted(text, ("the whole page\x15 now", _sprm(_BOLD, 1))) == "See [**the whole page**](http://example.org/) **now**."
        assert _formatted(text, ("whole", _sprm(_BOLD, 1))) == "See [the **whole** page](http://example.org/) now."

    def test_an_instruction_is_not_marked(self):
        text = "Page \x13 PAGE \x143\x15 of it."

        assert _formatted(text, ("\x13 PAGE \x143", _sprm(_BOLD, 1))) == "Page **3** of it."

    def test_the_text_of_a_document_cannot_forge_a_mark(self):
        text = "A \x0ebold\x0f and \x10italic\x11, \x05struck\x06, \x02up\x03 \x04down\x03 word."

        assert _formatted(text, ("word", _sprm(_ITALIC, 1))) == "A\nbold and italic, struck, up down *word*."


def _streams(document: bytes) -> tuple[bytearray, bytearray]:
    """The WordDocument and table streams of a built document, to change and put together again."""
    import io

    import olefile

    ole = olefile.OleFileIO(io.BytesIO(document))
    return bytearray(ole.openstream("WordDocument").read()), bytearray(ole.openstream("1Table").read())


class TestWhatTheReviewOfTheLooksFound:
    def test_a_text_box_is_read_against_the_style_of_its_paragraph(self):
        # a caption style that is bold, and all of the caption but its label set back: the label was plain and the rest bold
        box = "Figure 1. What the figure shows, with a term in it."
        start = len("Text.") + 1
        looks = ((start + box.index("What"), start + len(box), _sprm(_BOLD, 0x81)),
                 (start + box.index("term"), start + box.index("term") + 4, _sprm(_BOLD, 0x81) + _sprm(_ITALIC, 1)))
        document = doc_bytes([("Text.", 0, "para")], boxes=((box, 1),), styles=(0, 0),
                             style_looks={1: (1, _NO_BASE, _sprm(_BOLD, 1), 0)}, looks=looks)

        assert convert(document, "a.doc").text == "Text.\n\nFigure 1. What the figure shows, with a *term* in it."

    @pytest.mark.parametrize("look", [_sprm(_SCRIPT, 1), _sprm(_STRUCK, 1), _sprm(_BOLD, 1)])
    def test_a_heading_is_as_long_as_its_text_not_as_its_marks(self, look):
        title = ("The chapter " + "and words " * 12)[:119] + "x"
        text = _formatted(title, ("chapter", look), istd=1)

        assert text.startswith("# The ") and "\n" not in text

    def test_a_paragraph_with_a_piece_from_elsewhere_in_its_middle(self):
        """A file saved fast after text was typed into a paragraph: the piece in the middle lies after the rest in the
        stream, and its bold was not looked for between the first and the last character of the paragraph."""
        first, middle, last = "A plain start, ", "INSERTED ", "then the end."
        marked = len(first + last) + 1
        document = doc_bytes([(first + last, 0, "para"), (middle, 0, "para")],
                             looks=((marked, marked + len("INSERTED"), _sprm(_BOLD, 1)),))
        word, table = _streams(document)
        pieces = [(len(first), 0x400), (len(middle), 0x400 + marked), (len(last) + 1, 0x400 + len(first))]
        cps = [0]
        for size, _ in pieces:
            cps.append(cps[-1] + size)
        plc = struct.pack(f"<{len(cps)}I", *cps) + b"".join(struct.pack("<HIH", 0, at * 2 | 0x40000000, 0) for _, at in pieces)
        struct.pack_into("<II", word, 154 + 33 * 8, len(table), len(plc) + 5)
        struct.pack_into("<i", word, 64 + 12, cps[-1])
        table += b"\x02" + struct.pack("<I", len(plc)) + plc

        text = convert(ole_container({"WordDocument": bytes(word), "1Table": bytes(table)}), "a.doc").text

        assert text == "A plain start, **INSERTED** then the end."

    def test_a_run_that_ends_inside_a_character_of_two_units_keeps_it(self):
        text = "go\U0001f600 and more"
        document = doc_bytes([(text, 0, "para")], utf16=True, looks=((0, 3, _sprm(_BOLD, 1)),))

        assert convert(document, "a.doc").text == "**go\U0001f600** and more"

    def test_text_after_the_last_paragraph_mark_is_formatted_too(self):
        text = "Last with a bold word"
        word, table = _streams(doc_bytes([("First one.", 0, "para"), (text, 0, "para")],
                                         looks=((11 + text.index("bold"), 11 + text.index("bold") + 4, _sprm(_BOLD, 1)),)))
        struct.pack_into("<i", word, 64 + 12, 11 + len(text))  # the count of the characters, one short of the mark

        document = ole_container({"WordDocument": bytes(word), "1Table": bytes(table)})

        assert convert(document, "a.doc").text == "First one.\n\nLast with a **bold** word"

    def test_a_cell_in_a_heading_style_keeps_its_emphasis(self):
        paragraphs = [("A big value", 1, "cell"), ("Another one", 0, "cell"), ("", 0, "row")]
        text = convert(doc_bytes(paragraphs, looks=((2, 5, _sprm(_BOLD, 1)),)), "a.doc").text

        assert text.startswith("| A **big** value | Another one |")

    def test_the_last_word_of_a_run_on_a_property_counts(self):
        # set, then left as the style has it: nothing of the run's own
        bold_style = {1: (1, _NO_BASE, _sprm(_BOLD, 1), 0)}

        assert _formatted("A word in it.", ("word", _sprm(_BOLD, 1) + _sprm(_BOLD, 0x80)), istd=1, styles=(0, 0),
                          style_looks=bold_style) == "A word in it."

    def test_a_run_over_paragraphs_of_two_styles_is_read_against_each(self):
        document = doc_bytes([("A bold-styled end", 1, "para"), ("start of a plain one.", 0, "para")], styles=(0, 0),
                             style_looks={1: (1, _NO_BASE, _sprm(_BOLD, 1), 0)}, looks=((14, 23, _sprm(_BOLD, 0x81)),))

        assert convert(document, "a.doc").text == "A bold-styled end\n\n**start** of a plain one."


class TestHostileCharacterProperties:
    def test_a_page_named_many_times_is_read_once(self):
        from opendockit.extractors._doc_binary import _character_runs

        page = bytearray(512)
        struct.pack_into("<101I", page, 0, *range(0x400, 0x400 + 101))
        page[506:510] = bytes([3]) + _sprm(_BOLD, 1)
        for run in range(100):
            page[101 * 4 + run] = 253
        page[511] = 100
        times = 5000
        table = struct.pack(f"<{times + 1}I", *[0x400] * (times + 1)) + struct.pack(f"<{times}I", *[0] * times)

        assert len(_character_runs(bytes(page), table, (0, len(table)))) == 100

    def test_a_page_of_paragraphs_named_many_times_is_read_once(self):
        from opendockit.extractors._doc_binary import _paragraph_properties

        page = bytearray(512)
        struct.pack_into("<21I", page, 0, *range(0x400, 0x400 + 21))
        page[511] = 20
        times = 5000
        table = struct.pack(f"<{times + 1}I", *[0x400] * (times + 1)) + struct.pack(f"<{times}I", *[0] * times)

        assert len(_paragraph_properties(bytes(page), table, (0, len(table)))) == 20

    def _document(self, change) -> bytes:
        text = "A bold word in a paragraph."
        styles = {1: (1, 2, _sprm(_BOLD, 1), 0), 2: (1, 1, b"", 0)}
        document = bytearray(doc_bytes([(text, 1, "para")], styles=(0, 0, 0), style_looks=styles,
                                       looks=_looks(text, ("bold", _sprm(_BOLD, 0x81)))))
        change(document)
        return bytes(document)

    def test_styles_based_on_each_other_end(self):
        assert convert(self._document(lambda document: None), "a.doc").text == "A bold word in a paragraph."

    def test_a_page_of_runs_cut_or_overrun_reads_the_text(self):
        intact = self._document(lambda document: None)
        page = intact.index(_sprm(_BOLD, 0x81)) // 512 * 512

        def overrun(document: bytearray) -> None:
            document[page + 511] = 200  # more runs than the page holds

        def cut(document: bytearray) -> None:
            at = document.index(_sprm(_BOLD, 0x81))
            document[at - 1] = 250  # a size that runs past the page

        for change in (overrun, cut):
            assert "word in a paragraph." in convert(self._document(change), "a.doc").text

    def test_a_sprm_without_its_operand_ends_the_walk(self):
        from opendockit.extractors._doc_binary import _character_sprms

        assert _character_sprms(struct.pack("<H", _BOLD), 0, 2) == []
        assert _character_sprms(struct.pack("<HB", 0xC600, 9) + bytes(3), 0, 6) == []
        assert _character_sprms(_sprm(_ITALIC, 1) + struct.pack("<H", _BOLD), 0, 5) == [(_ITALIC, 1)]


_HIDDEN, _DELETED = 0x083C, 0x0800


class TestHiddenAndDeletedText:
    """Pinned for docs/decisions/legacy-office.md: hidden text and text deleted with the changes tracked are left out
    of the native .doc reader's text, as DOCX leaves out w:vanish and w:del."""

    @pytest.mark.parametrize("sprm", [_HIDDEN, _DELETED])
    @pytest.mark.parametrize("operand", [1, 0x81])
    def test_text_that_is_gone_is_not_written(self, sprm, operand):
        text = _formatted("The price is 100 120 euros.", ("100 ", _sprm(sprm, operand)))

        assert text == "The price is 120 euros."

    def test_text_that_says_it_is_shown_is_written(self):
        text = _formatted("The price is 100 euros.", ("100", _sprm(_HIDDEN, 0)), ("euros", _sprm(_DELETED, 0x80)))

        assert text == "The price is 100 euros."

    def test_text_shown_in_a_hidden_style_is_written_and_what_only_the_style_hides_is_too(self):
        # (hiding that a style alone gives is not followed, as in DOCX: only what a run says)
        text = _formatted("Shown and styled.", ("Shown", _sprm(_HIDDEN, 0x81)), istd=3, styles=(0, 0, 0, 0),
                          style_looks={3: (1, _NO_BASE, _sprm(_HIDDEN, 1), 0)})

        assert text == "Shown and styled."

    @pytest.mark.parametrize("run", [_sprm(_BOLD, 1), _sprm(_HIDDEN, 0x80), _sprm(_ITALIC, 1) + _sprm(_DELETED, 0x80)])
    @pytest.mark.parametrize("sprm", [_HIDDEN, _DELETED])
    def test_a_run_that_says_nothing_of_it_in_a_style_that_hides_is_written(self, sprm, run):
        text = _formatted("Shown and styled.", ("and", run), options=ConvertOptions(keep_emphasis=False), istd=3,
                          styles=(0, 0, 0, 0), style_looks={3: (1, _NO_BASE, _sprm(sprm, 1), 0)})

        assert text == "Shown and styled."

    def test_a_mark_in_a_style_that_deletes_joins_nothing_whatever_other_runs_say(self):
        paragraphs = [("One", 3, "para"), ("Two", 3, "para"), ("Three", 0, "para")]
        document = doc_bytes(paragraphs, styles=(0, 0, 0, 0), style_looks={3: (1, _NO_BASE, _sprm(_DELETED, 1), 0)},
                             looks=((7, 8, _sprm(_BOLD, 1)), (8, 9, _sprm(_DELETED, 0))))

        assert convert(document, "a.doc").text == "One\n\nTwo\n\nThree"

    def test_inserted_text_is_written(self):
        assert _formatted("An added word.", ("added ", _sprm(0x0801, 1))) == "An added word."

    def test_a_paragraph_with_nothing_to_run_on_into_is_what_it_was(self):
        paragraphs = [("Before", 1, "para"), ("A", 0, "cell"), ("B", 0, "cell"), ("", 0, "row"), ("Last", 2, "para")]
        document = doc_bytes(paragraphs, looks=((6, 7, _sprm(_DELETED, 1)), (16, 17, _sprm(_DELETED, 1))))

        assert convert(document, "a.doc").text == "# Before\n\n| A | B |\n| --- | --- |\n\n## Last"

    def test_the_look_of_what_is_left(self):
        text = _formatted("A bold gone word here.", ("bold", _sprm(_BOLD, 1)), ("gone ", _sprm(_BOLD, 1) + _sprm(_HIDDEN, 1)),
                          ("word", _sprm(_BOLD, 1)))

        assert text == "A **bold word** here."

    def test_a_paragraph_of_nothing_else_is_not_written(self):
        document = doc_bytes([("Kept.", 0, "para"), ("Deleted.", 0, "para"), ("Kept too.", 0, "para")],
                             looks=((6, 15, _sprm(_DELETED, 1)),))

        assert convert(document, "a.doc").text == "Kept.\n\nKept too."

    def test_a_paragraph_whose_mark_is_gone_runs_on_into_the_next(self):
        paragraphs = [("Threats: b", 2, "para"), ("biological ones.", 0, "para"), ("Next", 0, "para"), ("Last", 0, "para")]
        document = doc_bytes(paragraphs, looks=((10, 12, _sprm(_DELETED, 1)), (32, 33, _sprm(_HIDDEN, 1))))

        # (the paragraph is the one whose mark is left: body text here, not the heading of the first; a hidden mark
        # ends its paragraph all the same)
        assert convert(document, "a.doc").text == "Threats: biological ones.\n\nNext\n\nLast"

    def test_a_deleted_paragraph_between_two_tables_keeps_them_two(self):
        row = [("A", 0, "cell"), ("B", 0, "cell"), ("", 0, "row")]
        document = doc_bytes([*row, ("", 0, "para"), *row, ("x", 0, "para"), ("C", 0, "in"), ("D", 0, "cell"), ("E", 0, "cell"),
                              ("", 0, "row")], looks=((5, 6, _sprm(_DELETED, 1)), (11, 13, _sprm(_DELETED, 1)), (14, 15, _sprm(_DELETED, 1))))

        table = "| A | B |\n| --- | --- |"
        assert convert(document, "a.doc").text == f"{table}\n\n{table}\n\n| C<br>D | E |\n| --- | --- |"

    def test_the_mark_of_a_cell_that_is_gone_still_ends_the_cell_and_text_after_the_last_mark_is_kept(self):
        paragraphs = [("A", 0, "cell"), ("B", 0, "cell"), ("", 0, "row"), ("End", 0, "para")]
        document = doc_bytes(paragraphs, looks=((1, 2, _sprm(_DELETED, 1)), (9, 10, _sprm(_DELETED, 1))))

        assert convert(document, "a.doc").text == "| A | B |\n| --- | --- |\n\nEnd"

    def test_a_deleted_heading_and_a_cell(self):
        paragraphs = [("Old title", 1, "para"), ("Title", 1, "para"), ("A", 0, "cell"), ("old", 0, "cell"), ("", 0, "row"),
                      ("B", 0, "cell"), ("new", 0, "cell"), ("", 0, "row")]
        document = doc_bytes(paragraphs, looks=((0, 10, _sprm(_DELETED, 1)), (18, 21, _sprm(_HIDDEN, 1))))

        assert convert(document, "a.doc").text == "# Title\n\n| A | |\n| --- | --- |\n| B | new |"

    def test_a_link_whose_text_is_gone_and_a_hidden_instruction(self):
        text = "See \x13 HYPERLINK \"http://example.org/\" \x14the page\x15 and \x13 HYPERLINK \"http://example.com/\" \x14old\x15."
        first = text.index(" HYPERLINK")
        document = doc_bytes([(text, 0, "para")], looks=((first, text.index("\x14"), _sprm(_HIDDEN, 1)),
                                                         (text.index("old"), text.index("old") + 3, _sprm(_DELETED, 1))))

        assert convert(document, "a.doc").text == "See [the page](http://example.org/) and ."

    def test_in_a_note_and_a_text_box(self):
        note, box = "A note with old words.", "A box with old words."
        document = doc_bytes([("Text\x02.", 0, "para")], footnotes=(note,), boxes=((box, 0),),
                             looks=((9 + note.index("old"), 9 + note.index("words"), _sprm(_DELETED, 1)),
                                    (10 + len(note) + box.index("old"), 10 + len(note) + box.index("words"), _sprm(_HIDDEN, 1))))

        text = convert(document, "a.doc").text

        assert "A box with words." in text and "[^1]: A note with words." in text


def _symbol(font: int, number: int) -> bytes:
    return struct.pack("<HHH", 0x6A09, font, number)


_FONTS = ("Times New Roman", "Symbol", "Wingdings", "WP TypographicSymbols", "WP IconicSymbolsA", "WP MathA", "WP Greek Helve",
          "Wingdings 2", "WP Greek Century", "Monotype Sorts", "WP Greek Courier")


class TestSymbols:
    """Pinned for docs/decisions/legacy-office.md: a symbol of the native .doc reader is the character of its number in
    its font, not the `(` that stands in the text for it."""

    @staticmethod
    def _text(text: str, *symbols: bytes, **document) -> str:
        places = [place for place, char in enumerate(text) if char == "("][:len(symbols)]
        looks = tuple((place, place + 1, sprms) for place, sprms in zip(places, symbols, strict=True))
        return convert(doc_bytes([(text, 0, "para")], looks=looks, fonts=_FONTS, **document), "a.doc").text

    @pytest.mark.parametrize("utf16", [False, True])
    def test_symbols_of_symbol_and_wingdings(self, utf16):
        text = self._text("If x ( 3 (m (typed) then ( done.", _symbol(1, 0xF0B3), _symbol(1, 0xF06D), utf16=utf16)

        assert text == "If x ≥ 3 μm (typed) then ( done."
        assert self._text("( one, ( two", _symbol(2, 0xF06F), _symbol(2, 0xF0FC)) == "□ one, ✓ two"

    def test_the_symbols_of_wordperfect_that_real_documents_show(self):
        text = self._text("28 U.S.C. ( 158: the question(s (intent(, 1 ( 2 (F, 250 (m, a ( b.",
                          _symbol(3, 0x27), _symbol(3, 0x3D), _symbol(3, 0x41), _symbol(3, 0x40), _symbol(5, 0xF022),
                          _symbol(5, 0xF045), _symbol(6, 0xF03A), _symbol(3, 0x42))

        assert text == "28 U.S.C. § 158: the question’s “intent”, 1 ± 2 °F, 250 μm, a – b."
        text = self._text("Collier ( 8006, Norplant(, (raised( and you( (m (m",
                          _symbol(3, 0x26), _symbol(3, 0x37), _symbol(3, 0x3E), _symbol(3, 0x3D), _symbol(3, 0x43),
                          _symbol(8, 0x3A), _symbol(10, 0xF03A))

        assert text == "Collier ¶ 8006, Norplant®, ‘raised’ and you— μm μm"

    def test_the_faces_of_wingdings_and_the_marks_of_monotype_sorts(self):
        text = self._text("( ( ( done (, 0 ( 0", _symbol(2, 0xF04C), _symbol(2, 0xF04B), _symbol(2, 0x4A), _symbol(9, 0xF034),
                          _symbol(9, 0xF0D5))

        assert text == "☹ 😐 ☺ done ✓, 0 → 0"

    def test_the_extender_of_symbol_between_two_words_is_their_dash(self):
        assert self._text("the staff(either one", _symbol(1, 0xF0BE)) == "the staff—either one"
        assert self._text("the staff(either one", _symbol(1, 0xBE)) == "the staff—either one"

    @pytest.mark.parametrize("symbol", [_symbol(3, 0x3C), _symbol(4, 0xF091), _symbol(4, 0x41), _symbol(7, 0xF021),
                                        _symbol(99, 0xF0B3), _symbol(0, 0x01), _symbol(1, 0xD800), _symbol(0, 0x0D),
                                        _symbol(0, 0x07), _symbol(0, 0x13), _symbol(0, 0x2028), _symbol(0, 0x85),
                                        _symbol(0, 0xFFFF)])
    def test_a_symbol_no_character_is_known_for_is_not_written(self, symbol):
        # (a number of a WordPerfect font or of Wingdings 2 that names nothing here, a font that is not there, a control)
        assert self._text("A ( b.", symbol) == "A b."

    def test_a_symbol_takes_the_look_of_its_run_and_stands_in_a_link_a_cell_and_a_note(self):
        assert self._text("x ( y", _symbol(1, 0xF0B3) + _sprm(_BOLD, 1)) == "x **≥** y"
        link = "See \x13 HYPERLINK \"http://example.org/\" \x14a ( b\x15."
        assert self._text(link, _symbol(1, 0xF0B3)) == "See [a ≥ b](http://example.org/)."
        paragraphs = [("( 5", 0, "cell"), ("B\x02", 0, "cell"), ("", 0, "row")]
        note = "about ( 3"
        document = doc_bytes(paragraphs, footnotes=(note,), fonts=_FONTS,
                             looks=((0, 1, _symbol(1, 0xF0B3)), (10 + note.index("("), 11 + note.index("("), _symbol(1, 0xF0A3))))

        assert convert(document, "a.doc").text == "| ≥ 5 | B[^1] |\n| --- | --- |\n\n[^1]: about ≤ 3"

    def test_a_symbol_that_is_not_written_moves_nothing_after_it(self):
        # (the look of the characters and the place of a note are counted from the text as the stream holds it)
        text = "a ( b (c) d"
        document = doc_bytes([(text + "\x02", 0, "para")], footnotes=("note",), fonts=_FONTS,
                             looks=((2, 3, _symbol(4, 0xF091)), (6, 9, _sprm(_BOLD, 1))))

        assert convert(document, "a.doc").text == "a b **(c)** d[^1]\n\n[^1]: note"

    def test_a_long_run_of_symbols(self):
        document = doc_bytes([("(" * 200 + " end", 0, "para")], fonts=_FONTS, looks=((0, 200, _symbol(1, 0xF0B7)),))

        assert convert(document, "a.doc").text == "•" * 200 + " end"

    def test_runs_of_symbols_over_no_text_take_no_memory(self):
        import tracemalloc

        from opendockit.extractors import _doc_binary

        runs = [(start, start + 1_000_000, [(0x6A09, 0xF0B30001)]) for start in range(0, 2_000_000_000, 1_000_000)]
        offsets = list(range(40))
        tracemalloc.start()
        try:
            text = _doc_binary._with_symbols("a ( b" * 8, offsets, runs, b"", (0, 0))
            peak = tracemalloc.get_traced_memory()[1]
        finally:
            tracemalloc.stop()

        assert text == "a  b".replace("  ", " \x01 ") * 8 and peak < 1_000_000

    def test_a_run_of_symbols_is_each_of_them_and_only_the_place_of_a_symbol_is_changed(self):
        text = "((( and a(b"
        document = doc_bytes([(text, 0, "para")], fonts=_FONTS, looks=((0, 3, _symbol(1, 0xF0B7)), (8, 11, _symbol(1, 0xF0B3))))

        assert convert(document, "a.doc").text == "••• and a≥b"

    def test_a_font_table_that_is_cut_or_too_long(self):
        document = doc_bytes([("A ( b.", 0, "para")], fonts=_FONTS, looks=((2, 3, _symbol(1, 0xF0B3)),))
        word, table = _streams(document)
        at, size = struct.unpack_from("<II", word, 154 + 15 * 8)

        def text() -> str:
            return convert(ole_container({"WordDocument": bytes(word), "1Table": bytes(table)}), "a.doc").text

        struct.pack_into("<H", table, at, 0xFFFF)  # (a table of another shape)
        assert text() == "A b."
        struct.pack_into("<H", table, at, 60000)  # (more fonts than it holds: those it holds)
        assert text() == "A ≥ b."
        struct.pack_into("<I", word, 154 + 15 * 8 + 4, 3)  # (no room for a count)
        assert text() == "A b."
        struct.pack_into("<I", word, 154 + 15 * 8 + 4, len(table) + 100)  # (past the end of the stream)
        assert text() == "A b."
        # (cut inside the name of the second font, at an odd byte: the name is what is there of it, and names no font)
        struct.pack_into("<I", word, 154 + 15 * 8 + 4, 4 + 1 + 39 + len("Times New Roman\x00") * 2 + 1 + 39 + 5)
        assert text() == "A b."

    def test_no_more_fonts_are_read_than_a_document_has(self, monkeypatch):
        from opendockit.extractors import _doc_binary

        monkeypatch.setattr(_doc_binary, "_FONTS_MAX", 1)

        assert self._text("A ( b.", _symbol(1, 0xF0B3)) == "A b."


def _nine(*first: tuple) -> tuple[tuple, ...]:
    """The nine levels of a list definition: those given, then '%n.' in digits."""
    return tuple(first) + tuple((0, f"%{place}.", 1) for place in range(len(first) + 1, 10))


_DECIMAL, _UPPER_ROMAN, _LOWER_LETTER, _BULLET, _NO_NUMBER = 0, 1, 4, 23, 255
_OUTLINE = _nine((_DECIMAL, "%1.", 1), (_LOWER_LETTER, "%2)", 1), (_DECIMAL, "%1.%2.%3", 1))
_BULLETS = ((_BULLET, "•", 1),)


def _listed(paragraphs: list, items: dict, definitions: tuple = (_OUTLINE, _BULLETS), **document) -> str:
    paragraphs = [(text, 0, "para") if isinstance(text, str) else text for text in paragraphs]
    return convert(doc_bytes(paragraphs, items=items, list_definitions=definitions, **document), "a.doc").text


class TestLists:
    """Pinned for docs/decisions/legacy-office.md: the numbers and bullets of the lists of the native .doc reader."""

    def test_numbers_levels_and_bullets(self):
        text = _listed(["First", "Sub one", "Sub two", "Deep", "Second", "A point", "Another", "Plain", "Third"],
                       {0: (1, 0), 1: (1, 1), 2: (1, 1), 3: (1, 2), 4: (1, 0), 5: (2, 0), 6: (2, 0), 8: (1, 0)})

        assert text == ("1. First\n   - a) Sub one\n   - b) Sub two\n     - 1.b.1 Deep\n2. Second\n- A point\n- Another\n\n"
                        "Plain\n\n3. Third")

    def test_the_formats_of_the_numbers(self):
        definitions = (_nine((_UPPER_ROMAN, "%1.", 1), (2, "(%2)", 1), (3, "%3.", 4), (22, "%4.", 9)),)
        text = _listed(["One", "Two", "Small", "Capital", "Padded", "Padded on"],
                       {0: (1, 0), 1: (1, 0), 2: (1, 1), 3: (1, 2), 4: (1, 3), 5: (1, 3)}, definitions)

        # (an item that Markdown does not read as one is a paragraph, as in DOCX: `_lists.list_item_prefix`)
        assert text == "I. One\n\nII. Two\n\n  - (i) Small\n    - D. Capital\n      09. Padded\n      10. Padded on"

    def test_a_heading_takes_the_number_its_style_gives(self):
        text = _listed([("Scope", 1, "para"), "Text.", ("Terms", 1, "para"), ("Short terms", 2, "para")], {},
                       style_items={1: (1, 0), 2: (1, 1)})

        assert text == "# 1. Scope\n\nText.\n\n# 2. Terms\n\n## a) Short terms"

    def test_a_heading_in_a_bullet_list_is_its_title_alone(self):
        assert _listed([("Scope", 1, "para")], {0: (2, 0)}) == "# Scope"

    def test_the_level_of_the_paragraph_in_the_list_of_its_style(self):
        text = _listed([("Item", 3, "para"), ("Under it", 3, "para")], {1: (None, 1)}, styles=(0, 0, 0, 0),
                       style_items={3: (1, 0)})

        assert text == "1. Item\n   - a) Under it"

    def test_the_list_of_a_style_comes_from_the_style_it_is_based_on(self):
        text = _listed([("Item", 2, "para"), ("Next", 2, "para")], {}, styles=(0, 0, 0),
                       style_items={1: (1, 0)}, style_looks={2: (1, 1, b"", 0)})

        assert text == "1. Item\n2. Next"

    def test_a_paragraph_taken_out_of_the_list_of_its_style(self):
        text = _listed([("Item", 3, "para"), ("No item", 3, "para"), ("Next", 3, "para")], {1: (0, None)},
                       styles=(0, 0, 0, 0), style_items={3: (1, 0)})

        assert text == "1. Item\n\nNo item\n\n2. Next"

    @pytest.mark.parametrize("ilfo", [3, 2047, -5])
    def test_a_list_that_is_not_there_numbers_nothing(self, ilfo):
        assert _listed(["Item"], {0: (ilfo, 0)}) == "Item"

    def test_an_item_of_a_list_of_one_level_is_its_item_at_any_level(self):
        assert _listed(["Item", "Deeper"], {0: (2, 0), 1: (2, 3)}) == "- Item\n- Deeper"

    def test_a_level_past_the_ninth_is_the_ninth(self):
        definitions = (tuple((_DECIMAL, f"L{place}:%{place}", 1) for place in range(1, 10)),)

        assert _listed(["Item"], {0: (1, 200)}, definitions) == "- L9:1 Item"

    def test_bullets_below_the_first_level(self):
        definitions = (tuple((_BULLET, "o", 1) for _ in range(9)),)
        paragraphs = ["Top", "Under", ("Head", 0, "cell"), ("Cell", 0, "in"), ("In", 0, "in"), ("Deep", 0, "cell"), ("", 0, "row")]

        assert (_listed(paragraphs, {0: (1, 0), 1: (1, 1), 4: (1, 0), 5: (1, 2)}, definitions)
                == "- Top\n  - Under\n\n| Head | Cell<br>- In<br>└─ - Deep |\n| --- | --- |")

    def test_the_sprms_of_a_level_stand_before_its_number_text(self):
        definitions = (_nine((_DECIMAL, "%1.", 3, 0, 0, b"\x0a\x26\x00", b"\x35\x08\x01\x36\x08\x01"), (_LOWER_LETTER, "%2)", 1)),)

        assert _listed(["One", "Two"], {0: (1, 0), 1: (1, 1)}, definitions) == "3. One\n   - a) Two"

    def test_a_level_that_starts_again_only_after_a_level_above_the_one_over_it(self):
        definitions = (_nine((_DECIMAL, "%1.", 1), (_DECIMAL, "%2.", 1), (_DECIMAL, "%3.", 1, 0x08, 1)),)
        items = dict(enumerate([(1, 0), (1, 1), (1, 2), (1, 1), (1, 2), (1, 0), (1, 1), (1, 2)]))
        text = _listed(list("ABCDEFGH"), items, definitions)

        assert text == "1. A\n   1. B\n      1. C\n   2. D\n      2. E\n2. F\n   1. G\n      1. H"

    def test_a_list_that_starts_a_deeper_level_again_leaves_the_levels_above(self):
        lists = ((1, ()), (1, ((1, 5),)))
        text = _listed(list("ABCD"), {0: (1, 0), 1: (1, 1), 2: (2, 1), 3: (2, 0)}, lists=lists)

        assert text == "1. A\n   - a) B\n   - e) C\n2. D"

    def test_a_level_a_list_writes_anew_starts_where_the_definition_does_unless_it_says(self):
        anew = (_DECIMAL, "%1-", 5)
        for lists, expected in ((((1, ()), (1, ((0, None, anew),))), "1. A\n\n2- B"),
                                (((1, ((0, None, anew),)), (1, ())), "1- A\n\n2. B"),
                                (((1, ()), (1, ((0, 0, anew),))), "1. A\n\n5- B")):
            assert _listed(["A", "B"], {0: (1, 0), 1: (2, 0)}, lists=lists) == expected

    def test_a_digit_or_a_percent_sign_typed_into_the_number_text(self):
        definitions = (_nine((_DECIMAL, "%10", 1)), ((_DECIMAL, "100%", 1),))
        text = _listed(["A", "B", "C"], {0: (1, 0), 1: (1, 0), 2: (2, 0)}, definitions)

        assert text == "10 A\n\n20 B\n\n100% C"

    @pytest.mark.parametrize(("gone", "expected"), [(_sprm(0x083C, 1), "1. One\n2. Mark\n3. Two"),
                                                     (_sprm(0x083C, 0x81), "1. One\n2. Mark\n3. Two"),
                                                     (_sprm(0x0800, 0x81), "1. One\n2. MarkTwo")])
    def test_a_hidden_or_a_deleted_paragraph_is_no_item(self, gone, expected):
        document = doc_bytes([("One", 0, "para"), ("Gone", 0, "para"), ("Mark", 0, "para"), ("Two", 0, "para")],
                             items={0: (1, 0), 1: (1, 0), 2: (1, 0), 3: (1, 0)}, list_definitions=(_OUTLINE, _BULLETS),
                             looks=((4, 9, gone), (13, 14, gone)))

        # (a paragraph whose mark alone is hidden is an item; one whose mark is deleted runs on into the next)
        assert convert(document, "a.doc").text == expected

    def test_an_item_whose_text_is_deleted_and_whose_mark_is_not_still_counts(self):
        document = doc_bytes([("One", 0, "para"), ("Gone", 0, "para"), ("Three", 0, "para")],
                             items={0: (1, 0), 1: (1, 0), 2: (1, 0)}, list_definitions=(_OUTLINE, _BULLETS),
                             looks=((4, 8, _sprm(0x0800, 1)),))

        assert convert(document, "a.doc").text == "1. One\n3. Three"

    def test_a_number_text_is_text(self):
        definitions = (_nine((_DECIMAL, "# %1", 1), (_DECIMAL, "> %2", 1)), ((_DECIMAL, "%1.\n# In\rto\x0b\x13it", 1),))
        text = _listed(["A", "B", ("Title", 1, "para"), "C"], {0: (1, 0), 1: (1, 1), 2: (2, 0), 3: (2, 0)}, definitions)

        assert text == "\\# 1 A\n\n  - \\> 1 B\n\n# 1. # In to it Title\n\n2. # In to it C"

    def test_an_item_too_long_for_a_heading_is_written_as_an_item(self):
        long = "word " * 60
        text = _listed([(long, 1, "para"), (long, 2, "para"), (long, 1, "para")], {0: (1, 0), 1: (1, 1), 2: (2, 0)})

        assert text == f"1. {long.strip()}\n   - a) {long.strip()}\n- {long.strip()}"

    def test_lists_of_one_definition_count_on_and_a_list_that_starts_again_does(self):
        lists = ((1, ()), (1, ()), (1, ((0, 7),)))
        text = _listed(["One", "Two", "Three", "Seven", "Eight", "Nine"],
                       {0: (1, 0), 1: (1, 0), 2: (2, 0), 3: (3, 0), 4: (3, 0), 5: (1, 0)}, lists=lists)

        assert text == "1. One\n2. Two\n3. Three\n7. Seven\n8. Eight\n9. Nine"

    def test_a_list_that_replaces_a_level(self):
        lists = ((1, ()), (1, ((0, None, (_UPPER_ROMAN, "Part %1:", 1)),)))
        text = _listed(["One", "Two", "Three"], {0: (1, 0), 1: (2, 0), 2: (1, 0)}, lists=lists)

        assert text == "1. One\n\nPart II: Two\n\n3. Three"

    def test_an_item_of_no_text_counts_and_writes_nothing(self):
        assert _listed(["One", "", "Three"], {0: (1, 0), 1: (1, 0), 2: (1, 0)}) == "1. One\n3. Three"

    def test_a_level_without_a_number_is_a_paragraph(self):
        definitions = (_nine((_DECIMAL, "%1.", 1), (_NO_NUMBER, "", 1)),)

        assert _listed(["One", "About it", "Two"], {0: (1, 0), 1: (1, 1), 2: (1, 0)}, definitions) == "1. One\n\nAbout it\n\n2. Two"

    def test_a_deeper_level_starts_again_under_the_next_item_unless_it_never_does(self):
        definitions = (_nine((_DECIMAL, "%1.", 1), (_DECIMAL, "%1.%2.", 1)),
                       _nine((_DECIMAL, "Chapter %1", 1), (_DECIMAL, "Article %2", 1, 0x08, 0)))
        items = {0: (1, 0), 1: (1, 1), 2: (1, 0), 3: (1, 1), 4: (2, 0), 5: (2, 1), 6: (2, 0), 7: (2, 1)}
        text = _listed(["A", "B", "C", "D", "E", "F", "G", "H"], items, definitions)

        assert text == ("1. A\n   - 1.1. B\n2. C\n   - 2.1. D\n\nChapter 1 E\n\n  - Article 1 F\n\nChapter 2 G\n\n  - Article 2 H")

    def test_the_numbers_above_in_digits(self):
        definitions = (_nine((_UPPER_ROMAN, "%1.", 1), (_DECIMAL, "%1.%2", 1, 0x04)),)

        assert _listed(["A", "B", "C"], {0: (1, 0), 1: (1, 0), 2: (1, 1)}, definitions) == "I. A\n\nII. B\n\n  - 2.1 C"

    def test_items_in_a_cell(self):
        paragraphs = [("Steps", 0, "cell"), ("Open it", 0, "in"), ("Read it", 0, "in"), ("A point", 0, "cell"), ("", 0, "row")]
        text = _listed(paragraphs, {1: (1, 0), 2: (1, 1), 3: (2, 0)})

        assert text == "| Steps | 1. Open it<br>└ a) Read it<br>- A point |\n| --- | --- |"

    def test_what_a_paragraph_opens_with_is_its_text(self):
        text = _listed(["1. typed", "- typed", "# typed", "- an item"], {3: (1, 0)})

        assert text == "1. typed\n- typed\n\n\\# typed\n\n1. - an item"

    def test_an_item_keeps_its_emphasis_and_its_link(self):
        text = "A bold word and \x13 HYPERLINK \"http://example.org/\" \x14a page\x15."
        document = doc_bytes([(text, 0, "para")], items={0: (2, 0)}, list_definitions=(_OUTLINE, _BULLETS),
                             looks=_looks(text, ("bold", _sprm(_BOLD, 1))))

        assert convert(document, "a.doc").text == "- A **bold** word and [a page](http://example.org/)."


class TestSectionMarks:
    """Pinned for docs/decisions/legacy-office.md: the mark that ends a section (0x0C, named by the table of sections)
    ends the last paragraph of its section. It was read as a line break, like a page break typed into a paragraph, so a
    heading that opens a section was the second line of the paragraph before it."""

    @pytest.mark.parametrize("utf16", [False, True])
    def test_the_heading_that_opens_a_section_is_a_heading(self, utf16):
        document = doc_bytes([("Chapter one", 1, "para"), ("I would be happy to answer your questions.", 0, "section"),
                              ("Enforcement Strategies", 1, "para"), ("Body.", 0, "para")], utf16=utf16)

        assert convert(document, "a.doc").text == (
            "# Chapter one\n\nI would be happy to answer your questions.\n\n# Enforcement Strategies\n\nBody.")

    def test_the_last_paragraph_of_a_section_keeps_its_own_style_and_number(self):
        """The section mark is the mark of its paragraph: the heading level and the list of the run that holds it."""
        text = _listed(["One", ("Two", 0, "section"), ("Title", 1, "section"), "Three"], {0: (1, 0), 1: (1, 0), 3: (1, 0)})

        assert text == "1. One\n2. Two\n\n# Title\n\n3. Three"

    def test_a_section_mark_right_after_a_paragraph_is_no_paragraph_of_a_list(self):
        """A section mark on a line of its own is an empty paragraph with the properties of those around it: as a
        paragraph of the list it took a number, and the items after it were one too high."""
        text = _listed(["One", "Two", ("", 0, "section"), "Three"], {0: (1, 0), 1: (1, 0), 2: (1, 0), 3: (1, 0)})

        assert text == "1. One\n2. Two\n3. Three"

    @pytest.mark.parametrize("paragraphs", [
        ["One", "Two", ("\x0c", 0, "section"), "Three"],                   # a page break, then the section mark
        ["One", ("Two", 0, "section"), ("", 0, "section"), "Three"],       # two section marks back to back
    ])
    def test_a_section_mark_right_after_another_break_is_no_paragraph_of_a_list(self, paragraphs):
        """The same empty paragraph, reached by a page break or by the mark of the section before: LibreOffice numbers
        the item after it 3."""
        assert _listed(paragraphs, {0: (1, 0), 1: (1, 0), 2: (1, 0), 3: (1, 0)}) == "1. One\n2. Two\n3. Three"

    def test_a_page_break_typed_into_a_paragraph_stays_a_line_break(self):
        """The same character where the table of sections names no section end."""
        document = doc_bytes([("Before the break\x0cafter it", 0, "para"), ("Last of the section", 0, "section"),
                              ("Next\x0csection", 0, "para")])

        assert convert(document, "a.doc").text == "Before the break\nafter it\n\nLast of the section\n\nNext\nsection"

    def test_a_table_of_sections_that_points_elsewhere_changes_nothing(self):
        """Section starts past the text, at its first character and after characters that are no section mark."""
        document = doc_bytes([("One", 0, "section"), ("Two", 0, "para")])
        word, table = _streams(document)
        at = table.find(struct.pack("<III", 0, 4, 8))
        assert at >= 0
        for starts in ((0, 2, 8), (0, 1, 8), (0, 0xFFFFFFFF, 8), (0, 0, 8)):
            struct.pack_into("<III", table, at, *starts)
            rebuilt = ole_container({"WordDocument": bytes(word), "1Table": bytes(table)})

            assert convert(rebuilt, "a.doc").text == "One\nTwo"


class TestHostileLists:
    @staticmethod
    def _changed(change) -> str:
        document = doc_bytes([("One", 0, "para"), ("Two", 0, "para")], items={0: (1, 0), 1: (1, 0)},
                             list_definitions=(_OUTLINE, _BULLETS), lists=((1, ((0, 4),)), (2, ())))
        word, table = _streams(document)
        change(word, table, *struct.unpack_from("<IIII", word, 154 + 73 * 8))
        return convert(ole_container({"WordDocument": bytes(word), "1Table": bytes(table)}), "a.doc").text

    def test_the_document_as_built(self):
        assert self._changed(lambda *streams: None) == "4. One\n5. Two"

    def test_more_definitions_than_the_table_holds(self):
        def change(word, table, lst, lst_size, lfo, lfo_size):
            struct.pack_into("<H", table, lst, 0xFFFF)

        assert "One" in self._changed(change)

    def test_levels_cut_by_the_end_of_the_stream(self):
        def change(word, table, lst, lst_size, lfo, lfo_size):
            del table[lst + lst_size + 40:]
            struct.pack_into("<II", word, 154 + 74 * 8, 0, 0)

        assert self._changed(change) == "One\n\nTwo"

    def test_a_number_text_longer_than_the_stream(self):
        def change(word, table, lst, lst_size, lfo, lfo_size):
            struct.pack_into("<H", table, lst + lst_size + 28, 0xFFFF)

        assert "One" in self._changed(change) and "Two" in self._changed(change)

    def test_more_lists_than_the_table_holds_and_what_they_replace_cut(self):
        def many(word, table, lst, lst_size, lfo, lfo_size):
            struct.pack_into("<I", table, lfo, 0xFFFFFFFF)

        def cut(word, table, lst, lst_size, lfo, lfo_size):
            table[lfo + 4 + 12] = 200  # the list replaces two hundred levels
            del table[lfo + lfo_size + 6:]

        for change in (many, cut):
            assert "One" in self._changed(change)

    def test_a_definition_a_list_names_and_that_is_not_there(self):
        def change(word, table, lst, lst_size, lfo, lfo_size):
            struct.pack_into("<i", table, lfo + 4, 77)

        assert self._changed(change) == "One\n\nTwo"

    def test_more_lists_than_are_read_are_none(self):
        from opendockit.extractors._doc_binary import _LISTS_MAX, _lists

        level = struct.pack("<iBB", 1, 0, 0) + bytes(22) + struct.pack("<H", 2) + "\x00.".encode("utf-16-le")
        definitions = struct.pack("<H", 1) + struct.pack("<ii", 5, 0) + bytes(18) + b"\x01\x00" + level

        def lists(wanted: int) -> list:
            named = struct.pack("<I", wanted) + (struct.pack("<iII", 5, 0, 0) + bytes(4)) * wanted + bytes(4) * wanted
            return _lists(definitions + named, (0, 2 + 28), (len(definitions), 4 + 16 * wanted))

        assert len(lists(_LISTS_MAX)) == _LISTS_MAX and lists(_LISTS_MAX)[-1].levels[0].text == "\x001."
        assert lists(_LISTS_MAX + 1) == []  # (a part of them would be read with what the others replace)

    def test_a_list_that_replaces_more_levels_than_there_are_ends_the_reading_of_what_lists_replace(self):
        def change(word, table, lst, lst_size, lfo, lfo_size):
            table[lfo + 4 + 12] = 12

        assert self._changed(change) == "1. One\n2. Two"

    def test_the_marks_are_no_more_than_the_stream_allows(self):
        definitions = (_nine((_DECIMAL, "%1" * 200, 2_000_000_000)),)
        paragraphs = [("a", 0, "para")] * 400
        document = doc_bytes(paragraphs, items=dict.fromkeys(range(400), (1, 0)), list_definitions=definitions)
        word, _ = _streams(document)

        text = convert(document, "a.doc").text

        assert text.startswith("2000000000" * 64 + " a") and "2000000001" * 64 in text
        assert text.count("a") == 400 and len(text) <= len(word) + 3 * 400


def _table(rows: list[list[str]], cells: list[tuple | None], **document) -> str:
    """A `.doc` of one table converted: `cells` gives each row what its mark says of its cells (`doc_bytes(row_cells=...)`)."""
    paragraphs: list[tuple[str, int, str]] = []
    marks: list[int] = []
    for row in rows:
        paragraphs += [(text, 0, "cell") for text in row]
        marks.append(len(paragraphs))
        paragraphs.append(("", 0, "row"))
    defined = {mark: said for mark, said in zip(marks, cells, strict=True) if said is not None}
    return convert(doc_bytes(paragraphs, row_cells=defined, **document), "a.doc").text


_THREE = (0, 1000, 2000, 3000)
_FIRST_ALONG, _ALONG, _ABOVE, _FIRST_DOWN = 0x01, 0x02, 0x20, 0x40


class TestMergedCells:
    """Pinned for docs/decisions/legacy-office.md: the merged cells of the tables of the native .doc reader."""

    @pytest.mark.parametrize("huge", [False, True])
    def test_a_cell_as_wide_as_two_of_another_row_covers_two_columns(self, huge):
        text = _table([["Year", "2020", "2021"], ["Total", "5"], ["A", "1", "2"]], [(_THREE,), ((0, 1000, 3000),), (_THREE,)],
                      huge_rows=huge)

        assert text == ("<table>\n<tr><th>Year</th><th>2020</th><th>2021</th></tr>\n"
                        "<tr><td>Total</td><td colspan=\"2\">5</td></tr>\n<tr><td>A</td><td>1</td><td>2</td></tr>\n</table>")

    def test_cells_merged_with_the_one_above(self):
        text = _table([["Kind", "Name", "n"], ["Fruit", "Apple", "1"], ["", "Pear", "2"], ["Nut", "Hazel", "3"]],
                      [(_THREE,), (_THREE, (_FIRST_DOWN, 0, 0)), (_THREE, (_ABOVE, 0, 0)), (_THREE,)])

        assert text == "| Kind | Name | n |\n| --- | --- | --- |\n| Fruit | Apple | 1 |\n| Fruit | Pear | 2 |\n| Nut | Hazel | 3 |"

    def test_a_cell_that_begins_a_merge_under_a_merged_one_is_its_own(self):
        merged = (_THREE, (_FIRST_DOWN | _ABOVE, 0, 0))
        text = _table([["K", "N", "n"], ["Fruit", "Apple", "1"], ["Nut", "Hazel", "2"], ["", "Wal", "3"]],
                      [(_THREE,), merged, merged, (_THREE, (_ABOVE, 0, 0))])

        assert text == "| K | N | n |\n| --- | --- | --- |\n| Fruit | Apple | 1 |\n| Nut | Hazel | 2 |\n| Nut | Wal | 3 |"

    def test_a_cell_merged_with_one_above_of_another_width_is_not_tied_to_it(self):
        text = _table([["Kind", "Name", "n"], ["Fruit", "Apple", "1"], ["", "Pear"]],
                      [(_THREE,), (_THREE, (_FIRST_DOWN, 0, 0)), ((0, 1500, 3000), (_ABOVE, 0))])

        assert "<tr><td>Fruit</td><td colspan=\"2\">Apple</td><td>1</td></tr>\n<tr><td colspan=\"2\"></td><td colspan=\"2\">Pear</td></tr>" in text

    def test_a_cell_merged_into_the_one_before_it(self):
        text = _table([["A", "B", "C"], ["D", "d", "E"]], [(_THREE,), (_THREE, (_FIRST_ALONG, _ALONG, 0))])

        assert text == "<table>\n<tr><th>A</th><th>B</th><th>C</th></tr>\n<tr><td colspan=\"2\">D<br>d</td><td>E</td></tr>\n</table>"

    def test_edges_a_millimetre_apart_are_one_edge(self):
        rows = [["A", "B", "C"], ["D", "E"], ["F", "G", "H"]]
        near = _table(rows, [(_THREE,), ((0, 1000, 3000),), ((-15, 1060, 2040, 3000),)])

        assert near.endswith("<tr><td>D</td><td colspan=\"2\">E</td></tr>\n<tr><td>F</td><td>G</td><td>H</td></tr>\n</table>")
        assert _table(rows, [(_THREE,), ((0, 1000, 3000),), ((0, 1061, 2000, 3000),)]).count("colspan") > 1

    def test_edges_a_little_past_each_other_in_a_run_are_not_one_edge(self):
        # (1000, 1050 and 1100: the third is past the reach of the first, and begins a column)
        text = _table([["A", "B"], ["C", "D"], ["E", "F"], ["G"]],
                      [((0, 1000, 3000),), ((0, 1050, 3000),), ((0, 1100, 3000), (_FIRST_DOWN, 0)), ((0, 3000), (_ABOVE,))])

        assert "<tr><td colspan=\"2\">E</td><td>F</td></tr>" in text and "<td>C</td><td colspan=\"2\">D</td>" in text

    def test_rows_of_as_many_cells_drawn_apart_are_the_same_columns(self):
        rows = [["A", "B", "C"], ["D", "E", "F"]]

        assert _table(rows, [(_THREE,), ((150, 1450, 1900, 3200),)]) == "| A | B | C |\n| --- | --- | --- |\n| D | E | F |"
        # (an edge past the next edge of another row: the cells do not stand under each other)
        assert "colspan" in _table(rows, [((0, 2000, 3000, 4000),), ((0, 1000, 2000, 4000),)])

    def test_a_row_of_one_cell_as_wide_as_rows_drawn_apart_covers_their_columns(self):
        rows = [["A", "B"], ["C", "D"], ["All of it"], ["E", "F"]]
        text = _table(rows, [((0, 1000, 2000),), ((0, 1450, 2000),), ((0, 2000),), ((0, 1000, 2000),)])

        assert text == ("<table>\n<tr><th>A</th><th>B</th></tr>\n<tr><td>C</td><td>D</td></tr>\n"
                        "<tr><td colspan=\"2\">All of it</td></tr>\n<tr><td>E</td><td>F</td></tr>\n</table>")
        # (one cell that is only the first column: by the edges)
        assert "<td colspan=\"2\">C</td><td>D</td>" in _table(rows, [((0, 1000, 2000),), ((0, 1450, 2000),), ((0, 1000),),
                                                                    ((0, 1000, 2000),)])

    def test_edges_left_of_the_margin(self):
        text = _table([["A", "B", "C"], ["D", "E"]], [((-600, 400, 1400, 2400),), ((-600, 400, 2400),)])

        assert text.endswith("<tr><td>D</td><td colspan=\"2\">E</td></tr>\n</table>")

    @pytest.mark.parametrize("edges", [(0, 1000, 1000, 3000), (0, 0, 1000, 3000)])
    def test_a_cell_of_no_width_takes_no_text_of_another(self, edges):
        text = _table([["A", "B", "C"], ["D", "E", "F"], ["G", "H"]], [(_THREE,), (edges,), ((0, 1000, 3000),)])

        assert text == "| A | B | C |\n| --- | --- | --- |\n| D | E | F |\n| G | H | |"

    def test_what_a_cell_merged_with_the_one_above_holds_is_kept(self):
        text = _table([["K", "N"], ["a", "b"], ["more", "c"], ["x", "y", ], ["", "d"]],
                      [((0, 1000, 2000),), ((0, 1000, 2000), (_FIRST_DOWN, 0)), ((0, 1000, 2000), (_ABOVE, 0)),
                       ((0, 1000, 2000), (_ABOVE | _FIRST_ALONG, _ALONG)), ((0, 1000, 2000),)])

        assert "more" in text and "y" in text

    def test_a_merge_does_not_go_on_under_a_row_where_its_column_does_not_begin(self):
        text = _table([["a", "b", "c"], ["Wide", "d"], ["e", "", "f"]],
                      [(_THREE, (0, _FIRST_DOWN, 0)), ((0, 2000, 3000),), (_THREE, (0, _ABOVE, 0))])

        assert "rowspan" not in text and text.endswith("<tr><td>e</td><td></td><td>f</td></tr>\n</table>")

    def test_ten_cells_and_the_marks_of_nine(self):
        edges = tuple(range(0, 1100, 100))
        rows = [[str(cell) for cell in range(10)], ["a"] + ["x"] * 9, ["", "y"] + ["z"] * 8]
        text = _table(rows, [(edges,), (edges, (_FIRST_DOWN,) + (0,) * 8), (edges, (_ABOVE,) + (0,) * 8)], huge_rows=True)

        assert text.endswith("| a | y |" + " z |" * 8)

    def test_a_cell_that_begins_a_merge_along_the_row_after_one_merged_is_its_own(self):
        text = _table([["A", "B", "C"], ["D", "E", "F"]], [(_THREE,), (_THREE, (_FIRST_ALONG, _FIRST_ALONG | _ALONG, _ALONG))])

        assert text.endswith("<tr><td>D</td><td colspan=\"2\">E<br>F</td></tr>\n</table>")

    def test_a_table_too_large_for_a_grid_is_all_its_rows(self, monkeypatch):
        monkeypatch.setattr("opendockit.markdown._MAX_GRID_CELLS", 20)
        rows = [[f"r{row}a", f"r{row}b", f"r{row}c"] for row in range(11)] + [["end", "last"]]

        text = _table(rows, [(_THREE,)] * 11 + [((0, 1000, 3000),)])

        assert text.count("\n") == 12 and text.endswith("| end | last | |") and "r10c" in text

    def test_the_two_edges_of_a_narrow_cell_are_two(self):
        text = _table([["A", "x", "B"], ["C", "D"]], [((0, 1000, 1050, 2000),), ((0, 1000, 2000),)])

        assert text == "<table>\n<tr><th>A</th><th>x</th><th>B</th></tr>\n<tr><td>C</td><td colspan=\"2\">D</td></tr>\n</table>"

    @pytest.mark.parametrize("second", [
        None, ((0, 500, 1000, 2000),), ((0, 1000, 3000), (), struct.pack("<HHBB", 0xD62B, 3, 0, 1)),
        ((0, 1000, 3000), (), struct.pack("<HBB", 0x5624, 0, 2)), ((0, 1000, 3000), (), struct.pack("<HBBH", 0x7621, 0, 1, 500)),
        ((0, 1000, 3000), (), struct.pack("<HBB", 0x5622, 0, 1)), ((0, 1000, 3000), (), struct.pack("<HBBH", 0x7623, 0, 1, 500)),
        ((0, 1000, 3000), (), struct.pack("<HBB", 0x5625, 0, 1)),
        # (a second definition after the first that cannot be read; the mark of a row inside a cell)
        ((0, 1000, 3000), (), struct.pack("<HHB", 0xD608, 2, 0)), ((0, 1000, 3000), (), struct.pack("<HB", 0x244C, 1)),
    ])
    def test_a_table_with_a_row_that_does_not_say_its_cells_is_its_rows(self, second):
        # (no definition; one of other cells than the row holds; one a later sprm changes)
        text = _table([["A", "B", "C"], ["D", "E"]], [(_THREE,), second])

        assert text == "| A | B | C |\n| --- | --- | --- |\n| D | E | |"

    def test_a_later_definition_of_a_row_is_its_definition(self):
        later = struct.pack("<HH", 0xD608, 1 + 1 + 6) + bytes([2]) + struct.pack("<3h", 0, 1000, 3000)
        text = _table([["A", "B", "C"], ["D", "E"]], [(_THREE,), ((0, 2000, 3000), (), later)])

        assert text.endswith("<tr><td>D</td><td colspan=\"2\">E</td></tr>\n</table>")

    @staticmethod
    def _definition(*edges: int) -> bytes:
        return struct.pack("<HH", 0xD608, 2 + len(edges) * 2) + bytes([len(edges) - 1]) + struct.pack(f"<{len(edges)}h", *edges)

    def test_the_data_stream_says_the_cells_of_a_row_after_its_page(self):
        rows = [["A", "B", "C"], ["D", "E"]]
        wide_last, wide_first = "<td>D</td><td colspan=\"2\">E</td>", "<td colspan=\"2\">D</td><td>E</td>"

        assert wide_last in _table(rows, [(_THREE,), ((0, 1000, 3000), (), b"", self._definition(0, 2000, 3000))], huge_rows=True)
        assert wide_first in _table(rows, [(_THREE,), ((0, 2000, 3000), (), b"", b"")], huge_rows=True)

    def test_cells_the_page_changes_are_not_read_from_the_data_stream(self):
        second = ((0, 1000, 3000), (), b"", struct.pack("<HBB", 0x5624, 0, 2))

        assert _table([["A", "B", "C"], ["D", "E"]], [(_THREE,), second], huge_rows=True) == "| A | B | C |\n| --- | --- | --- |\n| D | E | |"

    def test_a_definition_in_the_data_stream_that_cannot_be_read_ends_the_one_of_the_page(self):
        paragraphs = [("A", 0, "cell"), ("B", 0, "cell"), ("C", 0, "cell"), ("", 0, "row"), ("D", 0, "cell"), ("E", 0, "cell"),
                      ("", 0, "row")]
        document = doc_bytes(paragraphs, row_cells={3: (_THREE,), 6: ((0, 1000, 3000), (), b"", self._definition(0, 1000, 3000))},
                             huge_rows=True)
        word, table = _streams(document)
        streams = {"WordDocument": bytes(word), "1Table": bytes(table)}
        import io

        import olefile

        whole = olefile.OleFileIO(io.BytesIO(document)).openstream("Data").read()
        data = bytearray(whole)
        at = bytes(data).rindex(self._definition(0, 1000, 3000))
        struct.pack_into("<3h", data, at + 5, 0, 3000, 1000)

        assert "colspan" in convert(ole_container({**streams, "Data": whole}), "a.doc").text
        assert "colspan" not in convert(ole_container({**streams, "Data": bytes(data)}), "a.doc").text

    def test_a_row_of_more_cells_than_word_has(self):
        rows = [[str(cell) for cell in range(64)], ["a", "b"]]
        text = _table(rows, [(tuple(range(0, 65 * 100, 100)),), ((0, 100, 6400),)], huge_rows=True)

        assert "colspan" not in text and "63" in text

    def test_a_table_without_merged_cells_is_drawn_as_before(self):
        rows = [["A", "B"], ["C", "D"], ["E", "F"]]

        assert _table(rows, [((0, 1000, 2000),)] * 3) == _table(rows, [None] * 3) == "| A | B |\n| --- | --- |\n| C | D |\n| E | F |"

    def test_fewer_merge_marks_than_cells(self):
        text = _table([["K", "N"], ["a", "b"], ["", "c"]], [((0, 1000, 2000), ()), ((0, 1000, 2000), (_FIRST_DOWN,)),
                                                           ((0, 1000, 2000), (_ABOVE,))])

        assert text == "| K | N |\n| --- | --- |\n| a | b |\n| a | c |"

    def test_items_and_emphasis_in_a_merged_table(self):
        paragraphs = [("Head", 0, "cell"), ("x", 0, "cell"), ("y", 0, "cell"), ("", 0, "row"),
                      ("Wide", 0, "cell"), ("A point", 0, "in"), ("Another", 0, "cell"), ("", 0, "row")]
        document = doc_bytes(paragraphs, row_cells={3: (_THREE,), 7: ((0, 2000, 3000),)}, items={5: (2, 0), 6: (2, 0)},
                             list_definitions=(_OUTLINE, _BULLETS), looks=((10, 12, _sprm(_BOLD, 1)),))

        assert "<tr><td colspan=\"2\">**Wi**de</td><td>- A point<br>- Another</td></tr>" in convert(document, "a.doc").text


class TestTablesInCells:
    """Pinned for docs/decisions/legacy-office.md: a table inside a cell of a table of the native .doc reader."""

    _INNER = [("Yes", 0, "cell2"), ("No", 0, "cell2"), ("", 0, "row2"), ("1", 0, "cell2"), ("2", 0, "cell2"), ("", 0, "row2")]

    def test_a_table_in_a_cell_is_a_table_in_it(self):
        paragraphs = [("Question", 0, "cell"), ("Answer:", 0, "in"), *self._INNER, ("after", 0, "cell"), ("", 0, "row"),
                      ("Next", 0, "cell"), ("x", 0, "cell"), ("", 0, "row")]

        assert convert(doc_bytes(paragraphs), "a.doc").text == (
            "<table>\n<tr><th>Question</th><th>Answer:<br><table><tr><th>Yes</th><th>No</th></tr><tr><td>1</td><td>2</td></tr>"
            "</table><br>after</th></tr>\n<tr><td>Next</td><td>x</td></tr>\n</table>")

    def test_a_table_in_the_one_cell_of_a_box_is_a_table_of_its_own(self):
        paragraphs = [("Before it", 0, "in"), *self._INNER, ("", 0, "cell"), ("", 0, "row")]

        assert convert(doc_bytes(paragraphs), "a.doc").text == "Before it\n\n| Yes | No |\n| --- | --- |\n| 1 | 2 |"

    def test_a_table_of_one_column_in_a_cell_is_the_lines_of_the_cell(self):
        paragraphs = [("A", 0, "cell"), ("first", 0, "cell2"), ("", 0, "row2"), ("second", 0, "cell2"), ("", 0, "row2"),
                      ("", 0, "cell"), ("", 0, "row"), ("C", 0, "cell"), ("D", 0, "cell"), ("", 0, "row")]

        assert convert(doc_bytes(paragraphs), "a.doc").text == "| A | first<br>second |\n| --- | --- |\n| C | D |"

    def test_a_table_in_a_table_in_a_cell(self):
        deepest = [("x", 0, "cell3"), ("y", 0, "cell3"), ("", 0, "row3")]
        paragraphs = [("A", 0, "cell"), ("in", 0, "cell2"), *deepest, ("", 0, "cell2"), ("", 0, "row2"), ("", 0, "cell"),
                      ("", 0, "row")]

        text = convert(doc_bytes(paragraphs), "a.doc").text

        assert "<table><tr><th>in</th><th><table><tr><th>x</th><th>y</th></tr></table></th></tr></table>" in text

    def test_the_merged_cells_of_a_table_in_a_cell(self):
        inner = [("Wide", 0, "cell2"), ("", 0, "row2"), ("a", 0, "cell2"), ("b", 0, "cell2"), ("", 0, "row2")]
        paragraphs = [("A", 0, "cell"), *inner, ("", 0, "cell"), ("", 0, "row")]
        document = doc_bytes(paragraphs, row_cells={2: ((0, 2000), (0,)), 5: ((0, 1000, 2000), (0, 0))})

        assert "<table><tr><th colspan=\"2\">Wide</th></tr><tr><td>a</td><td>b</td></tr></table>" in convert(document, "a.doc").text

    def test_the_items_and_the_emphasis_of_a_table_in_a_cell(self):
        paragraphs = [("H", 0, "cell"), ("I", 0, "cell"), ("", 0, "row"), ("A", 0, "cell"), ("h", 0, "cell2"), ("i", 0, "cell2"),
                      ("", 0, "row2"), ("One", 0, "cell2"), ("bold", 0, "cell2"), ("", 0, "row2"), ("", 0, "cell"), ("", 0, "row")]
        document = doc_bytes(paragraphs, items={7: (2, 0)}, list_definitions=(_OUTLINE, _BULLETS), looks=((16, 18, _sprm(_BOLD, 1)),))

        assert "<tr><td>- One</td><td>**bo**ld</td></tr></table></td>" in convert(document, "a.doc").text

    def test_what_is_left_of_a_table_in_a_cell_without_its_marks_is_kept(self):
        # (a cell without the mark of its row, a paragraph deeper than any table that was begun, a depth past the limit)
        for paragraphs in ([("A", 0, "cell"), ("x", 0, "cell2"), ("y", 0, "in2"), ("B", 0, "cell"), ("", 0, "row")],
                           [("A", 0, "cell"), ("x", 0, "in3"), ("y", 0, "cell3"), ("B", 0, "cell"), ("", 0, "row")],
                           [("A", 0, "cell"), ("x", 0, "cell9"), ("y", 0, "cell9"), ("", 0, "row9"), ("B", 0, "cell"), ("", 0, "row")]):
            text = convert(doc_bytes(paragraphs), "a.doc").text

            assert all(word in text for word in "AxyB"), text

    def test_the_mark_of_a_row_in_the_data_stream(self):
        paragraphs = [("Question", 0, "cell"), *self._INNER, ("", 0, "cell"), ("", 0, "row")]

        assert "<table><tr><th>Yes</th><th>No</th></tr><tr><td>1</td><td>2</td></tr></table>" in convert(
            doc_bytes(paragraphs, huge_rows=True), "a.doc").text

    def test_what_the_mark_of_a_row_holds_is_kept(self):
        paragraphs = [("A", 0, "cell"), ("x", 0, "cell2"), ("y", 0, "cell2"), ("on the mark", 0, "row2"), ("", 0, "cell"),
                      ("", 0, "row")]

        assert "<th>x</th><th>y</th><th>on the mark</th>" in convert(doc_bytes(paragraphs), "a.doc").text

    def test_a_table_deeper_than_the_limit_is_the_paragraphs_of_the_cell_around_it(self, monkeypatch):
        from opendockit.extractors import _doc_binary

        paragraphs = [("A", 0, "cell"), ("p", 0, "in2"), ("deep1", 0, "cell9"), ("deep2", 0, "cell9"), ("", 0, "row9"),
                      ("q", 0, "cell2"), ("r", 0, "cell2"), ("", 0, "row2"), ("", 0, "cell"), ("", 0, "row")]

        assert "<table><tr><th>p<br>deep1<br>deep2<br>q</th><th>r</th></tr></table>" in convert(doc_bytes(paragraphs), "a.doc").text
        monkeypatch.setattr(_doc_binary, "_TABLE_DEPTH_MAX", 1)
        assert convert(doc_bytes(paragraphs), "a.doc").text == "| A | p<br>deep1<br>deep2<br>q<br>r |\n| --- | --- |"

    def test_no_more_tables_in_cells_than_a_document_may_have(self, monkeypatch):
        from opendockit.extractors import _doc_binary

        monkeypatch.setattr(_doc_binary, "_INNER_TABLE_PARTS_MAX", 4)
        paragraphs = [("A", 0, "cell"), *self._INNER, ("", 0, "cell"), ("", 0, "row"), ("B", 0, "cell"), *self._INNER,
                      ("", 0, "cell"), ("", 0, "row")]

        text = convert(doc_bytes(paragraphs), "a.doc").text

        # (the first table as far as it was read, what follows as the lines it was before)
        assert text == ("<table>\n<tr><th>A</th><th><table><tr><th>Yes</th><th>No</th></tr></table><br>1<br>2</th></tr>\n"
                        "<tr><td>B</td><td>Yes<br>No<br>1<br>2</td></tr>\n</table>")

    def test_a_table_of_one_column_in_a_table_in_a_box_is_lines(self):
        paragraphs = [("l1", 0, "cell2"), ("x", 0, "cell3"), ("", 0, "row3"), ("y", 0, "cell3"), ("", 0, "row3"), ("l2", 0, "cell2"),
                      ("", 0, "row2"), ("m", 0, "cell2"), ("n", 0, "cell2"), ("", 0, "row2"), ("", 0, "cell"), ("", 0, "row")]

        assert convert(doc_bytes(paragraphs), "a.doc").text == "| l1 | x<br>y<br>l2 |\n| --- | --- |\n| m | n |"

    def test_a_table_no_grid_holds_keeps_the_text_of_the_tables_in_its_cells(self, monkeypatch):
        monkeypatch.setattr("opendockit.markdown._MAX_GRID_CELLS", 4)
        paragraphs = []
        for row in range(6):
            paragraphs += [(f"a{row}", 0, "cell"), (f"x{row}", 0, "cell2"), (f"y{row}", 0, "cell2"), ("", 0, "row2"),
                           ("", 0, "cell"), ("", 0, "row")]

        text = convert(doc_bytes(paragraphs), "a.doc").text

        assert all(f"{name}{row}" in text for name in "axy" for row in range(6))

    def test_many_tables_each_inside_a_cell_of_the_one_before(self):
        paragraphs = [("A", 0, "cell")]
        for _ in range(40):
            paragraphs += [("x", 0, "cell2"), ("y", 0, "cell2"), ("", 0, "row2"), ("deep", 0, "cell3"), ("z", 0, "cell3"),
                           ("", 0, "row3")]
        paragraphs += [("", 0, "cell"), ("", 0, "row")]

        text = convert(doc_bytes(paragraphs), "a.doc").text

        assert text.count("deep") == 40 and text.count("x") == 40


class TestHostileRowDefinitions:
    @staticmethod
    def _defined(operand: bytes) -> str:
        """Two rows of two cells, the second defined by the raw operand of a sprmTDefTable."""
        paragraphs = [("A", 0, "cell"), ("B", 0, "cell"), ("", 0, "row"), ("C", 0, "cell"), ("D", 0, "cell"), ("", 0, "row")]
        document = doc_bytes(paragraphs, row_cells={2: ((0, 1000, 2000),), 5: ((0, 1000, 2000),)})
        word, table = _streams(document)
        good = struct.pack("<HH", 0xD608, 1 + 1 + 6 + 40) + bytes([2]) + struct.pack("<3h", 0, 1000, 2000)
        at = bytes(word).rindex(good)
        word[at:at + 4 + len(operand)] = struct.pack("<HH", 0xD608, len(operand) + 1) + operand
        return convert(ole_container({"WordDocument": bytes(word), "1Table": bytes(table)}), "a.doc").text

    @pytest.mark.parametrize("operand", [
        b"", bytes([0]), bytes([2]), bytes([2]) + struct.pack("<2h", 0, 1000), bytes([255]) + bytes(40),
        bytes([2]) + struct.pack("<3h", 0, 2000, 1000), bytes([2]) + struct.pack("<3h", 0, 0, 0),
    ])
    def test_a_definition_that_cannot_be_read_or_names_no_width(self, operand):
        assert self._defined(operand) == "| A | B |\n| --- | --- |\n| C | D |"

    def test_a_size_past_the_properties_of_the_mark(self):
        paragraphs = [("A", 0, "cell"), ("B", 0, "cell"), ("", 0, "row")]
        word, table = _streams(doc_bytes(paragraphs, row_cells={2: ((0, 1000, 2000),)}))
        at = bytes(word).rindex(struct.pack("<HH", 0xD608, 48))
        struct.pack_into("<H", word, at + 2, 0xFFFF)

        assert "A" in convert(ole_container({"WordDocument": bytes(word), "1Table": bytes(table)}), "a.doc").text

    def test_many_rows_each_merged_with_the_one_above(self):
        rows = [["Head", "h"]] + [["v" * 40, str(number)] for number in range(100)]
        cells = [((0, 1000, 2000),), ((0, 1000, 2000), (_FIRST_DOWN, 0))] + [((0, 1000, 2000), (_ABOVE, 0))] * 99

        text = _table(rows, cells, huge_rows=True)

        assert text.count("\n") == 101 and text.count("v" * 40) == 100
