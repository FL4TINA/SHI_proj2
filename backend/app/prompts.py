"""답장 프롬프트.

{날짜} 같은 빈칸은 LLM이 그대로 출력해야 하는 글자라서 str.format()을 쓰지 않는다.
string.Template의 $이름 치환을 쓰면 중괄호는 손대지 않는다.
"""

import re
from string import Template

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
2. 주문마다 달라지는 정보($slot_list)는 절대 지어내지 않는다.
   대신 $slot_blanks 빈칸으로 남긴다.
3. 확인이 필요한 내용은 약속하지 말고 "확인 후 안내드리겠습니다"처럼 답한다.
4. 아래 "참고 답장"이 있으면 말투와 형식을 참고한다.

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

ROLE_NAMES = {"customer": "고객", "owner": "사장님"}


def build_messages(category: str, history: list[dict], message: str, reference_templates: list[str]) -> list[dict]:
    history_text = "\n".join(f"{ROLE_NAMES.get(m['role'], m['role'])}: {m['text']}" for m in history) or "(없음)"
    references = "\n".join(f"- {t}" for t in reference_templates) or "(없음)"
    return [
        {"role": "system", "content": SYSTEM_PROMPT.substitute(category=category)},
        {
            "role": "user",
            "content": USER_PROMPT.substitute(history=history_text, reference_templates=references, message=message),
        },
    ]
