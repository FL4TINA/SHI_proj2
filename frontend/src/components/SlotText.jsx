import { SLOT_SPLIT } from '../slots.js'

// 문장 속 {날짜} 같은 빈칸을 찾아 노란색으로 칠해서 보여준다.
function SlotText({ text }) {
  const parts = text.split(SLOT_SPLIT)
  return (
    <>
      {parts.map((part, index) =>
        // split 결과에서 홀수 번째가 정규식 괄호에 잡힌 빈칸이다
        index % 2 === 1 ? (
          <mark key={index} className="slot">
            {part}
          </mark>
        ) : (
          part
        ),
      )}
    </>
  )
}

export default SlotText
