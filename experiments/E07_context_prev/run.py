"""E07 대면 업종에 앞 대화 붙이기: 음식점·카페·병원·슈퍼·기타는 '네', '그거 하나 주세요'처럼 앞 말에 기대는 문의가 많다.
대면 업종 문의만 '바로 앞 발화 → 문의'로 바꿔 임베딩하고, 캐시부터 판정 모델까지 다시 만들어 대면 업종 적중률·정밀도를 비교한다.
온라인 업종 문의는 그대로 둔다 (서비스에서도 채팅 앞 메시지를 함께 넘기는 상황을 가정)."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "_common"))
from base import *  # noqa: F401,F403
import prepare  # noqa: E402
OUT = Path(__file__).resolve().parent
OFFLINE = ["음식점", "카페", "병원", "슈퍼", "기타"]
ctx = pd.read_parquet(CACHE_DIR / "raw_ctx.parquet")
prev = dict(zip(ctx["qa_id"], ctx["prev"]))
df = load(); b, tr, val, test = splits(df)
e = standard_embeddings(b, tr, val, test)
def variant(d):
    p = d["qa_id"].map(prev).fillna("").to_numpy()
    m = d["category"].isin(OFFLINE).to_numpy() & (p != "")
    t2 = np.where(m, pd.Series(p) + " → " + d["text"].to_numpy(), d["text"].to_numpy())
    return d.assign(text=t2, norm=pd.Series(t2).map(prepare.normalize).to_numpy()), m
rows = []
for name, use in [("문의만 (운영)", False), ("대면 업종: 앞 발화 + 문의", True)]:
    if use:
        b2, mb = variant(b); tr2, mt = variant(tr); va2, mv = variant(val); te2, me = variant(test)
        E = patched_emb(e["E"], b2["text"], mb, "e07_b"); Etr = patched_emb(e["Etr"], tr2["text"], mt, "e07_tr")
        Ev = patched_emb(e["Ev"], va2["text"], mv, "e07_v"); Et = patched_emb(e["Et"], te2["text"], me, "e07_t")
    else:
        b2, tr2, va2, te2, E, Etr, Ev, Et = b, tr, val, test, e["E"], e["Etr"], e["Ev"], e["Et"]
    cache, C, q = build(b2, E, e["R"], reduce(E, 50), 0.25, 5)
    m, o = run_judge(cache, C, tr2, Etr, va2, Ev, te2, Et)
    t = o["te"]; hit = t["keep"] & (o["pt"] >= m["threshold"])
    off = test["category"].isin(OFFLINE).to_numpy()
    row = dict(방식=name, **q, **m, 대면_test수=int(off.sum()), 대면_적중률=hit[off].mean(),
               대면_정밀도=t["y"][hit & off].mean() if (hit & off).any() else np.nan,
               온라인_적중률=hit[~off].mean(), 온라인_정밀도=t["y"][hit & ~off].mean())
    for c in OFFLINE:
        cm = (test["category"] == c).to_numpy()
        row[f"{c}_적중률"] = hit[cm].mean(); row[f"{c}_정밀도"] = t["y"][hit & cm].mean() if (hit & cm).any() else np.nan
    rows.append(row); log(row)
r = pd.DataFrame(rows); r.to_csv(OUT / "results.csv", index=False, encoding="utf-8-sig")
print(r.round(4).T.to_string())
