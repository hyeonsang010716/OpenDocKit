# Office decisions: code in DOCX and ODT

Deliberate decisions of the DOCX and ODT extractors about paragraphs of code (`src/opendockit/extractors/_code_styles.py`).
The rule is the same as in [office.md](office.md): do not revert the decisions in this table. To change one, change its pinning test first and write the reason in the same row.

## Code in DOCX and ODT

| Decision | Why | Pinned by |
| --- | --- | --- |
| Paragraphs of a DOCX or ODT in a style whose name says code (`Source Code`, what Pandoc writes; `Code Block`) are one code block with their indentation and blank lines (`_code_styles.CodeParagraphs`). In a style for typed text (`HTML Preformatted`, `Preformatted Text`, `Code`, `Verbatim`) or one based on either, only when their lines read as code, by the rule of the listings of a PDF (`_code_lines._read_as_code`, [pdf-code.md](pdf-code.md)). The font alone says nothing | Each line was a paragraph of its own without its spaces, and a comment (`# …`) had a backslash in DOCX and was a heading in ODT. The name `HTML Preformatted` does not say code: of 803 local Word files the three real documents that use it hold a review of the press, a form and a line of a table, none of them code, and as code blocks they would have been worse than before | `test_code_styles.py::TestDocx`, `test_code_styles.py::TestOdt`, `test_code_styles.py::TestNothingElseChanges` |
| The body is read as it always was, and the code blocks are put in the place of the blocks written for the paragraphs afterwards (`CodeParagraphs.write`), only where they hold the same characters. A paragraph with a picture, a note, a field, a tracked deletion, a struck, raised or hidden run or a list number ends the run or leaves it as it was. Only paragraphs of the body itself: not those of cells, text boxes, headers and notes | Numbers, headings, notes and the character limit are settled by then, so nothing else in a document can change. The address of a link on a word of the code is an example of what would be lost: such a run stays text | `test_code_styles.py::TestNothingIsLost` |
| A run is read to its end past the character limit, 100,000 characters at most, and counted without the backslashes a code block has not (`CodeParagraphs.reads_on`) | Whether a run is code is decided on the whole of it: stopped at the limit, the cut text would not be the front of the full one | `test_code_styles.py::TestCharacterLimit` |

Known limitations: code set in a typewriter font without a style for it is text as before; so is code in a table cell, and code in RTF.
