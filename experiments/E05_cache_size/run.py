"""E05 캐시 크기: 캐시를 만드는 학습셋 문의 수 5만 / 10만 / 20만(운영) / 40만 / 60만.
- 캐시 표본은 운영과 같은 해시 순서의 앞에서부터 N개 (20만이면 운영과 동일)
- DBSCAN 설정은 운영 값(PCA 50, eps 0.25, min_samples 5) 고정
- 판정 학습용 문의는 운영 표본(tr)에서 캐시에 들어간 문장을 뺀 것 (누수 방지)"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "_common"))
from base import *  # noqa: F401,F403
OUT = Path(__file__).resolve().parent
SIZES = [50_000, 100_000, 200_000, 400_000, 600_000]
df = load(); _, tr0, val, test = splits(df)
train = df[df["split"] == "T"]
order = sc.stable_order(train["qa_id"], "build").sort_values().index
big = train.loc[order[:max(SIZES)]].reset_index(drop=True)
EB = emb(big["text"], f"build_{max(SIZES)}"); RB = emb(big["reply_tmpl"], f"build_reply_{max(SIZES)}")
Etr0 = emb(tr0["text"], "train_q"); Ev = emb(val["text"], "val"); Et = emb(test["text"], "test")
rows = []
for n in SIZES:
    t = time.time()
    b = big.iloc[:n].reset_index(drop=True); E, R = EB[:n], RB[:n]
    Z = reduce(E, 50)
    cache, C, q = build(b, E, R, Z, 0.25, 5)
    keep_tr = ~tr0["text"].isin(set(b["text"])).to_numpy()
    tr = tr0[keep_tr].reset_index(drop=True)
    m, _ = run_judge(cache, C, tr, Etr0[keep_tr], val, Ev, test, Et)
    rows.append(dict(캐시용문의=n, 학습문의=len(tr), **q, **m, secs=round(time.time() - t)))
    log(n, q, round(m["hit_test"], 4), round(m["prec_test"], 4), round(time.time() - t), "초")
    del Z
r = pd.DataFrame(rows); r.to_csv(OUT / "results.csv", index=False, encoding="utf-8-sig")
print(r.round(4).to_string(index=False))
