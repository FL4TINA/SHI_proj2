"""웹에서는 모델 파일 목록만 확인한다. 다운로드와 큰 파일 지문 계산은 학습 실행기가 맡는다."""
from pathlib import Path
import re
from semcache_core.model_assets import cached_snapshot, validate_folder, prepare_local_config

STORE = Path("data/06_models/embedding_models")


def local_folder(project, identifier):
    """사용자가 넣은 자료함의 하위 폴더만 선택한다. 호스트의 임의 경로를 받지 않는다."""
    if not isinstance(identifier, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,99}", identifier):
        raise ValueError("모델 폴더 이름은 영문·숫자·밑줄·하이픈으로 지정하세요.")
    store = (Path(project) / STORE).resolve()
    path = store / identifier
    if not path.resolve().is_relative_to(store):
        raise ValueError("모델 자료함 밖의 폴더는 선택할 수 없습니다.")
    validate_folder(path)
    return path


def model_status(project, config):
    """완성된 캐시와 사용자 모델 폴더를 표시한다. 모델 가중치는 읽거나 내려받지 않는다."""
    store = Path(project) / STORE
    models = []
    if store.is_dir():
        for path in sorted(store.iterdir()):
            if not path.is_dir() or path.name.startswith('.'): continue
            try:
                local_folder(project, path.name)
                models.append({"id": path.name, "ready": True})
            except (ValueError, OSError, TypeError) as error:
                models.append({"id": path.name, "ready": False, "error": str(error)})
    snapshot = cached_snapshot(config, project)
    return {"model_name": config['model_name'], "revision": config.get('revision'),
            "cached": snapshot is not None, "folder": STORE.as_posix(), "models": models,
            "configured_mode": config.get('source_mode', 'cache_only')}


def choose_model(project, config, choice=None):
    """사용자의 선택을 설정으로 바꾼다. 모델이 없는데 선택도 없으면 예약 전에 멈춘다."""
    result = dict(config)
    if choice is None:
        mode = result.get('source_mode', 'cache_only')
        if mode == 'local':
            # YAML로 지정한 경로는 CLI에서 쓸 수 있지만 웹은 등록된 자료함 안만 허용한다.
            identifier = Path(result.get('local_model_dir') or '').name
            path = local_folder(project, identifier)
            configured = (Path(project) / result['local_model_dir']).resolve()
            if configured != path.resolve(): raise ValueError('웹에서는 모델 자료함 안의 폴더를 선택하세요.')
            choice = {'mode': 'local', 'local_id': identifier}
        else: choice = {'mode': mode}
    if not isinstance(choice, dict) or set(choice) - {'mode', 'local_id'}:
        raise ValueError('임베딩 모델 선택을 확인하세요.')
    mode = choice.get('mode')
    if mode not in {'cache_only', 'download', 'local'}:
        raise ValueError('기존 모델 폴더 또는 기본 모델 새로 받기를 선택하세요.')
    if mode != 'local' and 'local_id' in choice:
        raise ValueError('폴더 이름은 로컬 모델 선택에만 사용합니다.')
    result.pop('weights_sha256', None)
    result.update(source_mode=mode, local_model_dir=None)
    if mode == 'local':
        path = local_folder(project, choice.get('local_id'))
        result.update(local_model_dir=path.relative_to(Path(project).resolve()).as_posix(),
                      model_name='local/' + path.name, revision=None)
    elif mode == 'cache_only' and cached_snapshot(result, project) is None:
        raise ValueError('임베딩 모델이 없습니다. 모델 폴더에 넣기 또는 기본 BGE 새로 받기를 선택하세요.')
    return result, choice


def prepare_assets(config):
    """학습 시작 전에 선택한 가중치를 준비한다. 다운로드 허락은 실험 설정에 기록된다."""
    if config.get('source_mode', 'cache_only') == 'download':
        from huggingface_hub import snapshot_download
        print('임베딩 모델 준비: 사용자가 선택한 기본 모델을 다운로드합니다.', flush=True)
        path = snapshot_download(repo_id=config['model_name'], revision=config.get('revision'),
                                 cache_dir=config.get('model_cache_dir'))
        validate_folder(path)
        # 이후 노드는 완성된 캐시를 오프라인으로 재사용한다. 설정 지문은 같은 모델/커밋이다.
        result = {**config, 'source_mode': 'cache_only'}
        if cached_snapshot(result) is None:
            raise ValueError('다운로드한 모델의 고정 커밋 캐시를 확인할 수 없습니다.')
        return result
    if config.get('source_mode', 'cache_only') == 'local':
        print('임베딩 모델 준비: 로컬 가중치 지문을 확인합니다.', flush=True)
        return prepare_local_config(config)
    if cached_snapshot(config) is None:
        raise ValueError('선택했던 임베딩 캐시가 사라졌습니다. 모델 폴더 또는 다운로드를 다시 선택하세요.')
    print('임베딩 모델 준비: 기존 가중치를 재사용합니다.', flush=True)
    return dict(config)
