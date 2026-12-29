# AGENTS.md

Guide for AI coding agents (and people) working in this repository. User documentation is in [README.md](README.md)
and [docs/](docs/); contribution rules are in [CONTRIBUTING.md](CONTRIBUTING.md).

## Commands

```bash
uv sync                          # install everything
uv run pytest -n auto -m "not timing"   # the bulk of the suite in parallel (under a minute)
uv run pytest -m timing                  # tests that measure time, serially (about 5 minutes)
uv run pytest tests/test_pdf.py  # one module
uv run ruff check                # lint
uv run python -m evals.run --documents <pdfs> --gold <references> --baseline evals/baselines/pdf-structure.json   # structure scores against the baseline (evals/README.md)
uv run python -m evals.recall --documents <docx, pptx, xlsx, hwpx, hwp> [--baseline evals/baselines/recall-korean-pairs.json]   # words of the source missing from the output
uv run python -m evals.changes --documents <folders> --save <file> | --against <file>   # what a change does to the text of any documents: run it on main, then on the change (evals/README.md)
uv run python -m evals.parity --documents <hwp and hwpx> [--baseline evals/baselines/parity-hangul-samples.json]   # one document as HWP and as HWPX: the same text?
uv run python -m evals.damage --documents <folder>   # damaged copies of the documents, each converted in a worker: none may end it, hang or raise
uv run --python 3.12 python -m evals.encodings --texts <folder> [--baseline evals/baselines/encodings.json]   # text without a stated charset, written in each code page of its language: read right?
uv run python examples/run_examples.py   # reconvert the sample documents (needs LibreOffice for the .doc / .ppt samples); `git diff examples/output` shows what moved
uv run opendockit <file> [--json | --count] [--describe | --transcribe] [--refine-tables] [--refine-headings] [--provider openai|anthropic|gemini]   # these call a vision model (the provider's key, costs money); --transcribe reads only the text in the pictures, --refine-tables and --refine-headings correct the tables and headings of a PDF
```

## Before changing behavior

Read the decision records first. Every row is a choice that was made on purpose after a real document broke; the
"Pinned by" column names the test that fails if it is undone. **Do not revert a recorded decision** without a new
document that justifies it.

- [docs/decisions/core.md](docs/decisions/core.md) — structure, dependency direction, limits, rendering, tables
- [docs/decisions/extractors.md](docs/decisions/extractors.md) — rules shared by all extractors
- [docs/decisions/](docs/decisions/) — one file per topic (`pdf*.md`, `office*.md`, `spreadsheet*.md`, `hwp.md`,
  `html.md`, `mail.md`, `csv.md`, `encoding.md`, `detect.md`, `images.md`, `odf.md`, `rtf.md`, `epub.md`,
  `legacy-office.md`, `inline-formatting.md`, `integrations.md`, `outline.md`, `chunks.md`, `tables-by-model.md`,
  `headings-by-model.md`)

## Rules

- A change in behavior comes with a test that builds its document in memory (`tests/builder.py`). No binary fixtures.
- A test that asserts on elapsed time or waits on a real timeout is marked `@pytest.mark.timing` (CI runs those serially,
  and a failed one is run again up to twice). A test comparing two measurements times each with `tests.timing.fastest`;
  one that starts processes or threads and checks how they end is also marked `no_rerun`.
  Tests that call a real vision model are marked `live` and skipped unless `OPENDOCKIT_LIVE_TESTS=1`; never run them unasked.
- A change to how structure is guessed from a PDF (headings, tables, reading order) is judged by the scorecard
  (`evals/README.md`), not by the document it was written for: it comes with the comparison against the baseline, no
  mean may fall on the benchmark, the Korean pairs, the Korean holdout or the PDF twins (tagged and untagged), and the baselines are updated in
  the same change. The holdout is run, not read: a rule is not written from its documents (`evals/README.md`); the same holds for the holdout half of the benchmark (`evals/pdf_benchmark_holdout.txt`), and a rule found on the other half is kept only when the holdout half does not fall. The comparison also names
  the documents whose text changed without a score moving: look at them before saying what a change did.
  When the cards disagree on a heading or a table, the primary truth decides: the neutral truths of headings and
  tables (`evals/truths.py`, "The neutral truths" in `evals/README.md`; audited by the maintainer against the Korean
  twins on 2026-12-11), over the Korean twins, which then say whether two readers agree. A fall of a heading or table
  mean (`overall`, `teds`, `teds_s`, `mhs`, `mhs_s`) on the benchmark, the PDF twins or the Korean cards passes only inside
  the noise band (`evals.run --noise-band`: at most two documents or 2 % fell, none by more than 0.5 and none losing
  text, the mean by at most 0.01, the paired interval reaches zero), and only when the neutral truth of that structure
  fell on neither half of either set and rose on one (mean F1 or TEDS, precision, the group headers in place and the values under their names), and
  each falling document of a dev card was read and its cause written in the decision row. The fresh round (tags, not
  audited), `paras`, the text metrics (`nid`, `nid_s`, `words`), recall, parity, damage and encodings have no band:
  nothing there may fall.
  A change to where a paragraph of a PDF ends is judged by `paras` on the same cards and on the fresh round
  (`evals/README.md`): no mean may fall, and its holdout half is run, not read.
  A change to how DOCX, ODT, RTF, HTML or EPUB write headings, lists or tables is run against their twins the same way.
  A change to what a reader of DOCX, PPTX, XLSX, HWPX or HWP keeps or drops is run against the recall baselines
  (`evals/recall.py`): no document may miss or join more words than it did, and none that was converted may be refused.
  A change to how the characters, the marks or the direction of a line are read is run against the script twins
  (nineteen languages, `evals/README.md`): no mean may fall there either.
  A change to how the encoding of text without a stated charset is guessed (`_encoding.py`) is run against the
  encodings scorecard (`evals/encodings.py`): no sample that was read right may be read wrong, and the baseline is
  written again only with the reason in the decision row.
- A deliberate trade-off gets a row in `docs/decisions/` and a `Pinned by:` comment at the code site.
- Extractors only produce sections; normalization, headings, images and limits belong to `converter.py`.
- Tables go through `render_table` / `TableGrid`.
- `convert` stays offline and deterministic. Only `describe.py` (and `refine.py` through its clients) uses the network.
- The question and the checks of `refine_pages` (`refine.TABLES_PROMPT` and the other prompts, `_table_edits.py`, `_heading_edits.py`) were measured against real answers
  ([tables-by-model.md](docs/decisions/tables-by-model.md), [headings-by-model.md](docs/decisions/headings-by-model.md)): a change to either is measured again, on answers of real models.
- Exception messages and warnings are fixed English sentences and never include document content or parser errors.
- No source holds a character that cannot be seen (a zero-width or direction mark, a soft hyphen, a private-use character,
  a space that is not the space): write it as an escape in Python (`"\u200b"`) and name it by its code point in prose
  (U+200B). A character typed as an escape into a tool can arrive in the file as the character itself; `tests/test_source_characters.py` fails when one does.
- Code put in the place of a library's (a function, method or property of pdfminer, pdfplumber, openpyxl, xlrd,
  python-docx) is listed in `tests/test_library_patches.py` with the fingerprint of the library code it replaces; when
  that test fails after a dependency moved, read the library's new code before adding the new fingerprint.
- A function is kept under 25 paths (ruff C901). One marked `noqa: C901` is past it already: split it when you change it
  rather than letting it grow.
- No copyleft dependencies in the default install (`heic` is an opt-in extra for that reason). Never commit real documents or keys.
- Korean text in the source is data (patterns matched against documents, numbering tables, sample content in
  tests) — leave it. Everything the project itself says is English. The one exception is the translated READMEs,
  `README.ko.md`, `README.zh-CN.md` and `README.ja.md`: change them together with `README.md`
  (`tests/test_readme_translations.py` fails when their code, links or figures drift apart).
