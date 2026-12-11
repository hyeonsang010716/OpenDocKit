# OpenDocKit skill for OpenClaw

Lets [OpenClaw](https://github.com/openclaw/openclaw) read the documents on your machine as Markdown: PDF, Word,
PowerPoint, Excel, CSV, **HWP / HWPX**, OpenDocument, RTF, EPUB, HTML and email, legacy `.doc`, `.ppt` and `.xls`
included. Tables keep their rows and columns, merged cells are repeated in every row they cover, and a long document
is read in parts, so it does not fill the context.

`opendockit/SKILL.md` tells the agent when to use the `opendockit` command of
[OpenDocKit](https://github.com/hyeonsang010716/OpenDocKit) (MIT), how to read a long document in parts, and what a
scanned page or a warning means. The skill runs the command line, so it needs no MCP server and no configuration.

## Install

From [ClawHub](https://clawhub.ai/hyeonsang010716/opendockit):

```bash
openclaw skills install @hyeonsang010716/opendockit
```

or from a copy of this repository:

```bash
openclaw skills install ./plugins/openclaw-plugin/opendockit
```

`openclaw skills info opendockit` then lists one install option, `Install opendockit (uv)`, which runs
`uv tool install opendockit==0.4.1`. Once `opendockit` is on the `PATH` the skill shows as ready. Ask the agent about a
file in a new session:

```text
Summarise ~/Documents/quarterly-report.hwp and list the figures in its tables.
```

No account and no API key.

## What it does on your machine

The agent runs `opendockit FILE`, which reads the file and prints Markdown. A long document is written once to a
Markdown file of its own (`opendockit FILE -o /tmp/doc.md`) and read in parts. Nothing is uploaded and the document is
not changed. The skill never runs `--describe` or `--transcribe` unless you ask for them: those send the pictures of
the document to the vision API of the provider you choose, with your own key.

## Version pinning

The skill installs one exact release (`opendockit==0.4.1`), and the `version` in its header is that release. Both move
together with the Hermes and Claude Code plugins; `tests/test_openclaw_plugin.py` fails when they drift apart, when the
skill names an option the command does not have, or when the header asks for anything but the `opendockit` command.

## License

The skill text is published on ClawHub, where every skill is MIT-0. OpenDocKit itself is MIT.
