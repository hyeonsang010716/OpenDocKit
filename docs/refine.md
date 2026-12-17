# Tables and headings of a PDF, corrected by a vision model

OpenDocKit finds the tables of a PDF by rules: by the lines drawn around the cells, and by how the words stand in columns. That
costs nothing and reads most tables that have lines. A table set without lines is harder: it may come out as paragraphs, cut into
pieces, or with its values in the wrong columns. It finds the headings by the size and the weight of the letters, so a heading that
looks like its text is missed, and a large line that is none is taken for one.

`refine_pages` has a vision model look at the pages and put both right. It is **off unless you ask for it**, costs one paid
call for each page that has text, the same call for tables and headings (a few pages in a hundred take a second one), and one more for the
levels of the headings of a document, and **sends the picture and the text of those pages to the provider you choose**.

```python
from opendockit import AnthropicRefiner, GeminiRefiner, OpenAIRefiner, aconvert

result = await aconvert(data, "report.pdf", refiner=OpenAIRefiner())      # reads OPENAI_API_KEY
result = await aconvert(data, "report.pdf", refiner=AnthropicRefiner())   # reads ANTHROPIC_API_KEY
result = await aconvert(data, "report.pdf", refiner=GeminiRefiner())      # reads GEMINI_API_KEY

result.refined_table_pages     # (3, 7): the pages of which a table was corrected
result.refined_heading_pages   # (1, 2, 3): the pages with other headings or levels than the rules gave

result = await aconvert(data, "report.pdf", refiner=OpenAIRefiner(), refine="headings")   # or "tables"; both without it
```

```bash
opendockit report.pdf --refine-tables --refine-headings        # uses OPENAI_API_KEY; either can be given alone
opendockit report.pdf --refine-tables --provider anthropic     # or gemini
opendockit report.pdf --refine-tables --model MODEL            # another model of that provider
opendockit report.pdf --refine-tables --refine-pages 3,5-7     # only these pages are sent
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

For the headings it names the lines that are one, and their levels. Nothing but the heading marks, the blank lines around them and the escape of
a mark at the start of a line changes. A heading whose text is not whole lines of the page is left out.

Where a correction was thrown away, and everywhere else, the text stays as the rules read it. The checks cannot be switched off.

What they cannot see:

- A value that stands several times on the page can be exchanged with another that does, when each also stands where the other
  belongs, or when too little else in the row and the column shows where they are.
- A label that stands in two neighbouring rows ("yes", "yes") may be written in one of them only, as if it covered both.
- Whole paragraphs taken up with a table may come out in another order, since the rules often read the text beside a table into it.
- Whether something *is* a table or a heading, and how deep a heading stands, is the model's judgement.

## When it helps

Measured on PDFs the method was not made from, in one run of tables and headings together (`gpt-6-luna`). TEDS is the likeness of the tables
to the right ones and F1 counts the headings found and missed; 1 is perfect for both.

| Documents | | Rules | With the model |
| --- | --- | --- | --- |
| PDFs from the web | tables (132 tables) | 0.719 | 0.854 |
| | headings (153 documents) | 0.678 | 0.880 |
| Korean PDFs | tables (60 press releases) | 0.956 | 0.959 |
| | headings (91 documents) | 0.713 | 0.847 |

The right answers were written by a model twice, kept where both agreed, and audited in part by a person.

- **PDFs from the web, reports and papers** gain in both, most where tables have no lines.
- **Korean press releases and official documents** gain in headings. Where Hangul made the PDF, the tables have lines, and the rules read them
  already: ask for `"headings"` alone.
- **A PDF whose bookmarks name every heading found in it** keeps its headings, as its author gave them, and is asked about its tables only
  (`result.headings_stated`).
- **A heading that runs into its paragraph** (`Article 1 (Purpose) These rules …`) is not marked. In a few documents (25 of the 244 above) the headings
  came out worse than by the rules.
- **Scanned pages** have no text to arrange. They are for a [describer](images.md), which may run in the same call.
- **Very heavy pages**, which the conversion reads as plain text to save time, are not asked about: where their words stand is not known.
- **Only PDF**: every other format says itself where its tables and headings are, and nothing of them is sent.

A model does not give the same answer each time, so two runs can differ in some tables and headings. `convert` itself stays offline and gives the
same result each time.

## Choosing the model

The models were compared on tables. The headings were measured with `gpt-6-luna` only: both together cost about $0.0009 a page.

| Refiner | Default model | TEDS, 211 pages | Cost of a page, tables alone |
| --- | --- | --- | --- |
| (rules only) | | 0.334 | |
| `OpenAIRefiner` | `gpt-6-luna` | 0.610 | about $0.0008 |
| `AnthropicRefiner` | `claude-sonnet-5-5` | 0.681 | about $0.012 |
| `GeminiRefiner` | `gemini-4-hydrogen` | 0.679 | about $0.012 |

These 211 pages of 40 web documents were chosen because the rules do badly on them, and the checks were made while looking at them: they compare the
models, and say nothing of your documents. One run each; differences of a few hundredths are chance
(`gpt-6-luna` came to between 0.59 and 0.67 in five runs, with small changes of the checks between them). The costs are those of December 2026.

- `model_name=` (`--model`) takes any model of the provider that sees pictures. `timeout` (300 seconds) and `max_retries` (2) are for the client it makes.
- `OpenAIRefiner(model)` takes any LangChain chat model that sees pictures: one on Amazon Bedrock or Azure, behind an endpoint of your own, or
  with other settings. `AnthropicRefiner(client)` and `GeminiRefiner(client)` take a client you built.
- `page_refiner("gemini")` gives one by the name of its provider.

Anything with an `async refine(prompt, page) -> str` method is a refiner. `prompt` is the whole question, `page.data` the picture to
send with it (`page.mime_type`), and the answer of the model is returned as it is. The question about the levels of the headings has no
picture, and `page` is None:

```python
from opendockit import PagePicture

class MyRefiner:
    async def refine(self, prompt: str, page: PagePicture | None) -> str:
        if page is None:
            return await my_model(prompt)
        return await my_model(prompt, page.data, page.mime_type)
```

## In two steps, and only some pages

```python
from opendockit import ConvertOptions, GeminiRefiner, IsolatedConverter, refine_pages

converter = IsolatedConverter()
result = await converter.convert(data, "report.pdf", ConvertOptions(page_pictures=True))   # keeps a picture of each page with text
result = await refine_pages(result, GeminiRefiner(), pages=[3, 5])                   # asks about these
```

`aconvert` and `IsolatedConverter.convert` do both when they are given a `refiner`. The pages are drawn inside the conversion (in the worker, with
`IsolatedConverter`), under its limits; the calls are made by your event loop, at most `max_concurrency` (8) at once.

Ask for tables and headings together: a page that was asked about is not kept to be asked about again. With `pages`, only the headings of these pages
change, so their levels may not fit those of the rest.

A corrected table can be a little longer than the text it came from, and headings add their marks, so a document just under `max_chars` can end above it.

`page_pictures` keeps the pages not asked about yet, up to 256 MB for a document, and makes the conversion slower. Switch it on only for
this. `describe_images` and `refine_pages` can be called in either order, or together by `aconvert(..., describer=..., refiner=...)`.

## When a call fails

The conversion still succeeds. A page whose call failed, or whose answer cannot be read, stays as the rules read it, and a warning names it (code
`pages_not_refined`). Call `refine_pages` again with the result to ask about the pages that are left: those, and
any that `pages` left out the first time. When only the question about levels failed (code `heading_levels_missing`), the headings the model found stand at
level 2 until that call.

A missing extra or key fails every page the same way. Call `refiner.check()` once at startup, inside the event loop, to find it out early; the command line does.

> The picture and the text of the pages are sent to OpenAI, Anthropic, Google, or whichever model your refiner calls. If your service handles sensitive
> documents, tell its users, or leave this off.
