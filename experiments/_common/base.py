"""실험 공통 도구. 운영 코드(semantic_cache.py, verifier.py)의 함수를 그대로 불러 써서 운영과 같은 방식으로 비교한다.

- 운영 파일(data/, reports/)은 읽기만 한다. 실험 결과는 각 실험 폴더에, 새로 계산한 임베딩은 experiments/_cache/에 저장한다.
- 표본·분할·학습 방식은 운영과 같다: 캐시용 20만(해시 순서), 판정 학습용 20만(캐시에 안 쓴 문의), val/test(상담 해시 반분),
  LightGBM 조기 종료는 학습셋 안 10%, 기준값은 val에서 '정밀도 95% 이상 중 적중률 최대'.
"""
import hashlib
import sys
import time
from pathlib import Path

import lightgbm as lgb
import numpy as np
import pandas as pd
from sklearn.decomposition import PCA
from sklearn.metrics import average_precision_score

ROOT = Path(__file__).resolve().parents[2]  # chat_cache/
sys.path.insert(0, str(ROOT))
import semantic_cache as sc  # noqa: E402
import verifier as vf  # noqa: E402

DATA = ROOT / "data"
EXP = ROOT / "experiments"
CACHE_DIR = EXP / "_cache"
CACHE_DIR.mkdir(exist_ok=True)
SEED = sc.SEED
GRID_P = np.round(np.arange(0.0, 1.0001, 0.01), 2)
GRID_S = np.round(np.arange(0.80, 1.001, 0.005), 3)
LGBM_BASE = dict(n_estimators=2000, learning_rate=0.05, num_leaves=63, min_child_samples=50, subsample=0.8,
                 subsample_freq=1, colsample_bytree=0.8)  # verifier.py와 같은 설정
COLS = ["consult_id", "qa_id", "split", "category", "text", "reply", "reply_tmpl", "reply_has_fact", "norm",
        "intent", "intent_clean"]


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def h(x, mod):
    return int(hashlib.md5(x.encode()).hexdigest(), 16) % mod


# ---------------------------------------------------------------- 데이터
def load(label="intent_clean", cols=COLS):
    """운영 load_shop과 같지만 필요한 열만 읽는다. intent = 정답 라벨, intent_raw = 원래 라벨."""
    df = pd.read_parquet(DATA / "shop_qa.parquet", columns=cols)
    df["intent_raw"] = df["intent"]
    if label != "intent":
        df["intent"] = df[label]
    return df[df["intent"].notna() & (df["text"] != "")].reset_index(drop=True)


def splits(df, n_build=sc.N_BUILD, n_train=vf.N_TRAIN):
    """운영과 같은 표본: b(캐시용), tr(판정 학습용), val, test."""
    train = df[df["split"] == "T"]
    b = train.loc[sc.stable_order(train["qa_id"], "build").nsmallest(min(n_build, len(train))).index].reset_index(drop=True)
    rest = train[~train["text"].isin(set(b["text"]))]
    tr = rest.loc[sc.stable_order(rest["qa_id"], "verifier").nsmallest(min(n_train, len(rest))).index].reset_index(drop=True)
    v = df[df["split"] == "V"].reset_index(drop=True)
    half = v["consult_id"].map(lambda x: h(x, 2))
    return b, tr, v[half == 0].reset_index(drop=True), v[half == 1].reset_index(drop=True)


def emb(texts, name):
    """운영 임베딩 저장본(data/emb_*.npz)과 문장 목록이 같으면 그대로 쓰고, 다르면 experiments/_cache/에 새로 계산해 둔다."""
    prod = DATA / f"emb_{name}.npz"
    if prod.exists():
        texts_s = pd.Series(texts, dtype=str)
        key = hashlib.md5("\n".join(texts_s.drop_duplicates().tolist()).encode()).hexdigest()
        if str(np.load(prod)["key"]) == key:
            return sc.embed(texts, prod)
    return sc.embed(texts, CACHE_DIR / f"emb_{name}.npz")


def standard_embeddings(b, tr, val, test):
    return dict(E=emb(b["text"], "build"), R=emb(b["reply_tmpl"], "build_reply"),
                Etr=emb(tr["text"], "train_q"), Ev=emb(val["text"], "val"), Et=emb(test["text"], "test"))


# ---------------------------------------------------------------- 캐시
def reduce(E, pca_dim):
    if not pca_dim:
        return E / np.linalg.norm(E, axis=1, keepdims=True)
    Z = PCA(n_components=pca_dim, random_state=SEED).fit_transform(E)
    return Z / np.linalg.norm(Z, axis=1, keepdims=True)


def select_dbscan(Z, b, eps_grid=sc.EPS_GRID, ms_grid=sc.MIN_SAMPLES_GRID, min_purity=sc.MIN_PURITY, n_tune=sc.N_TUNE):
    """운영과 같은 규칙: 5만 표본에서 순도 85% 이상 중 군집 포함 비율 최대."""
    rng = np.random.default_rng(SEED)
    tune = rng.choice(len(b), size=min(n_tune, len(b)), replace=False)
    rows = []
    for eps in eps_grid:
        for ms in ms_grid:
            lab = sc.run_dbscan(Z[tune], b["norm"].to_numpy()[tune], eps, ms)
            k, cov, pur = sc.cluster_quality(lab, b["intent"].to_numpy()[tune])
            rows.append(dict(eps=eps, min_samples=ms, clusters=k, coverage=cov, purity=pur))
    g = pd.DataFrame(rows)
    ok = g[g["purity"] >= min_purity]
    best = (ok if len(ok) else g).sort_values("coverage", ascending=False).iloc[0]
    return float(best["eps"]), int(best["min_samples"]), g


def build(b, E, R, Z=None, eps=0.25, ms=5, labels=None):
    """캐시(군집 대표 문의·답장 틀·순도 등)와 대표 문의 임베딩 C. labels를 주면 DBSCAN 대신 그 군집 번호를 쓴다."""
    b = b.copy()
    b["cluster"] = labels if labels is not None else sc.run_dbscan(Z, b["norm"].to_numpy(), eps, ms)
    cache = sc.build_cache(b, E, R)
    C = E[cache["rep_idx"].to_numpy()]
    k, cov, pur = sc.cluster_quality(b["cluster"].to_numpy(), b["intent"].to_numpy())
    return cache, C, dict(clusters=k, coverage=cov, purity=pur)


def prod_cache():
    """운영 캐시 (맞춤법 교정된 답장 틀 포함)."""
    return pd.read_parquet(DATA / "cache_intent_clean.parquet"), np.load(DATA / "cache_emb_intent_clean.npy")


# ---------------------------------------------------------------- 판정 모델
def prepare_set(q, Q, cache, C, s_min=vf.S_MIN, cols=None, y=None):
    s1, s2, c = vf.top2(Q, C)
    keep = s1 >= s_min
    if y is None:
        y = (q["intent"].to_numpy() == cache["intent"].to_numpy()[c]).astype(int)
    X = vf.features(q[keep].reset_index(drop=True), s1[keep], s2[keep], c[keep], cache, cols=cols)
    return dict(q=q, s1=s1, c=c, keep=keep, y=np.asarray(y), X=X)


def fit(tr, seed=SEED, y_train=None, params=None):
    yk = (tr["y"] if y_train is None else np.asarray(y_train))[tr["keep"]]
    g = tr["q"]["consult_id"].map(lambda x: h(x, 10)).to_numpy()[tr["keep"]]
    clf = lgb.LGBMClassifier(**{**LGBM_BASE, **(params or {})}, metric="average_precision", random_state=seed, verbose=-1)
    clf.fit(tr["X"][g != 0], yk[g != 0], eval_set=[(tr["X"][g == 0], yk[g == 0])],
            callbacks=[lgb.early_stopping(100, verbose=False)])
    return clf


def score(clf, d):
    p = np.zeros(len(d["q"]))
    if d["keep"].any():
        p[d["keep"]] = clf.predict_proba(d["X"])[:, 1]
    return p


def evaluate(p_val, va, p_test, te, grid=GRID_P, target=sc.TARGET_PRECISION):
    """val에서 기준값을 골라 test에 적용. 지표는 운영 결과정리와 같은 정의."""
    cv = vf.curve_from_scores(p_val, va["keep"], va["y"], len(va["q"]), grid)
    ct = vf.curve_from_scores(p_test, te["keep"], te["y"], len(te["q"]), grid)
    pk = sc.pick(cv, target)
    k, yk = te["keep"], te["y"][te["keep"]]
    out = dict(cand_test=k.mean(), pos_rate=yk.mean() if k.any() else np.nan,
               ap_test=average_precision_score(yk, p_test[k]) if k.any() and yk.min() != yk.max() else np.nan)
    if pk is None:
        return {**out, "threshold": np.nan, "hit_val": 0.0, "hit_test": np.nan, "prec_test": np.nan, "recall_test": np.nan}, ct
    t = pk["threshold"]
    at = ct[ct["threshold"] == t].iloc[0]
    pred = p_test[k] >= t
    recall = (pred & (yk == 1)).sum() / max((yk == 1).sum(), 1)
    return {**out, "threshold": t, "hit_val": pk["hit_rate"], "hit_test": at["hit_rate"], "prec_test": at["precision"],
            "recall_test": recall}, ct


def run_judge(cache, C, tr_q, Etr, va_q, Ev, te_q, Et, s_min=vf.S_MIN, cols=None, seed=SEED, y_train=None):
    """캐시 하나로 판정 모델을 학습하고 val 기준값 → test 성적."""
    tr = prepare_set(tr_q, Etr, cache, C, s_min, cols)
    va = prepare_set(va_q, Ev, cache, C, s_min, cols)
    te = prepare_set(te_q, Et, cache, C, s_min, cols)
    clf = fit(tr, seed, y_train)
    pv, pt = score(clf, va), score(clf, te)
    m, ct = evaluate(pv, va, pt, te)
    return m, dict(tr=tr, va=va, te=te, clf=clf, pv=pv, pt=pt, curve=ct)


# ---------------------------------------------------------------- 보고
def pct(x, d=1):
    return "—" if x is None or (isinstance(x, float) and np.isnan(x)) else f"{x * 100:.{d}f}%"


def md_table(df):
    cols = list(df.columns)
    lines = ["| " + " | ".join(map(str, cols)) + " |", "|" + "---|" * len(cols)]
    for r in df.itertuples(index=False):
        lines.append("| " + " | ".join(str(v) for v in r) + " |")
    return "\n".join(lines)


def write_md(folder, text):
    p = Path(folder) / "결과.md"
    p.write_text(text.strip() + "\n", encoding="utf-8")
    log("저장:", p)


def patched_emb(E, texts, mask, name):
    """E 중 mask 위치만 새 문장(texts[mask])으로 다시 임베딩해 바꾼 복사본 (바뀐 행만 계산해 시간을 아낀다)."""
    E2 = E.copy()
    if mask.any():
        E2[mask] = emb(pd.Series(texts)[mask].reset_index(drop=True), name)
    return E2
