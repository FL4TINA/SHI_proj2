"""5단계: 다양성 모델 C1~C5 학습(fit만), 설정 선택(tune AP), tune 진단표, 결합 대상 잠금."""
from common import *
import scipy.sparse as sp
import torch
import semantic_cache as sc
from scipy.stats import spearmanr
from sklearn.calibration import CalibratedClassifierCV
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score
from sklearn.neural_network import MLPClassifier
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from sklearn.svm import LinearSVC
from selection import select

F = pd.read_parquet(W / "feat_bge.parquet")
A = pd.read_parquet(W / "scores_A.parquet")
assert (F.qa_id.values == A.qa_id.values).all()
cache = pd.read_parquet(ROOT / "data" / "cache_intent_clean.parquet")
texts = pd.read_parquet(W / "texts.parquet").text.to_numpy()
Eb = np.load(W / "emb_bge.npy", mmap_mode="r")
pos = {t: i for i, t in enumerate(texts)}
crow = np.array([pos[t] for t in cache.rep_text])
y = F.y.to_numpy()
role = F.role.to_numpy()
fit, tune = role == "fit", role == "tune"
erow, cidx = F.emb_row.to_numpy(), F.c.to_numpy()
qtext, rtext = texts[erow], cache.rep_text.to_numpy()[cidx]
EVAL = ["fit", "tune", "audit", "test", "holdout"]
scores, trials = {}, []


def ap(p, m):
    return average_precision_score(y[m], p[m])


# ---- C1 kNN: 캐시 구축 표본 20만 BGE 벡터(운영 저장본)에서 이웃 50개
df = load_df()
T = df[df.split == "T"]
b = T.loc[sc.stable_order(T.qa_id, "build").nsmallest(200_000).index].reset_index(drop=True)
EB = torch.tensor(sc.embed(b.text, ROOT / "data" / "emb_build.npz"), dtype=torch.float16, device="cuda")
bint = b.intent_clean.to_numpy()
need = ~np.isin(role, ["fit", "stop"])
Q = erow[need]
nbr = np.empty((need.sum(), 50), np.int64)
for a in range(0, len(Q), 8192):
    q = torch.tensor(Eb[Q[a:a + 8192]].astype(np.float32), dtype=torch.float16, device="cuda")
    nbr[a:a + 8192] = torch.topk(q @ EB.T, 50, dim=1).indices.cpu().numpy()
del EB
torch.cuda.empty_cache()
target = cache.intent.to_numpy()[cidx[need]]
for k in [5, 20, 50]:
    p = np.full(len(F), np.nan)
    p[need] = (bint[nbr[:, :k]] == target[:, None]).mean(1)
    trials.append(("C1_kNN", f"k={k}", ap(p, tune)))
    scores[("C1_kNN", f"k={k}")] = p
log("C1 done")

# ---- C2 문자 2~4-gram TF-IDF 쌍 특징 + 로지스틱 회귀
vec = TfidfVectorizer(analyzer="char_wb", ngram_range=(2, 4), max_features=100_000, sublinear_tf=True, dtype=np.float32)
vec.fit(np.concatenate([qtext[fit], cache.rep_text.to_numpy()]))


def pair_sparse(m):
    Xq, Xr = vec.transform(qtext[m]), vec.transform(rtext[m])
    return sp.hstack([Xq.multiply(Xr), abs(Xq - Xr)]).tocsr()


X2 = {r: pair_sparse(role == r) for r in EVAL}
for C in [1.0, 10.0]:
    t = time.time()
    m = LogisticRegression(C=C, solver="liblinear", max_iter=1000).fit(X2["fit"], y[fit])
    p = np.full(len(F), np.nan)
    for r, X in X2.items():
        p[role == r] = m.predict_proba(X)[:, 1]
    trials.append(("C2_char_tfidf_lr", f"C={C}", ap(p, tune)))
    scores[("C2_char_tfidf_lr", f"C={C}")] = p
    log("C2", C, round(time.time() - t))
del X2


# ---- C3 / C5 임베딩 쌍 [q*r, |q-r|]
def pair_dense(idx):
    q = Eb[erow[idx]].astype(np.float32)
    r = Eb[crow[cidx[idx]]].astype(np.float32)
    return np.hstack([q * r, np.abs(q - r)])


fit_idx = np.where(fit)[0]
sc3 = StandardScaler().fit(pair_dense(fit_idx))
X3 = sc3.transform(pair_dense(fit_idx)).astype(np.float32)


def score_all(model):
    p = np.full(len(F), np.nan)
    for r in EVAL:
        idx = np.where(role == r)[0]
        for a in range(0, len(idx), 50_000):
            j = idx[a:a + 50_000]
            p[j] = model.predict_proba(sc3.transform(pair_dense(j)).astype(np.float32))[:, 1]
    return p


for C in [0.1, 1.0]:
    t = time.time()
    m = LogisticRegression(C=C, max_iter=300).fit(X3, y[fit])
    p = score_all(m)
    trials.append(("C3_embpair_lr", f"C={C}", ap(p, tune)))
    scores[("C3_embpair_lr", f"C={C}")] = p
    log("C3", C, round(time.time() - t))
for C in [0.1, 1.0]:
    t = time.time()
    m = CalibratedClassifierCV(LinearSVC(C=C, dual=False, max_iter=2000), method="sigmoid", cv=3).fit(X3, y[fit])
    p = score_all(m)
    trials.append(("C5_linsvm_cal", f"C={C}", ap(p, tune)))
    scores[("C5_linsvm_cal", f"C={C}")] = p
    log("C5", C, round(time.time() - t))
del X3

# ---- C4 MLP (11개 피처)
for hdim in [32, 64]:
    m = make_pipeline(StandardScaler(), MLPClassifier(hidden_layer_sizes=(hdim,), early_stopping=True,
                                                      validation_fraction=0.1, max_iter=200, random_state=42))
    m.fit(F.loc[fit, FEATURES], y[fit])
    p = m.predict_proba(F[FEATURES])[:, 1]
    trials.append(("C4_mlp", f"hidden={hdim}", ap(p, tune)))
    scores[("C4_mlp", f"hidden={hdim}")] = p
log("C4 done")

# ---- 설정 선택: 모델별 tune AP 최대
tr = pd.DataFrame(trials, columns=["model", "setting", "tune_AP"])
tr.to_csv(R / "c_setting_trials.csv", index=False, encoding="utf-8-sig")
chosen = tr.loc[tr.groupby("model").tune_AP.idxmax()].set_index("model")
out = pd.DataFrame({"qa_id": F.qa_id, "role": role, "y": y, "LightGBM": A.A.to_numpy()})
for mname, r in chosen.iterrows():
    out[mname] = scores[(mname, r.setting)]
out.to_parquet(W / "scores_C.parquet", index=False)

# ---- tune 진단
T_ = out[tune]
L, yl = T_.LightGBM.to_numpy(), T_.y.to_numpy()
Lwrong = (L >= 0.5).astype(int) != yl
models = list(chosen.index)
diag = []
for mname in ["LightGBM"] + models:
    p = T_[mname].to_numpy()
    sel = select(p, yl)
    d = dict(model=mname, setting=chosen.setting.get(mname, "A 설정1"), tune_AP=average_precision_score(yl, p),
             thr95=sel["threshold"], recs95=sel["recs"], coverage95=sel["coverage"], precision95=sel["precision"])
    if mname != "LightGBM":
        d.update(pearson_vs_LGBM=np.corrcoef(L, p)[0, 1], spearman_vs_LGBM=spearmanr(L, p).correlation,
                 disagree_05=((L >= 0.5) != (p >= 0.5)).mean(),
                 right_when_LGBM_wrong=((p[Lwrong] >= 0.5).astype(int) == yl[Lwrong]).mean())
    diag.append(d)
diag = pd.DataFrame(diag)
diag.to_csv(R / "c_diagnostics_tune.csv", index=False, encoding="utf-8-sig")
corr = T_[["LightGBM"] + models].corr()
corr.to_csv(R / "c_corr_pearson_tune.csv", encoding="utf-8-sig")
T_[["LightGBM"] + models].corr(method="spearman").to_csv(R / "c_corr_spearman_tune.csv", encoding="utf-8-sig")
dis = pd.DataFrame({a: {b: ((T_[a] >= 0.5) != (T_[b] >= 0.5)).mean() for b in ["LightGBM"] + models} for a in ["LightGBM"] + models})
dis.to_csv(R / "c_disagree05_tune.csv", encoding="utf-8-sig")

# ---- 결합 대상 잠금 (결합 전)
gate = {}
dg = diag.set_index("model")
for mname in models:
    r = dg.loc[mname]
    reasons = []
    if not r.pearson_vs_LGBM < 0.98:
        reasons.append(f"LightGBM과 상관 {r.pearson_vs_LGBM:.4f} >= 0.98")
    if not r.tune_AP >= 0.80:
        reasons.append(f"tune AP {r.tune_AP:.4f} < 0.80")
    if mname == "C5_linsvm_cal" and corr.loc["C5_linsvm_cal", "C3_embpair_lr"] >= 0.98:
        reasons.append(f"C3와 상관 {corr.loc['C5_linsvm_cal', 'C3_embpair_lr']:.4f} >= 0.98")
    gate[mname] = {"setting": chosen.setting[mname], "pass": not reasons, "reasons": reasons,
                   "tune_AP": round(float(r.tune_AP), 6), "pearson_vs_LGBM": round(float(r.pearson_vs_LGBM), 6)}
(R / "locks").mkdir(exist_ok=True)
pth = R / "locks" / "combination_gate.json"
json.dump(gate, open(pth, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
(R / "locks" / "combination_gate.sha256").write_text(sha256_file(pth) + "  " + time.strftime("%F %T") + "\n")
print(tr.to_string(index=False))
print(diag.round(4).to_string(index=False))
print(json.dumps(gate, ensure_ascii=False, indent=1))
