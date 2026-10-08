"""메시지 처리 흐름: 문맥 필터 → 캐시 판정 → (미적중이면) LLM 호출 → 판정 기록 → 처리 이력 로그."""

import re
import time

from .llm import LLMClient, LLMResult
from .store import ConversationStore, Decision
from .verifier import Verifier

# "네", "그거요"처럼 앞 대화에 기대는 짧은 메시지는 캐시로 답하면 엉뚱해지기 쉽다.
SHORT_REPLIES = {"네", "넵", "예", "응", "ㅇㅇ", "아니요", "아뇨", "좋아요", "감사합니다"}
DEMONSTRATIVE = re.compile(r"^(그|이|저)(거|걸|것|게|분|때)")
MIN_LENGTH = 4


def is_context_dependent(text: str) -> bool:
    stripped = re.sub(r"[\s.!?~]+$", "", text.strip())
    return len(stripped) < MIN_LENGTH or stripped in SHORT_REPLIES or bool(DEMONSTRATIVE.match(stripped))


def unique_templates(templates: list[dict]) -> list[dict]:
    """같은 문장의 답장 틀은 하나만, 빈 문장은 빼고 순서는 그대로 둔다.

    실제 캐시에는 두 답장이 똑같거나 하나뿐인 캐시가 있다 (ML 답변 L-08). 같은 답장을 두 번 보여주지 않는다.
    """
    seen = set()
    result = []
    for template in templates:
        text = template["text"].strip()
        if text and text not in seen:
            seen.add(text)
            result.append(template)
    return result


def _elapsed_ms(start: float) -> int:
    return int((time.perf_counter() - start) * 1000)


def _llm_fields(llm_result: LLMResult) -> dict:
    return {
        "source": "llm",
        "suggestions": [{"text": llm_result.reply, "slots": llm_result.slots}],
        "llm_model": llm_result.model,
        "input_tokens": llm_result.input_tokens,
        "output_tokens": llm_result.output_tokens,
        "cost_krw": llm_result.cost_krw,
    }


def _score(value: float | None) -> str:
    return "-" if value is None else f"{value:.2f}"


def log_decision(store: ConversationStore, decision: Decision) -> None:
    """판정 결과와 (AI 생성이면) LLM 호출을 처리 이력 로그에 남긴다."""
    if decision.skipped_by_filter:
        verdict = "문맥 필터로 캐시 판정 건너뜀 → AI 생성"
    elif decision.hit:
        verdict = f"캐시 적중 (유사도 {_score(decision.similarity)}, 확률 {_score(decision.hit_prob)}) → 캐시 답장"
    else:
        verdict = f"캐시 미적중 (유사도 {_score(decision.similarity)}, 확률 {_score(decision.hit_prob)}) → AI 생성"
    if decision.regenerated_from is None:
        store.add_event(
            "decision",
            f'"{decision.text}" → {verdict}',
            conversation_id=decision.conversation_id,
            decision_id=decision.id,
            source=decision.source,
            hit=decision.hit,
            similarity=decision.similarity,
            hit_prob=decision.hit_prob,
            threshold=decision.threshold,
            skipped_by_filter=decision.skipped_by_filter,
            verifier=decision.verifier,
        )
    else:
        store.add_event(
            "regenerate",
            f"다른 답장(AI) 요청: 판정 #{decision.regenerated_from} → 새 판정 #{decision.id}",
            conversation_id=decision.conversation_id,
            decision_id=decision.id,
            regenerated_from=decision.regenerated_from,
        )
    if decision.source == "llm":
        store.add_event(
            "llm_call",
            f"{decision.llm_model} · 입력 {decision.input_tokens} / 출력 {decision.output_tokens} 토큰"
            f" · {decision.cost_krw:.2f}원 · {decision.latency_ms / 1000:.1f}초",
            conversation_id=decision.conversation_id,
            decision_id=decision.id,
            model=decision.llm_model,
            input_tokens=decision.input_tokens,
            output_tokens=decision.output_tokens,
            cost_krw=decision.cost_krw,
            latency_ms=decision.latency_ms,
        )


def decision_response(decision: Decision) -> dict:
    """POST /messages, POST /regenerate 응답 형식."""
    return {
        "decision_id": decision.id,
        "hit": decision.hit,
        "source": decision.source,
        "suggestions": decision.suggestions,
        "similarity": decision.similarity,
        "hit_prob": decision.hit_prob,
        "cluster": decision.cluster,
        "threshold": decision.threshold,
        "skipped_by_filter": decision.skipped_by_filter,
        "llm_model": decision.llm_model,
        "input_tokens": decision.input_tokens,
        "output_tokens": decision.output_tokens,
        "cost_krw": decision.cost_krw,
        "latency_ms": decision.latency_ms,
    }


def handle_message(
    conversation_id: int,
    text: str,
    category: str,
    threshold: float,
    store: ConversationStore,
    verifier: Verifier,
    llm: LLMClient,
) -> Decision:
    start = time.perf_counter()
    history = store.recent_messages(conversation_id)
    message_id = store.add_message(conversation_id, "customer", text)
    store.add_event("message", f'고객: "{text}" ({category})', conversation_id=conversation_id, category=category)

    skipped = is_context_dependent(text)
    result = None if skipped else verifier.recommend(text, category, threshold)
    templates = unique_templates(result.templates) if result else []
    references = [t["text"] for t in templates]
    # 적중이어도 보여줄 답장 틀이 없으면 LLM으로 보낸다
    cache_hit = bool(result and result.hit and templates)

    common = {
        "conversation_id": conversation_id,
        "message_id": message_id,
        "text": text,
        "category": category,
        "history": history,
        "threshold": threshold,
        "verifier": verifier.name,
        "model_version": verifier.model_version,
        "skipped_by_filter": skipped,
        "hit": cache_hit,
        "similarity": result.similarity if result else None,
        "hit_prob": result.hit_prob if result else None,
        "cluster": result.cluster if result else None,
        "reference_templates": references,
    }

    if cache_hit:
        decision = store.add_decision(
            **common,
            source="cache",
            suggestions=templates[:2],
            llm_model=None,
            input_tokens=0,
            output_tokens=0,
            cost_krw=0.0,
            latency_ms=_elapsed_ms(start),
        )
    else:
        llm_result = llm.generate(category, history, text, references)
        decision = store.add_decision(**common, **_llm_fields(llm_result), latency_ms=_elapsed_ms(start))
    log_decision(store, decision)
    return decision


def regenerate(original: Decision, store: ConversationStore, llm: LLMClient) -> Decision:
    """같은 고객 메시지와 그때의 대화 맥락으로 LLM 답장을 다시 만든다 ("다른 답장(AI)")."""
    start = time.perf_counter()
    llm_result = llm.generate(original.category, original.history, original.text, original.reference_templates)
    decision = store.add_decision(
        conversation_id=original.conversation_id,
        message_id=original.message_id,
        text=original.text,
        category=original.category,
        history=original.history,
        threshold=original.threshold,
        verifier=original.verifier,
        model_version=original.model_version,
        skipped_by_filter=original.skipped_by_filter,
        hit=original.hit,
        similarity=original.similarity,
        hit_prob=original.hit_prob,
        cluster=original.cluster,
        reference_templates=original.reference_templates,
        regenerated_from=original.id,
        **_llm_fields(llm_result),
        latency_ms=_elapsed_ms(start),
    )
    log_decision(store, decision)
    return decision
