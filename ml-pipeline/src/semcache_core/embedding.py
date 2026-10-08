"""BGE로 문장을 숫자 벡터로 바꾸고, 같은 계산은 디스크에서 재사용한다.
모델 이름·설정·문장 내용·행 순서가 같은 경우에만 저장된 벡터를 재사용한다."""

import gc
import hashlib
import json
import logging
from pathlib import Path
import tempfile
import threading

import numpy as np
import pandas as pd
from .encoder import encode, encoder_spec, execution_device, verify_pooling
from .model_assets import prepare_local_config, resolve_source

logger = logging.getLogger(__name__)
_encoder = None
_encoder_settings = None
_encoder_lock = threading.RLock()


def _get_encoder(config):
    """교체 준비와 기존 문의가 동시에 임베딩 모델을 바꾸지 않도록 로딩만 잠근다."""
    with _encoder_lock:
        return _load_encoder(config)


def _load_encoder(config):
    """입력: BGE 모델 이름, 사용할 장치, 최대 문장 길이 등의 config.
    처리: auto면 GPU 가능 여부를 확인해 cuda 또는 cpu를 고른다.
    모델 설정이 바뀌면 이전 모델 참조를 정리하고 SentenceTransformer를 다시 준비한다.
    출력: 문장을 벡터로 바꿀 준비가 된 모델. GPU에서는 반정밀도로 메모리 부담을 줄인다.
    cuda를 지정했는데 GPU가 없으면 오류를 내므로 장치 설정을 확인해야 한다."""
    global _encoder, _encoder_settings
    import torch
    from sentence_transformers import SentenceTransformer

    config = prepare_local_config(config)
    source, offline = resolve_source(config)
    device, dtype = execution_device(config)
    spec = encoder_spec(config)
    settings = (json.dumps(spec, sort_keys=True), device, dtype)
    if _encoder is None or _encoder_settings != settings:
        torch.set_num_threads(config.get("cpu_threads", 2))
        kwargs = {"device": device, "local_files_only": offline, "trust_remote_code": False}
        if config.get("revision") and not offline:
            kwargs["revision"] = config["revision"]
        if config.get("model_cache_dir"):
            kwargs["cache_folder"] = config["model_cache_dir"]
        logger.info("임베딩 모델 %s 로딩 (%s)", config["model_name"], device)
        prepared = SentenceTransformer(source, **kwargs)
        if device == "cuda":
            prepared.half()
        prepared.max_seq_length = config["max_seq_length"]
        verify_pooling(prepared, spec["pooling"])
        _encoder, _encoder_settings = prepared, settings
    return _encoder


def release_encoder():
    """다른 스레드의 모델 준비와 겹치지 않게 임베딩 참조를 정리한다."""
    with _encoder_lock:
        _release_encoder()


def _release_encoder():
    """사용 중인 임베딩 모델의 전역 참조를 비우고 Python 메모리 정리를 요청한다.
    이후 다른 설정의 모델을 준비하거나 다음 작업이 메모리를 사용할 수 있게 돕는다.
    저장해 둔 임베딩 파일을 삭제하는 함수는 아니다."""
    global _encoder, _encoder_settings
    _encoder = None
    _encoder_settings = None
    gc.collect()


def encode_texts(texts, config):
    """입력: 행 순서가 있는 문장 목록(texts)과 BGE 설정(config).
    처리: 모델 설정과 문장 내용·순서로 해시 이름을 만들어 이미 계산한 파일인지 확인한다.
    새 계산이면 중복 문장은 한 번만 BGE에 보내고, 결과를 원래 행 순서로 다시 펼친다.
    벡터 길이는 1로 맞춰 이후 내적을 코사인 유사도로 사용할 수 있게 한다.
    출력: .npy 파일에 연결된 읽기 전용 메모리 맵. 큰 배열을 전부 RAM에 복사하지 않는다.
    예: 배송·환불·배송의 입력은 두 문장만 계산하지만 출력은 원래대로 3행이다.
    임시 파일에 계산을 끝낸 뒤 최종 파일로 교체하여 중간 결과를 재사용하지 않게 한다."""
    config = prepare_local_config(config)
    texts = pd.Series(texts, dtype=str).reset_index(drop=True)
    if texts.empty:
        raise ValueError("임베딩할 문장이 없습니다.")
    device, dtype = execution_device(config)
    digest = hashlib.sha256(json.dumps({"encoder": encoder_spec(config), "device": device, "dtype": dtype}, sort_keys=True).encode())
    for text in texts:
        encoded = text.encode("utf-8")
        digest.update(len(encoded).to_bytes(8, "big"))
        digest.update(encoded)
    folder = Path(config["cache_dir"])
    folder.mkdir(parents=True, exist_ok=True)
    # 모델 설정과 문장 순서가 같아야 같은 파일 이름이 되어 재사용할 수 있다.
    final = folder / f"{digest.hexdigest()}.npy"
    if final.exists():
        vectors = np.load(final, mmap_mode="r", allow_pickle=False)
        if vectors.ndim == 2 and vectors.shape[0] == len(texts):
            logger.info("저장된 임베딩 재사용: %s문장", f"{len(texts):,}")
            return vectors
        raise ValueError(f"임베딩 캐시 형식이 잘못되었습니다: {final}")
    # 중복 문장은 한 번만 계산한다. codes는 계산 결과를 원래 행으로 다시 펼칠 번호다.
    codes, unique = pd.factorize(texts, sort=False)
    encoder = _get_encoder(config)
    dimension = encoder.get_sentence_embedding_dimension()
    batch_size = int(config["batch_size"])
    if batch_size < 1:
        raise ValueError("embedding.batch_size는 1 이상이어야 합니다.")
    with tempfile.TemporaryDirectory(prefix="embedding-", dir=folder) as temporary:
        temporary = Path(temporary)
        unique_vectors = np.lib.format.open_memmap(
            temporary / "unique.npy", mode="w+", dtype=np.float32, shape=(len(unique), dimension)
        )
        for start in range(0, len(unique), batch_size):
            stop = min(start + batch_size, len(unique))
            with _encoder_lock:
                unique_vectors[start:stop] = encode(encoder, unique[start:stop].tolist(), config, batch_size)
            if start == 0 or stop // 1000 > start // 1000 or stop == len(unique):
                logger.info("고유 문장 임베딩: %s / %s", f"{stop:,}", f"{len(unique):,}")
        result = np.lib.format.open_memmap(
            temporary / "result.npy", mode="w+", dtype=np.float32, shape=(len(texts), dimension)
        )
        for start in range(0, len(texts), 10000):
            result[start:start + 10000] = unique_vectors[codes[start:start + 10000]]
        result.flush()
        del result, unique_vectors
        (temporary / "result.npy").replace(final)
    return np.load(final, mmap_mode="r", allow_pickle=False)
