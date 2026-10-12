# 전처리 입력과 출력

원천 ZIP/CSV를 넣으면 문의·답변을 짝지어 QA Parquet로 저장합니다. **완성 QA Parquet가 있으면 원천 짝짓기를 다시 하지 않습니다.** [완성 QA 규격](../guides/prepared-data.md).

## 입력

```text
data/01_raw/
├─ shop/                      # 원천 Train/Validation ZIP 또는 CSV
├─ prepared/shop_qa.parquet   # 이미 완성된 QA
├─ intent_merge.json         # 의도 통합표
└─ template_fixes.csv         # 정확한 답변 원문 → 교정표
```

첫 실행은 없는 기본 규칙 파일만 만들고 기존 파일은 유지합니다. 원천 CSV는 상담번호·발화문·발화자·상담내순번·QA번호·QA여부 등 화면에 표시된 필수 열을 갖춰야 합니다. 이름이 다르면 `data_processing.csv.column_map`으로 연결합니다. 인코딩·구분자도 같은 설정에서 바꿉니다. ZIP 안 CSV와 직접 넣은 CSV는 같은 규칙으로 읽습니다. 기본 파일 이름의 `validation`은 V, 나머지는 T로 구분합니다.

## 실제 처리 순서

1. CSV를 배치로 읽고 필수 열을 검사합니다. DuckDB로 상담·QA·순번을 정렬합니다.
2. `split + category + 상담번호 + QA번호` 안에서 `QA여부=q/a`를 기준으로 질문과 답변 묶음을 만듭니다. 기본은 Q-Q-A와 Q-A-A를 이어 붙이고 Q-A-Q-A는 두 쌍으로 나눕니다.
3. 질문만·답변만인 묶음, 순서 오류, 화자 오류를 집계해 제외합니다. 상담에 QA셋이 하나인 c→c 오표기만 설정에 따라 복구합니다.
4. 선택한 전처리 방법으로 문장·엔티티·답변 틀·의도 라벨을 정리합니다. 기본 중복 제거는 업종·문의·답변의 완전 중복입니다. T를 우선하며 같은 문의의 다른 답변은 유지합니다.
5. 결과 컬럼 이름 변경·추가 규칙을 적용하고 QA와 품질 집계를 저장합니다. `norm`(정규화 문장)과 `text`(BGE 입력)는 별도 열입니다.

사용자 설정은 [규칙 편집](../guides/preprocessing-rules.md), 방법 추가는 [방법 구현](methods.md), 날짜별 변경 근거는 [2026-10-08 이력](../history/preprocessing-20261008.md)을 참고합니다.

## 실행과 저장

웹에서는 ① 자료 선택 → ② 규칙 확인·전처리 실행 → Parquet 다운로드 → ③ 모델 선택으로 진행합니다. 출력은 `data/web_runs/<전처리ID>/03_primary/shop_qa_clean.parquet`입니다. 실행별 폴더라 기존 결과를 덮어쓰지 않습니다.

설치 환경·앱 이미지가 준비된 CLI에서는:

```bash
docker compose run --rm --no-build --pull never ml-pipeline-cpu kedro run --pipelines data_processing
# 완성 QA를 중간/최종 데이터 경로에 등록할 때
docker compose run --rm --no-build --pull never ml-pipeline-cpu kedro run --pipelines data_processing --params data_processing.input_format=qa_parquet
```

CLI 출력은 `data/02_intermediate/shop_qa.parquet`, `data/03_primary/shop_qa_clean.parquet`, `data/08_reporting/preprocessing_quality.json`입니다. 같은 경로의 기존 출력은 교체하므로 A/B 비교는 웹의 실행별 폴더를 권장합니다.

기본 배치는 10,000행, 정렬 RAM 한도는 256MB입니다. 초과분은 `data/02_intermediate/.tmp`에 디스크로 정렬하며 배치·CSV 경계를 넘는 발화도 연결합니다. 전체 자료를 한 번에 메모리에 올리지 않습니다.

`template_fixes.csv`의 상충 교정은 군집 생성 전에 검사합니다. 같은 원문은 같은 교정으로 통일하고, 기존 실험의 설정·출력을 수정하는 대신 새 실험을 실행합니다.
