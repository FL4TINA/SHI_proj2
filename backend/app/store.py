"""저장소 (PostgreSQL). 테이블 정의는 db.py.

메서드 이름·인자·반환 형식은 메모리 저장소 시절과 같다 (pipeline.py, main.py가 이 모양에 의존한다).
반환값은 DB 행이 아니라 아래 dataclass로 바꿔서 돌려준다. 세션이 닫힌 뒤에도 안전하게 쓰기 위해서다.
"""

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from sqlalchemy import Engine, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker

from .db import ConversationRow, CustomerRow, DecisionRow, EventRow, FeedbackRow, MessageRow
from .inquiry import classify

KST = timezone(timedelta(hours=9))  # 하루 비용 한도의 "오늘"은 한국 시간 0시부터


@dataclass
class Conversation:
    id: int
    customer_name: str
    category: str | None
    created_at: datetime
    auto_reply: bool = True  # 자동 답장 켜짐
    customer_id: int | None = None  # 로그인한 고객. None이면 게스트(또는 사장님 화면에서 만든 대화)


@dataclass
class Customer:
    """고객 계정 (고객 화면 이메일 로그인, accounts.py)."""

    id: int
    email: str
    name: str
    password_hash: str
    created_at: datetime


@dataclass
class ConversationSummary:
    """고객 목록 한 줄."""

    id: int
    customer_name: str
    category: str | None
    created_at: datetime
    updated_at: datetime  # 마지막 메시지 시각 (메시지가 없으면 대화를 만든 시각)
    last_message: dict | None  # {role, text, created_at}
    waiting: bool  # 마지막 메시지가 고객 메시지 = 사장님이 아직 답하지 않음
    inquiry_type: str | None = None  # 가장 최근 고객 메시지의 문의 구분 (inquiry.TYPES). 고객 메시지가 없으면 None
    auto_reply: bool = True  # 자동 답장 켜짐
    customer_email: str | None = None  # 로그인한 고객(회원)의 이메일. None이면 게스트(사장님 화면에서 만든 시연 대화 포함)


@dataclass
class Decision:
    """메시지 한 건에 대한 판정과 답장 추천 (decisions 테이블 한 줄)."""

    id: int
    conversation_id: int
    message_id: int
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
    reason: str | None = None  # 판정 이유 (pipeline.REASONS). 이전 기록은 None


@dataclass
class Feedback:
    id: int
    decision_id: int
    action: str  # template_1 | template_2 | llm | edited | reject | auto(자동 답장)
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


class FeedbackExistsError(Exception):
    """이미 피드백을 받은 판정에 다시 보낸 경우."""


def _to_decision(row: DecisionRow) -> Decision:
    return Decision(
        id=row.id,
        conversation_id=row.conversation_id,
        message_id=row.message_id,
        created_at=row.created_at,
        text=row.message.text,
        category=row.category,
        history=row.history,
        threshold=row.threshold,
        verifier=row.verifier,
        model_version=row.model_version,
        skipped_by_filter=row.skipped_by_filter,
        hit=row.hit,
        similarity=row.similarity,
        hit_prob=row.hit_prob,
        cluster=row.cluster,
        reference_templates=row.reference_templates,
        source=row.source,
        suggestions=row.suggestions,
        llm_model=row.llm_model,
        input_tokens=row.input_tokens,
        output_tokens=row.output_tokens,
        cost_krw=row.cost_krw,
        latency_ms=row.latency_ms,
        regenerated_from=row.regenerated_from,
        reason=row.reason,
    )


def _to_conversation(row: ConversationRow) -> Conversation:
    return Conversation(row.id, row.customer_name, row.category, row.created_at, row.auto_reply, row.customer_id)


def _to_customer(row: CustomerRow) -> Customer:
    return Customer(row.id, row.email, row.name, row.password_hash, row.created_at)


def _message_dict(row: MessageRow) -> dict:
    return {"id": row.id, "role": row.role, "text": row.text, "created_at": row.created_at}


def _to_feedback(row: FeedbackRow) -> Feedback:
    return Feedback(row.id, row.decision_id, row.action, row.final_text, row.created_at)


def _to_event(row: EventRow) -> Event:
    return Event(row.id, row.created_at, row.type, row.message, row.conversation_id, row.decision_id, row.data)


class ConversationStore:
    def __init__(self, engine: Engine, hub=None):
        # expire_on_commit=False: 커밋 뒤에도 행의 값(id 등)을 다시 읽지 않고 쓸 수 있게
        self._session = sessionmaker(engine, expire_on_commit=False)
        # 실시간 이벤트 전달 (events.EventHub). 저장이 끝난(커밋된) 뒤에 알린다. None이면 알리지 않는다
        self.hub = hub

    def _begin(self):
        """with 블록이 끝나면 커밋, 에러가 나면 되돌린다."""
        return self._session.begin()

    def _publish(self, type: str, conversation_id: int, data: dict, *, public: bool = False) -> None:
        if self.hub is not None:
            self.hub.publish(type, conversation_id, data, public=public)

    def publish_typing(self, conversation_id: int, active: bool) -> None:
        """"답장 작성 중…" 표시 켜기·끄기 (고객 화면·사장님 화면). 저장하지 않는다."""
        self._publish("typing", conversation_id, {"active": active}, public=True)

    def _publish_conversation(self, conversation: Conversation, change: str) -> None:
        """사장님 화면용: 새 대화(created) 또는 자동 답장 변경(auto_reply)."""
        self._publish("conversation", conversation.id, {
            "change": change,
            "customer_name": conversation.customer_name,
            "category": conversation.category,
            "auto_reply": conversation.auto_reply,
        })

    # ---------- 대화 ----------
    def create(
        self,
        category: str | None = None,
        customer_name: str | None = None,
        auto_reply: bool = True,
        *,
        customer_id: int | None = None,
        name_prefix: str = "고객",
    ) -> Conversation:
        """대화 만들기. 이름을 주지 않으면 "{name_prefix} {순번}" (사장님 화면 "고객 3", 고객 화면 게스트 "게스트 9").

        순번은 같은 접두어 이름 중 가장 큰 번호 + 1이다. 대화 번호(id)를 쓰면 회원 대화가 끼었을 때
        게스트 8 다음이 게스트 10이 되어서 바꿨다 (2026-10-14). 동시에 시작하면 같은 번호가 날 수 있다 (이름 표시만 겹침).
        """
        with self._begin() as s:
            if not customer_name:
                customer_name = f"{name_prefix} {self._next_name_number(s, name_prefix)}"
            row = ConversationRow(
                category=category, customer_name=customer_name, auto_reply=auto_reply, customer_id=customer_id
            )
            s.add(row)
            s.flush()  # 여기서 id가 정해진다
            conversation = _to_conversation(row)
        self._publish_conversation(conversation, "created")
        return conversation

    @staticmethod
    def _next_name_number(s, prefix: str) -> int:
        """"{prefix} N" 이름 중 가장 큰 N + 1 (없으면 1). 직접 입력한 이름("고객 김씨" 등)은 건너뛴다."""
        names = s.scalars(select(ConversationRow.customer_name).where(ConversationRow.customer_name.like(f"{prefix} %")))
        numbers = [int(suffix) for name in names if (suffix := name[len(prefix) + 1:]).isdigit()]
        return max(numbers, default=0) + 1

    def set_auto_reply(self, conversation_id: int, enabled: bool) -> Conversation | None:
        """자동 답장 켜기·끄기. 대화가 없으면 None."""
        with self._begin() as s:
            row = s.get(ConversationRow, conversation_id)
            if row is None:
                return None
            row.auto_reply = enabled
            conversation = _to_conversation(row)
        self._publish_conversation(conversation, "auto_reply")
        return conversation

    def exists(self, conversation_id: int) -> bool:
        with self._session() as s:
            return s.get(ConversationRow, conversation_id) is not None

    def get_conversation(self, conversation_id: int) -> Conversation | None:
        with self._session() as s:
            row = s.get(ConversationRow, conversation_id)
            return _to_conversation(row) if row else None

    def list_conversations(self, limit: int = 100) -> list[ConversationSummary]:
        """고객 목록. 최근에 메시지가 오간 대화부터."""
        # 대화마다 가장 마지막 메시지 id를 구해서, 그 메시지를 대화와 함께 가져온다
        last = (
            select(MessageRow.conversation_id, func.max(MessageRow.id).label("message_id"))
            .group_by(MessageRow.conversation_id)
            .subquery()
        )
        query = (
            select(ConversationRow, MessageRow, CustomerRow.email)
            .outerjoin(last, last.c.conversation_id == ConversationRow.id)
            .outerjoin(MessageRow, MessageRow.id == last.c.message_id)
            .outerjoin(CustomerRow, CustomerRow.id == ConversationRow.customer_id)
        )
        # 대화마다 가장 최근 고객 메시지와 그 판정 (다시 생성한 판정은 빼고 원래 판정)
        last_customer = (
            select(MessageRow.conversation_id, func.max(MessageRow.id).label("message_id"))
            .where(MessageRow.role == "customer")
            .group_by(MessageRow.conversation_id)
            .subquery()
        )
        latest_query = (
            select(last_customer.c.conversation_id, MessageRow.text, DecisionRow)
            .join(MessageRow, MessageRow.id == last_customer.c.message_id)
            .outerjoin(DecisionRow, (DecisionRow.message_id == MessageRow.id) & DecisionRow.regenerated_from.is_(None))
        )
        with self._session() as s:
            rows = s.execute(query).all()
            latest = {conversation_id: (text, decision) for conversation_id, text, decision in s.execute(latest_query).all()}
        summaries = []
        for conversation, message, email in rows:
            text, decision = latest.get(conversation.id, (None, None))
            summaries.append(ConversationSummary(
                id=conversation.id,
                customer_name=conversation.customer_name,
                # 업종은 가장 최근 판정의 업종 (대화 중에 업종을 바꿀 수 있어서). 판정이 없으면 대화를 만들 때의 업종
                category=decision.category if decision else conversation.category,
                created_at=conversation.created_at,
                updated_at=message.created_at if message else conversation.created_at,
                last_message=_message_dict(message) if message else None,
                waiting=bool(message and message.role == "customer"),
                inquiry_type=None if text is None else classify(
                    text, (decision.cluster or {}).get("intent") if decision else None, decision.hit_prob if decision else None
                ),
                auto_reply=conversation.auto_reply,
                customer_email=email,
            ))
        summaries.sort(key=lambda c: (c.updated_at, c.id), reverse=True)
        return summaries[:limit]

    def all_messages(self, conversation_id: int) -> list[dict]:
        """대화의 메시지 전체, 오래된 것부터 ({id, role, text, created_at})."""
        with self._session() as s:
            rows = s.scalars(
                select(MessageRow).where(MessageRow.conversation_id == conversation_id).order_by(MessageRow.id)
            ).all()
        return [_message_dict(r) for r in rows]

    def pending_decision(self, conversation_id: int) -> Decision | None:
        """아직 처리하지 않은 답장 추천.

        마지막 메시지가 고객 메시지이고, 그 메시지의 가장 최근 판정("다른 답장"이면 새 판정)에 피드백이 없을 때만 돌려준다.
        """
        with self._session() as s:
            last_message = s.scalar(
                select(MessageRow).where(MessageRow.conversation_id == conversation_id).order_by(MessageRow.id.desc())
            )
            if last_message is None or last_message.role != "customer":
                return None
            decision = s.scalar(
                select(DecisionRow).where(DecisionRow.message_id == last_message.id).order_by(DecisionRow.id.desc())
            )
            if decision is None:
                return None
            has_feedback = s.scalar(select(FeedbackRow.id).where(FeedbackRow.decision_id == decision.id))
            return None if has_feedback else _to_decision(decision)

    def add_message(self, conversation_id: int, role: str, text: str) -> int:
        """메시지 저장. 고객 화면·사장님 화면에 실시간으로 알린다 (고객 메시지, 자동 답장, 사장님 답장 모두 여기를 지난다)."""
        with self._begin() as s:
            row = MessageRow(conversation_id=conversation_id, role=role, text=text)
            s.add(row)
            s.flush()
            message = _message_dict(row)
        self._publish("message", conversation_id, message, public=True)
        return message["id"]

    def messages_after(self, conversation_id: int, after_id: int = 0) -> list[dict]:
        """after_id보다 뒤의 메시지 (다시 연결된 화면이 놓친 것만 받을 때)."""
        with self._session() as s:
            rows = s.scalars(
                select(MessageRow)
                .where(MessageRow.conversation_id == conversation_id, MessageRow.id > after_id)
                .order_by(MessageRow.id)
            ).all()
        return [_message_dict(r) for r in rows]

    def recent_messages(self, conversation_id: int, turns: int = 3) -> list[dict]:
        """최근 N턴(고객 메시지 + 사장님 답장 한 쌍 = 1턴), 오래된 것부터."""
        with self._session() as s:
            rows = s.scalars(
                select(MessageRow)
                .where(MessageRow.conversation_id == conversation_id)
                .order_by(MessageRow.id.desc())
                .limit(turns * 2)
            ).all()
        return [{"role": r.role, "text": r.text} for r in reversed(rows)]

    # ---------- 고객 계정 (고객 화면 로그인) ----------
    def create_customer(self, email: str, name: str, password_hash: str) -> Customer:
        """email은 accounts.normalize_email로 다듬은 값을 준다."""
        with self._begin() as s:
            row = CustomerRow(email=email, name=name, password_hash=password_hash)
            s.add(row)
            s.flush()
            return _to_customer(row)

    def get_customer(self, customer_id: int) -> Customer | None:
        with self._session() as s:
            row = s.get(CustomerRow, customer_id)
            return _to_customer(row) if row else None

    def find_customer(self, email: str) -> Customer | None:
        with self._session() as s:
            row = s.scalar(select(CustomerRow).where(CustomerRow.email == email))
            return _to_customer(row) if row else None

    def customer_conversations(self, customer_id: int) -> list[dict]:
        """고객의 "내 문의 기록". 최근에 메시지가 오간 대화부터.

        [{id, category, created_at, updated_at, last_message({id, role, text, created_at} 또는 None)}]
        """
        last = (
            select(MessageRow.conversation_id, func.max(MessageRow.id).label("message_id"))
            .group_by(MessageRow.conversation_id)
            .subquery()
        )
        query = (
            select(ConversationRow, MessageRow)
            .where(ConversationRow.customer_id == customer_id)
            .outerjoin(last, last.c.conversation_id == ConversationRow.id)
            .outerjoin(MessageRow, MessageRow.id == last.c.message_id)
        )
        with self._session() as s:
            rows = s.execute(query).all()
        items = [
            {
                "id": conversation.id,
                "category": conversation.category,
                "created_at": conversation.created_at,
                "updated_at": message.created_at if message else conversation.created_at,
                "last_message": _message_dict(message) if message else None,
            }
            for conversation, message in rows
        ]
        items.sort(key=lambda c: (c["updated_at"], c["id"]), reverse=True)
        return items

    def import_conversation(
        self, *, customer_id: int, customer_name: str, category: str, messages: list[dict], started_at: datetime
    ) -> int:
        """지난 대화를 한 번에 넣는다 (시연 계정용, accounts.seed_demo_accounts).

        messages: [{role, text}]. 1분 간격으로 시각을 매긴다. 판정·LLM 호출 없이 메시지만 넣고, 실시간으로 알리지 않는다.
        """
        with self._begin() as s:
            row = ConversationRow(
                category=category, customer_name=customer_name, customer_id=customer_id, created_at=started_at
            )
            s.add(row)
            s.flush()
            for i, message in enumerate(messages):
                s.add(MessageRow(
                    conversation_id=row.id,
                    role=message["role"],
                    text=message["text"],
                    created_at=started_at + timedelta(minutes=i),
                ))
            return row.id

    # ---------- 판정 ----------
    def add_decision(self, *, text: str, **fields) -> Decision:
        # text는 messages 테이블에 이미 있으므로 따로 저장하지 않는다 (message_id로 찾아온다)
        with self._begin() as s:
            row = DecisionRow(**fields)
            s.add(row)
            s.flush()
            s.refresh(row)
            decision = _to_decision(row)
        # 사장님 화면용: 새 답장 추천이 생김 (자동 답장이 꺼진 대화는 추천 카드를 다시 불러온다)
        self._publish("decision", decision.conversation_id, {"decision_id": decision.id, "source": decision.source})
        return decision

    def get_decision(self, decision_id: int) -> Decision | None:
        with self._session() as s:
            row = s.get(DecisionRow, decision_id)
            return _to_decision(row) if row else None

    def list_decisions(self, limit: int = 20) -> list[Decision]:
        """최근 판정부터."""
        with self._session() as s:
            rows = s.scalars(select(DecisionRow).order_by(DecisionRow.id.desc()).limit(limit)).all()
            return [_to_decision(r) for r in rows]

    # ---------- 피드백 ----------
    def add_feedback(self, decision_id: int, action: str, final_text: str | None) -> Feedback:
        try:
            with self._begin() as s:
                row = FeedbackRow(decision_id=decision_id, action=action, final_text=final_text)
                s.add(row)
                s.flush()
                return _to_feedback(row)
        except IntegrityError as e:  # decision_id unique 위반 = 이미 피드백이 있음
            raise FeedbackExistsError(decision_id) from e

    def get_feedback(self, decision_id: int) -> Feedback | None:
        with self._session() as s:
            row = s.scalar(select(FeedbackRow).where(FeedbackRow.decision_id == decision_id))
            return _to_feedback(row) if row else None

    # ---------- 처리 이력 로그 ----------
    def add_event(
        self, type: str, message: str, *, conversation_id: int | None = None, decision_id: int | None = None, **data
    ) -> Event:
        with self._begin() as s:
            row = EventRow(
                type=type, message=message, conversation_id=conversation_id, decision_id=decision_id, data=data
            )
            s.add(row)
            s.flush()
            return _to_event(row)

    def list_events(self, limit: int = 100, type: str | None = None) -> list[Event]:
        """최근 이벤트부터. type을 주면 그 종류만."""
        query = select(EventRow).order_by(EventRow.id.desc()).limit(limit)
        if type is not None:
            query = query.where(EventRow.type == type)
        with self._session() as s:
            return [_to_event(r) for r in s.scalars(query).all()]

    # ---------- 통계 ----------
    def today_llm_cost(self) -> float:
        """오늘(한국 시간 0시부터) 실제 LLM 호출 비용 합계(원). 하루 한도 확인용."""
        start = datetime.now(KST).replace(hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc)
        with self._session() as s:
            return s.scalar(
                select(func.coalesce(func.sum(DecisionRow.cost_krw), 0.0)).where(
                    DecisionRow.source == "llm", DecisionRow.created_at >= start
                )
            )

    def stats(self) -> dict:
        original = DecisionRow.regenerated_from.is_(None)
        with self._session() as s:
            decisions = s.scalar(select(func.count(DecisionRow.id)))
            messages = s.scalar(select(func.count(DecisionRow.id)).where(original))
            cache_hits = s.scalar(select(func.count(DecisionRow.id)).where(original, DecisionRow.source == "cache"))
            skipped = s.scalar(select(func.count(DecisionRow.id)).where(original, DecisionRow.skipped_by_filter))
            llm_calls = s.scalar(select(func.count(DecisionRow.id)).where(DecisionRow.source == "llm"))
            total_cost = s.scalar(select(func.coalesce(func.sum(DecisionRow.cost_krw), 0.0)))
            feedback = s.scalar(select(func.count(FeedbackRow.id)))
        avg_llm_cost = total_cost / llm_calls if llm_calls else None
        # 절감 추정: 캐시가 없었다면 적중한 메시지도 LLM을 불렀을 것이고, 그 비용은 LLM 호출 평균과 같다고 본다.
        # LLM 호출이 아직 없으면 평균을 알 수 없어 세 값 모두 None
        if avg_llm_cost is None:
            savings = without_cache = savings_rate = None
        else:
            savings = cache_hits * avg_llm_cost
            without_cache = total_cost + savings
            savings_rate = savings / without_cache if without_cache else 0.0
        return {
            "messages": messages,
            "cache_hits": cache_hits,
            "llm_calls": llm_calls,
            "regenerations": decisions - messages,
            "skipped_by_filter": skipped,
            "feedback": feedback,
            "total_cost_krw": round(total_cost, 4),
            "avg_llm_cost_krw": round(avg_llm_cost, 4) if avg_llm_cost is not None else None,
            "savings_rate": round(savings_rate, 4) if savings_rate is not None else None,
            "estimated_cost_without_cache_krw": round(without_cache, 4) if without_cache is not None else None,
            "estimated_savings_krw": round(savings, 4) if savings is not None else None,
            "today_llm_cost_krw": round(self.today_llm_cost(), 4),
        }
