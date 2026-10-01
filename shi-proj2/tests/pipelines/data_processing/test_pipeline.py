"""
This is a boilerplate test file for pipeline 'data_processing'
generated using Kedro 0.19.15.
Please add your pipeline tests here.

Kedro recommends using `pytest` framework, more info about it can be found
in the official documentation:
https://docs.pytest.org/en/latest/getting-started.html
"""

import pandas as pd
import pytest

from shi_proj2.pipelines.data_processing.nodes import make_dependency_target

TARGET = {
    "source_column": "체감_AI_의존도",
    "name": "AI_의존_등급",
    "bins": [0, 3, 6, 10],
    "labels": ["낮음", "보통", "높음"],
}


def test_dependency_target_boundaries():
    df = pd.DataFrame({"체감_AI_의존도": list(range(1, 11))})
    out, distribution = make_dependency_target(df, TARGET)
    assert out["AI_의존_등급"].tolist() == ["낮음"] * 3 + ["보통"] * 3 + ["높음"] * 4
    assert distribution["높음"] == {"count": 4, "ratio_pct": 40.0}


def test_dependency_target_rejects_out_of_range():
    with pytest.raises(ValueError):
        make_dependency_target(pd.DataFrame({"체감_AI_의존도": [0, 11]}), TARGET)
