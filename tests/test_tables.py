"""`refine_pages` asked about tables: the tables of a PDF corrected by a vision model, which is a fake here (docs/decisions/tables-by-model.md)."""

import asyncio
import base64
from functools import partial
from io import BytesIO
import json
import pickle
import re
from types import SimpleNamespace

from PIL import Image
import pytest

from opendockit import (
    AnthropicRefiner,
    ConversionResult,
    ConvertOptions,
    DocumentFormat,
    GeminiRefiner,
    IsolatedConverter,
    OpenAIRefiner,
    PagePicture,
    aconvert,
    cli,
    convert,
    describe_images,
    page_refiner,
    refine_pages,
)
from opendockit.describe import _CutAnswer
from opendockit.extractors import _pdf_figures
from opendockit.extractors import pdf as pdf_extractor
from opendockit.refine import (
    DEFAULT_ANTHROPIC_REFINER_MODEL,
    DEFAULT_GEMINI_REFINER_MODEL,
    DEFAULT_OPENAI_REFINER_MODEL,
    TABLES_PROMPT,
)
from tests import builder


refine_tables = partial(refine_pages, what="tables")   # the headings are in test_headings_by_model.py
_CELLS = ("Region", "Sales", "North", "1,250", "South", "980")
_TABLE = "| Region | Sales |\n| --- | --- |\n| North | 1,250 |\n| South | 980 |"
_WORDS = ("apple orchard in bloom", "stone bridge over water", "night train to the coast", "seven quiet gardens", "old maps of the north",
          "paper lanterns at dusk")
_WITH_PICTURES = ConvertOptions(page_pictures=True)
_FAILED = "1 page(s) (2) were to be corrected by the vision model and are as the conversion read them (its call failed or the page " \
          "could not be drawn)."


def _pdf(pages: int = 1, *, photo: bool = False, size: tuple[float, float] = (595, 842)) -> bytes:
    """Pages with the cells of a table so far apart that each is a paragraph, under a line of text. Of several pages,
    each has its own lines at its edges: the cells there would be lines repeated on every page."""
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfgen import canvas

    buffer = BytesIO()
    page = canvas.Canvas(buffer, pagesize=size)
    for number in range(1, pages + 1):
        page.setFont("Helvetica", 11)
        page.drawString(72, 740, f"The sales of the year {2000 + number} are listed below.")
        for index, cell in enumerate(_CELLS):
            page.drawString(300 if index % 2 else 72, 680 - 40 * index, cell)
        for line in range(3 if pages > 1 else 0):
            page.drawString(72, 800 - 18 * line, f"{_WORDS[(number + line) % 6].capitalize()} and {_WORDS[(2 * number + line) % 6]}.")
            page.drawString(72, 40 + 18 * line, f"{_WORDS[(number + line + 3) % 6].capitalize()} or {_WORDS[(2 * number + line + 1) % 6]}.")
        if photo:
            page.drawImage(ImageReader(BytesIO(builder.png_bytes(400, 300))), 72, 200, 200, 150)
        page.showPage()
    page.save()
    return buffer.getvalue()


def _blocks(prompt: str) -> dict[str, int]:
    """The blocks of a question by their text."""
    prompt = prompt.partition("\n\n=== YOUR FIRST ANSWER")[0]
    return {text: int(number) for number, text in re.findall(r"^\[(\d+)\]\n(.*?)(?=\n\n\[\d+\]\n|\Z)", prompt, re.M | re.S)}


def _answer(prompt: str, table: str = _TABLE) -> str:
    blocks = _blocks(prompt)
    return json.dumps({"edits": [{"blocks": [blocks[cell] for cell in _CELLS], "markdown": table}]})


class _Refiner:
    """Puts the cells into their table, except on the pages of `fails`; `answer` is what it says instead."""

    def __init__(self, *, fails: tuple[int, ...] = (), answer: object = None) -> None:
        self.fails = set(fails)
        self.answer = answer
        self.asked: list[int] = []
        self.prompts: list[str] = []

    async def refine(self, prompt: str, page: PagePicture) -> str:
        self.asked.append(page.section_index)
        self.prompts.append(prompt)
        if page.section_index in self.fails:
            raise RuntimeError("the provider is down")
        return _answer(prompt) if self.answer is None else self.answer


class _Describer:
    async def describe(self, image) -> str:
        return "a red square"


def _refined(refiner, data: bytes | None = None, **arguments):
    return asyncio.run(refine_tables(convert(data or _pdf(), "a.pdf", _WITH_PICTURES), refiner, **arguments))


class TestPagePictures:
    def test_none_without_the_option_and_the_same_text_with_it(self):
        data = _pdf(2)
        without, with_them = convert(data, "a.pdf"), convert(data, "a.pdf", _WITH_PICTURES)

        assert without.page_pictures == []
        assert with_them.text == without.text and with_them.warnings == without.warnings and with_them.images == without.images
        assert [page.section_index for page in with_them.page_pictures] == [1, 2]

    def test_the_page_as_it_looks_and_its_words(self):
        (page,) = convert(_pdf(), "a.pdf", _WITH_PICTURES).page_pictures

        assert page.mime_type == "image/png" and Image.open(BytesIO(page.data)).size == (1190, 1684)
        words = {word[0]: word[1:] for word in page.words}
        assert set(_CELLS) <= words.keys()
        assert words["Region"][0] == pytest.approx(72, abs=1) and words["Sales"][0] == pytest.approx(300, abs=1)
        assert words["Region"][1] < words["North"][1] < words["South"][1]

    @pytest.mark.parametrize(("turn", "drawn"), [(90, 0), (0, 90), (0, 270), (0, 180)])
    def test_the_words_of_a_table_set_sideways(self, turn, drawn):
        """They came backwards, and the columns as rows: right tables were refused, and exchanged ones taken."""
        from reportlab.pdfgen import canvas

        buffer = BytesIO()
        page = canvas.Canvas(buffer, pagesize=(595, 842))
        page.setPageRotation(turn)
        if drawn:
            page.translate(*{90: (595, 0), 180: (595, 842), 270: (0, 842)}[drawn])
            page.rotate(drawn)
        for index, cell in enumerate(_CELLS):
            page.drawString(60 + 150 * (index % 2), 500 - 40 * (index // 2), cell)
        page.save()
        words = convert(buffer.getvalue(), "a.pdf", _WITH_PICTURES).page_pictures[0].words
        where = {word[0]: word[1:3] for word in words}

        assert set(where) == set(_CELLS)
        assert where["North"][0] < where["1,250"][0] and where["Region"][1] < where["North"][1] < where["South"][1]

    def test_a_large_page_is_drawn_within_the_longest_side(self):
        (page,) = convert(_pdf(size=(3000, 2000)), "a.pdf", _WITH_PICTURES).page_pictures

        assert max(Image.open(BytesIO(page.data)).size) <= 2049

    def test_a_page_of_photographs_is_a_jpeg(self, monkeypatch):
        monkeypatch.setattr(_pdf_figures, "_MAX_PAGE_PNG_BYTES", 100)
        (page,) = convert(_pdf(), "a.pdf", _WITH_PICTURES).page_pictures

        assert page.mime_type == "image/jpeg" and Image.open(BytesIO(page.data)).format == "JPEG"

    @pytest.mark.parametrize("options", [{"extract_images": False}, {"decode_images": False}, {"max_images": 0}])
    def test_the_options_of_the_pictures_in_the_document_are_not_for_them(self, options):
        (page,) = convert(_pdf(photo=True), "a.pdf", ConvertOptions(page_pictures=True, **options)).page_pictures

        assert page.data

    def test_a_scanned_page_has_none(self):
        """It is read whole by the describer, and has no text to correct."""
        assert convert(builder.pdf_scanned_in_strips([[]] * 2, strips=1), "a.pdf", _WITH_PICTURES).page_pictures == []

    def test_a_document_over_the_limit_has_none(self):
        assert convert(_pdf(3), "a.pdf", ConvertOptions(page_pictures=True, max_chars=20)).page_pictures == []

    def test_other_formats_have_none(self):
        assert convert(builder.docx_bytes(), "a.docx", _WITH_PICTURES).page_pictures == []

    def test_the_pictures_past_the_bytes_of_a_document_are_empty(self, monkeypatch):
        data = _pdf(3)
        size = len(convert(data, "a.pdf", _WITH_PICTURES).page_pictures[0].data)
        monkeypatch.setattr(pdf_extractor, "_MAX_PAGE_PICTURES_BYTES", int(size * 1.5))
        refiner = _Refiner()
        result = _refined(refiner, data)

        assert refiner.asked == [1] and result.refined_table_pages == (1,)
        assert result.warning_codes == ["pages_not_refined"] and result.warning_details[0].pages == (2, 3)

    def test_a_document_that_must_not_be_drawn(self, monkeypatch):
        monkeypatch.setattr(_pdf_figures, "stops_the_renderer", lambda data: True)
        refiner = _Refiner()
        result = _refined(refiner)

        assert refiner.asked == [] and result.warning_codes == ["pages_not_refined"]


class TestRefining:
    def test_the_table_takes_the_place_of_its_paragraphs(self):
        before = convert(_pdf(), "a.pdf", _WITH_PICTURES)
        result = asyncio.run(refine_tables(before, _Refiner()))

        assert result.text == f"<!-- Page 1 -->\n\nThe sales of the year 2001 are listed below.\n\n{_TABLE}"
        assert result.refined_table_pages == (1,) and result.page_pictures == [] and result.warnings == []
        assert result.char_count == len(result.text)
        assert "| Region |" not in before.text and before.refined_table_pages == () and len(before.page_pictures) == 1
        assert [item.kind for item in result.outline()] == ["table"]

    def test_the_question_is_the_measured_one_with_the_text_in_numbered_blocks(self):
        refiner = _Refiner()
        _refined(refiner)

        assert refiner.prompts[0] == TABLES_PROMPT + "\n\n".join(
            f"[{number}]\n{text}" for number, text in enumerate(("The sales of the year 2001 are listed below.", *_CELLS)))

    def test_a_changed_number_is_not_taken(self):
        class Wrong(_Refiner):
            async def refine(self, prompt, page):
                return _answer(prompt, _TABLE.replace("1,250", "1,520"))

        before = convert(_pdf(), "a.pdf", _WITH_PICTURES)
        result = asyncio.run(refine_tables(before, Wrong()))

        assert result.text == before.text and result.refined_table_pages == () and result.page_pictures == [] and result.warnings == []

    def test_values_under_the_name_of_another_column_are_not_taken(self):
        class Wrong(_Refiner):
            async def refine(self, prompt, page):
                return _answer(prompt, "| Region | Sales |\n| --- | --- |\n| 1,250 | North |\n| 980 | South |")

        assert _refined(Wrong()).refined_table_pages == ()

    def test_only_the_pages_asked_for(self):
        refiner = _Refiner()
        result = _refined(refiner, _pdf(3), pages=[2, 9])

        assert refiner.asked == [2] and result.refined_table_pages == (2,) and result.warnings == []
        assert [page.section_index for page in result.page_pictures] == [1, 3]
        result = asyncio.run(refine_tables(result, refiner))
        assert refiner.asked == [2, 1, 3] and result.refined_table_pages == (1, 2, 3)

    def test_pages_are_numbers(self):
        with pytest.raises(TypeError, match="pages must be the numbers of pages"):
            _refined(_Refiner(), pages="12")

    def test_a_pdf_converted_without_the_pictures_is_an_error(self):
        with pytest.raises(ValueError, match="page_pictures=True"):
            asyncio.run(refine_tables(convert(_pdf(), "a.pdf"), _Refiner()))

    def test_another_format_comes_back_as_it_is(self):
        refiner = _Refiner()
        result = convert(builder.docx_bytes(), "a.docx")

        assert asyncio.run(refine_tables(result, refiner)) is result and refiner.asked == []

    def test_no_more_calls_at_once_than_asked_for(self):
        class Counting(_Refiner):
            now = most = 0

            async def refine(self, prompt, page):
                self.now += 1
                self.most = max(self.most, self.now)
                await asyncio.sleep(0.01)
                self.now -= 1
                return await super().refine(prompt, page)

        refiner = Counting()
        assert _refined(refiner, _pdf(6), max_concurrency=2).refined_table_pages == (1, 2, 3, 4, 5, 6)
        assert refiner.most == 2


class TestFailures:
    def test_a_failed_page_stays_and_is_asked_about_again(self):
        refiner = _Refiner(fails=(2,))
        result = _refined(refiner, _pdf(3))

        assert result.refined_table_pages == (1, 3) and result.warnings == [_FAILED]
        assert result.warning_codes == ["pages_not_refined"] and result.warning_details[0].pages == (2,)
        refiner.fails, refiner.asked = set(), []
        result = asyncio.run(refine_tables(result, refiner))
        assert refiner.asked == [2] and result.refined_table_pages == (1, 2, 3) and result.warnings == []

    @pytest.mark.parametrize("answer", ["", "   ", "I cannot help with that.", '{"edits": [{"blo', _CutAnswer('{"edits": []}'), None, 5])
    def test_an_answer_that_cannot_be_read_or_was_cut_is_a_failure(self, answer):
        class Says(_Refiner):
            async def refine(self, prompt, page):
                return answer

        assert _refined(Says()).warning_codes == ["pages_not_refined"]

    def test_an_error_of_the_checks_costs_one_page(self, monkeypatch):
        from opendockit import refine

        real = refine.apply_edits

        def broken(text, *arguments):
            if "2002" in text:
                raise RuntimeError("a bug")
            return real(text, *arguments)

        monkeypatch.setattr(refine, "apply_edits", broken)
        result = _refined(_Refiner(), _pdf(3))
        assert result.refined_table_pages == (1, 3) and result.warnings == [_FAILED]

    def test_a_cancelled_call_leaves_no_task(self):
        async def run() -> int:
            started = asyncio.Event()

            class Slow(_Refiner):
                async def refine(self, prompt, page):
                    started.set()
                    await asyncio.sleep(60)

            task = asyncio.create_task(refine_tables(convert(_pdf(3), "a.pdf", _WITH_PICTURES), Slow()))
            await started.wait()
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
            return len(asyncio.all_tasks())

        assert asyncio.run(run()) == 1

    def test_a_cancellation_of_the_refiners_own_is_a_failure(self):
        class Cancels(_Refiner):
            async def refine(self, prompt, page):
                raise asyncio.CancelledError

        assert _refined(Cancels()).warning_codes == ["pages_not_refined"]


class TestASecondQuestion:
    class _Says(_Refiner):
        """Gives `answers` in turn, each the table to put the cells in or the whole answer."""

        def __init__(self, *answers) -> None:
            super().__init__()
            self.answers = list(answers)

        async def refine(self, prompt, page):
            self.asked.append(page.section_index)
            self.prompts.append(prompt)
            answer = self.answers.pop(0)
            return _answer(prompt, answer) if answer.startswith("|") else answer

    def test_a_blank_answer_is_asked_for_once_more(self):
        refiner = self._Says("", _TABLE)
        assert _refined(refiner).refined_table_pages == (1,) and refiner.prompts[0] == refiner.prompts[1]
        refiner = self._Says("", "no")
        assert _refined(refiner).warning_codes == ["pages_not_refined"] and len(refiner.asked) == 2

    def test_a_lost_word_is_named(self):
        wrong = _TABLE.replace("| 980 |", "| |")
        refiner = self._Says(wrong, _TABLE)
        result = _refined(refiner)

        assert _TABLE in result.text and result.refined_table_pages == (1,) and result.warnings == []
        assert refiner.prompts[1].startswith(refiner.prompts[0])
        assert 'The edit of blocks [1, 2, 3, 4, 5, 6] was thrown away' in refiner.prompts[1] and 'Missing: ["980"]' in refiner.prompts[1]

    def test_it_is_asked_once_and_the_page_is_not_a_failure(self):
        wrong = _TABLE.replace("| 980 |", "| |")
        for second in (wrong, "", "no answer"):
            refiner = self._Says(wrong, second)
            result = _refined(refiner)
            assert len(refiner.asked) == 2 and result.refined_table_pages == () and result.warnings == [] and result.page_pictures == []

    def test_what_passed_the_first_time_stays(self):
        async def run():
            before = convert(_pdf(), "a.pdf", _WITH_PICTURES)
            text = "\n\n".join(("Name", "Age", "Kim", "31", *_CELLS))
            before.sections[0].template = text
            names = {"blocks": [0, 1, 2, 3], "markdown": "| Name | Age |\n| --- | --- |\n| Kim | 31 |"}
            cells = list(range(4, 10))
            refiner = self._Says(json.dumps({"edits": [names, {"blocks": cells, "markdown": _TABLE.replace("980", "98")}]}),
                                 json.dumps({"edits": [{"blocks": cells, "markdown": _TABLE}]}))
            return await refine_tables(before, refiner)

        assert asyncio.run(run()).sections[0].text == f"| Name | Age |\n| --- | --- |\n| Kim | 31 |\n\n{_TABLE}"


class TestStoredResults:
    """A service may keep results pickled, and read them with a newer release."""

    @staticmethod
    def _of_an_earlier_release(result):
        blank, state = object.__new__(type(result)), result.__reduce_ex__(4)[2]
        blank.__setstate__((None, {name: value for name, value in state[1].items()
                                   if name not in ("page_pictures", "refined_table_pages", "warning_pages")}))
        return blank

    def test_one_of_an_earlier_release_is_described_as_before(self):
        result = convert(_pdf(photo=True), "a.pdf")
        stored = self._of_an_earlier_release(result)

        assert stored == result and stored.page_pictures == [] and stored.refined_table_pages == ()
        assert asyncio.run(describe_images(stored, _Describer())).text == asyncio.run(describe_images(result, _Describer())).text

    def test_one_with_pictures_of_its_pages_is_refined_later(self):
        stored = pickle.loads(pickle.dumps(convert(_pdf(), "a.pdf", _WITH_PICTURES)))

        assert _TABLE in asyncio.run(refine_tables(stored, _Refiner())).text


class TestWithPictures:
    @pytest.mark.parametrize("tables_first", [True, False])
    def test_in_either_order_the_text_is_the_same(self, tables_first):
        async def run():
            result = convert(_pdf(photo=True), "a.pdf", _WITH_PICTURES)
            for step in (0, 1):
                if (step == 0) is tables_first:
                    result = await refine_tables(result, _Refiner())
                else:
                    result = await describe_images(result, _Describer())
            return result

        result = asyncio.run(run())
        assert _TABLE in result.text and "a red square" in result.text and result.refined_table_pages == (1,)
        assert result.text == asyncio.run(aconvert(_pdf(photo=True), "a.pdf", describer=_Describer(), refiner=_Refiner(), refine="tables")).text

    def test_a_description_is_not_sent(self):
        refiner = _Refiner()
        result = asyncio.run(describe_images(convert(_pdf(photo=True), "a.pdf", _WITH_PICTURES), _Describer()))
        asyncio.run(refine_tables(result, refiner))

        assert "a red square" in result.text and "a red square" not in refiner.prompts[0]
        assert "[Image]" in refiner.prompts[0] and "⟦" not in refiner.prompts[0]


class TestEntryPoints:
    def test_aconvert_turns_the_pictures_on(self):
        result = asyncio.run(aconvert(_pdf(), "a.pdf", ConvertOptions(page_markers=True), refiner=_Refiner(), refine="tables"))

        assert _TABLE in result.text and result.refined_table_pages == (1,) and result.options.page_markers

    def test_aconvert_of_another_format(self):
        refiner = _Refiner()

        assert asyncio.run(aconvert(builder.docx_bytes(), "a.docx", refiner=refiner, refine="tables")).text == convert(builder.docx_bytes(), "a.docx").text
        assert refiner.asked == []

    def test_in_a_worker(self):
        async def run():
            async with IsolatedConverter(workers=1) as converter:
                return await converter.convert(_pdf(2), "a.pdf", refiner=_Refiner(), refine="tables")

        result = asyncio.run(run())
        assert result.refined_table_pages == (1, 2) and result.text == asyncio.run(aconvert(_pdf(2), "a.pdf", refiner=_Refiner(), refine="tables")).text


class _Anthropic:
    def __init__(self, stop_reason: str = "end_turn") -> None:
        self.calls: list[dict] = []
        self.stop_reason = stop_reason
        self.messages = SimpleNamespace(create=self._create)

    async def _create(self, **arguments):
        self.calls.append(arguments)
        return SimpleNamespace(stop_reason=self.stop_reason, content=[
            SimpleNamespace(type="text", text=_answer(arguments["messages"][0]["content"][1]["text"]))])


class _Gemini:
    def __init__(self) -> None:
        self.calls: list[dict] = []
        self.aio = SimpleNamespace(models=SimpleNamespace(generate_content=self._generate))

    async def _generate(self, **arguments):
        self.calls.append(arguments)
        return SimpleNamespace(text=_answer(next(part for part in arguments["contents"] if isinstance(part, str))))


class _Chat:
    def __init__(self) -> None:
        self.calls: list = []

    async def ainvoke(self, messages):
        self.calls.append(messages)
        return SimpleNamespace(text=_answer(messages[0].content[0]["text"]))


class TestProviders:
    def test_openai_or_any_langchain_model(self):
        pytest.importorskip("langchain_core")
        model = _Chat()
        result = _refined(OpenAIRefiner(model))

        assert _TABLE in result.text
        picture = model.calls[0][0].content[1]["image_url"]
        assert picture["url"].startswith("data:image/png;base64,") and picture["detail"] == "high"

    def test_anthropic(self):
        client = _Anthropic()
        result = _refined(AnthropicRefiner(client))

        assert _TABLE in result.text
        (call,) = client.calls
        assert call["model"] == DEFAULT_ANTHROPIC_REFINER_MODEL
        source = call["messages"][0]["content"][0]["source"]
        assert source["media_type"] == "image/png" and base64.b64decode(source["data"]).startswith(b"\x89PNG")

    @pytest.mark.parametrize("reason", ["refusal", "max_tokens"])
    def test_an_answer_anthropic_did_not_finish_is_a_failure(self, reason):
        assert _refined(AnthropicRefiner(_Anthropic(reason))).warning_codes == ["pages_not_refined"]

    def test_gemini(self):
        pytest.importorskip("google.genai")
        client = _Gemini()

        assert _TABLE in _refined(GeminiRefiner(client)).text
        assert client.calls[0]["model"] == DEFAULT_GEMINI_REFINER_MODEL

    @pytest.mark.parametrize(("provider", "kind", "model"), [
        ("openai", OpenAIRefiner, DEFAULT_OPENAI_REFINER_MODEL),
        ("anthropic", AnthropicRefiner, DEFAULT_ANTHROPIC_REFINER_MODEL),
        ("gemini", GeminiRefiner, DEFAULT_GEMINI_REFINER_MODEL),
    ])
    def test_one_by_the_name_of_its_provider(self, provider, kind, model):
        refiner = page_refiner(provider)
        assert type(refiner) is kind and refiner._describer._model_name == model and refiner._describer._timeout == 300.0

        refiner = page_refiner(provider, model_name="another", timeout=5.0, max_retries=0)
        described = refiner._describer
        assert (described._model_name, described._timeout, described._max_retries) == ("another", 5.0, 0)

    def test_an_unknown_provider(self):
        with pytest.raises(ValueError, match="openai"):
            page_refiner("another")

    @pytest.mark.parametrize(("provider", "module"), [("openai", "langchain_openai"), ("anthropic", "anthropic"), ("gemini", "google.genai")])
    def test_a_missing_extra_is_said_by_check(self, provider, module, monkeypatch):
        import sys

        monkeypatch.setitem(sys.modules, module, None)
        if module == "google.genai":
            monkeypatch.setitem(sys.modules, "google", None)

        async def run() -> None:
            page_refiner(provider).check()

        with pytest.raises(ImportError, match=rf"opendockit\[{provider}\]"):
            asyncio.run(run())


class _CliRefiner(_Refiner):
    def check(self) -> None: ...

    async def aclose(self) -> None: ...


class _CliDescriber(_Describer):
    def check(self) -> None: ...

    async def aclose(self) -> None: ...


class TestCommandLine:
    @pytest.fixture
    def refiner(self, monkeypatch):
        refiner = _CliRefiner()
        refiner.made = []

        def make(provider, *, model_name=None):
            refiner.made.append((provider, model_name))
            return refiner

        monkeypatch.setattr(cli, "page_refiner", make)
        return refiner

    @staticmethod
    def _run(monkeypatch, capsys, *arguments):
        monkeypatch.setattr("sys.argv", ["opendockit", *map(str, arguments)])
        code = cli.main()
        captured = capsys.readouterr()
        return code, captured.out, captured.err

    def test_the_tables_of_a_pdf(self, refiner, tmp_path, monkeypatch, capsys):
        (tmp_path / "a.pdf").write_bytes(_pdf(2))
        code, out, err = self._run(monkeypatch, capsys, tmp_path / "a.pdf", "--refine-tables", "--provider", "gemini", "--model", "m")

        assert code == 0 and out.count(_TABLE) == 2 and refiner.made == [("gemini", "m")]
        assert err.strip() == "[tables] Corrected by the vision model on page(s) 1, 2."

    def test_nothing_is_asked_without_the_option(self, refiner, tmp_path, monkeypatch, capsys):
        (tmp_path / "a.pdf").write_bytes(_pdf())
        code, out, err = self._run(monkeypatch, capsys, tmp_path / "a.pdf", "--provider", "anthropic")

        assert code == 0 and refiner.made == [] and refiner.asked == [] and err == "" and "| Region |" not in out

    def test_json_names_the_pages_and_has_no_pictures_of_them(self, refiner, tmp_path, monkeypatch, capsys):
        (tmp_path / "a.pdf").write_bytes(_pdf(2))
        _, out, _ = self._run(monkeypatch, capsys, tmp_path / "a.pdf", "--refine-tables", "--refine-pages", "2", "--json")

        payload = json.loads(out)
        assert payload["refined_table_pages"] == [2] and "page_pictures" not in payload and refiner.asked == [2]

    def test_another_format_is_said_and_nothing_is_sent(self, refiner, tmp_path, monkeypatch, capsys):
        (tmp_path / "a.docx").write_bytes(builder.docx_bytes())
        code, _, err = self._run(monkeypatch, capsys, tmp_path / "a.docx", "--refine-tables")

        assert code == 0 and refiner.asked == [] and "--refine-tables is for PDFs" in err

    def test_a_missing_key_is_said_before_a_page_is_sent(self, tmp_path, monkeypatch, capsys):
        pytest.importorskip("langchain_openai")
        monkeypatch.delenv("OPENAI_API_KEY", raising=False)
        monkeypatch.delenv("OPENAI_ADMIN_KEY", raising=False)
        (tmp_path / "a.pdf").write_bytes(_pdf())
        code, out, err = self._run(monkeypatch, capsys, tmp_path / "a.pdf", "--refine-tables")

        assert code == 1 and out == "" and err.startswith("Cannot use --refine-tables: ") and "OPENAI_API_KEY" in err

    @pytest.mark.parametrize(("value", "pages"), [("3", {3}), ("2,5-8", {2, 5, 6, 7, 8}), (" 1 - 2 , 2", {1, 2})])
    def test_pages(self, value, pages):
        assert cli._pages(value) == pages

    @pytest.mark.parametrize("value", ["", "0", "5-2", "a", "1,", "-3", "1-", "٣", "1-99999999999"])
    def test_what_is_no_page(self, value, tmp_path, monkeypatch, capsys):
        with pytest.raises(SystemExit) as exited:
            self._run(monkeypatch, capsys, tmp_path, "--refine-tables", f"--refine-pages={value}")
        assert exited.value.code == 2 and "not pages" in capsys.readouterr().err

    def test_pages_without_the_option(self, tmp_path, monkeypatch, capsys):
        with pytest.raises(SystemExit) as exited:
            self._run(monkeypatch, capsys, tmp_path / "a.pdf", "--refine-pages", "2")
        assert exited.value.code == 2 and "--refine-tables" in capsys.readouterr().err

    def test_a_folder(self, refiner, tmp_path, monkeypatch, capsys):
        (tmp_path / "in").mkdir()
        (tmp_path / "in" / "a.pdf").write_bytes(_pdf())
        (tmp_path / "in" / "b.docx").write_bytes(builder.docx_bytes())
        (tmp_path / "in" / "photo.png").write_bytes(builder.png_bytes())
        code, _, err = self._run(monkeypatch, capsys, tmp_path / "in", "-o", tmp_path / "out", "--refine-tables")

        assert code == 0 and _TABLE in (tmp_path / "out" / "a.pdf.md").read_text(encoding="utf-8")
        assert "Converted: 2. Failed: 0." in err   # a picture is for --describe

    def test_a_folder_whose_calls_fail(self, refiner, tmp_path, monkeypatch, capsys):
        (tmp_path / "in").mkdir()
        (tmp_path / "in" / "one.pdf").write_bytes(_pdf())
        (tmp_path / "in" / "two.pdf").write_bytes(_pdf(2))
        refiner.fails = {1}
        code, _, err = self._run(monkeypatch, capsys, tmp_path / "in", "-o", tmp_path / "out", "--refine-tables")

        assert code == 1 and [path.name for path in (tmp_path / "out").iterdir()] == ["two.pdf.md"]
        assert "[failed] one.pdf: The vision model call failed for every page, so no result was written." in err
        assert "[incomplete] two.pdf: the vision model call failed for 1 page(s)." in err

    def test_a_folder_whose_asked_pages_all_fail(self, refiner, tmp_path, monkeypatch, capsys):
        (tmp_path / "in").mkdir()
        (tmp_path / "in" / "a.pdf").write_bytes(_pdf(3))
        refiner.fails = {2}
        code, _, err = self._run(monkeypatch, capsys, tmp_path / "in", "-o", tmp_path / "out", "--refine-tables", "--refine-pages", "2")

        assert code == 1 and "[failed] a.pdf: The vision model call failed for every page" in err

    def test_a_folder_keeps_what_was_answered(self, refiner, tmp_path, monkeypatch, capsys):
        """The pictures were described and paid for, and thrown away with the file when every page had failed."""
        describer = _CliDescriber()
        monkeypatch.setattr(cli, "image_describer", lambda *args, **options: describer)
        (tmp_path / "in").mkdir()
        (tmp_path / "in" / "a.pdf").write_bytes(_pdf(photo=True))
        refiner.fails = {1}
        code, _, err = self._run(monkeypatch, capsys, tmp_path / "in", "-o", tmp_path / "out", "--refine-tables", "--describe")

        assert code == 1 and "[incomplete] a.pdf: the vision model call failed for 1 page(s)." in err
        assert "a red square" in (tmp_path / "out" / "a.pdf.md").read_text(encoding="utf-8")

    def test_a_folder_with_a_pdf_that_must_not_be_drawn(self, refiner, tmp_path, monkeypatch, capsys):
        """No call was made, and none will be the next time: the text is written, with its warning."""
        from opendockit._cli_folder import Folder, Run

        failed = [PagePicture(1, b"", failed=True)]
        result = ConversionResult(format=DocumentFormat.PDF, text="", sections=[], page_pictures=failed)
        folder = Folder.__new__(Folder)
        folder.pictures = False
        run = Run()

        assert folder._unanswered(run, "a.pdf", 0, result) is None and run.incomplete == []

    def test_pages_the_document_does_not_have(self, refiner, tmp_path, monkeypatch, capsys):
        (tmp_path / "a.pdf").write_bytes(_pdf())
        code, _, err = self._run(monkeypatch, capsys, tmp_path / "a.pdf", "--refine-tables", "--refine-pages", "77")

        assert code == 0 and refiner.asked == [] and "[tables] No page was sent" in err
