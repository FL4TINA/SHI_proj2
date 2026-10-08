"""처음 받은 사람도 자료 선택·설정·학습·비교를 순서대로 할 수 있는 웹 작업실.
웹 서버는 작업을 예약하고, GPU/CPU 실행기가 실제 Kedro 학습을 맡는다.
각 실험은 별도 폴더를 사용하여 사용자의 기존 모델과 결과를 덮어쓰지 않는다."""
from copy import deepcopy
from datetime import datetime, timezone
from importlib.resources import files
import json
import math
import os
from pathlib import Path
import re
import shutil
import threading
import uuid

import pandas as pd
import yaml

from ml_pipeline.web.editor import Editor, atomic_json, atomic_text, clock
from ml_pipeline.web.embedding_models import model_status, choose_model
from ml_pipeline.preprocessing.columns import RAW_COLUMNS, raw_sources
from ml_pipeline.model_settings import model_defaults, field_descriptions, validate_model_settings
from ml_pipeline.model_selection import MODEL_OPTIONS, resolve_models, composite_defaults, validate_composite_search, composite_specs

# 화면에 노출할 학습 설정과 허용 범위. 임의 Python 코드나 경로는 입력으로 받지 않는다.
FIELDS = {
    "learning_rate": ("verifier", float, .001, .5),
    "n_estimators": ("verifier", int, 10, 5000),
    "num_leaves": ("verifier", int, 2, 255),
    "target_precision": ("verifier", float, .5, .999),
    "n_build": ("model_data", int, 30, 1000000),
    "n_train": ("model_data", int, 30, 1000000),
    "batch_size": ("embedding", int, 1, 128),
}
FAST_INPUTS = ("train_candidates", "val_candidates", "test_candidates", "cache_entries", "cache_vectors", "cache_provenance", "verifier_metadata")
FAST_REQUIRED_INPUTS = tuple(name for name in FAST_INPUTS if name != "cache_provenance")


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


class Workbench:
    """작업실의 자료·예약·상태를 다룬다. 실제 학습은 experiment_worker가 맡는다."""

    def __init__(self, project):
        """프로젝트 아래에 자료 보관함과 실험 보관함의 위치를 정한다."""
        self.project = Path(project).resolve()
        self.editor = Editor(self.project)
        self.jobs = self.project / "data/web_experiments"
        self.inputs = self.project / "data/workbench_inputs"
        self.upload_lock = threading.Lock()

    def workers(self):
        """20초 이내 생존 신호가 있고 장치가 준비된 실행기만 사용할 수 있다."""
        records = [read_json(path) for path in (self.jobs / "workers").glob("*.json")]
        return [item for item in records if item and age_seconds(item.get("updated")) < 20 and item.get("ready")]

    def datasets(self):
        """기존 원천·기존 전처리·웹 전처리 결과·새 업로드 자료를 선택 목록으로 만든다."""
        result = []
        loader = self.editor.configuration()
        source = self.project / self.editor.config()["raw_shop_dir"]
        entries = raw_sources(source)
        if entries:
            result.append({"id": "raw", "name": "기존 원천 자료", "kind": "raw", "files": len(entries)})
        latest = self.project / "data/01_raw/prepared/shop_qa.parquet"
        if latest.is_file():
            import pyarrow.parquet as pq
            result.append({"id": "latest_qa", "name": "최신 QA Parquet · QA번호 짝짓기", "kind": "processed", "rows": pq.read_metadata(latest).num_rows})
        primary = self.project / loader["catalog"]["shop_qa_clean"]["filepath"]
        if primary.is_file():
            import pyarrow.parquet as pq
            with pq.ParquetFile(primary) as data:
                result.append({"id": "processed", "name": "기존 전처리 결과", "kind": "processed", "rows": data.metadata.num_rows})
        for path in sorted(self.editor.jobs.glob("*/job.json"), key=lambda p: p.stat().st_mtime, reverse=True)[:20]:
            item = read_json(path)
            output = path.parent / "03_primary/shop_qa_clean.parquet"
            if item.get("status") == "completed" and output.is_file():
                result.append({"id": "prepared-" + path.parent.name, "name": "웹 전처리 · " + item["created"], "kind": "processed", "demo": item.get("demo", False)})
        for path in sorted(self.inputs.glob("*/dataset.json"), key=lambda p: p.stat().st_mtime, reverse=True)[:30]:
            item = read_json(path)
            kinds = {entry["split"] for entry in item.get("files", [])}
            result.append({"id": "upload-" + item["id"], "name": item["name"], "kind": "raw", "files": len(item.get("files", [])),
                           "ready": {"train", "validation"}.issubset(kinds), "demo": item.get("demo", False)})
        return result

    def source(self, identifier):
        """목록의 ID를 실제 경로로 바꾼다. 사용자가 임의 경로를 보낼 수 없게 한다."""
        settings = self.editor.config()
        if identifier == "raw":
            return "raw", self.project / settings["raw_shop_dir"], settings
        if identifier == "latest_qa":
            return "processed", self.project / "data/01_raw/prepared/shop_qa.parquet", {**settings, "output_columns": {"rename": {}, "add": []}, "input_format": "qa_parquet"}
        if identifier == "processed":
            path = self.editor.configuration()["catalog"]["shop_qa_clean"]["filepath"]
            return "processed", self.project / path, settings
        if isinstance(identifier, str) and identifier.startswith("prepared-"):
            folder = self.editor.job_path(identifier[len("prepared-"):])
            state = read_json(folder / "job.json")
            if state["status"] != "completed":
                raise ValueError("완료된 전처리 결과를 선택하세요.")
            return "processed", folder / "03_primary/shop_qa_clean.parquet", state["config"]
        if isinstance(identifier, str) and identifier.startswith("upload-"):
            folder = self.inputs / valid_id(identifier[len("upload-"):])
            state = read_json(folder / "dataset.json")
            if not state:
                raise ValueError("등록된 자료가 없습니다.")
            return "raw", folder / "shop", Editor(self.project, folder / "shop").config()
        raise ValueError("목록에서 자료를 선택하세요.")

    def catalog(self, definition=None):
        """작업 폴더가 달라도 같은 자료를 찾도록 프로젝트 기준 절대 경로로 Catalog를 만든다."""
        from kedro.io import DataCatalog
        definition = deepcopy(definition if definition is not None else self.editor.configuration()["catalog"])
        for entry in definition.values():
            if isinstance(entry, dict) and "filepath" in entry and not Path(entry["filepath"]).is_absolute():
                entry["filepath"] = str(self.project / entry["filepath"])
        return DataCatalog.from_config(definition)

    def fast_sources(self):
        """기존 후보 또는 완료된 전체 실험의 후보를 빠른 재학습 자료로 제공한다."""
        from ml_pipeline.mlops.tracking import dataset_path
        result = []
        def compatible(catalog):
            # 구형 33개 후보를 11개 모델의 새 후보로 착각하지 않도록 학습 당시 규격을 확인한다.
            from semcache_core import __version__ as version, code_hash
            from ml_pipeline.features import FEATURES
            metadata = read_json(dataset_path(catalog, "verifier_metadata")) or {}
            return metadata.get("feature_names") == FEATURES and metadata.get("core_version") == version and metadata.get("core_sha256") == code_hash()
        baseline = self.catalog()
        if all((path := dataset_path(baseline, name)) and path.is_file() for name in FAST_REQUIRED_INPUTS) and compatible(baseline):
            result.append({"id": "existing_candidates", "name": "기존 전처리·후보", "demo": False})
        for path in sorted(self.jobs.glob("*/job.json"), key=lambda item: item.stat().st_mtime, reverse=True)[:30]:
            item = read_json(path)
            if item.get("status") != "completed":
                continue
            catalog_file = path.parent / "conf/base/catalog.yml"
            if not catalog_file.is_file():
                continue
            catalog = self.catalog(yaml.safe_load(catalog_file.read_text(encoding="utf-8")))
            if all((file := dataset_path(catalog, name)) and file.is_file() for name in FAST_REQUIRED_INPUTS) and compatible(catalog):
                result.append({"id": "experiment-" + item["id"], "name": item["name"] + "의 후보", "demo": item.get("demo", False)})
        return result

    def fast_definition(self, identifier):
        """선택한 후보를 만들었던 Catalog와 전처리 설정을 함께 가져온다."""
        if identifier == "existing_candidates":
            return self.editor.configuration()["catalog"], self.editor.configuration()["parameters"]
        if isinstance(identifier, str) and identifier.startswith("experiment-"):
            folder = self.job_path(identifier[len("experiment-"):])
            if read_json(folder / "job.json")["status"] != "completed":
                raise ValueError("완료된 실험의 후보를 선택하세요.")
            return (yaml.safe_load((folder / "conf/base/catalog.yml").read_text(encoding="utf-8")),
                    yaml.safe_load((folder / "conf/base/parameters.yml").read_text(encoding="utf-8")))
        raise ValueError("빠른 비교에 사용할 후보를 선택하세요.")

    def fast_available(self):
        """기존 후보·캐시가 갖춰졌으면 임베딩을 반복하지 않는 빠른 학습을 제공한다."""
        return bool(self.fast_sources())

    def status(self):
        """첫 화면에 준비 상태·선택 자료·기본 설정을 보낸다. 비밀 설정은 보내지 않는다."""
        parameters = self.editor.configuration()["parameters"]
        return {"embedding": model_status(self.project, parameters["embedding"]), "workers": self.workers(), "datasets": self.datasets(), "mlflow_port": int(os.getenv("MLFLOW_UI_PORT", "5000")), "fast_available": self.fast_available(),
                "fast_sources": self.fast_sources(), "defaults": {key: parameters[section][key] for key, (section, *_rest) in FIELDS.items()},
                "model_fields": field_descriptions(), "model_defaults": model_defaults(parameters),
                "model_quick_defaults": model_defaults(parameters, "quick"),
                "model_options": MODEL_OPTIONS,
                "composite_defaults": validate_composite_search(parameters["comparison"]["composite_search"]) if parameters["comparison"].get("composite_search") is not None else composite_defaults(),
                "preprocessing": self.editor.config(), "raw_columns": RAW_COLUMNS,
                "guide": "Train은 학습용, Validation은 기준 선택과 최종 평가용입니다. 상담 단위로 나눠 사용합니다."}

    def create_dataset(self, name="내 자료", demo=False):
        """빈 업로드 자료함을 만든다. 기본 원천 폴더의 파일은 바꾸지 않는다."""
        if not isinstance(name, str) or not 1 <= len(name.strip()) <= 100:
            raise ValueError("자료 이름은 1~100자입니다.")
        identifier = uuid.uuid4().hex
        folder = self.inputs / identifier
        (folder / "shop").mkdir(parents=True)
        state = {"id": identifier, "name": name.strip(), "created": clock(), "files": [], "demo": demo}
        atomic_json(folder / "dataset.json", state)
        return state

    def upload_target(self, identifier, filename, split):
        """업로드를 독립된 자료 폴더에 저장한다. ZIP을 풀어서 다른 경로에 쓰지 않는다."""
        folder = self.inputs / valid_id(identifier)
        if not (folder / "dataset.json").is_file():
            raise ValueError("먼저 자료를 등록하세요.")
        if split not in {"train", "validation"} or not isinstance(filename, str) or len(filename) > 200:
            raise ValueError("파일 이름과 Train/Validation 구분을 확인하세요.")
        if "/" in filename or "\\" in filename or Path(filename).suffix.lower() not in {".zip", ".csv"}:
            raise ValueError("ZIP 또는 CSV 파일만 올릴 수 있습니다.")
        return folder, folder / "shop" / (split + "_" + uuid.uuid4().hex + Path(filename).suffix.lower())

    def finish_upload(self, folder, target, filename, split, size):
        """완전히 받은 파일만 목록에 등록한다. 실패한 업로드는 완료 자료에 섞이지 않는다."""
        with self.upload_lock:
            state = read_json(folder / "dataset.json")
            state["files"].append({"name": filename, "stored": target.name, "split": split, "bytes": size})
            atomic_json(folder / "dataset.json", state)
        return state

    def demo(self):
        """형식을 익힐 가상 상담 CSV를 만든다. 실제 고객 자료나 성능 검증 자료로 쓰지 않는다."""
        state = self.create_dataset("연습용 가상 상담", demo=True)
        folder = self.inputs / state["id"]
        topics = [("배송_일정_질문", "배송은 언제 오나요?", "내일 도착 예정입니다."),
                  ("배송_요금_질문", "배송비가 얼마인가요?", "배송비는 3000원입니다."),
                  ("반품_방법_질문", "반품은 어떻게 하나요?", "주문 내역에서 반품을 신청해 주세요."),
                  ("결제_방법_질문", "카드로 결제할 수 있나요?", "카드 결제가 가능합니다.")]
        for split, count in (("train", 640), ("validation", 200)):
            rows = []
            for index in range(count):
                intent, query, reply = topics[index % len(topics)]
                # 같은 문장이 캐시와 학습에 겹쳐 표본이 모두 제외되지 않도록 연습 번호를 붙인다.
                query = f"{query} 연습 문의 {split}-{index:06d}"
                # 비슷한 문의에도 일부 다른 의도를 넣어 가상 자료라는 한계를 드러낸다.
                if index % 13 == 0:
                    intent = topics[(index + 1) % len(topics)][0]
                for seq, speaker, text in ((1, "c", query), (2, "s", reply)):
                    row = {key: "" for key in RAW_COLUMNS}
                    row.update({"QA번호": "1", "QA여부": "q" if speaker == "c" else "a", "발화자": speaker, "상담내순번": str(seq), "카테고리": "식품", "상담번호": f"{split}-{index:06d}",
                                "발화문": text, "인텐트": intent, "감성": "중립"})
                    rows.append(row)
            target = folder / "shop" / (split + ".csv")
            pd.DataFrame(rows).to_csv(target, index=False, encoding="utf-8-sig")
            self.finish_upload(folder, target, target.name, split, target.stat().st_size)
        return {"id": "upload-" + state["id"], "demo": True}

    def validate(self, proposed):
        """숫자 범위·실행 단계·자료를 확인한다. 잘못된 설정은 학습 예약 전에 알려 준다."""
        if not isinstance(proposed, dict) or set(proposed) - {"name", "mode", "source", "settings", "model_settings", "selected_models", "composite_search", "preprocessing", "device", "comparison_profile", "embedding_choice"}:
            raise ValueError("실험 이름·자료·허용된 설정만 입력하세요.")
        name = proposed.get("name", "새 실험")
        if not isinstance(name, str) or not 1 <= len(name.strip()) <= 100 or any(ord(char) < 32 for char in name):
            raise ValueError("실험 이름은 1~100자의 한 줄입니다.")
        mode = proposed.get("mode", "fast")
        if mode not in {"fast", "full", "compare"}:
            raise ValueError("여러 모델 비교, LightGBM 설정 비교 또는 전체 학습을 선택하세요.")
        settings = proposed.get("settings", {})
        search = None
        if "composite_search" in proposed:
            search = validate_composite_search(proposed["composite_search"])
            if mode == "fast":
                raise ValueError("결합 후보군은 여러 모델 비교 또는 전체 학습에서 선택하세요.")
            proposed = {**proposed, "composite_search": search}
        if "selected_models" in proposed:
            if not isinstance(proposed["selected_models"], list):
                raise ValueError("체크한 모델을 목록으로 보내세요.")
            chosen, _ = resolve_models(proposed["selected_models"], composite_search=search)
            if mode == "fast" and chosen != ["lightgbm_base"]:
                raise ValueError("LightGBM 설정 비교에서는 기본 LightGBM만 실행합니다.")
            proposed = {**proposed, "selected_models": chosen}
        models = validate_model_settings(proposed.get("model_settings", {}))
        if mode == "fast" and set(models) - {"lightgbm_base"}:
            raise ValueError("LightGBM 설정 비교에서는 LightGBM 기본 설정만 적용합니다.")
        for key, value in models.get("lightgbm_base", {}).items():
            if key in settings and settings[key] != value:
                raise ValueError("기존 설정과 모델별 LightGBM 설정이 충돌합니다.")
        if not isinstance(settings, dict) or set(settings) - set(FIELDS):
            raise ValueError("학습 설정 항목을 확인하세요.")
        for key, value in settings.items():
            section, kind, low, high = FIELDS[key]
            if type(value) not in (int, float) or not math.isfinite(value) or not low <= value <= high or kind is int and int(value) != value:
                raise ValueError(f"{key}: {low}~{high} 범위의 {'정수' if kind is int else '숫자'}를 입력하세요.")
        if mode in {"fast", "compare"}:
            if set(settings) - {"learning_rate", "n_estimators", "num_leaves", "target_precision"}:
                raise ValueError("빠른 비교는 모델 설정만 바꿉니다. 표본/임베딩 설정은 전체 학습에서 바꾸세요.")
            sources = self.fast_sources()
            if not sources:
                raise ValueError("빠른 비교에 쓸 기존 후보가 없습니다. 전체 학습을 먼저 실행하세요.")
            identifier = proposed.get("source") or sources[0]["id"]
            if identifier not in {item["id"] for item in sources}:
                raise ValueError("준비된 후보 목록에서 선택하세요.")
            proposed = {**proposed, "source": identifier}
            if proposed.get("preprocessing"):
                raise ValueError("빠른 비교는 기존 후보를 사용합니다. 전처리를 바꾸려면 전체 학습을 선택하세요.")
        else:
            kind, path, _config = self.source(proposed.get("source"))
            if not path.exists():
                raise ValueError("자료가 없습니다. 파일을 올리거나 연습용 자료를 만들어 주세요.")
            self.editor.validate(proposed.get("preprocessing", {}))
            if kind == "processed":
                # GPU 작업을 예약하기 전에 구형 qa_id 없는 표를 알려 준다.
                import pyarrow.parquet as pq
                from ml_pipeline.pipelines.cache_building.nodes import MODEL_COLUMNS
                rename = _config.get("output_columns", {}).get("rename", {})
                missing = {rename.get(name, name) for name in MODEL_COLUMNS} - set(pq.read_schema(path).names)
                if missing:
                    raise ValueError(f"최신 QA번호 전처리가 필요합니다. 최신 QA Parquet를 선택하거나 원천을 다시 전처리하세요: {sorted(missing)}")
            if kind == "processed" and proposed.get("preprocessing"):
                raise ValueError("전처리 결과를 사용할 때는 그 결과의 설정을 유지합니다. 전처리를 바꾸려면 원천 자료를 선택하세요.")
            if kind == "raw":
                entries = raw_sources(path)
                if {item["split"] for item in entries} != {"T", "V"}:
                    raise ValueError("Train과 Validation 자료가 모두 필요합니다.")
                # 앞부분을 읽어 필수 컬럼 연결을 확인한다. 잘못된 CSV를 긴 학습에 넣지 않는다.
                preview_editor = Editor(self.project, path)
                config = preview_editor.validate(proposed.get("preprocessing", {}))
                for split in ("T", "V"):
                    index = next(i for i, entry in enumerate(entries) if entry["split"] == split)
                    preview_editor.sample(config, index, canonical=True)
        if mode == "full":
            _, choice = choose_model(self.project, self.editor.configuration()["parameters"]["embedding"], proposed.get("embedding_choice"))
            proposed = {**proposed, "embedding_choice": choice}
        elif "embedding_choice" in proposed:
            raise ValueError("빠른 비교는 저장된 벡터를 사용합니다. 임베딩 모델 변경은 전체 학습에서 선택하세요.")
        profile = proposed.get("comparison_profile", "quick")
        if profile not in {"quick", "report"}:
            raise ValueError("간단 탐색 또는 보고서 전체 탐색을 선택하세요.")
        device = proposed.get("device", "auto")
        if device not in {"auto", "cpu", "cuda"}:
            raise ValueError("GPU 또는 CPU를 선택하세요.")
        return {**proposed, "name": name.strip(), "mode": mode, "settings": settings, "model_settings": models, "device": device}

    def enqueue(self, proposed):
        """검증한 설정 사본을 실행기 큐에 넣는다. 웹 컨테이너에는 PyTorch가 없어도 된다."""
        request = self.validate(proposed)
        workers = [worker for worker in self.workers() if request["device"] in ("auto", worker["device"])]
        workers = [worker for worker in workers if "qa_20261008" in worker.get("capabilities", [])]
        if not workers:
            raise ValueError("QA번호·11개 특징 실행기를 업데이트하세요. Start-Workbench.cmd를 다시 실행하세요.")
        if request["mode"] == "full":
            workers = [worker for worker in workers if "embedding_sources" in worker.get("capabilities", [])]
            if not workers:
                raise ValueError("임베딩 선택 실행기를 업데이트하세요. Start-Workbench.cmd를 다시 실행하세요.")
        if "composite_search" in request:
            workers = [worker for worker in workers if "composite_candidates" in worker.get("capabilities", [])]
            if not workers:
                raise ValueError("결합 후보군 실행기를 업데이트하세요. Start-Workbench.cmd를 다시 실행하세요.")
        # 옛 worker가 체크 목록을 무시하고 전체 모델을 학습하지 못하게 별도 기능/큐로 보호한다.
        if "selected_models" in request:
            workers = [worker for worker in workers if "model_selection" in worker.get("capabilities", [])]
            if not workers:
                raise ValueError("모델 체크 실행기를 업데이트하세요. Start-Workbench.cmd를 다시 실행하세요.")
        if request["model_settings"]:
            workers = [worker for worker in workers if "model_specific_settings" in worker.get("capabilities", [])]
            if not workers:
                raise ValueError("모델별 설정 실행기를 업데이트하세요. Start-Workbench.cmd를 다시 실행하세요.")
        if request["mode"] == "compare":
            workers = [worker for worker in workers if "seven_model_comparison" in worker.get("capabilities", [])]
            if not workers:
                raise ValueError("여러 모델 비교 실행기를 업데이트하세요. Start-Workbench.cmd를 다시 실행하면 이미지가 갱신됩니다.")
        if not workers:
            raise ValueError("학습 실행기가 연결되지 않았습니다. Start-Workbench.cmd로 실행하세요.")
        worker = sorted(workers, key=lambda item: item["device"] != "cuda")[0]
        identifier = uuid.uuid4().hex
        job = self.jobs / identifier
        parameters, catalog = (deepcopy(self.editor.configuration()[key]) for key in ("parameters", "catalog"))
        original_catalog = deepcopy(catalog)
        is_demo = False
        if request["mode"] in {"fast", "compare"}:
            original_catalog, source_parameters = self.fast_definition(request["source"])
            original_catalog = deepcopy(original_catalog)
            parameters["data_processing"] = deepcopy(source_parameters["data_processing"])
            is_demo = source_parameters.get("mlops", {}).get("data_origin") == "synthetic_demo"
        elif request.get("source", "").startswith("prepared-"):
            is_demo = read_json(self.editor.job_path(request["source"][len("prepared-"):]) / "job.json").get("demo", False)
        elif request.get("source", "").startswith("upload-"):
            is_demo = read_json(self.inputs / valid_id(request["source"][len("upload-"):]) / "dataset.json").get("demo", False)
        parameters["mlops"]["data_origin"] = "synthetic_demo" if is_demo else "user_data"
        for entry in catalog.values():
            if isinstance(entry, dict) and "filepath" in entry:
                original = Path(entry["filepath"])
                relative = original.relative_to("data")
                entry["filepath"] = self.editor.portable(job / relative)
        for name in ("intent_merge", "template_fixes"):
            catalog[name] = original_catalog[name]
        if request["mode"] in {"fast", "compare"}:
            # 원래 캐시·후보와 임베딩 설정을 재사용하되 새 모델/평가 결과만 새 폴더에 저장한다.
            for name in FAST_INPUTS:
                if name in original_catalog:
                    catalog[name] = original_catalog[name]
            for pattern in ("{split}_candidates", "model_{name}"):
                catalog[pattern] = original_catalog[pattern]
            from ml_pipeline.mlops.tracking import dataset_path
            source_catalog = self.catalog(original_catalog)
            metadata = read_json(dataset_path(source_catalog, "verifier_metadata"))
            # verifier_metadata는 새 학습 출력이므로 이전 메타데이터 파일을 덮어쓰지 않는다.
            catalog["verifier_metadata"]["filepath"] = self.editor.portable(job / "06_models/verifier_metadata.json")
            parameters["embedding"].update(model_name=metadata["embedding_model"], revision=metadata.get("embedding_revision"), max_seq_length=metadata["max_seq_length"])
            pipelines = ["architecture_comparison" if request["mode"] == "compare" else "fast_training"]
        else:
            kind, source, preprocessing = self.source(request["source"])
            parameters["data_processing"] = {**preprocessing, **request.get("preprocessing", {})}
            if kind == "raw":
                parameters["data_processing"]["raw_shop_dir"] = self.editor.portable(source)
                pipelines = ["full"]
            else:
                catalog["shop_qa_clean"]["filepath"] = self.editor.portable(source)
                pipelines = ["model_training", "research"]
        for key, value in request["settings"].items():
            section, kind, *_ = FIELDS[key]
            parameters[section][key] = kind(value)
        if request["mode"] == "compare":
            parameters["comparison"]["composites"] = True
        if "selected_models" in request:
            parameters["comparison"]["selected_models"] = request["selected_models"]
            parameters["comparison"]["composites"] = any(MODEL_OPTIONS[name]["group"] != "single" for name in request["selected_models"])
        if "composite_search" in request:
            parameters["comparison"]["composite_search"] = request["composite_search"]
            parameters["comparison"]["composites"] = bool(composite_specs(
                parameters["comparison"].get("selected_models"), request["composite_search"]))
        # 간단 탐색 기본값을 먼저 적용하고, 사용자가 지정한 모델 값은 마지막에 적용한다.
        # LGB 반복 상한 변경이 XGB·CatBoost로 번지지 않는다.
        profile = request.get("comparison_profile", "quick" if request["mode"] == "compare" else "report")
        if request["mode"] != "fast" and profile == "quick":
            parameters["comparison"]["run_ablation"] = False
        defaults = model_defaults(parameters, profile)
        for model, values in defaults.items():
            if model != "lightgbm_base":
                parameters["comparison_" + model] = values
        for model, values in request["model_settings"].items():
            section = "verifier" if model == "lightgbm_base" else "comparison_" + model
            parameters[section].update(values)
        if request["mode"] == "full":
            parameters["embedding"], _ = choose_model(self.project, parameters["embedding"], request["embedding_choice"])
        parameters["embedding"]["device"] = worker["device"]
        parameters["data_processing"]["scratch_dir"] = self.editor.portable(job / ".tmp")
        # 새 임베딩도 내용 해시로 재사용하고 Hugging Face 모델 다운로드 폴더는 공유한다.
        (job / "conf/base").mkdir(parents=True)
        (job / "conf/local").mkdir()
        atomic_text(job / "conf/base/parameters.yml", yaml.safe_dump(parameters, allow_unicode=True))
        atomic_text(job / "conf/base/catalog.yml", yaml.safe_dump(catalog, allow_unicode=True))
        # 구형 실행기는 이 대기 이름을 모르므로 새 QA/11개 특징 실험을 가져가지 않는다.
        queue = "queued_embedding_source" if request["mode"] == "full" else "queued_qa20261008"
        _, effective = (["lightgbm_base"], ["lightgbm_base"]) if request["mode"] == "fast" else resolve_models(
            parameters["comparison"].get("selected_models"), composites=parameters["comparison"].get("composites", True),
            composite_search=parameters["comparison"].get("composite_search"))
        state = {"id": identifier, "name": request["name"], "status": queue, "created": clock(), "mode": request["mode"],
                 "effective_models": ["lightgbm_base"] if request["mode"] == "fast" else effective,
                 "source": request.get("source", "existing_candidates"), "demo": is_demo, "device": worker["device"], "pipelines": pipelines, "request": request}
        atomic_json(job / "job.json", state)
        return self.job(identifier)

    def job_path(self, identifier):
        """예약된 실험 폴더만 접근하게 한다. ../ 같은 임의 경로는 허용하지 않는다."""
        path = self.jobs / valid_id(identifier)
        if not (path / "job.json").is_file():
            raise ValueError("실험 기록이 없습니다.")
        return path

    def job(self, identifier):
        """상태·진행 로그·성능·MLflow ID를 한 번에 반환한다. 긴 로그는 마지막 12KB만 보낸다."""
        folder = self.job_path(identifier)
        state = read_json(folder / "job.json")
        # 이전 버전 실행기는 queued_models를 가져가지 않는다. 화면에는 공통 대기 상태로 표시한다.
        if state["status"] in {"queued_compare", "queued_models", "queued_model_settings", "queued_model_selection", "queued_composite_candidates", "queued_qa20261008", "queued_embedding_source"}:
            state["status"] = "queued"
        state["tracking"] = read_json(folder / "tracking.json", {})
        state["metrics"] = read_json(folder / "08_reporting/test_metrics.json", {})
        comparison = folder / "08_reporting/research/model_compare.csv"
        state["architecture_results"] = json.loads(pd.read_csv(comparison).to_json(orient="records")) if comparison.is_file() else []
        state["log"] = ""
        path = folder / "pipeline.log"
        if path.is_file():
            with path.open("rb") as stream:
                stream.seek(max(0, path.stat().st_size - 12000))
                state["log"] = stream.read().decode("utf-8", errors="replace")
        return state

    def history(self):
        """최신 실험 30개와 기존 성능을 보여 준다. 기존 결과는 '기존 결과'라고 구별한다."""
        records = [self.job(path.parent.name) for path in sorted(self.jobs.glob("*/job.json"), key=lambda p: p.stat().st_mtime, reverse=True)[:30]]
        for item in records:
            item.pop("log", None)
        baseline = self.project / self.editor.configuration()["catalog"]["test_metrics"]["filepath"]
        if baseline.is_file():
            records.append({"id": "baseline", "name": "기존 결과 · 재학습 전", "status": "completed", "mode": "baseline", "metrics": read_json(baseline), "tracking": {}})
        return records

    def cancel(self, identifier):
        """중지 표시를 남긴다. 실제 종료는 해당 학습 프로세스를 소유한 실행기가 처리한다."""
        folder = self.job_path(identifier)
        state = read_json(folder / "job.json")
        if state["status"] not in ("queued", "queued_compare", "queued_models", "queued_model_settings", "queued_model_selection", "queued_composite_candidates", "queued_qa20261008", "queued_embedding_source", "running"):
            return self.job(identifier)
        (folder / "cancel.requested").touch()
        if state["status"] in ("queued", "queued_compare", "queued_models", "queued_model_settings", "queued_model_selection", "queued_composite_candidates", "queued_qa20261008", "queued_embedding_source"):
            state.update(status="cancelled", finished=clock())
            atomic_json(folder / "job.json", state)
        return self.job(identifier)


def register_workbench(app, editor, checked):
    """기존 편집기 접근 검사 아래 작업실 화면·학습·업로드 API를 등록한다."""
    from fastapi import Body, HTTPException, Request
    from fastapi.responses import HTMLResponse
    workbench = Workbench(editor.project)

    @app.get("/editor/workbench", response_class=HTMLResponse)
    def page():
        """받는 사람이 처음 여는 단계별 작업실이다."""
        return files("ml_pipeline.resources").joinpath("workbench.html").read_text(encoding="utf-8")

    @app.get("/editor/api/workbench/status")
    def status():
        """자료·학습 실행기·기본 학습 설정을 조회한다."""
        return checked(workbench.status)

    @app.get("/editor/api/workbench/jobs")
    def history():
        """실험 결과를 비교할 목록이다."""
        return checked(workbench.history)

    @app.post("/editor/api/workbench/jobs")
    def enqueue(payload: dict = Body(...)):
        """화면에서 확정한 조건을 실제 학습 큐에 예약한다."""
        return checked(workbench.enqueue, payload)

    @app.get("/editor/api/workbench/jobs/{identifier}")
    def job(identifier: str):
        """학습 진행 상황과 최종 정밀도·재사용 비율을 조회한다."""
        return checked(workbench.job, identifier)

    @app.post("/editor/api/workbench/jobs/{identifier}/cancel")
    def cancel(identifier: str):
        """선택한 학습만 중지한다."""
        return checked(workbench.cancel, identifier)

    @app.post("/editor/api/workbench/datasets")
    def dataset(payload: dict = Body(...)):
        """업로드 파일을 담을 독립된 자료함을 만든다."""
        return checked(workbench.create_dataset, payload.get("name", "내 자료"))

    @app.post("/editor/api/workbench/demo")
    def demo():
        """버튼 한 번으로 형식 연습용 가상 상담 자료를 준비한다."""
        return checked(workbench.demo)

    @app.post("/editor/api/workbench/datasets/{identifier}/files")
    async def upload(identifier: str, request: Request, filename: str, split: str):
        """브라우저 파일을 조각씩 저장한다. 업로드 중 끊기면 임시 파일만 삭제한다."""
        folder, target = checked(workbench.upload_target, identifier, filename, split)
        temporary = target.with_suffix(target.suffix + ".part")
        count = 0
        # 대형 데이터는 브라우저 업로드 외에 data/01_raw/shop에 직접 넣는 방식도 제공한다.
        limit = 5 * 1024 ** 3
        if shutil.disk_usage(folder).free < 100 * 1024 ** 2:
            raise HTTPException(400, "자료 드라이브의 여유 공간이 부족합니다.")
        try:
            with temporary.open("xb") as stream:
                async for chunk in request.stream():
                    count += len(chunk)
                    if count > limit:
                        raise HTTPException(413, "파일 하나는 최대 5GB입니다. 더 큰 파일은 data/01_raw/shop에 직접 넣으세요.")
                    stream.write(chunk)
            if not count:
                raise HTTPException(400, "파일이 비어 있습니다.")
            # ZIP 중앙 목록과 CSV 존재 여부를 확인한다. 내용을 임의 경로로 풀지 않는다.
            if target.suffix == ".zip":
                import zipfile
                if not zipfile.is_zipfile(temporary):
                    raise HTTPException(400, "올바른 ZIP 파일이 아닙니다.")
                with zipfile.ZipFile(temporary) as archive:
                    if not any(name.lower().endswith(".csv") for name in archive.namelist()):
                        raise HTTPException(400, "ZIP 안에 CSV가 없습니다.")
            temporary.replace(target)
            return checked(workbench.finish_upload, folder, target, filename, split, count)
        finally:
            temporary.unlink(missing_ok=True)
