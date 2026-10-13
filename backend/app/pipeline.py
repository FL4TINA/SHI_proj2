"""메시지 처리 흐름: 문맥 필터 → 캐시 판정 → 요일 불일치 답장 빼기 → (미적중이면) LLM 호출 → 판정 기록 → 처리 이력 로그
→ (대화의 자동 답장이 켜져 있으면) 빈칸을 채워 바로 전송 (send_auto_reply)."""

import re
import time

from .llm import LLMClient, LLMResult
from .profiles import auto_sendable, drop_shipping_templates, fill_all_slots, fill_templates
from .store import Conversation, ConversationStore, Decision
from .time_guard import drop_weekday_conflicts
from .verifier import Verifier

# "네", "그거요"처럼 앞 대화에 기대는 짧은 메시지는 캐시로 답하면 엉뚱해지기 쉽다.
SHORT_REPLIES = {"네", "넵", "예", "응", "ㅇㅇ", "아니요", "아뇨", "좋아요", "감사합니다"}
DEMONSTRATIVE = re.compile(r"^(그|이|저)(거|걸|것|게|분|때)")
MIN_LENGTH = 4

# 판정 이유. 화면 문구는 frontend/src/format.js의 REASON_LABELS
REASONS = {
    "accepted": "캐시 적중",
    "below_threshold": "적중 확률이 기준값보다 낮음",
    "ambiguous_intent": "다른 뜻의 캐시와 점수 차이가 작음",
    "too_short": "문의가 너무 짧음",
    "no_template": "답장 틀 없음",
    "context_filter": "앞 대화에 기대는 말 (문맥 필터)",
    "weekday_conflict": "요일이 답장 틀과 맞지 않음",
    "unknown_category": "캐시에 없는 업종",
    "no_cache": "캐시 판정 안 함",
    "regenerated": "다른 AI 답장 요청",
    "llm_budget_exceeded": "오늘 AI 비용 한도 도달",
    "no_shipping": "택배 배송이 없는 가게라 배송 답장 제외",
    "unfilled_slots": "답장 틀의 빈칸(메뉴·가격 등)을 채울 수 없음",
}

# 가까운 캐시의 적중 확률이 이보다 낮으면 그 답장 틀을 LLM 참고 답장으로 넣지 않는다 (2026-10-13, 토큰 절약)
REFERENCE_MIN_PROB = 0.3

# 하루 LLM 비용 한도를 넘었을 때 LLM 대신 주는 답장 초안. 사장님이 그대로 보내도 어색하지 않은 문장
FALLBACK_REPLY = "문의 주셔서 감사합니다. 확인 후 안내드리겠습니다."


def budget_exceeded(store: ConversationStore, budget_krw: float) -> bool:
    """오늘 LLM 비용이 하루 한도 이상인가. 한도가 0 이하면 한도 없음."""
    return budget_krw > 0 and store.today_llm_cost() >= budget_krw


def _fallback_fields() -> dict:
    """한도를 넘었을 때: LLM을 부르지 않으므로 비용 0. source는 "fallback"(기본 안내)."""
    return {
        "source": "fallback",
        "suggestions": [{"text": FALLBACK_REPLY, "slots": []}],
        "llm_model": None,
        "input_tokens": 0,
        "output_tokens": 0,
        "cost_krw": 0.0,
        "reason": "llm_budget_exceeded",
    }


def decide_reason(skipped: bool, result, cache_hit: bool, time_conflicts: int, blocked_by: str | None = None) -> str:
    """최종 판정 이유. 서비스 규칙(문맥 필터·요일·배송·빈칸·답장 틀 없음)이 모델 판정보다 우선한다.

    blocked_by: 모델은 적중인데 서비스 규칙이 답장 틀을 모두 뺐을 때 그 규칙 (no_shipping | unfilled_slots)
    """
    if skipped:
        return "context_filter"
    if cache_hit:
        return "accepted"
    if result.hit:  # 모델은 적중인데 보여줄 답장 틀이 남지 않았다
        return blocked_by or ("weekday_conflict" if time_conflicts else "no_template")
    return result.reason or "below_threshold"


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


def log_decision(store: ConversationStore, decision: Decision, *, model_hit: bool = False, time_conflicts: int = 0) -> None:
    """판정 결과와 (AI 생성이면) LLM 호출을 처리 이력 로그에 남긴다.

    model_hit: 모델이 적중이라고 했는지, time_conflicts: 요일 불일치로 뺀 답장 틀 수.
    """
    if decision.source == "fallback":
        verdict = "오늘 AI 비용 한도에 도달해 LLM을 부르지 않음 → 기본 안내 답장"
    elif decision.skipped_by_filter:
        verdict = "문맥 필터로 캐시 판정 건너뜀 → AI 생성"
    elif decision.reason in ("ambiguous_intent", "too_short", "unknown_category", "no_template", "no_cache"):
        verdict = (f"캐시 미적중: {REASONS[decision.reason]} (유사도 {_score(decision.similarity)},"
                   f" 확률 {_score(decision.hit_prob)}) → AI 생성")
    elif model_hit and not decision.hit and decision.reason in ("no_shipping", "unfilled_slots"):
        verdict = f"모델은 적중 (확률 {_score(decision.hit_prob)})이지만 {REASONS[decision.reason]} → AI 생성"
    elif model_hit and not decision.hit and time_conflicts:
        verdict = (f"모델은 적중 (확률 {_score(decision.hit_prob)})이지만 요일이 답장 틀과 맞지 않아"
                   f" 답장 틀 {time_conflicts}개 제외 → AI 생성")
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
            reason=decision.reason,
            time_conflicts=time_conflicts,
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
        "reason": decision.reason,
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
    budget_krw: float = 0,
    auto_reply: bool = False,
) -> Decision:
    """auto_reply: 자동 답장으로 바로 보낼 판정인가. 그러면 메뉴 표가 있는 가게는 빈칸(메뉴·가격 등)을
    채울 수 없는 캐시 답장을 쓰지 않고 LLM으로 보낸다 (공통 값으로 때우면 틀린 답이 되므로)."""
    start = time.perf_counter()
    history = store.recent_messages(conversation_id)
    message_id = store.add_message(conversation_id, "customer", text)
    store.add_event("message", f'고객: "{text}" ({category})', conversation_id=conversation_id, category=category)

    skipped = is_context_dependent(text)
    result = None if skipped else verifier.recommend(text, category, threshold)
    templates = unique_templates(result.templates) if result else []
    # 문의의 요일과 시점이 맞지 않는 답장 틀은 추천하지 않고, LLM 참고 답장에도 넣지 않는다 (time_guard.py)
    templates, conflicts = drop_weekday_conflicts(text, templates)
    # 택배 배송이 없는 가게(음식점·카페 등)에는 출고·택배 이야기의 답장 틀을 쓰지 않는다 (profiles.py)
    templates, shipping_dropped = drop_shipping_templates(category, templates)
    # LLM 참고 답장: 적중 확률이 아주 낮으면 대개 엉뚱한 답장이라 넣지 않는다 (입력 토큰 절약)
    use_references = result is not None and (result.hit_prob is None or result.hit_prob >= REFERENCE_MIN_PROB)
    references = [t["text"] for t in templates] if use_references else []
    # 가게 정보(택배사)·메뉴 표로 알 수 있는 빈칸을 채운다
    suggestions = fill_templates(category, templates[:2], text)
    blocked_by = "no_shipping" if shipping_dropped and not templates else None
    if auto_reply and suggestions:
        sendable = [s for s in suggestions if auto_sendable(category, s["text"], text)]
        if not sendable:
            blocked_by = "unfilled_slots"
        suggestions = sendable
    # 적중이어도 보낼 답장 틀이 없으면 LLM으로 보낸다
    cache_hit = bool(result and result.hit and suggestions)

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
        "reason": decide_reason(skipped, result, cache_hit, len(conflicts), blocked_by),
    }

    if cache_hit:
        decision = store.add_decision(
            **common,
            source="cache",
            # 가게 정보(택배사)·메뉴 표로 알 수 있는 빈칸은 채워서 보여준다 (profiles.py)
            suggestions=suggestions,
            llm_model=None,
            input_tokens=0,
            output_tokens=0,
            cost_krw=0.0,
            latency_ms=_elapsed_ms(start),
        )
    elif budget_exceeded(store, budget_krw):
        decision = store.add_decision(**{**common, **_fallback_fields()}, latency_ms=_elapsed_ms(start))
    else:
        llm_result = llm.generate(category, history, text, references)
        decision = store.add_decision(**common, **_llm_fields(llm_result), latency_ms=_elapsed_ms(start))
    log_decision(store, decision, model_hit=bool(result and result.hit), time_conflicts=len(conflicts))
    return decision


def send_auto_reply(decision: Decision, store: ConversationStore) -> dict:
    """자동 답장: 첫 번째 답장을 빈칸 없이 채워 대화에 넣고(보낸 사람 bot), 판정을 "auto"로 처리한다.

    캐시 답장이든 LLM 답장이든 같다. 처리 기록(피드백)이 생기므로 사장님 화면의 추천 카드에는 남지 않는다.
    돌려주는 값: {message_id, text}
    """
    reply = fill_all_slots(decision.category, decision.suggestions[0]["text"])
    message_id = store.add_message(decision.conversation_id, "bot", reply)
    store.add_feedback(decision.id, "auto", reply)
    store.add_event(
        "feedback", f'자동 답장 · "{reply}"', conversation_id=decision.conversation_id, decision_id=decision.id, action="auto"
    )
    return {"message_id": message_id, "text": reply}


def respond_to_customer(
    conversation: Conversation,
    text: str,
    category: str,
    threshold: float,
    store: ConversationStore,
    verifier: Verifier,
    llm: LLMClient,
    budget_krw: float = 0,
) -> tuple[Decision, dict | None]:
    """고객 메시지 한 건 처리 (사장님 화면의 입력과 고객 화면 모두): 판정 → 자동 답장이 켜져 있으면 바로 전송.

    자동 답장이 켜져 있으면 처리하는 동안 "작성 중" 신호를 보낸다 (LLM 답장은 몇 초 걸린다).
    돌려주는 값: (판정, 자동 답장 {message_id, text} 또는 None)
    """
    if conversation.auto_reply:
        store.publish_typing(conversation.id, True)
    try:
        decision = handle_message(
            conversation.id, text, category, threshold, store, verifier, llm, budget_krw, auto_reply=conversation.auto_reply
        )
        auto_reply = send_auto_reply(decision, store) if conversation.auto_reply else None
    finally:
        if conversation.auto_reply:
            store.publish_typing(conversation.id, False)
    return decision, auto_reply


def regenerate(original: Decision, store: ConversationStore, llm: LLMClient, budget_krw: float = 0) -> Decision:
    """같은 고객 메시지와 그때의 대화 맥락으로 LLM 답장을 다시 만든다 ("다른 답장(AI)"). 하루 한도를 넘었으면 기본 안내 답장."""
    start = time.perf_counter()
    if budget_exceeded(store, budget_krw):
        fields = _fallback_fields()
    else:
        llm_result = llm.generate(original.category, original.history, original.text, original.reference_templates)
        fields = {**_llm_fields(llm_result), "reason": "regenerated"}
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
        **fields,
        latency_ms=_elapsed_ms(start),
    )
    log_decision(store, decision)
    return decision
