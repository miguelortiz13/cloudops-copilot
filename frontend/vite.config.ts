/// <reference types="vitest/config" />
import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// https://vite.dev/config/
export default defineConfig({
  plugins: [react()],
  test: {
    environment: 'jsdom',
    setupFiles: ['./src/test/setup.ts'],
    include: ['src/**/*.test.{ts,tsx}'],
    // Las cifras y fechas se formatean en es-CO: la zona fija evita que una
    // prueba pase en una máquina y falle en otra.
    env: { TZ: 'America/Bogota' },
    restoreMocks: true,
    // Por encima de asyncUtilTimeout (10 s, src/test/setup.ts): en un runner lento, con los 32 archivos en paralelo,
    // repintar 50 filas en jsdom pasó de 5 s; una prueba con varias esperas necesita margen sobre cada una.
    testTimeout: 20_000,
    coverage: {
      provider: 'v8',
      include: ['src/**/*.{ts,tsx}'],
      exclude: ['src/**/*.test.{ts,tsx}', 'src/test/**', 'src/main.tsx', 'src/vite-env.d.ts'],
    },
  },
})
