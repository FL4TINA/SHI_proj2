"""업종별 답장 가이드·가게 정보 (profiles.py, data/category_profiles.json)."""

import pytest
from fastapi.testclient import TestClient

from app.main import CATEGORIES, create_app
from app.profiles import fill_defaults, get_profile, load_profiles
from app.prompts import SLOT_NAMES, build_messages
from app.verifier import VerifyResult


def test_all_categories_have_profiles():
    profiles = load_profiles()
    assert sorted(profiles) == sorted(CATEGORIES)  # 업종 14개와 글자까지 같다
    for name, profile in profiles.items():
        assert profile["guide"]["tone"] and profile["guide"]["rules"], name
        assert set(profile["slot_defaults"]) <= set(SLOT_NAMES), name
        assert set(profile.get("auto_fill", {})) <= set(SLOT_NAMES), name
    # 가게 이름은 A식당·B가구처럼 알파벳 + 이름 (실제 가게로 오해하지 않게), 업종마다 다른 글자
    letters = [profile["shop"]["name"][0] for profile in profiles.values()]
    assert all("A" <= letter <= "N" for letter in letters) and len(set(letters)) == len(CATEGORIES)


def test_prompt_includes_category_profile():
    system = build_messages("식품", [], "언제 와요?", [])[0]["content"]
    assert "[업종 답장 가이드]" in system and "알레르기 문의는 성분표 확인을 권한다" in system
    assert "- 택배사: CJ대한통운" in system and "- 출고 마감: 오후 2시 이전" in system
    assert "가게 정보에 없는 사실은 지어내지 말고" in system
    assert "가게 정보의 보통 일정으로 안내한다" in system  # "언제 오나요"를 "확인 후 안내"로 미루지 않게


def test_hospital_guide_forbids_diagnosis():
    system = build_messages("병원", [], "배가 아파요", [])[0]["content"]
    assert "진단하지 않는다" in system and "119" in system


def test_unknown_category_has_no_profile():
    assert get_profile("꽃집") is None
    system = build_messages("꽃집", [], "언제 와요?", [])[0]["content"]
    assert "[가게 정보]" not in system


@pytest.mark.parametrize(
    ("template", "carrier", "filled"),
    [
        ("{조직}로 발송이 됩니다.", "CJ대한통운", "CJ대한통운으로 발송이 됩니다."),  # 받침 있음 → 으로
        ("{조직}로 발송이 됩니다.", "롯데택배", "롯데택배로 발송이 됩니다."),
        ("{조직}을 이용하여 배송해 드리고 있습니다.", "롯데택배", "롯데택배를 이용하여 배송해 드리고 있습니다."),
        ("반품 접수했고요 {조직} 기사님이 수거하러 가실 거예요.", "CJ대한통운", "반품 접수했고요 CJ대한통운 기사님이 수거하러 가실 거예요."),
        ("{조직} 택배로 발송됩니다.", "롯데택배", "롯데택배로 발송됩니다."),  # "롯데택배 택배로" 방지
        ("{조직}택배로 발송됩니다.", "CJ대한통운", "CJ대한통운으로 발송됩니다."),
        ("{조직} 정품입니다.", "CJ대한통운", "{조직} 정품입니다."),  # 배송 이야기가 아니면 브랜드일 수 있어 그대로
        ("{조직}이용 시 배송 지연", "CJ대한통운", "CJ대한통운이용 시 배송 지연"),  # 조사 뒤가 한글이면 조사로 보지 않는다
    ],
)
def test_fill_carrier(template, carrier, filled):
    assert fill_defaults(template, {"조직": carrier}) == filled


class CarrierVerifier:
    name, model_version = "fake", "test-1"

    def recommend(self, text, category, threshold):
        return VerifyResult(
            hit=True, similarity=0.9, hit_prob=0.99, cluster={"id": 1, "intent": "배송", "rep_question": "택배사 어디예요?"},
            templates=[{"text": "{조직}로 {날짜}에 발송됩니다.", "slots": ["조직", "날짜"]}], policy="all",
        )


def _send(settings, category):
    app = create_app(settings)
    app.state.models.verifier = CarrierVerifier()
    client = TestClient(app)
    conversation_id = client.post("/api/conversations", json={"category": category}).json()["conversation_id"]
    return client.post(f"/api/conversations/{conversation_id}/messages", json={"text": "택배사 어디예요?", "category": category}).json()


def test_cache_reply_fills_carrier(settings):
    body = _send(settings, "식품")
    assert body["suggestions"] == [{"text": "CJ대한통운으로 {날짜}에 발송됩니다.", "slots": ["날짜"]}]  # 남은 빈칸만


def test_store_without_shipping_drops_shipping_reply(settings):
    # 매장형 업종(카페)은 택배 배송이 없어서 "발송" 답장 틀을 쓰지 않고 LLM으로 (2026-10-13, 전에는 빈칸을 남겨 추천)
    body = _send(settings, "카페")
    assert body["source"] == "llm" and body["reason"] == "no_shipping"
