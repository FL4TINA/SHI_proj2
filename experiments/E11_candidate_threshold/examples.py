"""하한 0.65로 학습한 모델이 새로 추천하게 된 문의(유사도 0.65~0.8) 표본 40개를 뽑아 사람이 읽을 수 있게 저장."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "_common"))
from base import *  # noqa: F401,F403
OUT = Path(__file__).resolve().parent
df = load(); b, tr, val, test = splits(df)
e = standard_embeddings(b, tr, val, test)
cache, C = prod_cache()
m, o = run_judge(cache, C, tr, e["Etr"], val, e["Ev"], test, e["Et"], s_min=0.65)
te = o["te"]; hit = te["keep"] & (o["pt"] >= m["threshold"])
new = hit & (te["s1"] < 0.8)
log(f"적중 {hit.mean():.2%}, 그중 유사도<0.8 {new.sum():,}건 ({new.sum() / hit.sum():.1%}), 라벨 정밀도 {te['y'][new].mean():.1%}")
idx = np.where(new)[0]; idx = np.random.default_rng(0).choice(idx, 40, replace=False)
s = pd.DataFrame({"sim": te["s1"][idx].round(3), "p": o["pt"][idx].round(2), "문의": test["text"].to_numpy()[idx],
                  "매칭 대표 문의": cache["rep_text"].to_numpy()[te["c"][idx]], "추천 답장": cache["reply1"].to_numpy()[te["c"][idx]],
                  "라벨 일치": te["y"][idx]})
s.to_csv(OUT / "new_hits_sample.csv", index=False, encoding="utf-8-sig")
for r in s.itertuples(): print(f"{r.sim} y={r._6} | {r.문의[:40]} ↔ {r._4[:30]} → {r._5[:40]}")
