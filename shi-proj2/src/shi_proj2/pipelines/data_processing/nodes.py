"""
This is a boilerplate pipeline 'data_processing'
generated using Kedro 0.19.15
"""

import logging

import pandas as pd

logger = logging.getLogger(__name__)


def translate_columns(df: pd.DataFrame, column_map: dict) -> pd.DataFrame:
    return df.rename(columns=column_map)


def make_dependency_target(df: pd.DataFrame, target: dict) -> tuple[pd.DataFrame, dict]:
    labels = target["labels"]
    grade = pd.cut(df[target["source_column"]], bins=target["bins"], labels=labels)
    if grade.isna().any():
        raise ValueError(f"{target['source_column']}에 구간 밖 값이 있습니다: {df.loc[grade.isna(), target['source_column']].unique()}")

    out = df.copy()
    out[target["name"]] = grade.astype(str)

    counts = out[target["name"]].value_counts().reindex(labels)
    distribution = {
        label: {"count": int(counts[label]), "ratio_pct": round(100 * float(counts[label]) / len(out), 1)}
        for label in labels
    }
    logger.info("%s 분포: %s", target["name"], distribution)
    return out, distribution
