"""2026-10-08 QA 규칙. 미리보기와 대용량 실행이 같은 SQL로 짝을 만든다.
QA번호는 대화 묶음 이름, QA여부(q/a)는 질문/답변 역할이다. c/s와 혼동하지 않는다.
전체 원천을 디스크에 모은 후 처리하므로 CSV·배치 경계에서도 짝이 끊기지 않는다.
"""
import pandas as pd
from .columns import ENTITIES

RAW_RENAME = {"카테고리": "category", "상담번호": "consult", "QA번호": "qa",
              "QA여부": "role", "발화자": "speaker", "발화문": "text",
              "인텐트": "intent", "감성": "sentiment",
              **{name: f"ent_{name}" for name in ENTITIES}}


def prepare_turns(raw, split=None, offset=0):
    """형식 검사 후 내부 이름으로 바꾼다. 잘못된 행 수는 attrs에 기록한다.
    순번이 같은 행은 파일에서 읽은 순서를 유지하되, 같은 순번의 Q/A는 채택하지 않는다.
    """
    frame = raw.rename(columns=RAW_RENAME).copy()
    if split is not None:
        frame["split"] = split
    frame["row_order"] = range(offset, offset + len(frame))
    frame["seq"] = pd.to_numeric(frame["상담내순번"], errors="coerce").astype(float)
    for name in [*RAW_RENAME.values(), "split"]:
        frame[name] = frame[name].astype("string").str.strip()
    frame["role"] = frame["role"].str.lower()
    valid = frame.seq.notna() & frame.speaker.isin(["c", "s"]) & frame.role.isin(["q", "a"]) & frame.split.isin(["T", "V"])
    for name in ("category", "consult", "qa", "text"):
        valid &= frame[name].notna() & frame[name].ne("")
    result = frame.loc[valid, ["split", *RAW_RENAME.values(), "seq", "row_order"]].copy()
    result.attrs["excluded"] = int((~valid.fillna(False)).sum())
    return result


def create_pairs(connection, config=None):
    """QA번호별로 정렬한 발화를 작은 묶음으로 읽어 디스크에 짝을 저장한다.
    Q-Q-A-A는 한 쌍, Q-A-Q-A는 두 쌍이다. c→s를 사용하고 단일 QA 상담의 c→c만 복구한다.
    텍스트·엔티티 집계까지 한꺼번에 RAM에 올리지 않는다. 마지막 완전 중복 제거도 디스크 정렬이다.
    """
    import pyarrow as pa
    from .rules import validate_rules, rule_fingerprint
    rules = validate_rules(config)
    grouping = rules["pairing"]
    schema = pa.schema([
        *[(name, pa.string()) for name in ["consult_id", "qa_id", "split", "category", "intent", "sentiment", "text", "reply",
                                          *[f"ent_{e}" for e in ENTITIES], *[f"reply_ent_{e}" for e in ENTITIES], "pairing"]],
        ("seq", pa.float64()), ("row_order", pa.int64()), ("ordered", pa.bool_()),
    ])
    connection.register("pair_input", pa.Table.from_batches([], schema=schema))
    connection.execute("CREATE TABLE pair_candidates AS SELECT * FROM pair_input")
    connection.unregister("pair_input")
    # 같은 번호의 원천 QA 셋 개수를 상담 전체에서 센다. 배치 끝만 보고 단일 셋으로 오판하지 않는다.
    connection.execute("CREATE TABLE consult_counts AS SELECT split,category,consult,count(DISTINCT qa) qa_count FROM turns GROUP BY split,category,consult")
    audit = {"rule_version": "qa-2026-10-08", "valid_turns": connection.sql("SELECT count(*) FROM turns").fetchone()[0],
             "pair_candidates": 0, "rejected_speakers": 0, "rejected_sequence": 0, "recovered_before_dedup": 0,
             "qa_sets": 0, "qa_only_question_sets": 0, "qa_only_answer_sets": 0,
             "leading_answer_turns": 0, "unanswered_question_blocks": 0, "concatenated_pairs": 0, "subsequent_pairs": 0}
    buffer = []
    key, question, answer, q_number = None, None, None, 0
    leading, has_answer = 0, False

    def flush_buffer():
        # 10,000쌍 정도만 메모리에 두고 디스크 표에 추가한다.
        if buffer:
            connection.register("pair_input", pa.Table.from_pylist(buffer, schema=schema))
            connection.execute("INSERT INTO pair_candidates BY NAME SELECT * FROM pair_input")
            connection.unregister("pair_input")
            buffer.clear()

    def emit():
        # 응답이 없는 질문은 학습 쌍으로 만들지 않는다.
        if question is None:
            return
        if answer is None:
            audit["unanswered_question_blocks"] += 1
            return
        pairing = "normal" if question["all_c"] and answer["all_s"] else (
            "recovered" if grouping["recover_speakers"] and question["all_c"] and answer["all_c"] and question["qa_count"] == 1 else "rejected")
        ordered = answer["first_seq"] > question["last_seq"]
        audit["pair_candidates"] += 1
        audit["subsequent_pairs"] += int(q_number > 1)
        audit["concatenated_pairs"] += int(len(question["texts"]) > 1 or len(answer["texts"]) > 1)
        if pairing == "rejected":
            audit["rejected_speakers"] += 1
        elif not ordered:
            audit["rejected_sequence"] += 1
        elif pairing == "recovered":
            audit["recovered_before_dedup"] += 1
        split, category, consult, qa = key
        consult_id = "|".join((split, category, consult))
        buffer.append({"consult_id": consult_id, "qa_id": consult_id + "|" + qa + (f"-{q_number}" if q_number > 1 else ""),
                       "split": split, "category": category, "seq": question["selected_seq"], "row_order": question["selected_order"],
                       "intent": question["intent"], "sentiment": question["sentiment"],
                       "text": " ".join(question["texts"]), "reply": " ".join(answer["texts"]),
                       **{f"ent_{e}": "|".join(question["entities"][e]) for e in ENTITIES},
                       **{f"reply_ent_{e}": "|".join(answer["entities"][e]) for e in ENTITIES},
                       "pairing": pairing, "ordered": ordered})
        if len(buffer) >= 10000:
            flush_buffer()

    def finish_set():
        # 질문뿐인/답변뿐인 셋은 선행 A 오류와 구분해서 센다.
        if key is not None:
            audit["qa_sets"] += 1
            audit["qa_only_question_sets"] += int(q_number > 0 and not has_answer)
            audit["qa_only_answer_sets"] += int(q_number == 0 and has_answer)
            if q_number > 0:
                audit["leading_answer_turns"] += leading

    def block(row):
        return {"texts": [], "entities": {e: {} for e in ENTITIES}, "first_seq": row["seq"], "last_seq": row["seq"],
                "row_order": row["row_order"], "intent": row["intent"], "sentiment": row["sentiment"],
                "all_c": True, "all_s": True, "qa_count": row["qa_count"], "turn_count": 0,
                "selected_seq": row["seq"], "selected_order": row["row_order"]}

    # 읽는 연결과 저장 연결을 나눠 INSERT 때문에 읽던 결과가 끊어지지 않게 한다.
    reader_connection = connection.cursor()
    try:
        reader = reader_connection.execute("""
          SELECT t.*, n.qa_count FROM turns t JOIN consult_counts n USING(split,category,consult)
          ORDER BY split,category,consult,qa,seq,row_order
        """).to_arrow_reader(10000)
        for batch in reader:
            for row in batch.to_pylist():
                row_key = tuple(row[name] for name in ("split", "category", "consult", "qa"))
                if row_key != key:
                    emit()
                    finish_set()
                    key, question, answer, q_number = row_key, None, None, 0
                    leading, has_answer = 0, False
                if row["role"] == "q":
                    if answer is not None:
                        emit()
                        question, answer = None, None
                    if question is None:
                        q_number += 1
                        question = block(row)
                    current = question
                else:
                    has_answer = True
                    if question is None:
                        leading += 1
                        continue
                    if answer is None:
                        answer = block(row)
                    current = answer
                # 순서·화자 검사는 전체 묶음 기준. 텍스트·엔티티는 선택한 문장만 보존한다.
                choice = grouping["questions" if row["role"] == "q" else "answers"]
                chosen = choice == "concat" or choice == "last" or current["turn_count"] == 0
                if choice == "last":
                    current["selected_seq"], current["selected_order"] = row["seq"], row["row_order"]
                    current["texts"].clear()
                    current["entities"] = {e: {} for e in ENTITIES}
                    current["intent"], current["sentiment"] = row["intent"], row["sentiment"]
                if chosen:
                    current["texts"].append(row["text"])
                current["turn_count"] += 1
                current["last_seq"] = row["seq"]
                current["all_c"] &= row["speaker"] == "c"
                current["all_s"] &= row["speaker"] == "s"
                for e in ENTITIES:
                    for value in ((row[f"ent_{e}"] or "") if chosen else "").split("|"):
                        if value.strip():
                            current["entities"][e][value.strip()] = None
        emit()
        finish_set()
        flush_buffer()
    finally:
        reader_connection.close()
    connection.execute("CREATE VIEW valid_pairs AS SELECT * FROM pair_candidates WHERE ordered AND pairing!='rejected'")
    # 중복 제거를 꺼도 T에 있는 완전히 같은 QA는 V에서 제외하여 평가 누수를 막는다.
    connection.execute("""
      CREATE TABLE safe_pairs AS SELECT * FROM valid_pairs v WHERE v.split='T' OR NOT EXISTS (
        SELECT 1 FROM valid_pairs t WHERE t.split='T' AND t.category=v.category AND t.text=v.text AND t.reply=v.reply
      )
    """)
    if rules["dedup"]["enabled"]:
        # 열 이름은 validate_rules가 허용한 상수 목록이다. 사용자 SQL을 실행하지 않는다.
        keys = ",".join(rules["dedup"]["columns"])
        connection.execute(f"""
          CREATE TABLE pairs AS SELECT * EXCLUDE (rank) FROM (
            SELECT *,row_number() OVER (PARTITION BY {keys} ORDER BY CASE WHEN split='T' THEN 0 ELSE 1 END,consult_id,seq,row_order,qa_id) rank
            FROM safe_pairs
          ) WHERE rank=1
        """)
    else:
        connection.execute("CREATE TABLE pairs AS SELECT * FROM safe_pairs")
    audit["rows"] = connection.sql("SELECT count(*) FROM pairs").fetchone()[0]
    audit["duplicates_removed"] = connection.sql("SELECT (SELECT count(*) FROM valid_pairs)-count(*) FROM pairs").fetchone()[0]
    audit["leakage_rows_removed"] = connection.sql("SELECT (SELECT count(*) FROM valid_pairs)-count(*) FROM safe_pairs").fetchone()[0]
    audit["T_V_duplicate_groups"] = connection.sql("SELECT count(*) FROM (SELECT category,text,reply FROM valid_pairs GROUP BY category,text,reply HAVING count(DISTINCT split)>1)").fetchone()[0]
    audit["rules"] = rules
    audit["rule_sha256"] = rule_fingerprint(config or {})
    return audit


def entity_union(value):
    """여러 발화의 엔티티를 중복 없이 |로 합친다. 질문 값과 답변 값은 따로 처리한다."""
    return "|".join(dict.fromkeys(v.strip() for v in str(value or "").split("|") if v.strip()))


def finish_pairs(frame, method):
    """답변 엔티티로 답변 틀을 만들고 질문 엔티티는 학습 표에 보존한다."""
    names = ["consult_id", "qa_id", "split", "category", "seq", "intent", "sentiment", "text", "reply"]
    result = frame[names].copy()
    for e in ENTITIES:
        result[f"ent_{e}"] = frame[f"ent_{e}"].fillna("").map(entity_union)
    result["reply_tmpl"] = [method.templatize(reply, {e: entity_union(row[f"reply_ent_{e}"]) for e in ENTITIES})
                            for reply, (_, row) in zip(frame.reply, frame.fillna("").iterrows())]
    result["reply_has_fact"] = result.reply != result.reply_tmpl
    result["norm"] = result.text.map(method.normalize)
    return result.reset_index(drop=True)
