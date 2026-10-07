"""데이터를 바꾸지 않고 품질·분포를 살펴보는 EDA 서버 기능.
파일 앞부분의 제한된 행만 읽어 메모리 사용량을 줄이고, 표본 범위를 결과에 함께 표시한다."""

from datetime import datetime, timezone
from importlib.resources import files
import json
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow.parquet as pq

from ml_pipeline.preprocessing.columns import csv_settings, open_csv


def number(value):
    """입력: 통계 값.
    처리: 유한한 숫자는 소수점 6자리로 반올림하고 NaN·무한대는 None으로 바꾼다.
    출력: 브라우저가 JSON으로 읽을 수 있는 숫자 또는 빈 값."""
    return round(float(value), 6) if pd.notna(value) and np.isfinite(value) else None


def distribution(values):
    """입력: 숫자나 숫자로 바꿀 값들의 목록.
    처리: 변환 실패·무한대·결측값을 제외하고 히스토그램과 요약 통계를 계산한다.
    출력: 유효값 수, 구간별 건수, 평균·중앙값·사분위·표준편차·IQR 밖 값 수.
    IQR은 가운데 50%의 범위이며 그 범위 밖 값은 이상치 후보이지 자동 삭제 대상이 아니다."""
    values = pd.to_numeric(values, errors="coerce").replace([np.inf, -np.inf], np.nan).dropna()
    if values.empty:
        return {"count": 0, "histogram": [], "summary": {}}
    counts, edges = np.histogram(values, bins=16 if values.nunique() > 1 else 1)
    q1, q3 = values.quantile(.25), values.quantile(.75)
    return {
        "count": len(values),
        "histogram": [{"low": number(edges[i]), "high": number(edges[i + 1]), "count": int(count)}
                      for i, count in enumerate(counts)],
        "summary": {"min": number(values.min()), "q1": number(q1), "median": number(values.median()),
                    "mean": number(values.mean()), "q3": number(q3), "max": number(values.max()),
                    "std": number(values.std()),
                    "iqr_outliers": int(((values < q1 - 1.5 * (q3 - q1)) | (values > q3 + 1.5 * (q3 - q1))).sum())},
    }


def profile(frame):
    """입력: 분석할 표본 표 frame.
    처리: 컬럼별 결측·공백·고유값·반복값·상위값과 글자 수 분포를 계산한다.
    비결측값의 90% 이상을 숫자로 읽을 수 있으면 숫자 분포도 계산한다.
    숫자로 읽힌 ID·번호를 상관 계산에서 제외하고 기본 문장 길이와 함께 최대 10개를 비교한다.
    출력: 통계, Pearson 상관계수와 함께 관측된 행 수, 앞 10행.
    모든 통계는 받은 표본 범위 기준이며 모집단 전체의 통계나 인과관계를 뜻하지 않는다."""
    columns, numeric = [], {}
    for name in frame.columns:
        series = frame[name]
        text = series.astype("string")
        missing = series.isna() | text.str.strip().eq("").fillna(False)
        present = series[~missing]
        labels = present.astype(str)
        counts = labels.value_counts()
        values = pd.to_numeric(present, errors="coerce").replace([np.inf, -np.inf], np.nan)
        is_numeric = bool(len(present) and values.notna().mean() >= .9 and not pd.api.types.is_bool_dtype(series))
        column = {"name": str(name), "dtype": str(series.dtype), "missing": int(missing.sum()),
                  "missing_rate": number(missing.mean()) if len(frame) else 0,
                  "unique": int(labels.nunique()), "repeated": int(labels.duplicated().sum()),
                  "top": [{"label": str(label), "count": int(count)} for label, count in counts.head(12).items()],
                  "other": int(counts.iloc[12:].sum()),
                  "length": distribution(text[~missing].str.len()),
                  "numeric": distribution(values) if is_numeric else None}
        columns.append(column)
        # Identifiers are numeric-looking labels, not quantitative features.
        if is_numeric and not any(token in str(name).lower() for token in ("id", "번호")):
            numeric[str(name)] = pd.to_numeric(series, errors="coerce").replace([np.inf, -np.inf], np.nan)
    preferred = [column for column in columns if column["name"] in ("text", "reply", "발화문", "문의", "답변")]
    for column in preferred:
        name = column["name"]
        text = frame[name].astype("string")
        numeric[f"글자 수 · {name}"] = text.str.len().astype(float).mask(text.str.strip().eq("").fillna(False))
    # 상관계수 표는 최대 10개 컬럼만 그려 화면과 계산 범위를 제한한다.
    selected = list(numeric)[-10:]
    matrix = pd.DataFrame({name: numeric[name] for name in selected})
    correlation = matrix.corr(min_periods=3)
    pairs = [[int((matrix[a].notna() & matrix[b].notna()).sum()) for b in selected] for a in selected]
    return {
        "rows": len(frame), "columns": columns, "column_count": len(columns),
        "missing_cells": sum(column["missing"] for column in columns),
        "duplicate_rows": int(frame.duplicated().sum()),
        "correlation": {"columns": selected, "values": [[number(value) for value in row] for row in correlation.to_numpy()], "pairs": pairs},
        "sample": json.loads(frame.head(10).to_json(orient="split", force_ascii=False)),
    }


class EDA:
    """편집기의 경로·설정 정보를 이용해 분석 자료를 찾고 표본·보고서를 읽는 객체."""
    def __init__(self, editor):
        """입력: Editor 객체.
        새로운 임의 경로를 받는 대신 기존 프로젝트의 자료·설정 위치를 공유한다."""
        self.editor = editor

    def datasets(self):
        """원천 CSV, 기본 문의·답변 결과, 완료된 웹 실행을 분석 선택 목록으로 만든다.
        사용 가능한 실제 파일만 넣고 최근 웹 실행은 최대 20개 기록에서 찾는다."""
        entries = []
        for index, entry in enumerate(self.editor.sources()):
            entries.append({"id": f"raw:{index}", "label": "원천 · " + Path(entry.get("archive", entry.get("path"))).name + " / " + entry["member"],
                            "kind": "csv", "entry": entry, "unit": "발화 행"})
        catalog = self.editor.configuration()["catalog"]
        for key, label in (("shop_qa", "문의·답변 연결 후"), ("shop_qa_clean", "기본 전처리 완료")):
            path = self.editor.project / catalog[key]["filepath"]
            if path.is_file():
                entries.append({"id": key, "label": label, "kind": "parquet", "path": path, "unit": "문의·답변 쌍"})
        records = sorted(self.editor.jobs.glob("*/job.json"), key=lambda path: path.stat().st_mtime, reverse=True)[:20]
        for record in records:
            state = json.loads(record.read_text())
            path = record.parent / "03_primary/shop_qa_clean.parquet"
            if state.get("status") == "completed" and path.is_file():
                entries.append({"id": f"job:{record.parent.name}", "label": f"웹 전처리 · {state.get('created', '')} · {record.parent.name[:8]}",
                                "kind": "parquet", "path": path, "unit": "문의·답변 쌍"})
        return entries

    def analyze(self, dataset_id, limit=10000):
        """입력: 등록된 자료 ID와 최대 분석 행 수(2,000·10,000·50,000).
        처리: CSV는 제한보다 한 행 더 읽어 잘림 여부를 확인한다.
        Parquet는 메타데이터로 전체 행 수를 읽고 최대 5,000행씩 필요한 표본만 읽는다.
        출력: 표본 통계와 자료 ID·분석 시각·파일 수정 시각·표본 범위.
        큰 CSV의 전체 행 수는 미집계로 남기며, 파일 앞부분 표본은 무작위 표본이 아니다."""
        if type(limit) is not int or limit not in (2000, 10000, 50000):
            raise ValueError("분석 행 수는 2,000·10,000·50,000 중에서 선택하세요.")
        entry = next((item for item in self.datasets() if item["id"] == dataset_id), None)
        if entry is None:
            raise ValueError("등록된 데이터셋을 선택하세요.")
        total = None
        if entry["kind"] == "csv":
            options, _ = csv_settings(self.editor.config())
            # 한 행 더 읽어서 표본이 잘렸는지 확인한다. 전체 CSV 행 수를 추정해 표시하지 않는다.
            with open_csv(entry["entry"]) as stream:
                frame = pd.read_csv(stream, nrows=limit + 1, **options)
            if len(frame) <= limit:
                total = len(frame)
            truncated = len(frame) > limit
            frame = frame.head(limit)
            path = Path(entry["entry"].get("archive", entry["entry"].get("path")))
        else:
            path = entry["path"]
            with pq.ParquetFile(path) as parquet:
                total = parquet.metadata.num_rows
                frames, remaining = [], limit
                for batch in parquet.iter_batches(batch_size=min(limit, 5000)):
                    frames.append(batch.slice(0, remaining).to_pandas())
                    remaining -= len(frames[-1])
                    if not remaining:
                        break
                frame = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame(columns=parquet.schema_arrow.names)
            truncated = total > len(frame)
        if len(frame.columns) > 200:
            raise ValueError("웹 분석은 최대 200개 컬럼을 지원합니다.")
        result = profile(frame)
        result.update(dataset={key: entry[key] for key in ("id", "label", "kind", "unit")}, total_rows=total,
                      truncated=truncated, limit=limit, sampling="파일 앞부분의 연속 행 (무작위 표본 아님)",
                      file_modified=datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).isoformat(),
                      analyzed_at=datetime.now(timezone.utc).isoformat())
        return result

    def reports(self):
        """기존에 저장된 테스트 요약·방법 비교·검증 임계값 곡선을 읽는다.
        없는 보고서는 None으로 반환하며 학습이나 평가를 새로 실행하지 않는다.
        CSV 보고서는 화면용으로 최대 1,000행을 읽는다."""
        catalog = self.editor.configuration()["catalog"]
        result = {"metrics": None, "comparison": None, "curves": None, "full_eda": None, "research": None, "ablation": None, "files": []}
        for key, target in (("test_metrics", "metrics"), ("test_comparison", "comparison"), ("val_curves", "curves")):
            path = self.editor.project / catalog[key]["filepath"]
            if path.is_file():
                if target == "metrics":
                    result[target] = json.loads(path.read_text())
                else:
                    frame = pd.read_csv(path, nrows=1000)
                    result[target] = json.loads(frame.to_json(orient="records", force_ascii=False))
        # 전체 분석과 비교 보고서는 웹 표본 분석과 구별한다. 조회 중에는 학습하지 않는다.
        for key, target in (("eda_summary", "full_eda"), ("model_comparison", "research"), ("model_ablation", "ablation")):
            if key not in catalog:
                continue
            path = self.editor.project / catalog[key]["filepath"]
            if path.is_file():
                result[target] = json.loads(path.read_text(encoding="utf-8")) if target == "full_eda" else json.loads(pd.read_csv(path, nrows=1000).to_json(orient="records", force_ascii=False))
        for group, key in (("eda", "eda_report"), ("research", "experiment_report")):
            if key not in catalog:
                continue
            root = self.editor.project / catalog[key]["filepath"]
            manifest = root / "manifest.json"
            if manifest.is_file():
                for name in json.loads(manifest.read_text(encoding="utf-8"))["files"]:
                    self.report_file(group, name)
                    result["files"].append({"group": group, "name": name})
        return result

    def report_file(self, group, name):
        """보고서 목록에 있는 PNG·CSV·Markdown·JSON만 조회한다.
        사용자 입력을 임의 파일 경로로 사용하지 않고, 폴더 이탈과 심볼릭 링크 이탈을 막는다."""
        keys = {"eda": "eda_report", "research": "experiment_report"}
        if group not in keys or Path(name).name != name or "\\" in name or Path(name).suffix not in {".png", ".csv", ".md", ".json"}:
            raise ValueError("허용된 보고서 파일을 선택하세요.")
        catalog = self.editor.configuration()["catalog"]
        root = (self.editor.project / catalog[keys[group]]["filepath"]).resolve()
        manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
        target = (root / name).resolve()
        if name not in manifest["files"] or not target.is_relative_to(root) or not target.is_file():
            raise ValueError("보고서 목록에 없는 파일입니다.")
        return target


def register_eda(app, editor, checked):
    """EDA 화면과 데이터 목록·통계·모델 보고서 조회 API를 앱에 연결한다.
    주소가 /editor 아래에 있으므로 편집기의 접근 검사도 함께 적용된다."""
    from fastapi.responses import HTMLResponse

    service = EDA(editor)

    @app.get("/editor/eda", response_class=HTMLResponse)
    def page():
        """EDA 화면의 HTML 파일을 반환한다. 실제 그래프 값은 별도 조회 API에서 읽는다."""
        return files("ml_pipeline.resources").joinpath("eda.html").read_text()

    @app.get("/editor/api/eda/datasets")
    def datasets():
        """화면 선택 목록에 필요한 자료 ID·이름·형식·행 단위를 반환한다."""
        return [{key: item[key] for key in ("id", "label", "kind", "unit")} for item in checked(service.datasets)]

    @app.get("/editor/api/eda/profile")
    def analyze(dataset: str, limit: int = 10000):
        """화면에서 선택한 자료와 행 수 제한을 확인하고 표본 통계를 반환한다."""
        return checked(service.analyze, dataset, limit)

    @app.get("/editor/api/eda/reports")
    def reports():
        """저장된 모델 평가 보고서를 조회해 EDA 화면에 보낸다."""
        return checked(service.reports)

    @app.get("/editor/api/eda/files/{group}/{name}")
    def report_file(group: str, name: str):
        """완성된 보고서의 그림은 화면에 표시하고 표·문서는 다운로드한다."""
        from fastapi.responses import FileResponse
        target = checked(service.report_file, group, name)
        return FileResponse(target, media_type="image/png" if target.suffix == ".png" else None,
                            filename=None if target.suffix == ".png" else target.name)
