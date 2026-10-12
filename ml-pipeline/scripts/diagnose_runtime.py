"""실행 중인 컨테이너의 진단표. 옛 이미지에도 stdin으로 전달하여 실행한다.
패키지 버전·파일 유무만 조사한다. 원천 문장·비밀 설정·가중치 내용은 출력하지 않는다.
다운로드·학습·설정 수정은 하지 않는다. GPU 검사는 작은 덧셈 한 번뿐이다.
"""
import argparse
import hashlib
import importlib
import importlib.metadata
import json
import os
from pathlib import Path
import platform
import re
import sys

CORE_FILES = ('__init__.py', 'features.py', 'preprocessing.py', 'embedding.py',
              'encoder.py', 'model_assets.py', 'contract.py', 'model.py')


def source_hash(folder):
    """공유 코어의 파일 이름·내용을 묶는다. 가중치나 고객 데이터는 읽지 않는다."""
    digest = hashlib.sha256()
    for name in CORE_FILES:
        digest.update(name.encode())
        digest.update((Path(folder) / name).read_bytes())
    return digest.hexdigest()


def read_json(path):
    """작은 상태 파일을 읽는다. 읽지 못하면 빈 값으로 남기고 다른 검사를 계속한다."""
    try:
        return json.loads(Path(path).read_text(encoding='utf-8'))
    except (ValueError, OSError):
        return None


def inspect_model(path, validator, verify_weights=False):
    """모델의 경로·파일 크기·모듈 누락을 보여 준다. 큰 파일 내용은 읽지 않는다."""
    path = Path(path)
    record = {'path': str(path), 'exists': path.is_dir(), 'modules': [], 'weights': []}
    if not path.is_dir():
        record.update(ready=False, error='MODEL_FOLDER_MISSING')
        return record
    for name in ('pytorch_model.bin', 'model.safetensors', 'pytorch_model.bin.index.json', 'model.safetensors.index.json'):
        file = path / name
        if file.is_file():
            record['weights'].append({'file': name, 'bytes': file.stat().st_size})
    modules = read_json(path / 'modules.json')
    if isinstance(modules, list):
        for item in modules:
            if not isinstance(item, dict):
                continue
            name = item.get('path', '')
            if not isinstance(name, str) or Path(name).is_absolute() or '..' in Path(name).parts:
                continue
            record['modules'].append({'path': name, 'type': item.get('type'),
                                      'config_exists': (path / name / 'config.json').is_file(),
                                      'config_required': bool(name) and item.get('type') != 'sentence_transformers.models.Normalize'})
    try:
        validator(path)
        record.update(ready=True, error=None)
        record['weights_verified'] = False
        if verify_weights:
            # 선택한 경우만 큰 파일을 끝까지 읽는다. 두 PC의 실제 파일 동일성 검사다.
            # 임베딩 계산이나 GPU 모델 로드는 하지 않는다.
            from semcache_core.model_assets import fingerprint
            record['files_sha256'] = fingerprint(path)
            record['weights_verified'] = True
    except (ValueError, OSError, TypeError) as error:
        record.update(ready=False, error=str(error))
        if '2_Normalize/config.json' in str(error) and any(not m['config_required'] and m['path'] == '2_Normalize' for m in record['modules']):
            record['diagnosis'] = 'OLD_NORMALIZE_VALIDATOR: rebuild application image; do not redownload BGE'
    return record


def configuration(project, job=None):
    """학습 때와 같은 로더를 쓰되 임베딩 설정만 꺼낸다. credentials는 요청하지 않는다."""
    from kedro.config import OmegaConfigLoader
    from ml_pipeline.settings import CONFIG_LOADER_ARGS
    folder = project / 'conf'
    if job:
        if not re.fullmatch(r'[a-f0-9]{32}', job):
            raise ValueError('Job ID must have 32 hexadecimal characters')
        folder = project / 'data/web_experiments' / job / 'conf'
    return OmegaConfigLoader(str(folder), **CONFIG_LOADER_ARGS)['parameters']


def collect(project, expected_app=None, expected_core=None, expected_hash=None, device='web', job=None, verify_weights=False):
    """같은 코드·같은 자료 경로·같은 장치인지 비교할 진단표를 만든다."""
    project = Path(project).resolve()
    report = {'python': platform.python_version(), 'platform': platform.system(), 'project': str(project),
              'checks': [], 'packages': {}, 'models': [], 'recent_jobs': [], 'data_directory_exists': (project / 'data').is_dir()}
    def check(code, ok, detail):
        report['checks'].append({'code': code, 'status': 'PASS' if ok else 'FAIL', 'detail': detail})
    check('PYTHON_313', sys.version_info[:2] == (3, 13), report['python'])
    for name in ('kedro', 'kedro-viz', 'mlflow', 'pyarrow', 'duckdb', 'numpy', 'scikit-learn',
                 'lightgbm', 'torch', 'sentence-transformers', 'transformers', 'tokenizers'):
        try:
            report['packages'][name] = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            report['packages'][name] = None
    for name, expected in (('ml_pipeline', expected_app), ('semcache_core', expected_core)):
        try:
            module = importlib.import_module(name)
            version = module.__version__
            report[name] = {'version': version, 'file': str(module.__file__), 'expected': expected}
            if expected:
                check(name.upper() + '_VERSION', version == expected, {'actual': version, 'expected': expected})
            if name == 'semcache_core':
                actual = source_hash(Path(module.__file__).parent)
                report[name]['sha256'] = actual
                if expected_hash:
                    check('CORE_SOURCE_HASH', actual == expected_hash, {'actual': actual, 'expected': expected_hash})
        except (ImportError, AttributeError, OSError) as error:
            check(name.upper() + '_IMPORT', False, type(error).__name__)
    try:
        parameters = configuration(project, job)
        config = parameters['embedding']
        report['embedding'] = {name: config.get(name) for name in ('model_name', 'revision', 'source_mode', 'local_model_dir',
                                                                  'model_cache_dir', 'pooling', 'prefix', 'max_seq_length', 'device', 'batch_size', 'weights_sha256')}
        report['embedding']['normalize_embeddings'] = True
        report['training_conditions'] = {}
        for section, keys in {'model_data': ('seed', 'n_build', 'n_train', 'max_eval_rows'),
                              'verifier': ('seed', 'n_estimators', 'learning_rate', 'num_leaves', 'target_precision'),
                              'comparison': ('selected_models',)}.items():
            report['training_conditions'][section] = {key: parameters.get(section, {}).get(key) for key in keys}
        assets = importlib.import_module('semcache_core.model_assets')
        mode = config.get('source_mode', 'cache_only')
        roots = [project / config.get('model_cache_dir', 'data/06_models/huggingface')]
        for name in ('HF_HUB_CACHE', 'SENTENCE_TRANSFORMERS_HOME'):
            if os.getenv(name): roots.append(Path(os.environ[name]))
        if os.getenv('HF_HOME'): roots += [Path(os.environ['HF_HOME']), Path(os.environ['HF_HOME']) / 'hub']
        roots.append(Path(os.getenv('XDG_CACHE_HOME', Path.home() / '.cache')) / 'huggingface/hub')
        repo = 'models--' + config['model_name'].replace('/', '--')
        candidates = []
        for root in dict.fromkeys(roots):
            for parent in (root / repo, root / 'hub' / repo):
                revision = config.get('revision')
                if not isinstance(revision, str) or not re.fullmatch(r'[0-9a-f]{40}', revision):
                    ref = parent / 'refs/main'
                    revision = ref.read_text().strip() if ref.is_file() else None
                if revision and re.fullmatch(r'[0-9a-f]{40}', revision):
                    path = parent / 'snapshots' / revision
                    if path.is_dir(): candidates.append(path)
        if mode == 'local' and config.get('local_model_dir'):
            candidates = [project / config['local_model_dir']]
        for path in dict.fromkeys(candidates):
            report['models'].append(inspect_model(path, assets.validate_folder, verify_weights))
        ready = any(item['ready'] for item in report['models'])
        if mode != 'download':
            check('CONFIGURED_MODEL_FILES', ready, 'Use an existing complete model folder or explicitly select download if absent')
        report['model_source_requires_download'] = mode == 'download' and not ready
        store = project / 'data/06_models/embedding_models'
        report['local_models'] = [inspect_model(path, assets.validate_folder, verify_weights) for path in sorted(store.iterdir()) if path.is_dir() and not path.name.startswith('.')] if store.is_dir() else []
    except Exception as error:
        # YAML 안의 값이나 임의 예외 문장은 비밀값일 수 있어 종류만 기록한다.
        check('EMBEDDING_CONFIGURATION', False, type(error).__name__)
    paths = sorted((project / 'data/web_experiments').glob('*/job.json'), key=lambda p: p.stat().st_mtime, reverse=True)[:5]
    for path in paths:
        state = read_json(path) or {}
        if not isinstance(state, dict):
            continue
        request = state.get('request') or {}
        choice = request.get('embedding_choice') or {}
        report['recent_jobs'].append({'id': path.parent.name, 'status': state.get('status'),
                                      'device': state.get('device'), 'embedding_mode': choice.get('mode'), 'local_id': choice.get('local_id')})
    if device != 'web':
        try:
            import torch
            available = torch.cuda.is_available()
            report['device'] = {'requested': device, 'cuda_available': available, 'torch_cuda': torch.version.cuda}
            if device == 'cuda' and not available:
                check('DEVICE_OPERATION', False, 'CUDA unavailable inside this container')
            else:
                result = (torch.ones(2, device=device) * 2).cpu().tolist()
                if device == 'cuda': report['device']['name'] = torch.cuda.get_device_name(0)
                check('DEVICE_OPERATION', result == [2.0, 2.0], result)
        except Exception as error:
            check('DEVICE_OPERATION', False, type(error).__name__)
    report['ok'] = all(item['status'] == 'PASS' for item in report['checks'])
    return report


def main():
    """stdin으로 옛 컨테이너에도 실행한다. 기본 웹 검사는 torch를 불러오지 않는다."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--project', default='.')
    parser.add_argument('--expected-app')
    parser.add_argument('--expected-core')
    parser.add_argument('--expected-hash')
    parser.add_argument('--device', choices=('web', 'cuda', 'cpu'), default='web')
    parser.add_argument('--job')
    parser.add_argument('--verify-weights', action='store_true', help='Read and hash model files; slower, no model loading')
    args = parser.parse_args()
    report = collect(args.project, args.expected_app, args.expected_core, args.expected_hash, args.device, args.job, args.verify_weights)
    print(json.dumps(report, ensure_ascii=True, indent=2))
    return 0 if report['ok'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
