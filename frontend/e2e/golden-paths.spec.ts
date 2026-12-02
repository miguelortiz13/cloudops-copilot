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
const EVENTOS = [
  { at: '2026-12-01T12:00:00+00:00', actor: 'ana@contoso.example', event: 'creada', from: null, to: 'en_revision', comment: 'pedidos en línea' },
  { at: '2026-12-01T12:05:00+00:00', actor: 'admin@contoso.example', event: 'aprobada', from: 'en_revision', to: 'aprobada', comment: 'Adelante' },
  { at: '2026-12-01T12:05:01+00:00', actor: 'política de plataforma', event: 'pr_abierto', from: 'aprobada', to: 'abierto', comment: null },
];
const SIN_ACCIONES = { decide: false, retry: false, resubmit: false, cancel: false, comment: true };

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
      'GET /api/activos/golden-paths/1': () => ({ ...SOLICITUD, label: 'Base de datos SQL pedidos', events: EVENTOS, can: SIN_ACCIONES }),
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
    await page.getByRole('button', { name: 'Enviar la solicitud' }).click();
    // Lleva al detalle: estado, PR, check y la línea de tiempo con quién decidió y su comentario.
    await expect(page.getByRole('link', { name: '#5' })).toHaveAttribute('href', 'https://github.com/acme/nexpos/pull/5');
    const linea = page.getByRole('list', { name: 'Línea de tiempo' });
    await expect(linea.getByText('admin@contoso.example')).toBeVisible();
    await expect(linea.getByText('Adelante')).toBeVisible();
    await page.getByRole('button', { name: '← Todas las solicitudes' }).click();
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

test.describe('revisión del administrador', () => {
  let estado = 'en_revision';
  test.beforeEach(() => { estado = 'en_revision'; });
  test.use({ overrides: {
    'GET /api/activos/golden-paths': () => opciones([{ ...SOLICITUD, status: estado, pr_number: null, pr_url: null }]),
    'GET /api/activos/golden-paths/1': () => ({
      ...SOLICITUD, status: estado, pr_number: null, pr_url: null, label: 'Base de datos SQL pedidos', events: EVENTOS.slice(0, 1),
      can: { ...SIN_ACCIONES, decide: estado === 'en_revision', cancel: estado === 'en_revision' },
    }),
    'POST /api/activos/golden-paths/1/cambios': () => { estado = 'cambios_pedidos'; return {}; },
  } });

  test('filtra lo que espera y pide cambios con comentario', async ({ page, api }) => {
    await abrir(page, 'activos/pedir', 'Pedir infraestructura');
    await page.getByRole('button', { name: 'Por atender' }).click();
    await page.getByRole('button', { name: 'Abrir la solicitud 1' }).click();
    await page.getByLabel('Comentario').fill('Usa un nombre que diga para qué es');
    await page.getByRole('button', { name: 'Pedir cambios' }).click();
    await expect(page.getByText('Cambios pedidos')).toBeVisible();
    expect(api.lastBody('POST /api/activos/golden-paths/1/cambios')).toEqual({ comment: 'Usa un nombre que diga para qué es' });
    await expect(page.getByRole('button', { name: 'Aprobar' })).toHaveCount(0);
  });
});
