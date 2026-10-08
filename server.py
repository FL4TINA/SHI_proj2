"""[서비스] 사장님용 상담 웹 서비스 '답장도우미' 백엔드 (FastAPI). 화면은 web/index.html.
필요한 것: verifier.py까지 실행한 결과 (캐시, 판정 모델, shop_qa.parquet, test_scored.parquet)

  GET  /                  상담 화면 (web/index.html)
  GET  /api/categories    업종 목록
  GET  /api/inbox         평가(test)용 실제 상담 묶음 (모델이 학습 때 보지 않은 대화)
  POST /api/suggest       고객 메시지 → 캐시 적중 여부, 추천 답장 틀, 판정 근거

실행: chat_cache/run_web.bat  (http://localhost:8000)
"""
import hashlib
import sys
import time
from contextlib import asynccontextmanager
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from fastapi import FastAPI
from fastapi.responses import FileResponse
from pydantic import BaseModel

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
from semantic_cache import DATA, EMB_MODEL  # noqa: E402
from verifier import S_MIN, features, too_short, top2  # noqa: E402

LABEL = "intent_clean"
REP = ROOT / "reports" / LABEL


def lgbm_threshold():
    """verifier.py가 val에서 고른 LightGBM 확률 기준값 (정확도 95% 이상 중 적중률 최대)."""
    r = pd.read_csv(REP / "verifier_results.csv", encoding="utf-8-sig")
    return float(r.loc[r["방식"].str.contains("LightGBM"), "기준값(val)"].iloc[0])


# ai = 2단계 LightGBM 판정(서비스 기본), similarity = 유사도 기준값만(당근 방식, 비교용)
THRESHOLD = {"ai": lgbm_threshold(), "similarity": 0.65}
S = {}


def test_conversations():
    """검증 데이터를 상담 단위로 반으로 나눈 test 쪽: 고객 발화와 그 뒤의 가게 답장을 순서대로."""
    df = pd.read_parquet(DATA / "shop_qa.parquet", columns=["consult_id", "split", "category", "seq", "text", "reply"])
    v = df[df["split"] == "V"]
    v = v[v["consult_id"].map(lambda x: int(hashlib.md5(x.encode()).hexdigest(), 16) % 2) == 1]
    return v.sort_values(["consult_id", "seq"]).reset_index(drop=True)


@asynccontextmanager
async def lifespan(app):
    import torch
    from sentence_transformers import SentenceTransformer
    device = "cuda" if torch.cuda.is_available() else "cpu"
    S["model"] = SentenceTransformer(EMB_MODEL, device=device)
    if device == "cuda":
        S["model"].half()
    S["device"] = device
    S["cache"] = pd.read_parquet(DATA / f"cache_{LABEL}.parquet")
    S["C"] = np.load(DATA / f"cache_emb_{LABEL}.npy")
    S["clf"] = joblib.load(REP / "verifier_lgbm.pkl")
    conv = test_conversations()
    S["conv"] = conv
    S["groups"] = conv.groupby("consult_id").indices
    S["turns"] = conv.groupby("consult_id").size()
    S["rates"] = category_rates()
    S["model"].encode(["워밍업"])
    yield


def category_rates():
    """업종별 예상 적중률 = test 셋에서 AI 판정(LightGBM ≥ 기준값)이 캐시로 처리한 비율."""
    from semantic_cache import load_shop
    df = load_shop(LABEL)
    v = df[df["split"] == "V"].reset_index(drop=True)
    test = v[v["consult_id"].map(lambda x: int(hashlib.md5(x.encode()).hexdigest(), 16) % 2) == 1].reset_index(drop=True)
    scored = pd.read_parquet(REP / "test_scored.parquet")
    assert (scored["text"].to_numpy() == test["text"].to_numpy()).all()
    hit = scored["keep"] & (scored["p"] >= THRESHOLD["ai"])
    return hit.groupby(test["category"]).mean().to_dict()


app = FastAPI(lifespan=lifespan)


@app.get("/")
def index():
    return FileResponse(ROOT / "web" / "index.html")


@app.get("/api/categories")
def categories():
    conv = S["conv"]
    counts = conv.groupby("category")["consult_id"].nunique()
    out = [{"name": k, "conversations": int(v), "expected_hit": round(float(S["rates"].get(k, 0)), 3)} for k, v in counts.items()]
    return sorted(out, key=lambda x: -x["expected_hit"])


@app.get("/api/inbox")
def inbox(category: str, n: int = 12, seed: int = 0):
    """업종의 실제 상담 n건. 여러 번 주고받은 상담을 절반 가까이 섞어 대화가 이어지게 한다."""
    conv, turns = S["conv"], S["turns"]
    ids = conv.loc[conv["category"] == category, "consult_id"].unique()
    rng = np.random.default_rng(seed)
    multi = [i for i in ids if turns[i] >= 2]
    single = [i for i in ids if turns[i] == 1]
    k = min(len(multi), n // 2)
    pick = list(rng.choice(multi, size=k, replace=False)) + list(rng.choice(single, size=min(len(single), n - k), replace=False))
    rng.shuffle(pick)
    out = []
    for cid in pick:
        rows = conv.iloc[S["groups"][cid]]
        out.append({"id": cid, "customer": f"고객 {int(hashlib.md5(cid.encode()).hexdigest(), 16) % 9000 + 1000}",
                    "category": category,
                    "messages": [{"text": t, "reply": r} for t, r in zip(rows["text"], rows["reply"])]})
    return out


class SuggestIn(BaseModel):
    text: str
    category: str
    mode: str = "ai"


@app.post("/api/suggest")
def suggest(body: SuggestIn):
    t0 = time.perf_counter()
    cache = S["cache"]
    E = S["model"].encode([body.text], normalize_embeddings=True, convert_to_numpy=True).astype(np.float32)
    s1, s2, c = top2(E, S["C"])
    sim, idx = float(s1[0]), int(c[0])
    prob = None
    if sim >= S_MIN:  # LightGBM은 1단계 후보(유사도 0.8 이상)에만 적용
        q = pd.DataFrame({"text": [body.text], "category": [body.category]})
        prob = float(S["clf"].predict_proba(features(q, s1, s2, c, cache))[:, 1][0])
    short = body.mode == "ai" and too_short(body.text)  # "네"처럼 너무 짧은 문의는 추천하지 않음
    if body.mode == "similarity":
        hit = sim >= THRESHOLD["similarity"]
    else:
        hit = prob is not None and prob >= THRESHOLD["ai"] and not short
    e = cache.iloc[idx]
    return {"hit": bool(hit), "mode": body.mode, "similarity": round(sim, 3),
            "probability": None if prob is None else round(prob, 3), "too_short": short,
            "threshold": THRESHOLD[body.mode], "matched": e["rep_text"], "cluster_size": int(e["size"]),
            "replies": [r for r in [e["reply1"], e["reply2"]] if r],
            "ms": round((time.perf_counter() - t0) * 1000), "device": S["device"]}
