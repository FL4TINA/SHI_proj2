"""문의 구분: 배송 / 환불 / 구매 / 문의 (고객 목록의 태그·필터용).

1) 모델이 어느 정도 확신하면(적중 확률 ≥ INTENT_MIN_PROB) 가장 가까운 캐시의 의도(intent)로 나눈다.
   의도 이름 예: 배송_날짜_질문, 교환|반품|환불_시간_질문, 제품_가격_질문 (가짜 판정기는 배송_출고_문의 등)
2) 아니면 문의 문장의 단어로 나눈다.
3) 둘 다 아니면 문의.
DB에 저장하지 않고 고객 목록을 만들 때 계산한다 (판정 기록의 cluster.intent와 hit_prob를 쓴다).
"""

import re

# 프론트엔드 format.js의 INQUIRY_LABELS와 같은 코드
TYPES = ("delivery", "refund", "purchase", "question")
INTENT_MIN_PROB = 0.5  # 이보다 낮으면 가장 가까운 캐시의 의도가 틀렸을 가능성이 커서 단어로 나눈다

# 위에서부터 먼저 맞는 것. 환불을 가장 먼저 본다 ("배송된 상품 반품" → 환불)
INTENT_RULES = [
    ("refund", re.compile(r"교환|반품|환불|취소")),
    ("delivery", re.compile(r"배송|발송|택배|출고|도착")),
    ("purchase", re.compile(r"가격|재고|입고|할인|결제|행사|추천|구성")),
]
TEXT_RULES = [
    ("refund", re.compile(r"교환|반품|환불|취소")),
    ("purchase", re.compile(r"가격|얼마|재고|품절|입고|할인|결제|구매|살 수|주문 가능")),
    ("delivery", re.compile(r"배송|발송|출고|도착|택배|수령|받을 수|받아\s?볼|언제\s?(와|오|받)")),
]


def classify(text: str, intent: str | None, hit_prob: float | None) -> str:
    if intent and hit_prob is not None and hit_prob >= INTENT_MIN_PROB:
        for kind, pattern in INTENT_RULES:
            if pattern.search(intent):
                return kind
        return "question"
    for kind, pattern in TEXT_RULES:
        if pattern.search(text):
            return kind
    return "question"
