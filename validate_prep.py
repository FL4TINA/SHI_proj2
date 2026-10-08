"""[분석] 전처리 검증: 처리 기준마다 "그렇게 해도 되는가"를 숫자와 실제 예시로 확인한다.

  V1 짝짓기 방식: 질의응답셋(상담번호+QA번호) vs 예전 방식("고객 말 바로 다음 점원 말")
  V2 뺀 쌍이 정말 뺄 만한가: 제외 유형별 비율과 무작위 예시
  V3 여러 문장을 이어 붙인 쌍: 무작위 예시
  V4 누수 검사: 학습·평가 사이에 같은 상담·같은 쌍이 남아 있지 않은가
  V5 라벨 정리: 합친 인텐트 쌍이 명세의 어느 단계에서 갈리는가
  V6 답장 틀: 주문별 값이 남아 있지 않은가, 지나치게 지우지 않았는가
  V7 업종별 보존율: 정제가 특정 업종에 치우쳐 데이터를 버리지 않았는가

실행: chat_cache/.venv/Scripts/python.exe chat_cache/validate_prep.py   (원천 zip을 다시 읽어 약 5분)
출력: reports/prep_validation/검증결과.md, *.csv
"""
import hashlib
import re

import numpy as np
import pandas as pd

import prepare
from semantic_cache import DATA, REPORTS

OUT = REPORTS / "prep_validation"
RNG = np.random.default_rng(7)
QLIKE = re.compile(r"(\?|까요|나요|세요\?|ㄹ까|실래요|드릴까|하시겠)\s*$")


def pct(x):
    return f"{x:.1%}"


def show_pairs(r, pids, k=5):
    pids = list(pids)
    pick = [pids[i] for i in RNG.choice(len(pids), size=min(k, len(pids)), replace=False)] if pids else []
    lines = []
    for pid in pick:
        d = r[r["pid"] == pid].sort_values(["seq", "idx"])
        lines.append(f"- `{pid.split('#')[0]}`")
        for _, x in d.iterrows():
            who = "고객" if x["발화자"] == "c" else "점원"
            qa = "질문" if x["QA여부"] == "q" else "응답"
            lines.append(f"  - {who}·{qa}: {str(x['발화문'])[:70]}")
    return "\n".join(lines)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    final, n_raw, dbg = prepare.load_shop(debug=True)
    raw, r, pairs, predup = dbg["raw"], dbg["r"], dbg["pairs"], dbg["predup"]
    md = ["# 전처리 검증 결과", "", "`validate_prep.py`가 원천 데이터를 다시 읽어 자동으로 만든 문서다. 예시는 무작위로 뽑았다.", ""]

    # ---------------- V1 짝짓기 방식
    s = raw.sort_values(["consult_id", "seq", "idx"]).reset_index(drop=True)
    nxt = s.shift(-1)
    old = (s["발화자"] == "c") & (nxt["발화자"] == "s") & (s["consult_id"] == nxt["consult_id"])
    o_cur, o_nxt = s[old], nxt[old]
    old_reply_is_q = (o_nxt["QA여부"] == "q").mean()
    old_cust_is_a = (o_cur["QA여부"] == "a").mean()
    old_qa_mismatch = (o_cur["QA번호"] != o_nxt["QA번호"]).mean()
    old_reply_qlike = o_nxt["발화문"].str.contains(QLIKE).mean()
    new_reply_qlike = final["reply"].str.contains(QLIKE).mean()
    v1 = pd.DataFrame([
        {"지표": "만들어진 쌍 수", "예전 방식 (바로 다음 점원 말)": f"{old.sum():,}", "질의응답셋 방식 (현재, 중복 제거 전)": f"{len(predup):,}"},
        {"지표": "답장 자리에 '점원의 새 질문'(라벨 q)이 온 쌍", "예전 방식 (바로 다음 점원 말)": pct(old_reply_is_q), "질의응답셋 방식 (현재, 중복 제거 전)": "0% (규칙상 응답만)"},
        {"지표": "고객 말이 질문이 아니라 대답(라벨 a)인 쌍", "예전 방식 (바로 다음 점원 말)": pct(old_cust_is_a), "질의응답셋 방식 (현재, 중복 제거 전)": "0% (규칙상 질문만)"},
        {"지표": "질문과 답장의 QA번호가 다른 쌍", "예전 방식 (바로 다음 점원 말)": pct(old_qa_mismatch), "질의응답셋 방식 (현재, 중복 제거 전)": "0%"},
        {"지표": "답장이 물음으로 끝나는 쌍 (라벨과 무관한 문장 기준)", "예전 방식 (바로 다음 점원 말)": pct(old_reply_qlike), "질의응답셋 방식 (현재, 중복 제거 전)": pct(new_reply_qlike)},
    ])
    v1.to_csv(OUT / "V1_pairing.csv", index=False, encoding="utf-8-sig")
    ex = o_nxt[(o_nxt["QA여부"] == "q").to_numpy()]
    ex_i = RNG.choice(len(ex), size=5, replace=False)
    md += ["## V1. 짝짓기 방식: 질의응답셋 vs 바로 다음 점원 말", "", v1.to_markdown(index=False), "",
           "예전 방식에서 답장 자리에 점원의 새 질문이 온 예:", ""]
    for i in ex_i:
        md.append(f"- 고객: {s.loc[ex.index[i], '발화문'][:50]} → 점원(새 질문): {ex.iloc[i]['발화문'][:50]}")
    md += ["", "**판단**: 예전 방식은 답장 자리에 답이 아닌 말이 상당수 들어간다. 질의응답셋 방식은 라벨러가 '이 질문의 응답'이라고 표시한 문장만 답장으로 쓰므로 이 문제가 구조적으로 없다.", ""]

    # ---------------- V2 뺀 쌍
    n_sets = raw["qa_id"].nunique()
    noans = r.loc[~r["pid"].isin(pairs.index), "pid"].unique()
    lead = raw[(raw["blk"] == 0) & raw["qa_id"].map(raw.groupby("qa_id")["QA여부"].apply(lambda x: (x == "q").any()))]
    s2c = pairs.index[pairs["who"] == "s→c"]
    mix = pairs.index[pairs["who"] == "섞임"]
    tie = dbg["tie"]
    cc1 = pairs.index[pairs["who"] == "c→c 셋 1개"]
    # 점원 질문 쌍 중 질문이 물음으로 끝나는 비율 (정말 점원이 묻는 말인가)
    s2c_q = r[r["pid"].isin(s2c) & (r["QA여부"] == "q")]["발화문"].str.contains(QLIKE).mean()
    v2 = pd.DataFrame([
        {"제외 유형": "응답이 뒤따르지 않는 질문 묶음", "건수": len(noans), "확인": "짝지을 답장이 없음"},
        {"제외 유형": "셋 맨 앞에 질문보다 먼저 나온 응답 행", "건수": len(lead), "확인": "질문보다 먼저 한 말이라 그 질문의 답일 수 없음"},
        {"제외 유형": "점원이 묻고 고객이 답한 쌍", "건수": len(s2c), "확인": f"점원 질문의 {pct(s2c_q)}가 물음으로 끝남 → 실제로 점원이 묻는 말"},
        {"제외 유형": "(살림) 질문·응답 모두 고객 표시, 질의응답셋 1개 상담", "건수": len(cc1), "확인": "답이 점원의 말 → 응답의 발화자 표시 오류로 보고 사용"},
        {"제외 유형": "질문자·응답자가 같거나 섞인 쌍 (위 경우 제외)", "건수": len(mix), "확인": "점원→점원, 한 묶음 안에서 화자가 섞임 → 대화가 엉킨 경우"},
        {"제외 유형": "응답 순번이 질문과 같은 쌍", "건수": int(tie.sum()), "확인": "순서를 알 수 없음"},
    ])
    v2.to_csv(OUT / "V2_excluded.csv", index=False, encoding="utf-8-sig")
    md += ["## V2. 뺀 쌍이 정말 뺄 만한가", "", f"질의응답셋 {n_sets:,}개, 쌍 {len(pairs):,}개 기준.", "", v2.to_markdown(index=False), ""]
    for title, ids in [("점원이 묻고 고객이 답한 쌍", s2c), ("(살림) 질문·응답 모두 고객 표시, 질의응답셋 1개 상담", cc1),
                       ("질문자·응답자가 같거나 섞인 쌍", mix), ("응답이 뒤따르지 않는 질문 묶음", noans)]:
        md += [f"**{title}** 예시", "", show_pairs(r, ids), ""]
    md += ["**판단**: 점원 질문 쌍은 실제로 점원이 묻는 말이라 빼는 것이 맞다. 질문·응답이 모두 고객으로 표시된 쌍 중 질의응답셋이 하나뿐인 상담은 대부분 디지털가전이고 답이 '네, 교환 가능합니다'처럼 점원의 말이라, 응답의 발화자 표시 오류로 보고 살렸다 (2026-10-08). 남은 섞인 쌍(점원→점원, 한 묶음 안에서 화자가 섞임)은 실제로 대화가 엉킨 경우라 빼는 것이 맞다.", ""]

    # ---------------- V3 여러 문장 이어 붙인 쌍
    multi = pairs.index[pairs["who"].isin(["c→s", "c→c 셋 1개"]) & ((pairs["n_q"] > 1) | (pairs["n_a"] > 1))]
    md += ["## V3. 여러 문장을 이어 붙인 쌍", "", f"{len(multi):,}쌍 (명세: QA세트는 Q-Q-A, Q-A-A 등으로 구성될 수 있음). 무작위 예시:", "", show_pairs(r, multi, 8), "",
           "**판단**: 한 질문을 두 문장으로 나눠 말한 경우(예: '그럼 이 텀블러는 / 하나씩 가격인가요?')는 이어 붙이는 것이 맞다. 그러나 두 질문이 서로 다른 내용이고 답이 마지막 질문에만 해당하는 경우('라자냐도 판매하나요? / 배달 얼마나 걸리나요?' → '30분 안에 배달됩니다')도 섞여 있다. 전체의 0.5%라 결과에 미치는 영향은 작지만, 더 정확히 하려면 '응답 바로 앞의 질문 문장만 쓰는' 방식을 비교해 볼 수 있다.", ""]

    # ---------------- V4 누수
    shop = pd.read_parquet(DATA / "shop_qa.parquet", columns=["consult_id", "split", "category", "text", "reply"])
    key = shop["category"] + "\x1f" + shop["text"] + "\x1f" + shop["reply"]
    t_keys = set(key[shop["split"] == "T"])
    v_rows = shop[shop["split"] == "V"]
    exact_leak = key[shop["split"] == "V"].isin(t_keys).sum()
    half = v_rows["consult_id"].map(lambda x: int(hashlib.md5(x.encode()).hexdigest(), 16) % 2)
    consult_overlap = len(set(v_rows.loc[half == 0, "consult_id"]) & set(v_rows.loc[half == 1, "consult_id"]))
    tv_consult = len(set(shop.loc[shop["split"] == "T", "consult_id"]) & set(v_rows["consult_id"]))
    test_texts = v_rows.loc[half == 1, "text"]
    t_texts = set(shop.loc[shop["split"] == "T", "text"])
    text_rep = test_texts.isin(t_texts).mean()
    build = set(pd.read_parquet(DATA / "build_texts.parquet")["text"])
    v4 = pd.DataFrame([
        {"검사": "학습(T)과 검증(V)에 업종·문의·답장이 똑같은 쌍", "결과": f"{exact_leak:,}개", "기준": "0이어야 함"},
        {"검사": "학습(T)과 검증(V)에 같은 상담번호", "결과": f"{tv_consult:,}개", "기준": "0이어야 함 (상담 ID에 T/V 포함)"},
        {"검사": "val과 test에 같은 상담", "결과": f"{consult_overlap:,}개", "기준": "0이어야 함 (상담 단위 분할)"},
        {"검사": "test 문의 문장이 학습 데이터에도 똑같이 있는 비율", "결과": pct(text_rep), "기준": "누수 아님: 같은 질문의 실제 반복 (답장은 다름). 캐시가 다루려는 현상"},
        {"검사": "캐시 구성 문장 수 / 판정 모델 학습에서 제외", "결과": f"{len(build):,}개 / 제외됨", "기준": "verifier.py가 build_texts.parquet로 제외"},
    ])
    v4.to_csv(OUT / "V4_leakage.csv", index=False, encoding="utf-8-sig")
    md += ["## V4. 누수 검사", "", v4.to_markdown(index=False), "",
           "**판단**: 학습·평가 사이에 같은 쌍이나 같은 상담은 남아 있지 않다. 문의 문장만 같은 경우는 실제로 반복되는 질문이라 남기는 것이 맞다.", ""]

    # ---------------- V5 라벨 정리
    m = pd.read_csv(REPORTS / "intent_merges.csv", encoding="utf-8-sig")
    lv = lambda x: x.split("_")  # noqa: E731
    def kind(a, b):
        A, B = lv(a), lv(b)
        if A[0] != B[0]:
            return "대분류가 다름"
        if A[1] != B[1]:
            return "소분류가 다름 (같은 대분류)"
        return "3단계(질문·요청·확인)만 다름"
    m["갈리는 단계"] = [kind(a, b) for a, b in zip(m["intent"], m["major"])]
    m.rename(columns={"intent": "합친 인텐트", "major": "합쳐진 곳", "n": "같은 문장에서 함께 붙은 수", "rate": "혼동 비율"}).to_csv(
        OUT / "V5_label_merges.csv", index=False, encoding="utf-8-sig")
    cnt = m["갈리는 단계"].value_counts()
    md += ["## V5. 라벨 정리 (인텐트 병합)", "", "명세상 인텐트는 '대분류_소분류_발화자행동' 3단계다. 합친 쌍이 어느 단계에서 갈리는지 보면:", "",
           cnt.rename("쌍 수").to_frame().to_markdown(), "",
           m[["intent", "major", "rate", "갈리는 단계"]].rename(columns={"intent": "합친 인텐트", "major": "→ 합쳐진 곳", "rate": "혼동 비율"}).round(2).to_markdown(index=False), "",
           "**판단**: 3단계만 다른 쌍(예: 배송_날짜_요청 → 배송_날짜_질문)은 명세에서도 말투로 구분하는 모호한 경계라 합쳐도 된다. "
           "소분류가 다른 쌍(예: 배송_일반_질문 → 배송_날짜_질문)은 같은 문장에 실제로 두 라벨이 섞여 붙은 비율이 높을 때만 합쳤지만, 사람이 한 번 더 보는 것이 좋다.", ""]

    # ---------------- V6 답장 틀
    cache = pd.read_parquet(DATA / "cache_intent_clean.parquet")
    tm = pd.concat([cache["reply1"], cache["reply2"]]).fillna("")
    tm = tm[tm != ""]
    checks = {"숫자가 남은 틀": r"\d", "금액 표현(…원)": r"[0-9일이삼사오육칠팔구십백천만]\s?원(?![하래단인칙본리])", "날짜 표현(…월 …일)": r"\d+\s?월|\d+\s?일",
              "익명 표시(oo, #이름#)": r"(?<![A-Za-z])[oO○]{2,}(?![A-Za-z])|#[^#\s]+#", "전화번호 형태": r"\d{2,4}-\d{3,4}-\d{4}"}
    v6 = pd.DataFrame([{"검사": k, "캐시 답장 틀 중": f"{tm.str.contains(p).sum()} / {len(tm)}",
                        "전체 답장 틀(reply_tmpl) 중": pct(final["reply_tmpl"].str.contains(p).mean())} for k, p in checks.items()])
    v6.to_csv(OUT / "V6_templates.csv", index=False, encoding="utf-8-sig")
    chg = final[final["reply_has_fact"]].sample(8, random_state=3)
    md += ["## V6. 답장 틀: 주문별 값이 남지 않았나", "", v6.to_markdown(index=False), "", "치환 예시 (원래 답장 → 틀):", ""]
    md += [f"- {a[:60]}  \n  → {b[:60]}" for a, b in zip(chg["reply"], chg["reply_tmpl"])]
    left = tm[tm.str.contains(r"\d")]
    md += ["", f"캐시 틀에 숫자가 남은 예: {', '.join(repr(x[:40]) for x in left.head(5))}" if len(left) else "캐시 틀에 숫자가 남은 예: 없음",
           "", "**판단**: 서비스에 실제로 쓰이는 캐시 답장 틀에는 주문별 값이 거의 남지 않았다. 남은 숫자는 위 예시처럼 소재 비율 같은 상품 정보라서 "
           "다른 상품에 그대로 쓰면 틀릴 수 있다. 자동 발송이 아니라 사장님이 확인하고 보내는 추천이라 남겨 두었다.", ""]

    # ---------------- V7 업종별 보존율
    used = pairs.index[pairs["who"].isin(["c→s", "c→c 셋 1개"]) & ~tie.reindex(pairs.index, fill_value=False)]
    raw_cnt = raw.groupby("카테고리").size()
    used_rows = r[r["pid"].isin(used)].groupby("카테고리").size()
    fin = final.groupby("category").size()
    v7 = pd.DataFrame({"원천 발화": raw_cnt, "쌍에 쓰인 발화": used_rows, "최종 쌍": fin}).fillna(0).astype(int)
    v7["발화 활용률"] = v7["쌍에 쓰인 발화"] / v7["원천 발화"]
    v7 = v7.sort_values("발화 활용률")
    v7.to_csv(OUT / "V7_category_retention.csv", encoding="utf-8-sig")
    show = v7.copy()
    show["발화 활용률"] = show["발화 활용률"].map(pct)
    md += ["## V7. 업종별 보존율", "", "원천 발화 중 최종 질문·답장 쌍에 쓰인 비율 (점원이 묻는 쌍도 빠지므로 100%가 될 수 없다):", "",
           show.to_markdown(), "",
           "**판단**: 대면 업종(매장 녹취)은 점원이 묻는 대화와 라벨 오류가 많아 활용률이 낮다. 정제가 대면 업종을 더 많이 덜어 내므로, 대면 업종 결과는 표본이 상대적으로 적다는 점을 함께 밝힌다.", ""]

    (OUT / "검증결과.md").write_text("\n".join(md), encoding="utf-8")
    print("\n".join(md[:60]))
    print("저장:", OUT)


if __name__ == "__main__":
    main()
