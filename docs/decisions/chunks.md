# Chunk decisions

Deliberate decisions of `ConversionResult.chunks` (`chunks.py`): the text cut into pieces for search. The rule is the same as in [extractors.md](extractors.md): do not revert a decision without a new document that justifies it.

Measured with BM25 over up to 120 documents of each format in one index, pieces of 400 and 1,000 characters, the place of the question among the first three pieces, against LangChain's recursive splitter. A row counts as found when all of it is in the piece, with or without its header: to ask for the header in the piece gave XLSX 70 % against 56 %, and said nothing but that the header is repeated.

| Question (number asked), 1,000 characters | Recursive | `chunks` |
| --- | --- | --- |
| 4 words of a sentence: PDF (400), HWPX (360) | 95 %, 94 % | 94 %, 94 % |
| 2 words and the heading: PDF (400), HWPX (344), PPTX (90), DOCX (40) | 66 %, 74 %, 83 %, 57 % | 84 %, 82 %, 99 %, 85 % |
| Words of a row: PDF (271), XLSX (178), HWPX (158) | 99 %, 88 %, 79 % | 97 %, 86 %, 80 % |
| The row and the name of a column: PDF (196), HWPX (142), XLSX (129) | 99 %, 68 %, 74 % | 99 %, 78 %, 74 % |

At 400 characters rows are cut under their header more often, and words of a row find the whole of it less often: PDF 94 % against 98 %, PPTX 71 % against 86 % (28 asked), DOCX 56 % against 81 % (16).

| Decision | Why | Pinned by |
| --- | --- | --- |
| Nothing of the text is in no piece, except page markers, the mark or number of a list before a heading, placeholders that stand alone and the number of a slide or a sheet with nothing on it | A piece that is missing is an answer that is never found, and nobody sees it. Checked by counting the letters of each of the 534,268 blocks of 4,821 documents of the corpora and 3,286 web pages in the pieces from there | `test_chunks.py` (`_check`) |
| A piece is cut from the blocks of `outline.blocks`, and what is written is put together anew: headings with their signs, the header of a table, fences. `start` and `end` say where the content is from | A slice of the text cannot hold what stands pages before it | `test_chunks.py::TestHeadings::test_each_chunk_begins_with_its_headings` |
| A heading begins a new piece once the one before is half full, and not always | A piece for each heading made up to 40 % more of them and found less (HWPX 76 % against 82 %, at 2,000 characters 76 % against 90 %) | `test_chunks.py::TestHeadings::test_a_heading_begins_a_new_chunk_once_one_is_half_full` |
| The headings take at most a third of a piece, and the outermost are left out first | Titles of whole sentences would have left no room. The innermost says the most of what is under it | `test_chunks.py::TestHeadings::test_headings_take_at_most_a_third` |
| A row that does not fit with the header is cut inside its cells, each part under the header and the first cell | A part of a row without its column says a number of nothing | `test_chunks.py::TestTables::test_a_row_too_long_is_cut_in_its_cells_under_its_name` |
| A header that takes more than half of a piece is written once, as a row like the others. Where the bars and tags of one row would take as much, its cells are written as lines, and the header before it if no piece had it yet. Known accepted gap: the pieces of a wide sheet say no columns (at 1,000 characters 102 of the 775 Markdown tables that are cut) | A sheet of 200 columns would be all header and bars | `test_chunks.py::TestTables::test_a_header_there_is_no_room_for_is_written_once`, `test_the_header_comes_back_after_a_row_there_was_no_room_for` |
| The short line right above a table goes with it into the next piece | 507 of 2,208 such lines were left at the end of the piece before, captions and units among them | `test_chunks.py::TestTables::test_the_caption_goes_with_its_table` |
| In a PDF a paragraph is cut after a sentence before it is cut after a line | 1,435 of the 1,475 cuts at a line of a PDF were inside a sentence | `test_chunks.py::TestText::test_the_lines_of_a_pdf_are_no_ends` |
| The cells of an HTML table that reach over a cut are written in both pieces | The cells after them would stand in other columns: the name of a person stood beside the work of another. About 56,000 rows of the HTML tables of the corpora and web pages were compared with the original, none out of its column. Their texts take at most a quarter of a piece, or a table with many tall cells grew 26 times as long | `test_chunks.py::TestTables::test_every_value_stays_in_its_row_and_column`, `test_tall_cells_do_not_multiply_the_text` |
| No overlap | An overlap of a fifth in LangChain's splitter found no more (PDF 95 % and 95 %) and makes a tenth more pieces | |
| The size is in characters, or what a function the caller gives counts | A tokenizer would be a dependency, and belongs to the model | `test_chunks.py::TestLength::test_another_measure` |
| HTML tables in a Markdown file an author wrote are cut as text. Known accepted gap | Their tags have any form; the converter's have one | |
