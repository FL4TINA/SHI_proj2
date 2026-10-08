"""E04 잡음 주입: 판정 모델 학습 라벨을 일부러 뒤집어 재학습하고, 깨끗한(원래) val/test 라벨로 성적을 잰다.
- 무작위: 후보 라벨의 p%를 0↔1로 뒤집음
- 한쪽(1→0): 같은 질문(1)의 p%를 다른 질문(0)으로 — 같은 문장에 라벨이 갈려 '틀림'으로 세어지는 실제 잡음과 비슷
시드 3개 평균."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "_common"))
from base import *  # noqa: F401,F403
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
plt.rcParams["font.family"] = "Malgun Gothic"; plt.rcParams["axes.unicode_minus"] = False
OUT = Path(__file__).resolve().parent

df = load(); b, tr_q, val, test = splits(df)
e = standard_embeddings(b, tr_q, val, test)
cache, C = prod_cache()
tr = prepare_set(tr_q, e["Etr"], cache, C); va = prepare_set(val, e["Ev"], cache, C); te = prepare_set(test, e["Et"], cache, C)
rows = []
for kind in ["무작위", "한쪽(1→0)"]:
    for rate in [0.0, 0.1, 0.2, 0.3, 0.4]:
        if rate == 0 and kind != "무작위":
            continue
        for seed in [0, 1, 2]:
            rng = np.random.default_rng(seed)
            y = tr["y"].copy()
            idx = np.where(tr["keep"] & ((y == 1) if kind != "무작위" else True))[0]
            flip = rng.choice(idx, size=int(len(idx) * rate), replace=False)
            y[flip] = 1 - y[flip]
            clf = fit(tr, SEED + seed, y_train=y)
            m, _ = evaluate(score(clf, va), va, score(clf, te), te)
            rows.append(dict(kind=kind, rate=rate, seed=seed, **m))
            log(kind, rate, seed, round(m["hit_test"] or 0, 4), round(m["prec_test"] or 0, 4))
r = pd.DataFrame(rows)
r.to_csv(OUT / "results.csv", index=False, encoding="utf-8-sig")
s = r.groupby(["kind", "rate"]).agg(hit=("hit_test", "mean"), hit_sd=("hit_test", "std"), prec=("prec_test", "mean"),
                                    ap=("ap_test", "mean"), thr=("threshold", "mean")).reset_index()
base0 = s[s.rate == 0].iloc[0]
s0 = s[s.rate == 0].assign(kind="한쪽(1→0)")
s = pd.concat([s, s0]).sort_values(["kind", "rate"])
fig, ax = plt.subplots(1, 2, figsize=(10, 4))
for k, col in [("무작위", "#2a78d6"), ("한쪽(1→0)", "#eb6834")]:
    d = s[s.kind == k]
    ax[0].plot(d.rate * 100, d.hit * 100, marker="o", color=col, label=k)
    ax[1].plot(d.rate * 100, d.prec * 100, marker="o", color=col, label=k)
ax[0].set_title("test 적중률 (val 기준값 → test)"); ax[1].set_title("test 정밀도 (원래 라벨 기준)")
ax[1].axhline(95, color="#9a9893", ls="--", lw=1)
for a in ax: a.set_xlabel("학습 라벨을 뒤집은 비율 (%)"); a.grid(alpha=.3); a.legend()
ax[0].set_ylabel("%")
fig.tight_layout(); fig.savefig(OUT / "noise.png", dpi=150)
rows_md = []
for x in s.itertuples():
    rows_md.append({"잡음 종류": x.kind, "뒤집은 비율": f"{x.rate:.0%}", "기준값(val)": f"{x.thr:.2f}", "test 적중률": pct(x.hit, 2),
                    "적중률 변화": f"{(x.hit - base0.hit) * 100:+.2f}%p", "test 정밀도": pct(x.prec, 2), "AP": f"{x.ap:.3f}"})
pd.DataFrame(rows_md).to_csv(OUT / "summary.csv", index=False, encoding="utf-8-sig")
print(pd.DataFrame(rows_md).to_string(index=False))
