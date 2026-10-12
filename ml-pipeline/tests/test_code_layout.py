"""폴더 이동 후 옛 모델·실행 명령·웹 주소와 공통 파일 저장 동작을 확인한다."""
import importlib
from pathlib import Path
import pickle
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sklearn.dummy import DummyClassifier

from ml_pipeline.jobs.storage import atomic_json, atomic_text, read_json


class TestCodeLayout(unittest.TestCase):
    def test_existing_imports_and_old_model_pickle_remain_usable(self):
        """기존 모듈 이름은 같은 실제 객체이고, 옛 경로로 저장한 모델도 새 프로세스에서 예측한다."""
        paths={"model_settings":"modeling.settings","model_selection":"modeling.selection",
               "composite_models":"modeling.composites","threshold_selection":"modeling.thresholds",
               "parameter_sweep":"modeling.sweep","experiment_worker":"jobs.training","editor_job":"jobs.preprocessing"}
        for old,new in paths.items():
            self.assertIs(importlib.import_module("ml_pipeline."+old),importlib.import_module("ml_pipeline."+new))
        from ml_pipeline.modeling.composites import SoftVotingClassifier
        estimator=DummyClassifier(strategy="prior").fit(np.zeros((4,1)),[0,1,1,1])
        model=SoftVotingClassifier([estimator,estimator],[1,3])
        with patch.object(SoftVotingClassifier,"__module__","ml_pipeline.composite_models"):
            payload=pickle.dumps(model)
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/"old.pkl";path.write_bytes(payload)
            program="import pickle,sys,numpy as np; m=pickle.load(open(sys.argv[1],'rb')); assert np.allclose(m.predict_proba(np.zeros((2,1)))[:,1],.75); print('OLD MODEL OK')"
            result=subprocess.run([sys.executable,"-c",program,str(path)],capture_output=True,text=True,timeout=30)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        self.assertIn("OLD MODEL OK",result.stdout)

    def test_existing_training_command_still_runs(self):
        """Docker에 이미 적힌 옛 python -m 명령과 새 명령 모두 실행기에 연결된다."""
        for name in ("ml_pipeline.experiment_worker","ml_pipeline.jobs.training"):
            result=subprocess.run([sys.executable,"-m",name,"--help"],capture_output=True,text=True,timeout=30)
            self.assertEqual(result.returncode,0,result.stdout+result.stderr)
            self.assertIn("--device",result.stdout);self.assertIn("--job",result.stdout)

    def test_relocated_pages_and_assets_keep_the_same_urls(self):
        """실제 FastAPI에서 이전 화면·JS/CSS URL이 모두 열리고 임의 파일은 열리지 않는다."""
        from ml_pipeline.web.editor import register_editor
        from ml_pipeline.web.assets import EDITOR_ASSETS
        project=Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);shutil.copytree(project/"conf/base",root/"conf/base")
            app=FastAPI();register_editor(app,root,enabled=True)
            with TestClient(app) as client:
                for route in ("/editor","/editor/workbench","/editor/eda"):
                    response=client.get(route);self.assertEqual(response.status_code,200);self.assertIn("<html",response.text.lower())
                for name in EDITOR_ASSETS:self.assertEqual(client.get("/editor/assets/"+name).status_code,200,name)
                self.assertEqual(client.get("/editor/assets/intent_merge.json").status_code,404)

    def test_viz_readable_defaults_preserve_shared_links_and_stage_selection(self):
        """상세 공유 링크와 왼쪽 파이프라인 선택을 보존하며 기본은 접힌 작업만 표시한다."""
        node=shutil.which("node")
        if node is None:
            candidates=list((Path.home()/".vscode-server/cli/servers").glob("Stable-*/server/node"))
            node=str(candidates[0]) if candidates else None
        if node is None:self.skipTest("Node가 없어 Viz 화면 검사를 건너뜁니다.")
        result=subprocess.run([node,str(Path(__file__).parent/"ui/viz_regions.cjs")],capture_output=True,text=True,timeout=30)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        self.assertIn("PASS:",result.stdout)

    def test_viz_extension_refreshes_without_caching_api_responses(self):
        """HTML·보기 도구는 캐시하지 않고 실제 API 응답은 그대로 반환한다."""
        from fastapi.responses import HTMLResponse
        from ml_pipeline.viz import create_app
        app=FastAPI()
        @app.get("/",response_class=HTMLResponse)
        def native_page():return "<html><head></head><body>native graph</body></html>"
        @app.get("/api/main")
        def graph():return {"nodes":[],"edges":[]}
        with patch("kedro_viz.server.load_and_populate_data"),patch("kedro_viz.api.apps.create_api_app_from_project",return_value=app),patch("ml_pipeline.web.editor.register_editor"):
            result=create_app()
        with TestClient(result) as client:
            for path in ("/","/shi-viz/regions.js","/shi-viz/regions.css"):
                response=client.get(path);self.assertEqual(response.status_code,200)
                self.assertEqual(response.headers.get("cache-control"),"no-store")
            self.assertIn("/shi-viz/regions.js",client.get("/").text)
            response=client.get("/api/main");self.assertEqual(response.json(),{"nodes":[],"edges":[]})
            self.assertNotIn("cache-control",response.headers)

    def test_all_existing_queue_types_can_be_cancelled(self):
        """이동 전 남겨진 작업도 공통 상태 목록을 통해 중지할 수 있다."""
        from ml_pipeline.jobs.states import QUEUED_STATUSES,queue_for
        from ml_pipeline.web.workbench import Workbench
        with tempfile.TemporaryDirectory() as folder:
            bench=Workbench(folder)
            for i,state in enumerate(sorted(QUEUED_STATUSES)):
                identifier=f"{i:032x}";path=bench.jobs/identifier
                atomic_json(path/"job.json",{"id":identifier,"status":state})
                self.assertEqual(bench.cancel(identifier)["status"],"cancelled",state)
                self.assertTrue((path/"cancel.requested").is_file())
        self.assertEqual(queue_for({"mode":"sweep"}),"queued_parameter_sweep")
        self.assertEqual(queue_for({"mode":"full"},True),"queued_preprocessing_rules")

    def test_interrupted_file_write_preserves_previous_record_and_cleans_temporary(self):
        """저장 중 오류가 나면 기존 상태가 남고 실패한 임시 파일은 정리된다."""
        from ml_pipeline.jobs import storage
        factory=tempfile.NamedTemporaryFile
        class Interrupted:
            def __init__(self,**kwargs):self.stream=factory(**kwargs);self.name=self.stream.name
            def __enter__(self):return self
            def write(self,content):self.stream.write(content[:2]);raise OSError("write interrupted")
            def __exit__(self,*args):self.stream.close()
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/"job.json";atomic_json(path,{"status":"queued","name":"문의"})
            with patch.object(storage.tempfile,"NamedTemporaryFile",Interrupted),self.assertRaises(OSError):
                atomic_text(path,'{"status":"completed"}')
            self.assertEqual(read_json(path),{"status":"queued","name":"문의"})
            self.assertEqual(list(Path(folder).iterdir()),[path])


if __name__=="__main__":unittest.main()
