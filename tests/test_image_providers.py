"""The describers of Anthropic and Google beside OpenAI's (`describe.py`): what each sends, what it takes for an answer,
and the choice of one by name. No call leaves the machine: each SDK's client is replaced by one that records."""

import asyncio
import base64
from types import SimpleNamespace

import pytest

from opendockit import AnthropicImageDescriber, GeminiImageDescriber, OpenAIImageDescriber, convert, image_describer
from opendockit.describe import (
    DEFAULT_ANTHROPIC_MODEL,
    DEFAULT_GEMINI_MODEL,
    DEFAULT_MODEL,
    FIGURE_PROMPT,
    NO_TEXT,
    PAGE_PROMPT,
    PROVIDERS,
    TEXT_CHECK_PROMPT,
    TRANSCRIBE_PROMPT,
    _TwoPassDescriber,
    describe_images,
)
from opendockit.models import DocumentImage, ImageKind, SectionKind
from tests import builder, has_extra


def _image(kind: ImageKind = ImageKind.FIGURE, tiles: tuple[bytes, ...] = ()) -> DocumentImage:
    return DocumentImage(id=1, data=builder.png_bytes(), mime_type="image/png", width=10, height=10, kind=kind,
                         section_kind=SectionKind.PAGE, section_index=1, tiles=tiles)


class _AnthropicClient:
    """Stands for `anthropic.AsyncAnthropic`: `messages.create` records its arguments and answers in turn."""

    def __init__(self, *answers, stop_reason: str = "end_turn") -> None:
        self.calls: list[dict] = []
        self._answers = list(answers)
        self._stop_reason = stop_reason
        self.messages = SimpleNamespace(create=self._create)
        self.closed = False

    async def _create(self, **arguments):
        self.calls.append(arguments)
        text = self._answers.pop(0)
        blocks = [SimpleNamespace(type="thinking", thinking="", text="what the model thought"), SimpleNamespace(type="text", text=text)]
        return SimpleNamespace(stop_reason=self._stop_reason, content=blocks)

    async def close(self) -> None:
        self.closed = True


class _GeminiClient:
    """Stands for `google.genai.Client`: `aio.models.generate_content` records its arguments and answers in turn."""

    def __init__(self, *answers) -> None:
        self.calls: list[dict] = []
        self._answers = list(answers)
        self.aio = SimpleNamespace(models=SimpleNamespace(generate_content=self._generate), aclose=self._aclose)
        self.closed = False

    async def _generate(self, **arguments):
        self.calls.append(arguments)
        return SimpleNamespace(text=self._answers.pop(0))

    async def _aclose(self) -> None:
        self.closed = True


class TestAnthropic:
    def test_the_picture_goes_as_a_base64_block_before_the_prompt(self):
        client = _AnthropicClient("A bar chart of sales by region")
        image = _image()

        answer = asyncio.run(AnthropicImageDescriber(client).describe(image))

        assert answer == "A bar chart of sales by region"
        (call,) = client.calls
        assert call["model"] == DEFAULT_ANTHROPIC_MODEL and call["max_tokens"] >= 4096
        (message,) = call["messages"]
        picture, text = message["content"]
        assert message["role"] == "user" and text == {"type": "text", "text": FIGURE_PROMPT}
        assert picture == {"type": "image", "source": {"type": "base64", "media_type": "image/png",
                                                      "data": base64.standard_b64encode(image.data).decode()}}

    def test_only_the_text_blocks_of_the_answer_are_taken(self):
        client = _AnthropicClient("Total 1,250.00")

        assert asyncio.run(AnthropicImageDescriber(client).describe(_image(ImageKind.PAGE))) == "Total 1,250.00"

    def test_a_refusal_is_a_failure_not_a_decoration(self):
        """A declined answer carries text that says so; taken for the answer it would stand in the document."""
        client = _AnthropicClient("I can't help with that.", stop_reason="refusal")

        assert asyncio.run(AnthropicImageDescriber(client).describe(_image(ImageKind.PAGE))) == ""

    def test_a_picture_called_empty_gets_the_second_look(self):
        client = _AnthropicClient("SKIP", "Invoice 4471")

        assert asyncio.run(AnthropicImageDescriber(client).describe(_image())) == "Invoice 4471"
        assert [call["messages"][0]["content"][-1]["text"] for call in client.calls] == [FIGURE_PROMPT, TEXT_CHECK_PROMPT]

    def test_a_tall_picture_goes_as_its_tiles_with_a_note(self):
        client = _AnthropicClient("text")
        tiles = (builder.png_bytes(), builder.png_bytes(), builder.png_bytes())

        asyncio.run(AnthropicImageDescriber(client, model_name="claude-haiku-5-5").describe(_image(ImageKind.PAGE, tiles)))

        content = client.calls[0]["messages"][0]["content"]
        assert client.calls[0]["model"] == "claude-haiku-5-5"
        assert [block["type"] for block in content] == ["image", "image", "image", "text"] and "3 tile(s)" in content[-1]["text"]

    def test_the_kind_of_the_picture_is_sent_as_it_is(self):
        client = _AnthropicClient("text")
        image = DocumentImage(id=1, data=b"jpeg bytes", mime_type="image/jpeg", width=10, height=10, kind=ImageKind.PAGE,
                              section_kind=SectionKind.PAGE, section_index=1)

        asyncio.run(AnthropicImageDescriber(client).describe(image))

        assert client.calls[0]["messages"][0]["content"][0]["source"]["media_type"] == "image/jpeg"

    def test_the_client_made_here_gets_the_timeout_and_the_retries_and_is_closed(self, monkeypatch):
        anthropic = pytest.importorskip("anthropic")
        made = []

        class Client:
            api_key = "a-key"

            def __init__(self, **options):
                self.options, self.closed = options, False
                made.append(self)

            async def close(self):
                self.closed = True

        monkeypatch.setattr(anthropic, "AsyncAnthropic", Client)
        describer = AnthropicImageDescriber(timeout=7.0, max_retries=4)

        async def run() -> None:
            describer.check()
            assert not made[0].closed
            await describer.aclose()

        asyncio.run(run())

        assert made[0].options == {"timeout": 7.0, "max_retries": 4} and made[0].closed

    @pytest.mark.parametrize("held", ["api_key", "auth_token", "credentials"])
    def test_any_credentials_the_client_resolved_pass_the_check(self, monkeypatch, held):
        anthropic = pytest.importorskip("anthropic")

        class Client:
            api_key = auth_token = credentials = None

            def __init__(self, **options):
                setattr(self, held, "resolved")

            async def close(self):
                pass

        monkeypatch.setattr(anthropic, "AsyncAnthropic", Client)
        describer = AnthropicImageDescriber()

        async def run() -> None:
            describer.check()
            await describer.aclose()

        asyncio.run(run())

    def test_a_client_passed_in_is_not_checked_or_closed(self):
        client = _AnthropicClient()
        describer = AnthropicImageDescriber(client)

        async def run() -> None:
            describer.check()
            await describer.aclose()

        asyncio.run(run())

        assert not client.closed

    def test_without_a_key_the_check_says_so(self, monkeypatch, tmp_path):
        pytest.importorskip("anthropic")
        for name in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_PROFILE", "ANTHROPIC_CONFIG_DIR", "ANTHROPIC_FEDERATION_RULE_ID",
                     "ANTHROPIC_IDENTITY_TOKEN", "ANTHROPIC_IDENTITY_TOKEN_FILE"):
            monkeypatch.delenv(name, raising=False)
        monkeypatch.setenv("HOME", str(tmp_path))
        monkeypatch.setenv("USERPROFILE", str(tmp_path))
        describer = AnthropicImageDescriber()

        async def run() -> None:
            try:
                describer.check()
            finally:
                await describer.aclose()

        with pytest.raises(RuntimeError, match="No Anthropic credentials were found"):
            asyncio.run(run())

    def test_with_a_key_a_client_is_made_for_each_event_loop_and_closed(self, monkeypatch):
        pytest.importorskip("anthropic")
        monkeypatch.setenv("ANTHROPIC_API_KEY", "a-key-for-a-test")
        describer = AnthropicImageDescriber(timeout=7.0, max_retries=4)
        clients = []

        async def run() -> None:
            describer.check()
            clients.append(describer._anthropic())
            assert describer._anthropic() is clients[-1]
            await describer.aclose()

        asyncio.run(run())
        asyncio.run(run())

        assert clients[0] is not clients[1] and clients[0].max_retries == 4


class TestGemini:
    def test_the_prompt_and_the_picture_go_as_parts(self):
        pytest.importorskip("google.genai")
        client = _GeminiClient("A bar chart of sales by region")
        image = _image()

        answer = asyncio.run(GeminiImageDescriber(client).describe(image))

        assert answer == "A bar chart of sales by region"
        (call,) = client.calls
        prompt, picture = call["contents"]
        assert call["model"] == DEFAULT_GEMINI_MODEL and prompt == FIGURE_PROMPT
        assert picture.inline_data.data == image.data and picture.inline_data.mime_type == "image/png"

    def test_an_answer_without_text_is_a_failure(self):
        pytest.importorskip("google.genai")
        client = _GeminiClient(None)

        assert asyncio.run(GeminiImageDescriber(client).describe(_image(ImageKind.PAGE))) == ""

    def test_a_picture_called_empty_gets_the_second_look(self):
        pytest.importorskip("google.genai")
        client = _GeminiClient("SKIP", "NONE")

        assert asyncio.run(GeminiImageDescriber(client).describe(_image())) == "SKIP"
        assert [call["contents"][0] for call in client.calls] == [FIGURE_PROMPT, TEXT_CHECK_PROMPT]

    def test_a_tall_picture_goes_as_its_tiles_with_a_note(self):
        pytest.importorskip("google.genai")
        client = _GeminiClient("text")
        tiles = (builder.png_bytes(), builder.png_bytes())

        asyncio.run(GeminiImageDescriber(client, model_name="gemini-3.8-flash").describe(_image(ImageKind.PAGE, tiles)))

        (call,) = client.calls
        assert call["model"] == "gemini-3.8-flash" and len(call["contents"]) == 3 and "2 tile(s)" in call["contents"][0]

    def test_without_a_key_the_check_raises(self, monkeypatch):
        pytest.importorskip("google.genai")
        for name in ("GEMINI_API_KEY", "GOOGLE_API_KEY", "GOOGLE_GENAI_USE_VERTEXAI", "GOOGLE_GENAI_USE_ENTERPRISE"):
            monkeypatch.delenv(name, raising=False)
        describer = GeminiImageDescriber()

        async def run() -> None:
            describer.check()

        with pytest.raises(ValueError):
            asyncio.run(run())

    def test_with_a_key_a_client_is_made_for_each_event_loop_and_closed(self, monkeypatch):
        pytest.importorskip("google.genai")
        monkeypatch.setenv("GEMINI_API_KEY", "a-key-for-a-test")
        monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
        describer = GeminiImageDescriber(timeout=7.0)
        clients = []

        async def run() -> None:
            describer.check()
            clients.append(describer._gemini())
            assert describer._gemini() is clients[-1]
            await describer.aclose()

        asyncio.run(run())
        asyncio.run(run())

        assert clients[0] is not clients[1]

    def test_the_client_made_here_gets_the_timeout_in_milliseconds_and_the_attempts_and_is_closed(self, monkeypatch):
        genai = pytest.importorskip("google.genai")
        made = []

        class Client:
            def __init__(self, http_options):
                self.http_options, self.closed = http_options, False
                self.aio = SimpleNamespace(aclose=self._aclose)
                made.append(self)

            async def _aclose(self):
                self.closed = True

        monkeypatch.setattr(genai, "Client", Client)
        describer = GeminiImageDescriber(timeout=7.0, max_retries=4)

        async def run() -> None:
            describer.check()
            assert not made[0].closed
            await describer.aclose()

        asyncio.run(run())

        options = made[0].http_options
        assert options.timeout == 7000 and options.retry_options.attempts == 5 and made[0].closed

    def test_a_client_passed_in_is_not_closed(self):
        client = _GeminiClient()
        describer = GeminiImageDescriber(client)

        async def run() -> None:
            describer.check()
            await describer.aclose()

        asyncio.run(run())

        assert not client.closed


class TestChoosingAProvider:
    def test_each_name_gives_its_describer_with_its_default_model(self):
        assert isinstance(image_describer(), OpenAIImageDescriber)
        assert isinstance(image_describer("anthropic"), AnthropicImageDescriber)
        assert isinstance(image_describer("gemini"), GeminiImageDescriber)
        assert {name: model for name, (_, model) in PROVIDERS.items()} == {
            "openai": DEFAULT_MODEL, "anthropic": DEFAULT_ANTHROPIC_MODEL, "gemini": DEFAULT_GEMINI_MODEL}
        assert image_describer("anthropic")._model_name == DEFAULT_ANTHROPIC_MODEL
        assert image_describer("gemini", model_name="gemini-3.8-flash", timeout=5.0)._model_name == "gemini-3.8-flash"
        assert image_describer("gemini", timeout=5.0, max_retries=0)._timeout == 5.0
        assert image_describer("anthropic", max_retries=0)._max_retries == 0

    def test_another_name_is_refused_in_a_fixed_sentence(self):
        with pytest.raises(ValueError, match="The vision provider must be one of: openai, anthropic, gemini."):
            image_describer("another")

    def test_the_command_line_takes_the_provider_and_its_model(self, tmp_path, monkeypatch, capsys):
        from opendockit.cli import main

        made = []

        class Fake:
            def __init__(self, model_name):
                made.append(model_name)

            def check(self):
                pass

            async def describe(self, image):
                return "A bar chart"

            async def aclose(self):
                pass

        (tmp_path / "a.png").write_bytes(builder.png_bytes())
        monkeypatch.chdir(tmp_path)
        monkeypatch.setitem(PROVIDERS, "gemini", (Fake, "the-default-of-gemini"))
        monkeypatch.setitem(PROVIDERS, "anthropic", (Fake, "the-default-of-anthropic"))

        for arguments in (["--provider", "gemini"], ["--provider", "anthropic", "--model", "another-model"]):
            monkeypatch.setattr("sys.argv", ["opendockit", "a.png", "--describe", *arguments])
            assert main() == 0 and "A bar chart" in capsys.readouterr().out

        assert made == ["the-default-of-gemini", "another-model"]

    def test_the_command_line_refuses_a_provider_it_does_not_know(self, tmp_path, monkeypatch, capsys):
        from opendockit.cli import main

        (tmp_path / "a.png").write_bytes(builder.png_bytes())
        monkeypatch.chdir(tmp_path)
        monkeypatch.setattr("sys.argv", ["opendockit", "a.png", "--describe", "--provider", "another"])

        with pytest.raises(SystemExit):
            main()
        assert "invalid choice" in capsys.readouterr().err


class _ChatModel:
    """Stands for a LangChain chat model: `ainvoke` records the text it was sent and answers in turn."""

    def __init__(self, *answers) -> None:
        self.prompts: list[str] = []
        self._answers = list(answers)

    async def ainvoke(self, messages):
        self.prompts.append(messages[0].content[0]["text"])
        return SimpleNamespace(text=self._answers.pop(0))


def _transcriber(provider: str, *answers):
    """A describer of `provider` that reads text only, and a function giving the prompts it has sent."""
    if provider == "openai":
        pytest.importorskip("langchain_core")
        model = _ChatModel(*answers)
        return OpenAIImageDescriber(model, transcribe=True), lambda: model.prompts
    if provider == "anthropic":
        client = _AnthropicClient(*answers)
        return (AnthropicImageDescriber(client, transcribe=True),
                lambda: [call["messages"][0]["content"][-1]["text"] for call in client.calls])
    pytest.importorskip("google.genai")
    client = _GeminiClient(*answers)
    return GeminiImageDescriber(client, transcribe=True), lambda: [call["contents"][0] for call in client.calls]


class TestAnswersCutShort:
    """An answer the model ended before it was complete (its length limit, a filter) was written into the text as if it were
    whole, with no warning, whichever provider gave it."""

    _PART = "Row 1\nRow 2 of a page cut in the mid"

    @staticmethod
    def _langchain(metadata: dict | None, *answers):
        pytest.importorskip("langchain_core")
        model = _ChatModel(*answers)
        ask = model.ainvoke

        async def ainvoke(messages):
            answer = await ask(messages)
            return SimpleNamespace(text=answer.text, response_metadata=metadata)

        model.ainvoke = ainvoke
        return OpenAIImageDescriber(model)

    @staticmethod
    def _gemini(reason: object, *answers):
        pytest.importorskip("google.genai")
        client = _GeminiClient(*answers)
        generate = client.aio.models.generate_content

        async def generate_content(**arguments):
            answer = await generate(**arguments)
            return SimpleNamespace(text=answer.text, candidates=[SimpleNamespace(finish_reason=reason)])

        client.aio.models.generate_content = generate_content
        return GeminiImageDescriber(client)

    def _described(self, describer, data: bytes | None = None, filename: str = "a.png"):
        return asyncio.run(describe_images(convert(data or builder.png_bytes(), filename), describer))

    def _assert_cut(self, result):
        assert "Row 2 of a page cut in the mid" in result.text   # what was read is kept
        assert result.warning_codes == ["descriptions_cut"]
        assert result.warnings == ["The description of 1 image(s) is incomplete: the vision model's answer was cut off before its end."]
        assert [(image.cut_short, image.failed) for image in result.images] == [(True, False)]

    @pytest.mark.parametrize("reason", ["max_tokens", "model_context_window_exceeded"])
    def test_by_anthropic(self, reason):
        self._assert_cut(self._described(AnthropicImageDescriber(_AnthropicClient(self._PART, stop_reason=reason))))

    @pytest.mark.parametrize("reason", ["MAX_TOKENS", "SAFETY", "RECITATION"])
    def test_by_gemini(self, reason):
        pytest.importorskip("google.genai")
        from google.genai import types

        self._assert_cut(self._described(self._gemini(types.FinishReason[reason], self._PART)))

    @pytest.mark.parametrize("metadata", [
        {"finish_reason": "length"},   # OpenAI and the servers that speak its protocol
        {"finish_reason": "content_filter"},
        {"finish_reason": "incomplete", "status": "incomplete", "incomplete_details": {"reason": "max_output_tokens"}},   # Responses API
        {"stop_reason": "max_tokens"}, {"stopReason": "max_tokens"},   # Anthropic, Bedrock
        {"finish_reason": "MAX_TOKENS"}, {"done_reason": "length"}])   # Gemini, Ollama
    def test_by_a_langchain_model(self, metadata):
        self._assert_cut(self._described(self._langchain(metadata, self._PART)))

    @pytest.mark.parametrize("metadata", [{"finish_reason": "stop"}, {"stop_reason": "end_turn"}, {"status": "completed",
                                          "incomplete_details": None}, {"finish_reason": ["length"]}, {}, None])
    def test_a_whole_answer_has_no_warning(self, metadata):
        result = self._described(self._langchain(metadata, "A whole answer"))
        assert (result.warnings, result.images[0].cut_short) == ([], False)

    def test_a_whole_answer_of_gemini_and_anthropic_has_no_warning(self):
        assert self._described(AnthropicImageDescriber(_AnthropicClient("A whole answer"))).warnings == []
        assert self._described(self._gemini("STOP", "A whole answer")).warnings == []

    def test_a_cut_answer_without_text_is_a_failure(self):
        """The model spent the whole limit before its first word (on thinking): there is nothing to keep."""
        result = self._described(AnthropicImageDescriber(_AnthropicClient("", stop_reason="max_tokens")))
        assert result.warning_codes[0] == "images_not_described"
        assert (result.images[0].failed, result.images[0].cut_short) == (True, False)

    def test_the_picture_is_not_asked_about_again(self):
        client = _AnthropicClient(self._PART, stop_reason="max_tokens")
        result = self._described(AnthropicImageDescriber(client))
        self._assert_cut(asyncio.run(describe_images(result, AnthropicImageDescriber(client))))
        assert len(client.calls) == 1

    @pytest.mark.parametrize(("stops", "answers", "cut"), [
        # The text of the second look stands in place of an answer that read nothing: only its own end counts
        (("max_tokens", "end_turn"), ("(illegible)", "Sales 120"), False),
        (("end_turn", "max_tokens"), ("(illegible)", "Sales 120"), True),
        # Both stand in the description
        (("max_tokens", "end_turn"), ("Sales 120, rest illegible", "Sales 120 135"), True),
        (("end_turn", "max_tokens"), ("Sales 120, rest illegible", "Sales 120 135"), True),
        # What the second look gave is in the first answer, but what it did not get to may not be
        (("end_turn", "max_tokens"), ("Sales 120, rest illegible", "Sales 120"), True),
        (("end_turn", "end_turn"), ("Sales 120, rest illegible", "Sales 120"), False),
        # An answer cut in its middle had read something, whatever the second look says; one that had not is decoration
        (("max_tokens", "end_turn"), ("Sales table Q1 120, Q2 illegible, Q3", "NONE"), True),
        (("max_tokens", "end_turn"), ("(illegible)", "NONE"), False)])
    def test_after_a_second_look_the_answers_that_are_kept_count(self, stops, answers, cut):
        client = _AnthropicClient(*answers)
        create, left = client.messages.create, list(stops)

        async def in_turn(**arguments):
            client._stop_reason = left.pop(0)
            return await create(**arguments)

        client.messages.create = in_turn
        result = self._described(AnthropicImageDescriber(client), builder.docx_with_images(), "a.docx")
        assert left == []
        assert ("descriptions_cut" in result.warning_codes, result.images[0].cut_short) == (cut, cut)

    @pytest.mark.parametrize(("answers", "state"), [
        (("SKIP", "NONE"), (None, True, False)), (("", ""), (None, False, True)), (("The whole table",), ("The whole table", False, False))])
    def test_the_mark_goes_when_the_picture_is_asked_about_again(self, answers, state):
        describer = AnthropicImageDescriber(_AnthropicClient(self._PART, stop_reason="max_tokens"))
        result = self._described(describer, builder.docx_with_images(), "a.docx")
        assert result.images[0].cut_short
        result.images[0].description = None

        image = asyncio.run(describe_images(result, AnthropicImageDescriber(_AnthropicClient(*answers)))).images[0]

        assert (image.description, image.decorative, image.failed) == state and not image.cut_short

    def test_when_only_the_text_is_asked_for(self):
        client = _AnthropicClient(self._PART, stop_reason="max_tokens")
        self._assert_cut(self._described(AnthropicImageDescriber(client, transcribe=True)))

    def test_the_answer_is_text_to_whoever_calls_the_describer(self):
        answer = asyncio.run(AnthropicImageDescriber(_AnthropicClient("Part", stop_reason="max_tokens")).describe(_image()))
        assert answer == "Part" and isinstance(answer, str)


@pytest.mark.parametrize("provider", ["openai", "anthropic", "gemini"])
class TestTranscribe:
    """`transcribe=True`: the text of a picture and nothing else, from any provider."""

    def test_a_picture_is_asked_for_its_text_alone_without_context_or_alt_text(self, provider):
        describer, prompts = _transcriber(provider, "Sales\n2024 120")
        image = _image()
        image.context = "the paragraph before the picture"
        image.alt = "what the author wrote"

        assert asyncio.run(describer.describe(image)) == "Sales\n2024 120"
        assert prompts() == [TRANSCRIBE_PROMPT]

    def test_a_picture_is_without_text_only_when_two_answers_say_so(self, provider):
        describer, prompts = _transcriber(provider, NO_TEXT, NO_TEXT)
        assert asyncio.run(describer.describe(_image())) == "SKIP"
        assert prompts() == [TRANSCRIBE_PROMPT, TRANSCRIBE_PROMPT]

    @pytest.mark.parametrize("dressed", [
        f"`{NO_TEXT}`", NO_TEXT.lower(), NO_TEXT.replace("_", "\\_"), f"<{NO_TEXT}>", NO_TEXT.replace("_", " "),
        f"```\n{NO_TEXT}\n```", f"\u200b{NO_TEXT}.",
    ])
    def test_the_word_is_the_word_however_it_is_dressed(self, provider, dressed):
        describer, prompts = _transcriber(provider, dressed, NO_TEXT)

        assert asyncio.run(describer.describe(_image())) == "SKIP" and len(prompts()) == 2

    @pytest.mark.parametrize("answer", [
        f"{NO_TEXT}\nTotal 42", f"Total 42\n{NO_TEXT}", f"Answer: {NO_TEXT}", f"{NO_TEXT} (the image contains no text)",
    ])
    def test_the_word_beside_other_words_is_never_written_and_never_removes_the_picture(self, provider, answer):
        describer, prompts = _transcriber(provider, answer, answer)
        assert asyncio.run(describer.describe(_image())) == "" and len(prompts()) == 2

        describer, prompts = _transcriber(provider, answer, "Total 42")
        assert asyncio.run(describer.describe(_image())) == "Total 42"

    def test_an_answer_is_judged_as_it_will_be_read(self, provider):
        """`describe_images` drops what cannot be seen before it reads an answer: "bl<U+200B>ank" is "blank" there."""
        describer, prompts = _transcriber(provider, "bl\u200bank", "bl\u200bank")

        assert asyncio.run(describer.describe(_image())) == "" and len(prompts()) == 2

    @pytest.mark.parametrize("first, second", [
        (NO_TEXT, "Total 42"),
        ("(illegible)", "Total 42"),
        (NO_TEXT, "Leave blank"),
        ("Leave blank", "Leave blank"),
        ("?", "?"),                         # marks alone may be the text of the picture
    ])
    def test_text_read_the_second_time_is_the_text(self, provider, first, second):
        describer, prompts = _transcriber(provider, first, second)

        assert asyncio.run(describer.describe(_image())) == second and len(prompts()) == 2

    @pytest.mark.parametrize("first, second", [
        ("Leave blank", NO_TEXT),           # the first may be the text: one answer of none does not remove it
        ("Total 42 (illegible)", NO_TEXT),
        (NO_TEXT, "(illegible)"),           # text is there and was not read: not a picture without text
        ("(illegible)", "unreadable"),
        ("(illegible)", "\ud310\ub3c5 \ubd88\uac00"),
        ("NONE", "NONE"),                   # not the word asked for: a model that answers so is not believed
        ("Leave blank", ""),
        (NO_TEXT, "```\n```"),
    ])
    def test_answers_that_disagree_are_no_answer(self, provider, first, second):
        describer, prompts = _transcriber(provider, first, second)

        assert asyncio.run(describer.describe(_image())) == "" and len(prompts()) == 2

    @pytest.mark.parametrize("text", [
        "None of the above", "NONE (0)\nMILD (1)\nSEVERE (3)", "NONE\nSOME\nALL", "This field has no text limit",
        "\ube44\ubc00\ubc88\ud638\ub294 \ud2b9\uc218\ubb38\uc790 \uc5c6\uc774 8\uc790 \uc774\uc0c1",
        "\uae00\uc790 \uc5c6\ub294 \uadf8\ub9bc\ucc45", "Allergies: NONE", "N/A", "0",
        ("no text " * 40).strip(),
    ])
    def test_text_that_speaks_of_none_or_of_no_text_is_text(self, provider, text):
        """What a review showed removed when "no text" was told by patterns: a legend headed NONE, a form's own words."""
        describer, prompts = _transcriber(provider, text, text)

        assert asyncio.run(describer.describe(_image())) == text

    def test_a_blank_answer_is_no_answer_and_is_not_asked_for_again_here(self, provider):
        describer, prompts = _transcriber(provider, "")
        assert asyncio.run(describer.describe(_image())) == ""
        assert len(prompts()) == 1   # the next call of describe_images asks again

    def test_a_scanned_page_is_asked_for_as_ever(self, provider):
        describer, prompts = _transcriber(provider, "# A page")

        assert asyncio.run(describer.describe(_image(ImageKind.PAGE))) == "# A page"
        assert prompts() == [PAGE_PROMPT]

    def test_an_uploaded_picture_is_asked_for_its_text_alone(self, provider):
        describer, prompts = _transcriber(provider, "EXIT")

        assert asyncio.run(describer.describe(_image(ImageKind.STANDALONE))) == "EXIT"
        assert prompts() == [TRANSCRIBE_PROMPT]

    def test_a_tall_picture_goes_as_its_tiles_with_the_note(self, provider):
        describer, prompts = _transcriber(provider, "text")

        asyncio.run(describer.describe(_image(tiles=(builder.png_bytes(), builder.png_bytes()))))

        (prompt,) = prompts()
        assert prompt.startswith(TRANSCRIBE_PROMPT) and "2 tile(s)" in prompt

    def test_the_question_asks_for_the_text_alone_and_for_one_word_when_there_is_none(self, provider):
        assert "no description, no translation, no preamble" in TRANSCRIBE_PROMPT
        assert f"If there is no text at all, output {NO_TEXT} and nothing else." in TRANSCRIBE_PROMPT and "_" in NO_TEXT
        assert _TwoPassDescriber._transcribe is False

    def test_without_the_option_a_picture_is_described_as_before(self, provider):
        describer, prompts = _transcriber(provider, "A bar chart")
        describer._transcribe = False

        asyncio.run(describer.describe(_image()))

        assert prompts() == [FIGURE_PROMPT]

    def test_the_text_stands_where_the_picture_stood_and_a_picture_without_text_is_removed(self, provider):
        result = convert(builder.png_bytes(), "a.png")
        (uploaded,) = result.images

        describer, _ = _transcriber(provider, "EXIT\nGate 4")
        read = asyncio.run(describe_images(result, describer))
        assert read.text.strip() == "> [Image] EXIT\n> Gate 4" and not read.warnings

        # An uploaded picture is the whole document: without text it stays as its placeholder, with a warning
        describer, _ = _transcriber(provider, NO_TEXT, NO_TEXT)
        unread = asyncio.run(describe_images(result, describer))
        assert unread.images[0].failed and unread.warnings and uploaded.kind is ImageKind.STANDALONE


class TestTranscribeIsChosen:
    def test_by_name_and_from_the_command_line(self, tmp_path, monkeypatch, capsys):
        from opendockit.cli import main

        assert image_describer("gemini", transcribe=True)._transcribe is True
        assert image_describer("anthropic")._transcribe is False and OpenAIImageDescriber()._transcribe is False

        made = []

        class Fake:
            def __init__(self, model_name, **options):
                made.append(options)

            def check(self):
                pass

            async def describe(self, image):
                return "EXIT"

            async def aclose(self):
                pass

        (tmp_path / "a.png").write_bytes(builder.png_bytes())
        monkeypatch.chdir(tmp_path)
        monkeypatch.setitem(PROVIDERS, "openai", (Fake, "a-model"))

        for arguments in (["--transcribe"], ["--describe", "--transcribe"], ["--describe"]):
            monkeypatch.setattr("sys.argv", ["opendockit", "a.png", *arguments])
            assert main() == 0 and "EXIT" in capsys.readouterr().out

        # --transcribe alone is enough, and without it a describer is made as it was (no new argument)
        assert made == [{"transcribe": True}, {"transcribe": True}, {}]

    def test_the_command_line_treats_it_as_describing(self, tmp_path, monkeypatch, capsys):
        """--transcribe alone counts the text in the pictures, and names itself when the model cannot be set up."""
        from opendockit.cli import main

        class Fake:
            def __init__(self, model_name, **options):
                pass

            def check(self):
                pass

            async def describe(self, image):
                return "EXIT"

            async def aclose(self):
                pass

        class Unavailable(Fake):
            def check(self):
                raise RuntimeError("No key.")

        (tmp_path / "a.png").write_bytes(builder.png_bytes())
        monkeypatch.chdir(tmp_path)
        monkeypatch.setitem(PROVIDERS, "openai", (Fake, "a-model"))
        monkeypatch.setattr("sys.argv", ["opendockit", "a.png", "--transcribe", "--count"])
        assert main() == 0
        assert "not counted" not in capsys.readouterr().err

        monkeypatch.setitem(PROVIDERS, "openai", (Unavailable, "a-model"))
        monkeypatch.setattr("sys.argv", ["opendockit", "a.png", "--transcribe"])
        assert main() == 1 and capsys.readouterr().err.strip() == "Cannot use --transcribe: No key."
        monkeypatch.setattr("sys.argv", ["opendockit", "a.png", "--describe"])
        assert main() == 1 and capsys.readouterr().err.strip() == "Cannot use --describe: No key."


class TestEachTileIsSent:
    """The tiles of a tall picture go as they are, each once and in order, whoever is asked and whatever for."""

    TILES = (builder.png_bytes(), builder.png_bytes() + b"second", builder.png_bytes() + b"third")

    @pytest.mark.parametrize("transcribe", [False, True])
    def test_to_anthropic(self, transcribe):
        client = _AnthropicClient("text")

        asyncio.run(AnthropicImageDescriber(client, transcribe=transcribe).describe(_image(tiles=self.TILES)))

        blocks = client.calls[0]["messages"][0]["content"][:-1]
        assert [base64.standard_b64decode(block["source"]["data"]) for block in blocks] == list(self.TILES)

    @pytest.mark.parametrize("transcribe", [False, True])
    def test_to_gemini(self, transcribe):
        pytest.importorskip("google.genai")
        client = _GeminiClient("text")

        asyncio.run(GeminiImageDescriber(client, transcribe=transcribe).describe(_image(tiles=self.TILES)))

        assert [part.inline_data.data for part in client.calls[0]["contents"][1:]] == list(self.TILES)

    def test_to_openai_when_transcribing(self):
        pytest.importorskip("langchain_core")
        sent = []

        class Model:
            async def ainvoke(self, messages):
                sent.extend(part["image_url"]["url"] for part in messages[0].content[1:])
                return SimpleNamespace(text="text")

        asyncio.run(OpenAIImageDescriber(Model(), transcribe=True).describe(_image(tiles=self.TILES)))

        assert [base64.b64decode(url.split(",", 1)[1]) for url in sent] == list(self.TILES)

    def test_gemini_is_told_the_format_of_the_picture(self):
        pytest.importorskip("google.genai")
        client = _GeminiClient("text")
        image = _image()
        image.mime_type = "image/jpeg"

        asyncio.run(GeminiImageDescriber(client).describe(image))

        assert client.calls[0]["contents"][1].inline_data.mime_type == "image/jpeg"


class TestClientsOfEndedLoops:
    """A describer used by one `asyncio.run` after another without `aclose` does not keep the client of every loop."""

    @staticmethod
    def _describers():
        """Each describer whose extra is installed; the test is skipped where none is."""
        found = False
        if has_extra("anthropic"):
            found = True
            yield AnthropicImageDescriber(), "_anthropic"
        if has_extra("httpx", "langchain_core", "langchain_openai"):
            found = True
            yield OpenAIImageDescriber(), "_chat_model"
        if has_extra("google.genai"):
            found = True
            yield GeminiImageDescriber(), "_gemini"
        if not found:
            pytest.skip("needs the anthropic, openai or gemini extra")

    @pytest.fixture(autouse=True)
    def _keys(self, monkeypatch):
        for name in ("ANTHROPIC_API_KEY", "GEMINI_API_KEY", "OPENAI_API_KEY"):
            monkeypatch.setenv(name, "a-key")

    def test_are_dropped_when_the_next_loop_makes_its_client(self):
        held = []   # a client that has sent a request holds its loop, as this list does

        async def made(describer, make):
            held.append(asyncio.get_running_loop())
            getattr(describer, make)()
            await asyncio.sleep(0)   # the attempt to close the clients let go runs, and raises nothing here

        for describer, make in self._describers():
            for _ in range(5):
                asyncio.run(made(describer, make))
            assert len(describer._per_loop) == 1, make

    def test_the_client_of_a_loop_still_open_is_kept(self):
        for describer, make in self._describers():
            open_loop = asyncio.new_event_loop()
            try:
                async def made():
                    return getattr(describer, make)()

                first = open_loop.run_until_complete(made())
                asyncio.run(made())   # another loop makes its client and ends
                asyncio.run(made())
                assert open_loop.run_until_complete(made()) is first, make
            finally:
                open_loop.close()

    def test_each_provider_closes_the_client_it_lets_go_in_its_own_way(self):
        closed = []

        async def close():
            closed.append(True)

        clients = {"_anthropic": SimpleNamespace(close=close),
                   "_chat_model": SimpleNamespace(http_async_client=SimpleNamespace(aclose=close)),
                   "_gemini": SimpleNamespace(aio=SimpleNamespace(aclose=close))}
        made = 0
        for describer, make in self._describers():
            ended = asyncio.new_event_loop()
            ended.close()
            describer._per_loop[ended] = clients[make]

            async def run():
                getattr(describer, make)()
                await asyncio.sleep(0)
                await describer.aclose()
                assert not describer._per_loop, make

            asyncio.run(run())
            made += 1
            assert len(closed) == made, make

    def test_a_client_let_go_is_closed_and_a_failure_to_close_it_is_not_raised(self):
        from weakref import WeakKeyDictionary

        from opendockit.describe import _forget_closed_loops

        closed = []

        async def close(client):
            closed.append(client)
            raise RuntimeError("Event loop is closed")

        class Client:
            pass

        ended = asyncio.new_event_loop()
        ended.close()
        per_loop = WeakKeyDictionary({ended: Client()})

        async def run():
            _forget_closed_loops(per_loop, close)
            await asyncio.sleep(0)

        asyncio.run(run())

        assert len(closed) == 1 and not per_loop


class TestGeminiTimeout:
    def test_is_never_no_timeout_at_all(self, monkeypatch):
        """The SDK counts in whole milliseconds and takes 0 for none: a timeout under a millisecond is one millisecond."""
        pytest.importorskip("google.genai")
        monkeypatch.setenv("GEMINI_API_KEY", "a-key")
        made = []

        async def run():
            from google import genai

            monkeypatch.setattr(genai, "Client", lambda **options: made.append(options) or SimpleNamespace())
            GeminiImageDescriber(timeout=0.0004)._gemini()

        asyncio.run(run())

        assert made[0]["http_options"].timeout == 1


class TestPagePrompt:
    """What a scanned page is asked: the three instructions a measurement on scanned press releases turned on."""

    def test_headings_only_where_the_page_sets_a_title_apart(self):
        assert "Write a heading with # only where the page sets a title apart" in PAGE_PROMPT
        assert "A subtitle under a title, a line of a list, a sentence in bold, a caption and a label are not headings" in PAGE_PROMPT
        assert "Write headings with #," not in PAGE_PROMPT

    def test_logos_are_left_out_and_figures_kept(self):
        assert '"[Figure] one-line description"' in PAGE_PROMPT
        assert "Leave out logos, emblems, seals and ornaments." in PAGE_PROMPT

    def test_characters_as_printed(self):
        assert "do not replace a character by one of another script that looks like it" in PAGE_PROMPT
        assert "do not put a backslash before a mark" in PAGE_PROMPT

    def test_the_common_rules_follow(self):
        from opendockit.describe import _COMMON_RULES

        assert PAGE_PROMPT.endswith(_COMMON_RULES) and "leaving nothing out" in PAGE_PROMPT
