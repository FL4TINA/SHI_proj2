"""기준선: 공통 도구로 운영 결과(기준값 0.74, test 적중률 18.97%, 정밀도 94.84%)가 재현되는지 확인."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "_common"))
from base import *  # noqa: F401,F403

df = load()
b, tr, val, test = splits(df)
log(f"b {len(b):,} tr {len(tr):,} val {len(val):,} test {len(test):,}")
e = standard_embeddings(b, tr, val, test)
cache, C = prod_cache()
m, _ = run_judge(cache, C, tr, e["Etr"], val, e["Ev"], test, e["Et"])
log({k: round(v, 5) if isinstance(v, float) else v for k, v in m.items()})
