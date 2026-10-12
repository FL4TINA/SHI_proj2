"""전처리 방법을 갈아 끼우는 연결 장치.
설정의 method 이름에 맞는 methods/<이름>.py를 읽어 같은 방식으로 호출한다."""

from dataclasses import dataclass
from importlib import import_module
import logging
import re
from types import ModuleType

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class PreprocessingMethod:
    """선택한 방법 파일과 옵션을 한 묶음으로 보관한다.
    세 메서드가 옵션을 자동 전달하므로 노드는 선택한 방법의 구현을 직접 알 필요가 없다."""
    module: ModuleType
    options: dict
    intent_overrides: dict

    def normalize(self, text):
        """입력: 문의 문장. 선택한 방법 파일의 normalize에 옵션을 함께 전달한다.
        출력: 비교·중복 묶음에 쓸 정리된 문장. 원문의 text를 직접 덮어쓰는 호출은 아니다."""
        return self.module.normalize(text, self.options)

    def templatize(self, text, entities):
        """입력: 답변 문장과 답변 안의 엔티티 사전.
        선택한 방법의 templatize를 실행해 가격 등 바뀔 수 있는 정보를 표현하는 답변 틀을 만든다."""
        return self.module.templatize(text, entities, self.options)

    def clean_intents(self, qa, intent_merge):
        """입력: 문의·답변 표와 의도 통합표.
        선택한 방법의 clean_intents에 옵션을 전달하고 정리된 표를 돌려준다."""
        result = self.module.clean_intents(qa, {**intent_merge, **self.intent_overrides}, self.options)
        # 최소 정리는 기본 통합표를 쓰지 않는다. 사용자가 직접 추가한 표는 명시적 요청으로 적용한다.
        if not self.module.__name__.endswith(".mldata") and self.intent_overrides:
            result["intent_clean"] = result["intent_clean"].replace(self.intent_overrides)
        return result


def load_method(config=None):
    """입력: method와 method_options를 포함한 config. 기본 방법은 mldata다.
    처리: 파일 이름 형식을 확인하고 해당 Python 모듈을 읽는다.
    normalize·templatize·clean_intents 세 함수가 모두 있는지 확인한다.
    출력: 선택한 모듈과 옵션을 보관하는 PreprocessingMethod.
    예: method: minimal이면 methods/minimal.py를 사용한다. 노드 연결을 바꾸지 않아도 된다."""
    config = config or {}
    name = config.get("method", "mldata")
    if not isinstance(name, str) or not re.fullmatch(r"[a-z][a-z0-9_]*", name):
        raise ValueError("data_processing.method에는 방법 파일 이름을 넣으세요. 예: mldata")
    from .rules import validate_rules
    validate_rules(config)
    options = config.get("method_options", {})
    if not isinstance(options, dict):
        raise ValueError("data_processing.method_options는 설정 사전이어야 합니다.")
    path = f"ml_pipeline.preprocessing.methods.{name}"
    try:
        module = import_module(path)
    except ModuleNotFoundError as error:
        if error.name == path:
            raise ValueError(f"전처리 방법 파일이 없습니다: preprocessing/methods/{name}.py") from error
        raise
    for function in ("normalize", "templatize", "clean_intents"):
        if not callable(getattr(module, function, None)):
            raise ValueError(f"전처리 방법 {name}에 {function} 함수가 필요합니다.")
    logger.info("전처리 방법: %s; 옵션: %s", name, options)
    return PreprocessingMethod(module, dict(options), dict(config.get("rules", {}).get("intent_merge", {})))
