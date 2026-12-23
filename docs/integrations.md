# Integrations

OpenDocKit's result can be handed straight to LangChain, to LlamaIndex, to LightRAG, to Langflow, to Dify, to Open WebUI, or to an agent through the Model Context Protocol.
Each integration is an optional extra: none of them is installed, or imported, unless you ask for it. The Langflow
component needs no extra: Langflow finds it in any OpenDocKit installed next to it.

```bash
pip install "opendockit[langchain]"     # OpenDocKitLoader, OpenDocKitParser
pip install "opendockit[llamaindex]"    # OpenDocKitReader
pip install "opendockit[lightrag]"      # the `opendockit` parser engine of LightRAG
pip install "opendockit[mcp]"           # the opendockit-mcp server
pip install "opendockit[open-webui]"    # the opendockit-open-webui document loader
```

The loaders of LangChain and LlamaIndex, the Langflow component, the Dify plugin and the Open WebUI loader cut a document
the same way and use the same metadata, so an index built with one cites the same pages as an index built with another. LightRAG is given
the whole document and cuts it itself.

## One piece per file, per page / slide / sheet, or cut for search

`mode="single"` (the default) gives one piece per file, holding the full Markdown. `mode="sections"` gives one piece per
page (PDF, multi-page TIFF), slide (PPTX, ODP, PPT) or sheet (XLSX, XLS, ODS). Formats without physical units — DOCX, HWP,
HWPX, ODT, RTF, EPUB, HTML, mail, text — are one piece in `single` and `sections` mode.

`mode="chunks"` (LangChain and LlamaIndex) gives the pieces of [`result.chunks()`](options.md#chunks-for-search), ready to
embed: each begins with the headings it stands under, and a piece of a long table has its header. They are at most
`max_length` characters (1,000 unless given), or whatever `length` counts. Do not put a text splitter after it: one that
counts characters would take the headings and table headers off again.

In `sections` mode a slide or a sheet starts with the heading the full text gives it (`## Slide 2: Goals`,
`## Sheet: Sales`), so the piece says what it is when it is read alone. A page has no marker in its text: its number is
in the metadata.

| Metadata key | Value |
| --- | --- |
| `source` | The path that was given |
| `format` | `pdf`, `docx`, `hwp`, … (detected from the content) |
| `title`, `author`, `page_count`, `slide_count`, `sheet_count`, `encoding`, … | What the document says about itself, when it does |
| `modified` | When the document says it was last changed, in ISO 8601: `2024-03-05T10:20:30+09:00`, without a zone where the document states none. Not read from RTF, HTML and mail |
| `section_kind`, `section_index`, `section_title` | In `sections` and `chunks` mode: `page` / `slide` / `sheet`, its number from 1, and its title when it has one. A page, sheet or slide without text is left out (a slide that is only a title is kept), so the numbers can have gaps |
| `headings`, `start`, `end` | In `chunks` mode: the titles of the headings it stands under, joined with ` > ` (absent when there are none), and the place of its content in the Markdown of the whole file |
| `warnings` | One line per warning the converter raised (a hidden sheet left out, a scanned page without text, …): the first 200 of a document, then one line that counts the rest. Absent when there are none |
| `exceeded` | `True` when `max_chars` stopped the conversion. Absent otherwise |

Every value is a string, an integer or a boolean, because vector stores reject anything else. The LlamaIndex reader
keeps `warnings`, `exceeded`, `headings`, `start` and `end` out of the text LlamaIndex embeds and sends to the LLM with each node, and `source` and `modified` out of
the embedded text (`excluded_embed_metadata_keys`, `excluded_llm_metadata_keys`): many warnings made the metadata longer
than a chunk.

## LangChain

```python
from opendockit.integrations.langchain import OpenDocKitLoader

docs = OpenDocKitLoader("report.hwp").load()                              # one Document
docs = OpenDocKitLoader(["a.pdf", "b.xlsx"], mode="sections").load()      # one per page and per sheet
docs = OpenDocKitLoader("report.hwp", mode="chunks", max_length=800).load()   # cut for search, ready to embed
```

`lazy_load()` converts each file only when it is reached. For bytes that are not on disk, or with LangChain's blob
loaders, use the parser:

```python
from langchain_core.document_loaders import Blob
from opendockit.integrations.langchain import OpenDocKitParser

docs = OpenDocKitParser(mode="sections").parse(Blob.from_data(data, path="upload.pptx"))
```

## LlamaIndex

```python
from llama_index.core import SimpleDirectoryReader
from opendockit.integrations.llama_index import OpenDocKitReader

reader = OpenDocKitReader(mode="sections")
docs = reader.load_data("report.hwp")

# or by extension, for a whole folder
extensions = [".hwp", ".hwpx", ".pdf", ".docx", ".pptx", ".xlsx"]
docs = SimpleDirectoryReader("inbox", file_extractor=dict.fromkeys(extensions, reader)).load_data()
```

## LightRAG

[LightRAG](https://github.com/HKUDS/LightRAG) finds parser engines that other packages bring. With OpenDocKit installed
next to it, an engine named `opendockit` is there when LightRAG starts; no code is needed. A routing rule says which
documents it reads:

```bash
pip install "opendockit[lightrag]"
export LIGHTRAG_PARSER="hwp:opendockit,hwpx:opendockit,doc:opendockit,ppt:opendockit,xls:opendockit"
```

With that rule LightRAG accepts Hangul documents and the old Office formats, which its local engines do not read, and
everything else goes where it went before. Add `pdf:opendockit`, `docx:opendockit` and so on to have those converted
to Markdown with their tables and headings as well. One document can also be sent by a hint in its name
(`report.[opendockit].pdf`) or by `parse_engine="opendockit"` in an upload.

The engine reads PDF, DOCX, PPTX, XLSX, HWP, HWPX, DOC, PPT, XLS, ODT, ODS, ODP, RTF, EPUB, HTML, MHTML, mail (`.eml`),
CSV and TSV. It stores the whole document as Markdown, without page markers. A scan, or a file that holds only pictures (without alternative text), has no text to store, so LightRAG
marks it failed with a sentence that says so; send scans to an engine that reads images. What the converter skipped or
approximated is kept with the document (`parse_warnings`). `.doc` and `.ppt` are read without LibreOffice (text, tables, headings, notes, pictures); with LibreOffice on the machine they go through it.

The engine takes no options. It stores a document of up to 10,000,000 characters whole; a longer one is marked failed,
not stored in part. It converts in a thread of LightRAG's process, as LightRAG's own local engines do, so the memory
and time limits of `IsolatedConverter` ([server.md](server.md)) do not apply to it: send it documents from people you
trust.

Used as a library, without its server, LightRAG loads the engines of other packages when asked to:

```python
from lightrag.parser.plugins import load_third_party_parsers

load_third_party_parsers()
```

## Langflow

[Langflow](https://github.com/langflow-ai/langflow) 1.13 and later find extensions in the packages installed next to
them. Installed into the environment Langflow runs in, OpenDocKit adds an **OpenDocKit** component to the palette, in a
bundle of its own; no extra and no code are needed:

```bash
pip install opendockit        # in Langflow's environment, then restart Langflow
```

Install it plain: the `mcp` extra needs MCP 2, and Langflow holds MCP below 2.

Langflow's own File component reads DOCX without Docling but needs Docling for PPTX and XLSX, and takes no HWP, HWPX,
DOC, PPT, ODT, RTF, EPUB or mail at all. The OpenDocKit component takes all of them, with PDF, HTML, CSV and text, and
needs no model and no outside service. It has Langflow's file inputs (upload, a server file path from another
component, archives of files) and one more, **Rows**: one row per file, or one per page, slide or sheet with the
metadata above (`source` is the file's name, and `file_path` the path Langflow gave). Its outputs are **Raw Content**,
the Markdown of all the files as one message, and **Files**, a table with a row per file or per section for a vector
store. Every row of a run has the same keys: where a document has no value for one (a DOCX among slides has no
`section_index`), it is empty — `""`, `0` or `False`, by the type the key has in the other rows.

Each file is converted in a worker process of its own (`IsolatedConverter`, [server.md](server.md)): a file built to
expand to gigabytes or to run for minutes ends its worker, not Langflow. The first file starts the process that starts
the workers, and it stays with Langflow (about 100 MB on macOS). A file is read up to 10,000,000 characters (a longer
one is cut, logged and marked `exceeded`); its pictures keep their placeholders and alt text. A file that cannot be
read or converted, or holds no text (a scan), fails the component with a fixed sentence after the file's name, which
never quotes the document or names a path on the server; with **Silent Errors** on, it is left out and the other files
go on. Which files may be read is Langflow's to decide: the component reads only what Langflow's own checks let through,
from its local storage or S3, and a file Langflow refuses stops the run whatever Silent Errors says.

Each run that converts at the same time has a worker of its own, of at most 2 GB: plan the memory of a server for as
many as run at once. Langflow keeps loading files when a run is cancelled, so the files of a cancelled run are still
converted, as its own File component still reads them.

Langflow 1.12 reports the bundle as failing to import (it lacks an API the component uses) and runs without it.

## Options and errors

The LangChain loader and parser and the LlamaIndex reader take `options=ConvertOptions(...)` ([options.md](options.md)) — `max_chars`, `keep_links`, `include_speaker_notes`
and the rest work as they do for `convert`. Without options a file is read up to 10,000,000 characters (a document cut by `max_chars` has
`exceeded` in its metadata and is logged) and the pictures of a file are not decoded where its text does not need them (a PDF's still are). A file that cannot be converted raises the same `ConversionError` subclasses
`convert_file` raises; the adapters skip nothing silently. (`SimpleDirectoryReader` itself prints and skips a file that
fails unless you pass `raise_on_error=True`.) A file that converts but has no text to hand on — a scanned PDF, an empty
workbook, a picture file, a sheet of pictures only — gives no document, and a warning naming the file is logged on the `opendockit.integrations` logger. Conversion is offline: pictures stay `[Image]` placeholders, and the tables and headings of a PDF are the rules'. To have
pictures described or a PDF corrected by a vision model ([images.md](images.md), [refine.md](refine.md)), convert with `aconvert`
yourself and give the result to `to_documents`, which makes the documents the loader would:

```python
from opendockit import OpenAIRefiner, aconvert
from opendockit.integrations.langchain import to_documents   # or opendockit.integrations.llama_index

result = await aconvert(data, "report.pdf", refiner=OpenAIRefiner())
docs = to_documents(result, "report.pdf", mode="chunks")
```

When the files come from the public, convert them through `IsolatedConverter` ([server.md](server.md)) instead of
calling a loader in your server process.

## MCP server

`opendockit-mcp` lets an agent — Claude Desktop, Claude Code, Cursor, or anything else that speaks the
[Model Context Protocol](https://modelcontextprotocol.io) — read local documents as Markdown.

```json
{
  "mcpServers": {
    "opendockit": {
      "command": "uvx",
      "args": ["--no-build-package", "cryptography", "opendockit-mcp", "--root", "/path/to/documents"]
    }
  }
}
```

`opendockit-mcp` on PyPI is a launcher without code: it installs `opendockit[mcp]` at the same version, so that the
server can be started by its name. With `opendockit[mcp]` installed, the command is simply `opendockit-mcp`. The server
is listed in the [MCP Registry](https://registry.modelcontextprotocol.io) as `io.github.hyeonsang010716/opendockit`.

| Tool | What it returns |
| --- | --- |
| `convert_document(path, sections=None, max_chars=100000, start=0)` | The Markdown of the file, or of some of its pages / slides / sheets: `sections="3"` or `"2-5"`, the numbers `document_outline` shows. `start` is the character to begin at, to read on where an answer was cut. Warnings follow the text |
| `document_outline(path)` | Format, title, size, and the list of pages / slides / sheets with their titles and lengths — no text. For a document without these (HWP, HWPX, DOCX, EPUB, …) its headings, each with the `start` and the length to read it with. The list stops at the server's `--max-chars` and counts the rest |

- **The answer is bounded.** One call returns at most `max_chars` characters of the document (100,000 unless the agent
  asks for more or the server is started with `--max-chars`), followed by a short note and the converter's warnings when
  there are any (the first 20, the rest counted). A longer document is cut there, and the note tells the agent to read the outline and ask for `sections` — or, for a
  document without pages, slides or sheets (a DOCX, an HTML page) and for a page or sheet that is too long by itself, to
  call again with the `start` it names. The parts put together are the whole text.
- **Which files it may read.** Without `--root`, any file the user running the server can read. With `--root DIR`
  (repeatable; or the `OPENDOCKIT_MCP_ROOTS` environment variable, separated like `PATH`) only files under those
  folders; symbolic links are followed before the check, and an empty value is an error rather than "everything". Give it the folders the agent is meant to see.
  On Windows a file on a network share (`\\server\share\…`) is read only when that share, or a folder on it, is a
  `--root` — with other roots and without any — and a device path (`\\.\…`) never: looking a share up signs in to
  its host with your Windows credentials, so a path an agent was talked into must not reach it. A mapped drive letter
  is an ordinary folder.
- **One file cannot take the server down.** Every conversion runs in a disposable worker process that is ended after
  2 minutes or when it passes 2 GB of memory (on macOS the memory is looked at every 50 ms, so the limit is laxer).
- **Read-only.** Both tools are marked read-only for the client, and neither writes anything.
- **The text of a document is data.** A document can contain sentences addressed to the agent. The server returns what
  the file says; whether the agent acts on it is the agent's and the client's business, so let it read only the folders
  you would hand it yourself.
- **Offline.** No vision model and nothing fetched: a picture stays a placeholder and a scanned page comes back empty, with a warning.
  Legacy `.doc` / `.ppt` are read without LibreOffice (text, tables, headings, notes, pictures); with LibreOffice on the machine they go through it.

### Hermes Agent plugin

[`plugins/hermes-plugin/`](../plugins/hermes-plugin) packages the same server for [Hermes Agent](https://github.com/NousResearch/hermes-agent)
as a portable Agent Plugins v1 package: the server declaration (`mcp.json`, pinned to one OpenDocKit release) and a skill
that teaches the agent to read the outline first and long documents by `sections`. It is listed in the
[Hermes plugin catalog](https://github.com/NousResearch/hermes-agent/blob/main/plugin-catalog/opendockit.yaml), which installs the commit the entry pins:

```bash
hermes plugins install opendockit
hermes plugins enable opendockit
```

A commit newer than the catalog's installs from this repository: `hermes plugins install hyeonsang010716/OpenDocKit#plugins/hermes-plugin`.

The server is started without `--root`; set `OPENDOCKIT_MCP_ROOTS` in the shell or in the Hermes profile's `.env` to
restrict it. What the plugin does on the machine is listed in its [README](../plugins/hermes-plugin/README.md).

### Claude Code plugin

[`plugins/claude-plugin/`](../plugins/claude-plugin) packages the same server for [Claude Code](https://code.claude.com): the server
declaration (`.mcp.json`, pinned to the release and date the Hermes plugin pins) and a skill that sends Claude to it for
the formats its Read tool cannot open and for long PDFs, outline first. This repository is its marketplace
([`.claude-plugin/marketplace.json`](../.claude-plugin/marketplace.json)):

```text
/plugin install opendockit --marketplace hyeonsang010716/OpenDocKit
```

On Claude Code older than 2.1.275, `/plugin marketplace add hyeonsang010716/OpenDocKit` first, then
`/plugin install opendockit@opendockit`. The tools are `mcp__plugin_opendockit_opendockit__document_outline` and
`…__convert_document`. The server inherits Claude Code's environment, so `OPENDOCKIT_MCP_ROOTS` exported in the shell
restricts it. Details: its [README](../plugins/claude-plugin/README.md).

## OpenClaw skill

[`plugins/openclaw-plugin/`](../plugins/openclaw-plugin) is a skill for [OpenClaw](https://github.com/openclaw/openclaw),
published on [ClawHub](https://clawhub.ai/hyeonsang010716/opendockit). It needs no MCP server: the skill tells the agent to
run the `opendockit` command (`--count` first, a long document written once with `-o` and read in parts), and its
header has OpenClaw install that command with `uv tool install opendockit==X.Y.Z`:

```bash
openclaw skills install @hyeonsang010716/opendockit
```

Details: its [README](../plugins/openclaw-plugin/README.md).

## Dify plugin

[`plugins/dify-plugin/`](../plugins/dify-plugin) is a tool plugin for [Dify](https://github.com/langgenius/dify) and its
Marketplace. Its one tool, **Convert to Markdown**, takes a file from a Workflow or Chatflow and returns the Markdown
(`text`), one document per page, slide or sheet with the metadata above (`documents`), the `warnings`, and `partial`:
true when the conversion reports that text of the document is missing or may be. With a **Chunk length**, `documents` holds the pieces of
`mode="chunks"` instead. Dify reads no HWP or HWPX by itself; to accept them, a file input needs **Other file types** with `.hwp` and `.hwpx`.

Each file is converted in a worker process of its own (`IsolatedConverter`), since every plugin of a Dify shares one
runtime. Dify does not accept `.hwp` or `.hwpx` uploads into a knowledge base yet, so the plugin serves Workflows and
Chatflows. It is on the [Dify Marketplace](https://marketplace.dify.ai/plugin/hyeonsang010716/opendockit): in Dify, open **Plugins** and install OpenDocKit from the Marketplace. Its
[README](../plugins/dify-plugin/README.md) is the page shown there.

## Open WebUI document loader

`opendockit-open-webui` is a document loader for [Open WebUI](https://github.com/open-webui/open-webui): its
**External** content extraction engine sends every uploaded file to it, and indexes what comes back — one document per
page, slide or sheet with the metadata above, a PDF page also with `page`, so a citation says "page 3" and opens the
PDF there. Open WebUI's own loaders read no HWP or HWPX, and its slim image reads only text formats without an
external one.

```bash
pip install "opendockit[open-webui]"
export OPENDOCKIT_OPEN_WEBUI_API_KEY=$(openssl rand -hex 32)
opendockit-open-webui                  # http://127.0.0.1:8765; --host 0.0.0.0 to be reached from a container
```

In Open WebUI, **Admin Settings → Documents**: set **Content Extraction Engine** to **External**, the URL to the
loader (`http://host.docker.internal:8765` when Open WebUI runs in Docker on the same machine) and the API key to the
same key. Open WebUI calls a loader only when a key is set, and falls back to its own loaders without a word when it
is not. The same settings as environment variables of Open WebUI:

```bash
CONTENT_EXTRACTION_ENGINE=external
EXTERNAL_DOCUMENT_LOADER_URL=http://opendockit:8765
EXTERNAL_DOCUMENT_LOADER_API_KEY=<the same key>
CONTENT_EXTRACTION_SUPPORTED_MEDIA_MIME_TYPES=       # empty: pictures and videos are not sent to the loader
```

Set `CONTENT_EXTRACTION_SUPPORTED_MEDIA_MIME_TYPES` to empty, not just leave it out: unset, Open WebUI sends pictures
and videos to an External engine, and a video upload then fails ("This binary file format is not supported.") where
Open WebUI's own engines keep it for the model. Set empty, both are handled as with its own engines (checked on
v0.13.3). In the settings page an unset value looks the same as an empty one, so set it in the environment.

Next to Open WebUI in Docker Compose, with nothing to build:

```yaml
  opendockit:
    image: ghcr.io/astral-sh/uv:python3.12-bookworm-slim
    command: uvx --from "opendockit[open-webui]>=0.3.12" opendockit-open-webui --host 0.0.0.0
    environment:
      OPENDOCKIT_OPEN_WEBUI_API_KEY: ${OPENDOCKIT_OPEN_WEBUI_API_KEY}
```

The first release with the loader is 0.3.12; pin the version you have tested (`==`) in production.

- Each file is converted offline in a worker process of its own, ended after 2 minutes or at 2 GB; `--workers` files at once (2), `--queue` more waiting (16), and a file past that is refused with 503 at once.
- Pictures keep their placeholders, alt text included; nothing is sent to a vision model, so a scanned PDF fails with
  "No text could be extracted from this file." Legacy `.doc` and `.ppt` are read without LibreOffice (text, tables, headings, notes, pictures); with LibreOffice in the loader's image they go through it.
- Every failure is a fixed sentence Open WebUI shows to the user (`The file is too large (maximum 50MB).`, `The Office
  document is password-protected. …`), and the loader's log names no file.
- A file over 50 MB is refused (`--max-file-mb`; every file waiting in the queue is held in memory), and so is a document
  over 10,000,000 characters (`--max-chars`, `0` for no limit) — refused, not cut, since Open WebUI has no way to show
  that only its beginning was indexed. A 237-page court opinion is 500,000 characters and converts in about 12 seconds.
- The key comes from the environment only, never the command line, and is at least 16 characters. The loader listens on
  `127.0.0.1` unless told otherwise; put it on a network only Open WebUI can reach.

Design notes: [decisions/integrations.md](decisions/integrations.md).
