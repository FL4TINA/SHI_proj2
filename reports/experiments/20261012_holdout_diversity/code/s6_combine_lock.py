"""6단계: 결합 대상 잠금을 확인하고 결합을 만든 뒤 tune에서만 기준값을 고르고, 모든 선택을 final_selection.json으로 잠근다."""
from common import *
from selection import metrics, select

LK = R / "locks"
for f in ["protocol", "combination_gate"]:
    saved = (LK / f"{f}.sha256").read_text().split()[0]
    src = R / "protocol.json" if f == "protocol" else LK / "combination_gate.json"
    assert sha256_file(src) == saved, f"{f} 해시 불일치"
gate = json.load(open(LK / "combination_gate.json", encoding="utf-8"))
C = pd.read_parquet(W / "scores_C.parquet")
B = pd.read_parquet(W / "scores_B.parquet").set_index("qa_id").loc[C.qa_id]
tune = (C.role == "tune").to_numpy()
y = C.y.to_numpy()
yB = B.y.to_numpy()
passed = [m for m, g in gate.items() if g["pass"]]
cands = {"A": {"group": "A", "retrieval": "bge", "components": {"LightGBM": 1.0}, "threshold": 0.84, "threshold_source": "보고서 고정"},
         "B": {"group": "B", "retrieval": "bge_e5", "components": {"B_lgbm": 0.5, "B_cat": 0.5}, "threshold": 0.84, "threshold_source": "보고서 고정"}}
# 참고 행: 재현 모델의 tune 재선택 기준값
cands["A_재현보정"] = {**cands["A"], "group": "참고", "threshold": select(C.LightGBM.to_numpy()[tune], y[tune])["threshold"], "threshold_source": "tune 재선택(참고)"}
cands["B_재현보정"] = {**cands["B"], "group": "참고", "threshold": select(B.B.to_numpy()[tune], yB[tune])["threshold"], "threshold_source": "tune 재선택(참고)"}
for m in passed:
    for wl, wx in [(0.75, 0.25), (0.5, 0.5), (0.25, 0.75)]:
        cands[f"C: LightGBM {wl} + {m} {wx}"] = {"group": "C", "retrieval": "bge", "components": {"LightGBM": wl, m: wx}}
if len(passed) >= 2:
    w = round(1 / (len(passed) + 1), 6)
    cands["C: LightGBM + 통과 모델 전체 동일 가중치"] = {"group": "C", "retrieval": "bge", "components": {"LightGBM": w, **{m: w for m in passed}}}


def score(c, frame_c, frame_b):
    src = frame_b if c["retrieval"] == "bge_e5" else frame_c
    return sum(wt * src[k].to_numpy() for k, wt in c["components"].items())


rows = []
for name, c in cands.items():
    p = score(c, C, B)
    yy = yB if c["retrieval"] == "bge_e5" else y
    if "threshold" not in c:
        c["threshold"] = select(p[tune], yy[tune])["threshold"]
        c["threshold_source"] = "tune 선택"
    m = metrics(p[tune], yy[tune], c["threshold"])
    c["tune"] = {k: (round(v, 6) if isinstance(v, float) else v) for k, v in m.items()}
    rows.append(dict(candidate=name, group=c["group"], threshold=c["threshold"], recs=m["recs"], precision=m["precision"], coverage=m["coverage"]))
tab = pd.DataFrame(rows)
cc = tab[(tab.group == "C") & (tab.threshold <= 1.0) & (tab.precision >= 0.95)]
c_star = cc.sort_values(["coverage", "precision"], ascending=False).iloc[0].candidate if len(cc) else None
final = {"written": time.strftime("%F %T"), "passed_models": passed, "C_star": c_star, "candidates": cands,
         "protocol_sha256": (LK / "protocol.sha256").read_text().split()[0],
         "gate_sha256": (LK / "combination_gate.sha256").read_text().split()[0]}
pth = LK / "final_selection.json"
json.dump(final, open(pth, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
(LK / "final_selection.sha256").write_text(sha256_file(pth) + "  " + time.strftime("%F %T") + "\n")
tab.to_csv(R / "tune_selection.csv", index=False, encoding="utf-8-sig")
print(tab.round(4).to_string(index=False))
print("C*:", c_star)
