import { useEffect, useRef, useState } from 'react'

// 가게 선택: 입력창 위 한 줄. 고른 가게(이름 · 업종 · 영업시간)를 보여주고, 누르면 목록이 열린다.
// shops: [{category, name, business_hours, suggestions}], value: 고른 가게(또는 null), onChange(가게)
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
      <button
        type="button"
        className={`cx-picker-button ${value ? 'cx-picker-button--chosen' : ''}`}
        onClick={() => setOpen(!open)}
        aria-expanded={open}
      >
        {value ? `${value.name} · ${value.category}` : '문의할 가게 선택'} <span aria-hidden="true">▾</span>
      </button>
      {value?.business_hours && <span className="cx-picker-hours">{value.business_hours}</span>}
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

export default ShopPicker
