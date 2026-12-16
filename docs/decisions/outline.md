# Outline decisions

Deliberate decisions of `ConversionResult.outline` (`outline.py`): where the headings and tables of a result are. The rule is the same as in [extractors.md](extractors.md): do not revert a decision without a new document that justifies it.

| Decision | Why | Pinned by |
| --- | --- | --- |
| The structure is read back from the finished text, and not carried from the readers as blocks of their own. It is read on each call and kept nowhere | What is said is what stands in `text`, at its offsets, also after a description or a cut at the limit; no reader and no byte of the text changed for it. Over 4,821 documents of the corpora every heading (15,759) and Markdown table (3,762) of the text the converter wrote was where a CommonMark parser finds it, and none was found that is none; the reading takes about 60 ms for 500,000 characters | `test_outline.py::TestOffsets` |
| Every line that is not blank is in exactly one block (`outline.blocks`) | What is built on the blocks can lose nothing | `test_outline.py::TestOffsets::test_the_blocks_cover_the_text` |
| A method, `result.outline()`, not a property | It reads the whole text each time, which a property hides | `test_outline.py::TestOffsets::test_asking_changes_nothing` |
| Plain text (TXT and the code and data files read as such) has no headings and no tables | A line starting with `#` is a comment of a script there | `test_outline.py::TestHeadings::test_plain_text_has_none` |
| What stands on a slide or a sheet is under its heading, whatever the levels, and the next slide or sheet starts anew. A heading on a page of a PDF holds on the next pages | A slide can hold a heading of a higher level than its own `## Slide 1`; a chapter runs over pages | `test_outline.py::TestPaths` |
| An HTML table is one only when a row follows its tag and its end is in the section (or the text was cut at the limit inside it) | A line of prose that starts with `<table>` would have taken everything after it | `test_outline.py::TestTables::test_a_tag_in_prose_is_no_table` |
| In Markdown an author wrote, a line of text over a line of three or more equals signs is a heading of level 1. With hyphens it is not. Known accepted gap: a title underlined with hyphens | Of the lines over equals signs nearly all were titles (292 in six files); over hyphens stood the last line of a broken table, or the settings at the top of a file | `test_outline.py::TestHeadings::test_an_underlined_title_of_a_markdown_file` |
| A heading without text (`#` alone) is not listed | Nothing to name or to stand under | `test_outline.py::TestHeadings::test_forms_only_an_author_writes` |
