// 업종 드롭다운. 선택한 값(value)은 부모(App)가 가지고 있고, 바뀌면 onChange로 알려준다.
function CategorySelect({ categories, value, onChange }) {
  return (
    <label className="category-select">
      <span className="category-label">업종</span>
      <select value={value} onChange={(event) => onChange(event.target.value)}>
        {categories.map((category) => (
          <option key={category} value={category}>
            {category}
          </option>
        ))}
      </select>
    </label>
  )
}

export default CategorySelect
