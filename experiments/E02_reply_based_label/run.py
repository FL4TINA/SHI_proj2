"""E02 답장 내용 기준 정답: 추천 답장 틀(1·2 중 가까운 것)과 실제 점원 답장 틀의 임베딩 코사인 유사도(reply_sim).
1) E03 Claude 판정 250건으로 reply_sim이 '맞는 답'을 얼마나 가려내는지(AUC) 확인 — 인텐트 라벨과 비교
2) 운영(하한 0.8)과 하한 0.65 모델의 추천에서 reply_sim 분포·'답장 일치율' 비교"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "_common"))
from base import *  # noqa: F401,F403
from sklearn.metrics import roc_auc_score
OUT = Path(__file__).resolve().parent
df = load(); b, tr, val, test = splits(df)
e = standard_embeddings(b, tr, val, test)
cache, C = prod_cache()
RT = emb(test["reply_tmpl"], "test_reply")                       # 실제 답장 틀
T1 = emb(cache["reply1"].fillna(""), "cache_reply1"); T2 = emb(cache["reply2"].fillna(""), "cache_reply2")
has2 = (cache["reply2"].fillna("") != "").to_numpy()

def reply_sim(c):
    s1 = (RT * T1[c]).sum(1); s2 = np.where(has2[c], (RT * T2[c]).sum(1), -1)
    return np.maximum(s1, s2)

# 1) Claude 판정과 비교
k = pd.read_csv(EXP / "E03_claude_judge" / "_key.csv", encoding="utf-8-sig")
j = pd.read_csv(EXP / "E03_claude_judge" / "judged.csv", encoding="utf-8-sig")[["id", "판정"]]
k = k.merge(j, on="id")
rs_k = (RT[k["i"]] * T1[k["c"]]).sum(1)
rs_k = np.maximum(rs_k, np.where(has2[k["c"]], (RT[k["i"]] * T2[k["c"]]).sum(1), -1))
k["reply_sim"] = rs_k
ok = (k["판정"] != "X").astype(int)
auc_reply = roc_auc_score(ok, k["reply_sim"]); auc_label = roc_auc_score(ok, k["y"])
# 무작위 짝(우연 수준): 실제 답장과 아무 캐시 틀
rng = np.random.default_rng(0); rc = rng.integers(0, len(cache), len(test))
chance = np.maximum((RT * T1[rc]).sum(1), np.where(has2[rc], (RT * T2[rc]).sum(1), -1))
grid = []
for tau in np.round(np.arange(0.40, 0.86, 0.05), 2):
    pred = (k["reply_sim"] >= tau).astype(int)
    grid.append(dict(tau=tau, agree_with_claude=(pred == ok).mean(), share_match=pred.mean()))
grid = pd.DataFrame(grid); best = grid.sort_values("agree_with_claude", ascending=False).iloc[0]
log(f"AUC reply_sim {auc_reply:.3f}, 라벨 {auc_label:.3f}, 최적 tau {best.tau} 일치 {best.agree_with_claude:.1%}")
grid.to_csv(OUT / "tau_grid.csv", index=False, encoding="utf-8-sig")
byb = k.groupby("bucket").agg(n=("id", "size"), reply_sim_mean=("reply_sim", "mean"),
                              reply_match=("reply_sim", lambda s: (s >= best.tau).mean()),
                              claude=("판정", lambda s: (s != "X").mean()), label=("y", "mean")).reset_index()
byb.to_csv(OUT / "by_bucket.csv", index=False, encoding="utf-8-sig")

# 2) 전체 test 추천에서 답장 일치율
rows = []
for s_min in [0.8, 0.65]:
    m, o = run_judge(cache, C, tr, e["Etr"], val, e["Ev"], test, e["Et"], s_min=s_min)
    te = o["te"]; hit = te["keep"] & (o["pt"] >= m["threshold"]); rs = reply_sim(te["c"])
    for name, mask in [("전체 추천", hit), ("유사도 ≥ 0.8", hit & (te["s1"] >= 0.8)), ("유사도 < 0.8", hit & (te["s1"] < 0.8))]:
        if mask.sum() == 0: continue
        rows.append(dict(하한=s_min, 구간=name, 추천수=int(mask.sum()), 라벨정밀도=te["y"][mask].mean(),
                         reply_sim평균=rs[mask].mean(), 답장일치율=(rs[mask] >= best.tau).mean()))
rows.append(dict(하한="-", 구간="무작위 짝 (우연 수준)", 추천수=len(test), 라벨정밀도=np.nan, reply_sim평균=chance.mean(),
                 답장일치율=(chance >= best.tau).mean()))
r = pd.DataFrame(rows); r.to_csv(OUT / "results.csv", index=False, encoding="utf-8-sig")
print(byb.round(3).to_string(index=False)); print(r.round(3).to_string(index=False))
print(f"AUC: reply_sim {auc_reply:.3f} / 인텐트 라벨 {auc_label:.3f}")
