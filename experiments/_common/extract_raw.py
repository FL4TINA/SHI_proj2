"""원천 대화에서 E13·E07에 필요한 정보를 한 번 뽑아 experiments/_cache/raw_ctx.parquet에 저장한다.
  n_q     : 질문 묶음의 문장 수 (2 이상이면 여러 문장을 이어 붙인 질문)
  last_q  : 질문 묶음의 마지막 문장 (응답 바로 앞 질문)
  prev    : 같은 상담에서 질문 묶음 바로 앞에 나온 발화 (없으면 빈칸)
  prev_spk: 그 발화의 화자 (c 고객 / s 점원)
prepare.load_shop(debug=True)를 그대로 써서 짝짓기 기준은 운영과 같다. 키는 shop_qa.parquet의 qa_id."""
import sys
from pathlib import Path
import numpy as np
import pandas as pd
ROOT = Path(__file__).resolve().parents[2]; sys.path.insert(0, str(ROOT))
import prepare  # noqa: E402
out, _, d = prepare.load_shop(debug=True)
r = d["r"]
q = r[r["QA여부"] == "q"].sort_values(["pid", "seq", "idx"])
g = q.groupby("pid", sort=False)
info = pd.DataFrame({"n_q": g.size(), "last_q": g["발화문"].last(), "first_seq": g["seq"].first(), "first_idx": g["idx"].first()})
info["consult_id"] = g["consult_id"].first()
# 같은 상담의 모든 발화를 순서대로 놓고, 질문 묶음 첫 문장의 바로 앞 발화를 찾는다
raw = d["raw"].sort_values(["consult_id", "seq", "idx"]).reset_index(drop=True)
raw["prev"] = raw.groupby("consult_id")["발화문"].shift().fillna("")
raw["prev_spk"] = raw.groupby("consult_id")["발화자"].shift().fillna("")
key = raw.set_index(["consult_id", "seq", "idx"])[["prev", "prev_spk"]]
info = info.join(key, on=["consult_id", "first_seq", "first_idx"])
pid = info.index.to_series()
base, blk = pid.str.rsplit("#", n=1).str[0], pid.str.rsplit("#", n=1).str[1]
info["qa_id"] = np.where(blk == "1", base, base + "-" + blk)
res = info[["qa_id", "n_q", "last_q", "prev", "prev_spk"]].reset_index(drop=True)
res = res[res["qa_id"].isin(set(out["qa_id"]))]
dst = ROOT / "experiments" / "_cache" / "raw_ctx.parquet"
res.to_parquet(dst, index=False)
print(len(res), "행 →", dst, "| 여러 문장 질문", int((res.n_q > 1).sum()), "| 앞 발화 있음", int((res.prev != "").sum()))
