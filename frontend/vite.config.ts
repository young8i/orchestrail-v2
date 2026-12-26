import { loadEnv } from 'vite';
import { defineConfig } from 'vitest/config';
import react from '@vitejs/plugin-react';

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), '');
  const apiTarget =
    env.VITE_API_TARGET ||
    env.API_PROXY_TARGET ||
    process.env.VITE_API_TARGET ||
    process.env.API_PROXY_TARGET ||
    'http://127.0.0.1:8000';

  const previewProxy = {
    target: apiTarget,
    changeOrigin: true,
    secure: false,
    ws: false,
    headers: {
      'Accept-Encoding': 'identity',
    },
  };

  return {
    plugins: [react()],
    server: {
      host: '127.0.0.1',
      port: 5173,
      strictPort: false,
      proxy: {
        '/preview': previewProxy,
        '/v2': {
          target: apiTarget,
          changeOrigin: true,
          secure: false,
          ws: false,
          timeout: 0,
          proxyTimeout: 0,
          headers: {
            'Accept-Encoding': 'identity',
          },
          configure: (proxy) => {
            proxy.on('proxyRes', (proxyRes, req, res) => {
              const isSse =
                req.url?.includes('/events') ||
                proxyRes.headers['content-type']?.includes('text/event-stream');
              if (isSse) {
                proxyRes.headers['cache-control'] = 'no-store, no-transform';
                proxyRes.headers['x-accel-buffering'] = 'no';
                delete proxyRes.headers['content-length'];
                // 上游 SSE 连接异常中断或关闭时立即通知下游客户端，避免代理挂起连接掩盖断线保护
                const terminateDownstream = () => {
                  if (!res.destroyed) {
                    res.destroy();
                  }
                };
                proxyRes.on('aborted', terminateDownstream);
                proxyRes.on('error', terminateDownstream);
                proxyRes.on('close', () => {
                  if (!res.writableEnded && !res.destroyed) {
                    res.end();
                  }
                });
              }
            });
          },
        },
      },
    },
    preview: {
      host: '127.0.0.1',
      port: 4173,
      proxy: {
        '/preview': previewProxy,
        '/v2': previewProxy,
      },
    },
    test: {
      environment: 'jsdom',
      globals: true,
      setupFiles: ['./src/test/setup.ts'],
      include: ['src/**/*.{test,spec}.{ts,tsx}'],
      exclude: ['node_modules', 'dist', 'e2e'],
      css: false,
    },
  };
});
