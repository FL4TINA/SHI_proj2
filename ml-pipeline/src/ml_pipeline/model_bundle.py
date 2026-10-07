"""이전 import와 저장 모델을 위한 호환 입구. 실제 코드는 mlops/model_bundle.py에 있다.
기능을 바꿀 때는 실제 코드 파일을 수정한다. 같은 모듈을 연결해 기존 참조도 유지한다.
"""
import sys
from .mlops import model_bundle as _implementation

sys.modules[__name__] = _implementation
