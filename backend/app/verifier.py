"""캐시 판정. 구현은 MODEL_SOURCE 환경 변수로 고른다 (none | mock | local | mlflow)."""

from dataclasses import dataclass, field
from typing import Protocol

from .settings import Settings


@dataclass
class VerifyResult:
    hit: bool
    similarity: float | None = None
    hit_prob: float | None = None
    cluster: dict | None = None  # {id, intent, rep_question}
    templates: list[dict] = field(default_factory=list)  # [{text, slots}]


class Verifier(Protocol):
    name: str
    model_version: str | None

    def recommend(self, text: str, category: str, threshold: float) -> VerifyResult: ...


class NoCacheVerifier:
    """캐시 없는 단계. 항상 미적중이라 모든 메시지가 LLM으로 간다."""

    name = "none"
    model_version = None

    def recommend(self, text, category, threshold) -> VerifyResult:
        return VerifyResult(hit=False)


def get_verifier(settings: Settings) -> Verifier:
    if settings.model_source == "none":
        return NoCacheVerifier()
    # TODO(ML팀 연결): mock / local / mlflow 구현은 ML 팀원 작업 후 추가
    raise ValueError(f"아직 지원하지 않는 MODEL_SOURCE입니다: {settings.model_source}")
