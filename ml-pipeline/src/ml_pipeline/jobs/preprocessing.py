"""웹 서버와 별도로 한 번의 전처리 실행을 관리하는 작업 프로세스.
페이지를 닫거나 서버를 다시 켜도 실행 기록을 파일에서 다시 확인할 수 있다."""

import json
from pathlib import Path
import subprocess
import sys

from ml_pipeline.jobs.storage import atomic_json, clock


def main():
    """입력: 명령줄로 받은 실행별 작업 폴더.
    처리: 상태를 running으로 바꾸고 해당 설정 사본으로 Kedro 전처리만 실행한다.
    종료 코드를 보고 completed/failed를 기록하고, 사용자의 cancelled 상태는 유지한다.
    출력: 실행 상태 JSON과 pipeline.log. 마지막에 해당 실행의 잠금을 해제한다."""
    job = Path(sys.argv[1]).resolve()
    state_path = job / "job.json"
    state = json.loads(state_path.read_text())
    state.update(status="running", started=clock())
    atomic_json(state_path, state)
    try:
        with (job / "pipeline.log").open("wb") as log:
            result = subprocess.run([sys.executable, "-m", "kedro", "run", "--pipelines", "data_processing",
                                     "--conf-source", str(job / "conf")], stdout=log, stderr=subprocess.STDOUT)
        state.update(status="completed" if result.returncode == 0 else "failed", returncode=result.returncode)
    except Exception as error:
        state.update(status="failed", error=str(error))
    finally:
        # 사용자가 중지를 눌렀다면 작업 종료 기록이 cancelled 상태를 덮어쓰지 않게 한다.
        latest = json.loads(state_path.read_text())
        if latest["status"] == "cancelled":
            state = latest
        state["finished"] = clock()
        atomic_json(state_path, state)
        lock = job.parent / "active.lock"
        if lock.exists() and lock.read_text().strip() == job.name:
            lock.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
