"""고객 화면(/chat)용 API: /api/public/...

사장님 API(/api/...)와 나눠 둔다. 배포할 때 nginx는 /api/public/만 비밀번호 없이 열고, 나머지 /api/는 잠근다.
응답에는 판정 정보(적중 확률·판정 이유·비용 등)를 넣지 않는다. 고객은 메시지만 본다.

대화 토큰: 고객이 대화 번호만 바꿔서 남의 대화를 보지 못하게, 대화를 시작할 때 서명된 토큰을 준다.
토큰 = HMAC(비밀 키, 대화 번호)라서 DB에 저장하지 않는다. 화면은 X-Chat-Token 헤더로 보내고,
실시간 연결(EventSource)은 헤더를 붙일 수 없어서 ?token=으로 보낸다.

고객 로그인 (2026-10-14, accounts.py): 이메일·비밀번호로 로그인하면 로그인 토큰을 준다. 화면은 X-Customer-Token 헤더로 보낸다.
로그인 토큰을 붙여 대화를 시작하면 그 고객의 대화가 되고 "내 문의 기록"(GET /me/conversations)에 나온다.
토큰 없이 시작하면 게스트("게스트 N", N은 게스트 순번): DB에는 남지만(사장님 실시간 보기·비용 기록) 고객 쪽 기록 목록에는 나오지 않는다.
"""

import hashlib
import hmac
from datetime import datetime

from fastapi import APIRouter, Header, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from .accounts import authenticate, make_customer_token, read_customer_token
from .events import SSE_HEADERS, event_stream
from .llm import LLMError
from .pipeline import respond_to_customer
from .profiles import demo_categories, get_suggestions, load_profiles

router = APIRouter(prefix="/api/public", tags=["고객 화면"])


class ShopOut(BaseModel):
    category: str  # 대화를 시작할 때 보내는 값
    name: str  # A식당, C카페 …
    business_hours: str | None
    suggestions: list[str] = []  # 가게를 고르면 보여주는 추천 질문 (shop_catalogs.json)


class LoginIn(BaseModel):
    email: str = Field(min_length=1, max_length=255)
    password: str = Field(min_length=1, max_length=200)


class CustomerOut(BaseModel):
    email: str
    name: str


class LoginOut(BaseModel):
    customer: CustomerOut
    token: str  # 로그인 토큰 (X-Customer-Token 헤더로 보낸다)


class PublicConversationIn(BaseModel):
    category: str = Field(min_length=1)
    customer_name: str | None = Field(default=None, max_length=50)


class PublicConversationOut(BaseModel):
    conversation_id: int
    token: str
    shop: ShopOut


class PublicMessageIn(BaseModel):
    text: str = Field(min_length=1, max_length=1000)


class PublicMessage(BaseModel):
    id: int
    role: str  # customer(고객) | bot(자동 답장) | owner(사장님)
    text: str
    created_at: datetime


class PublicSendOut(BaseModel):
    message: PublicMessage  # 고객이 보낸 메시지
    reply: PublicMessage | None  # 자동 답장 (꺼져 있으면 None, 사장님 답장은 실시간으로 온다)


class MyConversation(BaseModel):
    """내 문의 기록 한 줄. token으로 지난 대화를 그대로 다시 연다."""

    conversation_id: int
    token: str
    shop: ShopOut
    created_at: datetime
    updated_at: datetime  # 마지막 메시지 시각
    last_message: PublicMessage | None


def make_token(secret: str, conversation_id: int) -> str:
    return hmac.new(secret.encode(), f"conversation:{conversation_id}".encode(), hashlib.sha256).hexdigest()[:32]


def _shop(category: str | None) -> dict:
    """업종 → 가게 정보. 프로필에 없는 업종이면 업종 이름을 가게 이름으로."""
    shop = load_profiles().get(category or "", {}).get("shop", {})
    return {
        "category": category or "",
        "name": shop.get("name") or category or "가게",
        "business_hours": shop.get("business_hours"),
        "suggestions": get_suggestions(category) if category else [],
    }


def _shops() -> dict[str, dict]:
    """업종 → 가게 (가게 이름 순: A식당, C카페, …). 시연 가게(메뉴 표가 있는 5곳)만.

    업종 14개는 ML 데이터·모델의 값이라 백엔드·사장님 화면에는 그대로 두고, 고객 화면에만 줄인다 (2026-10-13).
    """
    shops = {category: _shop(category) for category in load_profiles() if category in demo_categories()}
    return dict(sorted(shops.items(), key=lambda item: item[1]["name"]))


def _current_customer(request: Request, token: str | None, *, required: bool):
    """로그인 토큰 → 고객. 토큰이 틀리면 401. 토큰이 없으면 required일 때 401, 아니면 None(게스트)."""
    if not token and not required:
        return None
    customer_id = read_customer_token(request.app.state.token_secret, token)
    customer = request.app.state.store.get_customer(customer_id) if customer_id is not None else None
    if customer is None:
        raise HTTPException(status_code=401, detail="로그인이 필요합니다. 다시 로그인해 주세요")
    return customer


def _check_token(request: Request, conversation_id: int, token: str | None):
    """토큰이 맞으면 대화를 돌려준다. 토큰이 없거나 틀리면 401, 대화가 없으면 404."""
    expected = make_token(request.app.state.token_secret, conversation_id)
    if not token or not hmac.compare_digest(token, expected):
        raise HTTPException(status_code=401, detail="대화 토큰이 없거나 맞지 않습니다")
    conversation = request.app.state.store.get_conversation(conversation_id)
    if conversation is None:
        raise HTTPException(status_code=404, detail="대화를 찾을 수 없습니다")
    return conversation


@router.get("/shops", response_model=list[ShopOut])
def list_shops() -> list[dict]:
    return list(_shops().values())


@router.post("/login", response_model=LoginOut)
def login(request: Request, body: LoginIn) -> dict:
    """이메일·비밀번호 로그인. 없는 이메일과 틀린 비밀번호는 같은 응답 (가입 여부를 알 수 없게)."""
    customer = authenticate(request.app.state.store, body.email, body.password)
    if customer is None:
        raise HTTPException(status_code=401, detail="이메일 또는 비밀번호가 맞지 않습니다")
    return {
        "customer": {"email": customer.email, "name": customer.name},
        "token": make_customer_token(request.app.state.token_secret, customer.id),
    }


@router.get("/me", response_model=CustomerOut)
def me(request: Request, x_customer_token: str | None = Header(default=None)) -> dict:
    """저장해 둔 로그인 토큰이 아직 맞는지 확인 (화면을 다시 열었을 때)."""
    customer = _current_customer(request, x_customer_token, required=True)
    return {"email": customer.email, "name": customer.name}


@router.get("/me/conversations", response_model=list[MyConversation])
def my_conversations(request: Request, x_customer_token: str | None = Header(default=None)) -> list[dict]:
    """내 문의 기록 (최근 것부터). 게스트로 한 대화는 나오지 않는다."""
    customer = _current_customer(request, x_customer_token, required=True)
    secret = request.app.state.token_secret
    return [
        {
            "conversation_id": c["id"],
            "token": make_token(secret, c["id"]),
            "shop": _shop(c["category"]),
            "created_at": c["created_at"],
            "updated_at": c["updated_at"],
            "last_message": c["last_message"],
        }
        for c in request.app.state.store.customer_conversations(customer.id)
    ]


@router.post("/conversations", response_model=PublicConversationOut)
def start_conversation(
    request: Request, body: PublicConversationIn, x_customer_token: str | None = Header(default=None)
) -> dict:
    """가게를 골라 대화 시작. 자동 답장이 켜진 상태로 시작한다 (사장님이 화면에서 끌 수 있다).

    로그인 토큰이 있으면 그 고객의 대화(이름 = 고객 이름), 없으면 게스트("게스트 N", 순번).
    """
    shop = _shops().get(body.category)
    if shop is None:
        raise HTTPException(status_code=422, detail=f"없는 가게(업종)입니다: {body.category}")
    customer = _current_customer(request, x_customer_token, required=False)
    store = request.app.state.store
    if customer is not None:
        name = customer.name
    else:
        name = body.customer_name.strip() if body.customer_name and body.customer_name.strip() else None
    conversation = store.create(
        body.category, name, auto_reply=True,
        customer_id=customer.id if customer else None, name_prefix="게스트",
    )
    store.add_event(
        "conversation",
        f"대화 {conversation.id} 생성 (고객 화면) · {conversation.customer_name} · {shop['name']}",
        conversation_id=conversation.id,
    )
    return {
        "conversation_id": conversation.id,
        "token": make_token(request.app.state.token_secret, conversation.id),
        "shop": shop,
    }


@router.get("/conversations/{conversation_id}/messages", response_model=list[PublicMessage])
def list_messages(
    request: Request,
    conversation_id: int,
    after: int = Query(default=0, ge=0),  # 이 번호보다 뒤의 메시지만 (다시 연결됐을 때 놓친 것)
    x_chat_token: str | None = Header(default=None),
    token: str | None = None,
) -> list[dict]:
    _check_token(request, conversation_id, x_chat_token or token)
    return request.app.state.store.messages_after(conversation_id, after)


@router.post("/conversations/{conversation_id}/messages", response_model=PublicSendOut)
def send_message(
    request: Request, conversation_id: int, body: PublicMessageIn, x_chat_token: str | None = Header(default=None)
) -> dict:
    """고객 메시지 → 판정 → (자동 답장이 켜져 있으면) 답장. 답장은 응답과 실시간 연결 모두로 간다."""
    state = request.app.state
    conversation = _check_token(request, conversation_id, x_chat_token)
    text = body.text.strip()
    if not text:
        raise HTTPException(status_code=422, detail="메시지가 비어 있습니다")
    verifier = state.models.verifier
    if verifier is None:
        raise HTTPException(status_code=503, detail="잠시 후 다시 시도해 주세요")
    try:
        decision, auto_reply = respond_to_customer(
            conversation, text, conversation.category, state.default_threshold(verifier),
            state.store, verifier, state.llm, budget_krw=state.settings.llm_daily_budget_krw,
        )
    except LLMError as e:
        state.store.add_event("error", f"답장 생성 실패 (고객 화면): {e}", conversation_id=conversation_id)
        raise HTTPException(status_code=502, detail="답장을 만들지 못했습니다. 잠시 후 다시 시도해 주세요") from e
    messages = {m["id"]: m for m in state.store.messages_after(conversation_id, decision.message_id - 1)}
    return {
        "message": messages[decision.message_id],
        "reply": messages.get(auto_reply["message_id"]) if auto_reply else None,
    }


@router.get("/conversations/{conversation_id}/stream")
async def stream(request: Request, conversation_id: int, token: str | None = None):
    """실시간 연결 (SSE). 이벤트: message(새 메시지), typing({active}: 답장 작성 중)."""
    # 토큰 확인은 DB를 읽으므로 스레드에서 (이벤트 루프를 막지 않게)
    await run_in_threadpool(_check_token, request, conversation_id, token)
    return StreamingResponse(
        event_stream(request.app.state.hub, request, conversation_id),
        media_type="text/event-stream",
        headers=SSE_HEADERS,
    )
