"""캐시 판정. 구현은 MODEL_SOURCE 환경 변수로 고른다 (none | mock | local | mlflow)."""

import csv
import re
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from pathlib import Path
from typing import Protocol

from .prompts import find_slots
from .settings import Settings

DATA_DIR = Path(__file__).resolve().parents[1] / "data"


@dataclass
class VerifyResult:
    hit: bool
    similarity: float | None = None
    hit_prob: float | None = None
    cluster: dict | None = None  # {id, intent, rep_question}
    templates: list[dict] = field(default_factory=list)  # [{text, slots}]
    policy: str | None = None  # 판정에 쓴 정책 (ML 답변 L-01: 처음에는 "all" 하나)


class Verifier(Protocol):
    name: str  # 판정 방식 (none | mock | local | mlflow)
    model_version: str | None  # 실제 모델은 MLflow 등록 버전
    # 전달 폴더 meta.json에서 읽는 값. 실제 모델이 아니면 None (TODO(ML팀 연결): B3에서 채운다)
    model_name: str | None
    bundle_version: str | None
    embedding_revision: str | None
    core_version: str | None

    def recommend(self, text: str, category: str, threshold: float) -> VerifyResult: ...


class NoCacheVerifier:
    """캐시 없는 단계. 항상 미적중이라 모든 메시지가 LLM으로 간다."""

    name = "none"
    model_version = None
    model_name = bundle_version = embedding_revision = core_version = None

    def recommend(self, text, category, threshold) -> VerifyResult:
        return VerifyResult(hit=False)


# ---------- 가짜 판정기 (MODEL_SOURCE=mock) ----------

# 시점 단어: 실제 모델은 LightGBM의 "시점 단어군" 특징이 "금일/금요일" 같은 차이를 구분한다. 가짜 판정기는 단어 목록으로 흉내 낸다.
# 요일을 먼저 찾아야 "금요일"이 "금일"보다 우선한다.
TIME_WORDS = re.compile(r"[월화수목금토일]요일|금일|오늘|당일|익일|내일|모레|어제|주말|평일")
SAME_MEANING = {"금일": "오늘", "당일": "오늘", "익일": "내일"}  # 뜻이 같은 말은 같은 단어로 본다
NUMBER = re.compile(r"\d+")
MISMATCH_PENALTY = 0.6  # 시점 단어나 숫자가 다르면 확률에 곱한다


def _time_words(text: str) -> set[str]:
    return {SAME_MEANING.get(word, word) for word in TIME_WORDS.findall(text)}


class MockVerifier:
    """ML 모델 없이 캐시 적중 흐름을 확인하기 위한 가짜 판정기. ML 연결 후에도 개발·테스트용으로 남긴다.

    실제 모델과 같은 순서로 판정한다 (ML 답변 L-02: 유사도 필터 없음):
    1) 가장 가까운 캐시 찾기: 대표 문의와 글자 단위로 비교한 유사도(difflib)가 가장 높은 캐시
    2) 적중 확률: 유사도에서 시작해, 시점 단어나 숫자가 다르면 크게 깎는다
    3) 확률 ≥ 기준값이면 적중. 미적중이어도 가장 가까운 캐시와 답장 틀을 돌려준다 (LLM 참고용)
    같은 입력에는 항상 같은 결과가 나온다.
    """

    name = "mock"
    model_name = bundle_version = embedding_revision = core_version = None

    def __init__(self, path: Path = DATA_DIR / "mock_cache.csv", version: str | None = None):
        # reload에서 받은 버전을 그대로 기록한다. 실제 모델 없이 "요청한 버전 = 실행 중인 버전" 확인 흐름을 시험하기 위한 것이고,
        # 판정 결과는 버전과 관계없이 같다
        self.model_version = version or "mock-1"
        with path.open(encoding="utf-8", newline="") as f:
            self.rows = list(csv.DictReader(f))

    def recommend(self, text, category, threshold) -> VerifyResult:
        # 유사도가 같으면 파일에서 앞쪽 캐시 (max는 처음 만난 최댓값을 고른다)
        scored = [(SequenceMatcher(None, text, row["rep_question"]).ratio(), row) for row in self.rows]
        similarity, row = max(scored, key=lambda pair: pair[0])

        hit_prob = similarity
        if _time_words(text) != _time_words(row["rep_question"]):
            hit_prob *= MISMATCH_PENALTY
        if set(NUMBER.findall(text)) != set(NUMBER.findall(row["rep_question"])):
            hit_prob *= MISMATCH_PENALTY

        templates = [
            {"text": t, "slots": find_slots(t)} for t in (row["template_1"], row["template_2"]) if t.strip()
        ]
        return VerifyResult(
            hit=hit_prob >= threshold,
            similarity=round(similarity, 4),
            hit_prob=round(hit_prob, 4),
            cluster={"id": int(row["cluster_id"]), "intent": row["intent"], "rep_question": row["rep_question"]},
            templates=templates,
            policy="all",
        )


SOURCES = ("none", "mock", "local", "mlflow")


def model_source(settings: Settings) -> str:
    source = settings.model_source.strip() or "none"  # .env에 MODEL_SOURCE= 처럼 비워 두면 none
    if source not in SOURCES:
        raise ValueError(f"알 수 없는 MODEL_SOURCE입니다: {source} (none | mock | local | mlflow)")
    return source


def get_verifier(settings: Settings, version: str | None = None) -> Verifier:
    """판정기를 만든다. version은 reload에서 받은 모델 버전 (None이면 기본 모델)."""
    source = model_source(settings)
    if source == "none":
        return NoCacheVerifier()
    if source == "mock":
        return MockVerifier(version=version)
    # TODO(ML팀 연결): local / mlflow는 semcache_core로 전달 폴더를 읽는다 (B3). 지금은 로딩 실패로 처리되어 /readyz가 503
    raise NotImplementedError(f"MODEL_SOURCE={source} 판정기는 아직 없습니다 (B3에서 추가)")
