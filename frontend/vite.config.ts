import react from '@vitejs/plugin-react'
import { loadEnv } from 'vite'
import { defineConfig } from 'vitest/config'

// https://vite.dev/config/
export default defineConfig(({ mode }) => {
  const environment = loadEnv(mode, process.cwd(), '')
  const profile = environment.TOGETHER_DEV_PROFILE

  return {
    plugins: [react()],
    cacheDir: profile && ['mock', 'local', 'public'].includes(profile) ? `node_modules/.vite-${profile}` : environment.VITE_PUBLIC_AUDIO_TESTING === 'true' ? 'node_modules/.vite-public-audio' : undefined,
    server: {
      proxy: {
        '/api': {
          target: environment.VITE_BACKEND_PROXY_TARGET ?? 'http://127.0.0.1:8000',
          changeOrigin: true,
        },
      },
    },
    test: {
      environment: 'jsdom',
      setupFiles: './src/test/setup.ts',
      globals: true,
    },
  }
})
