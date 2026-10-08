"""백엔드가 Kedro 없이 설치할 semcache_core wheel을 만든다. 네트워크 다운로드는 하지 않는다."""
import argparse
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import tomllib

def package(project, output=None):
    """실제 공유 코드만 독립 wheel로 묶는다. 고객 자료·모델·MLflow는 포함하지 않는다."""
    project = Path(project).resolve()
    output = Path(output or project / 'dist').resolve()
    output.mkdir(parents=True, exist_ok=True)
    settings = tomllib.loads((project / 'pyproject.toml').read_text())
    needed = ('numpy', 'pandas', 'pyarrow', 'lightgbm')
    dependencies = [item for item in settings['project']['dependencies'] if item.startswith(needed)]
    dependencies += settings['project']['optional-dependencies']['embedding']
    with tempfile.TemporaryDirectory(prefix='semcache-wheel-') as temporary:
        stage = Path(temporary)
        shutil.copytree(project / 'src/semcache_core', stage / 'src/semcache_core', ignore=shutil.ignore_patterns('__pycache__', '*.pyc'))
        (stage / 'pyproject.toml').write_text('[build-system]\nrequires=["setuptools"]\nbuild-backend="setuptools.build_meta"\n[project]\nname="semcache-core"\nrequires-python=">=3.13,<3.14"\ndynamic=["version"]\ndescription="Shared SHI semantic-cache inference rules"\ndependencies=' + repr(dependencies) + '\n[tool.setuptools.dynamic.version]\nattr="semcache_core.__version__"\n[tool.setuptools.packages.find]\nwhere=["src"]\nnamespaces=false\n')
        subprocess.run([sys.executable, '-m', 'pip', 'wheel', '--no-deps', '--no-build-isolation', '--no-index', str(stage), '--wheel-dir', str(output)], check=True)
    return sorted(output.glob('semcache_core-*.whl'))

def main():
    """프로젝트 위치와 출력 폴더를 읽어 wheel을 만든다."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--project', default=str(Path(__file__).resolve().parents[1]))
    parser.add_argument('--output')
    args = parser.parse_args()
    for path in package(args.project, args.output):
        print(path)
if __name__ == '__main__':
    main()
