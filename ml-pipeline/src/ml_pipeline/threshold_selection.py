"""모델 점수의 소수점을 보존한 채 validation에서 통과선을 고르는 공통 계산.
화면용 0.01 눈금과 실제 운영 기준을 구분한다. test 자료는 받지 않는다.
"""
import numpy as np
import pandas as pd


def threshold_curve(scored, scores, grid):
    """통과선별 추천 수를 계산한다. 같은 점수는 모두 함께 통과하거나 함께 탈락한다.
    점수를 한 번 정렬한 뒤 누적합으로 세므로 문의×통과선 크기의 거대한 표를 만들지 않는다.
    적중률 분모는 전체 문의, 정밀도 분모는 추천한 문의다. 추천 0건은 정밀도 결측이다.
    """
    values = np.asarray(scores, dtype=float)
    levels = np.asarray(grid, dtype=float)
    if scored.empty or values.shape != (len(scored),) or levels.ndim != 1:
        raise ValueError('문의와 점수 길이가 같고, 문의가 한 건 이상이어야 합니다.')
    if not np.isfinite(values).all() or not np.isfinite(levels).all() or not scored['y'].isin([0, 1]).all():
        raise ValueError('점수/기준은 유한수, y는 0 또는 1이어야 합니다.')
    keep = scored['keep'].to_numpy(dtype=bool)
    indices = np.flatnonzero(keep)
    order = indices[np.argsort(values[indices], kind='stable')]
    prefix = np.r_[0, np.cumsum(scored['y'].to_numpy(dtype=int)[order])]
    starts = np.searchsorted(values[order], levels, side='left')
    hits = len(order) - starts
    correct = prefix[-1] - prefix[starts]
    precision = np.divide(correct, hits, out=np.full(len(levels), np.nan), where=hits > 0)
    return pd.DataFrame({'threshold': levels, 'hit_rate': hits / len(scored),
                         'precision': precision, 'hits': hits.astype(int)})


def exact_threshold(scored, scores, target, min_hits=1):
    """실제 점수 경계에서 목표 정밀도·최소 추천 수를 만족하는 최대 적중률 기준을 고른다.
    예: 0.8175606점 문의를 0.82로 반올림해 떨어뜨리지 않는다. 후보가 없으면 None.
    음수 점수는 purity/cascade의 거절 표시이므로 0~1 기준에서는 통과하지 않는다.
    """
    values = np.asarray(scores, dtype=float)
    if values.shape != (len(scored),):
        raise ValueError('문의와 점수 길이가 다릅니다.')
    keep = scored['keep'].to_numpy(dtype=bool)
    levels = np.unique(np.r_[0., 1., values[keep & (values >= 0) & (values <= 1)]])
    curve = threshold_curve(scored, values, levels)
    eligible = curve.loc[curve['precision'].ge(target) & curve['hits'].ge(min_hits)]
    return eligible.sort_values(['hits', 'threshold'], ascending=[False, True]).iloc[0] if not eligible.empty else None


def display_curve(scored, scores, grid, selected):
    """화면용 눈금에 실제 선정 기준도 넣는다. 눈금 값이 운영 기준을 대신하지 않는다."""
    levels = np.asarray(grid, dtype=float)
    if selected is not None:
        levels = np.r_[levels, float(selected['threshold'])]
    return threshold_curve(scored, scores, np.unique(levels))
