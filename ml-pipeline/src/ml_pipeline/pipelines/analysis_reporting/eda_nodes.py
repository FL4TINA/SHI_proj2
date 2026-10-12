"""보고서 1·2절: 전체 자료의 분포·중복·라벨 잡음을 작은 묶음으로 집계한다.
웹의 앞부분 표본 분석과 달리 이 노드는 전체 문의를 센다. 큰 집계는 DuckDB가 디스크를 사용한다."""
import logging
from pathlib import Path
import tempfile

import pandas as pd
import pyarrow as pa

from ml_pipeline.preprocessing.columns import CanonicalSource, ENTITIES
from ml_pipeline.reporting import bar_picture, image_bytes, plotting

logger = logging.getLogger(__name__)


def analyze_full_data(source, preprocessing, config):
    """[EDA 노드] 전처리 전체 자료를 읽어 표·그림·요약을 만든다.
    입력: shop_qa_clean, 컬럼 변경 설정, 집계 메모리 제한.
    처리: 한 번에 작은 표만 읽고 상담·업종·중복·문장 길이·사실·개체명을 집계한다.
    출력: 정확한 전체 통계 JSON과 CSV/PNG 묶음. 라벨을 바꾸거나 모델을 학습하지 않는다.
    반복 문장 잡음은 '문장 종류' 기준이다. 반복 발화 수 기준 비율과 구별한다."""
    # 조회용 Viz는 집계를 실행하지 않는다. DuckDB는 실제 EDA 실행 시에만 불러온다.
    import duckdb
    tables = {}
    columns = ["consult_id", "split", "category", "intent", "intent_clean", "norm", "text", "reply", "reply_has_fact",
               *[f"ent_{name}" for name in ENTITIES]]
    with tempfile.TemporaryDirectory(prefix="shi-eda-") as folder:
        with duckdb.connect(str(Path(folder) / "aggregate.duckdb")) as db:
            db.execute("SET memory_limit = ?", [config["memory_limit"]])
            db.execute("SET threads = ?", [config["n_jobs"]])
            db.execute("SET temp_directory = ?", [folder])
            created, rows = False, 0
            for frame in CanonicalSource(source, preprocessing).iter_batches(columns):
                if frame.empty:
                    continue
                # 큰 원문 대신 집계에 필요한 이름·길이·참거짓 값만 디스크에 담는다.
                compact = frame[["consult_id", "split", "category", "intent", "intent_clean", "norm"]].fillna("").copy()
                for name in ("text", "reply"):
                    compact[f"{name}_length"] = frame[name].fillna("").str.len()
                compact["has_reply"] = frame["reply"].fillna("").str.strip().ne("")
                compact["fact"] = frame["reply_has_fact"].fillna(False).astype(bool)
                for index, name in enumerate(ENTITIES):
                    # 완성 QA의 학습에는 개체명 컬럼이 필수가 아니다. 자료에 없는
                    # 통계는 '0건'으로 꾸미지 않고 미제공(null)으로 표시한다.
                    column = f"ent_{name}"
                    compact[f"entity_{index}"] = (frame[column].fillna("").str.strip().ne("")
                                                   if column in frame else pd.Series(pd.NA, index=frame.index, dtype="boolean"))
                db.register("batch", pa.Table.from_pandas(compact, preserve_index=False))
                db.execute("INSERT INTO qa SELECT * FROM batch" if created else "CREATE TABLE qa AS SELECT * FROM batch")
                previous = rows
                created, rows = True, rows + len(frame)
                if rows // 200000 > previous // 200000:
                    logger.info("전체 EDA: %s행 읽는 중", f"{rows:,}")
                db.unregister("batch")
            if not created or rows == 0:
                raise ValueError("전체 EDA를 만들 전처리 문의가 없습니다.")
            logger.info("전체 EDA: %s행 집계", f"{rows:,}")
            counts = db.execute("SELECT count(DISTINCT consult_id), count(DISTINCT category), count(DISTINCT intent), count(DISTINCT intent_clean), avg(has_reply::INT), avg(fact::INT), median(text_length), median(reply_length) FILTER (WHERE has_reply), avg(fact::INT) FILTER (WHERE has_reply) FROM qa").fetchone()
            tables["1_category.csv"] = db.execute("SELECT category, count(*) AS rows FROM qa GROUP BY category ORDER BY rows DESC, category").df()
            tables["2_intent.csv"] = db.execute("SELECT intent_clean, count(*) AS rows FROM qa GROUP BY intent_clean ORDER BY rows DESC, intent_clean").df()
            db.execute("CREATE TABLE repetitions AS SELECT norm, count(*) AS n, count(DISTINCT intent) AS raw_labels, count(DISTINCT intent_clean) AS clean_labels FROM qa GROUP BY norm")
            tables["3_repetition.csv"] = db.execute("SELECT CASE WHEN n=1 THEN '1' WHEN n=2 THEN '2' WHEN n<5 THEN '3-4' WHEN n<10 THEN '5-9' ELSE '10+' END AS repeats, count(*) AS expressions, sum(n)::BIGINT AS utterances FROM repetitions GROUP BY repeats ORDER BY min(n)").df()
            repetition = db.execute("SELECT count(*), sum(n) FILTER (WHERE n>=2) FROM repetitions").fetchone()
            tables["4_lengths.csv"] = db.execute("SELECT 'question' AS variable, text_length AS length, count(*) AS rows FROM qa GROUP BY text_length UNION ALL SELECT 'reply', reply_length, count(*) FROM qa WHERE has_reply GROUP BY reply_length ORDER BY variable, length").df()
            tables["5_facts.csv"] = db.execute("SELECT category, count(*) AS rows, avg(fact::INT) AS fact_rate, avg(fact::INT) FILTER (WHERE has_reply) AS answered_fact_rate, avg(has_reply::INT) AS reply_rate FROM qa GROUP BY category ORDER BY fact_rate DESC, category").df()
            entity_stats = [db.execute(f"SELECT avg(entity_{index}::INT), count(entity_{index}) FROM qa").fetchone()
                            for index in range(len(ENTITIES))]
            entities = [float(rate) if rate is not None else None for rate, _ in entity_stats]
            tables["5_entities.csv"] = pd.DataFrame({"entity": ENTITIES, "rate": entities,
                                                     "observed_rows": [count for _, count in entity_stats]})
            minimum = int(config["noise_min_repetitions"])
            noise = db.execute("SELECT count(*), count(*) FILTER (WHERE raw_labels>1), count(*) FILTER (WHERE clean_labels>1) FROM repetitions WHERE n>=?", [minimum]).fetchone()
            tables["6_label_noise.csv"] = pd.DataFrame([{"label": name, "repeated_expressions": noise[0], "mixed_expressions": count, "noise_rate": count / noise[0] if noise[0] else None} for name, count in zip(["intent", "intent_clean"], noise[1:])])
            # 병합 후보는 학습 자료 T만 보고 제안한다. 자동으로 원천 통합표를 수정하지 않는다.
            db.execute("CREATE TABLE train_norm AS SELECT norm, intent, count(*) AS n FROM qa WHERE split='T' GROUP BY norm,intent")
            tables["intent_confusion_train.csv"] = db.execute("""WITH ranked AS (
              SELECT *, sum(n) OVER (PARTITION BY norm) AS total,
              first_value(intent) OVER (PARTITION BY norm ORDER BY n DESC, intent) AS majority,
              max(n) OVER (PARTITION BY norm) AS largest FROM train_norm), pairs AS (
              SELECT intent, majority, sum(n) AS conflicting_rows FROM ranked
              WHERE total>=3 AND length(norm)>=4 AND largest*1.0/total>=0.5 AND intent<>majority
              GROUP BY intent, majority), totals AS (SELECT intent, sum(n) AS rows FROM ranked
              WHERE total>=3 AND length(norm)>=4 AND largest*1.0/total>=0.5 GROUP BY intent)
              SELECT pairs.*, totals.rows AS eligible_rows, conflicting_rows*1.0/totals.rows AS confusion_rate
              FROM pairs JOIN totals USING(intent) ORDER BY confusion_rate DESC, intent, majority""").df()
            proposed = tables["intent_confusion_train.csv"]
            tables["intent_merge_suggestions.csv"] = proposed.loc[(proposed["confusion_rate"] >= config["merge_suggestion_rate"]) & (proposed["conflicting_rows"] >= config["merge_min_rows"])].copy()
    intent = tables["2_intent.csv"]
    summary = {"scope": "full_preprocessed_data", "rows": rows, "consultations": int(counts[0]), "categories": int(counts[1]),
               "raw_intents": int(counts[2]), "clean_intents": int(counts[3]), "reply_rate": float(counts[4]), "fact_rate": float(counts[5]),
               "answered_fact_rate": float(counts[8]) if counts[8] is not None else None,
               "fact_rate_basis": "all question rows", "answered_fact_rate_basis": "rows with a linked reply",
               "question_median_chars": float(counts[6]), "reply_median_chars": float(counts[7]) if counts[7] is not None else None,
               "unique_expressions": int(repetition[0]), "repeated_utterance_rate": float(repetition[1] or 0) / rows,
               "top10_intent_share": float(intent.head(10)["rows"].sum() / rows), "top50_intent_share": float(intent.head(50)["rows"].sum() / rows),
               "missing_entity_columns": [f"ent_{name}" for name, (_, count) in zip(ENTITIES, entity_stats) if not count],
               "label_noise": tables["6_label_noise.csv"].where(pd.notna(tables["6_label_noise.csv"]), None).to_dict("records")}
    # 0개의 반복 문장이 있을 때 NaN 대신 JSON의 null을 사용한다.
    for item in summary["label_noise"]:
        if pd.isna(item["noise_rate"]):
            item["noise_rate"] = None
    descriptions = [("consult_id", "상담 번호", "상담 단위 분할, 특징에 넣지 않음"), ("split", "원천 T/V", "V 상담 해시를 val/test로 나눔"),
                    ("category", "업종", "업종 일치 특징과 업종별 평가"), ("text", "고객 문의", "BGE 임베딩 입력"), ("reply", "바로 다음 가게 답장", "템플릿 만들기"),
                    ("intent", "원래 의도", "잡음 비교, 특징에 넣지 않음"), ("intent_clean", "정리된 의도", "학습 정답, 특징에 넣지 않음"),
                    ("reply_tmpl", "답변 틀", "사장님이 빈칸을 채워서 선택"), ("reply_has_fact", "주문별 사실 포함", "군집 fact_rate 재료"),
                    ("norm", "정규화 문장", "중복 집계와 정확 일치 비교"), ("seq", "발화 순번", "문의 다음 답장을 찾는 순서"), ("sentiment", "감성", "모델에서 사용 안 함"),
                    *[(f"ent_{name}", f"{name} 개체명", "답장에 같은 값이 있으면 빈칸으로 치환") for name in ENTITIES]]
    tables["variables.csv"] = pd.DataFrame(descriptions, columns=["variable", "meaning", "use"])
    tables.update({"summary.json": summary,
                   "1_category.png": bar_picture(tables["1_category.csv"], "category", "rows", "전체 업종별 문의"),
                   "2_intent.png": bar_picture(intent, "intent_clean", "rows", "전체 의도 상위 20개"),
                   "3_repetition.png": bar_picture(tables["3_repetition.csv"], "repeats", "utterances", "정규화 문장 반복 횟수별 발화 수"),
                   "5_facts.png": bar_picture(tables["5_facts.csv"], "category", "answered_fact_rate", "업종별 사실 포함 비율 (연결 답장 기준)"),
                   "5_entities.png": bar_picture(tables["5_entities.csv"], "entity", "rate", "고객 문의 개체명 포함 비율"),
                   "6_label_noise.png": bar_picture(tables["6_label_noise.csv"], "label", "noise_rate", f"{minimum}회 이상 반복 문장의 라벨 혼합 비율")})
    plt = plotting()
    fig, ax = plt.subplots(figsize=(9, 4))
    ax.plot(range(1, len(intent) + 1), intent["rows"].cumsum() / rows, color="#417cd8")
    ax.set(title="의도 긴 꼬리: 상위 의도 누적 비율", xlabel="의도 순위", ylabel="누적 비율")
    ax.grid(alpha=.2)
    tables["2_intent_cumulative.png"] = image_bytes(fig)
    fig, ax = plt.subplots(figsize=(9, 4))
    for name, group in tables["4_lengths.csv"].groupby("variable"):
        shown = group.loc[group["length"].le(config["length_plot_limit"])]
        ax.plot(shown["length"], shown["rows"], label=name)
    ax.set(title="문장 길이 분포 (긴 문장은 CSV에 모두 보존)", xlabel="글자 수", ylabel="발화 수")
    ax.legend()
    tables["4_lengths.png"] = image_bytes(fig)
    return summary, tables
