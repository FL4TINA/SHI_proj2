"""웹 전처리 편집기의 서버 기능.
화면 설정 확인 → 앞 200행 미리보기 → 로컬 설정 저장 → 별도 전처리 실행을 제공한다.
HTTP 요청을 받는 함수와 실제 파일·작업을 다루는 Editor 클래스를 구분한다."""

from datetime import datetime, timezone
from importlib.resources import files
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import tempfile
import threading
import uuid

import pandas as pd
import yaml
from kedro.config import OmegaConfigLoader

from ml_pipeline.preprocessing.columns import RAW_COLUMNS, OUTPUT_COLUMNS, column_rules, csv_settings, open_csv, raw_sources
from ml_pipeline.preprocessing.loader import load_method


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
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as stream:
        temporary = Path(stream.name)
        stream.write(content)
    try:
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def clock():
    """현재 UTC 시각을 ISO 형식 문자열로 반환한다.
    웹 실행의 생성·시작·완료 시각을 같은 기준으로 기록할 때 쓴다."""
    return datetime.now(timezone.utc).isoformat()


def table(frame):
    """입력: pandas 표.
    출력: 컬럼 이름과 앞 10행을 화면에 보내기 좋은 JSON 형태로 바꾼 값.
    큰 표를 통째로 브라우저에 보내지 않도록 표시 행 수를 제한한다."""
    return json.loads(frame.head(10).to_json(orient="split", force_ascii=False))


class Editor:
    """웹 편집기의 실제 작업을 담당하는 객체.
    프로젝트 위치를 기준으로 설정·원천·실행 기록을 찾아 잘못된 상대 경로 사용을 줄인다."""
    def __init__(self, project, raw_override=None):
        """입력: 프로젝트 폴더.
        절대 경로를 기억하고, 실행 기록은 그 아래 data/web_runs에 두도록 준비한다."""
        self.project = Path(project).resolve()
        self.jobs = self.project / "data/web_runs"
        # 자료함을 선택하면 그 자료의 CSV와 설정만 다룬다. 기본 원천 설정과 섞이지 않는다.
        self.raw_override = Path(raw_override).resolve() if raw_override is not None else None
        self.scoped_config = self.raw_override.parent / "preprocessing.json" if self.raw_override else None

    def configuration(self):
        """conf/base 기본값과 conf/local의 사용자 설정을 합쳐 읽는 로더를 만든다.
        parameters는 처리 설정, catalog는 데이터의 위치·저장 방법이다."""
        from ml_pipeline.settings import CONFIG_LOADER_ARGS
        return OmegaConfigLoader(str(self.project / "conf"), **CONFIG_LOADER_ARGS)

    def config(self):
        """합쳐진 설정 중 data_processing 부분만 사전으로 반환한다.
        다른 모델 설정 전체를 웹 편집 대상으로 내보내지 않는다."""
        result = dict(self.configuration()["parameters"]["data_processing"])
        if self.scoped_config and self.scoped_config.is_file():
            result.update(json.loads(self.scoped_config.read_text(encoding="utf-8")))
        if self.raw_override:
            result["raw_shop_dir"] = self.portable(self.raw_override)
        return result

    def validate(self, proposed):
        """입력: 화면에서 바꾼 proposed 설정.
        처리: 허용한 방법·CSV·컬럼 항목만 받아 기존 설정에 합친다.
        방법 존재 여부, 옵션 타입, 컬럼 이름·연산을 확인한다.
        출력: 실행 가능한 전체 전처리 설정. 잘못된 설정은 저장·실행 전에 알려 준다."""
        if not isinstance(proposed, dict) or set(proposed) - {"method", "method_options", "csv", "output_columns"}:
            raise ValueError("전처리 방법·CSV 형식·컬럼 설정만 수정할 수 있습니다.")
        result = {**self.config(), **proposed}
        load_method(result)
        options = result.get("method_options", {})
        if set(options) - {"lowercase", "remove_reactions"} or any(type(value) is not bool for value in options.values()):
            raise ValueError("전처리 옵션은 lowercase, remove_reactions의 켜기/끄기입니다.")
        csv_settings(result)
        column_rules(result)
        return result

    def sources(self):
        """현재 원천 폴더에서 ZIP 안 CSV와 직접 넣은 CSV의 목록을 찾는다.
        폴더 위치는 프로젝트의 저장된 전처리 설정을 사용한다."""
        return raw_sources(self.project / self.config()["raw_shop_dir"])

    def sample(self, config, index=0, canonical=False):
        """입력: CSV 읽기 설정, 선택한 파일 번호, 기본 컬럼 이름으로 바꿀지 여부.
        처리: 선택 CSV의 앞 200행만 읽고 필요하면 컬럼 이름 연결과 T/V 구분을 적용한다.
        출력: 미리보기용 작은 원천 표. 파일 번호가 없거나 잘못되면 오류를 낸다."""
        sources = self.sources()
        if type(index) is not int or not 0 <= index < len(sources):
            raise ValueError("먼저 data/01_raw/shop에 원천 ZIP 또는 CSV를 넣고 파일을 선택하세요.")
        settings, mapping = csv_settings(config)
        entry = sources[index]
        with open_csv(entry) as stream:
            frame = pd.read_csv(stream, **settings, nrows=200)
        if canonical:
            missing = set(mapping.values()) - set(frame.columns)
            if missing:
                raise ValueError(f"필수 항목에 연결한 원천 컬럼이 없습니다: {sorted(missing)}")
            frame = frame.loc[:, list(mapping.values())].rename(columns={source: target for target, source in mapping.items()})
            frame["split"] = entry["split"]
        return frame

    def preview(self, proposed, index=0):
        """입력: 현재 화면의 설정과 파일 번호.
        처리: 작은 원천을 문의·답변으로 만들고 전처리 방법을 적용한다.
        결과 컬럼 변경 전 표와 변경 후 표를 따로 만들어 비교한다.
        출력: 처리 행 수와 앞 10행씩의 두 표. 여기의 before는 원천이 아니라 컬럼 변경 전 결과다."""
        from ml_pipeline.pipelines.data_processing.nodes import prepare_shop_qa, clean_intents

        config = self.validate(proposed)
        raw = self.sample(config, index, canonical=True)
        qa = prepare_shop_qa(raw, config)
        mapping_path = self.project / self.configuration()["catalog"]["intent_merge"]["filepath"]
        mapping = json.loads(mapping_path.read_text(encoding="utf-8-sig"))
        baseline = clean_intents(qa, mapping, {**config, "output_columns": {}})
        edited = clean_intents(qa, mapping, config)
        return {"raw_rows": len(raw), "qa_rows": len(edited), "before": table(baseline), "after": table(edited)}

    def save(self, proposed):
        """입력: 화면 설정.
        처리: 유효성 확인 후 conf/local/parameters_data_processing.yml에 저장한다.
        출력: 저장 위치와 적용 설정. 다른 로컬 설정 키는 유지한다.
        이후 CLI도 이 설정을 읽지만, 저장만으로 전체 전처리를 실행하지는 않는다."""
        config = self.validate(proposed)
        if self.scoped_config:
            atomic_json(self.scoped_config, config)
            return {"saved": self.portable(self.scoped_config), "config": config}
        path = self.project / "conf/local/parameters_data_processing.yml"
        existing = yaml.safe_load(path.read_text()) if path.exists() else {}
        existing = existing or {}
        existing["data_processing"] = config
        atomic_text(path, yaml.safe_dump(existing, allow_unicode=True, sort_keys=False))
        return {"saved": "conf/local/parameters_data_processing.yml", "config": config}

    def start(self, proposed):
        """입력: 현재 화면 설정. 저장 버튼과 독립적으로 이 값을 실행에 사용한다.
        처리: 원천 컬럼을 확인하고 active.lock으로 동시 실행을 하나로 제한한다.
        새 실행 ID와 설정 사본을 만들고, 전처리 출력·임시 폴더를 실행별 위치로 연결한다.
        웹 서버와 별개로 돌아갈 editor_job 프로세스를 시작하고 상태를 기록한다.
        출력: 새 작업의 상태. 전처리 결과는 data/web_runs/<ID>/에 남는다.
        기본 전처리 결과·모델 파일을 이 웹 실행의 출력으로 덮어쓰지 않도록 경로를 분리한다."""
        from ml_pipeline.pipelines.data_processing.nodes import load_shop_csvs

        config = self.validate(proposed)
        raw_directory = (self.project / config["raw_shop_dir"]).resolve()
        load_shop_csvs(str(raw_directory), config)
        config["raw_shop_dir"] = self.portable(raw_directory)
        self.jobs.mkdir(parents=True, exist_ok=True)
        lock = self.jobs / "active.lock"
        try:
            descriptor = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        except FileExistsError as error:
            active = lock.read_text().strip()
            state = self.job(active)
            if state["status"] in ("queued", "running"):
                raise ValueError("이미 전처리 실행 중입니다. 현재 작업이 끝나면 다시 실행하세요.") from error
            lock.unlink()
            return self.start(proposed)
        job_id = uuid.uuid4().hex
        with os.fdopen(descriptor, "w") as stream:
            stream.write(job_id)
        job = self.jobs / job_id
        try:
            # 현재 화면 설정을 실행별 폴더에 보관하여 나중에 같은 조건으로 다시 실행할 수 있게 한다.
            base = job / "conf/base"
            base.mkdir(parents=True)
            (job / "conf/local").mkdir()
            loader = self.configuration()
            parameters, catalog = loader["parameters"], loader["catalog"]
            config["scratch_dir"] = self.portable(job / ".tmp")
            parameters["data_processing"] = config
            for entry in catalog.values():
                if isinstance(entry, dict) and "filepath" in entry:
                    entry["filepath"] = self.portable(self.project / entry["filepath"])
            catalog["shop_qa"]["filepath"] = self.portable(job / "02_intermediate/shop_qa.parquet")
            catalog["shop_qa_clean"]["filepath"] = self.portable(job / "03_primary/shop_qa_clean.parquet")
            atomic_text(base / "parameters.yml", yaml.safe_dump(parameters, allow_unicode=True))
            atomic_text(base / "catalog.yml", yaml.safe_dump(catalog, allow_unicode=True))
            demo = False
            if self.raw_override and (manifest := self.raw_override.parent / "dataset.json").is_file():
                demo = json.loads(manifest.read_text(encoding="utf-8")).get("demo", False)
            state = {"id": job_id, "status": "queued", "created": clock(), "config": config, "demo": demo}
            atomic_json(job / "job.json", state)
            environment = {**os.environ, "KEDRO_DISABLE_TELEMETRY": "1", "PYTHONUNBUFFERED": "1"}
            with (job / "worker.log").open("wb") as log:
                process = subprocess.Popen([sys.executable, "-m", "ml_pipeline.editor_job", str(job)],
                    cwd=self.project, env=environment, stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
            atomic_json(job / "process.json", {"pid": process.pid})
            # 자식 프로세스의 종료를 회수하여 끝난 프로세스가 남지 않게 한다.
            threading.Thread(target=process.wait, daemon=True, name=f"editor-job-{job_id}").start()
            return self.job(job_id)
        except Exception:
            if (job / "job.json").exists():
                state = json.loads((job / "job.json").read_text())
                state.update(status="failed", finished=clock(), error="작업 프로세스를 시작하지 못했습니다.")
                atomic_json(job / "job.json", state)
            lock.unlink(missing_ok=True)
            raise

    def portable(self, path):
        """입력: 파일 경로.
        처리: 프로젝트 안의 경로는 프로젝트 기준 상대 경로로 바꾼다.
        출력: 컨테이너의 프로젝트 위치가 /workspace에서 /app으로 달라도 쓸 수 있는 경로."""
        try:
            return Path(path).relative_to(self.project).as_posix()
        except ValueError:
            return str(path)

    def job_path(self, job_id):
        """입력: 실행 ID 문자열.
        처리: 32자리 소문자 16진수 형식과 실제 job.json 존재 여부를 확인한다.
        출력: 허용된 실행 폴더. 임의의 상위 폴더 경로를 실행 ID로 사용하지 못하게 한다."""
        if not isinstance(job_id, str) or not re.fullmatch(r"[a-f0-9]{32}", job_id):
            raise ValueError("실행 ID가 잘못되었습니다.")
        path = self.jobs / job_id
        if not (path / "job.json").is_file():
            raise ValueError("실행 기록이 없습니다.")
        return path

    def job(self, job_id):
        """입력: 실행 ID.
        처리: 기록을 읽고 프로세스 생존·정체를 확인해 상태를 보정한다.
        최근 로그와 출력 위치를 붙이고, 완료 작업은 행 수와 앞 10행을 읽는다.
        출력: 화면에 표시할 작업 상태. PID가 재사용되면 다른 프로세스를 실행 중으로 착각하지 않는다."""
        path = self.job_path(job_id)
        state = json.loads((path / "job.json").read_text())
        process_path = path / "process.json"
        if state["status"] in ("running", "queued") and process_path.exists():
            pid = json.loads(process_path.read_text())["pid"]
            try:
                os.kill(pid, 0)
                command = Path(f"/proc/{pid}/cmdline")
                if command.exists() and str(path).encode() not in command.read_bytes():
                    raise ProcessLookupError("실행 프로세스가 변경되었습니다.")
            except ProcessLookupError:
                state = json.loads((path / "job.json").read_text())
                if state["status"] in ("queued", "running"):
                    state.update(status="failed", finished=clock(), error="작업 프로세스가 종료되었습니다.")
                    atomic_json(path / "job.json", state)
        log = path / "pipeline.log"
        if not log.exists():
            log = path / "worker.log"
        state["log"] = ""
        if log.exists():
            with log.open("rb") as stream:
                stream.seek(max(0, log.stat().st_size - 16000))
                state["log"] = stream.read().decode("utf-8", errors="replace")
        state["output"] = f"data/web_runs/{job_id}/03_primary/shop_qa_clean.parquet"
        if state["status"] == "completed":
            import pyarrow.parquet as pq

            with pq.ParquetFile(path / "03_primary/shop_qa_clean.parquet") as parquet:
                batch = next(parquet.iter_batches(batch_size=10), None)
                state["rows"] = parquet.metadata.num_rows
                state["result"] = table(batch.to_pandas()) if batch is not None else {"columns": parquet.schema_arrow.names, "data": []}
        return state

    def cancel(self, job_id):
        """입력: 실행 ID.
        처리: 해당 작업이 아직 실행 중이며 PID가 그 작업인지 확인한다.
        작업 프로세스 그룹에 종료 신호를 보내고 cancelled 상태와 종료 시각을 저장한다.
        출력: 중지된 작업 상태. 그 작업의 동시 실행 잠금도 해제한다."""
        path = self.job_path(job_id)
        state = self.job(job_id)
        if state["status"] not in ("queued", "running"):
            return state
        pid = json.loads((path / "process.json").read_text())["pid"]
        command = Path(f"/proc/{pid}/cmdline")
        if command.exists() and str(path).encode() not in command.read_bytes():
            raise ValueError("작업 프로세스가 변경되어 중지할 수 없습니다.")
        try:
            os.killpg(pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
        state.pop("log", None)
        state.update(status="cancelled", finished=clock())
        atomic_json(path / "job.json", state)
        lock = self.jobs / "active.lock"
        if lock.exists() and lock.read_text().strip() == job_id:
            lock.unlink(missing_ok=True)
        return self.job(job_id)


def register_editor(app, project, enabled=False):
    """입력: FastAPI 앱, 프로젝트 위치, 편집 서비스 사용 여부.
    처리: 웹 화면·설정·미리보기·실행·다운로드 주소를 앱에 등록한다.
    요청을 받는 함수는 아래 checked를 통해 실제 Editor 작업을 호출한다."""
    from fastapi import Body, HTTPException, Request
    from fastapi.responses import FileResponse, HTMLResponse, Response, StreamingResponse

    editor = Editor(project)

    @app.middleware("http")
    async def protect_editor(request: Request, call_next):
        """편집 주소에 오는 요청을 먼저 검사하는 문지기다.
        서비스가 꺼져 있으면 접근을 막고, 변경 요청은 같은 사이트의 JSON 요청인지 확인한다.
        검사를 통과하면 해당 API 함수로 넘긴다."""
        if request.url.path.startswith("/editor"):
            if not enabled:
                return Response("편집 서비스가 꺼져 있습니다. Docker editor 서비스를 실행하세요.", status_code=403)
            if request.method != "GET":
                origin = request.headers.get("origin")
                if (origin and origin.rstrip("/") != str(request.base_url).rstrip("/")) or request.headers.get("sec-fetch-site") == "cross-site":
                    return Response("다른 사이트에서 보낸 변경 요청은 허용하지 않습니다.", status_code=403)
                if request.headers.get("content-type", "").split(";")[0] not in (
                    {"application/octet-stream"} if re.fullmatch(r"/editor/api/workbench/datasets/[a-f0-9]{32}/files", request.url.path)
                    else {"application/json"}
                ):
                    return Response("JSON 요청을 사용하세요.", status_code=415)
        return await call_next(request)

    def checked(function, *args):
        """입력: 실행할 작업 함수와 그 인자.
        처리: 설정·파일·인코딩 오류를 잡아 HTTP 400으로 바꾼다.
        출력: 성공 결과 또는 브라우저가 표시할 설명 있는 오류."""
        try:
            return function(*args)
        except (ValueError, LookupError, FileNotFoundError, UnicodeError) as error:
            raise HTTPException(400, str(error)) from error

    from ml_pipeline.web.eda import register_eda
    register_eda(app, editor, checked)
    from ml_pipeline.web.workbench import register_workbench
    register_workbench(app, editor, checked)

    @app.get("/shi-viz/editor-status")
    def editor_status():
        """편집 서비스가 켜져 있는지 알려 준다.
        Viz는 이 값으로 편집기·EDA 바로가기 링크를 보여 줄지 결정한다."""
        return {"enabled": enabled}

    @app.get("/editor", response_class=HTMLResponse)
    def page():
        """전처리 편집기의 HTML 화면 파일을 반환한다.
        실제 설정 읽기와 작업 실행은 JavaScript가 호출하는 별도 API가 맡는다."""
        return files("ml_pipeline.resources").joinpath("editor.html").read_text()

    @app.get("/editor/assets/{name}")
    def asset(name: str):
        """입력: JS 또는 CSS 파일 이름.
        처리: 정해 둔 웹 파일 이름만 허용해 패키지 안의 내용을 반환한다.
        출력: 브라우저가 사용할 스크립트·스타일. 임의 파일을 읽는 주소가 아니다."""
        if name not in ("editor.js", "editor.css", "eda.js", "eda.css", "workbench.js", "workbench.css"):
            raise HTTPException(404)
        return Response(files("ml_pipeline.resources").joinpath(name).read_text(),
                        media_type="application/javascript" if name.endswith(".js") else "text/css")

    def selected_editor(dataset):
        """선택한 업로드 자료만 편집하게 한다. ID 검사 후 서버가 경로를 정한다."""
        if not dataset:
            return editor
        from ml_pipeline.web.workbench import Workbench
        kind, path, _ = checked(Workbench(editor.project).source, dataset)
        if kind != "raw":
            raise HTTPException(400, "컬럼 편집에는 원천 자료를 선택하세요.")
        return Editor(editor.project, path)

    @app.get("/editor/api/config")
    def config(dataset: str = ""):
        """현재 전처리 설정, 기본 컬럼, 방법 목록과 원천 파일 목록을 화면에 보낸다.
        편집기의 선택 상자와 컬럼 이름 입력칸을 처음 채울 때 쓴다."""
        chosen = selected_editor(dataset)
        return {"config": chosen.config(), "raw_columns": RAW_COLUMNS, "output_columns": OUTPUT_COLUMNS,
                "methods": ["mldata", "minimal", "custom_example"],
                "sources": [{"id": index, "name": Path(entry.get("archive", entry.get("path"))).name + " / " + entry["member"], "split": entry["split"]}
                            for index, entry in enumerate(chosen.sources())]}

    @app.post("/editor/api/inspect")
    def inspect(payload: dict = Body(...), dataset: str = ""):
        """입력: 화면의 CSV 설정과 선택 파일 번호.
        출력: 실제 원천 컬럼 이름과 앞 10행. 사용자가 필수 컬럼을 올바르게 연결할 수 있게 한다."""
        frame = checked(selected_editor(dataset).sample, payload.get("config", {}), payload.get("source", 0))
        return {"columns": list(frame.columns), "sample": table(frame)}

    @app.post("/editor/api/preview")
    def preview(payload: dict = Body(...), dataset: str = ""):
        """화면이 보낸 설정으로 앞 200행의 변경 미리보기를 실행해 반환한다.
        전체 전처리 작업을 시작하는 주소와는 별개다."""
        return checked(selected_editor(dataset).preview, payload.get("config", {}), payload.get("source", 0))

    @app.post("/editor/api/config")
    def save(payload: dict = Body(...), dataset: str = ""):
        """화면이 보낸 설정을 확인하고 로컬 YAML에 저장한 결과를 반환한다."""
        return checked(selected_editor(dataset).save, payload)

    @app.post("/editor/api/jobs")
    def start(payload: dict = Body(...), dataset: str = ""):
        """현재 화면 설정으로 별도 전처리 작업을 시작하고 실행 ID·상태를 반환한다."""
        return checked(selected_editor(dataset).start, payload)

    @app.get("/editor/api/jobs")
    def jobs():
        """최근 실행 기록 최대 20개를 최신순으로 반환한다.
        선택 목록에 필요한 정보만 보내고 긴 로그·결과 표·전체 설정은 제외한다."""
        records = sorted(editor.jobs.glob("*/job.json"), key=lambda path: path.stat().st_mtime, reverse=True)[:20]
        return [{key: value for key, value in checked(editor.job, path.parent.name).items() if key not in ("log", "result", "config")} for path in records]

    @app.get("/editor/api/jobs/{job_id}")
    def job(job_id: str):
        """입력: 실행 ID.
        출력: 그 실행의 상태·최근 로그·완료 결과. 브라우저가 주기적으로 확인한다."""
        return checked(editor.job, job_id)

    @app.post("/editor/api/jobs/{job_id}/cancel")
    def cancel(job_id: str):
        """지정한 실행을 중지하는 요청을 Editor.cancel에 전달한다."""
        return checked(editor.cancel, job_id)

    @app.get("/editor/api/jobs/{job_id}/download")
    def download(job_id: str, format: str = "parquet"):
        """입력: 완료된 실행 ID와 csv/parquet 형식.
        처리: 완료 여부를 확인해 결과 파일이나 CSV 변환 스트림을 반환한다.
        CSV는 작은 묶음씩 변환하여 큰 결과도 통째로 RAM에 올리지 않는다."""
        if checked(editor.job, job_id)["status"] != "completed":
            raise HTTPException(400, "완료된 결과만 내려받을 수 있습니다.")
        path = checked(editor.job_path, job_id) / "03_primary/shop_qa_clean.parquet"
        if format == "parquet":
            return FileResponse(path, filename=f"shop_qa_clean-{job_id}.parquet")
        if format != "csv":
            raise HTTPException(400, "CSV 또는 Parquet를 선택하세요.")

        def chunks():
            """CSV 다운로드 데이터를 조금씩 내놓는다.
            한글을 위한 UTF-8 BOM을 먼저 보내고, Parquet를 10,000행씩 CSV로 변환한다.
            컬럼 이름은 첫 묶음에만 쓰며 빈 파일도 헤더를 제공한다."""
            import pyarrow.parquet as pq

            yield b"\xef\xbb\xbf"
            with pq.ParquetFile(path) as parquet:
                first = True
                for batch in parquet.iter_batches(batch_size=10000):
                    yield batch.to_pandas().to_csv(index=False, header=first).encode("utf-8")
                    first = False
                if first:
                    yield pd.DataFrame(columns=parquet.schema_arrow.names).to_csv(index=False).encode("utf-8")

        return StreamingResponse(chunks(), media_type="text/csv", headers={"Content-Disposition": f'attachment; filename="shop_qa_clean-{job_id}.csv"'})
