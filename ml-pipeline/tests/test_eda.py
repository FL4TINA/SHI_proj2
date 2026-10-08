"""실제 사용자 자료를 바꾸지 않고 임시 자료로 프로젝트 동작을 확인하는 테스트.
각 test_ 함수 아래에 무엇을 확인하는지 적었다."""

import json
from pathlib import Path
import tempfile
import unittest

import numpy as np
import pandas as pd
from fastapi import FastAPI
from fastapi.testclient import TestClient

from ml_pipeline.datasets import ReportBundleDataset
from ml_pipeline.editor import Editor, atomic_json, register_editor
from ml_pipeline.eda import EDA, profile
from tests.test_editor import fixture_project, proposed


class TestEDA(unittest.TestCase):
    """관련 기능의 테스트를 모은 묶음.
    아래 test_ 함수들이 각각 작은 자료로 한 가지 조건을 확인한다."""
    def test_statistics_handle_blanks_duplicates_identifiers_and_constants(self):
        """검사: 빈 문자열·결측·중복을 정확히 세고, ID와 상수 컬럼의 상관관계를 올바르게 처리하는가."""
        frame = pd.DataFrame({"text": ["abc", "abc", " ", None], "quantity": [1, 1, 3, np.inf],
                              "constant": [5, 5, 5, 5], "consult_id": ["10", "10", "12", "13"]})
        result = profile(frame)
        json.dumps(result, allow_nan=False)
        fields = {column["name"]: column for column in result["columns"]}
        self.assertEqual(result["duplicate_rows"], 1)
        self.assertEqual(fields["text"]["missing"], 2)
        self.assertEqual(fields["text"]["length"]["summary"]["mean"], 3)
        self.assertEqual(fields["text"]["top"], [{"label": "abc", "count": 2}])
        self.assertNotIn("consult_id", result["correlation"]["columns"])
        index = result["correlation"]["columns"].index("constant")
        self.assertTrue(all(value is None for value in result["correlation"]["values"][index]))
        text_index = result["correlation"]["columns"].index("글자 수 · text")
        self.assertEqual(result["correlation"]["pairs"][text_index][text_index], 2)

    def test_exact_counts_and_limits_for_csv_parquet_and_empty_files(self):
        """검사: 파일 전체 행 수와 표본 행 수를 구분하고, 행 수 제한·히스토그램·빈 파일을 올바르게 처리하는가."""
        with tempfile.TemporaryDirectory() as folder:
            project = fixture_project(folder)
            editor = Editor(project)
            editor.save(proposed())
            service = EDA(editor)
            report = service.analyze("raw:0", 2000)
            self.assertEqual(report["total_rows"], 2)
            self.assertFalse(report["truncated"])
            path = project / "data/03_primary/shop_qa_clean.parquet"
            path.parent.mkdir(parents=True)
            pd.DataFrame({"text": ["hello"] * 2003, "quantity": range(2003)}).to_parquet(path)
            report = service.analyze("shop_qa_clean", 2000)
            self.assertEqual(report["total_rows"], 2003)
            self.assertEqual(report["rows"], 2000)
            self.assertTrue(report["truncated"])
            self.assertEqual(report["columns"][1]["numeric"]["summary"]["max"], 1999)
            self.assertEqual(sum(bin["count"] for bin in report["columns"][1]["numeric"]["histogram"]), 2000)
            csv = project / "data/01_raw/shop/train.csv"
            pd.DataFrame({"field": range(2001)}).to_csv(csv, sep=";", index=False)
            self.assertIsNone(service.analyze("raw:0", 2000)["total_rows"])
            pd.DataFrame({"text": pd.Series(dtype=str)}).to_parquet(path)
            empty = service.analyze("shop_qa_clean", 2000)
            self.assertEqual(empty["rows"], 0)
            json.dumps(empty, allow_nan=False)

    def test_web_results_and_reports_are_read_without_modifying_files(self):
        """검사: 웹 실행 결과와 기존 평가 보고서를 읽어도 원본 내용이 바뀌지 않고 잘못된 자료 ID는 거절되는가."""
        with tempfile.TemporaryDirectory() as folder:
            project = fixture_project(folder)
            editor = Editor(project)
            run = editor.jobs / ("a" * 32)
            (run / "03_primary").mkdir(parents=True)
            atomic_json(run / "job.json", {"status": "completed", "created": "2026-10-06"})
            result = run / "03_primary/shop_qa_clean.parquet"
            pd.DataFrame({"문의": ["hello"], "문의_길이": [5]}).to_parquet(result)
            reporting = project / "data/08_reporting"
            reporting.mkdir(parents=True)
            atomic_json(reporting / "test_metrics.json", {"rows": 42})
            before = {path: path.read_bytes() for path in (result, reporting / "test_metrics.json")}
            service = EDA(editor)
            self.assertEqual(service.analyze("job:" + "a" * 32, 2000)["rows"], 1)
            self.assertEqual(service.reports()["metrics"]["rows"], 42)
            for path, content in before.items():
                self.assertEqual(path.read_bytes(), content)
            for value in (True, 0, 50001):
                with self.assertRaises(ValueError):
                    service.analyze("raw:0", value)
            with self.assertRaises(ValueError):
                service.analyze("../../conf/base/catalog.yml", 2000)

    def test_research_downloads_are_manifest_limited_and_editor_guarded(self):
        """보고서만 내려받을 수 있고 경로 이탈·외부 링크·비활성 편집기 접근은 막아야 한다."""
        with tempfile.TemporaryDirectory() as folder:
            project = fixture_project(folder)
            root = project / "data/08_reporting/eda"
            ReportBundleDataset(str(root)).save({"1_category.png": b"PNG", "variables.csv": pd.DataFrame({"name": ["text"]})})
            service = EDA(Editor(project))
            self.assertEqual(len(service.reports()["files"]), 2)
            with self.assertRaises(ValueError):
                service.report_file("eda", "../pyproject.toml")
            with self.assertRaises(ValueError):
                service.report_file("eda", "missing.csv")
            (root / "external.csv").symlink_to(project / "pyproject.toml")
            atomic_json(root / "manifest.json", {"files": ["1_category.png", "variables.csv", "external.csv"]})
            with self.assertRaises(ValueError):
                service.report_file("eda", "external.csv")
            for enabled in (False, True):
                app = FastAPI()
                register_editor(app, project, enabled=enabled)
                with TestClient(app) as client:
                    response = client.get("/editor/api/eda/files/eda/variables.csv")
                    self.assertEqual(response.status_code, 200 if enabled else 403)
                    if enabled:
                        self.assertIn("attachment", response.headers["content-disposition"])
                        self.assertEqual(client.get("/editor/api/eda/files/eda/external.csv").status_code, 400)

    def test_api_is_available_only_with_local_editor_and_rejects_unknown_sources(self):
        """검사: 편집기가 꺼지면 EDA 접근도 차단되고, 켜졌을 때 허용된 자료와 화면 파일만 읽는가."""
        with tempfile.TemporaryDirectory() as folder:
            project = fixture_project(folder)
            Editor(project).save(proposed())
            for enabled in (False, True):
                app = FastAPI()
                register_editor(app, project, enabled=enabled)
                with TestClient(app) as client:
                    self.assertEqual(client.get("/editor/eda").status_code, 200 if enabled else 403)
                    self.assertEqual(client.get("/editor/api/eda/datasets").status_code, 200 if enabled else 403)
                    if enabled:
                        response = client.get("/editor/api/eda/profile", params={"dataset": "raw:0", "limit": 2000})
                        self.assertEqual(response.status_code, 200, response.text)
                        self.assertEqual(response.json()["rows"], 2)
                        self.assertEqual(client.get("/editor/api/eda/profile", params={"dataset": "/etc/passwd"}).status_code, 400)
                        self.assertEqual(client.get("/editor/assets/eda.js").status_code, 200)


if __name__ == "__main__":
    unittest.main()
