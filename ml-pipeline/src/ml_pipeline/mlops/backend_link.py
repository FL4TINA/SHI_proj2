"""아직 확정되지 않은 백엔드 규격을 설정으로 연결하는 교체 도구.

기본은 계획만 보여준다. 실행할 때만 관리자 토큰을 읽고 POST를 한 번 보낸 뒤
준비 상태와 버전을 확인한다. 이 모듈은 MLflow 별칭을 임의로 바꾸지 않는다.
"""
import json
import os
from pathlib import Path
import time
import urllib.error
import urllib.parse
import urllib.request

from ml_pipeline.mlops.handoff import validate_bundle, validate_samples


class BackendRejected(RuntimeError):
    """서버가 HTTP 실패를 확실히 응답했다. 성공 여부 미확인 상태와 구별한다."""


class BackendOutcomeUnknown(RuntimeError):
    """요청은 서버에 도착했을 수 있다. 중복 POST/자동 승격을 하지 않고 실제 상태를 확인한다."""


class NoRedirect(urllib.request.HTTPRedirectHandler):
    """관리자 토큰이 다른 주소로 전달되지 않도록 자동 리다이렉트를 막는다."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        """다른 위치로 따라가라는 응답은 호출자에게 실패로 돌려준다."""
        return None


def json_request(url, method="GET", body=None, headers=None, timeout=10):
    """JSON 요청 한 번. 오류에 요청 헤더·토큰·서버의 원문 응답을 노출하지 않는다."""
    data = None if body is None else json.dumps(body).encode("utf-8")
    request = urllib.request.Request(url, data=data, method=method,
                                     headers={"Content-Type": "application/json", **(headers or {})})
    try:
        with urllib.request.build_opener(NoRedirect()).open(request, timeout=timeout) as response:
            payload = response.read(1024 * 1024)
            return json.loads(payload) if payload else {}
    except urllib.error.HTTPError as error:
        raise BackendRejected(f"백엔드 {method} 실패: HTTP {error.code}") from None
    except (urllib.error.URLError, TimeoutError, OSError):
        raise BackendOutcomeUnknown(f"백엔드 {method} 결과 미확인: 연결/시간 초과") from None
    except (ValueError, UnicodeDecodeError):
        raise BackendOutcomeUnknown("백엔드가 JSON 응답을 반환하지 않았습니다.") from None


def backend_state(config, timeout=10):
    """현재 준비 상태와 실제 활성 버전을 읽는다. POST나 별칭 변경은 하지 않는다."""
    backend = config["backend"]
    base = backend["base_url"].rstrip("/")
    return (json_request(base + backend["ready_path"], timeout=timeout),
            json_request(base + backend["model_path"], timeout=timeout))


def response_field(payload, field):
    """model.version처럼 설정한 JSON 경로를 읽는다. 공식 응답 형식이 오면 설정만 바꾼다."""
    value = payload
    for key in field.split("."):
        if not isinstance(value, dict) or key not in value:
            raise ValueError(f"백엔드 응답에 설정한 항목이 없습니다: {field}")
        value = value[key]
    return value


def reload_backend(bundle, config, samples=None, expected=None, execute=False, version=None):
    """검증 → 관리자 reload → readyz/버전 확인을 연결한다.
    dry-run은 규격 대기 상태에서도 가능하다. execute는 규격 확정·토큰·실제 기대값이 필수다.
    실패 시 자동으로 같은 POST를 반복하거나 버전을 바꾸지 않는다. 확인된 이전 폴더/URI로
    이 명령을 다시 실행하는 것이 복구다. 기존 요청 유지 동작은 상대 백엔드도 구현해야 한다."""
    meta = json.loads((Path(bundle) / "meta.json").read_text(encoding="utf-8"))
    checked = validate_bundle(bundle)
    sample_config = config["samples"]
    backend = config["backend"]
    base = backend.get("base_url", "").rstrip("/")
    missing = []
    if not backend.get("contract_confirmed"):
        missing.append("백엔드 규격 확정")
    parsed = urllib.parse.urlsplit(base)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc or parsed.username or parsed.password or parsed.query or parsed.fragment:
        missing.append("인증정보가 들어 있지 않은 백엔드 HTTP(S) 주소")
    body = dict(backend.get("reload_body") or {})
    if version is not None:
        body["version"] = version
    target_version = body.get("version")
    if set(body) != {"version"} or not isinstance(target_version, str) or not target_version.isdigit():
        missing.append("확정된 reload 요청 본문: 숫자 문자열 version")
    token_env = backend.get("token_env", "MODEL_ADMIN_TOKEN")
    if not os.getenv(token_env):
        missing.append(f"관리자 토큰 환경변수 {token_env}")
    samples = samples or Path(bundle) / "validation/sample_10.csv"
    expected = expected or Path(bundle) / "validation/expected.json"
    if not Path(samples).is_file() or not Path(expected).is_file():
        missing.append("담당자 제공 sample_10.csv와 expected.json")
    plan = {"dry_run": not execute, "model_version": target_version, "bundle_version": meta["model_version"], "bundle": str(Path(bundle).resolve()),
            "structure_passed": checked["structure_passed"], "deployable": checked["deployable"],
            "blocked_by": checked["reasons"] + missing,
            "steps": ["폴더/해시/학습환경 확인", "샘플 기대 결과 비교", "POST reload", "GET readyz", "GET model 버전 비교"],
            "backend_url": base or None}
    if not execute:
        return plan
    if missing:
        raise ValueError("교체 연결 준비 미완료: " + "; ".join(missing))
    validate_bundle(bundle, require_ready=True, check_environment=True)
    sample_check = validate_samples(bundle, samples, expected, count=sample_config["count"], tolerance=sample_config["tolerance"])
    if not sample_check["passed"]:
        raise ValueError("샘플 기대 결과가 다릅니다. 서버를 교체하지 않았습니다.")
    paths = {key: backend[key] for key in ("reload_path", "ready_path", "model_path")}
    if any(not isinstance(path, str) or not path.startswith("/") or path.startswith("//") or "?" in path or "#" in path for path in paths.values()):
        raise ValueError("API 경로는 /로 시작하는 같은 서버의 경로여야 합니다.")
    timeout = float(backend["timeout_seconds"])
    poll = float(backend["poll_seconds"])
    if not 0 < timeout <= 600 or not .1 <= poll <= 10:
        raise ValueError("교체 확인 제한은 1~600초, 점검 간격은 0.1~10초여야 합니다.")
    # POST 전에 이전 버전과 기존 서비스가 응답하는지 확인한다.
    prior = json_request(base + paths["model_path"], timeout=min(timeout, 10))
    previous = response_field(prior, backend["version_field"])
    headers = {backend["token_header"]: backend.get("token_prefix", "Bearer ") + os.environ[token_env]}
    deadline = time.monotonic() + timeout
    try:
        reloaded = json_request(base + paths["reload_path"], "POST", body=body, headers=headers, timeout=timeout)
    except BackendOutcomeUnknown:
        # 서버가 나중에 교체를 완료할 수도 있다. POST는 반복하지 않고 GET으로만 확인한다.
        recovery_deadline = time.monotonic() + min(10, timeout)
        while time.monotonic() < recovery_deadline:
            try:
                ready, running = backend_state(config, timeout=min(2, max(.1, recovery_deadline - time.monotonic())))
                if (ready.get("status") == "ready" and not running.get("reloading", False)
                        and str(response_field(running, backend["version_field"])) == target_version
                        and str(response_field(running, backend.get("bundle_version_field", "bundle_version"))) == str(meta["model_version"])):
                    return {**plan, "blocked_by": [], "verified": True, "previous_version": previous,
                            "active_version": target_version, "sample_validation": sample_check, "reconciled_after_timeout": True}
            except (RuntimeError, ValueError):
                pass
            time.sleep(min(poll, max(0, recovery_deadline - time.monotonic())))
        raise BackendOutcomeUnknown("reload 요청 결과 미확인. POST를 반복하거나 승격하지 말고 실제 활성 버전을 확인하세요.") from None
    if reloaded.get("status") != "reloaded" or str(reloaded.get("model_version")) != target_version:
        raise RuntimeError("reload 응답이 목표 버전의 교체 성공을 확인하지 않았습니다.")
    last_reason = "준비 상태 대기"
    while time.monotonic() < deadline:
        try:
            remaining = max(.1, min(10, deadline - time.monotonic()))
            readiness = json_request(base + paths["ready_path"], timeout=remaining)
            if readiness.get("status") != "ready":
                raise ValueError("백엔드 준비 상태가 ready가 아닙니다.")
            running = json_request(base + paths["model_path"], timeout=remaining)
            actual = str(response_field(running, backend["version_field"]))
            if actual == target_version:
                loaded_bundle = response_field(running, backend.get("bundle_version_field", "bundle_version"))
                if str(loaded_bundle) != str(meta["model_version"]):
                    raise RuntimeError("지정 버전은 응답했지만 검증한 전달 묶음과 다릅니다.")
                return {**plan, "blocked_by": [], "verified": True, "previous_version": previous,
                        "active_version": actual, "sample_validation": sample_check}
            last_reason = "응답은 정상이지만 목표 모델 버전과 다름"
        except (RuntimeError, ValueError) as error:
            last_reason = str(error)
        time.sleep(min(poll, max(0, deadline - time.monotonic())))
    raise RuntimeError("reload 후 목표 버전을 확인하지 못했습니다: " + last_reason +
                       ". 자동 재호출하지 않습니다. 이전 폴더/모델 URI와 서비스 상태를 확인하세요.")
