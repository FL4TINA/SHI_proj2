"""운영 코드 여러 파일에 흩어진 설정값을 한 파일(config_snapshot.json)로 모아 보여 준다. 운영 코드는 읽기만 한다."""
import json, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]; sys.path.insert(0, str(ROOT))
import semantic_cache as sc, verifier as vf, label_clean as lc, model_compare as mc  # noqa: E401,E402
cfg = {
    "데이터 분할": {"val/test": "검증셋을 consult_id md5 % 2로 반분", "캐시 표본 수 (N_BUILD)": sc.N_BUILD, "판정 학습 표본 수 (N_TRAIN)": vf.N_TRAIN,
                "표본 방식": "qa_id md5 해시 순서 (salt build / verifier)"},
    "라벨 정리 (label_clean.py)": {"혼동 비율 후보": lc.RATE_GRID, "선택된 기준값": 0.2, "민감도 기준": lc.SENSITIVITY_RATE,
                                "최소 반복": lc.MIN_REPEAT, "최소 길이": lc.MIN_LEN, "최소 쌍 수": lc.MIN_PAIR_COUNT},
    "캐시 (semantic_cache.py)": {"임베딩 모델": sc.EMB_MODEL, "PCA 차원": sc.PCA_DIM, "eps 후보": sc.EPS_GRID, "min_samples 후보": sc.MIN_SAMPLES_GRID,
                              "DBSCAN 선택 조건 (최소 순도)": sc.MIN_PURITY, "탐색 표본": sc.N_TUNE, "선택된 설정": "eps 0.25, min_samples 5"},
    "판정 (verifier.py)": {"1단계 후보 하한 (S_MIN)": vf.S_MIN, "목표 정밀도": sc.TARGET_PRECISION, "서비스 피처": vf.FEATURES,
                         "최소 글자 수 (서비스 규칙)": vf.MIN_CHARS, "LightGBM": mc.LGBM_BASE, "조기 종료": "학습셋 안 consult md5 % 10 == 0"},
}
out = Path(__file__).resolve().parent / "config_snapshot.json"
out.write_text(json.dumps(cfg, ensure_ascii=False, indent=1), encoding="utf-8"); print(out.read_text(encoding="utf-8"))
