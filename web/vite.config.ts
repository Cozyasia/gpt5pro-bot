import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';
import { fileURLToPath } from 'node:url';

export default defineConfig({
  plugins: [react()],
  server: { port: 33877 },
  build: {
    rollupOptions: {
      input: {
        website: fileURLToPath(new URL('./index.html', import.meta.url)),
        miniapp: fileURLToPath(new URL('./miniapp.html', import.meta.url)),
      },
    },
  },
});
