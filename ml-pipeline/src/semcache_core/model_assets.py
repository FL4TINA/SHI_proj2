"""임베딩 가중치 입구. 다운로드 허용 모드에서는 없는 모델을 준비하고 완성된 캐시는 재사용한다.
가중치 폴더는 문장을 벡터로 바꾸는 도구다. data/04_feature의 .npy 결과와 다르다.
웹은 아래 가벼운 파일 검사만 사용하므로 PyTorch를 불러오지 않는다.
"""
from functools import lru_cache
import hashlib
import json
import os
from pathlib import Path
import re

SOURCE_MODES = {"cache_only", "download", "local"}


def validate_folder(folder):
    """설정·토크나이저·전체 가중치가 있는지 확인한다. 큰 가중치를 RAM에 읽지 않는다."""
    folder = Path(folder)
    if not folder.is_dir():
        raise ValueError("모델 폴더가 없습니다.")
    for name in ("config.json", "tokenizer_config.json"):
        path = folder / name
        if not path.is_file() or path.stat().st_size == 0:
            raise ValueError(f"모델 파일 누락: {name}")
        if not isinstance(json.loads(path.read_text(encoding="utf-8")), dict):
            raise ValueError(f"모델 설정 형식 오류: {name}")
    if not any((folder / name).is_file() and (folder / name).stat().st_size for name in ("tokenizer.json", "sentencepiece.bpe.model", "spiece.model", "vocab.txt")):
        raise ValueError("토크나이저 파일이 없습니다.")
    indexes = [folder / name for name in ("model.safetensors.index.json", "pytorch_model.bin.index.json") if (folder / name).is_file()]
    if indexes:
        for index in indexes:
            index_data = json.loads(index.read_text(encoding="utf-8"))
            mapping = index_data.get("weight_map", {}) if isinstance(index_data, dict) else {}
            if not isinstance(mapping, dict) or not mapping:
                raise ValueError("분할 가중치 목록이 비었습니다.")
            for name in mapping.values():
                if not isinstance(name, str) or Path(name).is_absolute() or '..' in Path(name).parts:
                    raise ValueError("분할 가중치 파일 이름을 확인하세요.")
                path = folder / name
                if not path.is_file() or not path.stat().st_size:
                    raise ValueError(f"분할 가중치 누락: {name}")
    elif not any((folder / name).is_file() and (folder / name).stat().st_size for name in ("model.safetensors", "pytorch_model.bin")):
        raise ValueError("model.safetensors 또는 pytorch_model.bin 가중치가 없습니다.")
    modules = folder / "modules.json"
    if modules.is_file():
        items = json.loads(modules.read_text(encoding="utf-8"))
        if not isinstance(items, list) or not all(isinstance(item, dict) for item in items):
            raise ValueError("modules.json은 모듈 목록이어야 합니다.")
        for item in items:
            path = item.get("path", "")
            if not isinstance(path, str) or Path(path).is_absolute() or '..' in Path(path).parts:
                raise ValueError("모델 모듈 경로를 확인하세요.")
            # Normalize는 벡터 길이를 1로 맞추는 계산만 한다. 저장할 가중치나
            # 설정이 없어서 BGE의 정상 캐시에도 2_Normalize 폴더가 없을 수 있다.
            # Pooling 등 실제 설정이 필요한 모듈은 계속 누락을 검사한다.
            needs_config = item.get("type") != "sentence_transformers.models.Normalize"
            if path and needs_config and not (folder / path / "config.json").is_file():
                raise ValueError(f"모델 모듈 설정 누락: {path}/config.json")
    return folder


def cached_snapshot(config, project=None):
    """정해진 모델·커밋의 완성된 캐시만 찾는다. 인터넷을 조회하거나 다른 커밋을 대신 쓰지 않는다."""
    project = Path(project or Path.cwd())
    roots = []
    if config.get("model_cache_dir"):
        roots.append(project / config["model_cache_dir"])
    for name in ("HF_HUB_CACHE", "SENTENCE_TRANSFORMERS_HOME"):
        if os.getenv(name): roots.append(Path(os.environ[name]))
    if os.getenv("HF_HOME"): roots += [Path(os.environ["HF_HOME"]), Path(os.environ["HF_HOME"]) / "hub"]
    roots.append(Path(os.getenv("XDG_CACHE_HOME", Path.home() / ".cache")) / "huggingface" / "hub")
    repo = "models--" + config["model_name"].replace("/", "--")
    for root in dict.fromkeys(roots):
        for parent in (root / repo, root / "hub" / repo):
            revision = config.get("revision")
            if not revision or not re.fullmatch(r"[0-9a-f]{40}", revision):
                ref = parent / "refs" / (revision or "main")
                revision = ref.read_text().strip() if ref.is_file() else None
            if not revision or not re.fullmatch(r"[0-9a-f]{40}", revision): continue
            path = parent / "snapshots" / revision
            try: return validate_folder(path)
            except (OSError, ValueError, TypeError): continue
    return None


def download_snapshot(config):
    """완성된 고정 버전이 있으면 그대로 쓴다. 없거나 불완전할 때만 HF에서 받는다.
    가중치는 모델 전용 data 폴더에 보관한다. .npy 벡터나 LightGBM 파일과 다르다.
    다운로드가 실패하면 오류를 전달하며 불완전한 파일을 준비 완료로 처리하지 않는다.
    """
    snapshot = cached_snapshot(config)
    if snapshot is not None:
        return snapshot
    from huggingface_hub import snapshot_download
    options = {}
    if config['model_name'] == 'BAAI/bge-m3':
        # SentenceTransformer의 dense 임베딩에 필요한 파일만 받는다.
        # 다른 실행 형식(ONNX)이나 별도 sparse/ColBERT 가중치는 받지 않는다.
        options['allow_patterns'] = [
            '*.json', 'pytorch_model.bin', 'pytorch_model.bin.index.json',
            'pytorch_model-*.bin', 'model.safetensors', 'model.safetensors.index.json',
            'model-*.safetensors', '*.model', '*.txt', '*.vocab',
            '1_Pooling/*',
        ]
    path = snapshot_download(repo_id=config['model_name'], revision=config.get('revision'),
                             cache_dir=config.get('model_cache_dir'), **options)
    validate_folder(path)
    snapshot = cached_snapshot(config)
    if snapshot is None:
        raise ValueError('다운로드한 모델의 고정 커밋 캐시를 확인할 수 없습니다.')
    return snapshot


@lru_cache(maxsize=8)
def _fingerprint(entries):
    """파일 이름+내용을 묶어 지문을 만든다. 파일 크기/수정 시각이 바뀌면 다시 계산한다."""
    digest = hashlib.sha256()
    for name, path, _size, _mtime in entries:
        digest.update(name.encode());digest.update(b'\0')
        with Path(path).open('rb') as stream:
            digest.update(hashlib.file_digest(stream, 'sha256').digest())
    return digest.hexdigest()


def fingerprint(folder):
    """설정·토크나이저·가중치 지문. 폴더 위치가 바뀌어도 같은 파일이면 같은 지문이다."""
    folder = validate_folder(folder)
    suffixes = {'.json','.safetensors','.bin','.model','.txt','.vocab','.tiktoken'}
    entries = []
    for path in sorted(folder.rglob('*')):
        relative = path.relative_to(folder)
        if path.is_file() and path.suffix in suffixes and not any(part.startswith('.') for part in relative.parts):
            stat = path.stat(); entries.append((relative.as_posix(),str(path.resolve()),stat.st_size,stat.st_mtime_ns))
    return _fingerprint(tuple(entries))


def prepare_local_config(config):
    """로컬 모델이 바뀌면 이전 벡터를 재사용하지 않는다. 전달된 기대 지문이 다르면 중단한다."""
    result = dict(config)
    if result.get('source_mode', 'cache_only') == 'local':
        path = result.get('local_model_dir')
        if not isinstance(path, str) or not path.strip(): raise ValueError('embedding.local_model_dir에 모델 폴더를 지정하세요.')
        actual = fingerprint(path)
        if result.get('weights_sha256') and result['weights_sha256'] != actual:
            raise ValueError('임베딩 모델 파일이 학습 당시 지문과 다릅니다. 같은 모델 폴더를 사용하세요.')
        result['weights_sha256'] = actual
        if not str(result.get('model_name', '')).startswith('local/'):
            result['model_name'] = 'local/' + Path(path).name
        result['revision'] = None
    return result


def resolve_source(config):
    """로더에 모델 위치와 오프라인 여부를 넘긴다. download 모드는 캐시를 우선 쓰고 누락된 모델만 준비한다."""
    mode = config.get('source_mode', 'cache_only')
    if mode not in SOURCE_MODES: raise ValueError('embedding.source_mode는 cache_only/download/local 중 하나입니다.')
    if mode == 'local':
        prepared = prepare_local_config(config)
        return str(Path(prepared['local_model_dir']).resolve()), True
    if mode == 'download': return str(download_snapshot(config)), True
    snapshot = cached_snapshot(config)
    if snapshot is None:
        raise FileNotFoundError('임베딩 모델이 없습니다. 작업실에서 기존 모델 폴더 또는 기본 모델 새로 받기를 선택하세요. '
                                'CLI: embedding.source_mode=download 또는 source_mode=local,local_model_dir=모델폴더. '
                                '모델 자료함: data/06_models/embedding_models/')
    return str(snapshot), True
