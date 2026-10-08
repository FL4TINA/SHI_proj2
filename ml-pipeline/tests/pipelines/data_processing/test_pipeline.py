"""실제 사용자 자료를 바꾸지 않고 임시 자료로 프로젝트 동작을 확인하는 테스트.
각 test_ 함수 아래에 무엇을 확인하는지 적었다."""

import json
from pathlib import Path
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile

import pandas as pd
from ml_pipeline.pipelines.data_processing.nodes import (
    SHOP_ENTITIES,
    clean_intent_batches,
    clean_intents,
    load_shop_csvs,
    prepare_shop_qa,
    stream_shop_qa,
)
from ml_pipeline.datasets import ParquetBatchDataset
from ml_pipeline.preprocessing.loader import load_method


def turn(seq, speaker, text, consult="1", **entities):
    """작은 테스트용 발화 한 행을 만든다.
    순번·발화자·문장·상담번호를 넣고 가격 같은 엔티티는 필요한 것만 덮어쓴다."""
    row = {
        "QA번호": "1", "QA여부": "q" if speaker.strip() == "c" else "a",
        "상담내순번": str(seq), "발화자": speaker, "발화문": text,
        "카테고리": "식품", "상담번호": consult, "인텐트": "배송문의",
        "감성": "중립", "split": "T",
        **{entity: "" for entity in SHOP_ENTITIES},
    }
    row.update(entities)
    return row


class TestPreprocessing(unittest.TestCase):
    """관련 기능의 테스트를 모은 묶음.
    아래 test_ 함수들이 각각 작은 자료로 한 가지 조건을 확인한다."""
    def test_method_swap_changes_rules_in_both_streaming_and_label_steps(self):
        """검사: 전처리 방법을 교체하면 작은 표와 스트리밍 전체 처리에 같은 규칙이 적용되는가."""
        raw = pd.DataFrame([
            turn(1, "c", "ㅋㅋ  ABC??"),
            turn(2, "s", "3000원입니다.", 가격="3000원"),
        ])
        config = {"method": "minimal", "batch_size": 1}
        expected = prepare_shop_qa(raw, config)
        self.assertEqual(expected.loc[0, "norm"], "ㅋㅋ ABC??")
        self.assertEqual(expected.loc[0, "reply_tmpl"], "3000원입니다.")
        self.assertFalse(expected.loc[0, "reply_has_fact"])
        with tempfile.TemporaryDirectory() as folder:
            with zipfile.ZipFile(Path(folder) / "train.zip", "w") as archive:
                archive.writestr("qa.csv", raw.drop(columns="split").to_csv(index=False).encode("utf-8-sig"))
            config["scratch_dir"] = str(Path(folder) / "scratch")
            batches = list(stream_shop_qa(load_shop_csvs(folder), config))
            pd.testing.assert_frame_equal(pd.concat(batches, ignore_index=True), expected, check_dtype=False)
            cleaned = list(clean_intent_batches(batches, {"배송문의": "배송_질문"}, config))[0]
            self.assertEqual(cleaned.loc[0, "intent_clean"], "배송문의")

    def test_options_custom_method_and_invalid_configuration(self):
        """검사: 전처리 옵션·사용자 예시가 작동하고 잘못된 방법 이름과 설정은 거절되는가."""
        configured = load_method({"method_options": {"lowercase": False, "remove_reactions": False}})
        self.assertEqual(configured.normalize("ㅋㅋ ABC??"), "ㅋㅋABC")
        custom = load_method({"method": "custom_example"})
        qa = prepare_shop_qa(pd.DataFrame([turn(1, "c", "ＡＢＣ １２３"), turn(2,"s","답변")]))
        changed = custom.clean_intents(qa, {})
        self.assertEqual(changed.loc[0, "text"], "ABC 123")
        self.assertEqual(changed.loc[0, "norm"], "abc123")
        for config in ({"method": "missing_method"}, {"method": "../mldata"}, {"method_options": []}):
            with self.subTest(config=config), self.assertRaises(ValueError):
                load_method(config)

    def test_pairing_and_templates_preserve_conversation_boundaries(self):
        """검사: 문의·답변이 같은 상담 안에서만 연결되고 올바른 답변 엔티티로 틀이 만들어지는가."""
        raw = pd.DataFrame([
            turn(2, "s", "배송비는 3000원입니다.", 가격="3000원"),
            turn(1, " c ", "ㅋㅋ 배송비 얼마예요??"),
            turn(3, "c", "두 번째 질문"),
            turn(1, "s", "다른 상담의 답장", consult="2"),
        ])
        qa = prepare_shop_qa(raw)
        self.assertEqual(len(qa), 1)
        self.assertEqual(qa.loc[0, "reply"], "배송비는 3000원입니다.")
        self.assertEqual(qa.loc[0, "reply_tmpl"], "배송비는 {가격}입니다.")
        self.assertEqual(qa.loc[0, "norm"], "배송비얼마예요")
        self.assertEqual(qa.loc[0, "text"], "ㅋㅋ 배송비 얼마예요??")
        self.assertTrue(qa.loc[0, "reply_has_fact"])
        # 답이 없는 마지막 질문은 쌍에서 제외한다.

    def test_consecutive_customer_turns_and_malformed_rows(self):
        """검사: 고객 발화가 연속되거나 잘못된 행이 있어도 같은 QA 질문 묶음을 합쳐 답변에 연결하는가."""
        qa = prepare_shop_qa(pd.DataFrame([
            turn(1, "c", "첫 질문"),
            turn(2, "c", "추가 질문"),
            turn(3, "s", "2일 걸립니다."),
            turn("bad", "c", "잘못된 순번"),
            turn(4, "unknown", "잘못된 화자"),
            turn(5, "c", None),
        ]))
        self.assertEqual(len(qa), 1)
        self.assertEqual(qa.loc[0, "text"], "첫 질문 추가 질문")
        # MLData's existing number regex also consumes the Korean numeral 일.
        self.assertEqual(qa.loc[0, "reply_tmpl"], "{숫자} 걸립니다.")

    def test_clean_labels_keep_original_and_exclude_empty_inputs(self):
        """검사: 의도 정리에 원래 라벨이 남고 빈 문의·없는 의도는 제외되는가."""
        qa = pd.DataFrame({
            "text": ["질문", "다른 질문", "", "라벨 없음"],
            "intent": ["배송문의", "다른라벨", "배송문의", None],
        })
        cleaned = clean_intents(qa, {"배송문의": "배송_질문"})
        self.assertEqual(cleaned["intent_clean"].tolist(), ["배송_질문", "다른라벨"])
        self.assertEqual(cleaned["intent"].tolist(), ["배송문의", "다른라벨"])
        self.assertNotIn("intent_clean", qa)

    def test_missing_raw_data_has_actionable_error(self):
        """검사: 원천 자료가 없으면 넣을 위치와 파일을 알 수 있는 오류를 주는가."""
        with tempfile.TemporaryDirectory() as folder:
            with self.assertRaisesRegex(FileNotFoundError, "원천 ZIP이 없습니다"):
                load_shop_csvs(folder)

    def test_stream_preserves_pairs_across_csv_and_chunk_boundaries(self):
        """검사: 문의와 답변이 서로 다른 CSV나 읽기 묶음에 있어도 전체 실행에서 연결되는가."""
        parts = [
            pd.DataFrame([
                turn(4, "s", "둘째 상담 답장", consult="2"),
                turn(1, "c", "첫 질문"),
                turn(3, "c", "답장 없는 질문"),
                turn("bad", "c", "제외할 질문"),
            ]),
            pd.DataFrame([
                turn(2, "s", "3000원입니다.", 가격="3000원"),
                turn(1, "c", "둘째 상담 질문", consult="2"),
            ]),
        ]
        with tempfile.TemporaryDirectory() as folder:
            archive_path = Path(folder) / "train.zip"
            with zipfile.ZipFile(archive_path, "w") as archive:
                for number, frame in enumerate(parts):
                    archive.writestr(
                        f"{number}.csv", frame.drop(columns="split").to_csv(index=False).encode("utf-8-sig")
                    )
            manifest = load_shop_csvs(folder)
            streamed = pd.concat(stream_shop_qa(manifest, {
                "batch_size": 2, "scratch_dir": str(Path(folder) / "scratch"),
            }), ignore_index=True)
            expected = prepare_shop_qa(pd.concat(parts, ignore_index=True))
            pd.testing.assert_frame_equal(streamed, expected, check_dtype=False)
            self.assertEqual(len(manifest), 2)
            self.assertFalse(any((Path(folder) / "scratch").iterdir()))

    def test_parquet_batch_schema_handles_null_labels_and_failed_overwrite(self):
        """검사: 결측 라벨의 저장 타입이 유지되고 실패한 저장이 기존 결과를 손상하지 않는가."""
        qa = prepare_shop_qa(pd.DataFrame([turn(1, "c", "질문"), turn(2,"s","답변")]))
        null_labels = qa.copy()
        null_labels["intent"] = None
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "qa.parquet"
            dataset = ParquetBatchDataset(str(path), batch_size=1)
            dataset.save(iter([null_labels, qa]))
            stored = list(dataset.load())
            self.assertEqual(sum(map(len, stored)), 2)
            self.assertIsNone(stored[0].loc[0, "intent"])
            original = path.read_bytes()
            def fail_midway():
                """첫 묶음 뒤에 일부러 오류를 내는 테스트용 반복자.
                저장이 중단돼도 기존 결과 파일이 유지되는지 확인한다."""
                yield qa
                raise RuntimeError("interrupted")
            with self.assertRaisesRegex(Exception, "interrupted"):
                dataset.save(fail_midway())
            self.assertEqual(path.read_bytes(), original)
            self.assertEqual(list(Path(folder).glob("*.tmp")), [])

    def test_kedro_run_reads_zips_and_persists_both_outputs(self):
        """검사: 실제 Kedro 전처리 실행이 ZIP을 읽고 중간·최종 Parquet를 저장하는가."""
        project = Path(__file__).resolve().parents[3]
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder)
            shutil.copytree(project / "src", target / "src")
            shutil.copytree(project / "conf", target / "conf")
            shutil.copy(project / "pyproject.toml", target / "pyproject.toml")
            raw_dir = target / "data/01_raw/shop"
            raw_dir.mkdir(parents=True)
            for split in ("train", "validation"):
                csv = pd.DataFrame([
                    turn(1, "c", "배송비 얼마예요?" if split == "train" else "배송비 얼마인가요?"),
                    turn(2, "s", "3000원입니다.", 가격="3000원"),
                ]).drop(columns="split").to_csv(index=False).encode("utf-8-sig")
                with zipfile.ZipFile(raw_dir / f"라벨링데이터_{split}.zip", "w") as archive:
                    archive.writestr("상담.csv", csv)
            mapping_file = target / "data/01_raw/intent_merge_20261008.json"
            mapping_file.write_text(json.dumps({"배송문의": "배송_질문"}), encoding="utf-8")
            run = subprocess.run(
                [sys.executable, "-m", "kedro", "run", "--pipelines", "data_processing"],
                cwd=target, text=True, capture_output=True, timeout=60,
                env={**os.environ, "DO_NOT_TRACK": "1", "ML_PIPELINE_TRACKING": "0"},
            )
            self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
            qa = pd.read_parquet(target / "data/02_intermediate/shop_qa.parquet")
            cleaned = pd.read_parquet(target / "data/03_primary/shop_qa_clean.parquet")
            self.assertEqual(set(qa["split"]), {"T", "V"})
            audit = json.loads((target / "data/08_reporting/preprocessing_quality.json").read_text())
            self.assertEqual(audit["raw_turns"], 4)
            self.assertEqual(audit["rows"], 2)
            self.assertEqual(audit["duplicates_removed"], 0)
            self.assertEqual(qa["reply_tmpl"].tolist(), ["{가격}입니다."] * 2)
            self.assertEqual(cleaned["intent_clean"].tolist(), ["배송_질문"] * 2)
            # Change only a parameter; exercise the same Kedro nodes and catalog.
            minimal_run = subprocess.run(
                [sys.executable, "-m", "kedro", "run", "--pipelines", "data_processing",
                 "--params", "data_processing.method=minimal"],
                cwd=target, text=True, capture_output=True, timeout=60,
                env={**os.environ, "DO_NOT_TRACK": "1", "ML_PIPELINE_TRACKING": "0"},
            )
            self.assertEqual(minimal_run.returncode, 0, minimal_run.stdout + minimal_run.stderr)
            minimal = pd.read_parquet(target / "data/03_primary/shop_qa_clean.parquet")
            self.assertEqual(minimal["reply_tmpl"].tolist(), ["3000원입니다."] * 2)
            self.assertEqual(minimal["intent_clean"].tolist(), ["배송문의"] * 2)
            self.assertEqual(minimal["norm"].tolist(), ["배송비 얼마예요?", "배송비 얼마인가요?"])


if __name__ == "__main__":
    unittest.main()
