"""선택 규칙: tune에서 정밀도 >= 95%, 추천 >= 200건 중 처리 비율 최대 (동률: 정밀도 높은 쪽, 낮은 기준값)."""
import numpy as np

GRID = np.round(np.arange(0, 1.0001, 0.01), 2)


def metrics(p, y, t):
    hit = p >= t
    n = int(hit.sum())
    return dict(threshold=float(t), recs=n, precision=float(y[hit].mean()) if n else np.nan, coverage=n / len(y))


def select(p, y, target=0.95, min_recs=200):
    best = None
    for t in GRID:
        m = metrics(p, y, t)
        if m["recs"] >= min_recs and m["precision"] >= target:
            if best is None or (m["coverage"], m["precision"], -t) > (best["coverage"], best["precision"], -best["threshold"]):
                best = m
    return best or dict(threshold=1.01, recs=0, precision=np.nan, coverage=0.0)
