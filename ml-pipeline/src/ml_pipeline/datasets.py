"""Kedro가 자료를 읽고 저장하는 방법을 정의한다.
Parquet는 작은 행 묶음으로, NumPy 벡터는 디스크 메모리 맵으로 다루어 RAM 사용량을 줄인다."""

from collections.abc import Iterable
import logging
import json
from pathlib import Path
import tempfile

from kedro.io import AbstractDataset
import pandas as pd
import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

from ml_pipeline.pipelines.data_processing.nodes import SHOP_ENTITIES

logger = logging.getLogger(__name__)


class CacheProvenanceDataset(AbstractDataset):
    """캐시 생성 기록을 저장한다. 예전 캐시에 기록이 없으면 빈 사전을 반환한다.
    빈 기록은 '확인 불가'라는 뜻이다. 빠른 연구 학습은 가능하나 운영 승격은 막힌다."""

    def __init__(self, filepath: str):
        """작은 JSON 파일의 위치를 기억한다."""
        self._filepath = Path(filepath)

    def load(self):
        """기록이 있으면 읽고, 없으면 과거 생성 버전을 추측하지 않는다."""
        return json.loads(self._filepath.read_text(encoding="utf-8")) if self._filepath.is_file() else {}

    def save(self, data):
        """임시 파일을 완성한 뒤 교체한다. 불완전한 JSON이 생성 기록으로 사용되지 않게 한다."""
        self._filepath.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=self._filepath.parent, delete=False, suffix=".tmp") as stream:
            temporary = Path(stream.name)
        try:
            temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
            temporary.replace(self._filepath)
        finally:
            temporary.unlink(missing_ok=True)

    def _exists(self):
        """실제 생성 기록 파일이 있는지 알려준다."""
        return self._filepath.is_file()

    def _describe(self):
        """저장 위치와 과거 기록 부재 시의 동작을 표시한다."""
        return {"filepath": str(self._filepath), "missing": "unknown provenance"}


class ParquetBatchSource:
    """Parquet를 여러 번 다시 읽을 수 있는 자료 입구.
    표본 선택이 두 번 훑더라도 전체 자료를 하나의 큰 표로 만들지 않는다."""

    def __init__(self, filepath: Path, batch_size: int):
        """입력: Parquet 위치와 한 번에 읽을 행 수.
        파일을 아직 펼치지 않고, 다음 읽기에 필요한 정보만 기억한다."""
        self.filepath = filepath
        self.batch_size = batch_size

    def iter_batches(self, columns=None):
        """입력: 필요한 컬럼 목록. 생략하면 전체 컬럼을 읽는다.
        처리: Parquet를 정해진 행 수씩 읽어 pandas 표로 바꾼다.
        출력: 작은 표들이 순서대로 나온다. 읽기가 끝나면 파일을 닫는다."""
        with pq.ParquetFile(self.filepath) as parquet:
            for batch in parquet.iter_batches(batch_size=self.batch_size, columns=columns):
                yield batch.to_pandas()

    def __iter__(self):
        """for 문으로 이 자료를 읽으면 iter_batches를 사용하도록 연결한다.
        한 행씩이 아니라 작은 표 하나씩 나온다."""
        return self.iter_batches()


class NumpyMemmapDataset(AbstractDataset):
    """임베딩 배열을 .npy 파일로 저장하고 읽기 전용 메모리 맵으로 여는 데이터셋.
    메모리 맵은 파일의 필요한 부분을 읽는 방식이다."""

    def __init__(self, filepath: str):
        """입력: NumPy 파일 저장 위치.
        이 위치를 기억해 load와 save가 같은 파일을 사용하게 한다."""
        self._filepath = Path(filepath)

    def load(self):
        """출력: 디스크 파일에 연결된 읽기 전용 NumPy 배열.
        전체 배열 복사를 줄이고, pickle 형식의 객체는 읽지 않도록 한다."""
        return np.load(self._filepath, mmap_mode="r", allow_pickle=False)

    def save(self, data):
        """입력: 저장할 숫자 배열.
        처리: 임시 파일에 끝까지 저장한 뒤 최종 파일로 교체한다.
        출력: 완성된 .npy 파일. 실패하면 임시 파일을 지워 중간 결과가 남지 않게 한다."""
        self._filepath.parent.mkdir(parents=True, exist_ok=True)
        staging = None
        try:
            with tempfile.NamedTemporaryFile(dir=self._filepath.parent, suffix=".tmp", delete=False) as temporary:
                staging = Path(temporary.name)
                np.save(temporary, data, allow_pickle=False)
            # 자료 저장에 성공한 뒤에만 기존 결과 파일을 교체한다.
            staging.replace(self._filepath)
        finally:
            if staging is not None:
                staging.unlink(missing_ok=True)

    def _exists(self):
        """저장 경로에 실제 파일이 있는지 True/False로 알려 준다.
        Kedro가 데이터 존재 여부를 확인할 때 사용한다."""
        return self._filepath.is_file()

    def _describe(self):
        """파일 위치와 읽기 방식을 사전으로 반환한다.
        Kedro의 데이터셋 정보 표시를 위한 설명이며 배열을 읽는 작업은 아니다."""
        return {"filepath": str(self._filepath), "mmap_mode": "r"}


class ParquetBatchDataset(AbstractDataset):
    """문의·답변 표를 작은 묶음으로 저장하고 다시 읽는 데이터셋.
    끝까지 저장에 성공했을 때만 기존 결과 파일을 새 파일로 교체한다."""

    def __init__(self, filepath: str, batch_size: int = 10000, clean: bool = False):
        """입력: 저장 위치, 한 묶음의 행 수, 의도 정리 완료 여부 clean.
        처리: 배치 크기를 확인하고 기본 컬럼의 문자열·숫자·참거짓 타입을 준비한다.
        clean=True면 intent_clean도 기본 저장 구조에 포함한다."""
        if batch_size < 1:
            raise ValueError("batch_size must be positive")
        self._filepath = Path(filepath)
        self._batch_size = batch_size
        fields = [
            ("consult_id", pa.string()), ("qa_id", pa.string()), ("split", pa.string()),
            ("category", pa.string()), ("seq", pa.float64()),
            ("intent", pa.string()), ("sentiment", pa.string()),
            ("text", pa.string()), ("reply", pa.string()),
            *[(f"ent_{entity}", pa.string()) for entity in SHOP_ENTITIES],
            ("reply_tmpl", pa.string()), ("reply_has_fact", pa.bool_()),
            ("norm", pa.string()),
        ]
        if clean:
            fields.append(("intent_clean", pa.string()))
        self._schema = pa.schema(fields)

    def load(self) -> ParquetBatchSource:
        """출력: ParquetBatchSource.
        지금 전체 표를 읽지 않고, 필요한 컬럼을 작은 묶음으로 읽을 입구를 돌려준다."""
        return ParquetBatchSource(self._filepath, self._batch_size)

    def save(self, data: Iterable[pd.DataFrame]) -> None:
        """입력: 작은 pandas 표들을 차례로 내놓는 반복자.
        처리: 첫 묶음의 실제 컬럼과 타입 정보를 보고 저장 구조를 정한다.
        원래 컬럼 타입·새 컬럼 타입을 유지하며 각 묶음을 임시 Parquet에 이어 쓴다.
        모든 묶음의 컬럼 구성이 같은지 확인하고, 끝나면 임시 파일을 최종 경로로 교체한다.
        출력: 완성된 Parquet. 중간에 오류가 나면 기존 결과 파일을 그대로 유지한다.
        마지막에는 writer·입력 반복자를 닫고 임시 파일을 정리한다."""
        self._filepath.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(
            dir=self._filepath.parent, prefix=f".{self._filepath.name}.",
            suffix=".tmp", delete=False,
        ) as temporary:
            staging = Path(temporary.name)
        iterator = iter(data)
        rows = 0
        writer = None
        try:
            for frame in iterator:
                if writer is None:
                    # 이름을 바꾼 컬럼과 새 컬럼의 타입 메모를 읽어 첫 배치가 비어 있어도 타입을 유지한다.
                    sources = frame.attrs.get("column_sources", {})
                    types = frame.attrs.get("column_types", {})
                    inferred = pa.Schema.from_pandas(frame, preserve_index=False)
                    fields = []
                    for name in frame.columns:
                        source = sources.get(name, name)
                        dtype = (self._schema.field(source).type if source in self._schema.names
                                 else pa.type_for_alias(types[name]) if name in types
                                 else inferred.field(name).type)
                        fields.append(pa.field(name, dtype))
                    schema = pa.schema(fields)
                    writer = pq.ParquetWriter(staging, schema, compression="zstd")
                if list(frame.columns) != schema.names:
                    raise ValueError("배치 사이에서 결과 컬럼 구성이 달라졌습니다.")
                table = pa.Table.from_pandas(frame, schema=schema, preserve_index=False)
                writer.write_table(table, row_group_size=self._batch_size)
                previous = rows
                rows += len(frame)
                if rows // 100000 > previous // 100000:
                    logger.info("%s: %s행 저장 중", self._filepath, f"{rows:,}")
            if writer is None:
                writer = pq.ParquetWriter(staging, self._schema, compression="zstd")
            writer.close()
            writer = None
            # 자료 저장에 성공한 뒤에만 기존 결과 파일을 교체한다.
            staging.replace(self._filepath)
            logger.info("%s: %s행 저장 완료", self._filepath, f"{rows:,}")
        finally:
            if writer is not None:
                writer.close()
            if hasattr(iterator, "close"):
                iterator.close()
            staging.unlink(missing_ok=True)

    def _exists(self) -> bool:
        """저장 경로에 Parquet 파일이 있는지 True/False로 확인한다."""
        return self._filepath.is_file()

    def _describe(self) -> dict:
        """Kedro가 표시할 파일 위치와 배치 크기를 사전으로 반환한다."""
        return {"filepath": str(self._filepath), "batch_size": self._batch_size}


class ReportBundleDataset(AbstractDataset):
    """여러 그림·표·설명서를 하나의 보고서 폴더로 저장한다.
    새 묶음을 임시 폴더에서 완성한 뒤 교체하므로 파일 저장 실패 시 이전 보고서를 보존한다."""

    def __init__(self, filepath: str):
        """입력: 보고서 폴더 경로. 일반 파일처럼 Catalog의 filepath로 설정한다."""
        self._filepath = Path(filepath)

    def load(self):
        """저장된 보고서의 파일 목록을 읽는다. 그림 전체를 메모리에 올리지 않는다."""
        import json
        return json.loads((self._filepath / "manifest.json").read_text(encoding="utf-8"))

    def save(self, data):
        """입력: 파일 이름 → 표·바이트·문자열·JSON 값의 사전.
        CSV는 Excel용 UTF-8 BOM, JSON은 NaN 없는 형식으로 저장한다.
        하위 경로나 외부 경로를 파일 이름으로 허용하지 않는다."""
        import json
        import shutil
        import uuid
        self._filepath.parent.mkdir(parents=True, exist_ok=True)
        staging = Path(tempfile.mkdtemp(dir=self._filepath.parent, prefix=".report-"))
        backup = self._filepath.with_name(f".{self._filepath.name}-{uuid.uuid4().hex}.old")
        try:
            for name, value in data.items():
                if Path(name).name != name or name in {".", "..", "manifest.json"} or "\\" in name:
                    raise ValueError("보고서 파일 이름에는 경로를 넣을 수 없습니다.")
                target = staging / name
                if isinstance(value, pd.DataFrame):
                    value.to_csv(target, index=False, encoding="utf-8-sig")
                elif isinstance(value, bytes):
                    target.write_bytes(value)
                elif isinstance(value, str):
                    target.write_text(value, encoding="utf-8")
                else:
                    target.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
            (staging / "manifest.json").write_text(json.dumps({"files": sorted(data)}, ensure_ascii=False), encoding="utf-8")
            if self._filepath.exists():
                self._filepath.rename(backup)
            try:
                staging.rename(self._filepath)
            except Exception:
                if backup.exists():
                    backup.rename(self._filepath)
                raise
            shutil.rmtree(backup, ignore_errors=True)
        finally:
            shutil.rmtree(staging, ignore_errors=True)

    def _exists(self):
        """완성된 보고서 목록이 있는지 확인한다."""
        return (self._filepath / "manifest.json").is_file()

    def _describe(self):
        """Kedro 화면에 보고서 폴더 위치를 알려 준다."""
        return {"filepath": str(self._filepath)}
