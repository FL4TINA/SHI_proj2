"""새 전처리 방법을 만드는 예시.
이 파일을 다른 이름으로 복사하고 method에 그 이름을 넣으면 방법을 교체할 수 있다."""

import unicodedata

from .mldata import templatize
from .mldata import clean_intents as original_clean_intents
from .mldata import normalize as original_normalize


def normalize(text: str, options=None) -> str:
    # Example: turn full-width letters/digits into ordinary letters/digits.
    """입력: 문장과 옵션.
    처리: 유니코드 NFKC로 전각 문자 등을 일반 문자로 바꾼 뒤 기본 정리를 한다.
    출력: 비교용 문장. 예: ＡＢＣ １２３ → abc123."""
    return original_normalize(unicodedata.normalize("NFKC", text), options)


def clean_intents(qa, intent_merge: dict, options=None):
    """입력: 문의·답변 표와 의도 통합표.
    처리: 기본 의도 정리를 적용하고 실제 문의 text에도 NFKC 변환을 적용한다.
    출력: 바뀐 text와 그 문장으로 다시 계산한 norm을 가진 표.
    norm만 바꾸면 BGE 입력은 달라지지 않으므로 text도 함께 바꾼다."""
    result = original_clean_intents(qa, intent_merge, options)
    # BGE reads text; changing norm alone only affects normalized-text grouping.
    result["text"] = result["text"].map(lambda text: unicodedata.normalize("NFKC", text))
    result["norm"] = result["text"].map(lambda text: normalize(text, options))
    return result
