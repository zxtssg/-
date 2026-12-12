import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'

// Isolated review instance: never points at the existing course project database.
export default defineConfig({
  plugins: [vue()],
  server: { host: '127.0.0.1', port: 15186, strictPort: true, proxy: { '/api': 'http://127.0.0.1:18080' } },
})
