# semcache backend

소상공인 문의 답장 초안 API (FastAPI). 현재 단계: **캐시 없는 챗봇(B1, LLM 답장만)**.
DB 저장, 피드백, 통계(`/api/feedback`, `/api/stats`, `/api/decisions`)와 docker-compose는 다음 단계에서 추가한다.

## 실행 (dev container 터미널)

```bash
cd /workspace/backend
pip install -r requirements.txt
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

- 설정은 저장소 루트의 `.env`를 읽는다 (`.env.example` 참고).
- `OPENAI_API_KEY`가 비어 있으면 목업 답장(MockLLM)으로 동작한다. `GET /api/model`의 `llm_provider`로 확인.
- 브라우저: http://localhost:8000/docs 에서 직접 요청을 보내볼 수 있다.

## curl 예시

```bash
# 1) 대화 만들기
curl -s -X POST localhost:8000/api/conversations -H "Content-Type: application/json" -d '{"category": "꽃집"}'
# → {"conversation_id": 1}

# 2) 고객 메시지 보내고 답장 초안 받기 (threshold는 생략 가능, 기본 DEFAULT_THRESHOLD)
curl -s -X POST localhost:8000/api/conversations/1/messages -H "Content-Type: application/json" \
  -d '{"text": "꽃다발 주문하면 언제 받을 수 있나요?", "category": "꽃집"}'

# 3) 현재 판정 방식과 LLM
curl -s localhost:8000/api/model
```

응답 예시 (`source`가 `llm`이면 LLM이 만든 답장, `cache`면 캐시 답장):

```json
{
  "decision_id": null, "hit": false, "source": "llm",
  "suggestions": [{"text": "주문하신 꽃다발은 {날짜}에 받아보실 수 있습니다.", "slots": ["날짜"]}],
  "similarity": null, "hit_prob": null, "cluster": null, "threshold": 0.62,
  "skipped_by_filter": false, "llm_model": "gpt-4o-...",
  "input_tokens": 312, "output_tokens": 28, "cost_krw": 1.4840, "latency_ms": 1830
}
```

## 엔드포인트

| 메서드 | 경로 | 설명 |
|---|---|---|
| POST | `/api/conversations` | 대화 생성 `{category?}` → `{conversation_id}` |
| POST | `/api/conversations/{id}/messages` | `{text, category, threshold?}` → 답장 초안 |
| GET | `/api/categories` | 업종 14개 (목업) |
| GET | `/api/model` | 판정 방식, 모델 버전, LLM 제공자·모델 |
| GET | `/healthz`, `/readyz` | 상태 확인 |

오류: 없는 대화 404, 입력 검증 실패 422, LLM 호출 실패(15초 타임아웃·1회 재시도 후) 502.

## 구조

```
app/
  main.py      API 라우터
  settings.py  .env 읽기
  llm.py       LLMClient (OpenAILLM / MockLLM), 비용 계산
  prompts.py   답장 프롬프트 ({날짜} 빈칸 보존을 위해 string.Template 사용)
  verifier.py  캐시 판정 인터페이스, NoCacheVerifier  # TODO(ML팀 연결)
  pipeline.py  문맥 필터 → 캐시 판정 → LLM
  store.py     대화 내역 임시 저장(메모리)          # TODO(DB 단계)
tests/         pytest (MockLLM·가짜 OpenAI 클라이언트, 실제 API 호출 없음)
```

## 테스트

```bash
cd /workspace/backend
pytest
```
