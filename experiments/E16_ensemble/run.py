"""E16 모델 앙상블: 단일 모델(LightGBM·랜덤 포레스트·로지스틱 회귀·MLP) vs 평균 앙상블 vs 스태킹.
피처(11개)·캐시·표본·기준값 선택(val, 정밀도 95% 이상 중 적중률 최대)은 운영과 같다.
- 단일 모델은 학습셋 후보의 90%(상담 해시 g != 0)로 학습 (LightGBM은 나머지 10%로 조기 종료, 운영과 동일)
- 평균 앙상블: 각 모델 확률의 평균
- 스태킹: 단일 모델들의 '떼어 둔 10%'(g == 0) 예측으로 로지스틱 회귀를 학습해 묶는다 (val·test는 쓰지 않음)
모델 간 예측 상관(test 후보)도 함께 본다: 상관이 높으면 섞어도 얻을 게 적다."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "_common"))
from base import *  # noqa: F401,F403
from sklearn.ensemble import RandomForestClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.neural_network import MLPClassifier
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
OUT = Path(__file__).resolve().parent
df = load(); b, tr_q, val, test = splits(df)
e = standard_embeddings(b, tr_q, val, test)
cache, C = prod_cache()
tr = prepare_set(tr_q, e["Etr"], cache, C); va = prepare_set(val, e["Ev"], cache, C); te = prepare_set(test, e["Et"], cache, C)
yk = tr["y"][tr["keep"]]
g = tr["q"]["consult_id"].map(lambda x: h(x, 10)).to_numpy()[tr["keep"]]
A, B = g != 0, g == 0
X = tr["X"].to_numpy(np.float32); Xa, Xb = X[A], X[B]
def full(p_cand, d):
    p = np.zeros(len(d["q"])); p[d["keep"]] = p_cand; return p
models = {}
t = time.time(); models["LightGBM (운영)"] = fit(tr); log("lgbm", round(time.time() - t))
t = time.time(); models["랜덤 포레스트"] = RandomForestClassifier(n_estimators=500, min_samples_leaf=5, max_features="sqrt", n_jobs=-1, random_state=SEED).fit(Xa, yk[A]); log("rf", round(time.time() - t))
t = time.time(); models["로지스틱 회귀"] = make_pipeline(StandardScaler(), LogisticRegression(C=10, max_iter=2000)).fit(Xa, yk[A]); log("lr", round(time.time() - t))
t = time.time(); models["MLP 신경망"] = make_pipeline(StandardScaler(), MLPClassifier(hidden_layer_sizes=(64, 32), early_stopping=True, max_iter=200, random_state=SEED)).fit(Xa, yk[A]); log("mlp", round(time.time() - t))
def pred(m, Xc):
    return m.predict_proba(pd.DataFrame(Xc, columns=tr["X"].columns) if hasattr(m, "booster_") else Xc)[:, 1]
Pv = {n: pred(m, va["X"].to_numpy(np.float32)) for n, m in models.items()}
Pt = {n: pred(m, te["X"].to_numpy(np.float32)) for n, m in models.items()}
Pb = {n: pred(m, Xb) for n, m in models.items()}
names = list(models)
rows = []
def add(name, pv, pt):
    m, _ = evaluate(full(pv, va), va, full(pt, te), te)
    rows.append(dict(모델=name, **m)); log(name, round(m["hit_test"], 4), round(m["prec_test"], 4))
for n in names:
    add(n, Pv[n], Pt[n])
add("평균: LightGBM + 랜덤 포레스트", (Pv[names[0]] + Pv[names[1]]) / 2, (Pt[names[0]] + Pt[names[1]]) / 2)
add("평균: 네 모델 전부", np.mean([Pv[n] for n in names], 0), np.mean([Pt[n] for n in names], 0))
add("평균: LightGBM + MLP", (Pv[names[0]] + Pv[names[3]]) / 2, (Pt[names[0]] + Pt[names[3]]) / 2)
meta = LogisticRegression(max_iter=1000).fit(np.column_stack([Pb[n] for n in names]), yk[B])
add("스태킹 (로지스틱 회귀로 묶기)", meta.predict_proba(np.column_stack([Pv[n] for n in names]))[:, 1],
    meta.predict_proba(np.column_stack([Pt[n] for n in names]))[:, 1])
r = pd.DataFrame(rows); r.to_csv(OUT / "results.csv", index=False, encoding="utf-8-sig")
corr = pd.DataFrame(Pt).corr(method="spearman"); corr.to_csv(OUT / "prediction_corr.csv", encoding="utf-8-sig")
pd.Series(meta.coef_[0], index=names).to_csv(OUT / "stacking_weights.csv", encoding="utf-8-sig")
# 상한: 정밀도 95%를 지키며 완벽히 맞히면 (후보 중 같은 질문 전부 + 허용되는 오답 5%)
pos = te["y"][te["keep"]].sum(); print(f"상한 적중률 ≈ {pos / 0.95 / len(te['q']):.2%}")
print(r[["모델", "threshold", "hit_val", "hit_test", "prec_test", "recall_test", "ap_test"]].round(4).to_string(index=False))
print(corr.round(3).to_string()); print(pd.Series(meta.coef_[0], index=names).round(3).to_string())
