"""실제 MLflow HTTP 서버로 Kedro 기록·모델 등록·API·배포 복구를 검사한다.
원천 자료/GPU/모델 다운로드 없이 작은 학습 자료와 가짜 BGE를 사용한다."""
from contextlib import redirect_stdout, redirect_stderr
import io
import json
import joblib
import os
from pathlib import Path
import shutil
import signal
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
import urllib.request

import mlflow
from mlflow import MlflowClient
import numpy as np
import pandas as pd
import yaml
from fastapi.testclient import TestClient

from ml_pipeline import embedding
from ml_pipeline.datasets import ParquetBatchDataset
from ml_pipeline.monitoring import InferenceMonitor, population_stability
from ml_pipeline.ops import import_current
from ml_pipeline.registry import promote, rollback, quality_gate
from ml_pipeline.serving import ModelService, create_app
from ml_pipeline.tracking import scrub
from tests.test_model_pipeline import fixture_qa, TestEncoder


class TestOperationsUnits(unittest.TestCase):
    """성능/관측 계산의 실수하기 쉬운 조건을 검사한다."""

    def test_quality_gate_fails_for_missing_nonfinite_or_below_target_precision(self):
        """정밀도 94.99%를 95%로 반올림해서 승인하지 않아야 한다."""
        policy = {"min_test_precision": .95, "min_test_hit_rate": .01, "min_test_hits": 100, "require_human_review": False}
        for value in (None, float("nan"), .949924):
            metrics = {"evaluation_split": "test", "lightgbm": {"precision": value, "hit_rate": .2, "hits": 1000, "achievable_on_val": True}}
            self.assertFalse(quality_gate(metrics, policy)["passed"])
        metrics["lightgbm"]["precision"] = .96
        self.assertTrue(quality_gate(metrics, policy)["passed"])
        metrics["evaluation_split"] = "val"
        self.assertFalse(quality_gate(metrics, policy)["passed"])

    def test_demo_scores_cannot_approve_a_production_model(self):
        """가상 자료가 100% 점수를 내더라도 실제 배포 기준을 통과시키지 않아야 한다."""
        policy = {"min_test_precision": .95, "min_test_hit_rate": .01, "min_test_hits": 100, "require_human_review": False}
        metrics = {"evaluation_split": "test", "is_demo_data": True,
                   "lightgbm": {"precision": 1., "hit_rate": 1., "hits": 1000, "achievable_on_val": True}}
        self.assertFalse(quality_gate(metrics, policy)["passed"])

    def test_monitor_is_persistent_versioned_and_does_not_store_text(self):
        """재시작/다른 버전을 구별하고 질문/답장 원문 없이도 이용 통계가 남아야 한다."""
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "inference.sqlite"
            monitor = InferenceMonitor(path)
            prediction = pd.DataFrame({"accepted": [True, False], "similarity": [.95, .5], "probability": [.96, 0]})
            monitor.record(prediction, ["식품", "식품"], "1", 20)
            monitor.record(prediction.head(1), ["식품"], "2", 50)
            result = InferenceMonitor(path).summarize("1")
            self.assertEqual(result["total_predictions"], 2)
            self.assertEqual(result["acceptance_rate"], .5)
            self.assertEqual(result["latency_p95_ms"], 20)
            self.assertFalse(result["precision_available"])
            with sqlite3.connect(path) as db:
                columns = {row[1] for row in db.execute("PRAGMA table_info(predictions)")}
            self.assertFalse(columns & {"text", "reply", "template", "intent"})
            self.assertEqual(population_stability([10, 10], [10, 10]), 0)
            self.assertGreater(population_stability([100, 1], [1, 100]), .2)

    def test_secret_configuration_is_redacted_without_hiding_token_counts(self):
        """API 비밀키는 숨기고 비용 계산의 입력 토큰 수는 실제 값으로 보관해야 한다."""
        result = scrub({"api_key": "SECRET", "password": "PASSWORD", "reporting": {"input_tokens": 123}})
        self.assertEqual(result["api_key"], "[REDACTED]")
        self.assertEqual(result["password"], "[REDACTED]")
        self.assertEqual(result["reporting"]["input_tokens"], 123)


class TestMLflowLifecycle(unittest.TestCase):
    """진짜 서버·파일 저장·버전 조회를 연결한 통합 테스트. 모두 임시 폴더에서 실행한다."""

    @classmethod
    def setUpClass(cls):
        """격리된 서버를 띄우고 작은 Kedro 모델/연구 파이프라인을 한 번 학습한다."""
        from kedro.framework.startup import bootstrap_project
        from kedro.framework.session import KedroSession
        cls.workspace = tempfile.TemporaryDirectory(prefix="shi-mlops-test-")
        cls.root = Path(cls.workspace.name)
        # 일부 Docker 파일시스템은 SQLite 초기 테이블의 디스크 동기화가 매우 느리다.
        # 테스트 DB만 작은 RAM 임시 폴더에 놓는다. 실제 운영 DB는 D:에 계속 저장된다.
        ram_folder = "/dev/shm" if os.name != "nt" and Path("/dev/shm").is_dir() else None
        cls.database_workspace = tempfile.TemporaryDirectory(prefix="shi-mlflow-db-", dir=ram_folder)
        cls.database = Path(cls.database_workspace.name) / "mlflow.db"
        cls.project = cls.root / "project"
        cls.original_project = Path(__file__).resolve().parents[1]
        cls.previous_cwd = Path.cwd()
        cls.project.mkdir()
        for directory in ("src", "conf"):
            shutil.copytree(cls.original_project / directory, cls.project / directory)
        shutil.copy2(cls.original_project / "pyproject.toml", cls.project / "pyproject.toml")
        from ml_pipeline.bootstrap import initialize
        initialize(cls.project / "data")
        ParquetBatchDataset(str(cls.project / "data/03_primary/shop_qa_clean.parquet"), clean=True).save(iter([fixture_qa()]))
        parameters_path = cls.project / "conf/base/parameters_model.yml"
        parameters = yaml.safe_load(parameters_path.read_text())
        parameters["model_data"].update(n_build=60, n_train=120)
        parameters["embedding"].update(model_name="test-fixture", device="cpu", batch_size=16)
        parameters["cache"].update(pca_dim=2, n_tune=60, eps_grid=[.1], min_samples_grid=[3], min_purity=.5)
        parameters["verifier"].update(n_estimators=30, early_stopping_rounds=5, min_child_samples=2, num_leaves=7, target_precision=.5, min_val_hits=1)
        parameters_path.write_text(yaml.safe_dump(parameters))
        analysis_path = cls.project / "conf/base/parameters_analysis.yml"
        analysis = yaml.safe_load(analysis_path.read_text())
        analysis["comparison"].update(logistic_c=[1.], forest_trees=8, forest_min_leaf=[2], forest_max_features=["sqrt"], lightgbm_trials=1, xgboost_trials=1, catboost_trials=1,
                                      lightgbm_space={"num_leaves": [7], "min_child_samples": [2], "learning_rate": [.05], "colsample_bytree": [.8], "reg_lambda": [0.]})
        analysis_path.write_text(yaml.safe_dump(analysis))
        ops_path = cls.project / 'conf/base/parameters_mlops.yml'
        ops = yaml.safe_load(ops_path.read_text())
        ops['mlops']['promotion'].update(quality_policy_confirmed=True, min_val_precision=0, min_val_hits=1,
            min_test_precision=0, min_test_hit_rate=0, min_test_hits=1, require_human_review=False)
        ops_path.write_text(yaml.safe_dump(ops))
        with socket.socket() as port:
            port.bind(("127.0.0.1", 0)); cls.port = port.getsockname()[1]
        cls.uri = f"http://127.0.0.1:{cls.port}"
        log = (cls.root / "server.log").open("wb")
        cls.server = subprocess.Popen([sys.executable, "-m", "mlflow", "server", "--host", "127.0.0.1", "--port", str(cls.port), "--workers", "1",
                                       "--backend-store-uri", f"sqlite:///{cls.database}", "--serve-artifacts", "--artifacts-destination", str(cls.root / "artifacts")],
                                      stdout=log, stderr=subprocess.STDOUT, start_new_session=os.name != "nt",
                                      env={**os.environ, "MLFLOW_SERVER_ENABLE_JOB_EXECUTION": "false", "MLFLOW_SERVER_JOB_ENABLE_PERIODIC_TASKS": "false"})
        log.close()
        cls.addClassCleanup(cls.cleanup_environment)
        for attempt in range(600):
            try:
                with urllib.request.urlopen(cls.uri + "/health", timeout=.5) as response:
                    if response.status == 200:
                        break
            except Exception:
                if cls.server.poll() is not None:
                    raise RuntimeError((cls.root / "server.log").read_text())
                time.sleep(.2)
        else:
            diagnostic = (cls.root / "server.log").read_text()
            Path("/tmp/shi-mlops-server-failure.log").write_text(diagnostic)
            raise RuntimeError("격리된 MLflow 서버가 준비되지 않았습니다. " + diagnostic[-4000:])
        cls.environment = patch.dict(os.environ, {"MLFLOW_TRACKING_URI": cls.uri, "ML_PIPELINE_TRACKING": "1", "DO_NOT_TRACK": "1", "MLFLOW_DISABLE_AGENT_HINT": "1"})
        cls.environment.start()
        os.chdir(cls.project)
        bootstrap_project(cls.project)
        output = io.StringIO()
        try:
            with patch.object(embedding, "_get_encoder", return_value=TestEncoder()), redirect_stdout(output), redirect_stderr(output):
                with KedroSession.create(project_path=cls.project) as session:
                    session.run(pipeline_names=["model_training"])
                with KedroSession.create(project_path=cls.project) as session:
                    session.run(pipeline_names=["research"])
            cls.client = MlflowClient(tracking_uri=cls.uri)
            cls.name = "shi-semantic-cache"
            cls.training_run_id = cls.client.get_model_version_by_alias(cls.name, "candidate").run_id
            # 시험용 고정 벡터를 쓴다. sklearn 모델 예측을 기준으로 원본 형식의 저장을 검사한다.
            from ml_pipeline.handoff import write_json
            from ml_pipeline.features import features
            from ml_pipeline.pipelines.verifier_training.nodes import top_two
            cache = pd.read_parquet(cls.project / 'data/06_models/cache_intent_clean.parquet')
            vectors = np.load(cls.project / 'data/06_models/cache_emb_intent_clean.npy')
            clf = joblib.load(cls.project / 'data/06_models/verifier_lgbm.pkl')
            samples = pd.DataFrame([{'id': str(i), 'text': '배송 문의', 'category': '식품'} for i in range(10)])
            first, second, indices = top_two(TestEncoder().encode(samples['text'].tolist()), vectors)
            scores = clf.predict_proba(features(samples, first, second, indices, cache))[:,1]
            thresholds = json.loads((cls.project / 'data/06_models/thresholds.json').read_text())
            selected = thresholds['methods']['lightgbm']['threshold']
            samples_path, expected_path = cls.project/'sample_10.csv', cls.project/'expected.json'
            samples.to_csv(samples_path,index=False)
            write_json(expected_path,{str(i):{'hit':bool(scores[i]>=selected), 'cluster_id':int(cache.iloc[indices[i]]['cluster']), 'probability':float(scores[i])} for i in range(10)})
            ops['mlops']['handoff']['samples'].update(path=str(samples_path), expected=str(expected_path))
            ops_path.write_text(yaml.safe_dump(ops))
            with patch.object(embedding, '_get_encoder', return_value=TestEncoder()), redirect_stdout(output), redirect_stderr(output):
                with KedroSession.create(project_path=cls.project) as session:
                    import_current(cls.project, session.load_context())
            cls.first = cls.client.get_model_version_by_alias(cls.name, "candidate")
        except Exception:
            print(output.getvalue())
            raise

    @classmethod
    def cleanup_environment(cls):
        """테스트 서버와 설정을 끝내고 원래 프로젝트를 다시 등록한다. 사용자 서버는 건드리지 않는다."""
        from kedro.framework.startup import bootstrap_project
        if hasattr(cls, "environment"):
            cls.environment.stop()
        os.chdir(cls.previous_cwd)
        bootstrap_project(cls.original_project)
        if cls.server.poll() is None:
            if os.name == "nt":
                cls.server.terminate()
            else:
                os.killpg(cls.server.pid, signal.SIGTERM)
            cls.server.wait(timeout=15)
        cls.workspace.cleanup()
        cls.database_workspace.cleanup()

    def test_web_experiment_records_its_run_and_new_candidate(self):
        """웹 예약의 실제 재학습이 이름·성능·새 모델 버전을 같은 MLflow 실행에 기록해야 한다."""
        from ml_pipeline.editor import atomic_json, clock
        from ml_pipeline.workbench import Workbench
        from ml_pipeline.experiment_worker import run_job
        bench = Workbench(self.project)
        atomic_json(bench.jobs / "workers" / ("1" * 32 + ".json"),
                    {"id": "1" * 32, "device": "cpu", "ready": True, "updated": clock(), "host": "test"})
        before = (self.project / "data/06_models/verifier_lgbm.pkl").read_bytes()
        # 새 모델의 공식 기대값은 담당자가 새로 확인한다. 웹 연구 실험은 준비용으로 등록한다.
        ops_path = self.project / "conf/base/parameters_mlops.yml"
        saved = ops_path.read_text()
        draft = yaml.safe_load(saved)
        draft["mlops"]["handoff"]["samples"].update(path=None, expected=None)
        try:
            ops_path.write_text(yaml.safe_dump(draft))
            job = bench.enqueue({"name": "웹에서 학습 속도 변경", "mode": "fast", "settings": {"learning_rate": .02, "n_estimators": 20}})
        finally:
            ops_path.write_text(saved)
        with patch.object(embedding, "_get_encoder", side_effect=AssertionError("빠른 학습은 BGE 재계산 금지")), redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            run_job(self.project, job["id"])
        result = bench.job(job["id"])
        run = self.client.get_run(result["tracking"]["run_id"])
        self.assertEqual(run.info.status, "FINISHED")
        self.assertEqual(run.data.tags["mlflow.runName"], job["name"])
        self.assertEqual(run.data.tags["web_job_id"], job["id"])
        self.assertEqual(run.data.params["verifier.learning_rate"], "0.02")
        self.assertAlmostEqual(run.data.metrics["test_metrics.lightgbm.precision"], result["metrics"]["lightgbm"]["precision"])
        version = self.client.get_model_version(self.name, run.data.tags["model_version"])
        self.assertEqual(version.run_id, run.info.run_id)
        self.assertNotEqual(version.version, self.first.version)
        self.assertEqual(version.tags["handoff.deployable"], "false")
        self.assertEqual((self.project / "data/06_models/verifier_lgbm.pkl").read_bytes(), before)

    def test_composite_research_models_round_trip_through_mlflow(self):
        """캐스케이드도 부품과 코드를 함께 보관하고 MLflow에서 복원해 같은 확률을 내야 한다."""
        from ml_pipeline.pipelines.analysis_reporting.model_nodes import predict_rows
        import joblib
        models = joblib.load(self.project / "data/06_models/research/comparison_models.pkl")
        example = pd.DataFrame(np.zeros((2, 33)), columns=__import__("ml_pipeline.features", fromlist=["FEATURES"]).FEATURES)
        experiment = self.client.get_experiment_by_name("shi-shop-qa")
        runs = self.client.search_runs([experiment.experiment_id], filter_string="tags.pipeline = 'research'")
        logged = self.client.search_logged_models(experiment_ids=[experiment.experiment_id], filter_string=f"source_run_id = '{runs[0].info.run_id}'")
        for name in ("cascade_lr_lgb", "xgboost", "catboost"):
            # 다른 알고리즘도 MLflow에서 꺼낸 뒤 저장 전과 같은 예측을 내는지 확인한다.
            item = next(item for item in logged if item.name == "research_" + name)
            restored = mlflow.pyfunc.load_model(item.model_uri)
            np.testing.assert_allclose(restored.predict(example), models[name].predict_proba(example))

    def test_failed_pipeline_is_recorded_as_failed(self):
        """실제로 학습 오류를 일으켰을 때 실험 상태가 FAILED여야 한다."""
        from kedro.framework.session import KedroSession
        local = self.project / "conf/local/parameters_failure.yml"
        local.write_text("verifier:\n  learning_rate: -1\n")
        try:
            with self.assertRaises(Exception), redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                with KedroSession.create(project_path=self.project) as session:
                    session.run(pipeline_names=["verifier_training"], node_names=["03_재사용판단학습.10_답변재사용판단모델학습"])
        finally:
            local.unlink()
        experiment = self.client.get_experiment_by_name("shi-shop-qa")
        runs = self.client.search_runs([experiment.experiment_id], order_by=["attributes.start_time DESC"])
        self.assertEqual(runs[0].info.status, "FAILED")
        self.assertIn("error_type", runs[0].data.tags)

    def test_pipeline_records_parameters_metrics_reports_and_models(self):
        """코드/자료 해시·지표·그림·서비스 모델·연구 모델이 같은 실행에서 연결되어야 한다."""
        run = self.client.get_run(self.training_run_id)
        self.assertEqual(run.info.status, "FINISHED")
        self.assertEqual(run.data.params["python_version"].split(".")[:2], ["3", "13"])
        self.assertIn("code_sha256", run.data.params)
        self.assertIn("configuration_sha256", run.data.params)
        self.assertIn("test_metrics.lightgbm.hit_rate", run.data.metrics)
        self.assertTrue(any(key.endswith("save_seconds") for key in run.data.metrics))
        location = self.client.download_artifacts(self.training_run_id, "lineage/inputs.json", str(self.root))
        lineage = json.loads(Path(location).read_text())
        self.assertTrue(all(item["sha256"] for item in lineage.values()))
        experiment = self.client.get_experiment_by_name("shi-shop-qa")
        research = next(run for run in self.client.search_runs([experiment.experiment_id]) if run.data.tags.get("pipeline") == "research")
        self.assertIn("model_comparison.logistic.hit_rate", research.data.metrics)
        files = self.client.list_artifacts(research.info.run_id, "reports/experiment_report")
        self.assertTrue(any(item.path.endswith("feature_importance.png") for item in files))
        self.assertFalse(any("review_" in item.path for item in files))
        models = self.client.search_logged_models(experiment_ids=[experiment.experiment_id])
        self.assertTrue({"semantic_cache", "research_logistic", "research_random_forest", "research_xgboost", "research_catboost", "research_lightgbm_tuned"}.issubset({item.name for item in models}))

    def test_quality_checked_promotion_and_rollback_restore_model_version(self):
        """기준 미달은 별명을 바꾸지 못하고, 승인한 두 버전은 previous로 복구할 수 있어야 한다."""
        from kedro.framework.session import KedroSession
        with patch.object(embedding, "_get_encoder", return_value=TestEncoder()), KedroSession.create(project_path=self.project) as session:
            imported = import_current(self.project, session.load_context())
        second = imported["candidate_version"]
        policy = {"min_test_precision": 0, "min_test_hit_rate": 0, "min_test_hits": 1, "require_human_review": False}
        promote(self.client, self.name, self.first.version, policy)
        with self.assertRaises(ValueError):
            promote(self.client, self.name, second, {**policy, "min_test_hits": 100000})
        self.assertEqual(self.client.get_model_version_by_alias(self.name, "champion").version, self.first.version)
        promote(self.client, self.name, second, policy)
        restored = rollback(self.client, self.name)
        self.assertEqual(restored["champion"], self.first.version)
        self.assertEqual(restored["previous"], second)

    def test_handoff_folder_round_trips_through_real_mlflow(self):
        """MLflow에 보관한 폴더를 고정 파일명으로 내려받아 기존 모델과 같은 판정을 해야 한다."""
        from ml_pipeline.handoff import fetch_bundle, load_bundle
        target = self.root / "received-bundle"
        result = fetch_bundle(f"models:/{self.name}/{self.first.version}", target)
        self.assertTrue(result["structure_passed"])
        meta = json.loads((target / "meta.json").read_text())
        self.assertEqual(meta["python"].split(".")[:2], ["3", "13"])
        self.assertIsNotNone(meta["cache_fingerprint"])
        self.assertEqual(meta["model_version"], f"run-{self.first.run_id}")
        frame = pd.DataFrame({"text": ["배송 문의", "반품 문의"], "category": ["식품", "식품"]})
        with patch.object(embedding, "_get_encoder", return_value=TestEncoder()):
            folder_model = load_bundle(target, require_ready=False)
            registered = mlflow.pyfunc.load_model(f"models:/{self.name}/{self.first.version}")
            pd.testing.assert_frame_equal(folder_model.predict(None, frame), registered.predict(frame))

    def test_registered_model_serves_text_requests_and_monitoring_without_labels(self):
        """등록된 모델을 실제로 다시 로드해 문의만으로 추천하고 입력 제한·관측을 확인한다."""
        service = ModelService(f"models:/{self.name}/{self.first.version}", self.root / "inference.sqlite")
        with patch.object(embedding, "_get_encoder", return_value=TestEncoder()), TestClient(create_app(service)) as client:
            deadline=time.monotonic()+30
            while client.get('/readyz').status_code != 200 and time.monotonic()<deadline:
                time.sleep(.05)
            self.assertEqual(client.get("/health").status_code, 200)
            response = client.post("/suggest", json={"queries": [{"text": "배송 언제 되나요?", "category": "식품"}]})
            self.assertEqual(response.status_code, 200, response.text)
            result = response.json()
            self.assertEqual(result["model_version"], self.first.version)
            self.assertTrue(result["suggestions"][0]["requires_human_review"])
            self.assertEqual(client.post("/suggest", json={"queries": []}).status_code, 422)
            self.assertEqual(client.post("/suggest", json={"queries": [{"text": " ", "category": "식품"}]}).status_code, 400)
            self.assertEqual(client.get("/monitoring").json()["total_predictions"], 1)
            self.assertIn("shi_total_predictions 1.0", client.get("/metrics").text)
