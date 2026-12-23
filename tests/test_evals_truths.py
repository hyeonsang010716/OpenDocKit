"""The scorer of the neutral truths: headings by precision and recall, tables by TEDS and false tables, open entries
neither rewarded nor charged, and the holdout half never named."""

import json
from pathlib import Path

import pytest

from evals.truths import heading_card, main, score_headings, score_tables, table_card


def _truth(*entries: tuple[str, str], unlisted: tuple[str, ...] = ()) -> dict:
    return {"id": "x", "suitable": True,
            "headings": [{"page": 1, "lines": [1], "text": text, "label": label, "level": 1, "role": "heading"}
                         for text, label in entries],
            "unlisted": [{"text": text} for text in unlisted]}


def test_a_heading_of_the_truth_written_as_one_is_right_and_one_written_as_text_is_missed() -> None:
    scored = score_headings(_truth(("1. 사업개요", "heading"), ("2. 추진 일정", "heading")), "## 1. 사업개요\n\n2. 추진 일정\n")
    assert scored["right"] == 1
    assert scored["missed"] == ["2. 추진 일정"]
    assert scored["wrong"] == []


def test_a_line_the_truth_leaves_open_is_neither_right_nor_wrong() -> None:
    scored = score_headings(_truth(("보도자료", "open")), "# 보도자료\n\nText.\n")
    assert scored == {"right": 0, "wrong": [], "missed": []}


def test_a_heading_the_truth_does_not_have_is_wrong() -> None:
    scored = score_headings(_truth(("Results", "heading")), "## Results\n\n## 2021-03-03\n")
    assert scored["wrong"] == ["2021-03-03"]


def test_a_short_open_entry_excuses_no_heading_that_merely_holds_it() -> None:
    scored = score_headings(_truth(("Results", "heading"), ("1", "open")), "## Results\n\n## Table 1 of 2021\n\n## Figure 10\n")
    assert scored["wrong"] == ["Table 1 of 2021", "Figure 10"]


def test_a_piece_of_a_found_heading_is_not_a_second_mistake() -> None:
    scored = score_headings(_truth(("3 Methods of measuring", "heading")), "## 3 Methods of measuring\n\n## Methods\n")
    assert scored["right"] == 1
    assert scored["wrong"] == []


def test_a_heading_in_angle_brackets_is_read() -> None:
    scored = score_headings(_truth(("<붙임 1> 사업 개요", "heading")), "## <붙임 1> 사업 개요\n\n## <사진 설명>\n\n## <br>\n")
    assert (scored["right"], scored["wrong"]) == (1, ["<사진 설명>"])


def test_a_table_after_a_less_than_sign_is_a_written_table() -> None:
    assert score_tables([_TABLE], "if a<b, then\n\n| Name | Age |\n| --- | --- |\n| Kim | 30 |\n") == score_tables(
        [_TABLE], "if so, then\n\n| Name | Age |\n| --- | --- |\n| Kim | 30 |\n")


def test_headings_inside_a_code_fence_are_not_headings() -> None:
    scored = score_headings(_truth(("Results", "heading")), "```\n# Results\n```\n")
    assert scored["missed"] == ["Results"]


_TABLE = {"clear": True, "html": "<table><tr><td>Name</td><td>Age</td></tr><tr><td>Kim</td><td>30</td></tr></table>",
          "words": ["name", "age", "kim", "30"]}


def test_a_clear_table_written_cell_for_cell_scores_one() -> None:
    scored = score_tables([_TABLE], "| Name | Age |\n| --- | --- |\n| Kim | 30 |\n")
    assert scored["teds"] == [1.0]
    assert scored["false"] == 0


def test_a_clear_table_not_written_scores_zero() -> None:
    assert score_tables([_TABLE], "Name Age Kim 30\n")["teds"] == [0.0]


def test_a_written_table_that_is_no_table_of_the_truth_is_false_and_an_open_one_is_not_counted() -> None:
    markdown = "| Name | Age |\n| --- | --- |\n| Kim | 30 |\n\n| 보도시점 | 2026. 11. 20. |\n| --- | --- |\n"
    assert score_tables([_TABLE], markdown)["false"] == 1
    opened = {"clear": False, "html": "<table><tr><td>보도시점</td></tr></table>", "words": ["보도시점", "2026.", "11.", "20."]}
    scored = score_tables([_TABLE, opened], markdown)
    assert (scored["counted"], scored["false"]) == (1, 0)


def _set(tmp_path: Path) -> Path:
    folder = tmp_path / "set"
    (folder / "headings").mkdir(parents=True)
    (folder / "tables").mkdir()
    manifest = {}
    for ident, half in (("d1", "dev"), ("d2", "dev"), ("h1", "holdout")):
        manifest[ident] = {"path": f"pdfs/{ident}.pdf", "half": half}
        truth = _truth(("Introduction", "heading"), ("Results", "heading"))
        truth["id"] = ident
        (folder / "headings" / f"{ident}.json").write_text(json.dumps(truth))
        (folder / "tables" / f"{ident}.json").write_text(json.dumps({"tables": [_TABLE]}))
    (folder / "manifest.json").write_text(json.dumps(manifest))
    return folder


def _write(folder: Path, texts: dict[str, str]) -> Path:
    folder.mkdir()
    for ident, text in texts.items():
        (folder / f"{ident}.md").write_text(text, encoding="utf-8")
    return folder


def test_the_card_is_the_mean_f1_of_its_half(tmp_path: Path) -> None:
    folder = _set(tmp_path)
    markdown = _write(tmp_path / "md", {"d1": "# Introduction\n\n# Results\n", "d2": "# Introduction\n\nResults\n"})
    card = heading_card(folder, markdown, "dev")
    assert card["documents"] == {"d1": (1.0, 0), "d2": (pytest.approx(2 / 3), 0)}
    assert card["mean_f1"] == pytest.approx(5 / 6)
    assert table_card(folder, markdown, "dev")["teds"] == 0.0


def test_against_names_the_documents_of_the_dev_half_and_never_those_of_the_holdout(tmp_path: Path, capsys) -> None:
    folder = _set(tmp_path)
    before = _write(tmp_path / "before", {"d1": "Introduction\n", "d2": "# Introduction\n", "h1": "Introduction\n"})
    after = _write(tmp_path / "after", {"d1": "# Introduction\n", "d2": "Introduction\n", "h1": "# Introduction\n"})
    main(["headings", str(folder), str(after), "--against", str(before)])
    out = capsys.readouterr().out
    assert "dev: documents better 1, worse 1" in out
    assert "better d1" in out and "worse  d2" in out
    assert "holdout: documents better 1, worse 0" in out
    assert "h1" not in out


def test_wrong_headings_in_a_document_with_no_heading_in_the_truth_make_it_worse(tmp_path: Path, capsys) -> None:
    folder = _set(tmp_path)
    plain = {"id": "d2", "suitable": True, "headings": [], "unlisted": []}
    (folder / "headings" / "d2.json").write_text(json.dumps(plain))
    before = _write(tmp_path / "before", {"d1": "# Introduction\n\n# Results\n", "d2": "Text.\n"})
    after = _write(tmp_path / "after", {"d1": "# Introduction\n\n# Results\n", "d2": "# Text.\n\n# 2021\n"})
    main(["headings", str(folder), str(after), "--against", str(before), "--half", "dev"])
    out = capsys.readouterr().out
    assert "dev: documents better 0, worse 1" in out
    assert "worse  d2" in out
