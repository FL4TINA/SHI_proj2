"""여러 판단 모델을 함께 사용하는 연구용 구조.
각 부품은 T 자료로 이미 학습한 모델이다. 결합 비율과 단계 경계만 val에서 고른다.
답변을 자동 전송하는 모델이 아니라 캐시 후보의 의도 일치 점수를 계산한다."""
import numpy as np
from sklearn.base import BaseEstimator, ClassifierMixin


class SoftVotingClassifier(ClassifierMixin, BaseEstimator):
    """여러 모델의 확률을 가중 평균한다. 모든 문의에 모든 부품을 호출하는 앙상블이다."""

    def __init__(self, models, weights):
        """이미 학습한 모델과 양수 가중치를 받는다. 여기서는 부품을 다시 학습하지 않는다."""
        self.models = models
        self.weights = weights
        self.classes_ = np.array([0, 1])

    def predict_proba(self, frame):
        """예: LR 30%, LGB 70%이면 두 모델의 정답 확률을 그 비율로 합친다."""
        weights = np.asarray(self.weights, dtype=float)
        if len(weights) != len(self.models) or not np.isfinite(weights).all() or (weights <= 0).any():
            raise ValueError("앙상블 모델마다 양수 가중치가 필요합니다.")
        return sum(weight * model.predict_proba(frame) for weight, model in zip(weights / weights.sum(), self.models))

    def predict(self, frame):
        """일반 모델 도구와 호환되도록 0.5 기준 이름표를 반환한다. 실제 채택선은 val에서 고른다."""
        return (self.predict_proba(frame)[:, 1] >= .5).astype(int)


class CascadeClassifier(ClassifierMixin, BaseEstimator):
    """1차 모델이 확실하게 거절/승인하고, 중간 구간만 2차 모델이 계산하는 캐스케이드."""

    def __init__(self, first, second, reject_below, accept_above):
        """두 학습 모델과 val에서 정한 경계를 받는다. 경계의 양끝도 중간 구간에 포함한다."""
        if not 0 <= reject_below < accept_above <= 1:
            raise ValueError("캐스케이드의 거절 경계는 승인 경계보다 낮아야 합니다.")
        self.first = first
        self.second = second
        self.reject_below = reject_below
        self.accept_above = accept_above
        self.classes_ = np.array([0, 1])

    def predict_scores(self, frame):
        """낮은 1차 점수는 -1로 거절하고, 애매한 행만 잘라 2차 모델에 보낸다.
        -1은 확률이 아니라 강제 거절 표시다. 최종 채택선이 0이어도 이 행은 승인하지 않는다."""
        scores = self.first.predict_proba(frame)[:, 1].copy()
        middle = (scores >= self.reject_below) & (scores <= self.accept_above)
        rejected = scores < self.reject_below
        if middle.any():
            subset = frame.iloc[np.flatnonzero(middle)] if hasattr(frame, "iloc") else frame[middle]
            scores[middle] = self.second.predict_proba(subset)[:, 1]
        scores[rejected] = -1.
        return scores

    def stage2_count(self, frame):
        """2차 계산이 필요한 행 수를 센다. 정답 y는 보지 않고 1차 모델의 점수만 사용한다."""
        scores = self.first.predict_proba(frame)[:, 1]
        return int(((scores >= self.reject_below) & (scores <= self.accept_above)).sum())

    def predict_proba(self, frame):
        """MLflow 등의 표준 도구에는 거절 점수를 0 확률로 표시한다.
        캐스케이드 최종 채택 평가에는 강제 거절을 보존하는 predict_scores를 사용한다."""
        scores = np.clip(self.predict_scores(frame), 0, 1)
        return np.column_stack([1 - scores, scores])

    def predict(self, frame):
        """일반 분류 도구와의 호환용이다. 실험의 실제 통과선은 validation에서 별도로 선택한다."""
        return (self.predict_scores(frame) >= .5).astype(int)
