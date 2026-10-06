"""임시 저장소(서버 메모리). 서버를 다시 켜면 사라진다.

TODO(DB 단계): PostgreSQL의 conversations / messages / decisions / feedback / events 테이블로 교체.
교체할 때 이 클래스의 메서드 이름·인자·반환 형식은 그대로 둔다 (pipeline.py, main.py가 이 모양에 의존한다).
"""

import threading
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timezone


def _now() -> datetime:
    return datetime.now(timezone.utc)


@dataclass
class Conversation:
    id: int
    category: str | None
    created_at: datetime
    messages: list[dict] = field(default_factory=list)  # [{role: customer|owner, text}]


@dataclass
class Decision:
    """메시지 한 건에 대한 판정과 답장 추천 (B1 decisions 테이블에 대응)."""

    id: int
    conversation_id: int
    created_at: datetime
    text: str  # 고객 메시지
    category: str
    history: list[dict]  # 판정 당시의 최근 대화 (다시 생성할 때 같은 맥락을 쓰기 위해)
    threshold: float
    verifier: str
    model_version: str | None
    skipped_by_filter: bool
    hit: bool
    similarity: float | None
    hit_prob: float | None
    cluster: dict | None
    reference_templates: list[str]  # 가까운 군집의 답장 틀 (LLM 참고용)
    source: str  # "cache" | "llm"
    suggestions: list[dict]  # [{text, slots}]
    llm_model: str | None
    input_tokens: int
    output_tokens: int
    cost_krw: float
    latency_ms: int
    regenerated_from: int | None = None  # "다른 답장(AI)"으로 다시 만든 경우 원래 판정 id


@dataclass
class Feedback:
    id: int
    decision_id: int
    action: str  # template_1 | template_2 | llm | edited | reject
    final_text: str | None
    created_at: datetime


@dataclass
class Event:
    """처리 이력 로그 한 줄 (로그 탭). type: conversation | message | decision | llm_call | regenerate | feedback | error"""

    id: int
    created_at: datetime
    type: str
    message: str  # 사람이 읽는 한 줄 요약
    conversation_id: int | None = None
    decision_id: int | None = None
    data: dict = field(default_factory=dict)  # 토큰 수, 비용 등 세부 값


# 메모리가 끝없이 늘지 않게 최근 이벤트만 남긴다 (DB로 옮기면 필요 없음)
MAX_EVENTS = 5000


class FeedbackExistsError(Exception):
    """이미 피드백을 받은 판정에 다시 보낸 경우."""


class ConversationStore:
    def __init__(self):
        self._conversations: dict[int, Conversation] = {}
        self._decisions: dict[int, Decision] = {}
        self._feedback: dict[int, Feedback] = {}  # decision_id → Feedback
        self._events: deque[Event] = deque(maxlen=MAX_EVENTS)
        self._next_ids = {"conversation": 1, "decision": 1, "feedback": 1, "event": 1}
        self._lock = threading.Lock()

    def _next_id(self, kind: str) -> int:
        value = self._next_ids[kind]
        self._next_ids[kind] += 1
        return value

    # ---------- 대화 ----------
    def create(self, category: str | None = None) -> int:
        with self._lock:
            conversation_id = self._next_id("conversation")
            self._conversations[conversation_id] = Conversation(conversation_id, category, _now())
        return conversation_id

    def exists(self, conversation_id: int) -> bool:
        return conversation_id in self._conversations

    def add_message(self, conversation_id: int, role: str, text: str) -> None:
        with self._lock:
            self._conversations[conversation_id].messages.append({"role": role, "text": text})

    def recent_messages(self, conversation_id: int, turns: int = 3) -> list[dict]:
        """최근 N턴(고객 메시지 + 사장님 답장 한 쌍 = 1턴)."""
        return list(self._conversations[conversation_id].messages[-turns * 2:])

    # ---------- 판정 ----------
    def add_decision(self, **fields) -> Decision:
        with self._lock:
            decision = Decision(id=self._next_id("decision"), created_at=_now(), **fields)
            self._decisions[decision.id] = decision
        return decision

    def get_decision(self, decision_id: int) -> Decision | None:
        return self._decisions.get(decision_id)

    def list_decisions(self, limit: int = 20) -> list[Decision]:
        """최근 판정부터."""
        return sorted(self._decisions.values(), key=lambda d: d.id, reverse=True)[:limit]

    # ---------- 피드백 ----------
    def add_feedback(self, decision_id: int, action: str, final_text: str | None) -> Feedback:
        with self._lock:
            if decision_id in self._feedback:
                raise FeedbackExistsError(decision_id)
            feedback = Feedback(self._next_id("feedback"), decision_id, action, final_text, _now())
            self._feedback[decision_id] = feedback
        return feedback

    def get_feedback(self, decision_id: int) -> Feedback | None:
        return self._feedback.get(decision_id)

    # ---------- 처리 이력 로그 ----------
    def add_event(
        self, type: str, message: str, *, conversation_id: int | None = None, decision_id: int | None = None, **data
    ) -> Event:
        with self._lock:
            event = Event(self._next_id("event"), _now(), type, message, conversation_id, decision_id, data)
            self._events.append(event)
        return event

    def list_events(self, limit: int = 100, type: str | None = None) -> list[Event]:
        """최근 이벤트부터. type을 주면 그 종류만."""
        events = [e for e in reversed(self._events) if type is None or e.type == type]
        return events[:limit]

    # ---------- 통계 ----------
    def stats(self) -> dict:
        decisions = list(self._decisions.values())
        originals = [d for d in decisions if d.regenerated_from is None]
        llm_decisions = [d for d in decisions if d.source == "llm"]
        total_cost = sum(d.cost_krw for d in decisions)
        return {
            "messages": len(originals),
            "cache_hits": sum(d.source == "cache" for d in originals),
            "llm_calls": len(llm_decisions),
            "regenerations": len(decisions) - len(originals),
            "skipped_by_filter": sum(d.skipped_by_filter for d in originals),
            "feedback": len(self._feedback),
            "total_cost_krw": round(total_cost, 4),
            "avg_llm_cost_krw": round(total_cost / len(llm_decisions), 4) if llm_decisions else None,
        }
