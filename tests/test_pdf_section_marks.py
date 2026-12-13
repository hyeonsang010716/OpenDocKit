"""The head of a section of a Korean report told by its mark, in a PDF: '□' and a short title on a line of its own, and
'부칙' (`_hangul.section_mark_title`, `_pdf_paragraphs._marked_headings`).

Hangul's PDF of a release sets such a line at the size and the spacing of the items under it, so it was a line of their
paragraph and no heading. The readers of the Hangul formats write it as a heading of level 3 (`test_hwp_section_marks.py`),
and so does this one: on the Korean documents whose headings were judged twice from their pages, the documents of the
half the rule was found on rose from a mean F1 of 0.672 to 0.740 and none fell (`docs/decisions/pdf.md`).
"""

import re

import pytest

from tests.test_pdf_headings import _KOREAN_BODY, _named_body, _named_font_pages, _named_font_pdf


_ITEMS = ["○ 일시와 장소는 다음과 같이 정하고 참석 대상은 관계 부처와 기관으로 한다",
          "○ 주요 내용은 정책 방향의 공유와 우수 사례의 발표 그리고 종합 토론으로 한다",
          "○ 참석자는 관계 부처의 담당자와 공공기관의 실무자 그리고 민간 전문가로 한다"]


def _lines(top: float, lines: list[str], size: float = 10, font: str = "Batang") -> list[tuple[float, float, str, float, str]]:
    """The lines under each other from `top`, at the spacing of the body (`_named_body`)."""
    return [(72, top + index * 12.5, line, size, font) for index, line in enumerate(lines)]


def _headings(text: str) -> list[str]:
    return [line for line in text.splitlines() if line.startswith("#")]


def _follow(lines: list[str], text: str) -> bool:
    """Whether `lines` stand in `text` one after the other as text, each a line of a paragraph or a paragraph of its own
    (a line that stops short of the others ends its paragraph: `_pdf_paragraphs._ends_its_paragraph`)."""
    return "\n".join(lines) in re.sub(r"\n+", "\n", text)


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

        assert not _headings(text) and _follow([line, "○"], text)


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

    def test_a_head_at_the_foot_of_a_page_stands_over_the_top_of_the_next(self):
        foot = _lines(700, ["□ 일시 : 11. 30.(월) 14:00", "□ 참석자"])
        over_items, over_text = ([[*_named_body(80), *foot], [*_lines(80, _ITEMS), *_named_body(150)]],
                                 [[*_named_body(80), *foot], [*_named_body(80)]])

        assert _headings(_named_font_pages(over_items)[0]) == ["### □ 참석자"]
        assert not _headings(_named_font_pages(over_text)[0]) and not _headings(_named_font_pdf([*_named_body(80), *foot]))

    @pytest.mark.parametrize("step", [12.5, 22])
    def test_a_check_list_that_runs_over_a_page_break_is_no_head_at_the_foot(self, step):
        entries = ["□ 주민등록등본 1부(최근 3개월 이내 발급분)", "□ 사업자등록증 사본 1부(해당자에 한함)", "□ 통장 사본"]
        first = [(72, 700 + index * step, entry, 10, "Batang") for index, entry in enumerate(entries)]
        second = [(72, 80 + index * step, entry, 10, "Batang") for index, entry in enumerate(["□ 신분증 사본", entries[0]])]
        pages = _named_font_pages([[*_named_body(80), *first], [*second, *_named_body(170)]])

        assert not _headings(pages[0]) and not _headings(pages[1])

    def test_the_last_choice_under_a_question_at_the_foot_of_a_page_is_a_line_of_its_paragraph(self):
        lines = ["귀하는 이 사업에 참여한 적이 있습니까", "□ 참여한 적이 있다", "□ 참여한 적 없음"]
        page = _named_font_pages([[*_named_body(80), *_lines(700, lines)], [*_named_body(80)]])[0]

        assert not _headings(page) and _follow(lines, page)

    def test_a_choice_under_a_statement_is_a_line_of_its_paragraph(self):
        for under in ([], ["- 동의하지 않으면 신청이 제한될 수 있습니다"]):
            lines = ["개인정보의 수집과 이용에 동의합니다", "□ 동의함", *under]
            text = _named_font_pdf([*_named_body(80), *_lines(150, lines), (72, 230, "2026년 12월 8일", 10, "Batang"), *_named_body(260)])

            assert not _headings(text) and _follow(lines, text)

    def test_choices_set_in_two_columns_are_text(self):
        grid = [(72, 160, "□ 신규", 10, "Batang"), (300, 160, "□ 변경", 10, "Batang"), (72, 175, "□ 해지", 10, "Batang"),
                (300, 175, "□ 기타 사유", 10, "Batang")]

        assert not _headings(_named_font_pages([[*_named_body(80), *grid, *_lines(200, _ITEMS)], [*_named_body(80)]])[0])

    def test_a_marked_value_beside_its_label_is_text(self):
        text = _named_font_pdf([(72, 40, "참가 신청서", 20, "Batang"), *_named_body(80), (72, 160, "신청 구분", 10, "Batang"),
                                (250, 160, "□ 신규 신청", 10, "Batang"), (72, 185, "신청 내용", 10, "Batang"),
                                (250, 185, "정책 방향의 공유와 우수 사례의 발표", 10, "Batang"), *_named_body(220)])

        assert _headings(text) == ["# 참가 신청서"]

    def test_a_marked_line_in_small_print_stays_in_its_paragraph(self):
        lines = ["□ 유의 사항", "- 제출된 서류는 반환하지 않으며 허위로 적은 사실이 확인되면 선정을 취소합니다",
                 "- 접수 마감 이후에는 서류를 보완할 수 없으니 미리 확인하시기 바랍니다"]
        text = _named_font_pdf([*_named_body(80), *[(72, 160 + index * 10, line, 8, "Batang") for index, line in enumerate(lines)],
                                *_named_body(220)])

        assert not _headings(text) and _follow(lines, text)

    @pytest.mark.parametrize("under", [[], ["* 제출된 서류는 반환하지 않습니다"], ["- 제출된 서류는 반환하지 않습니다"],
                                       ["※ 제출된 서류는 반환하지 않습니다"]])
    def test_a_check_list_set_at_the_spacing_of_its_lines_is_one_paragraph_as_before(self, under):
        entries = ["□ 신청서", "□ 통장 사본", "□ 신분증 사본", *under]
        for after in ([], _named_body(230)):
            text = _named_font_pdf([*_named_body(80), *_lines(150, entries), *after])

            assert not _headings(text) and _follow(entries, text)

    def test_the_choices_under_a_question_are_lines_of_its_paragraph_as_before(self):
        lines = ["개인정보의 수집과 이용에 동의하십니까", "□ 동의함", "□ 동의하지 않음"]
        text = _named_font_pdf([*_named_body(80), *_lines(150, lines)])

        assert not _headings(text) and _follow(lines, text)

    def test_bold_titles_in_a_row_over_a_marked_head_keep_their_headings(self):
        titles = ["행사 안내", "참가 안내", "접수 안내", "일정 안내"]
        text = _named_font_pdf([*_named_body(60), *[(72, 130 + 25 * index, title, 10, "Batang-Bold") for index, title in enumerate(titles)],
                                *_lines(242.5, ["□ 추진 배경", *_ITEMS]), *_named_body(320)])

        assert _headings(text) == [*(f"# {title}" for title in titles), "### □ 추진 배경"]

    def test_a_head_after_an_item_with_the_square_stands_over_its_own_items(self):
        text = _named_font_pdf([*_named_body(80), *_lines(150, ["□ 일시 : 11. 30.(월) 14:00", "□ 참석자", *_ITEMS])])

        assert _headings(text) == ["### □ 참석자"]


class TestTablesAndPicturesAround:
    """A table or a picture between two marked lines sets them apart only when it stands over or under them."""

    _CHOICES = [(72, 160, "□ 동의함", 10, "Batang"), (72, 190, "□ 동의하지 않음", 10, "Batang")]

    def test_a_picture_beside_a_row_of_choices_does_not_set_them_apart(self):
        text = _named_font_pdf([*_named_body(80), *self._CHOICES, *_named_body(220)], pictures=((400, 172, 120, 60),))

        assert not _headings(text)

    def test_a_picture_under_a_marked_line_and_over_the_next_sets_them_apart(self):
        text = _named_font_pdf([*_named_body(80), (72, 160, "□ 수행 체계도", 10, "Batang"), (72, 260, "□ 전국 감시지점", 10, "Batang"),
                                *_named_body(360)], pictures=((72, 175, 200, 70), (72, 275, 200, 70)))

        assert _headings(text) == ["### □ 수행 체계도", "### □ 전국 감시지점"]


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

        assert _headings(text) == ["# 다른 제목"] and "체크카드 안내\n\n□ 연회비 : 없음" in text


class TestRaisedMarks:
    """A Korean section title set a little larger than the text (between 1.05 and 1.15 times) with its mark: a Roman number,
    an article, a section number, a symbol of a Hancom font read as a private use character, brackets
    (`_hangul.raised_mark_kind`, `_pdf_paragraphs._raised_heads`): a heading of level 3, as a head by its square, and as the
    Hangul readers write the same line (`test_hwp_section_marks.py::TestRaisedMarks`). Too little larger for a heading size, it was text; on the
    Korean documents judged twice, such a line was a heading 114 times on the half the rule was found on."""

    @staticmethod
    def _page(first: str, second: str, size: float = 11) -> list[tuple[float, float, str, float, str]]:
        return [*_named_body(80), (72, 150, first, size, "Batang"), *_named_body(170), (72, 240, second, size, "Batang"),
                *_named_body(260)]

    @pytest.mark.parametrize(("first", "second"), [("Ⅰ. 사업 개요", "Ⅱ. 추진 일정"), ("제1조 목적", "제2조 정의"),
                                                   ("1조. 처리 목적", "2조. 보유 기간"), ("<시험 시작 전>", "<시험 중>"),
                                                   ("( 금리 인하 )", "( 대출 종류 )"), ("2 주요내용", "3 참고사항"),
                                                   ("\uf000 수출 증가율 기록", "\uf000 글로벌 교역의 주요 축")])
    def test_a_marked_title_a_little_larger_than_the_text_is_a_heading(self, first, second):
        headings = _headings(_named_font_pdf(self._page(first, second)))

        assert len(headings) == 2
        assert all(heading.endswith(title.replace("\uf000", "").strip()) for heading, title in zip(headings, (first, second), strict=True))

    def test_at_the_size_of_the_text_the_mark_alone_makes_no_heading(self):
        assert not _headings(_named_font_pdf(self._page("Ⅰ. 사업 개요", "Ⅱ. 추진 일정", size=10)))

    def test_a_size_read_a_little_off_makes_no_heading(self):
        assert not _headings(_named_font_pdf(self._page("Ⅰ. 사업 개요", "Ⅱ. 추진 일정", size=10.3)))

    @pytest.mark.parametrize("line", ["붙임1", "4. 기타 문의사항 : 강원도청 환경과", "Ⅰ. Project overview",
                                      "1. 신청서는 기한 내에 제출합니다", "Ⅱ. 추진 일정 3", "\uf000 행사는 11월 19일 개최",
                                      "(※ 표지에 성명은 기재하지 않음)", "(’20. 7월 말)"])
    def test_a_label_a_value_a_sentence_or_a_line_without_a_korean_word_is_no_heading(self, line):
        assert not _headings(_named_font_pdf(self._page(line, line)))

    def test_a_raised_title_has_the_level_of_a_head_by_its_square(self):
        # as the readers of the Hangul formats write it, whatever the other headings of the document
        items = [(72, 40, "산지관리 담당자 워크숍 개최", 20, "Batang"), *self._page("Ⅰ. 사업 개요", "Ⅱ. 추진 일정")]

        assert _headings(_named_font_pdf(items)) == ["# 산지관리 담당자 워크숍 개최", "### Ⅰ. 사업 개요", "### Ⅱ. 추진 일정"]
        assert _headings(_named_font_pdf(self._page("Ⅰ. 사업 개요", "Ⅱ. 추진 일정"))) == ["### Ⅰ. 사업 개요", "### Ⅱ. 추진 일정"]

    def test_a_numbered_title_keeps_the_level_of_its_number(self):
        # '1.' over '2.' is a numbered title of level 2 at the size of the text, and stays one set a little larger
        assert _headings(_named_font_pdf(self._page("1. 사업 개요", "2. 추진 일정"))) == ["## 1. 사업 개요", "## 2. 추진 일정"]

    @pytest.mark.parametrize("line", ["주) 단위 백만원", "3.5% 증가", "2.0 시대 개막", "10 개 기관 참여", "① 예 ② 아니오", "(이하 여백)",
                                      "(단위 백만원)", "Ⅱ급 시설 현황"])
    def test_a_note_a_number_choices_or_a_page_note_is_no_heading(self, line):
        assert not _headings(_named_font_pdf(self._page(line, line)))

    def test_a_run_of_marked_lines_is_a_list_not_titles(self):
        items = [*_named_body(80), *[(72, 150 + 25 * index, line, 11, "Batang") for index, line in
                                     enumerate(["① 국비 지원 확대", "② 지방비 매칭 추진", "③ 민간 투자 유치"])], *_named_body(240)]

        assert not _headings(_named_font_pdf(items))

    def test_a_row_of_marked_cells_is_no_title(self):
        items = [*_named_body(80), (72, 150, "1. 성명", 11, "Batang"), (250, 150, "2. 주소", 11, "Batang"),
                 (420, 150, "3. 연락처", 11, "Batang"), *_named_body(180)]

        assert not _headings(_named_font_pdf(items))

    def test_the_last_line_of_the_document_heads_nothing(self):
        assert not _headings(_named_font_pdf([*_named_body(80), (72, 150, "Ⅰ. 사업 개요", 11, "Batang")]))

    _UNDER = "에너지 위기 진단과 각국의 공급 다변화 대응 방향"

    def test_first_line_over_its_text(self):
        # the title set at the spacing of the line under it, which is a paragraph of its own in the Hangul document
        items = [*_named_body(80), (72, 150, "Ⅰ. 주요 내용", 11, "Batang"), (72, 163.5, self._UNDER, 11, "Batang"),
                 *_named_body(190)]
        text = _named_font_pdf(items)

        assert _headings(text) == ["### Ⅰ. 주요 내용"]
        assert f"\n\n{self._UNDER}\n\n" in text

    def test_a_first_line_that_is_no_head_stays_in_its_paragraph(self):
        # one of a run of marked items: no head, and the text is as it was without the rule
        items = [*_named_body(80), (72, 150, "① 국비 지원 확대", 11, "Batang"), (72, 175, "② 지방비 매칭 추진", 11, "Batang"),
                 (72, 188.5, self._UNDER, 11, "Batang"), *_named_body(215)]
        text = _named_font_pdf(items)

        assert not _headings(text)
        assert f"\n\n① 국비 지원 확대\n\n② 지방비 매칭 추진\n\n{self._UNDER}\n\n" in text

    def test_a_first_line_at_the_size_of_the_text_is_not_cut(self):
        items = [*_named_body(80), (72, 150, "Ⅰ. 주요 내용", 10, "Batang"), (72, 162.5, self._UNDER, 10, "Batang"),
                 *_named_body(190)]

        assert not _headings(_named_font_pdf(items))

    def test_the_first_item_of_a_list_in_one_paragraph_is_no_head(self):
        # the shortest item first: its line ends short of the next, and the items under it are of its kind
        items = [*_named_body(80), (72, 150, "① 국비 지원", 11, "Batang"), (72, 163.5, "② 지방비 매칭 추진 계획 수립", 11, "Batang"),
                 (72, 177, "③ 민간 투자 유치", 11, "Batang"), *_named_body(200)]

        assert not _headings(_named_font_pdf(items))

    @pytest.mark.parametrize("under", [True, False])
    def test_a_title_over_the_first_title_of_another_mark_is_a_heading_too(self, under):
        # 'Ⅰ.' over '1.' is a section over the first section under it, not a list: with the text under '1.' in its paragraph or not
        items = [*_named_body(80), (72, 150, "Ⅰ. 사업 개요", 11, "Batang"), (72, 175, "1. 추진 배경", 11, "Batang"),
                 *([(72, 188.5, self._UNDER, 11, "Batang")] if under else []), *_named_body(215)]

        assert _headings(_named_font_pdf(items)) == ["### Ⅰ. 사업 개요", "### 1. 추진 배경"]
