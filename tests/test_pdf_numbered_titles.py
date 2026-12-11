"""The numbered title of a section of a Korean report or notice at the size of its text, in a PDF: '1. 사업개요',
'2) 신청 방법', '2.1 실험 방법' (`_hangul.numbered_title`, `_pdf_paragraphs._numbered_lines`).

The readers of the Hangul formats write such a line as a heading (`test_hwp_numbered_titles.py`), and so does this one,
by the same rule: the numbers go on from one another through the document, and a numbered line right over or under
the next of its kind is an item of a list (`docs/decisions/pdf.md`).
"""

from tests.test_pdf_headings import _named_body, _named_font_pages, _named_font_pdf
from tests.test_pdf_section_marks import _ITEMS, _headings, _lines


def _title(top: float, text: str, size: float = 10, font: str = "Batang") -> tuple[float, float, str, float, str]:
    return (72, top, text, size, font)


_LONG = "이 사업의 내용을 적은 줄로서 오른쪽 끝까지 길게 이어 적습니다"
_NEXT = "그 다음 줄도 이어서 적고 이번 사업의 절차"


def _block(top: float, lines: list[str]) -> list[tuple[float, float, str, float, str]]:
    """Lines of one paragraph, set at the spacing of the text."""
    return [(72, top + index * 12.5, line, 10, "Batang") for index, line in enumerate(lines)]


def _text(top: float, word: str) -> list[tuple[float, float, str, float, str]]:
    """Three lines of text that no other page holds (the lines every page repeats are removed as its header)."""
    return [(72, top + index * 12.5, f"{word} 쪽의 본문 {index + 1}번째 줄을 여기에 길게 적어 둡니다", 10, "Batang") for index in range(3)]


class TestNumberedTitles:
    def test_the_numbered_titles_of_sections_are_headings(self):
        text = _named_font_pdf([*_named_body(80), _title(150, "1. 사업개요"), *_named_body(175), _title(245, "2. 공급개요"),
                                *_lines(260, _ITEMS), _title(320, "3. 신청자격"), *_named_body(345)])

        assert _headings(text) == ["## 1. 사업개요", "## 2. 공급개요", "## 3. 신청자격"]

    def test_brackets_are_a_level_under_and_decimals_by_their_depth(self):
        text = _named_font_pdf([_title(60, "1. 사업개요"), *_named_body(85), _title(155, "1) 신청 대상"), *_named_body(180),
                                _title(250, "2) 신청 방법"), *_named_body(275), _title(345, "2. 실험 방법"), *_named_body(370),
                                _title(440, "2.1 실험 절차"), *_named_body(465), _title(535, "2.2 자료 처리"), *_named_body(560)])

        assert _headings(text) == ["## 1. 사업개요", "### 1) 신청 대상", "### 2) 신청 방법", "## 2. 실험 방법", "### 2.1 실험 절차",
                                   "### 2.2 자료 처리"]

    def test_a_numbered_title_stands_over_the_heads_by_their_mark(self):
        text = _named_font_pdf([*_named_body(60), _title(130, "1. 개 요"), *_lines(150, ["□ 추진 배경", *_ITEMS]),
                                _title(230, "2. 지정절차 및 특례"), *_lines(250, ["□ 세부 일정", *_ITEMS]), *_named_body(320)])

        assert _headings(text) == ["## 1. 개 요", "### □ 추진 배경", "## 2. 지정절차 및 특례", "### □ 세부 일정"]

    def test_the_numbers_go_on_over_the_pages(self):
        pages = _named_font_pages([[*_named_body(80), _title(150, "1. 사업개요"), *_text(175, "첫째")],
                                   [_title(80, "2. 공급개요"), *_text(105, "둘째")], [_title(80, "3. 신청자격"), *_text(105, "셋째")]])

        assert [_headings(page) for page in pages] == [["## 1. 사업개요"], ["## 2. 공급개요"], ["## 3. 신청자격"]]

    def test_a_title_with_a_column_of_text_beside_it_is_a_heading(self):
        right = [(330, 150 + index * 12.5, "오른쪽 단의 본문이 이어지는 줄입니다", 10, "Batang") for index in range(6)]
        left = [(72, 175 + index * 12.5, "왼쪽 단의 본문이 이어지는 줄입니다", 10, "Batang") for index in range(4)]
        text = _named_font_pdf([*_named_body(60), _title(150, "1. 사업개요"), *left, *right, *_named_body(240), _title(310, "2. 공급개요"),
                                *_named_body(335)])

        assert _headings(text) == ["## 1. 사업개요", "## 2. 공급개요"]

    def test_titles_of_the_right_column_on_the_rows_of_the_left_one_are_headings(self):
        left = [(72, 150 + index * 12.5, "왼쪽 단의 본문이 이어지는 줄입니다", 10, "Batang") for index in range(16)]
        right = [(330, 150 + index * 12.5, "1. 연구 결과" if index == 0 else "2. 결론" if index == 8 else "오른쪽 단의 본문이 이어지는 줄", 10,
                  "Batang") for index in range(16) if index not in (1, 7, 9)]

        assert _headings(_named_font_pdf([*_named_body(60), *left, *right])) == ["## 1. 연구 결과", "## 2. 결론"]

    def test_a_title_set_in_bold_keeps_the_heading_its_weight_makes_it(self):
        text = _named_font_pdf([(72, 30, "사업 안내", 20, "Batang"), (72, 60, "추진 계획", 14, "Batang"), *_named_body(90),
                                _title(160, "1. 사업개요", font="Batang-Bold"), *_named_body(185),
                                _title(255, "2. 공급개요", font="Batang-Bold"), *_named_body(280)])

        assert _headings(text) == ["# 사업 안내", "## 추진 계획", "### 1. 사업개요", "### 2. 공급개요"]

    def test_two_titles_with_a_picture_between_them_are_no_items_of_a_list(self):
        # the titles of a report of tables stand one over the other, each over its table
        text = _named_font_pdf([*_named_body(60), _title(130, "1. 계약방법별 현황"), _title(330, "2. 지역별 현황")],
                               pictures=((72, 148, 300, 140), (72, 348, 300, 140)))

        assert _headings(text) == ["## 1. 계약방법별 현황", "## 2. 지역별 현황"]


    def test_titles_over_their_tables_on_two_pages_are_headings(self):
        # each title has a line of its own under it and then its table; the second ends the text of the first page
        def unit(top: float) -> tuple[float, float, str, float, str]:
            return (300, top, "(단위 : 억 원)", 10, "Batang")
        pages = _named_font_pages([[*_text(60, "첫째"), _title(130, "1. 계약방법별 현황"), unit(142), _title(330, "2. 지역별 현황"), unit(342)],
                                   [_title(60, "3. 면허별 현황"), unit(72), *_text(300, "둘째")]],
                                  pictures=((72, 148, 300, 140), (72, 348, 300, 140)))

        assert _headings(pages[0]) == ["## 1. 계약방법별 현황", "## 2. 지역별 현황"]


class TestNumberedLinesThatAreNoTitles:
    def test_the_items_of_a_numbered_list_are_text(self):
        for step in (12.5, 22):
            entries = [(72, 150 + index * step, entry, 10, "Batang") for index, entry in enumerate(["1. 신청서", "2. 통장 사본", "3. 신분증 사본"])]

            assert not _headings(_named_font_pdf([*_named_body(80), *entries, *_named_body(240)]))

    def test_the_second_attachment_of_a_release_is_text(self):
        text = _named_font_pdf([*_named_body(80), _title(150, "붙임 1. 사업 추진 계획"), _title(172, "2. 우수사례"), *_named_body(210)])

        assert not _headings(text)

    def test_a_one_without_a_two_is_text(self):
        assert not _headings(_named_font_pdf([*_named_body(80), _title(150, "1. 사업개요"), *_named_body(175)]))

    def test_sentences_numbered_as_a_letter_numbers_them_are_text(self):
        text = _named_font_pdf([_title(80, "1. 귀 기관의 무궁한 발전을 기원합니다."), _title(110, "2. 관련 규정에 따라 다음과 같이 알려 드립니다."),
                                *_named_body(150)])

        assert not _headings(text)

    def test_a_numbered_line_in_small_print_is_text(self):
        text = _named_font_pdf([*_named_body(80), _title(150, "1. 사업개요", 8), (72, 165, "작은 글씨의 설명입니다", 8, "Batang"),
                                _title(190, "2. 공급개요", 8), (72, 205, "작은 글씨의 설명입니다", 8, "Batang"), *_named_body(240)])

        assert not _headings(text)

    def test_a_numbered_value_beside_its_label_is_text(self):
        text = _named_font_pdf([*_named_body(80), (72, 160, "신청 구분", 10, "Batang"), (250, 160, "1. 신규 신청", 10, "Batang"),
                                (72, 220, "신청 내용", 10, "Batang"), (250, 220, "2. 변경 신청", 10, "Batang"), *_named_body(260)])

        assert not _headings(text)

    def test_a_list_set_wide_has_no_title(self):
        # the first column of a table that was not found; the entries of an agenda
        entries = [_title(150 + index * 45, entry) for index, entry in enumerate(["1. 사업 개요", "2. 추진 계획", "3. 기대 효과", "4. 향후 일정"])]

        assert not _headings(_named_font_pdf([*_named_body(80), *entries, *_named_body(340)]))

    def test_a_list_inside_a_section_leaves_the_numbers_of_the_sections(self):
        text = _named_font_pdf([*_named_body(60), _title(130, "1. 사업 개요"), *_named_body(155), _title(225, "2. 제출 서류"),
                                (72, 250, "1. 사업자등록증 사본 1부", 10, "Batang"), (72, 262.5, "2. 통장 사본", 10, "Batang"),
                                (72, 275, "3. 신분증 사본", 10, "Batang"), *_named_body(300), _title(370, "3. 심사 절차"), *_named_body(395)])

        assert _headings(text) == ["## 1. 사업 개요", "## 2. 제출 서류", "## 3. 심사 절차"]

    def test_the_item_after_a_list_set_as_one_paragraph_is_text(self):
        listed = [(72, 320 + index * 12.5, entry, 10, "Batang") for index, entry in enumerate(["제출 서류는 다음과 같다", "1. 신청서", "2. 통장 사본"])]
        text = _named_font_pdf([_title(60, "1. 사업 개요"), *_named_body(85), _title(155, "2. 제출 서류"), *_named_body(180), *listed,
                                _title(375, "※ 본인 명의에 한함"), _title(400, "3. 신분증 사본"), *_named_body(440)])

        assert _headings(text) == ["## 1. 사업 개요", "## 2. 제출 서류"]

    def test_a_numbered_title_set_as_the_first_line_of_its_paragraph_is_a_heading(self):
        # at the spacing of the lines the title is told by where it ends: short of the edge of the lines under it,
        # though the first word of the next line had room there; the Hangul document has it as a paragraph of its own
        text = _named_font_pdf([*_named_body(60), *_block(130, ["1. 사업개요", _LONG, _NEXT]), *_named_body(190),
                                *_block(260, ["2. 공급개요", _LONG, _NEXT]), *_named_body(320)])

        assert _headings(text) == ["## 1. 사업개요", "## 2. 공급개요"]
        assert f"## 1. 사업개요\n\n{_LONG}\n{_NEXT}" in text

    def test_a_numbered_title_inside_a_paragraph_is_cut_out_of_it(self):
        text = _named_font_pdf([*_named_body(60), *_block(130, [_LONG, "그 다음 줄도 이어", "1. 사업개요", _LONG, _NEXT]),
                                *_named_body(210), *_block(280, ["2. 공급개요", _LONG, _NEXT]), *_named_body(340)])

        assert _headings(text) == ["## 1. 사업개요", "## 2. 공급개요"]
        assert f"{_LONG}\n그 다음 줄도 이어\n\n## 1. 사업개요\n\n{_LONG}" in text

    def test_a_numbered_line_that_reaches_the_edge_is_an_item_going_on_in_the_next_line(self):
        text = _named_font_pdf([*_named_body(60), *_block(130, ["1. 신청서를 작성하여 담당 부서에 제출하고 확인을 받은", "뒤에 다음 단계로 넘어갑니다"]),
                                *_named_body(190), *_block(260, ["2. 접수된 서류는 담당 부서에서 검토하고 결과를 회신하여", "드립니다"]),
                                *_named_body(320)])

        assert not _headings(text)

    def test_short_numbered_lines_one_under_another_inside_a_paragraph_are_a_list(self):
        text = _named_font_pdf([*_named_body(60), *_block(130, [_LONG, "1. 신청서", "2. 통장 사본", "3. 신분증 사본", _NEXT]),
                                *_named_body(220)])

        assert not _headings(text)

    def test_a_list_of_contents_without_page_numbers_leaves_the_titles_it_names(self):
        # one long entry makes the others end short; the entries are lines of one paragraph, the titles not
        contents = [(250, 60, "목 차", 14, "Batang")] + _block(100, ["1. 사업개요", "가. 추진 배경과 그동안의 경과 및 앞으로의 추진 일정",
                                                                  "나. 추진 목표", "2. 공급개요", "가. 공급 규모", "3. 신청자격", "가. 일반 자격",
                                                                  "4. 제출서류", "가. 공통 서류"])
        body = [[_title(80, "1. 사업개요"), *_text(105, "첫째"), _title(160, "2. 공급개요"), *_text(185, "둘째")],
                [_title(80, "3. 신청자격"), *_text(105, "셋째"), _title(160, "4. 제출서류"), *_text(185, "넷째")]]
        pages = _named_font_pages([contents, *body])

        assert [_headings(page) for page in pages] == [["# 목 차"], ["## 1. 사업개요", "## 2. 공급개요"], ["## 3. 신청자격", "## 4. 제출서류"]]

    def test_a_numbered_line_that_ends_the_sentence_above_it_opens_nothing(self):
        text = _named_font_pdf([*_named_body(60), *_block(130, [_LONG, "공고의 세부 내용과 신청 자격 등의 사항은 이 문서에 붙인 붙임",
                                                               "1. 사업 공고문 참조", _LONG, "신청서의 양식과 작성 요령 등의 사항은 이 문서에 붙인 붙임",
                                                               "2. 신청서 양식 참조", _LONG, _LONG]), *_named_body(250)])

        assert not _headings(text)
        assert "이 문서에 붙인 붙임\n1. 사업 공고문 참조" in text

    def test_the_pieces_of_a_cut_paragraph_keep_the_ends_of_its_paragraphs(self):
        text = _named_font_pdf([*_named_body(60), *_block(130, [_LONG, "앞 문단이 여기서 끝납니다.", "1. 추진 배경", "짧은 첫 문장으로 끝납니다.", "둘째 문장도 짧습니다.",
                                                               "2. 추진 목표", _LONG, _LONG, "끝입니다."]), *_named_body(260)])

        assert _headings(text) == ["## 1. 추진 배경", "## 2. 추진 목표"]
        assert "짧은 첫 문장으로 끝납니다.\n\n둘째 문장도 짧습니다." in text

    def test_the_points_of_a_slide_set_large_are_text(self):
        points = [_title(150 + index * 80, entry, 18) for index, entry in enumerate(["1. 추진 배경", "추진 전략 요약", "2. 기대 효과",
                                                                                    "향후 일정 안내"])]
        text = _named_font_pdf([(72, 60, "사업 추진 계획", 28, "Batang"), *points, *_named_body(480)])

        assert _headings(text) == ["# 사업 추진 계획"]

    def test_a_running_header_with_the_title_of_its_chapter_is_text(self):
        def page(header: str, title: str | None) -> list:
            return [(72, 30, header, 10, "Batang"), *([_title(80, title, 12, "Batang-Bold")] if title else []), *_named_body(120),
                    *_named_body(200)]
        pages = _named_font_pages([page("1. 사업개요", "1. 사업개요"), page("1. 사업개요", None), page("2. 공급개요", "2. 공급개요"),
                                   page("2. 공급개요", None), page("3. 신청자격", "3. 신청자격")])

        assert [_headings(text) for text in pages] == [["# 1. 사업개요"], [], ["# 2. 공급개요"], [], ["# 3. 신청자격"]]

    def test_a_list_that_goes_on_over_a_page_has_no_title(self):
        pages = _named_font_pages([[*_named_body(80), _title(150, "1. 신청서"), _title(170, "2. 통장 사본")],
                                   [_title(80, "3. 신분증 사본"), *_named_body(105)]])

        two = _named_font_pages([[*_named_body(80), _title(150, "1. 신청서")], [_title(80, "2. 통장 사본"), *_named_body(105)]])

        assert not any(_headings(page) for page in pages) and not any(_headings(page) for page in two)

    def test_the_item_after_a_note_in_a_list_is_text(self):
        text = _named_font_pdf([*_named_body(80), _title(150, "1. 신청서"), _title(170, "2. 통장 사본"), _title(190, "※ 본인 명의에 한함"),
                                _title(210, "3. 신분증 사본"), *_named_body(250)])

        assert not _headings(text)

    def test_a_date_written_like_a_decimal_number_is_text(self):
        text = _named_font_pdf([*_named_body(60), _title(130, "1. 추진 배경"), *_named_body(155), _title(225, "2. 주요 행사"),
                                *_named_body(250), _title(320, "2.18 민주화운동 기념식"), *_named_body(345)])

        assert _headings(text) == ["## 1. 추진 배경", "## 2. 주요 행사"]

    def test_a_note_at_the_foot_of_each_page_is_text(self):
        def page(word: str, note: str, number: int, source: bool) -> list:
            # the number of the page and a footer far under the note, with or without a line of its own right under it
            return [*_text(80, word), *_text(200, word + " 다음"), (72, 700, note, 9, "Batang"),
                    *([(72, 724, f"자료 {number}: 통계 누리집", 9, "Batang")] if source else []),
                    (72, 780, f"- {number} -", 10, "Batang"), (72, 800, f"정책연구 2026-1{number}", 10, "Batang")]
        for source in (False, True):
            pages = _named_font_pages([page("첫째", "1) 한국은행 경제통계시스템", 1, source), page("둘째", "2) 통계청 경제활동인구조사", 2, source)])

            assert not any(_headings(text) for text in pages)

    def test_a_list_over_a_page_with_the_number_of_the_page_under_it_is_text(self):
        pages = _named_font_pages([[*_text(80, "첫째"), _title(150, "1. 신청서 양식"), (280, 780, "- 1 -", 10, "Batang")],
                                   [_title(80, "2. 통장 사본"), *_text(105, "둘째"), (280, 780, "- 2 -", 10, "Batang")]])

        assert not any(_headings(page) for page in pages)

    def test_a_numbered_label_with_its_value_beside_it_is_text(self):
        rows = [("1. 행사명", "2026년 지역 정책 토론회"), ("2. 주최 기관", "행정안전부 지방자치국"), ("3. 행사 장소", "정부세종청사 대강당")]
        cells = [cell for index, (label, value) in enumerate(rows)
                 for cell in (_title(160 + index * 45, label), (230, 160 + index * 45, value, 10, "Batang"))]

        assert not _headings(_named_font_pdf([*_named_body(80), *cells, *_named_body(320)]))

    def test_the_last_label_of_a_form_over_a_picture_is_text(self):
        rows = [("1. 행사명", "2026년 지역 정책 토론회"), ("2. 주최 기관", "행정안전부 지방자치국"), ("3. 행사 장소", "정부세종청사 대강당")]
        cells = [cell for index, (label, value) in enumerate(rows)
                 for cell in (_title(160 + index * 45, label), (230, 160 + index * 45, value, 10, "Batang"))]

        assert not _headings(_named_font_pdf([*_named_body(80), *cells], pictures=((72, 275, 300, 150),)))

    def test_a_list_over_a_page_with_lines_at_its_foot_and_its_head_is_text(self):
        def foot(number: int, word: str) -> list:
            return [(280, 780, f"- {number} -", 10, "Batang"), (72, 800, f"정책연구 2026-1{number} {word}", 10, "Batang")]
        pages = _named_font_pages([[(280, 30, "- 가 -", 10, "Batang"), *_text(80, "첫째"), _title(700, "1. 신청서 양식"), *foot(1, "사업 안내")],
                                   [(280, 30, "- 나 -", 10, "Batang"), _title(80, "2. 통장 사본"), *_text(105, "둘째"), *foot(2, "신청 방법")]])

        assert not any(_headings(page) for page in pages)

    def test_a_note_at_the_foot_of_a_column_is_text(self):
        def page(number: int, note: str) -> list:
            left = [(72, 80 + index * 12.5, f"{number}쪽 왼쪽 단의 본문 {index}번째 줄입니다", 10, "Batang") for index in range(40)]
            right = [(330, 80 + index * 12.5, f"{number}쪽 오른쪽 단의 본문 {index}번째 줄", 10, "Batang") for index in range(48)]
            return [*left, (72, 600, note, 9, "Batang"), *right]
        pages = _named_font_pages([page(1, "1) 한국은행 경제통계시스템"), page(2, "2) 통계청 경제활동인구조사")])

        assert not any(_headings(text) for text in pages)

    def test_a_note_with_a_table_far_under_it_is_text(self):
        def page(note: str, word: str) -> list:
            return [*_text(80, word), (72, 225, note, 9, "Batang"), (280, 780, f"- {word} -", 10, "Batang")]
        pages = _named_font_pages([page("1) 잠정치 기준", "첫째"), page("2) 전년 대비 증감", "둘째")], pictures=((72, 400, 300, 150),))

        assert not any(_headings(text) for text in pages)

    def test_the_captions_under_the_photographs_of_a_sheet_are_text(self):
        captions = [_title(235 + index * 180, caption) for index, caption in enumerate(["1. 착공 전 전경", "2. 시공 중 전경", "3. 준공 후 전경"])]
        text = _named_font_pdf([*_named_body(20), *captions, *_named_body(790)],
                               pictures=tuple((72, 80 + index * 180, 300, 145) for index in range(4)))

        assert not _headings(text)

    def test_a_numbered_label_with_its_value_in_small_print_is_text(self):
        rows = [("1. 행사명", "2026년 지역 정책 토론회"), ("2. 주최 기관", "행정안전부 지방자치국"), ("3. 행사 장소", "정부세종청사 대강당"),
                ("4. 참석 대상", "관계 부처 담당자"), ("5. 준비 사항", "발표 자료")]
        cells = [cell for index, (label, value) in enumerate(rows)
                 for cell in (_title(160 + index * 36, label), (230, 160 + index * 36, value, 6, "Batang"))]

        assert not _headings(_named_font_pdf([*_named_body(80), *cells, *_named_body(360)]))

    def test_the_last_line_of_a_page_heads_nothing(self):
        text = _named_font_pdf([*_named_body(80), _title(150, "1. 사업개요"), *_named_body(175), _title(245, "2. 공급개요")])

        assert _headings(text) == ["## 1. 사업개요"]
