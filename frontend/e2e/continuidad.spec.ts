import { abrir, expect, test } from './mock-api';

test('la bitácora de un servicio muestra su evidencia con su hash y agrega entradas', async ({ page, api }) => {
  await abrir(page, 'operacion/continuidad', 'Continuidad');
  await page.getByRole('button', { name: 'Bitácora de Pagos' }).click();
  const ventana = page.getByRole('dialog');
  await expect(ventana.getByRole('cell', { name: /^restauracion-pagos-2026-q4\.pdf/ })).toBeVisible();
  await expect(ventana.getByText('9f2c4e1ab07d…', { exact: true })).toHaveAttribute('title', /^9f2c4e1ab07d3355/);
  await expect(ventana.getByText('La bóveda no es inmutable')).toHaveCount(0);
  await ventana.getByRole('textbox', { name: 'Entrada' }).fill('Cliente informado');
  await ventana.getByRole('button', { name: 'Agregar' }).click();
  await expect.poll(() => api.lastBody('POST /api/operacion/bitacora')).toEqual({ service: 'pagos', kind: 'nota', text: 'Cliente informado' });
});

test.describe('lector', () => {
  test.use({ role: 'lector' });
  test('ve la bitácora pero no sube ni escribe', async ({ page }) => {
    await abrir(page, 'operacion/continuidad', 'Continuidad');
    await page.getByRole('button', { name: 'Bitácora de Pagos' }).click();
    await expect(page.getByRole('dialog').getByRole('cell', { name: /^drp-pagos-v3\.docx/ })).toBeVisible();
    await expect(page.getByRole('button', { name: 'Subir' })).toHaveCount(0);
    await expect(page.getByRole('button', { name: 'Agregar' })).toHaveCount(0);
  });
});
