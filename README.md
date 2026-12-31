<h1 align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/hyeonsang010716/OpenDocKit/main/docs/assets/banner-dark.png">
    <img src="https://raw.githubusercontent.com/hyeonsang010716/OpenDocKit/main/docs/assets/banner-light.png" alt="OpenDocKit" width="880">
  </picture>
</h1>

<p align="center">
  <b>Turn any document into clean, LLM-ready Markdown.</b><br>
  PDF · DOCX · PPTX · XLSX · HWP/HWPX · ODF · RTF · EPUB · HTML · email · images<br>
  One Python function. No GPU, no model to download, MIT licensed.<br>
  Pictures and scans read by OpenAI, Claude or Gemini · LangChain · LlamaIndex · LightRAG · Langflow · MCP · Dify · Open WebUI
</p>

<p align="center">
  <a href="https://pypi.org/project/opendockit/"><img alt="PyPI" src="https://img.shields.io/pypi/v/opendockit"></a>
  <a href="https://pypi.org/project/opendockit/"><img alt="Python" src="https://img.shields.io/pypi/pyversions/opendockit"></a>
  <a href="https://github.com/hyeonsang010716/OpenDocKit/actions/workflows/ci.yml"><img alt="CI" src="https://github.com/hyeonsang010716/OpenDocKit/actions/workflows/ci.yml/badge.svg"></a>
  <a href="https://github.com/hyeonsang010716/OpenDocKit/blob/main/LICENSE"><img alt="License: MIT" src="https://img.shields.io/badge/license-MIT-blue"></a>
  <a href="https://github.com/NousResearch/hermes-agent/blob/main/plugin-catalog/opendockit.yaml"><img alt="Hermes Agent plugin catalog" src="https://img.shields.io/badge/Hermes%20Agent-plugin%20catalog-6e56cf"></a>
  <a href="https://clawhub.ai/hyeonsang010716/opendockit"><img alt="ClawHub" src="https://img.shields.io/badge/ClawHub-skill-e8590c"></a>
  <a href="https://marketplace.dify.ai/plugin/hyeonsang010716/opendockit"><img alt="Dify Marketplace" src="https://img.shields.io/badge/Dify-Marketplace-155eef"></a>
</p>

<p align="center">
  <b>English</b> ·
  <a href="https://github.com/hyeonsang010716/OpenDocKit/blob/main/README.ko.md">한국어</a> ·
  <a href="https://github.com/hyeonsang010716/OpenDocKit/blob/main/README.zh-CN.md">简体中文</a> ·
  <a href="https://github.com/hyeonsang010716/OpenDocKit/blob/main/README.ja.md">日本語</a>
</p>

---

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/hyeonsang010716/OpenDocKit/main/docs/assets/demo-dark.gif">
    <img src="https://raw.githubusercontent.com/hyeonsang010716/OpenDocKit/main/docs/assets/demo-light.gif" alt="A Korean HWP report, an Excel sheet and a PDF page turn into Markdown: merged cells are repeated per row, numbers appear as the sheet shows them, and a table without borders is still a table" width="880">
  </picture>
</p>

<p align="center">
  <b><a href="https://huggingface.co/spaces/hyeonsang010716/OpenDocKit">Try it in your browser →</a></b><br>
  No install, and your files never leave your computer.
</p>

```python
from opendockit import convert_file

result = convert_file("quarterly-report.hwp")

result.text        # Markdown: headings, tables, lists, footnotes, LaTeX equations
result.sections    # per page / slide / sheet — for chunking and citations ("page 3")
result.warnings    # what was skipped or approximated, in plain sentences
```

## Why OpenDocKit

Most converters handle the happy path. OpenDocKit is built for the files people actually upload.

- **Structure is kept.** Merged table cells, multi-column PDFs, borderless tables, nested lists, footnotes,
  speaker notes, native charts as data tables, SmartArt as nested lists, Word / PowerPoint / Hancom equations (also Equation Editor
  3.0 and MathType objects) as LaTeX, links and bold / italic as Markdown.
- **First-class Korean documents.** A from-scratch HWP 5.x parser, HWPX, CP949 detection, NFC normalization, and the
  form-heavy tables Korean offices produce. Most general-purpose converters cannot read these at all.
- **Detects by content, not extension.** An HTML table saved as `.xls`, a CSV with a title block, an MHTML page named
  `.doc`: each is read as what it really is, and a warning tells you.
- **Safe on untrusted uploads.** Zip bombs, runaway merged-cell counts, recursive PDF objects and multi-gigabyte images
  are bounded. `IsolatedConverter` runs every file in a disposable worker process with memory and time limits.
- **Pictures read by the model you choose.** Pictures, charts and scanned pages are extracted and filtered. Plug in
  OpenAI, Claude or Gemini and each one is described, or only transcribed, right where it appeared in the document.
- **A hard character budget.** `max_chars` *stops* work instead of truncating afterwards, so a file that will be
  rejected anyway costs neither parsing time nor vision-model calls.
- **At home in Python.** One `pip install` and one function. There are loaders for LangChain, LlamaIndex and
  LightRAG, a Langflow component, an MCP server for agents, a document loader for Open WebUI, plugins for Dify, Hermes Agent and Claude
  Code, and a skill for OpenClaw.
- **Permissive by default.** MIT licensed; everything a plain `pip install opendockit` brings in is MIT / BSD /
  Apache-style (no PyMuPDF, no pyhwp), with no ML models and no GPU. The only copyleft code is behind the opt-in
  `heic` extra.

The numbers behind these claims, and the places where OpenDocKit loses, are in [How it compares](#how-it-compares).

## Installation

```bash
pip install opendockit                # conversion only — never touches the network
pip install "opendockit[openai]"      # + image description with a vision model (OpenAI)
pip install "opendockit[anthropic]"   # + the same with Anthropic's Claude
pip install "opendockit[gemini]"      # + the same with Google's Gemini
pip install "opendockit[heic]"        # + HEIC/HEIF images (pulls in GPL/LGPL-licensed codec libraries)
pip install "opendockit[langchain]"   # + LangChain loader
pip install "opendockit[llamaindex]"  # + LlamaIndex reader
pip install "opendockit[lightrag]"    # + LightRAG parser engine
pip install "opendockit[mcp]"         # + MCP server for agents
pip install "opendockit[open-webui]"  # + document loader for Open WebUI
```

Requires Python 3.11.5 or newer on Linux, macOS or Windows. On Windows a malformed HTML page or mail body over 256 K
characters, or one nested very deeply, is read by an older parser and may lose content, with a warning
([why](https://github.com/hyeonsang010716/OpenDocKit/blob/main/docs/limitations.md#platforms)).

On Windows on Arm with an Arm64 Python, with a 32-bit Python on Windows and on an Intel Mac, install with
`pip install --prefer-binary opendockit`. The newest releases of cryptography, which the PDF reader needs, have no wheel
for these, and pip would build it from source, which needs Rust and a C toolchain
([details](https://github.com/hyeonsang010716/OpenDocKit/blob/main/docs/limitations.md#platforms)).

Optional: install [LibreOffice](https://www.libreoffice.org/) (`brew install --cask libreoffice`, `apt install libreoffice`,
`winget install TheDocumentFoundation.LibreOffice`) to read legacy `.doc` and `.ppt` files with their
headers and footers and charts. Every other format, and the text, tables, headings, lists, notes, emphasis and pictures of
a `.doc` or `.ppt`, are read by OpenDocKit itself.

## Quick start

### Convert

```python
from opendockit import convert, convert_file

result = convert_file("report.pdf")              # from a path
result = convert(data, "report.pdf")             # from bytes (the filename is only a hint)

print(result.text)
print(result.char_count, result.exceeded)        # size of the output, and whether the limit stopped it
```

`convert` is synchronous, offline and deterministic (the one exception: with LibreOffice installed, `.doc` and `.ppt`
start a local LibreOffice process). Pictures are collected in `result.images` and the text keeps an
`[Image]` placeholder where each one was.

### Cut it for search

```python
for chunk in result.chunks(1000):                # pieces of at most 1,000 characters
    print(chunk.path, chunk.text)                # the headings it stands under; a piece of a table has the table's header

for item in result.outline():                    # the headings and tables, and where each is in result.text
    print(item.kind, item.level, item.title)
```

A piece never runs over a page, a slide or a sheet, and names the one it is on. See [docs/options.md](https://github.com/hyeonsang010716/OpenDocKit/blob/main/docs/options.md#chunks-for-search).

### Describe images with a vision model

```python
from opendockit import AnthropicImageDescriber, GeminiImageDescriber, OpenAIImageDescriber, aconvert

result = await aconvert(data, "report.pdf", describer=OpenAIImageDescriber())      # reads OPENAI_API_KEY
result = await aconvert(data, "report.pdf", describer=AnthropicImageDescriber())   # reads ANTHROPIC_API_KEY
result = await aconvert(data, "report.pdf", describer=GeminiImageDescriber())      # reads GEMINI_API_KEY
```

Charts become data tables, diagrams become lists, scanned pages are transcribed, and decorative images are dropped.
The three do the same work with GPT, Claude and Gemini; install the extra of the one you use, and
`image_describer("gemini")` picks one by name. With `transcribe=True` any of them reads only the text in a picture,
with no summary added.
`OpenAIImageDescriber(model)` accepts any LangChain chat model, and anything with an
`async describe(image) -> str` method works as a describer. See [docs/images.md](https://github.com/hyeonsang010716/OpenDocKit/blob/main/docs/images.md).

### Correct the tables and headings of a PDF with a vision model

Tables set without lines, and headings that look like their text, are the hardest parts of a PDF for rules. If you ask for it, a vision model
looks at each page and puts them right:

```python
from opendockit import OpenAIRefiner, aconvert

result = await aconvert(data, "report.pdf", refiner=OpenAIRefiner())   # or AnthropicRefiner, GeminiRefiner
```

The model only arranges the text of the page and says which lines are headings. A correction that loses, adds or changes a word or a number is
thrown away. It costs one call for each page with text and one for the document, and the pages are sent to the provider. On 244 PDFs from the web and Korean
offices it was not made from, the headings found (F1) went from 0.68 to 0.88 and from 0.71 to 0.85, and the tables of the web PDFs (TEDS) from 0.72 to 0.85.
See [docs/refine.md](https://github.com/hyeonsang010716/OpenDocKit/blob/main/docs/refine.md).

### Serve it

```python
from opendockit import ConversionError, IsolatedConverter

async with IsolatedConverter(workers=2) as converter:      # 2 GB and 2 minutes per file by default
    try:
        result = await converter.convert(data, filename)
    except ConversionError as exc:
        print(exc.code, exc)                               # stable code + a message safe to show users
```

One bad file ends one worker; your server and the next upload carry on. A worker does not run your script's main
module; `if __name__ == "__main__":` around this code is still the safe habit. See [docs/server.md](https://github.com/hyeonsang010716/OpenDocKit/blob/main/docs/server.md).

### Command line

```bash
opendockit report.pdf                 # Markdown on stdout, warnings on stderr
opendockit report.pdf --json          # sections, metadata, warnings, images
opendockit report.pdf --count         # just the character count
opendockit report.pdf -o report.md    # write it to a file instead (UTF-8; use it in Windows PowerShell)
opendockit documents/ -o results/     # every document of a folder, each to a file there; what fails is listed at the end
opendockit report.pdf --max-chars none --no-images   # options of the conversion (opendockit --help, docs/options.md)
opendockit scan.pdf --describe        # describe images with a vision model (uses OPENAI_API_KEY)
opendockit scan.pdf --describe --provider gemini   # or anthropic: Gemini (GEMINI_API_KEY), Claude (ANTHROPIC_API_KEY)
opendockit scan.pdf --transcribe      # only the text in the images, no description (takes --provider too)
opendockit report.pdf --refine-tables --refine-headings   # a vision model corrects the tables and headings of a PDF
```

### LangChain, LlamaIndex and MCP

```python
from opendockit.integrations.langchain import OpenDocKitLoader
from opendockit.integrations.llama_index import OpenDocKitReader

docs = OpenDocKitLoader("report.pdf", mode="sections").load()       # one Document per page / slide / sheet
docs = OpenDocKitReader(mode="sections").load_data("report.pdf")
docs = OpenDocKitLoader("report.pdf", mode="chunks").load()         # cut for search: each piece with its headings, tables with their header
```

```bash
opendockit-mcp --root ~/Documents     # MCP server: Claude, Cursor and other agents read your documents as Markdown
```

To let the client start the server itself, with nothing installed beforehand, add it to the client's MCP settings:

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

With `mode="sections"` each page, slide or sheet is its own Document, with its number in the metadata for citations. With `mode="chunks"` the pieces are ready to embed: at most 1,000 characters unless you say otherwise, each under its headings ([how they are cut](https://github.com/hyeonsang010716/OpenDocKit/blob/main/docs/options.md#chunks-for-search); `result.chunks()` gives the same without a framework). See [docs/integrations.md](https://github.com/hyeonsang010716/OpenDocKit/blob/main/docs/integrations.md).

[![hyeonsang010716/OpenDocKit MCP server](https://glama.ai/mcp/servers/hyeonsang010716/OpenDocKit/badges/score.svg)](https://glama.ai/mcp/servers/hyeonsang010716/OpenDocKit)

### LightRAG

[LightRAG](https://github.com/HKUDS/LightRAG) finds the parser engine `opendockit` by itself once both are installed;
no code is needed. A routing rule says which documents it reads:

```bash
pip install "opendockit[lightrag]"
export LIGHTRAG_PARSER="hwp:opendockit,hwpx:opendockit,doc:opendockit,ppt:opendockit,xls:opendockit"
```

With that rule LightRAG accepts Hangul documents and the old Office formats, which its local engines do not read. Add
`pdf:opendockit` or `docx:opendockit` to have those arrive as Markdown with their tables and headings. See
[docs/integrations.md](https://github.com/hyeonsang010716/OpenDocKit/blob/main/docs/integrations.md#lightrag).

### Langflow

Installed next to [Langflow](https://github.com/langflow-ai/langflow) 1.13 or later, OpenDocKit adds an **OpenDocKit**
component to its palette; no extra and no code are needed:

```bash
pip install opendockit
```

It reads HWP, HWPX, DOC, PPT, ODT, RTF, EPUB and mail, which Langflow's File component does not take, and PPTX and XLSX
without Docling, each file in a worker process of its own. See
[docs/integrations.md](https://github.com/hyeonsang010716/OpenDocKit/blob/main/docs/integrations.md#langflow).

### Hermes Agent

OpenDocKit is listed in the [Hermes Agent plugin catalog](https://github.com/NousResearch/hermes-agent/tree/main/plugin-catalog), where every plugin is reviewed by the Hermes
maintainers and pinned to one commit:

```bash
hermes plugins install opendockit
hermes plugins enable opendockit
```

Then ask Hermes about a file on your machine in a new session. It reads a long document by page, slide or sheet, sends
nothing anywhere and needs no API key. What the plugin runs, and how to limit the folders it may read:
[plugins/hermes-plugin/README.md](https://github.com/hyeonsang010716/OpenDocKit/blob/main/plugins/hermes-plugin/README.md).

### Claude Code

Install the plugin from this repository, which is its marketplace:

```text
/plugin install opendockit --marketplace hyeonsang010716/OpenDocKit
```

Then ask Claude about a document on your machine. It reads Word, PowerPoint, Excel and HWP/HWPX files, which its Read
tool cannot open, and long PDFs by page. What the plugin runs, and how to limit the folders it may read:
[plugins/claude-plugin/README.md](https://github.com/hyeonsang010716/OpenDocKit/blob/main/plugins/claude-plugin/README.md).

### OpenClaw

OpenDocKit is a skill on [ClawHub](https://clawhub.ai/hyeonsang010716/opendockit), OpenClaw's skill registry, where every release is scanned before it is
listed:

```bash
openclaw skills install @hyeonsang010716/opendockit
```

The skill needs the `opendockit` command: `openclaw skills info opendockit` shows its install, `uv tool install
opendockit==0.4.5`. Then ask the agent about a file on your machine in a new session: it runs the command, reads a long document in parts and needs no API key. What the skill runs:
[plugins/openclaw-plugin/README.md](https://github.com/hyeonsang010716/OpenDocKit/blob/main/plugins/openclaw-plugin/README.md).

### Dify

OpenDocKit is on the [Dify Marketplace](https://marketplace.dify.ai/plugin/hyeonsang010716/opendockit), reviewed by the Dify maintainers. In your Dify, open **Plugins**, find
OpenDocKit in the Marketplace and install it. Then, in a Workflow or Chatflow:

1. Add a **File** variable to the **Start** node. For HWP and HWPX, choose **Other file types** and add `.hwp` and
   `.hwpx`.
2. Add the tool **OpenDocKit → Convert to Markdown** and pass it the file.
3. Use its `text` in an LLM node, or `documents` for one item per page, slide or sheet.

Dify reads no HWP or HWPX by itself. The file is converted inside your Dify, in a worker process with memory and time
limits, with no API key and nothing sent anywhere else. Outputs and limits:
[plugins/dify-plugin/README.md](https://github.com/hyeonsang010716/OpenDocKit/blob/main/plugins/dify-plugin/README.md).

### Open WebUI

`opendockit-open-webui` is a document loader for Open WebUI's **External** content extraction engine. Open WebUI sends
it every uploaded file and indexes one document per page, slide or sheet; a citation from a PDF names and opens the
right page. Open WebUI reads no HWP or HWPX by itself.

```bash
pip install "opendockit[open-webui]"
export OPENDOCKIT_OPEN_WEBUI_API_KEY=$(openssl rand -hex 32)
opendockit-open-webui --host 0.0.0.0     # then in Open WebUI: Documents → External, this URL and the same key
```

In **Admin Settings → Documents**, set **Content Extraction Engine** to **External**, the loader's URL and the same API
key. Each file is converted offline in a worker process with memory and time limits. Docker Compose, limits and errors:
[docs/integrations.md](https://github.com/hyeonsang010716/OpenDocKit/blob/main/docs/integrations.md#open-webui-document-loader).

## Supported formats

| Format | Sections | Highlights |
| --- | --- | --- |
| PDF | page | reading order across columns and in Japanese vertical writing, ruled and borderless tables, form field values, headings from font size and weight, LaTeX formulas, repeated header/footer removal, footnotes linked where the page proves them, scanned pages via vision model |
| DOCX | document | heading styles, list numbering, merged cells, charts → tables, SmartArt, footnotes/endnotes, equations → LaTeX, comments |
| PPTX | slide | on-screen order, bullet levels, tables, charts → tables, SmartArt, equations, speaker notes |
| XLSX · XLS · Excel 2003 XML · CSV | sheet | several tables per sheet, merged cells, number and date formats, charts, cell comments |
| HWP · HWPX | document | outline headings, numbering, merged cells, captions, footnotes, equations → LaTeX |
| ODT · ODS · ODP | document / sheet / slide | read directly from the package: headings, lists, merged cells, charts, formulas → LaTeX, speaker notes |
| RTF | document | built-in parser: legacy code pages (CP949), tables with merged cells, lists, footnotes, pictures |
| EPUB | document | chapters in reading order, pictures stored in the book, metadata |
| DOC · PPT | document / slide | converted through LibreOffice when it is installed, then read like DOCX / PPTX; without it, both are read in Python (text, tables, headings, lists, notes, emphasis, pictures) |
| HTML · MHTML | document | tables with rowspan/colspan, layout tables unwrapped, MathML → LaTeX, hidden elements removed |
| Email (`.eml`, mbox) | document | headers, HTML or plain body, forwarded messages, calendar invites |
| TXT · Markdown | document | encoding detection (UTF-8, CP949, Shift_JIS, UTF-16, Windows-1252) |
| Images | document / page | JPEG, PNG, WebP, GIF, BMP, TIFF, AVIF, and HEIC with the `heic` extra — described by a vision model |

The headers and footers and charts of legacy `.doc` and `.ppt` files need LibreOffice installed; everything else is read by
OpenDocKit itself. The full list of
what each format restores is in [docs/formats.md](https://github.com/hyeonsang010716/OpenDocKit/blob/main/docs/formats.md); what it cannot do is in
[docs/limitations.md](https://github.com/hyeonsang010716/OpenDocKit/blob/main/docs/limitations.md).

## How it compares

Seven converters, the same files, standard GitHub runners: 4 cores, no GPU, no API key. In short:

- **Every format, read well.** OpenDocKit is the only tool that scores 0.95 or above in all five formats tested.
- **Level with the best on PDFs nobody could prepare for**, and the only one of the top three that ships no model.
- **Small and hard to break.** 105 MB installed, and no crash or hang on 113 attack files.

Where it loses is listed below too, with the numbers. The [full report](https://github.com/hyeonsang010716/OpenDocKit/blob/main/benchmarks/README.md) has the
method, every raw result and the way to rerun it.

|  | OpenDocKit | MarkItDown | Kreuzberg | Unstructured | Docling | kordoc | DocVortex |
| --- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **Reach** | | | | | | | |
| Formats read, of 31 | **26** | 19 | 22 | 24 | 22 | 11 | 16 |
| HWP and HWPX | ✅ | ❌ | ❌ | ❌ | ❌ | ✅ | ❌ |
| **Quality** | | | | | | | |
| Office and web formats at 0.95 or above, of 5 | **5** | 2 | 3 | 4 | 4 | 1 | 4 |
| Structure checks passed, of 49 (ours) | **49** | 31 | 29 | 12 | 37 | 22 | 35 |
| Words lost from 49 real HWPX files | **40** | reads none | reads none | reads none | reads none | 915 | reads none |
| PDFs nobody could prepare for, 303 files | 0.804 | 0.646 | 0.689 | 0.664 | 0.804 | **0.806** | 0.787 |
| Public PDF benchmark, 200 files | 0.891 | 0.589 | 0.689 | 0.697 | 0.892 | **0.965** | 0.907 |
| **Cost** | | | | | | | |
| Seconds for the 200 public PDFs | 35 | 50 | **4** | 56 | 1,402 | 850 | 30 |
| Seconds for the 321 PDFs of the new round | 406 | 364 | **37** | 349 | 14,729 | 96 | 359 |
| Peak memory on the public PDFs, MB | 220 | 309 | **79** | 2,129 | 3,029 | 1,242 | 167 |
| Installed size, MB | **105** | 337 | 5,792 | 6,763 | 6,000 | 670 | 259 |

### Every format, read well

<p align="center">
  <img alt="The same 200 documents as DOCX, ODT, RTF, HTML and EPUB, scored against their references: OpenDocKit 0.99 in all five; every other tool reads none of one format or falls under 0.95 in one"
       src="https://github.com/hyeonsang010716/OpenDocKit/raw/main/benchmarks/charts/formats-scored.svg" width="720">
</p>

The 200 documents of a public benchmark were written as DOCX, ODT, RTF, HTML and EPUB and scored against that
benchmark's own answers. OpenDocKit scores 0.99 in all five. Every other tool reads none of one format or falls under
0.95 in one.

- **Structure survives.** OpenDocKit passes all 49 checks such as "is the merged cell still attached to its row". The
  next tool passes 37. We wrote those checks, and the report says what that means.
- **PDFs from Word and LibreOffice.** Both write the headings and tables of a PDF into its tags by default, and
  OpenDocKit reads them. The same 200 documents saved as tagged PDFs score 0.979 with OpenDocKit, 0.969 with DocVortex,
  0.931 with kordoc and 0.916 with Docling.
- **Korean office documents.** Only OpenDocKit and kordoc read HWP and HWPX. Of the 32,166 words in 49 real HWPX files
  OpenDocKit loses 40 and kordoc 915, and OpenDocKit reads 26 formats where kordoc reads 11.

### A test nobody could study for

A public benchmark publishes its documents and its answers, so a converter can be tuned to it. This round cannot be
tuned to. Its PDFs were drawn from 8,410,703 of the public web by a random number that did not exist yet when the round
was announced. The answers come from the documents' own tags, which no tool was shown. Scores are on the 303 documents
every tool returned text for; the [rules and every round](https://github.com/hyeonsang010716/OpenDocKit/blob/main/benchmarks/ROUNDS.md) are public.

<p align="center">
  <img alt="Overall score on the public PDF benchmark and on the new round: kordoc 0.965 and 0.806, OpenDocKit 0.891 and 0.804, Docling 0.892 and 0.804, DocVortex 0.907 and 0.787"
       src="https://github.com/hyeonsang010716/OpenDocKit/raw/main/benchmarks/charts/fresh-round.svg" width="720">
</p>

- **Level with the best.** kordoc 0.806, OpenDocKit 0.804, Docling 0.804: the sample cannot tell the three apart.
  OpenDocKit is the only one of the three that ships no model.
- **A public lead that does not carry over.** On the public benchmark kordoc is 0.074 ahead of OpenDocKit and DocVortex
  0.016 ahead. Here kordoc is level and DocVortex is 0.017 behind. Both were developed with the public documents at
  hand ([kordoc](https://github.com/chrisryugj/kordoc/blob/main/docs/benchmarks.md),
  [DocVortex](https://github.com/myhloli/DocVortex/tree/main/tests/unittest/pdfs/flash_review_20261003)).
- **An answer every time.** The round drew 621 documents in all. OpenDocKit, MarkItDown and Kreuzberg returned text for
  every one; DocVortex returned none for 47 and Docling none for 27.

The round is office documents exported with tags: no scans, few merged cells. The report says what it cannot show.

### Small and hard to break

- **105 MB, no model, no GPU.** The others install between 259 MB and 6,763 MB.
- **Made for uploads from strangers.** On 113 fuzzer findings and attack files it neither crashed nor hung, and its
  largest process was 97 MB. One of those files pushed 2 of the other tools past 6 GB.

### Where it is behind

- **The public PDF benchmark.** kordoc scores 0.965 and DocVortex 0.907; OpenDocKit scores 0.891. Tables are its
  weakest score there: 0.831, against 0.981.
- **Tables, headings and speed on the new round.** kordoc's tables score higher (0.636 against 0.580) and so do
  Docling's headings (0.487 against 0.439). kordoc read the round's 321 PDFs in 96 seconds; OpenDocKit took 406.
- **No OCR.** Scans and images need a vision model you plug in (OpenAI, Claude or Gemini).
- **Elsewhere.** Kreuzberg is much faster, Unstructured scores 0.996 on DOCX and ODT where OpenDocKit scores 0.992,
  and the headers and footers and charts of legacy `.doc` and `.ppt` files need LibreOffice.

## Examples

[`examples/`](https://github.com/hyeonsang010716/OpenDocKit/tree/main/examples/) has one sample document per format and the Markdown OpenDocKit produces from each, with and
without a vision model, so you can judge the output before installing anything.

## Documentation

| | |
| --- | --- |
| [Formats](https://github.com/hyeonsang010716/OpenDocKit/blob/main/docs/formats.md) | What is extracted from each format and how it is rendered |
| [Options](https://github.com/hyeonsang010716/OpenDocKit/blob/main/docs/options.md) | `ConvertOptions`, outline and chunks, warning codes, command line, exceptions and error codes |
| [Images](https://github.com/hyeonsang010716/OpenDocKit/blob/main/docs/images.md) | Extraction, filtering, vision models, custom describers |
| [Tables and headings by a vision model](https://github.com/hyeonsang010716/OpenDocKit/blob/main/docs/refine.md) | Correcting the tables and headings of a PDF: when it helps, models, cost, checks |
| [Running on a server](https://github.com/hyeonsang010716/OpenDocKit/blob/main/docs/server.md) | `IsolatedConverter`, resource limits, the character budget |
| [Integrations](https://github.com/hyeonsang010716/OpenDocKit/blob/main/docs/integrations.md) | LangChain, LlamaIndex, LightRAG, Langflow, the MCP server, Hermes Agent, Claude Code, OpenClaw, Dify and Open WebUI |
| [Integration guide](https://github.com/hyeonsang010716/OpenDocKit/blob/main/docs/integration-guide.md) | What an upload UI should tell its users |
| [Design](https://github.com/hyeonsang010716/OpenDocKit/blob/main/docs/design.md) | Why it is built this way, and how it was verified |
| [Limitations](https://github.com/hyeonsang010716/OpenDocKit/blob/main/docs/limitations.md) | Known gaps, stated plainly |
| [Decision records](https://github.com/hyeonsang010716/OpenDocKit/tree/main/docs/decisions/) | Every deliberate trade-off, with the test that pins it |

## Contributing

Contributions are welcome, and bug reports with a minimal reproducing document are especially valuable.
Start with [CONTRIBUTING.md](https://github.com/hyeonsang010716/OpenDocKit/blob/main/CONTRIBUTING.md).

```bash
git clone https://github.com/hyeonsang010716/OpenDocKit.git && cd OpenDocKit
uv sync
uv run pytest -n auto -m "not timing"   # the bulk of the suite, in parallel
uv run pytest -m timing                  # tests that measure time, one at a time
uv run ruff check
```

## License

[MIT](https://github.com/hyeonsang010716/OpenDocKit/blob/main/LICENSE)
