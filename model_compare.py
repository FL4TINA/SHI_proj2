"""[실행 순서 5/5] 판정 모델 비교 · 하이퍼파라미터 튜닝 · 피처 묶음 제거 실험 (보고용, 서비스 모델은 바꾸지 않음).

같은 1단계 후보(유사도 ≥ 0.8)와 같은 특징(verifier.FEATURES)으로 세 모델을 비교한다.
  - 로지스틱 회귀 (선형 기준 모델), 랜덤 포레스트, LightGBM
  - 모델마다 작은 탐색 공간을 두고 val에서 고른다 → test는 최종 보고에만 쓴다
  - 선택 기준(목표 지표): val에서 정밀도 95% 이상을 지키는 기준값 중 적중률 최대 (서비스 목표와 같음)
  - LightGBM 조기 종료는 학습셋 안에서 상담 단위로 떼어 둔 10%로 한다 (val을 두 번 쓰지 않도록)
특징 묶음 제거 실험: 튜닝된 LightGBM에서 묶음 하나씩 빼고 다시 학습해 val/test 적중률 변화를 본다.

실행: chat_cache/.venv/Scripts/python.exe chat_cache/model_compare.py
결과: reports/intent_clean/model_compare*.csv, model_compare.png, feature_importance.png
"""
import hashlib
import itertools
import time

import lightgbm as lgb
import matplotlib
import numpy as np
import pandas as pd
from sklearn.ensemble import RandomForestClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score, average_precision_score, confusion_matrix, f1_score, precision_score, recall_score, roc_auc_score
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from semantic_cache import DATA, SEED, TARGET_PRECISION, label_paths, load_shop, pick
from verifier import FEATURES, WORD_GROUPS, candidates, curve_from_scores, features, sample_train

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

plt.rcParams["font.family"] = "Malgun Gothic"
plt.rcParams["axes.unicode_minus"] = False
COLORS = {"유사도만 (모델 없음)": "#9aa0a6", "로지스틱 회귀": "#eda100", "랜덤 포레스트": "#1baf7a",
          "LightGBM (기존 설정)": "#8fb8ea", "LightGBM (튜닝)": "#2a78d6"}
GRID_P = np.round(np.arange(0.0, 1.0001, 0.01), 2)
GRID_S = np.round(np.arange(0.80, 1.001, 0.005), 3)

# 피처 묶음 (제거 실험용). 서비스 피처(FEATURES)에 들어 있는 것만 실제로 뺀다
GROUPS = {
    "유사도 (sim, sim_gap)": ["sim", "sim_gap"],
    "군집 품질 (순도·크기·일관성·사실 비율)": ["purity", "log_size", "consistency", "fact_rate", "same_category"],
    "문장 길이 (len_q, len_r)": ["len_q", "len_r", "len_diff", "char2_jacc", "char3_jacc", "digit_q", "digit_r", "digit_mismatch"],
    "핵심 단어 (배송동작·처리·제품)": [f"{g}_{k}" for g in WORD_GROUPS for k in ("jacc", "only_q", "only_r")],
}
LGBM_BASE = dict(n_estimators=2000, learning_rate=0.05, num_leaves=63, min_child_samples=50, subsample=0.8,
                 subsample_freq=1, colsample_bytree=0.8)  # verifier.py 설정
LGBM_SPACE = dict(num_leaves=[15, 31, 63, 127], min_child_samples=[20, 50, 100, 200], learning_rate=[0.03, 0.05, 0.1],
                  colsample_bytree=[0.5, 0.8, 1.0], reg_lambda=[0.0, 1.0, 5.0])
N_LGBM_TRIALS = 16


def split_inner(q, keep):
    """학습셋 후보를 상담 단위로 90/10 (LightGBM 조기 종료용)."""
    g = q["consult_id"].map(lambda x: int(hashlib.md5(x.encode()).hexdigest(), 16) % 10).to_numpy()[keep]
    return g != 0, g == 0


def score_val_test(predict, va, te):
    for d in (va, te):
        d["p"] = np.zeros(len(d["q"]))
        d["p"][d["keep"]] = predict(d["X"])
    cv = curve_from_scores(va["p"], va["keep"], va["y"], len(va["q"]), GRID_P)
    p = pick(cv)
    return cv, p


def summarize(name, params, va, te, secs):
    cv = curve_from_scores(va["p"], va["keep"], va["y"], len(va["q"]), GRID_P)
    ct = curve_from_scores(te["p"], te["keep"], te["y"], len(te["q"]), GRID_P)
    p = pick(cv)
    row = {"모델": name, "설정": params,
           "AP(val)": average_precision_score(va["y"][va["keep"]], va["p"][va["keep"]]),
           "AP(test)": average_precision_score(te["y"][te["keep"]], te["p"][te["keep"]]),
           "ROC-AUC(test)": roc_auc_score(te["y"][te["keep"]], te["p"][te["keep"]]),
           "학습 시간(초)": round(secs, 1)}
    if p is None:
        row.update({"기준값(val)": np.nan, "적중률(val)": 0.0, "적중률(test)": np.nan, "정밀도(test)": np.nan})
    else:
        at = ct[ct["threshold"] == p["threshold"]].iloc[0]
        row.update({"기준값(val)": p["threshold"], "적중률(val)": p["hit_rate"],
                    "적중률(test)": at["hit_rate"], "정밀도(test)": at["precision"]})
        row.update(cls_metrics(te["y"][te["keep"]], te["p"][te["keep"]] >= p["threshold"]))
    return row, ct


def cls_metrics(y, pred):
    """1단계 후보(유사도 ≥ 0.8) 안에서의 분류 지표. 양성 = 매칭된 캐시와 같은 질문(인텐트 일치), 예측 양성 = 저장된 답장 추천."""
    tn, fp, fn, tp = confusion_matrix(y, pred, labels=[0, 1]).ravel()
    return {"Accuracy(후보)": accuracy_score(y, pred), "Precision(후보)": precision_score(y, pred, zero_division=0),
            "Recall(후보)": recall_score(y, pred), "F1(후보)": f1_score(y, pred), "TP": int(tp), "FP": int(fp), "FN": int(fn), "TN": int(tn)}


def val_hit(va):
    p = pick(curve_from_scores(va["p"], va["keep"], va["y"], len(va["q"]), GRID_P))
    return 0.0 if p is None else p["hit_rate"]


def fit_lgbm(params, tr, cols, inner):
    a, b = inner
    clf = lgb.LGBMClassifier(**{**LGBM_BASE, **params}, metric="average_precision", random_state=SEED, verbose=-1)
    clf.fit(tr["X"][cols][a], tr["yk"][a], eval_set=[(tr["X"][cols][b], tr["yk"][b])],
            callbacks=[lgb.early_stopping(100, verbose=False)])
    return clf


def main():
    label = "intent_clean"
    reports, cache_path, cache_emb_path = label_paths(label)
    rng = np.random.default_rng(SEED)
    df = load_shop(label)
    cache = pd.read_parquet(cache_path)
    C = np.load(cache_emb_path)
    build_texts = set(pd.read_parquet(DATA / "build_texts.parquet")["text"])

    # verifier.py와 같은 학습/val/test 구성
    train = sample_train(df, build_texts)  # verifier.py와 같은 표본
    v = df[df["split"] == "V"].reset_index(drop=True)
    half = v["consult_id"].map(lambda x: int(hashlib.md5(x.encode()).hexdigest(), 16) % 2)
    val, test = v[half == 0].reset_index(drop=True), v[half == 1].reset_index(drop=True)

    sets = {}
    for name, q, path in [("train", train, DATA / "emb_train_q.npz"), ("val", val, DATA / "emb_val.npz"), ("test", test, DATA / "emb_test.npz")]:
        t = time.time()
        s1, s2, c, keep, y = candidates(q, path, C, cache)
        X = features(q[keep].reset_index(drop=True), s1[keep], s2[keep], c[keep], cache)
        sets[name] = dict(q=q, s1=s1, c=c, keep=keep, y=y, X=X, yk=y[keep])
        print(f"{name}: 문의 {len(q):,}, 후보 {keep.sum():,} (인텐트 일치 {y[keep].mean():.1%}) [{time.time() - t:.0f}초]")
    tr, va, te = sets["train"], sets["val"], sets["test"]
    inner = split_inner(tr["q"], tr["keep"])

    rows, curves, tune_log = [], {}, []

    # 0) 모델 없이 유사도만 (기준선)
    cv = curve_from_scores(va["s1"], va["keep"], va["y"], len(va["q"]), GRID_S)
    ct = curve_from_scores(te["s1"], te["keep"], te["y"], len(te["q"]), GRID_S)
    p = pick(cv)
    rows.append({"모델": "유사도만 (모델 없음)", "설정": "유사도 기준값",
                 "AP(val)": average_precision_score(va["yk"], va["s1"][va["keep"]]),
                 "AP(test)": average_precision_score(te["yk"], te["s1"][te["keep"]]),
                 "ROC-AUC(test)": roc_auc_score(te["yk"], te["s1"][te["keep"]]), "학습 시간(초)": 0.0,
                 "기준값(val)": np.nan if p is None else p["threshold"], "적중률(val)": 0.0 if p is None else p["hit_rate"],
                 "적중률(test)": np.nan, "정밀도(test)": np.nan})
    if p is not None:
        at = ct[ct["threshold"] == p["threshold"]].iloc[0]
        rows[-1].update({"적중률(test)": at["hit_rate"], "정밀도(test)": at["precision"]})
        rows[-1].update(cls_metrics(te["yk"], te["s1"][te["keep"]] >= p["threshold"]))
    curves["유사도만 (모델 없음)"] = ct

    # 1) 로지스틱 회귀: 규제 강도 C
    best = None
    for Cval in [0.01, 0.1, 1.0, 10.0]:
        t = time.time()
        m = make_pipeline(StandardScaler(), LogisticRegression(C=Cval, max_iter=3000))
        m.fit(tr["X"], tr["yk"])
        score_val_test(lambda X: m.predict_proba(X)[:, 1], va, te)
        h = val_hit(va)
        tune_log.append({"모델": "로지스틱 회귀", "설정": f"C={Cval}", "적중률(val)": h, "AP(val)": average_precision_score(va["yk"], va["p"][va["keep"]])})
        print(f"  로지스틱 C={Cval}: val 적중률 {h:.1%}")
        if best is None or h > best[0]:
            best = (h, m, f"C={Cval}", time.time() - t)
    score_val_test(lambda X: best[1].predict_proba(X)[:, 1], va, te)
    row, curves["로지스틱 회귀"] = summarize("로지스틱 회귀", best[2], va, te, best[3])
    rows.append(row)
    coef = pd.Series(best[1][-1].coef_[0], index=FEATURES)

    # 2) 랜덤 포레스트: 잎 최소 표본 수 · 특징 표본 비율
    best = None
    for leaf, mf in itertools.product([5, 20, 50], ["sqrt", 0.5]):
        t = time.time()
        m = RandomForestClassifier(n_estimators=300, min_samples_leaf=leaf, max_features=mf, n_jobs=-1, random_state=SEED)
        m.fit(tr["X"], tr["yk"])
        score_val_test(lambda X: m.predict_proba(X)[:, 1], va, te)
        h = val_hit(va)
        tune_log.append({"모델": "랜덤 포레스트", "설정": f"min_samples_leaf={leaf}, max_features={mf}", "적중률(val)": h,
                         "AP(val)": average_precision_score(va["yk"], va["p"][va["keep"]])})
        print(f"  랜덤포레스트 leaf={leaf} mf={mf}: val 적중률 {h:.1%} [{time.time() - t:.0f}초]")
        if best is None or h > best[0]:
            best = (h, m, f"min_samples_leaf={leaf}, max_features={mf}", time.time() - t)
    score_val_test(lambda X: best[1].predict_proba(X)[:, 1], va, te)
    row, curves["랜덤 포레스트"] = summarize("랜덤 포레스트", best[2], va, te, best[3])
    rows.append(row)

    # 3) LightGBM 기존 설정 (verifier.py와 같은 하이퍼파라미터, 조기 종료만 학습셋 내부 10%로)
    t = time.time()
    m = fit_lgbm({}, tr, FEATURES, inner)
    score_val_test(lambda X: m.predict_proba(X)[:, 1], va, te)
    row, curves["LightGBM (기존 설정)"] = summarize("LightGBM (기존 설정)", f"num_leaves=63, min_child_samples=50, lr=0.05, 트리 {m.best_iteration_}개", va, te, time.time() - t)
    rows.append(row)
    tune_log.append({"모델": "LightGBM", "설정": "기존 설정", "적중률(val)": row["적중률(val)"], "AP(val)": row["AP(val)"]})

    # 4) LightGBM 무작위 탐색
    keys = list(LGBM_SPACE)
    combos = list(itertools.product(*LGBM_SPACE.values()))
    picks = rng.choice(len(combos), size=N_LGBM_TRIALS, replace=False)
    best = (row["적중률(val)"], m, {}, 0.0)
    for i in picks:
        params = dict(zip(keys, combos[i]))
        t = time.time()
        mm = fit_lgbm(params, tr, FEATURES, inner)
        score_val_test(lambda X: mm.predict_proba(X)[:, 1], va, te)
        h = val_hit(va)
        desc = ", ".join(f"{k}={v}" for k, v in params.items())
        tune_log.append({"모델": "LightGBM", "설정": desc, "적중률(val)": h, "AP(val)": average_precision_score(va["yk"], va["p"][va["keep"]])})
        print(f"  LightGBM {desc}: val 적중률 {h:.1%} (트리 {mm.best_iteration_}) [{time.time() - t:.0f}초]")
        if h > best[0]:
            best = (h, mm, params, time.time() - t)
    tuned, tuned_params = best[1], best[2]
    score_val_test(lambda X: tuned.predict_proba(X)[:, 1], va, te)
    desc = ", ".join(f"{k}={v}" for k, v in tuned_params.items()) or "기존 설정이 가장 좋음"
    row, curves["LightGBM (튜닝)"] = summarize("LightGBM (튜닝)", f"{desc}, 트리 {tuned.best_iteration_}개", va, te, best[3])
    rows.append(row)

    res = pd.DataFrame(rows)
    res.to_csv(reports / "model_compare.csv", index=False, encoding="utf-8-sig")
    pd.DataFrame(tune_log).to_csv(reports / "model_compare_tuning.csv", index=False, encoding="utf-8-sig")
    show = res.drop(columns="설정").copy()
    for col in ["적중률(val)", "적중률(test)", "정밀도(test)", "Accuracy(후보)", "Precision(후보)", "Recall(후보)", "F1(후보)"]:
        show[col] = (show[col] * 100).round(1)
    for col in ["AP(val)", "AP(test)", "ROC-AUC(test)"]:
        show[col] = show[col].round(3)
    print(f"\n[모델 비교] 기준값은 val에서 정밀도 {TARGET_PRECISION:.0%} 이상 중 적중률 최대 → test")
    print(show.to_string(index=False))

    # 5) 특징 묶음 하나씩 빼기 (튜닝된 LightGBM 설정)
    abl = [{"제외한 특징 묶음": f"없음 ({len(FEATURES)}개 전부)", "특징 수": len(FEATURES), "적중률(val)": row["적중률(val)"],
            "적중률(test)": row["적중률(test)"], "정밀도(test)": row["정밀도(test)"], "AP(test)": row["AP(test)"]}]
    for gname, gcols in GROUPS.items():
        if not set(gcols) & set(FEATURES):  # 서비스 피처에 없는 묶음은 건너뜀
            continue
        cols = [f for f in FEATURES if f not in gcols]
        mm = fit_lgbm(tuned_params, tr, cols, inner)
        score_val_test(lambda X: mm.predict_proba(X[cols])[:, 1], va, te)
        r, _ = summarize(gname, "", va, te, 0)
        abl.append({"제외한 특징 묶음": gname, "특징 수": len(cols), "적중률(val)": r["적중률(val)"],
                    "적중률(test)": r["적중률(test)"], "정밀도(test)": r["정밀도(test)"], "AP(test)": r["AP(test)"]})
        print(f"  - {gname} 제외: val 적중률 {r['적중률(val)']:.1%}, test 적중률 {r['적중률(test)']:.1%} @ {r['정밀도(test)']:.1%}")
    pd.DataFrame(abl).to_csv(reports / "model_compare_ablation.csv", index=False, encoding="utf-8-sig")

    # 특징 중요도 (튜닝된 LightGBM gain) + 로지스틱 계수
    imp = pd.Series(tuned.booster_.feature_importance("gain"), index=FEATURES)
    imp = (imp / imp.sum()).sort_values(ascending=False)
    pd.DataFrame({"gain 비율(LightGBM)": imp, "표준화 계수(로지스틱)": coef.reindex(imp.index)}).to_csv(
        reports / "feature_importance.csv", encoding="utf-8-sig")

    # 그림: test 적중률-정밀도 곡선
    fig, ax = plt.subplots(figsize=(7.5, 5))
    for name, ct in curves.items():
        ok = ct.dropna()
        ax.plot(ok["hit_rate"] * 100, ok["precision"] * 100, label=name, color=COLORS[name],
                lw=2.4 if "튜닝" in name else 1.6)
        r = res[res["모델"] == name].iloc[0]
        if not np.isnan(r["적중률(test)"]):
            ax.scatter(r["적중률(test)"] * 100, r["정밀도(test)"] * 100, color=COLORS[name], s=40, zorder=3)
    ax.axhline(TARGET_PRECISION * 100, color="#555", ls="--", lw=1)
    ax.text(0.5, TARGET_PRECISION * 100 + 0.3, "정밀도 95% 목표", fontsize=9, color="#555")
    ax.set_xlabel("적중률 (캐시로 처리한 문의 비율, %)")
    ax.set_ylabel("정밀도 (적중 중 같은 질문 비율, %)")
    ax.set_ylim(70, 100.5)
    ax.set_title("2단계 판정 모델 비교 (test, 점 = val에서 고른 기준값)")
    ax.grid(alpha=0.3)
    ax.legend(loc="lower left", fontsize=9)
    fig.tight_layout()
    fig.savefig(reports / "model_compare.png", dpi=150)

    fig, ax = plt.subplots(figsize=(7, 6))
    top = imp.head(15)[::-1]
    ax.barh(top.index, top.values * 100, color="#2a78d6")
    ax.set_xlabel("중요도 (gain 비율, %)")
    ax.set_title("LightGBM(튜닝) 특징 중요도 상위 15")
    ax.grid(axis="x", alpha=0.3)
    fig.tight_layout()
    fig.savefig(reports / "feature_importance.png", dpi=150)
    print(f"\n저장: {reports / 'model_compare.csv'}, model_compare_tuning.csv, model_compare_ablation.csv, feature_importance.csv, *.png")


if __name__ == "__main__":
    main()
