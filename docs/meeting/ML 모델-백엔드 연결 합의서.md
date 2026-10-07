# ML 모델-백엔드 연결 합의서

## 1. 목적

ML Pipeline에서 학습 및 검증된 모델을 Backend 서비스에 안전하게 전달하고, 서비스 중단 없이 모델을 교체할 수 있도록 ML과 Backend 간 인터페이스를 정의한다.

---

## 2. 실행 환경

### ML 학습 환경

- Python: 3.13
- LightGBM: 4.7.0
- scikit-learn: 1.7.2
- NumPy: 2.2.6
- pandas: 2.3.3
- sentence-transformers: 6.1.0
- torch: 2.11.0

Python 3.13 사용을 기본 규격으로 한다.

---

## 3. 모델 이름

운영 모델 이름은 다음으로 통일한다.

`shi-semantic-cache`

MLflow와 Backend 모두 동일한 모델 이름을 사용한다.

---

## 4. 모델 전달 단위

ML Pipeline은 운영 배포 시 다음 구조의 폴더를 생성한다.

```text
shi-semantic-cache/
├── cache_emb.npy
├── verifier_lgbm.txt
├── meta.json
└── thresholds.json
```

각 파일의 역할은 다음과 같다.

### cache_emb.npy

대표 문의에 대한 embedding vector.

### verifier_lgbm.txt

LightGBM verifier 모델.

### thresholds.json

추천/검증에 사용하는 threshold 값.

### meta.json

모델 및 데이터의 버전 정보를 저장한다.

---

## 5. meta.json 규격

```json
{
  "model_name": "shi-semantic-cache",
  "model_version": "12",
  "created_at": "2026-10-07T13:00:00+09:00",

  "python_version": "3.13",

  "embedding_model": "BAAI/bge-m3",
  "embedding_revision": "COMMIT_HASH",

  "dataset_version": "DATASET_HASH",

  "metrics": {
    "accuracy": 0.95,
    "precision": 0.93,
    "recall": 0.91,
    "f1": 0.92
  },

  "thresholds": {
    "similarity": 0.85,
    "verifier": 0.7
  }
}
```

`embedding_revision`이 확인되지 않는 모델은 운영 모델로 승격할 수 없다.

---

## 6. ML Pipeline 책임

ML Pipeline은 다음 작업을 담당한다.

1. 모델 학습
2. validation/test 평가
3. 품질 기준 검사
4. embedding revision 기록
5. 모델 전달 폴더 생성
6. meta.json 생성
7. 전달 폴더 schema 검증
8. MLflow artifact 저장
9. candidate 모델 등록
10. 운영 승격 요청

내부 학습용 파일 구조와 Backend 전달용 구조는 분리할 수 있다.

---

## 7. Backend 책임

Backend는 전달받은 모델 폴더를 기준으로 모델을 로드한다.

Backend는 다음 기능을 제공한다.

### 준비 상태 확인

```http
GET /readyz
```

정상 예시:

```json
{
  "status": "ready"
}
```

### 현재 모델 확인

```http
GET /api/model
```

예시:

```json
{
  "model_name": "shi-semantic-cache",
  "model_version": "12",
  "embedding_revision": "abc123"
}
```

### 모델 교체

```http
POST /admin/reload
Authorization: Bearer <ADMIN_TOKEN>
```

Backend는 새로운 모델이 완전히 로드된 이후에만 기존 모델을 교체한다.

---

## 8. 무중단 모델 교체 규칙

새 모델 로딩 중에는 기존 모델을 계속 사용한다.

교체 순서는 다음과 같다.

```text
새 모델 다운로드
        ↓
파일 검증
        ↓
meta.json 검증
        ↓
새 모델 메모리 로드
        ↓
테스트 추론
        ↓
성공
        ↓
현재 모델 포인터 교체
        ↓
기존 모델 해제
```

새 모델 로딩 또는 검증에 실패하면 기존 모델을 계속 사용한다.

즉 다음과 같은 구현은 금지한다.

```python
self.model = None
self.model = load_new_model()
```

다음 형태를 사용한다.

```python
new_model = load_new_model()

validate(new_model)

self.model = new_model
```

---

## 9. 배포 전 검증

모델 담당자는 다음 파일을 관리한다.

```text
validation/
├── sample_10.csv
└── expected.json
```

`sample_10.csv`에는 대표적인 입력 사례를 저장한다.

`expected.json`에는 각 입력에 대해 허용 가능한 결과를 정의한다.

Pipeline 또는 Backend가 임의로 기대값을 생성하지 않는다.

---

## 10. 모델 배포 절차

운영 배포는 다음 순서로 수행한다.

```text
Model Training
      ↓
Validation
      ↓
Quality Gate
      ↓
MLflow Candidate 등록
      ↓
전달 폴더 Export
      ↓
Backend 전달
      ↓
sample_10 검증
      ↓
POST /admin/reload
      ↓
GET /readyz
      ↓
GET /api/model
      ↓
버전 확인
      ↓
Champion 승격
```

---

## 11. 실패 시 처리

다음 중 하나라도 실패하면 새 모델을 운영에 반영하지 않는다.

- 모델 파일 누락
- meta.json schema 오류
- embedding revision 누락
- validation sample 실패
- 모델 load 실패
- `/readyz` 실패
- `/api/model` 버전 불일치

이 경우 기존 champion 모델을 계속 사용한다.

---

## 12. MLflow 모델 상태

모델 상태는 다음과 같이 구분한다.

### Experiment

연구 및 모델 비교를 위한 모델.

운영 배포 대상이 아니다.

### Candidate

품질 기준을 통과하고 운영 테스트가 가능한 모델.

### Champion

현재 운영 중인 모델.

### Previous

Champion 직전 운영 모델.

품질 기준을 통과하지 못한 모델은 Experiment에는 저장할 수 있지만 Candidate로 승격하지 않는다.

---

## 13. Rollback

새 Champion에 문제가 발생하면 Previous 모델로 복구한다.

복구 순서:

```text
Previous 모델 확인
       ↓
Backend 모델 다운로드
       ↓
POST /admin/reload
       ↓
GET /readyz
       ↓
GET /api/model
       ↓
Previous 버전 확인
```

---

## 14. 보안

`POST /admin/reload`는 관리자 API로 취급한다.

관리자 토큰은 코드 또는 Git Repository에 저장하지 않는다.

환경 변수로 전달한다.

```text
MODEL_ADMIN_TOKEN=...
```

---

## 15. 완료 기준

다음 항목이 모두 성공하면 ML-Backend 연결 완료로 판단한다.

- ML Pipeline 모델 Export 가능
- meta.json 생성 및 schema 검증 가능
- embedding revision 확인 가능
- MLflow artifact와 export 구조 일치
- Backend 모델 로딩 가능
- `/readyz` 구현
- `/api/model` 구현
- `/admin/reload` 구현
- 관리자 인증 적용
- sample_10 검증 성공
- 무중단 reload 성공
- 실패 시 기존 모델 유지
- rollback 성공