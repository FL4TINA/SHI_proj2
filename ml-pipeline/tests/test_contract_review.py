"""백엔드 검토의견의 경계 조건을 검사한다. 실제 고객 자료/서버를 사용하지 않는다."""
import copy
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch
import zipfile

from fastapi.testclient import TestClient
import pandas as pd

from ml_pipeline import embedding
from ml_pipeline.handoff import FILES, export_bundle, validate_bundle, write_json
from ml_pipeline.mlops.registry import quality_gate
from ml_pipeline.serving import ModelService, create_app
from semcache_core import load_model
from scripts.package_core import package
from tests.test_handoff import TinyBundle
from tests.test_model_pipeline import TestEncoder


class TestReviewContract(unittest.TestCase):
    """규격 2의 누락·불일치·잘못된 교체를 거절하는지 확인한다."""

    def setUp(self):
        """작은 LightGBM fixture만 사용한다. 실제 모델 폴더는 열지 않는다."""
        from tests.test_handoff import TestHandoff
        self.fixture = TestHandoff(methodName='runTest')
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)

    def test_prepare_only_cannot_be_served_or_promoted_without_official_samples(self):
        """공식 검증이 없는 준비용 파일을 운영 가능으로 잘못 표시하지 않는다."""
        result = self.fixture.export(prepare_only=True)
        self.assertFalse(result['deployable'])
        with self.assertRaises(ValueError):
            validate_bundle(self.fixture.bundle, require_ready=True)
        with self.assertRaises(ValueError):
            load_model(self.fixture.bundle)
        with self.assertRaises(ValueError):
            export_bundle(self.fixture.paths, self.fixture.thresholds, self.fixture.metrics, self.fixture.policy,
                          self.fixture.root/'official', 'v2', require_samples=True)

    def test_thresholds_have_one_source_and_cache_contains_backend_columns(self):
        """필터/판정 기준은 한 파일, 캐시에는 실제 군집 번호와 두 답장 틀이 있어야 한다."""
        self.fixture.export()
        folder=self.fixture.bundle
        meta=json.loads((folder/'meta.json').read_text())
        self.assertNotIn('thresholds',meta)
        self.assertNotIn('default_threshold',meta)
        self.assertNotIn('similarity_threshold',meta)
        self.assertNotIn('threshold',meta['test_metrics']['lightgbm'])
        self.assertEqual(meta['metrics']['evaluated_on'],'validation')
        self.assertEqual(meta['metrics']['all']['coverage'],1.)
        cache=pd.read_parquet(folder/FILES['cache'])
        self.assertTrue({'cluster_id','intent','rep_question','template_1','template_2','purity','consistency'}.issubset(cache))
        self.assertEqual(cache['cluster_id'].tolist(),[10,20])
        self.assertFalse((folder/'verifier_lgbm.pkl').exists())

    def test_null_filter_scores_queries_that_similarity_gate_would_drop(self):
        """코사인 0인 문의도 필터 null이면 모델이 판단한다. 필터 조건을 추론에서 되살리지 않는다."""
        self.fixture.metadata['candidate_similarity']=None
        self.fixture.thresholds['candidate_similarity']=None
        write_json(self.fixture.paths['metadata'],self.fixture.metadata)
        self.fixture.export()
        with patch.object(embedding,'_get_encoder',return_value=TestEncoder()):
            model=load_model(self.fixture.bundle)
            output=model.predict(pd.DataFrame([{'text':'결제 문의','category':'식품'}]))
        self.assertTrue(output.iloc[0]['hit'])
        self.assertEqual(output.iloc[0]['similarity'],0.)

    def test_core_version_or_code_change_prevents_loading(self):
        """동일한 모델 파일이어도 학습/서비스 코드가 다르면 판정기를 만들지 않는다."""
        self.fixture.export()
        path=self.fixture.bundle/'meta.json';original=json.loads(path.read_text())
        for key,value in (('core_version','9.9.9'),('core_sha256','f'*64)):
            write_json(path,{**original,key:value})
            with self.assertRaisesRegex(ValueError,'semcache_core'):
                validate_bundle(self.fixture.bundle)

    def test_official_validation_files_are_hashed(self):
        """Export 뒤 기대값을 바꾸면 준비/서비스 검사에서 거절한다."""
        self.fixture.export()
        path=self.fixture.bundle/'validation/expected.json'
        write_json(path,{})
        with self.assertRaisesRegex(ValueError,'공식 검증 파일'):
            validate_bundle(self.fixture.bundle)

    def test_quality_contract_and_coverage_comparison_must_pass(self):
        """정밀도만 높아도 합의가 없거나 처리 비율이 허용량보다 줄면 승인하지 않는다."""
        validation={'val_precision':.96,'val_hits':300,'val_hit_rate':.2}
        policy={**self.fixture.policy,'quality_policy_confirmed':True,'min_val_precision':.95,
                'min_val_hits':200,'max_validation_coverage_drop':.01}
        self.assertTrue(quality_gate(self.fixture.metrics,policy,validation,.205)['passed'])
        self.assertFalse(quality_gate(self.fixture.metrics,policy,validation,.25)['passed'])
        self.assertFalse(quality_gate(self.fixture.metrics,{**policy,'quality_policy_confirmed':False},validation)['passed'])
        self.assertFalse(quality_gate(self.fixture.metrics,policy,{**validation,'val_hits':199})['passed'])

    def test_same_embedding_settings_reuse_one_object(self):
        """같은 revision은 BGE를 재사용한다. 다른 revision도 옛 객체를 갑자기 비우지 않는다."""
        settings={'source_mode':'download','model_name':'test-model','revision':'a'*40,'device':'cpu','max_seq_length':32}
        # 객체 재사용을 검증한다. 다운로드는 별도 검사에서 다루므로 외부 접속을 분리한다.
        with patch.object(embedding, "resolve_source", side_effect=lambda config: (config["model_name"], True)), \
             patch.object(embedding,'_encoder',None), patch.object(embedding,'_encoder_settings',None), \
             patch('sentence_transformers.SentenceTransformer',side_effect=lambda *a,**kw:TestEncoder()) as factory:
            old=embedding._get_encoder(settings)
            self.assertIs(old,embedding._get_encoder(dict(settings)))
            self.assertEqual(factory.call_count,1)
            new=embedding._get_encoder({**settings,'revision':'b'*40})
            self.assertIsNot(old,new)
            self.assertEqual(old.get_sentence_embedding_dimension(),6)

    def test_reload_uses_numeric_version_and_bearer_with_contract_responses(self):
        """명시한 Registry 번호를 읽고 200 응답을 계약 형식으로 돌려준다."""
        service=ModelService('models:/shi-semantic-cache@champion',self.fixture.root/'api.sqlite')
        service.model=TinyBundle();service.version=service.bundle_version='11'
        with patch.dict(os.environ,{'MODEL_ADMIN_TOKEN':'unit-admin'}), \
             patch.object(service,'prepare',return_value=(TinyBundle(),'12','run-new',None)) as prepare, TestClient(create_app(service)) as client:
            self.assertEqual(client.post('/admin/reload',json={'version':'12'}).status_code,401)
            response=client.post('/admin/reload',json={'version':'12'},headers={'Authorization':'Bearer unit-admin'})
            self.assertEqual(response.status_code,200,response.text)
            self.assertEqual(response.json()['status'],'reloaded')
            self.assertEqual(response.json()['model_version'],'12')
            self.assertEqual(response.json()['previous_version'],'11')
            self.assertEqual(prepare.call_args.args,('mlflow','models:/shi-semantic-cache/12'))
            info=client.get('/api/model').json()
            self.assertEqual(info['model_version'],'12')
            self.assertEqual(info['bundle_version'],'run-new')
            self.assertIsNotNone(info['loaded_at'])
            for key in ('model_name','embedding_revision','core_version','verifier'):
                self.assertIn(key,info)

    def test_concurrent_reload_is_409_and_old_model_remains_ready(self):
        """느린 교체 중 두 번째 관리자 요청은 409이며 이전 모델로 ready=200을 유지한다."""
        service=ModelService('models:/shi-semantic-cache@champion',self.fixture.root/'busy.sqlite')
        service.model=TinyBundle();service.version=service.bundle_version='11'
        entered,finish=threading.Event(),threading.Event()
        def prepare(*args):
            entered.set();finish.wait(5)
            return TinyBundle(),'12','run-new',None
        with patch.dict(os.environ,{'MODEL_ADMIN_TOKEN':'unit-admin'}), TestClient(create_app(service)) as client, patch.object(service,'prepare',side_effect=prepare):
            worker=threading.Thread(target=service.load,kwargs={'version':'12'});worker.start()
            try:
                self.assertTrue(entered.wait(2))
                self.assertEqual(client.get('/readyz').status_code,200)
                response=client.post('/admin/reload',json={'version':'13'},headers={'Authorization':'Bearer unit-admin'})
                self.assertEqual(response.status_code,409)
                self.assertEqual(service.version,'11')
            finally:finish.set();worker.join(5)

    def test_initial_loading_is_503_and_database_failure_is_503(self):
        """최초 로딩 중에는 503, 준비 후에는 200, DB 실패면 다시 503이다."""
        import time
        service=ModelService('',self.fixture.root/'initial.sqlite','local','fixture')
        entered,finish=threading.Event(),threading.Event()
        def prepare(*args):
            entered.set();finish.wait(5)
            return TinyBundle(),'12','fixture',None
        with patch.object(service,'prepare',side_effect=prepare), TestClient(create_app(service)) as client:
            try:
                self.assertTrue(entered.wait(2))
                self.assertEqual(client.get('/readyz').status_code,503)
                finish.set()
                deadline=time.monotonic()+3
                while client.get('/readyz').status_code!=200 and time.monotonic()<deadline:time.sleep(.01)
                self.assertEqual(client.get('/readyz').json(),{'status':'ready'})
                with patch.object(service.monitor,'connect',side_effect=OSError('database unavailable')):
                    self.assertEqual(client.get('/readyz').status_code,503)
            finally:finish.set()

    def test_wheel_runs_without_pipeline_kedro_or_mlflow_imports(self):
        """실제 wheel을 풀어 별도 Python 프로세스에서 백엔드 판정을 실행한다."""
        self.fixture.export()
        with tempfile.TemporaryDirectory() as temporary:
            directory=Path(temporary)
            wheels=package(Path(__file__).parents[1],directory)
            target=directory/'installed';target.mkdir()
            with zipfile.ZipFile(wheels[-1]) as wheel:
                self.assertFalse(any('ml_pipeline/' in name for name in wheel.namelist()))
                wheel.extractall(target)
            script='''import sys
import pandas as pd
import numpy as np
from semcache_core import load_model, embedding
class Encoder:
    def encode(self,texts,**kwargs):
        result=np.zeros((len(texts),6),np.float32)
        for i,text in enumerate(texts):result[i,0 if '배송' in text else 1]=1
        return result
embedding._get_encoder=lambda config: Encoder()
model=load_model(sys.argv[1])
result=model.predict(pd.DataFrame([{'text':'배송 문의','category':'식품'}]))
assert result.iloc[0]['hit'] and result.iloc[0]['cluster_id']==10
assert not any(name in sys.modules for name in ('ml_pipeline','kedro','mlflow'))
print('standalone core OK')
'''
            result=subprocess.run([sys.executable,'-c',script,str(self.fixture.bundle)],cwd=directory,
                                  env={**os.environ,'PYTHONPATH':str(target)},capture_output=True,text=True,timeout=60)
            self.assertEqual(result.returncode,0,result.stderr)
            self.assertIn('standalone core OK',result.stdout)


if __name__=='__main__':unittest.main()
