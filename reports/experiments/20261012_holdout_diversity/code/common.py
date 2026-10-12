"""20261012 holdout 실험 공통 경로·도구. 원본 데이터(data/)와 기존 실험 산출물은 읽기만 한다."""
import hashlib, json, sys, time
from pathlib import Path
import numpy as np, pandas as pd
ROOT = Path(__file__).resolve().parents[4]          # chat_cache/
sys.path.insert(0, str(ROOT))
R = ROOT / "reports" / "experiments" / "20261012_holdout_diversity"   # 보고서·작은 표
W = ROOT / "experiments" / "_cache" / "h1012"                         # 벡터·모델·점수 (GitHub 제외)
W.mkdir(parents=True, exist_ok=True)
FEATURES = ["sim", "sim_gap", "purity", "log_size", "consistency", "fact_rate", "len_q", "len_r", "배송동작_jacc", "처리_only_q", "제품_jacc"]
def md5i(s): return int(hashlib.md5(s.encode()).hexdigest(), 16)
def md5h(s): return hashlib.md5(s.encode()).hexdigest()
def sha256_file(p): return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def log(*a): print(time.strftime("%H:%M:%S"), *a, flush=True)
def load_df(cols=("consult_id", "qa_id", "split", "category", "text", "intent_clean")):
    df = pd.read_parquet(ROOT / "data" / "shop_qa.parquet", columns=list(cols))
    return df[df["intent_clean"].notna() & (df["text"] != "")].reset_index(drop=True)
