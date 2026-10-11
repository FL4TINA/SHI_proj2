"""캐시 판정. 구현은 MODEL_SOURCE 환경 변수로 고른다 (none | mock | local | mlflow)."""

import csv
import os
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
    # 모델의 기본 기준값 (전달 폴더 thresholds.json). None이면 .env의 DEFAULT_THRESHOLD를 쓴다
    default_threshold: float | None

    def recommend(self, text: str, category: str, threshold: float) -> VerifyResult: ...


class NoCacheVerifier:
    """캐시 없는 단계. 항상 미적중이라 모든 메시지가 LLM으로 간다."""

    name = "none"
    model_version = None
    model_name = bundle_version = embedding_revision = core_version = default_threshold = None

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
    model_name = bundle_version = embedding_revision = core_version = default_threshold = None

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


# ---------- 실제 판정 모델 (MODEL_SOURCE=local) ----------

MODEL_NAME = "shi-semantic-cache"  # MLflow 등록 모델 이름 (ML 답변 P-09)
VERSION_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,119}")  # 폴더 이름으로 쓰므로 ../ 같은 경로를 막는다
WARMUP = ("안녕하세요", "기타")  # 로딩 직후 한 번 돌려서 임베딩 모델까지 미리 읽는다


class LocalVerifier:
    """ML 쪽 판정 패키지 semcache_core로 전달 폴더(MODEL_DIR/<버전>)를 읽는 실제 판정기.

    판정 순서는 패키지 안에 있다 (bge-m3 임베딩 → 가장 가까운 캐시 → 특징 11개 → LightGBM 확률 ≥ 기준값).
    여기서는 결과를 서비스의 VerifyResult 형식으로 바꾸기만 한다.
    """

    name = "local"
    model_name = MODEL_NAME

    def __init__(self, engine, version: str):
        self.engine = engine
        meta = engine.metadata
        self.model_version = version  # 폴더 이름 (나중에 MLflow를 쓰면 등록 버전)
        self.bundle_version = meta.get("model_version")  # 묶음을 만들 때 붙인 이름 (meta.json)
        self.embedding_revision = meta.get("embedding_revision")
        self.core_version = meta.get("core_version")
        self.default_threshold = engine.threshold  # thresholds.json의 policies.all.verifier (반올림하지 않는다)

    def recommend(self, text, category, threshold) -> VerifyResult:
        r = self.engine.recommend(text, category, threshold=threshold)
        # 미적중이어도 가장 가까운 캐시의 답장 틀을 돌려준다 (가짜 판정기와 같음, LLM 참고용). 같은 답장은 패키지가 이미 합쳤다
        templates = [{"text": t, "slots": find_slots(t)} for t in r["templates"]]
        cluster = r["cluster"]
        return VerifyResult(
            hit=bool(r["hit"]),
            similarity=float(r["similarity"]),
            hit_prob=float(r["hit_prob"]),
            cluster={"id": int(cluster["id"]), "intent": cluster["intent"], "rep_question": cluster["rep_question"]},
            templates=templates,
            policy=r["policy"],
        )


def load_local_verifier(settings: Settings, version: str | None) -> LocalVerifier:
    """MODEL_DIR/<버전> 전달 폴더를 읽는다. 버전을 주지 않으면 MODEL_VERSION."""
    version = version or settings.model_version
    if not version or not VERSION_PATTERN.fullmatch(version):
        raise ValueError(f"모델 버전(폴더 이름)이 없거나 잘못됐습니다: {version!r} (.env의 MODEL_VERSION 또는 reload의 version)")
    folder = Path(settings.model_dir) / version
    if not folder.is_dir():
        raise FileNotFoundError(f"전달 폴더가 없습니다: {folder}")
    if settings.hf_home:
        # 패키지가 임베딩 모델 위치를 환경 변수 HF_HOME에서 읽는다. 내려받지 않고 이 폴더에 있는 모델만 쓴다
        os.environ["HF_HOME"] = settings.hf_home
    import semcache_core  # ML 라이브러리(torch 등)는 local을 쓸 때만 불러온다 (backend/requirements-ml.txt)

    # TODO(ML팀 연결): 개발용 묶음은 공식 샘플 10건 검증이 없어 require_ready=False로 읽는다.
    # 정식 묶음(meta.json readiness.deployable=true)을 받으면 settings.model_require_ready=True로 바꾼다
    engine = semcache_core.load(str(folder), device="cpu", require_ready=settings.model_require_ready)
    if engine.threshold is None:
        raise ValueError("전달 폴더의 thresholds.json에 사용 가능한 기준값이 없습니다")
    verifier = LocalVerifier(engine, version)
    verifier.recommend(*WARMUP, threshold=verifier.default_threshold)
    return verifier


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
    if source == "local":
        return load_local_verifier(settings, version)
    # TODO(ML팀 연결): mlflow는 MLflow 주소·인증이 정해지면 추가 (지정 버전을 내려받아 local과 같은 방법으로 읽는다)
    raise NotImplementedError("MODEL_SOURCE=mlflow 판정기는 아직 없습니다")
