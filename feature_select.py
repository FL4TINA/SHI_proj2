"""[분석] 피처 줄이기: 성능에 기여하지 않는 피처를 val로만 판단해 뺀다 (test는 마지막에 한 번만 본다).

  1. 잡음 크기: 피처 33개 그대로 시드만 바꿔 5번 학습 → val 적중률의 흔들림(표준편차)
  2. 순열 중요도: val에서 피처 하나를 무작위로 섞었을 때 AP가 얼마나 떨어지나 (3번 평균)
  3. 하나씩 빼기: 중요도가 낮은 피처부터 하나씩 빼고 다시 학습 (시드 3개 평균).
     val 적중률이 전체 피처 대비 '잡음 2배'보다 더 떨어지기 직전까지 뺀 집합을 고른다.
  4. 확인: 고른 피처·전체 피처·실제 서비스 피처(verifier.FEATURES)를 시드 5개로 학습해 test에서 한 번 비교한다.
     데이터를 다시 만들면 고른 집합이 조금 달라질 수 있다. 서비스 피처가 val 허용 범위 안이면 그대로 쓴다.
  + 서로 거의 같은 정보를 담은 피처 쌍 (상관 |r| ≥ 0.9)

실행: chat_cache/.venv/Scripts/python.exe chat_cache/feature_select.py
출력: reports/feature_select/ (permutation.csv, elimination.csv, correlation.csv, selected.txt, summary.csv, elimination.png)
"""
import hashlib

import matplotlib
import numpy as np
import pandas as pd
from sklearn.metrics import average_precision_score

from model_compare import GRID_P, LGBM_BASE, split_inner
from semantic_cache import DATA, REPORTS, SEED, label_paths, load_shop, pick
from verifier import ALL_FEATURES, FEATURES, candidates, curve_from_scores, features, sample_train

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

plt.rcParams["font.family"] = "Malgun Gothic"
plt.rcParams["axes.unicode_minus"] = False
OUT = REPORTS / "feature_select"
SEEDS = [SEED, 1, 2, 3, 4]


def hit_at(p, d):
    pk = pick(curve_from_scores(p, d["keep"], d["y"], len(d["q"]), GRID_P))
    return (0.0, np.nan) if pk is None else (pk["hit_rate"], pk["threshold"])


def predict(clf, d, cols):
    p = np.zeros(len(d["q"]))
    p[d["keep"]] = clf.predict_proba(d["X"][cols])[:, 1]
    return p


def fit(tr, cols, inner, seed):
    import lightgbm as lgb
    a, b = inner
    clf = lgb.LGBMClassifier(**LGBM_BASE, metric="average_precision", random_state=seed, verbose=-1)
    clf.fit(tr["X"][cols][a], tr["yk"][a], eval_set=[(tr["X"][cols][b], tr["yk"][b])],
            callbacks=[lgb.early_stopping(100, verbose=False)])
    return clf


def mean_val_hit(tr, va, cols, inner, seeds):
    hs = [hit_at(predict(fit(tr, cols, inner, s), va, cols), va)[0] for s in seeds]
    return float(np.mean(hs)), float(np.std(hs))


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    label = "intent_clean"
    _, cache_path, cache_emb_path = label_paths(label)
    df = load_shop(label)
    cache = pd.read_parquet(cache_path)
    C = np.load(cache_emb_path)
    build_texts = set(pd.read_parquet(DATA / "build_texts.parquet")["text"])
    train = sample_train(df, build_texts)  # verifier.py와 같은 표본
    v = df[df["split"] == "V"].reset_index(drop=True)
    half = v["consult_id"].map(lambda x: int(hashlib.md5(x.encode()).hexdigest(), 16) % 2)
    val, test = v[half == 0].reset_index(drop=True), v[half == 1].reset_index(drop=True)
    sets = {}
    for name, q, path in [("train", train, DATA / "emb_train_q.npz"), ("val", val, DATA / "emb_val.npz"), ("test", test, DATA / "emb_test.npz")]:
        s1, s2, c, keep, y = candidates(q, path, C, cache)
        X = features(q[keep].reset_index(drop=True), s1[keep], s2[keep], c[keep], cache, cols=ALL_FEATURES)
        sets[name] = dict(q=q, keep=keep, y=y, X=X, yk=y[keep])
    tr, va, te = sets["train"], sets["val"], sets["test"]
    inner = split_inner(tr["q"], tr["keep"])
    full = list(ALL_FEATURES)

    # 1) 잡음 크기
    base_mean, base_std = mean_val_hit(tr, va, full, inner, SEEDS)
    tol = max(2 * base_std, 0.001)
    print(f"[잡음] 피처 {len(full)}개, 시드 5개: val 적중률 {base_mean:.2%} ± {base_std:.2%} → 허용 하락 {tol:.2%}")

    # 2) 순열 중요도 (val AP 하락)
    clf = fit(tr, full, inner, SEED)
    p0 = clf.predict_proba(va["X"][full])[:, 1]
    ap0 = average_precision_score(va["yk"], p0)
    perm = []
    r = np.random.default_rng(0)
    for f in full:
        drops = []
        for _ in range(3):
            Xs = va["X"][full].copy()
            Xs[f] = r.permutation(Xs[f].to_numpy())
            drops.append(ap0 - average_precision_score(va["yk"], clf.predict_proba(Xs)[:, 1]))
        perm.append({"피처": f, "AP 하락(val)": float(np.mean(drops)),
                     "gain 비율": float(clf.booster_.feature_importance("gain")[full.index(f)] / clf.booster_.feature_importance("gain").sum())})
    perm = pd.DataFrame(perm).sort_values("AP 하락(val)").reset_index(drop=True)
    perm.to_csv(OUT / "permutation.csv", index=False, encoding="utf-8-sig")
    print(perm.round(5).to_string(index=False))

    # 3) 중요도 낮은 순으로 하나씩 빼기
    cols = list(full)
    steps = [{"단계": 0, "뺀 피처": "-", "피처 수": len(cols), "val 적중률(평균)": base_mean, "val 적중률(표준편차)": base_std}]
    for i, f in enumerate(perm["피처"], 1):
        if len(cols) <= 3:
            break
        trial = [c for c in cols if c != f]
        m, s = mean_val_hit(tr, va, trial, inner, SEEDS[:3])
        steps.append({"단계": i, "뺀 피처": f, "피처 수": len(trial), "val 적중률(평균)": m, "val 적중률(표준편차)": s})
        print(f"  -{f:<20} → {len(trial):2d}개: val {m:.2%}")
        cols = trial
    el = pd.DataFrame(steps)
    el["전체 대비(%p)"] = (el["val 적중률(평균)"] - base_mean) * 100
    el.to_csv(OUT / "elimination.csv", index=False, encoding="utf-8-sig")
    # 허용 범위 안에 있는 가장 작은 집합: 처음으로 허용 하락을 넘는 단계 직전까지
    ok = (el["val 적중률(평균)"] >= base_mean - tol).to_numpy()
    last = len(el) - 1 if ok.all() else int(np.argmin(ok)) - 1
    removed = list(el.loc[1:last, "뺀 피처"])
    selected = [f for f in full if f not in removed]
    (OUT / "selected.txt").write_text("\n".join(selected), encoding="utf-8")
    print(f"\n[선택] {len(selected)}개 (뺀 것 {len(removed)}개: {', '.join(removed)})")

    # 상관이 매우 높은 피처 쌍
    cm = tr["X"][full].corr()
    pairs = [{"피처 1": a, "피처 2": b, "상관": cm.loc[a, b]} for i, a in enumerate(full) for b in full[i + 1:] if abs(cm.loc[a, b]) >= 0.9]
    pd.DataFrame(pairs).to_csv(OUT / "correlation.csv", index=False, encoding="utf-8-sig")

    # 4) test에서 한 번만 비교 (기준값은 val에서)
    rows = []
    sets_cmp = [(f"전체 {len(full)}개", full), (f"선택 {len(selected)}개", selected)]
    if set(FEATURES) != set(selected):
        sets_cmp.append((f"서비스 {len(FEATURES)}개 (verifier.FEATURES)", FEATURES))
    for name, cs in sets_cmp:
        hv, ht, pt = [], [], []
        for sd in SEEDS:
            m = fit(tr, cs, inner, sd)
            h, thr = hit_at(predict(m, va, cs), va)
            ct = curve_from_scores(predict(m, te, cs), te["keep"], te["y"], len(te["q"]), GRID_P)
            at = ct[ct["threshold"] == thr].iloc[0]
            hv.append(h), ht.append(at["hit_rate"]), pt.append(at["precision"])
        rows.append({"피처": name, "val 적중률": np.mean(hv), "test 적중률": np.mean(ht), "test 정밀도": np.mean(pt),
                     "test 적중률 범위": f"{min(ht):.2%}~{max(ht):.2%}"})
    summ = pd.DataFrame(rows)
    summ["val 허용 범위 안"] = summ["val 적중률"] >= base_mean - tol
    summ.to_csv(OUT / "summary.csv", index=False, encoding="utf-8-sig")
    print(summ.to_string(index=False))

    plot_elimination(el, base_mean, tol, len(selected))
    print("저장:", OUT)


def plot_elimination(el, base_mean, tol, n_selected):
    """하나씩 빼기 곡선. x축은 피처 수가 줄어드는 방향(오른쪽으로 갈수록 적음)."""
    fig, ax = plt.subplots(figsize=(9, 4.2))
    ax.plot(el["피처 수"], el["val 적중률(평균)"] * 100, marker="o", color="#2a78d6")
    ax.axhline((base_mean - tol) * 100, color="#d64545", ls="--", lw=1)
    ax.axvline(n_selected, color="#1baf7a", ls=":", lw=1.5)
    ax.invert_xaxis()
    lo, hi = ax.get_ylim()
    # x축을 뒤집었으므로 ha="left"면 글자가 오른쪽(피처 수가 적은 쪽)으로 이어진다
    ax.text(el["피처 수"].max(), (base_mean - tol) * 100 - (hi - lo) * 0.02, "허용 하락선 (시드 잡음 × 2)",
            color="#d64545", ha="left", va="top", fontsize=9)
    ax.text(n_selected - 0.3, hi - (hi - lo) * 0.03, f"선택: {n_selected}개", color="#1baf7a", ha="left", va="top", fontsize=10)
    ax.set_xlabel("피처 수 (중요도 낮은 것부터 하나씩 뺌)")
    ax.set_ylabel("val 적중률 (정밀도 95% 기준, %)")
    ax.set_title("피처를 줄여도 성능이 유지되는 지점")
    ax.grid(alpha=0.3)
    fig.tight_layout()
    fig.savefig(OUT / "elimination.png", dpi=150)
    plt.close(fig)


if __name__ == "__main__":
    main()
