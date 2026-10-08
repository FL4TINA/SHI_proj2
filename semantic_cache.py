"""[실행 순서 3/5] 캐시 만들기: 당근 시맨틱 캐싱 재현(비지도 학습) + 유사도만 쓸 때의 정밀도 측정.

입력: data/shop_qa.parquet (intent_clean 열까지 있는 상태)
출력: data/cache_intent_clean.parquet (캐시 = 군집 대표 문의·답장 틀), data/cache_emb_intent_clean.npy (대표 문의 임베딩),
      data/emb_*.npz (임베딩 저장본, 다시 실행하면 재사용), reports/intent_clean/ (결과 표·그림)
끝에서 fix_templates.py를 자동으로 불러 답장 틀 맞춤법을 고친다.
다음 단계: verifier.py

  build  : 학습셋 고객 문의 → bge-m3 임베딩 → PCA(50차원) → DBSCAN → 군집별 대표 문의·대표 답장 틀
  lookup : 새 문의와 가장 가까운 대표 문의의 코사인 유사도가 기준값 이상이면 캐시 적중
  eval   : 기준값별 적중률(원문 방식) + 적중의 정확도(문의 인텐트 = 군집 인텐트)
           정확도 95% 이상을 지키는 기준값을 val에서 고르고 test에 적용

실행 (bge-m3는 PyTorch 2.6 이상 필요 → chat_cache 전용 가상환경):
  chat_cache/.venv/Scripts/python.exe chat_cache/semantic_cache.py
"""
import hashlib
import time
from pathlib import Path

import matplotlib
import numpy as np
import pandas as pd
from sklearn.cluster import DBSCAN
from sklearn.decomposition import PCA

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

import fix_templates  # noqa: E402

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
REPORTS = ROOT / "reports"
EMB_MODEL = "BAAI/bge-m3"
SEED = 42
N_BUILD = 200_000          # 캐시 구성에 쓰는 학습셋 문의 수 (DBSCAN 메모리·시간 때문에 표본)
N_TUNE = 50_000            # DBSCAN 파라미터 탐색용 표본
PCA_DIM = 50               # 원문: 약 50차원
EPS_GRID = [0.10, 0.15, 0.20, 0.25]
MIN_SAMPLES_GRID = [5, 10]
MIN_PURITY = 0.85          # 파라미터 선택 조건: 군집 인텐트 순도(가중 평균)
TARGET_PRECISION = 0.95
THRESHOLDS = np.round(np.arange(0.50, 0.981, 0.01), 2)
# 캐시에 넣을 군집의 인텐트 순도 하한 (학습셋 기준, 0 = 거르지 않음).
# "네"처럼 앞 대화에 따라 뜻이 바뀌는 발화는 군집 순도가 낮다('네' 군집 18%) → 캐시하지 않고 LLM으로 보낸다
PURITY_GRID = [0.0, 0.8, 0.9, 0.95]
plt.rcParams["font.family"] = "Malgun Gothic"
plt.rcParams["axes.unicode_minus"] = False
COLORS = ["#2a78d6", "#eb6834", "#1baf7a", "#eda100"]


# ---------------------------------------------------------------- 임베딩
_model = None


def embed(texts, path):
    """중복을 빼고 임베딩, 같은 텍스트 목록이면 저장된 결과를 다시 쓴다."""
    global _model
    texts = pd.Series(texts, dtype=str)
    uniq = texts.drop_duplicates().tolist()
    key = hashlib.md5("\n".join(uniq).encode()).hexdigest()
    if path.exists():
        saved = np.load(path)
        if str(saved["key"]) == key:
            E = saved["emb"]
            return E[pd.Index(uniq).get_indexer(texts)]
    if _model is None:
        from sentence_transformers import SentenceTransformer
        _model = SentenceTransformer(EMB_MODEL, device="cuda")
        _model.half()
        _model.max_seq_length = 128
    t = time.time()
    E = _model.encode(uniq, batch_size=256, normalize_embeddings=True, convert_to_numpy=True).astype(np.float32)
    print(f"  임베딩 {len(uniq):,}개 {time.time() - t:.0f}초")
    np.savez(path, emb=E, key=key)
    return E[pd.Index(uniq).get_indexer(texts)]


# ---------------------------------------------------------------- 캐시 구성
def run_dbscan(Z, norm, eps, min_samples):
    """같은 정규화 문장은 한 점으로 합치고 등장 횟수를 가중치로 준다 (메모리 절약)."""
    uniq, inv, cnt = np.unique(norm, return_inverse=True, return_counts=True)
    first = pd.Series(np.arange(len(norm))).groupby(inv).first().to_numpy()
    labels_u = DBSCAN(eps=eps, min_samples=min_samples, n_jobs=-1).fit(Z[first], sample_weight=cnt).labels_
    return labels_u[inv]


def cluster_quality(labels, intents):
    m = labels >= 0
    if not m.any():
        return 0, 0.0, 0.0
    d = pd.DataFrame({"c": labels[m], "i": intents[m]})
    top = d.groupby("c")["i"].agg(lambda s: s.value_counts().iloc[0])
    return labels[m].max() + 1, m.mean(), top.sum() / m.sum()


def build_cache(b, E, R):
    """군집마다 대표 문의(중심에 가장 가까운 문의)와 대표 답장 틀(답장들 중심에 가장 가까운 것)."""
    rows = []
    for c, idx in b.groupby("cluster").indices.items():  # b는 0..n-1 인덱스라 위치 = 행 번호
        if c < 0:  # DBSCAN 노이즈
            continue
        cen = E[idx].mean(0)
        rep = idx[np.argmax(E[idx] @ cen)]
        has_reply = idx[b["reply_tmpl"].to_numpy()[idx] != ""]
        if len(has_reply):
            rc = R[has_reply].mean(0)
            rc_n = rc / np.linalg.norm(rc)
            sims = R[has_reply] @ rc_n
            order = has_reply[np.argsort(-sims)]
            replies = list(dict.fromkeys(b["reply_tmpl"].to_numpy()[order]))[:2]  # 원문: 추천 문장 2개 이상
            consistency = float(sims.mean())
        else:
            replies, consistency = [], 0.0
        it = b["intent"].to_numpy()[idx]
        vc = pd.Series(it).value_counts()
        rows.append({"cluster": c, "size": len(idx), "rep_text": b["text"].to_numpy()[rep], "rep_idx": rep,
                     "intent": vc.index[0], "purity": vc.iloc[0] / len(idx),
                     "category": pd.Series(b["category"].to_numpy()[idx]).value_counts().index[0],
                     "reply1": replies[0] if replies else "", "reply2": replies[1] if len(replies) > 1 else "",
                     "consistency": consistency,
                     "fact_rate": b["reply_has_fact"].to_numpy()[idx].mean()})
    return pd.DataFrame(rows)


# ---------------------------------------------------------------- 조회·평가
def lookup(Q, q_cat, cache, C, same_category):
    """가장 가까운 대표 문의 (same_category=True면 같은 업종 군집 안에서만: 원문의 메타데이터 필터링)."""
    best_s = np.full(len(Q), -1.0, dtype=np.float32)
    best_c = np.full(len(Q), -1)
    cats = cache["category"].to_numpy()
    for a in range(0, len(Q), 20_000):
        S = Q[a:a + 20_000] @ C.T
        if same_category:
            S = np.where(q_cat[a:a + 20_000, None] == cats[None, :], S, -1.0)
        best_c[a:a + 20_000] = S.argmax(1)
        best_s[a:a + 20_000] = S.max(1)
    return best_s, best_c


def sweep(q, s, c, cache, min_purity=0.0):
    ok_entry = (cache["purity"].to_numpy() >= min_purity)[c]
    correct = q["intent"].to_numpy() == cache["intent"].to_numpy()[c]
    rows = []
    for t in THRESHOLDS:
        hit = (s >= t) & ok_entry
        rows.append({"threshold": t, "hit_rate": hit.mean(),
                     "precision": correct[hit].mean() if hit.any() else np.nan,
                     "hit_fact_share": q["reply_has_fact"].to_numpy()[hit].mean() if hit.any() else np.nan})
    return pd.DataFrame(rows)


def pick(curve, target=TARGET_PRECISION):
    """정확도 target 이상인 기준값 중 적중률 최대."""
    ok = curve[curve["precision"] >= target]
    return ok.sort_values(["hit_rate", "threshold"], ascending=[False, True]).iloc[0] if len(ok) else None


def exact_cache(b, q):
    """기존 캐싱(원문의 비교 대상): 정규화 문장이 캐시 구성 데이터에 똑같이 있으면 적중, 그 문장의 최다 인텐트로 판정."""
    maj = b.groupby("norm")["intent"].agg(lambda s: s.value_counts().index[0])
    m = q["norm"].map(maj)
    hit = m.notna().to_numpy()
    return hit.mean(), (m[hit] == q["intent"][hit]).mean()


def stable_order(ids, salt):
    """ID를 해시해 정렬 키로 쓴다. 무작위 표본과 달리 데이터에 행이 추가·삭제돼도 기존 행끼리의 순서가 그대로라,
    다시 실행해도 표본(→ 캐시·답장 틀)이 거의 바뀌지 않는다."""
    return ids.map(lambda x: int(hashlib.md5(f"{salt}|{x}".encode()).hexdigest()[:12], 16))


def label_paths(label):
    """정답 라벨별로 캐시 파일과 보고서 폴더를 나눈다 (원래 라벨 결과는 reports/raw_label/)."""
    out = REPORTS / label
    out.mkdir(parents=True, exist_ok=True)
    return out, DATA / f"cache_{label}.parquet", DATA / f"cache_emb_{label}.npy"


def load_shop(label):
    """정답으로 쓸 라벨 열을 'intent'로 둔다 (intent / intent_clean / intent_clean30)."""
    df = pd.read_parquet(DATA / "shop_qa.parquet")
    df["intent"] = df[label]
    return df[df["intent"].notna() & (df["text"] != "")].reset_index(drop=True)


def main():
    global REPORTS
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--label", default="intent_clean", choices=["intent", "intent_clean", "intent_clean30"],
                    help="정답 라벨: 원래 인텐트 / 정리된 인텐트(label_clean.py, 기준 0.1) / 보수적 정리(0.3)")
    label = ap.parse_args().label
    REPORTS, cache_path, cache_emb_path = label_paths(label)
    rng = np.random.default_rng(SEED)
    df = load_shop(label)
    train = df[df["split"] == "T"]
    b = train.loc[stable_order(train["qa_id"], "build").nsmallest(min(N_BUILD, len(train))).index].reset_index(drop=True)
    v = df[df["split"] == "V"].reset_index(drop=True)
    half = v["consult_id"].map(lambda x: int(hashlib.md5(x.encode()).hexdigest(), 16) % 2)
    val, test = v[half == 0].reset_index(drop=True), v[half == 1].reset_index(drop=True)
    print(f"캐시 구성(학습셋 표본) {len(b):,}, 기준값 결정(val) {len(val):,}, 평가(test) {len(test):,} — 상담 단위 분할")

    print("[임베딩]")
    E = embed(b["text"], DATA / "emb_build.npz")
    R = embed(b["reply_tmpl"], DATA / "emb_build_reply.npz")
    QV = embed(val["text"], DATA / "emb_val.npz")
    QT = embed(test["text"], DATA / "emb_test.npz")

    print("[PCA + DBSCAN 파라미터 탐색]")
    pca = PCA(n_components=PCA_DIM, random_state=SEED).fit(E)
    Z = pca.transform(E)
    Z /= np.linalg.norm(Z, axis=1, keepdims=True)
    print(f"  PCA {E.shape[1]}→{PCA_DIM}차원, 설명 분산 {pca.explained_variance_ratio_.sum():.1%}")
    tune = rng.choice(len(b), size=min(N_TUNE, len(b)), replace=False)
    grid = []
    for eps in EPS_GRID:
        for ms in MIN_SAMPLES_GRID:
            t = time.time()
            lab = run_dbscan(Z[tune], b["norm"].to_numpy()[tune], eps, ms)
            k, cov, pur = cluster_quality(lab, b["intent"].to_numpy()[tune])
            grid.append({"eps": eps, "min_samples": ms, "군집 수": k, "군집 포함 비율": cov, "인텐트 순도": pur,
                         "초": round(time.time() - t, 1)})
            print(f"  eps={eps:.2f} min_samples={ms:2d}: 군집 {k:,}개, 군집 포함 {cov:.1%}(노이즈 {1 - cov:.1%}), 순도 {pur:.1%}")
    grid = pd.DataFrame(grid)
    grid.to_csv(REPORTS / "dbscan_grid.csv", index=False, encoding="utf-8-sig")
    ok = grid[grid["인텐트 순도"] >= MIN_PURITY]
    best = (ok if len(ok) else grid).sort_values("군집 포함 비율", ascending=False).iloc[0]
    print(f"  선택: eps={best.eps}, min_samples={int(best.min_samples)} (순도 {MIN_PURITY:.0%} 이상 중 군집 포함 최대)")

    t = time.time()
    b["cluster"] = run_dbscan(Z, b["norm"].to_numpy(), best.eps, int(best.min_samples))
    k, cov, pur = cluster_quality(b["cluster"].to_numpy(), b["intent"].to_numpy())
    print(f"[DBSCAN 전체 {len(b):,}개] 군집 {k:,}개, 군집 포함 {cov:.1%}, 순도 {pur:.1%} ({time.time() - t:.0f}초)")
    cache = build_cache(b, E, R)
    C = E[cache["rep_idx"].to_numpy()]
    cache.to_parquet(cache_path, index=False)  # 2단계 판정(verifier.py)이 같은 캐시를 쓴다
    fix_templates.run(label)  # 답장 틀 맞춤법 교정 (원문은 reply1_raw/reply2_raw에 남는다)
    cache = pd.read_parquet(cache_path)
    np.save(cache_emb_path, C)
    b[["text"]].to_parquet(DATA / "build_texts.parquet", index=False)
    cache.drop(columns="rep_idx").sort_values("size", ascending=False).to_csv(
        REPORTS / "cache_entries.csv", index=False, encoding="utf-8-sig")

    # ---- 평가
    results, curves, hits = [], {}, {}
    eh, ep = exact_cache(b, test)
    results.append({"방식": "기존 캐싱(문장 완전 일치)", "기준값": "-", "적중률(test)": eh, "정확도(test)": ep})
    for same_cat, label in [(False, "시맨틱 캐시"), (True, "시맨틱 캐시 + 업종 필터")]:
        sv, cv = lookup(QV, val["category"].to_numpy(), cache, C, same_cat)
        st, ct = lookup(QT, test["category"].to_numpy(), cache, C, same_cat)
        hits[label] = (st, ct)
        for g in PURITY_GRID:
            name = label + (f" + 군집 순도≥{g}" if g else "")
            curve_v, curve_t = sweep(val, sv, cv, cache, g), sweep(test, st, ct, cache, g)
            curves[name] = curve_t
            p = pick(curve_v)
            row = {"방식": name}
            if p is not None:
                at = curve_t[curve_t["threshold"] == p["threshold"]].iloc[0]
                row.update({"기준값": p["threshold"], "적중률(test)": at["hit_rate"], "정확도(test)": at["precision"],
                            "적중 중 사실 포함 답장(test)": at["hit_fact_share"]})
            else:
                row.update({"기준값": "정확도 95% 불가"})
            # 원문 방식: 기준값 0.65 고정
            a65 = curve_t[curve_t["threshold"] == 0.65].iloc[0]
            row.update({"[원문식 0.65] 적중률": a65["hit_rate"], "[원문식 0.65] 정확도": a65["precision"]})
            results.append(row)
    res = pd.DataFrame(results)
    res.to_csv(REPORTS / "results.csv", index=False, encoding="utf-8-sig")
    pd.concat([c.assign(방식=n) for n, c in curves.items()]).to_csv(REPORTS / "curves.csv", index=False, encoding="utf-8-sig")

    show = res.copy()
    for col in show.columns:
        if col not in ("방식", "기준값"):
            show[col] = (pd.to_numeric(show[col], errors="coerce") * 100).round(1)
    pd.options.display.width = 250
    pd.options.display.max_columns = 20
    print("\n[결과] (%, 기준값은 val에서 정확도 95% 이상 중 적중률 최대 → test에 적용)")
    print(show.to_string(index=False))

    print("\n[원문 방식 표: 기준값별 적중률·정확도 — 시맨틱 캐시, test]")
    cur = curves["시맨틱 캐시"]
    print(cur[cur["threshold"].isin([0.55, 0.6, 0.65, 0.7, 0.75, 0.8, 0.85, 0.9, 0.95])]
          .assign(hit_rate=lambda x: (x.hit_rate * 100).round(1), precision=lambda x: (x.precision * 100).round(1))
          [["threshold", "hit_rate", "precision"]].to_string(index=False))

    fig, ax = plt.subplots(figsize=(7.5, 5), dpi=150)
    for (n, c), col in zip([(n, c) for n, c in curves.items() if n.endswith(("캐시", "필터", "≥0.9"))], COLORS):
        ax.plot(c["hit_rate"] * 100, c["precision"] * 100, color=col, lw=2, label=n)
    ax.axhline(TARGET_PRECISION * 100, color="#9a9893", lw=1, ls="--")
    ax.set_xlabel("캐시 적중률 = LLM 호출 절감률 (%)")
    ax.set_ylabel("적중 정확도: 인텐트 일치 (%)")
    ax.set_title("시맨틱 캐시: 적중률 vs 정확도 (test, 기준값 0.50~0.98)", fontsize=11, loc="left")
    ax.grid(color="#e4e3df", lw=0.6)
    for s_ in ["top", "right"]:
        ax.spines[s_].set_visible(False)
    ax.legend(frameon=False, fontsize=8)
    fig.tight_layout()
    fig.savefig(REPORTS / "hit_vs_precision.png")

    print("\n[캐시 항목 예시: 큰 군집 10개]")
    for r in cache.sort_values("size", ascending=False).head(10).itertuples():
        print(f"  ({r.size:,}개, {r.intent}, 순도 {r.purity:.0%}, 답장 일관성 {r.consistency:.2f}) {r.rep_text}\n     → 추천1: {r.reply1[:60]}\n     → 추천2: {r.reply2[:60]}")
    st, ct = hits["시맨틱 캐시"]
    keep = cache["purity"].to_numpy()[ct] >= 0.9
    wrong = test.assign(s=st, c=ct)
    wrong = wrong[keep & (st >= 0.9) & (test["intent"].to_numpy() != cache["intent"].to_numpy()[ct])].head(10)
    print("\n[오적중 예시 (군집 순도≥0.9, 기준값 0.9)]")
    for r in wrong.itertuples():
        e = cache.iloc[r.c]
        print(f"  유사도 {r.s:.3f}  문의 [{r.intent}] {r.text}\n      ↔ 캐시 [{e.intent}] {e.rep_text}  → {e.reply1[:50]}")


if __name__ == "__main__":
    main()
