"""7단계: 잠금 해시를 확인한 뒤 새 holdout을 한 번만 평가한다. 이미 평가했으면 실행을 거부한다.
함께: 상담 단위 paired Poisson bootstrap 500회(A 대비), 기존/신규 표현·어절 길이·업종별 결과, 기존 test 참고값."""
from common import *
from selection import metrics
from sklearn.metrics import average_precision_score

LK = R / "locks"
marker = LK / "holdout_evaluated.json"
assert not marker.exists(), "holdout은 이미 한 번 평가했다. 다시 평가하지 않는다."
for src, h in [(R / "protocol.json", "protocol"), (LK / "combination_gate.json", "combination_gate"), (LK / "final_selection.json", "final_selection")]:
    assert sha256_file(src) == (LK / f"{h}.sha256").read_text().split()[0], f"{h} 해시 불일치"
final = json.load(open(LK / "final_selection.json", encoding="utf-8"))
F = pd.read_parquet(W / "feat_bge.parquet", columns=["qa_id", "consult_id", "role", "category", "known", "len_bin"])
C = pd.read_parquet(W / "scores_C.parquet")
B = pd.read_parquet(W / "scores_B.parquet").set_index("qa_id").loc[C.qa_id]
assert (F.qa_id.values == C.qa_id.values).all()
y, yB = C.y.to_numpy(), B.y.to_numpy()


def score(c):
    src = B if c["retrieval"] == "bge_e5" else C
    return sum(wt * src[k].to_numpy() for k, wt in c["components"].items())


P = {n: score(c) for n, c in final["candidates"].items()}
Y = {n: (yB if c["retrieval"] == "bge_e5" else y) for n, c in final["candidates"].items()}
TH = {n: c["threshold"] for n, c in final["candidates"].items()}
order = ["A", "B"] + ([final["C_star"]] if final["C_star"] else []) + [n for n in P if n not in ("A", "B", final["C_star"])]

# ---- 역할별 결과 (holdout 1회 + 나머지는 참고)
rows = []
for r in ["holdout", "test", "tune", "audit"]:
    m = (F.role == r).to_numpy()
    for n in order:
        mt = metrics(P[n][m], Y[n][m], TH[n])
        rows.append(dict(split=r, candidate=n, group=final["candidates"][n]["group"], is_C_star=n == final["C_star"], **mt,
                         AP=average_precision_score(Y[n][m], P[n][m])))
res = pd.DataFrame(rows)
base = res[res.candidate == "A"].set_index("split")
res["precision_diff_vs_A"] = res.precision - res.split.map(base.precision)
res["coverage_diff_vs_A"] = res.coverage - res.split.map(base.coverage)
res.to_csv(R / "results_by_split.csv", index=False, encoding="utf-8-sig")

# ---- bootstrap (holdout, 상담 단위 paired Poisson)
h = (F.role == "holdout").to_numpy()
cons = pd.factorize(F.consult_id[h])[0]
nc = cons.max() + 1
rng = np.random.default_rng(20261012)
Wt = rng.poisson(1.0, size=(500, nc)).astype(np.float32)
n_rows = np.bincount(cons, minlength=nc).astype(np.float32)


def agg(n):
    hit = P[n][h] >= TH[n]
    return (np.bincount(cons, weights=hit, minlength=nc).astype(np.float32),
            np.bincount(cons, weights=hit * Y[n][h], minlength=nc).astype(np.float32))


hA, cA = agg("A")
tot = Wt @ n_rows
precA, covA = (Wt @ cA) / (Wt @ hA), (Wt @ hA) / tot
bs = []
for n in order[1:]:
    hn, cn = agg(n)
    dp = (Wt @ cn) / (Wt @ hn) - precA
    dc = (Wt @ hn) / tot - covA
    bs.append(dict(candidate=n, precision_diff_lo=np.percentile(dp, 2.5), precision_diff_hi=np.percentile(dp, 97.5),
                   coverage_diff_lo=np.percentile(dc, 2.5), coverage_diff_hi=np.percentile(dc, 97.5)))
pd.DataFrame(bs).to_csv(R / "holdout_bootstrap_vs_A.csv", index=False, encoding="utf-8-sig")

# ---- 하위 집단 (holdout, test 참고)
sub = []
show = ["A", "B"] + ([final["C_star"]] if final["C_star"] else [])
for r in ["holdout", "test"]:
    m0 = (F.role == r).to_numpy()
    groups = {"전체": m0}
    for k, v in [("기존 표현", True), ("신규 표현", False)]:
        groups[k] = m0 & (F.known.to_numpy() == v)
    for lb in ["1~3어절", "4~7어절", "8어절 이상"]:
        groups[lb] = m0 & (F.len_bin.to_numpy() == lb)
        for k, v in [("기존", True), ("신규", False)]:
            groups[f"{lb} | {k} 표현"] = groups[lb] & (F.known.to_numpy() == v)
    for cat in sorted(F.category.unique()):
        groups[f"업종: {cat}"] = m0 & (F.category.to_numpy() == cat)
    for g, mm in groups.items():
        for n in show:
            if mm.sum() == 0:
                continue
            mt = metrics(P[n][mm], Y[n][mm], TH[n])
            sub.append(dict(split=r, subgroup=g, candidate=n, queries=int(mm.sum()), **mt))
pd.DataFrame(sub).to_csv(R / "subgroup_metrics.csv", index=False, encoding="utf-8-sig")
json.dump({"evaluated": time.strftime("%F %T"), "final_selection_sha256": sha256_file(LK / "final_selection.json")},
          open(marker, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
pd.set_option("display.width", 250)
print(res[res.split == "holdout"].drop(columns=["split"]).round(4).to_string(index=False))
print(pd.DataFrame(bs).round(4).to_string(index=False))
