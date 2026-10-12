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


def voting_scores(probabilities, weights, vote_threshold=.5, tie_policy="reject"):
    """확률을 표로 바꾼 뒤 가중 다수결한다. 과반 미달·거절 동점은 -1로 남긴다.
    -1 표시 덕분에 최종 채택선을 낮춰도 다수결에서 거절한 문의가 살아나지 않는다."""
    weights = np.asarray(weights, dtype=float)
    if probabilities.ndim != 2 or probabilities.shape[1] != len(weights) or not len(weights) or not np.isfinite(weights).all() or (weights <= 0).any():
        raise ValueError("투표 모델마다 양수 가중치가 필요합니다.")
    if not 0 < vote_threshold < 1 or tie_policy not in {"reject", "accept"}:
        raise ValueError("투표 기준과 동점 처리 방법을 확인하세요.")
    scores = (probabilities >= vote_threshold) @ (weights / weights.sum())
    tied = np.isclose(scores, .5, rtol=0, atol=1e-12)
    accepted = (scores > .5) & ~tied
    if tie_policy == "accept":
        accepted |= tied
    return np.where(accepted, scores, -1.)


class HardVotingClassifier(SoftVotingClassifier):
    """모델의 예/아니오 표를 합치는 병렬 구조. 확률 평균과 다른 계산을 한다."""

    def __init__(self, models, weights, vote_threshold=.5, tie_policy="reject"):
        """표로 바꿀 기준과 동점 처리까지 저장하여 다른 PC에서도 같은 구조를 복원한다."""
        super().__init__(models, weights)
        self.vote_threshold = vote_threshold
        self.tie_policy = tie_policy

    def predict_scores(self, frame):
        """모든 부품을 계산하되 과반 미달은 최종 채택선과 관계없이 거절한다."""
        probabilities = np.column_stack([model.predict_proba(frame)[:, 1] for model in self.models])
        return voting_scores(probabilities, self.weights, self.vote_threshold, self.tie_policy)

    def predict_proba(self, frame):
        """표준 도구에는 득표 비율을 표시한다. 거절 보존은 predict_scores로 평가한다."""
        scores = np.clip(self.predict_scores(frame), 0, 1)
        return np.column_stack([1 - scores, scores])

    def predict(self, frame):
        """가중 다수결의 결과 이름표. 실제 추천에는 val에서 정한 채택선도 적용한다."""
        return (self.predict_scores(frame) >= .5).astype(int)


def cascade_gate(scores, boundaries, routing):
    """다음 모델로 넘길 행과 강제 거절 행을 정한다. 정답 이름표는 사용하지 않는다."""
    low, high = boundaries
    # 한쪽 경계만 쓰는 정책에서는 반대쪽 값이 판단·검사에 관여하지 않는다.
    if routing == "uncertain" and not 0 <= low < high <= 1:
        raise ValueError("캐스케이드 경계는 0 ≤ 하한 < 상한 ≤ 1이어야 합니다.")
    if routing == "below_accept" and not 0 <= high <= 1:
        raise ValueError("캐스케이드 상한은 0~1 사이입니다.")
    if routing == "above_reject" and not 0 <= low <= 1:
        raise ValueError("캐스케이드 하한은 0~1 사이입니다.")
    if routing == "uncertain":
        return (scores >= low) & (scores <= high), scores < low
    if routing == "below_accept":
        return scores <= high, np.zeros(len(scores), dtype=bool)
    if routing == "above_reject":
        return scores >= low, scores < low
    raise ValueError("지원하지 않는 캐스케이드 넘김 규칙입니다.")


def cascade_trace(probabilities, boundaries, routing, keep=None):
    """val에서 미리 구한 점수로 단계 규칙만 비교한다. 학습/테스트 정답은 받지 않는다.
    반환: 최종 점수와 각 단계가 실제로 받은 후보 수. 빠져나간 행은 다음 단계에서 바뀌지 않는다."""
    if probabilities.ndim != 2 or len(boundaries) != probabilities.shape[1] - 1:
        raise ValueError("단계 수와 단계 사이 경계 수가 다릅니다.")
    active = np.ones(len(probabilities), dtype=bool) if keep is None else np.asarray(keep, dtype=bool).copy()
    result = np.zeros(len(probabilities), dtype=float)
    counts = []
    for stage in range(probabilities.shape[1]):
        counts.append(int(active.sum()))
        result[active] = probabilities[active, stage]
        if stage == probabilities.shape[1] - 1:
            break
        next_rows, rejected = cascade_gate(result, boundaries[stage], routing)
        result[active & rejected] = -1.
        active &= next_rows
    return result, counts


class CascadeChainClassifier(ClassifierMixin, BaseEstimator):
    """2~4개 모델을 순서대로 연결한다. 각 단계에서 필요한 문의만 다음 모델에 보낸다."""

    def __init__(self, models, boundaries, routing="uncertain"):
        """단계 순서·단계별 경계·넘김 규칙을 저장한다. 부품은 모두 T로 따로 학습한 모델이다."""
        if not 2 <= len(models) <= 4 or len(boundaries) != len(models) - 1:
            raise ValueError("캐스케이드는 2~4개 모델과 단계 수−1개 경계가 필요합니다.")
        for pair in boundaries:
            cascade_gate(np.array([]), pair, routing)
        self.models = models
        self.first, self.second = models[:2]
        self.boundaries = boundaries
        self.routing = routing
        self.classes_ = np.array([0, 1])

    def _run(self, frame):
        """전체 입력을 다시 계산하지 않는다. 현재 단계에 남은 행만 잘라 부품에 전달한다."""
        active = np.arange(len(frame))
        result = np.zeros(len(frame), dtype=float)
        counts = []
        for stage, model in enumerate(self.models):
            counts.append(len(active))
            if not len(active):
                continue
            subset = frame.iloc[active] if hasattr(frame, "iloc") else frame[active]
            scores = model.predict_proba(subset)[:, 1]
            result[active] = scores
            if stage < len(self.models) - 1:
                next_rows, rejected = cascade_gate(scores, self.boundaries[stage], self.routing)
                result[active[rejected]] = -1.
                active = active[next_rows]
        return result, counts

    def predict_scores(self, frame):
        """높은 점수로 조기 종료한 행은 그 단계 점수를 쓰고, 마지막까지 간 행은 마지막 점수를 쓴다."""
        return self._run(frame)[0]

    def stage_counts(self, frame):
        """단계마다 받은 행 수를 실제 넘김 규칙으로 센다. 3·4차 비용도 보고서에 남긴다."""
        return self._run(frame)[1]

    def stage2_count(self, frame):
        """옛 2차 호출 지표와 호환한다. 전체 단계별 지표는 stage_counts에 있다."""
        return self.stage_counts(frame)[1]

    def predict_proba(self, frame):
        """표준 도구용 점수. 최종 채택에는 강제 거절 표시를 보존하는 predict_scores를 사용한다."""
        scores = np.clip(self.predict_scores(frame), 0, 1)
        return np.column_stack([1 - scores, scores])

    def predict(self, frame):
        """일반 분류 도구용 이름표. 추천 채택선은 validation에서 따로 정한다."""
        return (self.predict_scores(frame) >= .5).astype(int)
