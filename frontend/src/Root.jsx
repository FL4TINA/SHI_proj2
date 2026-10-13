import { lazy, Suspense } from 'react'
import ThresholdProvider from './ThresholdProvider.jsx'

// 주소로 화면을 고른다: /chat = 고객 화면, 그 밖 = 사장님 화면.
// 둘 다 필요할 때 불러와서(lazy), 고객은 사장님 화면 코드(그래프 등)를 받지 않는다.
const CustomerApp = lazy(() => import('./customer/CustomerApp.jsx'))
const App = lazy(() => import('./App.jsx'))

function Root() {
  const isCustomer = window.location.pathname.startsWith('/chat')
  return (
    <Suspense fallback={null}>
      {isCustomer ? (
        <CustomerApp />
      ) : (
        // 기준값 전역 상태: 안쪽 모든 화면에서 useThreshold()로 쓸 수 있다
        <ThresholdProvider>
          <App />
        </ThresholdProvider>
      )}
    </Suspense>
  )
}

export default Root
