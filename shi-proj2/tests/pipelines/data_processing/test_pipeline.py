"""
This is a boilerplate test file for pipeline 'data_processing'
generated using Kedro 0.19.15.
Please add your pipeline tests here.

Kedro recommends using `pytest` framework, more info about it can be found
in the official documentation:
https://docs.pytest.org/en/latest/getting-started.html
"""

import pandas as pd

from shi_proj2.pipelines.data_processing.nodes import add_exam_grade, prepare_experiment_data

PARAMS = {"main_sample_only": True, "exam_score_column": "Part3Tot", "grade_column": "exam_grade", "grade_labels": ["하", "중", "상"]}


def test_exam_grade_is_split_within_each_session():
    # 회차 2는 점수가 전부 높지만, 회차 안에서 나누므로 하/중/상이 고르게 나와야 한다.
    df = pd.DataFrame({"Session": [1] * 6 + [2] * 6, "Part3Tot": [0.0, 0.1, 0.2, 0.3, 0.4, 0.5, 0.9, 0.91, 0.92, 0.93, 0.94, 0.95]})
    out = add_exam_grade(df, "Part3Tot", "exam_grade", ["하", "중", "상"])
    for _, part in out.groupby("Session"):
        assert part["exam_grade"].tolist() == ["하", "하", "중", "중", "상", "상"]


def test_prepare_excludes_honors():
    raw = pd.DataFrame({
        "Student ID": [1, 2, 3], "Class": ["a", "a", "b"], "Treatment arm": ["control"] * 3,
        "Session": [1, 1, 1], "Part3Tot": [0.1, 0.5, 0.9], "Honors": [0, 0, 1],
    })
    df, summary = prepare_experiment_data(raw, PARAMS)
    assert set(df["Student ID"]) == {1, 2}
    assert summary["students"] == 2
