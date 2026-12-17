# Decisions on headings chosen by a model

Deliberate decisions of `refine_pages` (`refine.py`) and `_heading_edits.py`: a vision model says which lines of a PDF are headings,
and their levels, when it is asked to. For users: [refine.md](../refine.md). What is said of the calls, the pages, the failures and the
providers in [tables-by-model.md](tables-by-model.md) holds here too. The rule is the same as in [extractors.md](extractors.md): do not revert a
decision without a new document that justifies it.

F1 below is that of the headings against the neutral truth (`evals/truths.py`), on the development half: 157 PDFs from the web and 134
Korean ones. "Pairs" are two headings of a document whose order of levels is the one of the truth, as a mean over the documents.

| Decision | Why | Pinned by |
| --- | --- | --- |
| The model names lines and writes none. A heading is taken only when its text is whole lines, one after another, of the blocks it names, and only marks, blank lines and the escape at the start of a line change (`with_headings`, which compares the text before and after) | As for tables: the text of a PDF is right already, and nobody sees a word a model changed | `test_heading_edits.py::TestNotTaken`, `TestHeadings` |
| The model is not shown what the rules marked, and what it does not name is no heading | The rules are wrong as often as they miss: precision 0.654 on the web PDFs | `test_headings_by_model.py::TestQuestions::test_the_headings_of_the_rules_are_not_shown`, `TestHeadings::test_those_the_model_names_and_no_others` |
| Tables and headings are one call | Neither lost by it. Tables 0.761 together and 0.761 alone (two runs each, interval of the difference -0.023 to +0.024); F1 of the headings 0.862 and 0.870 (web), 0.926 and 0.906 (Korean). It costs 13 % more than the tables alone | `test_headings_by_model.py::TestHeadings::test_tables_and_headings_are_one_call` |
| A question about a wrong edit is about the tables alone | What passed stays, the headings too, and it costs no more than before | `TestHeadings::test_the_headings_stay_when_the_tables_are_asked_about_again` |
| The levels are asked for once for the document, with the text of the headings and no picture | How deep a heading stands cannot be seen on its page. Pairs right: 0.89 web and 0.98 Korean by the call, 0.74 and 0.79 by the size of the letters and the numbers, 0.71 and 0.81 by the rules. With the picture of the first page it was better on the web and worse on the Korean PDFs | `TestLevels`, `TestEntryPoints::test_the_question_about_levels_has_no_picture` |
| The levels are asked for a hundred headings at a time, and answered by number | Asked for a list, the model gave 552 levels for 576 headings. By number none was left out | `TestLevels::test_a_long_document_is_asked_about_in_parts` |
| Only the headings of pages the model answered for are in that question, and get levels. One that fails, or is left out by `pages`, keeps its text and levels, though the two scales then stand in one document | `pages` says which pages may leave the house: a title of another went with the levels before a review found it | `TestLevels::test_nothing_of_a_page_left_out_is_sent`, `test_a_page_that_failed_stays_until_it_is_asked_again` |
| A PDF whose bookmarks name every heading the rules found keeps its headings and is not asked about them (`headings_stated`) | Its author said them. In 107 such documents made from Markdown the model took 15 further from what the author wrote and none nearer (MHS 0.990 to 0.940) | `TestNamedByItsAuthor` |
| One whose bookmarks name only some of them is asked about like any other | Keeping the named ones cost more than it gave: F1 0.89 without them, 0.85 with them, 0.81 when the whole document was kept (23 web PDFs). Bookmarks often list other things | – |
| Known accepted gap: a heading that runs into its paragraph (`제1조(목적) 이 기준은`) is not marked | Parting the line there was tried: 15 right and 39 wrong on the web PDFs, where the model names the first words of a paragraph | `test_heading_edits.py::TestNotTaken::test_the_text_stays` |
| The questions are the ones that were measured | A changed question is another method | `test_headings_by_model.py::TestQuestions::test_they_are_the_measured_ones` |

The Korean cards (MHS against the HWPX twins) fall, from 0.869 to 0.719 on the development half. Their gold is our own reading of the twin, which marks
the headings the rules of that reader know. In the eight documents read, the headings it lacks were lines such as `□ 주요 심판결정 사례` and `① 조심
2026서2422`, most of them headings by the neutral truth, and some subtitles of the document (`- … -`) which that truth leaves open. The neutral truth
decides for Korean PDFs (`AGENTS.md`).

Measured with the shipped code, tables and headings together, `gpt-6-luna` on Amazon Bedrock, one run of the holdout by a rule written before it
(1,411 pages, $1.31, 2026-12-17). F1 of the headings: web 0.678 to 0.880 (153 documents, 93 better, 14 worse), Korean 0.713 to 0.847 (91
documents, 35 better, 11 worse). Pairs right: web 0.824 to 0.876, Korean 0.842 to 0.926. TEDS of 132 web tables 0.719 to 0.854, 46
better and 1 worse; of 60 Korean releases 0.956 to 0.959. A table gained in 3 of 99 documents without one. No page failed. MHS against the HWPX
twins 0.861 to 0.717. Only 3 of the 261 documents had bookmarks that name every heading, too few to judge that rule, which was thought of after
the first results of the development half.

The question about headings was not run on Claude or Gemini.

Not built: letting the model say "no heading" in the question about levels (F1 0.868 to 0.852), headings of a paragraph's first words.
