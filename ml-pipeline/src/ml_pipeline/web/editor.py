"""웹 전처리 편집기의 서버 기능.
화면 설정 확인 → 앞 200행 미리보기 → 로컬 설정 저장 → 별도 전처리 실행을 제공한다.
HTTP 요청을 받는 함수와 실제 파일·작업을 다루는 Editor 클래스를 구분한다."""

import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import threading
import uuid

import pandas as pd
import yaml
from kedro.config import OmegaConfigLoader

from ml_pipeline.preprocessing.columns import column_rules, csv_settings, open_csv, raw_sources
from ml_pipeline.preprocessing.loader import load_method
from ml_pipeline.jobs.storage import atomic_json, atomic_text, clock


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
            result["input_format"] = "raw"
        return result

    def validate(self, proposed):
        """입력: 화면에서 바꾼 proposed 설정.
        처리: 허용한 방법·CSV·컬럼 항목만 받아 기존 설정에 합친다.
        방법 존재 여부, 옵션 타입, 컬럼 이름·연산을 확인한다.
        출력: 실행 가능한 전체 전처리 설정. 잘못된 설정은 저장·실행 전에 알려 준다."""
        if not isinstance(proposed, dict) or set(proposed) - {"method", "method_options", "csv", "output_columns", "rules", "rule_name"}:
            raise ValueError("전처리 방법·CSV 형식·컬럼 설정만 수정할 수 있습니다.")
        result = {**self.config(), **proposed}
        name = result.get("rule_name", "")
        if not isinstance(name, str) or len(name) > 80:
            raise ValueError("규칙 이름은 80자 이내 문자열이어야 합니다.")
        load_method(result)
        from ml_pipeline.preprocessing.rules import validate_rules
        validate_rules(result)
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
        같은 샘플을 MLData 기본 규칙과 현재 규칙으로 각각 처리해 비교한다.
        출력: 처리 행 수·제외 집계와 앞 10행씩의 두 표. 전체 원천의 집계는 아니다."""
        from ml_pipeline.pipelines.data_processing.nodes import prepare_shop_qa, clean_intents

        config = self.validate(proposed)
        raw = self.sample(config, index, canonical=True)
        qa = prepare_shop_qa(raw, config)
        mapping_path = self.project / self.configuration()["catalog"]["intent_merge"]["filepath"]
        mapping = json.loads(mapping_path.read_text(encoding="utf-8-sig"))
        # 같은 원천을 기본 규칙과 현재 규칙으로 각각 처리한다. 서로 다른 짝을 같은 행으로 오해하지 않는다.
        standard = {**config, "method": "mldata", "method_options": {}, "rules": {}, "output_columns": {}}
        before_qa = prepare_shop_qa(raw, standard)
        baseline = clean_intents(before_qa, mapping, standard)
        edited = clean_intents(qa, mapping, config)
        from ml_pipeline.preprocessing.rules import rule_fingerprint
        return {"raw_rows": len(raw), "qa_rows": len(edited), "baseline_rows": len(baseline),
                "before": table(baseline), "after": table(edited), "audit": qa.attrs.get("pairing_audit", {}),
                "baseline_audit": before_qa.attrs.get("pairing_audit", {}), "rule_sha256": rule_fingerprint(config)}

    def presets(self):
        """규칙 이름과 지문만 목록으로 보낸다. 원천이나 고객 문장은 복사하지 않는다."""
        root = self.project / "data/preprocessing_rules"
        return [{k: value[k] for k in ("id", "name", "created", "rule_sha256")}
                for path in sorted(root.glob("*.json"), key=lambda x: x.stat().st_mtime, reverse=True)
                if (value := json.loads(path.read_text(encoding="utf-8")))]

    def preset(self, identifier):
        """저장한 규칙을 읽는다. 파일 경로 대신 검증한 ID로만 선택한다."""
        if not isinstance(identifier, str) or not re.fullmatch(r"[a-f0-9]{32}", identifier):
            raise ValueError("규칙 ID를 확인하세요.")
        path = self.project / "data/preprocessing_rules" / (identifier + ".json")
        if not path.is_file():
            raise ValueError("저장한 규칙이 없습니다.")
        return json.loads(path.read_text(encoding="utf-8"))

    def save_preset(self, payload):
        """A/B 규칙을 새 ID로 보관한다. 저장만으로 기본 설정이나 원천을 바꾸지 않는다."""
        from ml_pipeline.preprocessing.rules import rule_fingerprint
        if not isinstance(payload, dict) or set(payload) - {"name", "config"}:
            raise ValueError("규칙 이름과 설정을 입력하세요.")
        name = payload.get("name", "")
        if not isinstance(name, str) or not name.strip() or len(name) > 80:
            raise ValueError("규칙 이름은 1~80자로 입력하세요.")
        config = self.validate(payload.get("config", {}))
        settings = {k: config.get(k, {}) for k in ("method", "method_options", "csv", "output_columns", "rules")}
        settings["rule_name"] = name.strip()
        value = {"id": uuid.uuid4().hex, "name": name.strip(), "created": clock(),
                 "config": settings, "rule_sha256": rule_fingerprint(config)}
        atomic_json(self.project / "data/preprocessing_rules" / (value["id"] + ".json"), value)
        return value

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
            # 품질 집계와 의도 통합표도 실행별로 남겨 A/B 실행이 서로 덮어쓰지 않게 한다.
            mapping = self.project / loader["catalog"]["intent_merge"]["filepath"]
            atomic_text(job / "intent_merge.json", mapping.read_text(encoding="utf-8-sig"))
            catalog["intent_merge"]["filepath"] = self.portable(job / "intent_merge.json")
            catalog["preprocessing_quality"]["filepath"] = self.portable(job / "preprocessing_quality.json")
            catalog["shop_qa"]["filepath"] = self.portable(job / "02_intermediate/shop_qa.parquet")
            catalog["shop_qa_clean"]["filepath"] = self.portable(job / "03_primary/shop_qa_clean.parquet")
            atomic_text(base / "parameters.yml", yaml.safe_dump(parameters, allow_unicode=True))
            atomic_text(base / "catalog.yml", yaml.safe_dump(catalog, allow_unicode=True))
            demo = False
            if self.raw_override and (manifest := self.raw_override.parent / "dataset.json").is_file():
                demo = json.loads(manifest.read_text(encoding="utf-8")).get("demo", False)
            state = {"id": job_id, "name": config.get("rule_name") or "사용자 전처리", "status": "queued", "created": clock(), "config": config, "demo": demo}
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

            quality = path / "preprocessing_quality.json"
            if quality.is_file():
                state["quality"] = json.loads(quality.read_text(encoding="utf-8"))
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
    """기존 등록 함수 연결. HTTP 주소의 실제 정의는 routes/editor.py에 있다."""
    from ml_pipeline.web.routes.editor import register_editor as register
    return register(app, project, enabled)
