"""판정 모델 관리: 지금 쓰는 판정기, 로딩 상태, 무중단 교체(reload).

- 처음 시작할 때 모델이 없으면 /readyz가 503 (쿠버네티스 startupProbe가 기다린다)
- 교체할 때는 새 모델을 따로 읽고, 성공했을 때만 바꿔 끼운다. 그동안 기존 모델로 계속 서비스한다
- 교체는 한 번에 하나만. 진행 중에 또 부르면 ReloadBusyError (API에서 409)
"""

import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone

from .verifier import Verifier

logger = logging.getLogger(__name__)

# 모델 버전을 받아 판정기를 만드는 함수. version이 None이면 기본 모델 (실제 모델은 @champion)
Loader = Callable[[str | None], Verifier]


class ReloadBusyError(Exception):
    """이미 다른 교체가 진행 중이다."""


@dataclass
class ReloadResult:
    ok: bool
    model_version: str | None  # 교체 후 실제로 쓰고 있는 버전 (실패하면 기존 버전)
    previous_version: str | None = None
    load_seconds: float | None = None
    reason: str | None = None


class ModelManager:
    def __init__(self, loader: Loader):
        self._loader = loader
        self._lock = threading.Lock()  # 교체를 한 번에 하나만
        self.verifier: Verifier | None = None  # None이면 아직 모델이 없다
        self.loaded_at: datetime | None = None
        self.error: str | None = None  # 처음 로딩에 실패한 이유
        self.reloading = False

    @property
    def ready(self) -> bool:
        return self.verifier is not None

    @property
    def status(self) -> str:
        """/api/model에 보여 줄 상태: loading | failed | ready | reloading"""
        if self.verifier is None:
            return "failed" if self.error else "loading"
        return "reloading" if self.reloading else "ready"

    def load_initial(self, background: bool) -> None:
        """서버 시작 때 기본 모델을 읽는다. 오래 걸리는 실제 모델은 background=True로 따로 읽는다."""
        if background:
            threading.Thread(target=self._load_initial, name="model-initial-load", daemon=True).start()
        else:
            self._load_initial()

    def _load_initial(self) -> None:
        with self._lock:
            try:
                verifier = self._loader(None)
            except Exception as e:  # 서버는 끄지 않는다. /readyz가 503으로 이유를 알리고, reload로 다시 시도할 수 있다
                logger.exception("처음 모델 로딩 실패")
                self.error = f"{type(e).__name__}: {e}"
                return
            self._swap(verifier)

    def reload(self, version: str | None) -> ReloadResult:
        """새 모델을 읽어서 성공하면 바꿔 끼운다. 실패하면 기존 모델을 그대로 쓴다."""
        if not self._lock.acquire(blocking=False):
            raise ReloadBusyError
        try:
            self.reloading = True
            previous = self.verifier.model_version if self.verifier else None
            started = time.perf_counter()
            try:
                # TODO(ML팀 연결): 실제 모델은 바꿔 끼우기 전에 validation/ 샘플 10건 검증도 여기서 한다 (ML 답변 P-06)
                verifier = self._loader(version)
            except Exception as e:
                logger.exception("모델 교체 실패 (기존 모델 유지)")
                return ReloadResult(ok=False, model_version=previous, reason=f"{type(e).__name__}: {e}")
            self._swap(verifier)
            return ReloadResult(
                ok=True,
                model_version=verifier.model_version,
                previous_version=previous,
                load_seconds=round(time.perf_counter() - started, 3),
            )
        finally:
            self.reloading = False
            self._lock.release()

    def _swap(self, verifier: Verifier) -> None:
        # 요청 처리 중인 코드는 이미 꺼내 간 옛 판정기를 끝까지 쓰고, 다음 요청부터 새 판정기를 쓴다
        self.verifier = verifier
        self.loaded_at = datetime.now(timezone.utc)
        self.error = None
