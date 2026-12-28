"""고객 계정: 이메일 로그인, 내 문의 기록, 게스트, 시연 계정 (accounts.py, /api/public/...)."""

import json

import pytest
from fastapi.testclient import TestClient

from app.accounts import (
    DEMO_ACCOUNTS_PATH,
    hash_password,
    make_customer_token,
    read_customer_token,
    seed_demo_accounts,
    verify_password,
)
from app.main import create_app

DEMO = json.loads(DEMO_ACCOUNTS_PATH.read_text(encoding="utf-8"))["accounts"]


@pytest.fixture
def client(settings) -> TestClient:
    app = create_app(settings.model_copy(update={"public_token_secret": "test-secret", "seed_demo_accounts": True}))
    return TestClient(app)


def _login(client, email=DEMO[0]["email"], password=DEMO[0]["password"]):
    return client.post("/api/public/login", json={"email": email, "password": password})


def _auth(token):
    return {"X-Customer-Token": token}


# ---------- 비밀번호·토큰 ----------
def test_password_hash_roundtrip():
    stored = hash_password("demo1234")
    assert stored.startswith("scrypt$") and "demo1234" not in stored
    assert verify_password("demo1234", stored)
    assert not verify_password("demo12345", stored)
    assert hash_password("demo1234") != stored  # salt가 달라서 같은 비밀번호도 해시가 다르다
    assert not verify_password("demo1234", "깨진 값")


def test_customer_token():
    token = make_customer_token("secret", 7)
    assert read_customer_token("secret", token) == 7
    assert read_customer_token("other-secret", token) is None
    assert read_customer_token("secret", "8." + token.split(".")[1]) is None  # 번호만 바꾼 토큰
    assert read_customer_token("secret", "") is None
    assert read_customer_token("secret", "abc") is None


# ---------- 로그인 ----------
def test_login_success_and_me(client):
    response = _login(client)
    assert response.status_code == 200
    body = response.json()
    assert body["customer"] == {"email": DEMO[0]["email"], "name": DEMO[0]["name"]}
    me = client.get("/api/public/me", headers=_auth(body["token"]))
    assert me.status_code == 200 and me.json()["name"] == DEMO[0]["name"]


def test_login_email_is_case_insensitive(client):
    assert _login(client, email="  " + DEMO[0]["email"].upper() + " ").status_code == 200


def test_login_failure_same_message(client):
    wrong_password = _login(client, password="wrong")
    unknown_email = _login(client, email="nobody@tocr.kr")
    assert wrong_password.status_code == unknown_email.status_code == 401
    assert wrong_password.json() == unknown_email.json()  # 가입 여부를 알 수 없게


def test_me_requires_valid_token(client):
    assert client.get("/api/public/me").status_code == 401
    assert client.get("/api/public/me", headers=_auth("1.wrong")).status_code == 401
    assert client.get("/api/public/me/conversations").status_code == 401


# ---------- 내 문의 기록 ----------
def test_demo_history_and_reopen(client):
    token = _login(client).json()["token"]
    history = client.get("/api/public/me/conversations", headers=_auth(token)).json()
    assert len(history) == len(DEMO[0]["conversations"])
    # 최근 대화부터 (days_ago가 작은 것)
    expected = sorted(DEMO[0]["conversations"], key=lambda c: c["days_ago"])
    assert [h["shop"]["category"] for h in history] == [c["category"] for c in expected]
    first = history[0]
    assert first["shop"]["name"] == "A식당"
    assert first["last_message"]["text"] == expected[0]["messages"][-1]["text"]
    # 받은 대화 토큰으로 지난 대화를 그대로 다시 연다
    messages = client.get(
        f"/api/public/conversations/{first['conversation_id']}/messages", headers={"X-Chat-Token": first["token"]}
    ).json()
    assert [(m["role"], m["text"]) for m in messages] == [(m["role"], m["text"]) for m in expected[0]["messages"]]


def test_logged_in_conversation_is_linked(client):
    login = _login(client).json()
    start = client.post("/api/public/conversations", json={"category": "카페"}, headers=_auth(login["token"]))
    assert start.status_code == 200
    chat = start.json()
    history = client.get("/api/public/me/conversations", headers=_auth(login["token"])).json()
    assert history[0]["conversation_id"] == chat["conversation_id"]  # 새 대화가 맨 위
    # 사장님 화면 고객 목록에는 고객 이름과 이메일(회원)로
    summary = next(c for c in client.get("/api/conversations").json() if c["conversation_id"] == chat["conversation_id"])
    assert summary["customer_name"] == DEMO[0]["name"]
    assert summary["customer_email"] == DEMO[0]["email"]


def test_guest_conversation_not_in_any_history(client):
    chat = client.post("/api/public/conversations", json={"category": "카페"}).json()
    summary = next(c for c in client.get("/api/conversations").json() if c["conversation_id"] == chat["conversation_id"])
    assert summary["customer_name"].startswith("게스트 ")  # DB에는 남는다
    assert summary["customer_email"] is None  # 사장님 화면에서 [게스트]로 보인다
    for account in DEMO:
        token = _login(client, account["email"], account["password"]).json()["token"]
        ids = [h["conversation_id"] for h in client.get("/api/public/me/conversations", headers=_auth(token)).json()]
        assert chat["conversation_id"] not in ids


def test_guest_numbers_skip_member_conversations(client):
    # 게스트 번호는 대화 번호가 아니라 게스트 순번: 사이에 회원 대화가 끼어도 건너뛰지 않는다
    token = _login(client).json()["token"]
    names = []
    for headers in ({}, _auth(token), {}):
        chat = client.post("/api/public/conversations", json={"category": "카페"}, headers=headers).json()
        names.append(next(
            c["customer_name"] for c in client.get("/api/conversations").json()
            if c["conversation_id"] == chat["conversation_id"]
        ))
    assert names == ["게스트 1", DEMO[0]["name"], "게스트 2"]


def test_owner_created_conversation_has_no_email(client):
    # 사장님 화면에서 만든 시연 대화도 연결된 고객이 없어서 게스트로 보인다 (이름은 "고객 {id}")
    created = client.post("/api/conversations", json={"category": "카페"}).json()
    summary = next(c for c in client.get("/api/conversations").json() if c["conversation_id"] == created["conversation_id"])
    assert summary["customer_email"] is None and summary["customer_name"].startswith("고객 ")


def test_history_only_shows_own_conversations(client):
    token_1 = _login(client, DEMO[0]["email"], DEMO[0]["password"]).json()["token"]
    token_2 = _login(client, DEMO[1]["email"], DEMO[1]["password"]).json()["token"]
    ids_1 = {h["conversation_id"] for h in client.get("/api/public/me/conversations", headers=_auth(token_1)).json()}
    ids_2 = {h["conversation_id"] for h in client.get("/api/public/me/conversations", headers=_auth(token_2)).json()}
    assert ids_1 and ids_2 and not ids_1 & ids_2


def test_start_with_bad_customer_token_is_rejected(client):
    response = client.post("/api/public/conversations", json={"category": "카페"}, headers=_auth("1.wrong"))
    assert response.status_code == 401


# ---------- 시연 계정 넣기 ----------
def test_seed_is_idempotent(client):
    store = client.app.state.store
    before = len(client.get("/api/conversations").json())
    assert seed_demo_accounts(store) == []  # 서버가 켜질 때 이미 넣었으므로 다시 넣지 않는다
    assert len(client.get("/api/conversations").json()) == before
    assert before == sum(len(a["conversations"]) for a in DEMO)


def test_seed_disabled_in_default_test_settings(settings):
    app = create_app(settings)
    assert TestClient(app).get("/api/conversations").json() == []
