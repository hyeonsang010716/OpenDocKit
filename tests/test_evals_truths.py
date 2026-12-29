"""The scorer of the neutral truths: headings by precision and recall, tables by TEDS and false tables, open entries
neither rewarded nor charged, and the holdout half never named."""

import json
from pathlib import Path

import pytest

from evals.truths import _moved, group_headers, groups_in_place, heading_card, main, score_headings, score_tables, table_card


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


_GROUPED = ('<table><tr><th rowspan="2">Domain</th><th colspan="2">All items</th><th colspan="2">New items</th></tr>'
            "<tr><th>Number</th><th>Percent</th><th>Number</th><th>Percent</th></tr>"
            "<tr><th>Total</th><td>135</td><td>100</td><td>60</td><td>99</td></tr></table>")


def _kept(*rows: str) -> tuple[int, int]:
    """The groups in place of a pipe table of these rows, the first the header."""
    truth = {"clear": True, "html": _GROUPED, "words": "domain all items new number percent total 135 100 60 99".split()}
    lines = [rows[0], "| " + " | ".join("---" for _ in rows[0].strip("|").split("|")) + " |", *rows[1:]]
    scored = score_tables([truth], "\n".join(lines) + "\n")
    return scored["groups_kept"], scored["groups"]


_NAMES, _VALUES = "| Domain | Number | Percent | Number | Percent |", "| Total | 135 | 100 | 60 | 99 |"


def test_the_names_over_several_columns_of_a_table_are_its_group_headers() -> None:
    groups, width = group_headers(_GROUPED)
    assert (width, [(text, list(columns)) for text, columns, _ in groups]) == (5, [("allitems", [1, 2]), ("newitems", [3, 4])])


@pytest.mark.parametrize("html", [
    '<table><tr><th colspan="2">Title</th></tr><tr><th>A</th><th>B</th></tr></table>',  # over the whole table: a title
    '<table><tr><th colspan="2">Time</th><th>What</th></tr><tr><td>14:00</td><td>2</td><td>Opening</td></tr></table>',
])
def test_a_title_and_the_name_of_a_column_drawn_as_two_are_no_groups(html: str) -> None:
    assert group_headers(html)[0] == []


def test_a_group_header_is_in_place_over_its_columns_whatever_the_notation() -> None:
    assert groups_in_place(_GROUPED, _GROUPED) == (2, 2)
    assert _kept("| | All items | | New items | |", _NAMES, _VALUES) == (2, 2)
    assert _kept("| Domain | All items Number | All items Percent | New items Number | New items Percent |", _VALUES) == (2, 2)


def test_a_group_header_outside_the_table_or_over_other_columns_is_not_in_place() -> None:
    assert _kept(_NAMES, _VALUES) == (0, 2)
    assert _kept("| All items | | | New items | |", _NAMES, _VALUES) == (1, 2)
    assert groups_in_place(_GROUPED, "") == (0, 2)


def test_a_group_header_over_too_many_columns_is_not_in_place() -> None:
    wide = _GROUPED.replace('<th rowspan="2">Domain</th><th colspan="2">', '<th colspan="3">').replace("<tr><th>Number", "<tr><th>Domain</th><th>Number", 1)
    assert groups_in_place(_GROUPED, wide) == (1, 2)


def test_with_other_columns_a_group_header_is_placed_by_the_names_under_it() -> None:
    truth = _GROUPED.replace("<th>Number</th><th>Percent</th></tr>", "<th>Count</th><th>Share</th></tr>")  # of the second group
    names = "<tr><td>Domain</td><td></td><td>Number</td><td>Percent</td><td>Count</td><td>Share</td></tr>"
    row = "<tr><td></td><td></td><td>All items</td><td></td><td>{}</td><td>{}</td></tr>"
    assert groups_in_place(truth, "<table>" + row.format("New items", "") + names + "</table>") == (2, 2)
    assert groups_in_place(truth, "<table>" + row.replace("<td></td><td></td>", "<td>New items</td><td></td>", 1).format("", "")
                           + names + "</table>") == (1, 2)


def test_a_name_on_two_lines_of_a_pipe_cell_is_read_with_its_space() -> None:
    """`tables_as_html` escapes the `<br>` of a pipe cell, which was read as the letters 'br' ('allbritems')."""
    assert _kept("| | All<br>items | | New<br/>items | |", _NAMES, _VALUES) == (2, 2)


_PRICES = {"clear": True, "words": "item 2023 2024 rice 10 20 total sum 30 40".split(),
           "html": "<table><tr><th>Item</th><th>FY 2023</th><th>FY 2024</th></tr><tr><th>Rice</th><td>10</td><td>20</td></tr>"
                   "<tr><th>Total sum</th><td>30</td><td>40</td></tr></table>"}
_YEARS, _RICE, _SUM = "| Item | FY<br>2023 | FY 2024 |", "| Rice | 10 | 20 |", "| Total<br>sum | 30 | 40 |"
_RULE = "| --- | --- | --- |"


@pytest.mark.parametrize(("lines", "share"), [
    ((_YEARS, _RULE, _RICE, _SUM), 1.0),
    (("FY 2023", "", "FY 2024", "", _RICE, _RULE, _SUM), 0.0),  # the first row of values stands where the names belong
    ((_YEARS, _RULE, _RICE, "", _SUM, _RULE), 0.5),  # a second piece without the names
    ((_YEARS, _RULE, _RICE, "", _YEARS, _RULE, _SUM), 1.0),
    (("| Item | FY 2024 | FY 2023 |", _RULE, _RICE, _SUM), 0.0),
    ((_YEARS, _RULE, "| Rice | 10 20 | |", _SUM), 0.5),  # two values in one cell
    ((_YEARS, _RULE, _RICE, "| | 30 | 40 |", "| Total sum | | |"), 0.5),
    (("FY 2023 FY 2024", "Rice 10 20", "Total sum 30 40"), 0.0),
])
def test_a_value_is_under_its_names_with_that_of_its_row_beside_and_that_of_its_column_above_it(
        lines: tuple[str, ...], share: float) -> None:
    assert score_tables([_PRICES], "\n".join(lines) + "\n")["named"] == [share]


def test_a_value_under_merged_names_has_the_nearest_ones() -> None:
    truth = ('<table><tr><th rowspan="2">Kind</th><th rowspan="2">Year</th><th colspan="2">Sales</th></tr><tr><th>Home</th><th>Abroad</th></tr>'
             '<tr><th rowspan="2">Steel</th><th>2023</th><td>7</td><td>8</td></tr><tr><th>2024</th><td>9</td><td>6</td></tr></table>')
    rows = "| Kind | Year | Sales Home | Sales Abroad |\n| --- | --- | --- | --- |\n| Steel | 2023 | 7 | 8 |\n| {} | 9 | 6 |\n"
    for last, share in (("| 2024", 1.0), ("Steel | 2024", 1.0), ("Steel |", 0.5)):
        assert score_tables([{"clear": True, "html": truth, "words": ["steel", "kind", "year", "sales"]}], rows.format(last))["named"] == [share]


def test_a_table_without_values_under_two_names_is_not_counted() -> None:
    words = {"clear": True, "html": "<table><tr><th>Name</th><th>Town</th></tr><tr><td>Kim</td><td>Jeju</td></tr></table>", "words": ["kim"]}
    assert score_tables([words], "")["named"] == []


def test_a_document_whose_values_lose_their_names_is_worse_whatever_its_teds() -> None:
    before = {"documents": {"d1": (0.5, 0, 2, 0.8), "d2": (0.5, 0, 1, 0.1)}}
    assert _moved("tables", before, {"documents": {"d1": (0.6, 0, 2, 0.7), "d2": (0.5, 0, 1, 0.9)}}) == (["d2"], ["d1"])


def test_a_document_that_loses_a_group_header_is_worse_whatever_its_teds(tmp_path: Path) -> None:
    before = {"documents": {"d1": (0.5, 0, 2), "d2": (0.5, 0, 1)}}
    assert _moved("tables", before, {"documents": {"d1": (0.6, 0, 1), "d2": (0.5, 0, 2)}}) == (["d2"], ["d1"])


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
