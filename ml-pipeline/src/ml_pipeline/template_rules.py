"""답변 문구의 맞춤법·띄어쓰기를 고치는 규칙.
RULES의 순서대로 적용하며, 가격이나 배송일 같은 사실을 검증하는 규칙은 아니다."""
import re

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
    ("겹친 공백", re.compile(r" {2,}"), " "),
]


def clean(text):
    """입력: 답변 문구 text.
    처리: RULES의 바꾸기 규칙을 차례로 적용하고 앞뒤 공백을 제거한다.
    출력: 다듬은 문구. 예: 되요 → 돼요. 빈 문구는 그대로 반환한다."""
    if not text:
        return text
    t = text
    for _, pat, rep in RULES:
        t = pat.sub(rep, t)
    return t.strip()
