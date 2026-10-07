"""기존 경로 호환 입구. 학습·서비스가 함께 쓰는 실제 코드는 semcache_core/features.py."""
import sys
from semcache_core import features as _implementation
sys.modules[__name__] = _implementation
