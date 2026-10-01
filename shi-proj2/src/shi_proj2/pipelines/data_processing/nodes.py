"""
This is a boilerplate pipeline 'data_processing'
generated using Kedro 0.19.15
"""

import logging

import pandas as pd

logger = logging.getLogger(__name__)


def add_exam_grade(df: pd.DataFrame, score_column: str, grade_column: str, labels: list[str]) -> pd.DataFrame:
    """회차 안에서 시험 점수 순위를 3등분해 등급을 붙인다. 동점은 행 순서로 나눠 등급 크기를 맞춘다."""
    out = df.copy()
    rank = out.groupby("Session")[score_column].rank(method="first", pct=True)
    out[grade_column] = pd.cut(rank, bins=len(labels), labels=labels).astype(str)
    return out


def prepare_experiment_data(raw: pd.DataFrame, params: dict) -> tuple[pd.DataFrame, dict]:
    df = raw[raw["Honors"] == 0] if params["main_sample_only"] else raw
    df = add_exam_grade(df, params["exam_score_column"], params["grade_column"], params["grade_labels"])

    students = df.drop_duplicates("Student ID")
    summary = {
        "rows": len(df),
        "students": int(df["Student ID"].nunique()),
        "classes": int(df["Class"].nunique()),
        "students_per_arm": students["Treatment arm"].value_counts().to_dict(),
        "missing": {k: int(v) for k, v in df.isna().sum().items() if v > 0},
        "grade_ratio_pct": (df[params["grade_column"]].value_counts(normalize=True) * 100).round(1).to_dict(),
    }
    logger.info("실험 데이터: %s", summary)
    return df.reset_index(drop=True), summary
