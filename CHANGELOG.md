# Changelog

All notable changes to this project are documented here.
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- PDF: the formulas of papers and books set with LaTeX are written in LaTeX (`$x_i \in \mathbb{R}^n$`), with their fractions, roots, sums and
  limits, as those of Word and PowerPoint are. They came out in pieces, raised letters on lines of their own.
- PDF: a link or struck text after the mark of a linked footnote in its line keeps its place; the link was lost and the strike stood beside its text.
- MCP server: `document_outline` lists the headings of a document without pages, slides or sheets (HWP, HWPX, DOCX, EPUB), each
  with the `start` and the length that read it with `convert_document`.
- Pictures: a WMF or EMF that only wraps a bitmap (pasted photos, screenshots and graphs in older Office documents) is read as
  that picture, its bands joined where a program cut it. It was left as `[Image]` with a warning.
- DOC and PPT without LibreOffice: the pictures are read, each on its slide or after its paragraph. They were left out.
  Headers and footers, charts and the pictures of Word 6.0 / 95 files still need LibreOffice, and a warning says so.
- `metadata["modified"]`: when a document says it was last changed, in ISO 8601, for PDF, DOCX, PPTX, XLSX, DOC, PPT, XLS,
  HWP, HWPX, OpenDocument and EPUB. The LangChain, LlamaIndex, Dify, Open WebUI and MCP integrations hand it on.
- Dify plugin: a **Chunk length** setting. With it `documents` holds pieces ready to embed, each with its headings and the header
  and merged cells of its table, where they fit. Cut by characters, the values of a table with merged cells stood in the wrong columns.
- Dify plugin: a `partial` output, true when the conversion reports that text of the document is missing or may be (only the preview of a copy-protected
  HWP file, scanned pages, a damaged file, the size limit), for a workflow to branch on.
- `metadata` of XLSX has the author, and that of XLS, and of DOC and PPT without LibreOffice, the title and the author.
- DOCX: a warning when the document has tracked changes nobody accepted or rejected yet, with how many (new code `changes_accepted`).
  The text is the final version, as before.
- `keep_highlights` (`--highlights`): text the author highlighted is written `<mark>…</mark>` and red text `<mark class="red">…</mark>`, in
  Word, PowerPoint, Hangul, OpenDocument and HTML files. Off by default. "Fill in what is highlighted" said nothing once converted.

### Changed

- PDF: the labels of a figure (the ticks of a chart, the names in a diagram) are written together as one block, the numbers of an axis in
  one line. Each was a paragraph of its own between the lines of the text.
- PDF: each step of an algorithm in a paper keeps its number, and the steps stand in their order. The numbers of indented steps came
  out in a row of their own (`4:`, `5:`, `6:`), before or after the steps.
- PDF: text that cannot be seen on its page (white on white, transparent, drawn without ink where there is no scan) is left out, as in the
  other formats, and a warning (`hidden_content`) names the pages. Hidden advertising, the errors a spreadsheet writes in white and
  orders to a model that reads the text came out as text of the document.
- PPTX: the lines between the boxes of a flow chart or an organization chart are written after the shapes of the slide: `[Connections]`
  and an item for each, `A → B`, where lines are glued to the boxes. The boxes were read, and nothing said which leads to which.
- PDF: the tables of web pages printed to PDF (wkhtmltopdf) with every other row shaded are read cell by cell. The rows between the shaded
  ones were one cell each, a name beside several rows stood beside the wrong ones, and on the next page the names of the columns were missing.
- PDF: text struck through by a line is written `~~text~~`, in paragraphs and in tables, as for the other formats. A deleted price, rate or
  clause was read as one still in force.
- PDF: the boxes that answer a question at the right end of its row are read with the question: `Have you ever kept bees? ☐ Yes ☑ No`.
  On many forms they came after all the questions of the page, and nothing said which was answered with what.
- PDF: the mark of a check box drawn a little higher or lower than its label stands in the row of the label in the cells of a table.
  `☒ ☐ ☐` was a row of its own over `Sex male female not stated`, or left out, and nothing said which was ticked.
- PDF: drawn check boxes in the cells of a table and between the words of a line are written ☐ or ☑ on pages without a tick typed into a
  box too, so that a blank form no longer says 'Yes No'. A box ticked only in the form field over it is ☑.
- PDF: an empty check box drawn as a white square with an outline is written ☐. It was written ☑, so that a form nobody had filled in
  came out with all its boxes ticked.
- PDF: a box of a form that is ticked with a letter ('X', '✓') is written ☒ or ☑ beside its label or in its cell of a table, and the
  empty boxes drawn like it on that page as ☐. The letter stood alone or between two answers ('Yes ✓ No'), or the box was written as
  empty. An 'X' counts only where the page has an empty box of the kind and no letters in the others.
- PDF: a scanned page stored in many small pieces, with a stamp as its only text, is handed over as a picture and named in a
  warning. It came out as the stamp alone.
- `chunks()`: each piece of a table that is cut has the short line above the table, such as a caption or "(unit: won)", as it has
  the header. Only the first one had it, and half of the pieces of such tables held numbers without their unit.
- PDF: the text of a paper is read as text where its appendix (prompts, listings, the names of hundreds of authors) holds more
  characters in small print. The small print passed for the text, so that hundreds of lines of the text were written as headings
  and its paragraphs came apart at every line.
- PDF: the bold faces of Linux Libertine and Biolinum, the fonts of the papers of the ACM, and the bold italic of Nimbus Roman are
  read as bold. The section titles of such a paper without an outline were written as text.
- PDF: the titles of an IEEE paper without an outline ('I. INTRODUCTION', 'A. System Model', '1) ...') are found more often, also
  where the next letter is on another page, and stand on three levels.
- PDF: check boxes drawn one over the other as a single rectangle with lines across it are read, ticked or empty. The boxes of
  'Primary' and 'Other' on the reports of the Federal Election Commission had no mark while 'General' beside them had one.
- PDF: the slanted faces of TeX fonts ('NimbusRomNo9L-ReguItal', 'CMTI10') are read as slanted. The titles of the subsections of
  an IEEE paper without an outline were written as text.
- PDF: the words that end a block of an algorithm, such as 'end for' and 'else', are no headings when they are set in bold.
- PDF: a sign of a formula that has no Unicode is no heading. It left a heading without text ('###'), and the titles of the
  document could stand one level too deep.
- PDF: where the outline (bookmarks) of a document begins under its title, the title is `#` and the outline is counted from
  under it, its first depth `##`; a heading the outline leaves out has the level of the headings set like it, and a numbered one
  as large as they are stands where the numbered headings of the outline put it. The title and the sections of a paper made
  with hyperref were all `#`, 'References' stood one level under the sections, and `3.3` left out of the outline could stand
  two levels under `3.2`.
- PDF: the questions of a form whose answers are boxes under the heads 'Yes' and 'No' are a table with their answers. On the
  Uniform Residential Appraisal Report the boxes came out as a list of their own under the questions.
- PDF: a table with lines down only between the groups of its columns, as papers have them, is one table with each value under its
  name. The part between those lines was a table of its own, with several values in a cell, beside the names of the rows.
- PDF: a listing of code set in a font of fixed pitch is a code block with its indentation and blank lines. The indentation was
  lost, `# comments` became headings, and comments under one another a table. Line numbers beside a listing are left out.
- DOCX and ODT: paragraphs in a style for code (`Source Code`, or `HTML Preformatted`, `Preformatted Text` and the like when they
  read as code) are one code block with their indentation. Each line was a paragraph without its spaces.
- PDF: the letters and digits in the labels of a chart made with matplotlib are read. In some papers they were other letters ('7;7' for
  'TXT'), and the numbers of the axes were missing.
- PDF: the minus signs, Greek letters and arrows of a chart made with matplotlib are read. '−1.5' on an axis was read as '1.5'.
- PDF: the values of a filled form are read where the page shows them, in the cells of its tables and beside their labels. They
  stood at the end of the page as `name: value`, under tables with empty cells. A value the page prints no label for, or that
  the form does not draw as it is stored, stays in that list, as do check boxes and radio buttons.

### Fixed

- PDF: a table between rules, as papers draw them, is read whole also where no caption stands right over or under it. Its names were lines of
  text before it, rows of several names were one row with the values stacked in each cell, or it came out in pieces.
- PDF: small fractions within a line of a Word document are fractions, no longer an index and an exponent (`=_2^1`).
- PDF: the formulas of Word documents saved through Adobe Acrobat or its library are read right. Their letters came out twice and, within a
  word, as the first one (`𝐹𝐹 = 𝐶𝐶 + 𝑖𝑖𝑖𝑖𝑖` for `NMI = DI + PIT`), and large brackets, sums and hats as `�`.
- Pictures with Pillow 13.1 (released on 2027-01-02, and what a new install takes): a JPEG over 179 million pixels is read reduced again and not
  refused as corrupted, and a PNG whose palette has transparent entries keeps them.
- PDF: signs of papers set with LaTeX that were left out or read as two are read as what they are: `≠` (a sentence said `j = k` for `j ≠ k`), `∉`,
  `≅`, `↦`, `ℏ`, the double brackets, and the sums, products and unions in the lines of papers set in the fonts of ACM.
- PDF: a formula at the start of a line in the right column no longer hides the gap between the columns, which put paragraphs of
  papers in two columns out of order.
- PDF: the name of an author with an ORCID number, a pilcrow or a card suit raised at it is text, not a formula.
- PDF: on a page of two columns, a legend, a tick or the number of an equation is no longer joined to the line of text at its height in
  the other column. The numbers of equations stand behind their own equation more often.
- PDF: a page that a publisher drew whole as one form, with its page number stamped beside it (as in the published papers of the ACL
  Anthology), is read as a page and not as a drawing: lines were torn at wide gaps and labels of figures came out as tables.
- PDF: a justified line torn after a full stop, where LaTeX leaves a wider gap, is joined again: references of papers came out as
  'In Proceedings of the 34th In-' before 'intensive nlp tasks.'.
- PDF: a ruled table is no longer left out when a part of it, or all of it, is found a second time. Its cells were loose lines, or only
  a part of it was a table.
- PDF: old papers made by dvips and Distiller are read in paragraphs, headings and tables. The size of their letters was
  taken for a tenth of a point, and every line was a paragraph. Their ligatures, opening quotes and dashes are read too: 'first' was 'rst'.
- PDF: a table that Hangul clipped only in its shaded cells is read whole. Its header was the table, and the rows below it, or the
  figures beside their names, were other tables or loose lines.
- PDF: a web address broken over lines is written in one piece where its links say so. `https://github.com/` with `acme/name` on the next line
  named another page; in fifty papers 205 of 936 addresses were cut, and 10 are now.
- PDF: signs set in the standard fonts Symbol and ZapfDingbats are read as what they are. `n ≥ 5` read `n ‡ 5`, `≤ 9` read `£ 9`, `χ²` read `c²`,
  an arrow `fi` and a check mark `4`, in every PDF that names the font and no encoding, as those of reportlab do.
- PDF: the boxes of a drawing that the page crops away no longer cut the text they lie over into the cells of a table.
- PDF: in a table that sets the current quarter or year on a shaded ground, the figures on it keep the names of their rows. They came out
  as a table of their own, without names.
- PDF: a ruled form with a shaded header is read as one table when a column runs through only some of its rows. Its cells came
  out in several tables and loose lines.
- PDF: a letter, notice or article set with wider lines than the rest of its document is read in paragraphs. Each of its lines was one, its
  sentences cut in the middle.
- PDF: a word set with character spacing among other words is read whole (`showing`, `COMUNE DI EMPOLI`); it came out letter by letter
  (`s h o w i n g`).
- PDF: text a reviewer struck out with the tool of a viewer (Acrobat, Preview, a browser) is written `~~text~~`; it read as if it still held.
- PDF: digits and punctuation set in a font that states the depth of its deepest glyph (E-BZ and others of Chinese journals, Source Han, Noto, Cambria) stay in their line; they became lines of their own, and tables of numbers fell apart.
- PDF: boxes and lines painted wholly transparent, as Google Slides draws under each text, are no longer read as the cells of tables. Rows came out
  twice or cut in the middle of a word, and empty cells as filled ones.
- PDF: a newspaper page of notices in many columns of short paragraphs is read column by column, not as one large table.
- PDF: in a table of regressions, a name set between its coefficients and their errors has its own values, not those of the next name.
- PDF: the part of such a table on the next page keeps the names of its own models.
- PDF: a number whose `1` and `9` are narrower than their place is one number (`0.0121`, not `0.01 2 1`), as in the tables of Chinese journals.
- PDF: headings at the size of the text that a report sets in a colour of their own, without bold, are headings. They were paragraphs.
- PDF: the tables of designed documents keep apart. A slanted line across the page, as the crease of a folded sheet, or the ground of a
  title close over a table joined the tables beside or under each other into one; each is read by itself now.
- PDF: labels whose letters are set apart are read as words on a line of their own too, and with a pair of letters the font sets closer:
  `STATUS`, `CONFIDENTIAL` read `S TAT U S`, `C O N F I D E N T I A L`.
- PDF: the degree sign of a temperature drawn as a small raised `o` is written `°` (`37 °C`, not `37 ^oC`).
- Commas and quotes stored as control characters (U+0082 and others) between Chinese, Japanese or Korean letters are written; they were removed.
- PDF: a page that holds nothing but a pale slanted watermark, set on it twice or more, is empty; the watermark was written as its text, with a warning that the page could not be analysed.
- PDF: three or more columns of Chinese or Japanese text are read column by column. They were written as a table with a row for each line.
- PDF: a sentence of Japanese or Chinese set large or in bold is no heading. Its full stop was not read as one.
- PDF: two columns of text inside a drawn box are read one after the other. The box was taken for a table, and its lines were read across
  both columns.
- PDF: a block of figures in one cell of a table that is ruled only under its head and behind its names is read as its rows and columns.
  Statistics, rate tables and timetables came out with dozens of numbers in one cell.
- PDF: names of rows that stand in one cell beside ruled rows of figures are each written beside their own, as in the balance sheets of
  Japanese associations, whose names all stood in the first row.
- PDF: the names of the rows that stand outside a table, beside cells drawn around its numbers alone, are its first column, and the columns
  of numbers that go on at its other side are in it too. Such a table, usual in insurance filings, came out as bare numbers with the names in
  lines of text. The names of its columns are found when they are numbers ('12 | 24 | 36 months') or set in one to several lines around one height.
- PDF: the first row of a financial statement whose amounts and currency signs run together is in the table, with the names over it.
- PDF: a table whose rows are shaded in turn, as in the annual reports of companies, has the names of its columns when these stand over it without
  a fill, on several lines or beside columns for the signs of the currency. The years came out as paragraphs and the first row of values was
  the header. First rows that have no fill either are in the table too.
- PDF: a table with stripes nearly white (`#f9f9f9`, as in many web pages and statements) is one table. Its shaded rows were tables of their
  own and the rows between them loose lines. A row with text on two lines between two stripes no longer ends the table.
- PDF: the formulas of papers whose letters are in the italic of the text (mathdesign, txfonts, kpfonts) are read whole. `T = 2L/c` set as a
  fraction read `T = 2Lc`, `[X, Y]` was no formula, and the calligraphic capitals of ACM papers were lost.
- PDF: sums and integrals set in Cambria Math (Word), Latin Modern Math and other fonts of all of mathematics have their limits. These stood on
  lines of their own before and after the formula.
- PDF: a label set from top to bottom in a table cell is one word when it holds kana (`適切な支援`, not `適 切 な 支 援`).
- PDF: Japanese, Chinese and Korean lines set with character spacing are read without a space after every character when they also
  hold a comma, a digit or a bracket set close ('保 護 者 の 皆 様 に'). A search did not find the words of such lines.
- PDF: a page set in three or more columns (newspapers, gazettes, newsletters) is read column by column, between the headings,
  pictures and tables that cross them, and from the right on an Arabic or a Hebrew page. Its columns were read in and out of each
  other, or their lines came out as the rows of a table.
- PDF: the title of a paper of three lines or more is a heading, and the names of its authors are text, also where its abstract has no heading.
- PDF: the transactions of a bank or card statement without lines are one table, each with its date, its whole description and its
  amounts under their names. The descriptions came first and the amounts after them, with nothing to tell which belong together.
- PDF: a currency sign printed apart from its amount, as statements do in their first row and totals, is in the cell of that
  amount ('$ 112,887'). The signs were columns of their own, and as such a column has no name, the years over the amounts stayed
  outside the table. A table whose first row on the next page has such signs gets its header there too.
- PDF: the names of the columns of a table without rules are in it when they are set in the middle of columns wider than their
  amounts ('2025 | Change | 2024'). They stand beside the amounts there, and came out as paragraphs over the table.
- PDF: a page whose text is drawn as shapes between a head and a foot of characters (a web page printed without its fonts, a slide
  with a page number) is handed over whole, and named in a warning where no pictures are. It came out as its margins alone.
- PDF: a table with shaded rows of different widths, or with rules open at one side, is written once. It came out as two tables that
  lay across each other, with the rows or columns they share in both.
- PDF: columns of figures that no line parts in a ruled table are columns of their own. A price list with lines only between its rows had
  the code, the price without tax and the price with it in one cell.
- PDF: a table without rules that is parted by titles of its rows ('LIABILITIES', 'Lease liabilities:') is one table also when it has
  no names or holds texts among its values. Each part was a table of its own.
- PDF: the names of the columns of a table without rules are in it also when one of its columns holds texts (a plan number, a
  line of a statement). They came out as paragraphs over the table.
- PDF: the first rows of a table without rules, and a title its rows are indented under ('Net sales:'), are in the table when the
  names of its columns stand over them. The table began under them, and the names, the title and those rows were paragraphs.
- PDF: a page that names a colour profile without its number of components keeps its headings, tables and links. It was read with
  simple extraction for the sake of a colour.
- PDF: the name of the journal over a paper, a link to it or a name the page cites with a volume or a DOI, set larger than the title, is no longer the heading over it, and a title of several lines under it is a heading.
- PDF: signs that link to an ORCID or to CrossMark, and logos that link to their journal, are no longer read as ticked boxes after an author or inside a title.
- PDF: authors written one after the other in two lines that happen to line up are text, no longer a table.
- PDF: the title of a paper that also runs in small letters over its later pages is kept. It was removed with them, as a line that repeats, and the paper had no title.
- PDF: the title of a section and the title of its first subsection right under it ('2. Materials and Methods' and '2.1. Study Design') are two headings. They were two lines of text, and the other subsections a level too high.
- PDF: the title of a section that stood as text between two numbered headings ('2.3. Devices' between '2.2.' and '2.4.') is a heading: the numbers of the others say so.
- PDF: the running heads of a book that change with the chapter are left out of the text. They stood in the middle of its sentences, and some were headings on every page.
- PDF: titles that are not bold are headings where the style they are set in is met only as titles all through the document: in
  capitals, slanted, in another font, or told by their numbers alone ('I.', '1.', 'a)'). Books of law and many papers had them as text.
- PDF: in a book without an outline the chapters, their sections and what stands under them are headings of three levels. The large letters of
  the cover and the title page took the first two, and all of them were `###`.
- PDF: 'Abstract' set smaller than the body, as LaTeX sets it, is a heading, and so are 'Funding' and 'References' at the end of a paper in small letters. They were paragraphs of text.
- PDF: a section keeps its number in '1 INTRODUCTION' set in capitals that are not bold, in '2.1 | Study design' and in '2.4. Idioms'. The number was a paragraph before the heading.
- PDF: pieces of logos and icons are no longer read as ticked boxes or bullets before the text beside them ('☑ nutrients' in papers of MDPI).
- PDF: the rows of a table ruled only between its columns, or under every few rows, are rows where figures stand side by side in
  it, line for line, each beside its own name, as in rate tables, statistics and statements. They were one row whose cells held
  a list of figures each, and nothing said which figure belongs to which name.
- DOCX and PPTX: a long document with much formatting is converted where it was refused as 'too much markup': the tags that end
  an element no longer count against the limit of about a million. Two public documents of 142 were refused, and convert in 3 s.
- HTML: formulas typed as `\( … \)` and `\[ … \]` in a page that loads MathJax or KaTeX are written as `$…$`, like every other
  formula. Markdown reads those delimiters as escaped brackets, so the formulas were shown as text.
- Tables with merged cells, in every format: the name over the last columns of a table ('2024' over 'Q1', 'Q2' and 'Q3', with the
  corner over the names of the rows left empty) stays over them. It was taken for the title of the table and written above it.
- PDF: an accent drawn after its letter, and one over an `i` without its dot, are read as the accented letter ('García', 'François',
  'Evolução'). The names of authors in many papers came out in two pieces ('Garc´ıa') that a search did not find.
- DOCX: of alternate content (`mc:AlternateContent`, one content for the programs that know a feature and another for those
  that do not) the branch Word shows is read. The first choice was read whatever it required, so a document could show one
  amount to the person who opens it and give another to the program that reads it; a paragraph or table inside alternate
  content standing among the blocks of the body was not read at all; and a drawing Office for Mac pasted was left out with a
  warning. What Word understands was measured on Word 16.118 for Mac.
- PPTX and the drawings of XLSX: of alternate content the branch PowerPoint or Excel shows is read, by what each of them
  understands (measured on 16.118 for Mac; neither takes the VML that Word does). A slide or a sheet could show one figure
  and give another to the program that reads it. On a slide, a paragraph, a table row or a table cell inside alternate
  content, and a text box inside alternate content inside a branch, are read where PowerPoint shows them; they were left out,
  and so was a picture as Office for Mac writes it, without a warning. A fallback beside a choice that is empty, which
  PowerPoint does not show, is not read.
- XLSX: fonts, number formats and cell formats written inside alternate content, as Hancom Office writes some of them, are
  counted in their place, by the branch Excel takes. Every cell format after a wrapped one was taken for the one before it,
  so a date came out as `45000.00` and the amount beside it without its decimals; a wrapped number format was not found, and
  a cell struck through by a wrapped font was not marked. No warning said so. Styles too large to be read whole (more than
  131,072 entries or 1,000,000 elements) give no cell a display format when the word `AlternateContent` stands anywhere
  in them, and say so in a warning. Styles with alternate content that also have a document type, bind a namespace to a
  name of more than 256 bytes, or hold there an entry openpyxl rejects, keep their number and date
  display formats only, with the warning that says so.
- PDF read without its pictures (`decode_images` or `extract_images` off, `--no-images`, the Dify plugin, Open WebUI, LightRAG): a
  scan whose pages hold only a stamp or a file number as text has a warning that names those pages (`needs_ocr`). It came out as
  that number alone, with nothing to say that the pages were not read.
- PDF: a word divided at the end of a line is whole again on the pages read with simple extraction (those past the time budget of a
  long document): it was cut in two by a character nobody sees. U+FFFE and U+FFFF, which XML refuses, are removed everywhere.
- PDF: a picture on a page turned by `/Rotate`, whose visible area does not lie in the middle of the sheet, is cut out where it
  is shown. It was cut out beside its place, and a scan on such a page with a few characters of text was not seen to be one.
- PDF: a link that runs over the end of a line of text is written once. It was closed and opened again at each line, so a list of
  references whose entries are links had the address in the middle of every sentence, once a line.
- PDF: the columns of a newspaper or newsletter page with a picture in the place of one column, or a box or caption among
  them, are read column by column. They were written as a table read across the columns.
- PDF: the rules of a paper made with dvips and Ghostscript are read. Such a page paints every rule as a picture of one pixel
  stretched to its length, and none was seen: tables with rules came out without their grid or their header, and the notes under
  the rule at the foot of a page as text with `^1` in front.
- PDF: the names of the authors of a paper, set larger than its text between the title and the abstract, are text and no
  longer headings (`## Mary Smith`), where they stand over a mail address written with their name, or carry the mark of a
  note or an affiliation with no other names under them. A size only they were set in is no heading level any more, so the
  sections of such a paper are one level higher.
- PDF: the title of a paper is a heading however long it is, up to six lines and 250 characters, where it stands over the
  abstract as the largest paragraph there. A title of three lines, or of more than 100 characters, was a paragraph, and the
  sections under it took the top level.
- PDF: a ruled table that was found whole and in parts (rules of two thicknesses, cells shaded one by one beside names of groups of
  rows) is read whole. A part of its cells was read as a table and the rest as loose lines.
- PDF: names of groups of rows with no line between them, each in the middle of its rows, are given to their own rows. All of them
  stood in one cell, and every row had all the names.
- PDF: a page whose text lies on its side (a wide table laid across an upright page) is read turned upright, with its tables, links and
  struck text. Its text was written as loose lines at the end of the page.
- PDF: a page that stands on its head (scanned or bound the other way round) is read turned over. Its lines came out from the foot up, many of them last letter first.
- PDF: in a table without a grid that is set with more space between its rows than between the lines of a cell, the lines of a long
  cell are one row. Each line that filled more than half of the columns was a row of its own.
- PDF: a table whose name stands beside it in the margin is read as any table with a name, also where it is as long as the page.
- PDF: the authors of a paper set side by side under its title, each with her affiliation and address of mail under her name
  (three in a row, as the formats of ACM and IEEE set them), are written one after another, each with her own lines. They came
  out as a table whose rows mixed the lines of different authors when one had a line more than the others, and the one or two
  authors of a shorter last row were read as the heads of the two columns of the page: the fifth author stood after the whole
  first column. Where a line of the authors cannot be placed, the table stays as it was. A picture at the head of the right
  column under the authors stays over its caption: it was written right under them, before the whole left column.
- PDF: the sections of a ruled table parted by a title drawn without borders are one table, with the title as a row. Each was a
  table of its own whose first row of values was the header.
- PDF: the names of the columns of a table without a grid that stand over it in two lines, or wider than the values under them, are
  its header. They came out as paragraphs, and the first row of values was the header. The parts of a statement under titles of
  their own ('Current liabilities:') are one table with those names.
- PDF: the names over groups of columns of a table without a grid ('2010' over 'Number' and 'Percent') are written over their
  columns, as in the tables with a grid, with the lines of names under them. They were paragraphs above the table, or were
  joined to each name under them ('2010 Number').
- PDF: a table with a rule above and under its header keeps the header where its names stand close together or over groups of
  columns. The names came out as paragraphs above the table, some as headings, and the first row of values as its header.
- PDF: a table with vertical rules and no rule between its rows, as TeX sets most tables with vertical rules, has its rows. All
  of them were one row with every value of a column in one cell (`Alpha<br>Beta | 0.81<br>0.77`). They are told by the vertical
  rules, which TeX draws in one piece for each row.
- PDF: a table drawn with horizontal rules only whose rows stand in groups, set apart by a rule, some space or shading, is
  written as one table and no longer as several, the later ones with a row of values for a header.
- PDF: a table that goes on over several pages of a printed web page (many journals) is read without the empty first column, with its
  rows parted into columns, and without the foot of the page as its last row. Lines and boxes that run off the page end where its visible part does.
- PDF: the labels of a chart, a diagram or a map that curves run through are written as text and no longer as a table with its
  words cut at the grid lines. Charts of bars or points alone, and diagrams joined by straight lines, can still be tables.
- PDF: the labels of a figure that a document includes as a drawing of its own, with a caption under it (`Figure 3:`,
  `Fig. 2.`, `그림 1`), are written as text: the numbers along the axes of a bar chart or a heat map and the words in the
  boxes of a diagram are no longer tables, and the names in a chart no longer headings. A table shown as a figure stays a
  table, and so do examples or prompts set side by side in one.
- PDF: a table that a document names (`Table 3:`, `TABLE II`, `표 2` over or under it) and draws between horizontal rules of
  one width, as papers do, is read whole. Where no table was found between those rules, a part of one or several pieces, what
  stands there is one table: its columns where the words of its rows leave room, the rows over its first inner rule as the
  header, a row that goes on in the line under it as one row. Tables side by side under one caption are read each on its own.
- PDF: a matrix, or a displayed formula with a sum, a root or tall brackets, that TeX set is written as its lines and no longer
  as a table of its pieces.
- PDF, Windows: a font that names its encoding as a network path (`\\host\share\x`) no longer makes Windows connect to that
  host while the PDF is converted. pdfminer asked the file system about the name before it checked it, and Windows then tries
  SMB and WebDAV with the user's credentials: a PDF of 873 bytes held a conversion for 42 seconds. A name that is a path is
  now no encoding, on every system, before anything is asked.
- PDF, Windows: the character tables of pdfminer are read from pdfminer's own folder. pdfminer looks first in
  `\usr\share\pdfminer` of the current drive there, a folder any user of the machine can create, so one user could change the
  characters another user's Korean, Chinese or Japanese PDFs came out with. `CMAP_PATH`, when set, is looked in as before.
- PDF: a word divided with a hyphen at the end of a line is written whole also when the document writes it only once, where its
  halves are no words of the document and its other words hold the letters across the break. Of the divided words of
  scientific papers that were left as `implemen-` / `tation`, seven in ten are now joined.
- PDF: the entries of a table of contents set with dot leaders by LaTeX are one line each, with the number of their page
  (`1.2 Aims … 3`). Where the dots were read one by one, the entries were a table with a dot in each cell or a paragraph for
  each dot with the page numbers after them; where they were read whole, the entries and the chapters set without a leader
  were a table of three columns. The chapters of such a page are no headings: each title of the document was met twice.
- PDF: the number of a section stays with a title that starts with a small letter, a figure or a quotation mark
  (`## 2.1 sNCA()`, `### 4.1.1 1D Error Estimates`). The number stood as a paragraph of its own before the heading.
- PDF: with pypdfium2 5.16.0, a page that draws text at a position past what a number holds is read as before. That version
  hands out the pieces drawn nowhere, and the document was refused as corrupted.
- Windows: a file that a sync program such as OneDrive keeps online, read while it cannot download it (closed, or no
  network), is said to be so by the command line, its folder mode and the MCP server. They said the file might be a folder
  or lack a permission, or only that it could not be read. A denied read of such a file is still said to be a permission.
- Windows: a program named `soffice.exe` or `libreoffice.exe` in the folder a server runs from is no longer taken for
  LibreOffice. It was found before the LibreOffice that is installed and started for every .doc and .ppt: by default, and
  with `NoDefaultCurrentDirectoryInExePath` set too where PATH ends in a `;` or is not set. LibreOffice is looked for in the
  folders PATH names, then where it is installed. The places it has on macOS and Linux (`/usr/lib/libreoffice/…`) are no
  longer looked in on Windows, where they are folders of the current drive that any user of the machine can create.
- Windows: a LibreOffice that passed its time limit is ended by the `taskkill` of Windows itself, started by its full path.
  Started by its bare name, a program named `taskkill.exe` in the current folder of the server was started in its place.
- A list whose items are set two levels down or more with nothing above them to nest in (the first paragraphs of a slide, items
  under a paragraph that is no list item) is a list in a Markdown reader. Written with four spaces or more, it was drawn as a code
  block, or its words joined the line above. It is written two spaces in.
- PPT without LibreOffice: a PowerPoint 95 presentation converted with `max_chars=None` is read. It was refused as corrupted.
- PPT read through LibreOffice: boxes that say only `<date/time>`, `<footer>` or `<header>`, which LibreOffice writes for empty
  areas of a page, are no longer part of the slides and the speaker notes.
- Command line, Windows: a folder whose name is typed with a space at its end (`opendockit "docs " -o "out "`) is the folder
  Windows opens for that name. Its documents were reported as files that cannot be read, and the results of a run that said
  `Converted` were written into a second folder whose name ends in the space, beside an empty `out`.
- HTML and mail: a page or message that declares Shift_JIS, EUC-JP, GB2312, GB18030, Big5 or EUC-KR and holds a few broken
  bytes is read in it, with a mark at each broken place. One broken byte garbled the whole text.
- HTML and EPUB: a MathML formula whose `alttext` is a sentence (`Alternative text not available`) is read from its MathML. The
  sentence stood in place of the formula.
- Command line, Windows: a result of a folder converted with `--overwrite` that another program has open is said to be open
  there, and is kept as it was. Windows does not let a file that is open be replaced, also where its program lets others
  write it, and the run said the result might be a directory or lack a permission.
- After a code block with a fence of four marks or more, two ranges in one sentence (`40~60 … 10~20`) are guarded against being
  struck through as elsewhere.
- PDF: an exponent as long as its base is marked: '10−4' in a table or on an axis is `10^{−4}`.
- PDF: the number of a contract, a form or a revision in the header or footer of every page (`Form OSP-0499-10`, `Contract 4711/22 |
  Page 3`) stays once when it stands nowhere else. It was lost when its parts stood in the text one by one.
- PDF: a running line with the number of the page among its words (`Annual report - 4 / 46`, `… | Page 4`) is left out on more
  documents. It stood in the text of every page, now and then as a heading.
- PDF: a ruled table that goes on over the page gets its header there also when only the header and one row stood at the foot of
  the page before. The first row of the new page was written as the header.
- Two prices in one sentence (`$5 for 3~4 days, $8 for 5~6 days`) no longer keep the ranges between them from being guarded
  against being struck through: the text between two dollar signs was taken for an equation (#417).
- Text right before bold, italic or struck text or a link no longer changes the mark: a backslash (`C:\` before a bold word)
  escaped it, a `!` before a link made a picture of it, and a literal `*` kept italic from being read (#418).
- HTML, EPUB and ODF: a MathML fraction without a bar (`linethickness="0"`) is no longer written as a division: the binomial
  coefficient "n choose k" read `(\frac{n}{k})` and is `\binom{n}{k}`, as in Office equations.
- ODF: the formulas and charts of a document saved by Word, Excel or PowerPoint are read. They were lost without a warning:
  Office ends the name of an object's folder with a slash. The numbers of such a chart are read from their stored values.
- DOCX, PPTX, XLSX, HWPX, OpenDocument, EPUB and XML spreadsheets: a small file whose XML binds a namespace to a very long name
  no longer holds a conversion for half a minute or more. A name of more than 1,024 bytes in a part that is read refuses the
  document (`DocumentTooLargeError`); the longest in 4,900 real documents is 83.
- EPUB and PPTX: a small file built around what it costs to take elements out of alternate content (`epub:switch`,
  `mc:AlternateContent`), to leave out a drawing in ink or to join the text between removed elements no longer holds a
  conversion for many seconds: it is read in proportion to its size, or refused as too much markup.
- XLSX: a small workbook that names one part thousands of times (a drawing, comments and their authors, form controls, a
  pivot cache, the link to another workbook) no longer holds a conversion for minutes: each part is read once. The links to
  other workbooks are not read at all, so that a damaged one no longer refuses the workbook.
- DOCX, PPTX, XLSX and HWPX: text boxes laid over a chart are read once when many charts name the same part. A 252 KB workbook
  of 400 such charts took 25 seconds.
- XLSX: threaded comments that state no id, or one another comment has, are each read; they were read as replies to one
  another, or lost.
- XLSX, XLS, Excel 2003 XML and ODS: a warning says how many hidden rows and columns were converted like the visible ones, and in
  which sheets (new code `hidden_included`). The text is the same as before.
- Text and tables of documents: quotes, dashes, `œ` and other marks that an earlier program left as control characters (Windows-1252
  read as latin-1: U+0092 for `’`) are written as what they stand for. They were removed without a warning, which joined words
  (`d’Angludet` became `dAngludet`).
- CSV: a comma file whose records are cut by line breaks inside values keeps the comma of its header. It was split at the `;`
  of a list in one column, every row one cell or three. A comma followed by a tab (`0.000,<tab>11.000`) is one delimiter: every
  value kept the comma at its end.
- PDF: a page of two columns that was read in halves (left above, right above, left below, right below) is read column by column where a
  sentence or the numbers of sections, equations or references show it.
- PDF: a sentence is no longer cut into two paragraphs where a formula in a line, or uneven spacing, sets the next line a little farther away.
- PDF: the integral signs of the LaTeX package esint are read as integrals. They were read as accents, and the formula fell into pieces.
- PDF: sums, roots and brackets in papers made by a current TeX stay in their formula (`\sum_{i=1}^N`). A hidden mark of their size made them unknown signs,
  and the formula fell into pieces.
- PDF: an opening bracket in formulas set with newtx, the fonts of ACM papers, is no longer written as a union sign (`\in \cup 0, 1]`).
- PDF: fractions that are exponents or limits are read as fractions (`x^{\frac{1}{p}}` came out as `x^p`), as are those with an exponent under their
  rule, and the lower part of a fraction or a root keeps its indices. So are a fraction right after an integral with a limit, one with
  sums of long limits in it, and one of names (`\frac{2 \cdot \text{Precision} \cdot \text{Recall}}{\text{Precision} + \text{Recall}}`).
- PDF: the index or exponent at the end of an upper part is no longer written as the upper limit of a sum under it (`\sum_C^{d,order} w_C`), nor what is
  summed in a small fraction as the limit of its sum.
- PDF: a definition by cases is one formula, `f(x) = \begin{cases} 1 & \text{if } x > 0 \\ 0 & \text{otherwise} \end{cases}`, and a system of equations
  after a brace too. Values and conditions were lines of their own, and nothing said which belong together.
- PDF: formulas with high brackets, which TeX puts together of pieces, no longer fall apart at them, and the root of a fraction is read as one.
- PDF: matrices and binomials are formulas, `\begin{pmatrix} a & b \\ c & d \end{pmatrix}` and `\binom{n}{k}`, also with dots for the rows left out. Their rows
  were loose lines without brackets, and a binomial within a line was written as `(_k^n)`. More fractions in high brackets are read.

## [0.4.5] - 2026-12-20

This release ends a conversion that never returned: in 0.4.2 to 0.4.4 one file, such as some HWPX files with pictures, could
keep `convert` running and its memory growing. Updating is recommended wherever files come from outside. Struck-through text
of XLSX and XLS is written `~~text~~`, so a cancelled row no longer reads as a valid one. In PDF, a page whose fonts do not
say what its characters are is handed over as a picture and named in a warning, and the tables of Arabic, Hebrew, Persian and
Urdu documents are no longer written backwards. `--preserve-empty-cells` keeps the blank fields of HWP and HWPX forms in
place; it is off by default. Over 7,596 local documents in other formats than PDF, the text of 7,584 is the same as in 0.4.4
and 12 sheets gain only the marks of struck text. Of 11,955 PDFs 56 changed, all but one (a single character) in the ways named
here. None that was read is refused, no default changed and no dependency was added.

### Added

- `--preserve-empty-cells` (`ConvertOptions(preserve_empty_cells=True)`) keeps blank rows and columns in partially filled
  HWP and HWPX form tables (#396).
- XLSX and XLS: struck-through cells and characters are written `~~text~~`, as in the other formats. A cancelled row read as a
  valid one, and `100件` struck out before `500件` came out as `最大100件500件`. The tables, header rows and notes of a sheet are
  found as before, and a workbook with nothing struck gives the same text.

### Changed

- PDF: pages of hundreds of separate pieces of text (drawings and charts in papers) are put in order faster, with the same
  text: one paper of 23 pages takes 11 seconds instead of 29. Most documents take as long as before.

### Fixed

- **A document with bytes after the compressed data of a part no longer keeps `convert` running for ever.** In a file with more
  than about 480 KB of compressed parts, a part of over 1 MB with such bytes, as some HWPX files have after each picture, was
  read without end while the memory grew (0.4.2 to 0.4.4, on Python 3.11 and 3.12 and on releases of 3.13 and 3.14 before the
  newest ones). Reading now stops where the compressed stream ends (#400).
- **PDF: a page whose fonts do not say what its characters are is handed over as a picture, and named.** Such a page looks
  right and gives no text: whole documents came out as empty headings and empty tables, and the only warning was the one a
  paper lacking two signs of a formula gets. A page that loses 30 % of its characters or more is now treated like a scanned
  page: a vision model reads it when asked to, and otherwise the warning (`needs_ocr`) names it. Of 8,730 real PDFs 21 hold
  such pages. The warning of missing characters now says how many are missing and on which pages.
- **PDF: the words in the ruled tables of an Arabic, Hebrew, Persian or Urdu document are no longer written backwards.**
  The text around a table was read in its direction, but each word in a cell came out letter by letter from the wrong
  end, without a warning; tables of PDFs made by Hangul and Word without drawn rules as well. Of 82 PDFs in these
  languages 14 were read so.
- PDF: a line of Arabic, Hebrew, Persian or Urdu in slanted letters keeps the spaces between its words.
- PDF: a page with text added by PyMuPDF in its built-in Chinese font keeps its tables and headings. The name of the font is
  written as a string there, and the page was read with simple extraction.

## [0.4.4] - 2026-12-19

This release cuts a document for search, and lets a vision model correct what rules get wrong in a PDF. `result.chunks()`
gives pieces of a chosen size, each under the headings it stands under, a piece of a table with the table's header, and
each with its page, slide or sheet; LangChain and LlamaIndex hand them on with `mode="chunks"`, and `result.outline()`
lists the headings and tables and where they are. When asked for, a vision model of OpenAI, Anthropic or Google puts
right the tables and headings of a PDF without changing a word of its text: on 244 PDFs it was not built on, the
headings found went from 0.68 to 0.88 on the web and from 0.71 to 0.85 in Korean offices. It is off by default.
`opendockit FOLDER -o RESULTS` converts a whole folder. Papers of two columns with formulas, newsletters, Japanese vertical
writing and Japanese text in Shift_JIS are read in order. What was not read is said plainly: a file that holds only
pictures, a vision model's answer that was cut off, and every page a warning lists (`warning_details`).
Over 6,508 documents of the corpora, the text of 6,505 is the same as in 0.4.3 and three PDFs are read in a better order;
no word is lost, none that was read is refused, and 89 that gave no text of their own now have a warning that says so.
No default changed and no dependency was added. Python 3.14.0 to 3.14.4 hold much more memory in a process that converts
many documents; 3.14.5 and later do not (docs/limitations.md).

### Added

- **The tables and the headings of a PDF corrected by a vision model, when asked for**: `aconvert(data, name, refiner=OpenAIRefiner())`,
  or `AnthropicRefiner()` or `GeminiRefiner()`, with `refine="tables"` or `"headings"` for one of the two, and
  `opendockit file.pdf --refine-tables --refine-headings [--provider NAME] [--refine-pages 3,5-7]`. Tables set without
  lines and headings that look like their text gain the most. The model only arranges the text of the page and says which
  lines are headings: a correction that loses, adds or changes a word or a number is thrown away. One paid call for each
  page with text, whose picture and text are sent to the provider, and one for the levels of the headings of the document.
  Off by default, when the output is the one it was ([docs/refine.md](docs/refine.md)). New: `refine_pages`, `page_refiner`,
  `ConvertOptions.page_pictures`, `ConversionResult.refined_table_pages` and `refined_heading_pages` (also in `--json`),
  `headings_stated`, the warning codes `pages_not_refined` and `heading_levels_missing`.

- **`ConversionResult.chunks()`: the text cut into pieces for search** (`Chunk`). Each begins with the headings it stands
  under (the outermost are left out past a third of the piece), a piece of a table the converter wrote has the header of
  the table (unless that takes more than half of the piece), and each has its page, slide or sheet and its place in
  `text`. The size is in characters, or in whatever a `length` function counts.

- `ConversionResult.outline()`: the headings and tables of a result, each with its place in `text`, the headings it stands
  under and its page, slide or sheet (`OutlineItem`). The text itself is unchanged.

- LangChain and LlamaIndex: `mode="chunks"` gives the pieces of `ConversionResult.chunks()` as Documents, with their
  headings and place in the metadata. `max_length` and `length` set their size. The other modes are unchanged.

- LangChain and LlamaIndex: `to_documents(result, source)` gives the documents their loader gives, from a result converted
  another way: by `aconvert` with a describer or a refiner, or by `IsolatedConverter` ([docs/integrations.md](docs/integrations.md)).

- `opendockit FOLDER -o RESULTS` converts every document of a folder, each to a file of its own. A file that fails does
  not stop the others and is listed at the end, as is one cut at the character limit; results that are there stay unless
  `--overwrite` is given.

- `ConversionResult.warning_details`: each warning with its code and the numbers of all the pages it lists
  (`WarningDetail`), as `warning_pages` in the `--json` output. A sentence names the first ten only. The sentences are
  unchanged.

- The README is also in Japanese ([README.ja.md](README.ja.md)).

- `DocumentImage.cut_short` and the warning code `descriptions_cut`: the vision model ended its answer for a picture before
  it was complete. `cut_short` is also in the images of the `--json` output.

### Fixed

- **PDF: a paper of two columns is read column by column also when formulas, charts or small tables stand in them.** Such a
  page stayed in the order of the layout analysis, which could put '5.1' before '5' or a paragraph of the right column
  inside a sentence of the left one. Fields, signatures or a small table across both columns stay where they stand, and
  a page that is not clearly two columns of running text, such as a form, a calendar or a page of three columns, is left
  as it was.

- **PDF: a displayed formula set in TeX's fonts of formulas is no longer written as a table.** TeX draws variables as
  plain letters, so such a formula was taken for a borderless table of short cells (about a quarter of the tables found
  in arXiv papers). It is now written as its lines, in its place. A table whose names are in the text font, that holds
  more digits than letters, that has every cell filled, or that is drawn between the rules of a table stays a table.

- PDF: three to five columns of prose whose paragraphs begin with an indented line, a dropped capital or a centred heading
  (newsletters, newspapers) are read column by column. They were written as a table read across the columns, a sentence
  cut at every line. Blocks of centred lines side by side, such as the authors of a paper, stay a table.

- PDF: the number of an equation at the right edge of a column, '(1)', is no longer written in front of the line of the next
  column that stands at its height.

- **PDF: pages of Japanese vertical writing (縦書き: bills, the official gazette) are read column by column from the right**,
  tier by tier, with their tables. Their characters came out scattered one by one. Every other page reads as before
  ([docs/limitations.md](docs/limitations.md)).

- PDF: Japanese and Chinese set in a font that is not embedded and named by the encodings `UniJIS-UCS2-HW-H`, `UniJIS-UCS2-HW-V`,
  `ETenms-B5-H` or `ETenms-B5-V` is read. Only the digits and marks came out of the Japanese, and Latin letters of the Chinese,
  with no warning.

- **Japanese text and CSV in Shift_JIS without a stated charset are read as Japanese in most cases.** They were read as Korean (CP949)
  and came out as rare Hangul (`걁묉괨됷`) without a warning; a novel longer than 200KB, and lines of dialogue or notes
  that the statistical guess missed, came out as replacement characters (`�V��`) or as Chinese characters
  (`乽崀傝傛偆丅乿`). Korean text reads as before, except text made only of rare syllables
  ([docs/limitations.md](docs/limitations.md)).

- XLSX and XLS: a form on a grid of narrow columns (common in Japan, 方眼紙) keeps the fields past column 100 when it has
  values in no more than 100 columns. Every other sheet is cut at `max_sheet_cols` as before.

- **A file that holds only pictures says that they were not read.** An uploaded photo, a scan placed in a Word file, a
  deck exported as one picture per slide or a fax in TIFF gave `[Image]` and no warning; the result now has the warning
  code `needs_ocr`, as a scanned PDF does. The text is the same. A document with any text beside its pictures has no such
  warning. On the command line, a hint after this warning, also for a scanned PDF, names `--transcribe` (not with `--json`
  or `--count`).

- LightRAG: a document that holds only pictures without alternative text is marked failed as one without text. It was
  stored as `[Image]`.

- `ConversionResult.is_empty` is true, and the warning "No text was extracted." is given, for a document whose text holds
  only what the converter writes itself: a scan read without a vision model (`<!-- Page 1 -->`), which was empty with some
  options and not with the default ones, and a deck of blank slides (`## Slide 1`).

- **A vision model's answer that was cut off is no longer taken for a whole one.** An answer ended by the model's length
  limit, or by a filter in the middle of it, was written into the text with no warning, whichever provider gave it. The
  text is kept, as before, and the result now has a warning that the description is incomplete.

- **`IsolatedConverter`: a worker that died while idle no longer fails the next file.** When a waiting worker was ended
  from outside (the out-of-memory killer, an operator), the next file was refused as too large or too complex though
  nothing had looked at it. It is now given to a new worker. A file whose own worker dies is refused as before.

- Langflow: under S3 storage, a file Langflow's storage cannot read fails with "The file could not be read." and is
  left out with Silent Errors, as a local file is. A storage key that could not be parsed, a missing storage service or
  an error of the S3 client (a denied bucket) stopped the run whatever Silent Errors said, with a message naming the
  bucket or the key. A file Langflow refuses still stops the run.

- Langflow: the error a file fails with no longer carries the error it came from, which Langflow shows in the trace of
  a failed component and logs: it named the file's path on the server.

## [0.4.3] - 2026-12-16

This release adds a Langflow component: installed next to Langflow 1.13 or later, OpenDocKit is in its palette with no
other step. A worker of `IsolatedConverter` no longer runs the main module of the program that started it, so a server
started by a console script (`langflow run`) converts in a fraction of the time it took (8 files: 10.65 s to 0.31 s). A
host can admit uploads by `SUPPORTED_EXTENSIONS`, convert in a worker without an event loop (`convert_isolated`) and
read a long document through the MCP server part by part (`start`), and the `--json` output carries `schema_version`.
More titles are headings: a bold line in a DOCX or DOC without heading styles, a Korean section title with its mark in
PDF, HWP and HWPX, and the top box of a PPTX slide without a title placeholder. In PDF, a justified line split at its
widest gaps is read as one line, a clause number set alone in the gutter is read in front of its text, and text set with
wide character spacing has no spaces inside its words. Converting the same documents gives different text in the places
named above: most visibly, an item under a numbered item is indented three spaces (it was two), two tilde ranges in a
sentence are written `\~`, and more lines are headings; over 6,508 documents of the corpora none that was read is
refused and no warning changed. LangChain and LlamaIndex without `options` read a file up to 10,000,000 characters (it
was 500,000), and they and the MCP server no longer decode pictures a file's text does not need; no other default
changed, and no dependency of a plain install was added.

### Added

- **Langflow.** Installed next to Langflow 1.13 or later, OpenDocKit adds an **OpenDocKit** component to its palette (an
  extension found by the `langflow.extensions` entry point; no extra). It reads HWP, HWPX, DOC, PPT, ODT, RTF, EPUB and
  mail, which Langflow's File component does not take, and PPTX and XLSX without Docling, each file in a worker process
  of its own, with one row per file or per page, slide or sheet (docs/integrations.md, Langflow). Install it without the
  `mcp` extra: Langflow holds MCP below 2.0.

- MCP server: `convert_document` takes `start`, the character to begin at, and the note under an answer cut at
  `max_chars` (of a document without pages, slides or sheets, or of the chosen `sections`) names the next one. A
  document without pages, slides or sheets could only be read from its beginning.

- The `--json` output starts with `schema_version` (1): raised when a key is removed or renamed, or what it holds
  changes meaning or type. Its keys are documented in docs/options.md (JSON output).

- `convert_isolated` and `convert_file_isolated`: the isolated conversion of `IsolatedConverter` for a program without
  an event loop (a worker thread, a task queue, a script), one worker per call, safe from several threads at once.

- `opendockit.SUPPORTED_EXTENSIONS` and `opendockit.IMAGE_EXTENSIONS`: the file extensions read into text without a
  vision model (77, `.doc` and `.ppt` included, with no LibreOffice), and those of pictures (13, `.heic`, `.heif`,
  `.avif`, `.jfif` and `.jpe` among them), which need an `ImageDescriber`. For a host that admits uploads by their name.

### Changed

- `IsolatedConverter`: a worker no longer runs the main module of the program that started it. Each worker ran it once
  more, as multiprocessing does, and under `langflow run` imported all of Langflow: 8 files took 10.65 s, now 0.31 s.
  What the main module does when imported (a patch, a logging setup) no longer reaches a worker. The file name and the
  options are sent as plain values: a `str` subclass, an `IntEnum` limit or a `ConvertOptions` subclass defined in the
  main module no longer ends the worker (the file was reported as too large), and a `ConvertOptions` subclass comes back
  in `result.options` as a plain `ConvertOptions` holding its `ConvertOptions` fields (fields the subclass adds are not
  sent).

- `opendockit-mcp` and `opendockit-open-webui` start the worker of each file in a few ms, as the library alone does:
  every worker imported the server's SDK again (0.21 s a file for the MCP server, 6 ms now, measured on macOS).

- LangChain and LlamaIndex: without `options` a file is read up to 10,000,000 characters (it was cut at 500,000), and a
  document cut by `max_chars` is logged.

- LangChain and LlamaIndex without `options`, and the MCP server: the pictures of a file are no longer decoded where its
  text does not need it (PDF and picture files still are). A HWPX or HWP with many pictures is read several times
  faster; the warning that a picture is in a format that cannot be read is no longer given there (the command line
  still gives it).

- DOCX, DOC: in a document that uses no heading style, a short line in bold over running text is a heading (`## `).
  Such titles came out as plain lines; checked on public documents the rule was not written from, 86 in 100 of the
  lines it makes headings are headings two readers agreed on.

- PDF, HWP and HWPX: a Korean section title with its mark ('Ⅰ. 개요', '제1조 목적', '1. 주요 내용', a circled number)
  set a little larger than the text is a heading of level 3, or of the level its number gives. On the Korean documents
  judged twice, heading F1 rose from 0.754 to 0.806 on the half the rule was found on and from 0.631 to 0.713 on the
  holdout.

- PDF: a line that ends in a semicolon, is a piece of a formula ('2𝑚', 'Δ𝑣 = 𝑣_{𝑒𝑥} 𝑙𝑛') or holds the number of a
  page among the pages ('Page 2 of 9', 'Seite 1 von 4') is no heading. On the web PDFs judged twice, heading precision
  rose from 0.644 to 0.652 on the half the rule was found on, and the holdout did not fall.

- PPTX: a slide without a title placeholder takes its title from the box at its top when that box is short and set
  larger than the rest of the slide (a `.ppt` converted by LibreOffice too). Such titles came out as body lines under
  `## Slide 4`; 80 slides of 266 sampled decks take a title, and no word moved.

- Markdown: a bullet or a lower number under a numbered item is indented to the item's text (`1. First` then `   -
  sub`), so GitHub and chat hosts draw it nested; with two spaces it was drawn as a separate list at the top level.

- Markdown: two ranges with a tilde in one sentence (`40~60대에서 … 10~20대`, common in Korean documents) are no longer
  shown struck through by GitHub and chat hosts: such tildes are written `\~`. A single range, `~~`, code and equations
  (`$…$`, a dollar of the text inside one, `\$`, included) are left as they are.

- HTML: relative links are written with their address when the page has a `<base href>` (an `http` or `https` one that
  names a host). Without one they keep only their text, as before.

- HTML: what a document written as HTML (a contract, a hotel confirmation) holds in an `<aside>` beside its main content is read. It was taken
  for the side menu of a site and removed without a word.
- HTML: words that only the style of the page sets apart (`display: flex`, `grid`, `block`) are written with a space between them. A name and its
  value in a row read `Lifetime Nights52`.
- HTML: 'Skip to content' links and empty bullet items are left out.

### Fixed

- PDF: a justified line that pdfminer split where its word gaps were widest is read as one line, in order, also where
  its gaps are uneven, it is indented, stands beside another column or closes a paragraph: its words had come out as
  lines of their own, some far from their place.

- PDF: a clause number set alone in the gutter ('2.6.1', '5.4.') is read in front of its text; when a paragraph stood
  above at the margin, the numbers of a page came out as a column of their own before their texts.

- PDF: text set with a character spacing of a tenth of its size no longer has spaces inside its words (`Mig rat io n`).

- PDF: a footnote mark raised high above its line is written at the end of its sentence, not as a paragraph of its own.

- PDF: text in a table cell drawn over by a smaller box is written once, not in both cells (26 of 1,780 sampled PDFs).

- PDF: large light text with a line right under it is kept: the white title of a dark slide over its subtitle, the
  white figures of dashboard tiles over their captions, a light headline of two lines set tight. Its box reached the
  line under it, so it was dropped as a watermark over text (a date line lost its month and its time). A
  watermark over the text is dropped as before.

- PDF: a two-column table without borders whose rows are out of step (a label centred beside a value of two lines, a
  label of two lines beside a value of one, a label over two rows beside two values) comes out row by row, each label
  with its values on one line, and its header row is a row, not two headings. Every label came before every value
  (txtai's `document.pdf`, written by Word). Over 4,710 PDFs of the corpora only that document and one other changed,
  and no scorecard moved. A label centred over three rows or more, and a few tables whose lines are the same as such a
  label's, are read as in 0.4.2, every word kept.

- PDF: a borderless two-column table whose cells are set at the top, with a label over two rows ('Client Port' beside
  its text and a tip under it), comes out row by row. With no row out of step such a table was left to the ordinary
  pairs, which give a second value to a short label only: every label came before every value, or the second line of a
  label became a heading. Two of 4,710 PDFs changed (a FrameMaker manual and a Word unit plan), and no scorecard moved.

- PDF: in a borderless two-column table, a label of two lines beside a value of one comes whole before its value
  ('Responsible for / the content:' and a name). With every row in step its second line was read as a label with no
  value, and the value stood between the two lines. Seven of 4,710 PDFs changed, and no scorecard moved; a list of
  names and towns beside e-mail addresses keeps each person together but lost the empty line between people. Such a
  label in the last row only is read as before: a note under the last field has the same lines.

- PDF: a page holding a long borderless table whose labels stand on rows of their own (centred between two lines of
  their values) is read in time that grows with its rows, not with their cube: 1,000 entries took 70 seconds and now
  take 0.05. The text is the same.

- Two crafted documents no longer take long: a PDF page of labels drawn at an angle over each other (31 s to 1.4 s)
  and a `.doc` whose table names one page of paragraph properties 100,000 times (2.5 s and 561 MB to under 0.1 s
  and 92 MB). A PDF page of 700 short lines in a column keeps all of them: it was read without structure and lost
  a quarter.

- RTF: the text boxes of a group of shapes are read. Word writes each shape of a group with an instance of its own,
  which was skipped whole, without a warning (`foo`, a table and `bar` in one test file of LibreOffice's).

- PPTX, DOCX, XLSX: a treemap or sunburst chart names each category with the levels above it (`North Delhi`, `Mobile app
  Network issues`): only the innermost level was read, so the same name under three branches came out three times.

- `.ppt` read without LibreOffice: a title box holding only spaces no longer takes the place of the slide's title.

- A multi-page TIFF no longer gives the reduced copy of a page (a scanner's thumbnail) as a page of its own.

- Charts: a value under an elapsed-time format adds up past a day, as in a cell: 1.5 under `[h]:mm` is `36:00`, not
  `12:00`.

- XLSX: the kana reading of Japanese text in a comment is left out, as in a cell (`東京トウキョウ` was written).

- XLSX: 5 under the format `0#` is `05`.

- DOCX, DOC: the numbers of Chinese, Japanese, Korean, Russian, Hebrew and Arabic lists are written as the document
  shows them (`一、`, `甲、`, `壹、`, `ア、`), and ordinals as `1st`: they came out as `1`.

- `.doc` read without LibreOffice: the mark that ends a section ends its paragraph. The first paragraph of the next
  section was a second line of the one before it, so a heading that opens a section was no heading. Of 413 real
  documents 22 changed, and 76 of the 78 blocks that changed are exactly what LibreOffice makes of the same file.

- HTML: a page is no longer lost with an `<embed>` it opens near its top, or with a `<nav>` or `<aside>` left open
  around its article. Of 2,300 saved pages, 8 lost text to an `<embed>` (2 of them all of it) and 7 lost their article
  to an open menu.

- HTML: a table whose header row has no text (an icon in each cell, empty cells kept for the widths) is written
  without a header: its first row of data was written as the names of the columns.

- HTML: the header group of a table (`<thead>`) written after its body is read first, as a browser draws it: its
  row came out as the last row of data.

- EPUB: the numbers of the printed pages (`epub:type="pagebreak"`) no longer stand in the middle of sentences.

- EPUB: a named character in an attribute value of a chapter with an XHTML DOCTYPE (`alt="Caf&eacute;"`) is kept. The
  alt text of a picture lost its accented letters and the address of a link ended before one.

- ODS: a date whose format ends in `;@` (every date of Excel's own list of formats) is written from its value,
  `2006-09-11`, as in the XLSX of the same workbook: it kept the text the sheet shows, `09/11/06`.

- ODT, ODP: a character of the Symbol font (what LibreOffice writes for a symbol Word inserts) is read: `angle α ≥ 30`
  came out `angle 30`.

- ODT: a numbered heading shows the numbers of the levels above it where its style says so: `2.1.1 Acronyms` was
  `1. Acronyms`.

- ODF: a point of a chart without a value is an empty cell, not the word `NaN`; the lines and the list items of a
  comment no longer run together (`its sourceplease`).

- ODP: the comments of a presentation saved by LibreOffice are read (`> Comment(author): text` after the slide, as in
  PPTX). Impress writes them in an element of its own, and every one was dropped without a warning.

- A page or a mail declared EUC-JP or ISO-2022-JP that holds a character Japanese systems add to the standard (a
  circled number, a Roman numeral, `㈱`, some kanji of names) is read: one such character garbled the whole text
  (`$B$*@$OC…` in a mail, replacement characters in a page).

- A page or a mail declared ISO-8859-9, TIS-620 or ISO-8859-11 keeps the quotes, the dashes and the euro sign of the
  Windows code page of its alphabet, as one declared ISO-8859-1 does: they were dropped.

- MathType equations (MTEF 5) holding a record of a later version are read: the record's length was skipped one byte
  short, and the whole equation was lost.

- Command line: `--pdf-time-budget inf` is a usage error (exit code 2) like any other value out of range, not a
  traceback; the word for no limit is `none`.

- Packaging: the tests run from the unpacked source distribution (10 test files failed to load and 12 tests failed
  there: it lacked the files of the repository they read). It no longer carries the README pictures (5.5 MB to 4.0 MB),
  and CI runs the suite from it.

## [0.4.2] - 2026-12-12

This release runs on Python 3.11 (3.11.5 and later) as well as 3.12 to 3.14, and a document gives the same text under
each. In PDF, a paragraph ends where its last line stops short, so a document set without space between its
paragraphs comes out in paragraphs (0.62 to 0.80 of the paragraphs its tags mark); a decimal section number sets the
level of its heading; the numbered titles and the '□' heads of the sections of a Korean document are headings in PDF,
HWP and HWPX; a table Word wrote without borders is read from its cell clips (TEDS 0.593 to 0.672 on round 1); a
document with a damaged cross-reference table is read whole; and a PDF takes about 17 % less time, with the same text.
A program can act on a warning by its code (`ConversionResult.warning_codes`), and the command line takes the options
of the conversion as flags. A file built to take memory with markup or with a ZIP directory that lies about its sizes
is refused, `IsolatedConverter` keeps its memory limit on macOS too, and a `.doc` or `.ppt` converted by LibreOffice
gives the same text on every run. There is an OpenClaw skill on ClawHub, and the plugins are in `plugins/`.
Converting the same documents gives different text in the places named above: most visibly, a PDF has more blank lines
between its paragraphs and other heading levels, and a file past the markup budget is refused where it was read. No
option or default changed, and no dependency of a plain install was added.

### Added

- **Python 3.11.** OpenDocKit runs on Python 3.11.5 to 3.14, and CI runs the suite under 3.11 on Linux, macOS and
  Windows, with the lowest dependencies (on 3.11.5 itself) and from the built wheel. Up to 3.11.4 the `re` module read a
  possessive quantifier or an atomic group otherwise than later releases, and 13 of the package's 607 patterns gave
  other matches there (CSV quoting, the guess of JSON, CSS): a CSV read under 3.11.4 had a quoted cell cut at the column
  limit come out as an extra row. A project that declares `requires-python = ">=3.11"` locks OpenDocKit (uv, Poetry,
  PDM) once it declares `>=3.11.5`, or depends on it under `python_full_version >= '3.11.5'`. A document gives the same
  text under 3.11 as under 3.12: from 3.12 the built-in `sum` adds floats with a compensation, and on 3.11 the package's
  own sums and pdfplumber's snapping of rules use that sum too (`opendockit._compat`). On Windows LibreOffice is not
  looked for in the current folder where `NoDefaultCurrentDirectoryInExePath` says not to, which `shutil.which` of 3.11
  ignored. Of 7,794 real documents converted under both, the only ones that still differ are a crafted ZIP whose Unicode
  path field renames a member, a field `zipfile` reads only from 3.12, and five PDFs that reach the 60 s budget under
  load (the same without it); a .ppt whose date fields LibreOffice filled with the time of the conversion now gives the
  same text on every run (Fixed, below; docs/decisions/core.md). The `opendockit-mcp` launcher runs on 3.11.5 too.

- **OpenClaw skill** (`plugins/openclaw-plugin/`), on [ClawHub](https://clawhub.ai/hyeonsang010716/opendockit): an
  OpenClaw agent reads documents with the `opendockit` command, which OpenClaw installs with `uv tool install`. No MCP
  server. `openclaw skills install @hyeonsang010716/opendockit`.

- **A code for each warning.** `ConversionResult.warning_codes` gives, for each of `warnings` in the same order, one
  of 23 stable codes or `other` (`needs_ocr`, `text_limit`, `pages_simplified`, `damaged_part`,
  `attachments_not_read`, ...), so that a program can act on a warning without matching its English sentence: send the
  pages of a scan to OCR, mark a result that was cut short. The codes are listed in
  [docs/options.md](docs/options.md#warning-codes), and the CLI's `--json` output carries them. Every sentence the
  readers can write has its code; the sentences themselves do not change.

- Command line: the options of the conversion as flags — `--max-chars`, `--max-pages`, `--pdf-time-budget` (each a
  number, or `none` for no limit) and the switches `--no-images`, `--no-page-markers`, `--no-links`, `--no-emphasis`,
  `--headers-footers`, `--hidden-sheets`, `--no-speaker-notes`, `--no-footnotes`, `--keep-repeated-page-lines`
  (docs/options.md). Without them a conversion is as before.

- PDF: a table that Microsoft Word wrote without borders is read as a table, from the clipping path Word sets around
  each cell it draws in (by its own export or Acrobat's add-in), where those boxes cover a whole grid with no other
  box over its columns just above or below, outside the header and the footer. A tagged Word PDF is read from its tags
  and a ruled table from its rules, as before. On the 320 PDFs of round 1, TEDS 0.593 to 0.672; no document fell.

### Changed

- The plugins for Claude Code, Hermes Agent and Dify are in `plugins/` (`plugins/claude-plugin/`,
  `plugins/hermes-plugin/`, `plugins/dify-plugin/`); the Claude Code marketplace lists the new folder, and the Hermes
  catalog entry installs from `plugins/hermes-plugin/`. The folders at the top of the repository are gone: a Hermes
  install from the repository names `#plugins/hermes-plugin`.

- PDF: the numbered title of a section of a Korean document set at the spacing of its text, as a line of the
  paragraph under it ('1. 사업개요' over the lines of the section), is a heading, as the Hangul readers write it: the
  line ends short of the edge of the others although the next word had room there, and the paragraph is cut at it. A
  numbered line that reaches the edge, or that ends the sentence of the line above, stays text, and so does an
  entry of a list of contents. In 10 of 99 real PDFs with such lines 41 headings come, none goes, and no word changes.

- PDF: about 4 % less time again, with the same text. The copy of pdfminer's tokenizer that reads the numbers and
  operators of a page several at a time now reads its names, strings, hex strings and the marks of arrays and
  dictionaries the same way (the 40 PDFs of the speed sample: 0.955 of the time; the tokens of 126,169 content streams
  equal to the library's; 5,104 real PDFs give the same text). A string longer than 256 bytes is still read by the
  bounded helper.

- **PDF: a paragraph ends where its last line stops short.** In a document set without space between its
  paragraphs, which is most office documents, a title, the number of a section, the text under them and each item of
  a list came out as lines of one block. A blank line is now written where a line was broken although the first word
  of the next one, measured from its characters, would still have fit after it, and before each symbol bullet ('•',
  '○', '□') at the start of a line; centred lines and lines set from the right are measured their own way. A
  sentence that goes on in a small letter after a line that ends in one, a word divided at the end of its line, the
  lines of a linked note, the indented first line of a paragraph, a row of boxes that went on to the next line and
  justified lines set to an edge of their own (the text beside a picture) are not cut. Only blank lines are added:
  what is a heading or a table is decided as before, and on 5,104 real PDFs no other character of the text moved.
  Measured by the new `paras` score against the paragraphs the tags of 320 office PDFs mark: 0.62 to 0.80 of them
  come out as written (0.66 to 0.80 on the half the rule was not written on); the benchmark 0.77 to 0.87, the Korean
  pairs 0.90 to 0.91. A program that cuts the text of a PDF at blank lines gets more and smaller pieces than before.
  What the rule cannot know is in [docs/limitations.md](docs/limitations.md): the longest line of a block is never
  a last line, and ragged lines that share a block with wider ones can be cut in a sentence.

- **HWP, HWPX, PDF: the numbered title of a section of a Korean document is a heading.** A line of its own that is a
  number and a short Korean title ('1. 사업개요', '2) 신청 방법', '2.1 실험 방법') is written as a heading in all
  three formats when the numbers count up through the document: '1.' at level 2, '1)' and '2.1' at level 3. Such a
  title is typed at the size of the text, so it came out as text. The items of a list (one number right under the
  other), items with a value ('1. 운영기간 : …'), sentences, lines that end in a count, the second attachment of a
  release, notes at the foot of a page and paragraphs numbered by Hangul itself stay as they were. On the Korean
  PDFs with headings marked from their pages the mean score a document rose from 0.741 to 0.754 on the half the rule
  was written on and from 0.668 to 0.676 on the other, with no document worse; of 878 real HWP and HWPX files 31
  gain headings and none loses one.

- **HWP, HWPX, PDF: the head of a section of a Korean report is a heading.** A line of its own that is '□' and a short
  title ('□ 추진 배경', '□ 행사 개요'), or '부칙' alone, is written as a heading of level 3 in all three formats. Such a
  line is set at the size of the text under it, so a release of a Korean ministry came out with the bar of its
  attachment as its last heading and the sections under it as text. Items with a value ('□ 일시 : …'), sentences,
  rows of check boxes and the entries of a contents list stay text. On 225 Korean PDFs with headings marked from
  their pages by a vision model, the headings found rose from 49 % to 60 % on the half the rule was written on and
  from 38 % to 47 % on the other, with as many of the written ones right as before; of 878 real HWP and HWPX files
  132 gain headings and none loses one. With `extract_images` off, two such lines with only a picture under each
  stay text, and so do the lines of a form (a value beside its label, a telephone number, a blank to fill in). In a
  PDF a line that is found to be no such head stays in the paragraph it was a line of, and the last line of a page is
  judged by the first of the next.

- PDF: a heading with a decimal section number has the level its number says. `2.1` is one level under `2` and
  `2.1.1` one under that, down to `######`, where a document has three or more numbered headings that count upwards
  with each subsection under its section (the times of a programme and amounts are not read as sections); a heading
  without a number has the level of the numbered ones set like it. Until now the
  level was the rank of the size alone, and never deeper than `###`, so sections and their subsections often stood
  at one level. On 310 real web PDFs with headings marked by a vision model, the pairs of headings written in the
  right relation rose from 0.69 to 0.74; only the number of `#` changes, in documents with such numbers.

- PDF: about 13 % less time for a PDF (the 320 PDFs of round 1: 128.7 s to 111.6 s), with the same text. Three
  functions of pdfminer and pdfplumber that run for every character and operator are replaced by faster copies, only
  where the installed library is a version they were compared with.

- Limits: a DOCX, PPTX, HWPX, OpenDocument or EPUB file may hold about a million tags (1,024,000 by default; one for
  every 512 bytes of `max_uncompressed_bytes` where that is more), and four attributes or entity references for each. A
  file past that is refused as too large. Markup without text was bounded only by its decompressed size: a 300 KB DOCX
  of nine million empty paragraphs took more than 2 GB of memory. The largest of 2,956 real documents has 658,000 tags.
  A document past the budget that was cut at `max_chars` before, such as a DOCX table of more than about 100,000 cells,
  is now refused; raise `max_uncompressed_bytes` to read it.

### Fixed

- `.doc` and `.ppt` through LibreOffice: a date or time field that updates itself is left out, so a file gives the
  same text on every run. LibreOffice wrote the moment of the conversion there: a `.ppt` stores no value for such a
  field, and of a `.doc` LibreOffice does not keep the one Word stored (POI's `datetime.ppt` gave thirteen dates and
  times of the minute it was converted, `Bug60942.doc` the day of the conversion for '12/12/97'). A locked field, every
  other field and a DOCX or PPTX read as itself keep their text. Of the 307 `.doc` and `.ppt` of the corpora only
  those two changed, and the header of a third.

- Mail: the parameters of a header are split in linear time on every Python. Before the fix of gh-136063 (3.11.15,
  3.12.13, 3.13.10, 3.14.1) the standard library's split took the square of a header's length when many `;` stand in an
  open quote: 0.35 s for 39 KB on 3.11.11 and 3.12.9, in a header block of up to 256 KB. The split is now the later
  versions' code (`_mail._parseparam`), which gives the same parameters.

- **`IsolatedConverter` keeps its memory limit on macOS.** macOS accepts neither `RLIMIT_AS` nor a job object, so a
  worker there had only the time limit, and a memory bomb took what the machine had until then. The worker now watches
  the most memory it has held and ends once that passes `memory_limit`: the file is `DocumentTooLargeError`, as on Linux
  and Windows, and no other file is touched. It is laxer than on Linux (memory taken between two looks, every 50 ms, or
  in one call into native code, goes past the limit first); conversion takes the same time.

- PDF: a document whose cross-reference table is damaged is read whole. Where its offsets lead nowhere, pdfminer read
  only the pages it could reach: a twelve-page course guide came out as its first page, and a document of which it
  reached no page went to pdfium's simple extraction, without tables or headings. The cross-reference is now rebuilt
  from the objects in the file, as pdfium and poppler do, and the pages read as any other, with a warning
  (`damaged_part`). Of 5,104 real PDFs, the twelve such documents now give every page pdfium gives (12 pages and
  3,144 words where 108 were read); nothing else changes, and no scorecard moves.

- **PDF: a bold or slanted face with a tag after its name is read as one.** A font named 'Noto-Sans-Bold+0' or
  'TimesNewRoman-Bold+RVWMRH' was read by what stands after the last '+', so its bold section titles ('REFERENCES')
  were body text. The name is now read without the tag as well.

- **PDF: a web or e-mail address set large is no heading.** The contact lines of a cover, a flyer or a slide
  ('www.example.org', 'office@example.org') were written as headings because they are set larger than the body; set
  in bold at the body size they never were. A title that holds a count, an amount, a range of years or a name like
  'Amazon.com' is still a heading.

- **PDF: a bold title cut short with '...' is a heading.** The titles in a list of search results or articles, cut
  where they were copied ('The Last Man in the Tour de France by ...'), were written as body text because a bold line
  ending in a full stop is read as a sentence. Three full stops at the end of a bold line of its own are now read as
  an ellipsis already was.

- **PDF: section titles set in a bold face whose name does not hold the word are headings.** A LaTeX document with T1
  fonts (`SFBX1000`, `SFBI1200`) and a journal article set in the typesetter's own faces (`AdvOT85fe19e1.B`) wrote
  their section titles as body text, because a face was read as bold only where its name held a word for it ('Bold',
  'Black', 'Heavy', 'Demi', 'CMBX' and the like). Those names now count as bold too.

- Limits: an XLSX file is refused as too large when a part other than its sheets and shared strings (the workbook
  part, relationships, comments, a drawing) holds more than about a million tags, or one row of a sheet does, or what
  stands between two rows, or one shared string; a chart, the cell comments of a sheet or the drawing of its form
  controls that large is left out with a warning. A workbook had no such bound: a 106 KB file took more than 3 GB.

- Limits: a sheet or a table of shared strings of an XLSX file that declares an entity is not read (the file is
  reported as corrupted), whether or not defusedxml is installed. Without it, which is the default installation, the
  entities were expanded: a 2.4 KB workbook took more than 3 GB.

- Limits: an HTML page, also as the body of a mail, the chapter of an EPUB or content imported into a DOCX, is refused
  as too large when its tree would hold more than about a million elements, texts and comments or four million
  attributes. A page of its own had no such bound (45 MB of `<b>` took more than 3 GB), and inside a package the bytes
  that were counted did not show attributes without a value or the words of a `class`: a 166 KB EPUB took 2 GB. None of
  3,130 real pages, chapters and mails comes near the bound; they are read as before, at the same speed. Markup of more
  than about half a million elements written one to a line (a table of 60,000 rows of 8 cells, an inline SVG plot of
  520,000 marks), or a million elements however written, is refused where it was cut at `max_chars` or read whole. So is
  a page of millions of NUL characters or character references, which took 83 MB for each MB (a 66 KB DOCX: 2.4 GB).

- HWP and HWPX: a list numbered 가, 나, 다 goes on after 하 with 거, 너, 더 (then 고, 구, 그, 기), as Hangul writes it. The
  fifteenth item was 가 again, the label of the first.

- All formats: a raised number in a circle, in parentheses or with a full stop (❶, ➊, ①, ⑴) is written as it is. It
  numbers an item or marks a note and was marked as an exponent: `^❶GMO`, `일반^➊`.

- PowerPoint 97-2003 (`.ppt`) read without LibreOffice: the paragraphs of a slide's body are nested as deep as their
  level, as in PPTX. Every paragraph was an item of one flat list.

- HWP and HWPX: a photograph set as the background of an empty table cell is kept as a picture where the cell is. It
  was lost without a trace.

- Limits: `max_uncompressed_bytes` now holds for a DOCX, PPTX, XLSX, HWPX, OpenDocument or EPUB file whose ZIP directory
  states a smaller size for a part than the part decompresses to. Such a file of 2 MB took more than 3 GB of memory in
  under a second; it is now refused as too large before any part is read. A ZIP document with a bzip2, LZMA or Zstandard
  part, which no document format uses and which could not be read within a limit, is refused as corrupted.

- HWP and HWPX: the caption of a picture, or a text box, that floats beside the text with its anchor in the middle of a
  sentence no longer cuts the sentence in two. The sentence is written whole and the picture with its caption after it.

- PDF: a running head or foot set as a small table (a title beside the page number, as Word and Publisher set it) is no
  longer written as a table of one row on every page. It goes like a repeated line, and its first copy stays as a line
  when nothing else in the text says it.

- PDF: the number of a section in two parts or more set in bold a little smaller than its bold title, a gap before
  it, is joined to the title (`### 4.2.1 Location of crossing`) where it stayed a paragraph of its own before the
  heading.

- PDF: the labels of a chart or a diagram, the fields of a form, the entries of a contents list and body text set
  large are no longer written as headings when four or more of them stand in a row with no text of their own. A
  title set in several centred lines, headings with their text under or beside them and three headings in a row
  stay as they were.

- PDF: a page whose text box lies over a coloured band is no longer written as a table of two columns with every line
  cut in two. A column border that letters lie across on most lines is the hidden edge of a frame, not a border.

## [0.4.1] - 2026-12-04

This release reads Word 97-2003 and PowerPoint 97-2003 files on a machine without LibreOffice. A reader in Python
takes the text, tables with their merged cells, headings, notes, links, list numbers and bold and italic of a `.doc`,
and the titles, texts, tables, equations and speaker notes of a `.ppt`, PowerPoint 95 included; both were refused
before. On 254 public documents the `.doc` reader keeps 99.6% of the words the LibreOffice route writes, and with
LibreOffice installed both formats still go through it. Equation Editor 3.0 and MathType equations are written as
LaTeX, and a WMF or EMF picture keeps the words drawn in it. In PDF, web links are written as `[text](url)`, the
document's outline names its headings (57% of outline titles are headings, from 38%), a header or footer marked as an
artifact is written once, a word divided at a line end is put together where the document writes it whole, and tables
without rules, price lists and lists of amounts keep their rows. On the public PDF benchmark OpenDocKit scores 0.891,
from 0.889 in 0.4.0. An HTML element hidden by a `<style>` rule is left out.
The benchmark has a seventh tool, DocVortex, and a round of PDFs drawn by a public random number after every tool was
released, scored against the documents' own tags: OpenDocKit, kordoc and Docling are level there (0.804, 0.806, 0.804).
Converting the same documents gives different text in the places named above: a PDF now carries its links
(`keep_links=False` gives the text as before), and a `.doc` or `.ppt` without LibreOffice gives a result with a
warning instead of an error. No option, default or dependency of a plain install changed.

### Added

- **Word 97-2003 (.doc) files are read without LibreOffice.** A machine without LibreOffice refused every .doc. A reader
  in Python now takes its text, paragraphs, tables, headings, footnotes and endnotes, field results and text boxes, with
  one warning that pictures and headers and footers are left out (the entries below add links, emphasis, list numbers
  and merged cells); Word 6.0 / 95 files give their text. On 254 public government documents it keeps 99.6% of the words the LibreOffice route writes, about a hundred
  times faster. With LibreOffice installed the document still goes through it.

- **PowerPoint 97-2003 (.ppt) files are read without LibreOffice.** They were refused too. Each slide's title, texts,
  tables, equations and speaker notes are now read in Python and written as from a PPTX, with one warning that pictures
  and charts are left out. On 207 public government presentations it keeps 99.1% of the words the LibreOffice route
  writes, in 0.7 s against 369 s.

- **Equation Editor 3.0 and MathType equations are written as LaTeX.** In DOCX, PPTX and .ppt such an equation was a
  picture, or `[OLE object]` with pictures off. It is now read from its own data and written like a Word equation
  (`$\frac{a^2}{b}$`). On the 508 equations of 21 public government presentations, 506 are read (the other 2 are
  empty), and every one that the LibreOffice route also writes is read the same or more completely. A `.doc` read without
  LibreOffice does not have its equations.

- **WMF and EMF pictures keep their words.** A chart, a diagram or an object's icon kept as a Windows metafile
  cannot be drawn here and was left as `[Image]`. Without alt text it is now `[Image: …]` with the text the picture
  draws — chart labels, the boxes of a diagram, the caption of an icon — in the code page of each font. 38 of the 58
  metafiles of the office test corpora draw text. The picture itself is still not drawn, and the warning that counts
  such pictures stays.

- **`.ppt` without LibreOffice: bold, italic, raised and lowered characters.** A presentation read in Python wrote
  `x2` for x squared and `H2O` without its lowered 2, and nothing of what was bold or italic. The look of each run is
  now read and written as from a PPTX (`**bold**`, `*italic*`, `x^2`, `H_2O`; titles and notes stay plain). 136 of 207
  public presentations change, by marks only; 1,857 of the 1,892 lines that change are now the line the LibreOffice
  route writes.

- **PowerPoint 95 without LibreOffice.** A presentation saved for PowerPoint 95 was refused on a machine without
  LibreOffice. One saved for both versions is now read from the PowerPoint 97 copy it holds, slide by slide; one that
  is not gives its text, in the order of its slides, with a warning that the slides are not told apart. Two of 207
  public presentations are such files, and they held three quarters of the words the reader lost.

- **`.ppt` without LibreOffice: tables.** A table of a PowerPoint 97-2003 presentation read in Python is written as a
  table: it was a list of its cells from the last to the first. The rows, columns and merged cells come from the places
  of the cells. All 36 presentations with a table among 207 public ones now have theirs, 584 of 607 rows the same text as
  through LibreOffice. A group that holds text outside its cells is read as before, so no text is lost.

- **`.doc` without LibreOffice: hyperlinks.** The result of a HYPERLINK field is a link to its address, in paragraphs,
  headings, table cells and notes: 239 addresses in 62 of 254 public documents, each of which was its text alone.

- **`.doc` without LibreOffice: bold, italic, strike-through, superscript and subscript.** The characters of a Word
  97-2003 document read in Python are written as DOCX writes them: what a run sets itself, and the character styles
  Strong and Emphasis. Of 254 public documents 147 now have their bold, 133 their italic and 5 their strike-through,
  with 97% of the bold characters and 98% of the italic ones where LibreOffice has them; the text is unchanged (the
  marks count toward `max_chars`). The warning of the reader no longer lists formatting among what is left out.

- **`.doc` without LibreOffice: the numbers and bullets of lists.** A paragraph that is an item of a list is written
  with its bullet or its number, counted as in DOCX (levels, start numbers, lists that count on together), and a heading
  with the number its style gives it; a paragraph that is hidden or deleted with the changes tracked is not counted.
  Of 254 public documents 101 gain their bullets and 88 their numbers; of the numbered lines LibreOffice writes,
  9,755 now carry the same number (6,949 before). The warning of the reader no longer lists numbering among what is
  left out.

- **`.doc` without LibreOffice: a table inside a cell.** A table in a cell of another table is written as a table
  in that cell, as in DOCX; its cells were lines of the outer cell.

- **`.doc` without LibreOffice: merged cells.** A table is drawn with the cells that cover several columns or rows,
  from the edges and the merge marks of each row, as the merged tables of every other format are. The tables of 51 of
  254 public documents change; no word leaves a table.

### Fixed

- **`.doc` without LibreOffice: hidden and deleted text is left out.** Text that is hidden, or deleted with the
  changes tracked, is no longer written, as in DOCX, and a paragraph whose mark is deleted runs on into the next. In
  11 of 254 public documents 3,431 words leave, 3,422 of which the LibreOffice route does not write either.

- **`.ppt` without LibreOffice: Greek letters, arrows and signs.** A character written in a symbol font (Symbol,
  Wingdings) was left out or came out as a box: `290 m` for 290 μm, `Ga■` for Gaμν. The font each character is written
  in is now read, and the character it shows is written, as in PPTX. 37 of 207 public presentations change; all 1,236
  such characters LibreOffice reads from them are now there (401 before).

- **`.doc` without LibreOffice: notes marked by hand.** A footnote or endnote whose mark the author typed (`*`, `**`)
  instead of the automatic number was dropped, and its mark stayed in the text: a brief lost its seven notes, 527
  words. Such a note is now written like any other. 2 of 254 real documents have them.

- **`.doc` without LibreOffice: a symbol was a `(`.** A character inserted as a symbol (Symbol, Wingdings, the symbol
  fonts of WordPerfect) was read as the bracket that stands for it in the text — `the question(s intent`, `120 (F`,
  `28 U.S.C. ( 158`: it is now the character of its number in its font, as a DOCX `w:sym` is. In DOCX the known
  numbers of the WordPerfect fonts are their characters too, and the others are left out (`question=s` before); the
  faces of Wingdings and a dash made of the extender of Symbol are read in both.

- **PDF: the header and footer a document marks as such are written once.** What a PDF marks as no part of its content
  (`/Artifact`) and repeats on two pages or more, wherever it stands on them, keeps its first copy where it is and
  loses the later ones: a title four lines deep over each page, the footer of a two-page letter. Page numbers marked so
  go from every page. On 4,157 tagged real PDFs 1,483 repeated lines go from 246 documents; nothing is added or moved,
  and no word besides page counts is lost. No scorecard moves. `remove_repeated_page_lines=False` keeps every copy.

- **PDF: a word divided at the end of a line is written whole where the document writes it a second time.** 'implemen-' /
  'tation' is 'implementation' when the document has that word elsewhere, and 'long-' / 'term' keeps its hyphen when the
  document writes 'long-term'; a word found neither way stays as the page has it. Of 2,139 such line ends in 388 real
  PDFs, 1,279 are put right. The benchmark's references keep such a word as the page prints it, so its overall score
  falls from 0.8915 to 0.8913 and its word score from 0.953 to 0.951.

- **PDF: an outline title over several lines is one heading, also beside other text.** A title in a box beside the
  text, or over two lines of one column of a paper, has the other column's lines between its own down the page and was
  not found; a title whose lines stood far apart came out as two or three headings ('# 1' / '# Introduction'). Titles are
  now also looked for in the order the lines are read, and the lines of one title stay one heading. Of the outline titles
  of the real PDFs, 104 more are written as headings, none is lost, and no scorecard moves.

- **PDF: a numbered section the outline names is a heading.** The outline names a section 'Statistical Analysis' where
  the page sets '2.6. Statistical Analysis', so the line was not found and stayed body text. A line that starts with its
  section's number now holds the title after the number. Of the outline titles of the real PDFs, 53 more are written as
  headings, none is lost, and no scorecard moves.

- **PDF: links in tables and in rows joined later are written.** A link was a mark on a line, and every step that made
  new lines or table cells after the marks were set dropped it: a footer of three links lost all three, and a timetable
  kept one of its eleven 'Click here to join'. The page now keeps its links and gives them back where the page is
  written; in a table a link is written only when its text and order are certain, the order taken from the cells of a
  ruled table. Of the 4,832 web addresses of 2,604 real PDFs, 17.9% are in no output, down from 24.7%; none that was
  written is lost, and no scorecard moves.

- **PDF: a price list keeps each price with its item.** A menu, a fee schedule or a bill sets each item's price far to
  the right, often with a line of description under the item and no rules: read line by line, the prices came apart from
  their items and stood together after the text. Such a list is now a table of items, with their descriptions, and
  prices, under the header over the prices where there is one. On the data tables of tagged office PDFs the table score
  rises from 0.71 to 0.73 on documents kept apart from the rules; no scorecard moves.

- **PDF: a date alone is no heading.** The date on the cover of a report or over a letter ('June 2023', 'Le 19 janvier
  2021', '29. März 2019') was set large and written as a heading of the text. A line that is only a date with its month,
  in seven languages, is now body text; a year alone (a timeline) and a date led by its weekday (the day of a programme)
  are left as they were, and so are the dates of a document that heads its sections with them (a monthly report). One
  benchmark document's cover date stops being a heading; with the entry on section titles below, heading structure on
  the benchmark stands at 0.837, from 0.835.

- **PDF: the outline names the headings.** A PDF's bookmarks are its author's own list of headings, yet of the outline
  titles of 2,604 real PDFs only 38% were written as headings. A line whose text is the title of an outline entry
  pointing at its page is now a heading at the entry's depth, whatever its size: 57% are. Against the headings tagged in
  office PDFs the F1 rises from 0.563 to 0.601 (0.517 to 0.566 on the documents kept apart); the Korean pairs' heading score from 0.825 to 0.859. The public
  benchmark's PDFs carry no outline and do not move.

- **PDF: section titles at the size of the body are headings.** Papers and reports often set their numbered section
  titles at the size and weight of the body ('I. INTRODUCTION' centred, 'A. Citizens Sourcing and Reporting' in
  italics), and a title in small capitals was measured at the size of its smaller letters: such titles were read as body
  text. A one-line section number and short title over its body, set apart by capitals, a slanted or bold face or a
  place in the middle, is now a heading, and a line in small capitals is measured by its larger letters. Against the
  headings tagged in 207 office PDFs the F1 rises on both halves (0.558 to 0.563 and 0.516 to 0.517), heading structure
  on the benchmark from 0.835 to 0.837, and no other scorecard moves.

- **PDF: a slide's ruled table keeps its last row and its column names.** Slides draw the rules between columns a little
  short of the bottom of a last row that has no rule under it, and name the columns on a line over the top rule. The
  last row became one cell over three columns, its texts read in turn line by line, and the column names fell out as
  paragraphs. A rule that comes down through most of the last row now divides it, in tables of three columns or more,
  and a line of short names over the top rule, one per column with white between, becomes the header of a table that has
  none. On the benchmark table structure rises from 0.822 to 0.831; no other scorecard moves, and of 3,258 real PDFs one
  changes, for the better.

- **PDF: a table set without rules whose rows stand apart is read as a table.** A slide saved as PDF sets its tables
  so, often over a picture of the grid: the cells wrap over several lines, a row header stands at the middle of its
  row, and only white tells the rows and columns apart. Such a table was read cell by cell, every short cell a
  heading. It is now one table, with each wrapped cell joined. It takes a header of one line of short cells, three
  rows under it starting together, cells that are no bulleted items or sentences, and no running text cut by the
  row borders: of 3,258 real PDFs none changes, and on the benchmark table structure rises from 0.803 to 0.822
  (overall 0.889 to 0.892 with this change; 0.891 with every change of this release).

- **PDF: items keep their amounts in two-column lists and statements.** A list of names and numbers whose number column
  has a header or a unit line over it ('CEC of pure colloid', 'cmolc/kg'), and a statement whose items are indented by
  level over one right-aligned column of amounts ('Income', 'Event Registration', 'Total Income', '$3,724.00'), had all
  their items read before all their numbers. Each item is now written with its number ('Event Registration $3,724.00').
  Of 3,258 real PDFs, 19 change: in 14, accounts, staff and equipment lists, contents pages, code tables and price
  lists keep their pairs; in 4 the pairs are kept but a line left out of a group is taken for a heading or a table of
  numbers is partly reordered; on one contents page the chapter rows further down lose their page numbers. No
  structure scorecard moves.

### Changed

- **PDF: a page with pictures is read once.** The clip of each picture was found by interpreting the page a second
  time; it is now noted in the one reading. The output is the same (653 real PDFs compared: every text, clip and
  picture), in 3% less time.

- **HTML: what a `<style>` rule hides is hidden.** An element hidden by a class or an id (`.hidden { display: none }`)
  was read as body text, because only the `style` attribute of an element was looked at: the hidden link farm of a
  hacked page, the trap field of a form, cookie notices, privacy dialogs, 'scroll to top'. A rule that names one
  element by its class or id and sets `display: none` at the top of a style sheet of the screen now hides it, unless
  another rule of the page could show it again, one of its other classes says it is shown (`d-md-block`, `md:flex`),
  or it holds the main content or as much text as the rest of the page. Rules inside `@media`, in a print sheet or
  inside `<noscript>` hide nothing. A folded answer hidden this way is kept as before. Of 2,300 pages of the web 135
  change, 76 of them by losing a hidden link farm, and none is left empty. The pass takes 2.8% of the conversion time
  of a page.

- **PDF: web links are written as `[text](url)`, as in every other format.** The address of a link annotation is written
  over the text it covers (`keep_links`, on by default; `http`, `https` and `mailto` only). A link whose text shows its
  own address keeps only the text. Of the distinct web addresses of 3,258 real PDFs, 61% were in no output and 25%
  were after this change (the entry on links in tables, under Fixed, takes it further, counted on the 2,604 of those
  PDFs that have web addresses). The public benchmark's references hold no links and its evaluator
  compares link syntax as characters, so its overall score falls from 0.8931 to 0.8908;
  `ConvertOptions(keep_links=False)` gives the text as before.

## [0.4.0] - 2026-11-30

This release is mostly PDF, and it was written from real PDFs: a census of the programs that write them and a few
thousand samples, read one by one where a change touched them. A table with a cell over several columns is written
with its spans. A PDF saved by Hangul gives back its tables from the clips around its cells. A PDF printed by Chrome
keeps its spaces, text outside its clipping path is left out, slanted text is kept, strings set with character
spacing are placed where they are drawn, and page numbers, contents pages and titles that were read wrong are read
right. On the public PDF benchmark OpenDocKit scores 0.889, from 0.877 in 0.3.16.
New: pictures and scans can be read by Anthropic's Claude or Google's Gemini as well as by OpenAI, and
`transcribe=True` asks any of the three for the text in a picture and nothing else.
In every format with tables but sheets, a value over 100 characters in a vertically merged cell is written once.
The benchmark was run again on six tools and on five more formats, and the READMEs are written from it.
Converting the same documents gives different text in the places named above; no option, default or dependency of a
plain install changed.

### Added

- **Pictures can be described by Anthropic's Claude or Google's Gemini as well as by OpenAI.** `AnthropicImageDescriber()`
  and `GeminiImageDescriber()` stand beside `OpenAIImageDescriber()`, `image_describer("gemini")` picks one by name, and
  the command line takes `--describe --provider anthropic` or `--provider gemini`. Each needs its optional extra
  (`opendockit[anthropic]`, `opendockit[gemini]`) and reads its own key (`ANTHROPIC_API_KEY`, `GEMINI_API_KEY`). `--model`
  now defaults to the chosen provider's model.
- **A vision model can be asked for the text in a picture and nothing else.** `transcribe=True` on any of the three
  describers (`image_describer("gemini", transcribe=True)`) and `--transcribe` on the command line ask for the letters
  of a picture in reading order, with no summary, no table of a chart's values and no account of a photo; a picture
  inside a document without text is removed like a decoration. The default is unchanged: pictures are described.

- **The tests run in code page 949, the default of Korean Windows, on every change** (the `code page 949` job of CI).
  The runners run in 1252, so no run of the suite had the code page most Korean users have. The job runs the suite by
  a copy of the interpreter whose manifest names that code page, which Windows honours whatever its own locale;
  `.github/scripts/code_page_949.py` does the same on any Windows machine.
- **The tests read PDFs encrypted with AES-128 and AES-256** (`TestEncryptedWithAes`). Every encrypted PDF of the
  tests was RC4, also the one named `aes`, so pdfminer's AES decryption, the part that needs cryptography, was not run.
  `tests/pdf_encryption.py` encrypts reportlab's PDFs with AES; qpdf and pypdf open them with both passwords.

### Changed

- **A long value in a vertically merged table cell is written once.** A merged value is repeated on every row it
  covers so that each row reads by itself; that is right for a label (`합계`, the name of a group) and wrong for a
  paragraph: a note of 626 characters beside 144 rows was written 144 times. A value over 100 characters now stands in
  its first row and the cells below it are empty, in DOCX, PPTX, HWPX, ODT, RTF, HTML and PDF tables alike and in
  every other format whose tables are drawn through the same grid (sheets repeat as before). Of 3,258 real PDFs 79 change, the heaviest to a fifth of their size, and none loses a word.

- **A scanned page is asked for less structure of its own making.** The vision model is asked for a heading only where
  the page sets a title apart, to leave out logos and seals, and to write characters as printed. On scanned Korean
  press releases read by Claude Sonnet 5.5 the headings of twenty documents fell from 148 to 91 (the originals have
  46), and on twenty others, which the wording was not written on, the score against the originals rose from 0.713
  to 0.738. Output for scanned pages changes; nothing else does.

- **PDF: the lines of a table of contents are no headings.** The titles of parts set in bold among the entries of a
  contents page, and entries set larger than the body, were written as headings (`## Part I`, `### Introduction 1`),
  so every title came twice. The lines among the entries of a contents page without leaders are now body lines.

- **The message for a .doc or .ppt without LibreOffice names the command for Windows too.** It gave
  `brew install --cask libreoffice` and `apt install libreoffice`, and now also
  `winget install TheDocumentFoundation.LibreOffice`, the package winget knows LibreOffice by; the READMEs say the
  same. It runs LibreOffice's own MSI, which records the install where the bridge already looks it up.

- **PDF: a table of contents without leaders keeps each page number beside its entry.** The numbers stand far to
  the right of the entries and came out in a bunch after them (`Introduction`, `Section 1.1: …`, then `v`, `1`, `3`).
  A column of three page numbers or more that stand over one another and do not fall is now read row by row,
  `Introduction 1`; the lines of running text numbered in the margin are left as they were.

- **PDF: the number of a section set apart from its title stays with it.** A book and a paper set the number a tab
  before the title with no mark after it. `12   Conclusion` came out as `12` and `# Conclusion`, `B.4  Instruction
  Tuning` as two headings. A bold number before a bold title at its size is now one heading, `# 12 Conclusion`.

- **PDF: text set at an angle is read.** Slanted text outside table cells was dropped with no warning, as a watermark
  might be: the heads of the columns of a table set at 45 degrees, the stations of a timetable, the streets of a
  site plan, a slogan across a corner. It is now read along its own direction and placed at the end of its page, as
  text turned a quarter already was. A watermark (large or pale) stays out, and so do the numbers of a drawing and
  the letters of a text set along a curve; a stamp across every page is written once. A page of slanted text
  alone is read as before. Of 3,258 real PDFs 39 gain lines (598) and none loses any.

- **PDF: words and numbers no longer break where a line is drawn as several strings with character spacing.** The
  spacing (`Tc`) comes after every glyph, and the PDF library left it out after the last glyph of each string, so
  the next string stood short of its place: `$ 3 36,785` for `$ 336,785`, `availab le`, `I S BN 9 7 8 - 5` for
  `ISBN 978-5`. The strings are now drawn where a viewer draws them. Of 3,258 real PDFs 132 have characters out of
  place this way and 43 read otherwise now; set against pdfium, 12,600 more characters stand where it draws them.

- **PDF: text drawn outside its clipping path is no longer read.** A spreadsheet draws the whole of a long cell and
  clips it to the cell; a layout program leaves the text of a frame that was cropped away in the content stream.
  Nobody sees that text, and it came out as words of the document: the end of one cell among the letters of the
  next (`dAD 1AºU GTO S E-V IER JO` for `ADAUTO SEVERO`), leader dots by the thousand, a second copy of a page of
  a paper, the text of cropped frames. The clip is now followed through the page and its form XObjects, and a
  character is left out when no part of it can lie inside the clip. A letter cut by the edge of a clip stays, and
  so does invisible text (the text layer of a scan) and any character whose place or ink the reader cannot tell (a
  Type3 font, a font without widths or without a font box). Of 3,258 real PDFs 82 change. pdfium's own clip path
  agrees on 49,346 of the 49,349 characters left out on their first pages, and drawing those pages without the
  text objects left out whole changes no pixel.

- **PDF: a line repeated on every page is written once when it holds a word nothing else in the text holds.** Every
  copy of a repeated header or footer was removed, the first too. In a document that is one long list or table the
  title stands in the page header alone, and it went with the page numbers; so did the name of a journal, the period
  of a report, a case number. Such a line is now written once, before the text of the first page that has it (after
  it for a footer), without its page number and always as one stretch of the line as it stands. A running head
  whose words the body has (the title of the chapter, the authors of a paper) goes from every page as before, and
  so does every page number. A document whose pages hold
  nothing else stays without text. `remove_repeated_page_lines=False` still keeps every copy.

- **A PDF saved by Hangul gives back the tables of its document.** Hangul's own PDF export (Producer `Hancom PDF`)
  sets a clipping path around each table cell before it draws the cell, and those boxes are the cells of the table
  as the document had them: its columns, its rows, its merged cells and the tables inside its cells. They are read
  now, where the rules drawn on the page gave only the borders that are visible (the contact table at the end of a
  press release came out with four columns for six) and a table without rules was guessed from the alignment of its
  text. Against the HWPX of the same release, table structure (TEDS) rises from 0.6125 to 0.9503 on the Korean pairs
  and from 0.6091 to 0.9689 on the Korean holdout, and the overall score from 0.7807 to 0.9171 and from 0.8005 to
  0.9381; text order, headings and words rise as well. A row of boxes is a line and boxes that frame text are that
  text, as the HWPX reader writes them. PDFs of every other program are read exactly as before: the benchmark, the
  PDF twins and the script twins do not change by a character. Conversion takes the time and the memory it took.
- **A ruled PDF table with a cell over several columns is written with its spans.** pdfplumber states each cell box,
  and the places a merged cell hides were written as empty cells: the text of a cell over three columns stood in
  whichever column its middle fell in, between empty ones (`| 15:00~15:05 | | 오프닝 영상 | |`), and nothing said
  which columns it covers. Such a table is now HTML with `colspan` and `rowspan`, as a DOCX, HWPX, ODF or HTML table
  with merged cells already was; a table merged only down its rows stays Markdown with the value on every row (a
  value over 100 characters once, as above). Table
  structure (TEDS) rises from 0.5745 to 0.5945 on the Korean pairs, from 0.5812 to 0.6029 on the Korean holdout and
  from 0.7761 to 0.7797 on the benchmark. Where the boxes do not lay the grid out one to a place (a cell that holds a
  table, a box over others), or a step after the search wrote the rows again (a table given the header of the table
  on the previous page, one read from the right), the table is written as before; a table continued from the
  previous page with the same columns keeps its spans, and so does a table with a picture in a cell over several
  rows. A two-level header, merged into one row (`문의 1월 | 문의 2월`), is written with its spans as well, `문의`
  over the columns of `1월` and `2월`: table structure rises again, from 0.5945 to 0.6125 on the Korean pairs and
  from 0.7797 to 0.7811 on the benchmark; the merged row is still what is written where the spans cannot be. A table
  read from the tags of a tagged PDF and with a cell over several columns is written with the spans its structure tree
  states: table structure rises from 0.8464 to 0.8673 on the tagged PDF twins.

- **The PDF benchmark is cut in two: a half rules may be written on and a holdout that is run, not read**
  (`evals/pdf_benchmark_holdout.txt`). `evals.run` takes `--only` and `--without` to score one half, and a rule found
  on the first half is kept only when the holdout half does not fall.

- **The benchmark was run again on the six tools, and on five more formats.** The 200 documents of the PDF
  benchmark were written as DOCX, ODT, RTF, HTML and EPUB and every tool was scored on them against the same
  references: OpenDocKit scores 0.99 in all five, and every other tool reads none of one format or falls under 0.95
  in one. On the PDFs themselves OpenDocKit scores 0.889, from 0.877 in the run of 2026-11-24 (Docling 0.892, kordoc
  0.965). The report also gives every tool's score on the half of that benchmark OpenDocKit only runs (0.861, Docling
  0.871), and the comparison in the READMEs is written from this run.

### Security

- **A PDF with a JPEG 2000 picture pdfium cannot draw no longer ends the program converting it.** pdfium stops the
  process, with a check that ends it rather than an error, when a JPEG 2000 picture's colour space asks for more
  components than the picture holds (a DeviceN of four colorants over two components), and when an image mask's
  picture is one it takes for gray. The PDF.js test file `jpx_numcomps.pdf`, 10 KB, ended every program that converted
  it in its own process, a server with it. The reader now reads the headers of a document's JPEG 2000 pictures and the
  colour spaces pdfium would take for them before it draws anything, and for such a document draws no picture and says so
  in a warning; its text is read as before. The rules follow pdfium's code, each measured on a picture built for it. A
  file whose bytes name no JPEG 2000 filter costs one search of them. A server should still convert in
  `IsolatedConverter`: a file made to stop pdfium can find other ways.

- **Windows, Python 3.12.0 to 3.12.3: only this user may open the folder of a .doc or .ppt conversion.** `mkdtemp`
  gave a folder the permissions of the temporary folder above it before Python 3.12.4 (CVE-2024-4030), so under a
  TEMP that others may read, the uploaded document in it could be read by them too. The folder is now made there as
  3.12.4 makes it, open to SYSTEM, the administrators and its owner alone; from 3.12.4 on nothing changes.

- **Windows: a server killed outright no longer leaves an uploaded .doc or .ppt on disk.** The guard that removes the
  folder of a LibreOffice conversion was started by the worker, and so was in the job of `IsolatedConverter`'s workers,
  which the kernel ends whole when the server dies: it went with the worker, and the folder stayed in the temporary
  folder with the uploaded document in it. The guard is started out of that job now, and removes the folder. Where the
  server runs in a job of its host that lets no process go, the guard is started in it, as before.

### Fixed

- **PDF: a page number just outside the margin of its page no longer stays in the text.** `Page 4/30` at the foot of
  thirty small pages, `Page 2 of 9` over a three-line footer and `-3-` beside a case number stood on every page: a
  piece outside the margin band was compared down to its digits. A number at the top or bottom of the page that counts
  with the pages on half of them or more is the page number. Page counts are read in more languages too (`Seite 2/6`,
  `Página 3 de 10`, `Blz. 3 van 10`).
- **PDF: a label spread over the width of its table cell is no longer spelled out.** `채 용 담 당 부 서` and
  `マ ー ケ テ ィ ン グ 特 論`, the labels of Korean and Japanese forms set to fill their cells, read `채용담당부서`
  and `マーケティング特論`, and a head in letter-spaced capitals reads as its word. Digits, signs and short runs of
  Latin letters at even gaps are left as they are: they are the items of a row, not a word.
- **PDF: the title of a cover set in three large lines is a heading**, and so is a bold section title that is a
  question in capitals. A title of three lines at twice the body size or more was body text, since a heading had two
  lines at most; a question of five words or more in a bold line was a sentence.
- **PDF: a number in a table cell is no longer cut after its first digit by a space drawn on it.** Slide and
  spreadsheet programs draw a number set to the right and then the spaces that pad it, the last one on the first digit:
  `13.123` read `1 3.123`, `$ 160.00` read `$ 1 60.00`. A space at the place of a letter, and the last of a run of
  spaces that runs into one, is left out of the text of ruled cells; Thai words written with a space of no width
  before a vowel are whole too.
- **PDF: the table of a slide whose rules are off their axis by a rounding is found.** A slide program writes its
  coordinates in units of its own under a matrix, and a horizontal rule then ends 0.00008pt higher than it starts;
  such a rule was read as a vertical one, the table came out as pieces of its aligned text, and the text of its cells
  could be spelled out a letter at a time (`R e d w i n e`). Rules that are off together, and characters turned by
  the same error, are read as drawn.
- **PDF: a bar chart with its values written inside the bars is no longer a table of those values.** Bars holding a
  number each are bars; shaded cells, the rows of a table of numbers and the fills behind the figures of a statement
  are not.
- **PDF: the title over a table that fills its page is a heading.** Where the largest print of a document is also its
  commonest and the cells of its tables are smaller, a title of one or two lines over a table is no longer taken for
  body text.

- **A describer used by one `asyncio.run` after another without `aclose` no longer keeps the client of every loop.**
  Each client held its event loop, so the entry of an ended loop never left: a worker that described a hundred
  documents held a hundred clients and two hundred open sockets, and failed at the limit of open files (256 on macOS).
  The clients of ended loops are now let go when the next one is made. `aclose` before the loop ends is still the
  clean way.

- **The MCP server starts on Windows on Arm, 32-bit Windows and Intel Macs.** cryptography, which the PDF reader
  needs, has published no wheel for Windows on Arm since 46.0.4 and none for 32-bit Windows or Intel macOS since
  49.0.0, and uvx and pip took its newest release and built it from source, which needs Rust and a C toolchain: on a
  machine without them the plugins' server did not start and `pip install opendockit` failed. The Claude Code and
  Hermes plugins, the MCP Registry entry and the configurations in the README now pass uvx
  `--no-build-package cryptography`, which takes the newest release with a wheel and changes nothing where the newest
  has one; for pip, `pip install --prefer-binary opendockit` does the same. Measured on GitHub's runners for each, the
  samples convert there to the same bytes as on x64. Where no release has a wheel, as on Linux s390x or FreeBSD, uv
  cannot install cryptography with the option: the two arguments are left out there (docs/limitations.md).

- **PDF: the text a Canon scanner recognised is read.** IJ Scan Utility writes the text of a scan in a font whose
  ToUnicode map gives the letters under 128 with a destination of one byte. Each was read as nothing: a scanned
  page came out as its accented letters alone, with no warning. The byte is read as the number it is.

- **PDF: pages that cannot be reached in a damaged file are reported.** In a PDF with a damaged cross-reference
  section (a linearized file whose sections are not linked, a section numbered off by one) pdfminer found one page
  and the document came out as that page with no warning. A warning now says how many pages were not read.

- **HWP, HWPX: a headline broken by hand in two lines is a heading.** The title of a Korean press release stands in a
  box, and as often as not it is one paragraph with a line break in it. Such a paragraph was no heading, so the
  release had its headline as text: 13 of 118 releases. It is read as one title line now, as two paragraphs of one
  size already were.

- **PDF: text in a frame above a table open at its sides is no longer lost.** Such a table is looked for in a region
  cut out of the page. A frame drawn around the whole page made one of its cells reach from the top of the page down
  into that region, and the cell was read from the region alone: the title and the opening paragraph of a leaflet
  came out nowhere, with no warning, and a word at the edge of such a cell was cut short. A table with a cell
  that reaches out of its region is no longer taken from that search.

- **PDF: a letter TeX sets under an accent is the accented letter.** TeX draws `é` as two glyphs, the accent and
  then the letter under it, wherever its font has no glyph for both, and every such letter of a French, Spanish or
  German paper came out as the two (`autoris´e`, `math´ematiques`). The letter drawn at the place of the accent
  before it is now that letter with its accent, where Unicode has one.

- **A tagged PDF table with a row that runs over the end of a page is read from its tags.** One such row — a cell
  long enough to continue on the next page — left the whole table to be guessed from the page, on every page it
  stands on. The row is now a row on each of the two pages, with what each cell holds there, as the continued cell
  of a ruled table is. On the tagged PDF twins table structure (TEDS) rises from 0.8673 to 0.9363 (six documents,
  none falling).

- **A PDF printed by Chrome keeps its spaces.** With some fonts (NanumGothic, Apple SD Gothic Neo, the font Chrome
  takes on a Korean Mac for a page that names none) Chrome draws a space as a glyph its font calls U+0001 and says
  around it that it is a space (`ActualText`). Such a statement of nothing to see was left unread, so every space of
  the document was lost: `정부는 오늘 새로운 정책을` came out as `정부는오늘새로운정책을`. One space is now taken by a
  glyph whose own text is a control character. Of the words of 200 documents printed by Chrome 158, 20% were found
  before and 99.9% now; no text of the benchmark, the PDF twins or the Korean lists changes.

- **`pytest -n auto` starts under a path with Hangul in code page 949.** execnet sends each worker of pytest-xdist its
  code as UTF-8, and the worker reads it in the code page: on Korean Windows with default settings, a checkout under
  `바탕 화면` (the Desktop OneDrive keeps) ended every worker at once, and the first command of AGENTS.md stopped with
  `EOFError` before a test ran. The suite now has that code sent as ASCII, which reads the same in every code page;
  under an ASCII path the bytes sent are those of before. `PYTHONUTF8=1` is no longer needed for it.

- **The scripts of `evals/` write their reports as UTF-8 whatever the code page.** Under code page 949, the default of
  Korean Windows, a report sent to a file or a pipe stopped with a UnicodeEncodeError at the first character the code
  page lacks, an emoji or a Vietnamese letter in the name or the words of a document, and the corpora are written in
  nineteen scripts and more. They now write UTF-8 with LF line ends, as the command line does. CONTRIBUTING says what
  else a checkout under a path that is not ASCII needs in that code page.

- **`examples/run_examples.py` and the scripts of `evals/` no longer change the line ends of committed files.** The
  outputs of the samples, the baselines and `korean_pairs.tsv` are committed with LF and have no line-end attribute,
  and were written with the line ends of the system: on Windows where `core.autocrlf` is false, `git diff
  examples/output` showed every line of 21 files as changed, with no word of them different. They are now written
  with the line ends the file has, which is what its checkout gave it, and LF when it is new; the files that are not
  committed (reports, corpora) are written with LF. Writing the committed files with LF was not taken: where
  `core.autocrlf` is true, the default of Git for Windows, Git then showed all 21 as modified.

- **Windows: a server or a program without a console no longer opens a window for every document.** A process without
  a console — started with DETACHED_PROCESS, or a desktop program under `pythonw` — gives every console program it
  starts a console of its own, and that console opens a window on the desktop. `IsolatedConverter` starts a worker for
  every file, and in a server started detached each one opened a window while it converted: three files, three windows.
  With LibreOffice's folder on `PATH`, `soffice` is its `soffice.com`, a console program, and every `.doc` or `.ppt`
  converted from such a process opened one too. The workers of a server without a console, and LibreOffice, are now
  started without a window; a server with a console starts its workers as before, sharing it with them.

- **Windows: the timing tests run on the performance cores of a hybrid CPU.** Windows 11 runs a process in the
  background, such as a test run whose terminal lost the focus, on the efficiency cores, two to two and a half times
  slower than a performance core, which takes that much of the margin of every bound in seconds. The processes of a
  test run now ask Windows not to be throttled. On an Intel Core Ultra 7 155H the timing suite took 26 minutes and now
  takes 15. No bound was changed.

- **A document reads the same on Windows as elsewhere when it names a code page of Windows.** Windows lends Python
  codecs that no other system has: the machine's own code pages (`mbcs`, also named `ansi` and `dbcs`, and `oem`),
  and from Python 3.14 every code page Windows converts, by number. HTML, mail or text declaring `ansi`, an RTF with
  `\ansicpg51949` or `\ansicpg1`, a mail with `=?cp20866?…?=` were read in them on Windows only — and with `ansi`
  or `\ansicpg1` in whatever code page that machine had. An XLS with the code page 708 or 1047, and an XLSX whose
  sheet declares `encoding="cp20866"`, were converted on Windows under Python 3.14 and refused as corrupted
  everywhere else. Such a name is now one Python does not know, as it always was on Linux and macOS, where nothing
  changes.
- **Text without a stated charset: a guess that reads it as something nobody writes is not taken.** The statistics of
  a short text cannot tell Latin code pages apart, and ranked first readings with a sign inside a word or a capital
  inside a small one: Czech `Každý má právo` came out as `Ka˛dż mį prįvo`, `Søren` in another language as `S°ren`.
  With charset-normalizer 3.5.3, which a new install has had since 2026-11-23, Finnish `Ketään` came out as
  `Ket‰‰n` and Spanish `distinción` as `distinciˇn` as well. Of 47,684 samples in 59 languages, 34,770 are read
  right with charset-normalizer 3.5.2, from 32,798, and none that was right is wrong now; with 3.5.3 it is
  34,837. Of 5,146 labelled files of two public data sets 188 more
  are read right, among them Arabic, Chinese and Cyrillic files a Latin code page had been taken for, and two whose own
  text was already garbled (`Ã¥`) are read otherwise.

- **A meeting timed with DURATION in a year before 1000 ends the same on every system.** Its end was written with
  `strftime`, whose `%Y` glibc writes without its zeros before 1000 and which Python pads itself only from 3.14. On
  Linux with Python 3.12 and 3.13 the end came out as written (`9990314T113000Z`), and the end of an all-day event
  was neither moved to its last day nor dropped. Windows wrote it right, and years from 1000 on were written alike
  everywhere.

- **A mail reads the same on every supported Python.** Two fixes of the standard library came in patch releases, and
  the Python of Ubuntu 24.04, 3.12.3, has neither: up to 3.12.7 and in 3.13.0 a header value that starts on the next
  line (`Content-Transfer-Encoding:` and then ` base64`) kept the line break in front of it, and up to 3.12.8 and in
  3.13.0 and 3.13.1 a transfer encoding with white space around it (`base64 `) was not recognised. Such a body came
  out as its base64 or quoted-printable text instead of being decoded, and a mail that declares one boundary and
  writes another, with such a header in a part, came out as its delimiter lines and part headers. Mails are now read
  as the later versions read them, on every version.

- **A mail parameter in RFC 2231 pieces reads the same on every supported Python.** Every release of 3.12 and 3.13.0
  to 3.13.4 sort the pieces of a parameter whole, and a piece without a number among numbered ones
  (`filename*=utf-8''a; filename*1=b.pdf`) raised an error out of every reader of that header. A mail with such a
  piece in its boundary or charset, or in any parameter beside them, was rejected as corrupted, and such an attachment
  name was counted as unnamed; two pieces of one number were joined in the order of their values. Python 3.13.5 and
  later join the pieces by number, and the mail reader now does so on every version: the mail is read and the
  attachment is named `ab.pdf`.

- **The documentation no longer says WMF and EMF pictures are drawn on Windows.** Pillow draws them only on
  Windows, through GDI, and up to 0.3.2 they were pictures there. Since 0.3.3 a picture is read only in a raster
  format decoded in this process, so they stay `[Image]` with a warning on every system. The notes of 0.3.3 did not
  say so, and `docs/limitations.md` still said they cannot be rendered on macOS and Linux.

## [0.3.16] - 2026-11-25

Most of this release comes from real documents rather than the ones the tests build: files attached to the issues of
other readers, public Hangul samples, and a new report (`evals/changes.py`) that lists what a change does to the text
of any folder of documents. What they showed is fixed here. In PDF: fonts read by the wrong table (1,261 of the
glyphs of Arial, the accented letters of a French statement), text set on a grid, two pages on one sheet, a table
with an open side. In Hangul documents: a table written before the line that introduces it, a caption on the wrong
side, tracked deletions that stayed, titles hidden by one outline heading. In Word, PowerPoint and Hangul documents:
a typed `#` read as a heading. Text without a stated charset was read in the wrong Latin code page. Files made to
take gigabytes of memory or a minute of time are bounded.
New: LightRAG reads documents with OpenDocKit, and `opendockit FILE -o OUT` writes the same bytes in any shell. The
benchmark was run again on six tools, kordoc among them, and the READMEs show where OpenDocKit is behind as well.
One sample output changed: `table.hwp` writes its caption under the table, where the document sets it.

### Added

- **LightRAG reads documents with OpenDocKit** (`pip install "opendockit[lightrag]"`). LightRAG finds the engine
  `opendockit` by itself when both are installed, and a routing rule such as
  `LIGHTRAG_PARSER="hwp:opendockit,hwpx:opendockit,doc:opendockit"` sends documents to it: Hangul documents and the
  old Office formats, which LightRAG's local engines do not read, and any other document whose tables and headings
  should arrive as Markdown. A document is stored whole, up to 10,000,000 characters; a scan and a longer document
  are marked failed with a sentence that says why. Nothing changes for a document that is not sent to it
  ([docs/integrations.md](docs/integrations.md#lightrag)).
- **`opendockit FILE -o OUT`** writes the output to OUT instead of standard output: the same bytes, UTF-8 with LF line
  ends, whatever the shell. Windows PowerShell 5.1 re-encodes what a program prints, and under cp949, the Korean
  default, `opendockit report.hwp > report.md` garbled the Korean text. A conversion that fails leaves OUT as it
  was, and OUT may not be the document itself. With `--describe`, an OUT that is a folder or whose folder does not
  exist is said before any picture is sent to the vision model.
- **A report of what a change does to real documents** (`evals/changes.py`): it converts folders of documents with the
  reader before and after a change and lists the texts that changed, the words that are gone, the headings that
  appeared or went, the documents refused now and the HWP and HWPX twins that no longer convert alike.
- **Two checks of the HWP and HWPX readers on every change to them** (the `Hangul` workflow). `evals/parity.py` converts
  one document saved in both formats and fails when two texts that were the same are not any more. `evals/damage.py`
  cuts, flips and overwrites real documents — the file, a part of a ZIP package, a stream of an HWP file — and converts
  each copy in a worker: none may end it, hang or raise anything but a conversion error. 47,193 damaged copies of the
  public samples did none of these.
- **A scorecard for text without a stated charset** (`evals/encodings.py`, the `Encodings` workflow): each text is
  written in the code pages of its language and read back, 12,348 samples of one language and 35,336 with a foreign
  name or sign among them. A change fails when a sample that was read right is read wrong.

### Changed

- **The benchmark was run again, on six tools.** kordoc joins MarkItDown, Kreuzberg, Unstructured and Docling, and the
  report gains a PDF benchmark we did not write (the 200 documents of opendataloader-bench, scored in the same run), a
  count of the words of each source that are missing from each tool's output, and installed sizes measured on the
  runner. The READMEs show the new figures, including where OpenDocKit is behind
  ([benchmarks/README.md](benchmarks/README.md)).
- **Windows: the command line writes LF line ends**, as on Linux and macOS. Redirected or piped, every line of its
  output and its messages ended in CR LF, so the same document gave other bytes on Windows and a Markdown file for a
  model carried a CR on every line. A console shows no difference.
- **ODS: a date is written from its stored value, as for XLSX.** A date cell was written as the sheet shows it:
  `05/01/24`, the fifth of January in one locale and the first of May in another. It is now `2024-01-05`, by the rule of
  the XLSX reader. A workbook of sixteen date formats saved as ODS gives the same table as its XLSX.
- **HTML, EPUB: a note reference is written `[n]`.** A raised note link read as an exponent (`GDP 2.5` and note 4:
  `2.5^4`), and the digits of a link marked as a note reference without being raised ran into what stood before them
  (`1,200` and note 1: `1,2001`). A raised number that is no link stays an exponent.
- **HWP, HWPX: a caption is written where the document sets it**, under a table or above it, and the caption of a
  picture as a block of its own; the two readers now agree. A table's caption was always written above it.
- **HWP, HWPX: a table drawn under the line that introduces it is written after that line.** Hangul usually keeps
  the control of a table that is not treated as a character before the first character of its paragraph and draws
  the table by an offset. The table came first and its label after it, at the end of the document for a table of two
  pages. The offset and the stored lines of the paragraph now say where the table stands.
- **HWP, HWPX: a table that only frames text is read as that text.** The box around a summary is drawn as a table of
  three rows and columns with the label across its top line; it came out as an HTML table with empty cells.
- **HWPX converts faster**: the name of an element is remembered by its tag instead of being split each time.

### Security

- **PDF: a stream behind an ASCII85 filter no longer takes forty times its size to decode.** A 10 MB file took
  405 MB and takes 134 MB; the bytes decoded are the same. A stream of white space behind the filter no longer takes
  time that grows with the square of its length (80,000 spaces: 12 s, now 2 ms).
- **PDF: one string of a million glyphs no longer takes gigabytes.** A string is one token however long, so a
  1.5 KB file whose one string held a million glyphs took 20 s and 2.5 GB, and thirty million more than 3 GB. What
  pdfminer reads of a page is bounded where it reads it — the length of a string, the glyphs drawn and kept, the
  text they stand for — and a page past it is read with simple extraction. A page whose font gives one code more
  than 64 characters (4,000 of them, drawn 4,000 times, took more than 3 GB in under a second) is not opened by
  pdfium: pdfminer reads it alone, and a page it gives up too is listed with the pages not read. What a glyph may
  stand for there is lowered, not closed, and a page of millions of glyphs in short strings is still not bounded:
  convert files nobody vouches for in `IsolatedConverter`.
- **Characters nobody sees are removed in plane 14 too.** The tag characters U+E0020–E007F mirror ASCII and are drawn
  by nothing: a sentence written in them inside a DOCX, a text file or an HTML page came through whole, read by a
  language model and by no reader of the document. They are removed with the other invisible characters, but for the
  two uses that are writing (a flag sequence, a variation selector after an ideograph). The format controls
  U+206A–206F, the unassigned U+2065 and the interlinear annotation marks U+FFF9–FFFB, which nothing draws either,
  go with them.
- **A result lists the first 200 warnings of a reader and counts the rest.** A 532 KB deck whose slide list held
  200,000 entries gave 200,001 warnings, 11.3 MB of them, which the LangChain and LlamaIndex loaders copy into the
  metadata of every piece.
- **PPTX: a slide the slide list names many times is read once**, with a warning. A 98 KB deck listing one slide 50
  times took 68 s.

### Fixed

- **PDF: text set on a grid is not read with a space after every letter.** A report made for a printer of fixed pitch
  and drawn in a proportional font read `A c c o u n t No` and `8 , 9 2 3 . 0 7`. On a grid a word ends where the
  line has a space character or leaves a cell empty.
- **PDF: a table with shaded cells and an open side keeps its last column.** A table whose right border is drawn on
  the header row alone, with shaded label cells, came out with its last column and its merged cells empty and their
  text as paragraphs under it.
- **PDF: a sheet with two pages side by side is read page by page.** A document printed two pages to an A4 or A3
  sheet was read as columns, or left in the order of its text boxes: a heading of the right page came out inside a
  sentence of the left one. The left page is now read to its end, then the right one.
- **PDF: accented letters of a Type 1 font that brings its own encoding.** A font embedded as CFF with no
  `/Encoding` was read with the standard one, not with the encoding of the font program: a French bank statement
  read `ProtØgØ` for `Protégé` and `ClientŁle` for `Clientèle`, 27 wrong letters a page. A glyph such a font names
  as no text (an old-style figure at the code of `Ł`) has no character now, and the warning of a character without
  a mapping says so.
- **PDF: the characters of an embedded TrueType font without a `ToUnicode` map.** The font's own character table was
  read wrongly past its first segment: of the 2,691 glyphs Arial names, 1,261 came out as another character, and
  `25°C ± 2, price £ 10` read `25±C¡²¡2,¡price¡¤¡10`.
- **Text, HTML, CSV and mail without a stated charset: accented letters of Western text.** A short text in a
  Latin code page was read in whichever one made it look like the cleanest English: an Italian bulletin as
  Windows-1258 (`martedì` lost its `ì` to a mark on the `d`), Spanish as a DOS code page (`reuni¾n`), Polish in ISO
  8859-2 as Windows-1252 (`obecno¶æ`). Where the accented letters of a text fit the alphabet of one language and
  the text reads no other way, that code page is taken; everything else is guessed as before, a text whose accents
  are letters of two alphabets (`ì ù é`, Italian and Czech) among it. Of 12,348 samples in 60 languages, each
  written in the code pages of its language, 8,709 are read right, from 8,210, and none that was right is wrong now.
- **Mail: a message that declares one boundary and writes another is read.** Its parts were not found, and the
  body came out as the delimiter line, the headers of the part and pages of base64. The parts are now split at the
  delimiter the body opens with, and only where no line that was shown is passed over: a body with a part the reader
  neither reads nor reports, a sentence among the headers of a part, text around a uuencoded block, or lines of words
  behind base64 stays text.
- **DOCX, PPTX, HWP, HWPX: a `#` or a `>` typed at the start of a line is text** (`\#`, `\>`), as in a PDF. The
  comment of a command in a Word document (`# Point to your OLS config`) came out as a heading and `> 21 days` as a
  quote; `> 750 mln` on a slide was a quote; a Hangul manual that shows what is typed at a prompt (`# arch -k`) had
  273 headings of its own lines. The mark is text behind something invisible too — the spaces a line of code is
  indented with after a line break, a zero-width space, a private-use character, a line separator (U+2028) — in
  these formats and in a PDF. ODT, RTF, HTML and EPUB write the two marks as typed, on purpose: half of the ODT and
  RTF files found with such a line were typed as Markdown.
- **DOCX, PPTX: the number of a numbered equation is set apart** (`x=x \qquad (1)`, was `x=x\#(1)`).
- **DOCX, PPTX: a hidden degree of a root and hidden limits of a sum are not written** (`\sqrt{x}`, was
  `\sqrt[2]{x}` where a writer left the 2 in the hidden degree).
- **DOCX: a numbered heading in a style based on another** takes its level from the nearest style that has one:
  `2.1 Evaluation` under `2 Another heading` came out as `3 Evaluation`.
- **DOCX: the own number of a legal-style level keeps its zeros** (`Section 1.01`, was `Section 1.1`).
- **DOCX, PPTX, HTML, PDF: symbols of Wingdings 3 and Webdings** are read by tables of their own; the down triangle
  before a fall came out as a box, and the check and cross of a Webdings yes / no table as nothing. A number those
  tables and the one of Wingdings 2 do not hold is left out; it was written as the Wingdings glyph of that number
  (a globe of Webdings as `✓`).
- **RTF: raised and lowered text is written as scripts** (`10^6`, `H_2O`), as in every other format; it was joined to
  what stood before it (`106`, `H2O`).
- **HWP, HWPX: one outline heading no longer hides the titles set large.** A document with any outline heading kept
  those only. A request for proposals of 89,000 characters with a single outline head, on a note, came out with that
  note as its only heading and its 48 chapter and section titles as text, and press releases whose attachment or one
  list item is outlined lost their headline. Titles by size and outline headings are both headings now.
- **HWPX: a tracked deletion set in more than one character shape, or holding a table or a picture, is left out.**
  Only a deletion inside one run of text was. A press release under review wrote two names and titles in front of the
  one that replaced them, and a proposal kept a programme and the tables of the careers of people taken out of it.
- **HWPX: a line break, a tab or a fixed space written beside the text of a run** (as writers other than Hangul leave
  them) is read; the two lines came out as one and the words around a tab were joined.
- **HWP, HWPX: level ten of a number text** (`^:`) is read, and a caret that names no level writes nothing.
- **HWP, HWPX: U+00AD typed as a dash** is written as the hyphen Hangul draws; the sub-items of a press release lost
  their marks. Between two letters it is removed as before.
- **HWP, HWPX: the warning of a body replaced by the preview says what happened**: no text was found in the body. It
  said the body could not be parsed, of documents whose body was read to its end and held none.
- **Hancom equations**: the italic word before capitals (`itA`) and the group after a bare script (`{}_3{rmC}_1`) are
  read; the first came out as `P(itA \cap B)`, the second fell back to its script.
- **Windows: a document at a path of 260 characters or more is read.** Without LongPathsEnabled — off by default —
  such a path was "File not found" on the command line, a `FileNotFoundError` from `convert_file` and "No file at
  that path." from the MCP server, for a file that was there: a document deep in a synchronised folder with long
  names. A root of the MCP server may be that long as well.
- **Windows: a file another program holds open is said to be.** The command line said the file might be a folder or
  lack a permission, and the MCP server only that it could not be read.
- **macOS: `IsolatedConverter` under gevent or eventlet no longer loses a conversion.** Those libraries make every
  socket non-blocking, the forkserver's too, and on macOS and the BSDs a socket it accepts is then non-blocking as
  well: a worker asked for at a busy moment made the forkserver die, so the file being converted failed and the next
  one was refused (two Dify requests at once on macOS: 2 runs in 100 under load). There, and only there, each worker
  is spawned: about 0.1 s for a file instead of a few ms. Linux, the Dify runtime, keeps its forkserver.

## [0.3.15] - 2026-11-23

The first release measured on scorecards. The structure of the PDF output, and the headings, lists and tables of DOCX,
ODT, RTF, HTML and EPUB, are scored against references on every change (`evals/`): 200 benchmark PDFs, the same 200
documents in seven formats, 120 Korean press releases published as HWPX and PDF, and one text in nineteen scripts. A
second kind of check needs no reference: the words a DOCX, PPTX, XLSX, HWPX or HWP file states itself are looked for
in the output. What those measures found is most of this release: tables a PDF states in its tags, right-to-left and
Indic scripts in PDF, headings and titles in Hangul documents, symbols Hangul keeps as font numbers, and sound
documents that were refused as corrupted (a title box with an empty cell, a pivot table grouped by hand).
DOCX and XLSX saved as Strict Open XML are read, Windows is a supported platform, and XLSX converts about twice as fast.
One sample output changed: `numbered-outline.hwpx` writes its paragraphs with outline heads as headings.

### Added

- **Recall on the scorecard** (`evals/recall.py`): the words a DOCX, PPTX, XLSX or HWPX states in its own XML are
  looked for in the Markdown, so a folder of documents shows what a reader lost without anyone writing a reference.
  It counts the words that are missing and the pairs of words written as one. 120 Korean HWPX files (76,695 words)
  and 200 DOCX twins (64,290 words) miss none; three baselines hold that. An HWP 5 file is measured the same way,
  against the text records of its paragraphs, and a fourth baseline holds the 183 sample documents of three public
  Hangul libraries (`evals/fetch_hangul_samples.py`): every word they miss is of a kind left out on purpose or the
  text of a master page, now named in `docs/limitations.md`.
- **PDF: a table a tagged PDF states is read from its tags.** Word and LibreOffice save a PDF with a structure tree
  that names the rows and the cells of each table. A table set without any rule — two columns of text, cells that wrap
  — is now read from that tree where the page agrees with it, and not guessed from the alignment of its text: on 200
  documents saved by LibreOffice the table score rises from 0.489 to 0.846. A ruled table is read from its rules as
  before, and a PDF without tags is read as before.
- **Script twins on the scorecard** (`evals/fetch_script_texts.py`): one text — the Universal Declaration of Human
  Rights — in nineteen languages, from Arabic and Hebrew to Hindi, Thai, Burmese, Georgian and Japanese, as DOCX, ODT,
  RTF, HTML, EPUB and PDF. The benchmark is English and the pairs are Korean; this is the measure of every other
  script. The PDF reader scores 0.991 on it (0.882 before `ActualText` was read) beside 1.000 for the other formats.
- **The scorecard names the documents whose text changed**, whether a score moved or not: a baseline keeps a digest of
  each converted text.
- **HTML and EPUB twins on the scorecard**: the same 200 references as an HTML page and as an EPUB score 0.990 and
  0.992, as DOCX does.
- **A Korean holdout on the scorecard** (`evals/korean_pairs_holdout.tsv`): sixty press releases from 2023 to 2026 that no
  rule was written on. The rules written on the first sixty carry to them (overall 0.713 → 0.781).
- **The scorecard counts words** (`evals/metrics.py::words`): how far the output and the reference are made of the same
  words. The reading-order score compares characters and did not see a word cut in two. Marks of emphasis are no
  part of a word.
- **Scorecard** (`evals/`): the structure of the PDF output — reading order, tables, headings — is scored on the 200
  documents of a public benchmark (overall 0.875) and on 60 Korean press releases published as both HWPX and PDF, the
  HWPX being the reference for the PDF, and compared with a baseline (`evals/README.md`). The benchmark's references
  are also made into DOCX, ODT, RTF and PDF twins, which score the reader of each format against one answer.
- **DOCX saved as Strict Open XML is read.** It was refused with the advice to save it again; its namespaces and
  relationship types are now read as their Transitional forms, and the lengths Word writes there with a unit (`36pt`)
  as the twips and half-points they stand for, so indented lists and raised or lowered text come out as they do in an
  ordinary DOCX. A Strict PowerPoint file is still refused with that advice.
- **XLSX saved as Strict Open XML Spreadsheet is read**, from the same kind of copy in the ordinary names: three such
  workbooks saved by Excel read as LibreOffice reads them, and to the same text as their ordinary twins.
- **Windows is a supported platform.** The suite runs there for every change, and the sample outputs are identical to
  the ones Linux and macOS write.
  - `IsolatedConverter` keeps the memory limit it is given (the `ProcessMemoryLimit` of a job object, as `RLIMIT_AS` is
    on Linux); it used to be accepted, validated and then ignored, so a server ran every conversion without it. A worker
    also leaves with a server that was killed outright, as it does on POSIX.
  - **MCP server** and **Open WebUI loader**: a file is converted in a worker process there too. Both fell back to a
    thread of the server, which gave up the memory limit, the time limit and the process isolation at once.
  - **Legacy `.doc` and `.ppt`**: LibreOffice is ended with the process that started it, so a conversion whose worker is
    killed on its time limit no longer leaves it running, and a guard process removes the folder holding the uploaded
    document, as on POSIX. LibreOffice is also found where the environment does not name Program Files — an MCP
    client starts its server without PROGRAMFILES, and every `.doc` and `.ppt` sent to the MCP server failed with
    'need LibreOffice' — from the registry, which also finds an install outside Program Files. Its temporary folder
    is removed under a long temporary path and after the time limit too: both used to leave LibreOffice's profile
    behind.
  - **HTML, mail and EPUB**: malformed and multi-part pages are read whole. lxml's Windows wheels bundle a libxml2
    without the HTML5 tokenizer, so text after the end of a page, a second concatenated document, the content of
    `<textarea>`/`<xmp>` and the further parts of a mail were lost; html5lib builds the tree there instead. A page — or
    one body of a mail, whose attachments do not count — over 256 K characters, nested deeper than 1,000 elements, or
    leaving more than 16 raw-text elements open is still read by the older parser — html5lib is quadratic on those —
    and the result says so.
- **Hancom equations**: `root` without `of` is a square root (`3 root5` → `3 \sqrt{5}`; `30 root5 cos theta` gave
  `\sqrt[5]{\cos} \theta`), command words glued together are split (`costheta`), and `le`, `ge`, `nabla`, `LAND`, `LOR`,
  `SUPERSET`, `nsubset`, `BIGOPLUS` and similar words, `OVERBRACE`, `UNDERBRACE` and `BOX` are read.
- **Headings in Hangul documents that do not use the 개요 styles.** A paragraph with an outline head (개요 번호) is a
  heading of its level, whatever its style — Hangul builds the outline and the table of contents from it, and it came out
  as a numbered list; a numbered clause that is a sentence (`1. 갑은 을에게 … 지급한다.`, `가. … 따른다`) stays a
  numbered paragraph. A
  short top-level paragraph set 1.15 / 1.3 / 1.5 times larger than the size most body paragraphs are written in is a
  level 3 / 2 / 1 heading (in a form whose body is in tables, measured against the tables' text); dates,
  table-of-contents lines, the addressee, signature and stamp lines of a form, quoted lines, polite sentences, typed
  bullet items (not the `□` section mark), captions of figures and tables, contact lines and sentences written large
  stay text. In 34 real HWP / HWPX files, where every title was set by size on 바탕글, no heading came out before; now
  their chapter titles do.
- **Letter-spaced labels of Hangul forms** of three to six syllables are written without the spaces between them
  (`담   당   자` → `담당자`), so a search for the label finds it. Syllables one space apart stay as written (`수 및 양`,
  the choices `상 중 하`), and so do two syllables spaced wide (`성   명`, the choices `남    여`), the choices of a scale
  spaced wide (`상   중   하`) and blank dates (`년   월   일`).
- **Bold and italic in HWP and HWPX** under `keep_emphasis`, by the same rules as DOCX (`3. **시험기간** : …`).
- **Headers of Hangul documents that hold words** (a form's number and title) are written once before the body even
  without `include_headers_footers`, as plain paragraphs without their pictures. In 9 of 34 real files that text was
  nowhere else and was dropped without a warning. Page numbers and footers still need the option.
- **Charts in HWP**: a chart, an OLE object that holds the chart as OOXML, gives its values as in HWPX; it was left as
  `[OLE object]` with a warning. In 92 public Hangul files saved both ways, the two now give the same text.
- **Form objects in HWP**: check boxes and radio buttons give `☒`/`☐` and their caption, combo and edit boxes their text,
  as in HWPX. A form of nothing but form objects gave only its preview text. A caption's `&&` is one `&` in both formats,
  as Hangul shows it (`R&D 자율성트랙`).
- **Comments in HWP** are written after the body as `> Comment(author, on "range"): text`, as in HWPX; they were not read.
- **Hancom symbols**: the seal mark `(인)`, boxed and circled item numbers, bullets (`□ ▸ ►`) and book brackets (`『 』`)
  that Hangul keeps in private-use characters are written out where their meaning is known; they were removed. A number
  in a frame (글자 겹치기) is its digits, and HWP no longer writes the frame glyph in front of it (`△12`), as HWPX does.
- **HWP numbering to level 10**, and the heavenly-stem number shapes (`갑을병`, `甲乙丙`); levels 8 to 10 took the
  numbers of level 7.

### Changed

- **Pictures are prepared faster.** An RGBA PNG that needs no change is passed on as it is instead of being compressed
  again (only the chunks a rewrite keeps are copied, so metadata is still stripped). A 7 MB HWP with 51 pictures
  converts in 118 ms instead of 549 ms.
- **Faster start.** An extractor is imported the first time its format is converted, instead of all of them with the
  package. `import opendockit` takes 0.07 s and 43 MB instead of 0.23 s and 101 MB, and a fresh process converting one
  small DOCX 0.09 s instead of 0.25 s — what a command-line run and every Windows worker pay per file. The workers of
  `IsolatedConverter` still start with every extractor loaded. A reader library that cannot be imported (a broken
  installation) no longer stops `import opendockit`: converting a file of its format raises `ImportError` with a fixed
  sentence. The extractor functions are no longer importable from `opendockit.extractors` itself
  (`from opendockit.extractors import extract_docx`); that package is internal, and `opendockit.extractors.docx` and
  the other modules still have them.
- **DOCX conversion is 12-19% faster** on large documents (20,000 paragraphs, 80,000 table cells); the output is the same
  to the byte.
- **XLSX is converted about twice as fast, with the same output.** A 20,000-row sheet of text, amounts and dates takes
  1.2 s instead of 1.9 s and a 100,000-row one 4.5 s instead of 9.1 s; the text, the warnings and the failures are
  what they were.
  - Sheet rows are read with libxml2, which hands over whole rows, instead of through openpyxl's pull parser, which
    handed every start and end of every element to Python. A cell or a part of an unusual shape is read as before.
  - A number format is worked out once per format rather than for every cell, and text, numbers and dates take a
    short way to their text; plain shared and inline strings no longer become openpyxl text objects.
  - Number formats round the same whatever decimal context the calling thread has set.
  - **Native sheet reader** (`opendockit-xlsx-core`, new package in `packages/`): where it is installed, the cells of a
    sheet are read in Rust (the two sheets above: 1.1 s and 3.7 s); any sheet it does not take on is read by the Python
    readers as before. Built and tested in CI; not yet published.
- **DOCX, ODT and RTF**: a paragraph in a heading style inside a one-column table — a layout box — is a heading; it
  came out as a line of text, while the same box in HTML kept its headings. A box without a heading and a cell of a
  table of two columns or more are written as before.
- **HWP and HWPX**: a title set in a one-column table — the box around the title of a Korean press release — is a
  heading, and a title on several lines is one heading; such a document had no heading at all, while its PDF had the
  title as one. A box without large text is written as before.
- **PDF tables without any rule whose cells wrap** — a borderless table saved as PDF from Word or LibreOffice — are
  read whole, the lines of a cell as one cell; they were cut at the first wrapped line and came out as fragments
  with a row for every line.
- **PDF tables drawn with horizontal rules only** — a rule above, under the header and below, as papers and textbooks
  set them — are tables; a cell left empty or a single column gave the borderless search nothing to align, and the
  rows came out as loose lines. A chart's grid lines, a list of contents and a paragraph between rules stay as they were.
- **PDF headings**: the numbered caption of a figure or table set larger than the body ('Table 13.2. Effect of …') is
  no longer a heading.
- **PDF headings**: a heading set in a bold face at about the body size ('5. The dynamics' in 11pt bold over a 10pt
  body), and a short one 1.15 times the body size that is no sentence, is a heading; only 1.2 times the body size and
  more were. Bold headings at the body size rank after every larger heading, and a document set in bold throughout
  gets none from its weight. A caption, a value without a letter ('56%', a page number; a year set large stays a
  heading), a sentence, a row with check boxes or dot leaders, and heading-like lines side by side with rows of cells
  under them (the header row of a table) are not headings.

### Security

- **Names in warnings are bounded.** A warning quotes the name of a hidden sheet or of a file attached to a PDF, and that
  name is written by the author of the document: with a line break and a few thousand characters in it, the warning
  carried a text of their choosing to whoever reads the warnings, a language model among them. Every such name is now
  put on one line, without control characters or direction overrides, and cut at 100 characters, as the names of mail
  attachments already were (XLSX, XLS, ODS, Excel 2003 XML, PDF, mail).
- **MCP server on Windows**: a path on a network share (`\\host\share\…`) is refused before anything is looked up,
  unless that share is given as a `--root` — with other roots and without any — and a device path (`\\.\…`) always.
  Looking a share up connects to its host and signs in with the user's Windows credentials, and the roots were
  checked only after the path had been looked up: an agent talked into such a path by a document it read sent the
  user's NTLM hash to the host the document named, even though the call was then refused. A share to be read is
  given as `--root \\host\share`; a mapped drive letter is an ordinary folder.
  The NT form of a path is held to the same rule: `\??\UNC\host\share\…`, which Windows sends to the kernel
  as it is written, was taken for a local path and, on Python 3.12, looked up.

### Fixed

- **PDF: a scanned page is kept at a small `pdf_render_scale`.** Rendered under `min_image_side` (a scale of 0.1 or
  less), the page was dropped as a decoration and the warning that names such pages went with it. A rendered page is
  never a decoration. `docs/options.md` now says what `repeated_image_threshold=1` does and that the Markdown options
  do not rewrite a file that already is Markdown.
- **A patch of an HTML file is text.** A git or unified diff that touches a page, and a `.rst` or `.tex` document that
  lists one in a code block, were read as HTML and lost every line with a tag in it. They are text: by the name
  (`.patch`, `.diff`, `.rst`, `.tex`) or, for a patch, by how it opens.
- **A text file that begins with `%PDF-` is text.** `notes.txt` beginning "%PDF-1.7 files begin with this header" was
  refused as a corrupted PDF. Named as text, not readable as a PDF and UTF-8 throughout, it is read as text.
- **Mail: a plain-text mail without `Content-Type` is read as a mail.** Mail sent by a script or an old program names no
  content type. It came out as it stood in the file: the subject as `=?utf-8?B?…?=` and every header written out, Bcc
  among them. It is recognised by `MIME-Version`, `Message-ID` or `Received` beside its sender and recipient; a note
  that only begins with `From:` and `Subject:` stays text.
- **XLSX: a shared-string index below zero is no string.** A cell written as `<v>-1</v>` showed the last string of the
  workbook, the value of another cell, without a warning. It is left blank and counted with the malformed values.
- **XLSX: a workbook with a pivot table grouped by hand is converted.** Excel writes such a group into the pivot
  cache, a part the conversion never uses; openpyxl could not read it and the whole workbook was refused as corrupted.
  Pivot caches are no longer read at all, broken or not.
- **HWP, HWPX: the middle dot and the bullets Hangul keeps as Wingdings numbers.** Hangul writes some symbols as
  private-use characters U+F020–F0FF and draws them with the Wingdings glyph of that number, whatever font the text
  names. They were removed with the other private-use characters, so the dot between two words joined them — `미국·영국·독일`
  came out as `미국영국독일` — and the round bullet of a line was lost, in 4 of 120 press releases. They are read with the
  table already used for Wingdings text in DOCX, PPTX and PDF, which gains the small square (glyph A0, `▪`) a request
  for proposals sets before its sub-items.
- **PDF: tables without rules in Hindi, Japanese, Chinese, Khmer, Thai and other scripts.** The number that opens a row
  is set in a Latin font and stands at another height than the cells beside it; the rows were put together across that
  step only for Hangul and Han, so the numbers were rows of their own and no table was found. A cell in a script
  without spaces is seen to end where its text does, its lines are joined without a space (`皮 膚の色` is `皮膚の色`),
  and a header such as `제 1 조` is words of one letter.
- **PDF: the first column of an Arabic or Hebrew table is the one on the right.** The columns of such a table came out
  last to first. A table on a page that runs from right to left is now written from its right column, and the tags of
  a tagged PDF are believed for a table whose rows run from the right.
- **Persian, Hindi, Bengali, Sinhala: the zero-width joiners of a word are kept.** The non-joiner inside a Persian word
  and the joiner that chooses the form of a conjunct are part of the spelling; they were removed in every format with
  the characters that cannot be seen. They stay where they stand between two letters of a script that writes them (and
  between the pictographs a joiner makes one of), and go everywhere else as before.
- **PDF: a title set in corner brackets is a heading.** `『世界人権宣言』` at the head of a Japanese document, or the name
  of a law in `「 」`, was taken for a quotation, which is no heading. Corner brackets mark a title; only a line in
  quotation marks is a saying.
- **PDF: Hindi, Thai and other scripts whose glyphs are not their characters.** A browser and LibreOffice write, around
  the glyphs of such a script, the characters they stand for (`ActualText`); that text is now read. Before, the vowel
  sign Hindi draws before its consonant was lost, the vowels and tone marks of Thai stood apart from their letters or
  ended their line, and a Thai document saved by LibreOffice came out with letters missing and without a heading. Of the
  three-letter runs of a Hindi and a Thai Wikipedia article printed by a browser, 98.5% and 97.9% are now found in the
  output (75% and 66% before). A page number whose digit had no name in its font ('3�4') is read too.
- **PDF: Arabic, Hebrew, Persian and Urdu are read in their order of reading.** A PDF holds glyphs at places, and a
  line written from right to left came out backwards letter by letter ('םלוע םולש' for 'שלום עולם'), whether Word,
  LibreOffice or a browser had made the file. Each such line is now brought back to its text: letters from the right,
  numbers and Latin words inside it from the left, brackets, ligatures and vowel marks in place, the letters a browser
  names by their shape as the letters they are, and the runs Word draws a line in joined into the line. On a Hebrew
  and a Persian Wikipedia article printed by a browser all and 99.6% of the article's words are found in the output
  (5% and 7% before). Lines without such letters convert as before; what is left is in `docs/limitations.md`.
- **PDF: headings and lines in scripts other than Latin, Hangul and Han.** Whether a line holds a letter was asked
  with those three ranges, so a line of Cyrillic, Greek, kana, Armenian, Georgian, Hebrew or Arabic held none: it was
  never a heading, by size or by weight, and the pieces it was drawn in were not joined into one line. A Russian or a
  Greek document came out without a single heading, and the start of a Japanese sentence could stand under its end.
  A letter is now a letter of any script. Documents in Latin, Hangul and Han convert as before.
- **PDF made by Hangul (HWP): a Korean word a line break cut in two is one word again.** Hangul breaks a line after any
  syllable, and every paragraph came out with a line break — a space, to Markdown — inside several of its words
  ('산림 청과' for '산림청과'). Its PDF draws the space a line was broken at, so a line that ends without one was broken
  inside a word, and the two lines are now written as one. In 60 press releases 287 words are put right; 22 pairs of
  words are joined wrongly, where the PDF holds no space to go by (`docs/decisions/pdf-flow.md`). A PDF from another
  generator, and any line break at a space, is left as it was.
- **PDF: a line that is one quotation is no heading**: thirteen quoted slogans of one press release, set bold under
  the names of their companies, were headings.
- **PDF: the marks of a list set in Wingdings are symbols, not letters**: Hangul's PDF came out with 'm (일 시)' for a
  circle before an item and '발굴ž구체화' for a middle dot.
- **PDF: a page that draws some of its characters as shapes is named in a warning.** Some programs write digits and
  Latin letters as outlines, not as text: '제3조' came out as '제 조' with nothing to say that a number was missing.
  The characters cannot be read back, but the page is now reported.
- **XLS: a workbook is no longer refused as corrupted** for a defined name xlrd cannot evaluate (a print area written
  as a relative reference) or a cell comment it cannot read. The cells are read; an unread comment is counted in a
  warning.
- **PDF: a bold title whose number is drawn apart from it is a heading** ('3.' a tab before the title): the joined line
  lost the weight of the title and came out as body text.
- **PDF: the bar an attachment of a Korean official document opens with is a heading** (`## 붙임 1 행사 개요`), as in HWP
  and HWPX. It was a line of text, a table of one row, or a label and a title apart: of 52 bars in 59 press releases 15
  were headings. The list of attachments in the body ('붙임 1. … 1부.') stays body text.
- **HWP and HWPX: the headline of a press release is a heading** though it ends as a sentence does ('… 공략한다',
  '… 올렸다'): in a title box, a line in the plain style without a full stop is the title.
- **HWP and HWPX: a table of one row is a line of text, and the bar of an attachment a heading.** A table of one row is a
  header over no rows; in 59 Korean press releases 126 of 219 tables were of this kind and none held data. The cells are
  now written as one line ('보도시점 배포 즉시 보도 가능 배포 2026. 11. 20.(금)'), a heading when set large, and under the
  label of an attachment a heading of level 2 (`## 붙임 1 행사 개요`), so the parts of such a document have their
  titles. A row with a cell of several paragraphs stays a table. The label decides the bar, not each cell: one with a
  cell of a single figure between the label and the title is a heading too.
- **HWP and HWPX**: the soft hyphen (HWP code 24, HWPX `hp:hypen`) is left out, as Hangul draws it only where a line
  breaks inside the word; HWP wrote `Word-processor` for `Wordprocessor`.
- **HWP and HWPX**: an empty body is not replaced by a preview that holds no letter or digit; empty tables gave
  `<.<><><>` as the text.
- **Threads converting at once**: a valid DOCX or XLSX could come out as corrupted, a DOCX or HWPX with other text, or
  the process could stop on a bad access, when threads converted at the same moment — most often in a pool whose threads
  had converted a PowerPoint file. lxml had left them sharing one string dictionary, through a parser kept for every
  thread. Each converting thread now has a dictionary of its own, and the library's own parsers are one for each thread.
- **DOCX lists** whose definition points at a numbering style that no definition claims are numbered: they now use the
  list the style names, as ECMA-376 defines. They came out as plain paragraphs.
- **DOCX**: a document whose own style is named 'Heading' (Apple Pages' first heading level) gets its headings; a legacy
  VML picture keeps the alt text written on its shape.
- **DOCX**: a table row deleted with Track Changes on is left out, as every other tracked deletion is. It came out as a
  row of the final table, so a struck-out price or clause read as if it still stood. A vertical merge that starts in
  the deleted row keeps its text in the rows left.
- Bold or italic that ends on a punctuation mark right before a letter (`**67%**으로`, `**「법」**제15조`) is no longer
  written: Markdown readers showed its asterisks as text. This affects every format that keeps emphasis.
- **Servers**: closing an `IsolatedConverter` while a file was still on its way to its worker could never return, if
  that worker died first. The queue the file travels on is no longer waited for.
- **MCP server**: the path of a call is resolved in a thread, as its content already was. A path the file system is slow
  to answer for — a disconnected network drive, a sleeping disk, a UNC name on Windows — stopped the whole server, and
  with it the agent's session, until it answered.
- **XLSX**: a sheet stored in another case than the workbook names it (`Sheet2.xml` behind `sheet2.xml`) is read; it
  was left out without a word. So is a workbook part in another case, which rejected the file, and a styles part in
  another case, which turned every date into its serial number. A sheet whose part is missing from the file is named in
  a warning instead of vanishing.
- **DOCX / PPTX / XLSX**: a main part stored in another case (`word/Document.xml`) is read; the file was rejected as an
  unsupported archive.
- **XLSX / XLS / Excel 2003 XML**: a negative number under a negative section of text alone (Yes/No, True/False,
  On/Off, `"예";"예";"아니요"`) shows that text, as Excel does, not `-Yes`.
- **HTML**: the line of a table flattened into a cell stays apart from the text beside it (`Total: in1 in2`, not
  `Total:in1 in2`). The lower levels of a list inside a table cell are marked `└ `, as in DOCX and HWP; every level came
  out as one.
- **Mail**: an invitation sent as a text/calendar part alone keeps its description (the agenda), and an event timed with
  `DURATION` gets its end. A mail without MIME-Version whose only part is an invitation, a forwarded mail or an
  attachment is read as mail, not as raw text. A mail with an empty HTML part read under a text name is read as mail.
- **Server use**: `IsolatedConverter.convert` reports running out of memory while copying the content as too large,
  as `convert` does, instead of letting a raw `MemoryError` out.
- **Open WebUI**: a UUID inside the uploaded file's own name is kept; only Open WebUI's leading file id is taken off.
- **PDF reading order**: on the last page of a two-column article whose right column holds only a few closing lines at
  its top, the rest of a ragged-right left column below them is no longer moved after the right column.
- **PDF text**: a justified line whose word gaps are 1.1 em or wider (a narrow column with long words) is read as one
  line; its words came out one by one, shuffled and scattered through the paragraph.
- **PDF reading order**: the rest of a long left column is kept before a short right column when a subheading breaks it;
  the left column from its second paragraph on was moved after the right column. The first line of a two-line paragraph
  over a table in the right column is no longer taken for a caption of a table in the left column and read ahead of it.
  A two-column page that pdfminer read right column first is read left column first even when one of its lines is
  drawn in pieces (a reference split at a wide justified space).
- **PDF forms**: the values of a filled form are kept on a page read with simple extraction (past the time budget, a
  crowded or very heavy page, a page pdfminer cannot read); they were dropped without a word. The annotations walked for
  them are bounded over the document, with a warning past it, and the widgets of a large field are found once a document
  instead of once a widget: a field of 20,000 checkboxes took 78 seconds, on any page.
- **MCP server**: one server object serves a second session after the first has ended (every SSE client and every
  in-memory client is a session of its own); the second refused every file as 'This IsolatedConverter is closed.', and
  one SSE client leaving stopped the conversions of another.
- **CLI**: a message or warning on a standard error whose reader has gone (`2>&1 | head`) ends quietly, with the exit
  code the run would have had (1 when its output was going to that pipe too), not with a BrokenPipeError traceback or
  exit code 120.
- **Pictures**: alt text that is a sentence or a longer phrase ending in a file name (`… exported from Visio as
  orgchart.png`) is kept as the author's; only what is shaped like a file name is dropped — `image1.png`, `Screenshot
  2024-01-01 at 10.00.00.png`, a title of up to four words, or up to eight with a number, that ends in one.
- **Descriptions**: no describer call is sent once the answers already in are over `max_chars`; a whole further batch of
  paid calls (one per slot) went out after the limit was known.
- **Mail**: a sent mail whose top level is `multipart/related` without an HTML part (a plain-text body, attachments, a
  forwarded mail) is read as mail, as the same mail under `multipart/mixed` is; it was rejected as a web page without
  HTML. An opaque-signed S/MIME mail whose `smime-type` is on a folded header line is no longer taken for an encrypted
  one.
- **HTML**: whether an inline style hides an element, or folds the answer of a question list, is decided by the
  declaration a browser applies — comments left out, the last one whose value it knows: `/* display:none */` and
  `display:none; display:block` hid visible text, and `display:none; display:bogus` showed hidden text.
- **XLS**: a number under a format XLSX reads as a date or time is read as one too — a time under a format with
  fractional seconds (`ss.00`, `m:ss.000`) was its serial number; superscripts and subscripts after an emoji land on the
  right characters.
- **XLSX / XLS**: an error value is shown without its number format, as Excel does (`#N/A`, was `#N/A 님` under `@" 님"`).
  An elapsed-time format keeps its backslash-escaped literals (`[mm]\m\i\n` → `90min`, was `90:00`).
- **RTF**: a paragraph whose mark was deleted with Track Changes is joined to the next one, as in DOCX; the sentence was
  cut in two and a list item took a number of its own.
- **ODT**: a picture or text box inside a sentence goes after its paragraph, as in DOCX, instead of cutting the sentence
  into two paragraphs around it; in a caption (`Figure 1: …` after its picture) the picture stays in front.
- **Plugins and the MCP package**: the Claude Code and Hermes skills and READMEs no longer say HTML, email and EPUB are
  unsupported on Windows, or that the server converts inside its own process there.
- **PDF text**: a character the font's ToUnicode map gives as U+FFFD is read from pdfium when both readers read its
  whole row alike — every character in the same place, every decoded one the same — and otherwise stays U+FFFD; page
  and figure numbers in old-style figures came out as '�07' and 'Figure 11.1�'. A body
  line starting with `#` or `>` is escaped, so a form row is not a Markdown heading or quote.
- **PDF tables**: shading drawn inside a cell in the cell's own colour (Word shades a paragraph per line) no longer
  splits a header cell into rows and repeats the others. The bars of a vector bar chart, a figure label set in a box
  beside its title ('Diagram 4') and a displayed formula are no longer tables. The first level of a two-level header
  drawn without a top border stays in its table.

## [0.3.14] - 2026-11-19

Fixes from five audit rounds, most of them small files that cost a lot of time or memory, and content that was lost.
One sample output changed: `score-table.hwpx` no longer writes the guide text of an unfilled click-here field (`날짜`).

### Added

- **CLI**: `opendockit --version`, as the other two commands have, for bug reports.

### Changed

- **CLI**: output to a closed pipe or a closed standard output, `--help` and `--version` included, ends quietly with
  exit code 1; a short output to a closed pipe ended with `Exception ignored … BrokenPipeError` and exit code 120. With
  standard error closed, messages are no longer written into the output.

### Fixed

- **PDF shaded tables**: in a striped table, the cells beside a cell merged over two rows with its text centred on them
  no longer run into one cell (`South Lee`).
- **PDF forms**: a field is named by its own `/TU` or `/T`. The tooltip of a field grouping others named every field
  under it, so their values could not be told apart.
- **HTML**: an element with the role `main` or `article` is the main content, as `<main>` is: the footnotes, topics
  and sidebars of Sphinx and Read the Docs pages (asides since docutils 0.18) are no longer removed as side menus. A
  plain `<button>` question whose folded answer is kept is kept too, instead of leaving the answer without it.
- **Mail**: a sent mail with `multipart/related` at the top (Outlook and Apple Mail, with pictures in the body) is read
  as mail, so its meeting invitation, forwarded mails and the plain body of a picture-only HTML are no longer lost.
- **DOCX / PPTX**: a cell marked as continuing a merge that has no cell to continue (a `w:vMerge` in the first row,
  a PPTX `vMerge`/`hMerge` cell no cell spans) keeps its text.
- **XLSX**: a cell without an `r` address that holds a malformed value, and a comment with an empty `ref`, no longer
  reject the whole workbook. A value under a malformed format index is checked like any other (`1E400` was `inf`).
  Weekday-only formats (`aaa`) show the day, as `dddd` and XLS do, not the date and time.
- **PDF text**: a word in fake bold on part of a line (drawn twice 0.3pt apart, common in PDFs exported from Hangul) is
  read once; it came out again as a paragraph of its own, or split its line in two. Lifting a line pushed down in a
  single column no longer compares every pair of lines on the page: a 480-line page took 7 seconds, outside
  `pdf_time_budget` (an 11 KB file took 22 seconds); it takes 0.2.
- **PDF tables**: a borderless table that pdfminer merged differently from row to row is one table again, not three,
  with every cell in its column (one part had a column too few and its values stood one column to the left). The next
  page of such a table gets the header of its top part, not a data row of its lower part, which came out twice.
- **Character limit**: the quote marks of a quoted line holding only a picture that is erased (too small, a repeated
  logo) no longer count, so a document within `max_chars` is no longer reported `exceeded` and its pictures are decoded.
- **Pictures**: alt text Office or Hangul wrote itself (`그림 3`) is recognised in decomposed (NFD) Hangul too. A picture
  inside an HTML `<pre>` no longer adds a blank line to the code block.
- **Markdown**: the data: URI pictures inside a code block are left alone in every code block cleaning sees — a fence
  indented in a list item, or closed by a longer fence — and inline code over two lines of a CRLF file is code.
- **RTF**: a file behind a UTF-8 byte order mark (PowerShell 5, .NET) is read as RTF, not as its source text. A
  Shift_JIS, GBK or Big5 character whose second byte is written as `\\`, `\{` or `\}` is one character, not `�\`.
- **DOCX / PPTX**: a styles or document-properties relationship pointing back at the body, and a slide layout, master
  or notes relationship pointing at another kind of part, no longer reject the document or drop the slide. A merge
  continuation under the second column of a wider cell repeats its text instead of coming out empty.
- **XLSX / XLS / Excel 2003 XML**: a workbook with very many small merges (490,000: 20 seconds, 558 MB) is streamed. A
  What-If data table read as formulas is `=TABLE(…)`, not an object address that changed on every run. Zero padding
  is kept with a thousands separator (`00,000` → `01,234`). `[hhh]:mm` no longer loses a day for serial 60. Serial 0
  under a date or weekday format is `0` everywhere, and Excel 2003 XML reads weekday-only formats as dates.
- **HTML**: every formula of a saved Wikipedia article is kept, once, without its `{\displaystyle …}` wrapper. A `$`
  or brace in MathML (also in ODF) is escaped. Selects left open no longer take quadratic time (8,000: 20 seconds).
- **Mail**: a forwarded mail of type `message/global` is read. A base64 body cut off at one letter past a whole group
  of four is decoded up to the cut, not shown as base64. A `cid:` address in upper case or percent-encoded finds its
  picture.
- **EPUB**: only one branch of an `<epub:switch>` is read, not the formula and its text fallback.
- **HTML**: what follows a table that sits inside a table left open (a missing `</table>`) stays after it, as in a
  browser; the headings and paragraphs after the second table came out ahead of both. The words of a MathML `<mtext>`
  are `\text{…}` with their spaces (also in ODF): `1 if x>0` read `1ifx>0`.
- **Mail**: a body picture sent as `application/octet-stream` with a Content-ID is extracted; it was neither extracted
  nor reported.
- **PDF tables**: on a two-column page, a column of a borderless table lying in the gap between the page columns is
  written once; it was read into a table on each side.
- **PDF text**: a paragraph drawn through a Form XObject beside a paragraph on the page goes after that paragraph, as
  when both are drawn on the page; it was wedged in after its first line.
- **PPTX**: a numbered paragraph whose start number differs from the run's starts over at it (three items, then two set
  to start at 7, read `4. 5.`).
- **XLS**: a text box with an emoji ends where its text ends; its formatting was read as text after it (`on time(@`).
- **XLSX / XLS / Excel 2003 XML**: a stored `-0` shows as `0.00` or `$0.00` under its format, not `-0.00`. A text cell shows the
  literals of its format's text section (`@" 님"` → `홍길동 님`).
- **Limits**: `max_uncompressed_bytes` of `sys.maxsize` or more no longer rejects every compressed HWP and ODT as
  corrupted, nor drops the compressed pictures of an XLS.
- **Open WebUI loader**: an app from `create_app` mounted in another Starlette or FastAPI app converts in worker
  processes too; Starlette runs no lifespan of a mounted app, and every file was converted in the server process
  without the 2-minute and 2 GB limits.
- **PDF text**: small text with tight character spacing or condensed width keeps both letters of `ll` and its spaces;
  the second letter was taken for a fake-bold copy (`Al staffwil folow`). A line rebuilt around a word in fake bold keeps
  the spaces the PDF draws (`Theplanisimportant`). A drop cap drawn after its lines (as LibreOffice writes it) joins its
  word (`O` / `nce upon a time`), and one word in synthetic italic no longer keeps a letter-spaced line spaced out.
- **PDF tables**: a borderless cell joined from the pieces of one line (cells centred over a wrapped cell, as Hangul
  exports them) is no longer repeated as a paragraph under the table. The header is carried to the next page when that
  page's first row has an empty cell. An open-sided table whose last row merges across every column rule keeps that
  row, and a table shaded with one rectangle for the header row and one for the first column is no longer read as two
  cells.
- **Tables (HWP, HWPX and every format)**: a few cells far apart (one spanning 10,000 rows, another 1,000 columns) no
  longer build a dense grid of empty cells: a 1.9 KB HWPX took 6.5 seconds per table. A table is drawn from the rows and
  columns that hold text, and the empty cells of one conversion share one budget.
- **CSV**: a run of empty lines is skipped in one step and the lines are no longer all held in memory: a header and then
  50 MB of line breaks took 32 seconds and 4 GB.
- **XLSX / XLS / Excel 2003 XML**: `#.##` shows 0.5 as `.5` and `#,###.00` as `.50`, as Excel does. A bare `%` stays where
  the format puts it (`0.0 %` → `12.5 %`, `%0` → `%50`), and each one multiplies by 100 (`0%%` → `1250%%`). A huge negative under `h:mm`, and a serial past 9999-12-31
  under a date format with a quoted `[h]`, no longer reject the workbook.
- **DOCX**: a footnote with a custom mark (Insert Footnote > Custom mark) no longer writes the mark twice
  (`Text[^1]*`). First-page and even-page headers that Word does not show (the option unticked, the part kept) are left
  out. Lower-level numbers in full-width digits (`１.`) get their bullet; they ran into the item above.
- **PPTX**: unwrapping `mc:AlternateContent` takes linear time (40,000 wrapped shapes: 19.6 seconds), and a wrapped text
  box on a notes page is part of the notes.
- **RTF / ODT**: an empty numbered paragraph takes its number, as in Word, LibreOffice and DOCX (`1.` then `3.` after an
  empty item). An RTF list override starts at the number it sets (`\listoverridestartat`).
- **HTML**: a link or emphasis around the nested list of a list item is no longer written across the list. Every
  caption of a table is kept. Many `<xmp>` or `<textarea>` elements no longer take quadratic time (400,000: 10.8
  seconds).
- **Mail**: the HTML of a mail is searched for visible text only when a plain-text branch waits on it; a 37 MB HTML mail
  was parsed whole, 9.9 seconds and 1 GB.
- **EPUB**: many `<epub:switch>` elements no longer take quadratic time.
- **Pictures**: a 1-bit or palette picture (a fax TIFF, a bilevel scan, a GIF) is blended when it is shrunk; Pillow
  shrank it by nearest neighbour, and 2 px rules and thin strokes vanished. Scanned pages that are copies of one
  picture are each counted in the warning (100 such pages were '10 page(s)').
- **Markdown files**: a data: URI picture whose alt text holds brackets (`![Figure [1]](…)`) or a line break, or an
  `<img>` whose quoted alt holds `>`, is extracted; its base64 stayed in the text.
- **MCP server**: a long document without pages, slides or sheets is no longer sent to `document_outline` and
  `sections`, which gave the same first characters again; the note says to raise `max_chars`, and the outline no longer
  says it is returned whole.
- **LlamaIndex reader**: `warnings` and `exceeded` stay out of the text LlamaIndex embeds and sends to the LLM with every
  node, and `source` out of the embedded text; a file with many warnings was refused by `SentenceSplitter`.
- **DOCX**: an emoji or symbol Word 2016 writes as `w16se:symEx` is read; it vanished. A start override of one list
  (Set numbering value) no longer becomes the start of that level in every list sharing its definition. Two
  paragraphs joined with Track Changes on are one paragraph, not a sentence cut in two. A zero-padded custom number
  format (`001, 002, 003, ...`) keeps its width. A paragraph of invisible characters is empty, in PPTX too.
- **DOCX / PPTX packages**: a part named in another case than the relationship that points at it is read, as Office
  does; a DOCX lost it to the repair and a PPTX lost a picture or a slide. One relationship without its Id, Type or
  Target no longer rejects the whole document, and one without a Type to a styles, numbering or other known part
  takes that part's type.
- **HWP / HWPX**: the one-character controls of a paragraph are decoded with the text around them, without the
  control characters they held; the guide text of an unfilled click-here field is left out; an empty numbered
  paragraph takes its number; notes count toward `max_chars` while the body is read, and uncompressed streams toward
  `max_uncompressed_bytes`. Shape positions past the end of the text are dropped before the shapes are ordered, an atop inside an
  atop keeps its braces, and HWPX members are looked up in constant time.
- **RTF**: the older `\pn` numbering starts at its `\pnstart`; a list in a header or footer no longer takes the body's
  first number; the number of a numbered heading is counted; the ANSI font of the macOS text system reads as CP1252;
  the Unicode line separator is a line break.
- **ODP**: the paragraphs of a text box are numbered as Impress draws them: lists that follow each other count on
  (`1. a) b) 2. 3.`, not `1. a) b) 1. 2.`), also across a plain paragraph, and a list of another number format or
  start restarts.
- **XLSX / XML Spreadsheet**: a negative section that differs from the positive one only by a space keeps its minus;
  an escaped quote before a quoted literal is a literal in date checks; the cell comments of an Excel 2003 XML
  workbook come after the sheet.
- **HTML**: closed dialogs and popovers, the permalink marks of documentation headings and the fallback text of
  `<video>` / `<audio>` are left out; `white-space: pre-wrap` keeps its line breaks; a line-numbered code block is the
  code alone; the TeX of a MathJax script is the formula; `<q>` gets its quote marks; a table drawn inside a list item
  keeps its lines; the buttons of a heading are unwrapped in linear time, and a list item with very many code blocks
  is split in linear time (40,000 `<pre>` blocks: 21 seconds).
- **MathML**: a script base that is itself a script or a group is braced (`{x^2}^3`), also in ODF, and the pairs of
  an `<mmultiscripts>` are written without double scripts (`R_{i}^{j}{}_{k}`, `{}_{6}^{14}C`).
- **Mail**: the parts of a forwarded mail are read like those of the outer mail; delivery and read reports, and the
  returned headers of a bounce, are read; named inline text files (a patch, a CSV) are listed in the attachment warning;
  a named meeting invitation beside the text is kept, and written once when it is sent in two parts; a header with unclosed encoded words is decoded in linear time,
  and a picture shared by several references is decoded once.
- **Outlook `.msg`**: rejected with a message that says how to save the mail instead of as an unknown format.
- **EPUB**: a member whose name is in another Unicode normalization than its reference is found.
- **PDF**: a footer of a label and `Page 3 of 4` side by side, and roman page numbers (`i`, `ii`, `iii`) that count
  with the pages, are removed from every page. Prose in three or more columns that pdfminer reads column by column is
  prose, not tables, and a data row with a wrapped cell is no longer joined into the header.
- **Detection**: a DOCTYPE with an internal subset is one DOCTYPE. A note that lists a whole PDF, named as text, is
  read as that text instead of the PDF it lists.
- **Markdown**: the Unicode line and paragraph separators are line breaks outside code blocks (kept in code and data
  files such as JSON); title rows of a long table are lifted in linear time.
- **Pictures**: a Lab picture is prepared as opaque, and the split pages of a TIFF count toward
  `max_uncompressed_bytes`.
- **MCP server**: an answer lists at most 20 warnings, and the outline lists pages, slides or sheets as far as the
  server's `--max-chars` and counts the rest; with `--root`, a folder that may be passed through but not listed no
  longer refuses the files under it.
- **LangChain / LlamaIndex / Open WebUI**: a file of pictures that were not described gives no Document of `[Image]`
  placeholders, as a scanned PDF gives none of page markers; nor does a sheet of pictures with their bare cells, or a
  bare `[Chart]`, `[Video]` or `[OLE object]`.
- **PDF limits**: a Form XObject that draws itself more than once no longer makes pdfium expand it (an 800-byte file
  grew past 10 GB); the page is left out with the drawing-elements warning. A content stream listed many times in
  `/Contents` is charged to `max_uncompressed_bytes` every time, a page whose content would take minutes to interpret
  (a form of a million `q Q` drawn 16 times: 88 seconds) and a page of very many characters (800,000: 25 seconds and
  2 GB) are read with pdfium's plain text extraction, with the same warning. A page is opened in pdfium at the number
  pdfium gives it, so an odd page tree (a missing or non-page entry in `/Kids`) cannot hand it a page that was
  refused. The data of an inline image is read in linear time (5 MB: 8.5 seconds). A page that adds more than 150,000
  pieces to paths (a detailed map) is read with pdfium too: pdfminer kept about 1.4 KB a segment (600,000: 942 MB).
- **PDF tables**: a table shaded with grey set as DeviceGray (`0.85 g`) is read as shaded, as one in RGB is; each row
  came out as a table of its own.
- **Mail**: a Content-Type with many parameters no longer takes quadratic time (an 8 KB mail: 20 seconds), nor does a
  header of many encoded words on one line (1 MB: 13 seconds). An attachment name written in raw 8-bit bytes or in an
  RFC 2231 Korean charset (`ks_c_5601-1987''…`) is read in the warning, not as `���`, and such a name on a part without
  a usable boundary or on a report part no longer rejects the whole mail; nor, on Python 3.12 and 3.13, does a name the
  standard library cannot read (`filename*=` beside `filename*1=`).
- **Character limit (spreadsheets and CSV)**: a sheet is drawn only up to `max_chars`, so a merged cell repeated down
  20,000 rows (108 KB: 31 seconds and 3.5 GB), a CSV of short rows under a wide header (1 MB: 19 seconds and 1.4 GB) and
  sparse rows no longer build the whole table first; a cell holding only `>` counts.
- **XLSX / XLS / Excel 2003 XML**: a number format of unclosed brackets no longer costs milliseconds per cell (10,000
  cells: 93 seconds); one long shared formula is moved to a cell only when its row is read (8,000 cells: up to 74
  seconds); the column-limit warning is looked up once per sheet.
- **HWP / XLS / DOC**: an OLE stream is read no further than the file, so a chain that loops with a huge declared size
  no longer builds gigabytes (a 26 KB HWP: 5.4 GB); a compressed HWP stream counts its stored bytes too, a picture
  stream named by many items is read once, and a file of very many streams opens in linear time (16,000 sections:
  27 seconds).
- **HWP / HWPX**: control characters are kept out of an equation script (`\x05a+b\x06` read as struck text), and
  long `atop` chains with limits or `over` no longer take quadratic time (20 equations: 9 seconds).
- **RTF**: shapes nested hundreds deep inside a table cell no longer redraw the cell at every level (35 seconds for
  946 KB).
- **HTML**: sub- and superscripts, formulas and form values inside a ruby annotation are read (`水(H_2O)`). Rows that
  open inside an element left in an open row (a `<form>` between rows) are read; they vanished with no warning. A
  `<q>` inside a superscript, subscript or ruby gets its quote marks too.

## [0.3.13] - 2026-11-17

Titles for the two MCP tools, and the Claude Code plugin. The sample outputs in `examples/` are unchanged.

### Added

- **Claude Code plugin** (`claude-plugin/`, listed by `.claude-plugin/marketplace.json`): the MCP server and a skill
  for reading documents the Read tool cannot open, installed with
  `/plugin install opendockit --marketplace hyeonsang010716/OpenDocKit`. It starts the release the Hermes plugin pins.
  It is not part of the Python package.

### Changed

- **MCP server**: both tools have a title ("Convert document to Markdown", "Outline a document"), on the tool and in
  its annotations, which clients show where tools are listed.

## [0.3.12] - 2026-11-17

The Open WebUI document loader, and PDF footnotes under a rule typed as a line of dashes. The sample outputs in
`examples/` are unchanged.

### Added

- **Open WebUI document loader** (`opendockit-open-webui`, extra `open-webui`): a small HTTP server for Open WebUI's
  External content extraction engine. Open WebUI sends it every uploaded file and indexes one document per page, slide
  or sheet; a PDF page carries `page`, so a citation names and opens the right page. Open WebUI reads no HWP or HWPX by
  itself. Each file is converted offline in a worker process with memory and time limits; the server needs an API key
  of at least 16 characters, listens on `127.0.0.1` by default, refuses files past its queue at once, refuses rather
  than cuts a document past its limits (50 MB, 10,000,000 characters; both can be set), and answers every failure with
  a fixed sentence.

### Changed

- **PDF footnotes**: a line of em dashes above the notes (`——————`) is a footnote rule like a drawn one. The slip
  opinions of the US Supreme Court type their rule this way, so none of their notes was linked; in four opinions 345
  marks are now `[^n]` with their notes. Every other condition for linking a page is the same.

### Fixed

- **DOCX**: the text cut at `max_chars` is again the front of the full conversion for tables that hold imported content
  (`w:altChunk`) or SmartArt. Since 0.3.8 they were left out of a cell once the text before them passed the limit, and
  a left-out part that held a table, or one inside a table nested in the cell, made the table Markdown instead of HTML;
  inside a table they now stop only at the ceiling 100,000 characters past the limit, as in nested tables. Since 0.3.10
  the table of an imported part was cut at the document's limit, which emptied the cell's nested table the same way.

## [0.3.11] - 2026-11-16

The Dify plugin, and text without decoding pictures. The sample outputs in `examples/` are unchanged.

### Added

- **`decode_images=False`**: text without decoding pictures. No picture is decoded or returned, and each one keeps the
  placeholder a conversion without description gives it, so the alt text an author gave a picture stays in the text
  (`[Image: Quarterly revenue chart]`), which `extract_images=False` drops. PDF pictures and pages and image files
  are read as with `extract_images=False`.
- **Dify plugin** (`dify-plugin/`): one tool, Convert to Markdown, that turns a file uploaded to a Dify Workflow or
  Chatflow into its Markdown, one document per page, slide or sheet, and the warnings. Dify reads no HWP or HWPX by
  itself. Each file is converted in a worker process with OpenDocKit's memory and time limits (in the plugin process,
  without them, where the runtime cannot run worker processes at all). No picture is decoded, and each keeps its alt
  text (`decode_images=False`). It is not part of the Python package.

## [0.3.10] - 2026-11-16

A seventh review of the whole source. The sample outputs in `examples/` are unchanged.

### Security

- **Tables (DOCX, PPTX, HWP, HWPX, ODT, RTF, HTML)**: the copies of a vertically merged value on the rows it covers are
  no longer drawn past the character limit. The cell text was counted once, so a 38 KB DOCX with one 100,000-character
  cell merged over 5,000 rows was drawn to 500 million characters (65 seconds, 8.7 GB) before the limit saw it (now
  0.3 seconds). The text cut at the limit and `exceeded` are the same as before. Tables in footnotes and headers stop
  the same way.
- **Tables**: the cells that spans may fill are bounded for the whole conversion (1,000,000), not only per table: a
  5.6 KB HWPX of fifty empty tables with 100×100 spans took 13 seconds and wrote nothing (now 0.6 seconds).
- **Pictures**: the prepared (re-encoded) pictures of one document take at most `max_uncompressed_bytes` together. A
  4.6 KB PNG of 1-bit noise re-encodes to a 3 MB JPEG, so a 376 KB DOCX held 920 MB of pictures, and an
  `IsolatedConverter` passed them on to the server process (2.3 GB). Pictures past the bound keep their placeholder,
  with a warning; scanned pages are prepared first.
- **DOCX**: only levels 0 to 8 of a number definition are kept, as Word uses (a 312 KB file with 100,000 levels and 5,000
  lists took 44 seconds; now 0.4 seconds, same output).
- **PPTX**: the placeholders of a layout are looked up once per layout instead of once per slide (400 slides on a layout
  of 4,000 placeholders: 49 seconds → 0.5 seconds).
- **Charts**: a value table stops at 1,000,000 empty cells, with a warning. Series that each use their own point
  indexes made a table of series × points cells, nearly all empty (a 186 KB PPTX: 20 seconds and 1.5 GB).

### Fixed

- **PDF**: a table or picture right under a short label whose descent touches it, or under a centred title, stays where
  it is on a one-column page instead of moving to the end of the page or before the list above it. A picture `/Width`
  that is not a number, a CropBox outside the MediaBox (with `extract_images`), and a borderless-table header with two
  pieces in one column no longer reject the whole document as corrupted.
- **Mail**: a mail whose only part is a meeting invitation (`text/calendar`) or an attachment (a scanner's
  `application/pdf`) is read as mail (headers, the event, the attachment warning) instead of raw headers and base64. A
  `format=flowed` plain part next to an HTML part has its lines joined, as without the HTML part.
- **Text, HTML, CSV**: UTF-16 without a BOM of Cyrillic, Arabic, Devanagari or Thai text is read as UTF-16; it came out
  as ASCII garbage (`@825B, :0: 45;0?`), or as an unsupported binary file when it was one paragraph.
- **HWP / HWPX**: with `include_headers_footers`, page footers come after the body, as in DOCX, ODT and RTF (they came
  before it, right after the headers).
- **XLSX / XLS / Excel 2003 XML**: square brackets inside quoted or escaped literals of a number format stay literals:
  3 under `"Lv.["0"]"` is `Lv.[3]` (was `Lv.`), 12 under `#,##0" [kg]"` is `12 [kg]` (was `12`), and a quoted `" [>="`
  or `"[h]"` no longer makes the format conditional or a duration. A date-only ISO cell (`t="d"`) follows its display
  format (`Jan-24` under `mmm-yy`, was `2024-01-05`).

## [0.3.9] - 2026-11-16

A sixth review of the whole source. The sample outputs in `examples/` are unchanged.

### Security

- **XLSX**: a styles part with more than 131,072 entries or 1,000,000 elements is replaced before loading by one that
  keeps only the display formats of the first 65,536 cell formats, with a warning (a styles part written in UTF-16 is
  counted too). A 283 KB file with one cell and 1,000,000 cell formats took 7.8 seconds and 2.3 GB (now 0.7 seconds and
  350 MB); 1,000,000 differential formats took 21 seconds.
- **PDF**: a line reaching out of the cells of a ruled table no longer scans every character of the page, and the cell
  text of a ruled table is read row by row from the characters at its height, with the same output (a 600-row table
  with a mark beside each row: 54 seconds → 4 seconds). The reading-order step that sets lines beside two columns below
  them carries what lies above instead of rescanning it, and the one that reads alternating sides in turn looks at no
  more than 1,000,000 lines per page (20,000 alternating lines: 21 seconds → 4.4 seconds). Label-value pairs beside
  another block are checked against the rows around them only (8,000 rows: 12 seconds → 0.05 seconds).

### Fixed

- **PDF**: a picture drawn at a position that is not a finite number (a scale of 10^200, written out in digits, twice)
  no longer rejects the whole document as corrupted; neither does a page that `/Count` promises but pdfium cannot open
  when pdfminer cannot read the document (64 such pages in a row end it). A vertical merge is repeated only into the
  rows it covers, so a table whose columns merge staggered pairs of rows no longer copies one merge's text into
  another's row. An open-sided table whose merged cells break every inner rule is read once instead of twice. Two rows
  of values between two rules are no longer joined into one row as a two-line header.
- **HTML**: cells that lxml leaves outside a row are read, as a browser reads them: cells wrapped by a `<form>`, `<div>`
  or `<label>` inside a row, and cells written straight under the table or after a missing `<tr>` (they used to vanish,
  often leaving "No text was extracted"). A struck italic link followed by more struck text no longer gives `~~~~`. A
  heading holding only a picture is the picture, not an empty `#`. A `data-src` written as `DATA:` no longer turns the
  real picture into a lazy-load placeholder.
- **Mail**: a decoded word next to plain text gets no space added, so `"=?euc-kr?B?…?=" <a@b>` is `"홍길동" <a@b>`
  instead of `" 홍길동 " <a@b>`, and an attachment named `=?utf-8?b?…?=.xlsx` keeps its name whole. The space of a
  folded header is kept.
- **Pictures in quotes**: a picture in a quoted table row stays in its cell and a picture in a quoted paragraph stays in
  the quote (a reply quoting a table with a photo used to split the table in two and set the photo outside the quote).
- **DOCX / RTF**: a heading paragraph holding only a picture is the picture, not an empty `#` (or `# 1.`).
- **Markdown**: a `data:` picture written in capitals (`DATA:IMAGE/PNG`) is extracted instead of leaving its base64 in
  the text.
- **XLSX / XLS / Excel 2003 XML**: number formats round the value to 15 significant digits first, as Excel does, so
  `0.7*1.5` under `0.0` is `1.1` (was `1.0`). An XLS zero duration under `[h]:mm` is `0:00` instead of `0`, and an
  XLSX cell under `[hhh]:mm` keeps its days (`36:00`, was `12:00:00`).

## [0.3.8] - 2026-11-16

A fifth review of the whole source. The sample outputs in `examples/` are unchanged.

### Added

- **HWP / HWPX**: hyperlinks are kept as `[text](url)` under `keep_links`, as in the other document formats (http,
  https and mailto only; a link to a bookmark or a file keeps its text).
- **HTML**: ruby is written as `base(reading)` (`東京(とうきょう)`), as in DOCX, ODF and HWP, also without `<rp>`
  (rubies nested more than eight deep are plain text); content folded with `hidden="until-found"` (the standard way
  to fold FAQ answers and accordion sections) is read.

### Changed

- A DOCX, PPTX, XLSX, HWPX, OpenDocument or EPUB file protected with a ZIP password (`zip -e`) is an
  `EncryptedDocumentError` instead of a `CorruptedDocumentError`, as `docs/options.md` describes. A protected part
  that is only skipped (one slide, one picture) still leaves the document readable; a file that gives nothing at all
  because its protected parts were all of its content (a deck whose slides alone are protected) is encrypted too.

### Security

- **DOCX / PPTX**: an imported part (`w:altChunk`) or a SmartArt referenced many times stops at `max_chars` inside one
  paragraph, cell, header or slide, and inside a table nested in a cell at most 100,000 characters past it; a SmartArt
  or chartex part is read once. 200 references to one 400,000-character chunk from a 39 KB file took 6.8 to 19.5
  seconds and up to 1.9 GB (now 0.1 to 0.2 seconds).
- **DOCX / HWP / HWPX**: a list number text is split once per list and bounded at 255 characters (longer ones are the
  level's own number). A 100 KB `w:lvlText` on 300 empty numbered paragraphs took 2.3 seconds.
- **Charts**: multi-level categories join at most their innermost eight levels (16,000 levels in a 125 KB file took
  11.7 seconds and 1 GB).
- **PDF**: growing the shaded tables of a page no longer goes through every other table of the same columns for each
  one, with the same output (1,200 separate shaded tables took 4.1 seconds; now 0.7 seconds).
- **ODT / ODP**: the value table of a chart stops at `max_chars`, as in the other formats (20,000 rows under a 5,000-
  character limit counted 517,000 characters).
- **RTF**: a table inside a text box, header, footer or footnote is checked against the character limit while it is
  read (100,000 rows in a text box: 4.4 seconds → 0.02 seconds).
- **Pictures**: the tiles of a very tall picture are cut and encoded one at a time (a 3000×40000 PNG peaked at
  1,124 MB, now 710 MB), with the same bytes.

### Fixed

- **PDF**: a ruled table lying off a rotated page no longer rejects the whole document. A caption or note set tight
  against an open-sided or shaded table no longer also comes out inside its edge cell. Form fields whose widget is
  hidden (Hidden or NoView flag) are left out, as hidden FreeText annotations are. A subscript lowered far enough that
  pdfminer splits it onto a line of its own (`<sub>` in reportlab) is joined back (`H_2O` instead of `H`, `O`, `2`).
- **DOCX / PPTX**: a second relationship of the same type (numbering, styles, document properties, notes, layout)
  no longer rejects the document or skips the slide; the first one is used.
- **ODT**: footers are counted after the body, so a body table near the limit no longer stops short.
- **Text / CSV**: short Portuguese and German text in Windows-1252 (`Descrição`, `INFORMAÇÃO`, `Größe`, `gemäß`) is no
  longer read as CP949 hanja or Hangul without a warning.
- **HTML**: strikethrough across a blank line made of `<br><br>` is marked per paragraph; the suggestions of a
  `<datalist>` no longer come out glued into one word after the field.
- **All formats with inline marks**: a bold, italic, struck or script run of nothing but invisible characters (zero-width
  space, soft hyphen) no longer leaves empty marks (`****`, `~~~~`), and such a character no longer splits two runs of
  the same formatting.
- **LangChain / LlamaIndex**: in `mode="sections"`, the slides, sheets and pages past the `max_chars` cut give no piece;
  a slide past the cut used to come back as a title-only Document.

## [0.3.7] - 2026-11-15

A fourth review of the whole source. The sample outputs in `examples/` are unchanged.

### Security

- **RTF**: the tables inside a table share its 500,000-cell limit, and a table holds at most 10,000 tables inside it;
  the tables after that are left out with a warning. The depth of a table is set per paragraph, so cells that opened
  and closed 15 nested tables each took 10.7 seconds and 1.84 GB for 2.5 MB, without a warning (now 1.1 seconds).
- **PPTX**: a slide table stops at `max_chars` cell by cell, as DOCX, HWP and HWPX tables do (1,000,000 rows: 20 seconds
  and 3.2 GB → 1.8 seconds). The value table of a chart in a PPTX, DOCX, XLSX or HWPX document stops once it passes the
  limit, and display formats are worked out only for the rows written (1,000,000 cached points: 9 seconds and 2.5 GB →
  2.5 seconds).
- **CSV**: a row with a quoted cell, or any row after a stray quote (`27" monitor`), is cut at the column limit like any
  other; one quoted cell in front of 20 million cells took 3.5 seconds and 900 MB (now 0.4 seconds).
- **PDF**: a page with many ruled cells holding pictures, many separate shaded tables or thousands of drawn check boxes
  beside text no longer scans the whole page once per cell, table or box, with the same output (a 3,600-cell picture
  grid spent 30 seconds reading its table, 400 shaded tables took 13 seconds, 8,000 check boxes 33 seconds). A long
  run of left-aligned lines between two table rules is no longer walked from every line to its end (12,000 lines took
  9.5 seconds); a first cell wrapped onto more than 64 lines between rules is no longer grouped from its first line. A
  page larger than the rendering pixel cap is opened once for all its pictures instead of once per picture (a page with
  3,600 pictures took 12 seconds, now 2), with the same images.

### Fixed

- **Pictures**: when the text alone is over `max_chars`, the pictures before the cut keep their placeholder
  (`[Image: alt text]` or `[Image]`) instead of vanishing with their alt text, so the MCP server shows them in long
  documents too; they are still not decoded, and dividers and icons that decoding drops are left out by the size in
  their header. A 32-bit float picture with a NaN or infinite pixel keeps its gradient
  instead of coming out black.
- **DOCX**: a header or footer reference without a relationship id no longer rejects the whole document when headers
  and footers are included; only that header is skipped.
- **XLSX**: a damaged relationship part of one sheet no longer rejects the workbook: the cells are converted and that
  sheet's comments, pictures, charts and form controls are left out with a warning.
- **Excel 2003 XML**: time-only values follow the cell's time format (`h:mm AM/PM` → `1:30 PM`, as in XLSX), and
  `<Row ss:Span>` counts the rows it stands for, so R1C1 formulas and vertical merges below it point at the right rows.
- **RTF**: a `{\upr{…}{\*\ud{…}}}` group is read from its Unicode copy instead of the ANSI copy, so a Korean title or
  paragraph in a CP1252 document no longer comes out as `??`. Any other shape of `\upr`, or one whose Unicode copy is empty, is
  read as before.
- **HTML**: strikethrough around several paragraphs, list items or a quote is marked per block (`~~a~~` / `~~b~~`)
  instead of one pair across the blank line that GFM shows as literal tildes, and two pairs never touch (`~~a~~~~b~~`),
  even where an empty or inline-drawn heading, a picture or a refused link sits between struck runs; a struck table cell
  holding a table no longer leaves a lone `~~` paragraph, and strikethrough no longer changes whether a table is drawn as
  a table or unfolded. A `rowspan` stops at the end of its `thead`, `tbody` or `tfoot`, so a body cell no longer pushes
  the cells of a total row one column right, and a `<form>` or `<font>` written between rows does not end it. An empty
  `<tr></tr>` no longer turns the first pair of a name/value table back into a header.
- **Legacy .doc / .ppt**: a temporary folder that cannot be written or read is reported as such (`conversion_failed`)
  instead of "LibreOffice could not be started", and the program lookup is kept.

## [0.3.6] - 2026-11-15

### Added

- **PDF**: footnotes are linked where the page proves them. When a page has a short footnote rule with smaller notes
  under it, raised note numbers that run on, and exactly one raised mark in the body for each note number, in the order of
  the notes, the mark becomes `[^1]` and the note `[^1]: …` at the bottom of the same page (a number used again on another
  page is written with its page, `[^p12-1]`). Every other page is left exactly as before (`135^1%`), so no note is attached
  by a guess: a page that also has `m^2` and a note 2 is not linked. On 120 documents with real footnotes (1,580 marks),
  864 marks were linked and none to the wrong note.

## [0.3.5] - 2026-11-15

A third review of the whole source. The sample outputs in `examples/` are unchanged.

### Security

- **PDF**: a page whose ruling lines cross more than 8,500 times (a table of R rows × C columns has (R+1)(C+1)
  crossings) is read as if the lines were not drawn, with a warning; an empty 150 × 150 grid took 14 seconds per page
  and a 300 × 300 grid 96 seconds. Finding the cells inside merged ruled cells no longer takes quadratic time. The
  attachment name tree is read up to 10,000 nodes and 100,000 entries.
- **Spreadsheets and CSV**: splitting a sheet into tables takes linear time however many empty-row blocks it has (a 900 KB
  CSV of one-row blocks took 226 seconds). A very wide ODS row (with `max_sheet_cols` raised) converts in linear time.
- **MCP server**: a file is reached from its allowed folder one name at a time and never through a link swapped in
  after the check, so a folder replaced by a symbolic link cannot lead out of the allowed folders (Linux, macOS); only
  a regular file is read and a descriptor is closed on every refusal; `create_server` refuses a root that is not a
  folder.
- **Pictures**: a picture inside a document that runs out of memory stays a placeholder with a warning and the text is
  kept; a picture that is the document is "too large or too complex". `convert` reports running out of memory anywhere
  that way instead of as a corrupted document. Preparing a large picture needs about a third less memory.
- **DOCX**: header and footer parts that come after the text has passed `max_chars` are not rendered (40 header tables
  of 5,000 rows took 72 seconds).

### Fixed

- **Mail**: each mail of an mbox, each forwarded mail, body part and meeting invitation is rendered as a document of
  its own, so an unclosed comment, style, title, quote or hidden element in one mail no longer swallows or deforms the
  mails after it; an event with `STATUS:CANCELLED` is marked cancelled; one broken encoded word no longer leaves the
  other words of a header encoded, and a character split over two encoded words is joined.
- **Encoding**: BOM-less UTF-16 whose text is ASCII is read as UTF-16 instead of UTF-8 with NULs, and so is a part
  declared UTF-16LE/BE when its bytes bear the label out (ASCII or UTF-8 text with that label is still read as what it
  is); declared UTF-8 with a broken byte is read as UTF-8 with a warning instead of Windows-1252.
- **HTML/EPUB**: an inline SVG title no longer becomes the page or chapter heading; text shaped like the nested-list
  placeholder no longer rejects the document; lists in quotes inside list items stay in the quote, and item text
  starting with `|` or a fence stays on its bullet; a paragraph that is only a fence line no longer breaks a `<pre>`
  block next to it; `display:noneX` no longer hides; line breaks in an `href` are removed; `<object>` and `<canvas>`
  fallback content is read; CDATA in an EPUB style no longer leaks markup.
- **Text**: in TXT and Markdown files `~~~` fences are recognised and fences are paired as CommonMark pairs them; in
  every other format a line of tildes is text and is written `\~~~`; a nested list or code block inside a blockquote
  keeps its indentation; bidi isolates, C1 controls and other invisible marks are removed (U+0085 becomes a line
  break); document metadata comes out as clean one-line NFC values.
- **PDF**: a page whose MediaBox has no area is read as US Letter, like pdfium, instead of losing all of its text;
  unused codes of a font that names WinAnsiEncoding (reportlab's list bullet 0x7F) are read as `•` instead of being
  dropped with a mapping warning; words drawn right to left without space glyphs are read in place; a drop cap
  standing on a line beside it is joined to its word without splitting the paragraph; a direct file specification or
  entries that are no nodes can no longer hide another attachment; a rule or shape drawn to an infinite position no
  longer rejects the whole document.
- **PDF tables**: a ruled table whose columns are merged over different rows stays one table; a borderless table with
  one or two shaded data rows reads as if it had no shading; sparse borderless tables keep their rows with empty cells
  and label-only rows instead of scattering them column by column; a label-only row no longer leaves the merged cells
  of a borderless table unsplit.
- **DOCX/PPTX/XLSX**: a relationships part that is not XML no longer rejects the document (the part that owns it opens
  without relationships); percent-encoded relationship targets are read (pictures, slides, notes, charts, sheets,
  comments and drawings; a part named as written wins over the decoded name), and the address of an external
  relationship is not decoded into one; a list start number or chart point index of 4,300 digits no longer rejects the
  document; a field whose `separate` is in a hidden run keeps its result; a header table is no longer cut short by the
  body's characters under `max_chars` (its own characters still count); whole chart values from 10^15 on keep all
  their digits.
- **Inline formatting**: script and strikethrough marks close at a line break (`10~~^2~~` instead of `10~~^{2~~}`); a
  non-breaking hyphen or symbol stays inside its run's bold or struck span.
- **Spreadsheets**: a shared formula that cannot be moved to its cell no longer rejects the workbook; two sheets with the
  same name each keep their own comments, drawings and hidden state; `[h]:mm` truncates below the minute like `h:mm`;
  `?` digit places pad with spaces; XLS NaN and infinity cells are blank with a warning; BIFF5 chart-sheet names are read
  in the workbook's code page; English unit and as-of notes (`(Unit: USD)`, `(in thousands)`, `As of …`) in a table's top
  row are moved above the table, as the Korean ones were.
- **HWP/HWPX**: a note inside a note no longer gives both notes the inner note's number, and empty notes leave no
  `[^n]:`; numbered paragraphs in headers, footers and notes no longer move the body's numbering; text art keeps its
  caption; an `hp:switch` case without text no longer hides the fallback or registers its notes and comments twice; a
  broken style or picture record in DocInfo no longer shifts the styles and pictures after it.
- **ODF**: `text:numbered-paragraph` keeps its label, as text when the document defines no list style for it; a list
  label that is `#` or `>` stays text. **Equations**: a backslash, caret or tilde in Hancom equation text is valid
  inside `\text{}`.
- **Pictures**: Pillow warnings no longer leak (a readable picture was rejected when warnings are errors); PA and
  other alpha modes stay transparent, and the transparent colour of a PNG makes exactly its pixels transparent;
  scanned pages left out by `max_images` are named in the warnings, and PDF pages past the render budget or that could
  not be rendered are no longer said to be handed over as images.

### Changed

- `ConvertOptions` switches accept only `True` or `False`; any other value raises `TypeError` when the options are made.

## [0.3.4] - 2026-11-14

A second review of the whole source. The sample outputs in `examples/` are unchanged.

### Security

- **Reading files**: `convert_file`, the CLI and the LangChain and LlamaIndex adapters read a pipe or a device (`/dev/zero`)
  only up to `max_file_bytes`; before, the size check came after reading it to the end. `IsolatedConverter` refuses an
  oversized or empty input before it is sent to a worker.
- **XLS**: merge ranges written back to front no longer cancel out the merged-cell limit (a 461 KB file took 16 seconds).
- **PDF**: a small crafted file no longer holds one page for tens of seconds through thousands of FreeText annotations, one
  long letter-spaced line, thousands of check-box shapes, faint watermark characters, shading beside a ruled table, a long
  zebra table, many highlighted lines, a borderless "table" of a thousand columns, a long paragraph or stacked text drawn
  many times. The running character limit also counts sideways text and form values, so such a document stops at the limit.
- **PDF layout analysis**: pdfminer's grouping of lines into text boxes and of text boxes into reading order is bounded per
  page (the page itself and every form drawn on it); past the bound the page is read in pdfminer's plain order with the
  existing "read without text-box reading-order analysis" warning. A 20 KB page took 62 seconds, a 68 KB page two minutes.
  A single huge character, or two characters far apart, no longer makes pdfminer fill millions of index cells.
- **XLSX**: scanning a sheet for formula results, the shared strings and the sheet parser no longer keep every row in memory
  (a 600,000-row sheet took 948 MB more), and a sheet without `<dimension>` is no longer parsed twice to measure it.
- **Mail**: mail forwarded inside forwarded mails is limited to 100 levels, counted along the structure the mail parser
  follows (part headers quoted in a body or in a text attachment are text).
- **Release**: the PyPI publish action is pinned to a commit.

### Fixed

- **PDF**: a row of a borderless table that pdfminer grouped differently came out in two tables, splitting the table in
  two, and the header of the lower of two stacked borderless tables also ended the table above as a row of its own;
  columns to the right of a nested table were shifted; FreeText labels were lost on pages whose MediaBox does not start
  at 0,0 or that are rotated, and image clips were ignored when the MediaBox starts right of 0; text at a non-finite
  position rejected the whole document or leaked off-page copies into the body; a ruled table continued on the next page
  without its header lost the text of a merged cell left open at the page end.
- **DOCX/PPTX**: one damaged picture member rejected the whole document; an empty equation wrote `$$`, which swallowed the
  following text, and `$ % # { } \` typed in an equation were read as LaTeX; a footnote reference with no note left a
  dangling `[^1]`; a struck superscript ending in a space gave `~~^2 ~~`; a comment quoted moved-away, deleted or hidden text.
- **Spreadsheets**: an integer too large for a float rejected the whole XLSX; an unclosed quote in a small CSV swallowed the
  rest of the file without a warning; a large hyperlink range forced streaming and lost merges; `1E+400` in Excel 2003 XML
  became `inf`; a literal between decimal places (`0.0\E+0`) was lost.
- **HTML**: `visibility:visible` content inside a `visibility:hidden` element, and pages hidden with
  `<body style="visibility:hidden">` until a script runs, came out empty; a page title written over several lines broke the
  heading; a `# comment` in a code block kept the title out; `~~`, `^` and `_` marks were put inside code; an empty list item
  holding a nested list lost its indentation; `rowspan="0"` spanned one row; alt text could close `[Image: …]` and form a
  link; struck elements next to each other (`<del>a</del><del>b</del>`) gave `~~a~~~~b~~`, which is not strikethrough for a
  renderer.
- **Mail**: one HTML-only mail left a whole `.txt` mailbox undecoded; an HTML attachment was read instead of the body of an
  MHTML-shaped mail; a forwarded mail that is itself a forward lost its body; meeting invitations took the reminder's title and
  attendees, and a recurrence rule ending in `;` stayed raw; short broken UTF-8 could be read as UTF-16; a multipart mail
  with an empty boundary (`boundary=""`) was rejected, as was a mail whose parts were counted deeper than they nest.
- **ODF**: hidden text (hidden spans, hidden text fields and paragraphs, hidden conditional sections) came out as body text;
  a nested list with its own style never restarted its numbering; a heading's number was glued to it (`# 1.Intro`), and a
  heading in a numbered list was not counted; `text:continue-list` now continues the list it names.
- **HWP/HWPX**: a broken DocInfo stream, or an HWPX member with an unknown compression method or the encryption flag,
  rejected the whole document instead of only that part.
- **RTF**: a code page that does not read ASCII as ASCII (EBCDIC) turned the text into noise; a `\u` fallback that a writer
  counted in characters left half a double-byte character.
- `detect_format` called on its own raises `CorruptedDocumentError` instead of library exceptions.
- `describe_images` no longer re-renders the document every few pictures when many are judged decorative near `max_chars`.

### Changed

- HWP documents protected with DRM or a public certificate raise `EncryptedDocumentError`.
- The MCP server keeps its last four results (by file content), so `document_outline` followed by `convert_document` by
  sections converts the file once.
- `detect_format` raises `TypeError` for content that is not bytes, bytearray or memoryview, and for a file name that is
  not a `str`, as `convert` does.

## [0.3.3] - 2026-11-14

A review of the whole source for defects. Ordinary documents convert as before (the sample outputs in `examples/` are
unchanged); what changed is what happens with damaged and hostile files.

### Security

- **Format detection** no longer takes time quadratic in the file size on a file with `%PDF-` after its first byte (40 KB
  took 5 seconds; every upload passes through this check).
- **PDF**: a stream compressed twice (`/Filter [/FlateDecode /FlateDecode]`) is charged against `max_uncompressed_bytes` at
  every stage. A 1.1 KB file used to inflate to 200 MB under a 10 MB limit.
- **Images**: pictures inside documents are opened with a fixed list of raster formats, so an EPS no longer reaches Pillow's
  Ghostscript plugin; a progressive JPEG over the pixel limit is refused instead of decoded (1.5 MB on disk took 946 MB).
- **XLSX**: row numbers the file skips cost nothing (a 14 KB file made ten million empty rows, 2.6 GB), and the streaming
  checks cannot be avoided by storing a sheet outside `xl/worksheets/`.
- About forty places where a small crafted file took tens of seconds (regular expressions that backtracked, work repeated
  for every reference to the same part, searches that rescanned the page) now take time proportional to the input, in PDF,
  HTML, mail, spreadsheets, DOCX, PPTX, ODF and HWPX. The decision records list each one, with what remains.

### Fixed

- **PDF**: the first line of a wrapped cell in a borderless table at the top of every page was deleted as a repeated header
  in documents of three or more pages, and the table fell apart; on two-column pages such a table could come out twice.
- **PDF**: a document was rejected when pdfium could not open one page, and a dense page was charged twice against the
  decompression limit; one unreadable annotation dropped every form value of its page.
- **HTML**: an element with `backface-visibility:hidden` was removed as hidden; an outer table took the caption of a table
  nested in a cell; a `DOCTYPE` inside the body came out as text; `data:` pictures written with capitals were skipped.
- **Mail**: a subject or attachment name that is not a decodable encoded word rejected the whole mail.
- **DOCX**: a header shared by several sections was rendered once per section (`1. Company … 4. Company`); a `gridSpan` of 0
  lost the next cell; documents without a body, with generically typed style parts or with a field begun inside a
  superscript were rejected.
- **Spreadsheets, charts, HWP, ODF**: single values no longer reject the whole document (a large negative elapsed time, a
  date past the calendar, attributes of thousands of digits, a surrogate in an HWP auto number, `ss:Index="0"`).
- **`IsolatedConverter`**: conversions under way when `aclose()` is called end with the closed error instead of "too large",
  and the pools are shut down once; the converter can be used from one `asyncio.run` after another and after a fork.
- Text behind a byte order mark that had to be decoded with replacement characters now gives the usual warning.

### Changed

- A chart or section referenced several times in one PPTX, DOCX or HWPX is written in full once; later references give the
  chart's title line.
- Number formats longer than Excel allows (255 characters for charts, 1,024 for cells) are not applied.
- The warning about detached package parts names only plain part names, at most four; attachment names in the mail warning
  are kept on one line and cut at 100 characters.
- A Hancom equation with a repeated script on one term (`x^2^3`) keeps the original script instead of LaTeX that does not
  compile.
- The release workflow runs the tests before it builds.
- The extractor modules are split by topic: no module is longer than 1,300 lines (`pdf.py` had 9,400). The public API and the
  output are unchanged. Code that imported internals must follow them: `extractors._shared` is gone, and XLS, Excel 2003 XML
  and CSV are read by `extractors.xls`, `extractors.xml_spreadsheet` and `extractors.csv_text`.

## [0.3.2] - 2026-11-13

### Added

- **`opendockit-mcp` on PyPI**: a launcher package with no code of its own, so that the MCP server starts with
  `uvx opendockit-mcp`. It installs `opendockit[mcp]` at the same version. `pip install "opendockit[mcp]"` and the
  `opendockit-mcp` command it brings work as before.
- The MCP server is listed in the [MCP Registry](https://registry.modelcontextprotocol.io) as
  `io.github.hyeonsang010716/opendockit`.

## [0.3.1] - 2026-11-13

### Added

- **Hermes Agent plugin** (`hermes-plugin/`): a portable Agent Plugins v1 package that gives Hermes the `opendockit-mcp`
  tools and a skill for reading long documents in parts. It is not part of the Python package.

### Fixed

- **MCP server**: it no longer announces prompts and resources, which it does not have. Clients that build the agent's
  tool list from the announcement (Hermes adds four tools per server) showed tools that could only return empty lists.

## [0.3.0] - 2026-11-13

### Added

- **LangChain**: `opendockit.integrations.langchain.OpenDocKitLoader` and `OpenDocKitParser`
  (`pip install "opendockit[langchain]"`).
- **LlamaIndex**: `opendockit.integrations.llama_index.OpenDocKitReader` (`pip install "opendockit[llamaindex]"`), usable
  as a `file_extractor` of `SimpleDirectoryReader`.
- **MCP server**: `opendockit-mcp` (`pip install "opendockit[mcp]"`) lets an agent read local documents as Markdown, whole
  or by page / slide / sheet, with a bounded answer and an optional `--root` restriction.
- All three give one piece per file or one per page / slide / sheet (`mode="sections"`) with the same metadata.
- Korean and Simplified Chinese READMEs.

### Fixed

- `IsolatedConverter`: an idle worker no longer outlives a server process that was killed (SIGKILL, the out-of-memory
  killer). It used to stay for ever, together with multiprocessing's fork server and resource tracker.

## [0.2.0] - 2026-11-13

### Added

- **OpenDocument** (`.odt`, `.ods`, `.odp`), read directly from the package: headings, lists, merged cells, footnotes,
  charts, formulas as LaTeX, several tables per sheet, speaker notes.
- **RTF**, with a built-in parser: legacy code pages (CP949 and others), tables with merged cells, lists, footnotes,
  pictures.
- **EPUB**: chapters in reading order, pictures stored in the book, title and author metadata.
- **Word 97-2003 (`.doc`) and PowerPoint 97-2003 (`.ppt`)** through LibreOffice when it is installed. The
  `OPENDOCKIT_SOFFICE` environment variable sets the program path; an empty value disables the bridge.
- **Links and emphasis.** `ConvertOptions.keep_links` and `keep_emphasis` (both on by default) keep hyperlinks as
  `[text](url)` and bold / italic as `**bold**` / `*italic*` in DOCX, PPTX, HTML, ODT, ODP, RTF and EPUB.
- `DocumentFormat` has the new members `odt`, `ods`, `odp`, `epub`, `rtf`, `doc` and `ppt`; code that branches on
  `result.format` will see them.
- A comparison benchmark against four other converters in `benchmarks/`.

### Changed

- **Default output changes** for documents that contain links, bold or italic: the marks and addresses are now part of
  the text and of `char_count`. Pass `keep_links=False, keep_emphasis=False` for the 0.1 output.
- RTF, ODF, EPUB, `.doc` and `.ppt` files are no longer rejected with `UnsupportedFormatError` (`.doc` / `.ppt` still are
  when LibreOffice is not installed).

### Fixed

- PPTX: a text box on the notes page that holds only a field (the slide number) is no longer written into the speaker
  notes as a `<number>` line.
- Text that has the shape of an internal placeholder is no longer taken for one. Cell text imitating the nested-table
  placeholder made a table inside a table be drawn again for every copy (a document under 1 KB could run for minutes),
  such text was also counted against `max_chars` although it is never written, which could cut a table short without
  `exceeded`; and `⟦IMG:1⟧` written in an imported DOCX chunk (`w:altChunk`) was replaced by the chunk's first picture.


## [0.1.0] - 2026-11-12

First public release.

### Added

- `convert`, `convert_file` and `aconvert`: PDF, DOCX, PPTX, XLSX, XLS, Excel 2003 XML, CSV, HWP, HWPX, HTML/MHTML,
  email (`.eml`, mbox), TXT, Markdown and image files to Markdown.
- `ConversionResult` with per-page / slide / sheet sections, metadata, warnings, extracted images and a character count.
- `ConvertOptions` with a character budget (`max_chars`) that stops conversion instead of truncating its output.
- `IsolatedConverter`: conversion in disposable worker processes with memory and time limits.
- `describe_images` and `OpenAIImageDescriber` (optional `openai` extra) to describe pictures and transcribe scanned pages;
  `OpenAIImageDescriber.check()` to fail fast on a missing extra or API key.
- `opendockit` command-line tool.
- `examples/`: sample documents for every format with their converted output.
- Optional `heic` extra for HEIC/HEIF images (kept out of the default install because its wheels bundle GPL/LGPL codecs).

[Unreleased]: https://github.com/hyeonsang010716/OpenDocKit/compare/v0.4.5...HEAD
[0.4.5]: https://github.com/hyeonsang010716/OpenDocKit/releases/tag/v0.4.5
[0.4.4]: https://github.com/hyeonsang010716/OpenDocKit/releases/tag/v0.4.4
[0.4.3]: https://github.com/hyeonsang010716/OpenDocKit/releases/tag/v0.4.3
[0.4.2]: https://github.com/hyeonsang010716/OpenDocKit/releases/tag/v0.4.2
[0.4.1]: https://github.com/hyeonsang010716/OpenDocKit/releases/tag/v0.4.1
[0.4.0]: https://github.com/hyeonsang010716/OpenDocKit/releases/tag/v0.4.0
[0.3.16]: https://github.com/hyeonsang010716/OpenDocKit/releases/tag/v0.3.16
[0.3.15]: https://github.com/hyeonsang010716/OpenDocKit/releases/tag/v0.3.15
[0.3.14]: https://github.com/hyeonsang010716/OpenDocKit/releases/tag/v0.3.14
[0.3.13]: https://github.com/hyeonsang010716/OpenDocKit/releases/tag/v0.3.13
[0.3.12]: https://github.com/hyeonsang010716/OpenDocKit/releases/tag/v0.3.12
[0.3.11]: https://github.com/hyeonsang010716/OpenDocKit/releases/tag/v0.3.11
[0.3.10]: https://github.com/hyeonsang010716/OpenDocKit/releases/tag/v0.3.10
[0.3.9]: https://github.com/hyeonsang010716/OpenDocKit/releases/tag/v0.3.9
[0.3.8]: https://github.com/hyeonsang010716/OpenDocKit/releases/tag/v0.3.8
[0.3.7]: https://github.com/hyeonsang010716/OpenDocKit/releases/tag/v0.3.7
[0.3.6]: https://github.com/hyeonsang010716/OpenDocKit/releases/tag/v0.3.6
[0.3.5]: https://github.com/hyeonsang010716/OpenDocKit/releases/tag/v0.3.5
[0.3.4]: https://github.com/hyeonsang010716/OpenDocKit/releases/tag/v0.3.4
[0.3.3]: https://github.com/hyeonsang010716/OpenDocKit/releases/tag/v0.3.3
[0.3.2]: https://github.com/hyeonsang010716/OpenDocKit/releases/tag/v0.3.2
[0.3.1]: https://github.com/hyeonsang010716/OpenDocKit/releases/tag/v0.3.1
[0.3.0]: https://github.com/hyeonsang010716/OpenDocKit/releases/tag/v0.3.0
[0.2.0]: https://github.com/hyeonsang010716/OpenDocKit/releases/tag/v0.2.0
[0.1.0]: https://github.com/hyeonsang010716/OpenDocKit/releases/tag/v0.1.0
