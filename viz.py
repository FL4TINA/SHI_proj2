"""[분석] 발표용 추가 시각화: 데이터 정제 과정, 모델 성능, 캐시 구조. eda.py가 데이터 자체를 보여 준다면 이 파일은 과정과 결과를 보여 준다.
verifier.py, model_compare.py까지 실행한 뒤에 돌린다.

  9. 데이터 정제 깔때기: 원천 발화 534만 → 최종 232만 쌍 (단계별로 뺀 이유)
 10. 적중률-정밀도 곡선: 유사도만 vs 군집 순도 거르기 vs LightGBM (정밀도 95% 선)
 11. 문의 100건이 어떻게 처리되나: 캐시 없음 / 당근 방식 / 서비스 방식
 12. LightGBM 확률 분포: 같은 질문 vs 다른 질문 (eda 7번 유사도 분포와 비교)
 13. ROC·PR 곡선: 유사도만 vs LightGBM (1단계 후보 안에서)
 14. 오차 행렬 (서비스 LightGBM, test 후보)
 15. 모델 비교와 피처 묶음 제거 실험
 16. DBSCAN 설정 탐색 (eps·min_samples별 군집 포함 비율·순도)
 17. PCA 설명 분산: 몇 차원으로 줄여도 되나
 18. 캐시 지도: 캐시 대표 문의를 2차원에 펼친 그림 (인텐트 대분류별 색)
 19. 군집 크기·순도 분포

실행: chat_cache/.venv/Scripts/python.exe chat_cache/viz.py
출력: reports/viz/
"""
import matplotlib
import numpy as np
import pandas as pd
from sklearn.decomposition import PCA
from sklearn.metrics import auc, precision_recall_curve, roc_curve

from semantic_cache import DATA, REPORTS

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

plt.rcParams["font.family"] = "Malgun Gothic"
plt.rcParams["axes.unicode_minus"] = False
BLUE, ORANGE, GREEN, GRAY, RED = "#2a78d6", "#eb6834", "#1baf7a", "#9aa0a6", "#d64545"
REP = REPORTS / "intent_clean"
OUT = REPORTS / "viz"
OUT.mkdir(parents=True, exist_ok=True)
SIM_ORIG, S_MIN, TARGET = 0.65, 0.80, 0.95


def threshold():
    r = pd.read_csv(REP / "verifier_results.csv", encoding="utf-8-sig")
    return float(r.loc[r["방식"].str.contains("LightGBM"), "기준값(val)"].iloc[0])


def save(fig, name):
    fig.tight_layout()
    fig.savefig(OUT / name, dpi=150)
    plt.close(fig)
    print("  저장:", name)


def grid(ax, axis="both"):
    ax.grid(alpha=0.3, axis=axis)
    ax.set_axisbelow(True)


# ---------------------------------------------------------------- 9. 데이터 정제 깔때기
def fig_funnel():
    q = pd.read_csv(REPORTS / "data_quality_shop.csv", encoding="utf-8-sig").set_index("항목")["개수"]
    get = lambda prefix: int(q[[i for i in q.index if i.startswith(prefix)][0]])  # noqa: E731
    steps = [("원천 발화 (행)", get("원천 행"), ""),
             ("질의응답셋 (상담번호+QA번호)", get("질의응답셋 전체"), "질문 묶음 + 응답 묶음이 셋 1개"),
             ("질문 묶음 + 응답 묶음 쌍", get("질문 묶음 + 응답 묶음 쌍"), "응답·질문 누락 제외, Q-Q-A·Q-A-A는 문장을 이어 붙임"),
             ("고객 질문 → 점원 답장", get("사용한"),
              f"점원 질문·화자 섞임·순서 불명 제외, 응답 화자 오표시 {get('질문·응답 모두 고객') / 1e4:.1f}만 쌍은 살림"),
             ("최종 (완전 중복 제거)", get("최종"), f"복사된 상담 제외 (그중 누수 {get('  └ 그중 검증셋'):,}행)")]
    fig, ax = plt.subplots(figsize=(10, 4.2))
    names = [s[0] for s in steps][::-1]
    vals = np.array([s[1] for s in steps][::-1]) / 1e4
    cols = [GREEN] + [BLUE] * (len(steps) - 2) + [GRAY]
    ax.barh(names, vals, color=cols)
    for i, (n, v, why) in enumerate(steps[::-1]):
        ax.text(v / 1e4 + 5, i, f"{v / 1e4:,.1f}만" + (f"  ← {why}" if why else ""), va="center", fontsize=9.5)
    ax.set_xlim(0, vals.max() * 1.75)
    ax.set_xlabel("개수 (만)")
    ax.set_title(f"데이터 정제 과정: 원천 발화 {steps[0][1] / 1e4:,.0f}만 개 → 학습에 쓴 질문·답장 {steps[-1][1] / 1e4:,.1f}만 쌍")
    grid(ax, "x")
    save(fig, "9_data_funnel.png")


# ---------------------------------------------------------------- 10. 적중률-정밀도 곡선
def fig_tradeoff(s, thr):
    sim_only = pd.read_csv(REP / "curves.csv", encoding="utf-8-sig")
    sim_only = sim_only[sim_only["방식"] == "시맨틱 캐시"]
    v = pd.read_csv(REP / "verifier_curves.csv", encoding="utf-8-sig")
    fig, ax = plt.subplots(figsize=(8.5, 5.2))
    ax.plot(sim_only["hit_rate"] * 100, sim_only["precision"] * 100, color=GRAY, lw=2, label="유사도만 (당근 방식)")
    for name, col, lab in [("1단계 + 군집 순도≥0.9", ORANGE, "유사도 + 군집 순도 ≥ 0.9"), ("1단계 + LightGBM 판정", BLUE, "유사도 + LightGBM 판정 (서비스)")]:
        d = v[v["방식"] == name].dropna()
        ax.plot(d["hit_rate"] * 100, d["precision"] * 100, color=col, lw=2.4, label=lab)
    ax.axhline(TARGET * 100, color=RED, ls="--", lw=1)
    ax.text(62, TARGET * 100 + 0.6, "목표 정밀도 95%", color=RED, fontsize=9, ha="right")
    h65 = (s["sim"] >= SIM_ORIG)
    ax.scatter([h65.mean() * 100], [s.loc[h65, "y"].mean() * 100], color=GRAY, s=60, zorder=5)
    ax.annotate(f"당근 기준값 0.65\n적중 {h65.mean():.1%}, 정밀도 {s.loc[h65, 'y'].mean():.1%}",
                (h65.mean() * 100, s.loc[h65, "y"].mean() * 100), xytext=(-60, 45), textcoords="offset points", fontsize=9, ha="center",
                arrowprops=dict(arrowstyle="->", color=GRAY))
    hit = s["keep"] & (s["p"] >= thr)
    ax.scatter([hit.mean() * 100], [s.loc[hit, "y"].mean() * 100], color=BLUE, s=70, zorder=5)
    ax.annotate(f"서비스 지점 (확률 ≥ {thr:.2f})\n적중 {hit.mean():.1%}, 정밀도 {s.loc[hit, 'y'].mean():.1%}",
                (hit.mean() * 100, s.loc[hit, "y"].mean() * 100), xytext=(60, -40), textcoords="offset points", fontsize=9,
                color=BLUE, arrowprops=dict(arrowstyle="->", color=BLUE))
    ax.set_xlim(0, 65)
    ax.set_ylim(50, 101)
    ax.set_xlabel("적중률 = LLM 호출 절감률 (%)")
    ax.set_ylabel("정밀도: 추천 중 같은 질문 비율 (%)")
    ax.set_title(f"같은 정밀도에서 더 많이 처리한다 (test {len(s):,}건)")
    ax.legend(loc="lower left")
    grid(ax)
    save(fig, "10_tradeoff.png")


# ---------------------------------------------------------------- 11. 100건 처리 결과
def fig_per100(s, thr):
    n = len(s)
    h65 = s["sim"] >= SIM_ORIG
    hit = s["keep"] & (s["p"] >= thr)
    rows = [("캐시 없음", 0, 0, 100),
            ("유사도 0.65\n(당근 방식)", (h65 & (s.y == 1)).sum() / n * 100, (h65 & (s.y == 0)).sum() / n * 100, (~h65).sum() / n * 100),
            ("LightGBM 판정\n(서비스)", (hit & (s.y == 1)).sum() / n * 100, (hit & (s.y == 0)).sum() / n * 100, (~hit).sum() / n * 100)]
    fig, ax = plt.subplots(figsize=(9, 3.6))
    names = [r[0] for r in rows][::-1]
    left = np.zeros(3)
    for k, (lab, col) in enumerate([("맞는 추천", GREEN), ("틀린 추천", RED), ("LLM 호출", GRAY)]):
        vals = np.array([r[k + 1] for r in rows][::-1])
        ax.barh(names, vals, left=left, color=col, label=lab)
        for i, (l0, w) in enumerate(zip(left, vals)):
            if w >= 3:
                ax.text(l0 + w / 2, i, f"{w:.1f}", ha="center", va="center", color="white", fontsize=10, fontweight="bold")
        left += vals
    ax.set_xlim(0, 100)
    ax.set_xlabel("문의 100건당 건수")
    ax.set_title(f"문의 100건이 어떻게 처리되나: 틀린 추천을 {rows[1][2]:.1f}건 → {rows[2][2]:.1f}건으로")
    ax.legend(loc="upper center", bbox_to_anchor=(0.5, -0.25), ncol=3, frameon=False)
    save(fig, "11_per100.png")


# ---------------------------------------------------------------- 12. 확률 분포
def fig_prob(s, thr):
    c = s[s["keep"]]
    fig, ax = plt.subplots(figsize=(8, 4.2))
    bins = np.linspace(0, 1, 51)
    ax.hist(c.loc[c.y == 1, "p"], bins=bins, color=GREEN, alpha=0.7, density=True, label="같은 질문")
    ax.hist(c.loc[c.y == 0, "p"], bins=bins, color=ORANGE, alpha=0.7, density=True, label="다른 질문")
    ax.axvline(thr, color="#333", ls="--", lw=1)
    ax.text(thr - 0.01, ax.get_ylim()[1] * 0.92, f"기준값 {thr:.2f}\n이상만 추천", ha="right", fontsize=9)
    ax.set_xlabel("LightGBM이 낸 '같은 질문일 확률'")
    ax.set_ylabel("비율")
    ax.set_title(f"판정 확률: 같은 질문은 1.0 근처로 몰리고, 다른 질문은 넓게 퍼진다 (test 후보 {len(c):,}건)")
    ax.legend(loc="upper left")
    grid(ax, "y")
    save(fig, "12_prob_dist.png")


# ---------------------------------------------------------------- 13. ROC·PR
def fig_roc_pr(s):
    c = s[s["keep"]]
    fig, axes = plt.subplots(1, 2, figsize=(11, 4.6))
    for score, name, col in [("sim", "유사도만", GRAY), ("p", "LightGBM", BLUE)]:
        fpr, tpr, _ = roc_curve(c["y"], c[score])
        axes[0].plot(fpr, tpr, color=col, lw=2, label=f"{name} (AUC {auc(fpr, tpr):.3f})")
        pr, rc, _ = precision_recall_curve(c["y"], c[score])
        axes[1].plot(rc, pr, color=col, lw=2, label=f"{name} (AP {auc(rc, pr):.3f})")
    axes[0].plot([0, 1], [0, 1], color="#ccc", ls=":")
    axes[0].set(xlabel="거짓 양성 비율 (다른 질문인데 추천)", ylabel="참 양성 비율 (같은 질문을 추천)", title="ROC 곡선")
    axes[1].axhline(TARGET, color=RED, ls="--", lw=1)
    axes[1].set(xlabel="재현율 (같은 질문 중 추천한 비율)", ylabel="정밀도", title="정밀도-재현율 곡선", ylim=(0.8, 1.005))
    for ax in axes:
        ax.legend(loc="lower right" if ax is axes[0] else "lower left")
        grid(ax)
    fig.suptitle(f"1단계 후보(유사도 ≥ {S_MIN}) {len(c):,}건 안에서: 유사도 하나보다 판정 모델이 훨씬 잘 가른다", fontsize=11)
    save(fig, "13_roc_pr.png")


# ---------------------------------------------------------------- 14. 오차 행렬
def fig_confusion(s, thr):
    c = s[s["keep"]]
    pred = c["p"] >= thr
    tp, fp = int((pred & (c.y == 1)).sum()), int((pred & (c.y == 0)).sum())
    fn, tn = int((~pred & (c.y == 1)).sum()), int((~pred & (c.y == 0)).sum())
    m = np.array([[tp, fn], [fp, tn]])
    fig, ax = plt.subplots(figsize=(5.6, 4.6))
    ax.imshow(m, cmap="Blues")
    labels = [["TP: 맞게 추천", "FN: 놓침 (LLM 호출)"], ["FP: 틀린 추천", "TN: 맞게 거절"]]
    for i in range(2):
        for j in range(2):
            ax.text(j, i, f"{labels[i][j]}\n{m[i, j]:,}", ha="center", va="center", fontsize=10.5,
                    color="white" if m[i, j] > m.max() / 2 else "#222")
    ax.set_xticks([0, 1], ["추천함", "추천 안 함"])
    ax.set_yticks([0, 1], ["같은 질문", "다른 질문"])
    ax.set_xlabel("모델 판정")
    ax.set_ylabel("정답")
    prec, rec = tp / (tp + fp), tp / (tp + fn)
    ax.set_title(f"오차 행렬: 서비스 모델 (test 후보 {len(c):,}건)\n정밀도 {prec:.1%} · 재현율 {rec:.1%} · F1 {2 * prec * rec / (prec + rec):.1%}", fontsize=11)
    save(fig, "14_confusion.png")


# ---------------------------------------------------------------- 15. 모델 비교·제거 실험
def fig_models():
    mc = pd.read_csv(REP / "model_compare.csv", encoding="utf-8-sig").dropna(subset=["적중률(test)"])
    ab = pd.read_csv(REP / "model_compare_ablation.csv", encoding="utf-8-sig")
    fig, axes = plt.subplots(1, 2, figsize=(12, 4.4), gridspec_kw={"width_ratios": [1, 1.3]})
    ax = axes[0]
    cols = [GRAY if "로지스틱" in m else (ORANGE if "랜덤" in m else BLUE) for m in mc["모델"]]
    ax.barh(mc["모델"][::-1], mc["적중률(test)"][::-1] * 100, color=cols[::-1])
    for i, (h, p) in enumerate(zip(mc["적중률(test)"][::-1], mc["정밀도(test)"][::-1])):
        ax.text(h * 100 + 0.2, i, f"{h:.1%} (정밀도 {p:.1%})", va="center", fontsize=9)
    ax.set_xlim(0, 31)
    ax.set_xlabel("정밀도 95% 기준 적중률 (test, %)")
    ax.set_title("모델 비교: 트리 모델이 선형 모델보다 약 1%p 높다")
    grid(ax, "x")
    ax = axes[1]
    base = ab["적중률(test)"].iloc[0]
    d = ab.iloc[1:]
    diff = (d["적중률(test)"] - base) * 100
    names = d["제외한 특징 묶음"].str.replace(r" \(.*\)", "", regex=True) + " 빼기"
    ax.barh(names[::-1], diff[::-1], color=[RED if x < -1 else GRAY for x in diff[::-1]])
    for i, x in enumerate(diff[::-1]):
        ax.text(x - 0.08, i, f"{x:+.1f}%p", va="center", ha="right", fontsize=9.5)
    ax.set_xlim(diff.min() * 1.5, 0.3)
    ax.axvline(0, color="#333", lw=0.8)
    ax.set_xlabel(f"피처 {int(ab['특징 수'].iloc[0])}개 전부 쓸 때({base:.1%}) 대비 적중률 변화 (%p)")
    ax.set_title("피처 묶음 제거 실험: '어느 군집에 걸렸나'가 가장 중요")
    grid(ax, "x")
    save(fig, "15_models_ablation.png")


# ---------------------------------------------------------------- 16. DBSCAN 탐색
def fig_dbscan():
    g = pd.read_csv(REP / "dbscan_grid.csv", encoding="utf-8-sig")
    fig, ax = plt.subplots(figsize=(7.5, 4.6))
    for ms, mk in zip(sorted(g["min_samples"].unique()), ["o", "s"]):
        d = g[g["min_samples"] == ms]
        ax.plot(d["군집 포함 비율"] * 100, d["인텐트 순도"] * 100, marker=mk, lw=1.5, label=f"min_samples={ms}")
        for _, r in d.iterrows():
            ax.annotate(f"eps {r.eps}", (r["군집 포함 비율"] * 100, r["인텐트 순도"] * 100), xytext=(5, 4),
                        textcoords="offset points", fontsize=8.5)
    best = g[g["인텐트 순도"] >= 0.85].sort_values("군집 포함 비율").iloc[-1]
    ax.scatter([best["군집 포함 비율"] * 100], [best["인텐트 순도"] * 100], s=260, facecolor="none", edgecolor=RED, lw=2, zorder=5)
    ax.annotate("선택", (best["군집 포함 비율"] * 100, best["인텐트 순도"] * 100), xytext=(-10, -22), textcoords="offset points",
                color=RED, fontsize=10, fontweight="bold", ha="right")
    ax.set_ylim(95.5, 98.6)
    ax.set_xlabel("군집에 묶인 문의 비율 (%) — 높을수록 캐시가 넓다")
    ax.set_ylabel("군집 인텐트 순도 (%) — 높을수록 깨끗하다")
    ax.set_title("DBSCAN 설정 탐색 (표본 5만 건): 모두 순도 85% 이상 → 가장 많이 묶는 값 선택", fontsize=10.5)
    ax.legend()
    grid(ax)
    save(fig, "16_dbscan_grid.png")


# ---------------------------------------------------------------- 17. PCA 설명 분산
def fig_pca():
    E = np.load(DATA / "emb_test.npz")["emb"]
    E = E[np.random.default_rng(0).choice(len(E), size=min(30_000, len(E)), replace=False)]
    ev = np.cumsum(PCA(n_components=300, random_state=0).fit(E).explained_variance_ratio_) * 100
    fig, ax = plt.subplots(figsize=(7.5, 4.2))
    ax.plot(np.arange(1, len(ev) + 1), ev, color=BLUE, lw=2)
    for k in (50, 100, 200):
        ax.scatter([k], [ev[k - 1]], color=ORANGE if k == 50 else GRAY, zorder=5)
        ax.annotate(f"{k}차원: {ev[k - 1]:.0f}%", (k, ev[k - 1]), xytext=(8, -14), textcoords="offset points", fontsize=9)
    ax.set_xlabel("PCA 차원 수 (원래 1024차원)")
    ax.set_ylabel("누적 설명 분산 (%)")
    ax.set_title("PCA: 50차원으로 줄이고 군집화 (당근 원문과 같은 차원)")
    grid(ax)
    save(fig, "17_pca_variance.png")


# ---------------------------------------------------------------- 18. 캐시 지도
def fig_cache_map():
    cache = pd.read_parquet(DATA / "cache_intent_clean.parquet")
    C = np.load(DATA / "cache_emb_intent_clean.npy")
    Z = PCA(n_components=2, random_state=0).fit_transform(C)
    grp = cache["intent"].str.split("_").str[0]
    top = grp.value_counts().index[:7]
    grp = grp.where(grp.isin(top), "기타")
    palette = ["#2a78d6", "#eb6834", "#1baf7a", "#a35bd6", "#d6b02a", "#d64596", "#3fb8c4", GRAY]
    fig, ax = plt.subplots(figsize=(9, 6.2))
    for g_, col in zip(list(top) + ["기타"], palette):
        m = (grp == g_).to_numpy()
        ax.scatter(Z[m, 0], Z[m, 1], s=np.clip(np.sqrt(cache["size"].to_numpy()[m]) * 4, 12, 400), color=col, alpha=0.55,
                   edgecolor="white", lw=0.5, label=f"{g_} ({m.sum()})")
    for k, i in enumerate(cache["size"].nlargest(6).index):
        ax.annotate(cache.loc[i, "rep_text"][:16], (Z[i, 0], Z[i, 1]), fontsize=8.5, xytext=(6, 4 if k % 2 == 0 else -12),
                    textcoords="offset points", bbox=dict(boxstyle="round,pad=0.15", fc="white", ec="none", alpha=0.7))
    ax.set_xticks([])
    ax.set_yticks([])
    ax.set_title(f"캐시 지도: 대표 문의 {len(cache)}개 (가까울수록 뜻이 비슷, 원 크기 = 군집에 묶인 문의 수)")
    lg = ax.legend(title="인텐트 대분류 (개수)", loc="center left", bbox_to_anchor=(1, 0.5), fontsize=9)
    for h in lg.legend_handles:
        h.set_sizes([50])
        h.set_alpha(0.8)
    save(fig, "18_cache_map.png")


# ---------------------------------------------------------------- 19. 군집 크기·순도
def fig_clusters():
    cache = pd.read_parquet(DATA / "cache_intent_clean.parquet")
    fig, axes = plt.subplots(1, 2, figsize=(11, 4))
    ax = axes[0]
    ax.hist(np.log10(cache["size"]), bins=30, color=BLUE)
    ax.set_xticks([np.log10(x) for x in (5, 10, 100, 1000, 10000)], ["5", "10", "100", "1천", "1만"])
    ax.set_xlabel("군집에 묶인 문의 수 (로그 눈금)")
    ax.set_ylabel("군집 수")
    ax.set_title(f"군집 크기: 중앙값 {cache['size'].median():.0f}개, 최대 {cache['size'].max():,}개")
    grid(ax, "y")
    ax = axes[1]
    ax.hist(cache["purity"] * 100, bins=np.arange(30, 101, 2.5), color=GREEN)
    ax.axvline(90, color=RED, ls="--", lw=1)
    ax.text(89, ax.get_ylim()[1] * 0.9, f"순도 90% 미만\n{(cache['purity'] < 0.9).mean():.0%}", ha="right", fontsize=9, color=RED)
    ax.set_xlabel("군집 인텐트 순도 (%)")
    ax.set_ylabel("군집 수")
    ax.set_title("군집 순도: 섞인 군집도 있다 → 판정 피처로 사용")
    grid(ax, "y")
    save(fig, "19_clusters.png")


def main():
    s = pd.read_parquet(REP / "test_scored.parquet", columns=["sim", "p", "keep", "y"])
    thr = threshold()
    fig_funnel()
    fig_tradeoff(s, thr)
    fig_per100(s, thr)
    fig_prob(s, thr)
    fig_roc_pr(s)
    fig_confusion(s, thr)
    fig_models()
    fig_dbscan()
    fig_pca()
    fig_cache_map()
    fig_clusters()
    print("저장:", OUT)


if __name__ == "__main__":
    main()
