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
    // Por encima de asyncUtilTimeout (5 s, src/test/setup.ts): en un runner lento, una prueba con varias esperas
    // (paginar 120 filas) se cortaba por el tope de la prueba antes que por el de la espera.
    testTimeout: 15_000,
    coverage: {
      provider: 'v8',
      include: ['src/**/*.{ts,tsx}'],
      exclude: ['src/**/*.test.{ts,tsx}', 'src/test/**', 'src/main.tsx', 'src/vite-env.d.ts'],
    },
  },
})
