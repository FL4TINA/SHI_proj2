"""E13 여러 문장으로 나뉜 질문: 전부 이어 붙이기(운영) vs 응답 바로 앞 질문 문장만 쓰기.
V3 검증: 이어 붙인 쌍 중에는 서로 다른 두 질문이 붙고 답은 마지막 질문에만 해당하는 경우가 있다.
바뀐 문장만 다시 임베딩하고, 캐시(DBSCAN)부터 판정 모델까지 다시 만든다."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "_common"))
from base import *  # noqa: F401,F403
import prepare  # noqa: E402
OUT = Path(__file__).resolve().parent
ctx = pd.read_parquet(CACHE_DIR / "raw_ctx.parquet")
df = load(); b, tr, val, test = splits(df)
e = standard_embeddings(b, tr, val, test)
lastq = dict(zip(ctx["qa_id"], ctx["last_q"])); nq = dict(zip(ctx["qa_id"], ctx["n_q"]))
def variant(d):
    multi = d["qa_id"].map(nq).fillna(1).to_numpy() > 1
    t2 = np.where(multi, d["qa_id"].map(lastq).fillna(d["text"]).to_numpy(), d["text"].to_numpy())
    return d.assign(text=t2, norm=pd.Series(t2).map(prepare.normalize).to_numpy()), multi
rows = []
for name, use in [("이어 붙이기 (운영)", False), ("마지막 질문 문장만", True)]:
    if use:
        b2, mb = variant(b); tr2, mt = variant(tr); va2, mv = variant(val); te2, me = variant(test)
        E = patched_emb(e["E"], b2["text"], mb, "e13_b"); Etr = patched_emb(e["Etr"], tr2["text"], mt, "e13_tr")
        Ev = patched_emb(e["Ev"], va2["text"], mv, "e13_v"); Et = patched_emb(e["Et"], te2["text"], me, "e13_t")
    else:
        b2, tr2, va2, te2, E, Etr, Ev, Et = b, tr, val, test, e["E"], e["Etr"], e["Ev"], e["Et"]
        me = variant(test)[1]
    cache, C, q = build(b2, E, e["R"], reduce(E, 50), 0.25, 5)
    m, o = run_judge(cache, C, tr2, Etr, va2, Ev, te2, Et)
    t = o["te"]; hit = t["keep"] & (o["pt"] >= m["threshold"])
    rows.append(dict(방식=name, **q, **m, 여러문장_test수=int(me.sum()), 여러문장_적중률=hit[me].mean(),
                     여러문장_정밀도=t["y"][hit & me].mean() if (hit & me).any() else np.nan))
    log(rows[-1])
r = pd.DataFrame(rows); r.to_csv(OUT / "results.csv", index=False, encoding="utf-8-sig")
print(r.round(4).to_string(index=False))
ex = ctx[ctx["n_q"] > 1].merge(df[["qa_id", "text", "reply", "category"]], on="qa_id").sample(15, random_state=3)
ex[["category", "text", "last_q", "reply"]].to_csv(OUT / "examples.csv", index=False, encoding="utf-8-sig")
