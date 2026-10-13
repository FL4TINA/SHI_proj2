"""답장 프롬프트.

{날짜} 같은 빈칸은 LLM이 그대로 출력해야 하는 글자라서 str.format()을 쓰지 않는다.
string.Template의 $이름 치환을 쓰면 중괄호는 손대지 않는다.
"""

import re
from string import Template

from .profiles import catalog_text, get_profile, profile_text

# 빈칸 10종: 개체명 9종(ML 데이터의 ent_* 컬럼과 같은 이름) + {숫자}.
# {숫자}는 실제 캐시 답장 틀에 391번 나와서 추가했다 (ML 답변 L-08, 2026-10-07).
# 프롬프트 문구와 빈칸 찾기 정규식이 모두 이 목록에서 만들어진다. 프론트엔드 slots.js와 같은 목록이어야 한다.
SLOT_NAMES = ["가격", "수량", "크기", "장소", "조직", "사람", "시간", "날짜", "상품명", "숫자"]

SLOT_PATTERN = re.compile(r"\{(" + "|".join(SLOT_NAMES) + r")\}")


def find_slots(text: str) -> list[str]:
    """문장 속 {빈칸} 이름 목록 (나온 순서, 중복 없이). 10종이 아닌 {모름} 같은 것은 빈칸이 아니다."""
    return list(dict.fromkeys(SLOT_PATTERN.findall(text)))

_SYSTEM_TEMPLATE = """너는 소상공인 사장님을 돕는 고객 문의 답장 초안 작성 도우미다.
업종: $category

규칙:
1. 한국어 존댓말, 1~2문장으로 짧게 쓴다.
2. 아래 "가게 정보"와 "메뉴·판매 품목"에 있는 사실(메뉴, 가격, 옵션, 재고·품절, 영업시간, 배달·출고·배송 일정,
   교환·반품 등)은 구체적으로 답한다. 있는 정보로 답할 수 있으면 "확인 후 안내"로 미루지 않는다.
3. 가게 정보에 없는 사실은 지어내지 말고, 주문마다 달라지는 값($slot_list)을 알 수 없으면
   $slot_blanks 빈칸으로 남긴다. 정말 확인이 필요한 것만 "확인 후 안내드리겠습니다"라고 한다.
4. "언제 오나요", "언제 출고되나요"처럼 개별 주문의 상태를 물으면 정확한 상태를 지어내지 말고
   가게 정보의 보통 일정으로 안내한다 (예: "배달은 보통 30~40분 걸립니다", "오후 2시 전 결제 건은 당일 출고되어
   1~2일 안에 받으실 수 있습니다"). 늦어지면 다시 문의해 달라고 덧붙인다.
5. 아래 "참고 답장"이 있으면 말투와 형식을 참고한다. "업종 답장 가이드"를 지킨다.
$profile

반드시 JSON으로만 답한다: {"reply": "답장 문장", "slots": ["날짜"]}"""

# 빈칸 목록은 지금 채우고, 업종($category)은 요청마다 채운다
SYSTEM_PROMPT = Template(
    Template(_SYSTEM_TEMPLATE).safe_substitute(
        slot_list=", ".join(SLOT_NAMES),
        slot_blanks=", ".join(f"{{{name}}}" for name in SLOT_NAMES),
    )
)

USER_PROMPT = Template("""[최근 대화]
$history

[참고 답장]
$reference_templates

[고객 메시지]
$message""")

# 자동 답장(bot)도 고객 입장에서는 가게가 보낸 답장이라 사장님으로 보여준다
ROLE_NAMES = {"customer": "고객", "owner": "사장님", "bot": "사장님"}

# LLM 입력 토큰을 줄이려고 [최근 대화]는 최근 2턴(메시지 4개)만, 메시지마다 앞 100자까지만 넣는다 (2026-10-13).
# DB의 history(판정 당시 대화 3턴)는 그대로 두고, LLM에 보낼 때만 줄인다. 지금 고객 메시지는 자르지 않는다
HISTORY_TURNS = 2
HISTORY_MAX_CHARS = 100


def _shorten(text: str) -> str:
    return text if len(text) <= HISTORY_MAX_CHARS else text[:HISTORY_MAX_CHARS] + "…"


def _profile_section(category: str, context: str = "") -> str:
    """해당 업종의 가이드·가게 정보 (category_profiles.json)와 메뉴 표 (shop_catalogs.json, 시연 가게만).

    context: 문의와 최근 대화. 여기 나온 품목은 메뉴 표에 자세히 넣는다. 가게 정보가 없는 업종이면 빈 글.
    """
    profile = get_profile(category)
    if not profile:
        return ""
    catalog = catalog_text(category, context)
    return f"\n{profile_text(profile)}\n" + (f"\n{catalog}\n" if catalog else "")


def build_messages(category: str, history: list[dict], message: str, reference_templates: list[str]) -> list[dict]:
    recent = history[-HISTORY_TURNS * 2:]
    history_text = "\n".join(f"{ROLE_NAMES.get(m['role'], m['role'])}: {_shorten(m['text'])}" for m in recent) or "(없음)"
    references = "\n".join(f"- {t}" for t in reference_templates) or "(없음)"
    context = "\n".join([*(m["text"] for m in recent), message])  # 메뉴 표에 자세히 넣을 품목을 찾는 범위
    return [
        {"role": "system", "content": SYSTEM_PROMPT.substitute(category=category, profile=_profile_section(category, context))},
        {
            "role": "user",
            "content": USER_PROMPT.substitute(history=history_text, reference_templates=references, message=message),
        },
    ]
