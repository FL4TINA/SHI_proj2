"""MLData 기본값을 유지하면서 화면에서 고른 문장·답변 틀 규칙을 적용한다.
text/reply 원문은 보존한다. normalize의 결과는 별도 norm 컬럼에만 저장한다.
"""
import re
from semcache_core.preprocessing import NUM_RE, clean_intents as _clean_intents


def normalize(text, options=None):
    """웃음 표현·문장부호·공백·소문자 처리를 각각 고를 수 있는 비교 문장 정리."""
    options = options or {}
    if options.get("remove_reactions", True):
        text = re.sub(r"[ㅋㅎㅠㅜ]+", "", text)
    if options.get("remove_punctuation", True):
        text = re.sub(r"[^\w가-힣\s]", "", text)
    if options.get("remove_spaces", True):
        text = re.sub(r"\s+", "", text)
    return text.lower() if options.get("lowercase", True) else text


def templatize(text, entities, options=None):
    """선택한 답변 엔티티만 바꾸며 숫자·비식별화 표식 처리도 따로 고른다."""
    options = options or {}
    selected = options.get("template_entities", list(entities))
    values = [(name, value.strip()) for name, raw in entities.items() if name in selected and isinstance(raw, str)
              for value in raw.split("|") if value.strip()]
    for name, value in sorted(values, key=lambda item: -len(item[1])):
        text = text.replace(value, "{" + name + "}")
    if options.get("template_anonymous", True):
        text = re.sub(r"#(이름|주소|전화번호)#", r"{\1}", text)
        text = re.sub(r"(?<![A-Za-z])o{2,}(?![A-Za-z])|\*{3,}", "{조직}", text, flags=re.IGNORECASE)
    return NUM_RE.sub("{숫자}", text) if options.get("template_numbers", True) else text


def clean_intents(qa, intent_merge, options=None):
    """의도 통합을 끄면 원래 이름을 유지한다. 원문 intent 컬럼은 항상 남긴다."""
    options = options or {}
    return _clean_intents(qa, intent_merge if options.get("merge_intents", True) else {}, options)
