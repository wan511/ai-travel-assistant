import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

export default defineConfig({
  plugins: [react()],
  // Lazy-loaded panels must share the exact same React singleton as the root.
  // This prevents hook-dispatcher mismatches in Vite's development optimizer.
  resolve: {
    dedupe: ['react', 'react-dom'],
  },
  build: {
    rollupOptions: {
      output: {
        manualChunks(id) {
          const moduleId = id.replaceAll('\\', '/');
          if (moduleId.includes('/node_modules/react/') || moduleId.includes('/node_modules/react-dom/')) {
            return 'react-vendor';
          }
          if (moduleId.includes('/node_modules/antd/') || moduleId.includes('/node_modules/@ant-design/icons/')) {
            return 'ui-vendor';
          }
          return undefined;
        },
      },
    },
  },
  server: {
    host: 'localhost',
    port: 5173,
    strictPort: true,
    proxy: {
      '/api': 'http://127.0.0.1:3001',
      '/docs': 'http://127.0.0.1:3001',
      '/openapi.json': 'http://127.0.0.1:3001',
    },
  },
});
