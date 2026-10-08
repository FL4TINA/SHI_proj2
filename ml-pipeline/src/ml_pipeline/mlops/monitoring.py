"""추천 API의 이용 통계를 SQLite에 보관한다. 고객 문의/답장 원문은 저장하지 않는다.
의도 정답을 받지 않으므로 운영 정밀도를 추측하지 않고 적중률·지연·분포 변화만 센다."""
import math
from pathlib import Path
import sqlite3
import time

import numpy as np


class InferenceMonitor:
    """재시작해도 남는 예측 기록. 서로 다른 모델 버전은 나누어 집계한다."""

    def __init__(self, filepath):
        """입력: 기록 DB 위치. 없으면 통계용 테이블을 만든다."""
        self.filepath = Path(filepath)
        self.filepath.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.execute("CREATE TABLE IF NOT EXISTS predictions (id INTEGER PRIMARY KEY, ts REAL, version TEXT, category TEXT, accepted INTEGER, similarity REAL, probability REAL, latency_ms REAL)")
            db.execute("CREATE INDEX IF NOT EXISTS predictions_version ON predictions(version,id)")

    def connect(self):
        """짧은 작업마다 새 연결을 연다. 동시에 들어온 요청은 SQLite 잠금으로 순서를 지킨다."""
        return sqlite3.connect(self.filepath, timeout=30)

    def record(self, predictions, categories, version, latency_ms):
        """점수·채택 여부·업종·버전·시간만 기록한다. 문자열 문의나 추천 틀은 기록하지 않는다.
        latency_ms는 한 요청 전체 시간이며 묶음 요청은 각 문의에 같은 요청 시간을 붙인다."""
        rows = [(time.time(), str(version), category, int(row.accepted), row.similarity, row.probability, float(latency_ms))
                for row, category in zip(predictions.itertuples(), categories, strict=True)]
        with self.connect() as db:
            db.executemany("INSERT INTO predictions(ts,version,category,accepted,similarity,probability,latency_ms) VALUES(?,?,?,?,?,?,?)", rows)

    def summarize(self, version, reference=None, window=1000):
        """지정 버전의 최근 문의를 집계하고 val 점수 분포와 PSI를 비교한다.
        PSI는 분포가 달라졌다는 신호이며 답변 품질이 나빠졌다는 직접 증거는 아니다."""
        if not 1 <= window <= 10000:
            raise ValueError("집계 범위는 1~10000건입니다.")
        with self.connect() as db:
            total = db.execute("SELECT count(*) FROM predictions WHERE version=?", [str(version)]).fetchone()[0]
            rows = db.execute("SELECT accepted,similarity,probability,latency_ms FROM predictions WHERE version=? ORDER BY id DESC LIMIT ?", [str(version), window]).fetchall()
        result = {"model_version": str(version), "total_predictions": total, "window_rows": len(rows), "acceptance_rate": None,
                  "latency_p50_ms": None, "latency_p95_ms": None, "psi_similarity": None, "psi_probability": None,
                  "drift_warning": False, "precision_available": False}
        if rows:
            values = np.array(rows, dtype=float)
            result.update(acceptance_rate=float(values[:, 0].mean()), latency_p50_ms=float(np.percentile(values[:, 3], 50)),
                          latency_p95_ms=float(np.percentile(values[:, 3], 95)))
            for name, index in (("similarity", 1), ("probability", 2)):
                if reference and name in reference:
                    actual = np.histogram(np.clip(values[:, index], 0, 1), bins=np.linspace(0, 1, 11))[0]
                    result[f"psi_{name}"] = population_stability(reference[name], actual)
            result["drift_warning"] = len(rows) >= 200 and any(result[key] is not None and result[key] >= .2 for key in ("psi_similarity", "psi_probability"))
        return result


def population_stability(expected, actual):
    """두 히스토그램의 PSI를 계산한다. 0인 구간에는 작은 값을 더해 로그 오류를 막는다."""
    left, right = np.asarray(expected, float), np.asarray(actual, float)
    if left.shape != right.shape or left.sum() <= 0 or right.sum() <= 0 or (left < 0).any() or (right < 0).any():
        raise ValueError("비교할 분포의 구간과 건수를 확인하세요.")
    left, right = (left + .5) / (left.sum() + .5 * len(left)), (right + .5) / (right.sum() + .5 * len(right))
    return float(np.sum((right - left) * np.log(right / left)))
