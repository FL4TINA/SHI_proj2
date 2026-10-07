"""패키지의 공개 입구.
다른 파일에서 이 폴더의 기능을 import할 수 있게 연결한다."""

from .pipeline import create_pipeline

__all__ = ["create_pipeline"]
