"""실제 사용자 자료를 바꾸지 않고 임시 자료로 프로젝트 동작을 확인하는 테스트.
각 test_ 함수 아래에 무엇을 확인하는지 적었다."""

from contextlib import redirect_stderr, redirect_stdout
import io
import json
import os
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
import pandas as pd
import yaml
from sklearn.cluster import DBSCAN

from ml_pipeline import embedding
from ml_pipeline.datasets import ParquetBatchDataset, ParquetBatchSource
from ml_pipeline.features import FEATURES
from ml_pipeline.pipelines.cache_building.nodes import (
    consultation_bucket, correct_cache_templates, select_model_data, weighted_dbscan,
)
from ml_pipeline.pipelines.data_processing.nodes import SHOP_ENTITIES, normalize
from ml_pipeline.pipelines.evaluation.nodes import evaluate_cache_verifier, select_cache_threshold
from ml_pipeline.pipelines.verifier_training.nodes import make_candidates


class TestEncoder:
    """BGE를 다운로드하지 않고 테스트를 실행할 가짜 임베딩 도구.
    주제별로 일정한 6개 숫자를 반환하며 실제 서비스 설정에서는 쓰지 않는다."""

    def __init__(self):
        """어떤 문장이 계산됐는지 기록할 calls 목록을 준비한다."""
        self.calls = []

    def get_sentence_embedding_dimension(self):
        """테스트 벡터의 길이 6을 반환한다."""
        return 6

    def encode(self, texts, **kwargs):
        """배송·반품·결제 주제에 따라 같은 숫자 벡터를 만든다.
        호출 문장을 기록해 중복 문장이 한 번만 계산됐는지도 확인할 수 있게 한다."""
        self.calls.extend(texts)
        values = np.zeros((len(texts), 6), np.float32)
        for index, text in enumerate(texts):
            topic = next((i for i, word in enumerate(["배송", "반품", "결제"]) if word in text), 0)
            values[index, topic] = 1
        return values


def fixture_qa():
    """배송·반품·결제 주제와 원천 T/V 구분을 가진 작은 문의·답변 표를 만든다.
    표본 선택·학습·평가 연결을 빠르게 확인하기 위한 가상 자료다."""
    rows = []
    topics = ["배송", "반품", "결제"]
    for split, count in [("T", 600), ("V", 180)]:
        for number in range(count):
            topic = topics[number % 3]
            text = f"{topic} 문의 sample{split}{number}"
            label = topic if number % 4 else topics[(number + 1) % 3]
            rows.append({
                "qa_id": f"{split}|식품|{number}|1", "consult_id": f"{split}|식품|{number}", "split": split,
                "category": "식품", "seq": 1.0, "intent": label,
                "intent_clean": label, "sentiment": "중립", "text": text,
                "reply": f"{topic} 답장", "reply_tmpl": f"{topic} 답장",
                "reply_has_fact": False, "norm": normalize(text),
                **{f"ent_{entity}": "" for entity in SHOP_ENTITIES},
            })
    return pd.DataFrame(rows)


class TestModelPipeline(unittest.TestCase):
    """관련 기능의 테스트를 모은 묶음.
    아래 test_ 함수들이 각각 작은 자료로 한 가지 조건을 확인한다."""
    def test_template_overrides_require_matching_cluster_and_original_reply(self):
        """검사: 수동 답변 수정이 군집·추천 번호뿐 아니라 원문까지 맞을 때만 적용되는가."""
        cache = pd.DataFrame({"cluster": [5], "reply1": ["되요"], "reply2": [""]})
        stale = pd.DataFrame({"군집": [5], "추천": [1], "원문": ["다른 답장"], "수정": ["잘못된 교정"]})
        corrected, changes = correct_cache_templates(cache, stale)
        self.assertEqual(corrected.loc[0, "reply1"], "돼요")
        self.assertEqual(corrected.loc[0, "reply1_raw"], "되요")
        matching = stale.assign(원문="되요", 수정="됩니다.")
        corrected, _ = correct_cache_templates(cache, matching)
        self.assertEqual(corrected.loc[0, "reply1"], "됩니다.")

    def test_weighted_dbscan_matches_sklearn_with_duplicates_noise_and_border(self):
        """검사: 중복 가중치·노이즈·경계점이 있는 작은 자료에서 DBSCAN 결과가 기준 구현과 같은가."""
        points = np.array([[0, 0], [0, 0], [0.1, 0], [1, 1], [1.01, 1], [1.02, 1], [5, 5]], np.float32)
        norms = np.array(["a", "a", "b", "c", "d", "e", "z"])
        _, first, inverse, weights = np.unique(norms, return_index=True, return_inverse=True, return_counts=True)
        expected = DBSCAN(eps=0.12, min_samples=3).fit(points[first], sample_weight=weights).labels_[inverse]
        actual = weighted_dbscan(points, norms, 0.12, 3, batch_size=1)
        np.testing.assert_array_equal(actual, expected)

    def test_sampling_preserves_official_split_and_excludes_build_consultations(self):
        """검사: 원천 T/V를 유지하고 캐시·학습과 val·test 사이의 상담 겹침을 막는가."""
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "qa.parquet"
            ParquetBatchDataset(str(path), clean=True).save(iter([fixture_qa()]))
            source = ParquetBatchSource(path, 17)
            config = {"seed": 42, "n_build": 60, "n_train": 120, "max_eval_rows": None, "exclude_build_consults": True}
            build, train, val, test, summary = select_model_data(source, config)
            self.assertEqual(set(build["split"]), {"T"})
            self.assertEqual(set(train["split"]), {"T"})
            self.assertEqual(set(val["split"]), {"V"})
            self.assertEqual(set(test["split"]), {"V"})
            self.assertTrue(set(build["consult_id"]).isdisjoint(train["consult_id"]))
            self.assertTrue(set(build["text"]).isdisjoint(train["text"]))
            self.assertTrue(set(val["consult_id"]).isdisjoint(test["consult_id"]))
            self.assertEqual(len(val) + len(test), 180)
            self.assertTrue(all(consultation_bucket(value, 2) == 0 for value in val["consult_id"]))
            self.assertTrue(all(consultation_bucket(value, 2) == 1 for value in test["consult_id"]))
            rebuilt = select_model_data(ParquetBatchSource(path, 29), config)[0]
            pd.testing.assert_frame_equal(build, rebuilt)

    def test_embedding_deduplicates_and_invalidates_cache_when_row_order_changes(self):
        """검사: 중복 문장을 한 번만 계산하고, 입력 행 순서가 달라지면 이전 벡터를 그대로 재사용하지 않는가."""
        with tempfile.TemporaryDirectory() as folder:
            config = {"model_name": "test-fixture", "revision": None, "device": "cpu", "max_seq_length": 128, "cache_dir": folder, "batch_size": 2}
            encoder = TestEncoder()
            with patch.object(embedding, "_get_encoder", return_value=encoder):
                original = embedding.encode_texts(["배송", "반품", "배송"], config)
                self.assertEqual(encoder.calls, ["배송", "반품"])
                np.testing.assert_array_equal(original[0], original[2])
                reused = embedding.encode_texts(["배송", "반품", "배송"], config)
                self.assertEqual(len(encoder.calls), 2)
                reversed_rows = embedding.encode_texts(["반품", "배송", "배송"], config)
                self.assertEqual(len(encoder.calls), 4)
                np.testing.assert_array_equal(reversed_rows[0], original[1])
                self.assertIsInstance(reused, np.memmap)

    def test_labels_change_target_but_never_input_features(self):
        """검사: 의도 정답을 바꾸면 y만 달라지고 모델 입력 특징은 달라지지 않는가."""
        cache = pd.DataFrame({
            "rep_text": ["배송 언제", "반품 가능"], "intent": ["배송", "반품"], "category": ["식품"] * 2,
            "reply1": ["배송 안내", "반품 안내"], "size": [10, 8], "purity": [0.9, 0.8],
            "consistency": [0.9, 0.8], "fact_rate": [0.2, 0.3],
        })
        queries = pd.DataFrame({"text": ["배송 언제"], "category": ["식품"], "intent": ["배송"]})
        config = {"lookup_batch_size": 1, "candidate_similarity": 0.8}
        vectors, cache_vectors = np.array([[1, 0]], np.float32), np.eye(2, dtype=np.float32)
        original = make_candidates(queries, vectors, cache, cache_vectors, config)
        changed = make_candidates(queries.assign(intent="반품"), vectors, cache, cache_vectors, config)
        self.assertEqual(len(FEATURES), 11)
        pd.testing.assert_frame_equal(original[FEATURES], changed[FEATURES])
        self.assertEqual(original.loc[0, "y"], 1)
        self.assertEqual(changed.loc[0, "y"], 0)

    def test_threshold_fails_closed_when_target_precision_is_unreachable(self):
        """검사: 목표 의도 일치율을 달성할 기준이 없을 때 캐시를 채택하지 않도록 하는가."""
        val = pd.DataFrame({"keep": [True, True, False], "y": [0, 0, 1], "p": [0.9, 0.8, 0], "sim": [0.95, 0.91, 0.1], "cache_row": [0, 0, 0]})
        cache = pd.DataFrame({"purity": [1.0]})
        config = {"candidate_similarity": 0.8, "target_precision": 0.95}
        thresholds, _ = select_cache_threshold(val, cache, config)
        self.assertIsNone(thresholds["methods"]["lightgbm"]["threshold"])
        test = val.assign(category="식품")
        metrics, _, _ = evaluate_cache_verifier(test, cache, thresholds, {"feature_count": 11})
        self.assertEqual(metrics["lightgbm"]["hits"], 0)
        json.dumps(metrics, allow_nan=False)

    def test_full_kedro_model_pipeline_persists_cache_model_thresholds_and_reports(self):
        """검사: 가짜 임베딩으로 실제 Kedro 모델 흐름을 돌려 캐시·모델·기준·보고서가 모두 저장되는가."""
        from kedro.framework.session import KedroSession
        from kedro.framework.startup import bootstrap_project
        project = Path(__file__).resolve().parents[1]
        previous_cwd = Path.cwd()
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder)
            shutil.copytree(project / "src", target / "src")
            shutil.copytree(project / "conf", target / "conf")
            shutil.copy(project / "pyproject.toml", target / "pyproject.toml")
            raw = target / "data/01_raw"
            raw.mkdir(parents=True)
            pd.DataFrame(columns=["군집", "추천", "원문", "수정"]).to_csv(raw / "template_fixes.csv", index=False)
            ParquetBatchDataset(str(target / "data/03_primary/shop_qa_clean.parquet"), clean=True).save(iter([fixture_qa()]))
            parameters_file = target / "conf/base/parameters_model.yml"
            parameters = yaml.safe_load(parameters_file.read_text())
            parameters["model_data"].update(n_build=60, n_train=120)
            parameters["embedding"].update(model_name="test-fixture", device="cpu", batch_size=16)
            parameters["cache"].update(pca_dim=2, n_tune=60, eps_grid=[0.1, 0.25], min_samples_grid=[3], min_purity=0.5)
            parameters["verifier"].update(n_estimators=30, early_stopping_rounds=5, min_child_samples=2, num_leaves=7, target_precision=0.5, min_val_hits=1)
            parameters_file.write_text(yaml.safe_dump(parameters))
            # 통합 검사는 작은 탐색 공간을 쓰되 EDA·비교·특징 제거·문서까지 실제 Kedro로 저장한다.
            analysis_file = target / "conf/base/parameters_analysis.yml"
            analysis = yaml.safe_load(analysis_file.read_text())
            analysis["comparison"].update(logistic_c=[1.0], forest_trees=8, forest_min_leaf=[2], forest_max_features=["sqrt"], lightgbm_trials=1, xgboost_trials=1, catboost_trials=1,
                                          lightgbm_space={"num_leaves": [7], "min_child_samples": [2], "learning_rate": [.05], "colsample_bytree": [.8], "reg_lambda": [0.0]})
            analysis_file.write_text(yaml.safe_dump(analysis))
            output = io.StringIO()
            try:
                os.chdir(target)
                bootstrap_project(target)
                with patch.object(embedding, "_get_encoder", return_value=TestEncoder()), patch.dict(os.environ, {"DO_NOT_TRACK": "1", "ML_PIPELINE_TRACKING": "0"}), redirect_stdout(output), redirect_stderr(output):
                    with KedroSession.create(project_path=target) as session:
                        session.run(pipeline_names=["model_training"])
                    original_model = (target / "data/06_models/verifier_lgbm.pkl").read_bytes()
                    with KedroSession.create(project_path=target) as session:
                        session.run(pipeline_names=["research"])
                    self.assertEqual(original_model, (target / "data/06_models/verifier_lgbm.pkl").read_bytes())
                model_dir = target / "data/06_models"
                self.assertTrue((model_dir / "verifier_lgbm.pkl").is_file())
                cache = pd.read_parquet(model_dir / "cache_intent_clean.parquet")
                vectors = np.load(model_dir / "cache_emb_intent_clean.npy")
                self.assertEqual(len(cache), len(vectors))
                self.assertEqual(len(cache), 3)
                metadata = json.loads((model_dir / "verifier_metadata.json").read_text())
                self.assertEqual(metadata["feature_names"], FEATURES)
                thresholds = json.loads((model_dir / "thresholds.json").read_text())
                self.assertEqual(thresholds["selection_split"], "val")
                metrics = json.loads((target / "data/08_reporting/test_metrics.json").read_text())
                self.assertEqual(metrics["evaluation_split"], "test")
                self.assertGreater(metrics["rows"], 0)
                self.assertTrue((target / "data/08_reporting/test_comparison.csv").is_file())
                # 백엔드 시뮬레이션도 같은 모델 점수에서 만든 실제 산출물이어야 한다.
                backend = target / 'data/08_reporting/backend'
                curve = pd.read_csv(backend / 'validation_threshold_curve_all.csv')
                self.assertEqual(list(curve), ['threshold', 'hit_rate', 'accuracy', 'correct_per_100', 'wrong_per_100', 'llm_per_100'])
                provenance = json.loads((backend / 'simulation_metadata.json').read_text())
                self.assertEqual(provenance['evaluation_split'], 'val')
                self.assertEqual(provenance['selected_threshold'], thresholds['methods']['lightgbm']['threshold'])
                reports = target / "data/08_reporting/research"
                models = pd.read_csv(reports / "model_compare.csv")
                self.assertEqual(set(models["model"]), {"similarity", "logistic", "random_forest", "xgboost", "catboost", "lightgbm_base", "lightgbm_tuned", "voting_lr_lgb", "voting_lr_rf_lgb", "cascade_lr_lgb", "cascade_rf_lgb"})
                self.assertEqual(len(pd.read_csv(reports / "model_compare_ablation.csv")), 5)
                self.assertEqual(len(pd.read_csv(reports / "feature_importance.csv")), 11)
                self.assertTrue((reports / "report/결과정리.md").is_file())
                review = pd.read_csv(reports / "report/review_random_accepted.csv", keep_default_na=False)
                self.assertTrue(review["judgment"].eq("").all())
                self.assertTrue(review["reviewer"].eq("").all())
                tuning = pd.read_csv(reports / "model_compare_tuning.csv")
                self.assertFalse(any("test" in name for name in tuning.columns))
            except Exception:
                print(output.getvalue())
                raise
            finally:
                os.chdir(previous_cwd)
                bootstrap_project(project)


if __name__ == "__main__":
    unittest.main()
