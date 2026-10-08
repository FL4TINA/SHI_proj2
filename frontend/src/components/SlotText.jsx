import { SLOT_SPLIT } from '../slots.js'

// 문장 속 {날짜} 같은 빈칸을 찾아 노란색으로 칠해서 보여준다.
// 문장 전체를 <span> 하나로 감싼다. 감싸지 않으면 부모가 flex일 때(답장 고르기 버튼)
// 글자 조각과 빈칸이 각각 따로 된 칸이 되어 세로로 쪼개져 보인다.
function SlotText({ text }) {
  const parts = text.split(SLOT_SPLIT)
  return (
    <span className="slot-text">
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
    </span>
  )
}

export default SlotText
