"""이전 import와 저장 모델을 위한 연결. 실제 코드는 modeling/selection.py에서 수정한다."""
import sys
from .modeling import selection as _implementation

sys.modules[__name__] = _implementation
