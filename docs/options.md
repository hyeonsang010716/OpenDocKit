# Options and exceptions

This page is the reference for `ConvertOptions` (limits and what to include), the parameters of `OpenAIImageDescriber` and the describers of the other providers, how option values are validated, what a result gives besides its text ([outline](#outline), [chunks for search](#chunks-for-search), [warning codes](#warning-codes)), the [command line](#on-the-command-line) with its JSON output and the conversion of a folder, and the exceptions a conversion can raise together with their `code` values. How the limits behave in a server is explained in [server.md](server.md).

```python
from opendockit import ConvertOptions, convert

options = ConvertOptions(max_chars=200_000, max_images=20, include_speaker_notes=False)
result = convert(data, "deck.pptx", options)
```

## `ConvertOptions`

| Key | Default | Description |
| --- | --- | --- |
| `max_file_bytes` | 50 MB | Above this, `DocumentTooLargeError` |
| `max_uncompressed_bytes` | 500 MB | Total decompressed size (zip-bomb defense). It also sets how much markup a DOCX, PPTX, HWPX, OpenDocument or EPUB file, or one HTML page (also a body of a mail), may hold: a million tags (in a DOCX or PPTX those that end an element do not count), and above the default one for every 512 bytes of the limit; a document past that is refused as too large. In an XLSX file the rows of a sheet and the shared strings do not count, though one row may not hold more than that, and a chart, the comments of a sheet or the drawing of its form controls past it is left out with a warning. Applies to ZIP-based formats, HWP body and picture streams, and PDF streams (excluding pictures and attached files). It also bounds the total bytes of the prepared (re-encoded) pictures of one document: pictures past it keep their `[Image]` placeholder, with a warning. For XLSX, when the sum over all picture references exceeds it, the file is read in streaming mode, which reads each picture only once (no merged-cell information). An HWP whose number of internal records exceeds this value / 128 (about 4.1 million by default) is also rejected, with a message saying the document has too many internal records |
| `max_chars` | 500,000 | Character limit (image descriptions included). When exceeded, conversion stops with `exceeded=True` and a warning. `None` means no limit: the result of a small file can then be any size ([server.md](server.md#character-limit)) |
| `max_pages` | none | Only the first N pages of a PDF |
| `pdf_time_budget` | 60 s | Time budget for PDF structure analysis. When exceeded, the remaining pages are read by plain pdfium extraction (no table or heading detection; the text is preserved) |
| `max_sheet_cols` | 100 | Column limit per sheet (a warning when exceeded). Counted from the leftmost column that has a value; in XLSX and XLS a form on a grid of narrow columns (under two characters wide on average, values in no more columns than the limit, within 256 columns) is read whole, as long as the document stays within half of `max_chars`; for large XLSX read in streaming mode, XLSX with formulas that have no value, Excel 2003 XML and CSV it is counted from column A. The number of rows is not limited — the only size limit is `max_chars` |
| `include_speaker_notes` | `True` | Speaker notes (PPTX, ODP, PPT) |
| `include_hidden_sheets` | `False` | Hidden sheets (XLSX, XLS, ODS) |
| `preserve_empty_cells` | `False` | Keep empty rows and columns of partially filled HWP and HWPX form tables as HTML cells. Not for a table of one row directly in the body without a caption, which stays a line of text. The text gets longer (up to 1.7 times in long documents with many blank cells) and counts against `max_chars`: a document near the limit can be cut with the option and not without it |
| `include_headers_footers` | `False` | Headers and footers of DOCX, ODT, RTF, DOC, HWP and HWPX (usually noise). HWP and HWPX headers that hold words are written even when off — Hangul forms put their number and title there — without their pictures |
| `include_footnotes` | `True` | Footnotes as `[^n]: …` at the end of the document (PDF: not applied — its notes stay at the bottom of each page) |
| `keep_links` | `True` | Hyperlinks as `[text](url)` (http, https and mailto only). `False`: only the link text |
| `keep_emphasis` | `True` | Bold and italic as `**bold**` / `*italic*`. `False`: plain text |
| `keep_highlights` | `False` | Text the author marked: highlighted text as `<mark>…</mark>`, red text as `<mark class="red">…</mark>` (DOCX, PPTX, HWPX, HWP, ODT and ODP; the `<mark>` element of HTML). `False`: the words alone. See [formats.md](formats.md#links-and-emphasis) |
| `remove_repeated_page_lines` | `True` | Remove repeated PDF page headers, footers and page numbers. A header or footer that holds a word the rest of the text does not (the title of a list, the name of a journal) is written once, with the first page that has it |
| `page_markers` | `True` | Page-boundary comments (`<!-- Page N -->`) between the pages of a PDF and of a multi-page TIFF |
| `extract_images` | `True` | Image extraction. `False` ignores images completely: pictures inside a document leave no placeholder (HTML, mail and EPUB pictures that have alt text keep `[Image: alt text]`), and an image file uploaded on its own is not read (empty result plus a warning). However, OLE objects whose content is not read (a pasted Excel sheet and the like) still leave an `[OLE object]` placeholder and a warning (DOCX, PPTX, HWP, HWPX) |
| `decode_images` | `True` | Picture decoding. `False` is for text only: no picture is decoded, downscaled or returned (`images` is empty), and each picture inside a document keeps the placeholder a conversion without description gives it — `[Image: alt text]`, `[Image]`, nothing for a decoration, a repeated logo or a scanned page — told from the picture's header. PDF pictures and pages, which would have to be drawn first, and an image file uploaded on its own are read as with `extract_images=False`. Use it when only the text is wanted: the alt text authors give pictures stays, at a fraction of the time and memory |
| `max_images` | none | Number of images to describe per document (cost cap). Without it, all are described |
| `min_image_side` | 64 | Pictures inside a document whose short side is smaller than this (px) are discarded as decoration. Not an image file given by itself, and not a PDF page rendered because its text is only a picture |
| `repeated_image_threshold` | 3 | A picture that appears this many times is treated as a logo and discarded. `1` therefore discards every picture inside a document, its alt text included, without a warning; to convert without pictures use `extract_images=False` |
| `image_max_side` | 2048 | Long side (px) of images sent to the vision model |
| `pdf_render_scale` | 2.0 | PDF rendering scale (2.0 = 144 dpi) |
| `page_pictures` | `False` | Keep a picture of each PDF page that has text, for `refine_pages` ([refine.md](refine.md)). `aconvert(..., refiner=...)` switches it on by itself |

## `OpenAIImageDescriber`

```python
OpenAIImageDescriber(model=None, *, model_name="gpt-5.6-terra", detail="high", timeout=120.0, max_retries=2, transcribe=False)
```

Requires the optional extra: `pip install "opendockit[openai]"`.

- `model`: any LangChain chat model built by the caller. Its own settings (key, retries, timeout) are used. When omitted, a `ChatOpenAI` for `model_name` is created, which reads `OPENAI_API_KEY` from the environment.
- `model_name`: the model to create when `model` is not given (default `describe.DEFAULT_MODEL`, `gpt-5.6-terra`).
- `detail`: `"low"` is cheaper but cannot read small text or tables.
- `timeout` (seconds) and `max_retries`: used only for the model the describer creates itself, that is, when `model` is not passed.
- `transcribe`: `True` asks only for the text in a picture, with no summary and no table of a chart's values; a picture inside a document without text is then removed like a decoration (an uploaded picture without text is a failed one). A scanned page is transcribed either way. See [images.md](images.md#text-only-transcribe).

The number of concurrent calls is the `max_concurrency` argument (default 8) of `aconvert`, `IsolatedConverter.convert` and `describe_images`.

## `AnthropicImageDescriber`, `GeminiImageDescriber`

```python
AnthropicImageDescriber(client=None, *, model_name="claude-opus-5-5", timeout=120.0, max_retries=2, transcribe=False)
GeminiImageDescriber(client=None, *, model_name="gemini-4-hydrogen", timeout=120.0, max_retries=2, transcribe=False)
image_describer(provider="openai", *, model_name=None, **options)
```

Require `pip install "opendockit[anthropic]"` and `pip install "opendockit[gemini]"`.

- `client`: an `anthropic.AsyncAnthropic` or a `google.genai.Client` built by the caller, used as it is and not closed. When omitted, a client is created for each event loop; it reads `ANTHROPIC_API_KEY` or `GEMINI_API_KEY` from the environment (where `GOOGLE_API_KEY` is set as well, Google's SDK takes that one).
- `model_name`: the model to call (defaults `describe.DEFAULT_ANTHROPIC_MODEL`, `describe.DEFAULT_GEMINI_MODEL`).
- `timeout` (seconds) and `max_retries`: used only for the client the describer creates itself.
- `transcribe`: as for `OpenAIImageDescriber`.
- `image_describer` returns the describer of `"openai"`, `"anthropic"` or `"gemini"` with that provider's default model unless `model_name` is given; `options` go to its constructor. Another name raises `ValueError`.

To use a different vision model, implement the `ImageDescriber` protocol; see [images.md](images.md#using-another-vision-model).

## `OpenAIRefiner`, `AnthropicRefiner`, `GeminiRefiner`

```python
OpenAIRefiner(model=None, *, model_name="gpt-6-luna", detail="high", timeout=300.0, max_retries=2)
AnthropicRefiner(client=None, *, model_name="claude-sonnet-5-5", timeout=300.0, max_retries=2)
GeminiRefiner(client=None, *, model_name="gemini-4-hydrogen", timeout=300.0, max_retries=2)
page_refiner(provider="openai", *, model_name=None, **options)
refine_pages(result, refiner, *, what=("tables", "headings"), pages=None, max_concurrency=8)
```

They correct the tables and the headings of a PDF ([refine.md](refine.md)). The parameters are those of the describers above, with the same extras and keys; the default models are
`refine.DEFAULT_OPENAI_REFINER_MODEL`, `DEFAULT_ANTHROPIC_REFINER_MODEL` and `DEFAULT_GEMINI_REFINER_MODEL`.

- `aconvert` and `IsolatedConverter.convert` take one as `refiner`, and what it is to correct as `refine`: `"tables"`, `"headings"` or both, the default.
- `refine_pages` needs a result converted with `ConvertOptions(page_pictures=True)` and raises `ValueError` for another PDF. `pages` are the numbers of the only pages to ask about.
- `ConversionResult.refined_table_pages` are the numbers of the pages of which a table was corrected, `refined_heading_pages` those whose headings or levels changed, `ConversionResult.page_pictures` the pages not asked about yet, or whose call failed.

## Environment

| Variable | Effect |
| --- | --- |
| `OPENAI_API_KEY`, `OPENAI_BASE_URL` | Read by `OpenAIImageDescriber()` when no model is passed in |
| `ANTHROPIC_API_KEY` | Read by `AnthropicImageDescriber()` when no client is passed in |
| `GEMINI_API_KEY` (or `GOOGLE_API_KEY`) | Read by `GeminiImageDescriber()` when no client is passed in |
| `OPENDOCKIT_SOFFICE` | Path of the LibreOffice program used for `.doc` / `.ppt`. Empty: never start LibreOffice (the file is then read in Python). A path that is not a file also switches the bridge off — there is no fallback to an installed LibreOffice |

## Option validation

Values are checked when `ConvertOptions` is created.

- `keep_links`, `keep_emphasis`, `keep_highlights`, `extract_images` and `include_footnotes` say how a document's links, emphasis, pictures and
  notes are written as Markdown. A file that already is Markdown or plain text (`.md`, `.txt`) is passed on as it is written:
  its `[text](url)`, `**bold**`, `![alt](picture)` and `[^1]` are text of the file and are not rewritten.
- A negative limit, or a meaningless 0 (`max_pages`, `max_sheet_cols`, `max_file_bytes` and so on), raises `ValueError`.
- For `max_chars`, `max_images`, `min_image_side` and `pdf_time_budget`, 0 means "allow none" and is accepted.
- `None` means "no limit" and is accepted for `max_chars`, `max_pages`, `max_images` and `pdf_time_budget`.
- A value of the wrong type — `None` for any other limit, `2.5`, `"100"`, `True` — raises `TypeError`.
- The switches (`page_markers`, `extract_images`, `decode_images`, `keep_links`, `keep_emphasis`, `keep_highlights`, `include_speaker_notes`, `include_hidden_sheets`,
  `include_headers_footers`, `include_footnotes`, `remove_repeated_page_lines`, `preserve_empty_cells`) accept only `True` and `False`. Anything else —
  `0`, `1`, `None`, `"false"` — raises `TypeError`: a string would always count as true, and a number hides a mix-up with a limit.
- A whole number written as a float (`max_chars=5e5`) is accepted as an integer.
- NaN and infinity (`float("nan")`, `float("inf")`) raise `ValueError`. To remove the time limit use `pdf_time_budget=None`.

## Outline

`result.outline()` gives the headings and the tables of `result.text`, in order, as `OutlineItem`s:

```python
result = convert(data, "report.hwp")
for item in result.outline():
    print(item.kind, item.level, item.title, item.path, item.section_index)
    result.text[item.start:item.end]   # the heading or the whole table, as it stands in the text
```

| Field | What it holds |
| --- | --- |
| `kind` | `heading` or `table` |
| `title`, `level` | of a heading: its title as it is written in the text (marks of links and emphasis included) and its level, 1 to 6; `None` for a table |
| `path` | the titles of the headings it stands under, the outermost first. On a slide or a sheet the first is the slide's or the sheet's own (`Slide 2: Goals`, `Sheet: Sales`) |
| `start`, `end` | its place in `result.text` |
| `section_kind`, `section_index` | the page, slide or sheet it is on, as in `result.sections` |

A text that is no longer what `result.sections` give (you replaced `result.text`) is read as one document: `document`, 1.

The places are those of the text as it is at the call: call it again on the result `describe_images` returns. A heading is one
only where the text has one, so a document whose titles were not recognised has none here either. Plain text (TXT, code)
has no outline. Headings inside the description of a picture are not listed (those of a scanned page are). In a Markdown
file, a title underlined with hyphens is not listed. A plain-text part of a mail that also has an HTML part is read as HTML is, so
a line of it that starts with `# ` is listed.

## Chunks for search

`result.chunks()` cuts `result.text` into pieces to embed or index, in order:

```python
result = convert(data, "report.hwp")
for chunk in result.chunks(1000):
    chunk.text                                  # ready to embed: its headings, then its content
    chunk.path                                  # ("2. Budget", "2.1 Staff")
    chunk.section_kind, chunk.section_index     # the page, slide or sheet, to cite
    result.text[chunk.start:chunk.end]          # where the content is from
```

- A piece ends between paragraphs, tables or sections where that is possible, and never reaches over a page, a slide or a sheet.
  A heading goes with what is under it.
- Each piece begins with the headings it stands under, which take at most a third of it (the outermost are left out first).
- A table goes with the short line above it (a caption, a unit) and, over a unit in brackets, with the line above that. One
  longer than a piece is cut between its rows, and each piece has these lines and its header, unless the header takes more than
  half of a piece, as that of a wide sheet can: then it is written once, and a larger size keeps it. An HTML table the converter wrote stays a whole table in each piece, and a cell that reaches over rows of
  two pieces is in both; one that stood in a Markdown file is cut as text. A row longer than a piece is cut between or inside its
  cells, under the cell that names it.
- A long paragraph is cut after a line, a sentence or a word; in a PDF, whose lines end where the page did, after a sentence
  first. Each piece of a block of code has its fences.
- `start` and `end` are the place of the content, without the headings, and the caption and header of a table, written before it. `path` is what the paragraphs and
  tables of the piece all stand under.
- Everything in `text` is in some piece, except page markers, the mark or number of a list before a heading, placeholders such as `[Image]` that stand alone, and the bare
  `Slide 3` of a slide with nothing else on it. Pieces of one long row all have the place of the row.

The size is the longest a piece can be, in characters. To count tokens, give the counter of your model:
`result.chunks(512, length=lambda text: len(encoding.encode(text)))`. The parts of a piece are counted one by one and added
up, so a tokenizer that joins characters over a blank line can come out slightly different, and one that adds special tokens
to each text (turn that off) leaves pieces half empty. A size of a few characters, which a
single word or the frame of a table does not fit in, is exceeded.

What it changes, in BM25 searches with pieces of 1,000 characters: questions in the words of the text find their place about as
often as with a splitter that counts characters (PDF 94 % and 95 % among the first three pieces), and so do questions for a row of
a table. Questions that also name the heading find it more often: PDF 84 % against 66 %, HWPX 82 % against 74 %. Questions that name the line above a
table and words of a row find the row in 91 % of the cases (82 % when only the first piece of a table had that line). With small
pieces (400), a long row is cut under its header more often than with such a splitter, and is then not found as a whole.

## Warning codes

`ConversionResult.warnings` are sentences for a person to read. `ConversionResult.warning_codes` gives one code for each,
in the same order, for a program to act on: send the pages of `needs_ocr` to OCR, mark a result with `text_limit` as cut
short, call `describe_images` again for `images_not_described`. A code names what happened to the content, not which reader said
it, and stays the same when the sentence is reworded; a new kind of warning gets a new code. A sentence this release does
not know (one an older OpenDocKit stored, say) is `other`. The CLI's `--json` output carries them as `warning_codes`.
`ConversionResult.warning_details` gives each warning as a `WarningDetail` with its `code`, its sentence (`message`) and the
numbers of all the `pages` of a warning that lists pages, while its sentence lists at most ten (`1, 2, …, 10 and more`):

```python
scanned = [page for detail in result.warning_details if detail.code == "needs_ocr" for page in detail.pages]
```

`pages` is empty for every other warning: that of a file that holds only pictures, one that only counts pages (the time budget, `max_pages`), one about a page of a TIFF. The sheets and files a
warning is about are in its sentence only. In the `--json` output the pages are `warning_pages`.

| Code | Meaning |
| --- | --- |
| `text_limit` | The conversion stopped at the character limit (`max_chars`): the text is cut short (`exceeded`). |
| `page_limit` | Only the first pages were converted (`max_pages`). |
| `content_limit` | A bound of the reader left part of the content out: rows of a very large table, columns past `max_sheet_cols`, chapters, sections, messages, pages of a TIFF, pictures past a count or a size, parts that hold too much markup, pictures past `max_images` left undescribed. |
| `needs_ocr` | Pages whose text exists only as a picture are empty, or hold little text besides pictures, or have lost much of their text because their fonts give no Unicode for it or because it is drawn as shapes, or the file holds nothing but pictures: they were not read by a vision model. |
| `pages_as_images` | Pages without body text in their text layer, or whose fonts give no Unicode for much of it, were handed over whole as pictures, for a vision model to read. |
| `pages_simplified` | Pages were read with less analysis than the others (no tables or headings, or no reading order): the time budget ran out, or a page was too crowded or failed to be analysed. |
| `pages_unread` | Pages could not be read at all and are empty. |
| `characters_missing` | Some characters may be missing or wrong: a font gives no Unicode for them, or draws them as shapes. |
| `damaged_part` | A damaged, missing or malformed part of the file was left out or read as well as it could be (cells, quoting, a part listed twice); the rest was read. |
| `objects_not_converted` | Embedded objects or content of a kind that is not converted were left out (OLE objects, imported chunks, videos, charts of XLS, pages of an EPUB that are not text, a web page's body inside a frame). |
| `attachments_not_read` | Attachments of a mail or a PDF were not read; the sentence names them. |
| `hidden_content` | Hidden content was left out: hidden sheets (`include_hidden_sheets`), text of a PDF page that cannot be seen on it. |
| `hidden_included` | Rows or columns that are hidden in the workbook (a filter, a closed outline) were converted like the visible ones: the text holds values a person does not see when opening it. |
| `changes_accepted` | The document has tracked changes nobody accepted or rejected yet: the text is that with every change accepted, without the deleted words and with nothing to tell the inserted ones. |
| `images_not_read` | Pictures could not be read or were not extracted and stay as placeholders. |
| `pages_not_refined` | The vision model gave no answer about the tables or headings of some pages, or these could not be drawn: they are as the rules read them, and `refine_pages` may be asked again. |
| `heading_levels_missing` | The vision model chose the headings and gave no levels for some: those it found stand at level 2, and `refine_pages` may be asked again. |
| `images_not_described` | The vision model call failed for some pictures, which stay as placeholders: `describe_images` may be asked again. |
| `descriptions_cut` | The vision model ended its answer for some pictures before it was complete (its length limit, a filter): the text holds what it gave (`DocumentImage.cut_short`). |
| `formulas_not_evaluated` | Formula results are not stored in the workbook: formulas are written as written, or their cells left blank. |
| `encoding_uncertain` | The character encoding of the text was guessed or some bytes could not be decoded. |
| `format_mismatch` | The file extension names another format than the content: the file was read as its content. |
| `preview_text` | The body could not be read, and the preview text the program saved in the file was used (it may hold only the beginning). |
| `converted_elsewhere` | A legacy document was converted by LibreOffice before it was read: the layout may differ. |
| `reader_missing` | A legacy document was read without LibreOffice, which is not installed: headers, footers and charts are not kept. Installing LibreOffice reads them. |
| `read_differently` | The document was read in a way other than usual (another parser, another order), so some content may be placed or kept differently. |
| `no_text` | No text was extracted. |
| `more_warnings` | The reader gave more warnings than a result lists; this one counts the rest. |
| `other` | A warning of no kind above (a sentence this release does not know). |

```python
result = convert(data, filename)
for code, warning in zip(result.warning_codes, result.warnings, strict=True):
    if code == "needs_ocr":
        ...  # some pages are empty or nearly so: render them for OCR
```

## On the command line

`opendockit` takes the options a person converting one file would set (`opendockit --help`). Without any of them the
conversion is the library's default. A limit takes a number or `none` (no limit); a value out of range is a usage
error (exit code 2).

| Flag | Option |
| --- | --- |
| `--max-chars N` | `max_chars=N` (`none`: `None`) |
| `--max-pages N` | `max_pages=N` |
| `--pdf-time-budget SECONDS` | `pdf_time_budget=SECONDS` (`none`: `None`) |
| `--no-images` | `extract_images=False` |
| `--no-page-markers` | `page_markers=False` |
| `--no-links` | `keep_links=False` |
| `--no-emphasis` | `keep_emphasis=False` |
| `--highlights` | `keep_highlights=True` |
| `--headers-footers` | `include_headers_footers=True` |
| `--hidden-sheets` | `include_hidden_sheets=True` |
| `--preserve-empty-cells` | `preserve_empty_cells=True` |
| `--no-speaker-notes` | `include_speaker_notes=False` |
| `--no-footnotes` | `include_footnotes=False` |
| `--keep-repeated-page-lines` | `remove_repeated_page_lines=False` |

The size limits and the picture settings for the vision model are left to a program that calls the library.

### A folder

`opendockit FOLDER -o RESULTS` converts every document of a folder and of the folders in it, each to a file of its own:
`sub/report.hwp` becomes `RESULTS/sub/report.hwp.md`, or `.json` with `--json`. The other options are those of one file, without `--count`.

- A file that fails is named with its reason, and the rest are converted. The failures are listed again at the end. The exit
  code is 1 when a file failed or a call for a picture or a page did, 130 when the run was stopped with Ctrl-C, otherwise 0.
- A document longer than `--max-chars` (500,000) is cut, as a single file is, and counts as converted; it is listed at the end
  too. `--max-chars none` converts all of it.
- Each file is converted in a process of its own, which is ended after 10 minutes or at 4 GB of memory.
- A result that is there already is left as it is, also when its document has changed since; `--overwrite` converts again and
  replaces it. So a run that was stopped goes on where it was, and leaves no half of a result. A link
  with the name of a result is replaced itself; what it leads to stays as it is.
- The folder for the results may be inside the folder of the documents, and is then not looked at for documents. It cannot be the
  folder itself, and no result is written among the documents, where it could take the place of one.
- Files of other kinds are counted, not converted. So are pictures unless `--describe` or `--transcribe` reads them. Hidden
  files and folders (a name that starts with a dot), `desktop.ini` and the lock files of Office (`~$report.docx`) are passed over, and links to folders are not followed.
- `--describe` and `--transcribe` call the model for the pictures of every document that is converted, and `--refine-tables` and `--refine-headings` for the
  pages of every PDF, which costs money. A document whose calls all fail gets no result, so the next run tries it again; one some of whose calls fail is listed at
  the end. After a run without them, add `--overwrite` too, or the results that are there stay without their pictures.

### JSON output

`opendockit FILE --json` prints one JSON object. `schema_version` is raised when a key below is removed or renamed, or
what it holds changes its meaning or type; a new key may be added within a version, so a reader ignores keys it does not
know. Version 1:

| Key | What it holds |
| --- | --- |
| `schema_version` | `1` |
| `format` | the detected format (`docx`, `pdf`, `hwp`, …, `DocumentFormat`) |
| `text` | the Markdown, as `ConversionResult.text` |
| `sections` | each page, slide or sheet: `kind` (`page`, `slide`, `sheet`, or `document` for a format without them), `index` (from 1), `text`, `title` (or null) |
| `metadata` | the document's properties (`title`, `author`, `modified`, `page_count`, …), strings |
| `warnings` | the warnings, sentences for a person |
| `warning_codes` | the code of each warning, in the same order ([Warning codes](#warning-codes)) |
| `warning_pages` | the numbers of all the pages each warning is about, in the same order; an empty list for a warning that names none |
| `exceeded` | whether the text was cut at `max_chars` |
| `char_count` | the number of characters counted against `max_chars` |
| `images` | each picture: `id`, `data` (`"<N bytes>"`, its size only), `mime_type`, `width`, `height`, `kind` (`figure`, `page`, `standalone`), `section_kind`, `section_index`, `alt`, `context`, `description`, `decorative`, `failed`, `tiles` (the size of each tile of a tall picture), `cut_short` (the model ended its answer before it was complete) |
| `refined_table_pages` | the numbers of the pages of which a vision model corrected a table (`--refine-tables`) |
| `refined_heading_pages` | the numbers of the pages on which a vision model chose other headings or levels than the rules (`--refine-headings`) |

## Exceptions

Every failure to convert a document is a subclass of `ConversionError`; branch on `code`. What is not about the document is raised as it is: a wrong argument is a `TypeError` or `ValueError` (the options are checked when they are made, the file name and the data when `convert` is called), a path `convert_file` cannot open is an `OSError`, and an `IsolatedConverter` used after `aclose()` raises `RuntimeError`. The last such case is a broken installation: a library needed to read the file that cannot be imported (a broken wheel, a binary built for another Python) raises `ImportError` with a fixed sentence on each conversion that needs it, also from `IsolatedConverter`, as `import opendockit` did when it imported every reader up front. The messages are fixed wording that can be shown to end users as is, and never contain document content or parser error text. A failed image description is a warning, not an exception.

| Exception | `code` | When |
| --- | --- | --- |
| `UnsupportedFormatError` | `unsupported_format` | A legacy .doc or .ppt that the reader in Python cannot read when LibreOffice is not installed or switched off, or any when LibreOffice is found but cannot be started; HWP 3.x, Hangul XML (.hml), single-file ODF XML, other OpenDocument kinds (drawing, formula, database), .xlsb, SVG, Word XML, PPTX saved as Strict Open XML, Outlook messages (.msg), HEIC / HEIF without the `heic` extra, and a Strict DOCX or XLSX whose content still cannot be read (the message advises saving again in the normal format), unknown binary |
| `EncryptedDocumentError` | `encrypted_document` | Password-protected PDF, Office (`.doc` / `.ppt` included), OpenDocument and HWP documents, an EPUB with DRM, a ZIP-based document (DOCX, PPTX, XLSX, HWPX, OpenDocument, EPUB) protected with a ZIP password (a protected XLS that Excel saved with its default password VelvetSweatshop is read normally), encrypted mail (S/MIME, PGP), an HWP distribution document whose body is encrypted when it has no preview either |
| `DocumentTooLargeError` | `document_too_large` | File size or decompressed size over the limit; the conversion ran out of memory, or the time or memory limit of `IsolatedConverter` was exceeded or its worker died ("too large or too complex"); a `.doc` / `.ppt` LibreOffice did not finish within 60 seconds |
| `CorruptedDocumentError` | `corrupted_document` | Empty file, broken structure, internal parser error, an image file that cannot be decoded (uploaded on its own), a `.doc` / `.ppt` LibreOffice could not convert |
| `ConversionError` | `conversion_failed` | Not a property of the document: the temporary files of a `.doc` / `.ppt` conversion could not be written or read (a full disk, a read-only temporary folder) |

```python
from opendockit import ConversionError, convert

try:
    result = convert(data, filename)
except ConversionError as exc:
    print(exc.code, str(exc))
```
