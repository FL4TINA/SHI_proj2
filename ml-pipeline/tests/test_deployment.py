"""실제 사용자 자료를 바꾸지 않고 임시 자료로 프로젝트 동작을 확인하는 테스트.
각 test_ 함수 아래에 무엇을 확인하는지 적었다."""

import importlib
import importlib.util
import pickle
import json
from pathlib import Path
import tempfile
import unittest
import zipfile

from ml_pipeline.bootstrap import initialize


class TestDeployment(unittest.TestCase):
    """관련 기능의 테스트를 모은 묶음.
    아래 test_ 함수들이 각각 작은 자료로 한 가지 조건을 확인한다."""
    def test_defaults_initialize_without_raw_data_and_preserve_existing_rules(self):
        """검사: 새 설치에서 기본 규칙이 생성되고, 이미 수정한 규칙은 다시 실행해도 덮어쓰지 않는가."""
        with tempfile.TemporaryDirectory() as folder:
            data = Path(folder) / "data"
            created = initialize(data)
            self.assertEqual(len(created), 3)
            self.assertTrue((data / "01_raw/shop").is_dir())
            mapping = json.loads((data / "01_raw/intent_merge.json").read_text())
            self.assertEqual(mapping["배송_지역_요청"], "배송_지역_질문")
            custom = b'{"custom": "rule"}'
            (data / "01_raw/intent_merge.json").write_bytes(custom)
            (data / "01_raw/template_fixes.csv").write_text("keep my reviewed fixes")
            self.assertEqual(initialize(data), [])
            self.assertEqual((data / "01_raw/intent_merge.json").read_bytes(), custom)
            self.assertEqual((data / "01_raw/template_fixes.csv").read_text(), "keep my reviewed fixes")

    def test_release_includes_rules_but_excludes_data_local_configuration_and_caches(self):
        """검사: 배포 ZIP에 기본 규칙은 포함되지만 실제 자료·비밀 설정·캐시는 빠지는가."""
        project = Path(__file__).resolve().parents[1]
        spec = importlib.util.spec_from_file_location("package_release", project / "scripts/package_release.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        with tempfile.TemporaryDirectory() as folder:
            artifact = module.package(project, Path(folder) / "release.zip")
            with zipfile.ZipFile(artifact) as archive:
                members = [name.split("/", 1)[1] for name in archive.namelist()]
                self.assertIn("compose.release.yaml", members)
                self.assertIn("Build-CUDA.bat", members)
                self.assertIn("Build-CPU.bat", members)
                self.assertIn("Diagnose-Workbench.cmd", members)
                self.assertIn("scripts/Diagnose-Workbench.ps1", members)
                self.assertIn("scripts/diagnose_runtime.py", members)
                self.assertIn("docker/Dockerfile.runtime", members)
                self.assertIn("scripts/Build-Runtime.ps1", members)
                self.assertIn("src/ml_pipeline/resources/intent_merge.json", members)
                self.assertIn(".env.example", members)
                self.assertIn("release-manifest.json", members)
                self.assertIn("requirements/requirements-web.lock.txt", members)
                self.assertIn("requirements/requirements-training.lock.txt", members)
                self.assertIn("src/ml_pipeline/web/editor.py", members)
                self.assertIn("src/ml_pipeline/mlops/model_bundle.py", members)
                self.assertIn("src/ml_pipeline/model_bundle.py", members)
                self.assertIn("docs/README.md", members)
                self.assertNotIn("requirements-web.lock.txt", members)
                for name in members:
                    self.assertFalse(name.startswith("data/") and name != "data/.gitkeep", name)
                    self.assertFalse(name.startswith("conf/local/") and name != "conf/local/.gitkeep", name)
                    self.assertNotIn("__pycache__", name)
                    self.assertNotIn(".egg-info", name)
                    self.assertNotIn(".viz/", name)
                    self.assertNotIn(".env", name if name != ".env.example" else "")
                    self.assertNotIn("Move-ToD", name)


    def test_document_links_resolve_after_folder_cleanup(self):
        """목적별 MD 이동 후 사용자 문서·코드 README에서 실제 파일을 열 수 있어야 한다."""
        import re
        project = Path(__file__).resolve().parents[1]
        pages = [project / "README.md", project / "ARCHITECTURE.md", project / "src/ml_pipeline/README.md"]
        pages += list((project / "docs").rglob("*.md"))
        for page in pages:
            for target in re.findall(r"!?\[[^\]\n]*\]\(([^\s)]+)\)", page.read_text()):
                if re.match(r"(?:[a-zA-Z][\w+.-]*:|#|/)", target):
                    continue
                target = target.split("#", 1)[0]
                if target:
                    self.assertTrue((page.parent / target).is_file(), f"{page.relative_to(project)} -> {target}")

    def test_legacy_module_paths_resolve_to_moved_implementations(self):
        """검사: 옛 import·패치·저장 모델 경로도 새 실제 모듈과 같은 객체를 가리키는가."""
        groups = {
            "web": ("editor", "eda", "workbench"),
            "mlops": ("tracking", "registry", "handoff", "backend_link", "monitoring", "model_bundle"),
        }
        for group, names in groups.items():
            for name in names:
                with self.subTest(module=name):
                    legacy = importlib.import_module(f"ml_pipeline.{name}")
                    moved = importlib.import_module(f"ml_pipeline.{group}.{name}")
                    self.assertIs(legacy, moved)
        # 옛 pickle의 모듈/클래스 참조를 그대로 읽어 실제 예측 클래스로 연결한다.
        from ml_pipeline.mlops.model_bundle import SemanticCacheModel
        legacy_class = pickle.loads(b"cml_pipeline.model_bundle\nSemanticCacheModel\n.")
        self.assertIs(legacy_class, SemanticCacheModel)


if __name__ == "__main__":
    unittest.main()
