"""시연 가게 메뉴 표 (shop_catalogs.json): 지시문, 캐시 답장 빈칸 채우기, 배송 없는 가게, 자동 답장 판단."""

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.profiles import (
    auto_sendable,
    catalog_text,
    demo_categories,
    drop_shipping_templates,
    fill_from_catalog,
    get_catalog,
    get_profile,
    mentioned_items,
)
from app.prompts import build_messages
from app.verifier import VerifyResult


def test_demo_shops_have_catalog_and_profile():
    assert demo_categories() == ["음식점", "카페", "식품", "의류", "디지털가전"]
    for category in demo_categories():
        items = get_catalog(category)
        assert items and get_profile(category), category
        assert sum(1 for item in items if item.get("popular")) == 1, category  # 대표 품목은 하나
        for item in items:
            assert item["name"] and isinstance(item["price"], int) and item["status"], (category, item)
    assert get_catalog("가구인테리어") is None


@pytest.mark.parametrize(("category", "text", "names"), [
    ("음식점", "김치찌개랑 계란찜 주세요", ["김치찌개", "계란찜"]),
    ("음식점", "돈까스 맵나요?", ["어린이 돈가스"]),  # 다른 이름(aliases)
    ("카페", "바닐라라떼 달아요?", ["바닐라라떼"]),  # "라떼"(카페라떼)는 "바닐라라떼" 안에 들어 있어 세지 않는다
    ("의류", "청바지 진청 S 있어요?", ["와이드 데님 팬츠"]),
    ("식품", "배송 언제 되나요?", []),
])
def test_mentioned_items(category, text, names):
    assert [item["name"] for item in mentioned_items(category, text)] == names


def test_catalog_text_details_only_mentioned_items():
    text = catalog_text("카페", "딸기라떼 있나요?")
    assert text.startswith("[메뉴·판매 품목]")
    assert "- 딸기라떼 6,000원 · 옵션: 아이스만 · 상태: 계절 한정(12~4월), 지금은 판매하지 않음" in text
    assert "- 아메리카노 4,000원\n" in text  # 안 나온 품목은 이름·가격만
    assert "- 홀케이크(1호) 32,000원 (예약 주문 (2일 전 예약 필수))" in text  # 판매 중이 아니면 상태를 짧게
    assert catalog_text("가구인테리어", "소파") == ""


def test_prompt_has_catalog_and_concrete_rules():
    system = build_messages("음식점", [{"role": "customer", "text": "아이가 먹을 메뉴 있어요?"}], "계란찜은요?", [])[0]["content"]
    assert "[메뉴·판매 품목]" in system and "- 계란찜 4,000원 · 상태: 판매 중 · 특징: 맵지 않음" in system
    assert "있는 정보로 답할 수 있으면" in system and "보통 일정으로 안내한다" in system
    assert "배달은 보통 30~40분" in system  # 가게 정보(음식점 배달 시간)
    assert "[메뉴·판매 품목]" not in build_messages("가구인테리어", [], "소파 있어요?", [])[0]["content"]


@pytest.mark.parametrize(("category", "query", "template", "filled"), [
    ("음식점", "김치찌개 얼마예요?", "{가격}입니다", "9,000원입니다"),
    ("음식점", "인기 메뉴 뭐예요?", "{상품명}이요", "김치찌개요"),
    ("음식점", "어떤 거 있어요", "{상품명}도 있어요", "{상품명}도 있어요"),  # 인기·추천 질문이 아니면 대표 품목을 넣지 않는다
    ("음식점", "제육 하나 계란찜 하나 얼마죠?", "{상품명}에 {상품명}을 추가하시면 총 {가격}이랍니다.",
     "제육볶음에 계란찜을 추가하시면 총 {가격}이랍니다."),  # 품목이 둘이면 가격은 모른다
    ("식품", "사과 무게가 어떻게 돼요?", "{상품명}는 냉장 보관해 주세요", "국내산 사과 3kg은 냉장 보관해 주세요"),  # 3kg → 은
    ("디지털가전", "S1 방수 되나요?", "{상품명}은 방수돼요", "블루투스 스피커 S1은 방수돼요"),  # S1(일) → 은
    ("가구인테리어", "소파 얼마예요?", "{가격}입니다", "{가격}입니다"),  # 메뉴 표 없음
])
def test_fill_from_catalog(category, query, template, filled):
    assert fill_from_catalog(category, query, template) == filled


@pytest.mark.parametrize(("category", "query", "text", "sendable"), [
    ("음식점", "몇 시까지 해요?", "{숫자}시까지 영업해요", False),  # 공통 값 "2"로 채우면 틀린 답 → LLM
    ("음식점", "가격 얼마예요?", "{가격}입니다", False),
    ("식품", "배송 언제 되나요?", "{상품명}는 {날짜}에 발송됩니다.", True),  # 주문 이야기면 "주문하신 상품"이 맞다
    ("식품", "어떤 거 있어요?", "{상품명}도 있어요", False),
    ("가구인테리어", "몇 시까지 해요?", "{숫자}시까지 영업해요", True),  # 메뉴 표 없는 업종은 지금처럼
])
def test_auto_sendable(category, query, text, sendable):
    assert auto_sendable(category, text, query) is sendable


def test_drop_shipping_templates():
    templates = [{"text": "어제 출고되어 배송 중입니다.", "slots": []}, {"text": "네, 포장 가능합니다.", "slots": []}]
    kept, dropped = drop_shipping_templates("음식점", templates)
    assert [t["text"] for t in kept] == ["네, 포장 가능합니다."] and len(dropped) == 1
    assert drop_shipping_templates("식품", templates) == (templates, [])  # 택배 배송하는 가게는 그대로
    assert drop_shipping_templates("꽃집", templates) == (templates, [])  # 가게 정보 없는 업종은 그대로


# ---------- API 흐름 ----------

class FixedVerifier:
    """어떤 문의든 정해 둔 답장 틀로 적중 (다른 업종 캐시가 걸리는 상황을 흉내 낸다)."""

    name, model_version = "fake", "test-1"

    def __init__(self, *texts):
        self.templates = [{"text": t, "slots": []} for t in texts]

    def recommend(self, text, category, threshold):
        return VerifyResult(hit=True, similarity=0.95, hit_prob=0.97, templates=self.templates, reason="accepted")


def _send(settings, category, text, verifier, auto_reply=True):
    app = create_app(settings)
    app.state.models.verifier = verifier
    client = TestClient(app)
    conversation_id = client.post(
        "/api/conversations", json={"category": category, "auto_reply": auto_reply}
    ).json()["conversation_id"]
    return client.post(f"/api/conversations/{conversation_id}/messages", json={"text": text, "category": category}).json()


def test_restaurant_does_not_send_shipping_cache(settings):
    # 실제 사례: A식당 "언제 오나요" → 식품 캐시 153번 택배 답장이 적중 확률 0.97로 나갔다
    verifier = FixedVerifier("주문 건은 어제 저희 측에서 출고되어 배송 중으로 확인됩니다.")
    body = _send(settings, "음식점", "언제 오나요", verifier)
    assert body["source"] == "llm" and body["reason"] == "no_shipping" and body["hit"] is False
    # 식품 가게는 그대로 캐시 답장
    assert _send(settings, "식품", "언제 오나요", verifier)["source"] == "cache"


def test_catalog_fills_cache_reply(settings):
    body = _send(settings, "음식점", "김치찌개 얼마예요?", FixedVerifier("{가격}입니다"))
    assert body["source"] == "cache" and body["auto_reply"]["text"] == "9,000원입니다"


def test_unfilled_fact_slot_goes_to_llm_in_auto_reply(settings):
    body = _send(settings, "음식점", "몇 시까지 하시나요?", FixedVerifier("{숫자}시요"))
    assert body["source"] == "llm" and body["reason"] == "unfilled_slots"


def test_unfilled_slot_is_kept_for_owner_when_auto_reply_off(settings):
    # 사장님이 고르는 방식이면 빈칸을 남긴 채 추천한다 (사장님이 채운다)
    body = _send(settings, "음식점", "몇 시까지 하시나요?", FixedVerifier("{숫자}시요"), auto_reply=False)
    assert body["source"] == "cache" and body["suggestions"][0]["slots"] == ["숫자"]
