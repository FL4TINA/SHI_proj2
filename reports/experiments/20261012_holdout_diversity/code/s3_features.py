"""3단계: 검색(BGE / BGE+E5 평균)과 11개 피처, 정답 y, 하위 집단 열을 역할별로 만든다."""
from common import *
import verifier as vf
df = load_df(); S = pd.read_parquet(W / "splits.parquet")
cache = pd.read_parquet(ROOT / "data" / "cache_intent_clean.parquet")
texts = pd.read_parquet(W / "texts.parquet").text; pos = pd.Series(np.arange(len(texts)), index=texts.values)
Eb, Ee = np.load(W / "emb_bge.npy", mmap_mode="r"), np.load(W / "emb_e5.npy", mmap_mode="r")
ci = pos[cache.rep_text].to_numpy()
Cb, Ce = Eb[ci].astype(np.float32), Ee[ci].astype(np.float32)
D = S[S.role != "cache_build"].merge(df, on="qa_id")
known = set(S[S.role == "cache_build"].merge(df, on="qa_id").text) | set(D[D.role.isin(["fit", "stop"])].text)
D["known"] = D.text.isin(known)
w = D.text.str.split().str.len()
D["len_bin"] = np.select([w <= 3, w <= 7], ["1~3어절", "4~7어절"], "8어절 이상")
D["emb_row"] = pos[D.text].to_numpy()
for name in ["bge", "bge_e5"]:
    out = []
    for role, g in D.groupby("role", sort=False):
        g = g.reset_index(drop=True); idx = g.emb_row.to_numpy()
        if name == "bge":
            s1, s2, c = vf.top2(Eb[idx].astype(np.float32), Cb)
        else:
            Q = np.hstack([Eb[idx].astype(np.float32), Ee[idx].astype(np.float32)])
            s1, s2, c = vf.top2(Q, np.hstack([Cb, Ce])); s1, s2 = s1 / 2, s2 / 2
        F = vf.features(g, s1, s2, c, cache, cols=FEATURES)
        y = (g.intent_clean.to_numpy() == cache.intent.to_numpy()[c]).astype(int)
        out.append(pd.concat([g[["qa_id", "consult_id", "role", "category", "known", "len_bin", "emb_row"]], F], axis=1).assign(c=c, y=y))
        log(name, role, len(g), f"y={y.mean():.4f}")
    pd.concat(out, ignore_index=True).to_parquet(W / f"feat_{name}.parquet", index=False)
