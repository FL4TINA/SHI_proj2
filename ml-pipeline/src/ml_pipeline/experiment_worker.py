"""웹에서 예약한 실험을 GPU/CPU 학습 컨테이너에서 실행한다.
웹 서버에 Docker 권한을 주지 않고 공유 data 폴더의 예약만 읽는다.
한 실행기는 학습 하나씩 처리하고 중지 요청도 자기 자식 프로세스에만 적용한다."""
import argparse
from contextlib import contextmanager
import json
import logging
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import time
import uuid

from ml_pipeline.web.editor import atomic_json, atomic_text, clock
from ml_pipeline.web.workbench import Workbench, age_seconds, read_json, valid_id

logger = logging.getLogger(__name__)


@contextmanager
def environment(values):
    """실험 전용 환경변수를 잠시 적용하고 호출자의 기존 값을 끝난 뒤 복원한다."""
    previous = {key: os.environ.get(key) for key in values}
    os.environ.update(values)
    try:
        yield
    finally:
        for key, value in previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def run_job(project, identifier):
    """격리된 설정 사본으로 실제 Kedro 학습을 실행한다. 테스트도 같은 진입점을 사용한다."""
    from kedro.framework.session import KedroSession
    from kedro.framework.startup import bootstrap_project
    bench = Workbench(project)
    folder = bench.job_path(identifier)
    state = read_json(folder / "job.json")
    if (folder / "cancel.requested").exists():
        state.update(status="cancelled", finished=clock())
        atomic_json(folder / "job.json", state)
        return
    state.update(status="running", started=clock())
    atomic_json(folder / "job.json", state)
    previous_directory = Path.cwd()
    os.chdir(bench.project)
    try:
        if state["mode"] == "full":
            import yaml
            from ml_pipeline.web.embedding_models import prepare_assets
            config_path = folder / "conf/base/parameters.yml"
            parameters = yaml.safe_load(config_path.read_text(encoding="utf-8"))
            parameters["embedding"] = prepare_assets(parameters["embedding"])
            atomic_text(config_path, yaml.safe_dump(parameters, allow_unicode=True))
        bootstrap_project(bench.project)
        with environment({"ML_PIPELINE_WEB_JOB_ID": identifier, "ML_PIPELINE_RUN_NAME": state["name"], "KEDRO_DISABLE_TELEMETRY": "1"}):
            with KedroSession.create(project_path=bench.project, conf_source=str(folder / "conf")) as session:
                session.run(pipeline_names=state["pipelines"])
        state.update(status="completed")
    except Exception as error:
        state.update(status="failed", error=f"{type(error).__name__}: {error}")
        raise
    finally:
        if (folder / "cancel.requested").exists():
            state["status"] = "cancelled"
        state["finished"] = clock()
        atomic_json(folder / "job.json", state)
        os.chdir(previous_directory)


class ExperimentWorker:
    """학습 예약을 한 번에 하나씩 실행하는 담당자. 상태 신호로 웹에 준비 여부를 알려 준다."""

    def __init__(self, project, device):
        """CPU 또는 CUDA 장치를 지정하고 실행기 고유 ID를 만든다."""
        self.project = Path(project).resolve()
        self.bench = Workbench(self.project)
        self.device = device
        self.identifier = uuid.uuid4().hex
        self.heartbeat_path = self.bench.jobs / "workers" / (self.identifier + ".json")
        self.stopping = False
        self.ready = False
        self.active = None
        self.process = None

    def heartbeat(self):
        """학습이 길어도 웹이 실행기 생존을 알 수 있게 짧은 JSON 신호를 갱신한다."""
        atomic_json(self.heartbeat_path, {"id": self.identifier, "device": self.device, "ready": self.ready,
                                         "updated": clock(), "job": self.active, "host": socket.gethostname(),
                                         "capabilities": ["fast_training", "architecture_comparison", "seven_model_comparison", "model_specific_settings", "model_selection", "composite_candidates", "qa_20261008", "embedding_sources", "full"]})

    def claim(self):
        """같은 자료 드라이브를 보는 실행기가 겹쳐도 O_EXCL 잠금으로 실험 하나만 가져간다."""
        self.recover()
        for path in sorted(self.bench.jobs.glob("*/job.json"), key=lambda item: item.stat().st_mtime):
            state = read_json(path)
            if state.get("status") not in ("queued", "queued_compare", "queued_models", "queued_model_settings", "queued_model_selection", "queued_composite_candidates", "queued_qa20261008", "queued_embedding_source") or state.get("device") != self.device:
                continue
            folder = path.parent
            if (folder / "cancel.requested").exists():
                continue
            try:
                descriptor = os.open(folder / "claim.json", os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            except FileExistsError:
                continue
            with os.fdopen(descriptor, "w") as stream:
                json.dump({"worker": self.identifier, "created": clock()}, stream)
            return folder
        return None

    def recover(self):
        """이전 실행기가 사라진 작업을 실패로 남긴다. 작업을 몰래 재학습하지 않는다."""
        for path in self.bench.jobs.glob("*/claim.json"):
            claim = read_json(path)
            owner = read_json(self.bench.jobs / "workers" / (claim["worker"] + ".json"), {})
            if claim["worker"] == self.identifier or age_seconds(claim.get("created")) < 45 or age_seconds(owner.get("updated")) < 25:
                continue
            state = read_json(path.parent / "job.json")
            # 다른 장치의 작업 복구는 그 장치 실행기가 담당한다. CPU 검증과 GPU 학습이 섞이지 않는다.
            if state and state.get("device") != self.device:
                continue
            if state and state["status"] in ("queued", "queued_compare", "queued_models", "queued_model_settings", "queued_model_selection", "queued_composite_candidates", "queued_qa20261008", "queued_embedding_source", "running"):
                state.update(status="failed", finished=clock(), error="학습 실행기가 종료되었습니다. 저장된 설정을 확인하고 다시 실행하세요.")
                atomic_json(path.parent / "job.json", state)
                self.end_tracking(path.parent, "FAILED")

    def end_tracking(self, folder, status):
        """프로세스 강제 종료로 남은 RUNNING 실험만 FAILED/KILLED로 정리한다."""
        tracking = read_json(folder / "tracking.json", {})
        if tracking.get("run_id"):
            try:
                from mlflow import MlflowClient
                client = MlflowClient(tracking_uri=tracking["tracking_uri"])
                if client.get_run(tracking["run_id"]).info.status == "RUNNING":
                    client.set_terminated(tracking["run_id"], status)
            except Exception:
                logger.exception("실험 종료 상태를 MLflow에 전달하지 못했습니다.")

    def execute(self, folder):
        """예약된 학습을 별도 프로세스로 실행하면서 생존 신호·중지 요청을 처리한다."""
        self.active = folder.name
        self.heartbeat()
        try:
            with (folder / "pipeline.log").open("wb") as log:
                self.process = subprocess.Popen([sys.executable, "-m", "ml_pipeline.experiment_worker", "--project", str(self.project), "--job", folder.name],
                                                cwd=self.project, stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
                while self.process.poll() is None:
                    self.heartbeat()
                    if self.stopping or (folder / "cancel.requested").exists():
                        try:
                            os.killpg(self.process.pid, signal.SIGTERM)
                        except ProcessLookupError:
                            pass  # 신호 직전에 정상 종료했다면 다른 프로세스를 찾거나 종료하지 않는다.
                        try:
                            self.process.wait(timeout=15)
                        except subprocess.TimeoutExpired:
                            os.killpg(self.process.pid, signal.SIGKILL)
                        break
                    time.sleep(1)
                code = self.process.wait()
            state = read_json(folder / "job.json")
            if self.stopping or (folder / "cancel.requested").exists():
                state.update(status="cancelled", finished=clock())
                self.end_tracking(folder, "KILLED")
            elif code != 0 or state["status"] in ("queued", "queued_compare", "queued_models", "queued_model_settings", "queued_model_selection", "queued_composite_candidates", "queued_qa20261008", "queued_embedding_source", "running"):
                state.update(status="failed", finished=clock(), error=state.get("error", "학습 프로세스가 종료되었습니다. 실행 로그를 확인하세요."))
                self.end_tracking(folder, "FAILED")
            atomic_json(folder / "job.json", state)
        except Exception as error:
            state = read_json(folder / "job.json")
            state.update(status="failed", finished=clock(), error=str(error))
            atomic_json(folder / "job.json", state)
            self.end_tracking(folder, "FAILED")
            logger.exception("웹 학습 작업이 실패했습니다.")
        finally:
            self.process = None
            self.active = None
            self.heartbeat()

    def serve(self):
        """장치를 확인한 뒤 예약을 기다린다. Docker 종료 시 자기 작업만 정리한다."""
        import torch
        if self.device == "cuda" and not torch.cuda.is_available():
            raise ValueError("GPU 실행기에 CUDA가 연결되지 않았습니다. CPU 실행기를 선택하거나 GPU 연결을 확인하세요.")
        self.ready = True
        def stop(signum, frame):
            """Docker 종료 신호가 오면 새 학습을 시작하지 않고 현재 작업을 정리한다."""
            self.stopping = True
        for event in (signal.SIGTERM, signal.SIGINT):
            signal.signal(event, stop)
        try:
            while not self.stopping:
                self.heartbeat()
                folder = self.claim()
                if folder is not None:
                    self.execute(folder)
                else:
                    time.sleep(1)
        finally:
            self.ready = False
            self.heartbeat()


def main():
    """--job은 한 실험, --device는 계속 대기하는 GPU/CPU 실행기를 시작한다."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", default=".")
    parser.add_argument("--device", choices=["cpu", "cuda"], default="cuda")
    parser.add_argument("--job")
    args = parser.parse_args()
    project = Path(args.project).resolve()
    os.chdir(project)
    if args.job:
        run_job(project, valid_id(args.job))
    else:
        ExperimentWorker(project, args.device).serve()


if __name__ == "__main__":
    main()
