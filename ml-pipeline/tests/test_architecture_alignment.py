"""ARCHITECTURE와 ML 경계의 정밀 기준·실제 시뮬레이션·서비스 연결을 작은 자료로 검증."""
import copy
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np
import pandas as pd
import yaml
from fastapi.testclient import TestClient

from ml_pipeline.threshold_selection import threshold_curve, exact_threshold
from ml_pipeline.pipelines.evaluation.nodes import select_cache_threshold, build_backend_simulation
from ml_pipeline.pipelines.analysis_reporting.model_nodes import choose_threshold
from ml_pipeline.datasets import ReportBundleDataset
from ml_pipeline.serving import create_app

BOUNDARY = 0.8175606002894978


def validation():
    """격자 0.82에서는 유효한 두 번째 정답을 놓치는 합성 validation 자료."""
    return pd.DataFrame({'keep': [True] * 6, 'y': [1, 1, 0, 0, 1, 0],
                         'p': [.95, BOUNDARY, BOUNDARY - 1e-8, .3, .7, .1],
                         'sim': [.95, .8, .8, .3, .7, .1], 'cache_row': [0] * 6,
                         'text': ['private customer text'] * 6})


class TestArchitectureAlignment(unittest.TestCase):
    def test_operating_and_comparison_thresholds_preserve_exact_validation_boundary(self):
        """운영/여러 모델 비교 모두 반올림 없는 같은 기준을 고르고 최소 추천 수를 지킨다."""
        frame = validation()
        settings = {'candidate_similarity': None, 'target_precision': 1., 'min_val_hits': 2}
        selected, curves = select_cache_threshold(frame, pd.DataFrame({'purity': [1.]}), settings)
        self.assertEqual(selected['methods']['lightgbm']['threshold'], BOUNDARY)
        comparison, curve = choose_threshold(frame, frame['p'].to_numpy(), 1., min_hits=2)
        self.assertEqual(comparison['threshold'], BOUNDARY)
        self.assertTrue(curve['threshold'].eq(BOUNDARY).any())
        self.assertTrue(curves.loc[curves['method'].eq('lightgbm'), 'threshold'].eq(BOUNDARY).any())

    def test_curve_matches_direct_counting_with_ties_and_rejected_candidates(self):
        """누적합 계산을 단순 정답 계산과 비교한다. 동점·거절 표시·전체 분모를 확인한다."""
        rng = np.random.default_rng(42)
        frame = pd.DataFrame({'keep': rng.random(250) > .25, 'y': rng.integers(0, 2, 250)})
        scores = rng.choice([-1., .1, .5, BOUNDARY, .9, 1.], 250)
        grid = np.array([0., .5, BOUNDARY, 1.])
        curve = threshold_curve(frame, scores, grid)
        for row in curve.itertuples():
            hits = frame['keep'].to_numpy() & (scores >= row.threshold)
            self.assertEqual(row.hits, int(hits.sum()))
            self.assertEqual(row.hit_rate, float(hits.mean()))
            self.assertEqual(row.precision, float(frame.loc[hits, 'y'].mean()))
        best = exact_threshold(frame, scores, .4, 5)
        brute = threshold_curve(frame, scores, np.unique(np.r_[0., 1., scores[scores >= 0]]))
        brute = brute.loc[brute['precision'].ge(.4) & brute['hits'].ge(5)].sort_values(['hits', 'threshold'], ascending=[False, True])
        self.assertEqual(float(best['threshold']), float(brute.iloc[0]['threshold']))

    def test_simulation_is_real_validation_statistics_and_does_not_change_threshold(self):
        """실제 검증 점수로 6열을 만들고 실제 기준 행을 보존하며 원문을 전달하지 않는다."""
        thresholds = {'selection_split': 'val', 'candidate_similarity': None,
                      'methods': {'lightgbm': {'threshold': BOUNDARY}}}
        before = copy.deepcopy(thresholds)
        files = build_backend_simulation(validation(), thresholds, {'feature_count': 11})
        curve = files['validation_threshold_curve_all.csv']
        self.assertEqual(list(curve), ['threshold', 'hit_rate', 'accuracy', 'correct_per_100', 'wrong_per_100', 'llm_per_100'])
        selected = curve.loc[curve['threshold'].eq(BOUNDARY)].iloc[0]
        self.assertEqual(selected['accuracy'], 1.)
        self.assertAlmostEqual(selected['correct_per_100'], 100 * 2 / 6)
        self.assertEqual(selected['wrong_per_100'], 0.)
        np.testing.assert_allclose(curve['correct_per_100'] + curve['wrong_per_100'] + curve['llm_per_100'], 100.)
        self.assertEqual(thresholds, before)
        self.assertFalse(files['simulation_metadata.json']['llm_calls_measured'])
        with tempfile.TemporaryDirectory() as folder:
            ReportBundleDataset(folder + '/backend').save(files)
            csv = Path(folder + '/backend/validation_threshold_curve_all.csv').read_text(encoding='utf-8-sig')
            self.assertNotIn('private customer text', csv)
            metadata = json.loads(Path(folder + '/backend/simulation_metadata.json').read_text())
            self.assertEqual(metadata['selected_threshold'], BOUNDARY)
            self.assertTrue(pd.read_csv(folder + '/backend/validation_threshold_curve_all.csv', float_precision='round_trip')['threshold'].eq(BOUNDARY).any())

    def test_no_hits_is_missing_precision_and_test_cannot_supply_simulation_selection(self):
        """추천 0건의 정밀도는 결측이고 test로 선정한 기준을 시뮬레이션에 넣지 않는다."""
        frame = validation().assign(p=.1, keep=False)
        thresholds = {'selection_split': 'val', 'candidate_similarity': None,
                      'methods': {'lightgbm': {'threshold': None}}}
        curve = build_backend_simulation(frame, thresholds, {})['validation_threshold_curve_all.csv']
        self.assertTrue(curve['accuracy'].isna().all())
        self.assertTrue(curve['correct_per_100'].eq(0).all())
        self.assertTrue(curve['wrong_per_100'].eq(0).all())
        self.assertTrue(curve['llm_per_100'].eq(100).all())
        with self.assertRaises(ValueError):
            build_backend_simulation(frame, {**thresholds, 'selection_split': 'test'}, {})

    def test_preview_port_is_separate_from_product_backend_and_healthz_is_liveness(self):
        """제품 백엔드 8000을 기본 시험 API가 점유하지 않고 초기 로딩 중 healthz는 응답한다."""
        project = Path(__file__).resolve().parents[1]
        for name in ['compose.yaml', 'compose.release.yaml']:
            config = yaml.safe_load((project / name).read_text())
            for service in ['api', 'api-cpu']:
                self.assertIn('${API_PORT:-8082}:8000', config['services'][service]['ports'][0])
        service = SimpleNamespace(model=None, load=lambda: False)
        with TestClient(create_app(service)) as client:
            self.assertEqual(client.get('/healthz').status_code, 200)
            self.assertEqual(client.get('/readyz').status_code, 503)


if __name__ == '__main__':
    unittest.main()
