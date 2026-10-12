from types import SimpleNamespace

import httpx
import openai
import pytest

from app.llm import LLMError, OpenAILLM, calc_cost_krw, find_slots
from app.pipeline import is_context_dependent
from app.prompts import SLOT_NAMES, build_messages


def test_cost_formula(settings):
    # 입력 100만 토큰 × $2.5 × 1400원 = 3,500원, 출력 100만 토큰 × $10 × 1400원 = 14,000원
    assert calc_cost_krw(1_000_000, 0, settings) == 3500
    assert calc_cost_krw(0, 1_000_000, settings) == 14000


def test_prompt_keeps_slot_braces_and_user_text():
    messages = build_messages("꽃집", [{"role": "customer", "text": "안녕하세요"}], "가격이 {얼마}죠? $100?", [])
    assert "{날짜}" in messages[0]["content"]
    assert '{"reply": "답장 문장", "slots": ["날짜"]}' in messages[0]["content"]
    assert "가격이 {얼마}죠? $100?" in messages[1]["content"]
    assert "고객: 안녕하세요" in messages[1]["content"]


def test_prompt_history_keeps_last_two_turns_and_shortens_long_messages():
    history = [{"role": "customer" if i % 2 == 0 else "owner", "text": f"메시지{i}"} for i in range(6)]
    history[-1]["text"] = "가" * 150
    long_message = "나" * 300
    user = build_messages("식품", history, long_message, [])[1]["content"]
    # 3턴(6개) 중 최근 2턴(4개)만
    assert "메시지0" not in user and "메시지1" not in user
    assert "메시지2" in user and "메시지4" in user
    # 대화 속 긴 메시지는 앞 100자 + "…"
    assert "사장님: " + "가" * 100 + "…" in user
    assert "가" * 101 not in user
    # 지금 고객 메시지는 자르지 않는다
    assert long_message in user


@pytest.mark.parametrize("text, expected", [
    ("네", True), ("넵!", True), ("그거요", True), ("그걸로 할게요", True),
    ("배송은 언제 되나요?", False), ("이번 주 토요일 예약 가능한가요?", False),
])
def test_context_filter(text, expected):
    assert is_context_dependent(text) is expected


class FakeCompletions:
    def __init__(self, content=None, error=None):
        self.content, self.error = content, error

    def create(self, **kwargs):
        if self.error:
            raise self.error
        assert kwargs["response_format"] == {"type": "json_object"}
        return SimpleNamespace(
            model="gpt-4o-test",
            choices=[SimpleNamespace(message=SimpleNamespace(content=self.content))],
            usage=SimpleNamespace(prompt_tokens=1000, completion_tokens=100),
        )


def _llm(settings, completions) -> OpenAILLM:
    return OpenAILLM(settings, client=SimpleNamespace(chat=SimpleNamespace(completions=completions)))


def test_openai_llm_parses_json_and_usage(settings):
    content = '{"reply": "{날짜}에 출고 예정입니다.", "slots": ["날짜"]}'
    result = _llm(settings, FakeCompletions(content)).generate("꽃집", [], "언제 와요?", [])
    assert result.reply == "{날짜}에 출고 예정입니다."
    assert result.slots == ["날짜"]
    assert (result.input_tokens, result.output_tokens) == (1000, 100)
    assert result.cost_krw == calc_cost_krw(1000, 100, settings)


def test_openai_llm_fills_slots_from_reply_when_missing(settings):
    result = _llm(settings, FakeCompletions('{"reply": "{시간}에 방문해 주세요."}')).generate("꽃집", [], "몇 시?", [])
    assert result.slots == ["시간"]


def test_openai_llm_bad_json_raises(settings):
    with pytest.raises(LLMError):
        _llm(settings, FakeCompletions("not json")).generate("꽃집", [], "언제 와요?", [])


def test_openai_llm_api_error_raises(settings):
    error = openai.APITimeoutError(request=httpx.Request("POST", "https://api.openai.com"))
    with pytest.raises(LLMError):
        _llm(settings, FakeCompletions(error=error)).generate("꽃집", [], "언제 와요?", [])


def test_prompt_lists_all_ten_slots():
    system = build_messages("식품", [], "언제 와요?", [])[0]["content"]
    for name in SLOT_NAMES:
        assert "{" + name + "}" in system
    assert len(SLOT_NAMES) == 10  # 개체명 9종 + {숫자}


def test_find_slots_uses_entity_names():
    text = "{상품명} {크기}는 {날짜} {시간}에 {조직} 택배로 {장소}에 도착합니다. {가격}, {수량}, {사람}, {숫자}개, {모름}"
    assert find_slots(text) == ["상품명", "크기", "날짜", "시간", "조직", "장소", "가격", "수량", "사람", "숫자"]  # {모름}은 빈칸 아님
