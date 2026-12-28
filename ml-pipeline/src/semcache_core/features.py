"""문의와 캐시의 대표 문의를 비교해 LightGBM의 판단 재료 11개를 만드는 곳.
FEATURES는 재료 이름과 순서이며, 학습과 예측에서 이 순서가 같아야 한다.
의도 일치 정답 y는 FEATURES에 포함하지 않는다."""
import re
import numpy as np
import pandas as pd

# 비교할 표현을 시점·의문·배송·처리·제품·부정의 6개 그룹으로 정한다.
WORD_GROUPS = {
    "시점": ["오늘", "금일", "당일", "내일", "익일", "모레", "어제", "그저께", "이번주", "이번 주", "다음주", "다음 주",
           "주말", "평일", "월요일", "화요일", "수요일", "목요일", "금요일", "토요일", "일요일", "오전", "오후", "아침", "저녁", "방금", "지금"],
    "의문": ["언제", "어떻게", "얼마", "왜", "어디", "무슨", "어떤", "몇", "뭐", "누가", "가능"],
    "배송동작": ["발송", "출고", "배송", "도착", "받", "수령", "오나", "와요", "보내"],
    "처리": ["교환", "반품", "환불", "취소", "수거", "결제", "입금", "주문", "변경"],
    "제품": ["재고", "품절", "입고", "가격", "할인", "사이즈", "색상", "유통기한", "제조", "보관", "사용", "세탁", "맛"],
    "부정": ["안 ", "못", "없", "아직", "않"],
}


# 최신 ML 문서에서 val로 선정한 11개. 학습·서비스·모델 비교가 같은 순서를 쓴다.
FEATURES = ["sim", "sim_gap", "purity", "log_size", "consistency", "fact_rate",
            "len_q", "len_r", "배송동작_jacc", "처리_only_q", "제품_jacc"]


def grams(s, n):
    """입력: 문장 s와 잘라 볼 글자 수 n.
    처리: 공백을 지우고 n글자씩 겹쳐서 잘라 중복 없는 집합으로 만든다.
    출력: 글자 조각 집합. 예: 배송문의, n=2 → 배송·송문·문의.
    두 문장의 이런 조각이 많이 겹치면 표면 표현도 비슷하다는 판단 재료가 된다."""
    s = re.sub(r"\s+", "", s)
    return {s[i:i + n] for i in range(len(s) - n + 1)}


def words(s, group):
    """입력: 문장 s와 단어 그룹 이름 group.
    처리: WORD_GROUPS에 있는 표현 중 문장에 실제 들어 있는 것을 찾는다.
    출력: 발견한 표현의 집합. 예: 시점 그룹에서 오늘·내일 같은 말을 찾는다."""
    return {w for w in WORD_GROUPS[group] if w in s}


def features(q, s1, s2, c, cache):
    """문의와 캐시 대표 문의의 비교 재료 11개를 만든다.
    유사도 2개, 군집 품질 4개, 길이 2개, 단어 비교 3개다.
    len_r은 대표 질문 길이이며 답변 길이가 아니다. 의도 정답은 입력에 넣지 않는다.
    """
    rep = cache["rep_text"].to_numpy()[c]
    txt = q["text"].to_numpy()
    f = pd.DataFrame({"sim": s1, "sim_gap": s1 - s2})
    for col in ["purity", "consistency", "fact_rate"]:
        f[col] = cache[col].to_numpy()[c]
    f["log_size"] = np.log1p(cache["size"].to_numpy()[c])
    f["len_q"] = [len(t) for t in txt]
    f["len_r"] = [len(t) for t in rep]
    for group in ("배송동작", "제품"):
        wq, wr = [words(t, group) for t in txt], [words(t, group) for t in rep]
        f[f"{group}_jacc"] = [len(a & b) / len(a | b) if a | b else 1.0 for a, b in zip(wq, wr)]
    f["처리_only_q"] = [len(words(a, "처리") - words(b, "처리")) for a, b in zip(txt, rep)]
    return f[FEATURES]
