"""화면과 전체 실행이 함께 검사하는 전처리 규칙. 임의 코드나 SQL은 받지 않는다."""
import hashlib
import json
from .columns import ENTITIES

BOOL_OPTIONS = {"lowercase", "remove_reactions", "remove_punctuation", "remove_spaces",
                "template_numbers", "template_anonymous", "merge_intents"}
DEFAULT_ENTITIES = list(ENTITIES)


def validate_rules(config=None):
    """설정이 빠지면 기존 MLData 결과를 유지한다. 잘못된 값은 긴 실행 전에 거절한다."""
    config = config or {}
    options = config.get("method_options", {})
    if not isinstance(options, dict) or set(options) - BOOL_OPTIONS - {"template_entities"}:
        raise ValueError("문장 정리·답변 틀 옵션을 확인하세요.")
    if any(type(options[k]) is not bool for k in BOOL_OPTIONS if k in options):
        raise ValueError("문장 정리 옵션은 켜기/끄기 값이어야 합니다.")
    entities = options.get("template_entities", DEFAULT_ENTITIES)
    if not isinstance(entities, list) or any(not isinstance(x, str) or x not in ENTITIES for x in entities) or len(set(entities)) != len(entities):
        raise ValueError("답변 틀 항목은 가격·수량·상품명 등의 목록이어야 합니다.")
    value = config.get("rules", {})
    if not isinstance(value, dict) or set(value) - {"pairing", "dedup", "intent_merge"}:
        raise ValueError("짝짓기·중복·의도 통합 규칙을 확인하세요.")
    pairing = value.get("pairing", {})
    if not isinstance(pairing, dict) or set(pairing) - {"questions", "answers", "recover_speakers"}:
        raise ValueError("질문·답변 묶기 규칙을 확인하세요.")
    pairing = {"questions": "concat", "answers": "concat", "recover_speakers": True, **pairing}
    if any(not isinstance(pairing[k], str) or pairing[k] not in {"concat", "first", "last"} for k in ("questions", "answers")) or type(pairing["recover_speakers"]) is not bool:
        raise ValueError("질문·답변은 합치기/첫 문장/마지막 문장을 선택하세요.")
    dedup = value.get("dedup", {})
    if not isinstance(dedup, dict) or set(dedup) - {"enabled", "columns"}:
        raise ValueError("중복 제거 규칙을 확인하세요.")
    dedup = {"enabled": True, "columns": ["category", "text", "reply"], **dedup}
    if dedup["enabled"] is False:
        dedup["columns"] = ["category", "text", "reply"]
    columns = dedup["columns"]
    if type(dedup["enabled"]) is not bool or not isinstance(columns, list) or not columns or any(not isinstance(k, str) or k not in {"category", "text", "reply", "intent"} for k in columns) or len(set(columns)) != len(columns):
        raise ValueError("중복 기준은 카테고리·질문·답변·의도 중 하나 이상을 선택하세요.")
    mapping = {} if config.get("method", "mldata") == "mldata" and not options.get("merge_intents", True) else value.get("intent_merge", {})
    if not isinstance(mapping, dict) or len(mapping) > 1000 or any(not isinstance(k, str) or not isinstance(v, str) or not k.strip() or not v.strip() or len(k) > 200 or len(v) > 200 for k, v in mapping.items()):
        raise ValueError("의도 통합표는 빈칸 없는 이름 → 이름 대응표(최대 1,000개)입니다.")
    if config.get("method", "mldata") != "mldata" and set(options) - {"lowercase", "remove_reactions"}:
        raise ValueError("세부 문장·답변 틀 규칙은 MLData 사용자 규칙 방법에서 설정하세요.")
    return {"pairing": pairing, "dedup": dedup, "intent_merge": dict(mapping)}


def rule_fingerprint(config):
    """같은 원천에 A/B 규칙을 적용했는지 비교할 수 있도록 규칙 지문을 기록한다."""
    value = {k: config.get(k, {}) for k in ("method", "method_options", "csv", "output_columns")}
    value["rules"] = validate_rules(config)
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
