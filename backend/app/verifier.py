"""캐시 판정. 구현은 MODEL_SOURCE 환경 변수로 고른다 (none | mock | local | mlflow)."""

import csv
import json
import re
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from pathlib import Path
from typing import Protocol

from .prompts import find_slots
from .time_guard import time_words as _time_words
from .settings import Settings

DATA_DIR = Path(__file__).resolve().parents[1] / "data"


def read_csv(path: Path) -> list[dict]:
    # utf-8-sig: ML 쪽 CSV는 맨 앞에 BOM이 붙어 있어 그대로 읽으면 첫 열 이름이 깨진다
    with path.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


@dataclass
class VerifyResult:
    hit: bool
    similarity: float | None = None
    hit_prob: float | None = None
    cluster: dict | None = None  # {id, intent, rep_question}
    templates: list[dict] = field(default_factory=list)  # [{text, slots}]
    policy: str | None = None  # 판정에 쓴 정책 (ML 답변 L-01: 처음에는 "all" 하나)
    # 판정 이유 (pipeline.REASONS). 실제 모델은 패키지의 reason: accepted | below_threshold | ambiguous_intent | too_short | no_template
    reason: str | None = None


class Verifier(Protocol):
    name: str  # 판정 방식 (none | mock | local | mlflow)
    model_version: str | None  # 실제 모델은 MLflow 등록 버전
    # 전달 폴더 meta.json에서 읽는 값. 실제 모델이 아니면 None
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
        return VerifyResult(hit=False, reason="no_cache")


# ---------- 가짜 판정기 (MODEL_SOURCE=mock) ----------

# 시점 단어는 time_guard.py와 같은 목록을 쓴다. 가짜 판정기는 "금일/금요일" 같은 차이를 단어 목록으로 흉내 낸다.
NUMBER = re.compile(r"\d+")
MISMATCH_PENALTY = 0.6  # 시점 단어나 숫자가 다르면 확률에 곱한다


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
        hit = hit_prob >= threshold
        return VerifyResult(
            hit=hit,
            reason="accepted" if hit else "below_threshold",
            similarity=round(similarity, 4),
            hit_prob=round(hit_prob, 4),
            cluster={"id": int(row["cluster_id"]), "intent": row["intent"], "rep_question": row["rep_question"]},
            templates=templates,
            policy="all",
        )


# ---------- 실제 판정 모델 (MODEL_SOURCE=local) ----------

MODEL_NAME = "shi-semantic-cache"  # MLflow 등록 모델 이름 (ML 답변 P-09)
VERSION_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,119}")  # 폴더 이름으로 쓰므로 ../ 같은 경로를 막는다
WARMUP = ("안녕하세요", "기타")  # 검증 없이 읽을 때 한 번 돌려서 첫 요청이 느려지지 않게 한다

# 임베딩 모델(BGE, 약 2.2GB)은 조건(fingerprint)이 같으면 교체 때도 다시 읽지 않고 같이 쓴다 (ML 답변 P-10)
_shared_encoder = None


class LocalVerifier:
    """ML 전달본의 판정 패키지 semcache_core(1.0.0)로 전달 폴더(MODEL_DIR/<버전>)를 읽는 실제 판정기.

    판정 순서는 패키지 안에 있다: bge-m3 임베딩 → 가까운 캐시 5개 → LightGBM 재판정(특징 43개)
    → 확률 ≥ 기준값(0.88) 그리고 다른 의도 후보와 점수 차이 ≥ 0.10 이면 적중.
    여기서는 결과를 서비스의 VerifyResult 형식으로 바꾸기만 한다.
    """

    name = "local"
    model_name = MODEL_NAME

    def __init__(self, engine, version: str):
        self.engine = engine
        meta = engine.meta
        self.model_version = version  # 폴더 이름 (나중에 MLflow를 쓰면 등록 버전)
        self.bundle_version = meta.get("model_version")  # 묶음을 만들 때 붙인 이름 (meta.json)
        self.embedding_revision = (meta.get("encoder") or {}).get("revision")
        self.core_version = meta.get("core_version")
        self.default_threshold = engine.rule["verifier"]  # thresholds.json의 policies.all.verifier (반올림하지 않는다)
        # 시뮬레이션 곡선·예시 문의도 같은 전달 폴더에서 읽는다. 그래서 모델을 바꾸면 기준값·곡선·예시가 함께 바뀐다
        validation = Path(engine.folder) / "validation"
        self.curve = _read_curve(validation / "threshold_curve.csv")
        self.examples = _read_examples(validation / "category_examples.csv")

    def recommend(self, text, category, threshold) -> VerifyResult:
        if category not in self.engine.categories:
            # 캐시에 없는 업종은 판정하지 않고 LLM으로 보낸다 (패키지는 모르는 업종을 오류로 처리한다)
            return VerifyResult(hit=False, policy="all", reason="unknown_category")
        r = self.engine.recommend(text, category, threshold=threshold)
        cluster = r["cluster"]  # 최종 재판정 후보 (코사인 1위 nearest_cluster와 다를 수 있다)
        # 미적중이어도 후보 캐시의 답장 틀을 돌려준다 (LLM 참고용). 빈 답장은 패키지가 이미 뺐다
        templates = [{"text": t, "slots": find_slots(t)} for t in cluster["templates"]]
        return VerifyResult(
            hit=bool(r["hit"]),
            similarity=float(r["similarity"]),
            hit_prob=float(r["probability"]),
            cluster={"id": int(cluster["id"]), "intent": cluster["intent"], "rep_question": cluster["rep_question"]},
            templates=templates,
            policy=r["policy"],
            reason=r["reason"],
        )


def _read_curve(path: Path) -> dict | None:
    """기준값별 처리 비율·정밀도 곡선. 없으면 None (화면은 임시 곡선을 쓴다)."""
    if not path.is_file():
        return None
    rows = read_csv(path)
    # evaluated_on: 곡선을 잰 자료 (지금은 과거 GPU validation. CPU 운영 성능이 아니라고 화면에 알린다)
    return {"rows": rows, "evaluated_on": rows[0].get("evaluated_on") if rows else None}


def _read_examples(path: Path) -> list[dict] | None:
    """업종별 예시 문의. expected는 이 모델의 실제 판정 결과(JSON)에서 hit/miss만 꺼낸다."""
    if not path.is_file():
        return None
    return [
        {"category": r["category"], "text": r["text"], "expected": "hit" if json.loads(r["expected"])["hit"] else "miss"}
        for r in read_csv(path)
    ]


def load_local_verifier(settings: Settings, version: str | None) -> LocalVerifier:
    """MODEL_DIR/<버전> 전달 폴더를 읽는다. 버전을 주지 않으면 MODEL_VERSION."""
    global _shared_encoder
    version = version or settings.model_version
    if not version or not VERSION_PATTERN.fullmatch(version):
        raise ValueError(f"모델 버전(폴더 이름)이 없거나 잘못됐습니다: {version!r} (.env의 MODEL_VERSION 또는 reload의 version)")
    folder = Path(settings.model_dir) / version
    if not folder.is_dir():
        raise FileNotFoundError(f"전달 폴더가 없습니다: {folder}")
    import semcache_core  # ML 라이브러리(torch 등)는 local을 쓸 때만 불러온다 (backend/requirements-ml.txt)

    meta = json.loads((folder / "meta.json").read_text(encoding="utf-8"))
    fingerprint = (meta.get("encoder") or {}).get("fingerprint")
    shared = _shared_encoder if _shared_encoder is not None and _shared_encoder.fingerprint == fingerprint else None
    # validate=True: 파일 해시 확인 후 validation/expected.json의 샘플 10건을 돌려서 기대 결과와 다르면 거절 (ML 답변 P-06)
    engine = semcache_core.load(str(folder), encoder=shared, validate=settings.model_require_ready)
    if not settings.model_require_ready:
        engine.recommend(*WARMUP)
    _shared_encoder = engine.encoder
    return LocalVerifier(engine, version)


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
