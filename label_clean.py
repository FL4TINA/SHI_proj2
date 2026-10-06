"""[실행 순서 2/5] 인텐트 라벨 정리: 완전히 같은 문장에 서로 다른 인텐트가 자주 붙는 경우, 데이터가 구분하지 못하는 인텐트로 보고 묶는다.

입력: data/shop_qa.parquet (prepare.py 결과)
하는 일: 정답 라벨(intent_clean)을 만든다. 이 라벨로 "추천이 맞았나"를 채점하므로 라벨 잡음을 줄이는 단계다.
다음 단계: semantic_cache.py

1. 학습셋에서 3번 이상 나온 같은 문장(4자 이상, 최다 라벨 50% 이상 — '네'처럼 문맥 의존 문장 제외)
2. 라벨 A 발화 중 같은 문장의 최다 라벨이 B인 비율 = 혼동 비율
3. 혼동 비율 ≥ 기준값이면 A를 B로 합친다 (B가 다시 다른 라벨로 합쳐지지 않게 한 단계만)
기준값 선택: 사람이 O/X로 판정한 오적중 표본(reports/human_review/이전판정_1002/)과 가장 잘 맞는 값

출력: shop_qa.parquet에 intent_clean 열 추가, reports/intent_merges.csv
실행: chat_cache/.venv/Scripts/python.exe chat_cache/label_clean.py
"""
import json
from pathlib import Path

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

ROOT = Path(__file__).resolve().parent
DATA, REPORTS = ROOT / "data", ROOT / "reports"
OLD_REVIEW = REPORTS / "human_review" / "이전판정_1002"  # 10/2에 만든 사람 판정 표본 (기준값 고르는 데 사용)
MIN_REPEAT, MIN_LEN, MIN_MAJOR_SHARE, MIN_PAIR_COUNT = 3, 4, 0.5, 30
RATE_GRID = [0.1, 0.2, 0.3, 0.4, 0.5]
SENSITIVITY_RATE = 0.3


def confusion(train):
    cnt = train["norm"].value_counts()
    rep = train[(train["norm"].map(cnt) >= MIN_REPEAT) & (train["norm"].str.len() >= MIN_LEN)]
    share = rep.groupby("norm")["intent"].agg(lambda s: s.value_counts(normalize=True).iloc[0])
    rep = rep[rep["norm"].map(share) >= MIN_MAJOR_SHARE]
    major = rep.groupby("norm")["intent"].agg(lambda s: s.value_counts().index[0])
    rep = rep.assign(major=rep["norm"].map(major))
    total = rep["intent"].value_counts()
    conf = rep[rep["intent"] != rep["major"]].groupby(["intent", "major"]).size().rename("n").reset_index()
    conf["rate"] = conf["n"] / conf["intent"].map(total)
    return conf[conf["n"] >= MIN_PAIR_COUNT].sort_values("rate", ascending=False)


def merge_map(conf, rate):
    """A→B 한 단계만. 이미 다른 라벨의 합쳐질 대상(B)이 된 라벨은 다시 합치지 않는다."""
    mapping, targets = {}, set()
    for r in conf[conf["rate"] >= rate].itertuples():
        if r.intent in targets or r.intent in mapping or r.major in mapping:
            continue
        mapping[r.intent] = r.major
        targets.add(r.major)
    return mapping


def same_text_agreement(df, col):
    """같은 문장끼리 (정리된) 라벨이 최다 라벨과 일치하는 비율."""
    rep = df[df["norm"].map(df["norm"].value_counts()) >= 2]
    major = rep.groupby("norm")[col].transform(lambda s: s.value_counts().index[0])
    return (rep[col] == major).mean()


def human_agreement(mapping):
    """사람 판정(O=같은 질문, X=다른 질문)과 '정리된 라벨 일치 = 맞는 적중' 판정이 일치하는 비율."""
    f = pd.read_csv(OLD_REVIEW / "false_hits_review.csv")
    t = pd.read_csv(OLD_REVIEW / "true_hits_review.csv")
    m = lambda x: mapping.get(x, x)  # noqa: E731
    f_match = f["문의 인텐트"].map(m) == f["캐시 인텐트"].map(m)
    agree = list(f_match == (f["판정"] == "O")) + list(t["판정"] == "O")  # t는 원래 라벨이 같으므로 정리 후에도 같음
    return sum(agree) / len(agree), int(((f["판정"] == "O") & f_match).sum()), int(((f["판정"] == "X") & f_match).sum())


def main():
    # 분석에 필요한 열만 읽는다 (전체 열을 읽으면 메모리를 4GB 이상 써서 8GB 노트북에서 멈춘다)
    print("shop_qa.parquet 읽는 중...", flush=True)
    df = pd.read_parquet(DATA / "shop_qa.parquet", columns=["split", "intent", "norm"])
    df = df[df["intent"].notna()]
    print("같은 문장의 인텐트 혼동 계산 중...", flush=True)
    conf = confusion(df[df["split"] == "T"])
    conf.to_csv(REPORTS / "intent_confusion.csv", index=False, encoding="utf-8-sig")
    v = df[df["split"] == "V"]
    rows = []
    for rate in [None] + RATE_GRID:
        mp = {} if rate is None else merge_map(conf, rate)
        clean = v["intent"].map(lambda x: mp.get(x, x))
        acc, o_fixed, x_broken = human_agreement(mp)
        rows.append({"기준값": "정리 전" if rate is None else rate, "합친 쌍": len(mp), "인텐트 수": clean.nunique(),
                     "같은 문장 라벨 일치(검증셋)": same_text_agreement(v.assign(c=clean), "c"),
                     "사람 판정 일치(100개)": acc, "O인데 오답 처리됐던 것 중 바로잡힌 수(/40)": o_fixed,
                     "X인데 정답 처리된 수(/10)": x_broken})
    res = pd.DataFrame(rows)
    print(res.to_string(index=False))
    best = res.iloc[1:].sort_values(["사람 판정 일치(100개)", "X인데 정답 처리된 수(/10)", "합친 쌍"],
                                    ascending=[False, True, True]).iloc[0]
    rate = float(best["기준값"])
    mapping = merge_map(conf, rate)
    print(f"\n선택: 혼동 비율 기준값 {rate} (사람 판정 일치 최대, 같으면 잘못 합친 X가 적고 합친 쌍이 적은 쪽)")
    merges = conf[conf.apply(lambda r: mapping.get(r["intent"]) == r["major"], axis=1)]
    merges.to_csv(REPORTS / "intent_merges.csv", index=False, encoding="utf-8-sig")
    (DATA / "intent_merge.json").write_text(json.dumps(mapping, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"합친 쌍 {len(mapping)}개:")
    for r in merges.itertuples():
        print(f"  {r.intent} → {r.major}  ({r.rate:.0%}, {r.n:,}건)")

    # 정리된 라벨 열을 붙여 저장한다. pandas로 전체를 다시 읽지 않고 Arrow 표에 열만 바꿔 넣어 메모리를 아낀다.
    del df, v
    print("shop_qa.parquet에 intent_clean 열 저장 중...", flush=True)
    path = DATA / "shop_qa.parquet"
    tbl = pq.read_table(path)
    intent = tbl.column("intent").to_pandas()
    # 민감도 확인용: 의심스러운 합치기(매장_정보→웹사이트 등)가 없는 보수적 기준 0.3
    m30 = merge_map(conf, SENSITIVITY_RATE)
    for col, mp in [("intent_clean", mapping), ("intent_clean30", m30)]:
        arr = pa.array(intent.map(lambda x, mp=mp: mp.get(x, x)), type=pa.string())
        tbl = tbl.set_column(tbl.schema.get_field_index(col), col, arr) if col in tbl.column_names else tbl.append_column(col, arr)
    pq.write_table(tbl, path)
    print("완료", flush=True)


if __name__ == "__main__":
    main()
