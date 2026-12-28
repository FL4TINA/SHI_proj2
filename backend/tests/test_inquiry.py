"""문의 구분 (inquiry.py)과 고객 목록의 inquiry_type·category."""

import pytest
from fastapi.testclient import TestClient

from app.inquiry import classify
from app.main import create_app
from app.verifier import VerifyResult


@pytest.mark.parametrize(
    ("text", "intent", "prob", "kind"),
    [
        # 모델이 확신하면 의도로 (실제 모델·가짜 판정기 의도 이름)
        ("언제 와요?", "배송_날짜_질문", 0.99, "delivery"),
        ("이거 돼요?", "교환|반품|환불_시간_질문", 0.9, "refund"),
        ("얼마예요", "제품_가격_질문", 0.9, "purchase"),
        ("들어와요?", "제품_입고_질문", 0.7, "purchase"),
        ("세탁 돼요?", "제품_방법_질문", 0.9, "question"),
        ("택배 어디로 와요?", "택배사_문의", 0.8, "delivery"),
        ("환불해 주세요", "환불_문의", 0.8, "refund"),
        # 확신이 낮으면 문장의 단어로 (가장 가까운 캐시 의도가 틀렸을 수 있다)
        ("사이즈가 안 맞아서 반품하고 싶어요", "배송_날짜_질문", 0.3, "refund"),
        ("이거 얼마예요?", "배송_날짜_질문", 0.2, "purchase"),
        ("어제 주문했는데 언제 와요?", None, None, "delivery"),
        ("화요일 날 받아볼 수 있겠죠?", None, None, "delivery"),
        ("재입고 언제 되나요?", None, None, "purchase"),  # 입고가 배송보다 먼저
        ("세탁기 돌려도 되나요?", None, None, "question"),
        ("네", None, None, "question"),
    ],
)
def test_classify(text, intent, prob, kind):
    assert classify(text, intent, prob) == kind


class IntentVerifier:
    name, model_version = "fake", "test-1"

    def recommend(self, text, category, threshold):
        intent = "교환|반품|환불_시간_질문" if "반품" in text else "배송_날짜_질문"
        return VerifyResult(hit=False, hit_prob=0.8, cluster={"id": 1, "intent": intent, "rep_question": "?"}, reason="below_threshold")


def test_customer_list_shows_latest_customer_message_type(settings):
    app = create_app(settings)
    app.state.models.verifier = IntentVerifier()
    client = TestClient(app)
    first = client.post("/api/conversations", json={"category": "의류"}).json()["conversation_id"]
    empty = client.post("/api/conversations", json={"category": "식품"}).json()["conversation_id"]

    def send(text, category):
        return client.post(f"/api/conversations/{first}/messages", json={"text": text, "category": category}).json()

    send("언제 배송되나요?", "의류")
    body = send("사이즈가 안 맞아서 반품할게요", "패션")  # 업종을 바꿔서 보냄
    # 사장님 답장은 고객 메시지가 아니라 구분에 영향이 없다
    client.post(f"/api/decisions/{body['decision_id']}/feedback", json={"action": "llm", "final_text": "회수 접수해 드릴게요."})
    client.post(f"/api/decisions/{body['decision_id']}/regenerate")  # 다시 생성도 영향 없음

    items = {c["conversation_id"]: c for c in client.get("/api/conversations").json()}
    assert items[first]["inquiry_type"] == "refund"  # 가장 최근 고객 메시지 기준
    assert items[first]["category"] == "패션"  # 가장 최근 판정의 업종
    assert items[empty]["inquiry_type"] is None and items[empty]["category"] == "식품"
