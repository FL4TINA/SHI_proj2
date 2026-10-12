"""웹 작업실의 실제 예약·학습 격리·자료 업로드를 확인한다.
가짜 점수를 반환하지 않고 작은 실제 LightGBM 학습과 평가를 실행한다."""
from contextlib import redirect_stdout, redirect_stderr
from datetime import datetime, timezone, timedelta
import io
import json
import os
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pandas as pd
import yaml

from ml_pipeline import embedding
from ml_pipeline.datasets import ParquetBatchDataset
from ml_pipeline.editor import atomic_json, clock, register_editor
from ml_pipeline.experiment_worker import ExperimentWorker, run_job
from ml_pipeline.workbench import Workbench
from tests.test_model_pipeline import fixture_qa, TestEncoder
from tests.comparison_fixture import small_comparison_settings


class TestWorkbench(unittest.TestCase):
    """처음 받은 사람이 겪는 자료 없는 상태와 실제 실험 실행을 검사한다."""

    def setUp(self):
        """각 테스트마다 임시 프로젝트를 만들어 실제 사용자 결과와 분리한다."""
        self.temporary = tempfile.TemporaryDirectory(prefix="shi-workbench-")
        self.addCleanup(self.temporary.cleanup)
        self.project = Path(self.temporary.name)
        self.original = Path(__file__).resolve().parents[1]
        for folder in ("src", "conf/base"):
            shutil.copytree(self.original / folder, self.project / folder, ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copy2(self.original / "pyproject.toml", self.project / "pyproject.toml")
        (self.project / "conf/local").mkdir()
        from ml_pipeline.bootstrap import initialize
        initialize(self.project / "data")
        # 기존 실제 학습 테스트는 명시적 다운로드 선택이 저장된 설정으로 시작한다.
        # 준비 함수와 BGE는 테스트 대역으로 바꿔 인터넷/큰 가중치를 사용하지 않는다.
        model_path = self.project / "conf/base/parameters_model.yml"
        parameters = yaml.safe_load(model_path.read_text())
        parameters["embedding"]["source_mode"] = "download"
        model_path.write_text(yaml.safe_dump(parameters))
        from ml_pipeline.web.embedding_models import prepare_assets
        self.real_prepare_assets = prepare_assets
        preparer = patch("ml_pipeline.web.embedding_models.prepare_assets", side_effect=lambda config: config)
        preparer.start(); self.addCleanup(preparer.stop)
        self.bench = Workbench(self.project)
        self.env = patch.dict(os.environ, {"ML_PIPELINE_TRACKING": "0", "DO_NOT_TRACK": "1", "MLFLOW_DISABLE_AGENT_HINT": "1"})
        self.env.start(); self.addCleanup(self.env.stop)
        self.cwd = Path.cwd(); self.addCleanup(self.restore)

    def restore(self):
        """기존 프로젝트 위치/등록을 복원하여 다른 테스트에 영향을 주지 않는다."""
        os.chdir(self.cwd)
        from kedro.framework.startup import bootstrap_project
        bootstrap_project(self.original)

    def ready(self):
        """HTTP 서버와 별도 실행기가 공유하는 생존 신호를 만든다."""
        worker = {"id": "1" * 32, "device": "cpu", "ready": True, "updated": clock(), "host": "test", "capabilities": ["fast_training", "architecture_comparison", "seven_model_comparison", "model_specific_settings", "model_selection", "composite_candidates", "composite_structures", "qa_20261008", "embedding_sources", "preprocessing_rules", "parameter_sweep", "full"]}
        atomic_json(self.bench.jobs / "workers" / (worker["id"] + ".json"), worker)
        return worker

    def baseline(self):
        """작은 문의 자료로 실제 캐시·특징·LightGBM·평가를 먼저 만들어 빠른 비교를 준비한다."""
        from kedro.framework.startup import bootstrap_project
        from kedro.framework.session import KedroSession
        ParquetBatchDataset(str(self.project / "data/03_primary/shop_qa_clean.parquet"), clean=True).save(iter([fixture_qa()]))
        path = self.project / "conf/base/parameters_model.yml"
        params = yaml.safe_load(path.read_text())
        params["model_data"].update(n_build=60, n_train=120)
        params["embedding"].update(model_name="test-fixture", device="cpu", batch_size=16)
        params["cache"].update(pca_dim=2, n_tune=60, eps_grid=[.1], min_samples_grid=[3], min_purity=.5)
        params["verifier"].update(n_estimators=30, early_stopping_rounds=5, min_child_samples=2, num_leaves=7, target_precision=.5, min_val_hits=1)
        path.write_text(yaml.safe_dump(params))
        os.chdir(self.project);bootstrap_project(self.project)
        with patch.object(embedding, "_get_encoder", return_value=TestEncoder()), redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            with KedroSession.create(project_path=self.project) as session:
                session.run(pipeline_names=["model_training"])

    def test_saved_preprocessing_output_can_download_and_train_after_raw_is_removed(self):
        """저장된 Parquet만 있으면 전처리한 원천 폴더를 지워도 모델 학습·다운로드가 된다."""
        identifier="d"*32;folder=self.bench.editor.jobs/identifier
        raw=self.project/"data/01_raw/shop";raw.mkdir(parents=True,exist_ok=True);(raw/"train.csv").write_text("old source")
        ParquetBatchDataset(str(folder/"03_primary/shop_qa_clean.parquet"),clean=True).save(iter([fixture_qa()]))
        atomic_json(folder/"job.json",{"id":identifier,"status":"completed","created":clock(),"name":"QA A","config":self.bench.editor.config()})
        shutil.rmtree(raw);self.ready()
        app=FastAPI();register_editor(app,self.project,enabled=True)
        with TestClient(app) as client:
            response=client.get("/editor/api/workbench/source",params={"identifier":"prepared-"+identifier})
            self.assertEqual(response.status_code,200,response.text);self.assertEqual(response.json()["rows"],780)
            self.assertIn("shop_qa_clean.parquet",response.json()["path"])
            download=client.get(response.json()["download_url"]);self.assertEqual(download.status_code,200);self.assertEqual(download.content[:4],b"PAR1")
        model_path=self.project/"conf/base/parameters_model.yml";parameters=yaml.safe_load(model_path.read_text())
        parameters["model_data"].update(n_build=60,n_train=120);parameters["cache"].update(pca_dim=2,n_tune=60,eps_grid=[.1],min_samples_grid=[3],min_purity=.5)
        parameters["verifier"].update(n_estimators=30,early_stopping_rounds=5,min_child_samples=2,num_leaves=7,target_precision=.5,min_val_hits=1)
        model_path.write_text(yaml.safe_dump(parameters));small_comparison_settings(self.project)
        job=self.bench.enqueue({"mode":"full","source":"prepared-"+identifier,"selected_models":["lightgbm_base"],"embedding_choice":{"mode":"download"}})
        self.assertNotIn("full",job["pipelines"]);self.assertEqual(job["pipelines"],["model_training","research"])
        with patch.object(embedding,"_get_encoder",return_value=TestEncoder()),redirect_stdout(io.StringIO()),redirect_stderr(io.StringIO()):run_job(self.project,job["id"])
        self.assertEqual(self.bench.job(job["id"])["status"],"completed");self.assertFalse(raw.exists())

    def test_template_conflicts_are_rejected_before_embedding_preparation_or_queue(self):
        sample=self.bench.demo();self.ready()
        path=self.project/"data/01_raw/template_fixes.csv";path.parent.mkdir(parents=True,exist_ok=True)
        pd.DataFrame({"원문":["{크기}에요"]*2,"수정":["{크기}입니다.","{크기}예요."]}).to_csv(path,index=False,encoding="utf-8-sig")
        with patch("ml_pipeline.web.workbench.choose_model",side_effect=AssertionError("교정 검수 전에 임베딩 모델을 준비하면 안 된다")):
            with self.assertRaisesRegex(ValueError,"template_fixes.csv"):
                self.bench.enqueue({"mode":"full","source":sample["id"]})
        self.assertEqual(list(self.bench.jobs.glob("*/job.json")),[])

    def test_missing_worker_device_is_not_reported_as_an_old_qa_worker(self):
        """CPU만 켜진 상태의 GPU 요청과 실제 구형 실행기를 구별하며 잘못 예약하지 않는다."""
        sample=self.bench.demo();worker=self.ready()
        before=set(self.bench.jobs.glob("*/job.json"))
        with self.assertRaisesRegex(ValueError,"GPU 실행기가 연결되지.*현재 연결: CPU.*-Gpu"):
            self.bench.enqueue({"mode":"full","source":sample["id"],"device":"cuda"})
        self.assertEqual(set(self.bench.jobs.glob("*/job.json")),before)
        worker["ready"]=False;atomic_json(self.bench.jobs/"workers"/(worker["id"]+".json"),worker)
        with self.assertRaisesRegex(ValueError,"학습 실행기가 연결되지"):
            self.bench.enqueue({"mode":"full","source":sample["id"],"device":"cpu"})
        worker["ready"]=True;worker["capabilities"].remove("qa_20261008")
        atomic_json(self.bench.jobs/"workers"/(worker["id"]+".json"),worker)
        with self.assertRaisesRegex(ValueError,"QA번호·11개 특징"):
            self.bench.enqueue({"mode":"full","source":sample["id"],"device":"cpu"})
        worker["capabilities"].append("qa_20261008");worker["device"]="cuda"
        atomic_json(self.bench.jobs/"workers"/(worker["id"]+".json"),worker)
        with self.assertRaisesRegex(ValueError,"CPU 실행기가 연결되지.*현재 연결: GPU"):
            self.bench.enqueue({"mode":"full","source":sample["id"],"device":"cpu"})
        self.assertEqual(self.bench.enqueue({"mode":"full","source":sample["id"],"device":"auto"})["device"],"cuda")

    def test_setting_sources_are_exclusive_and_ablation_is_independent(self):
        """같은 기본값에서 추가 실험만 켜거나, 직접 설정만 바꾼 최종 YAML을 확인한다."""
        self.baseline();self.ready()
        def resolved(payload):
            job=self.bench.enqueue(payload)
            return job,yaml.safe_load((self.bench.job_path(job["id"])/"conf/base/parameters.yml").read_text())
        for profile,ablation in [("quick",True),("report",False)]:
            with self.subTest(profile=profile,ablation=ablation):
                job,params=resolved({"mode":"compare","selected_models":["lightgbm_base"],"settings_mode":"preset","comparison_profile":profile,"run_ablation":ablation})
                self.assertEqual(params["comparison"]["run_ablation"],ablation)
                self.assertEqual(params["comparison_random_forest"]["n_estimators"],100 if profile=="quick" else 300)
                self.assertEqual(job["resolved_run_ablation"],ablation)
                if ablation:self.assertIn("lightgbm_tuned",job["effective_models"])
        job,params=resolved({"mode":"compare","selected_models":["random_forest"],"settings_mode":"custom","run_ablation":False,"model_settings":{"random_forest":{"n_estimators":17}}})
        self.assertEqual(params["comparison_random_forest"]["n_estimators"],17)
        self.assertEqual(job["resolved_model_settings"]["random_forest"]["n_estimators"],17)
        with patch.object(embedding,"_get_encoder",side_effect=AssertionError("저장된 후보 비교는 BGE를 다시 호출하지 않는다")),redirect_stdout(io.StringIO()),redirect_stderr(io.StringIO()):
            run_job(self.project,job["id"])
        self.assertEqual(self.bench.job(job["id"])["status"],"completed")
        import joblib
        models=joblib.load(self.bench.job_path(job["id"])/"06_models/research/comparison_models.pkl")
        self.assertEqual(models["random_forest"].n_estimators,17)
        for bad in [
            {"settings_mode":"preset","model_settings":{"random_forest":{"n_estimators":17}}},
            {"settings_mode":"preset","settings":{"n_estimators":17}},
            {"settings_mode":"custom","comparison_profile":"quick"},
            {"settings_mode":"unknown"},{"run_ablation":1},
            {"mode":"fast","run_ablation":True}]:
            with self.subTest(bad=bad),self.assertRaises(ValueError):
                self.bench.validate({"mode":"compare",**bad})

    def test_latest_parquet_is_selectable_and_snapshot_preserves_labels(self):
        """첨부 규격 자료를 재전처리하지 않고 새 실험의 입력으로 연결한다."""
        path=self.project/'data/01_raw/prepared/shop_qa.parquet'
        ParquetBatchDataset(str(path),clean=True).save(iter([fixture_qa()]))
        self.ready()
        self.assertIn('latest_qa',{item['id'] for item in self.bench.datasets()})
        job=self.bench.enqueue({'mode':'full','source':'latest_qa','selected_models':['lightgbm_base']})
        folder=self.bench.job_path(job['id'])
        catalog=yaml.safe_load((folder/'conf/base/catalog.yml').read_text())
        parameters=yaml.safe_load((folder/'conf/base/parameters.yml').read_text())
        self.assertEqual((self.project / catalog['shop_qa_clean']['filepath']).resolve(),path.resolve())
        self.assertEqual(parameters['data_processing']['input_format'],'qa_parquet')
        self.assertEqual(job['pipelines'],['model_training','research'])
        self.assertEqual(json.loads((folder/'job.json').read_text())['status'],'queued_embedding_source')

    def test_missing_embedding_requires_choice_before_job_creation(self):
        """cache_only를 지정한 경우에는 누락 모델을 자동 다운로드하지 않는다."""
        path=self.project/'conf/base/parameters_model.yml'
        params=yaml.safe_load(path.read_text());params['embedding']['source_mode']='cache_only'
        params['embedding']['model_name']='missing-unit-test-model'
        path.write_text(yaml.safe_dump(params))
        sample=self.bench.demo();self.ready()
        with patch('semcache_core.model_assets.cached_snapshot', return_value=None), patch('ml_pipeline.web.embedding_models.cached_snapshot', return_value=None):
            with self.assertRaisesRegex(ValueError,'모델 폴더에 넣기'):
                self.bench.enqueue({'mode':'full','source':sample['id']})
            self.assertEqual(list(self.bench.jobs.glob('*/job.json')),[])
            job=self.bench.enqueue({'mode':'full','source':sample['id'],'embedding_choice':{'mode':'download'}})
        folder=self.bench.job_path(job['id'])
        config=yaml.safe_load((folder/'conf/base/parameters.yml').read_text())
        self.assertEqual(config['embedding']['source_mode'],'download')
        self.assertEqual(job['request']['embedding_choice'],{'mode':'download'})
        self.assertEqual(json.loads((folder/'job.json').read_text())['status'],'queued_preprocessing_rules')
        self.assertEqual(ExperimentWorker(self.project,'cpu').claim().name,job['id'])
        self.bench.cancel(job['id']);self.assertEqual(self.bench.job(job['id'])['status'],'cancelled')

    def test_local_full_training_records_weights_and_preserves_base_configuration(self):
        """파일 폴더 선택 → 실행기 지문 → 실제 Kedro 학습의 모델 기록까지 확인한다."""
        from tests.test_embedding_sources import model_files
        model_files(self.project/'data/06_models/embedding_models/bge-local')
        path=self.project/'conf/base/parameters_model.yml'
        params=yaml.safe_load(path.read_text())
        params['cache'].update(pca_dim=2,n_tune=60,eps_grid=[.1],min_samples_grid=[3],min_purity=.5)
        params['verifier'].update(early_stopping_rounds=5,min_child_samples=2)
        path.write_text(yaml.safe_dump(params));original=path.read_bytes()
        small_comparison_settings(self.project)
        sample=self.bench.demo();self.ready()
        job=self.bench.enqueue({'mode':'full','source':sample['id'],'selected_models':['lightgbm_base'],
            'embedding_choice':{'mode':'local','local_id':'bge-local'},
            'settings':{'n_build':60,'n_train':120,'n_estimators':30,'target_precision':.5}})
        with patch('ml_pipeline.web.embedding_models.prepare_assets',side_effect=self.real_prepare_assets), \
             patch.object(embedding,'_get_encoder',return_value=TestEncoder()), redirect_stdout(io.StringIO()),redirect_stderr(io.StringIO()):
            run_job(self.project,job['id'])
        folder=self.bench.job_path(job['id'])
        metadata=json.loads((folder/'06_models/verifier_metadata.json').read_text())
        self.assertEqual(metadata['embedding_model'],'local/bge-local')
        self.assertIsNone(metadata['embedding_revision'])
        self.assertEqual(len(metadata['encoder']['weights_sha256']),64)
        self.assertTrue(metadata['cache_generation_verified'])
        self.assertEqual(self.bench.job(job['id'])['status'],'completed')
        self.assertEqual(path.read_bytes(),original)

    def test_prepare_failure_is_recorded_before_kedro_starts(self):
        """다운로드 실패 시 전처리/학습을 실행하지 않고 실험 실패로 남긴다."""
        sample=self.bench.demo();self.ready()
        job=self.bench.enqueue({'mode':'full','source':sample['id'],'embedding_choice':{'mode':'download'}})
        with patch('ml_pipeline.web.embedding_models.prepare_assets',side_effect=OSError('모델 다운로드 실패')), \
             patch('kedro.framework.session.KedroSession.create',side_effect=AssertionError('준비 실패 뒤 학습 금지')) as session:
            with self.assertRaisesRegex(OSError,'모델 다운로드 실패'):run_job(self.project,job['id'])
            session.assert_not_called()
        result=self.bench.job(job['id']);self.assertEqual(result['status'],'failed')
        self.assertIn('모델 다운로드 실패',result['error'])

    def test_model_choice_is_exposed_in_web_and_api_errors_are_readable(self):
        """실제 작업실 페이지와 예약 API가 폴더/다운로드 선택을 제공한다."""
        path=self.project/'conf/base/parameters_model.yml'
        params=yaml.safe_load(path.read_text());params['embedding']['source_mode']='cache_only'
        params['embedding']['model_name']='missing-http-model';path.write_text(yaml.safe_dump(params))
        sample=self.bench.demo();self.ready();app=FastAPI();register_editor(app,self.project,enabled=True)
        with TestClient(app) as client:
            page=client.get('/editor/workbench');self.assertEqual(page.status_code,200)
            self.assertIn('내 모델 폴더 사용',page.text);self.assertIn('기본 BGE 자동 준비',page.text)
            info=client.get('/editor/api/workbench/status').json()['embedding']
            self.assertFalse(info['cached']);self.assertEqual(info['folder'],'data/06_models/embedding_models')
            result=client.post('/editor/api/workbench/jobs',json={'mode':'full','source':sample['id']})
            self.assertEqual(result.status_code,400);self.assertIn('모델 폴더에 넣기',result.json()['detail'])

    def test_embedding_choice_requires_updated_worker(self):
        """폴더 선택을 무시하는 구형 실행기는 새 전체 학습을 가져갈 수 없다."""
        sample=self.bench.demo();worker=self.ready();worker['capabilities'].remove('embedding_sources')
        atomic_json(self.bench.jobs/'workers'/(worker['id']+'.json'),worker)
        with self.assertRaisesRegex(ValueError,'임베딩 선택 실행기'):
            self.bench.enqueue({'mode':'full','source':sample['id'],'embedding_choice':{'mode':'download'}})
        self.assertEqual(list(self.bench.jobs.glob('*/job.json')),[])

    def test_old_worker_cannot_accept_new_qa_jobs(self):
        """구형 실행기를 보고 새 규격 실험을 맡기면 오류. CUDA 다운로드를 요구하지 않는다."""
        sample=self.bench.demo();worker=self.ready()
        worker['capabilities'].remove('qa_20261008')
        atomic_json(self.bench.jobs/'workers'/(worker['id']+'.json'),worker)
        with self.assertRaisesRegex(ValueError,'11개 특징 실행기'):
            self.bench.enqueue({'mode':'full','source':sample['id']})
        self.assertEqual(list(self.bench.jobs.glob('*/job.json')),[])

    def test_new_install_has_guidance_and_demo_with_separate_train_validation(self):
        """자료가 없어도 화면 상태를 읽고 형식 연습용 자료를 생성할 수 있어야 한다."""
        status = self.bench.status()
        self.assertFalse(status["fast_available"])
        self.assertEqual(status["datasets"], [])
        sample = self.bench.demo()
        kind, folder, _ = self.bench.source(sample["id"])
        self.assertEqual(kind, "raw")
        from ml_pipeline.preprocessing.columns import raw_sources, RAW_COLUMNS
        import pandas as pd
        sources = raw_sources(folder)
        self.assertEqual({item["split"] for item in sources}, {"T", "V"})
        self.assertEqual(set(pd.read_csv(folder / "train.csv").columns), set(RAW_COLUMNS))
        with self.assertRaisesRegex(ValueError, "실행기"):
            self.bench.enqueue({"mode": "full", "source": sample["id"]})

    def test_uploaded_files_are_isolated_streamed_and_guarded(self):
        """원천을 덮어쓰지 않고 바이너리 업로드·경로 검사·다른 사이트 요청 차단이 동작해야 한다."""
        app=FastAPI();register_editor(app,self.project,enabled=True)
        with TestClient(app) as client:
            self.assertEqual(client.get('/editor/workbench').status_code,200)
            dataset=client.post('/editor/api/workbench/datasets',json={"name":"내 자료"}).json()
            path=f'/editor/api/workbench/datasets/{dataset["id"]}/files'
            response=client.post(path,params={"filename":"custom.csv","split":"train"},content=b'header,value\n1,2',headers={"Content-Type":"application/octet-stream"})
            self.assertEqual(response.status_code,200,response.text)
            self.assertEqual(response.json()["files"][0]["split"],"train")
            self.assertEqual(client.post(path,params={"filename":"../attack.csv","split":"train"},content=b'abc',headers={"Content-Type":"application/octet-stream"}).status_code,400)
            self.assertEqual(client.post(path,params={"filename":"bad.zip","split":"train"},content=b'not zip',headers={"Content-Type":"application/octet-stream"}).status_code,400)
            self.assertEqual(client.post(path,params={"filename":"a.csv","split":"train"},content=b'abc',headers={"Content-Type":"application/octet-stream","Origin":"https://foreign.example"}).status_code,403)
            self.assertEqual(client.post(path,params={"filename":"a.csv","split":"train"},content=b'abc',headers={"Content-Type":"text/plain"}).status_code,415)
            self.assertEqual(len(list(self.bench.inputs.glob('*/shop/*.part'))),0)

    def upload_qa(self, client, frame=None, name="QA 전처리 A"):
        """브라우저와 같은 HTTP 입구로 가상 QA를 올린다. 실제 사용자 파일은 읽지 않는다."""
        dataset = client.post('/editor/api/workbench/datasets', json={"name": name, "kind": "processed"}).json()
        payload = (fixture_qa() if frame is None else frame).to_parquet(index=False)
        response = client.post(f'/editor/api/workbench/datasets/{dataset["id"]}/files',
                               params={"filename": "clean.parquet", "split": "qa"}, content=payload,
                               headers={"Content-Type": "application/octet-stream"})
        return dataset, response, payload

    def test_uploaded_parquet_runs_selected_models_without_preprocessing(self):
        """Parquet 업로드 → 검수 → 임베딩 대역 → 실제 LGB/RF 학습 → 평가까지 연결한다."""
        params_path = self.project / "conf/base/parameters_model.yml"
        params = yaml.safe_load(params_path.read_text())
        params["cache"].update(pca_dim=2, n_tune=60, eps_grid=[.1], min_samples_grid=[3], min_purity=.5)
        params["verifier"].update(early_stopping_rounds=5, min_child_samples=2)
        params_path.write_text(yaml.safe_dump(params))
        small_comparison_settings(self.project); self.ready()
        app = FastAPI(); register_editor(app, self.project, enabled=True)
        with TestClient(app) as client:
            from ml_pipeline.web.prepared_data import QA_COLUMNS
            # 엔티티·감성 없이 필수 12개와 추가 컬럼만 있어도 바로 학습해야 한다.
            frame = fixture_qa()[list(QA_COLUMNS)].assign(preprocessing_variant='A')
            dataset, response, payload = self.upload_qa(client, frame)
            self.assertEqual(response.status_code, 200, response.text)
            source_id = 'upload-' + dataset['id']
            entry = next(item for item in self.bench.datasets() if item['id'] == source_id)
            self.assertEqual((entry['kind'], entry['ready'], entry['rows']), ('processed', True, 780))
            audit = response.json()['qa_audit']
            self.assertEqual(audit['duplicate_ids'], 0)
            self.assertEqual({item['split'] for item in audit['splits']}, {'T', 'V'})
            # EDA에서도 업로드 자료가 보이며 표본 분포를 읽을 수 있다.
            from ml_pipeline.web.eda import EDA
            eda = EDA(self.bench.editor)
            self.assertIn(source_id, {item['id'] for item in eda.datasets()})
            self.assertEqual(eda.analyze(source_id, 2000)['total_rows'], 780)
            job = self.bench.enqueue({'mode': 'full', 'source': source_id,
                                     'selected_models': ['lightgbm_base', 'random_forest'],
                                     'settings': {'n_build': 60, 'n_train': 120, 'n_estimators': 30, 'target_precision': .5}})
        folder = self.bench.job_path(job['id'])
        self.assertEqual(job['pipelines'], ['model_training', 'research'])
        catalog = yaml.safe_load((folder / 'conf/base/catalog.yml').read_text())
        input_path = self.project / catalog['shop_qa_clean']['filepath']
        self.assertEqual(input_path.read_bytes(), payload)
        self.assertEqual(json.loads((folder / 'input_qa_audit.json').read_text()), audit)
        with patch.object(embedding, '_get_encoder', return_value=TestEncoder()), \
             redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            run_job(self.project, job['id'])
        result = self.bench.job(job['id'])
        self.assertEqual(result['status'], 'completed')
        self.assertEqual({row['model'] for row in result['architecture_results']}, {'lightgbm_base', 'random_forest'})
        summary = json.loads((folder / '08_reporting/eda_summary.json').read_text())
        self.assertIn('ent_가격', summary['missing_entity_columns'])
        self.assertFalse((folder / '03_primary/shop_qa_clean.parquet').exists())
        self.assertEqual(input_path.read_bytes(), payload)

    def test_bad_parquet_upload_is_rejected_without_saved_file(self):
        """확장자만 바꾼 파일·규격 오류·중복·잘못된 구분은 학습 전에 설명과 함께 거절한다."""
        frame = fixture_qa()
        cases = [
            ('누락', frame.drop(columns=['qa_id']), '필수 컬럼 누락'),
            ('자료형', frame.assign(reply_has_fact='False'), '자료형 오류'),
            ('학습만', frame[frame.split == 'T'], '모두 필요'),
            ('검증 상담 부족', frame[(frame.split == 'T') | frame.qa_id.eq('V|식품|0|1')], 'val 또는 test'),
            ('중복', pd.concat([frame, frame.iloc[:1]], ignore_index=True), '검수 실패'),
            ('빈 문의', frame.assign(text=''), '검수 실패'),
            ('빈 정규문', frame.assign(norm=''), '보조 값 누락'),
            ('무한 순번', frame.assign(seq=float('inf')), '보조 값 누락'),
            ('빈 표', frame.iloc[:0], '비었습니다'),
        ]
        app = FastAPI(); register_editor(app, self.project, enabled=True)
        with TestClient(app) as client:
            for name, bad, message in cases:
                with self.subTest(name=name):
                    dataset, response, _ = self.upload_qa(client, bad, name)
                    self.assertEqual(response.status_code, 400, response.text)
                    self.assertIn(message, response.json()['detail'])
                    folder = self.bench.inputs / dataset['id']
                    self.assertEqual(list((folder / 'qa').iterdir()), [])
                    self.assertEqual(json.loads((folder / 'dataset.json').read_text())['files'], [])
                    with self.assertRaisesRegex(ValueError, '먼저 완료'):
                        self.bench.source('upload-' + dataset['id'])
            dataset = self.bench.create_dataset('가짜', kind='processed')
            response = client.post(f'/editor/api/workbench/datasets/{dataset["id"]}/files',
                                   params={'filename': 'fake.parquet', 'split': 'qa'}, content=b'not parquet',
                                   headers={'Content-Type': 'application/octet-stream'})
            self.assertEqual(response.status_code, 400); self.assertIn('올바른 Parquet', response.text)

    def test_parquet_upload_does_not_mix_formats_or_overwrite_registered_data(self):
        """자료 형식·한 파일 제한·경로 접근을 검사하고 두 전처리 실험의 입력을 분리한다."""
        app = FastAPI(); register_editor(app, self.project, enabled=True)
        with TestClient(app) as client:
            a, response, payload = self.upload_qa(client)
            self.assertEqual(response.status_code, 200, response.text)
            b, response, _ = self.upload_qa(client, fixture_qa().assign(text=lambda f: f.text + ' B', norm=lambda f: f.norm + ' B'), 'QA 전처리 B')
            self.assertEqual(response.status_code, 200, response.text)
            self.assertNotEqual(self.bench.source('upload-' + a['id'])[1], self.bench.source('upload-' + b['id'])[1])
            path = f'/editor/api/workbench/datasets/{a["id"]}/files'
            for filename, split in [('another.parquet', 'qa'), ('../bad.parquet', 'qa'), ('raw.csv', 'train')]:
                self.assertEqual(client.post(path, params={'filename': filename, 'split': split}, content=payload,
                                             headers={'Content-Type': 'application/octet-stream'}).status_code, 400)
            raw = self.bench.create_dataset('원천')
            with self.assertRaisesRegex(ValueError, 'Train/Validation'):
                self.bench.upload_target(raw['id'], 'qa.parquet', 'qa')
            with self.assertRaisesRegex(ValueError, '원천 CSV/ZIP'):
                self.bench.create_dataset('틀린 형식', kind='arbitrary')
            self.assertEqual(self.bench.source('upload-' + a['id'])[1].read_bytes(), payload)

    def test_uploaded_column_editing_is_scoped_and_previewed(self):
        """새 자료의 컬럼 설정만 저장하고 기본 원천 설정은 그대로 유지해야 한다."""
        sample = self.bench.demo()
        before = self.bench.editor.config()
        app = FastAPI(); register_editor(app, self.project, enabled=True)
        with TestClient(app) as client:
            url = "/editor/api/config"
            metadata = client.get(url, params={"dataset": sample["id"]}).json()
            self.assertEqual(len(metadata["sources"]), 2)
            proposal = {"output_columns": {"rename": {"text": "문의"}, "add": []}}
            saved = client.post(url, params={"dataset": sample["id"]}, json=proposal)
            self.assertEqual(saved.status_code, 200, saved.text)
            self.assertIn("workbench_inputs", saved.json()["saved"])
            preview = client.post("/editor/api/preview", params={"dataset": sample["id"]}, json={"config": proposal})
            self.assertEqual(preview.status_code, 200, preview.text)
            self.assertIn("문의", preview.json()["after"]["columns"])
        self.assertEqual(self.bench.editor.config(), before)
        self.assertEqual(self.bench.source(sample["id"])[2]["output_columns"]["rename"]["text"], "문의")

    def test_full_demo_runs_preprocessing_training_and_research(self):
        """처음 받은 사람이 가상 자료로 전체 처리 후 빠른 비교에 쓸 후보를 얻을 수 있어야 한다."""
        params_path = self.project / "conf/base/parameters_model.yml"
        params = yaml.safe_load(params_path.read_text())
        params["embedding"].update(model_name="test-fixture", device="cpu")
        params["cache"].update(pca_dim=2, n_tune=60, eps_grid=[.1], min_samples_grid=[3], min_purity=.5)
        params["verifier"].update(early_stopping_rounds=5, min_child_samples=2)
        params_path.write_text(yaml.safe_dump(params))
        small_comparison_settings(self.project)
        sample = self.bench.demo(); self.ready()
        job = self.bench.enqueue({"name": "처음 실행 연습", "mode": "full", "source": sample["id"],
                                 "selected_models": ["lightgbm_base", "random_forest"],
                                 "settings": {"n_build": 60, "n_train": 120, "n_estimators": 30, "target_precision": .5}})
        with patch.object(embedding, "_get_encoder", return_value=TestEncoder()), redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            run_job(self.project, job["id"])
        result = self.bench.job(job["id"])
        self.assertEqual(result["status"], "completed")
        self.assertTrue(result["demo"])
        self.assertTrue((self.bench.job_path(job["id"]) / "03_primary/shop_qa_clean.parquet").is_file())
        self.assertEqual({row["model"] for row in result["architecture_results"]}, {"lightgbm_base", "random_forest"})
        self.assertTrue((self.bench.job_path(job["id"]) / "08_reporting/research/report/결과정리.md").is_file())
        sources = self.bench.fast_sources()
        self.assertTrue(any(source["id"] == "experiment-" + job["id"] and source["demo"] for source in sources))
        self.assertFalse((self.project / "data/06_models/verifier_lgbm.pkl").exists())
        # 가상 자료를 재사용한 빠른 실험도 가상 자료 표시를 유지한다.
        next_job = self.bench.enqueue({"mode": "fast", "source": "experiment-" + job["id"]})
        self.assertTrue(next_job["demo"])

    def test_invalid_settings_and_ids_fail_before_execution(self):
        """NaN·범위 밖 숫자·임의 경로·비허용 설정은 실행 예약 전에 거절해야 한다."""
        sample=self.bench.demo();self.ready()
        for setting in ({"learning_rate":float('nan')},{"n_estimators":-1},{"n_estimators":12.5},{"num_leaves":True},{"arbitrary_code":"exec"}):
            with self.assertRaises(ValueError):
                self.bench.enqueue({"mode":"full","source":sample['id'],"settings":setting})
        with self.assertRaises(ValueError):self.bench.source('upload-../../etc')
        with self.assertRaises(ValueError):self.bench.job_path('../')
        self.assertEqual(list(self.bench.jobs.glob('*/job.json')),[])

    def test_real_fast_training_avoids_embeddings_and_preserves_baseline(self):
        """빠른 비교가 실제 학습/평가를 하며 기존 파일을 덮어쓰거나 BGE를 부르지 않아야 한다."""
        self.baseline();self.ready()
        paths=[self.project/name for name in ('data/06_models/verifier_lgbm.pkl','data/08_reporting/test_metrics.json','data/05_model_input/train_candidates.parquet')]
        before={path:path.read_bytes() for path in paths}
        job=self.bench.enqueue({"name":"학습 속도 변경","mode":"fast","settings":{"learning_rate":.02,"n_estimators":20}})
        with patch.object(embedding,"_get_encoder",side_effect=AssertionError('fast mode must not embed')),redirect_stdout(io.StringIO()),redirect_stderr(io.StringIO()):
            run_job(self.project,job['id'])
        result=self.bench.job(job['id'])
        self.assertEqual(result['status'],'completed')
        self.assertIn('precision',result['metrics']['lightgbm'])
        self.assertTrue((self.bench.job_path(job['id'])/'06_models/verifier_lgbm.pkl').is_file())
        for path in paths:self.assertEqual(path.read_bytes(),before[path])
        self.assertTrue(any(item['id']=='experiment-'+job['id'] for item in self.bench.fast_sources()))
        next_job=self.bench.enqueue({"mode":"fast","source":"experiment-"+job['id'],"settings":{"learning_rate":.03}})
        self.assertEqual(next_job['source'],'experiment-'+job['id'])
        self.assertEqual(len(self.bench.history()),3)

    def test_multi_model_mode_reuses_candidates_and_returns_architectures(self):
        """웹의 여러 모델 비교가 BGE 없이 실제 11개 비교 행과 각 구조의 계산량을 만들어야 한다."""
        self.baseline(); self.ready()
        original = (self.project / "data/06_models/verifier_lgbm.pkl").read_bytes()
        job = self.bench.enqueue({"mode": "compare", "comparison_profile": "quick", "settings": {"n_estimators": 20},
                                 "model_settings": {"logistic": {"max_iter": 200, "C": [1.]},
                                                    "random_forest": {"n_estimators": 7, "min_samples_leaf": [2]},
                                                    "xgboost": {"n_estimators": 8, "early_stopping_rounds": 3, "trials": 1},
                                                    "catboost": {"iterations": 9, "early_stopping_rounds": 3, "trials": 1},
                                                    "lightgbm_tuned": {"n_estimators": 10, "early_stopping_rounds": 3, "trials": 1}}})
        self.assertEqual(job["pipelines"], ["architecture_comparison"])
        with patch.object(embedding, "_get_encoder", side_effect=AssertionError("기존 후보 재사용 시 BGE 호출 금지")), redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            run_job(self.project, job["id"])
        result = self.bench.job(job["id"])
        self.assertEqual(result["status"], "completed")
        rows = {row["model"]: row for row in result["architecture_results"]}
        self.assertEqual(len(rows), 11)
        # 이름만 붙인 행이 아니라 별도 알고리즘 모델이 저장되어 있어야 한다.
        import joblib
        saved = joblib.load(self.bench.job_path(job["id"]) / "06_models/research/comparison_models.pkl")
        self.assertEqual(type(saved["xgboost"]).__name__, "XGBClassifier")
        self.assertEqual(type(saved["catboost"]).__name__, "CatBoostClassifier")
        # 실제 학습한 객체의 반복 설정이 LGB 기본 20을 따라가지 않아야 한다.
        self.assertEqual(saved["random_forest"].n_estimators, 7)
        self.assertEqual(saved["xgboost"].n_estimators, 8)
        self.assertEqual(saved["catboost"].get_params()["iterations"], 9)
        self.assertEqual(saved["logistic"].named_steps["logisticregression"].max_iter, 200)
        selection = json.loads((self.bench.job_path(job["id"]) / "06_models/research/selection.json").read_text())
        self.assertEqual(selection["model_settings"]["lightgbm_tuned"]["n_estimators"], 10)
        for name in ("logistic", "random_forest", "xgboost", "catboost", "lightgbm_base", "lightgbm_tuned"):
            self.assertGreater(rows[name]["fit_seconds"], 0)
            self.assertEqual(sum(rows[name][key] for key in ("tp", "fp", "fn", "tn")), rows[name]["candidate_count"])
        self.assertEqual(rows["voting_lr_rf_lgb"]["model_passes_per_candidate"], 3)
        self.assertTrue(0 <= rows["cascade_lr_lgb"]["stage2_fraction_candidates"] <= 1)
        self.assertTrue(all(row["prediction_seconds"] >= 0 for row in rows.values()))
        self.assertEqual((self.project / "data/06_models/verifier_lgbm.pkl").read_bytes(), original)

    def test_checked_composite_trains_only_its_parts_and_preserves_selection(self):
        """LR+LGB 체크는 RF/XGB/CatBoost를 학습하지 않고 재료·구조만 실제로 비교해야 한다."""
        self.baseline(); self.ready()
        from ml_pipeline.pipelines.analysis_reporting import model_nodes
        job = self.bench.enqueue({"mode": "compare", "selected_models": ["voting_lr_lgb"],
                                 "model_settings": {"lightgbm_base": {"n_estimators": 20},
                                                    "logistic": {"max_iter": 200, "C": [1.]},
                                                    "lightgbm_tuned": {"n_estimators": 10, "early_stopping_rounds": 3, "trials": 1}}})
        self.assertEqual(set(job["effective_models"]), {"lightgbm_base", "logistic", "lightgbm_tuned", "voting_lr_lgb"})
        self.assertEqual(job["request"]["selected_models"], ["voting_lr_lgb"])
        queued = json.loads((self.bench.job_path(job["id"]) / "job.json").read_text())
        self.assertEqual(queued["status"], "queued_qa20261008")
        self.assertEqual(ExperimentWorker(self.project, "cpu").claim().name, job["id"])
        with patch.object(model_nodes, "fit_trial", wraps=model_nodes.fit_trial) as fitted, \
             patch.object(embedding, "_get_encoder", side_effect=AssertionError("체크 비교에서는 임베딩 재실행 금지")), \
             redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            run_job(self.project, job["id"])
        self.assertEqual({call.args[0] for call in fitted.call_args_list}, {"logistic", "lightgbm_tuned"})
        result = self.bench.job(job["id"])
        self.assertEqual(result["status"], "completed")
        self.assertEqual({row["model"] for row in result["architecture_results"]}, set(job["effective_models"]))
        selection = json.loads((self.bench.job_path(job["id"]) / "06_models/research/selection.json").read_text())
        self.assertEqual(selection["requested_models"], ["voting_lr_lgb"])
        self.assertEqual(selection["models"]["voting_lr_lgb"]["parameters"]["members"], ["logistic", "lightgbm_tuned"])

    def test_custom_candidate_pools_train_real_models_and_every_structure(self):
        """RF/XGB/CatBoost 후보군으로 실제 조합들을 학습·평가하고 고정 LR/LGB 조합을 만들지 않는다."""
        self.baseline(); self.ready()
        from ml_pipeline.pipelines.analysis_reporting import model_nodes
        search = {"ensemble": {"enabled": True, "candidates": ["random_forest", "xgboost", "catboost"], "sizes": [2]},
                  "cascade": {"enabled": True, "first": ["random_forest", "xgboost"], "second": ["catboost"]}}
        job = self.bench.enqueue({"mode": "compare", "selected_models": ["lightgbm_base"], "composite_search": search,
                                 "model_settings": {"lightgbm_base": {"n_estimators": 20},
                                                    "random_forest": {"n_estimators": 7, "min_samples_leaf": [2], "max_features": ["sqrt"]},
                                                    "xgboost": {"n_estimators": 8, "early_stopping_rounds": 3, "trials": 1},
                                                    "catboost": {"iterations": 9, "early_stopping_rounds": 3, "trials": 1}}})
        queued = json.loads((self.bench.job_path(job["id"]) / "job.json").read_text())
        self.assertEqual(queued["status"], "queued_structures")
        self.assertEqual(ExperimentWorker(self.project, "cpu").claim().name, job["id"])
        with patch.object(model_nodes, "fit_trial", wraps=model_nodes.fit_trial) as fitted, \
             patch.object(embedding, "_get_encoder", side_effect=AssertionError("후보 재사용에서는 BGE 금지")), \
             redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            run_job(self.project, job["id"])
        self.assertEqual({call.args[0] for call in fitted.call_args_list}, {"random_forest", "xgboost", "catboost"})
        result = self.bench.job(job["id"])
        self.assertEqual(result["status"], "completed")
        names = {row["model"] for row in result["architecture_results"]}
        self.assertEqual(names, {"lightgbm_base", "random_forest", "xgboost", "catboost",
                                 "voting__random_forest__xgboost", "voting__random_forest__catboost", "voting__xgboost__catboost",
                                 "cascade__random_forest__catboost", "cascade__xgboost__catboost"})
        selection = json.loads((self.bench.job_path(job["id"]) / "06_models/research/selection.json").read_text())
        self.assertEqual(selection["configuration"]["composite_search"], job["request"]["composite_search"])
        second = selection["models"]["cascade__xgboost__catboost"]["parameters"]["second"]
        self.assertEqual(second, "catboost")
        import joblib
        saved = joblib.load(self.bench.job_path(job["id"]) / "06_models/research/comparison_models.pkl")
        self.assertEqual(type(saved["cascade__xgboost__catboost"].second).__name__, "CatBoostClassifier")
        self.assertTrue(all(row["parameters_json"] for row in result["architecture_results"]))

    def test_rf_then_xgb_manual_structure_is_trained_evaluated_and_saved(self):
        """실제 RF→XGB를 고른 경계로 실행하고 결과와 모델 파일에서도 그 연결을 확인한다."""
        self.baseline(); self.ready()
        from ml_pipeline.pipelines.analysis_reporting import model_nodes
        search = {'cascade': {'enabled': True, 'first': ['random_forest'], 'second': ['xgboost'],
                              'routing': 'uncertain', 'boundary_mode': 'fixed', 'boundaries': [[.2,.8]]}}
        job = self.bench.enqueue({'mode':'compare', 'selected_models':['lightgbm_base'], 'composite_search':search,
                                 'model_settings': {'lightgbm_base': {'n_estimators':20},
                                                   'random_forest': {'n_estimators':7,'min_samples_leaf':[2],'max_features':['sqrt']},
                                                   'xgboost': {'n_estimators':8,'early_stopping_rounds':3,'trials':1}}})
        with patch.object(model_nodes,'fit_trial',wraps=model_nodes.fit_trial) as fitted, \
             patch.object(embedding,'_get_encoder',side_effect=AssertionError('저장 후보 비교는 BGE 재실행 금지')), \
             redirect_stdout(io.StringIO()),redirect_stderr(io.StringIO()):
            run_job(self.project,job['id'])
        self.assertEqual({call.args[0] for call in fitted.call_args_list},{'random_forest','xgboost'})
        result = self.bench.job(job['id']);self.assertEqual(result['status'],'completed')
        row = next(row for row in result['architecture_results'] if row['model']=='cascade__random_forest__xgboost')
        parameters = json.loads(row['parameters_json'])
        self.assertEqual(parameters['members'],['random_forest','xgboost'])
        self.assertEqual(parameters['boundaries'],[[.2,.8]])
        self.assertEqual(parameters['routing'],'uncertain')
        self.assertEqual(parameters['boundary_mode'],'fixed')
        self.assertEqual(len(json.loads(row['stage_fractions_json'])),2)
        import joblib
        saved = joblib.load(self.bench.job_path(job['id'])/'06_models/research/comparison_models.pkl')
        chain = saved['cascade__random_forest__xgboost']
        self.assertEqual(type(chain.first).__name__,'RandomForestClassifier')
        self.assertEqual(type(chain.second).__name__,'XGBClassifier')
        self.assertEqual(chain.boundaries,[[.2,.8]])

    def test_parameter_sweep_reuses_candidates_and_returns_every_value(self):
        """진짜 Kedro 실행: 기존 후보만 재사용하고 값별 CSV/그림·요청을 보관한다."""
        self.baseline();self.ready()
        request={'mode':'sweep','source':'existing_candidates','parameter_sweep':{'models':{'random_forest':{'parameter':'n_estimators','start':1,'stop':3,'step':1}}},
                 'model_settings':{'random_forest':{'min_samples_leaf':[2],'max_features':['sqrt']}}}
        job=self.bench.enqueue(request);folder=self.bench.job_path(job['id'])
        self.assertEqual(job['pipelines'],['parameter_sweep']);self.assertEqual(job['effective_models'],['random_forest'])
        self.assertEqual(json.loads((folder/'job.json').read_text())['status'],'queued_parameter_sweep')
        with patch.object(embedding,'_get_encoder',side_effect=AssertionError('스윕에서 BGE를 실행하면 안 됨')):
            with redirect_stdout(io.StringIO()),redirect_stderr(io.StringIO()):run_job(self.project,job['id'])
        result=self.bench.job(job['id']);self.assertEqual(result['status'],'completed')
        self.assertEqual([row['value'] for row in result['sweep_results']],[1,2,3]);self.assertEqual(result['sweep_summary']['fits'],3)
        self.assertEqual(result['architecture_results'],[]);self.assertFalse((folder/'06_models/verifier_lgbm.pkl').exists())
        history=next(row for row in self.bench.history() if row['id']==job['id'])
        self.assertEqual(history['sweep_points'],3);self.assertNotIn('sweep_results',history)
        self.assertTrue((folder/'08_reporting/sweep/report/n_estimators.png').is_file())
        app=FastAPI();register_editor(app,self.project,enabled=True)
        with TestClient(app) as client:
            response=client.get('/editor/api/workbench/jobs/'+job['id']+'/sweep.csv');self.assertEqual(response.status_code,200);self.assertIn('random_forest',response.text)
            self.assertEqual(client.get('/editor/assets/workbench-sweep.js').status_code,200)

    def test_parameter_sweep_requires_an_updated_worker(self):
        self.baseline();worker=self.ready();worker['capabilities'].remove('parameter_sweep')
        atomic_json(self.bench.jobs/'workers'/(worker['id']+'.json'),worker)
        with self.assertRaisesRegex(ValueError,'파라미터 변화 실행기를 업데이트'):
            self.bench.enqueue({'mode':'sweep','parameter_sweep':{'models':{'random_forest':{'parameter':'n_estimators','start':1,'stop':2,'step':1}}}})
        with self.assertRaises(ValueError):self.bench.validate({'mode':'compare','parameter_sweep':{'models':{}}})

    def test_raw_rule_snapshot_is_claimed_by_new_worker(self):
        """원천 규칙을 사본에 남기며 새 실행기만 작업을 가져가도록 한다."""
        sample=self.bench.demo();self.ready()
        preprocessing={'rule_name':'규칙 B','method_options':{'remove_punctuation':False},
                       'rules':{'pairing':{'questions':'last'},'intent_merge':{'배송':'새 배송'}}}
        queued=self.bench.enqueue({'mode':'full','source':sample['id'],'preprocessing':preprocessing})
        self.assertEqual(queued['status'],'queued')
        folder=self.bench.job_path(queued['id'])
        self.assertEqual(json.loads((folder/'job.json').read_text())['status'],'queued_preprocessing_rules')
        snapshot=yaml.safe_load((folder/'conf/base/parameters.yml').read_text())
        self.assertEqual(snapshot['data_processing']['rules'],preprocessing['rules'])
        self.assertEqual(snapshot['data_processing']['rule_name'],'규칙 B')
        self.assertEqual(self.bench.job(queued['id'])['status'],'queued')
        worker=ExperimentWorker(self.project,'cpu');self.assertEqual(worker.claim(),folder)
        self.bench.cancel(queued['id'])

    def test_old_worker_cannot_accept_raw_rules(self):
        sample=self.bench.demo();worker=self.ready();worker['capabilities'].remove('preprocessing_rules')
        atomic_json(self.bench.jobs/'workers'/(worker['id']+'.json'),worker)
        with self.assertRaisesRegex(ValueError,'전처리 규칙 실행기를 업데이트'):
            self.bench.enqueue({'mode':'full','source':sample['id']})
        self.assertEqual(list(self.bench.jobs.glob('*/job.json')),[])

    def test_old_worker_cannot_claim_new_structure_rules(self):
        """후보군만 아는 실행기는 새로운 투표/단계 설정을 무시하거나 가져가지 못한다."""
        sample = self.bench.demo();worker = self.ready()
        worker['capabilities'].remove('composite_structures')
        atomic_json(self.bench.jobs/'workers'/(worker['id']+'.json'),worker)
        with self.assertRaisesRegex(ValueError,'구조 설정 실행기를 업데이트'):
            self.bench.enqueue({'mode':'full','source':sample['id'],'selected_models':['lightgbm_base'],
                                'composite_search': {'cascade': {'enabled':True,'first':['random_forest'],'second':['xgboost']}}})
        self.assertEqual(list(self.bench.jobs.glob('*/job.json')),[])

    def test_candidate_pools_require_an_updated_worker(self):
        """체크 목록만 아는 옛 실행기가 새 후보군 작업을 가져가지 못하게 한다."""
        sample = self.bench.demo(); worker = self.ready()
        worker["capabilities"].remove("composite_candidates")
        atomic_json(self.bench.jobs / "workers" / (worker["id"] + ".json"), worker)
        request = {"mode": "full", "source": sample["id"], "selected_models": ["lightgbm_base"],
                   "composite_search": {"cascade": {"enabled": True, "first": ["logistic"], "second": ["xgboost"]}}}
        with self.assertRaisesRegex(ValueError, "후보군 실행기를 업데이트"):
            self.bench.enqueue(request)
        self.assertEqual(list(self.bench.jobs.glob("*/job.json")), [])
        self.ready()
        job = self.bench.enqueue(request)
        self.bench.cancel(job["id"])
        self.assertEqual(self.bench.job(job["id"])["status"], "cancelled")

    def test_model_checks_are_validated_and_old_workers_are_blocked(self):
        """잘못된 체크 목록은 예약하지 않으며, 옛 실행기는 체크 목록을 무시할 수 없어야 한다."""
        sample = self.bench.demo(); worker = self.ready()
        for models in ([], None, "xgboost", ["unknown"], [True], [{}]):
            with self.assertRaises(ValueError):
                self.bench.enqueue({"mode": "full", "source": sample["id"], "selected_models": models})
        self.assertEqual(list(self.bench.jobs.glob("*/job.json")), [])
        worker["capabilities"].remove("model_selection")
        atomic_json(self.bench.jobs / "workers" / (worker["id"] + ".json"), worker)
        with self.assertRaisesRegex(ValueError, "업데이트"):
            self.bench.enqueue({"mode": "full", "source": sample["id"], "selected_models": ["random_forest"]})
        self.ready()
        job = self.bench.enqueue({"mode": "full", "source": sample["id"], "selected_models": ["random_forest"]})
        self.assertEqual(job["effective_models"], ["random_forest", "lightgbm_base"])
        self.bench.cancel(job["id"])
        self.assertEqual(self.bench.job(job["id"])["status"], "cancelled")

    def test_old_workers_cannot_take_a_new_architecture_job(self):
        """이전 이미지에는 새 비교 파이프라인이 없으므로 업데이트를 안내하고 예약을 보호해야 한다."""
        self.baseline(); worker = self.ready()
        worker['capabilities'] = ['fast_training', 'architecture_comparison', 'qa_20261008', 'full']
        atomic_json(self.bench.jobs / 'workers' / (worker['id'] + '.json'), worker)
        with self.assertRaisesRegex(ValueError, '업데이트'):
            self.bench.enqueue({'mode': 'compare'})
        self.ready()
        job = self.bench.enqueue({'mode': 'compare'})
        stored = json.loads((self.bench.job_path(job['id']) / 'job.json').read_text())
        self.assertEqual(stored['status'], 'queued_qa20261008')
        self.assertEqual(job['status'], 'queued')
        runner = ExperimentWorker(self.project, 'cpu')
        self.assertEqual(runner.claim().name, job['id'])
        self.bench.cancel(job['id'])
        self.assertEqual(self.bench.job(job['id'])['status'], 'cancelled')

    def test_model_settings_are_isolated_validated_and_preserved(self):
        """특정 모델 수정이 다른 모델에 번지거나 간단 탐색 기본값에 덮이면 안 된다."""
        self.baseline(); self.ready()
        defaults = self.bench.status()["model_defaults"]
        job = self.bench.enqueue({"mode": "compare", "model_settings": {"xgboost": {"n_estimators": 31, "trials": 7},
                                  "lightgbm_base": {"n_estimators": 23}}})
        settings = yaml.safe_load((self.bench.job_path(job["id"]) / "conf/base/parameters.yml").read_text())
        self.assertEqual(settings["verifier"]["n_estimators"], 23)
        self.assertEqual(settings["comparison_xgboost"]["n_estimators"], 31)
        self.assertEqual(settings["comparison_xgboost"]["trials"], 7)
        self.assertEqual(settings["comparison_catboost"]["iterations"], defaults["catboost"]["iterations"])
        self.assertEqual(settings["comparison_lightgbm_tuned"]["n_estimators"], defaults["lightgbm_tuned"]["n_estimators"])
        stored = json.loads((self.bench.job_path(job["id"]) / "job.json").read_text())
        self.assertEqual(stored["status"], "queued_qa20261008")
        self.assertEqual(ExperimentWorker(self.project, "cpu").claim().name, job["id"])
        self.bench.cancel(job["id"])
        self.assertEqual(self.bench.job(job["id"])["status"], "cancelled")
        for proposed in ({"xgboost": {"learning_rate": []}}, {"catboost": {"iterations": True}},
                         {"logistic": {"C": [float("nan")]}}, {"random_forest": {"max_features": ["invalid"]}},
                         {"unknown": {}}, {"xgboost": {"max_depth": [1.5]}}):
            with self.assertRaises(ValueError):
                self.bench.enqueue({"mode": "compare", "model_settings": proposed})
        with self.assertRaises(ValueError):
            self.bench.enqueue({"mode": "fast", "model_settings": {"xgboost": {"n_estimators": 30}}})
        worker = self.ready(); worker["capabilities"].remove("model_specific_settings")
        atomic_json(self.bench.jobs / "workers" / (worker["id"] + ".json"), worker)
        with self.assertRaisesRegex(ValueError, "업데이트"):
            self.bench.enqueue({"mode": "compare", "model_settings": {"xgboost": {"n_estimators": 30}}})

    def test_cancel_claim_and_worker_loss_are_recorded(self):
        """중지된 예약은 가져가지 않고, 죽은 실행기의 작업은 실패 기록으로 남겨야 한다."""
        sample=self.bench.demo();worker_info=self.ready()
        record=self.bench.enqueue({"mode":"full","source":sample['id']})
        worker=ExperimentWorker(self.project,'cpu')
        self.bench.cancel(record['id']);self.assertIsNone(worker.claim())
        record=self.bench.enqueue({"mode":"full","source":sample['id']})
        folder=worker.claim();self.assertEqual(folder.name,record['id'])
        self.assertIsNone(worker.claim())
        old=(datetime.now(timezone.utc)-timedelta(minutes=5)).isoformat()
        atomic_json(folder/'claim.json',{"worker":"2"*32,"created":old})
        worker.recover()
        self.assertEqual(self.bench.job(record['id'])['status'],'failed')


if __name__=='__main__':unittest.main()
