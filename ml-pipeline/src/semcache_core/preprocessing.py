"""MLData 기본 전처리 규칙.
normalize는 비교 문장, templatize는 답변 틀, clean_intents는 의도 이름표를 정리한다."""

import re


# 답변에서 숫자 또는 금액의 한글 숫자 표현을 찾아 {숫자}로 바꿀 패턴이다.
NUM_RE = re.compile(
    r"[\d일이삼사오육칠팔구십백천만,.]*\d[\d일이삼사오육칠팔구십백천만,.]*"
    r"|[일이삼사오육칠팔구십백천만]{2,}(?=\s?원)"
)


def normalize(text: str, options=None) -> str:
    """입력: 문의 문장과 옵션.
    처리: 기본적으로 웃음·울음 표현과 문장 부호·공백을 정리하고 소문자로 바꾼다.
    출력: 비교용 문자열 norm. 예: ㅋㅋ ABC?? → abc.
    모델이 임베딩하는 text와 별도인 비교용 문장이다."""
    options = options or {}
    if options.get("remove_reactions", True):
        text = re.sub(r"[ㅋㅎㅠㅜ]+", "", text)
    text = re.sub(r"[^\w가-힣]", "", text)
    return text.lower() if options.get("lowercase", True) else text


def templatize(text: str, entities: dict, options=None) -> str:
    """입력: 답변 문장과 가격·수량 같은 엔티티 사전.
    처리: 긴 엔티티부터 자리표시자로 바꾸고, 남은 숫자 표현은 {숫자}로 바꾼다.
    출력: 답변 틀. 예: 가격=3000원이면 3000원입니다. → {가격}입니다.
    긴 값부터 바꿔 짧은 값이 긴 값의 일부를 먼저 바꾸지 않게 한다."""
    values = [
        (name, value.strip())
        for name, raw in entities.items()
        if isinstance(raw, str)
        for value in raw.split("|")
        if value.strip()
    ]
    for name, value in sorted(values, key=lambda item: -len(item[1])):
        text = text.replace(value, "{" + name + "}")
    # AI-Hub 비식별화 표식도 빈칸으로 만든다. food처럼 oo가 들어간 영어 단어는 유지한다.
    text = re.sub(r"#(이름|주소|전화번호)#", r"{\1}", text)
    text = re.sub(r"(?<![A-Za-z])o{2,}(?![A-Za-z])|\*{3,}", "{조직}", text, flags=re.IGNORECASE)
    return NUM_RE.sub("{숫자}", text)


def clean_intents(qa, intent_merge: dict, options=None):
    """입력: 문의·답변 표와 의도 이름 대응표.
    처리: 의도가 없는 행과 빈 문의를 제외하고 intent_merge에 있는 이름을 통합한다.
    출력: intent_clean을 추가한 표. 기존 intent 컬럼은 남겨 원래 이름표도 확인할 수 있다."""
    result = qa.loc[qa["intent"].notna() & qa["text"].ne("")].copy()
    result["intent_clean"] = result["intent"].replace(intent_merge)
    return result.reset_index(drop=True)


def too_short(text):
    """서비스 전용: 공백·문장부호를 제외한 글자가 2개 이하이면 추천을 막는다.
    학습 행·val/test 점수는 삭제하거나 변경하지 않는다. 네, 뭐죠? 같은 입력의 오추천 방지다.
    """
    return len(re.sub(r"[\W_]+", "", text, flags=re.UNICODE)) <= 2
