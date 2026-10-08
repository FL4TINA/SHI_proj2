"""E08 상품·정책·주문 사실을 단정하는 답장 틀 표시: Claude 분류(codes.py)를 캐시에 붙이고, test 추천에서 얼마나 나가는지 센다."""
import sys
from pathlib import Path
import pandas as pd
OUT = Path(__file__).resolve().parent; ROOT = OUT.parents[1]
sys.path.insert(0, str(OUT))
from codes import CODES  # noqa: E402
NAMES = {"P": "상품 사실 단정", "S": "가게 정책 단정", "O": "주문 처리 완료 단정", "G": "일반 안내·빈칸 처리"}
c = pd.read_parquet(ROOT / "data" / "cache_intent_clean.parquet")
rows = []
for r in c.itertuples():
    ts = [(k, t) for k, t in [(1, r.reply1), (2, r.reply2)] if t]
    code = CODES.get(r.cluster, "")
    assert len(code) == len(ts), (r.cluster, code, ts)
    for (k, t), cd in zip(ts, code):
        rows.append(dict(cluster=r.cluster, 추천=k, 대표문의=r.rep_text, 답장틀=t, 코드=cd, 분류=NAMES[cd]))
f = pd.DataFrame(rows); f.to_csv(OUT / "flags.csv", index=False, encoding="utf-8-sig")
summ = f["분류"].value_counts().rename_axis("분류").reset_index(name="답장 틀 수")
summ["비율"] = (summ["답장 틀 수"] / len(f) * 100).round(1).astype(str) + "%"
# test 추천에서 첫 번째 추천 답장의 분류
t = pd.read_parquet(ROOT / "reports" / "intent_clean" / "test_scored.parquet")
hit = t[t["keep"] & (t["p"] >= 0.74)]
m = dict(zip(c["rep_text"], c["cluster"]))
first = {(r.cluster): (CODES[r.cluster][0] if CODES.get(r.cluster) else "") for r in c.itertuples()}
both = {r.cluster: CODES.get(r.cluster, "") for r in c.itertuples()}
cl = hit["rep_text"].map(m)
h1 = cl.map(first).map(NAMES).value_counts(normalize=True).rename_axis("분류").reset_index(name="추천 1 기준 비율")
allx = cl.map(lambda x: "둘 다 확인 필요" if both[x] and "G" not in both[x] else ("하나는 일반 안내" if both[x] else "-")).value_counts(normalize=True)
summ.to_csv(OUT / "summary.csv", index=False, encoding="utf-8-sig"); h1.to_csv(OUT / "test_hits_by_flag.csv", index=False, encoding="utf-8-sig")
print(summ.to_string(index=False)); print(h1.to_string(index=False)); print(allx.round(3).to_string())
