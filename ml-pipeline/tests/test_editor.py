"""실제 사용자 자료를 바꾸지 않고 임시 자료로 프로젝트 동작을 확인하는 테스트.
각 test_ 함수 아래에 무엇을 확인하는지 적었다."""

import json
import os
from pathlib import Path
import shutil
import tempfile
import time
import unittest

import pandas as pd
import pyarrow.parquet as pq

from ml_pipeline.bootstrap import initialize
from ml_pipeline.datasets import ParquetBatchDataset
from ml_pipeline.editor import Editor
from ml_pipeline.editor import atomic_json
from ml_pipeline.preprocessing.columns import RAW_COLUMNS, CanonicalSource, apply_columns, column_rules
from ml_pipeline.pipelines.data_processing.nodes import load_shop_csvs, stream_shop_qa, clean_intent_batches


def fixture_project(target):
    """실제 학습 자료를 건드리지 않는 임시 프로젝트를 만든다.
    코드·기본 설정을 복사하고 컬럼 이름이 다른 세미콜론 CSV를 넣어 읽기·실행을 검사한다."""
    project = Path(__file__).resolve().parents[1]
    target = Path(target)
    shutil.copytree(project / "src", target / "src")
    shutil.copytree(project / "conf/base", target / "conf/base")
    (target / "conf/local").mkdir()
    shutil.copy2(project / "pyproject.toml", target / "pyproject.toml")
    initialize(target / "data")
    # 전처리 검사는 전처리만 확인한다. MLflow 서버·DB·모델 복원은 test_mlops에서 별도로 검증한다.
    (target / "conf/local/parameters_tracking_test.yml").write_text("mlops:\n  enabled: false\n")
    rows = []
    for index, speaker, text in [(1, "c", "배송비 얼마예요?"), (2, "s", "3000원입니다.")]:
        row = {name: "" for name in RAW_COLUMNS}
        row.update({"QA번호": "1", "QA여부": "q" if speaker == "c" else "a", "발화자": speaker, "상담내순번": str(index), "카테고리": "배송", "상담번호": "001",
                    "발화문": text, "인텐트": "배송_지역_요청", "감성": "중립", "가격": "3000원" if speaker == "s" else ""})
        rows.append(row)
    pd.DataFrame(rows).rename(columns={"발화문": "문의내용"}).to_csv(target / "data/01_raw/shop/train.csv", index=False, sep=";", encoding="utf-8-sig")
    return target


def proposed():
    """테스트에서 사용할 컬럼 변경 설정을 만든다.
    문의·답변 이름 변경, 글자 수·고정값·복사 컬럼을 포함한다."""
    return {"method": "mldata", "method_options": {}, "csv": {"encoding": "utf-8-sig", "delimiter": ";", "column_map": {"발화문": "문의내용"}},
            "output_columns": {"rename": {"text": "문의", "reply": "답변", "seq": "순번", "intent_clean": "의도", "reply_has_fact": "문구변경"},
                               "add": [{"name": "문의_길이", "operation": "length", "source": "문의"},
                                       {"name": "출처", "operation": "constant", "value": "소상공인"},
                                       {"name": "변경복사", "operation": "copy", "source": "문구변경"},
                                       {"name": "길이복사", "operation": "copy", "source": "문의_길이"}]}}


class TestEditor(unittest.TestCase):
    """관련 기능의 테스트를 모은 묶음.
    아래 test_ 함수들이 각각 작은 자료로 한 가지 조건을 확인한다."""
    def test_raw_mapping_preview_and_saved_column_types_match_streaming(self):
        """검사: 다른 CSV 컬럼 이름을 연결한 뒤 미리보기와 전체 처리의 컬럼·값·저장 타입이 일치하는가."""
        with tempfile.TemporaryDirectory() as folder:
            project = fixture_project(folder)
            editor = Editor(project)
            config = editor.validate(proposed())
            preview = editor.preview(proposed())
            self.assertEqual(preview["qa_rows"], 1)
            self.assertIn("문의", preview["after"]["columns"])
            self.assertNotIn("text", preview["after"]["columns"])
            config.update(raw_shop_dir=str(project / "data/01_raw/shop"), scratch_dir=str(project / "scratch"), batch_size=1)
            manifest = load_shop_csvs(config["raw_shop_dir"], config)
            mapping = json.loads((project / "data/01_raw/intent_merge_20261008.json").read_text())
            clean = list(clean_intent_batches(stream_shop_qa(manifest, config), mapping, config))
            path = project / "edited.parquet"
            dataset = ParquetBatchDataset(str(path), batch_size=1, clean=True)
            dataset.save(iter([clean[0].iloc[:0], *clean]))
            frame = pd.read_parquet(path)
            self.assertEqual(frame.loc[0, "문의_길이"], len("배송비 얼마예요?"))
            self.assertEqual(frame.loc[0, "길이복사"], frame.loc[0, "문의_길이"])
            self.assertEqual(frame.loc[0, "출처"], "소상공인")
            self.assertTrue(frame.loc[0, "변경복사"])
            schema = pq.read_schema(path)
            self.assertEqual(str(schema.field("문의_길이").type), "int64")
            self.assertEqual(str(schema.field("변경복사").type), "bool")
            canonical = next(CanonicalSource(dataset.load(), config).iter_batches(columns=["text", "reply", "seq", "intent_clean"]))
            self.assertEqual(canonical.loc[0, "text"], "배송비 얼마예요?")
            self.assertEqual(canonical.loc[0, "intent_clean"], "배송_지역_질문")

    def test_column_collisions_missing_sources_and_invalid_operations_are_rejected(self):
        """검사: 중복 컬럼 이름, 없는 원본 컬럼, 허용하지 않은 추가 연산을 저장 전에 거절하는가."""
        cases = [
            {"rename": {"text": "reply"}},
            {"rename": {"text": "문의"}, "add": [{"name": "text", "operation": "constant", "value": "x"}]},
            {"add": [{"name": "x", "operation": "copy", "source": "missing"}]},
            {"add": [{"name": "x", "operation": "eval", "source": "text"}]},
            {"add": [{"name": "x", "operation": [], "source": "text"}]},
        ]
        for rule in cases:
            with self.subTest(rule=rule), self.assertRaises(ValueError):
                column_rules({"output_columns": rule})
        with self.assertRaises(ValueError):
            apply_columns(pd.DataFrame({"intent": ["x"]}), {"output_columns": {"rename": {"text": "문의"}}})

    def test_saved_rules_are_local_and_loaded_by_next_session(self):
        """검사: 웹 설정이 local에 저장되고 기본 설정은 유지되며, 다음 실행에서도 저장한 설정을 읽는가."""
        with tempfile.TemporaryDirectory() as folder:
            project = fixture_project(folder)
            baseline = (project / "conf/base/parameters_data_processing.yml").read_bytes()
            Editor(project).save(proposed())
            loaded = Editor(project).config()
            self.assertEqual(loaded["output_columns"]["rename"]["text"], "문의")
            self.assertEqual((project / "conf/base/parameters_data_processing.yml").read_bytes(), baseline)
            with self.assertRaises(ValueError):
                Editor(project).validate({"raw_shop_dir": "/tmp/arbitrary"})

    def test_model_sampler_reads_renamed_existing_fields(self):
        """검사: 저장 컬럼 이름을 바꿔도 모델 단계가 원래와 동일한 자료를 선택하는가."""
        from tests.test_model_pipeline import fixture_qa
        from ml_pipeline.pipelines.cache_building.nodes import select_model_data

        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            original = ParquetBatchDataset(str(folder / "original.parquet"), clean=True)
            edited = ParquetBatchDataset(str(folder / "edited.parquet"), clean=True)
            frame = fixture_qa()
            rules = proposed()
            original.save(iter([frame]))
            edited.save(iter([apply_columns(frame, rules)]))
            model = {"seed": 42, "n_build": 60, "n_train": 120, "max_eval_rows": None, "exclude_build_consults": True}
            before = select_model_data(original.load(), model)
            after = select_model_data(edited.load(), model, rules)
            for first, second in zip(before[:4], after[:4]):
                pd.testing.assert_frame_equal(first, second)
            self.assertEqual(before[4], after[4])

    def test_real_job_uses_snapshot_and_preserves_baseline(self):
        """검사: 실제 Kedro 웹 작업이 설정 사본으로 완료되고 기존 전처리 결과를 덮어쓰지 않는가."""
        with tempfile.TemporaryDirectory() as folder:
            project = fixture_project(folder)
            baseline = project / "data/03_primary/shop_qa_clean.parquet"
            baseline.parent.mkdir(parents=True)
            baseline.write_bytes(b"existing-result")
            editor = Editor(project)
            state = editor.start(proposed())
            job_id = state["id"]
            with self.assertRaisesRegex(ValueError, "실행 중"):
                editor.start(proposed())
            deadline = time.monotonic() + 60
            while state["status"] in ("queued", "running") and time.monotonic() < deadline:
                time.sleep(.2)
                state = Editor(project).job(job_id)
            self.assertEqual(state["status"], "completed", state["log"])
            self.assertEqual(state["rows"], 1)
            self.assertIn("문의_길이", state["result"]["columns"])
            self.assertEqual(baseline.read_bytes(), b"existing-result")
            self.assertFalse((editor.jobs / "active.lock").exists())
            self.assertEqual(editor.job(job_id)["status"], "completed")
            import yaml
            snapshot = yaml.safe_load((editor.jobs / job_id / "conf/base/catalog.yml").read_text())
            self.assertEqual(snapshot["shop_qa_clean"]["filepath"], f"data/web_runs/{job_id}/03_primary/shop_qa_clean.parquet")
            self.assertEqual(snapshot["pca_model"]["filepath"], "data/06_models/pca.joblib")
            with self.assertRaises(ValueError):
                editor.job_path("../../conf")

    def test_cancel_marks_job_and_releases_lock(self):
        """검사: 실행 중지 후 cancelled 상태가 기록되고 동시 실행 잠금이 해제되는가."""
        with tempfile.TemporaryDirectory() as folder:
            project = fixture_project(folder)
            editor = Editor(project)
            state = editor.start(proposed())
            cancelled = editor.cancel(state["id"])
            self.assertEqual(cancelled["status"], "cancelled")
            self.assertFalse((editor.jobs / "active.lock").exists())

    def test_reused_process_id_after_restart_is_not_reported_as_running(self):
        """검사: 다른 프로세스가 같은 PID를 얻어도 예전 작업을 실행 중이라고 잘못 표시하지 않는가."""
        with tempfile.TemporaryDirectory() as folder:
            editor = Editor(fixture_project(folder))
            job_id = "a" * 32
            job = editor.jobs / job_id
            job.mkdir(parents=True)
            atomic_json(job / "job.json", {"id": job_id, "status": "running"})
            atomic_json(job / "process.json", {"pid": os.getpid()})
            self.assertEqual(editor.job(job_id)["status"], "failed")


if __name__ == "__main__":
    unittest.main()
