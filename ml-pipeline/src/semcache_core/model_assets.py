"""임베딩 가중치 입구. 모델이 없을 때 허락 없이 다운로드하지 않는다.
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
            # Normalize처럼 저장할 설정이 없는 모듈은 폴더 자체가 없을 수 있다 (bge-m3 공식 저장소에도 2_Normalize 폴더가 없다)
            if path and not str(item.get("type", "")).endswith("Normalize") and not (folder / path / "config.json").is_file():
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
    """로더에 모델 위치와 오프라인 여부를 넘긴다. 다운로드는 명시적으로 선택한 경우만 허용한다."""
    mode = config.get('source_mode', 'cache_only')
    if mode not in SOURCE_MODES: raise ValueError('embedding.source_mode는 cache_only/download/local 중 하나입니다.')
    if mode == 'local':
        prepared = prepare_local_config(config)
        return str(Path(prepared['local_model_dir']).resolve()), True
    if mode == 'download': return config['model_name'], False
    snapshot = cached_snapshot(config)
    if snapshot is None:
        raise FileNotFoundError('임베딩 모델이 없습니다. 작업실에서 기존 모델 폴더 또는 기본 모델 새로 받기를 선택하세요. '
                                'CLI: embedding.source_mode=download 또는 source_mode=local,local_model_dir=모델폴더. '
                                '모델 자료함: data/06_models/embedding_models/')
    return str(snapshot), True
