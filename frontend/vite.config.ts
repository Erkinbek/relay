import { defineConfig, loadEnv } from 'vite';
import react from '@vitejs/plugin-react';

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, '.', 'VITE_');
  const proxy = { '/api': env.VITE_PROXY_TARGET || 'http://127.0.0.1:3001' };
  return { plugins: [react()], server: { proxy }, preview: { proxy } };
});
