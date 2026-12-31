"""The structure metrics of `evals/metrics.py` and the baseline comparison of `evals/run.py`."""

import json
import random
import re

import pytest

from evals.metrics import Node, edit_distance, lcs_length, outline, paragraph_fates, score, tables_as_html, tree_edit_distance
from evals.run import compare


def _slow_lcs(first: str, second: str) -> int:
    row = [0] * (len(second) + 1)
    for a in first:
        previous = 0
        for index, b in enumerate(second, 1):
            previous, row[index] = row[index], previous + 1 if a == b else max(row[index], row[index - 1])
    return row[-1]


def _slow_edit_distance(first: str, second: str) -> int:
    row = list(range(len(second) + 1))
    for i, a in enumerate(first, 1):
        previous, row[0] = row[0], i
        for j, b in enumerate(second, 1):
            previous, row[j] = row[j], min(row[j] + 1, row[j - 1] + 1, previous + (a != b))
    return row[-1]


class TestSequences:
    def test_bit_parallel_lengths_equal_the_table_method(self):
        rng = random.Random(7)
        for _ in range(300):
            first = "".join(rng.choice("abc가나 ") for _ in range(rng.randrange(0, 90)))
            second = "".join(rng.choice("abc가나 ") for _ in range(rng.randrange(0, 90)))
            # the definitions written here, and the library used in their place when it is installed
            for fast in (False, True):
                assert lcs_length(first, second, fast=fast) == _slow_lcs(first, second)
                assert edit_distance(first, second, fast=fast) == _slow_edit_distance(first, second)

    def test_known_distances(self):
        assert edit_distance("kitten", "sitting") == 3
        assert lcs_length("AGGTAB", "GXTXAYB") == 4
        assert edit_distance("", "abc") == 3 and lcs_length("", "abc") == 0


class TestTreeEditDistance:
    @staticmethod
    def _tree(spec: tuple) -> Node:
        return Node(spec[0], children=[TestTreeEditDistance._tree(child) for child in spec[1:]])

    @staticmethod
    def _by_label(first: Node, second: Node) -> float:
        return 0.0 if first.tag == second.tag else 1.0

    def test_the_example_of_zhang_and_shasha(self):
        first = self._tree(("f", ("d", ("a",), ("c", ("b",))), ("e",)))
        second = self._tree(("f", ("c", ("d", ("a",), ("b",))), ("e",)))
        assert tree_edit_distance(first, second, self._by_label) == 2

    def test_a_missing_subtree_costs_its_nodes(self):
        whole = self._tree(("table", ("tr", ("td",), ("td",)), ("tr", ("td",), ("td",))))
        part = self._tree(("table", ("tr", ("td",), ("td",))))
        assert tree_edit_distance(whole, part, self._by_label) == 3
        assert tree_edit_distance(whole, whole, self._by_label) == 0


class TestTablesAsHtml:
    def test_a_pipe_table_becomes_one_html_line(self):
        text = "Before\n\n| A | B |\n|---|---|\n| 1 | 2 |\n\nAfter\n"
        assert tables_as_html(text) == "Before\n\n<table><tr><th>A</th><th>B</th></tr><tr><td>1</td><td>2</td></tr></table>\n\nAfter\n"

    def test_an_empty_header_row_gives_way_to_the_first_row(self):
        assert tables_as_html("|  |  |\n|---|---|\n| A | B |\n| 1 | 2 |") == "<table><tr><th>A</th><th>B</th></tr><tr><td>1</td><td>2</td></tr></table>\n"

    def test_a_line_with_a_bar_and_no_rule_under_it_stays(self):
        assert tables_as_html("a | b\nc | d\n") == "a | b\nc | d\n"


class TestScore:
    REFERENCE = "# Report\n\nFirst paragraph.\n\n## Results\n\n| Name | Value |\n|---|---|\n| alpha | 1 |\n| beta | 2 |\n\nLast paragraph.\n"

    def test_the_same_text_scores_one(self):
        scores = score(self.REFERENCE, self.REFERENCE)
        assert scores.as_dict() == {"overall": 1.0, "nid": 1.0, "nid_s": 1.0, "teds": 1.0, "teds_s": 1.0, "mhs": 1.0, "mhs_s": 1.0, "words": 1.0, "paras": None,
                                    "paras_held": 0, "paras_asked": 0}

    def test_an_html_table_scores_as_the_pipe_table_it_equals(self):
        as_html = self.REFERENCE.replace(
            "| Name | Value |\n|---|---|\n| alpha | 1 |\n| beta | 2 |",
            "<table><tr><th>Name</th><th>Value</th></tr><tr><td>alpha</td><td>1</td></tr><tr><td>beta</td><td>2</td></tr></table>")
        assert score(self.REFERENCE, as_html).teds == 1.0

    def test_headings_written_as_paragraphs_cost_the_heading_score_only(self):
        flat = self.REFERENCE.replace("# Report", "Report").replace("## Results", "Results")
        scores = score(self.REFERENCE, flat)
        assert scores.mhs == 0.0 and scores.teds == 1.0
        assert scores.nid is not None and scores.nid > 0.95

    def test_a_missing_heading_and_an_extra_one_both_cost(self):
        missing = score(self.REFERENCE, self.REFERENCE.replace("## Results", "Results"))
        extra = score(self.REFERENCE, self.REFERENCE.replace("Last paragraph.", "## Last paragraph."))
        assert missing.mhs is not None and extra.mhs is not None
        assert 0 < missing.mhs < 1 and 0 < extra.mhs < 1

    def test_a_table_written_as_lines_scores_no_table(self):
        lines = self.REFERENCE.replace("| Name | Value |\n|---|---|\n| alpha | 1 |\n| beta | 2 |", "Name Value\n\nalpha 1\n\nbeta 2")
        scores = score(self.REFERENCE, lines)
        assert (scores.teds, scores.teds_s) == (0.0, 0.0)

    def test_a_wrong_cell_costs_text_and_not_structure(self):
        scores = score(self.REFERENCE, self.REFERENCE.replace("| beta | 2 |", "| beta | 9 |"))
        assert scores.teds_s == 1.0
        # nine elements under the root that holds the tables: the table, three rows, six cells — one cell wholly wrong
        assert scores.teds == pytest.approx(1 - 1 / 10)

    def test_a_less_than_sign_before_a_table_does_not_take_the_table_along(self):
        """An HTML parser reads 'a<b, then … <table>' as one tag."""
        reference = self.REFERENCE.replace("First paragraph.", "First paragraph, if a<b and so on.")
        scores = score(reference, reference)
        assert (scores.teds, scores.teds_s) == (1.0, 1.0)
        assert score(reference, reference.replace("| beta | 2 |", "| beta | 9 |")).teds == pytest.approx(1 - 1 / 10)

    def test_a_table_that_is_not_closed_is_read_to_the_end(self):
        table = "<table><tr><td>alpha</td><td>1</td></tr></table>"
        assert score(table, "if a<b, then\n\n" + table.removesuffix("</table>")).teds == 1.0

    def test_two_tables_are_compared_together(self):
        second = "\n| X |\n|---|\n| y |\n"
        scores = score(self.REFERENCE + second, self.REFERENCE)
        assert scores.teds is not None and 0.5 < scores.teds < 1.0

    def test_paragraphs_in_another_order_cost_reading_order(self):
        swapped = "# Report\n\nLast paragraph.\n\n## Results\n\n| Name | Value |\n|---|---|\n| alpha | 1 |\n| beta | 2 |\n\nFirst paragraph.\n"
        scores = score(self.REFERENCE, swapped)
        assert scores.nid is not None and scores.nid < 1.0 and scores.teds == 1.0

    def test_what_the_reference_lacks_is_not_measured(self):
        scores = score("Only a paragraph.\n", "# Title\n\nOnly a paragraph.\n")
        assert scores.teds is None and scores.mhs is None
        assert scores.overall == scores.nid
        assert score("", "text").as_dict()["overall"] is None

    def test_the_outline_holds_the_text_under_each_heading_as_one_node(self):
        root = outline("intro\n\n# A\n\none\n\ntwo\n\n### B\n")
        assert [(child.tag, child.text) for child in root.children] == [("content", "intro"), ("heading", "A"), ("heading", "B")]
        assert [(child.tag, child.text) for child in root.children[1].children] == [("content", "one two")]


class TestWords:
    def test_a_word_cut_in_two_costs_words_and_hardly_any_reading_order(self):
        reference = "산림청과 지방정부, 유관기관 등 산지관리 업무 담당자 약 340명이 참석한 가운데"
        scores = score(reference, "산림\n청과 지방정부, 유관기관 등 산지관리 업무 담당자 약 340명이 참석한 가\n운데")
        assert scores.nid > 0.97
        assert scores.words == pytest.approx(2 * 9 / (11 + 13))

    def test_markup_and_order_are_not_words(self):
        assert score("# Title\n\nfirst second\n\n| a | b |\n|---|---|\n| 1 | 2 |", "second first **Title** a b 1 2").words == 1.0

    def test_emphasis_inside_a_word_does_not_cut_it(self):
        """The HWPX of a release marks '장관' bold and the PDF marks nothing: the same words."""
        assert score("**장관**은 `안전`을 ~~최우선~~으로 *강조*했다", "장관은 안전을 최우선으로 강조했다").words == 1.0

    @pytest.mark.parametrize("text", [
        "significant (p<0.05) in one group\n\nand not in the other (q>0.1)", "for m1<m2 the first and for m2>m3 the second",
        "a vertex <i such that the set is complete> 0", "see <https://example.org/report> for more", "write <user name> here", "if a<b and c>d then"])
    def test_a_less_than_sign_in_prose_opens_no_tag(self, text):
        """Whatever stood between a '<' and the next '>' was taken for a tag: a paper lost pages of its words on one side."""
        words = re.findall(r"\w+", text)
        assert score(" ".join(words), text).words == 1.0
        assert score(text, text.replace(words[-2], "")).words < 1.0

    @pytest.mark.parametrize("tag", ["<br>", "<br/>", "<BR />", "</sup>", '<td colspan="2">', "<td rowspan=2 class='a b'>", "<h2>", "<!-- page 2 -->"])
    def test_a_tag_of_html_and_a_comment_are_no_words(self, tag):
        assert score("one two", f"one{tag}two").words == 1.0

    @pytest.mark.parametrize("reference", ["where r1 < \u03b2 holds", r"where r1 < \beta holds"])
    def test_a_formula_is_the_same_words_in_latex_and_in_characters(self, reference):
        assert score(reference, r"where $r_1 < \beta$ holds").words == 1.0
        assert score("where q1 is L2 holds", r"where $\dot{q}_1$ is $\partial_iL_2$ holds").words == pytest.approx(2 * 4 / 10)
        assert score(reference, "it costs $5 and then $10 more").words < 0.2

    def test_a_word_lost_with_a_backslash_is_lost(self):
        assert score("take log x of max y", r"take $\log x$ of $\max y$").words == 1.0
        assert score(r"take $\log x$ now", "take x now").words < 1.0
        assert score(r"open C:\Users\report now", "open C: now").words < 0.8

    def test_a_reference_without_words_is_not_measured(self):
        assert score("---", "text").words is None


class TestParagraphs:
    FIRST = "The first paragraph of the report says what was measured and where."
    SECOND = "The second paragraph says what was found and what it means for the reader."
    ITEM = "an item of a list that is long enough to be asked about on its own"
    REFERENCE = f"# Report\n\n{FIRST}\n\n{SECOND}\n\n- {ITEM}\n- second {ITEM}\n"

    @staticmethod
    def _fates(reference: str, result: str) -> list[str]:
        return [fate for _, fate in paragraph_fates(tables_as_html(reference), tables_as_html(result))]

    def test_the_same_text_scores_one(self):
        assert score(self.REFERENCE, self.REFERENCE).paras == 1.0
        assert self._fates(self.REFERENCE, self.REFERENCE) == ["exact"] * 4

    def test_two_paragraphs_written_as_one_are_both_joined_and_cost_reading_order_nothing(self):
        joined = self.REFERENCE.replace(f"{self.FIRST}\n\n", f"{self.FIRST}\n")
        scores = score(self.REFERENCE, joined)
        assert self._fates(self.REFERENCE, joined) == ["joined", "joined", "exact", "exact"]
        assert scores.paras == 0.5 and scores.nid == 1.0 and scores.words == 1.0 and scores.mhs == 1.0

    def test_a_paragraph_cut_in_two_is_split(self):
        cut = self.REFERENCE.replace("was measured and", "was measured\n\nand")
        assert self._fates(self.REFERENCE, cut) == ["split", "exact", "exact", "exact"]

    def test_a_paragraph_cut_and_run_into_the_next_is_both(self):
        both = self.REFERENCE.replace("was measured and", "was measured\n\nand").replace("where.\n\n", "where.\n")
        assert self._fates(self.REFERENCE, both) == ["split and joined", "joined", "exact", "exact"]

    def test_the_wrapped_lines_of_a_paragraph_are_one_block(self):
        wrapped = self.REFERENCE.replace("was measured and", "was measured\nand").replace("long enough", "long\n  enough")
        assert score(self.REFERENCE, wrapped).paras == 1.0

    def test_list_items_are_blocks_of_their_own_whatever_their_mark(self):
        """A reference written from the tags of a PDF keeps the bullet of the document; a converter writes '-'."""
        bullets = self.REFERENCE.replace("- an item", "\u2022 an item").replace("- second", "\n\u2022 second")
        assert score(bullets, self.REFERENCE).paras == 1.0
        run_on = self.REFERENCE.replace("\n- second", " second")
        assert self._fates(self.REFERENCE, run_on) == ["exact", "exact", "joined", "joined"]

    def test_a_paragraph_written_as_a_heading_or_in_a_table_is_neither_exact_nor_joined(self):
        as_heading = self.REFERENCE.replace(self.FIRST, "## " + self.FIRST)
        in_table = self.REFERENCE.replace(self.SECOND, f"| {self.SECOND} |\n|---|")
        assert self._fates(self.REFERENCE, as_heading)[0] == "heading"
        assert self._fates(self.REFERENCE, in_table)[1] == "table"
        assert score(self.REFERENCE, as_heading).paras == 0.75

    def test_a_heading_or_a_table_ends_the_block_before_it(self):
        reference = f"{self.FIRST}\n\n## Results\n\n{self.SECOND}\n\n| a | b |\n|---|---|\n| 1 | 2 |\n"
        tight = f"{self.FIRST}\n## Results\n{self.SECOND}\n| a | b |\n|---|---|\n| 1 | 2 |\n"
        assert score(reference, tight).paras == 1.0

    def test_a_paragraph_the_result_reads_otherwise_is_left_out_of_the_share(self):
        other = self.REFERENCE.replace("what was found", "what was f0und")
        assert self._fates(self.REFERENCE, other)[1] == "absent"
        assert score(self.REFERENCE, other).paras == 1.0

    def test_a_sentence_the_document_repeats_is_found_where_it_stands(self):
        reference = f"{self.FIRST}\n\n{self.SECOND}\n\n{self.FIRST}\n"
        result = f"{self.FIRST}\n\n{self.SECOND}\n{self.FIRST}\n"
        assert self._fates(reference, result) == ["exact", "joined", "joined"]

    def test_emphasis_links_pictures_and_comments_are_no_text(self):
        marked = self.REFERENCE.replace("first paragraph", "**first** [paragraph](https://example.org)").replace(
            f"{self.SECOND}", f"<!-- page 2 -->\n![chart](chart.png)\n{self.SECOND}")
        assert score(self.REFERENCE, marked).paras == 1.0

    def test_the_links_text_is_text_and_a_comment_or_a_picture_on_a_line_of_its_own_is_no_blank_line(self):
        linked = self.REFERENCE.replace("first paragraph", "[first paragraph](https://example.org)")
        assert self._fates(self.REFERENCE, linked) == ["exact"] * 4
        for mark in ("<!-- page 2 -->", "![chart](chart.png)"):
            run_on = self.REFERENCE.replace(f"{self.FIRST}\n\n", f"{self.FIRST}\n{mark}\n")
            assert self._fates(self.REFERENCE, run_on)[:2] == ["joined", "joined"], mark

    def test_a_result_in_another_order_is_found(self):
        swapped = f"{self.SECOND}\n\n{self.FIRST}\n"
        assert self._fates(f"{self.FIRST}\n\n{self.SECOND}\n", swapped) == ["exact", "exact"]

    def test_a_title_that_is_also_the_sentence_under_it_is_found_as_the_sentence(self):
        doubled = f"# {self.FIRST}\n\n{self.FIRST}\n\n{self.SECOND}\n"
        assert self._fates(doubled, doubled) == ["exact", "exact"]
        in_a_cell = f"| {self.FIRST} |\n|---|\n\n{self.FIRST}\n"
        assert self._fates(in_a_cell, in_a_cell) == ["exact"]

    def test_the_mark_of_an_item_is_no_part_of_it(self):
        dashes = f"- {self.ITEM}\n- second {self.ITEM}\n"
        numbers = f"1. {self.ITEM}\n2) second {self.ITEM}\n"
        indented = f"  \u25a1 {self.ITEM}\n  \u27a2 second {self.ITEM}\n"
        for result in (numbers, indented):
            assert self._fates(dashes, result) == ["exact", "exact"] and self._fates(result, dashes) == ["exact", "exact"]

    @pytest.mark.parametrize("start", ["\u2192 the budget", "$ 5 million", "\u2026 and the rest", "\u201c the quoted", "& Sons", "\u00a7 4 of"])
    def test_a_wrapped_line_that_begins_with_a_sign_or_a_mark_of_a_sentence_opens_no_item(self, start):
        one_line = f"{self.FIRST} {start} of the year after was agreed."
        wrapped = f"{self.FIRST}\n{start} of the year after was agreed."
        assert self._fates(one_line, wrapped) == ["exact"] and self._fates(wrapped, one_line) == ["exact"]

    def test_letters_are_compared_in_one_form_and_digits_are_letters(self):
        assert self._fates("The \ufb01rst PARAGRAPH of 2026 says what was measured and where.",
                           "the first paragraph of 2026 says what was measured and where.") == ["exact"]
        assert self._fates(self.FIRST + " 2026", self.FIRST + " 2027") == ["absent"]

    def test_a_paragraph_of_forty_letters_is_asked_about_and_one_of_thirty_nine_is_not(self):
        assert len(self._fates("a" * 40, "a" * 40)) == 1 and not self._fates("a" * 39, "a" * 39)

    def test_any_line_of_white_space_and_a_rule_end_a_block(self):
        for between in ("  \t ", "\u00a0", "\u3000", "***", "- - -"):
            assert self._fates(self.REFERENCE, self.REFERENCE.replace(f"{self.FIRST}\n\n", f"{self.FIRST}\n{between}\n"))[:2] == ["exact", "exact"], between

    def test_tags_and_character_references_are_read_as_the_words_metric_reads_them(self):
        marked = self.REFERENCE.replace("first paragraph", "first<br>paragraph").replace("measured and", "measured &amp; and")
        plain = self.REFERENCE.replace("measured and", "measured & and")
        assert self._fates(plain, marked) == ["exact"] * 4
        assert self._fates("a < b in the first paragraph of the report and c > d in the second one",
                           "a < b in the first paragraph of the report\nand c > d in the second one") == ["exact"]

    def test_a_table_inside_a_cell_is_part_of_the_table_around_it(self):
        nested = f"<table><tr><td>outer<table><tr><td>inner</td></tr></table></td><td>{self.FIRST}</td></tr></table>\n\n{self.SECOND}\n"
        assert self._fates(f"{self.FIRST}\n\n{self.SECOND}\n", nested) == ["table", "exact"]

    def test_the_share_comes_with_how_many_paragraphs_the_result_holds(self):
        other = self.REFERENCE.replace("what was found", "what was f0und")
        scores = score(self.REFERENCE, other)
        assert (scores.paras, scores.paras_held, scores.paras_asked) == (1.0, 3, 4)

    def test_twenty_thousand_paragraphs_are_scored_in_seconds(self):
        """Each paragraph was once looked for among all the boundaries of the result: 26 seconds for this text."""
        text = "\n\n".join(f"Paragraph number {number} of a long report says what was measured and where it was." for number in range(20000))
        assert score(text, text).paras == 1.0

    def test_short_paragraphs_are_not_asked_about_and_none_leaves_the_measure_out(self):
        assert self._fates("Title\n\n2026-12-09\n\n" + self.FIRST, "Title 2026-12-09\n" + self.FIRST) == ["joined"]
        assert score("Title\n\nA date\n", "Title A date").paras is None
        assert score(self.REFERENCE, "").paras is None


class TestLimitsOfTheMeasure:
    def test_tables_too_large_to_compare_are_not_measured(self, monkeypatch):
        """The tree edit distance compares every pair of elements: past the bound the table score is left out, the rest stays."""
        from evals import metrics

        table = "| a | b |\n|---|---|\n" + "| 1 | 2 |\n" * 6
        assert score(table, table).teds == 1.0
        monkeypatch.setattr(metrics, "MAX_TABLE_ELEMENTS", 10)
        scores = score(table, table)
        assert scores.teds is None and scores.teds_s is None and scores.nid == 1.0


class TestCompare:
    @staticmethod
    def _card(mhs: float, document: float) -> dict:
        means = {metric: {"mean": 0.9, "documents": 2} for metric in ("overall", "nid", "nid_s", "teds", "teds_s", "mhs_s", "words", "paras")}
        means["mhs"] = {"mean": mhs, "documents": 2}
        scores = {"overall": 0.9, "nid": 0.9, "nid_s": 0.9, "teds": None, "teds_s": None, "mhs": document, "mhs_s": 0.9, "words": 0.9, "paras": 0.9}
        return {"means": means, "documents": {"a": scores, "b": dict(scores, mhs=0.5)}}

    def test_a_mean_that_fell_fails_and_names_the_document(self):
        lines, fell = compare(self._card(0.6, 0.7), self._card(0.7, 0.9), tolerance=0.002)
        assert fell
        assert any("FELL" in line and line.startswith("mhs ") for line in lines)
        assert any(line.strip().startswith("a ") and "mhs -0.200" in line for line in lines)

    def test_a_metric_left_out_of_the_gate_is_reported_and_does_not_fail(self):
        lines, fell = compare(self._card(0.6, 0.7), self._card(0.7, 0.9), tolerance=0.002, gate=("nid", "teds"))
        assert not fell and any("fell (not gated)" in line for line in lines)

    def test_a_mean_within_the_tolerance_or_higher_passes(self):
        assert not compare(self._card(0.699, 0.9), self._card(0.7, 0.9), tolerance=0.002)[1]
        lines, fell = compare(self._card(0.8, 0.95), self._card(0.7, 0.9), tolerance=0.002)
        assert not fell and any("mhs +0.050" in line for line in lines)


    def test_the_mean_of_paragraphs_is_over_the_paragraphs_and_a_document_that_holds_others_is_named(self):
        from evals.run import _means

        def card(held: int, share: float | None) -> dict:
            documents = {"a": dict.fromkeys(("overall", "nid", "nid_s", "teds", "teds_s", "mhs", "mhs_s", "words"), 0.9)
                         | {"paras": share, "paras_held": held, "paras_asked": 9},
                         "b": dict.fromkeys(("overall", "nid", "nid_s", "teds", "teds_s", "mhs", "mhs_s", "words"), 0.9)
                         | {"paras": 0.5, "paras_held": 9, "paras_asked": 9}}
            return {"means": _means(documents), "documents": documents}

        assert card(1, 1.0)["means"]["paras"] == {"mean": 0.55, "documents": 2}
        lines, fell = compare(card(0, None), card(1, 1.0), tolerance=0.002)
        assert fell and any("hold more or fewer" in line and "a 1 to 0" in line for line in lines)

    def test_a_baseline_written_before_a_metric_was_added_is_compared_by_the_others(self):
        old = self._card(0.7, 0.9)
        del old["means"]["words"]
        for scores in old["documents"].values():
            del scores["words"]
        lines, fell = compare(self._card(0.7, 0.9), old, tolerance=0.002)
        assert not fell and not any(line.startswith("words") for line in lines)


    def test_a_text_that_changed_without_a_score_moving_is_named(self):
        old, new = self._card(0.7, 0.9), self._card(0.7, 0.9)
        old["texts"], new["texts"] = {"a": "1" * 12, "b": "2" * 12}, {"a": "1" * 12, "b": "3" * 12}

        lines, fell = compare(new, old, tolerance=0.002)

        assert not fell
        assert "documents whose text changed: 1 of 2 (1 without a score that moved)" in lines and "  b" in lines
        # a baseline written before the texts were kept says nothing of them
        del old["texts"]
        assert not any("text changed" in line for line in compare(new, old, tolerance=0.002)[0])

    @staticmethod
    def _scored(**documents: float) -> dict:
        """A scorecard whose means are those of its documents, each scored the same on every metric."""
        from evals.run import METRICS, _means

        scored = {name: dict.fromkeys(METRICS, value) for name, value in documents.items()}
        return {"means": _means(scored), "documents": scored}

    def test_a_document_of_the_baseline_not_in_the_run_is_left_out_of_both_means(self):
        """korea.kr stopped serving two releases of the Korean pairs: fetched again, the corpus had 58 of 60, and the mean
        of the 58 rose against that of the 60 with the reader unchanged. A fall of the same size would have been hidden."""
        kept = {f"d{index}": 0.8 for index in range(10)}
        old = self._scored(**kept, gone=0.2)
        lines, fell = compare(self._scored(**kept), old, tolerance=0.002)
        assert not fell
        assert "documents of the baseline not in this run: 1 (gone)" in lines
        assert "the means below are those of the 10 documents in both" in lines
        assert any(line.startswith("nid ") and line.endswith("+0.0000") for line in lines)

        # the documents that are left fell, and the one that is gone would have hidden it
        lines, fell = compare(self._scored(**dict(kept, d0=0.75)), old, tolerance=0.002)
        assert fell and any(line.startswith("nid ") and "FELL" in line for line in lines)

    def test_a_document_of_the_run_not_in_the_baseline_is_left_out_of_both_means(self):
        lines, fell = compare(self._scored(a=0.9, b=0.8, new=0.1), self._scored(a=0.9, b=0.8), tolerance=0.002)
        assert not fell
        assert "documents of this run not in the baseline: 1 (new)" in lines
        assert any(line.startswith("nid ") and line.endswith("+0.0000") for line in lines)

    def test_a_run_that_lacks_much_of_the_baseline_fails(self):
        """Compared on what is left, a run of other documents, or of a fetch that broke, would pass."""
        old = self._scored(**{f"d{index}": 0.9 for index in range(20)})
        assert not compare(self._scored(**{f"d{index}": 0.9 for index in range(18)}), old, tolerance=0.002)[1]  # 2 of 20

        for card in (self._scored(**{f"d{index}": 0.9 for index in range(17)}), self._scored(x=0.9, y=0.9)):
            lines, fell = compare(card, old, tolerance=0.002)
            assert fell and any(line.startswith("too few documents of the baseline in this run") for line in lines)

    def test_a_baseline_written_again_names_the_documents_it_drops(self, tmp_path, capsys):
        from evals.run import main

        gold, documents = tmp_path / "gold", tmp_path / "documents"
        gold.mkdir(), documents.mkdir()
        for name in ("a", "b"):
            (gold / f"{name}.md").write_text("# Title\n\nSome text.\n", encoding="utf-8")
            (documents / f"{name}.md").write_text("# Title\n\nSome text.\n", encoding="utf-8")
        baseline = tmp_path / "baseline.json"
        assert main(["--gold", str(gold), "--predictions", str(documents), "--baseline", str(baseline), "--update-baseline"]) == 0
        assert "not in the new one" not in capsys.readouterr().out
        (documents / "b.md").unlink()
        (gold / "b.md").unlink()

        assert main(["--gold", str(gold), "--predictions", str(documents), "--baseline", str(baseline), "--update-baseline"]) == 0
        assert "documents of the old baseline not in the new one: 1 (b)" in capsys.readouterr().out

        baseline.write_text("not a scorecard", encoding="utf-8")  # one that is no baseline is written anew
        assert main(["--gold", str(gold), "--predictions", str(documents), "--baseline", str(baseline), "--update-baseline"]) == 0
        assert json.loads(baseline.read_text(encoding="utf-8"))["documents"].keys() == {"a"}

    def test_the_same_documents_are_compared_by_the_means_written(self):
        """With the same documents on both sides the baseline's means are the ones compared, as they were written."""
        old = self._scored(a=0.9, b=0.8)
        old["means"]["nid"]["mean"] = 0.95
        lines, fell = compare(self._scored(a=0.9, b=0.8), old, tolerance=0.002)
        assert fell and not any("not in" in line for line in lines)


class TestRun:
    def test_documents_are_scored_against_markdown_and_against_documents(self, tmp_path):
        from evals.run import run

        documents, gold, twins = tmp_path / "documents", tmp_path / "gold", tmp_path / "twins"
        for folder in (documents, gold, twins):
            folder.mkdir()
        (documents / "a.md").write_text("# Title\n\nBody text of the document.\n", encoding="utf-8")
        (documents / "a.txt").write_text("Title\n\nBody text of the document.\n", encoding="utf-8")
        (gold / "a.md").write_text("# Title\n\nBody text of the document.\n", encoding="utf-8")
        (twins / "a.html").write_text("<h1>Title</h1><p>Body text of the document.</p>", encoding="utf-8")

        card = run(gold, documents, None, None)
        against_markdown = card["documents"]["a"]
        assert len(card["texts"]["a"]) == 12 and card["texts"] == run(gold, documents, None, None)["texts"]
        against_a_document = run(twins, documents, None, tmp_path / "out")["documents"]["a"]

        # the .txt is the document converted; the .md beside it is never taken for one
        assert against_markdown["mhs"] == 0.0 and against_markdown["nid"] > 0.9
        assert against_a_document == against_markdown
        assert (tmp_path / "out" / "a.md").read_text(encoding="utf-8").startswith("Title")

    def test_one_half_of_the_documents_is_scored_by_a_list_of_names(self, tmp_path):
        """A benchmark in two halves: the documents rules may be written on, and the holdout."""
        from evals.run import main, named, run

        documents, gold = tmp_path / "documents", tmp_path / "gold"
        documents.mkdir()
        gold.mkdir()
        for name in ("a", "b", "c"):
            (documents / f"{name}.txt").write_text("Body text of the document.\n", encoding="utf-8")
            (gold / f"{name}.md").write_text("Body text of the document.\n", encoding="utf-8")
        listing = tmp_path / "holdout.txt"
        listing.write_text("# the holdout\n\nb\n c \n", encoding="utf-8")

        assert named(listing) == {"b", "c"}
        assert sorted(run(gold, documents, None, None, only=named(listing))["documents"]) == ["b", "c"]
        assert sorted(run(gold, documents, None, None, without=named(listing))["documents"]) == ["a"]
        assert sorted(run(gold, documents, None, None)["documents"]) == ["a", "b", "c"]
        assert main(["--documents", str(documents), "--gold", str(gold), "--only", str(listing), "--out", str(tmp_path / "out")]) == 0
        assert sorted(path.name for path in (tmp_path / "out").iterdir()) == ["b.md", "c.md", "scores.json"]

    def test_the_holdout_of_the_pdf_benchmark_is_the_half_a_hash_of_the_names_picks(self):
        """Nobody chose the documents: of the 200 names, the hundred whose SHA-256 sorts first."""
        import hashlib
        from pathlib import Path

        from evals.run import named

        names = [f"01030000000{number:03d}" for number in range(1, 201)]
        first = sorted(names, key=lambda name: hashlib.sha256(name.encode()).hexdigest())[:100]

        assert named(Path(__file__).parent.parent / "evals" / "pdf_benchmark_holdout.txt") == set(first)

    def test_the_holdout_of_the_fresh_round_is_the_half_a_hash_of_the_names_picks(self):
        """Of the 321 documents of the round, less the two that had been read, the 160 whose SHA-256 sorts first."""
        import hashlib
        from pathlib import Path

        from evals.run import named

        root = Path(__file__).parent.parent
        round_one = json.loads((root / "benchmarks" / "results" / "fresh-round.json").read_text(encoding="utf-8"))
        names = {Path(document["file"]).stem for document in round_one["structure"]["documents"]} - {"5622025", "0010026"}
        first = sorted(names, key=lambda name: hashlib.sha256(name.encode()).hexdigest())[:160]

        assert named(root / "evals" / "fresh_round_1_holdout.txt") == set(first)

    def test_plain_converts_without_emphasis_and_links(self, tmp_path):
        """For a reference written without them (`make_twins.py`)."""
        from evals.run import run

        documents, gold = tmp_path / "documents", tmp_path / "gold"
        documents.mkdir()
        gold.mkdir()
        (documents / "a.html").write_text('<p>Read <b>this</b> at <a href="https://example.com/x">the site</a>.</p>', encoding="utf-8")
        (gold / "a.md").write_text("Read this at the site.\n", encoding="utf-8")

        assert run(gold, documents, None, None, plain=True)["documents"]["a"]["nid"] == 1.0
        assert run(gold, documents, None, None)["documents"]["a"]["nid"] < 1.0
