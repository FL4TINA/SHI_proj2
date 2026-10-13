"""업종별 답장 가이드와 시연용 가게 정보 (backend/data/category_profiles.json).

- LLM 지시문에 해당 업종의 가이드(말투·주의 사항)와 가게 정보를 넣는다 (prompts.build_messages).
- 캐시 답장 틀의 빈칸 중 slot_defaults에 있는 것을 채운다. 지금은 {조직}(택배사)만 있다.
  실제 캐시에서 {조직}은 택배사로도 브랜드로도 쓰여서("{조직} 정품", "{조직} AS"),
  답장 틀에 배송 관련 단어가 있을 때만 택배사로 채운다.
"""

import json
import re
from functools import lru_cache
from pathlib import Path

PROFILE_PATH = Path(__file__).resolve().parents[1] / "data" / "category_profiles.json"

# 가게 정보 항목 이름 → 지시문에 쓸 한국어 이름 (shipping 안의 항목도 같은 표를 쓴다)
LABELS = {
    "name": "가게 이름", "business_hours": "영업시간", "cutoff": "출고 마감", "carrier": "택배사",
    "lead_time": "배송 기간", "fee": "배송비", "exchange_return": "교환·반품", "warranty": "AS",
    "reservation": "예약", "parking": "주차", "delivery": "배달",
}
DELIVERY_WORDS = re.compile(r"발송|출고|배송|택배|기사|회수|수거|픽업|반품|물류")


@lru_cache
def _load_file(path: Path = PROFILE_PATH) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def load_profiles(path: Path = PROFILE_PATH) -> dict:
    return {name: value for name, value in _load_file(path).items() if not name.startswith("_")}


def load_auto_fill(path: Path = PROFILE_PATH) -> dict[str, str]:
    """자동 답장에서 업종 값이 없는 빈칸에 넣는 공통 값 (JSON의 _auto_fill)."""
    return _load_file(path).get("_auto_fill", {})


def get_profile(category: str) -> dict | None:
    """업종의 가이드·가게 정보. 없는 업종(예: 테스트의 "꽃집")이면 None."""
    return load_profiles().get(category)


def profile_text(profile: dict) -> str:
    """LLM 지시문에 넣을 글. 가이드 → 가게 정보 순서."""
    guide = profile["guide"]
    lines = ["[업종 답장 가이드]", f"- 말투: {guide['tone']}", *(f"- {rule}" for rule in guide["rules"]), "", "[가게 정보]"]
    for key, value in profile["shop"].items():
        if isinstance(value, dict):  # shipping
            lines += [f"- {LABELS.get(k, k)}: {v}" for k, v in value.items()]
        else:
            lines.append(f"- {LABELS.get(key, key)}: {value}")
    return "\n".join(lines)


# ---------- 캐시 답장 빈칸 채우기 ----------

# 뒤에 "에"를 붙이지 않는 시점 낱말 (자동 답장의 {날짜} 값이 이것이면 "{날짜}에"의 "에"를 뺀다)
RELATIVE_DAYS = ("오늘", "내일", "모레")

# 앞말의 받침에 따라 바뀌는 조사: (받침 있을 때, 받침 없을 때)
PARTICLES = [("으로", "로"), ("을", "를"), ("은", "는"), ("과", "와"), ("이", "가")]


def _has_final_consonant(word: str) -> bool:
    last = word[-1]
    return "가" <= last <= "힣" and (ord(last) - ord("가")) % 28 != 0


def _rest_with_particle(word: str, rest: str) -> str:
    """빈칸 바로 뒤에 붙은 조사를 채운 말의 받침에 맞춘다. 예: CJ대한통운 + 로 발송 → 으로 발송."""
    batchim = _has_final_consonant(word)
    for with_final, without_final in PARTICLES:
        for particle in (with_final, without_final):
            # 조사 뒤가 한글이면 다른 낱말일 수 있다 ("이용") → 건드리지 않는다
            if rest.startswith(particle) and not re.match(r"[가-힣]", rest[len(particle):len(particle) + 1]):
                return (with_final if batchim else without_final) + rest[len(particle):]
    return rest


def _replace_slot(text: str, slot: str, value: str) -> str:
    """{slot}을 value로 바꾸고 바로 뒤 조사를 받침에 맞춘다."""
    parts = text.split(f"{{{slot}}}")
    return parts[0] + "".join(value + _rest_with_particle(value, rest) for rest in parts[1:])


def fill_defaults(text: str, defaults: dict[str, str]) -> str:
    """slot_defaults로 빈칸을 채운다. {조직}은 답장 틀이 배송 이야기일 때만 택배사로 본다."""
    for slot, value in defaults.items():
        if slot == "조직":
            if not DELIVERY_WORDS.search(text):
                continue
            # "{조직} 택배로" → 택배사 이름이 "택배"를 대신한다 ("롯데택배 택배로"·"CJ대한통운택배로" 방지)
            text = re.sub(r"\{조직\}\s?택배", "{조직}", text)
        text = _replace_slot(text, slot, value)
    return text


def fill_all_slots(category: str, text: str) -> str:
    """자동 답장으로 고객에게 보낼 문장: 빈칸을 하나도 남기지 않는다.

    가게 정보로 알 수 있는 것(slot_defaults, 배송 이야기의 {조직}=택배사)을 먼저 채우고,
    남은 빈칸은 업종의 auto_fill → 공통 _auto_fill 값으로 채운다. 값은 실제 주문 값이 아니라 두루 맞는 시연용 값이다.
    """
    from .prompts import SLOT_NAMES  # 순환 import 방지

    profile = get_profile(category) or {}
    text = fill_defaults(text, profile.get("slot_defaults", {}))
    values = {**load_auto_fill(), **profile.get("auto_fill", {})}
    for slot in SLOT_NAMES:
        if slot not in values:
            continue
        if values[slot] in RELATIVE_DAYS:
            # "{날짜}에 발송" → "내일 발송" ("내일에 발송"은 어색하다)
            text = re.sub(rf"\{{{slot}\}}에(?![가-힣])", f"{{{slot}}}", text)
        text = _replace_slot(text, slot, values[slot])
    return text


def fill_templates(category: str, templates: list[dict]) -> list[dict]:
    """캐시 답장 틀의 빈칸 중 가게 정보로 알 수 있는 것을 채운다. 남은 빈칸 목록도 다시 계산한다."""
    from .prompts import find_slots  # prompts가 이 모듈을 불러오므로 여기서 불러온다 (순환 import 방지)

    profile = get_profile(category)
    defaults = profile.get("slot_defaults", {}) if profile else {}
    if not defaults:
        return templates
    result = []
    for template in templates:
        text = fill_defaults(template["text"], defaults)
        result.append({**template, "text": text, "slots": find_slots(text)})
    return result
