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

    def test_model_status_lists_incomplete_local_folder_without_hashing_weights(self):
        """웹 상태 확인은 큰 파일의 지문 계산과 다운로드를 하지 않는다."""
        model_files(self.local);model_files(self.local.parent/'bad');(self.local.parent/'bad/tokenizer_config.json').unlink()
        with patch('semcache_core.model_assets.fingerprint',side_effect=AssertionError('웹에서 큰 파일 읽기 금지')):
            status=model_status(self.project,self.config)
        self.assertFalse(status['cached'])
        self.assertEqual(status['models'][0]['id'],'bad')
        self.assertIn('tokenizer_config.json',status['models'][0]['error'])
        self.assertTrue(status['models'][1]['ready'])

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
