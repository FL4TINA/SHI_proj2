"""문의와 캐시의 대표 문의를 비교해 LightGBM의 판단 재료 33개를 만드는 곳.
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


# 기본 재료 15개 + 단어 그룹 6개 × 재료 3개 = 총 33개. 이 이름 순서로 학습·예측한다.
FEATURES = (["sim", "sim_gap", "purity", "log_size", "consistency", "fact_rate", "same_category",
             "len_q", "len_r", "len_diff", "char2_jacc", "char3_jacc", "digit_q", "digit_r", "digit_mismatch"]
            + [f"{g}_{k}" for g in WORD_GROUPS for k in ("jacc", "only_q", "only_r")])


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
    """입력: 새 문의 표 q, 1등·2등 유사도 s1/s2, 1등 캐시 행 번호 c, 캐시 표.
    처리: 새 문의와 캐시의 대표 문의를 비교하고 아래 판단 재료를 만든다.
    유사도·점수 차이, 군집 순도·크기·답변 일관성, 카테고리 일치,
    문장 길이·글자 조각 겹침, 숫자 존재 여부, 단어 그룹별 표현 겹침 등을 계산한다.
    출력: FEATURES 순서로 맞춘 숫자 표. 한 문의마다 33개 값이 생긴다.
    len_r의 상대 문장은 대표 문의 rep_text다. 가게 답변 길이가 아니다.
    Jaccard는 공통 표현 개수 / 양쪽 표현을 합친 개수다. 단어가 모두 없을 때의 규칙은 코드에 있다.
    숫자 특징은 숫자가 있는지 비교하며 실제 숫자 값이 같은지를 검사하지는 않는다."""
    rep = cache["rep_text"].to_numpy()[c]
    txt = q["text"].to_numpy()
    f = pd.DataFrame({"sim": s1, "sim_gap": s1 - s2})
    for col in ["purity", "consistency", "fact_rate"]:
        f[col] = cache[col].to_numpy()[c]
    f["log_size"] = np.log1p(cache["size"].to_numpy()[c])
    # 업종 일치는 입력 특징이고, 문의 의도 정답 자체는 여기서 사용하지 않는다.
    f["same_category"] = (q["category"].to_numpy() == cache["category"].to_numpy()[c]).astype(int)
    lq, lr = np.array([len(t) for t in txt]), np.array([len(t) for t in rep])
    f["len_q"], f["len_r"], f["len_diff"] = lq, lr, np.abs(lq - lr)
    for n in (2, 3):
        f[f"char{n}_jacc"] = [len(a & b) / max(len(a | b), 1) for a, b in zip(map(lambda t: grams(t, n), txt), map(lambda t: grams(t, n), rep))]
    # 숫자의 값이 아니라 숫자가 있는지 여부를 비교한다.
    dq = np.array([bool(re.search(r"\d", t)) for t in txt])
    dr = np.array([bool(re.search(r"\d", t)) for t in rep])
    f["digit_q"], f["digit_r"], f["digit_mismatch"] = dq.astype(int), dr.astype(int), (dq != dr).astype(int)
    for g in WORD_GROUPS:
        wq, wr = [words(t, g) for t in txt], [words(t, g) for t in rep]
        f[f"{g}_jacc"] = [len(a & b) / len(a | b) if a | b else 1.0 for a, b in zip(wq, wr)]
        f[f"{g}_only_q"] = [len(a - b) for a, b in zip(wq, wr)]
        f[f"{g}_only_r"] = [len(b - a) for a, b in zip(wq, wr)]
    return f[FEATURES]
