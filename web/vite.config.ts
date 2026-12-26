import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

export default defineConfig({
  plugins: [react()],
  server: {
    proxy: {
      // Locally there is no gateway to say who is signed in, so everyone is the same user
      '/api': {
        target: 'http://localhost:8000',
        ws: true,
        rewrite: (path) => path.replace(/^\/api/, ''),
        headers: { 'x-user-id': 'local', 'x-user-email': 'local@example.com' },
      },
    },
  },
})
