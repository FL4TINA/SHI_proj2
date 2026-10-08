"""E11 1단계 후보 유사도 하한 민감도: 0.65 ~ 0.9. 후보 하한은 학습·평가·서비스에 모두 같은 값을 쓴다."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "_common"))
from base import *  # noqa: F401,F403
OUT = Path(__file__).resolve().parent
df = load(); b, tr, val, test = splits(df)
e = standard_embeddings(b, tr, val, test)
cache, C = prod_cache()
rows = []
for s in [0.50, 0.55, 0.60, 0.65, 0.70, 0.75, 0.80, 0.85, 0.90]:
    m, o = run_judge(cache, C, tr, e["Etr"], val, e["Ev"], test, e["Et"], s_min=s)
    rows.append(dict(s_min=s, train_cand=int(o["tr"]["keep"].sum()), **m))
    log(s, m)
r = pd.DataFrame(rows); r.to_csv(OUT / "results.csv", index=False, encoding="utf-8-sig")
print(r.to_string(index=False))
