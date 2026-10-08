"""E10 reply_has_fact 개선.
정답: Claude가 답장 160건을 읽고 '다른 주문·상품·가게에 그대로 쓰면 틀릴 수 있는 정보가 있나'를 판정 (sample.csv의 id 기준).
비교: 기존 규칙(답장 ≠ 틀, 즉 숫자·개체명이 있음) vs 개선 규칙(기존 + 상대 날짜·주문/재고 상태·상품 속성 단어).
영향: 개선 규칙으로 군집의 fact_rate를 다시 계산해 판정 모델을 재학습."""
import re, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "_common"))
from base import *  # noqa: F401,F403
OUT = Path(__file__).resolve().parent
# ---- Claude 판정: 사실 있음(True)인 id. 나머지는 False
TRUE_T = {f"T{i:03d}" for i in range(1, 31)} - {"T016", "T017", "T020"}          # 기존 True 30건 중 3건은 실제로 사실 없음
TRUE_F = {f"F{i:03d}" for i in [1, 2, 9, 13, 14, 15, 16, 17, 19, 20, 21, 23, 24, 27, 28, 29, 30]}   # 기존 False 30건 중 17건은 실제로 사실 있음
FALSE_N = {5, 6, 11, 13, 30, 34, 44, 52, 63, 74, 75, 76, 80, 81, 84, 86, 87, 91, 100}
TRUE_N = {f"N{i:03d}" for i in range(1, 101) if i not in FALSE_N}
TRUTH = TRUE_T | TRUE_F | TRUE_N
TIME = r"오늘|금일|당일|내일|익일|명일|어제|전일|모레|이번 ?주|다음 ?주|금주|차주|주말|[월화수목금토일]요일|오전|오후|추석|설 ?전|연휴"
STATUS = r"출고|발송|입고|품절|재고|소진|배송 ?완료|수령|접수|환불|취소|누락|오배송|잘못 (보내|배송)|제작 ?중|준비 ?중"
PROP = (r"재질|소재|원단|두께|사이즈|호환|장착|정품|국내산|수입|원산지|제조|성분|세탁|방수|보관|용량|무게|길이|구성|색상|모델|"
        r"출시|리뉴얼|단계|세트|샘플|사은품|할인|행사|무료 ?배송|택배|가능합니다|불가")
NEW_RE = re.compile(f"{TIME}|{STATUS}|{PROP}")
def new_flag(reply, old):
    return old | reply.str.contains(NEW_RE)

s = pd.read_csv(OUT / "sample.csv", encoding="utf-8-sig")
s["정답"] = s["id"].isin(TRUTH)
s["기존"] = s["reply_has_fact"].astype(bool)
s["개선"] = new_flag(s["reply"], s["기존"])
def metr(p, y):
    tp = (p & y).sum(); fp = (p & ~y).sum(); fn = (~p & y).sum()
    return dict(정확도=(p == y).mean(), 정밀도=tp / max(tp + fp, 1), 재현율=tp / max(tp + fn, 1), 양성비율=p.mean())
evalr = pd.DataFrame([dict(규칙=k, **metr(s[k], s["정답"])) for k in ["기존", "개선"]])
evalr.loc[len(evalr)] = dict(규칙="(참고) 정답 양성 비율", 정확도=np.nan, 정밀도=np.nan, 재현율=np.nan, 양성비율=s["정답"].mean())
s.to_csv(OUT / "sample_judged.csv", index=False, encoding="utf-8-sig")
evalr.to_csv(OUT / "rule_eval.csv", index=False, encoding="utf-8-sig")
print(evalr.round(3).to_string(index=False))
# ---- 전체 데이터 비율과 판정 모델 영향
df = load(); b, tr, val, test = splits(df)
df_new = new_flag(df["reply"], df["reply_has_fact"])
log(f"전체 답장 중 사실 포함: 기존 {df['reply_has_fact'].mean():.1%} → 개선 {df_new.mean():.1%}")
e = standard_embeddings(b, tr, val, test)
clusters = sc.run_dbscan(reduce(e["E"], 50), b["norm"].to_numpy(), 0.25, 5)
rows = []
for name, bb in [("기존 fact_rate", b), ("개선 fact_rate", b.assign(reply_has_fact=new_flag(b["reply"], b["reply_has_fact"])))]:
    cache, C, q = build(bb, e["E"], e["R"], labels=clusters)
    m, o = run_judge(cache, C, tr, e["Etr"], val, e["Ev"], test, e["Et"])
    imp = pd.Series(o["clf"].booster_.feature_importance("gain"), index=vf.FEATURES); imp = imp / imp.sum()
    rows.append(dict(설정=name, 군집_fact_rate_평균=cache["fact_rate"].mean(), fact_rate_중요도=imp["fact_rate"], **m))
    log(rows[-1])
r = pd.DataFrame(rows); r.to_csv(OUT / "model_effect.csv", index=False, encoding="utf-8-sig")
print(r.round(4).to_string(index=False))
