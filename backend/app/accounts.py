"""고객 계정: 비밀번호 해시, 로그인 토큰, 시연 계정 넣기 (고객 화면 이메일 로그인, 2026-10-14).

비밀번호: Python 기본 hashlib.scrypt + 무작위 salt로 해시해서 저장한다 (평문 저장 안 함, 라이브러리 추가 없음).
저장 형식: "scrypt$n$r$p$salt(hex)$hash(hex)". 나중에 강도를 올려도 예전 해시를 그대로 확인할 수 있게 값을 함께 둔다.

로그인 토큰: "{고객 번호}.{HMAC(비밀 키, customer:{고객 번호})}". 대화 토큰(public.make_token)과 같은 방식이라 DB에 저장하지 않는다.
만료가 없어서 로그아웃은 브라우저에서 토큰을 지우는 것이다 (시연 범위. 만료·비밀번호 찾기·회원가입은 확장할 때).
"""

import hashlib
import hmac
import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy.exc import IntegrityError

DEMO_ACCOUNTS_PATH = Path(__file__).resolve().parents[1] / "data" / "demo_accounts.json"

_SCRYPT_N, _SCRYPT_R, _SCRYPT_P = 2**14, 8, 1  # 메모리 약 16MB, 한 번에 수십 ms


def normalize_email(email: str) -> str:
    return email.strip().lower()


def hash_password(password: str) -> str:
    salt = os.urandom(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=_SCRYPT_N, r=_SCRYPT_R, p=_SCRYPT_P, dklen=32)
    return f"scrypt${_SCRYPT_N}${_SCRYPT_R}${_SCRYPT_P}${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        algorithm, n, r, p, salt, expected = stored.split("$")
        if algorithm != "scrypt":
            return False
        digest = hashlib.scrypt(
            password.encode(), salt=bytes.fromhex(salt), n=int(n), r=int(r), p=int(p), dklen=len(expected) // 2
        )
    except ValueError:
        return False
    return hmac.compare_digest(digest.hex(), expected)


# 없는 이메일에도 해시 계산을 한 번 해서, 응답 시간으로 가입 여부를 알 수 없게 한다
_DUMMY_HASH = hash_password("dummy-password")


def authenticate(store, email: str, password: str):
    """이메일·비밀번호가 맞으면 고객(store.Customer), 아니면 None."""
    customer = store.find_customer(normalize_email(email))
    if customer is None:
        verify_password(password, _DUMMY_HASH)
        return None
    return customer if verify_password(password, customer.password_hash) else None


def _sign(secret: str, customer_id: int) -> str:
    return hmac.new(secret.encode(), f"customer:{customer_id}".encode(), hashlib.sha256).hexdigest()[:32]


def make_customer_token(secret: str, customer_id: int) -> str:
    return f"{customer_id}.{_sign(secret, customer_id)}"


def read_customer_token(secret: str, token: str | None) -> int | None:
    """토큰이 맞으면 고객 번호, 없거나 틀리면 None."""
    if not token:
        return None
    customer_id, _, signature = token.partition(".")
    if not customer_id.isdigit() or not hmac.compare_digest(signature, _sign(secret, int(customer_id))):
        return None
    return int(customer_id)


def seed_demo_accounts(store, path: Path = DEMO_ACCOUNTS_PATH) -> list[str]:
    """시연 계정과 지난 대화를 넣는다. 이미 있는 이메일은 건너뛴다 (서버를 여러 번 켜도 중복 없음).

    지난 대화는 메시지만 넣는다 (판정·LLM 호출·비용 기록 없음). 넣은 이메일 목록을 돌려준다.
    """
    data = json.loads(path.read_text(encoding="utf-8"))
    now = datetime.now(timezone.utc)
    added = []
    for account in data["accounts"]:
        email = normalize_email(account["email"])
        if store.find_customer(email) is not None:
            continue
        try:
            customer = store.create_customer(email, account["name"], hash_password(account["password"]))
        except IntegrityError:  # 서버 두 개가 동시에 켜져서 다른 쪽이 먼저 넣은 경우
            continue
        for conversation in account.get("conversations", []):
            store.import_conversation(
                customer_id=customer.id,
                customer_name=customer.name,
                category=conversation["category"],
                messages=conversation["messages"],
                started_at=now - timedelta(days=conversation["days_ago"], hours=conversation.get("hours_ago", 0)),
            )
        added.append(email)
    return added
