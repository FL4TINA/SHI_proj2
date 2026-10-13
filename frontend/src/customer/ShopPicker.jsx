import { useEffect, useRef, useState } from 'react'

// "가게 선택 ▾" 버튼과 가게 목록. 고른 가게는 부모(CustomerApp)가 입력창 위에 작게 보여준다.
// shops: [{category, name, business_hours}], value: 고른 가게(또는 null), onChange(가게)
function ShopPicker({ shops, value, onChange }) {
  const [open, setOpen] = useState(false)
  const boxRef = useRef(null)

  // 목록 밖을 누르면 닫는다
  useEffect(() => {
    if (!open) return
    function handleClick(event) {
      if (!boxRef.current?.contains(event.target)) setOpen(false)
    }
    document.addEventListener('mousedown', handleClick)
    return () => document.removeEventListener('mousedown', handleClick)
  }, [open])

  return (
    <div className="cx-picker" ref={boxRef}>
      <button type="button" className="cx-picker-button" onClick={() => setOpen(!open)} aria-expanded={open}>
        {value ? '가게 바꾸기' : '가게 선택'} <span aria-hidden="true">▾</span>
      </button>
      {open && (
        <ul className="cx-picker-list" role="listbox" aria-label="가게 목록">
          {shops.map((shop) => (
            <li key={shop.category}>
              <button
                type="button"
                role="option"
                aria-selected={value?.category === shop.category}
                className="cx-picker-item"
                onClick={() => {
                  onChange(shop)
                  setOpen(false)
                }}
              >
                <span className="cx-picker-name">{shop.name}</span>
                <span className="cx-picker-category">{shop.category}</span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}

// 고른 가게를 작게 보여주는 표시. onClear가 있으면 ✕ 버튼으로 다시 고를 수 있다.
// compact: 대화 화면 맨 위처럼 좁은 곳에서는 영업시간을 빼고 이름·업종만
export function ShopBadge({ shop, onClear, compact = false }) {
  return (
    // 글자 조각을 span으로 나눈다 (flex 안에서는 조각 끝의 띄어쓰기가 사라져서 간격은 gap으로 준다)
    <span className="cx-shop-badge">
      <span>
        {shop.name} · {shop.category}
      </span>
      {shop.business_hours && !compact && <span className="cx-shop-hours">· {shop.business_hours}</span>}
      {onClear && (
        <button type="button" className="cx-shop-clear" onClick={onClear} aria-label="가게 다시 고르기">
          ✕
        </button>
      )}
    </span>
  )
}

export default ShopPicker
