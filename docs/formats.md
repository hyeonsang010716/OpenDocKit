# Output by format

This page describes what the Markdown produced by OpenDocKit looks like for each input format: how a document is split into sections (`result.sections`), and which parts of the document's structure are restored. The rules that apply to every format (format detection, Unicode normalization, how tables and merged cells are written) are at the end. What is *not* restored is listed in [limitations.md](limitations.md); how pictures are handled is in [images.md](images.md).

| Format | Section unit | Marker in `result.text` |
| --- | --- | --- |
| PDF | page | `<!-- Page N -->` |
| DOCX, ODT, RTF, DOC | document | — |
| PPTX, ODP, PPT | slide | `## Slide N: title` |
| XLSX, XLS, ODS, Excel 2003 XML, CSV | sheet | `## Sheet: name` |
| HWP, HWPX | document | — |
| HTML, MHTML, email, EPUB | document | — |
| TXT, MD | document | — |
| Image files | document (multi-page TIFF: page) | `<!-- Page N -->` for multi-page TIFF |

## PDF

Section unit: page (`<!-- Page N -->`). Design notes: [decisions/pdf.md](decisions/pdf.md) and the other `decisions/pdf-*.md` files.

Text flow:

- Reading order, including two-column layouts, two-column layouts with wide line or paragraph spacing, and side-by-side text boxes.
- Headings named by the document's outline (bookmarks): a line whose text is the title of an entry pointing at its page is a
  heading at the entry's depth, one level under it where the title of the document stands over the outline (the title of a
  paper is `#`, its sections `##`). A heading the outline leaves out ('References') has the level of the headings set like it.
- Paragraphs, and headings inferred from font size and weight (a short bold line at about the body size, such as
  `5. The dynamics`, is a heading too). The title of a paper, set over its abstract as the largest paragraph there, is
  a heading however long it is, up to six lines. A paragraph ends where its last line stops short of the edge although the next
  word would have fit there.
- A listing of code in a font of fixed pitch is a code block with its indentation, blank lines and comment columns; line
  numbers beside it are left out. Its lines must read as code: a press release or a receipt in such a font stays text.
- A heading with a decimal section number has the level its number says (`2.1` under `2`, down to `######`), where
  three or more numbered headings count upwards.
- In a Korean document, the numbered title of a section ('1. 사업개요', '2) 신청 방법') and the head of a section
  ('□ 추진 배경') are headings, as in HWP and HWPX.
- **Formulas set with LaTeX → LaTeX** (`$x_i \in \mathbb{R}^n$`), known by their fonts (Computer Modern, Latin Modern, AMS, `tx`, `px`, mathabx,
  Cambria Math and others): raised and lowered letters, fractions, roots, sums and limits. A sign or a letter alone stays text (`the angle θ`).
  Design notes: [decisions/pdf-formulas.md](decisions/pdf-formulas.md).
- Text struck through by a line, or with the tool of a viewer (a strike-out annotation) → `~~text~~`, in paragraphs and tables. An underline is not kept.
- A Korean word that a PDF made by Hangul broke across two lines is written as one word again.
- A word divided with a hyphen at the end of a line is written whole where the document writes it a second time, or where its other words show that the two halves are one word.
- Repeated page headers and page numbers are removed. A header or footer that holds a word found nowhere else in the document (the title of a long list, the name of a journal) is written once, with the first page that has it.
- A header or footer the PDF itself marks as an artifact and repeats on two pages or more is written once, where it first stands, wherever on the page; page numbers marked so are removed.
- Printer's marks outside the trim area (outside the CropBox) are removed, except on rotated pages.
- Text set at an angle (the slanted heads of a table, the names on a map) is read along its own direction and placed at the end of its page; large or pale slanted text is taken for a watermark and left out.
- Text drawn outside the clipping path in force is removed: the end of a cell cut off in a spreadsheet, the text of a frame cropped away in a layout program. Invisible text (the text layer of a scan) is kept.
- Text that cannot be seen on its page is left out, with a warning that names the pages: white on white, transparent, or drawn without ink where no picture lies under it. Text covered by a shape or a picture is still read.
- Diagonal watermarks, fake bold and shadow duplicates are removed.
- Word spacing is restored for text that was placed word by word without space characters.
- Web links (link annotations with an `http`, `https` or `mailto` address) are written as `[text](url)` over the text they
  cover (`keep_links`). A link whose text is its address, or part of it, keeps only the text. An address
  broken over lines is written in one piece where its links say so. In a table a link is
  written only when its text and order are certain.
- Page numbers in a dotted table of contents are kept; the dot leader is reduced to a single ` … `.
- Footnotes are linked as `[^1]` and `[^1]: …` where the page proves it: a short footnote rule (drawn, or typed as a line of em dashes `——————` as in US Supreme
  Court opinions) with smaller notes under it,
  raised note numbers that run on, and exactly one raised mark in the body for each note number, in the order of the notes.
  The note stays at the bottom of its page. Any other page keeps the raised number (`135^1%`) and the note text as they are.

Tables:

- Ruled tables, including tables without left and right borders, dotted cell boundaries, vertically merged values repeated on every row (a value over 100 characters is written once), tables that fill the whole page, and text written rotated inside a cell.
- A ruled table with a cell over several columns is written as HTML with `colspan` and `rowspan`, as the other formats write merged cells. A two-level header is written with its spans too; where they cannot be written, it is combined into one row (`문의 1월 | 문의 2월`). Not for a table given the header of the table on the previous page or one read from right to left: those stay Markdown, the merged text in one of the columns it covers.
- Borderless tables, including splitting two cells that touch because the gap between them is narrow, and tables
  drawn with horizontal rules only (a rule above, under the header and below, as papers set them).
- In a tagged PDF (an export of Word or LibreOffice), a table the tags state is read from them where the page agrees, as HTML with the spans the tags state when a cell spans columns.
- In a PDF saved by Hangul (Producer `Hancom PDF`), tables are read from the clip the program sets around each cell: columns, rows, merged cells and tables inside cells, with or without rules.
- A table Microsoft Word wrote without borders is read from the clip Word sets around each cell it draws in.
- A document whose cross-reference table is damaged is read whole, the cross-reference rebuilt from the objects in the file.
- Striped (row-shaded) tables, including vertically merged cells and an unshaded header (its names on several lines too) and first row, and those of web pages printed to PDF, with
  the names of their columns on every page they go on to.
- Tables with cells drawn around their numbers alone: the names of the rows beside them, and columns of numbers that go on without cells, are in the table.
- A table continued on the next page gets the header row of the previous page.
- A table inside a table is flattened into one table by repeating the outer table's label on every row.
- Two-column "item value" layouts, including values wider than half the page and values wrapped inside a cell.
- Two ruled tables with different column structures stay separate even when they touch.

Forms and symbols:

- AcroForm text and choice values are read where the page shows them, in table cells and beside their labels. A value that the page prints no label for, or that the form does not draw as it is stored, is appended at the end of the page as `name: value`, as are check boxes and radio buttons; choice fields show the visible text.
- Check boxes drawn with lines become ☑ / ☐, including the rounded boxes and radio buttons of printed web and Word forms.
- The boxes that answer a question at the right end of its row are written behind the question (`Have you ever kept bees? ☐ Yes ☑ No`), where it is clear which question they answer.

Pictures:

- A picture inside a ruled-table cell is placed in that cell.
- A clipped picture contains only its visible part.
- A photo grid of four or more columns is written row by row as photo → caption.

## DOCX

Section unit: the whole document. Macro-enabled documents (.docm) and templates (.dotx) are read too. Design notes: [decisions/office.md](decisions/office.md), [decisions/office-lists.md](decisions/office-lists.md), [decisions/office-code.md](decisions/office-code.md), [decisions/office-charts.md](decisions/office-charts.md), [decisions/office-math.md](decisions/office-math.md).

- Heading styles; in a document that uses none, a short bold line over running text is a heading.
- Bulleted and numbered lists: start number, number formats such as `제%1조`, and legal-style `1.1.` numbering.
- Paragraphs in a style for code (`Source Code`, or `HTML Preformatted` and the like when they read as code) are a code block
  with their indentation, also in ODT.
- Tables with merged cells.
- **Charts → data tables**, including the unit given in a text box inside the chart and the unit in the value number format.
- **SmartArt → nested lists**.
- Text boxes.
- Footnotes and endnotes, numbered in order of first reference as `[^1]` and `[^endnote1]`.
- **Word equations → LaTeX**. The deleted side of tracked changes is excluded; double-struck and script letters become `\mathbb` and `\mathcal`.
  Equation Editor 3.0 and MathType objects are read from their own data and written in the same notation (also in PPTX
  and in a `.ppt` read without LibreOffice).
- Form fields (check boxes, drop-downs).
- Ruby text.
- Word enclosed characters (EQ fields → ㉑, ☑ and so on).
- Characters in symbol fonts (Symbol, Wingdings, Wingdings 2 and 3, Webdings) → Unicode.
- Imported content (`w:altChunk` holding HTML, XHTML, MHT or plain text) is read in place.
- Legacy WordArt text (body only).
- The preview picture of an OLE object; when there is none, `[OLE object]` plus a warning.

## PPTX

Section unit: slide (`## Slide N: title`). Macro-enabled presentations (.pptm), shows (.ppsx) and templates (.potx) are read too.

- Shapes in on-screen position order.
- Bullet levels.
- Tables with merged cells; lower list levels inside a cell are marked with `└`.
- **Charts → data tables**: combo and scatter charts, axis titles, date categories, text boxes inside the chart (units), and text units in the value number format (`1,200억원`).
- **SmartArt → nested lists**.
- **Equations → LaTeX**.
- Automatic numbering (`1.`, `a)`, `①`), including numbering inherited from the layout.
- Line breaks inside a text-box paragraph (Shift+Enter).
- **Connectors → a list**: after the shapes of a flow chart or an organization chart, `[Connections]` and an item for each line between
  two boxes: `A → B` along an arrow, `A ↔ B` with two heads, `A — B` without one. On slides where a line is glued to a box at both ends.
- Speaker notes; lower levels are marked with `└`.
- The preview picture of an OLE object; `[OLE object]` plus a warning when image extraction is turned off or there is no preview.
- Symbol-font characters (☒, □ and so on) → Unicode.
- Shapes hidden in the Selection Pane are not included.

## Spreadsheets: XLSX, XLS, Excel 2003 XML, CSV

Section unit: sheet (`## Sheet: name`). Design notes: [decisions/spreadsheet.md](decisions/spreadsheet.md), [decisions/spreadsheet-tables.md](decisions/spreadsheet-tables.md), [decisions/spreadsheet-cells.md](decisions/spreadsheet-cells.md), [decisions/csv.md](decisions/csv.md).

Tables:

- Several tables separated by blank rows, and side-by-side tables separated by blank columns, are written as separate tables.
- One-cell title and note lines between or after tables, and a summary cell to the right of the header row (`총원 26`), become paragraphs.
- Merged cells: a vertical merge repeats its value on every row; a horizontal merge in a data row repeats its value in every column it spans.
- Hidden sheets are excluded.
- Column limit (also for XLS), counted from the first column in use.
- Sub-items expressed by cell indent or leading spaces are marked with `└` (not for CSV).
- Strikethrough of a cell or of part of its text → `~~text~~` (XLSX and XLS).

Cell values:

- Date and number formats: a date format that does not show the day gives `2024-01` or `2024`; negative sections; the `-` of negatives shown only in red; Excel-style rounding; elapsed time `26:00`.
- A time format gives only the time, rounded to the second; a negative time is `-01:30:00`.
- Error values (`#REF!`).
- A cell value whose stored type is wrong (for example `1,5` in a numeric cell) is kept as the original text and a warning is added.
- An undefined number-format id is treated as General.
- Malformed view and print settings (margins, window layout) are skipped.
- A cell using "Place in cell" pictures gets an image placeholder in that cell; a data-type cell shows its visible text.
- Form-control check boxes and option buttons become `☒` / `☐`.

Other sheet content:

- Text of text boxes and shapes, and pictures, are placed after the table.
- Charts placed on an XLSX sheet → data tables (including the unit in a text box inside the chart).
- SmartArt on an XLSX sheet → nested lists.

CSV:

- A first line such as `sep=;` is honored.
- The `\"` quote escape of MySQL exports is understood.

## HWP and HWPX

Section unit: the whole document. Design notes: [decisions/hwp.md](decisions/hwp.md).

- "개요 N" (Outline N) styles and paragraphs with an outline number (개요 번호) → headings; a numbered clause that is a
  sentence (`1. 갑은 … 지급한다.`) stays a numbered paragraph. Beside them, a short paragraph set clearly
  larger than the body (1.15 / 1.3 / 1.5 times) becomes a level 3 / 2 / 1 heading, whether or not the document has
  outline headings; dates, table-of-contents lines,
  signature lines, quoted lines, typed bullet items, captions of figures and tables, contact lines and sentences written
  large stay text.
- A line of its own that is the numbered title of a section ('1. 사업개요' at level 2, '2) 신청 방법' and '2.1 실험 방법'
  at level 3, where the numbers count up through the document) or the head of a section ('□ 추진 배경', '부칙', level 3)
  is a heading, though it is set at the size of the text; items of a list, items with a value and the lines of a form
  stay text.
- Paragraph numbering and bullets; lower levels become indented lists.
- Letter-spaced labels of three to six syllables are joined (`담   당   자` → `담당자`); syllables one space apart, two
  syllables spaced wide (`성   명`, which choices such as `남    여` look like), the choices of a scale (`상   중   하`)
  and blank dates (`년   월   일`) stay as written.
- Headers that hold words (a form's number and title) are written once before the body, without their pictures; page
  numbers and footers only with `include_headers_footers`.
- Tables with merged cells.
- Captions of tables, pictures and equations, including their automatic numbers, under or above the object as the
  document sets them.
- A table that only frames text (the box around a summary) is written as that text.
- With `preserve_empty_cells=True`, a multi-column table with content and an empty row or column is written as HTML
  to keep the blank fields in place. Text frames, wholly empty tables and tables of one row directly in the body
  without a caption (written as a line of text: `성명 | (blank) | 서명 | (blank)` gives `성명 서명`) keep their usual
  treatment. The text grows with the blank cells, so a long document can reach `max_chars` with the option and not
  without it.
- Text boxes.
- Footnotes.
- **Equations → LaTeX**.
- Charts → data tables, in HWPX and HWP alike (a chart inside a table cell becomes a table inside that cell).
- The picture of an HWPX shape filled with a picture.
- TextArt (글맵시).
- Overlapped characters (enclosed characters and the like).
- Form objects (HWP and HWPX): check boxes ☒ / ☐ and input values.
- HWPX check bullets (`- ☑`, `- ☐`); in HWP only `- `.

## HTML

Section unit: the whole document. Design notes: [decisions/html.md](decisions/html.md).

Encoding and title:

- The declared charset is followed.
- When the body has no heading element at all, `<title>` is placed first as `# title`.

Block structure:

- Headings, lists, definition lists (`term: description`), tables and code.
- Per-level lists of Google Docs exports and `mso-list` level paragraphs of Word-saved .htm files become nested lists.
- Block quotes are marked down to 20 levels; paragraphs inside are separated by one empty `>` line.
- Strikethrough becomes `~~text~~`.
- A note reference — a raised link of one to four digits into the page, or a link marked as a note reference — is
  written `[1]`, so that it does not run into the number before it (`1,200[1]`). A raised number that is no link stays
  an exponent (`10^6`). The note stays where the page has it.

Tables:

- `rowspan` and `colspan`, and `<br>` inside a cell.
- A full-width title row above the header becomes a paragraph above the table.
- Several top rows made only of `th` are combined into a multi-line header only when they are tied together by merges (`rowspan`/`colspan`).
- Indentation of the name cell in the first column is marked with `└`.
- Leading indentation of code lines inside a cell is kept as `&nbsp;`.
- Layout tables (a screen built from cells that hold an inner table, or a heading or several paragraphs) are unfolded into blocks and the data tables inside are written separately. A table that has a `th` header row is not treated as a layout table merely because a cell contains a heading.
- A div table built with ARIA roles (`role="grid"`, `row`, `gridcell`) is read as a table.
- An item/value table that uses `th` for the name cells (`th | td | th | td`) is written as data under an empty header row.

Inline SVG:

- Labels (`<text>`, and the text inside `<foreignObject>` of Mermaid and draw.io diagrams) are kept when there are 10 or fewer. With more, they are kept only for diagrams in which at least half the labels are words; charts with many numeric labels are dropped.

Forms and check states:

- Form values (input, select, textarea; check boxes ☒ / ☐).
- Completion state of Confluence checklists and Notion to-do lists (☒ / ☐).
- Symbol-font (Wingdings, Symbol) bullets and check boxes of Word-saved .htm files and Outlook mail → ▪, ☑, □.

What is removed or kept:

- Scripts, `<noframes>`, hidden elements, and side menus (`aside`) outside the main content (`main`, `article`) are removed. Warning and note boxes (`aside`) inside the main content are kept.
- An element is hidden by its own attributes (`hidden`, `style="display:none"`) or by a rule of a `<style>` element of the page that names it by its class or id and sets `display: none`, unless another rule could show it again. Style sheets a page links to are not read.
- The body of a page saved with a modal open, where the application root (`#root`, `#__next`) carries `aria-hidden`, is kept.
- A lazy-loading placeholder image (`src` is a 1×1 data: GIF, the real address is in `data-src`) is treated like an external image: only its alt text is kept.
- A `data:image/svg+xml` icon is not extracted as an image; only its alt text is kept.

Tolerant parsing:

- Tables and headings with missing closing tags, text outside table cells, content after `</html>` and a second concatenated document are read the way a browser reads them.

Math:

- **MathML → LaTeX** (`$\frac{3}{4}$`). When the document carries LaTeX itself (`annotation`, `alttext`), that is used.
  Formulas typed as `\( … \)` and `\[ … \]` in a page that loads MathJax or KaTeX are written as `$…$` too.

MHTML:

- MHTML (.mht, and single-file web pages served as .xls or .doc) is read from its first HTML part.
- When the main content appears to be in a frame (iframe) part saved alongside (saved Naver blog and cafe pages), a warning says the frame was not read.

## Email (.eml, mbox)

Section unit: the whole document. Email is read through the HTML path. Design notes: [decisions/mail.md](decisions/mail.md).

Recognition:

- MIME mail is read whatever the transfer encoding of its parts is (base64, quoted-printable, 7bit, 8bit).
- This includes Office 365 mail whose headers are tens of KB long, and Thunderbird saves that begin with an mbox `From - date` line.
- A file without a `MIME-Version` line is still mail when it has sender, recipient and MIME body headers.
- A mail of plain text without any `Content-Type` (sent by a script or an old mail program) is mail when it has a sender, a
  recipient, subject or date, and `MIME-Version`, `Message-ID` or `Received`. Without any of those three a file that begins
  with `From:`, `To:` and `Subject:` is taken for a note and stays text as it is written, encoded subject included.
- ISO-2022-JP and UTF-7 bodies are read.

Body:

- The body is read once. If there is an HTML body it is used; HTML fragments separated by attachments are all read in order.
- If there is only a plain-text body it is read as text.
- If the HTML body has no visible text (a single picture, or only hidden preview text and `&zwnj;` padding), the plain-text body is added after it.
- In `multipart/mixed`, a plain-text body and an HTML part (signature, footer) are both read in order.
- A `format=flowed` plain-text body has its soft-wrapped lines joined again.

Headers:

- Subject, From and the other headers are placed first, with RFC 2047 encoding (`=?utf-8?b?…?=`) decoded. CP949 words labelled as ISO-8859-1 are decoded to Hangul as well.

Forwarded and encrypted mail:

- A mail forwarded as an attachment (`message/rfc822`, or `message/global` for internationalized mail) follows the outer body under a `## Forwarded message` heading with its own headers and body (up to 20; base64-wrapped ones are unwrapped).
- Mail encrypted with S/MIME or PGP raises `EncryptedDocumentError`.

Meeting invitations:

- A meeting invitation (Outlook's `text/calendar` part) is added after the body as an `Event:` list with Title, Start, End, Repeats, Location, Organizer and Attendees.
- Lines folded in the middle of a Hangul character are unfolded at the byte level.
- Times keep the time zone as written. The end of an all-day event is its last day (omitted for a one-day event). Recurrence is written like `weekly on Tuesday, 4 times`.

Attachments:

- Attachments are not read and a warning is added. This covers parts that only carry a name, PDFs displayed inline in the body, and .ics attachments.
- S/MIME and PGP signature parts are not counted as attachments.
- For Outlook's `winmail.dat` a warning says it cannot be read.

mbox:

- An mbox of several mails is written as `## Message N` + headers + body for each mail, even when the first mail is HTML (up to 100 mails; beyond that a warning).
- `>From` lines in mbox bodies are restored to `From`.

## TXT and MD

Section unit: the whole document. Design notes: [decisions/encoding.md](decisions/encoding.md).

- Encoding detection: UTF-8, CP949, UTF-16 (including UTF-16 without a BOM), Windows-1252 and, where the accented
  letters of a text fit one language, the other Latin code pages ([limitations.md](limitations.md)).
- Whitespace of the original is preserved.
- Stray NUL characters are removed.
- Terminal control codes in TXT (color `ESC[31m`, window-title OSC, character set `ESC(B` and so on) are removed.
- In a fixed-width export that pads columns with NUL, runs of NUL become spaces.
- In CP949 text with a few broken bytes, only those characters are replaced with � and a warning is added; `metadata.encoding` gets a `(replaced)` suffix, e.g. `cp949(replaced)`.
- Images embedded in MD as data: URIs (`![](data:…)`, HTML `<img>`) are extracted as images; the base64 is not left in the text.

## Image files

Section unit: the whole document; a multi-page TIFF is split into pages (`<!-- Page N -->`).

- The vision model describes the image and transcribes its text.
- Animated GIF and AVIF: first frame only.
- A JPEG above about 179 million pixels is read reduced (1/2 to 1/8).
- A very large image that cannot be read reduced raises `DocumentTooLargeError`; if it is a picture inside a document, it is left as a placeholder with a warning.

## OpenDocument: ODT, ODS, ODP

Section unit: document (ODT), sheet (ODS), slide (ODP). Read directly from the package; LibreOffice is not needed.

- **ODT**: headings, bulleted and numbered lists with nesting, tables with merged cells and nested tables,
  footnotes and endnotes, links, bold / italic, superscripts and subscripts, strikethrough, pictures, charts (title and
  values), formulas (LaTeX) and comments. Headers and footers with `include_headers_footers`. Tracked deletions are left out.
- **ODS**: one section per sheet with the cell text as displayed; a date is written from its stored value, as for
  XLSX (`2024-01-05`, where the sheet shows `05/01/24`). Several tables on a sheet are split as for XLSX;
  merged cells are filled the same way. Hidden sheets are skipped with a warning unless `include_hidden_sheets`. Chart
  titles, pictures, the text of drawn shapes and cell comments follow the cells. The column limit counts from the first
  used column, as for XLSX.
- **ODP**: one section per slide, titled from the title placeholder: bullet levels, tables, pictures, charts, and speaker
  notes with `include_speaker_notes`.
- Password-protected files are reported as `EncryptedDocumentError`.
- Repeated rows and cells are written a bounded number of times and an embedded chart gives its values once; the
  exact bounds are in [limitations.md](limitations.md#opendocument-rtf-and-epub).

More: [decisions/odf.md](decisions/odf.md).

## RTF

Section unit: document. Read by a built-in parser, with no extra dependency.

- Headings (outline level or heading styles, including the Korean "제목 N"), bullet and numbered lists with nesting,
  tables with merged cells and nested tables, bold / italic and hyperlinks, footnotes as `[^n]`, pictures (PNG and JPEG in
  place; the WMF/EMF compatibility copy is skipped), title and author metadata.
- Headers and footers with `include_headers_footers`.
- Legacy code pages are decoded per font (CP949 for Korean, Shift-JIS, GBK, Big5, Cyrillic and others) along with `\u`
  Unicode escapes.
- A table keeps at most 500,000 cells and a paragraph 50,000 runs of formatting; see
  [limitations.md](limitations.md#opendocument-rtf-and-epub).

More: [decisions/rtf.md](decisions/rtf.md).

## EPUB

Section unit: document.

- Chapters in reading order (the spine) as one document: headings, lists, tables, code blocks, quotes and equations as
  for HTML. Title, authors and language come from the package metadata.
- Pictures stored in the book are extracted in place (`extract_images`). External links are kept (`keep_links`); links
  between chapters keep only their text.
- The table of contents (navigation document, NCX), the cover page and content outside the reading flow
  (`linear="no"`) are left out. Chapters that are not well-formed XHTML are still read.
- DRM-protected books are reported as `EncryptedDocumentError`; books with only obfuscated fonts are read normally.

More: [decisions/epub.md](decisions/epub.md).

## Word 97-2003 (.doc) and PowerPoint 97-2003 (.ppt)

Section unit: document (`.doc`), slide (`.ppt`). These binary formats are read **through LibreOffice when it is installed**
(`soffice` or `libreoffice` on `PATH`, the standard macOS, Linux and Windows install locations, or the path in the
`OPENDOCKIT_SOFFICE` environment variable — when that is set, nothing else is searched).

- The file is converted to DOCX / PPTX in a private temporary directory and then read like those formats, except
  that a date or time field that updates itself is left out: LibreOffice would write the time of the conversion there.
  The result carries one warning that it went through LibreOffice, and `format` is `doc` / `ppt`.
- Each conversion starts LibreOffice, which takes from half a second to a few seconds, with a fixed 60-second limit.
- Without LibreOffice a `.doc` (Word 97-2003, and the text of Word 6.0 / 95) is read in Python: its text, paragraphs,
  tables, headings by the built-in heading styles, footnotes and endnotes as `[^n]`, field results, hyperlinks, bold, italic, strike-through, superscript and subscript
  (read as in DOCX: what a run sets itself, and the character styles Strong and Emphasis) the numbers and bullets of lists (counted as in DOCX, also before a heading its style numbers) and text boxes (after
  the body). Tables keep their merged cells and the tables inside their cells. Hidden text and text deleted with the changes tracked are left out. A character inserted as a symbol is the character of its font (Symbol, Wingdings, the symbol fonts of WordPerfect). Pictures stand after the paragraph that holds them or that they are anchored in (of a text box with text, after that text). Headers and footers, comments, the pictures of notes and equations (their picture is kept) are not read; one warning names the headers and footers. A Word 6.0 / 95 file gives its text only, with a warning of its own. On 254
  public government documents it keeps 99.6% of the words the LibreOffice route writes, about a hundred times faster.
  Without LibreOffice a `.ppt` (PowerPoint 97-2003) is read in Python too: each slide's title, its texts (a body
  placeholder's paragraphs as a bulleted list), its tables, its equations (Equation Editor 3.0 and MathType, as LaTeX)
  and its speaker notes, as from a PPTX, with bold, italic, raised and lowered characters and the characters of
  symbol fonts, and the pictures on the slide, also one that fills a shape. Charts are read as their picture only, and one warning says so; links are not written. A PowerPoint 95 presentation is read from the PowerPoint 97 copy it holds, or else gives its text in slide order as one section, with a warning. On 207 public government presentations it keeps 99.1% of the words
  the LibreOffice route writes, in 0.7 s against
  369 s. A file either reader cannot read is rejected with `UnsupportedFormatError` and advice to install LibreOffice
  or save the file as DOCX / PPTX. Set `OPENDOCKIT_SOFFICE=` (empty) to switch the bridge off so that no subprocess is
  ever started; both are then read in Python.
- LibreOffice runs headless with a private profile in which macros and link updates are disabled and HTTP(S) is routed
  to a dead proxy. That is configuration, not a sandbox: see [limitations.md](limitations.md) and
  [decisions/legacy-office.md](decisions/legacy-office.md).
- Password-protected files are `EncryptedDocumentError`.

## Links and emphasis

In DOCX, PPTX, HTML, email, ODT, ODP, RTF, EPUB, HWP and HWPX, and in `.doc` / `.ppt` (without LibreOffice a `.ppt` keeps its
emphasis but not its links). PDF carries links but no emphasis; spreadsheet cells carry neither:

- Hyperlinks are kept as `[text](url)`. Only `http`, `https` and `mailto` targets become links; a link whose text is its
  own address stays the bare address. A relative link of an HTML page is completed from the page's own `<base href>`;
  otherwise nothing is resolved. Nothing is fetched.
- Bold and italic are kept as `**bold**`, `*italic*` and `***both***`.
- Headings, captions and code are not emphasized, and bold that covers a whole paragraph, list item or table cell is not
  marked (in real documents that is styling, and marking it buries the emphasis that means something).
- Bold that would end on a punctuation mark right before a letter (`67%으로`, `「법」제15조`) is not marked: Markdown
  readers would show its asterisks.
- Switch either off with `ConvertOptions(keep_links=False)` / `ConvertOptions(keep_emphasis=False)` to get plain text.
- What the author marked is kept on request, with `ConvertOptions(keep_highlights=True)` or `--highlights`: highlighted text as
  `<mark>…</mark>` and red text as `<mark class="red">…</mark>`, in DOCX, PPTX, HWPX, HWP, ODT and ODP, and the `<mark>` element
  of HTML. Use it for policies, forms and contracts, where the marked words are the ones that count ("fill in what is highlighted",
  "the text in red is new"). Headings, sheet cells, code, highlighted
  spaces, grey shading and colours that come from a named style (but for Hangul) are not marked. Nor is PDF, where colour is mostly design.
  RTF, `.doc`, `.ppt` and the highlighter ranges of Hangul are not read for it yet.

More: [decisions/inline-formatting.md](decisions/inline-formatting.md).

## Common rules

### Format detection

Design notes: [decisions/detect.md](decisions/detect.md).

- The format is determined **from the content (magic bytes), not the extension**.
- OpenDocument files are recognized by the `mimetype` entry of the package (templates included), EPUB by its mimetype or
  `META-INF/container.xml`, RTF by its `{\rtf` header, and `.doc` / `.ppt` by the streams of their OLE container.
- "Excel download" files served as `.xls` are read as what they really are, with a warning: HTML tables, Excel 2003 XML spreadsheets, TSV/CSV (including files with a few title or query-condition lines in front), and BIFF records not wrapped in OLE (PHP style; CP949 when there is no code-page record).
- A warning is also added when a text extension (.txt, .csv, .html and so on) holds a binary document such as Excel, PDF or an image. No warning is given between text formats.
- Exception: a `.csv` or `.tsv` that starts with HTML document tags and contains a table (`<table>`, `<tr>`, `<td>` and closing tags) is read as an HTML table with a warning. A `.txt` stays text.
- JSON (including JSON Lines) whose values contain HTML strings, and files with code, configuration or log extensions (.json, .py, .js, .ts, .yaml, .log and so on), are read as text, not HTML.
- XML data that starts with an XML declaration (`<?xml …?>`) and whose top element is not an HTML element (for example the `<NewDataSet><Table>…` of .NET `DataSet.WriteXml`) is read as text unchanged, even if it has elements with HTML names such as `<Table>`.

### Input

- `convert` takes the file content (`bytes`, `bytearray`, `memoryview`). A path string, a `Path` or a file object raises `TypeError`; use `convert_file` for a path.

### Text normalization

- All text is normalized to **NFC**. This prevents decomposed Hangul (from macOS and HWP) from becoming a different string in search and embeddings.
- Latin ligatures (`ﬁ`, `ﬂ` and so on) are expanded.
- NFKC is not used, so characters such as ①, ㈜ and ² are left as they are.
- Characters nobody sees are removed: zero-width and direction marks, the soft hyphen between two letters, private-use
  characters and the tag characters of plane 14 (U+E0020–E007F). A zero-width joiner stays where a script or an emoji
  needs it.

### Tables

- Tables are Markdown. **A vertically merged value is repeated on every row**, so each row states by itself which category it belongs to. A value longer than 100 characters is a paragraph, not a category: it is written in its first row and the cells below it are empty. (Sheets repeat a merged value whatever its length.)
- A table that has horizontally spanning cells (HWP, HWPX, DOCX, PPTX, HTML, ODT, ODP, RTF, EPUB, and a ruled or tagged table of a PDF) is written as an **HTML table** (`<table>`, `rowspan`, `colspan`). A Markdown table cannot draw a horizontal merge, so the meaning of the empty cells would be lost. Because the output is LLM input, cell text is left as is; only table tags that could be confused with cell and row boundaries (`<td>`, `</tr>` and so on) are escaped with `&lt;`.
- Excel and CSV tables are always Markdown, because merge information is spread into the cells while reading. A PDF table is Markdown unless a ruled or tagged table has a cell over several columns (see PDF above). A horizontal merge in Excel is repeated in each spanned column only in data rows; a merge in a table title or header row, or one that extends over unnamed empty columns, keeps its value in the first cell only.
- A one-cell title row at the top of a table becomes a paragraph above the table. A one-column table (a layout box) is unfolded into paragraphs.

### Nested tables

- **A table inside a table** (HWP, HWPX, DOCX, ODT, RTF): the outer table is written as HTML and the inner table is placed inside the cell as a one-line HTML table.
- When the outer table is a one-column box, the box is unfolded into paragraphs and the inner table becomes an independent table.
- A table inside a footnote or endnote is flattened to one line as `cell / cell; cell / cell` (cells separated by ` / `, rows by `; `). A table in a header inside a cell is flattened to `cell / cell` lines. These are places that cannot hold a table.
