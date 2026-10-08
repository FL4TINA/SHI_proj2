"""E03 표본: test 추천을 구간별로 뽑아, 출처·라벨을 숨기고 섞은 판정 목록(judge_input.txt)과 정답 키(_key.csv)를 만든다.
  A 운영(하한 0.8, 기준값 0.74) 추천 중 무작위 150건 → 사람 기준 정밀도
  B 하한 0.65 모델이 추천한 유사도 0.70~0.80 구간 50건
  C 하한 0.65 모델이 추천한 유사도 0.65~0.70 구간 50건"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "_common"))
from base import *  # noqa: F401,F403
OUT = Path(__file__).resolve().parent
df = load(); b, tr, val, test = splits(df)
e = standard_embeddings(b, tr, val, test)
cache, C = prod_cache()
rng = np.random.default_rng(2026)
parts = []
m8, o8 = run_judge(cache, C, tr, e["Etr"], val, e["Ev"], test, e["Et"], s_min=0.80)
hit8 = o8["te"]["keep"] & (o8["pt"] >= m8["threshold"])
idx = rng.choice(np.where(hit8)[0], 150, replace=False)
parts.append(pd.DataFrame({"i": idx, "bucket": "A 운영", "sim": o8["te"]["s1"][idx], "c": o8["te"]["c"][idx], "y": o8["te"]["y"][idx]}))
m6, o6 = run_judge(cache, C, tr, e["Etr"], val, e["Ev"], test, e["Et"], s_min=0.65)
hit6 = o6["te"]["keep"] & (o6["pt"] >= m6["threshold"])
s6 = o6["te"]["s1"]
for name, lo, hi in [("B 0.70~0.80", 0.70, 0.80), ("C 0.65~0.70", 0.65, 0.70)]:
    pool = np.where(hit6 & (s6 >= lo) & (s6 < hi))[0]
    idx = rng.choice(pool, 50, replace=False)
    parts.append(pd.DataFrame({"i": idx, "bucket": name, "sim": s6[idx], "c": o6["te"]["c"][idx], "y": o6["te"]["y"][idx]}))
k = pd.concat(parts, ignore_index=True)
k = k.sample(frac=1, random_state=7).reset_index(drop=True)
k["id"] = np.arange(1, len(k) + 1)
k["문의"] = test["text"].to_numpy()[k["i"]]
k["실제 답장"] = test["reply"].to_numpy()[k["i"]]
k["대표 문의"] = cache["rep_text"].to_numpy()[k["c"]]
k["추천1"] = cache["reply1"].to_numpy()[k["c"]]
k["추천2"] = cache["reply2"].to_numpy()[k["c"]]
k["category"] = test["category"].to_numpy()[k["i"]]
k.to_csv(OUT / "_key.csv", index=False, encoding="utf-8-sig")
with open(OUT / "judge_input.txt", "w", encoding="utf-8") as f:
    for _, r in k.iterrows():
        f.write(f"#{r['id']} [{r['category']}] 문의: {r['문의']}\n   추천1: {r['추천1']}\n   추천2: {r['추천2']}\n"
                f"   (참고 실제 답장: {str(r['실제 답장'])[:80]})\n")
log("표본", len(k), k["bucket"].value_counts().to_dict())
