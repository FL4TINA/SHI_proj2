"""요일 불일치 막기: 문의에 요일이 있는데 답장 틀의 시점 단어와 맞지 않으면 그 답장 틀을 쓰지 않는다.

모델이 "금요일 발송 가능한가요?"에 "주문하신 건은 금일 출고됩니다"를 적중시키는 경우가 있다 (ML 전달본 2026-10-12 샘플).
근본 해결은 모델 쪽이고, 이것은 서비스 쪽 임시 규칙이다 (CLAUDE.md "임시 구현").

- 검사는 문의에 요일(월~일요일)이 있을 때만 한다. "어제 주문했는데 언제 와요?" → "오늘 출고됩니다"처럼
  상대 시점은 서로 달라도 맞는 답장이라 막지 않는다.
- 답장 틀에 시점 단어가 없으면 막지 않는다 ("{날짜}에 출고됩니다"는 사장님이 빈칸을 채운다).
"""

import re

# 요일을 먼저 찾아야 "금요일"이 "금일"로 잘못 읽히지 않는다
TIME_WORDS = re.compile(r"[월화수목금토일]요일|금일|오늘|당일|익일|내일|모레|어제|주말|평일")
WEEKDAY = re.compile(r"[월화수목금토일]요일")
SAME_MEANING = {"금일": "오늘", "당일": "오늘", "익일": "내일"}  # 뜻이 같은 말은 같은 단어로 본다


def time_words(text: str) -> set[str]:
    return {SAME_MEANING.get(word, word) for word in TIME_WORDS.findall(text)}


def weekday_conflict(query: str, template: str) -> bool:
    """문의에 요일이 있고, 답장 틀에 시점 단어가 있는데 서로 하나도 겹치지 않으면 True."""
    if not WEEKDAY.search(query):
        return False
    template_words = time_words(template)
    return bool(template_words) and not (time_words(query) & template_words)


def drop_weekday_conflicts(query: str, templates: list[dict]) -> tuple[list[dict], list[dict]]:
    """(남길 답장 틀, 뺀 답장 틀). 순서는 그대로 둔다."""
    kept, dropped = [], []
    for template in templates:
        (dropped if weekday_conflict(query, template["text"]) else kept).append(template)
    return kept, dropped
