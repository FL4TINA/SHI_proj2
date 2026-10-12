# 웹에서 전처리 바꾸기

Windows PowerShell에서 실행합니다.

```powershell
cd D:\SHI_PJT2\ml-pipeline
docker compose up -d --build editor
```

접속: **http://localhost:8081/editor**. 흐름도 화면의 **전처리 편집**으로도 들어갈 수 있습니다.
**데이터 탐색 · EDA** 링크에서 분포·결측치·중복·문장 길이·상관관계와 평가 그래프를 확인합니다. [EDA 사용법](eda.md).
웹 편집기는 이 PC에서 사용할 수 있도록 localhost에 연결합니다. 공유 Viz(8080)는 계속 조회용입니다.
전처리는 CPU로 실행하므로 편집기에는 GPU·PyTorch 설치가 필요 없습니다.

1. ZIP 안 CSV 또는 바로 넣은 CSV를 선택합니다. 원천 경로는 `data/01_raw/shop`입니다.
2. 인코딩·구분자를 선택하고, 열 이름이 다르면 **원천 CSV 컬럼 연결**을 펼쳐 필수 항목과 연결합니다.
3. `text → 문의`, `reply → 답변`처럼 결과 컬럼 이름을 바꿉니다.
4. 새 컬럼을 복사·글자 수·고정값·소문자 변환·공백 제거 중 하나로 추가합니다.
5. **변경 미리보기**로 선택 CSV 앞 200행에서 변경 전후를 확인합니다.
6. **설정 저장**은 `conf/local/parameters_data_processing.yml`에 보관하고 다음 CLI 실행에도 적용합니다.
7. **전처리 실행**은 현재 화면 설정으로 전체 자료를 처리합니다. 저장 버튼과 독립적으로 실행 설정을 기록합니다.

결과는 `data/web_runs/<실행ID>/03_primary/shop_qa_clean.parquet`에 저장합니다.
실행 로그·처리 건수·결과 샘플을 볼 수 있고 CSV/Parquet를 내려받을 수 있습니다.
전처리 결과를 CSV로 내려받을 때도 10,000행씩 변환합니다.
전체 실행은 모든 파일과 배치 사이의 상담 순서를 정렬하며, 샘플 미리보기와 문의·답변 연결이 달라질 수 있습니다.
실행 중에는 새 실행을 막고 **실행 중지**를 제공합니다. 웹 서버가 재시작되어도 실행 기록을 다시 읽습니다.

웹 실행은 기존 `data/02_intermediate`, `data/03_primary`, 학습된 모델을 덮어쓰지 않습니다.
저장한 설정으로 기본 CLI 전체 파이프라인을 실행하면 기존 기본 결과 경로를 다시 사용합니다.
실험 결과를 이어서 학습하려면 GPU 학습 이미지도 현재 코드로 빌드한 뒤 해당 실행의 설정을 지정하세요.

```powershell
docker compose build ml-pipeline
docker compose run --rm ml-pipeline kedro run --pipelines model_training --conf-source data/web_runs/실행ID/conf --params embedding.device=cuda
```

이 학습 명령은 실험별 전처리 파일을 읽으며, 모델·평가 결과는 현재 기본 모델 경로에 저장합니다.
다른 모델과 비교할 결과는 먼저 별도로 보관하세요.
이름을 바꾼 기존 컬럼은 학습 단계에서 자동으로 연결합니다. **새 컬럼을 추가한다고 새 학습 특징으로 자동 사용되지는 않습니다.**
추가한 컬럼을 모델 특징으로 쓰려면 학습 특징 생성 단계에 연결해야 합니다.
현재 웹 편집기의 입력은 소상공인 상담 데이터의 필수 항목을 갖춘 자료입니다. 전혀 다른 테이블의 노드 구성을 웹에서 새로 만드는 기능은 포함하지 않습니다.

사용자가 만든 규칙은 아래처럼 YAML로도 표현할 수 있습니다.

```yaml
data_processing:
  method: mldata
  csv:
    encoding: utf-8-sig
    delimiter: ','
    column_map:
      발화문: 문의내용
  output_columns:
    rename:
      text: 문의
      reply: 답변
    add:
      - name: 문의_길이
        operation: length
        source: 문의
      - name: 데이터출처
        operation: constant
        value: 소상공인
```

Python으로 직접 실행할 때는 활성화된 프로젝트 환경에서 다음을 사용합니다.

```bash
ML_PIPELINE_EDITOR=1 bash scripts/start-viz.sh
```

이 경우 기존 4141 포트의 `/editor`로 들어갑니다. 실제 원천 자료·규칙·실행 기록은 Git과 배포 ZIP에 포함되지 않습니다.
