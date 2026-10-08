"""E06 군집 방식 비교: DBSCAN 설정을 '최종 성적(val 적중률)'으로 직접 고르기 + HDBSCAN.
운영은 '5만 표본에서 순도 85% 이상 중 군집 포함 최대'로 eps 0.25, min_samples 5를 골랐다 (E12: 이 규칙은 최종 적중률과 맞지 않음).
여기서는 설정마다 캐시를 만들고 판정 모델까지 학습해 val 적중률로 고른 뒤, test로 확인한다. PCA 50차원 고정."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "_common"))
from base import *  # noqa: F401,F403
OUT = Path(__file__).resolve().parent
df = load(); b, tr, val, test = splits(df)
e = standard_embeddings(b, tr, val, test)
Z = reduce(e["E"], 50)
configs = [("DBSCAN", eps, ms) for eps in [0.20, 0.25, 0.30] for ms in [3, 5, 10]]  # HDBSCAN(min_cluster_size 10)은 18.5만 점에서 26분 넘게 끝나지 않아 제외 (결과.md 참고)
rows, hits, caches = [], {}, {}
for kind, eps, ms in configs:
    t = time.time()
    if kind == "DBSCAN":
        lab = sc.run_dbscan(Z, b["norm"].to_numpy(), eps, ms)
    else:  # 같은 정규화 문장은 한 점으로 (DBSCAN과 같은 처리, 가중치는 HDBSCAN이 지원하지 않아 생략)
        from sklearn.cluster import HDBSCAN
        uniq, inv = np.unique(b["norm"].to_numpy(), return_inverse=True)
        first = pd.Series(np.arange(len(b))).groupby(inv).first().to_numpy()
        lab = HDBSCAN(min_cluster_size=ms, min_samples=5).fit(Z[first]).labels_[inv]
    secs = time.time() - t
    cache, C, q = build(b, e["E"], e["R"], labels=lab)
    m, o = run_judge(cache, C, tr, e["Etr"], val, e["Ev"], test, e["Et"])
    hits[(eps, ms)] = (o["te"]["keep"] & (o["pt"] >= m["threshold"]), o["te"]["c"], o["te"]["y"]); caches[(eps, ms)] = cache
    rows.append(dict(방식=kind, eps=eps, min_samples_or_size=ms, 군집초=round(secs), **q, **m))
    log(kind, eps, ms, q, round(m["hit_val"], 4), round(m["hit_test"], 4), round(m["prec_test"], 4))
r = pd.DataFrame(rows); r.to_csv(OUT / "results.csv", index=False, encoding="utf-8-sig")
print(r.round(4).to_string(index=False))

# 가장 좋은 설정(val 적중률)이 운영(0.25, 5)과 달리 새로 추천하는 문의 40건 → Claude 판정용
best = r.sort_values("hit_val", ascending=False).iloc[0]; bk = (best["eps"], int(best["min_samples_or_size"]))
hb, cb, yb = hits[bk]; h0 = hits[(0.25, 5)][0]
new = np.where(hb & ~h0)[0]; pick_ = np.random.default_rng(0).choice(new, min(40, len(new)), replace=False)
cb_ = caches[bk]
pd.DataFrame({"문의": test["text"].to_numpy()[pick_], "대표 문의": cb_["rep_text"].to_numpy()[cb[pick_]],
              "추천1": cb_["reply1"].to_numpy()[cb[pick_]], "추천2": cb_["reply2"].to_numpy()[cb[pick_]], "라벨 일치": yb[pick_]}
             ).to_csv(OUT / "new_hits_sample.csv", index=False, encoding="utf-8-sig")
log(f"최고 설정 {bk}: 운영에 없던 새 추천 {len(new):,}건, 라벨 정밀도 {yb[new].mean():.1%}")
