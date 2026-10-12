"""작업실의 10초 상태 갱신이 사용자의 실행 모드·자료를 덮어쓰는 버그를 실제 JS로 검사한다."""
from pathlib import Path
import shutil
import subprocess
import unittest


class TestWorkbenchRefresh(unittest.TestCase):
    def test_complete_page_initializes_upload_embedding_models_and_navigation(self):
        """실제 HTML에 없는 요소는 null이다. 초기화부터 모든 요청·이동 버튼을 실행한다."""
        import json
        import yaml
        from ml_pipeline.modeling.settings import field_descriptions, model_defaults
        from ml_pipeline.modeling.selection import MODEL_OPTIONS, composite_defaults
        from ml_pipeline.modeling.sweep import field_descriptions as sweep_fields
        from ml_pipeline.jobs.states import WORKER_CAPABILITIES
        project=Path(__file__).resolve().parents[1];parameters={}
        for path in (project/"conf/base").glob("parameters_*.yml"):parameters.update(yaml.safe_load(path.read_text()) or {})
        metadata={"datasets":[{"id":"latest_qa","name":"완성 QA","kind":"processed","ready":True}],"fast_available":False,"fast_sources":[],"workers":[{"device":"cpu","capabilities":list(WORKER_CAPABILITIES)}],
                  "model_fields":field_descriptions(),"model_defaults":model_defaults(parameters),"model_quick_defaults":model_defaults(parameters,"quick"),
                  "model_options":MODEL_OPTIONS,"composite_defaults":composite_defaults(),"sweep_fields":sweep_fields(),"sweep_defaults":parameters["parameter_sweep"],
                  "preprocessing":parameters["data_processing"],"raw_columns":[],"defaults":{"target_precision":.95,"n_build":200,"n_train":300,"batch_size":16},
                  "embedding":{"cached":True,"model_name":"BAAI/bge-m3","folder":"data/06_models/embedding_models","container_folder":"/app/data/06_models/embedding_models",
                               "models":[{"id":"bge-local","ready":True}],"configured_mode":"cache_only"}}
        node=shutil.which("node")
        if node is None:
            candidates=list((Path.home()/".vscode-server/cli/servers").glob("Stable-*/server/node"));node=str(candidates[0]) if candidates else None
        if node is None:self.skipTest("Node가 없어 화면 검사를 건너뜁니다.")
        result=subprocess.run([node,str(Path(__file__).parent/"ui/workbench_initialization.cjs"),json.dumps(metadata)],capture_output=True,text=True,timeout=30)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        self.assertIn("PASS:",result.stdout)

    def test_structure_controls_preserve_order_rules_and_restore(self):
        """실제 화면에서 RF→XGB·3단계·투표를 설정하고 요청과 복원을 검사한다."""
        node=shutil.which('node')
        if node is None:
            candidates=list((Path.home()/'.vscode-server/cli/servers').glob('Stable-*/server/node'))
            node=str(candidates[0]) if candidates else None
        if node is None:self.skipTest('Node가 없어 작업실 JS 실행 검사를 건너뜁니다.')
        result=subprocess.run([node,str((Path(__file__).parent / "ui" / "workbench_structures.cjs"))],
                              capture_output=True,text=True,timeout=30)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        self.assertIn('PASS:',result.stdout)

    def test_refresh_keeps_selected_mode_and_inputs(self):
        """최신 QA 기본 선택, 비교 모드 유지, 삭제된 자료의 재선택 동작을 확인한다."""
        node=shutil.which('node')
        if node is None:
            candidates=list((Path.home()/'.vscode-server/cli/servers').glob('Stable-*/server/node'))
            node=str(candidates[0]) if candidates else None
        if node is None:self.skipTest('Node가 없어 작업실 JS 실행 검사를 건너뜁니다.')
        result=subprocess.run([node,str((Path(__file__).parent / "ui" / "workbench_refresh.cjs"))],
                              capture_output=True,text=True,timeout=30)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        self.assertIn('PASS:',result.stdout)
