"""설정 파일 읽는 순서.
base는 모두가 쓰는 기본값이고 local은 이 컴퓨터에서 바꾼 값이다.
같은 설정이 있으면 local의 값이 기본값을 덮어쓴다."""

# local에 mlops.handoff만 적어도 등록 모델/품질 기준 같은 base 값은 남긴다.
# 사전 안쪽까지 합치고, 실제로 지정한 값만 덮어쓴다. 목록은 새 목록으로 교체한다.
CONFIG_LOADER_ARGS = {"base_env": "base", "default_run_env": "local",
                      "merge_strategy": {"parameters": "soft"}}

# 훅 = 작업 앞뒤에 기록을 붙이는 담당자. 계산 함수에 MLflow 코드를 흩뿌리지 않는다.
from ml_pipeline.mlops.tracking import MLflowHooks
HOOKS = (MLflowHooks(),)
