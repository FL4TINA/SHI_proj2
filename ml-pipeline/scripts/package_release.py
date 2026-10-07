"""다른 사람이 사용할 소스 ZIP을 만드는 포장 도구.
코드·기본 설정·설명서·테스트를 담고 실제 자료·로컬 설정·비밀값·캐시는 제외한다."""

import argparse
import hashlib
import json
from pathlib import Path
import re
import zipfile

TOP_LEVEL = (
    "README.md", "Start-Workbench.cmd", "Start-Workbench-CPU.cmd", "Dockerfile", "compose.yaml", "compose.dev.yaml", "compose.release.yaml",
    ".python-version", "pyproject.toml", "requirements-web.lock.txt", "requirements-training.lock.txt", "requirements.txt", "requirements-viz.txt", "requirements-embedding.txt",
    ".env.example", ".dockerignore", ".gitignore",
)
SOURCE_DIRS = ("src", "conf/base", "docs", "docker", "scripts", "tests", ".github/workflows")


def package(project, output=None):
    """입력: 프로젝트 위치와 선택적인 ZIP 저장 위치.
    처리: 버전을 읽고 허용한 코드 폴더·파일을 모아 파일별 SHA-256과 크기를 기록한다.
    출력: 배포 ZIP 위치. 새 설치용 data·conf/local의 빈 폴더 표시도 넣는다.
    해시 목록은 ZIP 안 파일이 원래 내용과 같은지 확인할 때 쓴다."""
    project = Path(project).resolve()
    version_text = (project / "src/ml_pipeline/__init__.py").read_text()
    version = re.search(r'__version__\s*=\s*"([\d.]+)"', version_text).group(1)
    name = f"ml-pipeline-{version}"
    target = Path(output) if output else project / "dist" / f"{name}.zip"
    target.parent.mkdir(parents=True, exist_ok=True)
    selected = [project / name for name in TOP_LEVEL]
    for directory in SOURCE_DIRS:
        selected.extend(path for path in (project / directory).rglob("*") if path.is_file())
    entries = {}
    for path in sorted(set(selected)):
        relative = path.relative_to(project)
        if any(part == "__pycache__" or part.endswith(".egg-info") for part in relative.parts) or path.suffix in (".pyc", ".log"):
            continue
        if "credential" in path.name.lower() or path.is_symlink():
            continue
        entries[relative.as_posix()] = path.read_bytes()
    entries["data/.gitkeep"] = b""
    entries["conf/local/.gitkeep"] = b""
    manifest = {path: {"sha256": hashlib.sha256(content).hexdigest(), "bytes": len(content)} for path, content in entries.items()}
    entries["release-manifest.json"] = json.dumps(manifest, indent=2, ensure_ascii=False).encode()
    with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for path, content in sorted(entries.items()):
            archive.writestr(f"{name}/{path}", content)
    return target


def main():
    """명령줄의 --project와 --output을 읽어 배포 ZIP을 만들고 저장 위치를 출력한다."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", default=str(Path(__file__).resolve().parents[1]))
    parser.add_argument("--output")
    args = parser.parse_args()
    print(package(args.project, args.output))


if __name__ == "__main__":
    main()
