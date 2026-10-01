"""
This is a boilerplate test file for pipeline 'exam_models'
generated using Kedro 0.19.15.
Please add your pipeline tests here.

Kedro recommends using `pytest` framework, more info about it can be found
in the official documentation:
https://docs.pytest.org/en/latest/getting-started.html
"""

import pandas as pd

from shi_proj2.pipelines.exam_models.nodes import split_by_student


def test_split_keeps_each_student_in_one_set():
    df = pd.DataFrame({"Student ID": [i // 4 for i in range(400)], "x": range(400)})
    params = {"split": {"val_size": 0.15, "test_size": 0.15}, "random_state": 42, "group_column": "Student ID"}
    train, val, test = split_by_student(df, params)
    ids = [set(part["Student ID"]) for part in (train, val, test)]
    assert not (ids[0] & ids[1]) and not (ids[0] & ids[2]) and not (ids[1] & ids[2])
    assert len(train) + len(val) + len(test) == len(df)
