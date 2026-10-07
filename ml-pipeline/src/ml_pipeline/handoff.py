"""백엔드 전달 준비: 학습 결과를 고정 이름의 폴더로 포장하고 검사한다.

내부 학습 파일 이름은 바꾸지 않는다. 전달용 복사본만 만들며, 정보가 없으면
모른다고 기록한다. 예전 벡터를 새 BGE 버전으로 만들었다고 꾸미지 않는다.
"""
from datetime import datetime, timezone
import hashlib
import importlib.metadata
import json
import math
from pathlib import Path
import platform
import re
import shutil
import tempfile

import joblib
import lightgbm as lgb
import numpy as np
import pandas as pd

from ml_pipeline.features import FEATURES
from ml_pipeline.tracking import file_hash

FILES = {"cache": "cache_intent_clean.parquet", "vectors": "cache_emb.npy",
         "verifier": "verifier_lgbm.pkl", "native": "verifier_lgbm.txt"}
PACKAGES = ("scikit-learn", "lightgbm", "numpy", "pandas", "pyarrow",
            "sentence-transformers", "torch", "joblib")


def environment_snapshot():
    """현재 Python과 패키지의 정확한 버전을 읽는다. 학습 시점에 호출해 증거로 남긴다."""
    libraries = {}
    for name in PACKAGES:
        try:
            libraries[name] = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            libraries[name] = None
    return {"python": platform.python_version(), "libraries": libraries}


def cache_fingerprint(cache, vectors):
    """캐시 내용·행 순서와 벡터를 함께 지문으로 남긴다. 행 수만 같고 순서가 다르면 잡아낸다.
    큰 벡터는 작은 묶음으로 읽어 전체를 메모리에 복사하지 않는다."""
    digest = hashlib.sha256()
    digest.update(json.dumps(list(cache.columns), ensure_ascii=False).encode())
    digest.update(pd.util.hash_pandas_object(cache, index=False).to_numpy().tobytes())
    digest.update(str(vectors.shape).encode())
    for start in range(0, len(vectors), 4096):
        digest.update(np.asarray(vectors[start:start + 4096], dtype="<f4").tobytes())
    return digest.hexdigest()


def write_json(path, value):
    """NaN 같은 JSON 규격 밖 숫자를 허용하지 않고 UTF-8 문서를 저장한다."""
    Path(path).write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")


def threshold_override(name, default):
    """서비스 환경변수가 있으면 기본 기준 대신 사용한다. NaN·범위 밖 값은 시작을 실패시킨다."""
    import os
    raw = os.getenv(name)
    if raw is None or raw == "":
        return default
    value = float(raw)
    if not math.isfinite(value) or not 0 <= value <= 1:
        raise ValueError(f"{name}은 0~1의 유한수여야 합니다.")
    return value


def finite_json(value):
    """측정할 수 없었던 지표 NaN/inf는 JSON null로 남긴다. 성공 점수로 바꾸지 않는다."""
    if isinstance(value, dict):
        return {key: finite_json(item) for key, item in value.items()}
    if isinstance(value, list):
        return [finite_json(item) for item in value]
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return value


def export_bundle(paths, thresholds, metrics, policy, output, model_version, serving_policy=None):
    """캐시·벡터·pkl·LightGBM txt·meta.json을 새 폴더에 내보낸다.
    입력은 기존 파일과 평가 결과다. 재학습/등록/서버 호출은 하지 않는다.
    먼저 임시 폴더에서 완성하고 검사한 뒤 옮겨 중간 파일을 전달하지 않는다.
    품질이나 과거 학습 정보가 부족해도 준비용 포장은 가능하나 deployable=False가 된다."""
    from ml_pipeline.registry import quality_gate
    output = Path(output).resolve()
    if not isinstance(model_version, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,119}", model_version):
        raise ValueError("model_version은 영문·숫자·점·밑줄·대시로 지정하세요.")
    if output.exists():
        raise FileExistsError("기존 전달 폴더는 덮어쓰지 않습니다. 새 버전 폴더를 지정하세요.")
    for key in ("cache", "vectors", "verifier", "metadata"):
        if not paths.get(key) or not Path(paths[key]).is_file():
            raise ValueError(f"전달에 필요한 {key} 파일이 없습니다.")
    metadata = json.loads(Path(paths["metadata"]).read_text(encoding="utf-8"))
    selected = thresholds["methods"]["lightgbm"]
    if thresholds.get("selection_split") != "val":
        raise ValueError("기본 판정 기준은 val에서 선택해야 합니다.")
    similarity = metadata["candidate_similarity"]
    if similarity != thresholds["candidate_similarity"]:
        raise ValueError("학습과 기준값의 후보 유사도가 다릅니다.")
    revision = metadata.get("embedding_revision")
    # 등록 시 현재 refs/main으로 채운 값은 과거 벡터 생성의 증거가 아니다.
    known_revision = bool(isinstance(revision, str) and re.fullmatch(r"[0-9a-f]{40}", revision) and metadata.get("cache_generation_verified"))
    if "original_training_revision_unknown" in metadata.get("embedding_revision_source", ""):
        known_revision = False
    environment = metadata.get("training_environment", {})
    gate = quality_gate(metrics, policy)
    reasons = list(gate["reasons"])
    if not known_revision:
        reasons.append("캐시 생성 시점의 임베딩 커밋을 확인할 수 없음")
    if not metadata.get("cache_fingerprint"):
        reasons.append("학습 당시 캐시·벡터의 내용과 행 순서 지문이 없음")
    if not str(environment.get("python", "")).startswith("3.13."):
        reasons.append("학습 Python 3.13의 실제 버전 기록이 없음")
    if any(not environment.get("libraries", {}).get(name) for name in PACKAGES):
        reasons.append("학습 라이브러리의 정확한 버전 기록이 없음")
    if selected.get("threshold") is None or not selected.get("achievable_on_val"):
        reasons.append("val에서 사용 가능한 기본 판정 기준이 없음")
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".handoff-", dir=output.parent) as temporary:
        folder = Path(temporary) / "bundle"
        folder.mkdir()
        for key in ("cache", "vectors", "verifier"):
            shutil.copy2(paths[key], folder / FILES[key])
        clf = joblib.load(folder / FILES["verifier"])
        if list(clf.feature_name_) != FEATURES:
            raise ValueError("판정 모델의 특징 이름과 순서가 다릅니다.")
        clf.booster_.save_model(str(folder / FILES["native"]))
        meta = {"schema_version": 1, "model_version": model_version,
                "created_at": datetime.now(timezone.utc).isoformat(),
                "trained_at": metadata.get("trained_at"),
                "embedding_model": metadata["embedding_model"], "embedding_revision": revision,
                "embedding_revision_verified": known_revision,
                "cache_generation_verified": bool(metadata.get("cache_generation_verified")),
                "default_threshold": selected.get("threshold"), "similarity_threshold": similarity,
                "python": environment.get("python"), "libraries": environment.get("libraries", {}),
                "export_environment": environment_snapshot(),
                "val_metrics": {"hit_rate": selected.get("val_hit_rate"), "precision": selected.get("val_precision")},
                "test_metrics": metrics, "quality_gate": gate,
                "readiness": {"deployable": not reasons, "reasons": reasons},
                "feature_names": FEATURES, "max_seq_length": metadata["max_seq_length"],
                "serving_policy": serving_policy if serving_policy is not None else metadata.get("serving_policy", {}),
                "monitoring_reference": metadata.get("monitoring_reference"),
                "cache_fingerprint": metadata.get("cache_fingerprint"),
                "sample_validation": {"status": "pending", "reason": "모델 담당의 검증 10건과 기대 결과 필요"},
                "sha256": {name: file_hash(folder / name) for name in FILES.values()}}
        write_json(folder / "meta.json", finite_json(meta))
        checked = validate_bundle(folder)
        # 다른 작업이 같은 출력 폴더를 만들었으면 덮어쓰지 않는다.
        if output.exists():
            raise FileExistsError("출력 폴더가 이미 생겼습니다. 다른 출력 위치를 지정하세요.")
        folder.rename(output)
    return {**checked, "bundle": str(output)}


def validate_bundle(folder, require_ready=False, check_environment=False):
    """파일 손상·캐시 행 순서·특징 순서·pkl/txt의 차이를 검사한다.
    require_ready는 운영 조건까지 요구한다. 과거 학습 정보가 불명확하면 승인하지 않는다.
    check_environment는 모델을 실행할 환경이 학습 환경과 맞는지도 검사한다."""
    folder = Path(folder).resolve()
    for name in (*FILES.values(), "meta.json"):
        if not (folder / name).is_file():
            raise ValueError(f"전달 파일이 없습니다: {name}")
    meta = json.loads((folder / "meta.json").read_text(encoding="utf-8"))
    required = {"schema_version", "model_version", "created_at", "embedding_model", "embedding_revision",
                "default_threshold", "similarity_threshold", "python", "libraries", "val_metrics", "sha256"}
    if not required.issubset(meta) or meta["schema_version"] != 1:
        raise ValueError("meta.json의 필수 항목 또는 규격 버전이 다릅니다.")
    for name in FILES.values():
        if meta["sha256"].get(name) != file_hash(folder / name):
            raise ValueError(f"내보내기 당시와 파일 내용이 다릅니다: {name}")
    for name in ("default_threshold", "similarity_threshold"):
        value = meta[name]
        if value is None and name == "default_threshold":
            continue
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or not 0 <= value <= 1:
            raise ValueError(f"{name}는 0~1의 유한수로 지정하세요.")
    cache = pd.read_parquet(folder / FILES["cache"])
    needed_columns = {"rep_text", "category", "purity", "size", "consistency", "fact_rate", "reply1"}
    if not needed_columns.issubset(cache.columns):
        raise ValueError("캐시에 필요한 대표 문의·특징·답변 컬럼이 없습니다.")
    for column in ("rep_text", "category", "reply1"):
        if not cache[column].map(lambda value: isinstance(value, str)).all():
            raise ValueError(f"캐시의 {column}는 문자열이어야 합니다.")
    numeric = cache[["purity", "size", "consistency", "fact_rate"]].to_numpy(dtype=float)
    if not np.isfinite(numeric).all() or (cache["size"] < 0).any():
        raise ValueError("캐시의 특징값이 잘못됐습니다.")
    vectors = np.load(folder / FILES["vectors"], mmap_mode="r", allow_pickle=False)
    if vectors.ndim != 2 or vectors.shape[1] < 1 or len(cache) < 2 or len(cache) != len(vectors) or vectors.dtype.kind != "f":
        raise ValueError("캐시와 벡터의 행 수·차원·자료형이 맞지 않습니다.")
    for start in range(0, len(vectors), 4096):
        chunk = vectors[start:start + 4096]
        if not np.isfinite(chunk).all() or not np.allclose(np.linalg.norm(chunk, axis=1), 1, atol=.005):
            raise ValueError("캐시의 벡터가 유한수·길이 1 조건을 충족하지 않습니다.")
    if meta.get("cache_fingerprint") and cache_fingerprint(cache, vectors) != meta["cache_fingerprint"]:
        raise ValueError("학습 때와 전달 때의 캐시 내용·행 순서 또는 벡터가 다릅니다.")
    clf = joblib.load(folder / FILES["verifier"])
    booster = lgb.Booster(model_file=str(folder / FILES["native"]))
    if list(clf.feature_name_) != FEATURES or booster.feature_name() != FEATURES or meta.get("feature_names") != FEATURES:
        raise ValueError("학습·판정 모델·meta의 특징 순서가 다릅니다.")
    example = pd.DataFrame(np.random.default_rng(42).uniform(size=(8, len(FEATURES))), columns=FEATURES)
    if not np.allclose(clf.predict_proba(example)[:, 1], booster.predict(example), atol=1e-10):
        raise ValueError("pkl과 LightGBM txt의 판정 결과가 다릅니다.")
    reasons = list(meta.get("readiness", {}).get("reasons", []))
    # 메타정보의 준비 완료 표시만 믿지 않고 실제 조건을 다시 확인한다.
    revision = meta.get("embedding_revision")
    if not isinstance(revision, str) or not re.fullmatch(r"[0-9a-f]{40}", revision) or not meta.get("embedding_revision_verified"):
        reasons.append("임베딩 생성 커밋 미확인")
    if not meta.get("cache_fingerprint"):
        reasons.append("학습 시점의 캐시·벡터 지문 없음")
    if not str(meta.get("python", "")).startswith("3.13.") or any(not meta.get("libraries", {}).get(name) for name in PACKAGES):
        reasons.append("학습 환경 버전 미확인")
    gate = meta.get("quality_gate", {})
    from ml_pipeline.registry import quality_gate
    recalculated_gate = quality_gate(meta.get("test_metrics", {}), gate["policy"])
    if not gate.get("passed") or not recalculated_gate["passed"] or not meta.get("readiness", {}).get("deployable") or meta["default_threshold"] is None:
        reasons.append("운영 기준 검증 미통과")
    if require_ready and reasons:
        raise ValueError("교체 준비 미완료: " + "; ".join(dict.fromkeys(reasons)))
    if check_environment:
        actual = environment_snapshot()
        if not str(actual["python"]).startswith("3.13."):
            raise ValueError("판정 환경도 Python 3.13이어야 합니다.")
        for name, expected in meta.get("libraries", {}).items():
            # GPU/CPU 표기 +cu126/+cpu는 달라도 PyTorch 본체 버전은 같아야 한다.
            installed = actual["libraries"].get(name)
            if not expected or not installed or expected.split("+")[0] != installed.split("+")[0]:
                raise ValueError(f"판정 환경의 {name}가 학습 때와 다릅니다.")
    return {"bundle": str(folder), "model_version": meta["model_version"], "structure_passed": True,
            "deployable": not reasons, "reasons": list(dict.fromkeys(reasons)),
            "cache_rows": len(cache), "embedding_dimension": vectors.shape[1]}


def load_bundle(folder, require_ready=True):
    """고정 이름 폴더에서 기존 추천 함수를 재사용한다. 정식 판정 규격이 오면 이 경계를 맞춘다."""
    from ml_pipeline.model_bundle import SemanticCacheModel
    validate_bundle(folder, require_ready=require_ready, check_environment=require_ready)
    folder = Path(folder)
    model = SemanticCacheModel()
    model.load_folder(folder)
    return model


def validate_samples(folder, samples, expected, count=10, tolerance=1e-5):
    """담당자가 제공한 CSV와 JSON 기대 결과를 비교한다. 모델 출력 자체를 정답으로 꾸미지 않는다.
    CSV: id,text,category. JSON: id별로 accepted와 비교할 판정 항목을 적은 사전.
    10건 모두 기대 결과가 필요하다. 문의 원문은 검사 결과 로그에 넣지 않는다."""
    if not samples or not expected or not Path(samples).is_file() or not Path(expected).is_file():
        raise ValueError("sample_10.csv와 모델 담당이 확인한 expected.json이 필요합니다.")
    frame = pd.read_csv(samples, dtype=str, keep_default_na=False, encoding="utf-8-sig")
    answers = json.loads(Path(expected).read_text(encoding="utf-8"))
    if not {"id", "text", "category"}.issubset(frame.columns) or len(frame) != count:
        raise ValueError(f"CSV에는 id,text,category와 정확히 {count}건이 필요합니다.")
    if frame["id"].duplicated().any() or frame["id"].eq("").any() or not isinstance(answers, dict) or set(answers) != set(frame["id"]):
        raise ValueError("CSV의 id는 중복할 수 없습니다. 기대 결과의 id와 일치시켜 주세요.")
    if isinstance(tolerance, bool) or not math.isfinite(tolerance) or tolerance < 0 or tolerance > .01:
        raise ValueError("비교 오차는 0~0.01의 유한수여야 합니다.")
    allowed = {"accepted", "probability", "similarity", "template", "alternative_template", "requires_human_review", "placeholders"}
    for result in answers.values():
        if not isinstance(result, dict) or not isinstance(result.get("accepted"), bool) or not set(result).issubset(allowed):
            raise ValueError("기대 결과에는 accepted의 참/거짓이 필요합니다. 알 수 없는 판정 항목은 사용하지 마세요.")
        for key in ("probability", "similarity"):
            if key in result and (isinstance(result[key], bool) or not isinstance(result[key], (int, float)) or not math.isfinite(result[key])):
                raise ValueError("기대 점수는 유한수여야 합니다.")
    # 생성 커밋이 불명확한 채 정답을 비교하지 않도록 생성 정보·실행 환경을 먼저 확인한다.
    model = load_bundle(folder, require_ready=True)
    chunks = [model.predict(None, frame.iloc[start:start + 64][["text", "category"]]) for start in range(0, len(frame), 64)]
    prediction = pd.concat(chunks, ignore_index=True)
    mismatches = []
    for index, identifier in enumerate(frame["id"]):
        for key, value in answers[identifier].items():
            actual = prediction.iloc[index][key]
            matches = abs(float(actual) - value) <= tolerance if key in {"probability", "similarity"} else actual == value
            if not matches:
                mismatches.append({"id": identifier, "field": key})
    return {"passed": not mismatches, "count": count, "mismatches": mismatches,
            "model_version": json.loads((Path(folder) / "meta.json").read_text())["model_version"],
            "sample_sha256": file_hash(samples), "expected_sha256": file_hash(expected), "tolerance": tolerance}


def fetch_bundle(model_uri, output):
    """새 MLflow 모델의 handoff 폴더를 로컬 전달과 같은 형태로 받는다.
    다운로드 위치는 새 폴더여야 한다. 이전 모델에 handoff가 없으면 새 코드로 등록해야 한다."""
    import mlflow.artifacts
    if not model_uri.startswith("models:/"):
        raise ValueError("등록 모델의 models:/ 주소를 지정하세요.")
    output = Path(output).resolve()
    if output.exists():
        raise FileExistsError("받을 위치는 새 폴더로 지정하세요.")
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".receive-", dir=output.parent) as folder:
        location = Path(mlflow.artifacts.download_artifacts(artifact_uri=model_uri, dst_path=folder))
        info = mlflow.models.Model.load(str(location / "MLmodel"))
        delivery = info.flavors["python_function"].get("artifacts", {}).get("handoff")
        if not delivery:
            raise ValueError("이전 모델에는 전달용 폴더가 없습니다. 새 코드로 등록하세요.")
        bundle = (location / delivery["path"]).resolve()
        if not bundle.is_relative_to(location.resolve()):
            raise ValueError("MLflow 전달 폴더 위치가 잘못됐습니다.")
        checked = validate_bundle(bundle)
        shutil.copytree(bundle, output)
    return {**checked, "bundle": str(output)}
