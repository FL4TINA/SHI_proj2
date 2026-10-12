"""Linux/macOS용 설치 환경 준비. 기본은 명시적 갱신, Start는 --check-only로 검사만 한다.
Windows는 호스트 Python 없이 같은 역할의 Build-Runtime.ps1을 사용한다.
"""

import argparse
import hashlib
import json
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[1]


def docker(*args, capture=False, optional=False):
    """Docker 종료 코드 검사. 없는 이미지/재사용 불가 검사만 실패를 허용한다."""
    result = subprocess.run(["docker", *args], cwd=ROOT, text=True,
                            capture_output=capture, check=False)
    if result.returncode:
        if optional:
            return None
        raise RuntimeError(f"Docker failed ({result.returncode}): {' '.join(args[:5])}")
    return result.stdout.strip() if capture else ""


def file_hash(name):
    """OS에 따른 줄바꿈 차이는 제외하고 설치 목록/환경 설계 변경을 감지한다."""
    return hashlib.sha256((ROOT / name).read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def prepare(cpu=False, web_only=False, ensure=False, fresh=False, check_only=False, reuse_only=False, training_source_image="", web_source_image=""):
    """기본 호출은 명시적 준비. check_only는 환경이 없거나 다르면 설치하지 않고 종료한다."""
    if check_only and fresh:
        raise ValueError("check-only cannot install or rebuild environments")
    if reuse_only and (check_only or fresh):
        raise ValueError("reuse-only cannot be combined with check-only or fresh")
    config = json.loads(docker("compose", "--profile", "*", "config", "--format", "json", capture=True))
    definitions = [("viz", "web", "WEB_RUNTIME_IMAGE", "requirements/requirements-web.lock.txt")]
    if not web_only:
        definitions.append(("ml-pipeline-cpu" if cpu else "ml-pipeline", "training",
                            "TRAINING_RUNTIME_IMAGE", "requirements/requirements-training.lock.txt"))
    for service_name, kind, key, lock in definitions:
        service = config["services"][service_name]
        settings = service["build"]["args"]
        image = settings[key]
        labels = {"io.shi.runtime.kind": kind, "io.shi.runtime.lock": file_hash(lock),
                  "io.shi.runtime.recipe": file_hash("docker/Dockerfile.runtime")}
        build_args = ["--build-arg", "RUNTIME_LOCK=" + labels["io.shi.runtime.lock"],
                      "--build-arg", "RUNTIME_RECIPE=" + labels["io.shi.runtime.recipe"]]
        if kind == "training":
            for arg, suffix in (("TORCH_VERSION", "torch"), ("TORCH_INDEX_URL", "index"), ("CUDA_REQUIRED", "cuda")):
                value = str(settings[arg])
                labels["io.shi.runtime." + suffix] = value
                build_args.extend(["--build-arg", arg + "=" + value])
        inspection = docker("image", "inspect", "--format", "{{json .Config.Labels}}", image,
                            capture=True, optional=True)
        # 평소 시작은 검사만 한다. 없는 환경의 자동 설치·이전 앱 가져오기도 금지한다.
        if inspection is None and check_only:
            mode = " --web-only" if kind == "web" else " --cpu" if cpu else ""
            raise RuntimeError(f"Environment missing: {image}. Run python3 scripts/build-runtime.py{mode} explicitly, then Start-Workbench. No packages downloaded.")
        if inspection is not None and not fresh:
            actual = json.loads(inspection) or {}
            if all(actual.get(key) == value for key, value in labels.items()):
                print(f"ENV REUSED: {image} (no dependency installation)", flush=True)
                continue
            if ensure or check_only:
                mode = " --web-only" if kind == "web" else " --cpu" if cpu else ""
                raise RuntimeError(f"Environment changed: {image}. Run python3 scripts/build-runtime.py{mode}, then Start-Workbench. No packages downloaded.")
        existing = (training_source_image if kind == "training" else web_source_image) or service["image"]
        old = None if (inspection is not None and not reuse_only) or fresh else docker("image", "inspect", existing, capture=True, optional=True)
        can_reuse = False
        if old is not None:
            version = str(settings["TORCH_VERSION"]) if kind == "training" else ""
            wheel = str(settings["TORCH_INDEX_URL"]).rsplit("/", 1)[-1] if version else ""
            probe = (
                "import sys,hashlib,pathlib,importlib.metadata as m; "
                "assert sys.version_info[:2]==(3,13); p=pathlib.Path('/app')/sys.argv[1]; "
                "assert hashlib.sha256(p.read_bytes().replace(b'\\r\\n',b'\\n')).hexdigest()==sys.argv[2]; "
                "pins=[line.strip().split('==',1) for line in p.read_text().splitlines() if line.strip() and not line.lstrip().startswith('#')]; "
                "assert all(m.version(n).split('+')[0]==v for n,v in pins); "
                "assert m.version('setuptools')=='81.0.0'; v=sys.argv[3]; w=sys.argv[4]; "
                "exec(\"import torch; assert torch.__version__.split('+')[0]==v; assert torch.__version__.split('+')[-1]==w\") if v else None"
            )
            can_reuse = docker("run", "--rm", "--pull=never", "--network", "none", "--entrypoint", "python", existing,
                               "-c", probe, lock, labels["io.shi.runtime.lock"], version, wheel,
                               capture=True, optional=True) is not None
        if can_reuse:
            print(f"ENV IMPORT: {existing} -> {image} (existing packages, no download)", flush=True)
            docker("build", "--pull=false", "--network", "none", "-f", "docker/Dockerfile.runtime-import", "-t", image,
                   "--build-arg", "EXISTING_IMAGE=" + existing, "--build-arg", "RUNTIME_KIND=" + kind,
                   *build_args, ".")
        else:
            if reuse_only:
                raise RuntimeError(f"Cannot reuse {existing} for {image}: source image is missing or Python/package/Torch versions do not match. No packages installed or downloaded.")
            # 학습 목록만 바뀌면 이미 설치한 Torch 위에서 나머지만 갱신한다.
            target = kind
            if inspection is not None and not fresh and kind == "training":
                actual = json.loads(inspection) or {}
                keys = ("kind", "recipe", "torch", "index", "cuda")
                if all(actual.get("io.shi.runtime." + key) == labels["io.shi.runtime." + key] for key in keys):
                    target = "training-update"
                    build_args.extend(["--build-arg", "TRAINING_ENV_BASE=" + image])
                    print("CUDA REUSED: updating other training packages only", flush=True)
            print(f"ENV BUILD: {image} (first installation or explicit environment update)", flush=True)
            docker("build", "-f", "docker/Dockerfile.runtime", "--target", target, "-t", image,
                   *build_args, ".")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for flag in ("cpu", "web-only", "ensure", "fresh", "check-only", "reuse-only"):
        parser.add_argument("--" + flag, action="store_true")
    parser.add_argument("--training-source-image", default="")
    parser.add_argument("--web-source-image", default="")
    prepare(**vars(parser.parse_args()))
