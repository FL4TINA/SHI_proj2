"""프로젝트 실행 입구. ml-pipeline 또는 python -m ml_pipeline 명령을 Kedro 실행에 연결한다."""
import sys
from pathlib import Path
from typing import Any

from kedro.framework.cli.utils import find_run_command
from kedro.framework.project import configure_project


def main(*args, **kwargs) -> Any:
    """입력: 명령줄에서 전달한 실행 인자와 옵션.
    처리: 프로젝트 패키지를 Kedro에 등록하고 실행 명령을 찾는다.
    출력: Kedro 실행 결과. 대화형 Python에서는 실행 후 프로세스를 바로 끝내지 않도록 설정한다."""
    package_name = Path(__file__).parent.name
    configure_project(package_name)

    interactive = hasattr(sys, 'ps1')
    kwargs["standalone_mode"] = not interactive

    run = find_run_command(package_name)
    return run(*args, **kwargs)


if __name__ == "__main__":
    main()
