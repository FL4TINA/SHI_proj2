"""분산 PC의 진단이 옛 코드·모델 누락·파일 차이를 구별하고 민감한 값을 출력하지 않는지 검사한다."""
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import yaml
from ml_pipeline import __version__ as app_version
from semcache_core import __version__ as core_version, code_hash
from semcache_core.model_assets import validate_folder
from tests.test_embedding_sources import model_files

PROJECT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location('shi_runtime_diagnostics', PROJECT / 'scripts/diagnose_runtime.py')
diag = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(diag)


class TestDiagnostics(unittest.TestCase):
    def setUp(self):
        """가상 모델 파일을 쓰고 설정을 검사한다. 실제 BGE 파일·원천 데이터는 읽지 않는다."""
        self.temporary = tempfile.TemporaryDirectory(); self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        shutil.copytree(PROJECT / 'conf/base', self.root / 'conf/base')
        (self.root / 'conf/local').mkdir(); (self.root / 'data').mkdir()
        path = self.root / 'conf/base/parameters_model.yml'
        self.params = yaml.safe_load(path.read_text())
        self.params['embedding'].update(model_name='unit-test/bge', revision='a'*40,
            model_cache_dir=str(self.root / 'hub'), source_mode='cache_only')
        path.write_text(yaml.safe_dump(self.params))
        self.snapshot = model_files(self.root / ('hub/models--unit-test--bge/snapshots/' + 'a'*40))
        modules = json.loads((self.snapshot / 'modules.json').read_text())
        modules.append({'path':'2_Normalize','type':'sentence_transformers.models.Normalize'})
        (self.snapshot / 'modules.json').write_text(json.dumps(modules))

    def test_complete_bge_and_matching_source_pass_without_loading_torch(self):
        """웹 진단은 고정 커밋·코어 지문을 확인하고 torch와 큰 파일 지문 함수를 호출하지 않는다."""
        original = diag.importlib.import_module
        def imported(name, *args):
            if name == 'torch': raise AssertionError('웹 진단에 torch 필요 없음')
            return original(name, *args)
        with patch.object(diag.importlib, 'import_module', side_effect=imported), \
             patch('semcache_core.model_assets.fingerprint', side_effect=AssertionError('기본 진단에서 큰 파일 읽기 금지')):
            report = diag.collect(self.root, app_version, core_version, code_hash())
        self.assertTrue(report['ok'], report)
        self.assertEqual(report['embedding']['pooling'], 'cls')
        self.assertEqual(report['embedding']['max_seq_length'], 128)
        self.assertFalse(report['models'][0]['weights_verified'])
        self.assertEqual(report['models'][0]['modules'][-1]['config_required'], False)

    def test_old_image_mismatch_and_normalize_bug_are_explicit(self):
        """같은 폴더인데 옛 이미지가 오판하면 파일 누락과 구분해 재빌드를 안내한다."""
        report = diag.collect(self.root, '0.0.0', '0.0.0', '0'*64)
        failures = {c['code'] for c in report['checks'] if c['status'] == 'FAIL'}
        self.assertIn('ML_PIPELINE_VERSION', failures); self.assertIn('CORE_SOURCE_HASH', failures)
        def old_validator(_): raise ValueError('모델 모듈 설정 누락: 2_Normalize/config.json')
        model = diag.inspect_model(self.snapshot, old_validator)
        self.assertIn('OLD_NORMALIZE_VALIDATOR', model['diagnosis'])
        (self.snapshot / '1_Pooling/config.json').unlink()
        model = diag.inspect_model(self.snapshot, validate_folder)
        self.assertFalse(model['ready']); self.assertNotIn('diagnosis', model)

    def test_shared_weight_hash_matches_then_detects_changed_files(self):
        """폴더 위치가 달라도 같은 파일이면 같고, 가중치를 바꾸면 다른 지문으로 나온다."""
        copy = self.root / 'data/06_models/embedding_models/shared-bge'
        shutil.copytree(self.snapshot, copy)
        first = diag.inspect_model(self.snapshot, validate_folder, True)
        second = diag.inspect_model(copy, validate_folder, True)
        self.assertEqual(first['files_sha256'], second['files_sha256'])
        (copy / 'model.safetensors').write_bytes(b'another-test-model')
        changed = diag.inspect_model(copy, validate_folder, True)
        self.assertNotEqual(first['files_sha256'], changed['files_sha256'])

    def test_job_configuration_is_used_without_printing_secrets_or_customer_text(self):
        """실패한 실험이 선택한 로컬 모델을 검사한다. 로그·이름·비밀 설정은 출력하지 않는다."""
        job = 'b'*32; folder = self.root / 'data/web_experiments' / job
        (folder / 'conf/base').mkdir(parents=True); (folder / 'conf/local').mkdir()
        local = model_files(self.root / 'data/06_models/embedding_models/shared-bge')
        params = dict(self.params)
        params['embedding'] = {**params['embedding'], 'source_mode':'local', 'local_model_dir':str(local)}
        params['unused_secret'] = 'DO_NOT_PRINT_CREDENTIAL'
        (folder / 'conf/base/parameters.yml').write_text(yaml.safe_dump(params))
        (folder / 'job.json').write_text(json.dumps({'status':'failed','name':'DO_NOT_PRINT_CUSTOMER',
            'error':'DO_NOT_PRINT_CREDENTIAL','request':{'embedding_choice':{'mode':'local','local_id':'shared-bge'}}}))
        report = diag.collect(self.root, job=job, verify_weights=True)
        self.assertEqual(report['embedding']['source_mode'], 'local')
        self.assertTrue(report['models'][0]['weights_verified'])
        text = json.dumps(report)
        self.assertNotIn('DO_NOT_PRINT', text)
        self.assertEqual(report['recent_jobs'][0]['embedding_mode'], 'local')

    def test_cli_stdout_is_json_and_failure_has_nonzero_exit(self):
        """실제 CLI 출력을 PowerShell이 JSON으로 읽을 수 있어야 한다."""
        env = {**os.environ, 'PYTHONPATH': str(PROJECT / 'src')}
        command = [sys.executable, str(PROJECT / 'scripts/diagnose_runtime.py'), '--project', str(self.root)]
        result = subprocess.run(command, capture_output=True, text=True, env=env, timeout=40)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(json.loads(result.stdout)['ok'])
        (self.snapshot / 'model.safetensors').unlink()
        result = subprocess.run(command, capture_output=True, text=True, env=env, timeout=40)
        self.assertEqual(result.returncode, 1)
        self.assertFalse(json.loads(result.stdout)['ok'])
