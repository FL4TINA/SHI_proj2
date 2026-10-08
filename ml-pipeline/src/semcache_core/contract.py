"""전달 규격 2: 파일·컬럼·모델·코드 버전·공식 검증 10건의 공통 검사.
이 모듈은 서버나 MLflow에 접속하지 않는다. 로컬 파일만 확인한다."""
import hashlib
import importlib.metadata
import json
import math
from pathlib import Path
import platform

import lightgbm as lgb
import numpy as np
import pandas as pd

from . import __version__, code_hash
from .features import FEATURES
from .encoder import encoder_spec

FILES = {"cache": "cache.parquet", "vectors": "cache_emb.npy", "native": "verifier_lgbm.txt", "thresholds": "thresholds.json"}
INFERENCE_PACKAGES = ("lightgbm", "numpy", "pandas", "pyarrow", "sentence-transformers", "torch", "transformers", "tokenizers")
CACHE_NAMES = {"cluster": "cluster_id", "rep_text": "rep_question", "reply1": "template_1", "reply2": "template_2"}


def feature_schema_hash():
    """특징 이름과 순서의 지문. 계산 코드 지문과 함께 순서가 뒤섞인 모델을 거절한다."""
    return hashlib.sha256(json.dumps(FEATURES, ensure_ascii=False).encode()).hexdigest()


def file_hash(path):
    """큰 파일도 작은 묶음으로 읽어 SHA-256을 계산한다."""
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def cache_fingerprint(cache, vectors):
    """표 내용·행 순서·벡터를 묶어 지문을 만든다. 행 수만 같은 잘못된 묶음을 거절한다."""
    digest = hashlib.sha256()
    digest.update(json.dumps(list(cache.columns), ensure_ascii=False).encode())
    digest.update(pd.util.hash_pandas_object(cache, index=False).to_numpy().tobytes())
    digest.update(str(vectors.shape).encode())
    for start in range(0, len(vectors), 4096):
        digest.update(np.asarray(vectors[start:start + 4096], dtype="<f4").tobytes())
    return digest.hexdigest()


def canonical_cache(frame):
    """내부 열 이름을 전달 규격의 이름으로 바꾼다. 행 순서를 바꾸거나 내용을 채워 넣지 않는다."""
    if any(old in frame and new in frame for old, new in CACHE_NAMES.items()):
        raise ValueError("내부/전달 컬럼이 중복되어 어느 값을 쓸지 알 수 없습니다.")
    return frame.rename(columns=CACHE_NAMES)


def internal_cache(frame):
    """같은 33개 특징 함수를 사용하도록 전달 열 이름만 내부 이름으로 되돌린다."""
    return frame.rename(columns={new: old for old, new in CACHE_NAMES.items()})


def probability(value, name, allow_none=False):
    """점수 범위를 검사한다. null은 필터 없음 또는 사용 가능한 기준 없음일 때만 허용한다."""
    if value is None and allow_none:
        return
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or not 0 <= value <= 1:
        raise ValueError(f"{name}는 0~1의 유한수여야 합니다.")


def read_bundle(folder, check_environment=False):
    """구조와 파일 지문을 검사해 캐시·벡터·LightGBM 원본을 읽는다. pickle을 실행하지 않는다."""
    folder = Path(folder).resolve()
    for name in (*FILES.values(), "meta.json"):
        path = folder / name
        if not path.is_file() or path.is_symlink():
            raise ValueError(f"전달 파일이 없습니다/허용되지 않습니다: {name}")
    meta = json.loads((folder / "meta.json").read_text(encoding="utf-8"))
    if meta.get("schema_version") != 2:
        raise ValueError("전달 규격 2로 다시 내보내세요. 이전 규격은 운영 교체에 사용할 수 없습니다.")
    required = {"model_version", "created_at", "core_version", "core_sha256", "embedding_model", "embedding_revision", "python", "libraries", "metrics", "sha256", "feature_names"}
    if not required.issubset(meta) or any(key in meta for key in ("thresholds", "default_threshold", "similarity_threshold")):
        raise ValueError("meta.json 필수 항목/기준값 단일 저장 규칙이 맞지 않습니다.")
    if meta["core_version"] is not None and meta["core_version"] != __version__:
        raise ValueError("모델과 semcache_core 버전이 다릅니다.")
    if meta["core_sha256"] is not None and meta["core_sha256"] != code_hash():
        raise ValueError("모델과 semcache_core 코드 지문이 다릅니다.")
    if meta.get("encoder") is not None:
        config = {"model_name": meta["embedding_model"], "revision": meta["embedding_revision"],
                  "max_seq_length": meta["max_seq_length"], **meta["encoder"]}
        spec = encoder_spec(config)
        if meta["encoder"] != spec or spec["model_name"] != meta["embedding_model"] or spec["revision"] != meta["embedding_revision"] or spec["max_seq_length"] != meta["max_seq_length"]:
            raise ValueError("기록된 임베딩·토큰화 조건과 서비스 코드가 다릅니다.")
    feature_hash = feature_schema_hash()
    if meta.get("feature_schema_sha256") is not None and meta["feature_schema_sha256"] != feature_hash:
        raise ValueError("특징 schema 지문이 다릅니다.")
    for name in FILES.values():
        if meta["sha256"].get(name) != file_hash(folder / name):
            raise ValueError(f"내보내기 당시와 파일 내용이 다릅니다: {name}")
    if meta.get("sample_validation", {}).get("passed"):
        for name in ("sample_10.csv", "expected.json"):
            path = folder / "validation" / name
            if not path.is_file() or path.is_symlink() or meta["sha256"].get(f"validation/{name}") != file_hash(path):
                raise ValueError(f"공식 검증 파일 내용이 다릅니다: {name}")
    thresholds = json.loads((folder / FILES["thresholds"]).read_text(encoding="utf-8"))
    if set(thresholds) != {"similarity_filter", "policies"} or set(thresholds["policies"]) != {"all"}:
        raise ValueError("현재 확정 정책은 all 1개입니다. 다른 정책은 모델 담당과 별도 규격을 확정하세요.")
    probability(thresholds["similarity_filter"], "similarity_filter", allow_none=True)
    if set(thresholds["policies"]["all"]) != {"verifier"}:
        raise ValueError("all 정책에는 verifier 기준값 하나만 둡니다.")
    probability(thresholds["policies"]["all"]["verifier"], "verifier", allow_none=True)
    cache = pd.read_parquet(folder / FILES["cache"])
    needed = {"cluster_id", "intent", "category", "rep_question", "template_1", "template_2", "purity", "size", "consistency", "fact_rate"}
    if not needed.issubset(cache) or cache["cluster_id"].isna().any() or cache["cluster_id"].duplicated().any():
        raise ValueError("캐시의 군집 번호·대표 문의·답장 틀·군집 특징이 없습니다/중복됩니다.")
    for name in ("intent", "category", "rep_question", "template_1", "template_2"):
        if not cache[name].map(lambda value: isinstance(value, str)).all():
            raise ValueError(f"캐시의 {name}는 문자열이어야 합니다.")
    if cache['rep_question'].str.strip().eq('').any() or cache['template_1'].str.strip().eq('').any():
        raise ValueError("캐시 대표 문의와 첫 답장 틀은 비어 있을 수 없습니다.")
    numeric = cache[["purity", "size", "consistency", "fact_rate"]].to_numpy(dtype=float)
    if not np.isfinite(numeric).all() or (cache["size"] < 0).any() or (cache[["purity", "consistency", "fact_rate"]] < 0).any().any() or (cache[["purity", "consistency", "fact_rate"]] > 1).any().any():
        raise ValueError("캐시 군집 특징값이 잘못됐습니다.")
    vectors = np.load(folder / FILES["vectors"], mmap_mode="r", allow_pickle=False)
    if vectors.ndim != 2 or vectors.shape[1] < 1 or len(cache) < 2 or len(cache) != len(vectors) or vectors.dtype.kind != "f":
        raise ValueError("캐시와 벡터의 행 수·차원·자료형이 맞지 않습니다.")
    for start in range(0, len(vectors), 4096):
        chunk = vectors[start:start + 4096]
        if not np.isfinite(chunk).all() or not np.allclose(np.linalg.norm(chunk, axis=1), 1, atol=.005):
            raise ValueError("캐시 벡터는 유한수이며 길이 1이어야 합니다.")
    if meta.get("cache_fingerprint") and cache_fingerprint(cache, vectors) != meta["cache_fingerprint"]:
        raise ValueError("캐시 내용·행 순서 또는 벡터 지문이 다릅니다.")
    if meta.get("cache_rows") != len(cache) or meta.get("embedding_dimension") != vectors.shape[1]:
        raise ValueError("기록된 캐시 행 수·임베딩 차원이 다릅니다.")
    booster = lgb.Booster(model_file=str(folder / FILES["native"]))
    if booster.feature_name() != FEATURES or meta["feature_names"] != FEATURES:
        raise ValueError("학습 모델·판정 코드·meta의 특징 순서가 다릅니다.")
    if check_environment:
        if not platform.python_version().startswith("3.13."):
            raise ValueError("판정 환경도 Python 3.13이어야 합니다.")
        for name in INFERENCE_PACKAGES:
            expected = meta["libraries"].get(name)
            try:
                actual = importlib.metadata.version(name)
            except importlib.metadata.PackageNotFoundError:
                actual = None
            if not expected or not actual or expected.split("+")[0] != actual.split("+")[0]:
                raise ValueError(f"판정 환경의 {name}가 학습 때와 다릅니다.")
    return meta, thresholds, internal_cache(cache), vectors, booster


def sample_inputs(samples, expected, count=10, tolerance=.01):
    """새 case_id/hit_prob와 기존 id/probability를 읽는다. 서로 충돌하는 이름/기대값은 거절한다."""
    if not samples or not expected or not Path(samples).is_file() or not Path(expected).is_file():
        raise ValueError("담당자가 확인한 sample_10.csv와 expected.json이 필요합니다.")
    frame = pd.read_csv(samples, dtype=str, keep_default_na=False, encoding="utf-8-sig")
    answers = json.loads(Path(expected).read_text(encoding="utf-8"))
    if "case_id" in frame:
        if "id" in frame and not frame["id"].equals(frame["case_id"]):
            raise ValueError("id와 case_id가 서로 다릅니다.")
        frame["id"] = frame["case_id"]
    if isinstance(answers, list):
        if any(not isinstance(row, dict) or not isinstance(row.get("case_id"), str) for row in answers):
            raise ValueError("기대값 목록에는 문자열 case_id가 필요합니다.")
        if len({row["case_id"] for row in answers}) != len(answers):
            raise ValueError("기대값 case_id가 중복됐습니다.")
        answers = {row["case_id"]: {key: value for key, value in row.items() if key != "case_id"} for row in answers}
    if not {"id", "text", "category"}.issubset(frame) or len(frame) != count or frame["id"].duplicated().any() or frame["id"].eq("").any() or not isinstance(answers, dict) or set(answers) != set(frame["id"]):
        raise ValueError(f"id,text,category {count}건과 같은 id의 기대값이 필요합니다. id는 중복/공백을 허용하지 않습니다.")
    if isinstance(tolerance, bool) or not isinstance(tolerance, (int, float)) or not math.isfinite(tolerance) or not 0 <= tolerance <= .01:
        raise ValueError("확률 비교 오차는 0~0.01의 유한수여야 합니다.")
    allowed = {"hit", "cluster_id", "probability", "similarity", "policy", "threshold", "templates", "template", "alternative_template"}
    for identifier, answer in answers.items():
        if not isinstance(answer, dict):
            raise ValueError("기대값은 id별 객체 또는 case_id별 객체 목록이어야 합니다.")
        answer = dict(answer)
        if "case_id" in answer and answer.pop("case_id") != identifier:
            raise ValueError("기대값의 case_id가 키와 다릅니다.")
        if "hit_prob" in answer:
            score = answer.pop("hit_prob")
            if "probability" in answer and answer["probability"] != score:
                raise ValueError("probability와 hit_prob가 서로 다릅니다.")
            answer["probability"] = score
        answers[identifier] = answer
        if not isinstance(answer, dict) or not {"hit", "cluster_id", "probability"}.issubset(answer) or not set(answer).issubset(allowed) or type(answer["hit"]) is not bool or type(answer["cluster_id"]) not in (str, int):
            raise ValueError("기대값에는 hit(bool), cluster_id(문자/정수), probability가 필요합니다.")
        probability(answer["probability"], "expected probability")
        if "similarity" in answer:
            value = answer["similarity"]
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or not -1 <= value <= 1:
                raise ValueError("expected similarity는 -1~1 유한수여야 합니다.")
        if "threshold" in answer:
            probability(answer["threshold"], "expected threshold")
        if "policy" in answer and answer["policy"] != "all":
            raise ValueError("공식 검증 정책은 all이어야 합니다.")
        if "templates" in answer and (not isinstance(answer["templates"], list) or any(not isinstance(value, str) for value in answer["templates"])):
            raise ValueError("expected templates는 문자열 목록이어야 합니다.")
        if any(key in answer and not isinstance(answer[key], str) for key in ("template", "alternative_template")):
            raise ValueError("기대 답장 틀은 문자열이어야 합니다.")
    return frame, answers


def validate_samples(engine, samples, expected, count=10, tolerance=.01):
    """같은 판정기로 공식 10건을 검사한다. 원문·토큰을 결과 로그에 넣지 않는다."""
    frame, answers = sample_inputs(samples, expected, count, tolerance)
    prediction = engine.predict(frame[["text", "category"]])
    mismatches = []
    for index, identifier in enumerate(frame["id"]):
        for key, value in answers[identifier].items():
            actual = prediction.iloc[index][key]
            same = abs(float(actual) - value) <= tolerance if key in {"probability", "similarity"} else actual == value
            if not same:
                mismatches.append({"id": identifier, "field": key})
    return {"passed": not mismatches, "count": count, "mismatches": mismatches, "tolerance": tolerance,
            "sample_sha256": file_hash(samples), "expected_sha256": file_hash(expected)}
