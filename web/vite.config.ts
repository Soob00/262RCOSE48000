import { defineConfig } from 'vitest/config'
import react from '@vitejs/plugin-react'

// 개발 서버에서 /api 요청을 로컬 백엔드로 프록시한다.
// /api 접두사는 제거되므로 백엔드는 `POST /detect` 로 요청을 받는다.
const apiProxy = {
  '/api': {
    target: 'http://127.0.0.1:8000',
    changeOrigin: true,
    rewrite: (path: string) => path.replace(/^\/api/, ''),
  },
}

export default defineConfig({
  plugins: [react()],
  server: { proxy: apiProxy },
  preview: { proxy: apiProxy },
  test: {
    environment: 'node',
    include: ['src/**/*.test.ts'],
  },
})
