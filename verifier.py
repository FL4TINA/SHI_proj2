"""[실행 순서 4/5] 판정 모델 학습(지도 학습): 1단계(임베딩 유사도)가 넓게 받은 후보를 LightGBM이 "맞는 적중인지" 다시 판정한다.

입력: semantic_cache.py가 만든 캐시와 임베딩
출력: reports/intent_clean/verifier_lgbm.pkl (서비스에 쓰는 모델), verifier_results.csv (판정 기준값),
      test_scored.parquet (test 문의별 유사도·확률 — 웹·EDA·사람 판정이 읽음)
다음 단계: model_compare.py (보고용 비교 실험) 또는 run_web.bat (웹 실행)

- 1단계: 가장 가까운 캐시 대표 문의와의 코사인 유사도 ≥ S_MIN 이면 후보
- 2단계: 문의·대표 문의 쌍의 특징 → LightGBM → 적중 확률. 확률 기준값은 val에서 정확도 95% 이상 중 적중률 최대
- 정답 라벨: 문의 인텐트 = 캐시 군집 인텐트 (사람 기준 정밀도는 human_review.py로 따로 확인)
- 학습: 캐시 구성에 쓰지 않은 학습셋 문의 / 기준값: val / 평가: test

실행: chat_cache/.venv/Scripts/python.exe chat_cache/verifier.py
"""
import hashlib
import re

import joblib
import lightgbm as lgb
import numpy as np
import pandas as pd

from semantic_cache import DATA, SEED, TARGET_PRECISION, embed, label_paths, load_shop, pick, stable_order

S_MIN = 0.80               # 1단계 후보 하한 (이 밑으로는 2단계 없이 캐시 미스)
# 서비스 규칙 (2026-10-08): 글자·숫자가 2개 이하인 문의("네", "뭐죠?")는 앞 대화 없이는 뜻을 알 수 없어 추천하지 않는다.
# test에서 빠지는 추천은 6건(그중 3건만 맞음): 적중 18.975% → 18.970%, 정밀도 94.838% → 94.848%.
# 판정 모델의 학습·평가 수치에는 넣지 않고 서비스(server.py, app.py)에서만 적용한다.
MIN_CHARS = 3
N_TRAIN = 200_000
PURITY_BASELINE = 0.9      # 비교 기준: 군집 순도 거르기 + 유사도 기준값 (semantic_cache.py)

# 오적중 사례 점검에서 드러난 '한 단어 차이' (오늘/내일, 금일/금요일, 발송/도착, 언제/어떻게)
WORD_GROUPS = {
    "시점": ["오늘", "금일", "당일", "내일", "익일", "모레", "어제", "그저께", "이번주", "이번 주", "다음주", "다음 주",
           "주말", "평일", "월요일", "화요일", "수요일", "목요일", "금요일", "토요일", "일요일", "오전", "오후", "아침", "저녁", "방금", "지금"],
    "의문": ["언제", "어떻게", "얼마", "왜", "어디", "무슨", "어떤", "몇", "뭐", "누가", "가능"],
    "배송동작": ["발송", "출고", "배송", "도착", "받", "수령", "오나", "와요", "보내"],
    "처리": ["교환", "반품", "환불", "취소", "수거", "결제", "입금", "주문", "변경"],
    "제품": ["재고", "품절", "입고", "가격", "할인", "사이즈", "색상", "유통기한", "제조", "보관", "사용", "세탁", "맛"],
    "부정": ["안 ", "못", "없", "아직", "않"],
}
# 계산할 수 있는 피처 전부 (33개). 서비스 모델은 이 중 FEATURES만 쓴다 (feature_select.py로 고름)
ALL_FEATURES = (["sim", "sim_gap", "purity", "log_size", "consistency", "fact_rate", "same_category",
                 "len_q", "len_r", "len_diff", "char2_jacc", "char3_jacc", "digit_q", "digit_r", "digit_mismatch"]
                + [f"{g}_{k}" for g in WORD_GROUPS for k in ("jacc", "only_q", "only_r")])
# feature_select.py (2026-10-07): 중요도 낮은 것부터 하나씩 빼며 val 적중률이 시드 잡음(±0.04%p)의 2배 넘게 떨어지기 직전까지 줄인 11개.
# 33개 → 11개: val 19.80% → 19.77%, test 19.66% → 19.59% (사실상 같음). 근거: reports/feature_select/
# 10/8 재확인(응답 화자 오류 쌍 복구 후, 시드 5개 평균): 33개 val 19.23% / 11개 19.17% (허용 하한 19.13%), test 19.07% / 19.00%.
#   이 데이터로 다시 고르면 13개가 나오고 10개가 겹친다. 11개도 허용 범위 안이라 그대로 쓴다.
FEATURES = ["sim", "sim_gap", "purity", "log_size", "consistency", "fact_rate", "len_q", "len_r",
            "배송동작_jacc", "처리_only_q", "제품_jacc"]


def sample_train(df, build_texts):
    """판정 모델 학습용 문의: 캐시 구성에 쓰지 않은 학습셋 문의에서 ID 해시 순서로 N_TRAIN개 (다시 실행해도 같은 표본)."""
    train = df[(df["split"] == "T") & ~df["text"].isin(build_texts)]
    return train.loc[stable_order(train["qa_id"], "verifier").nsmallest(min(N_TRAIN, len(train))).index].reset_index(drop=True)


def too_short(text):
    """공백·문장부호를 뺀 글자 수가 MIN_CHARS 미만이면 True (추천하지 않음)."""
    return len(re.sub(r"[^0-9A-Za-z가-힣]", "", text)) < MIN_CHARS


def top2(Q, C):
    s1 = np.empty(len(Q), np.float32)
    s2 = np.empty(len(Q), np.float32)
    c1 = np.empty(len(Q), int)
    for a in range(0, len(Q), 20_000):
        S = Q[a:a + 20_000] @ C.T
        part = np.argpartition(-S, 1, axis=1)[:, :2]
        v = np.take_along_axis(S, part, 1)
        order = np.argsort(-v, 1)
        c1[a:a + 20_000] = np.take_along_axis(part, order, 1)[:, 0]
        v = np.take_along_axis(v, order, 1)
        s1[a:a + 20_000], s2[a:a + 20_000] = v[:, 0], v[:, 1]
    return s1, s2, c1


def grams(s, n):
    s = re.sub(r"\s+", "", s)
    return {s[i:i + n] for i in range(len(s) - n + 1)}


def words(s, group):
    return {w for w in WORD_GROUPS[group] if w in s}


def features(q, s1, s2, c, cache, cols=None):
    rep = cache["rep_text"].to_numpy()[c]
    txt = q["text"].to_numpy()
    f = pd.DataFrame({"sim": s1, "sim_gap": s1 - s2})
    for col in ["purity", "consistency", "fact_rate"]:
        f[col] = cache[col].to_numpy()[c]
    f["log_size"] = np.log1p(cache["size"].to_numpy()[c])
    f["same_category"] = (q["category"].to_numpy() == cache["category"].to_numpy()[c]).astype(int)
    lq, lr = np.array([len(t) for t in txt]), np.array([len(t) for t in rep])
    f["len_q"], f["len_r"], f["len_diff"] = lq, lr, np.abs(lq - lr)
    for n in (2, 3):
        f[f"char{n}_jacc"] = [len(a & b) / max(len(a | b), 1) for a, b in zip(map(lambda t: grams(t, n), txt), map(lambda t: grams(t, n), rep))]
    dq = np.array([bool(re.search(r"\d", t)) for t in txt])
    dr = np.array([bool(re.search(r"\d", t)) for t in rep])
    f["digit_q"], f["digit_r"], f["digit_mismatch"] = dq.astype(int), dr.astype(int), (dq != dr).astype(int)
    for g in WORD_GROUPS:
        wq, wr = [words(t, g) for t in txt], [words(t, g) for t in rep]
        f[f"{g}_jacc"] = [len(a & b) / len(a | b) if a | b else 1.0 for a, b in zip(wq, wr)]
        f[f"{g}_only_q"] = [len(a - b) for a, b in zip(wq, wr)]
        f[f"{g}_only_r"] = [len(b - a) for a, b in zip(wq, wr)]
    return f[cols if cols is not None else FEATURES]


def candidates(q, path, C, cache):
    s1, s2, c = top2(embed(q["text"], path), C)
    keep = s1 >= S_MIN
    y = (q["intent"].to_numpy() == cache["intent"].to_numpy()[c]).astype(int)
    return s1, s2, c, keep, y


def curve_from_scores(score, keep, y, n_total, grid):
    rows = []
    for t in grid:
        hit = keep & (score >= t)
        rows.append({"threshold": t, "hit_rate": hit.sum() / n_total, "precision": y[hit].mean() if hit.any() else np.nan})
    return pd.DataFrame(rows)


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--label", default="intent_clean", choices=["intent", "intent_clean", "intent_clean30"])
    label = ap.parse_args().label
    reports, cache_path, cache_emb_path = label_paths(label)  # semantic_cache.py --label 같은 값으로 먼저 실행
    df = load_shop(label)
    cache = pd.read_parquet(cache_path)
    C = np.load(cache_emb_path)
    build_texts = set(pd.read_parquet(DATA / "build_texts.parquet")["text"])

    train = sample_train(df, build_texts)
    v = df[df["split"] == "V"].reset_index(drop=True)
    half = v["consult_id"].map(lambda x: int(hashlib.md5(x.encode()).hexdigest(), 16) % 2)
    val, test = v[half == 0].reset_index(drop=True), v[half == 1].reset_index(drop=True)
    print(f"학습 {len(train):,} (캐시 구성 문장 제외), val {len(val):,}, test {len(test):,}")

    sets = {}
    for name, q, path in [("train", train, DATA / "emb_train_q.npz"), ("val", val, DATA / "emb_val.npz"), ("test", test, DATA / "emb_test.npz")]:
        s1, s2, c, keep, y = candidates(q, path, C, cache)
        X = features(q[keep].reset_index(drop=True), s1[keep], s2[keep], c[keep], cache)
        sets[name] = dict(q=q, s1=s1, c=c, keep=keep, y=y, X=X)
        print(f"  {name}: 1단계 후보(유사도≥{S_MIN}) {keep.mean():.1%}, 후보 중 인텐트 일치 {y[keep].mean():.1%}")

    tr, va, te = sets["train"], sets["val"], sets["test"]
    clf = lgb.LGBMClassifier(n_estimators=2000, learning_rate=0.05, num_leaves=63, min_child_samples=50,
                             subsample=0.8, subsample_freq=1, colsample_bytree=0.8, metric="average_precision",
                             random_state=SEED, verbose=-1)
    # 조기 종료는 학습셋 안에서 상담 단위로 떼어 둔 10%로 판단한다 (val은 기준값 고르기에만 쓴다)
    g = tr["q"]["consult_id"].map(lambda x: int(hashlib.md5(x.encode()).hexdigest(), 16) % 10).to_numpy()[tr["keep"]]
    yk = tr["y"][tr["keep"]]
    clf.fit(tr["X"][g != 0], yk[g != 0], eval_set=[(tr["X"][g == 0], yk[g == 0])],
            callbacks=[lgb.early_stopping(100, verbose=False)])
    joblib.dump(clf, reports / "verifier_lgbm.pkl")  # 프로토타입(app.py)에서 사용
    for d in (va, te):
        d["p"] = np.zeros(len(d["q"]))
        d["p"][d["keep"]] = clf.predict_proba(d["X"])[:, 1]
    # 사람 판정 표본용: test 문의별 1단계 유사도·LightGBM 확률·매칭된 캐시 항목
    pd.DataFrame({"text": te["q"]["text"], "intent_raw": te["q"]["intent_raw"] if "intent_raw" in te["q"] else te["q"]["intent"],
                  "label": te["q"]["intent"], "sim": te["s1"], "p": te["p"], "keep": te["keep"], "y": te["y"],
                  "rep_text": cache["rep_text"].to_numpy()[te["c"]], "rep_label": cache["intent"].to_numpy()[te["c"]],
                  "reply1": cache["reply1"].to_numpy()[te["c"]], "reply": te["q"]["reply"]}
                 ).to_parquet(reports / "test_scored.parquet", index=False)

    # 비교: 1단계만 (유사도 기준값), 1단계 + 군집 순도 거르기, 1단계 + LightGBM
    grid_s = np.round(np.arange(0.80, 1.001, 0.005), 3)
    grid_p = np.round(np.arange(0.0, 1.0001, 0.01), 2)
    rows, curves = [], {}
    for name, score_fn, grid in [
        ("1단계만 (유사도 기준값)", lambda d: d["s1"], grid_s),
        (f"1단계 + 군집 순도≥{PURITY_BASELINE}", lambda d: np.where(cache["purity"].to_numpy()[d["c"]] >= PURITY_BASELINE, d["s1"], -1), grid_s),
        ("1단계 + LightGBM 판정", lambda d: d["p"], grid_p),
    ]:
        cv = curve_from_scores(score_fn(va), va["keep"], va["y"], len(va["q"]), grid)
        ct = curve_from_scores(score_fn(te), te["keep"], te["y"], len(te["q"]), grid)
        curves[name] = ct
        p = pick(cv)
        if p is None:
            rows.append({"방식": name, "기준값(val)": "정확도 95% 불가"})
            continue
        at = ct[ct["threshold"] == p["threshold"]].iloc[0]
        rows.append({"방식": name, "기준값(val)": p["threshold"], "적중률(test)": at["hit_rate"], "정확도(test)": at["precision"]})
    res = pd.DataFrame(rows)
    res.to_csv(reports / "verifier_results.csv", index=False, encoding="utf-8-sig")
    pd.concat([c.assign(방식=n) for n, c in curves.items()]).to_csv(reports / "verifier_curves.csv", index=False, encoding="utf-8-sig")
    show = res.copy()
    for col in ["적중률(test)", "정확도(test)"]:
        show[col] = (pd.to_numeric(show[col], errors="coerce") * 100).round(1)
    print(f"\n[결과] 정확도 {TARGET_PRECISION:.0%} 이상을 지키는 기준값(val) → test")
    print(show.to_string(index=False))
    print(f"\nLightGBM 트리 {clf.best_iteration_}개, 특징 중요도(gain 상위 12):")
    imp = pd.Series(clf.booster_.feature_importance("gain"), index=FEATURES)
    print("  " + ", ".join(f"{k} {v:.2f}" for k, v in (imp / imp.sum()).sort_values(ascending=False).head(12).items()))

    # LightGBM이 걸러낸 '유사도는 높은' 후보 예시
    p_thr = res.loc[res["방식"] == "1단계 + LightGBM 판정", "기준값(val)"].iloc[0]
    if not isinstance(p_thr, str):
        m = te["keep"] & (te["s1"] >= 0.93) & (te["p"] < p_thr)
        print("\n[유사도 0.93 이상인데 LightGBM이 거른 후보 12개]")
        for j in np.flatnonzero(m)[:12]:
            ok = "인텐트 일치" if te["y"][j] else "인텐트 불일치"
            print(f"  유사도 {te['s1'][j]:.3f} p={te['p'][j]:.2f} ({ok}) {te['q']['text'].iat[j]}  ↔  {cache['rep_text'].iat[te['c'][j]]}")


if __name__ == "__main__":
    main()
