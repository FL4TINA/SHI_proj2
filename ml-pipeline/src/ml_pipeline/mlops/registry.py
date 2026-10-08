"""추론 구성품을 MLflow 모델 버전으로 등록하고 품질 확인 후 배포 별명을 바꾼다.
등록(candidate)은 보관, 승인(champion)은 실제 API에서 사용할 버전 선택이다."""
from datetime import datetime, timezone
import importlib.metadata
import json
import math
import re
from pathlib import Path
import tempfile

import numpy as np
import pandas as pd

from ml_pipeline.features import FEATURES
from ml_pipeline.mlops.tracking import dataset_path, file_hash


def quality_gate(metrics, policy, validation=None, champion_coverage=None):
    """최종 test의 의도 일치율·적중률·채택 수가 배포 기준을 넘는지 확인한다.
    정답이 없거나 숫자가 잘못된 경우도 통과시키지 않는다. 사람 답변 정확도와 구별한다."""
    reasons = []
    if metrics.get("is_demo_data"):
        reasons.append("가상 연습 자료는 실제 모델 배포 근거로 사용할 수 없음")
    if policy.get("quality_policy_confirmed") is False:
        reasons.append("서비스 품질 기준의 담당자 확정 필요")
    if "min_val_precision" in policy or "min_val_hits" in policy:
        validation = validation or {}
        for key, minimum in (("val_precision", policy.get("min_val_precision", 0)), ("val_hits", policy.get("min_val_hits", 0))):
            value = validation.get(key)
            if not isinstance(value, (int, float)) or isinstance(value, bool) or not math.isfinite(value) or value < minimum:
                reasons.append(f"validation {key}={value}, 필요 기준 {minimum}")
    if champion_coverage is not None and "max_validation_coverage_drop" in policy:
        value = (validation or {}).get("val_hit_rate")
        if not isinstance(value, (int, float)) or not math.isfinite(value) or value < champion_coverage - policy["max_validation_coverage_drop"]:
            reasons.append("validation 처리 비율이 Champion보다 허용 범위 이상 감소함")
    values = metrics.get("lightgbm", {})
    if metrics.get("evaluation_split") != "test" or not values.get("achievable_on_val", False):
        reasons.append("val 선택 또는 최종 test 평가가 확인되지 않음")
    for key, minimum in (("precision", policy["min_test_precision"]), ("hit_rate", policy["min_test_hit_rate"]), ("hits", policy["min_test_hits"])):
        value = values.get(key)
        if not isinstance(value, (int, float)) or isinstance(value, bool) or not math.isfinite(value) or value < minimum:
            reasons.append(f"test {key}={value}, 필요 기준 {minimum}")
    if policy["require_human_review"] and metrics.get("human_review_status") != "approved":
        reasons.append("팀의 실제 답변 검토가 승인되지 않음")
    return {"passed": not reasons, "reasons": reasons, "policy": policy, "precision_basis": "intent label agreement"}


def model_requirements(embedding_model=False):
    """현재 실행의 핵심 패키지 버전을 저장한다. 재배포 환경은 CPU 휠로도 복원할 수 있다.
    GPU Docker API는 이미 설치한 CUDA 환경을 사용하므로 이 파일로 GPU를 CPU로 교체하지 않는다."""
    packages = ["mlflow", "numpy", "pandas", "scikit-learn", "lightgbm", "xgboost-cpu", "catboost", "joblib", "pyarrow", "threadpoolctl", "kedro"]
    requirements = [f"{name}=={importlib.metadata.version(name)}" for name in packages]
    if embedding_model:
        requirements.append("--extra-index-url https://download.pytorch.org/whl/cpu")
        requirements.extend(f"{package}=={importlib.metadata.version(package).split(chr(43))[0]}"
                            for package in ("torch", "sentence-transformers"))
        for package in ("transformers", "tokenizers", "huggingface-hub", "safetensors"):
            try:
                requirements.append(f"{package}=={importlib.metadata.version(package)}")
            except importlib.metadata.PackageNotFoundError:
                pass
    return requirements


def register_bundle(recorder):
    """캐시·벡터·서비스 LGB·val 통과선을 한 MLflow 버전으로 묶는다.
    모델을 새로 학습하지 않는다. candidate만 갱신하고 champion은 명시적 승인 명령으로 바꾼다."""
    import mlflow
    from mlflow.models import ModelSignature
    from mlflow.types import ColSpec, Schema, ParamSchema, ParamSpec
    from ml_pipeline.mlops.model_bundle import SemanticCacheModel
    paths = {key: dataset_path(recorder.catalog, name) for key, name in {
        "verifier": "verifier_model", "cache": "cache_entries", "vectors": "cache_vectors", "metadata": "verifier_metadata", "thresholds": "thresholds"}.items()}
    for key, path in paths.items():
        if path is None or not path.is_file():
            raise ValueError(f"모델 등록에 필요한 {key} 파일이 없습니다.")
    metrics = recorder.catalog.load("test_metrics")
    if recorder.parameters.get("mlops", {}).get("data_origin") == "synthetic_demo":
        metrics = {**metrics, "is_demo_data": True}
    metadata = json.loads(paths["metadata"].read_text(encoding="utf-8"))
    # 과거 파일에 학습 커밋이 없는 경우 그 사실을 보존한다. 배포는 현재 로컬 스냅샷에 고정한다.
    # 원래 모델 파일을 수정하지 않으며, 과거 학습 버전을 확인했다고 주장하지 않는다.
    if not metadata.get("embedding_revision"):
        metadata["embedding_revision_at_training"] = None
        cache_root = recorder.parameters.get("embedding", {}).get("model_cache_dir")
        if cache_root:
            cached_model = "models--" + metadata["embedding_model"].replace("/", "--")
            cache = recorder.project / cache_root / cached_model
            reference = cache / "refs/main"
            if reference.is_file():
                revision = reference.read_text().strip()
                if re.fullmatch(r"[0-9a-f]{40}", revision) and (cache / "snapshots" / revision).is_dir():
                    metadata["embedding_revision"] = revision
                    metadata["embedding_revision_source"] = "cached_main_at_registration; original_training_revision_unknown"
    metadata["serving_policy"] = recorder.configuration["serving"]
    # 후보 필터는 모델 학습 때의 메타데이터를 사용한다. 등록 시 임의로 바꾸지 않는다.
    if metadata["candidate_similarity"] != recorder.configuration["serving"]["candidate_similarity"]:
        raise ValueError("학습과 배포의 후보 유사도 기준이 다릅니다. 같은 설정으로 학습/등록하세요.")
    val_path = dataset_path(recorder.catalog, "val_scored")
    if val_path and val_path.is_file():
        val = pd.read_parquet(val_path, columns=["sim", "p"])
        metadata["monitoring_reference"] = {key: np.histogram(np.clip(val[column], 0, 1), bins=np.linspace(0, 1, 11))[0].tolist()
                                            for key, column in (("similarity", "sim"), ("probability", "p"))}
    thresholds = recorder.catalog.load("thresholds")
    gate = quality_gate(metrics, recorder.configuration["promotion"],
                        validation=thresholds["methods"]["lightgbm"])
    with tempfile.TemporaryDirectory(prefix="mlflow-model-") as folder:
        metadata_file = Path(folder) / "metadata.json"
        metadata_file.write_text(json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8")
        gate_file = Path(folder) / "quality_gate.json"
        gate_file.write_text(json.dumps(gate, ensure_ascii=False, indent=2), encoding="utf-8")
        metrics_file = Path(folder) / "test_metrics.json"
        metrics_file.write_text(json.dumps(metrics, ensure_ascii=False, indent=2), encoding="utf-8")
        artifacts = {key: str(path) for key, path in paths.items()}
        artifacts.update(metadata=str(metadata_file), metrics=str(metrics_file), quality_gate=str(gate_file))
        # 로컬 전달과 MLflow 전달이 같은 다섯 파일을 쓰도록 폴더 전체도 함께 보관한다.
        # 이전 학습 정보가 없는 모델도 연구용으로 저장하되, 준비 미완료 이유를 숨기지 않는다.
        from ml_pipeline.mlops.handoff import export_bundle
        handoff = export_bundle({**paths, "metadata": metadata_file}, thresholds,
                                metrics, recorder.configuration["promotion"], Path(folder) / "handoff",
                                model_version=f"run-{recorder.run_id}",
                                samples=(recorder.project / recorder.configuration["handoff"]["samples"]["path"]) if recorder.configuration["handoff"]["samples"].get("path") else None,
                                expected=(recorder.project / recorder.configuration["handoff"]["samples"]["expected"]) if recorder.configuration["handoff"]["samples"].get("expected") else None,
                                tolerance=recorder.configuration["handoff"]["samples"]["tolerance"])
        artifacts["handoff"] = str(Path(folder) / "handoff")
        input_schema = Schema([ColSpec("string", "text"), ColSpec("string", "category")])
        output_schema = Schema([ColSpec("boolean", "hit"), ColSpec("long", "cluster_id"), ColSpec("boolean", "accepted"), ColSpec("double", "similarity"), ColSpec("double", "probability"),
                                ColSpec("double", "hit_prob"), ColSpec("string", "policy"), ColSpec("double", "threshold", required=False),
                                ColSpec("string", "template"), ColSpec("string", "alternative_template"), ColSpec("string", "placeholders"), ColSpec("boolean", "requires_human_review")])
        info = mlflow.pyfunc.log_model(name="semantic_cache", python_model=SemanticCacheModel(), artifacts=artifacts,
                                     code_paths=[str(recorder.project / "src/ml_pipeline"), str(recorder.project / "src/semcache_core")], signature=ModelSignature(input_schema, output_schema, ParamSchema([ParamSpec("threshold", "double", None)])),
                                     pip_requirements=model_requirements(embedding_model=True), metadata={"requires_human_review": True})
        version = mlflow.register_model(info.model_uri, recorder.configuration["registered_model"])
        name = version.name
        recorder.client.set_model_version_tag(name, version.version, "quality.passed", str(gate["passed"]).lower())
        recorder.client.set_model_version_tag(name, version.version, "quality.reasons", json.dumps(gate["reasons"], ensure_ascii=False))
        recorder.client.set_model_version_tag(name, version.version, "precision_basis", "intent_label_agreement")
        recorder.client.set_model_version_tag(name, version.version, "embedding.revision_pinned", str(bool(metadata.get("embedding_revision"))).lower())
        recorder.client.set_model_version_tag(name, version.version, "handoff.deployable", str(handoff["deployable"]).lower())
        recorder.client.set_model_version_tag(name, version.version, "handoff.version", handoff["model_version"])
        recorder.client.set_registered_model_alias(name, "candidate", version.version)
        recorder.record_json("model_manifest.json", {"name": name, "version": version.version, "model_uri": info.model_uri,
                                                    "source_files": {key: file_hash(path) for key, path in paths.items()},
                                                    "artifact_sha256": {key: file_hash(path) for key, path in artifacts.items() if Path(path).is_file()},
                                                    "handoff": handoff, "quality_gate": gate})
        recorder.client.set_tag(recorder.run_id, "model_version", version.version)
        return recorder.client.get_model_version(name, version.version)


def log_comparison_models(recorder):
    """연구용 LR/RF/XGBoost/CatBoost/LGB도 복원 가능한 MLflow 모델로 보관한다. 서비스 별명은 바꾸지 않는다."""
    import mlflow.sklearn
    from mlflow.models import infer_signature
    models = recorder.catalog.load("comparison_models")
    path = dataset_path(recorder.catalog, "comparison_models")
    recorder.client.log_artifact(recorder.run_id, str(path), artifact_path="research")
    for name in (key for key in models if not key.startswith("without_")):
        model = models[name]
        example = pd.DataFrame(np.zeros((1, len(FEATURES))), columns=FEATURES)
        signature = infer_signature(example, model.predict_proba(example))
        mlflow.sklearn.log_model(model, name=f"research_{name}", pyfunc_predict_fn="predict_proba", signature=signature,
                                input_example=example, pip_requirements=model_requirements(), serialization_format="cloudpickle",
                                code_paths=[str(recorder.project / "src/ml_pipeline"), str(recorder.project / "src/semcache_core")])


def change_aliases(client, name, target):
    """별칭 변경 중 실패하면 기존 값을 복구한다. 배포 잠금은 호출자가 전체 작업 동안 잡는다."""
    from ml_pipeline.mlops.deployment import aliases, restore_aliases
    snapshot = aliases(client, name)
    try:
        for key in ("previous", "champion"):
            if key not in target or target[key] == snapshot[key]:
                continue
            if target[key] is None:
                client.delete_registered_model_alias(name, key)
            else:
                client.set_registered_model_alias(name, key, target[key])
        actual = aliases(client, name)
        if any(actual[key] != value for key, value in target.items()):
            raise RuntimeError("별칭 변경 결과가 요청과 다릅니다.")
    except Exception:
        restore_aliases(client, name, snapshot)
        raise


def promote(client, name, version, policy, apply=True):
    """명시적으로 요청한 버전을 test 기준에 따라 champion으로 선택한다.
    이전 champion을 previous로 남기므로 문제가 생기면 되돌릴 수 있다."""
    import mlflow.artifacts
    client.get_model_version(name, str(version))
    with tempfile.TemporaryDirectory(prefix="model-check-") as folder:
        location = mlflow.artifacts.download_artifacts(artifact_uri=f"models:/{name}/{version}", dst_path=folder)
        model_info = mlflow.models.Model.load(str(Path(location) / "MLmodel"))
        model_file = Path(location) / model_info.flavors["python_function"]["artifacts"]["metrics"]["path"]
        metrics = json.loads(model_file.read_text(encoding="utf-8"))
        # 캐시 생성 커밋/학습 환경이 확인되지 않은 예전 묶음을 운영 승인하지 않는다.
        from ml_pipeline.mlops.handoff import validate_bundle
        delivery = model_info.flavors["python_function"].get("artifacts", {}).get("handoff")
        if not delivery:
            raise ValueError("이 모델에는 전달 규격 검증 결과가 없습니다. 새 코드로 준비/등록하세요.")
        # 성능 기준은 이 promote 명령의 policy로 검사한다. 구조와 생성 근거는 별도로 확인한다.
        validate_bundle(Path(location) / delivery["path"], require_ready=True, check_environment=True)
        meta = json.loads((Path(location) / delivery["path"] / "meta.json").read_text(encoding="utf-8"))
        if not meta.get("embedding_revision_verified") or not meta.get("cache_fingerprint") or not str(meta.get("python", "")).startswith("3.13."):
            raise ValueError("임베딩 생성 커밋·캐시 지문·Python 3.13 학습 환경을 먼저 확인하세요.")
    aliases = client.get_registered_model(name).aliases
    old = aliases.get("champion")
    champion_coverage = None
    if old and "max_validation_coverage_drop" in policy:
        with tempfile.TemporaryDirectory(prefix="champion-check-") as previous_folder:
            previous_path = Path(mlflow.artifacts.download_artifacts(artifact_uri=f"models:/{name}/{old}", dst_path=previous_folder))
            previous_info = mlflow.models.Model.load(str(previous_path / "MLmodel"))
            previous_delivery = previous_info.flavors["python_function"].get("artifacts", {}).get("handoff")
            if not previous_delivery:
                raise ValueError("Champion의 validation 처리 비율 근거가 없습니다.")
            previous_meta = json.loads((previous_path / previous_delivery["path"] / "meta.json").read_text())
            same_validation = previous_meta.get("metrics", {}).get("evaluation_dataset_sha256")
            if not same_validation or same_validation != meta.get("metrics", {}).get("evaluation_dataset_sha256"):
                raise ValueError("Champion과 candidate는 같은 validation 자료에서 비교해야 합니다.")
            champion_coverage = previous_meta.get("metrics", {}).get("all", {}).get("coverage")
            if previous_meta.get("metrics", {}).get("evaluated_on") != "validation" or not isinstance(champion_coverage, (int,float)):
                raise ValueError("Champion의 validation 처리 비율 근거가 없습니다.")
    gate = quality_gate(metrics, policy, validation=meta.get("validation_metrics"), champion_coverage=champion_coverage)
    if not gate["passed"]:
        raise ValueError("배포 기준 미달: " + "; ".join(gate["reasons"]))
    if not apply:
        return {"candidate": str(version), "quality_gate": gate}
    aliases = client.get_registered_model(name).aliases
    old = aliases.get("champion")
    client.set_model_version_tag(name, str(version), "quality.passed", "true")
    client.set_model_version_tag(name, str(version), "promotion.policy", json.dumps(policy, sort_keys=True))
    client.set_model_version_tag(name, str(version), "promotion.approved", "true")
    client.set_model_version_tag(name, str(version), "promotion.at", datetime.now(timezone.utc).isoformat())
    target = {"champion": str(version)}
    if old and str(old) != str(version):
        target["previous"] = str(old)
    change_aliases(client, name, target)
    return {"champion": str(version), "previous": str(old) if old else None, "quality_gate": gate}


def rollback(client, name):
    """previous에 남겨 둔 승인 모델로 복구한다. 검토되지 않은 임의 버전은 선택하지 않는다."""
    previous = client.get_model_version_by_alias(name, "previous")
    if previous.tags.get("promotion.approved") != "true":
        raise ValueError("이전 버전의 승인 기록이 없습니다.")
    champion = client.get_model_version_by_alias(name, "champion")
    change_aliases(client, name, {"champion": str(previous.version), "previous": str(champion.version)})
    return {"champion": str(previous.version), "previous": str(champion.version)}
