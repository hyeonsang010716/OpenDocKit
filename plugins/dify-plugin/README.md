# OpenDocKit

Read **HWP and HWPX** (Hangul) documents in Dify, along with PDF and Office files: one tool turns an uploaded file into
clean Markdown whose tables keep their rows and columns.

Dify's built-in extractors do not read HWP or HWPX, the formats most Korean public-sector and business documents are
written in. This plugin does, with no API key and no outside service.

## Features

- **HWP 5.x and HWPX**, plus PDF, DOCX, PPTX, DOC, PPT, XLSX, XLS, CSV, ODT, ODS, ODP, RTF, EPUB, HTML and EML.
- **Tables stay tables.** A value merged down several rows is repeated in each of them (up to 100 characters), so
  each row still makes sense on its own. A table that also has cells merged across columns is written as HTML with its
  `rowspan` and `colspan`.
- **Headings, lists, footnotes and equations** are kept as Markdown (`#`, `-`, `[^1]`, `$…$`).
- **One document per page, slide or sheet** in `documents`, with its number in the metadata, for chunking and
  citations.
- **Chunks that keep their table.** Set **Chunk length** and `documents` holds pieces ready to embed: each starts with
  the headings it stands under, and a piece of a long table has the table's header and the merged cells that reach into
  it, where they fit: use several hundred characters or more for documents with tables.
- **Offline and contained.** Nothing leaves your Dify. Each file is converted in a worker process of its own, limited
  to 2 GB of memory and 2 minutes, so a file built to blow up fails on its own. A runtime that cannot run worker
  processes at all converts the file in the plugin process, without those limits.

## Use it

1. Add a **File** variable to the **Start** node of a Workflow or Chatflow. HWP and HWPX are not in the **Document**
   list: under **Upload File Types**, choose **Other file types** and add `.hwp` and `.hwpx`.
2. Add the tool **OpenDocKit → Convert to Markdown** and pass it the file.
3. Use its `text` in an LLM node, or `documents` to handle each page, slide or sheet.
4. To search or embed the document, set **Chunk length** (for example 1000 characters; at least 100, and 0 turns it
   off) and use `documents`. Do not cut `text` with a splitter that counts characters: it separates the rows of a table
   from their header and merged cells, and values can end up under the wrong column.
5. To stop an answer that rests on half a document, add an **IF/ELSE** node on `partial`.

| Output | Contents |
| --- | --- |
| `text` | The whole document as Markdown |
| `documents` | One item per page, slide or sheet (one for a document without them, such as HWP or DOCX), or per chunk with a chunk length, each with `page_content` and `metadata`: `source` (the file name), `format`, the document's own fields such as `title` and `author`, `section_kind`, `section_index` and `section_title` for a page, slide or sheet, `headings`, `start` and `end` (its place in `text`) for a chunk, and `warnings` and `exceeded` when they apply |
| `warnings` | What was skipped or approximated, in plain sentences |
| `partial` | `true` when the conversion reports that text of the document is missing or may be: only the preview of a copy-protected HWP file could be read, some pages are scans, the file is damaged, or it is over a limit. `warnings` says which. What the tool never reads (hidden sheets, attachments, embedded objects and documents, pictures) and a few unreadable characters do not count: they are in `warnings` only |

No setup or credentials are needed.

## Limits

- **No OCR.** Scanned pages and images have no text to extract; the tool fails with "No text could be extracted from
  this file". A scan whose pages hold a little
  text of their own (a stamp, a typed number) gives that text only. `partial` is then `true`, except for a single scanned
  page with typed text in its middle, which looks like a cover. A picture inside a document keeps the alt text its author gave it, as `[Image: …]`.
- **Copy-protected HWP** (배포용 문서). The body is encrypted and is not decrypted: `text` holds only the preview Hangul
  saved in the file, about the first 1,000 characters, and `partial` is `true`. HWP files with a password or DRM fail.
- **HWP 3.x and older** files, which also end in `.hwp`, are not read; the tool fails with a message that asks to save
  the file again as HWP or HWPX.
- **Size.** A file of up to 50 MB is read. A document longer than 500,000 characters is cut there: `text` ends at
  the cut, `partial` is `true` and `warnings` says so.
- **Legacy `.doc` and `.ppt`** are read without their pictures, headers and footers and charts: the plugin runtime has no LibreOffice.
- **Knowledge base uploads:** Dify does not accept `.hwp` or `.hwpx` files there yet, so use the tool in Workflows and
  Chatflows.
- **Self-hosted Dify:** if the tool fails with "Invalid file URL" or a connection error, the plugin runtime cannot
  download the uploaded file from Dify. Set `FILES_URL`, or `INTERNAL_FILES_URL` for the address the plugin runtime
  uses (for example `http://api:5001` with Docker Compose), and restart.

Tested with Dify 1.19.0.

## Privacy

The file is converted inside your Dify's plugin runtime and nothing is sent anywhere else. See
[PRIVACY.md](PRIVACY.md).

## About

Built on [OpenDocKit](https://github.com/hyeonsang010716/OpenDocKit), an MIT-licensed Python library. Questions and
documents that come out wrong are welcome as [issues](https://github.com/hyeonsang010716/OpenDocKit/issues).
