import { abrir, expect, test } from './mock-api';
import * as fx from '../src/test/fixtures';
import type { Me } from '../src/lib/types';

const perfil = (access: Partial<NonNullable<Me['access']>>) => ({
  'GET /api/me': () => ({ ...fx.me('lector'), access: { limited: true, domains: {}, sections: {}, profiles: [], teams: [], ...access } }),
});
const EQUIPO = Object.fromEntries(['inicio/resumen', 'activos/servicios', 'activos/recursos', 'activos/pedir', 'riesgo/hallazgos', 'operacion/incidentes']
  .map((s) => [s, 'lector' as const]));
const LLAMADAS_DE_EQUIPO = /^(GET \/api\/(me|accounts|inventory\/(health|subscriptions)|inicio\/pendientes|activos\/(recursos|ficha|golden-paths|productos|servicios(\/.+)?)|findings(\/\d+\/events)?|incidents(\/\d+|\/stats)?)|POST \/api\/chat)$/;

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

const ACCESOS = { configured: true, enabled: true, approver: false, profiles: ['area:finops', 'equipo:nexpos'], hours: [1, 4, 8, 24, 72], items: [] as unknown[] };
const PEDIDA = { id: 3, requested_by: 'ana@contoso.example', profile: 'equipo:nexpos', hours: 8, reason: 'atender el incidente de pagos', status: 'pendiente',
  decided_by: null, created_at: '2026-12-01T12:00:00+00:00', expires_at: null };

test.describe('sin perfil', () => {
  let pedidas: unknown[] = [];
  test.beforeEach(() => { pedidas = []; });
  test.use({ overrides: { ...perfil({}), 'GET /api/accesos': () => ({ ...ACCESOS, items: pedidas }), 'POST /api/accesos': () => { pedidas = [PEDIDA]; return PEDIDA; } } });

  test('explica que falta asignarle uno y deja pedir un acceso temporal', async ({ page, api }) => {
    await page.goto('/');
    await expect(page.getByRole('heading', { name: 'Tu cuenta no tiene un perfil asignado' })).toBeVisible();
    await expect(page.getByRole('button', { name: 'Cerrar sesión' })).toBeVisible();
    await page.getByLabel('Perfil').selectOption('equipo:nexpos');
    await page.getByLabel('Por').selectOption('8');
    await page.getByLabel('Para qué').fill('atender el incidente de pagos');
    await page.getByRole('button', { name: 'Pedir' }).click();
    await expect(page.getByText('Esperando aprobación: equipo nexpos por 8 h.')).toBeVisible();
    expect(api.lastBody('POST /api/accesos')).toEqual({ profile: 'equipo:nexpos', hours: 8, reason: 'atender el incidente de pagos' });
  });
});

test.describe('accesos temporales', () => {
  let estado = 'pendiente';
  let revisada: string | null = null;
  test.beforeEach(() => { estado = 'pendiente'; revisada = null; });
  test.use({ overrides: {
    'GET /api/accesos': () => ({ ...ACCESOS, approver: true, actor: 'admin@contoso.example', items: [{ ...PEDIDA, status: estado }] }),
    'POST /api/accesos/3/aprobar': () => { estado = 'aprobado'; return { ...PEDIDA, status: estado }; },
    'GET /api/accesos/revision': () => ({ configured: true, quarter: '2026-T4', graph_error: null, profiles: [{
      profile: 'area:finops', temporary: [], mcp_tokens: [{ name: 'claude-code', issued_by: 'admin@contoso.example', expires_at: '2026-12-30T00:00:00+00:00' }],
      members: [{ oid: 'o1', name: 'Bea', upn: 'bea@contoso.example', decision: revisada, decided_by: revisada && 'admin@contoso.example', self: false }],
    }] }),
    'POST /api/accesos/revision': () => { revisada = 'confirmado'; return {}; },
  } });

  test('un administrador aprueba y luego puede revocar', async ({ page }) => {
    await abrir(page, 'plataforma/accesos', 'Accesos temporales');
    await expect(page.getByText('atender el incidente de pagos', { exact: false })).toBeVisible();
    await page.getByRole('button', { name: 'Aprobar' }).click();
    await expect(page.getByText('Vigente')).toBeVisible();
    await expect(page.getByRole('button', { name: 'Revocar' })).toBeVisible();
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

test.describe('revisión y cuota', () => {
  let revisada: string | null = null;
  test.beforeEach(() => { revisada = null; });
  test.use({ overrides: {
    'GET /api/accesos': () => ({ ...ACCESOS, profiles: [], quotas: ['cuota:2', 'cuota:5'], approver: true, actor: 'admin@contoso.example' }),
    'GET /api/accesos/revision': () => ({ configured: true, quarter: '2026-T4', graph_error: null, profiles: [{
      profile: 'area:finops', temporary: [], mcp_tokens: [{ name: 'claude-code', issued_by: 'admin@contoso.example', expires_at: '2026-12-30T00:00:00+00:00' }],
      members: [{ oid: 'o1', name: 'Bea', upn: 'bea@contoso.example', decision: revisada, decided_by: revisada && 'admin@contoso.example', self: false }],
    }] }),
    'POST /api/accesos/revision': () => { revisada = 'confirmado'; return {}; },
  } });

  test('el administrador confirma a alguien del área y puede pedir una cuota mayor de IA', async ({ page, api }) => {
    await abrir(page, 'plataforma/accesos', 'Accesos temporales');
    await expect(page.getByText('Token MCP de admin@contoso.example')).toBeVisible();
    await page.getByRole('button', { name: 'Confirmar a bea@contoso.example' }).click();
    await expect(page.getByText('Confirmado', { exact: true })).toBeVisible();
    expect(api.lastBody('POST /api/accesos/revision')).toEqual({ profile: 'area:finops', member_oid: 'o1', decision: 'confirmado' });
    await expect(page.getByLabel('Perfil').locator('option')).toHaveText(['Cuota de IA ×2', 'Cuota de IA ×5']);
  });
});
