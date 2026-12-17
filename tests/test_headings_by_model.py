"""`refine_pages` asked about headings: which lines of a PDF are headings, and their levels, by a vision model, which is a fake
here (docs/decisions/headings-by-model.md). The calls, the failures and the providers are those of test_tables.py."""

import asyncio
from io import BytesIO
import json
import pickle
import re
from types import SimpleNamespace

import pytest

from opendockit import (
    AnthropicRefiner,
    ConvertOptions,
    GeminiRefiner,
    IsolatedConverter,
    OpenAIRefiner,
    PagePicture,
    aconvert,
    cli,
    convert,
    refine_pages,
)
from opendockit.refine import HEADINGS_PROMPT, LEVELS_PROMPT, TABLES_AND_HEADINGS_PROMPT, TABLES_PROMPT


_WITH_PICTURES = ConvertOptions(page_pictures=True)
_TITLES = {1: "Yearly report", 2: "Orchards", 3: "Bridges"}
_TEXT = ("apple trees stand along the old road to the sea", "stone walls keep the wind from the young plants",
         "seven quiet gardens lie behind the mill", "paper lanterns hang over the gate at dusk")


def _pdf(pages: int = 2, *, outline: bool = False, table: bool = False) -> bytes:
    """Each page has a title in the letters of its text, which the rules cannot tell from it, and a large line that is none."""
    from reportlab.pdfgen import canvas

    buffer = BytesIO()
    page = canvas.Canvas(buffer, pagesize=(595, 842))
    for number in range(1, pages + 1):
        page.setFont("Helvetica-Bold", 20)
        page.drawString(72, 760, f"{'One Two Three Four Five Six'.split()[number - 1]} for sale")
        if outline:
            page.bookmarkPage(str(number))
            page.addOutlineEntry(f"{'One Two Three Four Five Six'.split()[number - 1]} for sale", str(number), level=0)
        page.setFont("Helvetica", 11)
        page.drawString(72, 700, _TITLES.get(number, f"Part {number}"))
        for line in range(4):
            page.drawString(72, 660 - 14 * line, f"{_TEXT[(line + number) % 4].capitalize()} and {_TEXT[(line * number + 1) % 4]}.")
        for index, cell in enumerate(("Region", "Sales", "North", "1,250", "South", "980") if table else ()):
            page.drawString(300 if index % 2 else 72, 500 - 40 * index, cell)
        page.showPage()
    page.save()
    return buffer.getvalue()


def _blocks(prompt: str) -> dict[str, int]:
    return {text: int(number) for number, text in re.findall(r"^\[(\d+)\]\n(.*?)(?=\n\n\[\d+\]\n|\Z)", prompt, re.M | re.S)}


class _Refiner:
    """Names the title of each page; `levels` is its answer to the question about levels."""

    def __init__(self, *, levels: object = None, fails: tuple[int | None, ...] = ()) -> None:
        self.levels = levels
        self.fails = fails
        self.asked: list[int | None] = []
        self.prompts: list[str] = []

    async def refine(self, prompt: str, page: PagePicture | None) -> str:
        number = None if page is None else page.section_index
        self.asked.append(number)
        self.prompts.append(prompt)
        if number in self.fails:
            raise RuntimeError("the provider is down")
        if page is None:
            count = len(re.findall(r"^\d+\. \(page", prompt, re.M))
            return self.levels if isinstance(self.levels, str) else json.dumps(
                self.levels or {str(place): 1 if place == 1 else 2 for place in range(1, count + 1)})
        blocks, title = _blocks(prompt), _TITLES.get(number, f"Part {number}")
        answer = {"headings": [{"blocks": [blocks[title]], "text": title}]}
        if '"edits"' in prompt:
            cells = ("Region", "Sales", "North", "1,250", "South", "980")
            answer["edits"] = [{"blocks": [blocks[cell] for cell in cells],
                                "markdown": "| Region | Sales |\n| --- | --- |\n| North | 1,250 |\n| South | 980 |"}] if "Region" in blocks else []
        return json.dumps(answer)


def _refined(refiner, data: bytes | None = None, **arguments):
    arguments.setdefault("what", "headings")
    return asyncio.run(refine_pages(convert(data or _pdf(), "a.pdf", _WITH_PICTURES), refiner, **arguments))


def _headings(result) -> list[tuple[int | None, str | None]]:
    return [(item.level, item.title) for item in result.outline() if item.kind == "heading"]


class TestHeadings:
    def test_those_the_model_names_and_no_others(self):
        before = convert(_pdf(), "a.pdf", _WITH_PICTURES)
        assert [title for _, title in _headings(before)] == ["One for sale", "Two for sale"]
        result = _refined(_Refiner())

        assert _headings(result) == [(1, "Yearly report"), (2, "Orchards")]
        assert result.refined_heading_pages == (1, 2) and result.refined_table_pages == ()
        assert result.page_pictures == [] and result.warnings == []
        assert re.sub(r"[#\s]", "", result.text) == re.sub(r"[#\s]", "", before.text)

    def test_what_the_rules_had_right_is_no_change(self):
        class Same(_Refiner):
            async def refine(self, prompt, page):
                if page is None:
                    return '{"1": 2, "2": 2}'
                block = next(text for text in _blocks(prompt) if text.endswith("for sale"))
                return json.dumps({"headings": [{"blocks": [0], "text": block}]})

        before = convert(_pdf(), "a.pdf", _WITH_PICTURES)
        result = _refined(Same())
        assert {title for _, title in _headings(before)} == {title for _, title in _headings(result)}
        assert result.refined_heading_pages == (() if _headings(before)[0][0] == 2 else (1, 2))

    def test_a_page_without_one(self):
        class None_(_Refiner):
            async def refine(self, prompt, page):
                assert page is not None   # no heading, no question about levels
                return '{"headings": []}'

        result = _refined(None_())
        assert _headings(result) == [] and result.refined_heading_pages == (1, 2) and "One for sale" in result.text

    def test_tables_and_headings_are_one_call(self):
        refiner = _Refiner()
        result = _refined(refiner, _pdf(table=True), what=("tables", "headings"))

        assert refiner.asked == [1, 2, None]
        assert result.refined_table_pages == result.refined_heading_pages == (1, 2)
        assert "| North | 1,250 |" in result.text and _headings(result) == [(1, "Yearly report"), (2, "Orchards")]

    def test_both_by_default(self):
        refiner = _Refiner()
        asyncio.run(aconvert(_pdf(), "a.pdf", refiner=refiner))
        assert refiner.prompts[0].startswith(TABLES_AND_HEADINGS_PROMPT) and refiner.asked == [1, 2, None]

    def test_the_headings_stay_when_the_tables_are_asked_about_again(self):
        class Loses(_Refiner):
            async def refine(self, prompt, page):
                answer = await super().refine(prompt.partition("\n\n=== YOUR FIRST ANSWER")[0], page)
                if page is not None and "=== YOUR FIRST ANSWER" not in prompt:
                    return answer.replace("1,250 |", "|")
                return answer

        refiner = Loses()
        result = _refined(refiner, _pdf(1, table=True), what=("tables", "headings"))
        assert refiner.asked == [1, 1, None] and refiner.prompts[1].startswith(TABLES_PROMPT)
        assert "| North | 1,250 |" in result.text and _headings(result) == [(1, "Yearly report")]

    @pytest.mark.parametrize("what", [(), "titles", ("tables", "titles")])
    def test_another_name_is_refused_before_anything_is_converted(self, what):
        with pytest.raises(ValueError, match="what must hold"):
            _refined(_Refiner(), what=what)
        with pytest.raises(ValueError, match="what must hold"):
            asyncio.run(aconvert(b"%PDF-no document", "a.pdf", refiner=_Refiner(), refine=what))


class TestQuestions:
    """Measured as they are (docs/decisions/headings-by-model.md): a changed question is another method."""

    def test_they_are_the_measured_ones(self):
        from hashlib import sha256

        assert [sha256(prompt.encode()).hexdigest()[:16] for prompt in (TABLES_AND_HEADINGS_PROMPT, HEADINGS_PROMPT, LEVELS_PROMPT)] == \
            ["875394cdd5bd133a", "d3d29c3cfdaa1fa1", "9fcbd473f5d3149f"]

    def test_the_headings_of_the_rules_are_not_shown(self):
        refiner = _Refiner()
        _refined(refiner)
        assert "for sale" in refiner.prompts[0] and "# " not in refiner.prompts[0].partition("=== BLOCKS ===")[2]

    def test_the_levels_are_asked_with_the_pages(self):
        refiner = _Refiner()
        _refined(refiner)
        assert refiner.prompts[-1] == LEVELS_PROMPT + "1. (page 1) Yearly report\n2. (page 2) Orchards"


class TestNamedByItsAuthor:
    """A PDF whose bookmarks name every heading found in it keeps them: the model took 15 of 107 such documents further from
    what their author wrote, and none nearer."""

    def test_it_keeps_its_headings_and_costs_nothing(self):
        data, refiner = _pdf(outline=True), _Refiner()
        before = convert(data, "a.pdf", _WITH_PICTURES)
        assert before.headings_stated and len(_headings(before)) == 2
        assert _refined(refiner, data).text == before.text and refiner.asked == []

    def test_its_tables_are_asked_about_alone(self):
        refiner = _Refiner()
        result = _refined(refiner, _pdf(outline=True, table=True), what=("tables", "headings"))
        assert refiner.asked == [1, 2] and all(prompt.startswith(TABLES_PROMPT) for prompt in refiner.prompts)
        assert result.refined_table_pages == (1, 2) and result.refined_heading_pages == ()

    def test_not_when_the_rules_found_one_it_does_not_name(self):
        """The bar of an attachment, drawn as a table of one row, is a heading too."""
        from reportlab.pdfbase import pdfmetrics
        from reportlab.pdfbase.cidfonts import UnicodeCIDFont
        from reportlab.pdfgen import canvas

        pdfmetrics.registerFont(UnicodeCIDFont("HYSMyeongJo-Medium"))

        def pdf(label: str) -> bytes:
            buffer = BytesIO()
            page = canvas.Canvas(buffer, pagesize=(595, 842))
            page.setFont("Helvetica-Bold", 20)
            page.drawString(72, 760, "One for sale")
            page.bookmarkPage("a")
            page.addOutlineEntry("One for sale", "a", level=0)
            page.setFont("HYSMyeongJo-Medium", 11)
            page.rect(72, 600, 60, 24)
            page.rect(132, 600, 300, 24)
            page.drawString(80, 608, label)
            page.drawString(140, 608, "행사 일정 안내")
            for line in range(4):
                page.drawString(72, 560 - 14 * line, f"{_TEXT[line].capitalize()} and {_TEXT[(line + 1) % 4]}.")
            page.save()
            return buffer.getvalue()

        bar = convert(pdf("붙임 1"), "a.pdf")
        assert "## 붙임 1 행사 일정 안내" in bar.text and not bar.headings_stated
        assert convert(pdf("장소"), "a.pdf").headings_stated

    def test_without_bookmarks_or_without_a_heading(self):
        assert not convert(_pdf(), "a.pdf").headings_stated
        assert not convert(b"# a\n", "a.md").headings_stated


class TestLevels:
    def test_a_long_document_is_asked_about_in_parts(self, monkeypatch):
        monkeypatch.setattr("opendockit.refine._LEVELS_AT_ONCE", 2)
        monkeypatch.setattr("opendockit.refine._LEVELS_SHOWN", 1)
        refiner = _Refiner(levels={"1": 3, "2": 4})
        result = _refined(refiner, _pdf(3))

        assert refiner.asked == [1, 2, 3, None, None] and [level for level, _ in _headings(result)] == [3, 4, 3]
        assert "\nlevel 4: Orchards\n" in refiner.prompts[-1] and "Yearly report" not in refiner.prompts[-1]
        assert refiner.prompts[-1].endswith("\n1. (page 3) Bridges")

    @pytest.mark.parametrize("levels", ["", "[1, 2]", "{}", '{"1": "a"}', '{"1": 0}', "[" * 9000 + "{" * 9000 + "}"])
    def test_an_answer_that_cannot_be_read_is_asked_for_once_more(self, levels):
        refiner = _Refiner(levels=levels) if levels else _Refiner(levels=" ")
        result = _refined(refiner)
        assert refiner.asked == [1, 2, None, None] and [level for level, _ in _headings(result)] == [2, 2]
        assert result.warning_codes == ["heading_levels_missing"]

    def test_one_left_out_is_asked_for_once_more_and_said(self):
        refiner = _Refiner(levels={"1": 1, "2": True})
        result = _refined(refiner)
        assert refiner.asked == [1, 2, None, None] and [level for level, _ in _headings(result)] == [1, 2]
        assert result.warning_codes == ["heading_levels_missing"]

    def test_the_second_answer_fills_the_first(self):
        class Halves(_Refiner):
            async def refine(self, prompt, page):
                self.levels = {"1": 1} if self.asked.count(None) == 0 else {"1": 5, "2": 3}
                return await super().refine(prompt, page)

        result = _refined(Halves())
        assert [level for level, _ in _headings(result)] == [1, 3] and result.warnings == []

    def test_after_a_failed_call_they_are_asked_for_again(self):
        result = _refined(_Refiner(fails=(None,)))
        assert result.warning_codes == ["heading_levels_missing"] and result.heading_levels_missing
        refiner = _Refiner()
        again = asyncio.run(refine_pages(pickle.loads(pickle.dumps(result)), refiner))
        assert refiner.asked == [None] and again.warnings == [] and not again.heading_levels_missing
        assert again.text == _refined(_Refiner()).text

    def test_a_page_that_failed_stays_until_it_is_asked_again(self):
        refiner = _Refiner(fails=(2,), levels={"1": 3})
        result = _refined(refiner)
        assert refiner.prompts[-1].endswith("\n1. (page 1) Yearly report") and _headings(result) == [(3, "Yearly report"), (1, "Two for sale")]
        assert result.warning_codes == ["pages_not_refined"] and result.refined_heading_pages == (1,)

        refiner = _Refiner()
        again = asyncio.run(refine_pages(pickle.loads(pickle.dumps(result)), refiner, what="headings"))
        assert "1. (page 1) Yearly report\n2. (page 2) Orchards" in refiner.prompts[-1]   # over all the pages it answered for
        assert again.text == _refined(_Refiner()).text and again.warnings == []

    def test_nothing_of_a_page_left_out_is_sent(self):
        refiner = _Refiner(levels={"1": 4})
        result = _refined(refiner, pages=[1])
        assert refiner.asked == [1, None] and not any("Two for sale" in prompt or "Orchards" in prompt for prompt in refiner.prompts)
        assert _headings(result) == [(4, "Yearly report"), (1, "Two for sale")] and result.refined_heading_pages == (1,)


class TestEntryPoints:
    def test_in_a_worker(self):
        async def run():
            converter = IsolatedConverter()
            try:
                return await converter.convert(_pdf(), "a.pdf", refiner=_Refiner(), refine=("headings",))
            finally:
                await converter.aclose()

        assert asyncio.run(run()).text == _refined(_Refiner()).text

    def test_the_question_about_levels_has_no_picture(self):
        """Each provider is sent the text alone."""
        pytest.importorskip("langchain_core")
        pytest.importorskip("google.genai")
        calls = []

        class Chat:
            async def ainvoke(self, messages):
                calls.append(messages[0].content)
                return SimpleNamespace(text='{"1": 1}', response_metadata={})

        class Messages:
            async def create(self, **call):
                calls.append(call["messages"][0]["content"])
                return SimpleNamespace(stop_reason="end_turn", content=[SimpleNamespace(type="text", text='{"1": 1}')])

        class Models:
            async def generate_content(self, *, model, contents):
                calls.append(contents)
                return SimpleNamespace(text='{"1": 1}', candidates=[])

        async def run():
            for refiner in (OpenAIRefiner(Chat()), AnthropicRefiner(SimpleNamespace(messages=Messages())),
                            GeminiRefiner(SimpleNamespace(aio=SimpleNamespace(models=Models())))):
                assert await refiner.refine("the question", None) == '{"1": 1}'

        asyncio.run(run())
        assert calls == [[{"type": "text", "text": "the question"}], [{"type": "text", "text": "the question"}], ["the question"]]


class TestCommandLine:
    @pytest.fixture
    def run(self, monkeypatch, capsys, tmp_path):
        class Refiner(_Refiner):
            def check(self):
                pass

            async def aclose(self):
                pass

        def run(data, *arguments):
            refiner = Refiner()
            monkeypatch.setattr(cli, "page_refiner", lambda provider, *, model_name=None: refiner)
            (tmp_path / "a.pdf").write_bytes(data)
            monkeypatch.setattr("sys.argv", ["opendockit", str(tmp_path / "a.pdf"), *arguments])
            assert cli.main() == 0
            captured = capsys.readouterr()
            return refiner, captured.out, captured.err

        return run

    def test_the_headings(self, run):
        refiner, out, err = run(_pdf(), "--refine-headings")
        assert "# Yearly report\n" in out and "\n## Orchards\n" in out and refiner.asked == [1, 2, None]
        assert err == "[headings] Corrected by the vision model on page(s) 1, 2.\n"

    def test_both(self, run):
        refiner, out, err = run(_pdf(table=True), "--refine-headings", "--refine-tables", "--refine-pages", "2", "--json")
        assert json.loads(out)["refined_heading_pages"] == [2] and refiner.asked == [2, None]
        assert err == "[tables] Corrected by the vision model on page(s) 2.\n[headings] Corrected by the vision model on page(s) 2.\n"

    def test_headings_named_by_the_author(self, run):
        refiner, _, err = run(_pdf(outline=True), "--refine-headings")
        assert refiner.asked == [] and err == "[headings] Kept: the bookmarks of this PDF name every heading found in it.\n"

    def test_its_tables_are_corrected_all_the_same(self, run):
        _, _, err = run(_pdf(outline=True, table=True), "--refine-headings", "--refine-tables")
        assert err == ("[headings] Kept: the bookmarks of this PDF name every heading found in it.\n"
                       "[tables] Corrected by the vision model on page(s) 1, 2.\n")
