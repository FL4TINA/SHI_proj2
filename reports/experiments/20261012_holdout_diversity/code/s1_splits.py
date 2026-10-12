"""1단계: 분할 재현과 새 holdout 추출.
- 캐시: 기존 595개 운영 캐시(data/cache_intent_clean.parquet) 그대로. 캐시 구축 표본 = 운영 salt 규칙 20만(build_prod).
- 판단 학습 20만: 보고서·ml-pipeline 규칙(qa_id 전체 MD5 오름차순). 캐시 구축 표본(두 규칙 모두)의 상담·동일 문장 제외.
- fit/stop: 학습 표본의 상담 MD5 %10 == 0 → stop.
- tune/audit: val을 상담 MD5("tune-audit|상담") %10 < 7 → tune (보고서의 '새 고정 상담 해시' 값은 알 수 없어 재현값).
- test: 기존 140,899건 (참고용).
- holdout: 원천 T에서 위 모든 표본(운영 판단 학습 표본 포함)의 행·상담을 빼고, 캐시 대표 문의와 같은 문장을 뺀 풀에서
  상담 MD5("holdout-20261012|상담") 순서로 상담을 통째로 담아 100,000행."""
from common import *
import semantic_cache as sc
df = load_df(); T = df[df.split == "T"]; V = df[df.split == "V"]
cache = pd.read_parquet(ROOT / "data" / "cache_intent_clean.parquet")
b_prod = T.loc[sc.stable_order(T.qa_id, "build").nsmallest(200_000).index]
hx = T.qa_id.map(md5h).sort_values()
b_md5 = T.loc[hx.index[:200_000]]
builds = pd.concat([b_prod, b_md5])
rest = T.drop(builds.index.unique())
rest = rest[~rest.consult_id.isin(set(builds.consult_id)) & ~rest.text.isin(set(builds.text))]
tr = rest.loc[hx.loc[rest.index].sort_values().index[:200_000]]
r2 = T[~T.text.isin(set(b_prod.text))]
tr_prod = r2.loc[sc.stable_order(r2.qa_id, "verifier").nsmallest(200_000).index]   # 운영 판단 학습 표본 (holdout에서만 제외용)
stop = tr.consult_id.map(lambda c: md5i(c) % 10 == 0)
half = V.consult_id.map(lambda c: md5i(c) % 2)
val, test = V[half == 0], V[half == 1]
tune_m = val.consult_id.map(lambda c: md5i(f"tune-audit|{c}") % 10 < 7)
used = pd.concat([builds, tr, tr_prod])
pool = T.drop(used.index.unique())
pool = pool[~pool.consult_id.isin(set(used.consult_id)) & ~pool.text.isin(set(cache.rep_text))]
key = pool.consult_id.map(lambda c: md5i(f"holdout-20261012|{c}"))
pool = pool.assign(_k=key).sort_values(["_k", "qa_id"])
cum = pool.groupby("_k", sort=False).size().cumsum()
keep_k = cum.index[cum <= 100_000]
ho = pool[pool._k.isin(set(keep_k))].drop(columns="_k")
parts = [b_prod.assign(role="cache_build"), tr[~stop].assign(role="fit"), tr[stop].assign(role="stop"),
         val[tune_m].assign(role="tune"), val[~tune_m].assign(role="audit"), test.assign(role="test"), ho.assign(role="holdout")]
S = pd.concat(parts, ignore_index=True)
# 검사: holdout과 다른 모든 표본의 qa_id·상담 겹침 0
other = S[S.role != "holdout"]
chk = {"holdout_rows": len(ho), "holdout_consults": int(ho.consult_id.nunique()),
       "qa_id_overlap_with_other_roles": int(ho.qa_id.isin(set(other.qa_id) | set(tr_prod.qa_id) | set(b_md5.qa_id)).sum()),
       "consult_overlap_with_other_roles": int(ho.consult_id.isin(set(other.consult_id) | set(tr_prod.consult_id) | set(b_md5.consult_id)).sum()),
       "holdout_text_equal_cache_rep": int(ho.text.isin(set(cache.rep_text)).sum()),
       "fit_stop_consult_overlap_with_builds": int(tr.consult_id.isin(set(builds.consult_id)).sum())}
S[["qa_id", "role"]].to_parquet(W / "splits.parquet", index=False)
ids = "\n".join(sorted(ho.qa_id)).encode()
(R / "holdout_qa_ids.sha256").write_text(hashlib.sha256(ids).hexdigest() + f"  ({len(ho)} qa_id, 정렬 후 개행 결합)\n", encoding="utf-8")
cnt = S.role.value_counts().reindex(["cache_build", "fit", "stop", "tune", "audit", "test", "holdout"])
cat = pd.crosstab(S.category, S.role)[["fit", "stop", "tune", "audit", "test", "holdout"]]
cat.to_csv(R / "split_by_category.csv", encoding="utf-8-sig")
json.dump({"counts": {k: int(v) for k, v in cnt.items()}, "consults": {r: int(g.consult_id.nunique()) for r, g in S.groupby("role")}, "checks": chk},
          open(R / "split_summary.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
print(cnt.to_string()); print(chk); print(cat.to_string())
