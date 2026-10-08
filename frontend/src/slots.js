// 답장 속 빈칸 10종: 개체명 9종 + {숫자}(실제 캐시 답장 틀에 많이 나와서 추가, ML 답변 L-08).
// 백엔드 backend/app/prompts.py의 SLOT_NAMES와 같은 목록이어야 한다.
export const SLOT_NAMES = ['가격', '수량', '크기', '장소', '조직', '사람', '시간', '날짜', '상품명', '숫자']

// {가격}, {날짜} … 를 찾는 정규식. 괄호로 감싸서 split() 결과에 빈칸 자체도 남게 한다.
// 예: '{날짜}에 출고'.split(SLOT_SPLIT) → ['', '{날짜}', '에 출고']
export const SLOT_SPLIT = new RegExp(`(\\{(?:${SLOT_NAMES.join('|')})\\})`)

// 문장에 남아 있는 빈칸 목록 (중복 제거). 예: ['{날짜}', '{시간}']
export function findSlots(text) {
  const matches = text.match(new RegExp(SLOT_SPLIT.source, 'g')) ?? []
  return [...new Set(matches)]
}

// 정규식에서 특별한 뜻이 있는 글자(. ? ( ) 등)를 글자 그대로 찾도록 앞에 \를 붙인다
function escapeRegExp(text) {
  return text.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
}

// 답장 틀의 빈칸만 채우고 나머지 글자는 그대로인지 확인한다.
// 예: matchesTemplate('{날짜}에 출고 예정입니다.', '10월 8일에 출고 예정입니다.') → true
// → 빈칸만 채웠으면 "이 답장 사용"(template_n / llm), 다른 글자까지 고쳤으면 "수정 후 사용"(edited)으로 기록한다.
export function matchesTemplate(template, text) {
  const pattern = template
    .split(SLOT_SPLIT)
    .map((part, index) => (index % 2 === 1 ? '.+?' : escapeRegExp(part)))
    .join('')
  return new RegExp(`^${pattern}$`, 's').test(text)
}
