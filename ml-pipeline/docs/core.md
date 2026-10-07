# semcache_core: 백엔드용 판정 패키지

학습과 백엔드가 **같은 코드**로 특징 33개·전처리·검색·판정을 실행한다.
실제 코드는 `src/semcache_core/`. Kedro와 MLflow를 import하지 않는다.
전체 문의 정책 1개, LightGBM `.txt`, `thresholds.json`을 사용한다.

## 만들기와 설치

프로젝트 루트에서 `python scripts/package_core.py`를 실행한다.
Docker 학습 이미지는 `docker compose run --rm ml-pipeline python scripts/package_core.py --output data/10_delivery/packages`를 사용한다.
로컬 출력은 `dist/semcache_core-0.1.0-py3-none-any.whl`, 위 Docker 명령의 출력은
`data/10_delivery/packages/semcache_core-0.1.0-py3-none-any.whl`이다. 공유 data에 남으므로 컨테이너 종료 후에도 사용할 수 있다. 서비스 담당자에게 전달한다.
서비스의 Python 3.13 환경에서 `python -m pip install <wheel 경로>`로 설치한다.
서비스 라이브러리는 meta.json의 `libraries`에 기록한 실제 버전과 맞춘다.
CPU/GPU PyTorch의 `+cpu/+cu126` 표기는 달라도 본체 버전은 같아야 한다.
torch는 학습에 설치된 실제 버전을 사용한다. 회의의 버전 예시를 임의로 적용하지 않는다.
학습 전체 설치 목록은 `training_pip_freeze`에도 보관된다. wheel에는 모델/고객 자료/가중치가 없다.

## 판정

```python
import pandas as pd
from semcache_core import load_model

model = load_model("/models/shi-semantic-cache")
result = model.predict(pd.DataFrame([
    {"text": "배송 언제 와요?", "category": "식품"}
]))
```

출력은 `hit`, `accepted`(같은 뜻), `cluster_id`, `probability`, `similarity`,
`template`, `alternative_template`, `placeholders`, `requires_human_review`다.
`cluster_id`는 검색한 캐시의 실제 군집 번호다. 배열의 행 번호로 바꾸지 않는다.
`hit=false`이면 추천 답장 틀은 빈 문자열이다. 서비스가 LLM 후속 처리를 결정한다.

`load_model`은 파일·행 순서·특징·환경·core 버전/지문·운영 준비를 확인하고,
서비스 환경에서 묶음의 공식 10건을 다시 검사한다. 실패하면 기존 객체를 교체하지 않는다.
같은 BGE 설정은 가중치 객체를 공유한다. 다른 revision은 교체 동안 두 벌이 필요하다.

## 수정할 때

`features.py`는 특징 순서와 계산, `preprocessing.py`는 MLData 전처리,
`embedding.py`는 BGE 준비/재사용, `model.py`는 검색과 판정,
`contract.py`는 전달 파일/공식 샘플 검사다. 함수마다 쉬운 설명을 붙였다.
규칙을 바꾸면 core 버전도 올리고 다시 학습/평가한다. 옛 모델에 새 코드 버전을 적어 넣지 않는다.
