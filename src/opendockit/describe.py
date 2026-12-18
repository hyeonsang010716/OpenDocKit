"""Image → text (vision model). Describes and OCRs images with a vision model of OpenAI, Anthropic or Google (`OpenAIImageDescriber`,
`AnthropicImageDescriber`, `GeminiImageDescriber`; `image_describer` picks one by name) and fills the result into their place in the body.

Conversion (`convert`) is synchronous and offline; this is the only module that uses the network. A description failure is
not a conversion failure — that image keeps its placeholder text and only a warning is added.
"""

import asyncio
import base64
from collections import Counter
from dataclasses import replace
import re
from typing import Any, Protocol
from weakref import WeakKeyDictionary

from opendockit.converter import image_length_bound, quote_widths, render
from opendockit.markdown import clean_text
from opendockit.models import ConversionResult, DocumentImage, ImageKind, image_marker_pattern


# The default vision model — a project decision (the GPT-5.6 tier). When changing it, check it again against the live OpenAI API
# (it passed after the switch to terra on 2026-10-07). History: the previous default, gpt-6-luna, was chosen with 4 runs on a dense
# 40-line A4 scan and 8 runs on smudged text — gpt-4o-mini made up numbers (0 of the 40 lines matched the original), and
# gpt-4.1-mini and gpt-4o made up characters they could not read (docs/design.md).
# The SKIP and text-check defenses below were observed with gpt-4o-mini, but they stay regardless of the model.
DEFAULT_MODEL = "gpt-5.6-terra"
# The default models of the other two providers: the model Anthropic names as its default and the one Google's guide to
# reading images uses. `gemini-4-hydrogen` read the pictures of the scorecard's corpus on 2026-11-29; the Anthropic default was
# not run against the live API when it was added (no key at hand) and is to be checked the same way before it is relied on.
DEFAULT_ANTHROPIC_MODEL = "claude-opus-5-5"
DEFAULT_GEMINI_MODEL = "gemini-4-hydrogen"

_COMMON_RULES = """\
- Transcribe all the text in the image exactly as written, leaving nothing out. Do not translate or summarize it.
- Write a table as a Markdown table, a chart as its title, axes, legend and values in a Markdown table, and a diagram or flowchart \
as a list of its components and how they are connected.
- For a value that is unreadable or uncertain, do not guess; write "(illegible)".
- Do not make up information that is not visible in the image (year, unit, source, company name, etc.).
- Write only the content, with no preamble ("This image shows…"), no closing remark and no code block. Write Markdown in the same \
language as the text in the image (or, if it has no text, the language of the surrounding document context)."""

FIGURE_PROMPT = f"""\
Turn an image from a document into text that can be used for search and question answering.
- On the first line, summarize what the image is in one sentence (e.g. "A bar chart comparing sales by region").
- For a photo, describe concisely only the subjects and situation that matter in the document context.
{_COMMON_RULES}
- If there is even one readable letter or number, never answer SKIP; transcribe that text.
- Only when the image is an icon, decorative pattern, background or blank image with no text at all and no information, output \
the single word SKIP and nothing else."""

# What a scanned page is asked. Deliberate: asked only to "write headings with #", a model made a heading of every subtitle,
# list line and bold sentence (148 headings on 91 scanned pages of press releases whose originals have 46), wrote an
# account of every logo (120 "[Figure] … logo" lines), and read a letterhead with a look-alike of another script
# ('保도참고자료' for '보도참고자료'). Measured with Claude Sonnet 5.5 on scanned twins of Korean press releases against their
# HWPX (evals/README.md): 0.639 to 0.712 overall on the twenty documents the wording was written on, 0.713 to 0.738 on
# twenty others (Pinned by: test_image_providers.py::TestPagePrompt).
PAGE_PROMPT = f"""\
This is a (scanned) document page whose text exists only as an image. Transcribe the page content in reading order, leaving nothing out.
- Write a heading with # only where the page sets a title apart: the title of the document or of a section, on a line of its own, \
larger or heavier than the text around it. A subtitle under a title, a line of a list, a sentence in bold, a caption and a label are \
not headings; write them as plain text or as list items.
- Write lists with - and tables as Markdown tables. Leave out page numbers and running headers.
- Write a picture or figure on the page in its place as "[Figure] one-line description". Leave out logos, emblems, seals and ornaments.
- Write every character and mark as it is printed: do not replace a character by one of another script that looks like it, keep \
brackets, quotation marks and symbols as they are, and do not put a backslash before a mark.
{_COMMON_RULES}"""

STANDALONE_PROMPT = f"""\
Turn an image uploaded by the user into text that can be used for search and question answering.
- On the first line, summarize what the image is in one sentence.
- For an image that is mainly text, such as a document, screen or sign, transcribe all of the text; for a photo, describe the \
subjects, situation and notable features.
{_COMMON_RULES}"""

# The check prompt asked once more for a picture that got a "no information" answer. It makes the model look only at the text,
# with no description, which reduces the wobble.
TEXT_CHECK_PROMPT = """\
Transcribe every letter and number visible in the image exactly as written. Write only the transcribed text, with no translation, \
no description and no preamble.
If there is no text at all, output the single word NONE and nothing else."""

# What a describer made with `transcribe=True` asks of a picture inside a document or uploaded by itself: its letters and
# nothing else, as a reader of text gives them. No context and no alt text go with it, which could come back as text read.
# The answer for a picture without text is a word no picture holds. Deliberate: whether an answer in ordinary words says
# "no text" or is the text cannot be told ("NONE" heads a legend, "no text" stands in a form), and two attempts at
# telling it by patterns each removed text a review then showed (docs/decisions/images.md).
NO_TEXT = "NO_TEXT_IN_IMAGE"
TRANSCRIBE_PROMPT = f"""\
Transcribe every letter and number visible in the image exactly as written, in reading order, one line of the image per line. \
Write only the transcribed text: no description, no translation, no preamble, no Markdown table and no code block. \
For a value that is unreadable, write nothing. If there is no text at all, output {NO_TEXT} and nothing else."""

# The note attached for a long picture cut into tiles (`DocumentImage.tiles`). Neighboring tiles overlap a little.
_TILES_NOTE = ("The image is long, so it is sent as {count} tile(s) cut in order along its long side (top → bottom or left → right). "
               "Neighboring tiles overlap slightly at their edges. Treat them as one image and transcribe them continuously, "
               "without writing the overlapping part twice.")
_PROMPTS = {ImageKind.FIGURE: FIGURE_PROMPT, ImageKind.PAGE: PAGE_PROMPT, ImageKind.STANDALONE: STANDALONE_PROMPT}
# Answers taken to mean a picture with no information: "SKIP" and its decorated forms ("(SKIP)", "`SKIP`", "**SKIP**"),
# "(illegible)" / "(판독 불가)", and short answers that only claim emptiness such as "빈 이미지" (empty image), "내용 없음" (no content)
# or "blank". The real gpt-4o-mini answered like this for patterns with no text, and sometimes for pictures of text too.
# Such an answer does not remove the picture right away; the text check is asked once more (OpenAIImageDescriber.describe).
_NO_CONTENT = re.compile(
    r"(?:\W|skip|none|판독\s*불가|illegible|unreadable|빈\s*(?:이미지|그림|화면)|내용\s*(?:이\s*)?없음|비어\s*있음"
    r"|blank(?:\s*image)?|empty(?:\s*image)?)*",
    re.IGNORECASE,
)
# The model words its claim of emptiness differently every time ("비어 있는 이미지.\n\nSKIP" (an empty image), "이 이미지는 비어 있는
# 도식입니다" (this image is an empty diagram)). A short answer containing such an expression gets the text check. A long description
# (one describing an empty form, say) has content, so it is left alone.
_EMPTY_CLAIM = re.compile(r"비어\s*있|빈\s*(?:이미지|그림|화면|도식)|내용\s*(?:이\s*)?없|판독\s*불가|illegible|unreadable|blank|empty|skip",
                          re.IGNORECASE)
_EMPTY_CLAIM_MAX_CHARS = 80
_MISSING_EXTRA = 'OpenAIImageDescriber needs the optional vision dependencies: pip install "opendockit[openai]"'
_MISSING_ANTHROPIC_EXTRA = 'AnthropicImageDescriber needs the optional vision dependencies: pip install "opendockit[anthropic]"'
_MISSING_GEMINI_EXTRA = 'GeminiImageDescriber needs the optional vision dependencies: pip install "opendockit[gemini]"'
_MISSING_ANTHROPIC_KEY = "No Anthropic credentials were found. Set the ANTHROPIC_API_KEY environment variable."
_UNKNOWN_PROVIDER = "The vision provider must be one of: openai, anthropic, gemini."
# The longest answer asked of Anthropic's model for one picture: a dense page is a few thousand tokens, and the request is
# not streamed, so the answer has to come within the HTTP timeout
_ANTHROPIC_MAX_TOKENS = 16000
# Why a model ended an answer before it was complete, as the providers and their LangChain models name it (in lower case):
# the limit on its length or the context window, or a filter or a refusal that stopped it in the middle
_ENDED_EARLY = frozenset((
    "length", "max_tokens", "max_output_tokens", "model_length", "model_context_window_exceeded", "continuation",
    "content_filter", "content_filtered", "safety", "recitation", "language", "blocklist", "prohibited_content", "spii",
    "other", "refusal", "guardrail_intervened",
))


class _CutAnswer(str):
    """An answer the model ended before it was complete (`_ENDED_EARLY`). A `str`, so that whoever calls `describe` gets the text
    it always got; `describe_images` marks the picture with it (`DocumentImage.cut_short`)."""


def _answer(text: str, reason: object) -> str:
    """The text of an answer, as a `_CutAnswer` when `reason` (a name, or the member of an SDK's enum) says it was cut."""
    name = getattr(reason, "name", None) or reason
    return _CutAnswer(text) if isinstance(name, str) and name.lower() in _ENDED_EARLY else text


class ImageDescriber(Protocol):
    """Turn one image into text. Return "SKIP" for decoration with no information."""

    async def describe(self, image: DocumentImage) -> str: ...


class _TwoPassDescriber:
    """What the describers of every provider share: the prompt of each kind of picture and the second look at a picture
    the first answer called empty. A provider gives `_ask`, one call with a prompt and the picture (or its tiles).

    Made with `transcribe=True`, a describer asks only for the text in a picture (`TRANSCRIBE_PROMPT`): no summary, no
    table of a chart's values, no account of a photo. Deliberate, and not the default: a description says what a chart
    shows and gives a table its rows, and a transcription gives the words of the picture and no others, as a reader of
    text does (docs/decisions/images.md). A picture without text is then one without content. A scanned page is asked
    for as ever, its text in its structure (Pinned by: test_image_providers.py::TestTranscribe).
    """

    _transcribe = False

    async def describe(self, image: DocumentImage) -> str:
        """When a picture is judged "no information" (SKIP, illegible, an empty-claim answer), ask once more with a text-only check.

        Deliberate: the real gpt-4o-mini answered "(판독 불가)" (illegible) about a third of the time even for pictures of sharp
        text. Trusting the first answer and removing the picture as decoration loses the content. SKIP is returned only when
        both passes say there is no text (Pinned by: test_image.py::TestNoContentSecondOpinion).
        The first answer is replaced by the text-check answer only when the first answer did not read the picture (a
        no-information answer, or an "it is empty" claim sharing no word with the text the check found). If they share words,
        the first answer is a description that did read the picture, so it is kept, and the found text is appended only when
        it contains something the first answer lacks (`_merge_second_look`).
        A blank answer ("", whitespace, code fences only) is not a 'no text' verdict; it is no answer. Decoration (SKIP) is only
        for when both passes **answered** that there is no text; if the text check is blank, or the first answer is blank and the
        text check says NONE, a blank answer is returned so that `describe_images` records a failure (calling it again asks
        again). Previously a blank answer became SKIP through `is_no_content("")` and the picture was removed without a warning
        (Pinned by: test_image.py::TestNoContentSecondOpinion::test_empty_answer_in_either_pass_is_a_failure_not_a_decoration).
        """
        if self._transcribe and image.kind is not ImageKind.PAGE:
            return await self._transcribed(image)
        prompt = _PROMPTS[image.kind]
        if image.kind is ImageKind.FIGURE and image.context:
            prompt += f"\n\nDocument context for reference (the body text right before the image):\n{image.context}"
        if image.alt:
            prompt += f"\n\nAlt text provided by the author: {image.alt}"
        answer = await self._ask(prompt, image)
        if image.kind is not ImageKind.FIGURE or not needs_second_look(answer):
            return answer

        text = await self._ask(TEXT_CHECK_PROMPT, image)
        if _is_blank(text) or (is_no_content(text) and _is_blank(answer)):
            return ""
        if is_no_content(text):
            # An answer cut in its middle had read something: it is not removed as decoration on the other's word
            return answer if isinstance(answer, _CutAnswer) and not is_no_content(answer) else "SKIP"
        merged = _merge_second_look(answer, text)
        # A cut text check leaves open what else the picture says, also when all it gave is in the first answer. A cut first
        # answer does not count once the text of the check stands in its place
        # (Pinned by: test_image_providers.py::TestAnswersCutShort::test_after_a_second_look_the_answers_that_are_kept_count).
        cut = isinstance(text, _CutAnswer) or (isinstance(answer, _CutAnswer) and merged is not text)
        return _CutAnswer(merged) if cut else merged

    async def _transcribed(self, image: DocumentImage) -> str:
        """The text of a picture and nothing else.

        The answer of no text (`NO_TEXT`), and a short answer that reads like a claim of emptiness ("(illegible)",
        "The image is blank", and "Leave blank", which may be the text), is asked for once more, as the answer of a
        description is and for the same reason. The picture is one without content (SKIP) only when both answers are
        `NO_TEXT` and nothing else. Text read in the second answer is the text. Anything else is no answer (one answer
        `NO_TEXT` and the other not text for certain, the word beside other words, or a second answer that still says
        only "illegible"): a blank one, a failure with a warning that the next call asks again, never a picture
        removed on one answer and never the word written into the document
        (Pinned by: test_image_providers.py::TestTranscribe::test_a_picture_is_without_text_only_when_two_answers_say_so,
        test_answers_that_disagree_are_no_answer)."""
        answer = _as_read(await self._ask(TRANSCRIBE_PROMPT, image))
        if not answer or not (_holds_the_word(answer) or needs_second_look(answer)):
            return answer
        again = _as_read(await self._ask(TRANSCRIBE_PROMPT, image))
        if not again:
            return ""
        if _says_no_text(again):
            return "SKIP" if _says_no_text(answer) else ""
        # The word among other words is neither: no picture holds it, and what stands beside it may be the text.
        # Words that only claim emptiness ("(illegible)", "blank") are no text read; marks alone ("?") may be the text
        return "" if _holds_the_word(again) or (is_no_content(again) and re.search(r"\w", again)) else again

    async def _ask(self, prompt: str, image: DocumentImage | None) -> str:
        raise NotImplementedError


def _pictures(prompt: str, image: DocumentImage | None) -> tuple[str, tuple[bytes, ...]]:
    """The prompt and the pictures to send for `image`, none for a question without one (`refine.py`). A very tall picture
    is sent as its tiles, cut in order, instead of the downscaled whole — shrunk whole, the text cannot be read
    (`DocumentImage.tiles`) — with a note saying so."""
    if image is None:
        return prompt, ()
    if image.tiles:
        return f"{prompt}\n\n{_TILES_NOTE.format(count=len(image.tiles))}", image.tiles
    return prompt, (image.data,)


class OpenAIImageDescriber(_TwoPassDescriber):
    """Describe images with LangChain `ChatOpenAI` (a vision model).

    Pass an already-built LangChain chat model as `model` and its configuration (key, retries, timeout) is used as is (this
    assumes a server running on one event loop). Without one, a new `ChatOpenAI` is created from `model_name`; it reads
    `OPENAI_API_KEY` from the environment and needs the optional extra `pip install "opendockit[openai]"`.
    `detail="high"` is needed for OCR of small text and tables. Use "low" to cut cost (large text and rough descriptions only).

    Deliberate: a model created here is made **separately for each event loop** and given its own HTTP client. The default
    async client of langchain_openai is a process-global cache bound to the loop that first used it, so workers and scripts
    that call asyncio.run several times failed with "Event loop is closed" from the second call on
    (Pinned by: test_image.py::test_openai_describer_uses_separate_http_client_per_event_loop).
    """

    def __init__(self, model: Any = None, *, model_name: str = DEFAULT_MODEL, detail: str = "high",
                 timeout: float = 120.0, max_retries: int = 2, transcribe: bool = False) -> None:
        self._model = model
        self._transcribe = transcribe
        self._model_name = model_name
        self._timeout = timeout
        self._max_retries = max_retries
        self._detail = detail
        self._per_loop: WeakKeyDictionary[asyncio.AbstractEventLoop, Any] = WeakKeyDictionary()

    def _chat_model(self) -> Any:
        if self._model is not None:
            return self._model
        loop = asyncio.get_running_loop()
        model = self._per_loop.get(loop)
        if model is None:
            _forget_closed_loops(self._per_loop, lambda model: model.http_async_client.aclose())
            try:
                import httpx
                from langchain_openai import ChatOpenAI
            except ImportError as exc:
                raise ImportError(_MISSING_EXTRA) from exc

            model = ChatOpenAI(model=self._model_name, timeout=self._timeout, max_retries=self._max_retries,
                               http_async_client=httpx.AsyncClient(timeout=self._timeout))
            self._per_loop[loop] = model
        return model

    def check(self) -> None:
        """Build the chat model now, so a missing `opendockit[openai]` extra or API key raises here instead of later.

        `describe_images` treats every failed call as a warning on that image, which hides a setup problem behind
        "could not be described". Call this once at startup (inside a running event loop) to fail fast; the CLI does
        (Pinned by: test_cli.py::TestDescribeSetup). A model passed in by the caller is not checked.
        """
        self._chat_model()

    async def aclose(self) -> None:
        """Close the HTTP client created here for the current event loop. Call it before ending the loop (a CLI with a single asyncio.run, etc.).

        The client of a closed loop cannot be closed without that loop, so without this call the connections stay open until
        the loop is gone. A model passed in belongs to the caller and is not closed
        (Pinned by: test_image.py::test_openai_describer_closes_the_http_client_of_the_current_event_loop).
        """
        model = self._per_loop.pop(asyncio.get_running_loop(), None)
        if model is not None:
            await model.http_async_client.aclose()

    async def _ask(self, prompt: str, image: DocumentImage | None) -> str:
        try:
            from langchain_core.messages import HumanMessage
        except ImportError as exc:
            raise ImportError(_MISSING_EXTRA) from exc

        prompt, pictures = _pictures(prompt, image)
        message = HumanMessage(content=[
            {"type": "text", "text": prompt},
            *({"type": "image_url", "image_url": {"url": f"data:{image.mime_type};base64,{base64.b64encode(picture).decode()}",
                                                  "detail": self._detail}} for picture in pictures),
        ])
        response = await self._chat_model().ainvoke([message])
        return _answer(response.text, _langchain_stop(getattr(response, "response_metadata", None)))


def _langchain_stop(metadata: object) -> object:
    """Why the model behind a LangChain chat model ended its answer, from the `response_metadata` of the message. Each
    integration hands on its provider's own name for it; the Responses API of OpenAI says it of the whole response."""
    if not isinstance(metadata, dict):
        return None
    details = metadata.get("incomplete_details")
    if isinstance(details, dict) and details.get("reason"):
        return details["reason"]
    return next((metadata[key] for key in ("finish_reason", "stop_reason", "stopReason", "done_reason") if metadata.get(key)), None)


class AnthropicImageDescriber(_TwoPassDescriber):
    """Describe images with a Claude model through Anthropic's own SDK (`pip install "opendockit[anthropic]"`).

    Pass an already-built `anthropic.AsyncAnthropic` (or the client of a cloud platform with the same `messages.create`)
    as `client` and it is used as is and not closed. Without one, a client is created for each event loop, as
    `OpenAIImageDescriber` does and for the same reason; it reads `ANTHROPIC_API_KEY` from the environment.

    An answer the model declined to give (`stop_reason` "refusal") is no answer: a blank one, which `describe_images`
    records as a failure with a warning, never as a picture without content
    (Pinned by: test_image_providers.py::TestAnthropic::test_a_refusal_is_a_failure_not_a_decoration).
    """

    def __init__(self, client: Any = None, *, model_name: str = DEFAULT_ANTHROPIC_MODEL, timeout: float = 120.0,
                 max_retries: int = 2, transcribe: bool = False) -> None:
        self._client = client
        self._transcribe = transcribe
        self._model_name = model_name
        self._timeout = timeout
        self._max_retries = max_retries
        self._per_loop: WeakKeyDictionary[asyncio.AbstractEventLoop, Any] = WeakKeyDictionary()

    def _anthropic(self) -> Any:
        if self._client is not None:
            return self._client
        loop = asyncio.get_running_loop()
        client = self._per_loop.get(loop)
        if client is None:
            _forget_closed_loops(self._per_loop, lambda client: client.close())
            try:
                from anthropic import AsyncAnthropic
            except ImportError as exc:
                raise ImportError(_MISSING_ANTHROPIC_EXTRA) from exc

            client = AsyncAnthropic(timeout=self._timeout, max_retries=self._max_retries)
            self._per_loop[loop] = client
        return client

    def check(self) -> None:
        """Build the client now, so a missing `opendockit[anthropic]` extra or key raises here instead of later (see
        `OpenAIImageDescriber.check`). The SDK itself does not complain of a missing key until the first call; this
        does, by what the client resolved. A client passed in by the caller is not checked."""
        client = self._anthropic()
        # What the SDK resolved for itself: a key, a token, or the credentials of a profile or a workload identity
        if self._client is None and not any(getattr(client, name, None) for name in ("api_key", "auth_token", "credentials")):
            raise RuntimeError(_MISSING_ANTHROPIC_KEY)

    async def aclose(self) -> None:
        """Close the client created here for the current event loop (see `OpenAIImageDescriber.aclose`)."""
        client = self._per_loop.pop(asyncio.get_running_loop(), None)
        if client is not None:
            await client.close()

    async def _ask(self, prompt: str, image: DocumentImage | None) -> str:
        prompt, pictures = _pictures(prompt, image)
        response = await self._anthropic().messages.create(
            model=self._model_name, max_tokens=_ANTHROPIC_MAX_TOKENS,
            messages=[{"role": "user", "content": [
                *({"type": "image", "source": {"type": "base64", "media_type": image.mime_type,
                                               "data": base64.standard_b64encode(picture).decode()}} for picture in pictures),
                {"type": "text", "text": prompt},
            ]}])
        if response.stop_reason == "refusal":
            return ""
        return _answer("".join(block.text for block in response.content if block.type == "text"), response.stop_reason)


class GeminiImageDescriber(_TwoPassDescriber):
    """Describe images with a Gemini model through Google's `google-genai` SDK (`pip install "opendockit[gemini]"`).

    Pass an already-built `google.genai.Client` as `client` and it is used as is and not closed. Without one, a client
    is created for each event loop, as `OpenAIImageDescriber` does and for the same reason; it reads `GEMINI_API_KEY`
    (or `GOOGLE_API_KEY`) from the environment.

    An answer without text (a picture the model's filters stopped) is a blank one, which `describe_images` records as a
    failure with a warning (Pinned by: test_image_providers.py::TestGemini::test_an_answer_without_text_is_a_failure).
    """

    def __init__(self, client: Any = None, *, model_name: str = DEFAULT_GEMINI_MODEL, timeout: float = 120.0,
                 max_retries: int = 2, transcribe: bool = False) -> None:
        self._client = client
        self._transcribe = transcribe
        self._model_name = model_name
        self._timeout = timeout
        self._max_retries = max_retries
        self._per_loop: WeakKeyDictionary[asyncio.AbstractEventLoop, Any] = WeakKeyDictionary()

    def _gemini(self) -> Any:
        if self._client is not None:
            return self._client
        loop = asyncio.get_running_loop()
        client = self._per_loop.get(loop)
        if client is None:
            _forget_closed_loops(self._per_loop, _close_gemini)
            try:
                from google import genai
                from google.genai import types
            except ImportError as exc:
                raise ImportError(_MISSING_GEMINI_EXTRA) from exc

            # The SDK counts its timeout in milliseconds (0 would be none at all) and its attempts with the first one;
            # it tries again after an answer of the server, not after a timeout
            client = genai.Client(http_options=types.HttpOptions(
                timeout=max(int(self._timeout * 1000), 1), retry_options=types.HttpRetryOptions(attempts=self._max_retries + 1)))
            self._per_loop[loop] = client
        return client

    def check(self) -> None:
        """Build the client now, so a missing `opendockit[gemini]` extra or API key raises here instead of later (see
        `OpenAIImageDescriber.check`). A client passed in by the caller is not checked."""
        self._gemini()

    async def aclose(self) -> None:
        """Close the client created here for the current event loop (see `OpenAIImageDescriber.aclose`)."""
        await _close_gemini(self._per_loop.pop(asyncio.get_running_loop(), None))

    async def _ask(self, prompt: str, image: DocumentImage | None) -> str:
        try:
            from google.genai import types
        except ImportError as exc:
            raise ImportError(_MISSING_GEMINI_EXTRA) from exc

        prompt, pictures = _pictures(prompt, image)
        response = await self._gemini().aio.models.generate_content(
            model=self._model_name,
            contents=[prompt, *(types.Part.from_bytes(data=picture, mime_type=image.mime_type) for picture in pictures)])
        candidates = getattr(response, "candidates", None)
        return _answer(response.text or "", getattr(candidates[0], "finish_reason", None) if candidates else None)


async def _close_gemini(client: Any) -> None:
    close = getattr(getattr(client, "aio", None), "aclose", None)   # an older release of the SDK has none
    if close is not None:
        await close()


# The describers `image_describer` knows by the name of their provider, each with its default model
PROVIDERS: dict[str, tuple[type, str]] = {
    "openai": (OpenAIImageDescriber, DEFAULT_MODEL),
    "anthropic": (AnthropicImageDescriber, DEFAULT_ANTHROPIC_MODEL),
    "gemini": (GeminiImageDescriber, DEFAULT_GEMINI_MODEL),
}


def image_describer(provider: str = "openai", *, model_name: str | None = None, **options: Any) -> Any:
    """The describer of a provider by its name ("openai", "anthropic" or "gemini"), with that provider's default model
    unless `model_name` is given; `options` (`timeout`, `max_retries`, `transcribe`, …) go to its constructor. Each needs its own
    optional extra and reads its own key from the environment (`OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `GEMINI_API_KEY`).
    Another name raises ValueError."""
    if provider not in PROVIDERS:
        raise ValueError(_UNKNOWN_PROVIDER)
    describer, default = PROVIDERS[provider]
    return describer(model_name=model_name or default, **options)


async def describe_images(result: ConversionResult, describer: ImageDescriber, *,
                          max_concurrency: int = 8) -> ConversionResult:
    """Describe `result.images` and return a new result with the descriptions put in their place in the body (the original is not changed).

    Images already described or judged decorative are not asked about again. An image whose call failed is marked `failed`
    and gets a warning; calling this function again with the returned result retries only the failed images
    (Pinned by: test_image.py::test_describing_again_retries_only_failed_images_and_clears_warning).

    The character count is added up as each description is filled in; once it goes over the limit (`options.max_chars`), the
    remaining calls are cancelled and the result comes back as `exceeded`. Nothing is done to a result that is already over
    (Pinned by: test_image.py::test_description_stops_once_the_character_limit_is_exceeded).
    """
    finished: dict[int, DocumentImage] = {}
    limit = result.options.max_chars
    headroom = None if limit is None else limit - _floor_length(result, finished)
    if headroom is not None and headroom < 0:
        return result
    semaphore = asyncio.Semaphore(max(max_concurrency, 1))
    # When the answer that crosses the limit came back, the call waiting on the semaphore was sent before the loop below had
    # looked at that answer: one paid call per free slot after the limit was known to be exceeded (8 of 8 with the default
    # concurrency), and with a describer that answers without waiting, every remaining picture. Each answer is now counted
    # (`settle`) before its slot is given up, and a call that gets a slot after the limit was crossed is not sent. Which
    # descriptions are kept is the same: the answers are counted in the order they come back, as before
    # (Pinned by: test_image.py::TestResourceBounds::test_no_call_is_sent_once_the_limit_is_known_to_be_exceeded).
    stopped = False
    pattern = image_marker_pattern(result.marker_key)
    # When the placeholder of one picture appears several times, its description goes in that many times. The bound on the
    # increase has to be multiplied by that count for the stopping point to be the same even when rendering is skipped
    # (Pinned by: test_image.py::TestResourceBounds::test_description_stops_at_the_same_image_when_a_placeholder_appears_more_than_once).
    occurrences = Counter(int(found) for section in result.sections for found in pattern.findall(section.template))
    quotes = quote_widths(result.sections, pattern)

    def settle(image: DocumentImage) -> None:
        """Count one answer against the limit, and stop every other call once the result is surely over it."""
        nonlocal headroom, stopped
        if stopped:
            return
        finished[image.id] = image
        if limit is None or headroom is None:
            return
        # Rendering the body takes time proportional to the document length, so doing it per picture is quadratic in the number
        # of pictures (25 seconds for 3,332 pictures). Only subtract the most characters one picture can add, and render for
        # an exact decision only when the headroom runs out. The stopping point is the same as when rendering every time
        # (Pinned by: test_image.py::TestResourceBounds::test_description_stops_at_exactly_the_image_that_crosses_the_limit).
        headroom -= image_length_bound(image, result.fallbacks, quotes.get(image.id, 0)) * max(occurrences[image.id], 1)
        if headroom < 0:
            headroom = limit - _floor_length(result, finished)
            if headroom < 0:
                stopped = True
                current = asyncio.current_task()
                for task in tasks:
                    if task is not current:
                        task.cancel()

    async def run(image: DocumentImage) -> None:
        if stopped:
            return
        if image.description or image.decorative:
            settle(image)
            return
        async with semaphore:
            if stopped:   # the slot came free after the limit was crossed
                return
            settle(await answered(image))

    async def answered(image: DocumentImage) -> DocumentImage:
        try:
            answer = await describer.describe(image)
            text = _answer_text(answer)
        except Exception:  # noqa: BLE001 — description is best-effort. Leave the placeholder text and report it with a warning.
            return replace(image, failed=True, cut_short=False)
        except asyncio.CancelledError:
            # A CancelledError the describer (a library inside it) raised by itself is a failure of this picture. Propagated
            # as is, it killed the whole aconvert although the outside was not cancelled, losing the descriptions of the
            # other pictures too. Only a real cancellation (cancel arrived at this task) is propagated
            # (Pinned by: test_image.py::TestAuditedImageGaps::test_describer_that_raises_cancelled_error_itself_fails_only_that_image,
            # test_cancelling_aconvert_still_cancels_it).
            current = asyncio.current_task()
            if current is None or current.cancelling():
                raise
            return replace(image, failed=True, cut_short=False)

        text = clean_text(_strip_code_fence(text))
        if not text or (image.kind is not ImageKind.FIGURE and is_no_content(text)):
            # A blank answer ("", None) is not an answer (a truncated response, empty content) — treated as decoration like SKIP,
            # the picture vanished without a warning. A SKIP-like answer for a scanned page or an uploaded picture is the same:
            # keeping the text makes 'SKIP' the body, and removing it makes the whole document vanish. Report a failure; calling
            # again retries
            # (Pinned by: test_image.py::TestDescribeImages::test_completely_empty_answer_for_a_figure_is_a_failure_not_a_decoration,
            # test_skip_answer_for_an_uploaded_image_is_a_failure, test_skip_answer_for_a_scanned_page_is_a_failure,
            # TestStandaloneImage::test_empty_answer_for_uploaded_image_is_reported_as_failed).
            return replace(image, failed=True, cut_short=False)
        if image.kind is ImageKind.FIGURE and is_no_content(text):
            return replace(image, decorative=True, failed=False, cut_short=False)
        # What was read is kept: the limit may be one the caller set on their own model, and a page read for the most part
        # is worth more than none of it. Only the warning of `render` tells it is not all
        # (Pinned by: test_image_providers.py::TestAnswersCutShort).
        return replace(image, description=text, failed=False, cut_short=isinstance(answer, _CutAnswer))

    tasks = [asyncio.ensure_future(run(image)) for image in result.images if _is_pending(image)]
    try:
        if tasks:
            # Until every call has ended, or the first one raised: an error `run` does not catch ends the call at once, as it
            # did, and the calls still under way are cancelled below instead of being waited for
            # (Pinned by: test_image.py::TestResourceBounds::test_an_error_after_an_answer_ends_the_call_without_waiting_for_the_others).
            await asyncio.wait(tasks, return_when=asyncio.FIRST_EXCEPTION)
        for task in tasks:   # what `run` does not catch (KeyboardInterrupt from the describer) ends the call, as before
            if task.done() and not task.cancelled() and task.exception() is not None:
                raise task.exception()
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
    return render(replace(result, images=[finished.get(image.id, image) for image in result.images]))


def _answer_text(answer: Any) -> str:
    """Turn the describer's answer into text. For a list of content parts, like a LangChain chat model's `content`, join only the text parts.

    An answer that is not text fails only that picture (exception → `failed`). Previously an AttributeError leaked out of
    `aconvert` and every other picture was lost too
    (Pinned by: test_image.py::TestDescribeImages::test_describer_answer_that_is_not_text_fails_only_that_image).
    """
    if answer is None or isinstance(answer, str):
        return answer or ""
    if isinstance(answer, list):
        parts = []
        for part in answer:
            if isinstance(part, str):
                parts.append(part)
            elif isinstance(part, dict) and part.get("type") == "text" and isinstance(part.get("text"), str):
                parts.append(part["text"])
            elif not (isinstance(part, dict) and "type" in part):
                raise TypeError("unknown answer part")
        return "".join(parts)
    raise TypeError("answer is not text")


def _is_pending(image: DocumentImage) -> bool:
    return not (image.description or image.decorative)


def _floor_length(result: ConversionResult, finished: dict[int, DocumentImage]) -> int:
    """The character count assuming every picture not yet described is removed as decoration. If this is over the limit, the result surely is.

    Deliberate: the decision is not made on the body length at this moment. When a picture is judged decorative, the `[Image]`
    in its place is removed and the count goes down, so a result that looks over the limit midway can be under it when all is
    done. The body with every remaining picture removed is actually rendered, and the work stops only if that is still over
    (Pinned by: test_image.py::test_placeholders_of_images_that_turn_out_decorative_do_not_count_against_the_limit).
    Alt text is removed as well: a picture with alt text keeps '[Image: …]' even when decorative, but a short description can
    be shorter than that, so the removed form is the floor
    (Pinned by: test_image.py::TestDecorativePictureWithAltText::test_limit_is_exact_when_a_picture_with_alt_text_gets_any_answer).
    """
    images = [finished.get(image.id) or (replace(image, decorative=True, alt=None)
                                         if _is_pending(image) and image.kind is ImageKind.FIGURE else image)
              for image in result.images]
    return render(replace(result, images=images)).char_count


def needs_second_look(text: str) -> bool:
    stripped = _strip_code_fence(text or "").strip()
    return is_no_content(stripped) or (len(stripped) <= _EMPTY_CLAIM_MAX_CHARS and bool(_EMPTY_CLAIM.search(stripped)))


def _as_read(answer: str | None) -> str:
    """An answer as `describe_images` will read it: without code fences and characters that cannot be seen. A cut one stays
    marked as cut."""
    text = clean_text(_strip_code_fence(answer or ""))
    return _CutAnswer(text) if isinstance(answer, _CutAnswer) else text


def _letters(text: str) -> str:
    return re.sub(r"[\W_]+", "", text).upper()


def _says_no_text(text: str) -> bool:
    """Whether an answer to `TRANSCRIBE_PROMPT` is the word asked for a picture without text and nothing else, however
    it is dressed (`NO\\_TEXT\\_IN\\_IMAGE`, "<NO_TEXT_IN_IMAGE>", "no text in image")."""
    return _letters(text) == _letters(NO_TEXT)


def _holds_the_word(text: str) -> bool:
    """Whether the word stands anywhere in an answer: alone, with a remark, or beside text."""
    return _letters(NO_TEXT) in _letters(text)


# The tasks closing clients of ended loops, held until they are done
_LETTING_GO: set[Any] = set()


def _forget_closed_loops(per_loop: "WeakKeyDictionary[asyncio.AbstractEventLoop, Any]", close: Any) -> None:
    """Drop the clients of event loops that have ended. A client holds its loop, so the entry of a loop ended without
    `aclose` never left by itself: a describer used by a hundred `asyncio.run` kept a hundred clients and their sockets.

    `close(client)` is tried in the running loop and what it raises is dropped: it cannot succeed without the client's
    own loop, but a client let go without the attempt tries it by itself when collected, and that failure is written
    to the log as a task's exception, once for each loop (Pinned by: test_image_providers.py::TestClientsOfEndedLoops)."""
    for loop in [loop for loop in per_loop if loop.is_closed()]:
        client = per_loop.pop(loop, None)
        if client is not None:
            task = asyncio.ensure_future(_let_go(client, close))
            _LETTING_GO.add(task)
            task.add_done_callback(_LETTING_GO.discard)


async def _let_go(client: Any, close: Any) -> None:
    try:
        await close(client)
    except Exception:  # noqa: BLE001 - the client's loop is gone; there is nothing to do about it and nobody to tell
        pass


def _merge_second_look(first: str, text: str) -> str:
    """Merge the first answer with the text the text check transcribed (`text`, which is not a no-information answer).

    Replacing the first answer wholesale turned a short description that missed just one value, such as "분기별 매출 막대 차트:
    1분기 120, …, 3분기 (판독 불가)" (quarterly sales bar chart: Q1 120, …, Q3 (illegible)), into "매출 120 135" (sales 120 135)
    and the summary was lost (Pinned by: test_image.py::TestNoContentSecondOpinion::
    test_substantive_first_answer_is_not_replaced_by_the_text_check, test_text_check_adds_what_a_substantive_first_answer_missed).
    Known accepted gap: when the text check says NONE, the result is SKIP whatever the first answer was (except a blank answer —
    a failure, and one cut in its middle — kept); both are taken to have said there is no text.
    """
    first_words = _words(first)
    found = _words(text)
    if is_no_content(first) or not first_words & found:
        return text
    if found <= first_words:
        return first
    return f"{first}\n\n{text}"


def _words(text: str) -> set[str]:
    """The words (lowercased) without the 'it is empty' claim expressions. Used to compare the first answer with the text-check
    answer to see whether the first answer read the picture."""
    return set(re.findall(r"\w+", _EMPTY_CLAIM.sub(" ", _strip_code_fence(text)).lower()))


def _is_blank(text: str) -> bool:
    """Whether there is no answer (empty text, whitespace, code-fence lines only). Different from an answer saying 'no text' (`is_no_content`)."""
    return not _strip_code_fence(text or "").strip()


def is_no_content(text: str) -> bool:
    return bool(_NO_CONTENT.fullmatch(_strip_code_fence(text or "").strip()))


def _strip_code_fence(text: str) -> str:
    """Remove the ``` lines the model put in against the instructions (whether they wrap everything or a part in the middle). The
    description goes into a quote block, so a code block inside it is noise to the LLM (the real gpt-4o-mini wrapped only the
    body after the summary)."""
    return "\n".join(line for line in text.split("\n") if not line.strip().startswith("```"))
