# 답장도우미 — 소상공인 상담 시맨틱 캐시

자주 오는 고객 문의에는 저장해 둔 답장 틀을 추천하고, 새로운 문의만 LLM에 맡겨 LLM 호출 비용을 줄이는 상담 웹 서비스.
당근 「연간 LLM 호출 비용 25% 절감」 시맨틱 캐싱 사례를 AI-Hub 「소상공인 고객 주문 질의-응답」 데이터로 재현하고,
원문이 재지 않은 '틀린 추천 비율'을 측정해 2단계 판정 모델(LightGBM)을 더했다.

- **결과 (test 15.5만 건)**: 문의의 18.8%를 LLM 없이 처리, 그중 95%가 같은 질문 (라벨 기준)
- **방법**: bge-m3 임베딩 → PCA(50차원) → DBSCAN(군집 729개 = 캐시) → 유사도 0.8 이상 후보를 LightGBM(특징 33개)이 판정 (확률 ≥ 0.76이면 추천)
- 자세한 결과: [`reports/결과정리.md`](reports/결과정리.md) · EDA: [`EDA.ipynb`](EDA.ipynb)

## 폴더

| 경로 | 내용 |
|---|---|
| `prepare.py` | 원천 CSV → `data/shop_qa.parquet` (고객 발화·답장 짝짓기, 답장 {칸} 틀) |
| `label_clean.py` | 함께 붙는 인텐트 38쌍 병합 → 정답 라벨 `intent_clean` |
| `semantic_cache.py` | 임베딩 → PCA → DBSCAN → 캐시 생성 (답장 틀 맞춤법 교정 `fix_templates.py` 자동 호출) |
| `verifier.py` | LightGBM 판정 모델 학습, 기준값 결정 |
| `model_compare.py` | 로지스틱 회귀·랜덤 포레스트·LightGBM 비교, 튜닝, 특징 제거 실험 |
| `eda.py`, `EDA.ipynb` | 탐색적 데이터 분석 (그림은 `reports/eda/`) |
| `review_false_hits.py` | 사람 판정용 표본 추출 (`reports/*review*.csv`) |
| `server.py`, `web/index.html` | 답장도우미 웹 (FastAPI + HTML) |
| `app.py` | Streamlit 분석 대시보드 |
| `data/` | 캐시(`cache_intent_clean.parquet`, `cache_emb_intent_clean.npy`), 답장 수정표, 인텐트 병합표 |
| `reports/` | 결과 표·그림, 학습된 모델(`intent_clean/verifier_lgbm.pkl`) |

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
3. 순서대로 실행 (임베딩은 GPU 기준 수십 분, CPU면 더 오래 걸린다)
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
5. 노트북: VS Code에서 `EDA.ipynb`를 열고 커널로 `.venv`의 Python 선택

주의: VS Code의 ▶ 실행 버튼은 다른 Python을 잡을 수 있다. bat 파일이나 `.venv\Scripts\python.exe`로 실행한다.

## 팀이 확인할 것

- `reports/*review*.csv`, `reports/intent_clean/hits_review_*.csv` — 사람 판정 200건. 현재 판정자는 Claude(1인)이고 팀 검토 전이다.
- `data/template_fixes.csv` — 답장 틀 수작업 교정 642건 (고친 뒤 `fix_templates.py` 재실행).
