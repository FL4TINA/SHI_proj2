"""E12 PCA 차원 민감도: 30/50/100/200. 차원마다 DBSCAN 설정을 운영 규칙(5만 표본, 순도 85% 이상 중 군집 포함 최대)으로 다시 고른다.
eps 후보는 운영(0.10~0.25)보다 넓게 0.10~0.35. 50차원 + 운영 설정(0.25, 5)도 기준으로 함께 계산."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "_common"))
from base import *  # noqa: F401,F403
OUT = Path(__file__).resolve().parent
EPS = [0.10, 0.15, 0.20, 0.25, 0.30, 0.35]
df = load(); b, tr, val, test = splits(df)
e = standard_embeddings(b, tr, val, test)
rows, grids = [], []
for dim in [30, 50, 100, 200]:
    t = time.time()
    Z = reduce(e["E"], dim)
    from sklearn.decomposition import PCA as _P
    ev = _P(n_components=dim, random_state=SEED).fit(e["E"]).explained_variance_ratio_.sum()
    eps, ms, g = select_dbscan(Z, b, eps_grid=EPS)
    grids.append(g.assign(dim=dim))
    configs = [(eps, ms, "다시 고른 설정")] + ([(0.25, 5, "운영 설정")] if dim == 50 and (eps, ms) != (0.25, 5) else [])
    for eps_, ms_, tag in configs:
        cache, C, q = build(b, e["E"], e["R"], Z, eps_, ms_)
        m, _ = run_judge(cache, C, tr, e["Etr"], val, e["Ev"], test, e["Et"])
        rows.append(dict(dim=dim, explained=ev, eps=eps_, min_samples=ms_, 설정=tag, **q, **m, secs=round(time.time() - t)))
        log(dim, tag, eps_, ms_, q, round(m["hit_test"], 4), round(m["prec_test"], 4))
pd.concat(grids).to_csv(OUT / "dbscan_grids.csv", index=False, encoding="utf-8-sig")
r = pd.DataFrame(rows); r.to_csv(OUT / "results.csv", index=False, encoding="utf-8-sig")
print(r.to_string(index=False))
