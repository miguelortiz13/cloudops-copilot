import { screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { clearApiCache } from '../../lib/useApi';
import { renderWithApp } from '../../test/render';

const api = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn(), put: vi.fn(), del: vi.fn() }));
vi.mock('../../lib/api', () => api);

const { GoldenPathsPage } = await import('./GoldenPathsPage');

const nivel = (label: string, usd_gb: number) => ({ label, usd_gb, puntos: [label] });
const opciones = {
  configured: true, items: [], sizes_gb: [10, 100],
  paths: [{ id: 'almacenamiento', label: 'Almacenamiento de archivos', description: 'Storage privado' }],
  projects: [{ id: 'nexpos', repo: 'acme/nexpos', base: 'main', environment: 'dev', private: false, paths: ['almacenamiento'], tiers: ['S', 'M'], services: ['pagos'] }],
  tiers: { almacenamiento: { S: nivel('S · Local', 0.02), M: nivel('M · Zonas', 0.025), L: nivel('L · Otra región', 0.045) } },
  policy: { auto_max_usd: 5, max_usd: 200, l_reason_min: 40, max_open: 3 },
  stacks: { types: [{ id: 'web-api', label: 'API web', description: 'Container Apps' }, { id: 'worker', label: 'Worker', description: 'Jobs' }], max_ephemeral_days: 14 },
};
const vista = {
  file: 'infra/gp_st_fotos.tf', code: 'module "st_fotos" {}', ok: true, cost_usd: 0.25, repo: 'acme/nexpos', base: 'main', owner: 'x', tier: 'M',
  guardrails: [{ label: 'Costo', ok: true, detail: '≈ 0.25 USD' }], approval: { auto: false, detail: 'La revisa plataforma; te avisamos al decidir' },
  resources: [{ tipo: 'Cuenta de storage', detalle: 'ZRS' }],
  usage: { salidas: ['st_fotos_blob_endpoint'], variables: { BLOB_ENDPOINT: 'output st_fotos_blob_endpoint' }, ejemplos: { Python: 'BlobServiceClient(...)', Node: 'new BlobServiceClient(...)' } },
};

describe('Activos → Pedir infraestructura (asistente)', () => {
  beforeEach(() => { clearApiCache(); vi.clearAllMocks(); });

  it('valida cada paso y envía nivel y conexión', async () => {
    api.get.mockImplementation(async (path: string) => (path.startsWith('/api/activos/golden-paths/vista') ? vista : opciones));
    api.post.mockResolvedValue({ ...vista, id: 7 });
    const { user } = renderWithApp(<GoldenPathsPage />);
    await user.click(await screen.findByRole('button', { name: /Almacenamiento de archivos/ }));
    await user.click(screen.getByRole('button', { name: 'Siguiente' }));
    // Nombre inválido: se explica y no deja avanzar. L no se ofrece en dev.
    await user.type(screen.getByLabelText(/Nombre/), '1x');
    expect(screen.getByText(/empieza por letra\./)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Siguiente' })).toBeDisabled();
    expect(screen.getByRole('button', { name: /L · Otra región/ })).toBeDisabled();
    await user.clear(screen.getByLabelText(/Nombre/));
    await user.type(screen.getByLabelText(/Nombre/), 'fotos');
    await user.click(screen.getByRole('button', { name: /M · Zonas/ }));
    await user.selectOptions(screen.getByLabelText(/Lo usa el servicio/), 'pagos');
    await user.click(screen.getByRole('button', { name: 'Siguiente' }));
    await user.type(screen.getByLabelText(/Para qué/), 'fotos de productos');
    await user.click(screen.getByRole('button', { name: 'Revisar' }));
    // Revisión: costo, quién aprueba, qué se crea y cómo usarlo.
    expect(await screen.findByText(/La revisa plataforma/)).toBeInTheDocument();
    expect(screen.getByText('Cuenta de storage')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Node' }));
    expect(screen.getByLabelText('Ejemplo en Node')).toHaveTextContent('new BlobServiceClient');
    expect(api.get).toHaveBeenCalledWith(expect.stringContaining('tier=M'));
    await user.click(screen.getByRole('button', { name: 'Enviar la solicitud' }));
    expect(api.post).toHaveBeenCalledWith('/api/activos/golden-paths', expect.objectContaining({ name: 'fotos', tier: 'M', connection: 'pagos', size_gb: 10 }));
  });

  it('pide un stack con su manifiesto y ve el costo antes de enviar', async () => {
    api.get.mockResolvedValue(opciones);
    api.post.mockImplementation(async (path: string) => (path.endsWith('/vista-stack')
      ? { ...vista, file: 'infra/terraform/stack_pagos.tf', cost_usd: 1.1, approval: { auto: true, detail: 'se aprueba sola y abre el PR' } }
      : { id: 9 }));
    const { user } = renderWithApp(<GoldenPathsPage />);
    await user.click(await screen.findByRole('button', { name: 'Servicio completo' }));
    await user.type(screen.getByLabelText(/Nombre del stack/), 'pagos');
    await user.type(screen.getByLabelText(/^Colas/), 'cobros');
    await user.type(screen.getByLabelText(/Jobs programados/), 'cierre 0 3 * * *');
    await user.click(screen.getByLabelText(/Base Azure SQL/));
    await user.selectOptions(screen.getByLabelText(/Ambiente efímero/), '7');
    await user.type(screen.getByLabelText(/Para qué/), 'API de pagos');
    expect(screen.getByRole('button', { name: 'Enviar la solicitud' })).toBeDisabled();
    await user.click(screen.getByRole('button', { name: 'Revisar' }));
    expect(await screen.findByText(/se aprueba sola/)).toBeInTheDocument();
    const manifest = expect.objectContaining({ tier: 'S', apps: ['api'], sql: true, storage: { containers: [], queues: ['cobros'] },
                                               jobs: { cierre: '0 3 * * *' }, expires_on: expect.stringMatching(/^\d{4}-\d{2}-\d{2}$/) });
    expect(api.post).toHaveBeenCalledWith('/api/activos/golden-paths/vista-stack', expect.objectContaining({ path: 'web-api', name: 'pagos', manifest }));
    await user.click(screen.getByRole('button', { name: 'Enviar la solicitud' }));
    expect(api.post).toHaveBeenLastCalledWith('/api/activos/golden-paths', expect.objectContaining({ kind: 'stack', name: 'pagos', manifest }));
  });
});
