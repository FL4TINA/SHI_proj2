"""문의 군집의 품질을 계산하고 대표 문의·답변을 고르는 보조 함수들.
노드의 연결은 pipelines/cache_building/, 실제 대표 선택 계산은 이 파일에 있다."""
import numpy as np
import pandas as pd

def cluster_quality(labels, intents):
    """입력: 문의별 군집 번호(labels), 문의 종류 이름표(intents).
    처리: -1인 노이즈를 제외하고, 각 군집의 가장 많은 의도 수를 센다.
    출력: 군집 수, 전체 문의 중 군집에 포함된 비율, 포함된 문의의 다수 의도 일치 비율.
    예: 10개 중 8개가 군집에 들어가고 그중 7개가 각 군집의 다수 의도면 포함률 80%, 순도 87.5%다.
    군집별 순도를 단순 평균내는 대신, 문의 개수를 기준으로 합쳐 계산한다."""
    m = labels >= 0
    if not m.any():
        return 0, 0.0, 0.0
    d = pd.DataFrame({"c": labels[m], "i": intents[m]})
    top = d.groupby("c")["i"].agg(lambda s: s.value_counts().iloc[0])
    return labels[m].max() + 1, m.mean(), top.sum() / m.sum()


def build_cache(b, E, R):
    """군집마다 대표 문의(중심에 가장 가까운 문의)와 대표 답장 틀(답장들 중심에 가장 가까운 것)."""
    rows = []
    for c, idx in b.groupby("cluster").indices.items():  # b는 0..n-1 인덱스라 위치 = 행 번호
        if c < 0:  # DBSCAN 노이즈
            continue
        cen = E[idx].mean(0)
        rep = idx[np.argmax(E[idx] @ cen)]
        has_reply = idx[b["reply_tmpl"].to_numpy()[idx] != ""]
        if len(has_reply):
            rc = R[has_reply].mean(0)
            rc_n = rc / np.linalg.norm(rc)
            sims = R[has_reply] @ rc_n
            order = has_reply[np.argsort(-sims)]
            replies = list(dict.fromkeys(b["reply_tmpl"].to_numpy()[order]))[:2]  # 원문: 추천 문장 2개 이상
            consistency = float(sims.mean())
        else:
            replies, consistency = [], 0.0
        it = b["intent"].to_numpy()[idx]
        vc = pd.Series(it).value_counts()
        rows.append({"cluster": c, "size": len(idx), "rep_text": b["text"].to_numpy()[rep], "rep_idx": rep,
                     "intent": vc.index[0], "purity": vc.iloc[0] / len(idx),
                     "category": pd.Series(b["category"].to_numpy()[idx]).value_counts().index[0],
                     "reply1": replies[0] if replies else "", "reply2": replies[1] if len(replies) > 1 else "",
                     "consistency": consistency,
                     "fact_rate": b["reply_has_fact"].to_numpy()[idx].mean()})
    return pd.DataFrame(rows)
