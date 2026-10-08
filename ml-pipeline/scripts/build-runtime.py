"""Linux/macOS용 설치 환경 준비. 기본은 명시적 갱신, --ensure는 설치 없이 재사용.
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


def prepare(cpu=False, web_only=False, ensure=False, fresh=False):
    """선택 환경만 준비한다. 이미 준비된 환경은 검사 후 재사용한다."""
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
        if inspection is not None and ensure:
            actual = json.loads(inspection) or {}
            if any(actual.get(key) != value for key, value in labels.items()):
                mode = " --cpu" if cpu else ""
                raise RuntimeError(f"Environment changed: {image}. Run python3 scripts/build-runtime.py{mode}, then Start-Workbench. No packages downloaded.")
            print(f"ENV REUSED: {image} (no dependency installation)", flush=True)
            continue
        existing = service["image"]
        old = None if inspection is not None or fresh else docker("image", "inspect", existing, capture=True, optional=True)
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
            can_reuse = docker("run", "--rm", "--network", "none", "--entrypoint", "python", existing,
                               "-c", probe, lock, labels["io.shi.runtime.lock"], version, wheel,
                               capture=True, optional=True) is not None
        if can_reuse:
            print(f"ENV IMPORT: {existing} -> {image} (existing packages, no download)", flush=True)
            docker("build", "-f", "docker/Dockerfile.runtime-import", "-t", image,
                   "--build-arg", "EXISTING_IMAGE=" + existing, "--build-arg", "RUNTIME_KIND=" + kind,
                   *build_args, ".")
        else:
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
    for flag in ("cpu", "web-only", "ensure", "fresh"):
        parser.add_argument("--" + flag, action="store_true")
    prepare(**vars(parser.parse_args()))
