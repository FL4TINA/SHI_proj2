"""[실행 순서 1/5] 데이터 전처리: AI-Hub 원천 CSV(발화 1개 = 1행) → 고객 질문·점원 답장 쌍(1쌍 = 1행).

입력: data/raw_shop/*.zip (AI-Hub 소상공인 고객 주문 질의-응답 라벨링데이터)
하는 일: 질의응답셋(상담번호+QA번호)으로 짝짓기 → 이상한 셋·완전 중복 제거 → 답장의 날짜·가격 등을 {칸}으로 바꾼 틀 생성
다음 단계: label_clean.py

출력: chat_cache/data/shop_qa.parquet (소상공인 고객 주문 질의-응답, 주 실험)
  consult_id, qa_id, split, category(업종), intent, 고객 질문 text, 점원 응답 reply, ent_*(개체), norm
  (같은 질의응답셋의 고객 질문 → 점원 응답만, 완전 중복 제거. 이상치 개수는 reports/data_quality_shop.csv)
출력: chat_cache/data/utterances.parquet (주제별 텍스트 일상 대화, 비교군)
  dialog_id, split(T/V), platform, subject, speaker_type, line_id, speaker, sex, age, speech_act,
  text, norm(반복 비교용 정규화 텍스트), reply(상대 화자의 바로 다음 발화, 없으면 빈 문자열)
"""
import json
import re
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent
RAW = ROOT / "data" / "raw"            # 주제별 텍스트 일상 대화 (비교군)
RAW_SHOP = ROOT / "data" / "raw_shop"  # 소상공인 고객 주문 질의-응답 (주 실험)
OUT = ROOT / "data"


def normalize(s):
    """반복 비교용: 웃음·울음 표시, 문장부호, 공백을 지운다 ('ㅋㅋ 알겠어!!' → '알겠어')."""
    s = re.sub(r"[ㅋㅎㅠㅜ]+", "", s)
    s = re.sub(r"[^\w가-힣]", "", s)
    return s.lower()


def load_dialogs():
    rows = []
    for path in sorted(RAW.glob("*.zip")):
        split = "V" if path.name.startswith("VL") else "T"
        with zipfile.ZipFile(path) as zf:
            for name in zf.namelist():
                if not name.endswith(".json"):
                    continue
                d = json.loads(zf.read(name).decode("utf-8"))
                for info in d["info"]:
                    ann = info["annotations"]
                    lines = ann["lines"]
                    for i, ln in enumerate(lines):
                        nxt = next((x for x in lines[i + 1:] if x["speaker"]["id"] != ln["speaker"]["id"]), None)
                        rows.append({
                            "dialog_id": info["title"], "split": split, "platform": info["medianame"],
                            "subject": ann["subject"], "speaker_type": ann["speaker_type"], "line_id": ln["id"],
                            "speaker": ln["speaker"]["id"], "sex": ln["speaker"].get("sex"), "age": ln["speaker"].get("age"),
                            "speech_act": ln.get("speechAct"), "text": ln["norm_text"].strip(),
                            "reply": nxt["norm_text"].strip() if nxt else "",
                        })
    df = pd.DataFrame(rows)
    df["norm"] = df["text"].map(normalize)
    return df


def report(df):
    lines = []
    p = lambda s="": lines.append(s)  # noqa: E731
    n_dialog = df["dialog_id"].nunique()
    p(f"대화 {n_dialog:,}개, 발화 {len(df):,}개 (학습 {df[df.split == 'T'].dialog_id.nunique():,} / 검증 {df[df.split == 'V'].dialog_id.nunique():,} 대화)")
    p("플랫폼: " + ", ".join(f"{k} {v:,}" for k, v in df.groupby("platform").dialog_id.nunique().sort_values(ascending=False).items()))
    p("화자 구성: " + ", ".join(f"{k} {v:,}" for k, v in df.groupby("speaker_type").dialog_id.nunique().items()))
    subj = df.groupby("subject").dialog_id.nunique().sort_values(ascending=False)
    p(f"주제 {len(subj)}개 (대화 수): " + ", ".join(f"{k} {v:,}" for k, v in subj.items()))
    per = df.groupby("dialog_id").size()
    ln = df["text"].str.len()
    p(f"대화당 발화 수: 중앙값 {per.median():.0f}, 5% {per.quantile(.05):.0f}, 95% {per.quantile(.95):.0f}")
    p(f"발화 길이(자): 중앙값 {ln.median():.0f}, 25% {ln.quantile(.25):.0f}, 75% {ln.quantile(.75):.0f}, 95% {ln.quantile(.95):.0f}")
    p("발화 유형(speechAct) 상위: " + ", ".join(f"{k} {v / len(df):.1%}" for k, v in df["speech_act"].value_counts().head(8).items()))
    p()
    p("[반복 정도] 원문의 시맨틱 캐시는 '자주 반복되는 발화'를 전제로 한다")
    for col, label in [("text", "원문 그대로"), ("norm", "정규화(웃음·부호·공백 제거)")]:
        cnt = df[col].map(df[col].value_counts())
        p(f"  {label}: 고유 발화 {df[col].nunique():,}개 / 전체 {len(df):,}개 — "
          f"2회 이상 나온 발화가 차지하는 비율 {(cnt >= 2).mean():.1%}, 5회 이상 {(cnt >= 5).mean():.1%}, 20회 이상 {(cnt >= 20).mean():.1%}")
    p()
    p("[정규화 기준 가장 자주 나온 발화 30개]")
    top = df.groupby("norm").agg(n=("text", "size"), ex=("text", "first")).sort_values("n", ascending=False).head(30)
    p("  " + " | ".join(f"{r.ex}({r.n:,})" for r in top.itertuples()))
    shop = df[df["subject"].str.contains("상거래")]
    if len(shop):
        p()
        p(f"[상거래 주제] 대화 {shop.dialog_id.nunique():,}개, 발화 {len(shop):,}개 — 자주 나온 발화:")
        top = shop.groupby("norm").agg(n=("text", "size"), ex=("text", "first")).sort_values("n", ascending=False).head(20)
        p("  " + " | ".join(f"{r.ex}({r.n:,})" for r in top.itertuples()))
    p()
    p("[대화 예시 — 상거래]")
    ex = shop if len(shop) else df
    first = ex[ex.dialog_id == ex.dialog_id.iloc[0]]
    for r in first.itertuples():
        p(f"  {r.speaker} [{r.speech_act}] {r.text}")
    return "\n".join(lines)


SHOP_ENTITIES = ["가격", "수량", "크기", "장소", "조직", "사람", "시간", "날짜", "상품명"]


def _merge_role(d, cols):
    """한 쌍(pid)의 질문 묶음 또는 응답 묶음을 한 행으로: 발화문은 순서대로 이어 붙이고 개체는 '|'로 모은다.
    대부분은 한 문장이라 그대로 쓰고, 여러 문장인 쌍만 묶는다 (속도)."""
    first = d.drop_duplicates("pid").set_index("pid")
    res = first[["발화문"] + cols].copy()
    for c in cols:
        res[c] = res[c].fillna("").str.strip()
    multi = d[d["pid"].duplicated(keep=False)]
    if len(multi):
        j = multi.groupby("pid", sort=False).agg(
            {"발화문": " ".join, **{c: (lambda s: "|".join(v for v in s.fillna("").str.strip() if v)) for c in cols}})
        res.loc[j.index, j.columns] = j
    return first, res


def load_shop(debug=False):
    """소상공인 고객 주문 질의-응답: 데이터 명세의 '질의응답셋'(상담번호 + QA번호)으로 고객 질문(q)과 점원 응답(a)을 짝짓는다.

    명세(구축 가이드라인 v1.6, 2.4.2): QA세트는 Q-A, Q-Q-A, Q-Q-Q-A-A 등 다양하게 구성될 수 있다.
    그래서 한 셋을 상담내순번 순서로 읽어 '이어진 질문 묶음 + 뒤따르는 응답 묶음'을 한 쌍으로 만든다.
      - 묶음 안의 여러 문장은 이어 붙인다 (Q-Q-A → 질문 두 문장을 하나로).
      - 한 셋에 질문 묶음이 여러 번 나오면(Q-A-Q-A: 두 질의응답에 번호가 하나로 붙음) 쌍을 나눈다.
      - 셋 맨 앞에 질문보다 먼저 나온 응답은 다른 셋의 것(번호 오류)으로 보고 뺀다.
    쓰는 쌍: 질문이 모두 고객(c)·응답이 모두 점원(s)이고, 응답이 질문보다 뒤에 나온 쌍.
             + 질문·응답이 모두 고객으로 표시됐지만 상담에 질의응답셋이 하나뿐인 쌍 (응답의 발화자 표시 오류, 대부분 디지털가전).
    빼는 것(이상치): 응답 없는 질문·질문 없는 응답, 점원이 묻고 고객이 답한 쌍(고객 문의가 아님), 화자가 섞인 쌍(발화자 라벨 오류),
                    응답 순번이 질문과 같은 쌍(순서를 알 수 없음). 빠진 개수는 reports/data_quality_shop.csv에 남긴다.
    debug=True면 검증용 중간 결과(원천 행, 쌍별 판정, 중복 제거 전 데이터)도 돌려준다 (validate_prep.py).
    """
    parts = []
    for path in sorted(RAW_SHOP.glob("*.zip")):
        split = "V" if "validation" in path.name else "T"
        with zipfile.ZipFile(path) as zf:
            for name in zf.namelist():
                if name.endswith(".csv"):
                    parts.append(pd.read_csv(zf.open(name), encoding="utf-8-sig", dtype=str).assign(split=split))
    raw = pd.concat(parts, ignore_index=True)
    n_raw = len(raw)
    for col in ["발화자", "QA여부", "발화문"]:
        raw[col] = raw[col].str.strip()
    raw["seq"] = pd.to_numeric(raw["상담내순번"], errors="coerce")
    raw["idx"] = pd.to_numeric(raw["IDX"], errors="coerce")
    ok = raw["seq"].notna() & raw["발화자"].isin(["c", "s"]) & raw["QA여부"].isin(["q", "a"]) & raw["발화문"].fillna("").ne("")
    quality = [("원천 행", n_raw), ("형식 이상 행 (열 밀림, 허용값 밖, 빈 발화) 제외", int((~ok).sum()))]
    raw = raw[ok].copy()
    raw["consult_id"] = raw["split"] + "|" + raw["카테고리"] + "|" + raw["상담번호"]
    raw["qa_id"] = raw["consult_id"] + "|" + raw["QA번호"]
    # 한 셋의 발화를 붙여 놓고 상담내순번(같으면 파일 순서) 순으로 읽는다
    raw = raw.sort_values(["qa_id", "seq", "idx"]).reset_index(drop=True)

    isq = raw["QA여부"].eq("q")
    sets = pd.DataFrame({"n_q": isq.groupby(raw["qa_id"]).sum(), "n_a": (~isq).groupby(raw["qa_id"]).sum()})
    quality += [("질의응답셋 전체 (상담번호+QA번호)", len(sets)),
                ("셋 이상: 질문만 있음 (응답 누락)", int(((sets.n_q >= 1) & (sets.n_a == 0)).sum())),
                ("셋 이상: 응답만 있음 (질문 누락)", int(((sets.n_q == 0) & (sets.n_a >= 1)).sum()))]

    # 질문 묶음이 시작될 때마다 쌍 번호를 올린다. 0번 = 셋 맨 앞에 질문보다 먼저 나온 응답
    first = raw["qa_id"].ne(raw["qa_id"].shift())
    start = isq & (first | raw["QA여부"].shift().eq("a"))
    raw["blk"] = start.astype(int).groupby(raw["qa_id"]).cumsum()
    lead = (raw["blk"] == 0) & raw["qa_id"].map(sets["n_q"] >= 1)
    quality.append(("셋 앞에 질문보다 먼저 나온 응답 행 (다른 셋의 번호 오류) 제외", int(lead.sum())))
    r = raw[raw["blk"] > 0].copy()
    r["pid"] = r["qa_id"] + "#" + r["blk"].astype(str)
    rq, spk = r["QA여부"].eq("q"), r["발화자"]
    by = r["pid"]
    st = pd.DataFrame({
        "n_q": rq.groupby(by, sort=False).sum(), "n_a": (~rq).groupby(by, sort=False).sum(),
        "q_c": (rq & spk.eq("c")).groupby(by, sort=False).sum(), "q_s": (rq & spk.eq("s")).groupby(by, sort=False).sum(),
        "a_s": (~rq & spk.eq("s")).groupby(by, sort=False).sum(), "a_c": (~rq & spk.eq("c")).groupby(by, sort=False).sum(),
        "q_last": r["seq"].where(rq).groupby(by, sort=False).max(), "a_first": r["seq"].where(~rq).groupby(by, sort=False).min(),
    })
    st["qa_id"] = r.drop_duplicates("pid").set_index("pid").loc[st.index, "qa_id"]
    noans = st["n_a"] == 0
    pairs = st[~noans]
    quality.append(("응답이 뒤따르지 않는 질문 묶음 제외 (응답 누락, 응답이 앞에만 있던 경우 포함)", int((noans & st["qa_id"].map(sets["n_a"] >= 1)).sum())))
    quality.append(("질문 묶음 + 응답 묶음 쌍 (명세: Q-A, Q-Q-A, Q-A-A 등)", len(pairs)))
    quality.append(("  └ 한 셋에서 나온 두 번째 이후 쌍 (Q-A-Q-A: 질의응답 둘에 번호가 하나)", int((pairs.index.str.rsplit("#", n=1).str[1] != "1").sum())))
    quality.append(("  └ 여러 문장을 이어 붙인 쌍 (질문 또는 응답이 2문장 이상)", int(((pairs.n_q > 1) | (pairs.n_a > 1)).sum())))
    # 질문·응답이 모두 고객(c)으로 표시된 쌍 중 질의응답셋이 하나뿐인 상담: 98%가 디지털가전이고 답이 "네, 교환 가능합니다"처럼
    # 점원의 말이다 → 응답의 발화자 표시만 잘못된 정상 질의응답으로 보고 쓴다 (validate_prep.py V2, 2026-10-08)
    sets_in_consult = raw.groupby("consult_id")["qa_id"].nunique()
    one_set = pairs["qa_id"].str.rsplit("|", n=1).str[0].map(sets_in_consult).eq(1).to_numpy()
    who = np.select([(pairs.q_c == pairs.n_q) & (pairs.a_s == pairs.n_a), (pairs.q_s == pairs.n_q) & (pairs.a_c == pairs.n_a),
                     (pairs.q_c == pairs.n_q) & (pairs.a_c == pairs.n_a) & one_set],
                    ["c→s", "s→c", "c→c 셋 1개"], "섞임")
    for k, label in [("c→s", "질문자→응답자 c→s"), ("s→c", "질문자→응답자 s→c (점원 질문, 제외)"),
                     ("c→c 셋 1개", "질문·응답 모두 고객으로 표시, 상담에 질의응답셋 1개 (응답의 발화자 표시 오류로 보고 사용)"),
                     ("섞임", "질문자·응답자가 같거나 섞임 (발화자 라벨 오류, 제외)")]:
        quality.append((label, int((who == k).sum())))
    cs = pairs[np.isin(who, ["c→s", "c→c 셋 1개"])]
    tie = cs["a_first"] <= cs["q_last"]
    quality.append(("  └ 사용할 쌍 중 응답 순번이 질문과 같음 (순서를 알 수 없음, 제외)", int(tie.sum())))
    use = cs.index[~tie]
    quality.append(("사용한 고객 문의 → 점원 응답 쌍", len(use)))

    u = r[r["pid"].isin(use)]
    q0, q = _merge_role(u[u["QA여부"] == "q"], SHOP_ENTITIES)
    _, a = _merge_role(u[u["QA여부"] == "a"], SHOP_ENTITIES)
    q0, q, a = q0.loc[use], q.loc[use], a.loc[use]
    blk = use.str.rsplit("#", n=1).str[1]
    out = pd.DataFrame({
        "consult_id": q0["consult_id"].to_numpy(),
        "qa_id": np.where(blk == "1", q0["qa_id"].to_numpy(), q0["qa_id"].to_numpy() + "-" + blk.to_numpy()),
        "split": q0["split"].to_numpy(), "category": q0["카테고리"].to_numpy(), "seq": q0["seq"].to_numpy(),
        "intent": q0["인텐트"].to_numpy(), "sentiment": q0["감성"].to_numpy(), "text": q["발화문"].to_numpy(),
        "reply": a["발화문"].to_numpy(),
    })
    for e in SHOP_ENTITIES:
        out[f"ent_{e}"] = q[e].to_numpy()
    reply_ents = a[SHOP_ENTITIES].to_numpy()
    out["reply_tmpl"] = [templatize(t, dict(zip(SHOP_ENTITIES, ev))) for t, ev in zip(out["reply"], reply_ents)]
    out["reply_has_fact"] = out["reply"] != out["reply_tmpl"]
    out["norm"] = out["text"].map(normalize)
    out = out.sort_values(["split", "category", "consult_id", "seq"]).reset_index(drop=True)

    # 완전 중복 제거: 업종·문의·답장이 글자까지 같은 행은 원천에 복사된 상담으로 보고 한 번만 남긴다.
    # 정렬상 학습(T)이 검증(V)보다 앞이라 학습 쪽을 남기고 검증 쪽 복사본을 지운다 → 학습·평가 간 누수 방지.
    # 문의만 같고 답장이 다른 행(실제 반복 문의)은 남긴다.
    key = out["category"] + "" + out["text"] + "" + out["reply"]
    dup = key.duplicated()
    train_keys = set(key[out["split"] == "T"])
    quality.append(("완전 중복 (업종·문의·답장 동일) 제거", int(dup.sum())))
    quality.append(("  └ 그중 검증셋 행이 학습셋과 똑같던 것 (누수)", int((dup & (out["split"] == "V") & key.isin(train_keys)).sum())))
    predup = out
    out = out[~dup].reset_index(drop=True)
    quality.append(("최종 고객 문의 → 점원 응답 쌍", len(out)))
    seq_dup = raw.groupby("consult_id")["seq"].apply(lambda s: s.duplicated().any())
    quality.append(("(참고) 상담내순번이 중복된 상담 — 짝짓기는 QA번호로 하므로 그대로 둠", int(seq_dup.sum())))
    pd.DataFrame(quality, columns=["항목", "개수"]).to_csv(ROOT / "reports" / "data_quality_shop.csv", index=False, encoding="utf-8-sig")
    for k, v in quality:
        print(f"  {k}: {v:,}")
    if debug:
        return out, n_raw, dict(raw=raw, r=r, pairs=pairs.assign(who=who), tie=tie, predup=predup, dup=dup, key=key)
    return out, n_raw


# 개체로 표시되지 않은 금액·숫자도 빈칸으로 ('2만3천9백원', '십구만원', '3 - 5일' 등)
# 원천 데이터가 상호·이름을 가린 표시 ('oo 가구', '저희 oooo테이블'). 영어 단어 속 'oo'(book 등)는 건드리지 않는다
ANON_RE = re.compile(r"(?<![A-Za-z])(?:[oO○]{2,}|\*{3,})(?![A-Za-z])")
NUM_RE = re.compile(r"[\d일이삼사오육칠팔구십백천만,.]*\d[\d일이삼사오육칠팔구십백천만,.]*|[일이삼사오육칠팔구십백천만]{2,}(?=\s?원)")


def templatize(text, ents):
    """답장 속 그 주문만의 사실(개체 값·숫자)을 {슬롯}으로 바꾼다. 예: '9월 4일 출고됩니다' → '{날짜} 출고됩니다'."""
    vals = [(k, v) for k, raw in ents.items() if isinstance(raw, str) for v in raw.split("|") if v.strip()]
    for k, v in sorted(vals, key=lambda kv: -len(kv[1])):
        text = text.replace(v.strip(), "{" + k + "}")
    text = ANON_RE.sub("{조직}", text)  # 원천에서 상호명을 가린 'oo', 'oooo' → 빈칸
    return NUM_RE.sub("{숫자}", text)


def report_shop(df, n_raw):
    lines = []
    p = lambda s="": lines.append(s)  # noqa: E731
    p(f"전체 발화 {n_raw:,}개 중 고객 발화 {len(df):,}개 (학습 {(df.split == 'T').sum():,} / 검증 {(df.split == 'V').sum():,}), "
      f"상담 {df['consult_id'].nunique():,}건, 답장이 붙은 고객 발화 {(df.reply != '').mean():.1%}")
    p("업종: " + ", ".join(f"{k} {v:,}" for k, v in df["category"].value_counts().items()))
    per = df.groupby("consult_id").size()
    p(f"상담당 고객 발화 수: 1개 {(per == 1).mean():.1%}, 2개 {(per == 2).mean():.1%}, 3개 이상 {(per >= 3).mean():.1%}")
    ln = df["text"].str.len()
    p(f"고객 발화 길이(자): 중앙값 {ln.median():.0f}, 25% {ln.quantile(.25):.0f}, 75% {ln.quantile(.75):.0f}")
    it = df["intent"].value_counts()
    p(f"인텐트 {len(it):,}종 — 상위 15: " + ", ".join(f"{k} {v:,}" for k, v in it.head(15).items()))
    p(f"  인텐트별 발화 수: 중앙값 {it.median():.0f}, 상위 50개 인텐트가 전체의 {it.head(50).sum() / len(df):.1%}")
    p("개체 포함 비율: " + ", ".join(f"{e} {(df[f'ent_{e}'] != '').mean():.1%}" for e in SHOP_ENTITIES))
    p()
    p("[반복 정도] 고객 발화")
    for col, label in [("text", "원문 그대로"), ("norm", "정규화")]:
        cnt = df[col].map(df[col].value_counts())
        p(f"  {label}: 고유 {df[col].nunique():,}개 / 전체 {len(df):,}개 — 2회 이상 나온 발화 비율 {(cnt >= 2).mean():.1%}, "
          f"5회 이상 {(cnt >= 5).mean():.1%}, 20회 이상 {(cnt >= 20).mean():.1%}")
    top = df.groupby("norm").agg(n=("text", "size"), ex=("text", "first"), reply=("reply", "first")).sort_values("n", ascending=False).head(25)
    p("[가장 자주 나온 고객 발화 25개 → 첫 답장]")
    for r in top.itertuples():
        p(f"  ({r.n:,}) {r.ex}  →  {r.reply}")
    p()
    p("[같은 인텐트, 다른 답 예시 — 배송_비용_질문]")
    for r in df[df["intent"] == "배송_비용_질문"].head(6).itertuples():
        p(f"  {r.text}  →  {r.reply}")
    return "\n".join(lines)


def main():
    (ROOT / "reports").mkdir(exist_ok=True)
    if any(RAW.glob("*.zip")):  # 비교군(일상 대화)은 없어도 주 실험은 돌아간다
        df = load_dialogs()
        df.to_parquet(OUT / "utterances.parquet", index=False)
        txt = report(df)
        (ROOT / "reports" / "data_summary.txt").write_text(txt, encoding="utf-8")
        print(txt)

    shop, n_raw = load_shop()
    shop.to_parquet(OUT / "shop_qa.parquet", index=False)
    txt = report_shop(shop, n_raw)
    (ROOT / "reports" / "data_summary_shop.txt").write_text(txt, encoding="utf-8")
    print("\n\n========== 소상공인 고객 주문 질의-응답 ==========\n" + txt)


if __name__ == "__main__":
    main()
