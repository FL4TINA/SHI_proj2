import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import './index.css'
import App from './App.jsx'
import ThresholdProvider from './ThresholdProvider.jsx'

createRoot(document.getElementById('root')).render(
  <StrictMode>
    {/* 기준값 전역 상태: 안쪽 모든 화면에서 useThreshold()로 쓸 수 있다 */}
    <ThresholdProvider>
      <App />
    </ThresholdProvider>
  </StrictMode>,
)
