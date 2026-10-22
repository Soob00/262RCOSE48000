import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// 백엔드는 localhost:8000. 브라우저는 /api/* 로 부르고 개발 서버가 /api 를 떼고 넘긴다.
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      '/api': {
        target: 'http://localhost:8000',
        changeOrigin: true,
        rewrite: (path) => path.replace(/^\/api/, ''),
      },
    },
  },
})
