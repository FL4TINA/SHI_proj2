"""[분석] 탐색적 데이터 분석(EDA): 발표·보고서용 그림과 표. verifier.py까지 실행한 뒤에 돌린다.
같은 내용을 EDA.ipynb에서 단계별로 볼 수 있다 (run_eda.bat).

  1. 업종별 고객 발화 수
  2. 인텐트 분포 (상위 20 + 누적 비율 — 긴 꼬리)
  3. 반복 정도: 같은 문장이 몇 번 나오나, 업종별 '2회 이상 나온 발화' 비율 → 캐시가 통할 여지
  4. 길이 분포: 고객 발화 vs 가게 답장
  5. 답장에 주문별 사실(날짜·가격·수량…)이 든 비율 → 답장을 그대로 저장하면 안 되고 {칸} 틀로 저장해야 하는 이유
  6. 라벨 잡음: 같은 문장에 서로 다른 인텐트가 붙는 비율 (원래 라벨 vs 정리한 라벨)
  7. 1단계 유사도 분포: 같은 질문 vs 다른 질문 (test) → 유사도만으로는 못 가르는 구간 → 2단계 판정이 필요한 이유
  8. 업종별 적중률 (test, LightGBM 판정)
변수 설명표: reports/eda/variables.csv

실행: chat_cache/.venv/Scripts/python.exe chat_cache/eda.py
"""
import hashlib

import matplotlib
import numpy as np
import pandas as pd

from prepare import SHOP_ENTITIES
from semantic_cache import DATA, REPORTS, load_shop

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

plt.rcParams["font.family"] = "Malgun Gothic"
plt.rcParams["axes.unicode_minus"] = False
OUT = REPORTS / "eda"
OUT.mkdir(parents=True, exist_ok=True)
BLUE, ORANGE, GREEN, GRAY = "#2a78d6", "#eb6834", "#1baf7a", "#9aa0a6"
def lgbm_threshold():
    """verifier.py가 val에서 고른 LightGBM 확률 기준값."""
    r = pd.read_csv(REPORTS / "intent_clean" / "verifier_results.csv", encoding="utf-8-sig")
    return float(r.loc[r["방식"].str.contains("LightGBM"), "기준값(val)"].iloc[0])


THRESHOLD = lgbm_threshold()

VARIABLES = [
    ("consult_id", "상담 식별자 (분할|업종|번호)", "원천", "학습/평가 분할 단위 — 같은 상담이 양쪽에 들어가지 않게 상담 단위로 나눔"),
    ("split", "AI-Hub 제공 구분 T(학습)/V(검증)", "원천", "V를 상담 단위 해시로 반씩 나눠 val(기준값·튜닝)/test(최종 보고)"),
    ("category", "업종 14종 (식품, 의류, 디지털가전 …)", "원천", "업종 일치 여부(same_category)를 특징으로 사용, 업종별 적중률 분석"),
    ("seq", "상담 안에서 발화 순서", "원천", "숫자가 아닌 행 1개 제거, 웹 시연에서 대화 순서 재생"),
    ("text", "고객 발화 (문의 문장)", "원천", "임베딩 입력. 빈 문장 제거, 앞뒤 공백 제거"),
    ("reply", "고객 발화 바로 뒤 가게 답장", "원천에서 짝지음", "다음 발화가 가게일 때만 연결 (고객 발화의 94.1%)"),
    ("intent", "인텐트 315종 (예: 배송_날짜_질문)", "원천", "정답 라벨의 원본 — 학습 특징으로는 쓰지 않음"),
    ("intent_clean", "인텐트 정리본 (정답 라벨)", "파생 (label_clean.py)", "같은 문장에 함께 붙는 인텐트 쌍(비율 ≥ 0.1) 38개 병합 — 라벨 잡음 완화"),
    ("sentiment", "감성 (긍정/중립/부정)", "원천", "사용하지 않음 (답장 추천과 무관)"),
    ("ent_가격 … ent_상품명", "개체명 9종 (가격·수량·크기·장소·조직·사람·시간·날짜·상품명)", "원천", "답장 안의 같은 값을 {가격} 같은 빈칸으로 바꾸는 데 사용"),
    ("reply_tmpl", "답장 틀 (사실을 {칸}으로 바꾼 답장)", "파생 (prepare.py)", "개체명 + 숫자 정규식으로 치환. 맞춤법은 fix_templates.py로 교정"),
    ("reply_has_fact", "답장에 주문별 사실이 들었는지", "파생", "군집 특징 fact_rate(사실 포함 비율)의 재료"),
    ("norm", "정규화 문장 (공백·문장부호 제거)", "파생", "중복 문장 묶기, 정확 일치 캐시(비교 기준)"),
]


def save(fig, name):
    fig.tight_layout()
    fig.savefig(OUT / name, dpi=150)
    plt.close(fig)


def main():
    df = load_shop("intent_clean")
    raw = pd.read_parquet(DATA / "shop_qa.parquet", columns=["text", "norm", "intent", "intent_clean"])
    summary = []

    # 1. 업종별 발화 수
    cat = df["category"].value_counts()
    fig, ax = plt.subplots(figsize=(7, 4.5))
    ax.barh(cat.index[::-1], cat.values[::-1] / 1000, color=BLUE)
    ax.set_xlabel("고객 발화 수 (천 건)")
    ax.set_title(f"업종별 고객 발화 수 (총 {len(df):,}건, 14개 업종)")
    ax.grid(axis="x", alpha=0.3)
    save(fig, "1_category.png")

    # 2. 인텐트 분포
    vc = df["intent"].value_counts()
    cum = vc.cumsum() / vc.sum()
    fig, axes = plt.subplots(1, 2, figsize=(12, 4.8))
    top = vc.head(20)[::-1]
    axes[0].barh(top.index, top.values / 1000, color=BLUE)
    axes[0].set_xlabel("발화 수 (천 건)")
    axes[0].set_title("인텐트 상위 20")
    axes[0].grid(axis="x", alpha=0.3)
    axes[1].plot(np.arange(1, len(cum) + 1), cum.values * 100, color=BLUE, lw=2)
    for n in (10, 50):
        axes[1].scatter(n, cum.iloc[n - 1] * 100, color=ORANGE, zorder=3)
        axes[1].annotate(f"상위 {n}개 = {cum.iloc[n - 1]:.0%}", (n, cum.iloc[n - 1] * 100), xytext=(n + 15, cum.iloc[n - 1] * 100 - 8))
    axes[1].set_xlabel("인텐트 순위")
    axes[1].set_ylabel("누적 비율 (%)")
    axes[1].set_title(f"인텐트 누적 분포 (정리 후 {len(vc)}종)")
    axes[1].grid(alpha=0.3)
    save(fig, "2_intent.png")
    summary.append(f"인텐트(정리 후) {len(vc)}종, 상위 10개 {cum.iloc[9]:.1%}, 상위 50개 {cum.iloc[49]:.1%}")

    # 3. 반복 정도
    cnt = df.groupby("norm")["norm"].transform("size")
    df["rep2"] = cnt >= 2
    bins = [1, 2, 5, 20, 100, 10**9]
    names = ["1회", "2–4회", "5–19회", "20–99회", "100회 이상"]
    share = pd.cut(cnt, bins=bins, right=False, labels=names).value_counts().reindex(names) / len(df)
    by_cat = df.groupby("category")["rep2"].mean().sort_values()
    fig, axes = plt.subplots(1, 2, figsize=(12, 4.5))
    axes[0].bar(names, share.values * 100, color=[GRAY, BLUE, BLUE, BLUE, BLUE])
    for i, v in enumerate(share.values):
        axes[0].text(i, v * 100 + 1, f"{v:.1%}", ha="center")
    axes[0].set_ylabel("전체 발화 중 비율 (%)")
    axes[0].set_title("같은 문장(정규화)이 몇 번 나오는가")
    axes[1].barh(by_cat.index, by_cat.values * 100, color=BLUE)
    axes[1].set_xlabel("2회 이상 나온 문장의 비율 (%)")
    axes[1].set_title("업종별 '똑같은 문의' 비율 — 정확 일치 캐시의 한계")
    for ax in axes:
        ax.grid(axis="y" if ax is axes[0] else "x", alpha=0.3)
    save(fig, "3_repetition.png")
    summary.append(f"정확히 같은 문장이 2회 이상 나오는 발화 {df['rep2'].mean():.1%} — 나머지는 표현이 달라 의미 기반(임베딩) 비교가 필요")

    # 4. 길이 분포
    lq = df["text"].str.len()
    lr = df.loc[df["reply"] != "", "reply"].str.len()
    fig, ax = plt.subplots(figsize=(7, 4.2))
    ax.hist(lq.clip(upper=150), bins=60, alpha=0.7, color=BLUE, label=f"고객 발화 (중앙값 {lq.median():.0f}자)", density=True)
    ax.hist(lr.clip(upper=150), bins=60, alpha=0.6, color=ORANGE, label=f"가게 답장 (중앙값 {lr.median():.0f}자)", density=True)
    ax.set_xlabel("글자 수 (150자 이상은 150)")
    ax.set_ylabel("비율")
    ax.set_title("문장 길이 분포")
    ax.legend()
    save(fig, "4_length.png")
    summary.append(f"고객 발화 중앙값 {lq.median():.0f}자, 가게 답장 중앙값 {lr.median():.0f}자")

    # 5. 답장 속 주문별 사실
    has = df[df["reply"] != ""]
    ent_rate = pd.Series({e: (has[f"ent_{e}"] != "").mean() for e in SHOP_ENTITIES}).sort_values()
    fact_cat = has.groupby("category")["reply_has_fact"].mean().sort_values()
    fig, axes = plt.subplots(1, 2, figsize=(12, 4.5))
    axes[0].barh(fact_cat.index, fact_cat.values * 100, color=ORANGE)
    axes[0].axvline(has["reply_has_fact"].mean() * 100, color="#555", ls="--", lw=1)
    axes[0].set_xlabel("답장에 날짜·가격·수량 등 사실이 든 비율 (%)")
    axes[0].set_title(f"업종별 '그대로 재사용하면 틀리는' 답장 (전체 {has['reply_has_fact'].mean():.1%})")
    axes[1].barh(ent_rate.index, ent_rate.values * 100, color=BLUE)
    axes[1].set_xlabel("고객 발화에 해당 개체가 든 비율 (%)")
    axes[1].set_title("개체명 종류별 등장 비율")
    for ax in axes:
        ax.grid(axis="x", alpha=0.3)
    save(fig, "5_facts.png")
    summary.append(f"답장의 {has['reply_has_fact'].mean():.1%}에 주문별 사실 → 답장 틀({{칸}})로 저장")

    # 6. 라벨 잡음: 5회 이상 나온 문장 중 인텐트가 2종 이상 붙은 문장
    rows = []
    for col, name in [("intent", "원래 라벨"), ("intent_clean", "정리한 라벨")]:
        g = raw.groupby("norm")[col].agg(["size", "nunique"])
        g = g[g["size"] >= 5]
        top_share = raw[raw["norm"].isin(g.index)].groupby("norm")[col].agg(lambda s: s.value_counts(normalize=True).iloc[0])
        rows.append({"라벨": name, "5회 이상 나온 문장 수": len(g), "인텐트 2종 이상 붙은 비율": (g["nunique"] > 1).mean(),
                     "같은 문장 안 최다 인텐트 비율(평균)": top_share.mean()})
    noise = pd.DataFrame(rows)
    noise.to_csv(OUT / "6_label_noise.csv", index=False, encoding="utf-8-sig")
    fig, ax = plt.subplots(figsize=(6, 4))
    ax.bar(noise["라벨"], noise["인텐트 2종 이상 붙은 비율"] * 100, color=[GRAY, BLUE])
    for i, v in enumerate(noise["인텐트 2종 이상 붙은 비율"]):
        ax.text(i, v * 100 + 1, f"{v:.1%}", ha="center")
    ax.set_ylabel("비율 (%)")
    ax.set_title("똑같은 문장(5회 이상)에 서로 다른 인텐트가 붙은 비율")
    ax.grid(axis="y", alpha=0.3)
    save(fig, "6_label_noise.png")
    summary.append("라벨 잡음: " + "; ".join(f"{r['라벨']} {r['인텐트 2종 이상 붙은 비율']:.1%}" for r in rows))

    # 7·8. test 유사도 분포와 업종별 적중률 (verifier.py 결과)
    scored = pd.read_parquet(REPORTS / "intent_clean" / "test_scored.parquet")
    v = df[df["split"] == "V"].reset_index(drop=True)
    test = v[v["consult_id"].map(lambda x: int(hashlib.md5(x.encode()).hexdigest(), 16) % 2) == 1].reset_index(drop=True)
    assert (scored["text"].to_numpy() == test["text"].to_numpy()).all()
    fig, ax = plt.subplots(figsize=(7, 4.2))
    b = np.linspace(0.4, 1.0, 61)
    ax.hist(scored.loc[scored["y"] == 1, "sim"], bins=b, alpha=0.7, color=GREEN, label="같은 질문 (인텐트 일치)", density=True)
    ax.hist(scored.loc[scored["y"] == 0, "sim"], bins=b, alpha=0.6, color=ORANGE, label="다른 질문", density=True)
    ax.axvline(0.65, color="#555", ls=":", lw=1.2)
    ax.text(0.655, ax.get_ylim()[1] * 0.9, "원문 기준값 0.65", fontsize=9)
    ax.axvline(0.80, color="#555", ls="--", lw=1.2)
    ax.text(0.805, ax.get_ylim()[1] * 0.8, "1단계 후보 0.8", fontsize=9)
    ax.set_xlabel("가장 가까운 캐시 대표 문의와의 코사인 유사도")
    ax.set_ylabel("비율")
    ax.set_title("유사도만으로는 같은/다른 질문이 겹친다 (test)")
    ax.legend()
    save(fig, "7_similarity.png")
    hi = scored[scored["sim"] >= 0.9]
    summary.append(f"유사도 0.9 이상인데도 다른 질문인 비율 {1 - hi['y'].mean():.1%} (test {len(hi):,}건)")

    hit = scored["keep"] & (scored["p"] >= THRESHOLD)
    rate = pd.DataFrame({"적중률": hit.groupby(test["category"]).mean(),
                         "정확도(라벨)": scored["y"][hit].groupby(test["category"][hit]).mean(),
                         "test 문의 수": test["category"].value_counts()}).sort_values("적중률")
    rate.to_csv(OUT / "8_category_hit.csv", encoding="utf-8-sig")
    fig, ax = plt.subplots(figsize=(7, 4.8))
    ax.barh(rate.index, rate["적중률"] * 100, color=BLUE)
    ax.axvline(hit.mean() * 100, color="#555", ls="--", lw=1)
    ax.text(hit.mean() * 100 + 0.3, 0, f"전체 {hit.mean():.1%}", fontsize=9)
    ax.set_xlabel("캐시로 처리한 문의 비율 (%)")
    ax.set_title(f"업종별 적중률 (test, LightGBM 판정 ≥ {THRESHOLD:.2f})")
    ax.grid(axis="x", alpha=0.3)
    save(fig, "8_category_hit.png")
    summary.append(f"업종별 적중률 최고 {rate['적중률'].idxmax()} {rate['적중률'].max():.1%}, 최저 {rate['적중률'].idxmin()} {rate['적중률'].min():.1%}")

    pd.DataFrame(VARIABLES, columns=["변수", "의미", "출처", "처리·사용"]).to_csv(OUT / "variables.csv", index=False, encoding="utf-8-sig")
    (OUT / "summary.txt").write_text("\n".join(summary), encoding="utf-8")
    print("\n".join(summary))
    print(f"저장: {OUT}")


if __name__ == "__main__":
    main()
