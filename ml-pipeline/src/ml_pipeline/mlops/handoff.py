"""전달 규격 2: 캐시·원본 모델·기준값·공식 검증 자료를 포장한다. 학습 원본은 유지한다."""
from datetime import datetime, timezone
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

from semcache_core import __version__ as CORE_VERSION, code_hash
from semcache_core.contract import (FILES, INFERENCE_PACKAGES, cache_fingerprint, canonical_cache,
                                   file_hash, feature_schema_hash, read_bundle, validate_samples as compare_samples)
from ml_pipeline.features import FEATURES

PACKAGES = (*INFERENCE_PACKAGES, "scikit-learn", "joblib")


def environment_snapshot():
    """학습 순간의 실제 버전과 전체 설치 목록. 과거 모델에 현재 버전을 채워 넣지 않는다."""
    libraries = {}
    for name in PACKAGES:
        try:
            libraries[name] = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            libraries[name] = None
    installed = sorted(f"{dist.metadata['Name']}=={dist.version}" for dist in importlib.metadata.distributions() if dist.metadata.get("Name"))
    return {"python": platform.python_version(), "libraries": libraries, "pip_freeze": installed}


def write_json(path, value):
    """UTF-8 JSON 저장. NaN 같은 규격 밖 숫자를 거절한다."""
    Path(path).write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")


def threshold_override(name, default):
    """이전 내부 API용 숫자 검사. 새 운영 API는 thresholds.json만 사용한다."""
    import os
    raw = os.getenv(name)
    if raw is None or raw == "":
        return default
    value = float(raw)
    if not math.isfinite(value) or not 0 <= value <= 1:
        raise ValueError(f"{name}은 0~1의 유한수여야 합니다.")
    return value


def finite_json(value):
    """측정 불가능 지표는 null로 남긴다. 성공 점수로 바꾸지 않는다."""
    if isinstance(value, dict):
        return {key: finite_json(item) for key, item in value.items() if key != "threshold"}
    if isinstance(value, list):
        return [finite_json(item) for item in value]
    return None if isinstance(value, float) and not math.isfinite(value) else value


def native_classifier(value, metadata):
    """sklearn 모델 또는 model/clf/classifier 묶음을 읽고 최적 학습 횟수를 명시적으로 고른다.
    496 같은 특정 실험 숫자를 새 모델의 기본값으로 복사하지 않는다."""
    recorded = metadata.get("best_iteration")
    if isinstance(value, dict):
        keys = [key for key in ("model", "clf", "classifier") if key in value]
        if len(keys) != 1:
            raise ValueError("모델 묶음에는 model/clf/classifier 중 실제 모델 하나가 필요합니다.")
        bundled = value.get("best_iteration")
        if recorded and bundled and recorded != bundled:
            raise ValueError("모델 묶음과 메타의 최적 iteration이 다릅니다.")
        recorded = recorded or bundled
        value = value[keys[0]]
    booster = value if isinstance(value, lgb.Booster) else getattr(value, "booster_", None)
    if not isinstance(booster, lgb.Booster) or booster.feature_name() != FEATURES:
        raise ValueError("11개 특징 순서가 맞는 LightGBM 모델이 필요합니다.")
    for supplied in (recorded,):
        if supplied is not None and (isinstance(supplied, bool) or not isinstance(supplied, (int, np.integer)) or supplied < 0):
            raise ValueError("기록된 최적 iteration은 0 이상 정수여야 합니다.")
    learned = getattr(value, "best_iteration_", None) or booster.best_iteration
    learned = learned if learned and learned > 0 else None
    if recorded and learned and learned > 0 and recorded != learned:
        raise ValueError("실제 모델과 기록된 최적 iteration이 다릅니다.")
    iteration = recorded or learned or booster.current_iteration()
    if isinstance(iteration, bool) or not isinstance(iteration, (int, np.integer)) or not 1 <= iteration <= booster.current_iteration():
        raise ValueError("최적 iteration은 실제 저장된 모델 범위의 정수여야 합니다.")
    if hasattr(value, "classes_") and list(value.classes_) != [0, 1]:
        raise ValueError("재사용 판정은 0/1 이진 분류 모델이어야 합니다.")
    return booster, int(iteration)


def export_bundle(paths, thresholds, metrics, policy, output, model_version, serving_policy=None,
                  samples=None, expected=None, require_samples=False, tolerance=.01):
    """전체 정책 1개를 새 폴더로 만든다. 공식 샘플은 Export 완료 전에 학습 환경에서 검사한다.
    require_samples=False인 준비용 폴더는 검증 자료가 없으면 운영 교체/승격할 수 없다."""
    from ml_pipeline.mlops.registry import quality_gate
    output = Path(output).resolve()
    if not isinstance(model_version, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,119}", model_version):
        raise ValueError("model_version은 영문·숫자·점·밑줄·대시로 지정하세요.")
    if output.exists():
        raise FileExistsError("기존 전달 폴더는 덮어쓰지 않습니다. 새 폴더를 지정하세요.")
    for key in ("cache", "vectors", "verifier", "metadata"):
        if not paths.get(key) or not Path(paths[key]).is_file():
            raise ValueError(f"전달에 필요한 {key} 파일이 없습니다.")
    if bool(samples) != bool(expected) or require_samples and not (samples and expected):
        raise ValueError("정식 Export에는 담당자가 확인한 sample_10.csv와 expected.json이 필요합니다.")
    metadata = json.loads(Path(paths["metadata"]).read_text(encoding="utf-8"))
    if thresholds.get("selection_split") != "val":
        raise ValueError("판정 기준은 validation에서 선택해야 합니다.")
    selected = thresholds["methods"]["lightgbm"]
    similarity = metadata["candidate_similarity"]
    if similarity != thresholds["candidate_similarity"] or serving_policy and serving_policy.get("candidate_similarity") != similarity:
        raise ValueError("학습·기준값·서비스의 후보 유사도가 다릅니다.")
    original = pd.read_parquet(paths["cache"])
    vectors = np.load(paths["vectors"], mmap_mode="r", allow_pickle=False)
    if metadata.get("cache_fingerprint") and metadata["cache_fingerprint"] != cache_fingerprint(original, vectors):
        raise ValueError("학습 때와 Export 때의 캐시 내용·행 순서가 다릅니다.")
    revision = metadata.get("embedding_revision")
    known_revision = bool(isinstance(revision, str) and re.fullmatch(r"[0-9a-f]{40}", revision) and metadata.get("cache_generation_verified"))
    if "original_training_revision_unknown" in metadata.get("embedding_revision_source", ""):
        known_revision = False
    environment = metadata.get("training_environment", {})
    gate = quality_gate(metrics, policy, validation=selected)
    reasons = list(gate["reasons"])
    if not known_revision:
        reasons.append("캐시 생성 시점의 임베딩 커밋 미확인")
    if not metadata.get("cache_fingerprint"):
        reasons.append("학습 당시 캐시·벡터 지문 없음")
    if metadata.get("core_version") != CORE_VERSION or metadata.get("core_sha256") != code_hash():
        reasons.append("학습 당시 semcache_core 버전/코드 지문 미확인 또는 불일치")
    if not metadata.get("encoder") or metadata.get("feature_schema_sha256") != feature_schema_hash():
        reasons.append("학습 당시 임베딩 조건/특징 schema 지문 미확인")
    if not str(environment.get("python", "")).startswith("3.13.") or any(not environment.get("libraries", {}).get(name) for name in PACKAGES):
        reasons.append("Python 3.13/학습 라이브러리 버전 미확인")
    if selected.get("threshold") is None or not selected.get("achievable_on_val"):
        reasons.append("validation에서 사용 가능한 기본 기준 없음")
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".handoff-", dir=output.parent) as temporary:
        folder = Path(temporary) / "bundle"
        folder.mkdir()
        cache = canonical_cache(original)
        cache.to_parquet(folder / FILES["cache"], index=False)
        shutil.copyfile(paths["vectors"], folder / FILES["vectors"])
        clf = joblib.load(paths["verifier"])
        source_booster, best_iteration = native_classifier(clf, metadata)
        source_booster.save_model(str(folder / FILES["native"]), num_iteration=best_iteration)
        write_json(folder / FILES["thresholds"], {"similarity_filter": similarity, "policies": {"all": {"verifier": selected.get("threshold")}}})
        meta = {"schema_version": 2, "model_version": model_version, "created_at": datetime.now(timezone.utc).isoformat(),
                "template_audit": {"missing_second": int(cache["template_2"].str.strip().eq("").sum()),
                                   "duplicate_second": int((cache["template_1"].eq(cache["template_2"]) & cache["template_2"].str.strip().ne("")).sum())},
                "trained_at": metadata.get("trained_at"), "core_version": metadata.get("core_version"), "core_sha256": metadata.get("core_sha256"),
                "best_iteration": best_iteration, "encoder": metadata.get("encoder"), "embedding_execution": metadata.get("embedding_execution"),
                "feature_schema_sha256": metadata.get("feature_schema_sha256"),
                "classifier": "lightgbm", "policies": ["all"], "embedding_model": metadata["embedding_model"], "embedding_revision": revision,
                "embedding_revision_verified": known_revision, "max_seq_length": metadata["max_seq_length"], "cache_rows": len(cache), "embedding_dimension": vectors.shape[1],
                "python": environment.get("python"), "libraries": environment.get("libraries", {}), "training_pip_freeze": environment.get("pip_freeze", []),
                "metrics": {"evaluated_on": "validation", "evaluation_dataset_sha256": selected.get("evaluation_dataset_sha256"), "all": {"precision": selected.get("val_precision"), "coverage": selected.get("val_hit_rate"),
                              "ap": selected.get("val_ap"), "ap_scope": selected.get("ap_scope"), "recommendations": selected.get("val_hits")}},
                "test_metrics": metrics, "validation_metrics": {key: value for key, value in selected.items() if key != "threshold"}, "quality_gate": gate,
                "readiness": {"deployable": not reasons, "reasons": reasons}, "feature_names": FEATURES,
                "preprocessing_rule": metadata.get("preprocessing_rule"), "sampling": metadata.get("sampling"),
                "serving_rules": metadata.get("serving_rules", {}),
                "serving_policy": {key: value for key, value in (serving_policy or metadata.get("serving_policy", {})).items() if key != "candidate_similarity"},
                "monitoring_reference": metadata.get("monitoring_reference"), "cache_fingerprint": cache_fingerprint(cache, vectors),
                "training_cache_fingerprint": metadata.get("cache_fingerprint"), "sample_validation": {"status": "pending", "passed": False},
                "sha256": {name: file_hash(folder / name) for name in FILES.values()}}
        write_json(folder / "meta.json", finite_json(meta))
        validation_dir = folder / "validation"
        validation_dir.mkdir()
        if samples and expected:
            for source, name in ((samples, "sample_10.csv"), (expected, "expected.json")):
                shutil.copyfile(source, validation_dir / name)
            checked_samples = validate_samples(folder, validation_dir / "sample_10.csv", validation_dir / "expected.json", tolerance=tolerance)
            if not checked_samples["passed"]:
                raise ValueError("공식 샘플 기대 결과가 다릅니다. Export를 완료하지 않았습니다.")
            meta["sample_validation"] = {"status": "passed", **checked_samples}
            meta["sha256"].update({f"validation/{name}": file_hash(validation_dir / name) for name in ("sample_10.csv", "expected.json")})
        else:
            meta["readiness"]["reasons"].append("담당자의 공식 검증 10건 미확인")
            meta["readiness"]["deployable"] = False
        write_json(folder / "meta.json", finite_json(meta))
        checked = validate_bundle(folder)
        booster = read_bundle(folder)[-1]
        example = pd.DataFrame(np.random.default_rng(42).uniform(size=(8, len(FEATURES))), columns=FEATURES)
        if not np.allclose(source_booster.predict(example, num_iteration=best_iteration), booster.predict(example), atol=1e-10):
            raise ValueError("pkl과 LightGBM txt의 판정 결과가 다릅니다.")
        if output.exists():
            raise FileExistsError("출력 폴더가 이미 생겼습니다. 새 폴더를 지정하세요.")
        folder.rename(output)
    return {**checked, "bundle": str(output)}


def validate_bundle(folder, require_ready=False, check_environment=False):
    """공통 구조 검사 후 학습 근거·품질·공식 샘플 준비 여부를 확인한다."""
    folder = Path(folder).resolve()
    meta, thresholds, cache, vectors, _ = read_bundle(folder)
    reasons = list(meta.get("readiness", {}).get("reasons", []))
    if not meta.get("embedding_revision_verified") or not isinstance(meta.get("embedding_revision"), str) or not re.fullmatch(r"[0-9a-f]{40}", meta["embedding_revision"]):
        reasons.append("임베딩 생성 커밋 미확인")
    if not meta.get("training_cache_fingerprint"):
        reasons.append("학습 시점의 캐시·벡터 지문 없음")
    if meta.get("core_version") != CORE_VERSION or meta.get("core_sha256") != code_hash():
        reasons.append("학습/판정 코드 버전 미확인")
    if not meta.get("encoder") or meta.get("feature_schema_sha256") != feature_schema_hash():
        reasons.append("학습 당시 임베딩 조건/특징 schema 지문 미확인")
    if not str(meta.get("python", "")).startswith("3.13.") or any(not meta.get("libraries", {}).get(name) for name in PACKAGES):
        reasons.append("학습 환경 버전 미확인")
    from ml_pipeline.mlops.registry import quality_gate
    gate = quality_gate(meta.get("test_metrics", {}), meta["quality_gate"]["policy"], validation=meta.get("validation_metrics"))
    if not gate["passed"] or thresholds["policies"]["all"]["verifier"] is None:
        reasons.extend(gate["reasons"] or ["운영 기준 검증 미통과"])
    if not meta.get("sample_validation", {}).get("passed"):
        reasons.append("담당자의 공식 검증 10건 미확인")
    else:
        for name in ("sample_10.csv", "expected.json"):
            path = folder / "validation" / name
            if not path.is_file() or meta["sha256"].get(f"validation/{name}") != file_hash(path):
                raise ValueError(f"공식 검증 파일 내용이 다릅니다: {name}")
    if check_environment:
        actual = environment_snapshot()
        if not actual["python"].startswith("3.13."):
            raise ValueError("판정 환경도 Python 3.13이어야 합니다.")
        for name in INFERENCE_PACKAGES:
            recorded, installed = meta.get("libraries", {}).get(name), actual["libraries"].get(name)
            if not recorded or not installed or recorded.split("+")[0] != installed.split("+")[0]:
                raise ValueError(f"판정 환경의 {name}가 학습 때와 다릅니다.")
    if require_ready and reasons:
        raise ValueError("교체 준비 미완료: " + "; ".join(dict.fromkeys(reasons)))
    return {"bundle": str(folder), "model_version": meta["model_version"], "structure_passed": True, "deployable": not reasons,
            "reasons": list(dict.fromkeys(reasons)), "cache_rows": len(cache), "embedding_dimension": vectors.shape[1]}


def load_bundle(folder, require_ready=True):
    """MLflow와 로컬 전달이 같은 판정기를 쓰도록 연결한다."""
    from ml_pipeline.mlops.model_bundle import SemanticCacheModel
    validate_bundle(folder, require_ready=require_ready, check_environment=require_ready)
    model = SemanticCacheModel()
    model.load_folder(folder)
    return model


def validate_samples(folder, samples=None, expected=None, count=10, tolerance=.01):
    """공식 기대값 비교. 외부 경로를 생략하면 전달 폴더 validation/을 사용한다."""
    from semcache_core.model import DecisionEngine
    folder = Path(folder)
    validate_bundle(folder, check_environment=True)
    engine = DecisionEngine(folder)
    if engine.metadata.get("core_version") != CORE_VERSION or engine.metadata.get("core_sha256") != code_hash() or not engine.metadata.get("embedding_revision_verified"):
        raise ValueError("샘플 검증 전에 학습 코드 버전과 임베딩 생성 기록을 확인하세요.")
    result = compare_samples(engine, samples or folder / "validation/sample_10.csv", expected or folder / "validation/expected.json", count, tolerance)
    return {**result, "model_version": engine.metadata["model_version"]}


def fetch_bundle(model_uri, output):
    """등록 모델의 전달 폴더를 새 로컬 폴더에 받는다. 별칭은 자동 이동하지 않는다."""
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
            raise ValueError("전달용 폴더가 없습니다. 새 코드로 준비/등록하세요.")
        bundle = (location / delivery["path"]).resolve()
        if not bundle.is_relative_to(location.resolve()):
            raise ValueError("MLflow 전달 폴더 위치가 잘못됐습니다.")
        checked = validate_bundle(bundle)
        shutil.copytree(bundle, output)
    return {**checked, "bundle": str(output)}
