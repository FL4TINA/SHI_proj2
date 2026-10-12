"""2단계: 필요한 모든 문장(fit/stop/tune/audit/test/holdout 문의 + 캐시 대표 문의 595개)을 BGE-m3, E5-base로 벡터화.
보고서와 같은 revision, 최대 128토큰, GPU FP16 추론 후 L2 정규화. E5는 문의·대표 문의 모두 'query: ' 접두사."""
from common import *
import torch
from sentence_transformers import SentenceTransformer
df = load_df(); S = pd.read_parquet(W / "splits.parquet")
cache = pd.read_parquet(ROOT / "data" / "cache_intent_clean.parquet")
texts = pd.Index(pd.concat([df[df.qa_id.isin(set(S[S.role != "cache_build"].qa_id))].text, cache.rep_text]).drop_duplicates())
pd.DataFrame({"text": texts}).to_parquet(W / "texts.parquet", index=False)
log("문장", len(texts))
for name, mid, rev, prefix in [("bge", "BAAI/bge-m3", "5617a9f61b028005a4858fdac845db406aefb181", ""),
                               ("e5", "intfloat/multilingual-e5-base", "d128750597153bb5987e10b1c3493a34e5a4502a", "query: ")]:
    if (W / f"emb_{name}.npy").exists():
        continue
    m = SentenceTransformer(mid, revision=rev, device="cuda"); m.half(); m.max_seq_length = 128
    t = time.time()
    E = m.encode([prefix + x for x in texts], batch_size=256, normalize_embeddings=True, convert_to_numpy=True, show_progress_bar=False)
    np.save(W / f"emb_{name}.npy", E.astype(np.float16)); log(name, E.shape, round(time.time() - t), "초")
    del m; torch.cuda.empty_cache()
