"""최소 정리 방법.
기본 MLData 방식과 비교할 수 있도록 문장 부호·답변의 구체 값·원래 의도 이름을 유지한다."""


def normalize(text: str, options=None) -> str:
    """입력: 문의와 옵션.
    처리: 연속 공백을 한 칸으로 정리하고 옵션을 켰을 때만 소문자로 바꾼다.
    출력: 최소한으로 정리한 비교 문장. 문장 부호와 웃음 표현은 남긴다."""
    options = options or {}
    text = " ".join(text.split())
    return text.lower() if options.get("lowercase", False) else text


def templatize(text: str, entities: dict, options=None) -> str:
    """입력: 답변과 엔티티 정보.
    출력: 답변을 그대로 돌려준다. 가격·숫자를 자리표시자로 바꾸지 않는 비교용 방법이다."""
    return text


def clean_intents(qa, intent_merge: dict, options=None):
    """입력: 문의·답변 표.
    처리: 의도 없는 행과 빈 문의를 제외하고, intent 값을 intent_clean으로 복사한다.
    출력: 의도 통합표를 적용하지 않은 결과. 기본 방식과의 비교에 쓸 수 있다."""
    result = qa.loc[qa["intent"].notna() & qa["text"].ne("")].copy()
    result["intent_clean"] = result["intent"]
    return result.reset_index(drop=True)
