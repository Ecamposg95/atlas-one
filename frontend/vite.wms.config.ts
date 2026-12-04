import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// Atlas ONE WMS (wms.atlasone.com.mx): la pantalla de Bodega como aplicación
// aparte. Comparte `src/` con la app principal (componentes, sesión, cliente de
// la API) pero se construye sola en `dist-wms/` y se publica como archivos
// estáticos: desplegarla NO reinicia el backend. La API es la misma; el proxy
// del servidor manda `/api` y `/static` a `atlas-one-prod`.
// Detalle: docs/infra/wms-subdominio.md
export default defineConfig({
  root: 'wms',
  publicDir: false,
  plugins: [react()],
  server: {
    port: 5174,
    // La raíz es wms/, pero el código compartido vive un nivel arriba (src/).
    fs: { allow: ['..'] },
    proxy: {
      '/api': { target: 'http://localhost:8000', changeOrigin: true },
      '/static': { target: 'http://localhost:8000', changeOrigin: true },
    },
  },
  build: {
    outDir: '../dist-wms',
    emptyOutDir: true,
    sourcemap: false,
    minify: 'esbuild',
  },
})
