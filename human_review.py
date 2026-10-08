"""[분석] 사람 판정: 추천 답장이 실제로 쓸 만한지 팀원이 직접 판정하고, 그 결과로 '사람 기준 정밀도'를 계산한다.

라벨(인텐트 일치) 기준 정밀도는 라벨 잡음 때문에 실제와 다를 수 있다. 그래서 test의 추천 표본을 사람이 판정한다.

  make     test에서 표본을 뽑아 검토자 4명(A~D)용 시트를 만든다.
           - AI 판정(LightGBM, 서비스 방식) 추천 120건 + 원문 방식(유사도 0.65) 추천 60건
           - 한 건을 2명이 따로 판정한다 (A·B가 앞 절반, C·D가 뒤 절반) → 판정자 간 일치도(Cohen's kappa)
           - 어느 방식의 추천인지, 모델 확률·유사도는 시트에 넣지 않는다 (판정 편향 방지)
  analyze  채워진 시트를 모아 방식별 사람 기준 정밀도(Wilson 95% 신뢰구간)와 일치도를 계산한다.

실행: chat_cache/.venv/Scripts/python.exe chat_cache/human_review.py make|analyze
출력: reports/human_review/ (검토_A~D.csv, 판정_가이드.md, _key.csv, 결과.csv)
"""
import hashlib
import sys

import numpy as np
import pandas as pd

from semantic_cache import DATA, REPORTS, SEED, load_shop

OUT = REPORTS / "human_review"
N_AI, N_SIM, SIM_THR = 120, 60, 0.65
RATERS = {"A": 0, "B": 0, "C": 1, "D": 1}  # 검토자 → 맡는 절반
VALID = {"O", "X"}


def lgbm_threshold():
    r = pd.read_csv(REPORTS / "intent_clean" / "verifier_results.csv", encoding="utf-8-sig")
    return float(r.loc[r["방식"].str.contains("LightGBM"), "기준값(val)"].iloc[0])


def wilson(k, n, z=1.96):
    if n == 0:
        return np.nan, np.nan, np.nan
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * np.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return p, c - h, c + h


def kappa(a, b):
    a, b = np.asarray(a), np.asarray(b)
    po = (a == b).mean()
    pe = sum((a == v).mean() * (b == v).mean() for v in ("O", "X"))
    return (po - pe) / (1 - pe) if pe < 1 else np.nan


def make():
    OUT.mkdir(parents=True, exist_ok=True)
    df = load_shop("intent_clean")
    v = df[df["split"] == "V"].reset_index(drop=True)
    test = v[v["consult_id"].map(lambda x: int(hashlib.md5(x.encode()).hexdigest(), 16) % 2) == 1].reset_index(drop=True)
    s = pd.read_parquet(REPORTS / "intent_clean" / "test_scored.parquet")
    assert (s["text"].to_numpy() == test["text"].to_numpy()).all()
    cache = pd.read_parquet(DATA / "cache_intent_clean.parquet").drop_duplicates("rep_text").set_index("rep_text")
    thr = lgbm_threshold()
    ai = np.flatnonzero(s["keep"].to_numpy() & (s["p"].to_numpy() >= thr))
    sim = np.flatnonzero(s["sim"].to_numpy() >= SIM_THR)
    rng = np.random.default_rng(SEED)
    ai_pick = set(rng.choice(ai, N_AI, replace=False))
    sim_pick = set(rng.choice(sim, N_SIM, replace=False))
    idx = np.array(sorted(ai_pick | sim_pick))
    rep = s["rep_text"].to_numpy()[idx]
    key = pd.DataFrame({
        "번호": 0, "test_idx": idx, "AI표본": [i in ai_pick for i in idx], "유사도표본": [i in sim_pick for i in idx],
        "AI추천": s["keep"].to_numpy()[idx] & (s["p"].to_numpy()[idx] >= thr), "유사도": s["sim"].to_numpy()[idx].round(3),
        "확률": s["p"].to_numpy()[idx].round(3), "라벨일치": s["y"].to_numpy()[idx],
        "업종": test["category"].to_numpy()[idx], "고객 문의": test["text"].to_numpy()[idx], "매칭된 대표 문의": rep,
        "추천 답장 1": cache.loc[rep, "reply1"].to_numpy(), "추천 답장 2": cache.loc[rep, "reply2"].to_numpy(),
        "실제 점원 답장": test["reply"].to_numpy()[idx],
    })
    key = key.sample(frac=1, random_state=SEED).reset_index(drop=True)
    key["번호"] = np.arange(1, len(key) + 1)
    key["절반"] = (key.index >= len(key) // 2).astype(int)
    key.to_csv(OUT / "_key.csv", index=False, encoding="utf-8-sig")
    cols = ["번호", "업종", "고객 문의", "매칭된 대표 문의", "추천 답장 1", "추천 답장 2", "실제 점원 답장"]
    for r, half in RATERS.items():
        sheet = key[key["절반"] == half][cols].sample(frac=1, random_state=SEED + ord(r)).assign(판정="", 메모="")
        sheet.to_csv(OUT / f"검토_{r}.csv", index=False, encoding="utf-8-sig")
    (OUT / "판정_가이드.md").write_text(GUIDE.format(n=len(key) // 2, thr=thr), encoding="utf-8")
    print(f"표본 {len(key)}건 (AI 판정 {len(ai_pick)}, 유사도 0.65 {len(sim_pick)}, 겹침 {len(ai_pick & sim_pick)}) → {OUT}")
    print(f"검토자 1인당 {len(key) // 2}건, 각 건은 2명이 판정")


def read_sheet(f):
    """엑셀에서 저장하면 'CSV UTF-8'이 아니라 ANSI(cp949)로 바뀌는 경우가 있어 둘 다 읽는다."""
    for enc in ("utf-8-sig", "cp949"):
        try:
            return pd.read_csv(f, encoding=enc, dtype=str).fillna("")
        except UnicodeDecodeError:
            continue
    raise ValueError(f"{f.name}: 인코딩을 알 수 없음 (CSV UTF-8로 다시 저장해 주세요)")


def analyze():
    key = pd.read_csv(OUT / "_key.csv", encoding="utf-8-sig")
    marks = {}
    for r in RATERS:
        f = OUT / f"검토_{r}.csv"
        if f.exists():
            d = read_sheet(f)
            marks[r] = d.set_index(d["번호"].astype(int))["판정"].str.strip().str.upper()
    for r, m in marks.items():
        print(f"검토자 {r}: 판정 {m.isin(VALID).sum()}/{len(m)}건")
    rows = []
    for _, k in key.iterrows():
        pair = [r for r, h in RATERS.items() if h == k["절반"] and r in marks]
        js = [marks[r].get(k["번호"], "") for r in pair]
        js = [j for j in js if j in VALID]
        if not js:
            cons = ""
        elif len(set(js)) == 1:
            cons = js[0]
        else:
            cons = "불일치"
        rows.append(cons)
    key["합의"] = rows
    key.to_csv(OUT / "결과.csv", index=False, encoding="utf-8-sig")

    print("\n[방식별 사람 기준 정밀도] O = 추천 답장(빈칸을 채운다고 가정)이 이 문의에 쓸 만함")
    res = []
    for name, col in [(f"AI 판정 (LightGBM ≥ {lgbm_threshold():.2f})", "AI표본"), (f"유사도만 (≥ {SIM_THR})", "유사도표본")]:
        d = key[key[col] & key["합의"].isin(["O", "X", "불일치"])]
        n = len(d)
        k_strict = (d["합의"] == "O").sum()                       # 불일치는 X로
        k_lenient = d["합의"].isin(["O", "불일치"]).sum()        # 불일치는 O로
        p, lo, hi = wilson(k_strict, n)
        p2, lo2, hi2 = wilson(k_lenient, n)
        lab = d["라벨일치"].mean() if n else np.nan
        res.append({"방식": name, "판정 건수": n, "합의 O": int(k_strict), "불일치": int((d["합의"] == "불일치").sum()),
                    "정밀도(엄격)": p, "95% CI(엄격)": f"{lo:.1%}~{hi:.1%}" if n else "", "정밀도(관대)": p2,
                    "95% CI(관대)": f"{lo2:.1%}~{hi2:.1%}" if n else "", "라벨 기준 정밀도(같은 표본)": lab})
    out = pd.DataFrame(res)
    out.to_csv(OUT / "정밀도.csv", index=False, encoding="utf-8-sig")
    show = out.copy()
    for c in ["정밀도(엄격)", "정밀도(관대)", "라벨 기준 정밀도(같은 표본)"]:
        show[c] = (show[c] * 100).round(1)
    print(show.to_string(index=False))

    print("\n[판정자 간 일치도] Cohen's kappa (0.6 이상이면 상당히 일치, 0.8 이상이면 거의 일치)")
    for a, b in [("A", "B"), ("C", "D")]:
        if a in marks and b in marks:
            both = marks[a].index.intersection(marks[b].index)
            x, y = marks[a][both], marks[b][both]
            ok = x.isin(VALID) & y.isin(VALID)
            if not ok.any():
                print(f"  {a}–{b}: 두 사람 모두 판정한 건이 아직 없음")
                continue
            print(f"  {a}–{b}: {ok.sum()}건, 단순 일치 {(x[ok] == y[ok]).mean():.1%}, kappa {kappa(x[ok], y[ok]):.2f}")
    print(f"\n저장: {OUT / '결과.csv'}, {OUT / '정밀도.csv'} — '불일치' 건은 두 사람이 함께 보고 정해 주세요")


GUIDE = """# 사람 판정 가이드

**목적**: 답장도우미가 추천한 답장이 실제로 쓸 만한지 사람이 판정해, 발표할 "사람 기준 정밀도"를 구한다.

## 내 할 일
1. `검토_A.csv` ~ `검토_D.csv` 중 내 파일을 엑셀로 연다 (1인당 {n}건, 약 40~60분).
2. 행마다 **판정** 칸에 `O` 또는 `X`를 적는다. 정말 모르겠으면 `?`. 이유가 있으면 **메모**에 짧게.
3. 저장할 때 **CSV UTF-8** 형식을 유지한다 (한글 깨짐 방지).

## 판정 기준
**고객 문의**에 대해 **추천 답장 1 또는 2** 중 하나라도, 빈칸({{날짜}}, {{가격}} 등)을 알맞게 채운다고 가정했을 때 **사장님이 그대로 보내도 되는 답**이면 `O`.

| 판정 | 예 |
|---|---|
| O | 문의 "언제 배송되나요?" → 추천 "{{날짜}} 출고 예정입니다." |
| O | 문의 "세탁기 돌려도 되나요?" → 추천 "손세탁을 권장드립니다." (가게 정책이 다를 수는 있어도 질문에 맞는 답) |
| X | 문의 "언제 **도착**하나요?" → 추천 "오늘 **발송**됩니다." (묻는 것이 다름) |
| X | 문의 "왜 이렇게 비싸요?" → 추천 "{{가격}}입니다." (이유를 물었는데 가격을 답함) |
| X | 추천 답장이 손님 말투이거나 뜻이 통하지 않음 |

- **실제 점원 답장**은 참고용이다. 추천 답장이 실제 답과 달라도, 문의에 맞는 답이면 O다.
- **매칭된 대표 문의**는 시스템이 "같은 질문"으로 본 문장이다. 판단은 추천 답장 기준으로 한다.
- 이 표본이 어느 방식의 추천인지는 일부러 숨겨 두었다. 추측하지 말고 문장만 보고 판정한다.

## 다 끝나면
파일을 원래 이름 그대로 `reports/human_review/`에 두고 알려 주면 `human_review.py analyze`로 결과를 계산한다.
(참고: 서비스 기준값 {thr:.2f}, 판정 결과는 판정자 2명이 다르면 '불일치'로 표시되니 둘이 함께 보고 정한다.)
"""


if __name__ == "__main__":
    {"make": make, "analyze": analyze}[sys.argv[1] if len(sys.argv) > 1 else "make"]()
