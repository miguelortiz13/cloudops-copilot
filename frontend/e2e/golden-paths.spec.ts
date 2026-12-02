import { abrir, expect, test, Respuesta } from './mock-api';

const GUARDRAILS = [{ label: 'Tags obligatorias', ok: true, detail: 'Todas' }];
const opciones = (items: unknown[] = [], projects = [{ id: 'nexpos', repo: 'acme/nexpos', base: 'master', environment: 'prod', private: false }]) => ({
  configured: true, sizes_gb: [1, 10], items, projects,
  paths: [{ id: 'base-de-datos', label: 'Base de datos SQL', description: 'Gratis' }, { id: 'almacenamiento', label: 'Almacenamiento de archivos', description: 'Privado' }],
});
const SOLICITUD = {
  id: 1, path: 'base-de-datos', project: 'nexpos', name: 'pedidos', reason: 'pedidos en línea', status: 'abierto', requested_by: 'ana@contoso.example',
  created_at: '2026-12-01T12:00:00+00:00', repo: 'acme/nexpos', pr_number: 5, pr_url: 'https://github.com/acme/nexpos/pull/5', cost_usd: 0, error: null,
  check_ok: true, check_detail: 'Código generado por la plataforma: cumple los guardrails',
};
let hechas: unknown[] = [];

test.describe('golden paths', () => {
  test.beforeEach(() => { hechas = []; });
  test.use({
    allowedConsoleErrors: [/400/],
    overrides: {
      'GET /api/activos/golden-paths': () => opciones(hechas),
      'GET /api/activos/golden-paths/vista': () => ({
        file: 'infra/terraform/gp_db_pedidos.tf', code: 'module "db_pedidos" {}', guardrails: GUARDRAILS, ok: true, cost_usd: 0, repo: 'acme/nexpos', base: 'master', owner: 'el responsable del proyecto',
      }),
      'POST /api/activos/golden-paths': () => { hechas = [SOLICITUD]; return SOLICITUD; },
    },
  });

  test('se revisa el código antes de abrir el PR, y cambiar un dato obliga a revisar de nuevo', async ({ page, api }) => {
    await abrir(page, 'activos/pedir', 'Pedir infraestructura');
    await page.getByLabel('Nombre').fill('pedidos');
    await page.getByLabel('Para qué').fill('pedidos en línea');
    await page.getByRole('button', { name: 'Revisar' }).click();
    await expect(page.getByText('module "db_pedidos" {}')).toBeVisible();
    await page.getByLabel('Nombre').fill('pedidos2');
    await expect(page.getByRole('button', { name: /Abrir el PR/ })).toHaveCount(0);
    await page.getByLabel('Nombre').fill('pedidos');
    await page.getByRole('button', { name: 'Revisar' }).click();
    await page.getByRole('button', { name: 'Abrir el PR en acme/nexpos' }).click();
    await expect(page.getByRole('link', { name: '#5' })).toHaveAttribute('href', 'https://github.com/acme/nexpos/pull/5');
    await expect(page.getByText('Guardrails: cumple')).toBeVisible();
    expect(api.lastBody('POST /api/activos/golden-paths')).toEqual({ path: 'base-de-datos', project: 'nexpos', name: 'pedidos', size_gb: null, reason: 'pedidos en línea' });
  });

  test.describe('rechazo', () => {
    test.use({ overrides: {
      'GET /api/activos/golden-paths': () => opciones(),
      'GET /api/activos/golden-paths/vista': () => new Respuesta(400, { detail: 'Ese nombre no sirve.' }),
    } });
    test('muestra el motivo del servidor', async ({ page }) => {
      await abrir(page, 'activos/pedir', 'Pedir infraestructura');
      await page.getByLabel('Nombre').fill('pedidos');
      await page.getByLabel('Para qué').fill('pedidos en línea');
      await page.getByRole('button', { name: 'Revisar' }).click();
      await expect(page.getByText('Ese nombre no sirve.')).toBeVisible();
    });
  });

  test.describe('sin proyectos', () => {
    test.use({ overrides: { 'GET /api/activos/golden-paths': () => opciones([], []) } });
    test('lo explica', async ({ page }) => {
      await abrir(page, 'activos/pedir', 'Pedir infraestructura');
      await expect(page.getByText('No tienes proyectos para pedir')).toBeVisible();
    });
  });
});
