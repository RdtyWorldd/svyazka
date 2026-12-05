import react from '@vitejs/plugin-react'
import { defineConfig, loadEnv } from 'vite'

export default defineConfig(({ mode }) => {
  const { SVYAZKA_API_URL } = loadEnv(mode, process.cwd(), 'SVYAZKA_')

  return {
    plugins: [react()],
    server: {
      proxy: {
        '/api': {
          target: SVYAZKA_API_URL || 'http://127.0.0.1:8000',
          rewrite: (path) => path.replace(/^\/api\b/, ''),
        },
      },
    },
  }
})
