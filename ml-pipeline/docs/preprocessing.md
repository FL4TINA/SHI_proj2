# 전처리

## 입력

```text
data/01_raw/
  intent_merge.json
  template_fixes.csv
  shop/
    라벨링데이터_train.zip
    라벨링데이터_validation.zip
```

첫 실행 시 기본 의도 통합표와 빈 교정표를 생성합니다. 이미 있는 파일은 유지합니다.
원천 ZIP은 각 실행 환경에서 준비합니다. 현재 소상공인 파이프라인은 일상 대화 데이터를 사용하지 않습니다.
같은 폴더에 압축하지 않은 CSV를 넣어도 읽습니다. 파일 이름에 `validation`이 있으면 V, 나머지는 T입니다.
CSV 인코딩·구분자·필수 열 이름 연결은 `data_processing.csv` 설정으로 바꿉니다.

## 실행

```bash
docker compose run --rm --build ml-pipeline kedro run --pipelines data_processing
```

CPU 이미지가 준비된 환경에서는 서비스 이름을 `ml-pipeline-cpu`로 바꿉니다.
개발 중 파일 변경을 바로 반영하려면 `-f compose.yaml -f compose.dev.yaml`을 함께 사용합니다.

## 하는 일

1. 원천 ZIP의 CSV 열을 검사합니다.
2. 상담 순서대로 고객 문의와 바로 다음 가게 답변을 짝짓습니다.
3. 선택한 방법으로 정규화 문장·답변 템플릿·의도 라벨을 준비합니다.
4. `output_columns` 설정으로 결과 컬럼 이름을 바꾸고 새 컬럼을 추가합니다.

원천 T/V 구분은 유지합니다. 답변이 없는 고객 문의도 남깁니다.
문장 비교용 `norm`과 BGE 입력인 `text`는 별도 열입니다.

## 출력

- `data/02_intermediate/shop_qa.parquet`: 문의·답변 쌍과 원래 라벨.
- `data/03_primary/shop_qa_clean.parquet`: 방법을 적용한 모델 입력.

전체 자료를 한 번에 메모리에 올리지 않습니다. CSV를 10,000행씩 읽고 DuckDB에서
상담 순서를 정렬합니다. 기본 정렬 메모리 한도는 256MB이며 나머지는 디스크를 씁니다.
배치·CSV 경계를 넘어가는 문의·답변도 연결합니다.
Parquet 저장이 모두 성공한 경우에만 기존 결과 파일을 교체합니다.

규칙 교체: [방법 모듈](methods.md). 입력·출력 경로: `conf/base/catalog.yml`.
웹에서 바꾸기: [전처리 편집기](editor.md).
원천 폴더·배치 크기·방법 선택: `conf/base/parameters_data_processing.yml`.
