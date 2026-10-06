# reports/ — 결과 표, 그림, 학습된 모델

## 먼저 읽을 문서

- `결과정리.md` — 최종 결과 요약 (데이터, 모델, 지표, 비용)
- `질의응답셋_짝짓기_수정.md` — 데이터 전처리를 바로잡은 과정과 전후 비교

## 폴더

| 폴더 | 내용 |
|---|---|
| `intent_clean/` | **주 실험 결과** (정답 라벨 `intent_clean` 기준). 아래 표 참고 |
| `eda/` | 탐색적 데이터 분석 그림 8개와 변수 설명표 (`eda.py`) |
| `human_review/` | 팀원 사람 판정 시트 `검토_A~D.csv`, `판정_가이드.md` (`human_review.py`) |
| `human_review/이전판정_1002/` | 10/2에 만든 1인 판정 (데이터 수정 전 기준, `label_clean.py`가 기준값 고를 때 읽음) |
| `_이전결과/` | 데이터 수정 전 결과 백업 (1: 질의응답셋 짝짓기 수정 전, 2: 중복 제거 전) — 전후 비교용 |
| `logs/` | 실행 로그 (GitHub에 올리지 않음) |

## `intent_clean/` 주요 파일

| 파일 | 내용 | 만드는 곳 |
|---|---|---|
| `verifier_lgbm.pkl` | **학습된 LightGBM 판정 모델** (서비스가 읽음) | `verifier.py` |
| `verifier_results.csv` | 판정 기준값(0.74)과 test 적중률·정밀도 (서비스가 기준값을 여기서 읽음) | `verifier.py` |
| `test_scored.parquet` | test 문의마다 유사도·확률·정답 여부 (웹·EDA가 읽음, GitHub ✕) | `verifier.py` |
| `results.csv`, `curves.csv`, `hit_vs_precision.png` | 유사도만 쓸 때(당근 방식)의 적중률·정밀도 | `semantic_cache.py` |
| `dbscan_grid.csv` | DBSCAN 설정 8개 조합 비교 | `semantic_cache.py` |
| `cache_entries.csv` | 캐시 647개 목록 (엑셀로 보기용) | `semantic_cache.py` |
| `template_changes.csv`, `_all_templates.txt`, `_review_map.csv` | 답장 틀 교정 전후 내역, 교정 검토용 목록 | `fix_templates.py` |
| `model_compare*.csv`, `model_compare.png` | 모델 비교, 튜닝, 피처 묶음 제거 실험 | `model_compare.py` |
| `feature_importance.*` | LightGBM 피처 중요도 | `verifier.py` |

## 루트에 있는 파일

| 파일 | 내용 | 만드는 곳 |
|---|---|---|
| `data_quality_shop.csv` | 원천 데이터에서 단계별로 뺀 행 수 (이상치·중복) | `prepare.py` |
| `data_summary_shop.txt`, `data_summary.txt` | 소상공인 / 일상 대화 데이터 요약 통계 | `prepare.py` |
| `intent_confusion.csv`, `intent_merges.csv` | 인텐트 혼동표, 실제로 합친 인텐트 쌍 | `label_clean.py` |
