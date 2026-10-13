"""업종별 답장 가이드와 시연용 가게 정보 (backend/data/category_profiles.json),
시연 가게의 메뉴·판매 품목 (backend/data/shop_catalogs.json).

- LLM 지시문에 해당 업종의 가이드(말투·주의 사항)와 가게 정보, 메뉴 표를 넣는다 (prompts.build_messages).
- 캐시 답장 틀의 빈칸 중 slot_defaults에 있는 것을 채운다. 지금은 {조직}(택배사)만 있다.
  실제 캐시에서 {조직}은 택배사로도 브랜드로도 쓰여서("{조직} 정품", "{조직} AS"),
  답장 틀에 배송 관련 단어가 있을 때만 택배사로 채운다.
- 메뉴 표가 있는 가게는 {상품명}·{가격}을 문의에 나온 품목으로 채운다 (fill_from_catalog).
- 택배 배송이 없는 가게(음식점·카페 등)에는 출고·택배 이야기의 캐시 답장을 쓰지 않는다 (drop_shipping_templates).
"""

import json
import re
from functools import lru_cache
from pathlib import Path

PROFILE_PATH = Path(__file__).resolve().parents[1] / "data" / "category_profiles.json"
CATALOG_PATH = Path(__file__).resolve().parents[1] / "data" / "shop_catalogs.json"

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


def has_shipping(category: str) -> bool:
    """택배로 보내는 가게인가 (가게 정보에 shipping이 있음). 음식점·카페·병원·슈퍼는 배달·방문이라 아니다."""
    profile = get_profile(category)
    return bool(profile and "shipping" in profile["shop"])


# ---------- 메뉴·판매 품목 (시연 가게) ----------

@lru_cache
def _load_catalogs(path: Path = CATALOG_PATH) -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    return {category: value for category, value in data.items() if not category.startswith("_")}


def demo_categories() -> list[str]:
    """고객 화면(/chat)에 보이는 시연 가게의 업종 = 메뉴 표가 있는 업종."""
    return list(_load_catalogs())


def get_catalog(category: str) -> list[dict] | None:
    """그 업종 가게의 품목 목록. 메뉴 표가 없는 업종이면 None."""
    entry = _load_catalogs().get(category)
    return entry["items"] if entry else None


def get_suggestions(category: str) -> list[str]:
    """고객 화면에서 가게를 고르면 보여주는 추천 질문. 없으면 빈 목록."""
    entry = _load_catalogs().get(category)
    return list(entry.get("suggestions", [])) if entry else []


def won(price: int) -> str:
    return f"{price:,}원"


def mentioned_items(category: str, text: str) -> list[dict]:
    """문장에 나온 품목 (나온 순서). 이름이나 aliases(고객이 부르는 다른 이름)가 들어 있으면 나온 것으로 본다.

    한 이름이 다른 이름 안에 들어 있으면("라떼"는 "바닐라라떼" 안에) 긴 쪽만 센다.
    """
    matches = []  # (시작 위치, 끝 위치, 품목)
    for item in get_catalog(category) or []:
        best = None
        for word in [item["name"], *item.get("aliases", [])]:
            start = text.find(word)
            if start >= 0 and (best is None or len(word) > best[1] - best[0]):
                best = (start, start + len(word))
        if best:
            matches.append((*best, item))
    kept = [
        m for m in matches
        if not any(o is not m and o[0] <= m[0] and m[1] <= o[1] and (o[1] - o[0]) > (m[1] - m[0]) for o in matches)
    ]
    kept.sort(key=lambda m: m[0])
    return [item for _, _, item in kept]


def catalog_text(category: str, context: str = "") -> str:
    """LLM 지시문에 넣을 메뉴 표. context(문의·최근 대화)에 나온 품목은 한 줄씩 옵션·상태·특징까지,
    나머지는 "이름 가격"을 한 줄로 묶는다 (토큰 절약, 2026-10-13: 한 품목 한 줄일 때보다 약 40% 적다).

    메뉴 표가 없는 업종이면 빈 글.
    """
    items = get_catalog(category)
    if not items:
        return ""
    detailed = {id(item) for item in mentioned_items(category, context)}
    lines = ["[메뉴·판매 품목] (가격 단위: 원)"]
    others = []
    for item in items:
        price = f"{item['price']:,}"
        if id(item) in detailed:
            parts = [item.get("options"), item["status"], item.get("notes")]
            lines.append(f"- {item['name']} {price}: " + ", ".join(p for p in parts if p))
        else:
            # 품절·입고 예정 등은 짧게라도 알려 준다. "판매 중 (네이비 XL 품절)"은 괄호 안만
            status = item["status"]
            note = status.removeprefix("판매 중").strip(" ()") if status.startswith("판매 중") else status
            others.append(f"{item['name']} {price}" + (f"({note})" if note else ""))
    if others:
        lines.append(("그 밖: " if detailed else "") + " · ".join(others))
    return "\n".join(lines)


# ---------- 캐시 답장 빈칸 채우기 ----------

# 뒤에 "에"를 붙이지 않는 시점 낱말 (자동 답장의 {날짜} 값이 이것이면 "{날짜}에"의 "에"를 뺀다)
RELATIVE_DAYS = ("오늘", "내일", "모레")

# 앞말의 받침에 따라 바뀌는 조사: (받침 있을 때, 받침 없을 때)
PARTICLES = [("으로", "로"), ("을", "를"), ("은", "는"), ("과", "와"), ("이", "가")]


# 한글이 아닌 끝 글자의 읽는 소리에 받침이 있는가 (상품 이름 "사과 3kg", "스피커 S1" 등)
# 숫자: 영·일·삼·육·칠·팔은 받침 있음 / g = 그램(받침 있음). 나머지 영문(W 와트, h 에이치 등)은 받침 없음으로 본다
_FINAL_BY_READING = {"0": True, "1": True, "3": True, "6": True, "7": True, "8": True, "g": True}


def _has_final_consonant(word: str) -> bool:
    last = word[-1]
    if "가" <= last <= "힣":
        return (ord(last) - ord("가")) % 28 != 0
    return _FINAL_BY_READING.get(last.lower(), False)


# 빈칸 뒤의 "이다" 활용: 받침이 없으면 "이"가 빠진다 (김치찌개이요 → 김치찌개요, 아메리카노이에요 → 아메리카노예요)
COPULAS = [("이에요", "예요"), ("이요", "요"), ("이라서", "라서"), ("이라고", "라고"), ("이랍니다", "랍니다"), ("이며", "며")]


def _rest_with_particle(word: str, rest: str) -> str:
    """빈칸 바로 뒤에 붙은 조사를 채운 말의 받침에 맞춘다. 예: CJ대한통운 + 로 발송 → 으로 발송."""
    batchim = _has_final_consonant(word)
    for with_final, without_final in COPULAS:
        for form in (with_final, without_final):
            if rest.startswith(form):
                return (with_final if batchim else without_final) + rest[len(form):]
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
    # "주문하신 {상품명}" + "주문하신 상품" → "주문하신 주문하신 상품", "{상품명} 상품" → "주문하신 상품 상품" 겹침을 막는다
    if values.get("상품명", "").startswith("주문하신"):
        text = re.sub(r"주문하신\s?\{상품명\}", "{상품명}", text)
    text = re.sub(r"\{상품명\}\s?상품", "{상품명}", text)
    # "밤 {시간}" + "오후 9시" → "밤 오후 9시" → 앞에 때를 나타내는 말이 있으면 오전·오후를 뺀다 ("밤 9시")
    if "시간" in values:
        hour_only = re.sub(r"^(오전|오후)\s?", "", values["시간"])
        text = re.sub(r"(밤|낮|저녁|아침|새벽|오전|오후)\s?\{시간\}", rf"\1 {hour_only}", text)
    for slot in SLOT_NAMES:
        if slot not in values:
            continue
        value = values[slot]
        # 답장 틀에 이미 "내일"이 있으면 그 다음 날이다: "내일 발송되어 {날짜} 수령" → "모레 수령" ("내일 … 내일" 방지)
        if value == "내일" and re.search(r"내일|익일", text.replace(f"{{{slot}}}", "")):
            value = "모레"
        if value in RELATIVE_DAYS:
            # "{날짜}에 발송" → "내일 발송" ("내일에 발송"은 어색하다)
            text = re.sub(rf"\{{{slot}\}}에(?![가-힣])", f"{{{slot}}}", text)
        text = _replace_slot(text, slot, value)
    return text


def _replace_first(text: str, slot: str, value: str) -> str:
    """첫 번째 {slot}만 value로 바꾼다 (조사 맞춤)."""
    before, _, rest = text.partition(f"{{{slot}}}")
    return before + value + _rest_with_particle(value, rest)


def fill_from_catalog(category: str, query: str, text: str) -> str:
    """메뉴 표로 알 수 있는 {상품명}·{가격}을 채운다. 알 수 없는 빈칸은 그대로 둔다.

    - 문의에 품목이 나오면: {상품명}을 나온 순서대로, {가격}은 품목이 하나일 때만 그 가격으로
      ("김치찌개 얼마예요?" + "{가격}입니다" → "9,000원입니다")
    - 품목이 안 나오고 인기·추천을 묻는데 {상품명}만 있으면 대표 품목(popular)
      ("인기 메뉴 뭐예요?" + "{상품명}이요" → "김치찌개요"). 다른 질문에는 대표 품목을 넣지 않는다
    - 품목이 여러 개인데 {가격}이 있으면 어느 가격인지 몰라서 그대로 둔다
    """
    items = get_catalog(category)
    if not items or ("{상품명}" not in text and "{가격}" not in text):
        return text
    found = mentioned_items(category, query)
    name_count = text.count("{상품명}")
    if found:
        if name_count and len(found) >= name_count:
            for item in found[:name_count]:
                text = _replace_first(text, "상품명", item["name"])
        if "{가격}" in text and len(found) == 1:
            text = _replace_slot(text, "가격", won(found[0]["price"]))
    elif name_count == 1 and "{가격}" not in text and POPULAR_WORDS.search(query):
        popular = next((item for item in items if item.get("popular")), None)
        if popular:
            text = _replace_slot(text, "상품명", popular["name"])
    return text


# 인기·추천을 묻는 말 (대표 품목으로 {상품명}을 채워도 되는 질문)
POPULAR_WORDS = re.compile(r"인기|추천|잘\s?나가|대표|베스트|시그니처|뭐가\s?맛있|제일\s?맛있")

# 자동 답장에서 공통 값("2", "상세 페이지에 안내된 금액" 등)으로 때우면 틀린 답이 되는 빈칸.
# 메뉴 표가 있는 시연 가게는 이 빈칸이 남은 캐시 답장을 보내지 않고 LLM으로 보낸다 (LLM은 메뉴 표를 보고 답한다)
FACT_SLOTS = ("상품명", "가격", "숫자", "수량", "크기")
# 이미 한 주문 이야기면 {상품명}을 "주문하신 상품"으로 써도 맞다 ("주문하신 상품은 내일 발송됩니다")
ORDER_WORDS = re.compile(r"주문|발송|출고|배송|택배|도착|환불|교환|반품|취소")


def _sentence_with(text: str, slot: str) -> str:
    """{slot}이 든 문장 (마침표·물음표·느낌표로 나눈다)."""
    return next((s for s in re.split(r"(?<=[.?!])\s+", text) if f"{{{slot}}}" in s), text)


# {날짜}를 공통 값 "내일"로 채워도 되는 경우만 허용한다. 캐시의 {날짜}는 지난 날("{날짜} 출고되었고"), 기간("{날짜} 정도 소요"),
# 달의 시기("{날짜} 중순"), 유통기한·휴무일·행사 기간 등으로 쓰여서 "내일"로 채우면 틀리는 경우가 많다 (2026-10-13 93개 조사)
# {날짜} 바로 뒤(사이에는 "에", "자로", "에 CJ대한통운으로" 같은 택배사 정도만)에 출고·발송·입고·수령·도착 이야기가 오고,
# 문장이 미래형이고, 지난 일이 아닐 때
_DATE_FUTURE = re.compile(r"\{날짜\}(?:에|자로)?(?:\s?[A-Za-z가-힣]{1,8}(?:으로|로))?\s?(?:재?입고|출고|발송|수령|도착|받)")
_DATE_FUTURE_END = re.compile(r"예정|될|됩니다|드리겠|드릴|하겠|가능|받으실|받아 보실")
_PAST = re.compile(r"었|았|였|됐|완료|했|배송 중|확인돼|확인됩")
_DAY_WORDS = re.compile(r"(?:내일|오늘|금일|익일|당일)\s?\{날짜\}")
# 바로 뒤에 이 말이 오면 "내일"이 아니다: 기간("정도 소요", "안에"), 달의 시기("중순"), 범위("까지·이후·전"), 날짜 이름("은 휴무"),
# 주문한 날("{날짜}에 주문하셨으면", "{날짜} 주문 건" = 지난 날) 등
_DATE_NOT_DAY = re.compile(
    r"\{날짜\}\s?(?:정도|쯤|말|중순|초|이후|이전|전|까지|및|이나|날짜|제조|휴무|이며|안|은|는|에는|에?\s?(?:주문|발주|구매|결제))"
)


def _date_fill_ok(text: str) -> bool:
    if text.count("{날짜}") != 1 or _DAY_WORDS.search(text):  # 두 번 나오면 "내일, 내일" / "내일 {날짜}" → "내일 내일"
        return False
    if _DATE_NOT_DAY.search(text):
        return False
    sentence = _sentence_with(text, "날짜")
    return bool(_DATE_FUTURE.search(sentence) and _DATE_FUTURE_END.search(sentence) and not _PAST.search(sentence))


# {시간}(출고 마감·영업 마감 시각)으로 채워도 되는 이야기
_TIME_CONTEXT = re.compile(r"주문|결제|출고|발송|영업|마감")


_TIME_PAST = re.compile(r"었|았|였|됐|이미")  # "이미 {시간}에 주문서가 넘어가서 어제 출고 처리되었습니다"


def _time_fill_ok(text: str) -> bool:
    sentences = [s for s in re.split(r"(?<=[.?!])\s+", text) if "{시간}" in s]
    return all(_TIME_CONTEXT.search(s) and not _TIME_PAST.search(s) for s in sentences)


def auto_sendable(category: str, text: str, query: str = "") -> bool:
    """자동 답장으로 보내도 되는 캐시 답장인가. 메뉴 표가 없는 업종은 지금처럼 공통 값으로 채워 보낸다.

    시연 가게(메뉴 표 있음)는 공통 값으로 때우면 틀리는 빈칸이 남으면 보내지 않는다 (→ LLM이 가게의 보통 일정·메뉴 표로 답한다):
    사실 빈칸(FACT_SLOTS), "내일"이 맞지 않는 {날짜}, 마감 시각 이야기가 아닌 {시간}.
    """
    if get_catalog(category) is None:
        return True
    strict = [slot for slot in FACT_SLOTS if not (slot == "상품명" and ORDER_WORDS.search(f"{query} {text}"))]
    if any(f"{{{slot}}}" in text for slot in strict):
        return False
    if "{날짜}" in text and not _date_fill_ok(text):
        return False
    return "{시간}" not in text or _time_fill_ok(text)


# 택배 배송 이야기 (배송이 없는 가게에는 쓰지 않는다). "배달"·"픽업"·"포장"은 매장형 가게에도 맞으므로 넣지 않는다
SHIPPING_WORDS = re.compile(r"발송|출고|택배|배송|물류")


def drop_shipping_templates(category: str, templates: list[dict]) -> tuple[list[dict], list[dict]]:
    """택배 배송이 없는 가게(음식점·카페·병원·슈퍼)에서 출고·택배 이야기의 답장 틀을 뺀다.

    모델이 다른 업종(식품 등)의 캐시를 적중시키면 "어제 출고되어 배송 중"처럼 음식점에 맞지 않는 답장이 나가서 (2026-10-13).
    돌려주는 값: (남은 답장 틀, 뺀 답장 틀). 가게 정보가 없는 업종(테스트의 "꽃집")은 그대로 둔다.
    """
    if get_profile(category) is None or has_shipping(category):
        return templates, []
    kept = [t for t in templates if not SHIPPING_WORDS.search(t["text"])]
    dropped = [t for t in templates if SHIPPING_WORDS.search(t["text"])]
    return kept, dropped


def fill_templates(category: str, templates: list[dict], query: str = "") -> list[dict]:
    """캐시 답장 틀의 빈칸 중 가게 정보·메뉴 표로 알 수 있는 것을 채운다. 남은 빈칸 목록도 다시 계산한다.

    query: 고객 문의 (메뉴 표에서 품목을 찾을 때 쓴다)
    """
    from .prompts import find_slots  # prompts가 이 모듈을 불러오므로 여기서 불러온다 (순환 import 방지)

    profile = get_profile(category)
    defaults = profile.get("slot_defaults", {}) if profile else {}
    result = []
    for template in templates:
        text = fill_defaults(template["text"], defaults) if defaults else template["text"]
        text = fill_from_catalog(category, query, text)
        result.append({**template, "text": text, "slots": find_slots(text)})
    return result
