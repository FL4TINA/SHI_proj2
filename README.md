# 답장도우미 — 소상공인 상담 시맨틱 캐시

자주 오는 고객 문의에는 저장해 둔 답장 틀을 추천하고, 새로운 문의만 LLM에 맡겨 LLM 호출 비용을 줄이는 상담 웹 서비스.
당근 「연간 LLM 호출 비용 25% 절감」 시맨틱 캐싱 사례를 AI-Hub 「소상공인 고객 주문 질의-응답」 데이터로 재현하고,
원문이 재지 않은 '틀린 추천 비율'을 측정해 2단계 판정 모델(LightGBM)을 더했다.

- **결과 (test 140,899건)**: 문의의 19.0%를 LLM 없이 처리, 그중 94.8%가 같은 질문 (라벨 기준 Precision; Recall 89.2%, F1 91.9%)
- **방법**: bge-m3 임베딩 → PCA(50차원) → DBSCAN(군집 595개 = 캐시) → 유사도 0.8 이상 후보를 LightGBM(피처 11개)이 판정 (확률 ≥ 0.74이면 추천)
- **데이터**: 데이터 명세(구축 가이드라인 v1.6)의 질의응답셋 기준으로 고객 질문 → 점원 답장을 짝짓고, 이상치·복사본을 뺀 2,391,400쌍 (`reports/data_quality_shop.csv`)
- **전처리 검증**: 짝짓기 기준·제외 기준·누수·라벨 병합을 데이터로 확인 ([`reports/prep_validation/검증결과.md`](reports/prep_validation/검증결과.md))
- 자세한 결과: [`reports/결과정리.md`](reports/결과정리.md) · 전처리와 수정 내역 요약: [`reports/전처리_수정_요약.md`](reports/전처리_수정_요약.md) · EDA: [`EDA.ipynb`](EDA.ipynb)

## 폴더 구조

```
chat_cache/
├─ README.md               ← 지금 이 문서
│
│  [1~5] 학습 파이프라인 — 이 순서대로 실행 (run_pipeline.bat이 한 번에 실행)
├─ prepare.py              1. 원천 CSV → 고객 질문·점원 답장 쌍 (짝짓기, 이상치·중복 제거, 답장 {칸} 틀)
├─ label_clean.py          2. 같은 문장에 함께 붙는 인텐트 병합 → 정답 라벨 intent_clean
├─ semantic_cache.py       3. 임베딩 → PCA → DBSCAN → 캐시 595개 (비지도 학습)
│  └ fix_templates.py         └ 3번이 자동 호출: 답장 틀 맞춤법 교정
├─ verifier.py             4. LightGBM 판정 모델 학습(피처 11개), 기준값 0.74 결정 (지도 학습)
├─ model_compare.py        5. 모델 비교·튜닝·피처 제거 실험 (보고용)
│
│  [분석]
├─ eda.py, EDA.ipynb       탐색적 데이터 분석 (그림은 reports/eda/)
├─ viz.py                  발표용 추가 그림 (모델 성능·과정, reports/viz/)
├─ feature_select.py       피처 줄이기 근거: 33개 → 11개 (val로만 판단, reports/feature_select/)
├─ validate_prep.py        전처리 기준 검증 V1~V7 (reports/prep_validation/검증결과.md)
├─ human_review.py         사람 판정 시트 만들기(make)·결과 계산(analyze)
│
│  [서비스]
├─ server.py, web/         답장도우미 웹 (FastAPI + HTML)
├─ app.py                  Streamlit 분석 대시보드 (보조)
│
│  [실행 파일] 더블클릭
├─ run_pipeline.bat        1~5단계 + EDA 한 번에 실행
├─ run_web.bat             답장도우미 웹 → http://localhost:8000
├─ run_eda.bat             EDA 노트북 열기
├─ run_app.bat             Streamlit 대시보드
│
├─ data/                   데이터·캐시 (파일별 설명: data/README.md)
├─ reports/                결과 표·그림·학습된 모델 (파일별 설명: reports/README.md)
└─ _archive/               지금은 쓰지 않는 옛 파일 (참고용)
```

핵심 결과물 3개: 판정 모델 `reports/intent_clean/verifier_lgbm.pkl`, 캐시 `data/cache_intent_clean.parquet`, 캐시 임베딩 `data/cache_emb_intent_clean.npy`

## 저장소에 없는 것

- **AI-Hub 원천 데이터와 그로부터 만든 대용량 파일** (`data/raw_shop/`, `shop_qa.parquet`, 임베딩 `*.npz`, `test_scored.parquet`):
  AI-Hub 약관상 재배포할 수 없고 용량도 크다. 각자 받아서 아래 순서로 만든다.
- 가상환경 `.venv/`

## 실행 방법 (Windows)

1. 가상환경 (Python 3.10)
   ```
   py -3.10 -m venv .venv
   .venv\Scripts\python.exe -m pip install -r requirements.txt
   ```
2. 데이터: [AI-Hub 소상공인 고객 주문 질의-응답](https://www.aihub.or.kr/aihubdata/data/view.do?dataSetSn=102)에서
   라벨링 데이터 zip(`라벨링데이터_train.zip`, `라벨링데이터_validation.zip`)을 받아 `data/raw_shop/`에 둔다.
3. `run_pipeline.bat` 더블클릭, 또는 순서대로 직접 실행 (임베딩은 GPU 기준 약 15분, CPU면 몇 시간)
   ```
   .venv\Scripts\python.exe prepare.py
   .venv\Scripts\python.exe label_clean.py
   .venv\Scripts\python.exe semantic_cache.py
   .venv\Scripts\python.exe verifier.py
   .venv\Scripts\python.exe model_compare.py
   .venv\Scripts\python.exe eda.py
   ```
   웹만 돌려 보려면 `prepare.py`, `label_clean.py`, `verifier.py`까지 실행한다. 웹 문의함이 `shop_qa.parquet`(평가용 실제 상담)와
   `test_scored.parquet`(업종별 적중률)를 읽기 때문이다. 캐시는 저장소에 있으므로 `semantic_cache.py`는 건너뛰어도 된다.
4. 웹: `run_web.bat` 더블클릭 → 약 25초 뒤 http://localhost:8000
5. 노트북: `run_eda.bat` 더블클릭(브라우저), 또는 VS Code에서 `EDA.ipynb`를 열고 커널 **Python (chat_cache)** 선택

주의: VS Code의 ▶ 실행 버튼은 다른 Python을 잡을 수 있다. bat 파일이나 `.venv\Scripts\python.exe`로 실행한다.

## 팀이 확인할 것

- **사람 판정**: 검토자 A만 90건 판정하고 종료했다 (명세 대조 전 모델 기준). 다시 하려면 `human_review.py make`로 시트를 새로 만든다.
- **라벨 병합 확인**: `label_clean.py`가 합친 인텐트 20쌍 중 소분류가 다른 것 14쌍은 사람이 한 번 볼 필요가 있다 (`reports/prep_validation/V5_label_merges.csv`).
  예전 판정(`reports/human_review/이전판정_1002/`)은 데이터 수정 전 기준이라 참고용이다.
- `data/template_fixes.csv` — 답장 틀 수작업 교정표 (원문 문장으로 매칭, 고친 뒤 `fix_templates.py` 재실행).
- 전처리 수정 내역: [`reports/질의응답셋_짝짓기_수정.md`](reports/질의응답셋_짝짓기_수정.md)
