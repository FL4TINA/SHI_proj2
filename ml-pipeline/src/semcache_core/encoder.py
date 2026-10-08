"""문장을 벡터로 바꾸는 조건과 실제 계산을 한 곳에 둔다. 학습과 추론이 같이 쓴다."""
import importlib.metadata

import numpy as np


def encoder_spec(config):
    """고정 가중치·토큰화·CLS·접두사·길이·정규화 규칙을 기록한다. 장치 종류는 별도다."""
    from .model_assets import prepare_local_config
    config = prepare_local_config(config)
    try:
        tokenizer_version = importlib.metadata.version("tokenizers")
    except importlib.metadata.PackageNotFoundError:
        tokenizer_version = None
    spec = {"model_name": config["model_name"], "revision": config.get("revision"),
            "tokenizer_revision": config.get("revision"), "tokenizers_version": tokenizer_version,
            "pooling": config.get("pooling", "cls"), "prefix": config.get("prefix", ""),
            "max_seq_length": int(config["max_seq_length"]), "normalize_embeddings": True,
            "normalize_after_float32": True, "stored_dtype": "float32"}
    if spec["pooling"] not in {"cls", "mean"} or not isinstance(spec["prefix"], str) or spec["max_seq_length"] < 1:
        raise ValueError("임베딩 pooling·접두사·최대 길이 설정이 잘못됐습니다.")
    if config.get("weights_sha256"):
        spec["weights_sha256"] = config["weights_sha256"]
    return spec


def execution_device(config):
    """auto를 실제 CPU/CUDA로 해석한다. 같은 이름이라도 계산 자료형이 다르면 공유하지 않는다."""
    import torch
    device = config.get("device", "auto")
    if device == "auto":
        device = "cuda" if torch.cuda.is_available() else "cpu"
    if device not in {"cpu", "cuda"} or device == "cuda" and not torch.cuda.is_available():
        raise ValueError("device는 사용 가능한 cpu·cuda 또는 auto여야 합니다.")
    return device, "float16" if device == "cuda" else "float32"


def verify_pooling(encoder, expected):
    """실제 SentenceTransformer pooling이 기록과 같은지 확인한다. 다른 방식으로 조용히 계산하지 않는다."""
    for module in getattr(encoder, "_modules", {}).values():
        if hasattr(module, "pooling_mode_cls_token"):
            enabled = [name for name in ("cls_token", "mean_tokens", "max_tokens", "mean_sqrt_len_tokens", "weightedmean_tokens", "lasttoken")
                       if getattr(module, "pooling_mode_" + name, False)]
            wanted = "cls_token" if expected == "cls" else "mean_tokens"
            if enabled != [wanted]:
                raise ValueError("실제 임베딩 pooling과 기록된 학습 조건이 다릅니다.")
            return


def encode(encoder, texts, config, batch_size):
    """원문에 기록된 접두사만 붙인다. FP32 변환 뒤 L2 정규화까지 학습·서비스에서 동일하게 한다."""
    spec = encoder_spec(config)
    values = [spec["prefix"] + text for text in texts]
    vectors = encoder.encode(values, batch_size=batch_size, normalize_embeddings=True, prompt="",
                             convert_to_numpy=True, show_progress_bar=False).astype(np.float32)
    norm = np.linalg.norm(vectors, axis=1, keepdims=True)
    if not np.isfinite(vectors).all() or not np.isfinite(norm).all() or (norm <= 0).any():
        raise ValueError("임베딩 결과는 0이 아닌 유한 벡터여야 합니다.")
    return vectors / norm
