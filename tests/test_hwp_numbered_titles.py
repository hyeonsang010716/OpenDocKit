"""The numbered title of a section of a Korean report or notice at the size of its text: '1. 사업개요', '2) 신청 방법',
'2.1 실험 방법' (`_hangul.numbered_title`, `numbers_in_order`, `SizeHeadings._numbered`).

Such a title is typed in the body style at the body size, so neither a style nor a size said what the line was, as HWP,
as HWPX and as PDF. On the Korean documents whose headings were judged twice from their pages, the half the rule was
found on rose and no document fell (`docs/decisions/hwp.md`).
"""

import pytest

from opendockit import convert
from opendockit.extractors._hangul import follow_each_other, numbered_title, numbered_title_level, numbers_in_order, titles_among, typed_number
from tests.test_hwp_section_marks import _ITEM, _both
from tests.test_hwp_size_headings import _BODY, _hwpx, _hwpx_box, _hwpx_paragraph


def _headings(text: str) -> list[str]:
    return [line for line in text.splitlines() if line.startswith("#")]


class TestNumberedTitles:
    @pytest.mark.parametrize(("text", "number"), [
        ("1. 사업개요", (".", (1,))), ("2) 신청 방법", (")", (2,))), ("2.1 실험 방법", ("decimal", (2, 1))),
        ("2.1.2 족저압 실시간 모니터링 어플리케이션", ("decimal", (2, 1, 2))), ("1.  개 요", (".", (1,))),
        ("3. 주공종(면허별) 입찰예정 현황", (".", (3,))), ("20. 그 밖의 사항", (".", (20,))),
    ])
    def test_a_number_and_a_short_korean_title_is_a_numbered_title(self, text, number):
        assert numbered_title(text) == number

    @pytest.mark.parametrize("text", [
        "1. 운영기간 : 2021.03.15.(월)~ 2022.01.21.(금)",       # an item with its value
        "1. 귀 기관의 무궁한 발전을 기원합니다.", "2. 외교부는 과정을 운영하고 있음",   # a sentence
        "2. 한랭질환 예방 사전점검표 1부", "3. 참석 인원 240명", "4. 통계표 48",        # a count at the end
        "27. 기초연구 생태계 조성", "1. Introduction", "1. ’26년 추진 계획",            # a large number, no Korean word first
        "3. 11. 30.(월) 개최", "1. 문의 02-123-4567", "2. 기타 (        )",           # a day, a contact, a blank
        "1.사업개요", "사업개요", "1. 일시\t11. 30.", "1. 사업\n개요",                  # no space, no number, a tab, two lines
        "1. 이 사업은 관계 부처가 함께 추진하는 것으로서 올해 처음으로 시행하는 사업",  # long
        "2. 이번 인사는", "1. □ 추진 배경", "1. 다음 중 옳은 것은?",
        "1. 회의 11. 30.(월) 개최 안내", "1. 회의 3월 5일 개최 안내", "1. 문의처 www.example.org 안내", "1. 홍길동 (서명)",
        "1. 행정안전부장관 귀하", "1. 일시 : 추후 안내", "1. 신청 □ 변경", "1. 추진 배경,", "1. 추진 배경;", "1. 추진 배경은",
    ])
    def test_other_numbered_lines_are_none(self, text):
        assert numbered_title(text) is None

    def test_the_level_is_told_by_the_kind_of_number(self):
        assert [numbered_title_level(numbered_title(text)) for text in ("1. 개요", "1) 대상", "2.1 방법", "2.1.1 절차")] == [2, 3, 3, 4]


class TestNumbersInOrder:
    def test_numbers_that_count_up_from_one_are_in_order(self):
        found = [(".", (1,)), None, (".", (2,)), (".", (3,)), None]

        assert set(numbers_in_order(found)) == {0, 2, 3}

    def test_a_number_without_the_one_before_it_is_not(self):
        # the second attachment of a release ('붙임 1. …' is no numbered title), a list that begins at 3, a number met twice
        assert set(numbers_in_order([(".", (2,))])) == set()
        assert set(numbers_in_order([(".", (3,)), (".", (4,))])) == set()
        assert set(numbers_in_order([(".", (1,)), (".", (2,)), (".", (2,)), (".", (4,))])) == {0, 1}

    def test_a_number_ahead_of_its_turn_is_passed_over_and_one_that_goes_back_ends_the_count(self):
        # '5.' of the column beside is read between '3.' and '4.'; after a second '1.' with no '2.' nothing goes on
        assert set(numbers_in_order([(".", (1,)), (".", (2,)), (".", (3,)), (".", (5,)), (".", (4,))])) == {0, 1, 2, 4}
        assert set(numbers_in_order([(".", (1,)), (".", (2,)), (".", (3,)), (".", (1,)), (".", (4,))])) == {0, 1, 2}

    def test_a_one_alone_is_not(self):
        assert set(numbers_in_order([(".", (1,)), None])) == set()
        assert set(numbers_in_order([(".", (1,)), (")", (2,))])) == set()

    def test_each_kind_counts_for_itself_and_the_brackets_start_again_under_a_section(self):
        found = [(".", (1,)), (")", (1,)), (")", (2,)), (".", (2,)), (")", (1,)), (")", (2,))]

        assert set(numbers_in_order(found)) == {0, 1, 2, 3, 4, 5}
        assert set(numbers_in_order([(".", (1,)), (")", (1,)), (")", (2,)), (".", (2,)), (")", (3,))])) == {0, 1, 2, 3}

    def test_a_decimal_number_counts_among_those_of_its_section(self):
        found = [(".", (1,)), (".", (2,)), ("decimal", (2, 1)), ("decimal", (2, 2)), ("decimal", (3, 2)), ("decimal", (2, 2, 1))]

        assert set(numbers_in_order(found)) == {0, 1, 2, 3}

    def test_a_date_or_a_figure_written_like_a_decimal_number_is_not_in_order(self):
        # '5.18 민주화운동 기념식' under '5. 주요 행사', and twice in one document
        assert set(numbers_in_order([(".", (1,)), (".", (2,)), ("decimal", (2, 18))])) == {0, 1}
        assert set(numbers_in_order([("decimal", (5, 18)), ("decimal", (5, 18))])) == set()

    def test_each_count_has_a_number_of_its_own(self):
        counts = numbers_in_order([(".", (1,)), (")", (1,)), (")", (2,)), (".", (2,)), (".", (1,)), (".", (2,))])

        assert counts[0] == counts[3] and counts[1] == counts[2] and counts[4] == counts[5]
        assert len({counts[0], counts[1], counts[4]}) == 3

    def test_a_number_met_twice_in_a_count_is_passed_over(self):
        assert set(numbers_in_order([(".", (1,)), (".", (2,)), (".", (3,)), (".", (3,)), (".", (4,))])) == {0, 1, 2, 4}

    def test_decimal_numbers_of_two_sections_count_apart(self):
        found = [("decimal", (1, 1)), ("decimal", (2, 1)), ("decimal", (1, 2)), ("decimal", (2, 2))]

        assert numbers_in_order(found)[0] == numbers_in_order(found)[2] != numbers_in_order(found)[1]


def _titles(*texts: str, joined: list[bool] | None = None) -> list[str]:
    """The numbered titles among the paragraphs of a document, each a title if it reads as one."""
    found = titles_among([numbered_title(text) for text in texts], [typed_number(text) for text in texts], texts, joined)
    return [texts[place] for place in found]


class TestTitlesAmong:
    def test_the_numbers_in_order_are_titles(self):
        assert _titles("1. 개요", "본문", "1) 대상", "본문", "2) 방법", "본문", "2. 계획", "본문", "3. 효과") == [
            "1. 개요", "1) 대상", "2) 방법", "2. 계획", "3. 효과"]

    def test_the_items_of_a_list_are_taken_out_whatever_they_say(self):
        assert _titles("1. 신청서", "2. 통장 사본", "3. 신분증 사본") == []
        assert _titles("1. 개요", "본문", "2. 서류", "1. 사업자등록증 사본 1부", "2. 통장 사본", "3. 신분증", "본문", "3. 절차", "본문", "4. 문의") == [
            "1. 개요", "2. 서류", "3. 절차", "4. 문의"]
        assert _titles("1. 서류", "1. 사업자등록증 사본 1부", "2. 통장 사본", "본문", "2. 절차", "본문", "3. 문의") == [
            "1. 서류", "2. 절차", "3. 문의"]

    def test_only_paragraphs_joined_to_each_other_are_a_list(self):
        texts = ("1. 개요", "2. 계획", "3. 효과")

        assert _titles(*texts, joined=[False, False, False]) == list(texts)
        assert _titles(*texts, joined=[False, True, False]) == []
        assert _titles("1. 개요", "2. 계획", "3. 효과", "4. 일정", "5. 문의", joined=[False, False, False, True, False]) == ["1. 개요", "2. 계획"]

    def test_the_number_that_goes_on_from_a_list_is_an_item_of_it(self):
        assert _titles("1. 신청서", "2. 통장 사본", "※ 본인 명의에 한함", "3. 신분증 사본", "본문") == []
        assert _titles("1. 개요", "본문", "2. 서류", "1. 신청서", "2. 통장 사본", "※ 본인 명의", "3. 신분증 사본", "본문", "3. 절차", "본문",
                       "4. 문의") == ["1. 개요", "2. 서류", "3. 절차", "4. 문의"]
        # the section after a list of two is taken for its third item: nothing after it is counted
        assert _titles("1. 개요", "본문", "2. 서류", "1. 신청서", "2. 통장 사본", "본문", "3. 절차", "본문", "4. 문의") == ["1. 개요", "2. 서류"]

    def test_a_title_met_twice_is_none(self):
        # the running header of a chapter on each of its pages
        assert _titles("1. 개요", "본문", "2. 계획", "본문", "2. 계획", "본문", "3. 효과") == []
        assert _titles("1. 개요", "본문", "2. 계획", "본문", "2. 추진", "본문", "3. 효과") == ["1. 개요", "2. 계획", "3. 효과"]
        # an entry of a contents list is an item of a list, so the title is met once
        assert _titles("1. 개요", "2. 계획", "본문", "1. 개요", "본문", "2. 계획", "본문") == ["1. 개요", "2. 계획"]

    def test_a_one_whose_two_stands_under_the_next_section_is_alone(self):
        assert _titles("1. 개요", "1) 목적", "본문", "2. 안내", "본문", "2) 방법", "본문", "3. 문의") == [
            "1. 개요", "2. 안내", "3. 문의"]


class TestFollowEachOther:
    def test_two_numbers_follow_each_other_as_the_items_of_a_list(self):
        assert follow_each_other((".", (1,)), (".", (2,))) and follow_each_other(("decimal", (2, 1)), ("decimal", (2, 2)))
        assert not follow_each_other((".", (1,)), (".", (3,))) and not follow_each_other((".", (1,)), (")", (2,)))
        assert not follow_each_other(None, (".", (2,))) and not follow_each_other(("decimal", (2, 1)), ("decimal", (2, 1, 1)))
        assert not follow_each_other(("decimal", (2, 1)), ("decimal", (3, 2)))

    def test_the_number_a_paragraph_begins_with(self):
        assert typed_number("3. 신분증 사본 1부") == (".", (3,)) and typed_number("**2) 신청 방법**") == (")", (2,))
        assert typed_number("2.1 실험 방법") == ("decimal", (2, 1)) and typed_number("2.1. 실험") == ("decimal", (2, 1))
        assert typed_number("본문 1. 개요") is None and typed_number("2026. 12. 1.") is None and typed_number("1.개요") is None


class TestNumberedTitlesInTheBody:
    def test_the_numbered_titles_of_sections_are_headings(self):
        for text in _both(_BODY, "1. 사업개요", _BODY, "2. 공급개요", _ITEM, _ITEM, "3. 신청자격", _BODY):
            assert _headings(text) == ["## 1. 사업개요", "## 2. 공급개요", "## 3. 신청자격"]

    def test_brackets_are_a_level_under_and_decimals_by_their_depth(self):
        for text in _both("1. 사업개요", _BODY, "1) 신청 대상", _BODY, "2) 신청 방법", _BODY, "2. 실험 방법", _BODY, "2.1 실험 절차",
                          _BODY, "2.2 자료 처리", _BODY):
            assert _headings(text) == ["## 1. 사업개요", "### 1) 신청 대상", "### 2) 신청 방법", "## 2. 실험 방법", "### 2.1 실험 절차",
                                       "### 2.2 자료 처리"]

    def test_a_numbered_title_stands_over_the_heads_by_their_mark(self):
        for text in _both(_BODY, "1. 개 요", "□ 추진 배경", _ITEM, "2. 지정절차 및 특례", "□ 세부 일정", _ITEM, _BODY):
            assert _headings(text) == ["## 1. 개 요", "### □ 추진 배경", "## 2. 지정절차 및 특례", "### □ 세부 일정"]

    def test_the_items_of_a_numbered_list_are_text(self):
        for text in _both(_BODY, "1. 신청서", "2. 통장 사본", "3. 신분증 사본", _BODY):
            assert "#" not in text
        for text in _both(_BODY, "1. 신청서", "2. 통장 사본", _BODY):
            assert "#" not in text

    def test_a_list_inside_a_section_leaves_the_numbers_of_the_sections(self):
        for text in _both(_BODY, "1. 사업 개요", _BODY, "2. 제출 서류", "1. 사업자등록증 사본 1부", "2. 통장 사본", "3. 신분증 사본", _BODY,
                          "3. 심사 절차", _BODY, "4. 문의처", _BODY):
            assert _headings(text) == ["## 1. 사업 개요", "## 2. 제출 서류", "## 3. 심사 절차", "## 4. 문의처"]
        for text in _both("1. 제출 서류", "1. 사업자등록증 사본 1부", "2. 통장 사본", _BODY, "2. 심사 절차", _BODY, "3. 문의처", _BODY):
            assert _headings(text) == ["## 1. 제출 서류", "## 2. 심사 절차", "## 3. 문의처"]

    def test_two_titles_with_nothing_between_them_are_text_and_the_others_stay(self):
        for text in _both("1. 사업 개요", _BODY, "2. 추진 체계", _BODY, "3. 기타 사항", "4. 문의처", _BODY):
            assert _headings(text) == ["## 1. 사업 개요", "## 2. 추진 체계"]

    def test_a_list_of_another_kind_leaves_the_titles(self):
        for text in _both(_BODY, "1. 사업 개요", _BODY, "2. 제출 서류", "1) 사업자등록증 사본 1부", "2) 통장 사본", _BODY, "3. 심사 절차", _BODY):
            assert _headings(text) == ["## 1. 사업 개요", "## 2. 제출 서류", "## 3. 심사 절차"]

    def test_a_one_whose_two_stands_under_the_next_section_is_text(self):
        for text in _both("1. 사업 개요", "1) 사업 목적", _BODY, "2. 신청 안내", "1) 신청 기간 : 12. 1. ~ 12. 31.", "2) 신청 방법", _BODY,
                          "3. 문의처", _BODY):
            assert _headings(text) == ["## 1. 사업 개요", "## 2. 신청 안내", "## 3. 문의처"]

    def test_a_title_met_twice_is_text(self):
        for text in _both("1. 사업개요", _BODY, "1. 사업개요", _BODY, "2. 공급개요", _BODY, "3. 신청자격", _BODY):
            assert _headings(text) == ["## 2. 공급개요", "## 3. 신청자격"] or "#" not in text

    def test_a_numbered_paragraph_in_a_cell_of_a_table_is_text(self):
        table = ('<hp:p paraPrIDRef="0" styleIDRef="0"><hp:run charPrIDRef="0"><hp:tbl rowCnt="2" colCnt="2">'
                 + "".join(f'<hp:tr><hp:tc><hp:subList>{_hwpx_paragraph(left)}</hp:subList><hp:cellAddr colAddr="0" rowAddr="{row}"/></hp:tc>'
                           f'<hp:tc><hp:subList>{_hwpx_paragraph("내용")}</hp:subList><hp:cellAddr colAddr="1" rowAddr="{row}"/></hp:tc></hp:tr>'
                           for row, left in enumerate(("1. 사업개요", "2. 공급개요"))) + "</hp:tbl></hp:run></hp:p>")

        assert "#" not in convert(_hwpx(_hwpx_paragraph(_BODY), table, _hwpx_paragraph(_BODY)), "a.hwpx").text

    def test_the_item_after_a_note_in_a_list_is_text(self):
        for text in _both(_BODY, "1. 신청서", "2. 통장 사본", "※ 본인 명의에 한함", "3. 신분증 사본", _BODY):
            assert "#" not in text
        for text in _both("회의 안건", "1. 개회", "2. 국민의례", "3. 안건 심의", "가. 제1호 안건", "4. 폐회", _BODY):
            assert "#" not in text

    def test_a_date_written_like_a_decimal_number_is_text(self):
        for text in _both(_BODY, "5.18 민주화운동 기념식", _BODY, "5.18 민주화운동 유공자 예우", _BODY):
            assert "#" not in text

    def test_a_paragraph_with_a_head_of_its_own_is_not_asked(self):
        head = ('<hh:numberings itemCnt="1"><hh:numbering id="1" start="1">'
                '<hh:paraHead start="1" level="1" numFormat="HANGUL_SYLLABLE">^1.</hh:paraHead></hh:numbering></hh:numberings>'
                '<hh:paraProperties itemCnt="2"><hh:paraPr id="0"/><hh:paraPr id="1">'
                '<hh:heading type="NUMBER" idRef="1" level="0"/></hh:paraPr></hh:paraProperties>')
        item = '<hp:p paraPrIDRef="1" styleIDRef="0"><hp:run charPrIDRef="0"><hp:t>{}</hp:t></hp:run></hp:p>'
        text = convert(_hwpx(_hwpx_paragraph(_BODY), item.format("1. 신청서 제출"), _hwpx_paragraph(_BODY), item.format("2. 서류 심사"),
                             _hwpx_paragraph(_BODY), head=head), "a.hwpx").text

        assert "1. 신청서 제출" in text and "#" not in text

    def test_the_second_attachment_of_a_release_is_text(self):
        for text in _both(_BODY, "붙임 1. 사업 추진 계획", "2. 우수사례", _BODY, _BODY):
            assert "#" not in text

    def test_a_one_without_a_two_is_text(self):
        for text in _both(_BODY, "1. 사업개요", _BODY, _BODY):
            assert "#" not in text

    def test_the_last_paragraph_of_a_document_heads_nothing(self):
        for text in _both(_BODY, "1. 사업개요", _BODY, "2. 공급개요"):
            assert _headings(text) == ["## 1. 사업개요"]

    def test_sentences_numbered_as_a_letter_numbers_them_are_text(self):
        for text in _both("1. 귀 기관의 무궁한 발전을 기원합니다.", "2. 관련 규정에 따라 다음과 같이 알려 드립니다.", _BODY):
            assert "#" not in text

    def test_a_numbered_title_in_small_print_is_text(self):
        body = _hwpx_paragraph(_BODY, (3, _BODY))
        small = convert(_hwpx(body, *[_hwpx_paragraph(text, (4, text)) for text in ("1. 사업개요", "설명입니다", "2. 공급개요", "설명입니다")],
                              body), "a.hwpx").text
        a_little_smaller = convert(_hwpx(body, _hwpx_paragraph("1. 사업개요"), body, _hwpx_paragraph("2. 공급개요"), body), "a.hwpx").text

        assert "#" not in small and _headings(a_little_smaller) == ["## 1. 사업개요", "## 2. 공급개요"]


class TestNumberedTitlesInBoxes:
    def test_the_numbered_titles_in_a_layout_box_are_headings(self):
        box = _hwpx_box([("1. 사업개요", 0), (_ITEM, 0), ("2. 공급개요", 0), (_ITEM, 0)])
        text = convert(_hwpx(_hwpx_paragraph(_BODY), box, _hwpx_paragraph(_BODY)), "a.hwpx").text

        assert _headings(text) == ["## 1. 사업개요", "## 2. 공급개요"]

    def test_a_list_that_goes_on_from_cell_to_cell_is_text(self):
        box = _hwpx_box([("1. 신청서", 0)], [("2. 통장 사본", 0)], [(_ITEM, 0)])

        assert "#" not in convert(_hwpx(box, _hwpx_paragraph(_BODY)), "a.hwpx").text
