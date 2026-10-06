import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// https://vite.dev/config/
export default defineConfig({
  plugins: [react()],
  server: {
    // 컨테이너 밖(Windows 브라우저)에서도 접속할 수 있게 모든 주소에서 받는다
    host: true,
    port: 5173,
    // Windows 폴더를 컨테이너에 연결한 구조라 파일 변경 알림이 오지 않을 수 있어서, 주기적으로 직접 확인한다
    watch: { usePolling: true, interval: 300 },
  },
})
