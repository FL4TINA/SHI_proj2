"""판정 집계: 구간별 Claude 판정 정밀도(기본·엄격) vs 라벨 정밀도, 95% 신뢰구간(윌슨)."""
import sys
from pathlib import Path
import numpy as np, pandas as pd
OUT = Path(__file__).resolve().parent
sys.path.insert(0, str(OUT))
from judgments import X, S  # noqa: E402
k = pd.read_csv(OUT / "_key.csv", encoding="utf-8-sig")
k["판정"] = k["id"].map(lambda i: "X" if i in X else ("S" if i in S else "O"))
k["이유"] = k["id"].map(lambda i: X.get(i) or S.get(i) or "")
k.drop(columns=["i", "c"]).to_csv(OUT / "judged.csv", index=False, encoding="utf-8-sig")
def wilson(x, n, z=1.96):
    p = x / n; d = 1 + z * z / n; c = p + z * z / (2 * n); r = z * np.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return (c - r) / d, (c + r) / d
rows = []
for b, g in k.groupby("bucket"):
    n = len(g); o = (g["판정"] == "O").sum(); os_ = (g["판정"] != "X").sum()
    lo, hi = wilson(os_, n)
    rows.append({"구간": b, "건수": n, "라벨 정밀도": f"{g['y'].mean():.1%}", "Claude 기본": f"{os_ / n:.1%}",
                 "95% 구간": f"{lo:.1%}~{hi:.1%}", "Claude 엄격": f"{o / n:.1%}",
                 "라벨 O인데 Claude X": int(((g['y'] == 1) & (g['판정'] == 'X')).sum()),
                 "라벨 X인데 Claude O": int(((g['y'] == 0) & (g['판정'] != 'X')).sum())})
r = pd.DataFrame(rows); r.to_csv(OUT / "summary.csv", index=False, encoding="utf-8-sig")
print(r.to_string(index=False))
a = k[k.bucket == "A 운영"]
print("\nA 업종별 X:", a[a["판정"] == "X"]["category"].value_counts().to_dict())
print("A 대면 업종 건수:", a["category"].isin(["음식점", "카페", "병원", "슈퍼", "기타"]).sum())
