"""이번 비교에 쓸 모델 목록과 결합 모델 후보군을 한곳에서 정한다.
체크하지 않은 XGBoost·CatBoost 등을 학습하지 않는다.
기본 LightGBM은 캐시 서비스 학습·평가의 기준 모델이라 항상 포함한다."""
from itertools import combinations

MODEL_OPTIONS = {
    "similarity": {"label": "유사도만 · 학습 없는 기준", "group": "single"},
    "logistic": {"label": "로지스틱 회귀 (LR)", "group": "single"},
    "random_forest": {"label": "랜덤 포레스트 (RF)", "group": "single"},
    "xgboost": {"label": "XGBoost", "group": "single"},
    "catboost": {"label": "CatBoost", "group": "single"},
    "lightgbm_base": {"label": "LightGBM 기본 · 필수 기준", "group": "single"},
    "lightgbm_tuned": {"label": "LightGBM 튜닝 (LGB)", "group": "single"},
    "voting_lr_lgb": {"label": "LR + LGB · 가중 평균", "group": "soft_voting", "dependencies": ["logistic", "lightgbm_tuned"]},
    "voting_lr_rf_lgb": {"label": "LR + RF + LGB · 가중 평균", "group": "soft_voting", "dependencies": ["logistic", "random_forest", "lightgbm_tuned"]},
    "cascade_lr_lgb": {"label": "LR → 애매하면 LGB", "group": "cascade", "dependencies": ["logistic", "lightgbm_tuned"]},
    "cascade_rf_lgb": {"label": "RF → 애매하면 LGB", "group": "cascade", "dependencies": ["random_forest", "lightgbm_tuned"]},
}

TRAINABLE_MODELS = tuple(name for name, info in MODEL_OPTIONS.items() if info["group"] == "single" and name != "similarity")


def composite_defaults():
    """웹에서 처음 보여 줄 후보군. 사용자가 기능을 켜고 부품을 직접 체크한다."""
    return {"ensemble": {"enabled": False, "candidates": ["logistic", "random_forest", "lightgbm_tuned"], "sizes": [2, 3]},
            "cascade": {"enabled": False, "first": ["logistic", "random_forest"], "second": ["lightgbm_tuned"]}}


def validate_composite_search(proposed):
    """후보군·조합 크기·단계 순서를 검사한다. 유사도 기준은 학습 모델 부품으로 쓰지 않는다.
    앙상블은 고른 후보에서 2~6개 부분 조합을 만들고, 캐스케이드는 1차×2차 조합을 만든다.
    같은 모델을 두 단계에 중복 배치한 조합은 제외한다. 아무 조합도 안 남으면 알려 준다."""
    if not isinstance(proposed, dict) or set(proposed) - {"ensemble", "cascade"}:
        raise ValueError("앙상블·캐스케이드 후보군 설정을 확인하세요.")
    result = composite_defaults()
    for group, allowed in (("ensemble", {"enabled", "candidates", "sizes"}), ("cascade", {"enabled", "first", "second"})):
        values = proposed.get(group, {})
        if not isinstance(values, dict) or set(values) - allowed:
            raise ValueError(f"{group}: 허용된 후보군 설정만 입력하세요.")
        result[group].update(values)
        if type(result[group]["enabled"]) is not bool:
            raise ValueError("결합 구조 사용 여부는 체크 값이어야 합니다.")
        for key in ("candidates",) if group == "ensemble" else ("first", "second"):
            pool = result[group][key]
            if not isinstance(pool, list) or any(not isinstance(name, str) or name not in TRAINABLE_MODELS for name in pool):
                raise ValueError("후보군에는 LR·RF·XGBoost·CatBoost·기본/튜닝 LightGBM만 넣을 수 있습니다.")
            result[group][key] = [name for name in TRAINABLE_MODELS if name in pool]
    ensemble, cascade = result["ensemble"], result["cascade"]
    sizes = ensemble["sizes"]
    if not isinstance(sizes, list) or any(type(size) is not int or not 2 <= size <= len(TRAINABLE_MODELS) for size in sizes):
        raise ValueError("앙상블 조합 크기는 2~6의 정수 목록이어야 합니다.")
    ensemble["sizes"] = sorted(set(sizes))
    if ensemble["enabled"] and (not sizes or not any(size <= len(ensemble["candidates"]) for size in sizes)):
        raise ValueError("앙상블은 후보를 2개 이상 체크하고 가능한 조합 크기를 선택하세요.")
    if cascade["enabled"] and not any(first != second for first in cascade["first"] for second in cascade["second"]):
        raise ValueError("캐스케이드는 서로 다른 모델로 1차·2차 후보를 선택하세요.")
    return result


def composite_specs(selected=None, search=None):
    """실제로 시험할 결합 구조 목록을 만든다. 이름은 부품과 순서로 정해 재현 가능하다.
    옛 고정 조합도 유지하여 기존 설정·실험 기록을 계속 읽을 수 있다."""
    selected = list(MODEL_OPTIONS) if selected is None and search is None else (selected or [])
    specs = []
    for name in selected:
        info = MODEL_OPTIONS[name]
        if info["group"] == "soft_voting":
            specs.append({"name": name, "architecture": "soft_voting", "members": info["dependencies"], "legacy": True})
        elif info["group"] == "cascade":
            specs.append({"name": name, "architecture": "cascade", "first": info["dependencies"][0], "second": info["dependencies"][1]})
    if search is not None:
        pools = validate_composite_search(search)
        ensemble, cascade = pools["ensemble"], pools["cascade"]
        if ensemble["enabled"]:
            for size in ensemble["sizes"]:
                for members in combinations(ensemble["candidates"], size):
                    specs.append({"name": "voting__" + "__".join(members), "architecture": "soft_voting", "members": list(members)})
        if cascade["enabled"]:
            for first in cascade["first"]:
                for second in cascade["second"]:
                    if first != second:
                        specs.append({"name": f"cascade__{first}__{second}", "architecture": "cascade", "first": first, "second": second})
    return specs


def resolve_models(selected=None, *, composites=True, composite_search=None):
    """체크 목록을 검사하고 필요한 부품을 자동으로 포함한다.
    예: LR→LGB만 골라도 기본 LGB·LR·튜닝 LGB를 함께 준비한다.
    목록을 생략한 옛 실행은 기존처럼 전체 비교를 유지한다. 빈 목록·오타는 거절한다.
    반환: 사람이 고른 목록, 실제 실행할 모델/구조 목록. 순서는 항상 일정하다."""
    if selected is None:
        selected = [name for name, info in MODEL_OPTIONS.items() if (composites and composite_search is None) or info["group"] == "single"]
    if not isinstance(selected, list) or not selected or any(not isinstance(name, str) or name not in MODEL_OPTIONS for name in selected):
        raise ValueError("비교할 모델을 체크하세요. 허용된 모델 이름의 비어 있지 않은 목록이어야 합니다.")
    requested = set(selected)
    if not composites and any(MODEL_OPTIONS[name]["group"] != "single" for name in requested):
        raise ValueError("앙상블·캐스케이드를 선택하려면 comparison.composites를 켜세요.")
    effective = requested | {"lightgbm_base"}
    for name in requested:
        effective.update(MODEL_OPTIONS[name].get("dependencies", []))
    specs = composite_specs([name for name in MODEL_OPTIONS if name in requested], composite_search)
    if not composites and specs:
        raise ValueError("후보군 결합 비교를 실행하려면 comparison.composites를 켜세요.")
    for spec in specs:
        effective.update(spec.get("members", [spec.get("first"), spec.get("second")]))
    return ([name for name in MODEL_OPTIONS if name in requested],
            [name for name in MODEL_OPTIONS if name in effective] + [spec["name"] for spec in specs if spec["name"] not in MODEL_OPTIONS])
