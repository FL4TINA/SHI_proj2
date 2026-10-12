"""완성한 상태 파일 저장·읽기와 실행 ID 검사. 웹·실행기·MLflow가 같은 규칙을 사용한다."""
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import tempfile


def atomic_json(path, value):
    """입력: 저장 경로와 Python 값.
    처리: 한글을 보존한 JSON 문자열로 바꾸어 atomic_text로 저장한다.
    출력: 중간 내용이 아니라 완성된 JSON 파일."""
    atomic_text(path, json.dumps(value, ensure_ascii=False, indent=2))


def atomic_text(path, content):
    """입력: 경로와 저장할 문자열.
    처리: 같은 폴더의 임시 파일에 먼저 기록하고 완성 후 목표 파일로 교체한다.
    저장 도중의 절반짜리 설정이나 실행 상태가 읽히지 않게 한다."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(content)
        temporary.replace(path)
    finally:
        # 디스크 쓰기나 교체가 실패해도 기존 파일은 남기고 이번 임시 파일만 지운다.
        if temporary is not None:
            temporary.unlink(missing_ok=True)



def clock():
    """현재 UTC 시각을 ISO 형식 문자열로 반환한다.
    웹 실행의 생성·시작·완료 시각을 같은 기준으로 기록할 때 쓴다."""
    return datetime.now(timezone.utc).isoformat()


def valid_id(value):
    """상위 폴더를 지정하지 못하도록 실행/자료 ID를 32자리로 제한한다."""
    if not isinstance(value, str) or not re.fullmatch(r"[a-f0-9]{32}", value):
        raise ValueError("자료 또는 실험 ID가 잘못되었습니다.")
    return value


def read_json(path, default=None):
    """상태 파일이 없으면 기본값을 반환한다. 저장은 atomic_json으로 완성한 뒤 교체한다."""
    # 호스트와 컨테이너가 상태 파일을 교체하는 순간 없어질 수 있다. 없는 기록은 기본값으로 읽는다.
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return default


def age_seconds(value):
    """UTC 기록이 몇 초 전인지 계산한다. 잘못된 기록은 실행 중으로 판단하지 않는다."""
    try:
        return (datetime.now(timezone.utc) - datetime.fromisoformat(value)).total_seconds()
    except (TypeError, ValueError):
        return float("inf")
