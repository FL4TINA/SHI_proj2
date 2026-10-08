"""[보조] 추천 답장 틀 맞춤법·띄어쓰기 교정. semantic_cache.py가 자동으로 부르므로 따로 실행할 필요는 없다.
교정표(data/template_fixes.csv)만 고쳤을 때는 이 파일만 다시 실행하면 된다.

답장 틀은 상담 기록(음성 전사)에서 가져와 오타가 섞여 있다. 사장님에게 그대로 추천되므로 고친다.
  1) 확실한 맞춤법 규칙 (RULES)
  2) 사람이 전체를 읽고 만든 수정표 (data/template_fixes.csv: 군집, 추천(1/2), 수정 — 규칙 적용 뒤에 덮어쓴다)
원문은 reply1_raw / reply2_raw 열에 보존하고, 바뀐 내역은 reports/<label>/template_changes.csv에 남긴다.
형태소 분석기 띄어쓰기 교정(kiwi.space)은 '부탁드립니다 → 부탁 드립니다'처럼 새 오류를 만들어 쓰지 않았다.

실행: chat_cache/.venv/Scripts/python.exe chat_cache/fix_templates.py [--label intent_clean]
"""
import argparse
import re
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
FIXES = DATA / "template_fixes.csv"
DELETE = "<삭제>"  # 수정표의 '수정' 칸에 이 값을 넣으면 그 답장 틀을 추천에서 뺀다


def has_rieul(ch):
    """한글 음절의 받침이 ㄹ인가 ('할', '드릴')."""
    code = ord(ch) - 0xAC00
    return 0 <= code < 11172 and code % 28 == 8


RULES = [
    # (설명, 패턴, 바꿀 말)
    ("ㄹ께요 → ㄹ게요", re.compile(r"([가-힣])께요"), lambda m: m.group(1) + ("게요" if has_rieul(m.group(1)) else "께요")),
    ("되요 → 돼요", re.compile(r"되요"), "돼요"),
    ("이예요 → 이에요", re.compile(r"이예요"), "이에요"),
    ("거에요 → 거예요", re.compile(r"거에요"), "거예요"),
    ("ㄹ거예요 띄어쓰기", re.compile(r"([가-힣])거예요"), lambda m: m.group(1) + (" 거예요" if has_rieul(m.group(1)) else "거예요")),
    ("ㄹ수 있 띄어쓰기", re.compile(r"([가-힣])수 ?(있|없)"), lambda m: m.group(1) + (" 수 " if has_rieul(m.group(1)) else "수 ") + m.group(2)),
    ("는데로 → 는 대로", re.compile(r"는데로"), "는 대로"),
    ("구요 → 고요", re.compile(r"구요"), "고요"),
    ("드리리겠 → 드리겠", re.compile(r"드리리겠"), "드리겠"),
    ("됬 → 됐", re.compile(r"됬"), "됐"),
    ("되서 → 돼서", re.compile(r"(?<![가-힣])되서"), "돼서"),
    ("몇 일 → 며칠", re.compile(r"몇 ?일"), "며칠"),
    ("아니오 → 아니요 (대답)", re.compile(r"^아니오"), "아니요"),
    ("#전화번호# → {전화번호}", re.compile(r"#([가-힣A-Za-z]+)#"), r"{\1}"),
    ("{틀} 입니다 → {틀}입니다", re.compile(r"\} (입니다|이에요|이요)"), r"}\1"),
    ("주문건 → 주문 건", re.compile(r"(주문|해당|교환|취소|반품|접수)건"), r"\1 건"),
    ("들어있 → 들어 있", re.compile(r"들어있"), "들어 있"),
    ("택배 사 → 택배사 (택배 사정은 그대로)", re.compile(r"택배 사(?=[ 에의가로])"), "택배사"),
    ("문의주신 → 문의 주신", re.compile(r"문의주신 ?"), "문의 주신 "),
    ("이용부탁 → 이용 부탁", re.compile(r"(이용|참고|양해|확인|전달|협조)부탁"), r"\1 부탁"),
    ("처리도와 → 처리 도와", re.compile(r"(처리|접수|출고|발송|교환|반품)도와"), r"\1 도와"),
    ("니 다 → 니다", re.compile(r"니 다(?=[ .!?,]|$)"), "니다"),
    ("문장 끝 마침표 뒤 띄어쓰기", re.compile(r"([다요죠까])\.(?=[가-힣{])"), r"\1. "),
    # 10/7 재검토에서 추가 (음성 전사의 띄어쓰기 오류가 여러 틀에 반복됨)
    ("내 일 → 내일", re.compile(r"(?<![가-힣])내 일(?=[ 받출발중오까도은이에로정쯤]|$)"), "내일"),
    ("금 일 → 금일", re.compile(r"(?<![가-힣])금 일(?=[ 출발중오까도은이에로정])"), "금일"),
    ("점안 내드 → 점 안내드", re.compile(r"점안 내드"), "점 안내드"),
    ("안 내드리 → 안내드리", re.compile(r"(?<=[ 을를])안 내드(?=[리려렸립])"), "안내드"),
    ("꺼 같 → 것 같", re.compile(r"꺼 같"), "것 같"),
    ("되여 → 되어", re.compile(r"되여"), "되어"),
    ("현제 → 현재", re.compile(r"현제"), "현재"),
    ("문의주 신제품 → 문의 주신 제품", re.compile(r"문의 ?주 신 ?(제품|상품|부분)"), r"문의 주신 \1"),
    ("문의하 신상품 → 문의하신 상품", re.compile(r"문의하 ?신 ?(제품|상품)"), r"문의하신 \1"),
    ("단독울 → 단독 울", re.compile(r"단독울"), "단독 울"),
    ("{칸} +{칸} → {칸} + {칸}", re.compile(r"\} ?\+ ?\{"), "} + {"),
    ("점죄송 → 점 죄송", re.compile(r"점(죄송|고개|대단히|미리)"), r"점 \1"),
    # 10/8 재검토에서 추가
    ("꺼에요 → 거예요", re.compile(r"꺼에요"), "거예요"),
    ("이였 → 이었", re.compile(r"이였"), "이었"),
    ("다음주·이번주·담주 → 다음 주·이번 주", re.compile(r"(다음|이번)주|담주"), lambda m: (m.group(1) or "다음") + " 주"),
    ("전자렌지 → 전자레인지", re.compile(r"전자렌지"), "전자레인지"),
    ("택배 사측 → 택배사 측", re.compile(r"택배 사(측|물류|지연|분류|전산)"), r"택배사 \1"),
    ("입고 가 지연 → 입고가 지연", re.compile(r"입고 가 (?=지연|늦)"), "입고가 "),
    ("네오늘 → 네 오늘", re.compile(r"^(네|넵|예)(?=오늘|금일|당일|내일|지금|주문|상품|해당|확인|정사이즈|신생아|완제품)"), r"\1 "),
    ("네.죄송 → 네. 죄송", re.compile(r"^(네|넵|예)\.(?=[가-힣])"), r"\1. "),
    ("되 실 → 되실", re.compile(r"되 실(?= )"), "되실"),
    ("점이 해 부탁 → 점 이해 부탁", re.compile(r"점이 해 부탁"), "점 이해 부탁"),
    ("인하 여 → 인하여", re.compile(r"인하 여"), "인하여"),
    ("있사 오니 → 있사오니", re.compile(r"있사 오니"), "있사오니"),
    ("겹친 공백", re.compile(r" {2,}"), " "),
]


def clean(text):
    if not text:
        return text
    t = text
    for _, pat, rep in RULES:
        t = pat.sub(rep, t)
    return t.strip()


def run(label="intent_clean"):
    path = DATA / f"cache_{label}.parquet"
    cache = pd.read_parquet(path)
    manual = {}
    if FIXES.exists():
        f = pd.read_csv(FIXES, encoding="utf-8-sig")
        # 원문 문장으로 찾는다: 캐시를 다시 만들면 군집 번호는 바뀌어도 같은 답장 틀이 다시 뽑히면 수정이 그대로 적용된다
        manual = dict(zip(f["원문"].str.strip(), f["수정"]))
    changes, used = [], 0
    for k, col in [(1, "reply1"), (2, "reply2")]:
        raw = f"{col}_raw"
        if raw not in cache:
            cache[raw] = cache[col]
        fixed = []
        for t in cache[raw]:
            m = manual.get(t.strip()) if t else None
            if m == DELETE:  # 손님 말투 등 답장으로 쓸 수 없는 틀 → 추천하지 않음 (화면에서 직접 입력)
                fixed.append("")
                used += 1
            elif isinstance(m, str) and m:
                fixed.append(m)
                used += 1
            else:
                fixed.append(clean(t) if t else t)
        cache[col] = fixed
        changed = cache[raw].str.strip() != cache[col]
        changes.append(pd.DataFrame({"군집": cache.loc[changed, "cluster"], "대표 문의": cache.loc[changed, "rep_text"],
                                     "원문": cache.loc[changed, raw], "수정": cache.loc[changed, col]}))
    cache.to_parquet(path, index=False)
    ch = pd.concat(changes)
    out = ROOT / "reports" / label / "template_changes.csv"
    ch.to_csv(out, index=False, encoding="utf-8-sig")
    # 엑셀로 보는 캐시 목록도 교정된 답장으로 다시 쓴다 (semantic_cache.py가 처음 쓴 파일을 덮어씀)
    cache.drop(columns="rep_idx", errors="ignore").sort_values("size", ascending=False).to_csv(
        ROOT / "reports" / label / "cache_entries.csv", index=False, encoding="utf-8-sig")
    print(f"답장 틀 {int((cache['reply1_raw'] != '').sum() + (cache['reply2_raw'] != '').sum()):,}개 중 {len(ch):,}개 수정 "
          f"(수정표 {len(manual):,}개 중 {used:,}개 반영) → {out}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--label", default="intent_clean")
    run(ap.parse_args().label)
