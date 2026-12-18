"""The tables and the headings of a PDF corrected by a vision model (`refine_pages`): OpenAI's, Anthropic's, Google's, or one
of your own.

Rules find the tables of a PDF by its ruling lines and by how its words stand in columns, and its headings by the size and the
weight of the letters. A table drawn without rules is often read as paragraphs, cut into pieces or put into the wrong columns, and a
heading may look like its text, or a line of text like a heading. A model that sees the page is better at both. The
text of a PDF, on the other hand, is in the file and needs no reading. So the model is shown each page and its text, and
only says which blocks of the text are one table and how they stand in it, and which lines are headings: no word of the
document is its own (`_table_content.same_content` refuses a correction that loses, adds or changes one, and
`_heading_edits.with_headings` changes nothing but marks).

Off unless it is asked for. Each page with text is one paid call, for the tables, the headings or both, and its picture and text go
to the provider. The levels of the headings are one more call for a document, of text only. A call that fails leaves the page as
the conversion read it, with a warning.
"""

import asyncio
from collections.abc import Collection, Iterable
from dataclasses import replace
import json
from typing import Any, NamedTuple, Protocol

from opendockit._heading_edits import Named, headings_of, read_headings, with_headings, with_levels, without_marks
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
DEFAULT_OPENAI_REFINER_MODEL = "gpt-6-luna"
DEFAULT_ANTHROPIC_REFINER_MODEL = "claude-sonnet-5-5"
DEFAULT_GEMINI_REFINER_MODEL = "gemini-4-hydrogen"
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

_TABLES_ANSWER = 'Answer with one JSON object and nothing else: {"edits": [{"blocks": [numbers], "markdown": "..."}]}, or {"edits": []} ' \
                 'when nothing needs a correction.'
_HEADINGS_RULE = """\
titles of the document or of a section, that stand over the text or table that belongs to them. Not headings: running heads and \
page numbers, table titles and column names, captions of figures and tables, labels of form fields, bold words in a sentence, list \
items that are whole statements, addresses, dates and signatures. A heading set over several lines is one entry. Copy its text \
exactly from its block; a page may have none. Headings are named in "headings" only"""

# Both in one call. Asked together, each came out as it does alone (docs/decisions/headings-by-model.md)
TABLES_AND_HEADINGS_PROMPT = TABLES_PROMPT.replace(_TABLES_ANSWER, f"""\
Also name the headings of the page: {_HEADINGS_RULE} and need no edit.

Answer with one JSON object and nothing else: {{"edits": [{{"blocks": [numbers], "markdown": "..."}}], "headings": [{{"blocks": \
[numbers], "text": "..."}}]}}. "edits" is [] when no table needs a correction, "headings" is [] when the page has none.""")

HEADINGS_PROMPT = f"""\
Below is the Markdown a rule-based converter made from this page of a PDF, cut into numbered blocks. Its words come from the \
PDF's text layer and are reliable; which of its lines are headings is not marked. Look at the picture of the page and name the \
headings.
Headings are {_HEADINGS_RULE}.

Answer with one JSON object and nothing else: {{"headings": [{{"blocks": [numbers], "text": "..."}}]}}, with [] when the page has none.

=== BLOCKS ===
"""

# Asked once for a document, without a picture, after the headings were found
LEVELS_PROMPT = """\
These are the headings of one document in reading order, with the page each stands on. Give each its level: 1 for the title of the \
document, 2 for its main sections, 3 for sections inside these, and so on; headings of the same rank get the same level, numbers \
such as 2.1 show the rank. Reply with one JSON object and nothing else, the number of each heading with its level: {"1": 1, "2": 2}.

"""
_LEVELS_BEFORE = """
The headings before them in the document, with the levels given to them; go on in the same way:
{before}

The headings to give a level:
"""
# The headings of one question about levels: asked about 576 at once, a model lost count
_LEVELS_AT_ONCE = 100
# The last levels given, which the next question shows
_LEVELS_SHOWN = 40
# The characters of a heading that are shown
_LEVELS_TEXT = 200

# What `refine_pages` can correct
REFINED = ("tables", "headings")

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


class PageRefiner(Protocol):
    """Ask a vision model about one page: `prompt` is the whole question, with the text of the page in it, and `page.data` the
    picture to send with it. `page` is None for the question about the levels of the headings, which has no picture. Returns the
    model's answer as it is."""

    async def refine(self, prompt: str, page: PagePicture | None) -> str: ...


class _ModelRefiner:
    """A refiner that calls its provider the way the describer of that provider does: the same clients, one for each event
    loop, the same keys and extras."""

    def __init__(self, describer: Any) -> None:
        self._describer = describer

    async def refine(self, prompt: str, page: PagePicture | None) -> str:
        return await self._describer._ask(prompt, None if page is None else DocumentImage(
            id=0, data=page.data, mime_type=page.mime_type, width=0, height=0, kind=ImageKind.PAGE,
            section_kind=SectionKind.PAGE, section_index=page.section_index))

    def check(self) -> None:
        """Build the client now, so a missing extra or API key raises here instead of failing every page later (see
        `OpenAIImageDescriber.check`). A model or client passed in by the caller is not checked."""
        self._describer.check()

    async def aclose(self) -> None:
        """Close the client created here for the current event loop (see `OpenAIImageDescriber.aclose`)."""
        await self._describer.aclose()


class OpenAIRefiner(_ModelRefiner):
    """Correct tables and headings with a model of OpenAI (`pip install "opendockit[openai]"`, `OPENAI_API_KEY`), or with any LangChain chat
    model that sees pictures, passed as `model`: one behind an endpoint of your own, on Amazon Bedrock, with other settings."""

    def __init__(self, model: Any = None, *, model_name: str = DEFAULT_OPENAI_REFINER_MODEL, detail: str = "high",
                 timeout: float = _TIMEOUT, max_retries: int = 2) -> None:
        super().__init__(OpenAIImageDescriber(model, model_name=model_name, detail=detail, timeout=timeout, max_retries=max_retries))


class AnthropicRefiner(_ModelRefiner):
    """Correct tables and headings with a Claude model (`pip install "opendockit[anthropic]"`, `ANTHROPIC_API_KEY`), through `client` when one
    is passed (an `anthropic.AsyncAnthropic`, or the client of a cloud platform)."""

    def __init__(self, client: Any = None, *, model_name: str = DEFAULT_ANTHROPIC_REFINER_MODEL, timeout: float = _TIMEOUT,
                 max_retries: int = 2) -> None:
        super().__init__(AnthropicImageDescriber(client, model_name=model_name, timeout=timeout, max_retries=max_retries))


class GeminiRefiner(_ModelRefiner):
    """Correct tables and headings with a Gemini model (`pip install "opendockit[gemini]"`, `GEMINI_API_KEY`), through `client` when one is
    passed (a `google.genai.Client`)."""

    def __init__(self, client: Any = None, *, model_name: str = DEFAULT_GEMINI_REFINER_MODEL, timeout: float = _TIMEOUT,
                 max_retries: int = 2) -> None:
        super().__init__(GeminiImageDescriber(client, model_name=model_name, timeout=timeout, max_retries=max_retries))


# The refiners `page_refiner` knows by the name of their provider, each with its default model
REFINER_PROVIDERS: dict[str, tuple[type, str]] = {
    "openai": (OpenAIRefiner, DEFAULT_OPENAI_REFINER_MODEL),
    "anthropic": (AnthropicRefiner, DEFAULT_ANTHROPIC_REFINER_MODEL),
    "gemini": (GeminiRefiner, DEFAULT_GEMINI_REFINER_MODEL),
}


def page_refiner(provider: str = "openai", *, model_name: str | None = None, **options: Any) -> Any:
    """The refiner of a provider by its name ("openai", "anthropic" or "gemini"), with that provider's default model unless
    `model_name` is given; `options` (`timeout`, `max_retries`) go to its constructor. Another name raises ValueError."""
    if provider not in REFINER_PROVIDERS:
        raise ValueError(_UNKNOWN_PROVIDER)
    refiner, default = REFINER_PROVIDERS[provider]
    return refiner(model_name=model_name or default, **options)


async def refine_pages(result: ConversionResult, refiner: PageRefiner, *, what: Collection[str] = REFINED,
                       pages: Iterable[int] | None = None, max_concurrency: int = 8) -> ConversionResult:
    """Have a vision model correct the tables and the headings of a PDF and return a new result (the original is not changed).

    `result` must have been converted with `ConvertOptions(page_pictures=True)`; `aconvert(..., refiner=...)` does both. `what` is
    `("tables",)`, `("headings",)` or both, which is the default and one call all the same: each page that has text is one, rarely two,
    and the levels of the headings one more for a document. `pages` (numbers, the first is 1) names the only pages to ask about, and
    nothing of the others is sent. A
    result of another format has no such pages and comes back as it is, as does one that is over the character limit.

    The model writes no word. A correction of a table that loses, adds or changes a word, number or sign of the page is refused, and one
    whose cells stand in another order on the page (`opendockit._table_edits`); a heading is only marked as one
    (`opendockit._heading_edits`). Where the bookmarks of the PDF name every heading found in it, the headings stay as they are.
    `refined_table_pages` and `refined_heading_pages` name the pages that were changed. A page whose call failed stays as it was, with
    a warning, and calling this again with the returned result asks about the pages that are left: those, and the ones never
    asked about. A page is asked about once: ask for tables and headings together."""
    wanted = _wanted(what)
    if result.format is DocumentFormat.PDF and not getattr(result.options, "page_pictures", False):
        raise ValueError("The pictures of the pages are missing: convert with ConvertOptions(page_pictures=True).")
    chosen = None if pages is None else set(pages)
    if chosen is not None and not all(type(page) is int for page in chosen):   # "3" would name no page, and nothing would say so
        raise TypeError("pages must be the numbers of pages.")
    if result.headings_stated:   # its author said them (docs/decisions/headings-by-model.md)
        wanted = wanted - {"headings"}
    levels_wanted = "headings" in wanted and result.heading_levels_missing
    if result.exceeded or not wanted or not (result.page_pictures or levels_wanted):
        return result
    asked = [page for page in result.page_pictures if chosen is None or page.section_index in chosen]
    marker = image_marker_pattern(result.marker_key)
    question = _QUESTIONS[frozenset(wanted)]
    sections = {section.index: section for section in result.sections}
    semaphore = asyncio.Semaphore(max(max_concurrency, 1))

    async def run(page: PagePicture) -> tuple[PagePicture | None, _Refined | None]:
        """(the page when it is still to be asked about, its text when it was answered)"""
        section = sections.get(page.section_index)
        if section is None or not marker.sub("", section.template).strip():
            return None, None   # nothing but pictures
        if not page.data:
            return replace(page, failed=True), None
        async with semaphore:
            refined = await _refined_text(refiner, section.template, page, marker, question)
        return (replace(page, failed=True), None) if refined is None else (None, refined)

    tasks = [asyncio.ensure_future(run(page)) for page in asked]
    try:
        answers = await asyncio.gather(*tasks)
    finally:   # cancelled, or an error `_read` does not catch: the calls still under way are not left behind
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
    left = {page.section_index: page for page in result.page_pictures}
    texts = {}
    for page, (again, refined) in zip(asked, answers, strict=True):
        if again is None:
            del left[page.section_index]
        else:
            left[page.section_index] = again
        if refined is not None:
            texts[page.section_index] = refined
    written = {index: refined.text for index, refined in texts.items()}
    missing = result.heading_levels_missing
    answered = {*result.heading_pages_answered, *(texts if "headings" in wanted else ())}
    if "headings" in wanted and (texts or levels_wanted):
        ordered = [replace(section, template=written.get(section.index, section.template)) for section in result.sections
                   if section.index in answered]
        levelled, missing = await _levelled(refiner, ordered, marker)
        written.update(levelled)
    heads = {index for index, text in written.items()
             if _outlined(text) != _outlined(texts[index].unmarked if index in texts else sections[index].template)}
    return render(replace(
        result, sections=[replace(section, template=written[section.index])
                          if written.get(section.index, section.template) != section.template else section for section in result.sections],
        page_pictures=list(left.values()), heading_levels_missing=missing, heading_pages_answered=tuple(sorted(answered)),
        refined_table_pages=tuple(sorted({*result.refined_table_pages, *(index for index, refined in texts.items() if refined.tables)})),
        refined_heading_pages=tuple(sorted({*result.refined_heading_pages, *heads}))))


def _wanted(what: Collection[str]) -> frozenset[str]:
    wanted = frozenset((what,) if isinstance(what, str) else what)
    if not wanted or not wanted <= set(REFINED):
        raise ValueError('what must hold "tables", "headings" or both.')
    return wanted


class _Question(NamedTuple):
    """What a page is asked."""

    prompt: str
    tables: bool
    headings: bool


_QUESTIONS = {
    frozenset({"tables"}): _Question(TABLES_PROMPT, True, False),
    frozenset({"headings"}): _Question(HEADINGS_PROMPT, False, True),
    frozenset(REFINED): _Question(TABLES_AND_HEADINGS_PROMPT, True, True),
}


class _Refined(NamedTuple):
    """The text of a page after the answer of the model."""

    text: str
    unmarked: str   # the same with the headings of the rules
    tables: bool   # whether a table of it was corrected


def _outlined(text: str) -> list[tuple[int, str]]:
    return [(heading.level, heading.title) for heading in headings_of(text)]


def _prompt(template: str, marker: Any, question: _Question) -> str:
    blocks = [template[start:end] for start, end in split_blocks(template)]
    if question.headings:
        blocks = [without_marks(block) for block in blocks]
    return question.prompt + "\n\n".join(f"[{number}]\n{marker.sub('[Image]', block)}" for number, block in enumerate(blocks))


def _read(answer: str, question: _Question) -> tuple[list[Edit], list[Named] | None] | None:
    """The edits and the headings of an answer; None when one that was asked for is not there."""
    edits = read_answer(answer) if question.tables else []
    named = read_headings(answer) if question.headings else None
    return None if edits is None or (question.headings and named is None) else (edits, named)


async def _refined_text(refiner: PageRefiner, template: str, page: PagePicture, marker: Any, question: _Question) -> _Refined | None:
    """The text of a page with the corrections of the model; None when it gave none that can be read.

    It is asked a second time in two cases, a few pages in a hundred. A blank answer came now and then, and the same page was right
    the next time. An edit that is right but for a lost word is told what it lost: what passed the first time stays, the headings
    too, and the second answer only fills the rest. That question is about the tables alone
    (Pinned by: test_tables.py::TestASecondQuestion; docs/decisions/tables-by-model.md)."""
    prompt = _prompt(template, marker, question)
    answer = await _answer(refiner, prompt, page)
    if answer is None:
        return None
    read = _read(answer, question)
    if read is None:
        answer = await _answer(refiner, prompt, page)
        read = None if answer is None else _read(answer, question)
        return None if read is None else _written(await _applied(template, read, page, marker))
    edits, named = read
    first = await _applied(template, read, page, marker)
    if first is None or not first[0].mistakes:
        return _written(first)
    tables = _QUESTIONS[frozenset({"tables"})]
    again = await _answer(refiner, _prompt(template, marker, tables) + _AGAIN.format(answer=answer, mistakes="\n".join(_MISTAKE.format(
        blocks=list(mistake.blocks), missing=json.dumps(mistake.missing, ensure_ascii=False),
        added=json.dumps(mistake.added, ensure_ascii=False)) for mistake in first[0].mistakes)), page)
    more = read_answer(again) if again is not None else None
    second = await _applied(template, ([*first[0].taken, *more], named), page, marker) if more else None
    return _written(second or first)


def _written(applied: tuple[Applied, str] | None) -> _Refined | None:
    return None if applied is None else _Refined(applied[1], applied[0].text, bool(applied[0].taken))


async def _applied(template: str, read: tuple[list[Edit], list[Named] | None], page: PagePicture,
                   marker: Any) -> tuple[Applied, str] | None:
    """The page with the edits that pass, and the same with the headings."""
    edits, named = read

    def apply() -> tuple[Applied, str]:
        applied = apply_edits(template, edits, page.words, marker)
        return applied, applied.text if named is None else with_headings(applied.text, applied.places, named, marker)

    # In a thread: the checks of a page full of tables take a while, and other calls wait in this loop
    try:
        return await asyncio.to_thread(apply)
    except Exception:  # noqa: BLE001 - whatever a model can answer, it costs one page and not the answers of the others
        return None


async def _levelled(refiner: PageRefiner, sections: list[Section], marker: Any) -> tuple[dict[int, str], bool]:
    """The text of each page whose headings got other levels, and whether some got none.

    How deep a heading stands cannot be seen on its page, so they are asked for together. `sections` are the pages the model answered
    for, now or in an earlier call, and no others: nothing of a page that was not to be sent is
    (Pinned by: test_headings_by_model.py::TestLevels::test_nothing_of_a_page_left_out_is_sent)."""
    found = [(section, heading) for section in sections for heading in headings_of(section.template)]
    lines = [f"(page {section.index}) {' '.join(marker.sub('[Image]', heading.title).split())[:_LEVELS_TEXT]}" for section, heading in found]
    levels: list[int | None] = []
    for start in range(0, len(lines), _LEVELS_AT_ONCE):
        part = lines[start:start + _LEVELS_AT_ONCE]
        shown = range(max(start - _LEVELS_SHOWN, 0), start)
        before = "\n".join(f"level {levels[at]}: {lines[at].partition(') ')[2]}" for at in shown if levels[at] is not None)
        prompt = (LEVELS_PROMPT + (_LEVELS_BEFORE.format(before=before) if before else "")
                  + "\n".join(f"{number}. {line}" for number, line in enumerate(part, 1)))
        given: list[int | None] = [None] * len(part)
        for _ in range(2):   # as for a page: a blank answer, or one that leaves some out, is asked for once more
            answer = await _answer(refiner, prompt, None)
            if answer is None:
                break
            given = [level or more for level, more in zip(given, _read_levels(answer, len(part)), strict=True)]
            if None not in given:
                break
        levels += given
        if not any(given):   # the rest would fail the same way, one paid call after another
            break
    levels += [None] * (len(lines) - len(levels))
    missing = None in levels
    changed, at = {}, 0
    for section in sections:
        count = len(headings_of(section.template))
        text = with_levels(section.template, levels[at:at + count])
        at += count
        if text != section.template:
            changed[section.index] = text
    return changed, missing


def _read_levels(answer: str, count: int) -> list[int | None]:
    """The level of each of `count` headings in an answer, None for one it left out."""
    start, end = answer.find("{"), answer.rfind("}")
    try:
        given = json.loads(answer[start:end + 1]) if 0 <= start < end else {}
    except (ValueError, RecursionError):
        given = {}
    return [level if type(level := given.get(str(number))) is int and level > 0 else None for number in range(1, count + 1)]


async def _answer(refiner: PageRefiner, prompt: str, page: PagePicture | None) -> str | None:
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
