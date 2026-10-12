"""앙상블 계산과 캐스케이드의 실제 조건부 실행을 검증한다.
성능 숫자 대신 부품에 어떤 행이 전달됐는지 검사하여 이름뿐인 캐스케이드를 막는다."""
import pickle
import unittest
import inspect
from unittest.mock import patch
import numpy as np
import pandas as pd
from ml_pipeline.composite_models import SoftVotingClassifier, CascadeClassifier, HardVotingClassifier, CascadeChainClassifier, cascade_trace
from ml_pipeline.features import FEATURES
from ml_pipeline.pipelines.analysis_reporting.model_nodes import predict_rows, tune_composite_models, choose_threshold, fit_trial


class ScoreModel:
    """입력의 첫 번째 특징을 정해 둔 방식으로 확률로 바꾸는 검사 전용 부품."""
    def __init__(self, reverse=False):
        """반대 점수를 만들지 여부와 실제 계산한 행 번호를 기억한다."""
        self.reverse = reverse
        self.calls = []

    def predict_proba(self, frame):
        """호출받은 행만 기록한다. 2차 호출에서 전체 행을 받으면 테스트가 발견한다."""
        self.calls.append(list(frame.index))
        values = frame.iloc[:, 0].to_numpy(dtype=float)
        values = 1 - values if self.reverse else values
        return np.column_stack([1 - values, values])


class TestCompositeModels(unittest.TestCase):
    """두/세 모델 결합과 거절·확신·불확실 구간의 동작을 검사한다."""
    def test_weighted_voting_and_serialization(self):
        """앙상블이 실제 부품의 확률을 가중 평균하고 파일로 저장한 뒤에도 같아야 한다."""
        frame = pd.DataFrame({"sim": [.2, .8]})
        first, second = ScoreModel(), ScoreModel(True)
        model = SoftVotingClassifier([first, second], [.25, .75])
        expected = np.array([.65, .35])
        np.testing.assert_allclose(model.predict_proba(frame)[:, 1], expected)
        np.testing.assert_allclose(pickle.loads(pickle.dumps(model)).predict_proba(frame)[:, 1], expected)
        with self.assertRaises(ValueError): SoftVotingClassifier([first, second], [1., -1.]).predict_proba(frame)

    def test_cascade_calls_second_only_for_uncertain_candidates(self):
        """거절과 확신 행은 2차로 보내지 않고 경계 포함 중간 행만 전달해야 한다."""
        frame = pd.DataFrame({name: np.zeros(5) for name in FEATURES}, index=[10, 20, 30, 40, 50])
        frame['sim'] = [.01, .1, .5, .9, .99]
        frame['keep'] = True; frame['y'] = [0, 0, 1, 1, 1]
        first, second = ScoreModel(), ScoreModel(True)
        model = CascadeClassifier(first, second, .1, .9)
        scores = predict_rows(model, frame, FEATURES)
        np.testing.assert_allclose(scores, [-1., .9, .5, .1, .99])
        self.assertEqual(second.calls, [[20, 30, 40]])
        self.assertEqual(model.stage2_count(frame[FEATURES]), 3)
        # 통과선 0을 선택해도 1차 강제 거절 행은 승인되지 않아야 한다.
        selection, _ = choose_threshold(frame, scores, .5)
        self.assertIsNotNone(selection['threshold'])
        self.assertFalse(bool((scores >= selection['threshold'])[0]))
        np.testing.assert_allclose(pickle.loads(pickle.dumps(model)).predict_scores(frame[FEATURES]), scores)

    def test_cascade_skips_empty_second_stage_and_non_candidates(self):
        """1차에서 모두 확신하면 2차 호출이 없고, 캐시 후보 아닌 행에도 모델을 호출하지 않는다."""
        frame = pd.DataFrame({name: np.zeros(3) for name in FEATURES}, index=[0, 1, 2])
        frame['sim'] = [.01, .99, .5];frame['keep'] = [True, True, False]
        first, second = ScoreModel(), ScoreModel()
        predict_rows(CascadeClassifier(first, second, .1, .9), frame, FEATURES)
        self.assertEqual(first.calls, [[0, 1]])
        self.assertEqual(second.calls, [])

    def test_hard_voting_differs_from_probability_average_and_keeps_tie_rule(self):
        """평균은 0.6이어도 1대1 투표는 동점 거절한다. 직접 정한 동점 승인도 복원된다."""
        frame = pd.DataFrame({'sim': [.8, .2]})
        first, second = ScoreModel(), ScoreModel(True)
        rejected = HardVotingClassifier([first, second], [1, 1], .5, 'reject')
        np.testing.assert_allclose(rejected.predict_scores(frame), [-1, -1])
        accepted = HardVotingClassifier([first, second], [1, 1], .5, 'accept')
        np.testing.assert_allclose(accepted.predict_scores(frame), [.5, .5])
        weighted = HardVotingClassifier([first, second], [3, 1], .5, 'reject')
        np.testing.assert_allclose(weighted.predict_scores(frame), [.75, -1])
        np.testing.assert_allclose(pickle.loads(pickle.dumps(weighted)).predict_scores(frame), [.75, -1])

    def test_three_stage_cascade_calls_only_rows_selected_by_each_gate(self):
        """3차까지 실제로 잘라 넘기며 val의 빠른 점수 합성이 실제 실행과 같아야 한다."""
        frame = pd.DataFrame({'sim': [.05, .2, .5, .8, .95]}, index=[10,20,30,40,50])
        models = [ScoreModel(), ScoreModel(True), ScoreModel()]
        boundaries = [[.1, .9], [.3, .7]]
        chain = CascadeChainClassifier(models, boundaries)
        scores = chain.predict_scores(frame)
        np.testing.assert_allclose(scores, [-1, .8, .5, -1, .95])
        self.assertEqual(models[0].calls, [[10,20,30,40,50]])
        self.assertEqual(models[1].calls, [[20,30,40]])
        self.assertEqual(models[2].calls, [[30]])
        expected, counts = cascade_trace(np.column_stack([frame.sim, 1-frame.sim, frame.sim]), boundaries, 'uncertain')
        np.testing.assert_allclose(scores, expected)
        self.assertEqual(counts, [5,3,1])
        self.assertEqual(chain.stage_counts(frame), counts)
        np.testing.assert_allclose(pickle.loads(pickle.dumps(chain)).predict_scores(frame), scores)

    def test_routing_rule_changes_which_queries_reach_second_model(self):
        """같은 모델·경계라도 넘김 규칙을 바꾸면 2차 입력과 결과가 실제로 달라진다."""
        frame = pd.DataFrame({'sim': [.05,.2,.8,.95]}, index=[10,20,30,40])
        for rule, indices, expected in [('uncertain', [20,30], [-1,.8,.2,.95]),
                                        ('below_accept', [10,20,30], [.95,.8,.2,.95]),
                                        ('above_reject', [20,30,40], [-1,.8,.2,.05])]:
            with self.subTest(rule=rule):
                first, second = ScoreModel(), ScoreModel(True)
                chain = CascadeChainClassifier([first,second], [[.1,.9]], rule)
                np.testing.assert_allclose(chain.predict_scores(frame), expected)
                self.assertEqual(second.calls, [indices])

    def test_manual_weights_and_gates_are_used_without_extra_search(self):
        """직접 입력은 val 탐색으로 바뀌지 않고 그대로 적용하며, 모든 평가 점수와 저장 모델이 일치한다."""
        val = pd.DataFrame({name: np.zeros(6) for name in FEATURES})
        val['sim'] = [.01,.2,.4,.6,.8,.99];val['keep']=True;val['y']=[0,0,0,1,1,1]
        models = {'random_forest': ScoreModel(), 'xgboost': ScoreModel(True), 'catboost': ScoreModel()}
        config = {'composite_search': {
            'ensemble': {'enabled': True, 'candidates': ['random_forest','xgboost'], 'sizes': [2],
                         'methods': ['soft_voting','hard_voting'], 'weight_mode': 'manual', 'weights': {'random_forest': 3,'xgboost': 1}},
            'cascade': {'enabled': True, 'stages': [['random_forest'],['xgboost'],['catboost']],
                        'boundary_mode': 'fixed', 'boundaries': [[.2,.8],[.3,.7]], 'routing': 'below_accept'}}}
        added, choices, trials, curves = tune_composite_models(models,val,.5,config,selected_models=['lightgbm_base'])
        self.assertEqual(len(added),3);self.assertEqual(len(trials),3)
        self.assertEqual(choices['voting__random_forest__xgboost']['parameters']['weights'], [.75,.25])
        self.assertEqual(choices['cascade__random_forest__xgboost__catboost']['parameters']['boundaries'], [[0.,.8],[0.,.7]])
        for name, model in added.items():
            selected, _ = choose_threshold(val,predict_rows(model,val,FEATURES),.5)
            self.assertEqual(selected['threshold'],choices[name]['threshold'])
            self.assertAlmostEqual(selected['val_hit_rate'],choices[name]['val_hit_rate'])

    def test_single_models_fit_the_same_consultation_subset(self):
        """LR와 RF도 기본 LGB와 같은 상담 해시 90%를 학습해야 한다."""
        from ml_pipeline.pipelines.cache_building.nodes import consultation_bucket
        frame = pd.DataFrame({"sim": np.arange(100), "y": [0, 1] * 50, "consult_id": [f"T|{i}" for i in range(100)]})
        expected = frame.index[frame['consult_id'].map(lambda value: consultation_bucket(value, 10)).ne(0)]
        for kind, factory in (("logistic", "make_pipeline"), ("random_forest", "RandomForestClassifier"), ("xgboost", "XGBClassifier"), ("catboost", "CatBoostClassifier")):
            with patch("ml_pipeline.pipelines.analysis_reporting.model_nodes." + factory) as constructor:
                fit_trial(kind, frame, ['sim'], {}, {"seed": 42, "n_jobs": 1, "early_stopping_rounds": 5})
                fitted = constructor.return_value.fit.call_args.args[0]
                self.assertEqual(list(fitted.index), list(expected))

    def test_combination_selection_never_receives_test(self):
        """결합 비율과 캐스케이드 경계 선택은 val 입력만 받아야 한다."""
        self.assertNotIn('test', inspect.signature(tune_composite_models).parameters)
        val = pd.DataFrame({name: np.zeros(6) for name in FEATURES})
        val['sim'] = [.01, .2, .4, .6, .8, .99];val['keep'] = True;val['y'] = [0, 0, 0, 1, 1, 1]
        models = {name: ScoreModel() for name in ('logistic', 'random_forest', 'lightgbm_tuned')}
        added, choices, trials, curves = tune_composite_models(models, val, .8, {})
        self.assertEqual(len(added), 4)
        self.assertTrue(all(choice['parameters'] for choice in choices.values()))
        self.assertTrue(trials);self.assertEqual(len(curves), 4)
        for name, model in added.items():
            _, direct = choose_threshold(val, predict_rows(model, val, FEATURES), .8)
            selected = direct.loc[direct['threshold'].eq(choices[name]['threshold'])]
            self.assertFalse(selected.empty)
            self.assertAlmostEqual(float(selected.iloc[0]['hit_rate']), choices[name]['val_hit_rate'])
