"""웹에서는 모델 파일 목록만 확인한다. 다운로드와 큰 파일 지문 계산은 학습 실행기가 맡는다."""
from pathlib import Path
import re
from semcache_core.model_assets import cached_snapshot, validate_folder, prepare_local_config, download_snapshot

STORE = Path("data/06_models/embedding_models")


def local_folder(project, identifier):
    """사용자가 넣은 자료함의 하위 폴더만 선택한다. 호스트의 임의 경로를 받지 않는다."""
    if not isinstance(identifier, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,99}", identifier):
        raise ValueError("모델 폴더 이름은 영문·숫자·밑줄·하이픈으로 지정하세요.")
    store = (Path(project) / STORE).resolve()
    path = store / identifier
    if not path.resolve().is_relative_to(store):
        raise ValueError("모델 자료함 밖의 폴더는 선택할 수 없습니다.")
    # Hugging Face 캐시 전체 폴더는 실제 모델이 snapshots/<커밋> 아래에 있다.
    if not (path / "config.json").is_file() and (path / "snapshots").is_dir():
        snapshots = path / "snapshots"
        selected = None
        ref = path / "refs/main"
        if ref.is_file():
            commit = ref.read_text(encoding="utf-8").strip()
            if re.fullmatch(r"[a-fA-F0-9]{40}", commit):
                selected = snapshots / commit
        if selected is None:
            candidates = [folder for folder in snapshots.iterdir() if folder.is_dir() and re.fullmatch(r"[a-fA-F0-9]{40}", folder.name)]
            if len(candidates) != 1:
                raise ValueError("캐시에 여러 버전이 있습니다. refs/main을 유지하거나 사용할 snapshot을 별도 모델 폴더로 복사하세요.")
            selected = candidates[0]
        if not selected.resolve().is_relative_to(path.resolve()):
            raise ValueError("모델 자료함 밖의 snapshot은 선택할 수 없습니다.")
        path = selected
    validate_folder(path)
    return path


def model_status(project, config):
    """완성된 캐시와 사용자 모델 폴더를 표시한다. 모델 가중치는 읽거나 내려받지 않는다."""
    project = Path(project).resolve()
    store = project / STORE
    models = []
    if store.is_dir():
        for path in sorted(store.iterdir()):
            if not path.is_dir() or path.name.startswith('.'): continue
            try:
                resolved = local_folder(project, path.name)
                models.append({"id": path.name, "ready": True, "path": resolved.relative_to(Path(project)).as_posix()})
            except (ValueError, OSError, TypeError) as error:
                models.append({"id": path.name, "ready": False, "error": str(error)})
    configured_id = None
    if config.get("source_mode") == "local" and config.get("local_model_dir"):
        configured = (Path(project) / config["local_model_dir"]).resolve()
        try: configured_id = configured.relative_to(store.resolve()).parts[0]
        except (ValueError, IndexError): pass
    snapshot = cached_snapshot(config, project)
    return {"model_name": config['model_name'], "revision": config.get('revision'),
            "cached": snapshot is not None, "folder": STORE.as_posix(), "models": models,
            "configured_mode": config.get('source_mode', 'cache_only'), "configured_local_id": configured_id,
            "container_folder": store.resolve().as_posix()}


def choose_model(project, config, choice=None):
    """사용자의 선택을 설정으로 바꾼다. 기본 다운로드 허용 설정은 모델이 없는 PC에서도 예약할 수 있다."""
    result = dict(config)
    if choice is None:
        mode = result.get('source_mode', 'cache_only')
        if mode == 'local':
            # YAML로 지정한 경로는 CLI에서 쓸 수 있지만 웹은 등록된 자료함 안만 허용한다.
            configured = (Path(project) / (result.get('local_model_dir') or '')).resolve()
            try: identifier = configured.relative_to((Path(project) / STORE).resolve()).parts[0]
            except (ValueError, IndexError): raise ValueError('웹에서는 모델 자료함 안의 폴더를 선택하세요.')
            path = local_folder(project, identifier)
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
        if cached_snapshot(config) is None:
            print('임베딩 모델 준비: 누락된 고정 버전 BGE를 Hugging Face에서 받습니다.', flush=True)
        else:
            print('임베딩 모델 준비: 기존 가중치를 오프라인으로 재사용합니다.', flush=True)
        download_snapshot(config)
        # 이후 노드는 검증된 파일만 읽는다. 모델 이름/커밋과 계산 규칙은 유지한다.
        return {**config, 'source_mode': 'cache_only'}
    if config.get('source_mode', 'cache_only') == 'local':
        print('임베딩 모델 준비: 로컬 가중치 지문을 확인합니다.', flush=True)
        return prepare_local_config(config)
    if cached_snapshot(config) is None:
        raise ValueError('선택했던 임베딩 캐시가 사라졌습니다. 모델 폴더 또는 다운로드를 다시 선택하세요.')
    print('임베딩 모델 준비: 기존 가중치를 재사용합니다.', flush=True)
    return dict(config)
