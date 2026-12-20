"""PowerPoint 97-2003 read in Python when LibreOffice is not installed (`legacy.extract_ppt_natively`, `_ppt_binary`)."""

import struct

import pytest

from opendockit import ConvertOptions, convert
from opendockit.exceptions import EncryptedDocumentError, UnsupportedFormatError
from opendockit.extractors import _ppt_binary, legacy
from opendockit.extractors._officeart import InflateBudget, PictureStream
from opendockit.extractors._ppt_binary import read_ppt
from tests.builder import emf_bytes, ole_container, ole_file, png_bytes, ppt_bytes, xls_emf_blip, xls_png_blip


@pytest.fixture(autouse=True)
def _no_libreoffice(monkeypatch):
    monkeypatch.setattr(legacy, "find_soffice", lambda: None)
    monkeypatch.setattr(legacy, "_run_soffice", lambda *args: pytest.fail("LibreOffice must not be started"))


_DECK = [("Goals", [(1, "Ship by April\rKeep sessions stable")], "Mention the review."),
         ("Plan", [(4, "Free text box")], None)]


class TestPresentations:
    def test_titles_bullets_text_boxes_and_notes_as_in_pptx(self):
        result = convert(ppt_bytes(_DECK), "deck.ppt")

        assert result.text == ("## Slide 1: Goals\n\n- Ship by April\n- Keep sessions stable\n\n"
                               "> Speaker notes: Mention the review.\n\n## Slide 2: Plan\n\nFree text box")
        assert result.warnings == [legacy.NATIVE_PPT_WARNING]

    def test_blank_title_box_leaves_the_title_to_the_next(self):
        """A title box holding only spaces is no title: it took the slide's title, and the title typed in the next title box
        came out as a paragraph (four slides of 378 real decks)."""
        data = ppt_bytes([(" ", [(0, "Our Plan"), (1, "Body text")], None), ("\u3000", [(1, "Only body")], None)])

        assert convert(data, "deck.ppt").text == "## Slide 1: Our Plan\n\n- Body text\n\n## Slide 2\n\n- Only body"

    def test_text_kept_in_the_list_of_slides(self):
        """Text boxes that refer to the list of slides (OutlineTextRefAtom) take the text kept there."""
        assert convert(ppt_bytes(_DECK, outline=True), "deck.ppt").text == convert(ppt_bytes(_DECK), "deck.ppt").text

    def test_notes_left_out_on_request(self):
        text = convert(ppt_bytes(_DECK), "deck.ppt", ConvertOptions(include_speaker_notes=False)).text

        assert "Speaker notes" not in text

    def test_notes_in_a_text_box_of_their_own_are_notes(self):
        """A notes page whose text sits in a box that is not the notes body (a government deck kept its lecture there)."""
        data = ppt_bytes([("One", [], "Lecture text.")]).replace(struct.pack("<HHI", 0, 0x0F9F, 4) + struct.pack("<I", 2),
                                                                 struct.pack("<HHI", 0, 0x0F9F, 4) + struct.pack("<I", 4))

        assert convert(data, "deck.ppt").text.endswith("> Speaker notes: Lecture text.")

    def test_marks_of_the_text_are_escaped(self):
        text = convert(ppt_bytes([("T", [(4, "# not a heading\r> not a quote")], None)]), "deck.ppt").text

        assert text.endswith("\\# not a heading\n\n\\> not a quote")


class TestDamagedPresentations:
    def test_not_a_presentation_gets_the_old_advice(self):
        with pytest.raises(UnsupportedFormatError, match="LibreOffice"):
            convert(ole_container({"PowerPoint Document": b"\x00" * 40, "Current User": b"\x00" * 40}), "deck.ppt")

    def test_an_edit_chain_that_loops_ends(self):
        """A UserEditAtom whose previous edit is itself is read once."""
        assert convert(ppt_bytes(_DECK, edit_loop=True), "deck.ppt").text == convert(ppt_bytes(_DECK), "deck.ppt").text

    def test_one_slide_listed_again_and_again_decodes_no_more_than_the_bound(self, monkeypatch):
        """A list of slides that names one large slide 2,000 times decodes at most `_CHARS_MAX` bytes of text in all."""
        from opendockit.extractors import _ppt_binary

        monkeypatch.setattr(_ppt_binary, "_CHARS_MAX", 1_000_000)
        slides = read_ppt(*ppt_bytes([("T", [(4, "x" * 100_000)], None)], listed=[0] * 2000, streams=True))

        assert len(slides) == 2000
        assert sum(len(text) for slide in slides for _, text in slide.texts) <= 1_000_000


class TestWhatTheReviewFound:
    def test_an_empty_placeholder_in_the_list_keeps_the_later_references_in_place(self):
        """An OutlineTextRefAtom counts the TextHeaderAtoms of the list: an empty placeholder (a header with no text) moved
        every later reference by one, and the last one fell out of the list."""
        deck = [("Sextupole", [(1, None), (8, "Opposite generic")], None)]

        assert convert(ppt_bytes(deck, outline=True), "deck.ppt").text == "## Slide 1: Sextupole\n\n- Opposite generic"

    def test_text_boxes_naming_one_entry_again_and_again_write_it_once(self):
        slides = read_ppt(*ppt_bytes([("T", [(4, "x" * 10_000)], None)], outline=True, references=500, streams=True))

        assert sum(len(text) for slide in slides for _, text in slide.texts) == 10_000

    def test_slide_number_boxes_are_not_text_or_notes(self):
        """The slide-number field is the character `*` beside its atom: it ended every notes page as `> Speaker notes: *`."""
        text = convert(ppt_bytes([("One", [(4, "Body")], None), ("Two", [], "Real notes.")], numbered=True), "deck.ppt").text

        assert text == "## Slide 1: One\n\nBody\n\n## Slide 2: Two\n\n> Speaker notes: Real notes."

    def test_a_hidden_slide_is_marked_as_in_pptx(self):
        text = convert(ppt_bytes(_DECK, hidden=frozenset({1})), "deck.ppt").text

        assert "## Slide 2: Plan (hidden)" in text and "## Slide 1: Goals\n" in text

    def test_edits_naming_one_directory_read_it_once(self, monkeypatch):
        from opendockit.extractors import _ppt_binary

        read = []
        original = _ppt_binary._record_at

        def counting(document, at, wanted):
            if wanted == _ppt_binary._PERSIST_DIRECTORY:
                read.append(at)
            return original(document, at, wanted)

        monkeypatch.setattr(_ppt_binary, "_record_at", counting)
        slides = read_ppt(*ppt_bytes(_DECK, edits=200, streams=True))

        assert len(slides) == 2 and len(read) == 1


def _cells(rows: list[list[str]], *, widths: tuple[int, ...] = (800, 500, 500), height: int = 200) -> list[tuple]:
    """The cells of a table of `rows`, each (left, top, right, bottom, text), column widths `widths`."""
    lefts = [sum(widths[:column]) + 240 for column in range(len(widths) + 1)]
    return [(lefts[column], 1100 + height * row, lefts[column + 1], 1100 + height * (row + 1), text)
            for row, cells in enumerate(rows) for column, text in enumerate(cells)]


class TestTables:
    """A table is a group of shapes whose cells PowerPoint keeps from the last to the first, each with nothing but its
    place to say which row and column it is in (`_ppt_binary._Records._table`)."""

    _ROWS = [["", "Visitors", "Tide range"], ["Log mean TC", "0.19", "-0.43"], ["Log mean EC", "0.25", "-0.34"]]

    def test_the_cells_are_set_on_the_rows_and_columns_their_places_make(self):
        """Read as text boxes in their order, the table of a survey was '-0.34', '0.25', 'Log mean EC', … one under another."""
        deck = [("Month long survey", [(4, "Before the table")], None)]
        text = convert(ppt_bytes(deck, tables={0: _cells(self._ROWS)}), "deck.ppt").text

        assert ("| | Visitors | Tide range |\n| --- | --- | --- |\n"
                "| Log mean TC | 0.19 | -0.43 |\n| Log mean EC | 0.25 | -0.34 |") in text
        assert text.count("0.25") == 1
        assert text.index("Before the table") < text.index("Visitors")

    def test_a_cell_over_two_columns_and_one_over_two_rows_span_them(self):
        cells = [(240, 1100, 1840, 1300, "Counts by beach"),
                 (240, 1300, 1040, 1700, "Santa Monica"), (1040, 1300, 1840, 1500, "17"), (1040, 1500, 1840, 1700, "21")]
        text = convert(ppt_bytes([("Beaches", [], None)], tables={0: cells}), "deck.ppt").text

        assert ('<tr><th colspan="2">Counts by beach</th></tr>\n<tr><td rowspan="2">Santa Monica</td><td>17</td></tr>\n'
                "<tr><td>21</td></tr>") in text

    def test_edges_a_unit_or_two_apart_are_one_edge(self):
        cells = _cells(self._ROWS)
        cells[4] = (cells[4][0] + 2, cells[4][1] - 1, cells[4][2], cells[4][3], cells[4][4])
        text = convert(ppt_bytes([("Survey", [], None)], tables={0: cells}), "deck.ppt").text

        assert "| Log mean TC | 0.19 | -0.43 |" in text

    def test_the_lines_of_a_cell_stay_in_it_and_a_shape_without_text_is_no_cell(self):
        cells = [*_cells([["Tier", "Steps"], ["One", "Survey\rSampling"]], widths=(500, 900)), (240, 1100, 1640, 1105, None)]
        text = convert(ppt_bytes([("Tiers", [], None)], tables={0: cells}), "deck.ppt").text

        assert "| One | Survey<br>Sampling |" in text

    def test_a_group_that_is_no_table_gives_its_texts_in_their_order(self):
        text = convert(ppt_bytes([("Survey", [], None)], tables={0: _cells(self._ROWS)}, table_flag=0), "deck.ppt").text

        assert "|" not in text
        assert text.index("-0.34") < text.index("Visitors")

    def test_the_warning_names_tables_among_what_is_kept(self):
        warning = convert(ppt_bytes([("Survey", [], None)], tables={0: _cells(self._ROWS)}), "deck.ppt").warnings[0]

        assert "titles, tables, pictures and speaker notes" in warning and "charts are not" in warning

    def test_a_group_with_more_cells_than_the_bound_is_read_as_before(self, monkeypatch):
        from opendockit.extractors import _ppt_binary

        monkeypatch.setattr(_ppt_binary, "_CELLS_MAX", 6)
        text = convert(ppt_bytes([("Survey", [], None)], tables={0: _cells(self._ROWS)}), "deck.ppt").text

        assert "|" not in text and "Log mean EC" in text and "Visitors" in text


class TestNoTextOfATableGroupIsLost:
    """A group is a table only when every text box in it is the text box of a cell with a place: otherwise its text boxes
    are read in their order, as they were (an independent review: each of these lost its text)."""

    _GRID = [["Tier", "Steps"], ["One", "Survey"]]

    @staticmethod
    def _text(cells: list, **options) -> str:
        return convert(ppt_bytes([("Tiers", [], None)], tables={0: cells}, **options), "deck.ppt").text

    @pytest.mark.parametrize("stray", [(None, None, None, None, "Stray words"), (240, 1500, 240, 1700, "Stray words"),
                                       (900, 1500, 240, 1700, "Stray words"), (240, 1700, 900, 1500, "Stray words")])
    def test_a_text_box_without_a_place_or_with_an_empty_one(self, stray):
        text = self._text([*_cells(self._GRID, widths=(500, 900)), stray])

        assert "Stray words" in text and "Survey" in text and "|" not in text

    def test_a_text_box_in_a_group_inside_the_group(self):
        import struct as s

        def record(kind, body, container=True):
            return s.pack("<HHI", 0xF if container else 0, kind, len(body)) + body

        box = record(0xF00D, record(0x0F9F, s.pack("<I", 4), False) + record(0x0FA0, "Nested words".encode("utf-16-le"), False))
        inner = record(0xF003, record(0xF004, record(0xF009, bytes(16), False)) + record(0xF004, box))
        text = self._text([*_cells(self._GRID, widths=(500, 900)), inner])

        assert "Nested words" in text and "Survey" in text

    def test_a_text_box_in_the_first_shape(self):
        text = self._text(_cells(self._GRID, widths=(500, 900)), table_first_text="Words of the group")

        assert "Words of the group" in text and "Survey" in text

    def test_texts_of_the_list_of_slides_named_by_shapes_without_a_place(self):
        """They were taken from the list for a table that then was none, and the text boxes found them taken."""
        deck = [("Tiers", [(4, "Outline one"), (4, "Outline two")], None)]
        cells = [(None, None, None, None, 1), (None, None, None, None, 2)]
        text = convert(ppt_bytes(deck, outline=True, tables={0: cells}), "deck.ppt").text

        assert "Outline one" in text and "Outline two" in text

    def test_a_table_on_a_notes_page_is_notes(self):
        deck = [("Tiers", [], "Plain note")]
        text = convert(ppt_bytes(deck, notes_table=_cells(self._GRID, widths=(500, 900))), "deck.ppt").text

        assert "Plain note" in text and "> Survey" in text and "> Tier" in text

    @pytest.mark.parametrize("kind", [0xF122, 0xF00B])
    def test_properties_that_say_they_are_longer_than_the_shape_refuse_nothing(self, kind):
        """A count of 4,095 properties and a length past the stream: the conversion was refused for one damaged record."""
        damaged = struct.pack("<HHI", 4095 << 4, kind, 0x6000) + struct.pack("<HI", 0x0001, 0)
        text = self._text(_cells(self._GRID, widths=(500, 900)), table_properties=damaged)

        assert "Survey" in text and "Tier" in text

    def test_rows_the_table_leaves_out_are_warned_of(self, monkeypatch):
        from opendockit import markdown

        monkeypatch.setattr(markdown, "_MAX_GRID_CELLS", 400)
        diagonal = [(240 + 10 * place, 1100 + 10 * place, 250 + 10 * place, 1110 + 10 * place, f"c{place}") for place in range(40)]
        result = convert(ppt_bytes([("Tiers", [], None)], tables={0: diagonal}), "deck.ppt")

        assert "c0" in result.text and "The table is too large; the bottom 30 row(s) could not be converted." in result.warnings


class TestHowATableIsRecognised:
    _GRID = [["Tier", "Steps"], ["One", "Survey"]]

    def test_only_bit_0_of_the_table_properties_makes_a_table(self):
        text = convert(ppt_bytes([("T", [], None)], tables={0: _cells(self._GRID, widths=(500, 900))}, table_flag=2), "a.ppt").text

        assert "|" not in text

    def test_the_property_is_found_with_its_flags_and_in_the_first_table_of_properties(self):
        """A property's name is its low 14 bits; PowerPoint 2000 keeps it in OfficeArtFOPT (0xF00B)."""
        for kind, name in ((0xF00B, 0x039F), (0xF122, 0x039F | 0x4000)):
            properties = struct.pack("<HHI", 1 << 4, kind, 6) + struct.pack("<HI", name, 1)
            cells = _cells(self._GRID, widths=(500, 900))
            assert "| One | Survey |" in convert(ppt_bytes([("T", [], None)], tables={0: cells}, table_properties=properties),
                                                 "a.ppt").text

    def test_a_left_edge_three_units_off_is_the_column_of_its_edge(self):
        """Edges 0, 3 and 6 are the edges 0 and 6: the cell at 3 is in the first column, not the second."""
        cells = [(0, 0, 6, 100, "a"), (6, 0, 500, 100, "b"), (3, 100, 6, 200, "c"), (6, 100, 500, 200, "d")]
        text = convert(ppt_bytes([("T", [], None)], tables={0: cells}), "a.ppt").text

        assert "| a | b |" in text and "| c | d |" in text

    def test_the_cells_are_written_by_their_place_whatever_their_order(self):
        cells = _cells(self._GRID, widths=(500, 900))
        text = convert(ppt_bytes([("T", [], None)], tables={0: [cells[2], cells[0], cells[3], cells[1]]}), "a.ppt").text

        assert "| Tier | Steps |\n| --- | --- |\n| One | Survey |" in text


class TestPowerPoint95:
    """A PowerPoint 95 presentation keeps another format under the name of the stream: of 207 public presentations two
    were refused for it, 7,056 words, three quarters of all the words the reader lost."""

    _OLD = {"PowerPoint Document": b"\x03\x00\x00\x00\xff\xff\x00\x00" + bytes(200), "Current User": bytes(40)}

    def test_the_copy_saved_for_powerpoint_97_is_read(self):
        document, current_user = ppt_bytes(_DECK, streams=True)
        both = ole_file({**self._OLD, "PP97_DUALSTORAGE/PowerPoint Document": document,
                         "PP97_DUALSTORAGE/Current User": current_user})

        result = convert(both, "deck.ppt")

        assert result.text == convert(ppt_bytes(_DECK), "deck.ppt").text
        assert result.warnings == [legacy.NATIVE_PPT_WARNING]

    def test_the_text_stream_is_read_when_there_is_no_such_copy(self):
        text = "Goals\x0bfor the year\rShip by April\r\r# not a heading\rCaf\xe9\tnow\r\r\r".encode("cp1252")

        result = convert(ole_container({**self._OLD, "Text_Content": text}), "deck.ppt")

        assert result.text == "Goals\n\nfor the year\n\nShip by April\n\n\\# not a heading\n\nCaf\u00e9 now"
        assert result.warnings == [legacy.NATIVE_PPT95_WARNING]

    def test_a_presentation_that_reads_is_not_read_from_its_text_stream(self):
        document, current_user = ppt_bytes(_DECK, streams=True)
        deck = ole_file({"PowerPoint Document": document, "Current User": current_user, "Text_Content": b"Other words\r"})

        result = convert(deck, "deck.ppt")

        assert "Other words" not in result.text
        assert "## Slide 1: Goals" in result.text

    @pytest.mark.parametrize("more", [{}, {"Text_Content": b"\r\r \x0b\r"}, {"PP97_DUALSTORAGE/PowerPoint Document": bytes(300),
                                                                           "PP97_DUALSTORAGE/Current User": bytes(40)}])
    def test_nothing_to_read_is_refused_with_the_advice(self, more):
        with pytest.raises(UnsupportedFormatError, match="need LibreOffice"):
            convert(ole_file({**self._OLD, **more}), "deck.ppt")

    def test_a_damaged_powerpoint_97_file_is_not_read_from_a_text_stream(self):
        # the review: half a presentation and a stream of that name gave the words of the stream
        document, current_user = ppt_bytes(_DECK, streams=True)
        deck = ole_file({"PowerPoint Document": document[:len(document) // 2], "Current User": current_user,
                         "Text_Content": b"Other words\r"})

        with pytest.raises(UnsupportedFormatError, match="need LibreOffice"):
            convert(deck, "deck.ppt")

    def test_a_copy_that_does_not_read_leaves_the_text_stream(self):
        deck = ole_file({**self._OLD, "PP97_DUALSTORAGE/PowerPoint Document": bytes(300),
                         "PP97_DUALSTORAGE/Current User": bytes(40), "Text_Content": b"Goals\r"})

        assert convert(deck, "deck.ppt").text == "Goals"

    def test_a_copy_that_says_it_is_encrypted_is_reported(self):
        document, current_user = ppt_bytes(_DECK, streams=True)
        locked = bytearray(current_user)
        struct.pack_into("<I", locked, 12, 0xF3D1C4DF)
        deck = ole_file({**self._OLD, "PP97_DUALSTORAGE/PowerPoint Document": document,
                         "PP97_DUALSTORAGE/Current User": bytes(locked)})

        with pytest.raises(EncryptedDocumentError):
            convert(deck, "deck.ppt")

    def test_no_more_of_the_text_stream_is_decoded_than_can_be_written(self, monkeypatch):
        # the review: a stream of 51 MB took 20 seconds and 1.7 GB before the limit of characters cut it
        sizes = []
        decode = legacy.decode_text
        monkeypatch.setattr(legacy, "decode_text", lambda data: sizes.append(len(data)) or decode(data))

        result = convert(ole_file({**self._OLD, "Text_Content": b"word\r" * 400_000}), "deck.ppt", ConvertOptions(max_chars=1000))

        assert sizes == [4 * 1000 + 4096]
        assert result.text.startswith("word\n\nword")

    def test_without_a_limit_on_characters(self):
        """It was refused as a corrupted file: the cut of the text was counted from the limit."""
        data = ole_container({**self._OLD, "Text_Content": b"Goals\rShip by April\r"})

        assert convert(data, "deck.ppt", ConvertOptions(max_chars=None)).text == "Goals\n\nShip by April"

    def test_the_code_page_is_read_from_the_text_and_bytes_that_are_no_text_are_said(self):
        korean = "\uc62c\ud574\uc758 \ubaa9\ud45c\ub294 \uc548\uc815\uc801\uc778 \uc11c\ube44\uc2a4\uc785\ub2c8\ub2e4\r".encode("cp949") * 5

        result = convert(ole_container({**self._OLD, "Text_Content": korean}), "deck.ppt")
        garbled = convert(ole_container({**self._OLD, "Text_Content": b"Goals\r" + bytes(range(128, 256)) * 8}), "deck.ppt")

        assert "\uc62c\ud574\uc758 \ubaa9\ud45c\ub294" in result.text
        assert result.warnings == [legacy.NATIVE_PPT95_WARNING]
        assert len(garbled.warnings) == 2 and garbled.warnings[0] == legacy.NATIVE_PPT95_WARNING


class TestSymbolFonts:
    """The characters of a symbol font, kept as U+F020 to U+F0FF, were left out or written as the box of another font:
    42 of 207 public presentations lost a Greek letter, an arrow or a sign."""

    _FONTS = ["Arial", "Symbol", "Wingdings", "Wingdings 3"]

    def _deck(self, text, runs, **more):
        return ppt_bytes([("T", [(4, text)], None)], fonts=self._FONTS, styles={text: runs}, **more)

    def test_the_font_named_for_symbols_says_what_the_character_is(self):
        text = "290 \uf06dm \uf0ae 3 \uf0e0 end"
        deck = self._deck(text, [(4, 0, None), (1, 0, 1), (2, 0, None), (1, None, 1), (3, 0, None), (1, 0, 2), (5, 0, None)])

        assert "290 \u03bcm \u2192 3 \u2192 end" in convert(deck, "a.ppt").text

    def test_the_text_kept_in_the_list_of_slides_too(self):
        text = "290 \uf06dm"
        deck = self._deck(text, [(4, 0, None), (1, 0, 1), (2, 0, None)], outline=True)

        assert "290 \u03bcm" in convert(deck, "a.ppt").text

    def test_plain_letters_written_in_symbol_are_the_letters_they_show(self):
        # `p/K` with its first letter in Symbol reads pi/K, as on the slide
        deck = self._deck("p/K and p", [(1, 1, None), (9, 0, None)])

        assert "\u03c0/K and p" in convert(deck, "a.ppt").text

    def test_each_symbol_font_is_read_by_its_own_table(self):
        # one number is a box in Wingdings and an arrow in Wingdings 3: main wrote the box for every font
        deck = self._deck("a \uf06e b", [(2, 0, None), (1, 0, 3), (3, 0, None)])

        assert "a \u2194 b" in convert(deck, "a.ppt").text

    @pytest.mark.parametrize("runs", [
        [(3, 0, None), (1, 0, 1), (9, 0, None)],  # the runs count more characters than the text has
        [(3, 0, None), (1, 0, 1)],  # or fewer
        struct.pack("<IHI", 7, 0, 0) + struct.pack("<II", 7, 0x800000),  # the record ends before the font it promises
        struct.pack("<IHI", 7, 0, 0x100000) + struct.pack("<H", 60000),  # tab stops beyond the record
        b"",
    ])
    def test_a_record_that_does_not_count_the_text_changes_nothing(self, runs):
        text = "290 \uf06dm"
        plain = convert(ppt_bytes([("T", [(4, text)], None)], fonts=self._FONTS), "a.ppt").text

        assert convert(self._deck(text, runs), "a.ppt").text == plain

    def test_a_font_the_document_does_not_name_changes_nothing(self):
        text = "290 \uf06dm"
        plain = convert(ppt_bytes([("T", [(4, text)], None)]), "a.ppt").text
        deck = ppt_bytes([("T", [(4, text)], None)], styles={text: [(4, 0, None), (1, 0, 1), (2, 0, None)]})

        assert convert(deck, "a.ppt").text == plain

    def test_runs_of_no_characters_are_not_kept(self):
        empty = struct.pack("<II", 0, 0) * 1000
        record = struct.pack("<IHI", 7, 0, 0) + empty + struct.pack("<IIH", 7, 0x10000, 1)

        assert _ppt_binary._fonts_of_characters(record, 0, len(record), 6) == [(7, 1, 1, 0)]


class TestEmphasisAndScripts:
    """Bold, italic, raised and lowered runs, from the record of how a text is written, as PPTX writes them: of 207
    public presentations 137 hold one, and `x2` stood for x squared."""

    _TEXT = "A bold word and x2 in H2O"
    _RUNS = [(2, None, None), (4, None, None, 1), (11, None, None), (1, None, None, 4), (5, None, None), (1, None, None, 8),
             (2, None, None)]

    def _text(self, slides, styles, options=None, **more):
        return convert(ppt_bytes(slides, styles=styles, **more), "a.ppt", options or ConvertOptions()).text

    def test_runs_are_marked_in_a_text_box_and_in_a_list(self):
        assert self._text([("T", [(4, self._TEXT)], None)], {self._TEXT: self._RUNS}) == (
            "## Slide 1: T\n\nA **bold** word and x^2 in H_2O")
        assert self._text([("T", [(1, self._TEXT)], None)], {self._TEXT: self._RUNS}) == (
            "## Slide 1: T\n\n- A **bold** word and x^2 in H_2O")

    def test_without_emphasis_the_raised_and_lowered_stay(self):
        text = self._text([("T", [(4, self._TEXT)], None)], {self._TEXT: self._RUNS}, ConvertOptions(keep_emphasis=False))

        assert text == "## Slide 1: T\n\nA bold word and x^2 in H_2O"

    @pytest.mark.parametrize("outline", [False, True])
    def test_a_title_and_the_notes_are_plain_text_as_in_pptx(self, outline):
        text = self._text([(self._TEXT, [], self._TEXT)], {self._TEXT: self._RUNS}, outline=outline)

        assert text == "## Slide 1: A bold word and x2 in H2O\n\n> Speaker notes: A bold word and x2 in H2O"

    def test_a_line_bold_throughout_is_not_marked(self):
        lines = "All bold\rsecond line"

        assert self._text([("T", [(4, lines)], None)], {lines: [(9, None, None, 1), (12, None, None)]}) == (
            "## Slide 1: T\n\nAll bold\n\nsecond line")

    def test_a_run_over_two_lines_is_marked_in_each(self):
        lines = "one two\rthree four"

        assert self._text([("T", [(4, lines)], None)], {lines: [(4, None, None), (9, None, None, 3), (6, None, None)]}) == (
            "## Slide 1: T\n\none ***two***\n\n***three*** four")

    def test_the_cells_of_a_table(self):
        styles = {"Tier": [(2, None, None, 2), (3, None, None)], "x2": [(1, None, None), (2, None, None, 4)]}
        text = self._text([("T", [], None)], styles, tables={0: [(0, 0, 100, 100, "Tier"), (100, 0, 200, 100, "x2")]})

        assert "| *Ti*er | x^2 |" in text

    def test_a_character_of_the_file_that_is_a_mark_is_no_mark(self):
        text = "a\x0eb c"

        assert self._text([("T", [(4, text)], None)], {text: [(2, None, None, 1), (4, None, None)]}) == "## Slide 1: T\n\nab c"

    def test_a_look_the_mask_does_not_set_is_not_read(self):
        # the bits of bold and italic count only when the mask says the run sets them
        record = struct.pack("<IHI", 5, 0, 0) + struct.pack("<IIH", 5, 0x10, 3)

        assert _ppt_binary._fonts_of_characters(record, 0, len(record), 4) == [(5, -1, -1, 0)]

    def test_a_paragraph_is_resolved_whole_over_its_line_breaks(self):
        # the review: a bold line before a break of the line (U+000B) was "bold throughout" and lost its marks; PPTX
        # resolves the paragraph, and so does this reader. The lines are still written one by one
        text = "Head\x0bplain line\rAll\x0bbold"
        runs = [(4, None, None, 1), (12, None, None), (9, None, None, 1)]

        assert self._text([("T", [(4, text)], None)], {text: runs}) == "## Slide 1: T\n\n**Head**\n\nplain line\n\nAll\n\nbold"
        assert self._text([("T", [(1, text)], None)], {text: runs}) == "## Slide 1: T\n\n- **Head**\n- plain line\n- All\n- bold"

    def test_a_break_of_the_line_in_a_cell_and_in_the_notes(self):
        text = self._text([("T", [], "one\x0btwo")], {"a\x0bb": [(1, None, None, 2), (3, None, None)]},
                          tables={0: [(0, 0, 100, 100, "a\x0bb"), (100, 0, 200, 100, "c")]})

        assert "| *a*<br>b | c |" in text
        assert "> Speaker notes: one\n> two" in text

    def test_no_more_lines_are_marked_than_the_bound(self, monkeypatch):
        # the review: six million characters in runs of two took 12 seconds and 2 GB, a million lines in one bold run 5 s
        monkeypatch.setattr(_ppt_binary, "_MARKS_MAX", 2)
        text = "a 1\rb 2\rc 3\rd 4"
        runs = [(1, None, None, 2), (3, None, None)] * 4
        lines = "p\nq\nr\ns t"  # as the reader holds a text: a paragraph ends at a line feed

        assert convert(ppt_bytes([("T", [(4, text)], None)], styles={text: runs}), "a.ppt").text == (
            "## Slide 1: T\n\n*a* 1\n\n*b* 2\n\nc 3\n\nd 4")
        marked = _ppt_binary._Records(b"")
        marked._fonts = {}
        record = struct.pack("<IHI", len(lines) + 1, 0, 0) + struct.pack("<IIH", 7, 3, 2) + struct.pack("<II", 3, 0)
        assert marked._with_symbols(lines, 0, len(record)) == lines  # nothing to read: the stream is empty
        marked = _ppt_binary._Records(record)
        assert marked._with_symbols(lines, 0, len(record)).count("\x10") == 2


class TestLevelsOfBodyParagraphs:
    """A paragraph of a body placeholder is at one of five levels, kept in the record of how the text is written. It was
    read and dropped: the same slide read as PPTX has nested items, 5,893 of them in 198 public presentations, and
    here every paragraph was an item of one flat list."""

    @staticmethod
    def _style(text: str, levels: list[int], *, bold: int = 0) -> bytes:
        """The record for `text`: a run for each paragraph at its level (the mark of the end counted in the last), then
        one run of characters, the first `bold` of them bold."""
        paragraphs = text.split("\r")
        body = b"".join(struct.pack("<IHI", len(paragraph) + 1, level, 0) for paragraph, level in zip(paragraphs, levels, strict=True))
        if bold:
            return body + struct.pack("<IIH", bold, 3, 1) + struct.pack("<II", len(text) + 1 - bold, 0)
        return body + struct.pack("<II", len(text) + 1, 0)

    def _text(self, text, levels, kind=1, **more):
        return convert(ppt_bytes([("T", [(kind, text)], None)], styles={text: self._style(text, levels)}, **more), "a.ppt").text

    def test_paragraphs_are_items_as_deep_as_their_level(self):
        text = "Fruit\rApple\rRed apple\rPear\rVegetables"

        assert self._text(text, [0, 1, 2, 1, 0]) == (
            "## Slide 1: T\n\n- Fruit\n  - Apple\n    - Red apple\n  - Pear\n- Vegetables")

    def test_text_kept_in_the_list_of_slides_has_its_levels_too(self):
        text = "Fruit\rApple"

        assert self._text(text, [0, 1], outline=True) == "## Slide 1: T\n\n- Fruit\n  - Apple"

    def test_one_run_of_paragraphs_gives_its_level_to_each(self):
        text = "a\rb\rc\rd"
        record = struct.pack("<IHI", 2, 0, 0) + struct.pack("<IHI", 6, 1, 0) + struct.pack("<II", 8, 0)

        assert convert(ppt_bytes([("T", [(1, text)], None)], styles={text: record}), "a.ppt").text == (
            "## Slide 1: T\n\n- a\n  - b\n  - c\n  - d")

    def test_lines_of_one_paragraph_share_its_level(self):
        assert self._text("Fruit\rApple\x0bor pear", [0, 1]) == "## Slide 1: T\n\n- Fruit\n  - Apple\n  - or pear"

    def test_level_past_the_fifth_is_the_fifth(self):
        assert self._text("a\rb", [0, 9]) == "## Slide 1: T\n\n- a\n  - b"

    def test_emphasis_of_a_nested_paragraph_is_kept(self):
        # a line bold throughout is left unmarked, as in PPTX: part of this one is
        text = "Apple pie\rFruit"
        styled = ppt_bytes([("T", [(1, text)], None)], styles={text: self._style(text, [1, 0], bold=5)})

        assert convert(styled, "a.ppt").text == "## Slide 1: T\n\n  - **Apple** pie\n- Fruit"

    def test_text_box_that_is_no_body_stays_paragraphs(self):
        assert self._text("Fruit\rApple", [0, 1], kind=4) == "## Slide 1: T\n\nFruit\n\nApple"

    def test_level_marks_do_not_reach_a_cell_or_the_notes(self):
        text = "Fruit\rApple"
        deck = ppt_bytes([("T", [], None)], styles={text: self._style(text, [0, 1])}, tables={0: [(0, 0, 100, 100, text), (100, 0, 200, 100, "c")]})

        assert _ppt_binary.LEVEL_MARK not in convert(deck, "a.ppt").text

    def test_character_of_the_file_that_is_the_mark_is_no_text(self):
        text = "Fruit\r\x15\x15Apple"

        assert convert(ppt_bytes([("T", [(1, text)], None)]), "a.ppt").text == "## Slide 1: T\n\n- Fruit\n- Apple"

    def test_record_that_does_not_count_the_text_gives_no_level(self):
        text = "Fruit\rApple"
        record = struct.pack("<IHI", 3, 1, 0) + struct.pack("<II", len(text) + 1, 0)

        assert convert(ppt_bytes([("T", [(1, text)], None)], styles={text: record}), "a.ppt").text == "## Slide 1: T\n\n- Fruit\n- Apple"


class TestPictures:
    """The pictures of a slide, from the stream "Pictures" through the document's picture store."""

    _STORE = [xls_png_blip(png_bytes(200, 120)), xls_png_blip(png_bytes(140, 90, seed=3))]

    def _result(self, pictures, *, texts=((0, "One"), (4, "First text.")), store=None, options=None, **more):
        title, *rest = [text for _, text in texts] or [None]
        slides = [(title, [(4, text) for text in rest], None), ("Two", [(4, "Second text.")], None)]
        return convert(ppt_bytes(slides, store=store or self._STORE, pictures=pictures, **more), "deck.ppt", options or ConvertOptions())

    def test_a_picture_stands_on_its_slide(self):
        """Neither the order of the store nor that of the stream says the slide: the shape does."""
        result = self._result({0: [(2, 0)], 1: [(1, 0)]})

        assert result.text == ("## Slide 1: One\n\nFirst text.\n\n[Image]\n\n## Slide 2: Two\n\nSecond text.\n\n[Image]")
        assert [(image.width, image.height) for image in result.images] == [(140, 90), (200, 120)]
        assert result.warnings == [legacy.NATIVE_PPT_WARNING]

    def test_a_picture_not_on_a_slide_is_left_out(self):
        """The store keeps pictures of deleted slides, masters and backgrounds too."""
        result = self._result({0: [(1, 0x0008), (1, 0x0400), (0, 0), (9, 0)]})

        assert result.images == [] and "[Image" not in result.text

    @pytest.mark.parametrize("properties, shown", [
        (((0x0180, 3), (0x4186, 1)), True),
        (((0x0180, 3), (0x4186, 1), (0x01BF, 0x00100010)), True),
        (((0x0180, 3), (0x4186, 1), (0x01BF, 0x00100000)), False),   # not filled
        (((0x0180, 2), (0x4186, 1)), False),                         # a texture
        (((0x4186, 1),), False),
    ])
    def test_a_shape_filled_with_a_picture(self, properties, shown):
        assert bool(self._result({0: [(0, 0, properties)]}).images) == shown

    def test_a_slide_of_a_picture_keeps_the_text_of_the_list_of_slides(self):
        """A shape with a picture is no text: the text kept in the list of slides was taken only for a slide without any."""
        data = ppt_bytes([("Goals", [], None)], store=self._STORE, pictures={0: [(1, 0)]}, outline=True)
        stream_text = convert(data.replace(struct.pack("<HHII", 0, 0x0F9E, 4, 0), struct.pack("<HHII", 0, 0x0F9D, 4, 0)), "deck.ppt").text

        assert stream_text == "## Slide 1: Goals\n\n[Image]"

    def test_a_drawing_gives_the_text_drawn_in_it(self):
        result = self._result({0: [(1, 0)]}, store=[xls_emf_blip(emf_bytes([("Q3 revenue", 0, 0)]))])

        assert "[Image: Q3 revenue]" in result.text and any("unreadable format" in warning for warning in result.warnings)

    def test_the_picture_of_an_equation_is_its_latex(self):
        from tests.builder import equation_object, mtef_char, mtef_equation, mtef_line

        equation = equation_object(mtef_equation(mtef_line(mtef_char("x"))))
        data = ppt_bytes([("Math", [], None)], objects={0: (equation, "Equation.3", True)}, store=self._STORE, object_picture=1)

        result = convert(data, "deck.ppt")
        assert "$x$" in result.text and result.images == []

    def test_a_picture_that_cannot_be_read_leaves_its_place(self):
        broken = self._STORE[0][:4] + struct.pack("<I", 10 ** 6) + self._STORE[0][8:]
        for store in ([broken], [None, broken]):
            result = self._result({0: [(len(store), 0)]}, store=store)

            assert "First text.\n\n[Image]" in result.text and result.images == []
            assert any("unreadable format" in warning for warning in result.warnings)

    def test_no_pictures_on_request(self):
        result = self._result({0: [(1, 0)]}, options=ConvertOptions(extract_images=False))

        assert result.images == [] and "[Image" not in result.text

    def test_the_budget_of_decompressed_pictures(self):
        blips = [xls_emf_blip(emf_bytes([(text, 0, 0)]) + bytes(3_000_000)) for text in ("first", "second")]

        text = self._result({0: [(1, 0), (2, 0), (1, 0)]}, store=blips, options=ConvertOptions(max_uncompressed_bytes=5_000_000)).text
        assert text.count("[Image: first]") == 2 and "second" not in text

    def test_a_hidden_shape_shows_none(self):
        hidden, stated_visible = 0x00020002, 0x00020000
        for flags, shown in ((hidden, 0), (stated_visible, 1), (0x0002, 1)):
            assert len(self._result({0: [(0, 0, ((0x4104, 1), (0x03BF, flags)))]}).images) == shown
            assert len(self._result({0: [(1, 0, (), ((0x03BF, flags),)), (2, 0)]}).images) == shown + 1

    def test_a_picture_after_one_not_shown_is(self):
        assert len(self._result({0: [(1, 0x0008), (2, 0)]}).images) == 1

    def test_a_picture_before_an_equation_is_not_the_equations(self):
        from tests.builder import equation_object, mtef_char, mtef_equation, mtef_line

        data = ppt_bytes([("Math", [], None)], objects={0: (equation_object(mtef_equation(mtef_line(mtef_char("x")))), "Equation.3", True)},
                         store=self._STORE, pictures={0: [(1, 0)]}, pictures_first=True)

        assert convert(data, "deck.ppt").text == "## Slide 1: Math\n\n[Image]\n\n$x$"

    def test_a_picture_on_a_notes_page_is_left_out(self):
        data = ppt_bytes([("One", [], "Say this.")], store=self._STORE, notes_picture=1)

        assert convert(data, "deck.ppt").text == "## Slide 1: One\n\n> Speaker notes: Say this."

    @pytest.mark.parametrize("colours", [0xFFFFFFFF, 10 ** 6])
    def test_a_damaged_picture_does_not_cost_the_text(self, colours):
        """The count of colours of a bitmap past every size was an error that took the document with it."""
        header = struct.pack("<IiiHHIIiiII", 40, 70, 70, 1, 24, 0, 0, 0, 0, colours, 0)
        blip = struct.pack("<HHI", 0x7A80, 0xF01F, 17 + 40 + 100) + bytes(17) + header + bytes(100)
        result = self._result({0: [(1, 0), (2, 0)]}, store=[blip, self._STORE[0]])

        assert "First text.\n\n[Image]\n\n[Image]" in result.text and len(result.images) == 1

    def test_a_metafile_past_the_budget_does_not_cost_the_text(self):
        """One kept without compression took the budget below nothing, and the next was an error."""
        plain = emf_bytes([("first", 0, 0)]) + bytes(300_000)
        raw = struct.pack("<HHI", 0x3D40, 0xF01A, 50 + len(plain)) + bytes(16) + struct.pack("<I24xIBB", len(plain), len(plain), 0xFE, 0xFE) + plain
        store = [raw, xls_emf_blip(emf_bytes([("second", 0, 0)]))]
        pictures = PictureStream(b"".join(store), InflateBudget(len(plain)))

        assert pictures.file(0) == plain and pictures.file(len(raw)) == b""

    @pytest.mark.parametrize("kind, instance", [(0xF01D, 0x46A0), (0xF01A, 0x3D40)])
    def test_records_inside_each_other_take_no_more_than_the_stream(self, kind, instance):
        """A thousand records of a picture, each within the one before, were a thousand copies of the stream."""
        size, count = 400_000, 1000
        stream = bytearray(size)
        for place in range(0, 8 * count, 8):
            struct.pack_into("<HHI", stream, place, instance, kind, size - place - 8)
        stream[8 * count:] = b"\xfe" * (size - 8 * count)   # (of a metafile: kept without compression)
        pictures = PictureStream(bytes(stream), InflateBudget(10 ** 9))

        assert sum(len(pictures.file(place)) for place in range(0, 8 * count, 8)) <= size

    def test_bounds(self, monkeypatch):
        monkeypatch.setattr(_ppt_binary, "_PICTURES_MAX", 3)
        assert self._result({0: [(1, 0)] * 2, 1: [(2, 0)] * 2}).text.count("[Image") == 3
        monkeypatch.setattr(_ppt_binary, "_PROPERTIES_MAX", 3)
        assert self._result({0: [(1, 0)], 1: [(2, 0)]}).text.count("[Image") == 1

    def test_the_copy_for_powerpoint_97_has_its_own(self):
        inner, current = ppt_bytes([("Both", [], None)], store=self._STORE, pictures={0: [(1, 0)]}, streams=True)
        data = ole_file({"Current User": bytes(20), "PowerPoint Document": bytes(64), "PP97_DUALSTORAGE/Current User": current,
                         "PP97_DUALSTORAGE/PowerPoint Document": inner, "PP97_DUALSTORAGE/Pictures": b"".join(self._STORE)})

        assert convert(data, "deck.ppt").text == "## Slide 1: Both\n\n[Image]"
