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
def load_profiles(path: Path = PROFILE_PATH) -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    return {name: value for name, value in data.items() if not name.startswith("_")}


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


def fill_defaults(text: str, defaults: dict[str, str]) -> str:
    """slot_defaults로 빈칸을 채운다. {조직}은 답장 틀이 배송 이야기일 때만 택배사로 본다."""
    for slot, value in defaults.items():
        if slot == "조직":
            if not DELIVERY_WORDS.search(text):
                continue
            # "{조직} 택배로" → 택배사 이름이 "택배"를 대신한다 ("롯데택배 택배로"·"CJ대한통운택배로" 방지)
            text = re.sub(r"\{조직\}\s?택배", "{조직}", text)
        parts = text.split(f"{{{slot}}}")
        text = parts[0] + "".join(value + _rest_with_particle(value, rest) for rest in parts[1:])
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
