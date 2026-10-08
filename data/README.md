# data/ — 데이터와 캐시

| 파일 | 내용 | 만드는 곳 | 저장소 |
|---|---|---|---|
| `raw_shop/*.zip` | AI-Hub 「소상공인 고객 주문 질의-응답」 원천 라벨링데이터 (각자 받아서 넣기) | AI-Hub | ✕ |
| `raw/*.zip` | AI-Hub 「주제별 텍스트 일상 대화」 (반복률 비교용, 없어도 주 실험은 돌아감) | AI-Hub | ✕ |
| `shop_qa.parquet` | **전처리 결과**: 고객 질문 → 점원 답장 2,391,400쌍 | `prepare.py`, `label_clean.py` | ✕ |
| `utterances.parquet` | 일상 대화 전처리 결과 (비교용) | `prepare.py` | ✕ |
| `intent_merge.json` | 합친 인텐트 목록 (A → B) | `label_clean.py` | ○ |
| `cache_intent_clean.parquet` | **최종 캐시** 595개: 대표 문의, 군집 순도, 추천 답장 틀 2개 | `semantic_cache.py` | ○ |
| `cache_emb_intent_clean.npy` | 대표 문의 595개의 bge-m3 임베딩 (서비스에서 유사도 비교) | `semantic_cache.py` | ○ |
| `template_fixes.csv` | 답장 틀 맞춤법 수작업 교정표 (원문 → 수정, `<삭제>`면 추천에서 제외) | 사람이 작성 | ○ |
| `build_texts.parquet` | 캐시를 만드는 데 쓴 문의 20만 개 (학습셋에서 qa_id 해시 순서로 고정 추출. 판정 모델 학습에서 빼기 위해) | `semantic_cache.py` | ✕ |
| `emb_*.npz` | 임베딩 저장본 (다시 실행할 때 재사용, 합쳐서 약 3GB) | `semantic_cache.py`, `verifier.py` | ✕ |
| `csv/` | `shop_qa.parquet`를 업종별 CSV로 푼 것 (엑셀로 이상치 확인용) | 확인용으로 따로 생성 | ✕ |

✕ = AI-Hub 약관(재배포 금지)이나 용량 때문에 GitHub에 올리지 않는다. 각자 위 순서대로 실행하면 생긴다.

`shop_qa.parquet` 컬럼 설명은 `../reports/eda/variables.csv`에 있다.
