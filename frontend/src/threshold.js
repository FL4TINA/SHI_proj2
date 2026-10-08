import { createContext, useContext } from 'react'

// 캐시 적중 기준값(threshold)을 모든 화면이 함께 쓰는 전역 상태.
// 값을 주는 쪽은 ThresholdProvider.jsx, 쓰는 쪽은 useThreshold()를 부른다.
//
// useThreshold()가 돌려주는 것:
//   threshold         지금 쓰는 기준값 (메시지를 보낼 때 함께 보낸다). 기본값을 아직 못 받았으면 null
//   defaultThreshold  서버 기본값 (ML validation 선정값, /api/model). 0.01 간격 슬라이더로는 정확히 못 고른다
//   isDefault         기본값을 쓰는 중이면 true
//   setThreshold(v)   다른 값으로 바꾸기 (브라우저에 저장)
//   resetThreshold()  기본값으로 되돌리기
//   error             기본값을 불러오지 못했을 때의 메시지
export const ThresholdContext = createContext(null)

export function useThreshold() {
  const value = useContext(ThresholdContext)
  if (value === null) throw new Error('useThreshold()는 ThresholdProvider 안에서만 쓸 수 있습니다')
  return value
}

// 고른 값을 브라우저(localStorage)에 저장해서 새로고침해도 유지한다.
// 개인 정보 보호 모드 등에서는 저장이 막힐 수 있으므로 실패해도 화면은 그대로 동작하게 한다.
const STORAGE_KEY = 'semcache.threshold'

export function loadSavedThreshold() {
  try {
    const saved = localStorage.getItem(STORAGE_KEY)
    if (saved === null) return null
    const value = Number(saved)
    return Number.isFinite(value) && value >= 0 && value <= 1 ? value : null
  } catch {
    return null
  }
}

export function saveThreshold(value) {
  try {
    if (value === null) localStorage.removeItem(STORAGE_KEY)
    else localStorage.setItem(STORAGE_KEY, String(value))
  } catch {
    // 저장이 막혀도 이번 화면에서는 값이 유지된다
  }
}
