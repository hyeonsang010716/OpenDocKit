# Chunk decisions

Deliberate decisions of `ConversionResult.chunks` (`chunks.py`): the text cut into pieces for search. The rule is the same as in [extractors.md](extractors.md): do not revert a decision without a new document that justifies it.

Measured with BM25 over 60 documents of each format in one index, pieces of 400, 1,000 and 2,000 characters, the place of the question among the first three. "Fair" questions hold words of the body only; "named" ones hold the heading or the column header too, which favours pieces that repeat them. On the fair ones the pieces do as well as LangChain's recursive splitter (PDF 96 % and 97 %, HWPX 99 % and 99 %), on the named ones clearly better (PDF 85 % and 70 %, DOCX 90 % and 57 %, XLSX rows 70 % and 56 %). What is claimed in the documentation is that and no more.

| Decision | Why | Pinned by |
| --- | --- | --- |
| Nothing of the text is in no piece, except page markers, placeholders that stand alone and the number of a slide or a sheet with nothing on it | A piece that is missing is an answer that is never found, and nobody sees it. Checked by counting the letters of each of the 534,268 blocks of 4,821 documents of the corpora and 3,286 web pages in the pieces from there | `test_chunks.py` (`_check`) |
| A piece is cut from the blocks of `outline.blocks`, and what is written is put together anew: headings with their signs, the header of a table, fences. `start` and `end` say where the content is from | A slice of the text cannot hold what stands pages before it | `test_chunks.py::TestHeadings::test_each_chunk_begins_with_its_headings` |
| A heading begins a new piece once the one before is half full, and not always | A piece for each heading made up to 40 % more of them and found less (HWPX 76 % against 82 %, at 2,000 characters 76 % against 90 %) | `test_chunks.py::TestHeadings::test_a_heading_goes_with_what_is_under_it`, `test_the_path_is_what_all_of_it_stands_under` |
| The headings take at most a third of a piece, and the outermost are left out first | Titles of whole sentences would have left no room. The innermost says the most of what is under it | `test_chunks.py::TestHeadings::test_headings_take_at_most_a_third` |
| A row that does not fit with the header is cut inside its cells, each part under the header and the first cell | A part of a row without its column says a number of nothing | `test_chunks.py::TestTables::test_a_row_too_long_is_cut_in_its_cells_under_its_name` |
| Where the header, bars and tags would take more than half of a piece, the header is a row like the others and cells are written as lines | A sheet of 200 columns would be all bars | `test_chunks.py::TestTables::test_a_header_there_is_no_room_for_is_written_once` |
| The cells of an HTML table that reach over a cut are written in both pieces | The cells after them would stand in other columns | `test_chunks.py::TestTables::test_a_cell_over_rows_of_two_pieces_is_in_both` |
| No overlap | An overlap of a fifth in LangChain's splitter found no more (PDF 96 % against 97 %) and makes a tenth more pieces | |
| The size is in characters, or what a function the caller gives counts | A tokenizer would be a dependency, and belongs to the model | `test_chunks.py::TestLength::test_another_measure` |
| HTML tables in a Markdown file an author wrote are cut as text. Known accepted gap | Their tags have any form; the converter's have one | |
