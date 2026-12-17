"""The tables of a PDF corrected by a vision model (`refine_tables`): OpenAI's, Anthropic's, Google's, or one of your own.

Rules find the tables of a PDF by its ruling lines and by how its words stand in columns. A table drawn without rules is
often read as paragraphs, cut into pieces or put into the wrong columns, and a model that sees the page is better at it. The
text of a PDF, on the other hand, is in the file and needs no reading. So the model is shown each page and its text, and
only says which blocks of the text are one table and how they stand in it: no word of the document is its own
(`_table_content.same_content` refuses a correction that loses, adds or changes one).

Off unless it is asked for. Each page with text is one paid call, and its picture and text go to the provider. A call that
fails leaves the page as the conversion read it, with a warning.
"""

import asyncio
from collections.abc import Iterable
from dataclasses import replace
import json
from typing import Any, Protocol

from opendockit._table_edits import Applied, Edit, apply_edits, read_answer, split_blocks
from opendockit.converter import render
from opendockit.describe import (
    _UNKNOWN_PROVIDER,
    AnthropicImageDescriber,
    GeminiImageDescriber,
    OpenAIImageDescriber,
    _answer_text,
    _CutAnswer,
)
from opendockit.models import (
    ConversionResult,
    DocumentFormat,
    DocumentImage,
    ImageKind,
    PagePicture,
    Section,
    SectionKind,
    image_marker_pattern,
)


# The models this was measured with, which are not those of the describers (docs/decisions/tables-by-model.md). A correction needs
# no reading of small print, as the words are given. When one is changed, measure it again.
DEFAULT_OPENAI_TABLE_MODEL = "gpt-6-luna"
DEFAULT_ANTHROPIC_TABLE_MODEL = "claude-sonnet-5-5"
DEFAULT_GEMINI_TABLE_MODEL = "gemini-4-hydrogen"
# Longer than for a picture: a page of dense tables was thought about for up to 138 seconds
_TIMEOUT = 300.0

TABLES_PROMPT = """\
Below is the Markdown a rule-based converter made from this page of a PDF, cut into numbered blocks. Its words come from the \
PDF's text layer and are reliable; its tables may be wrong: a table may be written as plain paragraphs, be cut into pieces, have \
its cells in the wrong columns, or be no table at all. Look at the picture of the page and return only the table corrections that \
are clearly needed.
A table is a block a reader reads by row and by column, drawn with rules or set without any. Not tables: running text in columns, \
lists, tables of contents, label and value pairs one under another, a frame around a paragraph, charts, letterheads, signature \
blocks. A table is written as a Markdown pipe table, a vertically merged value repeated on every row it covers; a table with \
horizontally merged cells is an HTML <table> with colspan/rowspan. The title, notes and source line of a table are not cells.
Each edit replaces the named blocks (one, or several that belong together) with `markdown`, placed where the first of them stands. \
`markdown` must hold exactly the characters of the blocks it replaces: no word added, lost or changed; only table marks, line breaks \
and order may differ. When the blocks also hold text that is not of the table, keep that text in `markdown` before or after the \
table. An edit that changes any word is thrown away. A block may be in one edit only. Blocks that are right are not mentioned; no \
edits when all are right.

Answer with one JSON object and nothing else: {"edits": [{"blocks": [numbers], "markdown": "..."}]}, or {"edits": []} when nothing \
needs a correction.

=== BLOCKS ===
"""

# Added to the question when the text of an edit was not that of its blocks (`_refined_text`)
_AGAIN = """

=== YOUR FIRST ANSWER ===
{answer}

=== WHAT WAS WRONG ===
{mistakes}
Give the whole answer again, with every edit you still want. Name every block whose text an edit uses, and keep all the text of the \
blocks it names: what does not belong in the table stays before or after it."""
_MISTAKE = "The edit of blocks {blocks} was thrown away: it does not hold the characters of those blocks. Missing: {missing}. " \
           "Not in those blocks: {added}."


class TableRefiner(Protocol):
    """Ask a vision model about the tables of one page: `prompt` is the whole question, with the text of the page in it, and
    `page.data` the picture to send with it. Returns the model's answer as it is."""

    async def refine(self, prompt: str, page: PagePicture) -> str: ...


class _ModelRefiner:
    """A refiner that calls its provider the way the describer of that provider does: the same clients, one for each event
    loop, the same keys and extras."""

    def __init__(self, describer: Any) -> None:
        self._describer = describer

    async def refine(self, prompt: str, page: PagePicture) -> str:
        return await self._describer._ask(prompt, DocumentImage(
            id=0, data=page.data, mime_type=page.mime_type, width=0, height=0, kind=ImageKind.PAGE,
            section_kind=SectionKind.PAGE, section_index=page.section_index))

    def check(self) -> None:
        """Build the client now, so a missing extra or API key raises here instead of failing every page later (see
        `OpenAIImageDescriber.check`). A model or client passed in by the caller is not checked."""
        self._describer.check()

    async def aclose(self) -> None:
        """Close the client created here for the current event loop (see `OpenAIImageDescriber.aclose`)."""
        await self._describer.aclose()


class OpenAITableRefiner(_ModelRefiner):
    """Correct tables with a model of OpenAI (`pip install "opendockit[openai]"`, `OPENAI_API_KEY`), or with any LangChain chat
    model that sees pictures, passed as `model`: one behind an endpoint of your own, on Amazon Bedrock, with other settings."""

    def __init__(self, model: Any = None, *, model_name: str = DEFAULT_OPENAI_TABLE_MODEL, detail: str = "high",
                 timeout: float = _TIMEOUT, max_retries: int = 2) -> None:
        super().__init__(OpenAIImageDescriber(model, model_name=model_name, detail=detail, timeout=timeout, max_retries=max_retries))


class AnthropicTableRefiner(_ModelRefiner):
    """Correct tables with a Claude model (`pip install "opendockit[anthropic]"`, `ANTHROPIC_API_KEY`), through `client` when one
    is passed (an `anthropic.AsyncAnthropic`, or the client of a cloud platform)."""

    def __init__(self, client: Any = None, *, model_name: str = DEFAULT_ANTHROPIC_TABLE_MODEL, timeout: float = _TIMEOUT,
                 max_retries: int = 2) -> None:
        super().__init__(AnthropicImageDescriber(client, model_name=model_name, timeout=timeout, max_retries=max_retries))


class GeminiTableRefiner(_ModelRefiner):
    """Correct tables with a Gemini model (`pip install "opendockit[gemini]"`, `GEMINI_API_KEY`), through `client` when one is
    passed (a `google.genai.Client`)."""

    def __init__(self, client: Any = None, *, model_name: str = DEFAULT_GEMINI_TABLE_MODEL, timeout: float = _TIMEOUT,
                 max_retries: int = 2) -> None:
        super().__init__(GeminiImageDescriber(client, model_name=model_name, timeout=timeout, max_retries=max_retries))


# The refiners `table_refiner` knows by the name of their provider, each with its default model
TABLE_PROVIDERS: dict[str, tuple[type, str]] = {
    "openai": (OpenAITableRefiner, DEFAULT_OPENAI_TABLE_MODEL),
    "anthropic": (AnthropicTableRefiner, DEFAULT_ANTHROPIC_TABLE_MODEL),
    "gemini": (GeminiTableRefiner, DEFAULT_GEMINI_TABLE_MODEL),
}


def table_refiner(provider: str = "openai", *, model_name: str | None = None, **options: Any) -> Any:
    """The refiner of a provider by its name ("openai", "anthropic" or "gemini"), with that provider's default model unless
    `model_name` is given; `options` (`timeout`, `max_retries`) go to its constructor. Another name raises ValueError."""
    if provider not in TABLE_PROVIDERS:
        raise ValueError(_UNKNOWN_PROVIDER)
    refiner, default = TABLE_PROVIDERS[provider]
    return refiner(model_name=model_name or default, **options)


async def refine_tables(result: ConversionResult, refiner: TableRefiner, *, pages: Iterable[int] | None = None,
                        max_concurrency: int = 8) -> ConversionResult:
    """Have a vision model correct the tables of a PDF and return a new result (the original is not changed).

    `result` must have been converted with `ConvertOptions(page_pictures=True)`; `aconvert(..., refiner=...)` does both. Each page
    that has text is one call, rarely two, and `pages` (numbers, the first is 1) names the only ones to ask about. A result of another
    format has no such pages and comes back as it is, as does one that is over the character limit.

    The model only moves text: a correction that loses, adds or changes a word, number or sign of the page is refused, and one whose cells
    stand in another order on the page (`opendockit._table_edits`). `refined_pages` names the pages where one was taken. A page whose call
    failed stays as it was, with a warning, and calling this again with the returned result asks
    about the pages that are left: those, and the ones never asked about."""
    if result.format is DocumentFormat.PDF and not getattr(result.options, "page_pictures", False):
        raise ValueError("The pictures of the pages are missing: convert with ConvertOptions(page_pictures=True).")
    if result.exceeded or not result.page_pictures:
        return result
    asked = result.page_pictures
    if pages is not None:
        chosen = set(pages)
        if not all(type(page) is int for page in chosen):   # "3" would name no page, and nothing would say so
            raise TypeError("pages must be the numbers of pages.")
        asked = [page for page in asked if page.section_index in chosen]
    marker = image_marker_pattern(result.marker_key)
    sections = {section.index: section for section in result.sections}
    semaphore = asyncio.Semaphore(max(max_concurrency, 1))

    async def run(page: PagePicture) -> tuple[PagePicture | None, Section | None]:
        """(the page when it is still to be asked about, its section when a correction was taken)"""
        section = sections.get(page.section_index)
        if section is None or not marker.sub("", section.template).strip():
            return None, None   # nothing but pictures
        if not page.data:
            return replace(page, failed=True), None
        async with semaphore:
            text = await _refined_text(refiner, section.template, page, marker)
        if text is None:
            return replace(page, failed=True), None
        return None, None if text == section.template else replace(section, template=text)

    tasks = [asyncio.ensure_future(run(page)) for page in asked]
    try:
        answers = await asyncio.gather(*tasks)
    finally:   # cancelled, or an error `_edits` does not catch: the calls still under way are not left behind
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
    left = {page.section_index: page for page in result.page_pictures}
    for page, (again, _) in zip(asked, answers, strict=True):
        if again is None:
            del left[page.section_index]
        else:
            left[page.section_index] = again
    changed = {section.index: section for _, section in answers if section is not None}
    return render(replace(
        result, sections=[changed.get(section.index, section) for section in result.sections],
        page_pictures=list(left.values()),
        refined_pages=tuple(sorted({*result.refined_pages, *changed}))))


def _prompt(template: str, marker: Any) -> str:
    blocks = [template[start:end] for start, end in split_blocks(template)]
    return TABLES_PROMPT + "\n\n".join(f"[{number}]\n{marker.sub('[Image]', block)}" for number, block in enumerate(blocks))


async def _refined_text(refiner: TableRefiner, template: str, page: PagePicture, marker: Any) -> str | None:
    """The text of a page with the corrections of the model; None when it gave none that can be read.

    It is asked a second time in two cases, a few pages in a hundred. A blank answer came now and then, and the same page was right
    the next time. An edit that is right but for a lost word is told what it lost: what passed the first time stays, and
    the second answer only fills the rest
    (Pinned by: test_tables.py::TestASecondQuestion; docs/decisions/tables-by-model.md)."""
    prompt = _prompt(template, marker)
    answer = await _answer(refiner, prompt, page)
    if answer is None:
        return None
    edits = read_answer(answer)
    if edits is None:
        answer = await _answer(refiner, prompt, page)
        edits = None if answer is None else read_answer(answer)
        second = None if edits is None else await _applied(template, edits, page, marker)
        return None if second is None else second.text
    first = await _applied(template, edits, page, marker)
    if first is None or not first.mistakes:
        return None if first is None else first.text
    again = await _answer(refiner, prompt + _AGAIN.format(answer=answer, mistakes="\n".join(_MISTAKE.format(
        blocks=list(mistake.blocks), missing=json.dumps(mistake.missing, ensure_ascii=False),
        added=json.dumps(mistake.added, ensure_ascii=False)) for mistake in first.mistakes)), page)
    more = read_answer(again) if again is not None else None
    second = await _applied(template, [*first.taken, *more], page, marker) if more else None
    return (second or first).text


async def _applied(template: str, edits: list[Edit], page: PagePicture, marker: Any) -> Applied | None:
    # In a thread: the checks of a page full of tables take a while, and other calls wait in this loop
    try:
        return await asyncio.to_thread(apply_edits, template, edits, page.words, marker)
    except Exception:  # noqa: BLE001 - whatever a model can answer, it costs one page and not the answers of the others
        return None


async def _answer(refiner: TableRefiner, prompt: str, page: PagePicture) -> str | None:
    """The answer of the model; None when the call failed or the model ended it early: what is missing may be the rest of a table."""
    try:
        answer = await refiner.refine(prompt, page)
        return None if isinstance(answer, _CutAnswer) else _answer_text(answer)
    except Exception:  # noqa: BLE001 - as in `describe_images`: the page stays as it is and the warning says so
        return None
    except asyncio.CancelledError:
        # Raised by the refiner itself and not by a cancellation of this call: a failure of this page (`describe_images`)
        current = asyncio.current_task()
        if current is None or current.cancelling():
            raise
        return None
