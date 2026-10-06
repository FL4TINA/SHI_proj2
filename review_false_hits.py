"""정확도 기준 점검: 운영 지점(군집 순도≥0.9, 기준값 0.91)의 test 오적중(인텐트 불일치) 50개를 뽑는다.

결과는 reports/false_hits_review.csv — '판정' 열을 사람이 채운다
(O: 같은 질문으로 보고 같은 답장 틀을 써도 됨 / X: 다른 질문이라 캐시하면 안 됨).
"""
import hashlib
from pathlib import Path

import numpy as np
import pandas as pd

from semantic_cache import DATA, REPORTS, SEED, embed, lookup

PURITY, THRESHOLD, N = 0.9, 0.91, 50


def main():
    df = pd.read_parquet(DATA / "shop_qa.parquet")
    df = df[df["intent"].notna() & (df["text"] != "")].reset_index(drop=True)
    v = df[df["split"] == "V"].reset_index(drop=True)
    half = v["consult_id"].map(lambda x: int(hashlib.md5(x.encode()).hexdigest(), 16) % 2)
    test = v[half == 1].reset_index(drop=True)
    cache = pd.read_parquet(DATA / "cache.parquet")
    C = np.load(DATA / "cache_emb.npy")
    s, c = lookup(embed(test["text"], DATA / "emb_test.npz"), test["category"].to_numpy(), cache, C, False)
    hit = (s >= THRESHOLD) & (cache["purity"].to_numpy()[c] >= PURITY)
    wrong = hit & (test["intent"].to_numpy() != cache["intent"].to_numpy()[c])
    print(f"적중 {hit.sum():,}개 중 인텐트 불일치 {wrong.sum():,}개 ({wrong.sum() / hit.sum():.1%})")
    idx = np.random.default_rng(SEED).choice(np.flatnonzero(wrong), size=min(N, wrong.sum()), replace=False)
    out = pd.DataFrame({
        "유사도": s[idx].round(3), "문의": test["text"].to_numpy()[idx], "문의 인텐트": test["intent"].to_numpy()[idx],
        "캐시 대표 문의": cache["rep_text"].to_numpy()[c[idx]], "캐시 인텐트": cache["intent"].to_numpy()[c[idx]],
        "추천 답장 틀": cache["reply1"].to_numpy()[c[idx]], "실제 답장": test["reply"].to_numpy()[idx], "판정": "",
    })
    out.to_csv(REPORTS / "false_hits_review.csv", index=False, encoding="utf-8-sig")
    for i, r in enumerate(out.itertuples(), 1):
        print(f"{i:2d}. ({r.유사도}) 문의 [{r._3}] {r.문의}\n    캐시 [{r._5}] {r._4}\n    추천: {r._6[:70]}\n    실제: {r._7[:70]}")

    # 인텐트가 일치한 적중도 같은 기준으로 점검 (인텐트는 같아도 뜻이 다른 경우: '금일' vs '금요일')
    right = hit & ~wrong
    idx = np.random.default_rng(SEED + 1).choice(np.flatnonzero(right), size=N, replace=False)
    pd.DataFrame({"유사도": s[idx].round(3), "문의": test["text"].to_numpy()[idx],
                  "캐시 대표 문의": cache["rep_text"].to_numpy()[c[idx]], "인텐트": test["intent"].to_numpy()[idx],
                  "판정": ""}).to_csv(REPORTS / "true_hits_review.csv", index=False, encoding="utf-8-sig")
    print("\n===== 인텐트 일치 적중 50개 =====")
    for i, j in enumerate(idx, 1):
        print(f"{i:2d}. ({s[j]:.3f}) [{test['intent'].iat[j]}] {test['text'].iat[j]}  ↔  {cache['rep_text'].iat[c[j]]}")


if __name__ == "__main__":
    main()
