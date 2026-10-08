"""[서비스·보조] Streamlit 분석 대시보드: 고객 문의 → 캐시 적중 여부 → 추천 답장 틀 (사장님이 최종 선택).
실제 서비스 화면은 server.py(답장도우미 웹)이고, 이 파일은 수치·곡선을 보는 분석용이다.

실행: chat_cache/run_app.bat  (또는 chat_cache/.venv/Scripts/python.exe -m streamlit run chat_cache/app.py)
"""
import hashlib
import html
import re
import sys
from pathlib import Path

import joblib
import matplotlib
import numpy as np
import pandas as pd
import streamlit as st

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
from semantic_cache import DATA, EMB_MODEL  # noqa: E402
from verifier import S_MIN, features, too_short, top2  # noqa: E402

LABEL = "intent_clean"
REP = ROOT / "reports" / LABEL


def lgbm_threshold():
    """verifier.py가 val에서 고른 LightGBM 확률 기준값."""
    r = pd.read_csv(REP / "verifier_results.csv", encoding="utf-8-sig")
    return float(r.loc[r["방식"].str.contains("LightGBM"), "기준값(val)"].iloc[0])


MODES = {
    "원문 방식 (유사도 기준값)": {"col": "sim", "default": 0.65, "min": 0.50, "max": 0.98, "step": 0.01},
    "LightGBM 판정 (확률 기준값)": {"col": "p", "default": lgbm_threshold(), "min": 0.0, "max": 1.0, "step": 0.01},
}
plt.rcParams["font.family"] = "Malgun Gothic"
plt.rcParams["axes.unicode_minus"] = False


@st.cache_resource
def load():
    import torch
    from sentence_transformers import SentenceTransformer
    device = "cuda" if torch.cuda.is_available() else "cpu"
    model = SentenceTransformer(EMB_MODEL, device=device)
    if device == "cuda":
        model.half()
    cache = pd.read_parquet(DATA / f"cache_{LABEL}.parquet")
    C = np.load(DATA / f"cache_emb_{LABEL}.npy")
    clf = joblib.load(REP / "verifier_lgbm.pkl")
    scored = pd.read_parquet(REP / "test_scored.parquet")
    return model, device, cache, C, clf, scored


@st.cache_data
def examples():
    df = pd.read_parquet(DATA / "shop_qa.parquet", columns=["split", "text", "category", "reply"])
    return df[(df["split"] == "V") & (df["reply"] != "")].sample(5000, random_state=0).reset_index(drop=True)


@st.cache_data
def conversations():
    """test 쪽(검증 데이터를 상담 단위로 반으로 나눈 평가용) 실제 상담: 고객 발화 순서대로, 각 발화 뒤의 가게 답장."""
    df = pd.read_parquet(DATA / "shop_qa.parquet", columns=["consult_id", "split", "category", "seq", "text", "reply", LABEL])
    v = df[df["split"] == "V"]
    v = v[v["consult_id"].map(lambda x: int(hashlib.md5(x.encode()).hexdigest(), 16) % 2) == 1]
    v = v.sort_values(["consult_id", "seq"]).reset_index(drop=True)
    turns = v.groupby("consult_id").size()
    return v, turns


def judge_many(texts, categories):
    """문의 여러 개를 한 번에: 1단계 유사도·매칭 캐시, 2단계 LightGBM 확률."""
    model, _, cache, C, clf, _ = load()
    E = model.encode(list(texts), normalize_embeddings=True, convert_to_numpy=True).astype(np.float32)
    s1, s2, c = top2(E, C)
    p = np.zeros(len(texts))
    m = s1 >= S_MIN  # LightGBM은 1단계 후보(유사도≥0.8)에만 적용
    if m.any():
        q = pd.DataFrame({"text": list(texts), "category": list(categories)})[m].reset_index(drop=True)
        p[m] = clf.predict_proba(features(q, s1[m], s2[m], c[m], cache))[:, 1]
    return s1.astype(float), c.astype(int), p


def judge(text, category):
    s, c, p = judge_many([text], [category])
    return float(s[0]), int(c[0]), float(p[0])


def is_hit(s, p, cfg, thr, texts):
    if cfg["col"] == "sim":
        return s >= thr
    short = np.array([too_short(t) for t in texts])  # 너무 짧은 문의는 AI 판정에서 추천하지 않음
    return (s >= S_MIN) & (p >= thr) & ~short


def decision_card(s, p, entry, hit, label_ok):
    """고객 메시지와 실제 가게 답장 사이에 끼우는 시스템 판정 카드."""
    prob = f"확률 {p:.2f}" if s >= S_MIN else "LightGBM 판정 대상 아님(유사도 0.8 미만)"
    if hit:
        head = f'<b style="color:#1a7f37">캐시 적중</b> · LLM 호출 없이 추천 · 유사도 {s:.2f} · {prob}'
        ok = ("라벨 기준 맞는 추천" if label_ok else "라벨 기준 다른 질문 (틀린 추천 가능성)")
        body = (f'<div style="margin-top:4px">매칭: {html.escape(entry["rep_text"])} <span style="color:#57606a">({ok})</span></div>'
                f'<div style="margin-top:4px">추천 답장 틀: {slots(entry["reply1"])}</div>')
    else:
        head = f'<b style="color:#cf222e">캐시 미스</b> → LLM 호출 · 유사도 {s:.2f} · {prob}'
        body = f'<div style="margin-top:4px;color:#57606a">가장 가까운 캐시: {html.escape(entry["rep_text"])}</div>'
    st.markdown(f'<div style="margin:4px 8% 4px 8%;border:1px dashed #8c959f;border-radius:8px;padding:6px 10px;'
                f'font-size:0.88em;color:#1f1f1f;background:#f6f8fa">{head}{body}</div>', unsafe_allow_html=True)


def slots(t):
    """답장 틀의 {빈칸}을 강조한다."""
    t = html.escape(t)
    return re.sub(r"\{([^}]+)\}", r'<span style="background:#fde68a;color:#1f1f1f;border-radius:4px;padding:0 4px">\1</span>', t)


def bubble(text, who):
    side, bg = ("flex-start", "#e8eef9") if who == "고객" else ("flex-end", "#e6f4ea")
    st.markdown(f'<div style="display:flex;justify-content:{side}"><div style="background:{bg};color:#1f1f1f;'
                f'padding:8px 12px;border-radius:12px;max-width:75%"><b>{who}</b><br>{html.escape(text)}</div></div>',
                unsafe_allow_html=True)


st.set_page_config(page_title="시맨틱 캐시 프로토타입", layout="wide")
st.title("시맨틱 캐시 프로토타입: 고객 문의 → 답장 추천")
st.caption("소상공인 고객 주문 질의-응답 데이터로 만든 캐시(대표 문의 729개, 답장은 {빈칸} 틀). 적중하면 LLM을 부르지 않고 틀을 추천하고, 사장님이 최종 선택한다.")

model, device, cache, C, clf, scored = load()
ss = st.session_state
for k, v in {"n_query": 0, "n_hit": 0, "n_llm": 0, "current": None, "text": "", "category": cache["category"].iloc[0], "actual": ""}.items():
    ss.setdefault(k, v)

with st.sidebar:
    st.header("판정 설정")
    mode = st.radio("판정 방식", list(MODES))
    cfg = MODES[mode]
    thr = st.slider("기준값", cfg["min"], cfg["max"], cfg["default"], cfg["step"])
    st.caption(f"원문 방식 기본값 0.65(당근 블로그), LightGBM 기본값 {MODES['LightGBM 판정 (확률 기준값)']['default']:.2f}(정리된 라벨 기준 정확도 95%를 val에서 맞춘 값)")
    st.divider()
    if st.button("집계 초기화"):
        ss.n_query = ss.n_hit = ss.n_llm = 0
        ss.current = None
        st.rerun()

tab_replay, tab_chat, tab_sim = st.tabs(["실제 상담 재생", "채팅 시뮬레이션 (직접 입력)", "기준값 시뮬레이션 (test 15.5만 건)"])

with tab_replay:
    st.caption("평가(test)에 쓴 실제 상담을 대화 순서대로 보여 준다. 고객 메시지마다 시스템이 무엇을 했을지(점선 카드)를 "
               "실제 가게 답장(초록 말풍선)과 나란히 놓아 비교한다. 판정 방식·기준값은 왼쪽 설정을 따른다.")
    conv, turns = conversations()
    r1, r2, r3 = st.columns([2, 2, 1])
    view = r1.radio("보기", ["상담 1건 재생", "문의함 20건 연속"], horizontal=True)
    pool = r2.radio("상담 고르기", ["여러 번 주고받은 상담", "모든 상담"], horizontal=True)
    cat_pick = r3.selectbox("업종", ["전체"] + sorted(conv["category"].unique()))
    ids = turns[turns >= 2].index if pool == "여러 번 주고받은 상담" else turns.index
    if cat_pick != "전체":
        ids = ids.intersection(conv.loc[conv["category"] == cat_pick, "consult_id"].unique())
    if st.button("다른 상담 불러오기", type="primary") or "replay_ids" not in ss or ss.get("replay_key") != (view, pool, cat_pick):
        n_pick = 1 if view == "상담 1건 재생" else 20
        ss.replay_ids = list(pd.Series(ids).sample(min(n_pick, len(ids))))
        ss.replay_key = (view, pool, cat_pick)
    rows = conv[conv["consult_id"].isin(ss.replay_ids)]
    rows = rows.set_index("consult_id").loc[ss.replay_ids].reset_index()  # 고른 순서대로
    s_all, c_all, p_all = judge_many(rows["text"], rows["category"])
    hit_all = is_hit(s_all, p_all, cfg, thr, rows["text"])
    ok_all = rows[LABEL].to_numpy() == cache["intent"].to_numpy()[c_all]

    k1, k2, k3, k4 = st.columns(4)
    k1.metric("고객 메시지", len(rows))
    k2.metric("캐시 적중 (LLM 호출 없음)", int(hit_all.sum()))
    k3.metric("그중 라벨 기준 맞는 추천", int((hit_all & ok_all).sum()))
    k4.metric("LLM 호출", int((~hit_all).sum()))
    st.caption(f"{mode}, 기준값 {thr:.2f} · 상담 {len(ss.replay_ids)}건 · '라벨 기준'은 인텐트 일치로 본 자동 판정이라 사람 판단과 다를 수 있음")
    st.divider()

    for n, cid in enumerate(ss.replay_ids, 1):
        part = rows.index[rows["consult_id"] == cid]
        if view == "문의함 20건 연속":
            st.markdown(f"**{n}. {rows.at[part[0], 'category']}** 상담")
        else:
            st.markdown(f"**{rows.at[part[0], 'category']}** 업종 상담 · 고객 메시지 {len(part)}개")
        for i in part:
            bubble(rows.at[i, "text"], "고객")
            decision_card(s_all[i], p_all[i], cache.iloc[c_all[i]], bool(hit_all[i]), bool(ok_all[i]))
            if rows.at[i, "reply"]:
                bubble(rows.at[i, "reply"], "가게 (실제 답장)")
        if view == "문의함 20건 연속":
            st.divider()

with tab_chat:
    cats = sorted(cache["category"].unique())
    if st.button("예시 문의 불러오기 (검증 데이터에서 무작위)"):
        ex = examples().sample(1).iloc[0]
        ss.text, ss.category, ss.actual = ex["text"], ex["category"], ex["reply"]
    with st.form("ask"):
        c1, c2 = st.columns([4, 1])
        text = c1.text_input("고객 문의", value=ss.text, placeholder="예: 배송 언제 되나요?")
        category = c2.selectbox("업종", cats, index=cats.index(ss.category) if ss.category in cats else 0)
        sent = st.form_submit_button("문의 받기", type="primary")
    if sent and text.strip():
        if text != ss.text:  # 직접 입력한 문의는 실제 답장이 없다
            ss.actual = ""
        ss.text, ss.category = text, category
        s, c, p = judge(text, category)
        score = s if cfg["col"] == "sim" else p
        hit = score >= thr and (cfg["col"] == "sim" or (s >= S_MIN and not too_short(text)))
        ss.current = {"text": text, "s": s, "c": c, "p": p, "hit": hit, "mode": mode, "thr": thr, "more": False}
        ss.n_query += 1
        ss.n_hit += int(hit)
        ss.n_llm += int(not hit)

    cur = ss.current
    if cur:
        e = cache.iloc[cur["c"]]
        bubble(cur["text"], "고객")
        st.markdown("")
        info = (f"가장 가까운 대표 문의: **{e['rep_text']}** · 유사도 **{cur['s']:.3f}** · "
                f"LightGBM 확률 **{cur['p']:.2f}**{'' if cur['s'] >= S_MIN else ' (유사도 0.8 미만이라 판정 대상 아님)'} · "
                f"군집 {e['size']:,}문장, 인텐트 {e['intent']} (순도 {e['purity']:.0%})")
        if cur["hit"]:
            st.success(f"캐시 적중 — LLM 호출 없이 추천합니다 ({cur['mode']}, 기준값 {cur['thr']:.2f})")
            st.markdown(info)
            st.markdown("**추천 답장 (빈칸은 사장님이나 주문 시스템이 채움)**")
            for r in [e["reply1"], e["reply2"]]:
                if r:
                    st.markdown(f'<div style="border:1px solid #d0d7de;border-radius:8px;padding:8px 12px;margin:4px 0">{slots(r)}</div>',
                                unsafe_allow_html=True)
            if not cur["more"] and st.button("추천이 맞지 않아요 → 다른 추천 보기 (LLM 호출)"):
                cur["more"] = True
                ss.n_llm += 1
                st.rerun()
        else:
            st.error(f"캐시 미스 — LLM을 호출합니다 ({cur['mode']}, 기준값 {cur['thr']:.2f})")
            if cfg["col"] != "sim" and too_short(cur["text"]):
                st.caption("문의가 너무 짧아(글자 2개 이하) 앞 대화 없이는 뜻을 알 수 없어 추천하지 않습니다.")
            st.markdown(info)
        if cur["more"] or not cur["hit"]:
            st.markdown("**LLM 응답** (프로토타입에는 LLM이 연결되어 있지 않아, 예시 문의면 데이터의 실제 가게 답장을 대신 표시)")
            bubble(ss.actual or "(LLM 미연결 — 직접 입력한 문의에는 표시할 답장이 없습니다)", "가게")

with tab_sim:
    col = cfg["col"]
    if col == "sim":
        hit = scored["sim"].to_numpy() >= thr
    else:
        hit = scored["keep"].to_numpy() & (scored["p"].to_numpy() >= thr)
    y = scored["y"].to_numpy() == 1
    n = len(scored)
    right, wrong = (hit & y).sum() / n * 100, (hit & ~y).sum() / n * 100
    st.markdown(f"**{mode}, 기준값 {thr:.2f}** — test {n:,}건에 적용한 결과 (정확도는 정리된 인텐트 라벨 기준)")
    m1, m2, m3, m4 = st.columns(4)
    m1.metric("캐시 적중률", f"{hit.mean():.1%}")
    m2.metric("적중 정확도 (라벨 기준)", f"{y[hit].mean():.1%}" if hit.any() else "-")
    m3.metric("100건당 맞는 캐시 / 틀린 캐시", f"{right:.1f} / {wrong:.1f}")
    m4.metric("실제 LLM 절감 (틀리면 다시 호출)", f"{right:.1f}%")

    grid = np.round(np.arange(cfg["min"], cfg["max"] + 1e-9, 0.01), 2)
    pts = []
    for t in grid:
        h = scored["sim"].to_numpy() >= t if col == "sim" else scored["keep"].to_numpy() & (scored["p"].to_numpy() >= t)
        pts.append((h.mean() * 100, y[h].mean() * 100 if h.any() else np.nan))
    pts = np.array(pts)
    fig, ax = plt.subplots(figsize=(6.5, 3.6), dpi=130)
    ax.plot(pts[:, 0], pts[:, 1], color="#2a78d6", lw=2)
    ax.scatter([hit.mean() * 100], [y[hit].mean() * 100 if hit.any() else np.nan], s=60, color="#eb6834", zorder=3, label="현재 기준값")
    ax.set_xlabel("캐시 적중률 (%)")
    ax.set_ylabel("적중 정확도, 라벨 기준 (%)")
    ax.grid(color="#e4e3df", lw=0.6)
    for s_ in ["top", "right"]:
        ax.spines[s_].set_visible(False)
    ax.legend(frameon=False)
    fig.tight_layout()
    st.pyplot(fig)

    st.markdown("**사람 판정으로 확인한 지점** (질의응답셋 기준으로 짝짓기를 고치기 **전** 데이터에서 Claude가 50~100개씩 판정, 사용자 검토 전 — 새 데이터로 다시 판정 필요)")
    st.table(pd.DataFrame([
        {"운영 지점": "원문 방식, 유사도 0.65", "적중률": "61.4%", "사람 판정 정확도": "약 60% (46~72%)", "100건당 맞는/틀린 캐시": "36.8 / 24.6"},
        {"운영 지점": "LightGBM, 확률 0.76", "적중률": "18.8%", "사람 판정 정확도": "약 86% (74~93%)", "100건당 맞는/틀린 캐시": "16.2 / 2.6"},
        {"운영 지점": "군집 순도≥0.9, 유사도 0.91 (원래 라벨)", "적중률": "7.0%", "사람 판정 정확도": "약 95% (추정)", "100건당 맞는/틀린 캐시": "6.6 / 0.4"},
    ]))

    st.markdown("**현재 기준값의 적중 예시 10개**")
    ex = scored[hit].sample(min(10, int(hit.sum())), random_state=1) if hit.any() else scored.head(0)
    st.dataframe(ex.assign(라벨=np.where(ex["y"] == 1, "일치", "불일치"))[["sim", "p", "라벨", "text", "rep_text", "reply1"]]
                 .rename(columns={"sim": "유사도", "p": "LGBM 확률", "text": "고객 문의", "rep_text": "캐시 대표 문의", "reply1": "추천 답장 틀"}),
                 width="stretch", hide_index=True)

# 누적 집계는 이번 문의 처리 뒤에 그려야 숫자가 바로 반영된다
with st.sidebar:
    st.header("누적 집계 (채팅 탭)")
    st.metric("문의", ss.n_query)
    st.metric("캐시 적중", ss.n_hit)
    st.metric("LLM 호출 (미스 + 다른 추천 보기)", ss.n_llm)
    st.metric("LLM 호출 절감률", f"{1 - ss.n_llm / ss.n_query:.0%}" if ss.n_query else "-")
    st.caption(f"임베딩 bge-m3 ({device})")
