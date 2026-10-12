"""한 번에 한 파라미터만 바꾸는 실험의 입력 규격. 화면·API·Kedro가 같이 사용한다."""
from decimal import Decimal
import math
from ml_pipeline.modeling.settings import SCHEMA, LABELS

MAX_POINTS = 500
MAX_FITS = 2000


def field_descriptions():
    """연속 숫자로 바꿀 수 있는 항목만 제공한다. 조합 수·조기 종료 대기값은 별도 정책이다."""
    result = {}
    for model, fields in SCHEMA.items():
        result[model] = {key: {"label": info[0], "integer": info[1] in {"int", "ints"},
                              "min": 1 if key == "n_estimators" else info[2], "max": info[3]}
                         for key, info in fields.items() if key not in {"trials", "early_stopping_rounds"}}
    return result


def sweep_values(model, settings):
    """소수 간격도 Decimal로 계산하여 0.1+0.1 오차나 끝값 누락을 피한다."""
    descriptions = field_descriptions()
    if model not in descriptions or not isinstance(settings, dict) or set(settings) != {"parameter", "start", "stop", "step"}:
        raise ValueError("모델별 변화 항목·시작값·끝값·간격을 입력하세요.")
    key = settings["parameter"]
    if not isinstance(key, str) or key not in descriptions[model]:
        raise ValueError(f"{LABELS[model]}의 변화시킬 숫자 항목을 확인하세요.")
    values = [settings[k] for k in ("start", "stop", "step")]
    if any(type(v) not in (int, float) or not math.isfinite(v) for v in values):
        raise ValueError("시작값·끝값·간격은 유한한 숫자여야 합니다.")
    start, stop, step = map(lambda v: Decimal(str(v)), values)
    if start > stop or step <= 0:
        raise ValueError("시작값은 끝값 이하, 간격은 0보다 커야 합니다.")
    info = descriptions[model][key]
    if start < Decimal(str(info["min"])) or stop > Decimal(str(info["max"])):
        raise ValueError(f"{LABELS[model]}.{key}: {info['min']}~{info['max']} 범위에서 바꾸세요.")
    if info["integer"] and any(v != v.to_integral_value() for v in (start, stop, step)):
        raise ValueError("나무 개수·깊이 같은 정수 항목은 정수 시작값·끝값·간격을 입력하세요.")
    distance = (stop - start) / step
    if distance != distance.to_integral_value():
        raise ValueError("끝값까지 간격이 정확히 나누어지도록 입력하세요.")
    count = int(distance) + 1
    if count > MAX_POINTS:
        raise ValueError(f"모델 하나는 최대 {MAX_POINTS}개 값을 시험할 수 있습니다.")
    cast = int if info["integer"] else float
    return [cast(start + i * step) for i in range(count)]


def validate_sweep(proposed):
    """랜덤 추출 없이 입력 범위의 모든 값을 실행한다. 큰 작업은 예약 전에 제한을 검사한다."""
    if not isinstance(proposed, dict) or set(proposed) - {"models", "early_stopping", "threshold_mode", "fixed_threshold"}:
        raise ValueError("파라미터 변화 비교 설정을 확인하세요.")
    models = proposed.get("models", {})
    if not isinstance(models, dict) or not models or set(models) - set(SCHEMA):
        raise ValueError("학습 모델을 하나 이상 선택하세요. 유사도 기준·결합 모델은 스윕 대상이 아닙니다.")
    count = sum(len(sweep_values(model, settings)) for model, settings in models.items())
    if count > MAX_FITS:
        raise ValueError(f"전체 학습은 최대 {MAX_FITS}회입니다.")
    early = proposed.get("early_stopping", False)
    mode = proposed.get("threshold_mode", "fixed")
    threshold = proposed.get("fixed_threshold", .5) if mode == "fixed" else .5
    if type(early) is not bool or not isinstance(mode, str) or mode not in {"fixed", "val_target"}:
        raise ValueError("조기 종료와 채택선 정책을 확인하세요.")
    if type(threshold) not in (int, float) or not math.isfinite(threshold) or not 0 <= threshold <= 1:
        raise ValueError("고정 채택선은 0~1 사이 숫자입니다.")
    return {"models": {model: dict(settings) for model, settings in models.items()},
            "early_stopping": early, "threshold_mode": mode, "fixed_threshold": float(threshold)}


def plot_group(parameter):
    """CatBoost iterations와 나머지 나무/회차 상한만 같은 숫자 축으로 표시한다."""
    return "n_estimators" if parameter == "iterations" else parameter
