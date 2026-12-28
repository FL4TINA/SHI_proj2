import { useEffect, useState } from 'react'
import { getModel } from './api.js'
import { loadSavedThreshold, saveThreshold, ThresholdContext } from './threshold.js'

// 앱 전체를 감싸서, 안쪽 어느 화면에서든 useThreshold()로 기준값을 읽고 바꿀 수 있게 한다.
function ThresholdProvider({ children }) {
  const [defaultThreshold, setDefaultThreshold] = useState(null) // 서버 기본값
  const [customThreshold, setCustomThreshold] = useState(loadSavedThreshold) // 사용자가 고른 값 (null = 기본값 사용)
  const [error, setError] = useState(null)

  // 기본값은 화면에 고정하지 않고 서버에서 받는다 (실제 모델이 연결되면 그 모델의 thresholds.json 값으로 바뀐다)
  useEffect(() => {
    let ignore = false
    getModel()
      .then((model) => {
        if (!ignore) setDefaultThreshold(model.default_threshold)
      })
      .catch((e) => {
        if (!ignore) setError(e.message)
      })
    return () => {
      ignore = true
    }
  }, [])

  function setThreshold(value) {
    setCustomThreshold(value)
    saveThreshold(value)
  }

  function resetThreshold() {
    setCustomThreshold(null)
    saveThreshold(null)
  }

  const value = {
    threshold: customThreshold ?? defaultThreshold,
    defaultThreshold,
    isDefault: customThreshold === null,
    setThreshold,
    resetThreshold,
    error,
  }
  return <ThresholdContext.Provider value={value}>{children}</ThresholdContext.Provider>
}

export default ThresholdProvider
