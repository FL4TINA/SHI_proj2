# semcache_core: 백엔드용 판정 패키지

학습과 백엔드가 **같은 코드**로 특징 11개·전처리·검색·판정을 실행한다.
실제 코드는 `src/semcache_core/`. Kedro와 MLflow를 import하지 않는다.
전체 문의 정책 1개, LightGBM `.txt`, `thresholds.json`을 사용한다.

## 만들기와 설치

프로젝트 루트에서 `python scripts/package_core.py`를 실행한다.
Docker 학습 이미지는 `docker compose run --rm ml-pipeline python scripts/package_core.py --output data/10_delivery/packages`를 사용한다.
로컬 출력은 `dist/semcache_core-0.3.3-py3-none-any.whl`, 위 Docker 명령의 출력은
`data/10_delivery/packages/semcache_core-0.3.3-py3-none-any.whl`이다. 공유 data에 남으므로 컨테이너 종료 후에도 사용할 수 있다. 서비스 담당자에게 전달한다.
서비스의 Python 3.13 환경에서 `python -m pip install <wheel 경로>`로 설치한다.
서비스 라이브러리는 meta.json의 `libraries`에 기록한 실제 버전과 맞춘다.
CPU/GPU PyTorch의 `+cpu/+cu126` 표기는 달라도 본체 버전은 같아야 한다.
torch는 학습에 설치된 실제 버전을 사용한다. 회의의 버전 예시를 임의로 적용하지 않는다.
학습 전체 설치 목록은 `training_pip_freeze`에도 보관된다. wheel에는 모델/고객 자료/가중치가 없다.

## 판정

```python
from semcache_core import load

engine = load("/models/shi-semantic-cache", device="cpu")
result = engine.recommend("배송 언제 와요?", "식품")
# 이 요청만 기준 변경. 공유 Engine/파일의 기본값은 그대로다.
preview = engine.recommend("배송 언제 와요?", "식품", threshold=0.9)
```

`load()` → `Engine.recommend(text, category, threshold=None)`가 새 백엔드 입구다.
기존 `load_model()` → `predict(DataFrame)`도 유지한다. `recommend`는 유사도 필터 없는 all 정책용이다.

결과: `hit`, `similarity`, `hit_prob`, `policy="all"`, 실제 사용한 `threshold`,
`cluster`(id·model_version·intent·category·rep_question), `templates`(실제 후보 답장 목록).
`cluster_id`, `probability`, `accepted`, `template`, `alternative_template` 등 기존 필드도 유지한다.
미적중이어도 `templates`에는 최근접 후보가 남고 기존 `template`/`alternative_template`은 비어 있다.
빈 답장과 같은 답장을 복제해 두 선택지라고 표시하지 않는다. `{숫자}`를 다른 슬롯으로 임의 치환하지 않는다.
미적중 후보·미완성 슬롯은 LLM의 확정 사실이나 사장님에게 보낼 확정 답장으로 취급하지 않는다.
기준값 변경 요청의 정밀도는 파일 기본값의 검증 목표로 보장되지 않는다.

`load`는 구조·환경·core 버전/코드 지문·공식 10건을 검사한다.
`encoder` 메타에는 CLS/mean, 접두사, 토크나이저 revision/버전, 최대 길이, FP32 후 L2 정규화가 기록된다.
실제 pooling이 다르면 로딩에 실패한다. 모델명·revision·토큰화·길이·접두사·정규화·장치·자료형이 같을 때만 BGE 객체를 공유한다.
캐시 생성 장치/자료형은 `embedding_execution`, 특징 순서는 `feature_schema_sha256`으로 확인한다.
CPU FP32/GPU FP16의 일치·속도·메모리는 실제 모델/공식 자료로 별도 측정해야 한다.

이번 코어는 **0.3.3**이다. 과거 0.1.0 모델에 새 버전/지문을 덧씌우지 않는다.
새 코드로 학습/캐시 생성 또는 모델 담당자의 검증된 새 전달 자료가 필요하다.

## 수정할 때

`features.py`는 특징 순서와 계산, `preprocessing.py`는 MLData 전처리,
`embedding.py`는 BGE 준비/재사용, `encoder.py`는 같은 임베딩 조건/계산, `model.py`는 검색과 판정,
`contract.py`는 전달 파일/공식 샘플 검사다. 함수마다 쉬운 설명을 붙였다.
규칙을 바꾸면 core 버전도 올리고 다시 학습/평가한다. 옛 모델에 새 코드 버전을 적어 넣지 않는다.

0.3.1부터 임베딩 가중치는 기본적으로 오프라인 캐시를 사용한다. 로컬 가중치 선택은 파일 지문을 기록하고 백엔드도 같은 파일을 검사한다. [임베딩 모델 선택/경로](../models/embedding-models.md).
