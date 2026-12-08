"""The head of a section of a Korean report told by its mark, in a PDF: '□' and a short title on a line of its own, and
'부칙' (`_hangul.section_mark_title`, `_pdf_paragraphs._marked_headings`).

Hangul's PDF of a release sets such a line at the size and the spacing of the items under it, so it was a line of their
paragraph and no heading. The readers of the Hangul formats write it as a heading of level 3 (`test_hwp_section_marks.py`),
and so does this one: on the Korean documents whose headings were judged twice from their pages, the documents of the
half the rule was found on rose from a mean F1 of 0.672 to 0.741 and none fell (`docs/decisions/pdf.md`).
"""

import pytest

from tests.test_pdf_headings import _KOREAN_BODY, _named_body, _named_font_pdf


_ITEMS = ["○ 일시와 장소는 다음과 같이 정하고 참석 대상은 관계 부처와 기관으로 한다",
          "○ 주요 내용은 정책 방향의 공유와 우수 사례의 발표 그리고 종합 토론으로 한다",
          "○ 참석자는 관계 부처의 담당자와 공공기관의 실무자 그리고 민간 전문가로 한다"]


def _lines(top: float, lines: list[str], size: float = 10, font: str = "Batang") -> list[tuple[float, float, str, float, str]]:
    """The lines under each other from `top`, at the spacing of the body (`_named_body`)."""
    return [(72, top + index * 12.5, line, size, font) for index, line in enumerate(lines)]


def _headings(text: str) -> list[str]:
    return [line for line in text.splitlines() if line.startswith("#")]


class TestHeadOverItsItems:
    def test_a_marked_line_among_the_items_of_two_sections_is_a_heading(self):
        text = _named_font_pdf([*_named_body(80), *_lines(150, ["□ 추진 배경", *_ITEMS, "□ 세부 일정", *_ITEMS])])

        assert _headings(text) == ["### □ 추진 배경", "### □ 세부 일정"]
        assert text.count("○ 일시와 장소는") == 2 and "배경\n○" not in text

    def test_a_marked_line_set_apart_over_its_text_is_a_heading(self):
        text = _named_font_pdf([*_named_body(80), (72, 160, "□ 추진 배경", 10, "Batang"), *_named_body(190)])

        assert _headings(text) == ["### □ 추진 배경"]

    def test_the_addenda_of_a_statute_are_a_heading(self):
        text = _named_font_pdf([*_named_body(80), (260, 160, "부 칙", 10, "Batang"), *_named_body(190)])

        assert _headings(text) == ["### 부 칙"]

    def test_plain_text_right_under_a_marked_line_keeps_it_in_the_paragraph(self):
        text = _named_font_pdf([*_named_body(80), *_lines(150, ["□ 추진 배경", *_KOREAN_BODY])])

        assert not _headings(text) and "□ 추진 배경" in text

    @pytest.mark.parametrize("line", ["□ 일시 : 11. 30.(월) 14:00", "□ (시기) 분기별 시행", "□ 이번 인사는", "□ 통계표 48",
                                      "□ 관계 부처와 기관이 함께 추진하는 사업 개요"])
    def test_other_lines_after_the_square_stay_lines_of_their_paragraph(self, line):
        text = _named_font_pdf([*_named_body(80), *_lines(150, [line, *_ITEMS])])

        assert not _headings(text) and f"{line}\n○" in text


class TestRowsOfMarkedLines:
    def test_a_row_of_marked_lines_is_a_list_of_items(self):
        text = _named_font_pdf([*_named_body(80), (72, 160, "□ 동의함", 10, "Batang"), (72, 190, "□ 동의하지 않음", 10, "Batang"),
                                *_named_body(220)])

        assert not _headings(text) and "□ 동의함" in text and "□ 동의하지 않음" in text

    def test_a_marked_line_over_another_item_with_the_square_is_text(self):
        text = _named_font_pdf([*_named_body(80), (72, 160, "□ 향후 계획", 10, "Batang"),
                                (72, 190, "□ 일시 : 11. 30.(월) 14:00", 10, "Batang"), *_named_body(220)])

        assert not _headings(text)


class TestBoldAndLargeRows:
    """Neither weight nor size makes a line that begins with the square a heading: only the mark does, with its rules."""

    @pytest.mark.parametrize(("size", "font"), [(10, "Batang-Bold"), (13, "Batang"), (13, "Batang-Bold")])
    def test_a_bold_or_large_row_of_choices_is_text(self, size, font):
        text = _named_font_pdf([(72, 40, "참가 신청서", 20, "Batang"), *_named_body(80), (72, 160, "□ 동의함", size, font),
                                (72, 190, "□ 동의하지 않음", size, font), *_named_body(220)])

        assert _headings(text) == ["# 참가 신청서"]

    def test_a_bold_check_list_is_text(self):
        text = _named_font_pdf([*_named_body(80), (72, 160, "□ 신청서", 10, "Batang-Bold"), (72, 185, "□ 통장 사본", 10, "Batang-Bold"),
                                (72, 210, "□ 신분증 사본", 10, "Batang-Bold"), *_named_body(240)])

        assert not _headings(text)

    def test_the_last_short_entry_of_a_check_list_is_text(self):
        text = _named_font_pdf([*_named_body(80), *_lines(150, ["□ 주민등록등본 1부(최근 3개월 이내 발급분)", "□ 사업자등록증 사본 1부(해당자에 한함)",
                                                              "□ 기타 증빙자료", "※ 제출된 서류는 반환하지 않습니다"]), *_named_body(220)])

        assert not _headings(text)

    def test_the_last_of_a_row_of_like_lines_is_text_over_items_too(self):
        text = _named_font_pdf([*_named_body(80), (72, 160, "□ 동의함", 10, "Batang"), (72, 190, "□ 동의하지 않음", 10, "Batang"),
                                *_lines(202.5, _ITEMS)])

        assert not _headings(text)

    def test_a_marked_line_in_small_print_is_text(self):
        text = _named_font_pdf([*_named_body(80), (72, 160, "□ 추진 배경", 8, "Batang"), *_named_body(190)])

        assert not _headings(text) and "□ 추진 배경" in text

    def test_the_last_entry_under_a_wrapped_entry_with_the_square_is_text(self):
        text = _named_font_pdf([*_named_body(80), *_lines(150, ["□ 주민등록등본 1부 및 가족관계증명서 1부를 최근 3개월 이내에 발급받은 것으로",
                                                              "준비하여 접수 창구에 원본으로 내야 하며 사본은 받지 않음에 유의",
                                                              "□ 기타 증빙자료", "※ 제출된 서류는 반환하지 않습니다"]), *_named_body(220)])

        assert not _headings(text)

    def test_a_head_at_the_foot_of_a_page_stands_over_what_the_page_does_not_show(self):
        text = _named_font_pdf([*_named_body(80), *_lines(150, ["□ 일시 : 11. 30.(월) 14:00", "□ 참석자"])])

        assert _headings(text) == ["### □ 참석자"]

    @pytest.mark.parametrize("under", [[], ["* 제출된 서류는 반환하지 않습니다"], ["- 제출된 서류는 반환하지 않습니다"],
                                       ["※ 제출된 서류는 반환하지 않습니다"]])
    def test_a_check_list_set_at_the_spacing_of_its_lines_is_one_paragraph_as_before(self, under):
        entries = ["□ 신청서", "□ 통장 사본", "□ 신분증 사본", *under]
        for after in ([], _named_body(230)):
            text = _named_font_pdf([*_named_body(80), *_lines(150, entries), *after])

            assert not _headings(text) and "\n".join(entries) in text

    def test_the_choices_under_a_question_are_lines_of_its_paragraph_as_before(self):
        lines = ["개인정보의 수집과 이용에 동의하십니까", "□ 동의함", "□ 동의하지 않음"]
        text = _named_font_pdf([*_named_body(80), *_lines(150, lines)])

        assert not _headings(text) and "\n".join(lines) in text

    def test_bold_titles_in_a_row_over_a_marked_head_keep_their_headings(self):
        titles = ["행사 안내", "참가 안내", "접수 안내", "일정 안내"]
        text = _named_font_pdf([*_named_body(60), *[(72, 130 + 25 * index, title, 10, "Batang-Bold") for index, title in enumerate(titles)],
                                *_lines(242.5, ["□ 추진 배경", *_ITEMS]), *_named_body(320)])

        assert _headings(text) == [*(f"# {title}" for title in titles), "### □ 추진 배경"]

    def test_a_head_after_an_item_with_the_square_stands_over_its_own_items(self):
        text = _named_font_pdf([*_named_body(80), *_lines(150, ["□ 일시 : 11. 30.(월) 14:00", "□ 참석자", *_ITEMS])])

        assert _headings(text) == ["### □ 참석자"]


class TestLevels:
    def test_a_marked_head_has_its_own_level_and_takes_no_rank_from_the_titles(self):
        # the marks are set a little larger than the text, as an attachment sets them; the bold title at the size of the
        # text was a heading of level 2 without them and is one with them
        items = [(72, 60, "산지관리 담당자 워크숍 개최", 20, "Batang"), *_named_body(100),
                 (72, 170, "행사 안내", 10, "Batang-Bold"), *_named_body(200),
                 *_lines(270, ["□ 추진 배경"], 11), *_lines(283, _ITEMS), *_lines(330, ["□ 세부 일정"], 11), *_lines(343, _ITEMS)]

        assert _headings(_named_font_pdf(items)) == ["# 산지관리 담당자 워크숍 개최", "## 행사 안내", "### □ 추진 배경", "### □ 세부 일정"]
        assert _headings(_named_font_pdf(items[:10])) == ["# 산지관리 담당자 워크숍 개최", "## 행사 안내"]

    def test_bold_marked_heads_a_little_larger_take_no_rank_either(self):
        items = [(72, 60, "산지관리 담당자 워크숍 개최", 20, "Batang"), *_named_body(100),
                 (72, 170, "행사 안내", 10, "Batang-Bold"), *_named_body(200),
                 *_lines(270, ["□ 추진 배경"], 11, "Batang-Bold"), *_lines(283, _ITEMS),
                 *_lines(330, ["□ 세부 일정"], 11, "Batang-Bold"), *_lines(343, _ITEMS)]

        assert _headings(_named_font_pdf(items)) == ["# 산지관리 담당자 워크숍 개최", "## 행사 안내", "### □ 추진 배경", "### □ 세부 일정"]

    def test_a_marked_line_set_large_has_the_level_of_the_marked_heads(self):
        # a line that begins with a bullet is no heading by its size on a page; the mark alone makes this one
        text = _named_font_pdf([(72, 60, "□ 추진 배경", 16, "Batang"), *_named_body(100), (72, 180, "□ 세부 일정", 16, "Batang"),
                                *_named_body(210)])

        assert _headings(text) == ["### □ 추진 배경", "### □ 세부 일정"]

    def test_a_document_set_in_bold_has_its_marked_heads(self):
        text = _named_font_pdf([*_named_body(80, "Batang-Bold"), *_lines(150, ["□ 추진 배경", *_ITEMS], font="Batang-Bold"),
                                *_named_body(210, "Batang-Bold")])

        assert _headings(text) == ["### □ 추진 배경"]


class TestALineWithTheSquareIsNoSecondLineOfATitle:
    def test_a_title_and_the_item_under_it_are_no_heading_of_two_lines(self):
        # the head under them is a paragraph of its own now, which leaves the two lines over it as short as a title; the
        # three were one paragraph of the text before, too long to be one
        text = _named_font_pdf([(72, 60, "다른 제목", 12, "Batang"), *_named_body(80),
                                *_lines(150, ["체크카드 안내", "□ 연회비 : 없음", "□ 주요서비스"], 12), *_named_body(220)])

        assert _headings(text) == ["# 다른 제목"] and "체크카드 안내\n□ 연회비 : 없음" in text
