"""가짜 판정기(MODEL_SOURCE=mock), 같은 답장 합치기, 시뮬레이션·예시 API 테스트."""

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.pipeline import unique_templates
from app.verifier import MockVerifier, VerifyResult
from tests.test_decisions import CountingLLM

THRESHOLD = 0.8175606002894978


@pytest.fixture
def mock_client(settings) -> TestClient:
    return TestClient(create_app(settings.model_copy(update={"model_source": "mock"})))


def _send(client, text, category="식품") -> dict:
    conversation_id = client.post("/api/conversations", json={"category": category}).json()["conversation_id"]
    response = client.post(f"/api/conversations/{conversation_id}/messages", json={"text": text, "category": category})
    assert response.status_code == 200
    return response.json()


# ---------- 가짜 판정기 ----------


def test_same_question_hits():
    result = MockVerifier().recommend("금일 출고되나요?", "식품", THRESHOLD)
    assert result.hit is True
    assert result.similarity == 1.0
    assert result.policy == "all"
    assert result.cluster == {"id": 0, "intent": "배송_출고_문의", "rep_question": "금일 출고되나요?"}
    assert [t["slots"] for t in result.templates] == [["날짜"], ["상품명", "날짜"]]


def test_different_day_misses():
    """글자로는 거의 같지만(유사도 0.95) 시점 단어가 달라서 확률이 깎인다."""
    result = MockVerifier().recommend("금요일 출고되나요?", "식품", THRESHOLD)
    assert result.similarity > 0.9
    assert result.hit_prob < THRESHOLD
    assert result.hit is False
    # 미적중이어도 가장 가까운 캐시와 답장 틀을 돌려준다 (LLM 참고용)
    assert result.cluster["id"] == 0
    assert len(result.templates) == 2


def test_unrelated_question_still_has_nearest_cache():
    result = MockVerifier().recommend("사장님 MBTI가 뭐예요?", "기타", THRESHOLD)
    assert result.hit is False
    assert result.similarity is not None and result.hit_prob is not None
    assert result.cluster is not None


def test_threshold_changes_result():
    """설정 화면·슬라이더로 기준값을 바꾸면 결과가 바뀐다."""
    verifier = MockVerifier()
    assert verifier.recommend("금일 출고 되나요", "식품", THRESHOLD).hit is True  # 확률 약 0.89
    assert verifier.recommend("금일 출고 되나요", "식품", 0.95).hit is False


def test_same_input_same_result():
    verifier = MockVerifier()
    assert verifier.recommend("환불 되나요?", "패션", THRESHOLD) == verifier.recommend("환불 되나요?", "패션", THRESHOLD)


def test_number_slot_and_single_template():
    verifier = MockVerifier()
    assert verifier.recommend("몇 개 들어 있나요?", "식품", THRESHOLD).templates[0]["slots"] == ["숫자"]
    single = verifier.recommend("복용 방법 알려주세요", "건강", THRESHOLD)  # 두 번째 답장이 빈 캐시
    assert [t["text"] for t in single.templates] == ["{상품명}은 하루 {숫자}회, 식후에 드시면 됩니다."]


# ---------- 서비스 흐름 (MODEL_SOURCE=mock) ----------


def test_cache_hit_skips_llm_and_costs_nothing(mock_client):
    spy = CountingLLM(mock_client.app.state.llm)
    mock_client.app.state.llm = spy
    body = _send(mock_client, "금일 출고되나요?")
    assert body["source"] == "cache" and body["hit"] is True
    assert body["cost_krw"] == 0 and body["input_tokens"] == 0
    assert len(body["suggestions"]) == 2
    assert spy.calls == 0


def test_cache_miss_goes_to_llm(mock_client):
    body = _send(mock_client, "금요일 출고되나요?")
    assert body["source"] == "llm" and body["hit"] is False
    assert body["similarity"] > 0.9  # 유사도·확률은 미적중이어도 보인다
    assert body["cluster"]["id"] == 0


def test_duplicate_templates_are_shown_once(mock_client):
    body = _send(mock_client, "샘플 받을 수 있나요?", "뷰티")  # 두 답장이 같은 캐시
    assert body["source"] == "cache"
    assert [s["text"] for s in body["suggestions"]] == ["네, 주문하시면 샘플을 함께 보내드립니다."]
    # 답장이 1개뿐이면 "캐시 답장 2" 버튼은 받지 않는다
    response = mock_client.post(
        f"/api/decisions/{body['decision_id']}/feedback", json={"action": "template_2", "final_text": "네"}
    )
    assert response.status_code == 422


def test_hit_without_templates_goes_to_llm(settings):
    class EmptyHitVerifier:
        name, model_version = "fake", "test-1"

        def recommend(self, text, category, threshold):
            return VerifyResult(hit=True, similarity=1.0, hit_prob=1.0, templates=[{"text": " ", "slots": []}])

    app = create_app(settings)
    app.state.models.verifier = EmptyHitVerifier()
    body = _send(TestClient(app), "금일 출고되나요?")
    assert body["source"] == "llm" and body["hit"] is False


def test_unique_templates_keeps_order():
    templates = [{"text": "A"}, {"text": "B"}, {"text": "A "}, {"text": ""}, {"text": "C"}]
    assert [t["text"] for t in unique_templates(templates)] == ["A", "B", "C"]


# ---------- 시뮬레이션·예시 API ----------


def test_simulation_curve(client):
    body = client.get("/api/simulation").json()
    assert body["source"] == "ml-validation"
    assert body["default_threshold"] == THRESHOLD
    rows = body["rows"]
    # 0.50~0.95 격자 46행 + 학습 때 고른 기준값 1행. 재학습으로 CSV를 바꾸면 행 수가 달라질 수 있다
    assert len(rows) >= 46
    assert rows[0]["threshold"] == 0.5 and rows[-1]["threshold"] == 0.95
    thresholds = [row["threshold"] for row in rows]
    assert thresholds == sorted(thresholds)
    for row in rows:
        assert row["llm_per_100"] == pytest.approx(100 - row["hit_rate"] * 100, abs=0.01)
    # 기준값이 오르면 처리 비율은 내려가고 정밀도는 올라간다
    assert rows[0]["hit_rate"] > rows[-1]["hit_rate"]
    assert rows[0]["accuracy"] < rows[-1]["accuracy"]


def test_examples_by_category(client):
    all_examples = client.get("/api/examples").json()
    assert len({e["category"] for e in all_examples}) == 14  # 업종 14개 모두
    food = client.get("/api/examples", params={"category": "식품"}).json()
    assert food and all(e["category"] == "식품" for e in food)
    assert {"text": "금요일 출고되나요?", "category": "식품", "expected": "miss"} in food


def test_examples_unknown_category(client):
    assert client.get("/api/examples", params={"category": "꽃집"}).status_code == 422


def test_examples_match_mock_verifier(client):
    """예시 파일의 expected가 가짜 판정기의 실제 결과와 같다 (데이터를 고치면 함께 고쳐야 한다)."""
    verifier = MockVerifier()
    for example in client.get("/api/examples").json():
        hit = verifier.recommend(example["text"], example["category"], THRESHOLD).hit
        assert ("hit" if hit else "miss") == example["expected"], example["text"]


@pytest.mark.parametrize(("source", "name"), [("none", "none"), ("", "none"), ("mock", "mock")])
def test_model_source_selects_verifier(settings, source, name):
    app = create_app(settings.model_copy(update={"model_source": source}))
    assert app.state.models.verifier.name == name
