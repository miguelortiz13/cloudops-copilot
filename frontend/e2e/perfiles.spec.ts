import { abrir, expect, test } from './mock-api';
import * as fx from '../src/test/fixtures';
import type { Me } from '../src/lib/types';

const perfil = (access: Partial<NonNullable<Me['access']>>) => ({
  'GET /api/me': () => ({ ...fx.me('lector'), access: { limited: true, domains: {}, sections: {}, profiles: [], teams: [], ...access } }),
});
const EQUIPO = Object.fromEntries(['inicio/resumen', 'activos/servicios', 'activos/recursos', 'activos/pedir', 'riesgo/hallazgos', 'operacion/incidentes']
  .map((s) => [s, 'lector' as const]));
const LLAMADAS_DE_EQUIPO = /^(GET \/api\/(me|accounts|inventory\/(health|subscriptions)|inicio\/pendientes|activos\/(recursos|ficha|golden-paths|servicios(\/.+)?)|findings(\/\d+\/events)?|incidents(\/\d+|\/stats)?)|POST \/api\/chat)$/;

test.describe('equipo', () => {
  test.use({ overrides: perfil({ teams: ['nexpos'], sections: EQUIPO }) });

  test('ve solo sus secciones y ninguna pide lo que el API le negaría', async ({ page, api }) => {
    await abrir(page, 'inicio/resumen', 'Resumen');
    await expect(page.getByText('según tu perfil: equipo nexpos')).toBeVisible();
    const nav = page.getByRole('navigation', { name: 'Secciones' });
    for (const id of Object.keys(EQUIPO)) {
      await page.goto(`/#/${id}`);
      await expect(page.locator('h1').first()).toBeVisible();
      await page.waitForLoadState('networkidle');
    }
    for (const oculto of ['Gasto', 'Exposición', 'Auditoría', 'Kubernetes']) await expect(nav.getByText(oculto, { exact: false })).toHaveCount(0);
    await expect(page.getByRole('button', { name: 'Sincronizar' })).toBeDisabled();
    expect(api.calls.map((c) => `${c.method} ${c.path}`).filter((c) => !LLAMADAS_DE_EQUIPO.test(c))).toEqual([]);
  });

  test('una ruta de otro dominio explica que no está en su perfil', async ({ page, api }) => {
    await page.goto('/#/costos/gasto');
    await expect(page.getByText('Tu perfil no incluye esta sección')).toBeVisible();
    expect(api.calls.some((c) => c.path.startsWith('/api/finops'))).toBe(false);
  });
});

test.describe('área de finanzas', () => {
  test.use({ overrides: perfil({ profiles: ['finops'], domains: { inicio: 'lector', activos: 'lector', costos: 'operador' }, sections: { 'plataforma/reportes': 'lector' } }) });

  test('ve costos y reportes, pero no riesgo ni operación', async ({ page }) => {
    await abrir(page, 'plataforma/reportes', 'Reportes y automatización');
    await expect(page.getByRole('checkbox', { name: 'Costos' })).toBeVisible();
    await expect(page.getByRole('checkbox', { name: 'Seguridad' })).toHaveCount(0);
    await expect(page.getByText('Alertas a Microsoft Teams', { exact: true })).toHaveCount(0);
    await page.goto('/#/riesgo/hallazgos');
    await expect(page.getByText('Tu perfil no incluye esta sección')).toBeVisible();
  });
});

test.describe('sin perfil', () => {
  test.use({ overrides: perfil({}) });

  test('explica que falta asignarle uno', async ({ page }) => {
    await page.goto('/');
    await expect(page.getByRole('heading', { name: 'Tu cuenta no tiene un perfil asignado' })).toBeVisible();
    await expect(page.getByRole('button', { name: 'Cerrar sesión' })).toBeVisible();
  });
});

test.describe('ver como', () => {
  test.use({ overrides: { 'GET /api/me': () => ({ ...fx.me(), view_as_options: ['area:finops', 'equipo:nexpos'] }) } });

  test('un administrador entra y sale, y el aviso lo recuerda', async ({ page }) => {
    await abrir(page, 'activos/recursos', 'Recursos');
    await page.getByLabel('Ver como').selectOption('equipo:nexpos');
    const aviso = page.getByRole('status').filter({ hasText: 'Estás viendo como equipo nexpos' });
    await expect(aviso).toBeVisible();
    await expect(page).toHaveURL(/#\/inicio\/resumen$/);
    await aviso.getByRole('button', { name: 'Salir' }).click();
    await expect(aviso).toHaveCount(0);
  });
});

test('sin opciones no se ofrece ver como', async ({ page }) => {
  await abrir(page, 'inicio/resumen', 'Resumen');
  await expect(page.getByLabel('Ver como')).toHaveCount(0);
});
