"""사용자 선택 없이 인터넷을 쓰지 않으며 모델/벡터를 섞지 않는지 검사한다. 실제 BGE 다운로드는 하지 않는다."""
import json
import os
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

from semcache_core import embedding
from semcache_core.encoder import encoder_spec
from semcache_core.model_assets import cached_snapshot, fingerprint, prepare_local_config, resolve_source, validate_folder
from ml_pipeline.web.embedding_models import choose_model, model_status, prepare_assets
from tests.test_model_pipeline import TestEncoder


def model_files(folder):
    """파일 경로 검사용 작은 가중치 대역. 실제 신경망으로 로드하지 않는다."""
    folder.mkdir(parents=True, exist_ok=True)
    for name in ('config.json', 'tokenizer_config.json', 'tokenizer.json'):
        (folder/name).write_text('{}')
    (folder/'model.safetensors').write_bytes(b'unit-test-weights')
    (folder/'modules.json').write_text('[{"path":"1_Pooling"}]')
    (folder/'1_Pooling').mkdir(exist_ok=True)
    (folder/'1_Pooling/config.json').write_text('{"pooling_mode_cls_token":true}')
    return folder


class TestEmbeddingSources(unittest.TestCase):
    def setUp(self):
        """서로 격리한 자료함과 고정 커밋을 사용한다."""
        self.temporary=tempfile.TemporaryDirectory();self.addCleanup(self.temporary.cleanup)
        self.project=Path(self.temporary.name)
        self.config={'model_name':'unit-test/bge','revision':'a'*40,'model_cache_dir':str(self.project/'hub'),
                     'device':'cpu','max_seq_length':32,'pooling':'cls','batch_size':8,'cache_dir':str(self.project/'vectors')}
        self.local=self.project/'data/06_models/embedding_models/bge-local'

    def snapshot(self, revision=None):
        """Hugging Face의 실제 캐시 폴더 형태를 만든다."""
        return model_files(Path(self.config['model_cache_dir'])/'models--unit-test--bge/snapshots'/(revision or self.config['revision']))

    def test_absent_and_partial_model_do_not_download(self):
        """기본/미완성 캐시는 누락 처리하며 로더와 다운로드 API를 호출하지 않는다."""
        with patch('huggingface_hub.snapshot_download', side_effect=AssertionError('자동 다운로드 금지')):
            with self.assertRaisesRegex(FileNotFoundError,'임베딩 모델이 없습니다'):
                resolve_source(self.config)
            path=self.snapshot();(path/'model.safetensors').unlink()
            self.assertIsNone(cached_snapshot(self.config))
            with self.assertRaisesRegex(ValueError,'모델 폴더에 넣기'):
                choose_model(self.project,self.config)

    def test_only_exact_complete_snapshot_is_reused(self):
        """다른 커밋의 모델을 선택한 커밋 대신 쓰지 않는다."""
        self.snapshot('b'*40)
        self.assertIsNone(cached_snapshot(self.config))
        path=self.snapshot()
        self.assertEqual(resolve_source(self.config),(str(path),True))
        config,choice=choose_model(self.project,self.config)
        self.assertEqual(choice,{'mode':'cache_only'})
        self.assertEqual(config['source_mode'],'cache_only')

    def test_bge_normalize_module_needs_no_saved_configuration(self):
        """실제 BGE 구조처럼 Normalize 폴더가 없어도 기존 가중치를 재사용한다."""
        path = self.snapshot()
        modules = [{"path": "1_Pooling", "type": "sentence_transformers.models.Pooling"},
                   {"path": "2_Normalize", "type": "sentence_transformers.models.Normalize"}]
        (path / 'modules.json').write_text(json.dumps(modules))
        self.assertEqual(resolve_source(self.config), (str(path), True))
        self.assertTrue(model_status(self.project, self.config)['cached'])
        (path / '1_Pooling/config.json').unlink()
        self.assertIsNone(cached_snapshot(self.config))
        with self.assertRaisesRegex(ValueError, '1_Pooling/config.json'):
            validate_folder(path)

    def test_model_status_lists_incomplete_local_folder_without_hashing_weights(self):
        """웹 상태 확인은 큰 파일의 지문 계산과 다운로드를 하지 않는다."""
        model_files(self.local);model_files(self.local.parent/'bad');(self.local.parent/'bad/tokenizer_config.json').unlink()
        with patch('semcache_core.model_assets.fingerprint',side_effect=AssertionError('웹에서 큰 파일 읽기 금지')):
            status=model_status(self.project,self.config)
        self.assertFalse(status['cached'])
        self.assertEqual(status['models'][0]['id'],'bad')
        self.assertIn('tokenizer_config.json',status['models'][0]['error'])
        self.assertTrue(status['models'][1]['ready'])

    def test_complete_huggingface_folder_is_selectable_with_its_active_snapshot(self):
        """캐시 전체 폴더를 넣어도 refs/main의 실제 모델을 선택하며 웹에서는 가중치를 해시하지 않는다."""
        root=self.local.parent/"models--BAAI--bge-m3";commit="b"*40
        snapshot=model_files(root/"snapshots"/commit);(root/"refs").mkdir();(root/"refs/main").write_text(commit)
        with patch("semcache_core.model_assets.fingerprint",side_effect=AssertionError("웹에서 가중치 읽기 금지")):
            status=model_status(self.project,self.config)
        item=next(row for row in status["models"] if row["id"]==root.name)
        self.assertTrue(item["ready"]);self.assertTrue(item["path"].endswith(commit))
        config,_=choose_model(self.project,self.config,{"mode":"local","local_id":root.name})
        self.assertEqual((self.project/config["local_model_dir"]).resolve(),snapshot.resolve())
        status=model_status(self.project,config);self.assertEqual(status["configured_local_id"],root.name)
        again,_=choose_model(self.project,config);self.assertEqual(again["local_model_dir"],config["local_model_dir"])
        model_files(root/"snapshots"/("c"*40));(root/"refs/main").unlink()
        self.assertFalse(model_status(self.project,self.config)["models"][0]["ready"])

    def test_local_choice_restricts_paths_and_uses_own_namespace(self):
        """로컬 모델을 BGE 고정 커밋으로 잘못 기록하지 않는다."""
        model_files(self.local)
        for identifier in ('../escape','/tmp/escape','C:\\escape'):
            with self.assertRaises(ValueError):choose_model(self.project,self.config,{'mode':'local','local_id':identifier})
        config,choice=choose_model(self.project,self.config,{'mode':'local','local_id':'bge-local'})
        self.assertEqual(config['model_name'],'local/bge-local');self.assertIsNone(config['revision'])
        self.assertEqual(choice['local_id'],'bge-local')
        self.assertEqual(config['local_model_dir'],'data/06_models/embedding_models/bge-local')

    def test_symlink_cannot_select_folder_outside_store(self):
        """목록 안의 바로가기로 외부 폴더를 우회하지 않는다."""
        external=model_files(self.project/'outside');self.local.parent.mkdir(parents=True)
        self.local.symlink_to(external,target_is_directory=True)
        with self.assertRaisesRegex(ValueError,'자료함 밖'):
            choose_model(self.project,self.config,{'mode':'local','local_id':'bge-local'})

    def test_fingerprint_changes_with_weights_but_not_folder_location(self):
        """폴더 이동은 같은 모델, 가중치 변경은 다른 모델이다."""
        model_files(self.local);first=fingerprint(self.local)
        copy=self.project/'moved';shutil.copytree(self.local,copy)
        self.assertEqual(first,fingerprint(copy))
        (self.local/'model.safetensors').write_bytes(b'different-unit-test-weights')
        self.assertNotEqual(first,fingerprint(self.local))
        with self.assertRaisesRegex(ValueError,'지문과 다릅니다'):
            prepare_local_config({**self.config,'source_mode':'local','local_model_dir':str(self.local),'weights_sha256':first})

    def test_local_vectors_and_metadata_use_file_fingerprint(self):
        """동일 문장이라도 가중치를 교체하면 이전 .npy를 재사용하지 않는다."""
        model_files(self.local);config={**self.config,'source_mode':'local','local_model_dir':str(self.local)}
        first=encoder_spec(config)
        self.assertEqual(first['model_name'],'local/bge-local');self.assertIsNone(first['revision'])
        with patch.object(embedding,'_get_encoder',return_value=TestEncoder()) as loader:
            embedding.encode_texts(['배송은 언제 오나요?'],config)
            embedding.encode_texts(['배송은 언제 오나요?'],config)
            self.assertEqual(loader.call_count,1)
            (self.local/'model.safetensors').write_bytes(b'another-unit-test-weights')
            embedding.encode_texts(['배송은 언제 오나요?'],config)
            self.assertEqual(loader.call_count,2)
        self.assertEqual(len(list((self.project/'vectors').glob('*.npy'))),2)
        self.assertNotEqual(first['weights_sha256'],encoder_spec(config)['weights_sha256'])

    def test_cached_loader_is_offline_and_remote_code_is_disabled(self):
        """설치된 SentenceTransformer에는 정확한 캐시 경로와 오프라인 인자를 전달한다."""
        path=self.snapshot()
        with patch.object(embedding,'_encoder',None),patch.object(embedding,'_encoder_settings',None), \
             patch('sentence_transformers.SentenceTransformer',return_value=TestEncoder()) as factory:
            embedding._get_encoder(self.config)
        self.assertEqual(factory.call_args.args,(str(path),))
        self.assertTrue(factory.call_args.kwargs['local_files_only'])
        self.assertFalse(factory.call_args.kwargs['trust_remote_code'])
        self.assertNotIn('revision',factory.call_args.kwargs)

    def test_download_is_explicit_and_worker_switches_to_offline_after_completion(self):
        """HTTP 예약은 내려받지 않는다. 실행기에서만 선택한 고정 버전을 준비한다."""
        with patch('huggingface_hub.snapshot_download') as download:
            config,choice=choose_model(self.project,self.config,{'mode':'download'})
            download.assert_not_called()
            def finish(**kwargs):return str(self.snapshot())
            download.side_effect=finish
            ready=prepare_assets(config)
        self.assertEqual(choice,{'mode':'download'})
        self.assertEqual(ready['source_mode'],'cache_only')
        self.assertEqual(download.call_args.kwargs['revision'],'a'*40)
        self.assertEqual(resolve_source(ready)[1],True)

    def test_download_mode_reuses_complete_cache_without_network(self):
        """자동 준비를 켜도 완성된 같은 커밋은 다운로드 API에 접속하지 않는다."""
        path = self.snapshot()
        with patch('huggingface_hub.snapshot_download', side_effect=AssertionError('캐시가 있으면 인터넷 금지')):
            ready = prepare_assets({**self.config, 'source_mode': 'download'})
            self.assertEqual(resolve_source({**self.config, 'source_mode': 'download'}), (str(path), True))
        self.assertEqual(ready['source_mode'], 'cache_only')

    def test_empty_or_partial_bge_is_downloaded_and_validated(self):
        """빈 BGE 폴더와 가중치 누락을 고치고, 다음 실행부터 오프라인 재사용한다."""
        config = {**self.config, 'model_name': 'BAAI/bge-m3', 'source_mode': 'download'}
        folder = Path(config['model_cache_dir']) / 'models--BAAI--bge-m3/snapshots' / config['revision']
        for partial in (False, True):
            with self.subTest(partial=partial):
                if folder.parent.parent.exists():
                    shutil.rmtree(folder.parent.parent)
                folder.mkdir(parents=True)
                if partial:
                    model_files(folder)
                    (folder / 'model.safetensors').unlink()
                self.assertIsNone(cached_snapshot(config))
                with patch('huggingface_hub.snapshot_download', side_effect=lambda **kw: str(model_files(folder))) as download:
                    self.assertEqual(resolve_source(config), (str(folder), True))
                    self.assertEqual(resolve_source(config), (str(folder), True))
                download.assert_called_once()
                self.assertEqual(download.call_args.kwargs['repo_id'], 'BAAI/bge-m3')
                self.assertEqual(download.call_args.kwargs['revision'], config['revision'])
                patterns = download.call_args.kwargs['allow_patterns']
                self.assertIn('pytorch_model.bin', patterns)
                self.assertIn('1_Pooling/*', patterns)
                self.assertNotIn('*', patterns)

    def test_default_download_choice_only_queues_without_network(self):
        """웹 예약·상태 조회는 인터넷을 쓰지 않고 실행기에서 준비할 설정만 기록한다."""
        with patch('huggingface_hub.snapshot_download', side_effect=AssertionError('웹 요청에서 다운로드 금지')):
            config, choice = choose_model(self.project, {**self.config, 'source_mode': 'download'})
            status = model_status(self.project, config)
        self.assertEqual(choice, {'mode': 'download'})
        self.assertFalse(status['cached'])
        self.assertEqual(config['revision'], self.config['revision'])

    def test_serving_default_prepares_missing_bge_and_offline_override_remains(self):
        """백엔드도 기본 다운로드 허용이며 오프라인/로컬 모델 지정은 계속 우선한다."""
        from semcache_core.model import DecisionEngine
        metadata = {'embedding_model': self.config['model_name'], 'embedding_revision': self.config['revision'],
                    'max_seq_length': 32}
        thresholds = {'similarity_filter': None, 'policies': {'all': {'verifier': 0.74}}}
        with patch('semcache_core.model.read_bundle', return_value=(metadata, thresholds, None, None, None)), \
             patch.dict(os.environ, {}, clear=True):
            engine = DecisionEngine(self.project)
            self.assertEqual(engine.encoder_config['source_mode'], 'download')
            self.assertEqual(engine.encoder_config['revision'], self.config['revision'])
            with patch.dict(os.environ, {'SERVING_EMBEDDING_SOURCE': 'cache_only'}):
                offline = DecisionEngine(self.project)
            self.assertEqual(offline.encoder_config['source_mode'], 'cache_only')
            metadata['encoder'] = {'weights_sha256': 'b' * 64}
            with patch.dict(os.environ, {'SERVING_EMBEDDING_PATH': '/provided/model'}):
                local = DecisionEngine(self.project)
            self.assertEqual(local.encoder_config['source_mode'], 'local')
            self.assertEqual(local.encoder_config['local_model_dir'], '/provided/model')

    def test_missing_shard_and_malformed_modules_fail_clearly(self):
        """분할 파일 목록만 있거나 modules.json 형식이 틀리면 준비 완료로 보지 않는다."""
        model_files(self.local)
        (self.local/'model.safetensors.index.json').write_text(json.dumps({'weight_map':{'layer':'missing.safetensors'}}))
        with self.assertRaisesRegex(ValueError,'분할 가중치 누락'):validate_folder(self.local)
        (self.local/'model.safetensors.index.json').unlink()
        (self.local/'modules.json').write_text('{}')
        with self.assertRaisesRegex(ValueError,'모듈 목록'):validate_folder(self.local)

    def test_download_failure_does_not_pretend_model_is_ready(self):
        """네트워크 실패를 그대로 전달하며 부분 캐시를 새 모델로 사용하지 않는다."""
        with patch('huggingface_hub.snapshot_download',side_effect=OSError('offline')):
            with self.assertRaisesRegex(OSError,'offline'):
                prepare_assets({**self.config,'source_mode':'download'})
        self.assertIsNone(cached_snapshot(self.config))
