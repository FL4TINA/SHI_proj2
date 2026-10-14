"""LLM 호출. LLMClient 인터페이스 뒤에 OpenAI와 목업 구현을 둔다.

OPENAI_API_KEY가 비어 있으면 get_llm()이 MockLLM을 돌려준다.
"""

import json
import time
from dataclasses import dataclass
from typing import Protocol

import openai
from openai import OpenAI

from .prompts import build_messages, find_slots
from .settings import Settings


# 출력이 최대 길이(LLM_MAX_OUTPUT_TOKENS)에서 잘렸을 때 대신 보내는 답장.
# 잘린 JSON은 읽을 수 없지만 토큰은 이미 썼으므로 비용은 기록한다 (2026-10-15)
TRUNCATED_REPLY = "가게 이용 관련 문의를 짧게 남겨 주시면 확인 후 안내드리겠습니다."


class LLMError(Exception):
    """재시도 후에도 답장을 만들지 못했을 때."""


@dataclass
class LLMResult:
    reply: str
    slots: list[str]
    input_tokens: int
    output_tokens: int
    cost_krw: float
    latency_ms: int
    model: str


class LLMClient(Protocol):
    provider: str
    model: str

    def generate(
        self, category: str, history: list[dict], message: str, reference_templates: list[str]
    ) -> LLMResult: ...


def calc_cost_krw(input_tokens: int, output_tokens: int, settings: Settings) -> float:
    usd = (
        input_tokens * settings.llm_price_in_usd_per_1m + output_tokens * settings.llm_price_out_usd_per_1m
    ) / 1_000_000
    return round(usd * settings.usd_krw, 4)


class OpenAILLM:
    provider = "openai"

    def __init__(self, settings: Settings, client: OpenAI | None = None):
        self.settings = settings
        self.model = settings.llm_model
        # 타임아웃 15초, 실패 시 SDK가 1회 재시도한다.
        self.client = client or OpenAI(
            api_key=settings.openai_api_key, timeout=settings.llm_timeout_seconds, max_retries=1
        )

    def generate(self, category, history, message, reference_templates) -> LLMResult:
        start = time.perf_counter()
        try:
            response = self.client.chat.completions.create(
                model=self.model,
                messages=build_messages(category, history, message, reference_templates),
                response_format={"type": "json_object"},
                max_completion_tokens=self.settings.llm_max_output_tokens,
            )
        except openai.APIError as e:
            raise LLMError(f"LLM 호출 실패: {type(e).__name__}") from e
        latency_ms = int((time.perf_counter() - start) * 1000)

        choice = response.choices[0]
        if getattr(choice, "finish_reason", None) == "length":
            reply = TRUNCATED_REPLY  # 최대 길이에서 잘림 → 정해진 안내 (비용은 아래에서 기록)
        else:
            try:
                data = json.loads(choice.message.content)
                reply = str(data["reply"]).strip()
            except (json.JSONDecodeError, KeyError, TypeError) as e:
                raise LLMError("LLM 응답이 JSON 형식이 아닙니다") from e
        # 빈칸 목록은 답장 문장에 실제로 들어 있는 {빈칸}에서 뽑는다 (LLM이 준 slots와 어긋날 수 있어서)
        slots = find_slots(reply)

        usage = response.usage
        input_tokens, output_tokens = usage.prompt_tokens, usage.completion_tokens
        return LLMResult(
            reply=reply,
            slots=slots,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            cost_krw=calc_cost_krw(input_tokens, output_tokens, self.settings),
            latency_ms=latency_ms,
            model=response.model,
        )


class MockLLM:
    """API 키 없이 화면·흐름을 확인하기 위한 고정 답장. 토큰 수는 가짜 값이다."""

    provider = "mock"
    REPLY = "문의 주셔서 감사합니다. {날짜}까지 확인 후 안내드리겠습니다."

    def __init__(self, settings: Settings):
        self.settings = settings
        self.model = "mock"

    def generate(self, category, history, message, reference_templates) -> LLMResult:
        input_tokens = 300 + len(message)
        output_tokens = 40
        return LLMResult(
            reply=self.REPLY,
            slots=find_slots(self.REPLY),
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            cost_krw=calc_cost_krw(input_tokens, output_tokens, self.settings),
            latency_ms=0,
            model=self.model,
        )


def get_llm(settings: Settings) -> LLMClient:
    if not settings.openai_api_key:
        return MockLLM(settings)
    return OpenAILLM(settings)
