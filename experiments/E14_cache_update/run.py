"""E14 캐시 갱신 시뮬레이션: 운영 중 새 문의가 쌓일 때 캐시를 어떻게 키울까.
시작: 학습셋 해시 순서 앞 10만 건으로 캐시 → 이후 10만 건씩 4번 새로 들어온다고 보고 매번 갱신 (총 50만 건).
  A 증분 갱신: 기존 군집은 유지. 새 문의를 가장 가까운 대표 문의에 붙이고(유사도 ≥ 0.85), 안 붙은 문의만 모아(이전 회차 미배정분 포함) DBSCAN으로 새 군집.
              PCA는 처음 10만 건으로 맞춘 것을 계속 쓴다.
  B 전체 재구축: 매번 누적 데이터 전체로 PCA·DBSCAN을 처음부터 (E05와 같은 방식).
매 회차 판정 모델을 다시 학습해 test 적중률·정밀도와 갱신에 걸린 시간을 잰다."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "_common"))
from base import *  # noqa: F401,F403
OUT = Path(__file__).resolve().parent
START, STEP, ROUNDS, ATTACH = 100_000, 100_000, 4, 0.85
df = load(); _, tr0, val, test = splits(df)
train = df[df["split"] == "T"]
order = sc.stable_order(train["qa_id"], "build").sort_values().index
big = train.loc[order[:600_000]].reset_index(drop=True)
EB = emb(big["text"], "build_600000"); RB = emb(big["reply_tmpl"], "build_reply_600000")   # E05에서 계산해 둔 것
Etr0, Ev, Et = emb(tr0["text"], "train_q"), emb(val["text"], "val"), emb(test["text"], "test")
N_END = START + STEP * ROUNDS
big = big.iloc[:N_END].copy(); EB, RB = EB[:N_END], RB[:N_END]

def judge(b, labels):
    cache, C, q = build(b, EB[:len(b)], RB[:len(b)], labels=labels)
    keep = ~tr0["text"].isin(set(b["text"])).to_numpy()
    m, _ = run_judge(cache, C, tr0[keep].reset_index(drop=True), Etr0[keep], val, Ev, test, Et)
    return cache, C, q, m

rows = []
# 시작 캐시 (A·B 공통)
from sklearn.decomposition import PCA
b = big.iloc[:START].reset_index(drop=True)
pca = PCA(n_components=50, random_state=SEED).fit(EB[:START])
def Zof(E):
    Z = pca.transform(E); return Z / np.linalg.norm(Z, axis=1, keepdims=True)
t = time.time(); lab = sc.run_dbscan(Zof(EB[:START]), b["norm"].to_numpy(), 0.25, 5); t0 = time.time() - t
cache, C, q, m = judge(b, lab)
rows.append(dict(회차=0, 누적문의=START, 방식="시작", 갱신초=round(t0), **q, **m)); log(rows[-1])
labA = lab.copy(); next_id = labA.max() + 1
for r in range(1, ROUNDS + 1):
    n = START + STEP * r
    # ---- A 증분
    t = time.time()
    newE = EB[n - STEP:n]
    reps = sc.build_cache(big.iloc[:n - STEP].reset_index(drop=True).assign(cluster=labA), EB[:n - STEP], RB[:n - STEP])
    Crep = EB[reps["rep_idx"].to_numpy()]
    s, c = np.zeros(STEP, np.float32), np.zeros(STEP, int)
    for a in range(0, STEP, 20_000):
        S = newE[a:a + 20_000] @ Crep.T; c[a:a + 20_000] = S.argmax(1); s[a:a + 20_000] = S.max(1)
    newlab = np.where(s >= ATTACH, reps["cluster"].to_numpy()[c], -1)
    labA = np.concatenate([labA, newlab])
    pool = np.where(labA == -1)[0]                       # 지금까지 어느 군집에도 안 들어간 문의
    pl = sc.run_dbscan(Zof(EB[pool]), big["norm"].to_numpy()[pool], 0.25, 5)
    labA[pool[pl >= 0]] = pl[pl >= 0] + next_id; next_id = labA.max() + 1
    tA = time.time() - t
    cacheA, CA, qA, mA = judge(big.iloc[:n].reset_index(drop=True), labA)
    rows.append(dict(회차=r, 누적문의=n, 방식="A 증분 갱신", 갱신초=round(tA), 붙인문의=int((newlab >= 0).sum()), **qA, **mA)); log(rows[-1])
    # ---- B 전체 재구축
    t = time.time()
    bB = big.iloc[:n].reset_index(drop=True)
    labB = sc.run_dbscan(reduce(EB[:n], 50), bB["norm"].to_numpy(), 0.25, 5)
    tB = time.time() - t
    cacheB, CB, qB, mB = judge(bB, labB)
    rows.append(dict(회차=r, 누적문의=n, 방식="B 전체 재구축", 갱신초=round(tB), **qB, **mB)); log(rows[-1])
res = pd.DataFrame(rows); res.to_csv(OUT / "results.csv", index=False, encoding="utf-8-sig")
print(res.round(4).to_string(index=False))
