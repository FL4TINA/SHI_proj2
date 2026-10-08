"""전달 규격·샘플 검사·모델 교체를 작은 임시 자료로 검사한다.
실제 GPU/고객 자료/상대 백엔드를 사용하지 않는다. 기대값은 사람이 정의한 시험 규칙이다.
"""
import copy
import json
import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
import joblib
import lightgbm as lgb
import numpy as np
import pandas as pd
import yaml

from ml_pipeline import embedding
from ml_pipeline.backend_link import reload_backend
from ml_pipeline.features import FEATURES, features
from semcache_core import __version__ as CORE_VERSION, code_hash
from semcache_core.encoder import encoder_spec
from semcache_core.contract import feature_schema_hash
from ml_pipeline.handoff import (FILES, cache_fingerprint, environment_snapshot, export_bundle,
                                load_bundle, threshold_override, validate_bundle, validate_samples, write_json)
from ml_pipeline.serving import ModelService, Query, create_app
from tests.test_model_pipeline import TestEncoder


class TestHandoff(unittest.TestCase):
    """실제 LightGBM 저장/복원과 전달 파일 사이의 실수하기 쉬운 조건을 검사한다."""

    def setUp(self):
        """고정 특징으로 작은 이진 모델을 만든다. BGE는 시험용 6차원 벡터를 사용한다."""
        self.temporary = tempfile.TemporaryDirectory(prefix='shi-handoff-test-')
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        rng = np.random.default_rng(42)
        x = pd.DataFrame(rng.uniform(size=(80, len(FEATURES))), columns=FEATURES)
        clf = lgb.LGBMClassifier(n_estimators=5, num_leaves=4, min_child_samples=2, n_jobs=1, verbose=-1)
        clf.fit(x, (x['sim'] > .5).astype(int))
        cache = pd.DataFrame({'cluster': [10,20], 'intent': ['배송','반품'], 'rep_text': ['배송 문의', '반품 문의'], 'category': ['식품', '식품'],
                              'purity': [1., 1.], 'size': [3, 3], 'consistency': [1., 1.],
                              'fact_rate': [0., 0.], 'reply1': ['배송 답변', '반품 답변'], 'reply2': ['', '']})
        vectors = np.eye(6, dtype=np.float32)[:2]
        self.paths = {key: self.root / name for key, name in {'cache': 'input.parquet', 'vectors': 'input.npy',
                      'verifier': 'input.pkl', 'metadata': 'input.json'}.items()}
        cache.to_parquet(self.paths['cache'], index=False)
        np.save(self.paths['vectors'], vectors)
        joblib.dump(clf, self.paths['verifier'])
        self.metadata = {'embedding_model': 'test-fixture', 'embedding_revision': 'a' * 40, 'max_seq_length': 32,
                         'encoder': encoder_spec({'model_name':'test-fixture','revision':'a'*40,'max_seq_length':32}),
                         'feature_schema_sha256': feature_schema_hash(),
                         'candidate_similarity': .8, 'feature_names': FEATURES, 'cache_generation_verified': True,
                         'core_version': CORE_VERSION, 'core_sha256': code_hash(), 'training_environment': environment_snapshot(), 'cache_fingerprint': cache_fingerprint(cache, vectors)}
        write_json(self.paths['metadata'], self.metadata)
        self.thresholds = {'selection_split': 'val', 'candidate_similarity': .8, 'methods': {'lightgbm': {
            'threshold': 0., 'achievable_on_val': True, 'val_precision': 1., 'val_hit_rate': 1., 'val_hits': 1000, 'val_ap': 1., 'ap_scope': 'all_queries'}}}
        self.metrics = {'evaluation_split': 'test', 'lightgbm': {'precision': .96, 'hit_rate': .2, 'hits': 1000, 'achievable_on_val': True}}
        self.policy = {'min_test_precision': .95, 'min_test_hit_rate': .01, 'min_test_hits': 100, 'require_human_review': False}
        self.bundle = self.root / 'delivery'
        self.config = yaml.safe_load((Path(__file__).parents[1] / 'conf/base/parameters_mlops.yml').read_text())['mlops']['handoff']

    def export(self, prepare_only=False):
        """시험 자료만 포장한다. 실제 프로젝트의 모델이나 MLflow는 변경하지 않는다."""
        if prepare_only:
            return export_bundle(self.paths, self.thresholds, self.metrics, self.policy, self.bundle, 'test-v1')
        samples, expected = self.samples()
        with patch.object(embedding, '_get_encoder', return_value=TestEncoder()):
            return export_bundle(self.paths, self.thresholds, self.metrics, self.policy, self.bundle, 'test-v1', samples=samples, expected=expected, require_samples=True)

    def samples(self):
        """주어진 시험 규칙: 유사도 1/임계값 0인 10건은 모두 채택돼야 한다."""
        samples, expected = self.root / 'sample_10.csv', self.root / 'expected.json'
        frame = pd.DataFrame([{'id': str(i), 'text': '배송 문의' if i % 2 else '반품 문의', 'category': '식품'} for i in range(10)])
        frame.to_csv(samples, index=False)
        # fixture의 sklearn 모델로 정의한 기준값과 native 형식의 예측을 비교한다.
        cache = pd.read_parquet(self.paths['cache'])
        index = frame['text'].str.contains('배송').map({True:0, False:1}).to_numpy()
        values = features(frame, np.ones(10), np.zeros(10), index, cache)
        scores = joblib.load(self.paths['verifier']).predict_proba(values)[:,1]
        write_json(expected, {str(i): {'hit': True, 'cluster_id': int(cache.iloc[index[i]]['cluster']), 'probability': float(scores[i])} for i in range(10)})
        return samples, expected

    def test_local_model_bundle_uses_same_weights_and_rejects_changed_weights(self):
        """로컬 폴더로 만든 번들을 백엔드가 같은 파일로 읽으며 변경된 가중치는 거절한다."""
        from tests.test_embedding_sources import model_files
        folder=model_files(self.root/'embedding-local')
        config={'model_name':'local/embedding-local','revision':None,'max_seq_length':32,
                'source_mode':'local','local_model_dir':str(folder)}
        self.metadata.update(embedding_model=config['model_name'],embedding_revision=None,encoder=encoder_spec(config))
        write_json(self.paths['metadata'],self.metadata)
        result=self.export(prepare_only=True)
        self.assertFalse(result['deployable'])
        with patch.dict(os.environ,{'SERVING_EMBEDDING_PATH':str(folder)}), \
             patch.object(embedding,'_get_encoder',return_value=TestEncoder()):
            engine=load_bundle(self.bundle,require_ready=False)
            request=pd.DataFrame({'text':['배송 문의'],'category':['식품']})
            self.assertEqual(len(engine.predict(None,request)),1)
            (folder/'model.safetensors').write_bytes(b'changed-unit-test-weights')
            with self.assertRaisesRegex(ValueError,'지문과 다릅니다'):engine.predict(None,request)

    def test_bundle_has_v2_files_native_matches_and_does_not_overwrite(self):
        """고정 파일명·정확한 학습 버전·캐시 행 수를 확인하고 기존 전달 폴더를 보호한다."""
        result = self.export()
        self.assertTrue(result['deployable'])
        self.assertEqual({p.name for p in self.bundle.iterdir()}, {*FILES.values(), 'meta.json', 'validation'})
        meta = json.loads((self.bundle / 'meta.json').read_text())
        self.assertEqual(meta['python'], environment_snapshot()['python'])
        self.assertEqual(meta['sample_validation']['status'], 'passed')
        self.assertEqual(validate_bundle(self.bundle, require_ready=True, check_environment=True)['cache_rows'], 2)
        with self.assertRaises(FileExistsError):
            self.export()
        self.assertTrue(self.paths['verifier'].exists())

    def test_legacy_training_information_is_not_invented_and_cannot_deploy(self):
        """예전 파일에 없는 학습 버전/지문/커밋을 현재 설정으로 꾸미지 않는다."""
        self.metadata.pop('training_environment')
        self.metadata.pop('cache_fingerprint')
        self.metadata['embedding_revision'] = None
        self.metadata.pop('encoder')
        write_json(self.paths['metadata'], self.metadata)
        self.assertFalse(self.export(prepare_only=True)['deployable'])
        meta = json.loads((self.bundle / 'meta.json').read_text())
        self.assertIsNone(meta['python'])
        self.assertIsNone(meta['embedding_revision'])
        with self.assertRaises(ValueError):
            validate_bundle(self.bundle, require_ready=True)

    def test_current_cached_revision_is_not_proof_of_legacy_generation(self):
        """등록 때 refs/main을 채웠어도 원래 생성 리비전이 불명이면 승인을 막는다."""
        self.metadata['embedding_revision_source'] = 'cached_main_at_registration; original_training_revision_unknown'
        write_json(self.paths['metadata'], self.metadata)
        self.assertFalse(self.export(prepare_only=True)['deployable'])

    def test_missing_generation_record_never_verifies_current_settings(self):
        """현재 설정에 커밋이 있어도 원래 벡터 생성 기록이 없으면 승격하지 않는다."""
        self.metadata['cache_generation_verified'] = False
        write_json(self.paths['metadata'], self.metadata)
        self.assertFalse(self.export(prepare_only=True)['deployable'])

    def test_training_checks_cache_provenance_before_fitting(self):
        """캐시 생성 기록과 다른 커밋으로 학습하려 하면 fit 호출 전에 실패한다."""
        from ml_pipeline.pipelines.cache_building.nodes import record_cache_provenance
        from ml_pipeline.pipelines.verifier_training.nodes import train_cache_verifier
        cache, vectors = pd.read_parquet(self.paths['cache']), np.load(self.paths['vectors'])
        config = {'model_name': 'test-fixture', 'revision': 'a' * 40, 'max_seq_length': 32}
        provenance = record_cache_provenance(cache, vectors, config)
        wrong = {**config, 'revision': 'b' * 40}
        with patch.object(lgb.LGBMClassifier, 'fit', side_effect=AssertionError('fit prohibited')), self.assertRaisesRegex(ValueError, '캐시 생성 기록'):
            train_cache_verifier(pd.DataFrame(), {}, wrong, cache, vectors, provenance)

    def test_missing_old_cache_provenance_is_read_as_unknown(self):
        """예전 프로젝트에 생성 기록이 없어도 연구 학습을 위한 데이터 읽기는 가능하다."""
        from ml_pipeline.datasets import CacheProvenanceDataset
        dataset = CacheProvenanceDataset(str(self.root / 'missing-provenance.json'))
        self.assertEqual(dataset.load(), {})
        dataset.save({'embedding_revision': 'a' * 40})
        self.assertEqual(dataset.load()['embedding_revision'], 'a' * 40)

    def test_partial_local_handoff_preserves_registry_and_quality_defaults(self):
        """로컬에 API 주소만 적어도 등록 모델·품질 기준·샘플 개수를 잃지 않는다."""
        from kedro.config import OmegaConfigLoader
        from ml_pipeline.editor import Editor
        from ml_pipeline.settings import CONFIG_LOADER_ARGS
        project = self.root / 'configuration-test'
        base, local = project / 'conf/base', project / 'conf/local'
        base.mkdir(parents=True); local.mkdir()
        defaults = yaml.safe_load((Path(__file__).parents[1] / 'conf/base/parameters_mlops.yml').read_text())
        (base / 'parameters_mlops.yml').write_text(yaml.safe_dump(defaults))
        (local / 'parameters_handoff.yml').write_text('mlops:\n  handoff:\n    backend:\n      base_url: http://confirmed-backend\n')
        for loader in (OmegaConfigLoader(str(project / 'conf'), **CONFIG_LOADER_ARGS), Editor(project).configuration()):
            result = loader['parameters']['mlops']
            self.assertEqual(result['registered_model'], 'shi-semantic-cache')
            self.assertEqual(result['promotion']['min_test_precision'], .95)
            self.assertEqual(result['handoff']['samples']['count'], 10)
            self.assertEqual(result['handoff']['backend']['base_url'], 'http://confirmed-backend')

    def test_file_tampering_and_cache_reordering_are_detected(self):
        """벡터 행이 뒤바뀌거나 모델 파일이 손상되면 다음 서버로 전달하지 않는다."""
        self.export()
        path = self.bundle / FILES['vectors']
        vectors = np.load(path).copy()[::-1]
        np.save(path, vectors)
        with self.assertRaisesRegex(ValueError, '파일 내용'):
            validate_bundle(self.bundle)
        # 파일 해시만 다시 써도 학습 때 기록한 내용/행순서 지문은 여전히 다르다.
        from ml_pipeline.tracking import file_hash
        meta_path = self.bundle / 'meta.json'
        meta = json.loads(meta_path.read_text()); meta['sha256'][FILES['vectors']] = file_hash(path)
        write_json(meta_path, meta)
        with self.assertRaisesRegex(ValueError, '캐시 내용'):
            validate_bundle(self.bundle)

    def test_wrong_candidate_threshold_and_environment_are_rejected(self):
        """학습 유사도와 다른 기준으로 포장하거나 패키지 버전이 다르면 거절한다."""
        self.thresholds['candidate_similarity'] = .7
        with self.assertRaisesRegex(ValueError, '후보 유사도'):
            self.export()
        self.thresholds['candidate_similarity'] = .8
        self.export()
        actual = environment_snapshot(); actual['libraries']['lightgbm'] = '0.0.0'
        with patch('ml_pipeline.handoff.environment_snapshot', return_value=actual), self.assertRaisesRegex(ValueError, 'lightgbm'):
            validate_bundle(self.bundle, check_environment=True)

    def test_sample_ids_count_expected_scores_and_missing_answers(self):
        """기대값이 없거나 다르면 통과시키지 않는다. 검증 결과에는 원문을 담지 않는다."""
        self.export(); samples, expected = self.samples()
        with patch.object(embedding, '_get_encoder', return_value=TestEncoder()):
            self.assertTrue(validate_samples(self.bundle, samples, expected)['passed'])
            answers = json.loads(expected.read_text()); answers['1']['hit'] = False
            write_json(expected, answers)
            result = validate_samples(self.bundle, samples, expected)
            self.assertEqual(result['mismatches'], [{'id': '1', 'field': 'hit'}])
            self.assertNotIn('배송 문의', json.dumps(result, ensure_ascii=False))
            answers.pop('1'); write_json(expected, answers)
            with self.assertRaises(ValueError):
                validate_samples(self.bundle, samples, expected)
        with self.assertRaises(ValueError):
            validate_samples(self.bundle, self.root/'missing.csv', self.root/'missing.json')

    def test_degraded_scores_and_demo_cannot_deploy(self):
        """구조가 맞아도 정밀도 94.99%나 가상 자료 점수는 운영 승인의 근거가 아니다."""
        self.metrics['lightgbm']['precision'] = .94999
        self.assertFalse(self.export()['deployable'])
        with self.assertRaises(ValueError):
            validate_bundle(self.bundle, require_ready=True)
        self.bundle = self.root / 'demo-delivery'
        self.metrics['lightgbm']['precision'] = 1.
        self.metrics['is_demo_data'] = True
        self.assertFalse(self.export()['deployable'])

    def test_reload_dry_run_and_unconfirmed_contract_never_call_network(self):
        """규격 대기 중에는 계획만 출력하고 서버 호출을 하지 않는다."""
        self.export()
        with patch('ml_pipeline.backend_link.json_request', side_effect=AssertionError('network prohibited')):
            result = reload_backend(self.bundle, self.config)
            self.assertTrue(result['dry_run'])
            self.assertTrue(result['blocked_by'])
            with self.assertRaises(ValueError):
                reload_backend(self.bundle, self.config, execute=True)

    def test_reload_requires_samples_then_polls_exact_version_without_leaking_token(self):
        """공식 기대값 통과 후에만 한 번 POST한다. old 버전을 새 버전으로 오인하지 않는다."""
        self.export(); samples, expected = self.samples()
        config = copy.deepcopy(self.config)
        config['backend'].update(contract_confirmed=True, base_url='http://test-backend', reload_body={'version': '12'})
        responses = [{'model_version': '11'}, {'status':'reloaded','model_version':'12','previous_version':'11'}, {'status':'ready'}, {'model_version':'11'}, {'status':'ready'}, {'model_version':'12','bundle_version':'test-v1'}]
        with patch.dict(os.environ, {'MODEL_ADMIN_TOKEN': 'secret-test-token'}), patch.object(embedding, '_get_encoder', return_value=TestEncoder()), patch('ml_pipeline.backend_link.time.sleep'), patch('ml_pipeline.backend_link.json_request', side_effect=responses) as request:
            result = reload_backend(self.bundle, config, samples, expected, execute=True)
            self.assertTrue(result['verified'])
            self.assertEqual(result['previous_version'], '11')
            self.assertEqual(sum(call.args[1:] == ('POST',) for call in request.call_args_list), 1)
            self.assertNotIn('secret-test-token', json.dumps(result))
            self.assertEqual(request.call_args_list[1].kwargs['headers']['Authorization'], 'Bearer secret-test-token')
        answers = json.loads(expected.read_text()); answers['1']['hit'] = False; write_json(expected, answers)
        with patch.dict(os.environ, {'MODEL_ADMIN_TOKEN': 'token'}), patch.object(embedding, '_get_encoder', return_value=TestEncoder()), patch('ml_pipeline.backend_link.json_request') as request:
            with self.assertRaisesRegex(ValueError, '기대 결과'):
                reload_backend(self.bundle, config, samples, expected, execute=True)
            request.assert_not_called()

    def test_threshold_overrides_require_finite_probability(self):
        """환경변수 기준값이 있으면 우선하며 NaN·범위 밖 숫자는 거절한다."""
        for raw in ['nan', 'inf', '-.1', '1.1']:
            with patch.dict(os.environ, {'MODEL_THRESHOLD': raw}), self.assertRaises(ValueError):
                threshold_override('MODEL_THRESHOLD', .5)
        with patch.dict(os.environ, {'MODEL_THRESHOLD': '.7'}):
            self.assertEqual(threshold_override('MODEL_THRESHOLD', .5), .7)


class TinyBundle:
    """서비스 교체 동시성만 검사하는 단순 모델. 실제 임베딩 대신 고정 결과를 돌려준다."""

    def __init__(self):
        """상태 조회에 필요한 기본 기준만 준비한다."""
        self.threshold = .7
        self.metadata = {'candidate_similarity': .8}

    def predict(self, *args):
        """한 문의당 같은 시험 결과를 반환한다."""
        return pd.DataFrame([{'accepted': True, 'similarity': 1., 'probability': 1., 'template': '시험 답변',
                              'requires_human_review': True} for _ in range(len(args[-1]))])


class TestAtomicService(unittest.TestCase):
    """모델 교체와 인증을 검사한다. 새 모델 실패가 기존 서비스를 망가뜨리면 안 된다."""

    def setUp(self):
        """이전 버전이 이미 준비된 임시 로컬 서비스를 만든다."""
        temp = tempfile.TemporaryDirectory(prefix='shi-reload-test-'); self.addCleanup(temp.cleanup)
        self.service = ModelService('', Path(temp.name) / 'monitor.sqlite', 'local', 'old-dir')
        self.old = TinyBundle()
        self.service.model = self.old
        self.service.version = self.service.bundle_version = 'v1'

    def test_failed_or_wrong_version_reload_preserves_previous_state(self):
        """읽기 실패·예상 버전 불일치 둘 다 기존 모델/버전/위치를 보존해야 한다."""
        for preparation in [ValueError('bad model'), (TinyBundle(), 'v2', 'v2', None)]:
            options = {'side_effect': preparation} if isinstance(preparation, Exception) else {'return_value': preparation}
            with patch.object(self.service, 'prepare', **options):
                self.assertFalse(self.service.load(model_dir='new-dir', expected_version='v3'))
            self.assertIs(self.service.model, self.old)
            self.assertEqual(self.service.version, 'v1')
            self.assertEqual(self.service.model_dir, 'old-dir')
            self.assertTrue(self.service.describe()['ready'])

    def test_predictions_keep_old_version_while_new_bundle_is_loading(self):
        """새 모델을 느리게 읽는 동안에도 기존 모델로 예측할 수 있어야 한다."""
        entered, finish = threading.Event(), threading.Event()
        new = TinyBundle()
        def prepare(*args):
            entered.set(); finish.wait(5)
            return new, 'v2', 'v2', None
        with patch.object(self.service, 'prepare', side_effect=prepare):
            worker = threading.Thread(target=self.service.load, kwargs={'model_dir': 'new-dir'})
            worker.start()
            try:
                self.assertTrue(entered.wait(2))
                result = self.service.predict([Query(text='배송 문의', category='식품')])
                self.assertEqual(result['model_version'], 'v1')
                self.assertTrue(self.service.describe()['reloading'])
            finally:
                finish.set(); worker.join(5)
        self.assertIs(self.service.model, new)
        self.assertEqual(self.service.version, 'v2')

    def test_reload_api_auth_readiness_and_failure_keep_old_model(self):
        """관리자 토큰을 검사하고 실패해도 readyz와 기존 버전을 유지한다."""
        with patch.dict(os.environ, {'MODEL_ADMIN_TOKEN': 'test-admin-token'}), patch.object(self.service, 'prepare', return_value=(self.old, 'v1', 'v1', None)) as prepare, TestClient(create_app(self.service)) as client:
            self.assertEqual(client.get('/readyz').status_code, 200)
            self.assertEqual(client.get('/api/model').json()['model_version'], 'v1')
            prepare.reset_mock()
            self.assertEqual(client.post('/admin/reload', json={}).status_code, 401)
            prepare.assert_not_called()
            prepare.side_effect = ValueError('invalid new bundle')
            response = client.post('/admin/reload', json={'model_dir': 'new-dir'}, headers={'Authorization': 'Bearer test-admin-token'})
            self.assertEqual(response.status_code, 422)
            self.assertEqual(client.get('/readyz').status_code, 200)
            self.assertEqual(client.get('/api/model').json()['model_version'], 'v1')


if __name__ == '__main__':
    unittest.main()
