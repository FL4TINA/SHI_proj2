"""보고서 파이프라인의 큰 집계·시험 누수 방지·저장 실패 보존을 작은 자료로 확인한다."""
from kedro.io import DatasetError
import inspect
import json
from pathlib import Path
import tempfile
import unittest

import numpy as np
import pandas as pd

from ml_pipeline.datasets import ParquetBatchDataset, ReportBundleDataset
from ml_pipeline.pipelines.analysis_reporting.eda_nodes import analyze_full_data
from ml_pipeline.pipelines.analysis_reporting.model_nodes import choose_threshold, tune_comparison_models, measure_model
from ml_pipeline.pipelines.analysis_reporting.report_nodes import create_research_report
from ml_pipeline.preprocessing.columns import apply_columns
from test_model_pipeline import fixture_qa


class TestResearch(unittest.TestCase):
    """실제 원천·GPU 다운로드 없이 보고서의 핵심 조건을 검사한다."""

    def test_full_eda_respects_renames_and_counts_every_batch(self):
        """이름 변경한 전처리 표도 전 행을 세고 원래/정리 라벨 잡음을 구별해야 한다."""
        frame = fixture_qa().head(12).copy()
        frame["norm"] = ["같은문장"] * 6 + ["다른문장"] * 6
        frame["intent"] = ["A", "B"] * 6
        frame["intent_clean"] = "통합"
        preprocessing = {"output_columns": {"rename": {"text": "문의"}}}
        settings = {"memory_limit": "128MB", "n_jobs": 1, "noise_min_repetitions": 5,
                    "merge_suggestion_rate": .1, "merge_min_rows": 1, "length_plot_limit": 150}
        with tempfile.TemporaryDirectory() as directory:
            dataset = ParquetBatchDataset(str(Path(directory) / "input.parquet"), batch_size=2, clean=True)
            dataset.save(iter([apply_columns(frame, preprocessing)]))
            summary, bundle = analyze_full_data(dataset.load(), preprocessing, settings)
            self.assertEqual(summary["rows"], 12)
            self.assertIn("answered_fact_rate", summary)
            self.assertEqual(summary["repeated_utterance_rate"], 1)
            self.assertEqual(summary["raw_intents"], 2)
            self.assertEqual(summary["clean_intents"], 1)
            self.assertEqual(summary["label_noise"][0]["noise_rate"], 1)
            self.assertEqual(summary["label_noise"][1]["noise_rate"], 0)
            json.dumps(summary, allow_nan=False)
            self.assertTrue(bundle["1_category.png"].startswith(b"\x89PNG"))
            self.assertEqual(bundle["1_category.csv"]["rows"].sum(), 12)

    def test_model_selection_has_no_test_input_and_fails_closed(self):
        """튜닝 함수가 test를 받지 않으며 val 목표를 달성 못하면 채택을 막아야 한다."""
        self.assertNotIn("test", inspect.signature(tune_comparison_models).parameters)
        frame = pd.DataFrame({"keep": [True, True, False], "y": [0, 0, 1]})
        selected, curve = choose_threshold(frame, np.array([.9, .8, 0]), .95)
        self.assertIsNone(selected["threshold"])
        self.assertFalse(selected["achievable_on_val"])
        frame["y"] = [1, 0, 1]
        selected, _ = choose_threshold(frame, np.array([.9, .8, 0]), .95)
        self.assertAlmostEqual(selected["val_hit_rate"], 1 / 3)

    def test_report_bundle_failure_preserves_previous_report(self):
        """중간 JSON 저장이 실패해도 기존 완성 보고서를 잃지 않아야 한다."""
        with tempfile.TemporaryDirectory() as directory:
            dataset = ReportBundleDataset(str(Path(directory) / "report"))
            dataset.save({"result.md": "완료", "table.csv": pd.DataFrame({"a": [1]})})
            with self.assertRaises(DatasetError):
                dataset.save({"bad.json": {"value": float("nan")}})
            self.assertEqual(dataset.load()["files"], ["result.md", "table.csv"])
            self.assertEqual((Path(directory) / "report/result.md").read_text(), "완료")
            with self.assertRaises(DatasetError):
                dataset.save({"../escape.md": "bad"})

    def test_candidate_confusion_counts_exclude_non_candidates(self):
        """맞음/틀림×승인/거절 네 경우를 세고 후보 아닌 행은 분류 점수에서 빼야 한다."""
        frame = pd.DataFrame({"keep": [True, True, True, True, False], "y": [1, 0, 1, 0, 1]})
        selected = {"threshold": .5, "val_hit_rate": .4, "val_precision": .9, "achievable_on_val": True}
        result = measure_model(frame, np.array([.9, .8, .2, .1, .99]), selected)
        self.assertEqual([result[key] for key in ("tp", "fp", "fn", "tn")], [1, 1, 1, 1])
        self.assertEqual(result["candidate_accuracy"], .5)
        self.assertEqual(result["candidate_recall"], .5)
        self.assertEqual(result["candidate_f1"], .5)
        self.assertEqual(result["hit_rate"], .4)
        closed = measure_model(frame, np.ones(5), {**selected, "threshold": None})
        self.assertIsNone(closed["candidate_precision"])
        self.assertEqual(closed["candidate_recall"], 0.)
        self.assertEqual([closed[key] for key in ("tp", "fp", "fn", "tn")], [0, 0, 2, 2])
