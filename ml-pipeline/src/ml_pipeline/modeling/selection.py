"""이번 비교에 쓸 모델 목록과 결합 모델 후보군을 한곳에서 정한다.
체크하지 않은 XGBoost·CatBoost 등을 학습하지 않는다.
기본 LightGBM은 캐시 서비스 학습·평가의 기준 모델이라 항상 포함한다."""
from itertools import combinations, product
from math import comb, isfinite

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


MAX_COMPOSITES = 256


def composite_defaults():
    """후보뿐 아니라 결합 방식·단계·넘김 규칙도 실험 설정으로 보관한다."""
    return {"ensemble": {"enabled": False, "candidates": ["logistic", "random_forest", "lightgbm_tuned"], "sizes": [2, 3],
                         "methods": ["soft_voting"], "weight_mode": "tune", "weights": {},
                         "weight_candidates": [.25, .5, .75], "vote_threshold": .5, "tie_policy": "reject"},
            "cascade": {"enabled": False, "first": ["logistic", "random_forest"], "second": ["lightgbm_tuned"],
                        "routing": "uncertain", "boundary_mode": "tune", "boundaries": [[.1, .9]]}}


def _pool(pool):
    """허용한 모델만 후보로 쓴다. 후보 순서는 고정하되 단계 순서는 바꾸지 않는다."""
    if not isinstance(pool, list) or any(not isinstance(name, str) or name not in TRAINABLE_MODELS for name in pool):
        raise ValueError("후보군에는 LR·RF·XGBoost·CatBoost·기본/튜닝 LightGBM만 넣을 수 있습니다.")
    return [name for name in TRAINABLE_MODELS if name in pool]


def _number(value, low=0., high=1., strict=False):
    return type(value) in (int, float) and isfinite(value) and (low < value < high if strict else low <= value <= high)


def validate_composite_search(proposed):
    """조합과 연결 규칙을 예약 전에 검사한다. 잘못된 구조를 조용히 다른 구조로 바꾸지 않는다.
    병렬 모델은 확률 평균/투표를 선택한다. 직렬 모델은 2~4단계의 후보와 넘김 규칙을 선택한다.
    한 구조 안에 같은 학습 모델을 반복 배치하지 않으며, 최대 256개 조합을 비교한다."""
    if not isinstance(proposed, dict) or set(proposed) - {"ensemble", "cascade"}:
        raise ValueError("앙상블·캐스케이드 후보군 설정을 확인하세요.")
    result = composite_defaults()
    allowed = {"ensemble": {"enabled", "candidates", "sizes", "methods", "weight_mode", "weights", "weight_candidates", "vote_threshold", "tie_policy"},
               "cascade": {"enabled", "first", "second", "stages", "routing", "boundary_mode", "boundaries"}}
    for group in allowed:
        values = proposed.get(group, {})
        if not isinstance(values, dict) or set(values) - allowed[group]:
            raise ValueError(f"{group}: 허용된 구조 설정만 입력하세요.")
        result[group].update(values)
        if type(result[group]["enabled"]) is not bool:
            raise ValueError("결합 구조 사용 여부는 체크 값이어야 합니다.")
    ensemble, cascade = result["ensemble"], result["cascade"]
    ensemble["candidates"] = _pool(ensemble["candidates"])
    sizes = ensemble["sizes"]
    if not isinstance(sizes, list) or any(type(size) is not int or not 2 <= size <= len(TRAINABLE_MODELS) for size in sizes):
        raise ValueError("앙상블 조합 크기는 2~6의 정수 목록이어야 합니다.")
    ensemble["sizes"] = sorted(set(sizes))
    methods = ensemble["methods"]
    if not isinstance(methods, list) or any(not isinstance(method, str) or method not in {"soft_voting", "hard_voting"} for method in methods):
        raise ValueError("앙상블 결합은 확률 평균 또는 투표를 선택하세요.")
    ensemble["methods"] = [method for method in ("soft_voting", "hard_voting") if method in methods]
    if (not isinstance(ensemble["weight_mode"], str) or ensemble["weight_mode"] not in {"tune", "equal", "manual"}):
        raise ValueError("가중치 방식은 val 탐색·균등·직접 입력 중 하나입니다.")
    if not ensemble["enabled"] or ensemble["weight_mode"] != "manual":
        ensemble["weights"] = {}
    if not ensemble["enabled"] or ensemble["weight_mode"] != "tune":
        ensemble["weight_candidates"] = composite_defaults()["ensemble"]["weight_candidates"]
    if not ensemble["enabled"] or "hard_voting" not in ensemble["methods"]:
        ensemble["vote_threshold"] = .5
        ensemble["tie_policy"] = "reject"
    weights = ensemble["weights"]
    if not isinstance(weights, dict) or set(weights) - set(TRAINABLE_MODELS) or any(not _number(value, 0., 1e6, True) for value in weights.values()):
        raise ValueError("모델별 가중치는 0보다 큰 유한한 숫자여야 합니다.")
    if ensemble["enabled"] and ensemble["weight_mode"] == "manual" and set(ensemble["candidates"]) - set(weights):
        raise ValueError("직접 입력에서는 선택한 모든 앙상블 후보의 가중치를 지정하세요.")
    trial_weights = ensemble["weight_candidates"]
    if not isinstance(trial_weights, list) or not 1 <= len(trial_weights) <= 12 or any(not _number(value, strict=True) for value in trial_weights):
        raise ValueError("가중치 탐색 후보는 0~1 사이 숫자 1~12개입니다.")
    if not _number(ensemble["vote_threshold"], strict=True) or (not isinstance(ensemble["tie_policy"], str) or ensemble["tie_policy"] not in {"reject", "accept"}):
        raise ValueError("투표 기준은 0~1 사이이며 동점은 거절/승인 중 하나입니다.")
    if ensemble["enabled"] and (not ensemble["methods"] or not sizes or not any(size <= len(ensemble["candidates"]) for size in sizes)):
        raise ValueError("앙상블은 후보 2개 이상·조합 크기·결합 방식을 선택하세요.")
    stages = cascade.get("stages", [cascade["first"], cascade["second"]])
    if not isinstance(stages, list) or not 2 <= len(stages) <= 4:
        raise ValueError("캐스케이드는 2~4단계로 정하세요.")
    cascade["stages"] = [_pool(pool) for pool in stages]
    cascade["first"], cascade["second"] = cascade["stages"][:2]
    if (not isinstance(cascade["routing"], str) or cascade["routing"] not in {"uncertain", "below_accept", "above_reject"}):
        raise ValueError("다음 단계 넘김은 중간 점수·상한 이하·하한 이상 중 하나입니다.")
    if (not isinstance(cascade["boundary_mode"], str) or cascade["boundary_mode"] not in {"tune", "fixed"}):
        raise ValueError("단계 경계는 val 탐색 또는 직접 입력으로 정하세요.")
    if not cascade["enabled"] or cascade["boundary_mode"] != "fixed":
        cascade["boundaries"] = [[.1, .9]]
    boundaries = cascade["boundaries"]
    if not isinstance(boundaries, list) or len(boundaries) not in {1, len(stages) - 1} or any(not isinstance(pair, list) or len(pair) != 2 for pair in boundaries):
        raise ValueError("경계 1쌍 또는 단계 수−1쌍을 입력하세요.")
    if cascade["routing"] == "below_accept":
        if any(not _number(pair[1]) for pair in boundaries):
            raise ValueError("캐스케이드 상한은 0~1 사이 숫자입니다.")
        cascade["boundaries"] = [[0., pair[1]] for pair in boundaries]
    elif cascade["routing"] == "above_reject":
        if any(not _number(pair[0]) for pair in boundaries):
            raise ValueError("캐스케이드 하한은 0~1 사이 숫자입니다.")
        cascade["boundaries"] = [[pair[0], 1.] for pair in boundaries]
    elif any(not all(_number(value) for value in pair) or pair[0] >= pair[1] for pair in boundaries):
        raise ValueError("각 단계 경계는 0 ≤ 하한 < 상한 ≤ 1입니다.")
    cascade_count = sum(len(set(members)) == len(members) for members in product(*cascade["stages"])) if cascade["enabled"] else 0
    if cascade["enabled"] and not cascade_count:
        raise ValueError("캐스케이드는 서로 다른 모델로 각 단계 후보를 선택하세요.")
    ensemble_count = sum(comb(len(ensemble["candidates"]), size) for size in sizes if size <= len(ensemble["candidates"])) * len(ensemble["methods"]) if ensemble["enabled"] else 0
    if ensemble_count + cascade_count > MAX_COMPOSITES:
        raise ValueError(f"구조 조합은 최대 {MAX_COMPOSITES}개입니다. 후보·단계·조합 크기를 줄이세요.")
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
                    for method in ensemble["methods"]:
                        prefix = "voting__" if method == "soft_voting" else "hard_voting__"
                        specs.append({"name": prefix + "__".join(members), "architecture": method, "members": list(members),
                                      "weight_mode": ensemble["weight_mode"], "weights": ensemble["weights"],
                                      "weight_candidates": ensemble["weight_candidates"], "vote_threshold": ensemble["vote_threshold"],
                                      "tie_policy": ensemble["tie_policy"]})
        if cascade["enabled"]:
            for members in product(*cascade["stages"]):
                if len(set(members)) == len(members):
                    specs.append({"name": "cascade__" + "__".join(members), "architecture": "cascade", "members": list(members),
                                  "first": members[0], "second": members[1], "routing": cascade["routing"],
                                  "boundary_mode": cascade["boundary_mode"], "boundaries": cascade["boundaries"]})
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
