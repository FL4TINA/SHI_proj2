"""E01 라벨 정리(인텐트 병합) 기준 다시 고르기: 정리 안 함 / 0.1 / 0.2(운영) / 0.3 / 0.4 / 0.5.
운영 label_clean.py는 기준값을 데이터 수정 전의 옛 판정(이전판정_1002)으로 골랐다. 여기서는 현재 데이터로,
라벨과 무관한 두 지표로 비교한다:
  (1) reply_sim 평균 (E02: 추천 답장과 실제 답장의 유사도)
  (2) E03 Claude 판정 150건(운영 추천 표본) 중 각 설정에서도 추천되는 것의 Claude 정밀도와 유지율
군집(DBSCAN)은 라벨과 무관하므로 한 번만 만들고, 라벨만 바꿔 캐시 정보(대표 인텐트·순도)와 판정 모델을 다시 만든다."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "_common"))
from base import *  # noqa: F401,F403
import label_clean as lc  # noqa: E402
OUT = Path(__file__).resolve().parent
df = load(label="intent")                    # intent = 원래 라벨
b0, tr0, val0, test0 = splits(df)
e = standard_embeddings(b0, tr0, val0, test0)
conf = lc.confusion(df[df["split"] == "T"][["norm", "intent"]])
Z = reduce(e["E"], 50)
clusters = sc.run_dbscan(Z, b0["norm"].to_numpy(), 0.25, 5)
RT = emb(test0["reply_tmpl"], "test_reply")
k = pd.read_csv(EXP / "E03_claude_judge" / "_key.csv", encoding="utf-8-sig").merge(
    pd.read_csv(EXP / "E03_claude_judge" / "judged.csv", encoding="utf-8-sig")[["id", "판정"]], on="id")
kA = k[k["bucket"] == "A 운영"]
rows, merges_all = [], []
for rate in [None, 0.1, 0.2, 0.3, 0.4, 0.5]:
    mp = {} if rate is None else lc.merge_map(conf, rate)
    f = lambda s: s.map(lambda x: mp.get(x, x))  # noqa: E731
    b, tr, val, test = [d.assign(intent=f(d["intent_raw"])) for d in (b0, tr0, val0, test0)]
    cache, C, q = build(b, e["E"], e["R"], labels=clusters)
    T1 = emb(cache["reply1"].fillna(""), f"e01_reply1"); T2 = emb(cache["reply2"].fillna(""), f"e01_reply2")
    has2 = (cache["reply2"].fillna("") != "").to_numpy()
    m, o = run_judge(cache, C, tr, e["Etr"], val, e["Ev"], test, e["Et"])
    te = o["te"]; hit = te["keep"] & (o["pt"] >= m["threshold"]); c = te["c"]
    rs = np.maximum((RT * T1[c]).sum(1), np.where(has2[c], (RT * T2[c]).sum(1), -1))
    inA = hit[kA["i"].to_numpy()]
    claude = (kA["판정"].to_numpy()[inA] != "X").mean()
    raw_y = (test["intent_raw"].to_numpy() == cache["intent"].to_numpy()[c])  # 원래 라벨 기준 일치 (참고)
    cross = sum(1 for a, bb in mp.items() if a.split("_")[:2] != bb.split("_")[:2])
    rows.append(dict(기준값="정리 안 함" if rate is None else rate, 합친쌍=len(mp), 소분류이상다른병합=cross,
                     인텐트수=test["intent"].nunique(), 군집순도=q["purity"], 기준값_val=m["threshold"],
                     test적중률=m["hit_test"], 라벨정밀도=m["prec_test"], 원래라벨일치=raw_y[hit].mean(),
                     reply_sim평균=rs[hit].mean(), E03표본유지=inA.mean(), E03표본Claude정밀도=claude))
    merges_all += [dict(기준값=rate, 합친라벨=a, 합쳐진곳=bb) for a, bb in mp.items()]
    log(rows[-1])
r = pd.DataFrame(rows); r.to_csv(OUT / "results.csv", index=False, encoding="utf-8-sig")
pd.DataFrame(merges_all).to_csv(OUT / "merges_by_threshold.csv", index=False, encoding="utf-8-sig")
print(r.round(4).to_string(index=False))
