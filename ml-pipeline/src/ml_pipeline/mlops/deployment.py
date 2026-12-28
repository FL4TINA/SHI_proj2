"""모델 교체와 MLflow 승격을 한 작업으로 묶는다. 실행은 명시적 --execute에서만 한다."""
from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import tempfile
import uuid

from .backend_link import backend_state, json_request, reload_backend, response_field
from .handoff import fetch_bundle, file_hash, validate_bundle
from .registry import promote


@contextmanager
def deployment_lock(directory, registry_uri, model_name):
    """같은 저장소·모델의 배포를 한 번에 하나만 허용한다. 모든 배포자가 같은 폴더를 공유해야 한다.
    잠금 파일은 남겨 둔다. 지우면 서로 다른 파일을 잠그는 경쟁이 생긴다. 프로세스 종료 시 OS가 해제한다."""
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    key = hashlib.sha256((str(registry_uri) + "\0" + model_name).encode()).hexdigest()
    with (directory / (key + ".lock")).open("a+b") as stream:
        if os.name == "nt":
            import msvcrt
            stream.seek(0, 2)
            if stream.tell() == 0:
                stream.write(b"0"); stream.flush()
            stream.seek(0)
            try:
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError:
                raise RuntimeError("다른 배포 작업이 진행 중입니다.") from None
        else:
            import fcntl
            try:
                fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise RuntimeError("다른 배포 작업이 진행 중입니다.") from None
        try:
            yield
        finally:
            if os.name == "nt":
                stream.seek(0); msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(stream, fcntl.LOCK_UN)


def aliases(client, name):
    """변할 수 있는 champion/previous만 스냅샷으로 읽는다. candidate는 버전 번호로 고정한다."""
    current = client.get_registered_model(name).aliases
    return {key: str(current[key]) if current.get(key) is not None else None for key in ("champion", "previous")}


def pending_deployments(directory, registry_uri, name):
    """강제 종료/통신 단절 후의 미완료 기록이 있으면 새 배포로 덮어쓰지 않는다."""
    registry_hash = hashlib.sha256(str(registry_uri).encode()).hexdigest()
    pending = []
    for path in Path(directory).glob("*.json"):
        state = json.loads(path.read_text())
        if state.get("model_name") == name and state.get("registry_sha256") == registry_hash and state.get("status") not in {"completed", "rolled_back", "cancelled"}:
            pending.append(path)
    return pending


def reconcile_deployment(identifier, config, client, name, lock_directory, registry_uri):
    """서버/별칭이 확실히 대상 또는 이전 상태일 때만 미완료 기록을 정리한다. POST/승격은 하지 않는다."""
    if len(identifier) != 32 or any(char not in "0123456789abcdef" for char in identifier):
        raise ValueError("deployment id는 기록에 있는 32자리 소문자 hex 값이어야 합니다.")
    with deployment_lock(lock_directory, registry_uri, name):
        path = Path(lock_directory) / (identifier + ".json")
        state = json.loads(path.read_text())
        if state["model_name"] != name or state["registry_sha256"] != hashlib.sha256(str(registry_uri).encode()).hexdigest():
            raise ValueError("다른 모델/등록 서버의 배포 기록입니다.")
        snapshot = state["previous_aliases"]
        expected = {"champion": state["target_version"], "previous": snapshot["champion"] if snapshot["champion"] and snapshot["champion"] != state["target_version"] else snapshot["previous"]}
        current = aliases(client, name)
        if current == expected:
            verify_active(config, state["target_version"], state["target_bundle"])
            state["status"] = "completed"
        elif snapshot["champion"] and current == snapshot:
            verify_active(config, snapshot["champion"], state["previous_bundle"])
            state["status"] = "rolled_back"
        else:
            raise RuntimeError("서버와 별칭이 일치하는 복구 상태가 아닙니다. 기록을 완료로 바꾸지 않았습니다.")
        record(path, state)
        return {"deployment_id": identifier, "status": state["status"], "verified": True}


def restore_aliases(client, name, snapshot):
    """실패 전에 있던 별칭을 복원한다. 없던 별칭은 삭제하고 다시 읽어 확인한다."""
    current = aliases(client, name)
    for key, version in snapshot.items():
        if current[key] == version:
            continue
        if version is None:
            client.delete_registered_model_alias(name, key)
        else:
            client.set_registered_model_alias(name, key, version)
    if aliases(client, name) != snapshot:
        raise RuntimeError("이전 MLflow 별칭 복구를 확인하지 못했습니다.")


def record(path, state):
    """배포 단계·버전만 원자적으로 저장한다. 토큰·고객 문장·요청 헤더는 기록하지 않는다."""
    state["updated_at"] = datetime.now(timezone.utc).isoformat()
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(path)


def verify_active(config, version, bundle_version):
    """ready·등록 번호·실제 파일 식별자를 다시 확인한다. 교체 중 상태는 완료로 처리하지 않는다."""
    ready, running = backend_state(config)
    backend = config["backend"]
    if (ready.get("status") != "ready" or running.get("reloading", False)
            or str(response_field(running, backend["version_field"])) != str(version)
            or str(response_field(running, backend.get("bundle_version_field", "bundle_version"))) != str(bundle_version)):
        raise RuntimeError("준비 상태/실제 활성 버전이 배포 대상과 다릅니다.")
    return running


def deploy_backend(bundle, config, policy, client, name, version, lock_directory, registry_uri, execute=False):
    """검증→교체→활성 확인→승격→재확인. 실패 시 확실한 상태에서만 이전 모델/별칭을 복구한다.
    HTTP와 MLflow는 한 트랜잭션이 아니다. 통신 단절·최초 배포의 이전 모델 부재는 수동 확인 상태로 남긴다."""
    plan = reload_backend(bundle, config, version=str(version))
    if not execute:
        return {**plan, "deployment_steps": ["공유 배포 잠금", "등록 artifact 일치 검사", "교체", "활성 확인", "승격", "재확인/실패 복구"]}
    if plan["blocked_by"]:
        raise ValueError("배포 준비 미완료: " + "; ".join(plan["blocked_by"]))
    with deployment_lock(lock_directory, registry_uri, name), tempfile.TemporaryDirectory(prefix="deployment-check-") as temporary:
        if pending_deployments(lock_directory, registry_uri, name):
            raise RuntimeError("미완료 배포 기록이 있습니다. 실제 서버/별칭을 확인하고 reconcile-deployment로 정리하세요.")
        snapshot = aliases(client, name)
        received = Path(temporary) / "candidate"
        fetch_bundle(f"models:/{name}/{version}", received)
        validate_bundle(received, require_ready=True, check_environment=True)
        if file_hash(received / "meta.json") != file_hash(Path(bundle) / "meta.json"):
            raise ValueError("검증한 묶음이 요청된 등록 버전의 artifact와 다릅니다.")
        # 운영 품질 기준을 HTTP 교체 전에 확인한다. 이 단계에서는 별칭을 바꾸지 않는다.
        promote(client, name, version, policy, apply=False)
        prior_bundle = None
        if snapshot["champion"]:
            prior_bundle = Path(temporary) / "previous"
            fetch_bundle(f"models:/{name}/{snapshot['champion']}", prior_bundle)
            validate_bundle(prior_bundle, require_ready=True, check_environment=True)
            prior_meta = json.loads((prior_bundle / "meta.json").read_text())
            verify_active(config, snapshot["champion"], prior_meta["model_version"])
        else:
            backend = config["backend"]
            prior = json_request(backend["base_url"].rstrip("/") + backend["model_path"])
            if response_field(prior, backend["version_field"]) is not None or prior.get("reloading", False):
                raise RuntimeError("Champion이 없는데 활성/교체 모델이 있습니다. 초기 상태를 먼저 확인하세요.")
        state = {"id": uuid.uuid4().hex, "model_name": name, "target_version": str(version),
                 "registry_sha256": hashlib.sha256(str(registry_uri).encode()).hexdigest(),
                 "target_bundle": plan["bundle_version"], "previous_aliases": snapshot,
                 "previous_bundle": prior_meta["model_version"] if prior_bundle is not None else None, "status": "prepared"}
        journal = Path(lock_directory) / (state["id"] + ".json")
        record(journal, state)
        attempted = False
        try:
            if aliases(client, name) != snapshot:
                raise RuntimeError("준비 중 MLflow 별칭이 바뀌었습니다.")
            attempted = True
            state["status"] = "reloading"; record(journal, state)
            result = reload_backend(bundle, config, execute=True, version=str(version))
            verify_active(config, version, plan["bundle_version"])
            if aliases(client, name) != snapshot:
                raise RuntimeError("교체 중 MLflow 별칭이 바뀌었습니다.")
            state["status"] = "promoting"; record(journal, state)
            promotion = promote(client, name, version, policy)
            verify_active(config, version, plan["bundle_version"])
            expected = {"champion": str(version), "previous": snapshot["champion"] if snapshot["champion"] and snapshot["champion"] != str(version) else snapshot["previous"]}
            if aliases(client, name) != expected:
                raise RuntimeError("승격 후 MLflow 별칭이 예상과 다릅니다.")
            state["status"] = "completed"; record(journal, state)
            return {**result, "promoted": True, "promotion": promotion, "deployment_id": state["id"]}
        except Exception as error:
            state.update(status="recovery_required", error_type=type(error).__name__)
            try:
                if attempted:
                    ready, running = backend_state(config)
                    backend = config["backend"]
                    active = str(response_field(running, backend["version_field"]))
                    if ready.get("status") != "ready" or running.get("reloading", False):
                        raise RuntimeError("서버 상태가 미확인/교체 중입니다. POST를 반복하지 않습니다.")
                    expected = {"champion": str(version), "previous": snapshot["champion"] if snapshot["champion"] and snapshot["champion"] != str(version) else snapshot["previous"]}
                    current = aliases(client, name)
                    if current not in (snapshot, expected, {**snapshot, "previous": snapshot["champion"]}):
                        raise RuntimeError("다른 작업이 별칭을 바꿨습니다. 덮어쓰지 않습니다.")
                    if active == str(version):
                        if prior_bundle is None:
                            raise RuntimeError("최초 배포에는 복구할 이전 모델이 없습니다.")
                        if str(response_field(running, backend.get("bundle_version_field", "bundle_version"))) != str(plan["bundle_version"]):
                            raise RuntimeError("활성 모델의 파일 식별자가 다릅니다.")
                        reload_backend(prior_bundle, config, execute=True, version=snapshot["champion"])
                        verify_active(config, snapshot["champion"], prior_meta["model_version"])
                    elif snapshot["champion"] and active == snapshot["champion"]:
                        verify_active(config, snapshot["champion"], prior_meta["model_version"])
                    else:
                        raise RuntimeError("활성 모델이 이전/대상 버전과 다릅니다.")
                    restore_aliases(client, name, snapshot)
                state["status"] = "rolled_back" if attempted else "cancelled"
            except Exception as recovery:
                state["recovery_error_type"] = type(recovery).__name__
            record(journal, state)
            raise RuntimeError(f"배포 실패: {state['status']}. 기록: {journal}") from error
