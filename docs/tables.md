# Tables of a PDF, corrected by a vision model

OpenDocKit finds the tables of a PDF by rules: by the lines drawn around the cells, and by how the words stand in columns. That
costs nothing and reads most tables that have lines. A table set without lines is harder: it may come out as paragraphs, cut into
pieces, or with its values in the wrong columns.

`refine_tables` has a vision model look at the pages and put such tables right. It is **off unless you ask for it**, costs one paid
call for each page that has text (a few pages in a hundred take a second one), and **sends the picture and the text of those pages to the provider you choose**.

```python
from opendockit import AnthropicTableRefiner, GeminiTableRefiner, OpenAITableRefiner, aconvert

result = await aconvert(data, "report.pdf", refiner=OpenAITableRefiner())      # reads OPENAI_API_KEY
result = await aconvert(data, "report.pdf", refiner=AnthropicTableRefiner())   # reads ANTHROPIC_API_KEY
result = await aconvert(data, "report.pdf", refiner=GeminiTableRefiner())      # reads GEMINI_API_KEY

result.refined_pages      # (3, 7): the pages of which a table was corrected
```

```bash
opendockit report.pdf --refine-tables                          # uses OPENAI_API_KEY
opendockit report.pdf --refine-tables --provider anthropic     # or gemini
opendockit report.pdf --refine-tables --model MODEL            # another model of that provider
opendockit report.pdf --refine-tables --table-pages 3,5-7      # only these pages are sent
```

Install the extra of the provider you use, as for [pictures](images.md): `pip install "opendockit[openai]"`, `"opendockit[anthropic]"` or
`"opendockit[gemini]"`.

## What the model may do

The words of a PDF are in the file, and the model does not read them: it is given the text of the page cut into numbered blocks, and says
which blocks are one table and how they stand in it. Its answer is checked before anything changes. A correction is thrown away when

- a word, a number, a sign, a printed star or the address of a link was lost, added or changed, or the words of a sentence came into
  another order. A label may be written once or on each row it covers; a number only in the first columns (a year and its quarters);
- two neighbouring cells became one, or most of a table became text;
- its cells stand on the page in another order than in its rows and columns, or a value under another column or in another row than its own;
- it only writes the same table in another form.

Where a correction was thrown away, and everywhere else, the text stays as the rules read it. The checks cannot be switched off.

What they cannot see:

- A value that stands several times on the page can be exchanged with another that does, when each also stands where the other
  belongs, or when too little else in the row and the column shows where they are.
- A label that stands in two neighbouring rows ("yes", "yes") may be written in one of them only, as if it covered both.
- Whole paragraphs taken up with a table may come out in another order, since the rules often read the text beside a table into it.
- Whether something *is* a table is the model's judgement.

## When it helps

Measured on PDFs the method was not made from (TEDS, the likeness of the tables to the right ones, 1 is the same; `gpt-6-luna`):

| Documents | Rules | With the model |
| --- | --- | --- |
| 161 PDFs from the web, 127 tables | 0.717 | 0.887 |
| 60 Korean press releases made by Hangul | 0.969 | 0.956 |

The checks were made stricter after this run. On two older sets of answers about the web documents that cost about 0.02 of the gain.

- **PDFs from the web, reports and papers with tables without lines** gain the most.
- **PDFs made by Hangul** (Korean press releases and official documents) lose a little: their tables have lines, and the rules read them
  already. The model then writes a few right tables another way. Leave it off for these.
- **Scanned pages** have no text to arrange. They are for a [describer](images.md), which may run in the same call.
- **Very heavy pages**, which the conversion reads as plain text to save time, are not asked about: where their words stand is not known.
- **Only PDF**: every other format says itself where its tables are, and nothing of them is sent.

A model does not give the same answer each time, so two runs can differ in some tables. `convert` itself stays offline and gives the
same result each time.

## Choosing the model

| Refiner | Default model | TEDS, 211 pages | Cost of a page |
| --- | --- | --- | --- |
| (rules only) | | 0.334 | |
| `OpenAITableRefiner` | `gpt-6-luna` | 0.610 | about $0.0008 |
| `AnthropicTableRefiner` | `claude-sonnet-5-5` | 0.681 | about $0.012 |
| `GeminiTableRefiner` | `gemini-4-hydrogen` | 0.679 | about $0.012 |

These 211 pages of 40 web documents were chosen because the rules do badly on them, and the checks were made while looking at them: they compare the
models, and say nothing of your documents. One run each; differences of a few hundredths are chance
(`gpt-6-luna` came to between 0.59 and 0.67 in five runs, with small changes of the checks between them). The costs are those of December 2026.

- `model_name=` (`--model`) takes any model of the provider that sees pictures. `timeout` (300 seconds) and `max_retries` (2) are for the client it makes.
- `OpenAITableRefiner(model)` takes any LangChain chat model that sees pictures: one on Amazon Bedrock or Azure, behind an endpoint of your own, or
  with other settings. `AnthropicTableRefiner(client)` and `GeminiTableRefiner(client)` take a client you built.
- `table_refiner("gemini")` gives one by the name of its provider.

Anything with an `async refine(prompt, page) -> str` method is a refiner. `prompt` is the whole question, `page.data` the picture to
send with it (`page.mime_type`), and the answer of the model is returned as it is:

```python
from opendockit import PagePicture

class MyRefiner:
    async def refine(self, prompt: str, page: PagePicture) -> str:
        return await my_model(prompt, page.data, page.mime_type)
```

## In two steps, and only some pages

```python
from opendockit import ConvertOptions, GeminiTableRefiner, IsolatedConverter, refine_tables

converter = IsolatedConverter()
result = await converter.convert(data, "report.pdf", ConvertOptions(page_pictures=True))   # keeps a picture of each page with text
result = await refine_tables(result, GeminiTableRefiner(), pages=[3, 5])                   # asks about these
```

`aconvert` and `IsolatedConverter.convert` do both when they are given a `refiner`. The pages are drawn inside the conversion (in the worker, with
`IsolatedConverter`), under its limits; the calls are made by your event loop, at most `max_concurrency` (8) at once.

A corrected table can be a little longer than the text it came from, so a document just under `max_chars` can end above it.

`page_pictures` keeps the pages not asked about yet, up to 256 MB for a document, and makes the conversion slower. Switch it on only for
this. `describe_images` and `refine_tables` can be called in either order, or together by `aconvert(..., describer=..., refiner=...)`.

## When a call fails

The conversion still succeeds. A page whose call failed, or whose answer cannot be read, stays as the rules read it, and a warning names it (code
`tables_not_refined`). Call `refine_tables` again with the result to ask about the pages that are left: those, and
any that `pages` left out the first time.

A missing extra or key fails every page the same way. Call `refiner.check()` once at startup, inside the event loop, to find it out early; the command line does.

> The picture and the text of the pages are sent to OpenAI, Anthropic, Google, or whichever model your refiner calls. If your service handles sensitive
> documents, tell its users, or leave this off.
