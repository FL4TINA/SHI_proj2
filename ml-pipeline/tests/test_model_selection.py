"""선택 목록·자동 부품 연결·결합 점수의 실제 동작을 검사한다."""
import unittest
import numpy as np
from ml_pipeline.model_selection import resolve_models, validate_composite_search, composite_specs
from ml_pipeline.composite_models import SoftVotingClassifier, CascadeClassifier


class ProbabilityModel:
    """입력의 첫 열을 점수로 사용하고 실제 받은 행 수를 기록하는 작은 판정기."""
    def __init__(self, multiplier=1):
        self.multiplier = multiplier
        self.rows = []

    def predict_proba(self, frame):
        self.rows.append(len(frame))
        scores = np.asarray(frame)[:, 0] * self.multiplier
        return np.column_stack([1 - scores, scores])


class TestModelSelection(unittest.TestCase):
    def test_candidate_pools_generate_subsets_and_ordered_stages(self):
        """LR·XGB·CatBoost에서 2개씩 3조합, 1차 2개×2차 2개에서 4순서를 만든다."""
        search = validate_composite_search({"ensemble": {"enabled": True, "candidates": ["catboost", "logistic", "xgboost"], "sizes": [2]},
                                            "cascade": {"enabled": True, "first": ["logistic", "random_forest"], "second": ["xgboost", "catboost"]}})
        specs = composite_specs(["lightgbm_base"], search)
        self.assertEqual(len(specs), 7)
        voting = [spec for spec in specs if spec["architecture"] == "soft_voting"]
        self.assertEqual({tuple(spec["members"]) for spec in voting}, {("logistic", "xgboost"), ("logistic", "catboost"), ("xgboost", "catboost")})
        stages = {(spec["first"], spec["second"]) for spec in specs if spec["architecture"] == "cascade"}
        self.assertEqual(stages, {("logistic", "xgboost"), ("logistic", "catboost"), ("random_forest", "xgboost"), ("random_forest", "catboost")})
        _, effective = resolve_models(["lightgbm_base"], composite_search=search)
        self.assertNotIn("lightgbm_tuned", effective)
        self.assertNotIn("cascade_lr_lgb", effective)
        self.assertEqual(len(effective), 12)

    def test_invalid_pools_and_same_stage_pairs(self):
        """학습하지 않는 유사도·없는 모델·불가능한 크기·동일 단계 조합은 예약 전에 거절한다."""
        for search in (None, {"ensemble": {"enabled": True, "candidates": ["logistic"]}},
                       {"ensemble": {"candidates": ["similarity"]}},
                       {"ensemble": {"candidates": ["unknown"]}},
                       {"ensemble": {"sizes": [True]}}, {"ensemble": {"sizes": [7]}},
                       {"cascade": {"enabled": True, "first": ["catboost"], "second": ["catboost"]}},
                       {"cascade": {"enabled": "yes"}}):
            with self.assertRaises(ValueError): validate_composite_search(search)
        search = validate_composite_search({"cascade": {"enabled": True, "first": ["catboost", "xgboost"], "second": ["catboost", "xgboost"]}})
        self.assertEqual(len(composite_specs(["lightgbm_base"], search)), 2)
        with self.assertRaises(ValueError): resolve_models(["lightgbm_base"], composites=False, composite_search=search)

    def test_structures_preserve_vote_rules_stage_order_and_manual_boundaries(self):
        """모델 이름만 붙이지 않고 결합 방식·3단계 순서·실제 경계를 명세에 보관한다."""
        search = validate_composite_search({
            'ensemble': {'enabled': True, 'candidates': ['random_forest', 'xgboost'], 'sizes': [2],
                         'methods': ['soft_voting', 'hard_voting'], 'weight_mode': 'manual',
                         'weights': {'random_forest': 1, 'xgboost': 3}, 'vote_threshold': .6, 'tie_policy': 'accept'},
            'cascade': {'enabled': True, 'stages': [['random_forest'], ['xgboost'], ['catboost']],
                        'routing': 'below_accept', 'boundary_mode': 'fixed', 'boundaries': [[.2, .8], [.3, .9]]}})
        specs = composite_specs(['lightgbm_base'], search)
        self.assertEqual([spec['architecture'] for spec in specs], ['soft_voting', 'hard_voting', 'cascade'])
        self.assertEqual(specs[1]['weights'], {'random_forest': 1, 'xgboost': 3})
        self.assertEqual(specs[1]['tie_policy'], 'accept')
        self.assertEqual(specs[2]['members'], ['random_forest', 'xgboost', 'catboost'])
        self.assertEqual(specs[2]['boundaries'], [[0., .8], [0., .9]])
        self.assertEqual(specs[2]['routing'], 'below_accept')

    def test_invalid_structure_rules_are_rejected_before_training(self):
        """알 수 없는 연결·빈 투표 방식·누락 가중치·경계 역전·과도한 조합을 거절한다."""
        for search in ({'ensemble': {'methods': ['stacking']}}, {'ensemble': {'weight_mode': []}},
                       {'ensemble': {'enabled': True, 'methods': []}},
                       {'ensemble': {'enabled': True, 'weight_mode': 'manual', 'weights': {'logistic': 1}}},
                       {'ensemble': {'enabled': True, 'weight_mode': 'manual', 'weights': {'random_forest': float('nan')}}},
                       {'ensemble': {'enabled': True, 'methods': ['hard_voting'], 'vote_threshold': True}}, {'ensemble': {'enabled': True, 'methods': ['hard_voting'], 'tie_policy': []}},
                       {'cascade': {'stages': [['logistic']]}}, {'cascade': {'routing': 'unknown'}},
                       {'cascade': {'boundary_mode': []}}, {'cascade': {'enabled': True, 'boundary_mode': 'fixed', 'boundaries': [[.9, .1]]}},
                       {'cascade': {'enabled': True, 'stages': [list(('logistic','random_forest','xgboost','catboost','lightgbm_base','lightgbm_tuned'))] * 4}}):
            with self.subTest(search=search), self.assertRaises(ValueError):
                validate_composite_search(search)

    def test_inactive_numeric_settings_do_not_block_selected_policy(self):
        """자동·균등 가중치나 자동 경계에서는 보이지 않는 수동 입력을 검사하지 않는다."""
        search = validate_composite_search({
            "ensemble": {"enabled": True, "weight_mode": "equal", "weights": {"random_forest": float("nan")},
                         "weight_candidates": [], "vote_threshold": "unused"},
            "cascade": {"enabled": True, "boundary_mode": "tune", "boundaries": [[.9, .1]]}})
        self.assertEqual(search["ensemble"]["weights"], {})
        self.assertEqual(search["ensemble"]["vote_threshold"], .5)
        self.assertEqual(search["cascade"]["boundaries"], [[.1, .9]])

    def test_one_sided_cascade_uses_only_the_selected_boundary(self):
        from ml_pipeline.modeling.composites import cascade_gate
        import numpy as np
        for routing, boundaries, expected in [
            ("below_accept", [["unused", 0.]], [[0., 0.]]),
            ("above_reject", [[1., "unused"]], [[1., 1.]])]:
            search = validate_composite_search({"cascade": {"enabled": True, "boundary_mode": "fixed", "routing": routing, "boundaries": boundaries}})
            self.assertEqual(search["cascade"]["boundaries"], expected)
            forward, _reject = cascade_gate(np.array([0., .5, 1.]), expected[0], routing)
            self.assertEqual(forward.tolist(), [True, False, False] if routing == "below_accept" else [False, False, True])

    def test_dependencies_and_legacy_defaults(self):
        """명시한 구조의 부품만 추가하며, 옛 설정은 전체 비교를 유지한다."""
        chosen, effective = resolve_models(["cascade_rf_lgb", "cascade_rf_lgb"])
        self.assertEqual(chosen, ["cascade_rf_lgb"])
        self.assertEqual(set(effective), {"lightgbm_base", "random_forest", "lightgbm_tuned", "cascade_rf_lgb"})
        self.assertEqual(len(resolve_models()[1]), 11)
        self.assertEqual(len(resolve_models(composites=False)[1]), 7)
        with self.assertRaises(ValueError): resolve_models(["voting_lr_lgb"], composites=False)
        self.assertEqual(resolve_models(["xgboost"])[1], ["xgboost", "lightgbm_base"])

    def test_voting_uses_every_part_with_weights(self):
        """LR 25%·LGB 75%면 점수도 그 비율로 합치며 각 모델이 모든 후보를 받는다."""
        first, second = ProbabilityModel(), ProbabilityModel(.5)
        scores = SoftVotingClassifier([first, second], [.25, .75]).predict_proba(np.array([[.4], [.8]]))[:, 1]
        np.testing.assert_allclose(scores, [.25, .5])
        self.assertEqual(first.rows, [2]); self.assertEqual(second.rows, [2])

    def test_cascade_routes_only_middle_and_keeps_final_threshold(self):
        """경계 양끝을 포함한 중간 행만 2차로 보내며, 높은 1차 점수도 최종 기준을 따로 적용한다."""
        first, second = ProbabilityModel(), ProbabilityModel(.5)
        scores = CascadeClassifier(first, second, .1, .9).predict_scores(np.array([[.05], [.1], [.5], [.9], [.95]]))
        np.testing.assert_allclose(scores, [-1, .05, .25, .45, .95])
        self.assertEqual(first.rows, [5]); self.assertEqual(second.rows, [3])
        self.assertEqual((scores >= .98).tolist(), [False] * 5)
        self.assertFalse((scores >= 0)[0])


if __name__ == "__main__":
    unittest.main()
