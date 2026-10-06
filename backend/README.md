# semcache backend

소상공인 문의 답장 초안 API (FastAPI). 현재 단계: **캐시 없는 챗봇(B1)**, 저장소는 메모리 임시 구현.

> 임시 구현: 대화·판정·피드백은 서버 메모리에 저장되어 **서버를 다시 켜면 사라진다**.
> DB(PostgreSQL)와 ML 캐시 판정이 완성되면 교체한다 (루트 `CLAUDE.md`의 "임시 구현" 표 참고).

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
curl -s -X POST localhost:8000/api/conversations -H "Content-Type: application/json" -d '{"category": "식품"}'
# → {"conversation_id": 1}

# 2) 고객 메시지 보내고 답장 초안 받기 (threshold는 생략 가능, 기본 DEFAULT_THRESHOLD)
curl -s -X POST localhost:8000/api/conversations/1/messages -H "Content-Type: application/json" \
  -d '{"text": "주문한 빵 언제 받을 수 있나요?", "category": "식품"}'

# 3) 사장님이 답장을 고르면 피드백 기록 (reject가 아니면 final_text가 대화 기록에 들어간다)
curl -s -X POST localhost:8000/api/decisions/1/feedback -H "Content-Type: application/json"   -d '{"action": "llm", "final_text": "내일 오후 6시에 받아보실 수 있습니다."}'

# 4) 다른 답장(AI): 같은 메시지로 LLM 답장을 다시 만든다 (새 decision_id)
curl -s -X POST localhost:8000/api/decisions/1/regenerate

# 5) 통계와 최근 판정 목록
curl -s localhost:8000/api/stats
curl -s "localhost:8000/api/decisions?limit=20"

# 6) 처리 이력 로그 (LLM 호출만 보기)
curl -s "localhost:8000/api/logs?type=llm_call&limit=20"
```

응답 예시 (`source`가 `llm`이면 LLM이 만든 답장, `cache`면 캐시 답장):

```json
{
  "decision_id": 1, "hit": false, "source": "llm",
  "suggestions": [{"text": "주문하신 상품은 {날짜}에 받아보실 수 있습니다.", "slots": ["날짜"]}],
  "similarity": null, "hit_prob": null, "cluster": null, "threshold": 0.62,
  "skipped_by_filter": false, "llm_model": "gpt-4o-...",
  "input_tokens": 312, "output_tokens": 28, "cost_krw": 1.4840, "latency_ms": 1830
}
```

## 엔드포인트

| 메서드 | 경로 | 설명 |
|---|---|---|
| POST | `/api/conversations` | 대화 생성 `{category?}` → `{conversation_id}` |
| POST | `/api/conversations/{id}/messages` | `{text, category, threshold?}` → 답장 초안 (`decision_id` 포함) |
| POST | `/api/decisions/{id}/feedback` | `{action, final_text?}` action: `template_1`·`template_2`(캐시 답장), `llm`, `edited`, `reject` |
| POST | `/api/decisions/{id}/regenerate` | 다른 답장(AI). 메시지 API와 같은 형식, 새 `decision_id` |
| GET | `/api/decisions?limit=20` | 최근 판정 목록 (피드백 포함) |
| GET | `/api/logs?limit=100&type=` | 처리 이력 로그 (최신순): 대화 생성·메시지·판정·LLM 호출·다시 생성·피드백·오류 |
| GET | `/api/stats` | 메시지·캐시 적중·LLM 호출·다시 생성·피드백 수, 실제 비용. 절감률 항목은 아직 null |
| GET | `/api/categories` | 업종 14개 (AI-Hub 데이터 기준) |
| GET | `/api/model` | 판정 방식, 모델 버전, LLM 제공자·모델 |
| GET | `/healthz`, `/readyz` | 상태 확인 |

오류: 없는 대화·판정 404, 입력 검증 실패 422(버튼과 판정이 맞지 않는 경우 포함), 같은 판정에 피드백 중복 409,
LLM 호출 실패(15초 타임아웃·1회 재시도 후) 502.

## 구조

```
app/
  main.py      API 라우터
  settings.py  .env 읽기
  llm.py       LLMClient (OpenAILLM / MockLLM), 비용 계산
  prompts.py   답장 프롬프트 ({날짜} 빈칸 보존을 위해 string.Template 사용)
  verifier.py  캐시 판정 인터페이스, NoCacheVerifier  # TODO(ML팀 연결)
  pipeline.py  문맥 필터 → 캐시 판정 → LLM
  store.py     대화·판정·피드백 임시 저장(메모리)   # TODO(DB 단계)
tests/         pytest (MockLLM·가짜 OpenAI 클라이언트·가짜 Verifier, 실제 API 호출 없음)
```

## 테스트

```bash
cd /workspace/backend
pytest
```
