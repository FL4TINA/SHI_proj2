"""Kedro 실행을 MLflow 실험으로 기록하는 훅.
훅은 작업 앞뒤의 기록 담당자다. 전처리 반복자를 미리 읽거나 계산 결과를 바꾸지 않는다."""
import hashlib
import importlib.metadata
import json
import logging
import math
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from time import perf_counter

from kedro.framework.hooks import hook_impl

logger = logging.getLogger(__name__)
# 고객 개별 문의 표/임베딩은 기본 실험 보고서에서 제외한다. 집계와 모델 구성품을 기록한다.
REPORT_IDS = {"parameter_sweep_results", "parameter_sweep_summary", "parameter_sweep_report", "preprocessing_quality", "eda_summary", "eda_report", "experiment_report", "sample_manifest", "verifier_metadata", "thresholds", "test_metrics",
              "test_comparison", "test_category_rates", "val_curves", "dbscan_parameters", "dbscan_grid", "comparison_selection",
              "comparison_tuning", "comparison_val_curves", "model_comparison", "model_ablation", "model_importance", "backend_simulation"}
MODEL_INPUT_IDS = ("verifier_model", "cache_entries", "cache_vectors", "verifier_metadata", "thresholds", "test_metrics")


def scrub(value):
    """설정 사전을 기록하기 전에 비밀번호·토큰 등 비밀 항목을 가린다. 환경변수 전체는 기록하지 않는다."""
    if isinstance(value, dict):
        return {str(key): "[REDACTED]" if any(word in str(key).lower() for word in ("password", "secret", "token", "credential", "api_key")) and not str(key).endswith("tokens") else scrub(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [scrub(item) for item in value]
    if isinstance(value, Path):
        return str(value)
    return value


def numeric_values(value, prefix=""):
    """중첩 JSON의 유한 숫자만 지표로 꺼낸다. NaN·문자열·참거짓은 지표로 보내지 않는다."""
    result = {}
    if isinstance(value, dict):
        for key, item in value.items():
            result.update(numeric_values(item, f"{prefix}.{key}" if prefix else str(key)))
    elif isinstance(value, (float, int)) and not isinstance(value, bool) and math.isfinite(value):
        result[prefix] = float(value)
    return result


def file_hash(path):
    """파일 SHA-256을 작은 블록으로 계산한다. 큰 원천 ZIP도 통째로 RAM에 올리지 않는다."""
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def dataset_path(catalog, name):
    """Catalog 데이터셋에서 실제 로컬 저장 경로를 찾는다. MemoryDataset은 경로가 없다."""
    dataset = catalog.get(name, fallback_to_runtime_pattern=True)
    value = getattr(dataset, "_filepath", None)
    if value is None:
        return None
    return Path(str(value)).resolve()


def tracking_uri(project, configuration):
    """Docker 환경변수 → 설정 → 프로젝트의 SQLite 순서로 기록 위치를 고른다."""
    uri = os.getenv("MLFLOW_TRACKING_URI") or configuration.get("tracking_uri")
    if uri:
        return uri
    root = Path(project) / "data/09_tracking"
    root.mkdir(parents=True, exist_ok=True)
    return f"sqlite:///{(root / 'mlflow.db').resolve().as_posix()}"


class RunRecorder:
    """한 실행의 설정·코드·자료 해시·지표·보고서를 MLflow에 남긴다.
    직접 실행과 Kedro 훅이 같은 기록 방식을 사용한다."""

    def __init__(self, project, configuration, parameters, catalog, pipeline_name):
        """입력: 프로젝트, MLops 설정, 실제 적용 파라미터, Catalog, 실행 이름."""
        import mlflow
        from mlflow import MlflowClient
        self.project = Path(project).resolve()
        self.configuration, self.parameters, self.catalog = configuration, parameters, catalog
        self.uri = tracking_uri(project, configuration)
        mlflow.set_tracking_uri(self.uri)
        self.client = MlflowClient(tracking_uri=self.uri)
        experiment_name = os.getenv("MLFLOW_EXPERIMENT_NAME", configuration["experiment"])
        experiment = self.client.get_experiment_by_name(experiment_name)
        if experiment is None:
            # HTTP 서버는 artifact proxy를 사용하고, 로컬 SQLite는 같은 data 폴더를 사용한다.
            artifact_location = None if self.uri.startswith(("http://", "https://")) else (self.project / "data/09_tracking/artifacts").as_uri()
            experiment_id = self.client.create_experiment(experiment_name, artifact_location=artifact_location)
        else:
            experiment_id = experiment.experiment_id
        self.run_id = self.client.create_run(experiment_id, run_name=os.getenv("ML_PIPELINE_RUN_NAME", pipeline_name),
                                            tags={"pipeline": pipeline_name, "python": sys.version.split()[0], "precision_basis": "intent labels; human reply review is separate"}).info.run_id
        self.started = perf_counter()
        self.finished = False
        self.node_metrics = {}

    def record_setup(self):
        """실험을 만든 뒤 설정·코드·환경을 기록한다. 여기서 실패하면 호출자가 FAILED로 종료한다."""
        parameters = self.parameters
        self.record_json("configuration.json", scrub(parameters))
        encoded = json.dumps(scrub(parameters), sort_keys=True, ensure_ascii=False, default=str).encode()
        from mlflow.entities import Param
        values_to_log = {"configuration_sha256": hashlib.sha256(encoded).hexdigest(), "python_version": sys.version.split()[0]}
        # 핵심 설정은 UI에서 여러 실험을 나란히 비교할 수 있게 파라미터로도 남긴다.
        for section, values in parameters.items():
            if isinstance(values, dict):
                for key, value in scrub(values).items():
                    if value is None or isinstance(value, (str, bool, int, float)):
                        if key not in {"tracking_uri"}:
                            values_to_log[f"{section}.{key}"] = str(value)[:500]
        self.client.log_batch(self.run_id, params=[Param(key, str(value)) for key, value in values_to_log.items()])
        # 웹에서 시작한 실험은 작업실의 실행 기록과 같은 MLflow run_id를 연결한다.
        web_job = os.getenv("ML_PIPELINE_WEB_JOB_ID", "")
        import re
        if re.fullmatch(r"[a-f0-9]{32}", web_job):
            from ml_pipeline.jobs.storage import atomic_json
            self.client.set_tag(self.run_id, "web_job_id", web_job)
            atomic_json(self.project / "data/web_experiments" / web_job / "tracking.json",
                        {"run_id": self.run_id, "experiment_id": self.client.get_run(self.run_id).info.experiment_id, "tracking_uri": self.uri})
        self.record_code()
        versions = {item.metadata["Name"]: item.version for item in importlib.metadata.distributions()}
        self.record_json("environment/packages.json", versions)

    def record_json(self, name, value):
        """JSON 하나를 임시 파일에서 기록한다. 기록한 뒤 임시 파일은 지운다."""
        with tempfile.TemporaryDirectory(prefix="mlflow-json-") as folder:
            target = Path(folder) / Path(name).name
            target.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False, default=str), encoding="utf-8")
            self.client.log_artifact(self.run_id, str(target), artifact_path=str(Path(name).parent) if Path(name).parent != Path(".") else None)

    def record_code(self):
        """실제로 실행한 Python 코드와 코드 해시를 보관한다. Git에 커밋하지 않은 수정도 구별한다."""
        digest = hashlib.sha256()
        for path in sorted((self.project / "src/ml_pipeline").rglob("*.py")):
            relative = path.relative_to(self.project)
            digest.update(str(relative).encode() + path.read_bytes())
            self.client.log_artifact(self.run_id, str(path), artifact_path=str(Path("code") / relative.parent))
        self.client.log_param(self.run_id, "code_sha256", digest.hexdigest())
        try:
            result = subprocess.run(["git", "-c", f"safe.directory={self.project}", "-C", str(self.project), "rev-parse", "HEAD"], capture_output=True, text=True, check=False)
        except FileNotFoundError:
            return
        if result.returncode == 0:
            self.client.set_tag(self.run_id, "git_commit", result.stdout.strip())

    def record_inputs(self, names):
        """이번 파이프라인의 실제 입력 파일을 해시로 남긴다. 문의 내용을 MLflow 표로 복사하지 않는다."""
        paths = {}
        for name in sorted(names):
            if not name.startswith("params:") and name != "parameters":
                path = dataset_path(self.catalog, name)
                if path is not None and path.is_file():
                    paths[str(path)] = {"dataset": name}
        raw = self.parameters.get("data_processing", {}).get("raw_shop_dir")
        if raw and "params:data_processing.raw_shop_dir" in names:
            for path in sorted((self.project / raw).glob("*")):
                if path.suffix.lower() in {".zip", ".csv"} and path.is_file():
                    paths[str(path.resolve())] = {"dataset": "raw_shop_csvs"}
        for name, item in paths.items():
            path = Path(name)
            item.update(bytes=path.stat().st_size, sha256=file_hash(path) if self.configuration["hash_inputs"] else None)
        self.record_json("lineage/inputs.json", paths)

    def log_metrics(self, values, prefix):
        """지표를 숫자로 기록한다. MLflow에서 실행끼리 비교할 이름 앞에 역할을 붙인다."""
        from mlflow.entities import Metric
        metrics = [Metric(key, value, int(time.time() * 1000), 0) for key, value in numeric_values(values, prefix).items()]
        if metrics:
            self.client.log_batch(self.run_id, metrics=metrics)

    def record_results(self, names):
        """이번 실행에서 만든 보고서만 기록한다. 과거 결과를 새로 만든 성능처럼 섞지 않는다."""
        for name in sorted(set(names) & REPORT_IDS):
            path = dataset_path(self.catalog, name)
            if path is None or not path.exists():
                continue
            if path.is_dir():
                manifest = path / "manifest.json"
                if manifest.is_file():
                    for filename in json.loads(manifest.read_text(encoding="utf-8"))["files"]:
                        if not self.configuration["log_review_samples"] and filename.startswith("review_"):
                            continue
                        self.client.log_artifact(self.run_id, str(path / filename), artifact_path=f"reports/{name}")
            else:
                self.client.log_artifact(self.run_id, str(path), artifact_path=f"reports/{name}")
                if path.suffix == ".json":
                    self.log_metrics(json.loads(path.read_text(encoding="utf-8")), name)
                elif name == "parameter_sweep_results":
                    import pandas as pd
                    from mlflow.entities import Metric
                    # 같은 모델의 점을 step으로 남긴다. 수천 번의 HTTP 요청 대신 묶어서 전송한다.
                    metrics = []
                    timestamp = int(time.time() * 1000)
                    for row in pd.read_csv(path).to_dict("records"):
                        for metric in ("value", "precision", "hit_rate", "candidate_ap", "candidate_roc_auc", "candidate_accuracy", "candidate_f1", "fit_seconds", "fitted_rounds", "effective_rounds"):
                            value = row.get(metric)
                            if isinstance(value, (int, float)) and math.isfinite(value):
                                metrics.append(Metric(f"sweep.{row['model']}.{metric}", float(value), timestamp, int(row["point"])))
                    for offset in range(0, len(metrics), 200):
                        self.client.log_batch(self.run_id, metrics=metrics[offset:offset + 200])
                elif name in {"model_comparison", "model_ablation"}:
                    import pandas as pd
                    for row in pd.read_csv(path).to_dict("records"):
                        self.log_metrics(row, f"{name}.{row['model']}")
        self.record_json("lineage/outputs.json", {name: {"path": str(path), "sha256": file_hash(path)} for name in sorted(names)
                                                  if (path := dataset_path(self.catalog, name)) is not None and path.is_file() and name in REPORT_IDS})

    def finish(self, status="FINISHED", error=None):
        """실행을 완료/실패로 종료한다. 실패한 학습을 성공 실험으로 남기지 않는다."""
        if not self.finished:
            self.node_metrics["pipeline.duration_seconds"] = perf_counter() - self.started
            self.log_metrics(self.node_metrics, "")
            if error is not None:
                self.client.set_tag(self.run_id, "error_type", type(error).__name__)
            self.client.set_terminated(self.run_id, status=status)
            self.finished = True


class MLflowHooks:
    """Kedro의 시작·노드 완료·전체 완료·실패 사건을 RunRecorder에 연결한다."""

    def __init__(self):
        """아직 실험을 시작하지 않는다. Viz에서 구조만 읽어도 MLflow 서버는 필요하지 않다."""
        self.recorder = None
        self.timers = {}
        self.save_timers = {}

    def _record_failure(self, error):
        """실패 상태를 남기되 서버도 고장난 경우 원래 학습 오류를 가리지 않는다."""
        try:
            self.recorder.finish("FAILED", error)
        except Exception:
            logger.exception("MLflow에 실패 상태를 기록하지 못했습니다. 원래 작업 오류는 유지합니다.")

    @hook_impl
    def before_pipeline_run(self, run_params, pipeline, catalog):
        """Kedro가 실제 실행할 때 한 실험을 만들고 적용 설정·입력 해시를 남긴다."""
        self.recorder = None
        self.timers = {}
        self.save_timers = {}
        parameters = catalog.load("parameters")
        config = parameters["mlops"]
        if not config["enabled"] or os.getenv("ML_PIPELINE_TRACKING", "1") == "0":
            return
        try:
            self.recorder = RunRecorder(run_params["project_path"], config, parameters, catalog, "+".join(run_params.get("pipeline_names") or ["full"]))
            self.recorder.record_setup()
            self.recorder.client.set_tag(self.recorder.run_id, "kedro_run_id", str(run_params["run_id"]))
            inputs = set(pipeline.inputs())
            if "fast_training" in (run_params.get("pipeline_names") or []):
                # 빠른 비교는 계산 중 캐시 벡터를 바꾸지 않지만 등록 모델의 구성품으로 사용한다.
                inputs.add("cache_vectors")
            self.recorder.record_inputs(inputs)
        except Exception as error:
            if self.recorder:
                self._record_failure(error)
            if config["fail_on_tracking_error"]:
                raise
            logger.exception("MLflow 기록을 시작하지 못했습니다.")
            self.recorder = None

    @hook_impl
    def before_node_run(self, node):
        """노드의 시작 시각을 기억한다. 노드 입력을 수정하지 않는다."""
        if self.recorder:
            self.timers[node.name] = perf_counter()

    @hook_impl
    def after_node_run(self, node):
        """계산 시간을 기록한다. 아직 저장 중인 전처리 반복자를 펼쳐 읽지 않는다."""
        if self.recorder:
            self.recorder.node_metrics[f"node.{node.short_name}.compute_seconds"] = perf_counter() - self.timers.pop(node.name)

    @hook_impl
    def before_dataset_saved(self, dataset_name):
        """전처리 반복자는 저장할 때 실제 계산한다. 저장 시간도 따로 재기 시작한다."""
        if self.recorder:
            self.save_timers[dataset_name] = perf_counter()

    @hook_impl
    def after_dataset_saved(self, dataset_name):
        """파일 저장 시간을 기록한다. 전처리 노드 시간만 보고 처리 속도를 오해하지 않게 한다."""
        if self.recorder:
            self.recorder.node_metrics[f"dataset.{dataset_name}.save_seconds"] = perf_counter() - self.save_timers.pop(dataset_name)

    @hook_impl
    def after_pipeline_run(self, pipeline):
        """이번 산출물을 기록하고 학습/평가가 함께 끝난 경우만 서비스 모델 버전을 등록한다."""
        if self.recorder:
            try:
                produced = {name for node in pipeline.nodes for name in node.outputs}
                self.recorder.record_results(produced)
                from ml_pipeline.mlops.registry import register_bundle, log_comparison_models
                # 캐시를 재사용한 재학습도 새 모델·새 평가가 함께 생성되었을 때 버전으로 등록한다.
                trained = {"verifier_model", "verifier_metadata", "thresholds", "test_metrics"}.issubset(produced)
                if trained or "comparison_models" in produced:
                    import mlflow
                    # 이 실행의 모델만 같은 run_id 안에 기록한다. 다른 사람이 연 실험을 닫지 않는다.
                    with mlflow.start_run(run_id=self.recorder.run_id, nested=True):
                        if trained:
                            register_bundle(self.recorder)
                        if "comparison_models" in produced and self.recorder.configuration["log_comparison_models"]:
                            log_comparison_models(self.recorder)
                self.recorder.finish()
            except Exception as error:
                self._record_failure(error)
                if self.recorder.configuration["fail_on_tracking_error"]:
                    raise
                logger.exception("MLflow 산출물 기록이 실패했습니다.")

    @hook_impl
    def on_pipeline_error(self, error):
        """계산 오류가 난 실험을 FAILED로 남긴다. 원래 오류를 숨기지 않는다."""
        if self.recorder:
            self._record_failure(error)
