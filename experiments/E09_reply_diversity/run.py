"""E09 추천 답장 다양화.
운영: 추천 1·2 = 군집 답장들의 중심에 가장 가까운 순서로 두 개 (서로 비슷한 말이 되기 쉬움)
새 방식: 추천 1은 그대로, 추천 2 = 추천 1과 유사도 0.85 미만인 답장 중 '군집 안 지지도'(다른 답장들과의 평균 유사도)가 가장 높은 것.
         처리 완료를 단정하는 표현(출고해 드렸다·배송 완료 등)은 조금 덜 고른다.
평가: (1) 두 추천의 유사도(낮을수록 다양) (2) test 추천에서 실제 답장과의 최대 유사도(E02 reply_sim) (3) 바뀐 군집 30개 비교표(Claude 판정)"""
import re, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "_common"))
from base import *  # noqa: F401,F403
OUT = Path(__file__).resolve().parent
DONE = re.compile(r"(출고|발송|배송|환불|취소|접수|처리)\s?(해\s?드렸|하였|했|되었|됐|완료)|배송 ?완료|수령하신|확인됩니다")
df = load(); b, tr, val, test = splits(df)
e = standard_embeddings(b, tr, val, test)
E, R = e["E"], e["R"]
b = b.copy(); b["cluster"] = sc.run_dbscan(reduce(E, 50), b["norm"].to_numpy(), 0.25, 5)
old = sc.build_cache(b, E, R)
tm = b["reply_tmpl"].to_numpy()
new1, new2 = [], []
for c, idx in b.groupby("cluster").indices.items():
    if c < 0:
        continue
    has = idx[tm[idx] != ""]
    if not len(has):
        new1.append(""); new2.append(""); continue
    Rh = R[has]; cen = Rh.mean(0); cen /= np.linalg.norm(cen)
    order = has[np.argsort(-(Rh @ cen))]
    r1 = order[0]
    texts = pd.Series(tm[has]); uniq = ~texts.duplicated().to_numpy()
    cand = has[uniq]
    if len(cand) > 1500:  # 큰 군집은 표본으로 지지도 계산
        cand = np.random.default_rng(0).choice(cand, 1500, replace=False)
    Rc = R[cand]
    support = (Rc @ R[np.random.default_rng(1).choice(has, min(len(has), 1500), replace=False)].T).mean(1)
    sim1 = Rc @ R[r1]
    score = support - 0.05 * np.array([bool(DONE.search(tm[i])) for i in cand])
    ok = (sim1 < 0.85) & (tm[cand] != tm[r1])
    r2 = cand[ok][np.argmax(score[ok])] if ok.any() else (order[1] if len(order) > 1 and tm[order[1]] != tm[r1] else None)
    new1.append(tm[r1]); new2.append("" if r2 is None else tm[r2])
new = old.copy(); new["reply1"], new["reply2"] = new1, new2
assert (new["reply1"] == old["reply1"]).all()
# (1) 다양성
def pair_sim(cache, name):
    T1 = emb(cache["reply1"], f"e09_{name}_1"); T2 = emb(cache["reply2"], f"e09_{name}_2")
    has2 = (cache["reply2"] != "").to_numpy()
    return T1, T2, has2, (T1 * T2).sum(1)
o1, o2, oh, osim = pair_sim(old, "old"); n1, n2, nh, nsim = pair_sim(new, "new")
# (2) test 추천에서 실제 답장 덮기 (운영 판정 모델 기준 추천)
C = E[old["rep_idx"].to_numpy()]
m, o = run_judge(old, C, tr, e["Etr"], val, e["Ev"], test, e["Et"])
te = o["te"]; hit = te["keep"] & (o["pt"] >= m["threshold"]); c = te["c"][hit]
RT = emb(test["reply_tmpl"], "test_reply")[hit]
def cover(T1, T2, has2):
    a = (RT * T1[c]).sum(1); bb = np.where(has2[c], (RT * T2[c]).sum(1), -1)
    return np.maximum(a, bb), bb
oc, ob = cover(o1, o2, oh); nc, nb = cover(n1, n2, nh)
changed = (old["reply2"] != new["reply2"]).to_numpy()
w = np.bincount(c, minlength=len(old))  # 군집별 추천 횟수
res = pd.DataFrame([
    dict(방식="운영 (중심 가까운 순)", 두추천_유사도_평균=osim[oh].mean(), 추천2_단정비율=old["reply2"].map(lambda t: bool(DONE.search(t))).mean(),
         실제답장_최대유사도=oc.mean(), 추천2가_더_가까운_비율=(ob > (RT * o1[c]).sum(1)).mean()),
    dict(방식="새 방식 (다른 답 + 지지도)", 두추천_유사도_평균=nsim[nh].mean(), 추천2_단정비율=new["reply2"].map(lambda t: bool(DONE.search(t))).mean(),
         실제답장_최대유사도=nc.mean(), 추천2가_더_가까운_비율=(nb > (RT * n1[c]).sum(1)).mean())])
res["바뀐 군집"] = [int(changed.sum()), int(changed.sum())]
res["바뀐 군집에 걸린 추천 비율"] = [w[changed].sum() / w.sum()] * 2
res.to_csv(OUT / "results.csv", index=False, encoding="utf-8-sig")
print(res.round(4).to_string(index=False))
# (3) 비교표: 추천이 많이 나가는 바뀐 군집 상위 30개
top = np.argsort(-(w * changed))[:30]
cmp_ = pd.DataFrame({"cluster": old["cluster"].to_numpy()[top], "추천 횟수(test)": w[top], "대표 문의": old["rep_text"].to_numpy()[top],
                     "추천1": old["reply1"].to_numpy()[top], "운영 추천2": old["reply2"].to_numpy()[top], "새 추천2": new["reply2"].to_numpy()[top]})
cmp_.to_csv(OUT / "compare_top30.csv", index=False, encoding="utf-8-sig")
for r in cmp_.itertuples():
    print(f"\n[{r.cluster}] ({r._2}) {r._3}\n  1: {r.추천1[:80]}\n  운영2: {r._5[:80]}\n  새2: {r._6[:80]}")
