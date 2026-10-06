"""메시지 처리 흐름: 문맥 필터 → 캐시 판정 → (미적중이면) LLM 호출."""

import re
import time

from .llm import LLMClient
from .store import ConversationStore
from .verifier import Verifier

# "네", "그거요"처럼 앞 대화에 기대는 짧은 메시지는 캐시로 답하면 엉뚱해지기 쉽다.
SHORT_REPLIES = {"네", "넵", "예", "응", "ㅇㅇ", "아니요", "아뇨", "좋아요", "감사합니다"}
DEMONSTRATIVE = re.compile(r"^(그|이|저)(거|걸|것|게|분|때)")
MIN_LENGTH = 4


def is_context_dependent(text: str) -> bool:
    stripped = re.sub(r"[\s.!?~]+$", "", text.strip())
    return len(stripped) < MIN_LENGTH or stripped in SHORT_REPLIES or bool(DEMONSTRATIVE.match(stripped))


def handle_message(
    conversation_id: int,
    text: str,
    category: str,
    threshold: float,
    store: ConversationStore,
    verifier: Verifier,
    llm: LLMClient,
) -> dict:
    start = time.perf_counter()
    history = store.recent_messages(conversation_id)
    store.add_message(conversation_id, "customer", text)

    skipped = is_context_dependent(text)
    result = None if skipped else verifier.recommend(text, category, threshold)

    response = {
        "decision_id": None,  # TODO(DB 단계): decisions 테이블 id
        "skipped_by_filter": skipped,
        "hit": bool(result and result.hit),
        "similarity": result.similarity if result else None,
        "hit_prob": result.hit_prob if result else None,
        "cluster": result.cluster if result else None,
        "threshold": threshold,
    }

    if result and result.hit:
        return {
            **response,
            "source": "cache",
            "suggestions": result.templates[:2],
            "llm_model": None,
            "input_tokens": 0,
            "output_tokens": 0,
            "cost_krw": 0.0,
            "latency_ms": int((time.perf_counter() - start) * 1000),
        }

    references = [t["text"] for t in result.templates] if result else []
    llm_result = llm.generate(category, history, text, references)
    return {
        **response,
        "source": "llm",
        "suggestions": [{"text": llm_result.reply, "slots": llm_result.slots}],
        "llm_model": llm_result.model,
        "input_tokens": llm_result.input_tokens,
        "output_tokens": llm_result.output_tokens,
        "cost_krw": llm_result.cost_krw,
        "latency_ms": int((time.perf_counter() - start) * 1000),
    }
