"""1단계: AI-Hub 대화 데이터 → 발화 단위 표.

출력: chat_cache/data/shop_qa.parquet (소상공인 고객 주문 질의-응답, 주 실험)
  consult_id, split, category(업종), intent, 고객 발화 text, 가게 답장 reply, ent_*(개체), norm
출력: chat_cache/data/utterances.parquet (주제별 텍스트 일상 대화, 비교군)
  dialog_id, split(T/V), platform, subject, speaker_type, line_id, speaker, sex, age, speech_act,
  text, norm(반복 비교용 정규화 텍스트), reply(상대 화자의 바로 다음 발화, 없으면 빈 문자열)
"""
import json
import re
import zipfile
from pathlib import Path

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


def load_shop():
    """소상공인 고객 주문 질의-응답: 고객(c) 발화마다 같은 상담의 바로 다음 가게(s) 발화를 답장으로 붙인다."""
    parts = []
    for path in sorted(RAW_SHOP.glob("*.zip")):
        split = "V" if "validation" in path.name else "T"
        with zipfile.ZipFile(path) as zf:
            for name in zf.namelist():
                if name.endswith(".csv"):
                    parts.append(pd.read_csv(zf.open(name), encoding="utf-8-sig", dtype=str).assign(split=split))
    raw = pd.concat(parts, ignore_index=True)
    raw["발화자"] = raw["발화자"].str.strip()
    raw["seq"] = pd.to_numeric(raw["상담내순번"], errors="coerce")
    ok = raw["seq"].notna() & raw["발화자"].isin(["c", "s"]) & raw["발화문"].notna()
    print(f"[소상공인] 형식 이상(열 밀림 등)으로 제외한 행: {(~ok).sum():,} / {len(raw):,}")
    raw = raw[ok]
    raw = raw.sort_values(["split", "카테고리", "상담번호", "seq"]).reset_index(drop=True)
    key = raw["split"] + "|" + raw["카테고리"] + "|" + raw["상담번호"]
    nxt = raw.groupby(key)[["발화자", "발화문"] + SHOP_ENTITIES].shift(-1)
    c = raw[raw["발화자"] == "c"].copy()
    is_reply = (nxt.loc[c.index, "발화자"] == "s").to_numpy()
    out = pd.DataFrame({
        "consult_id": key[c.index], "split": c["split"], "category": c["카테고리"], "seq": c["seq"],
        "intent": c["인텐트"], "sentiment": c["감성"], "text": c["발화문"].str.strip(),
        "reply": nxt.loc[c.index, "발화문"].where(is_reply, "").fillna("").str.strip(),
    })
    for e in SHOP_ENTITIES:
        out[f"ent_{e}"] = c[e].fillna("").str.strip()
    reply_ents = nxt.loc[c.index, SHOP_ENTITIES].to_numpy()
    out["reply_tmpl"] = [templatize(t, dict(zip(SHOP_ENTITIES, ev)) if ok else {})
                         for t, ev, ok in zip(out["reply"], reply_ents, is_reply)]
    out["reply_has_fact"] = out["reply"] != out["reply_tmpl"]
    out["norm"] = out["text"].map(normalize)
    return out.reset_index(drop=True), len(raw)


# 개체로 표시되지 않은 금액·숫자도 빈칸으로 ('2만3천9백원', '십구만원', '3 - 5일' 등)
NUM_RE = re.compile(r"[\d일이삼사오육칠팔구십백천만,.]*\d[\d일이삼사오육칠팔구십백천만,.]*|[일이삼사오육칠팔구십백천만]{2,}(?=\s?원)")


def templatize(text, ents):
    """답장 속 그 주문만의 사실(개체 값·숫자)을 {슬롯}으로 바꾼다. 예: '9월 4일 출고됩니다' → '{날짜} 출고됩니다'."""
    vals = [(k, v) for k, raw in ents.items() if isinstance(raw, str) for v in raw.split("|") if v.strip()]
    for k, v in sorted(vals, key=lambda kv: -len(kv[1])):
        text = text.replace(v.strip(), "{" + k + "}")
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
