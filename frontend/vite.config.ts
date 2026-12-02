import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'

// Bug Hunt CTF console. REM-002 Wave 1: dev runs the participant API on
// http://127.0.0.1:8100 and the staff/admin API on http://127.0.0.1:8101
// (scripts/run_dev.sh). Staff route families are proxied to :8101 and
// everything else to :8100, mirroring the production gateway contract, so
// the refresh cookie stays first-party on both origins.
const staffProxy = {
  '/v1/admin': { target: 'http://127.0.0.1:8101', changeOrigin: false },
  '/v1/review': { target: 'http://127.0.0.1:8101', changeOrigin: false },
  '/v1/ops': { target: 'http://127.0.0.1:8101', changeOrigin: false },
  '/v1/testing': { target: 'http://127.0.0.1:8101', changeOrigin: false },
  // Staff-only route OUTSIDE the /v1/admin prefix (W1-R2-a MINOR-1): vite
  // treats a '^'-prefixed key as a regex (http-proxy context matching).
  '^/v1/execution/jobs/[^/]+/cancel$': { target: 'http://127.0.0.1:8101', changeOrigin: false },
}
const participantProxy = {
  '/v1': { target: 'http://127.0.0.1:8100', changeOrigin: false },
  '/health': { target: 'http://127.0.0.1:8100', changeOrigin: false },
}
export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: {
    port: 5173,
    strictPort: true,
    // Order matters: the more specific staff paths must be matched first.
    proxy: { ...staffProxy, ...participantProxy },
  },
  preview: {
    port: 5173,
    strictPort: true,
    proxy: { ...staffProxy, ...participantProxy },
  },
})
