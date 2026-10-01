"""Small smoke pipeline for checking the data and execution environment."""

import pandas as pd


def summarize_dataset(data: pd.DataFrame, summary_columns: list[str]) -> dict:
    """Describe the input without modifying the original dataset."""
    missing_columns = sorted(set(summary_columns) - set(data.columns))
    if missing_columns:
        raise ValueError(f"Required columns are missing: {missing_columns}")
    if data.empty:
        raise ValueError("The input dataset is empty.")

    numeric_summary = {}
    for column in summary_columns:
        values = pd.to_numeric(data[column], errors="raise")
        numeric_summary[column] = {
            "mean": float(values.mean()) if values.notna().any() else None,
            "min": float(values.min()) if values.notna().any() else None,
            "max": float(values.max()) if values.notna().any() else None,
        }

    return {
        "row_count": int(len(data)),
        "column_count": int(len(data.columns)),
        "duplicate_row_count": int(data.duplicated().sum()),
        "missing_values": {
            column: int(count) for column, count in data.isna().sum().items()
        },
        "numeric_summary": numeric_summary,
    }
