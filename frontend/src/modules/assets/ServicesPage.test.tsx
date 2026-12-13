import { screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { clearApiCache } from '../../lib/useApi';
import { renderWithApp } from '../../test/render';

const api = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn(), put: vi.fn(), del: vi.fn() }));
vi.mock('../../lib/api', () => api);

const { ServicesPage } = await import('./ServicesPage');

const servicio = {
  slug: 'tienda', name: 'Tienda', description: null, owner: 'ana@x', repo_url: 'https://github.com/x/tienda', runbook_url: null, check_url: null,
  project: 'tienda', cluster: null, namespace: null, score: 50, passed: 1, applicable: 2, resources_total: 1, cost_30d: 3.5, findings: { alta: 1 },
  incidents_open: 0, incidents_30d: 1, updated_by: 'ana@x', updated_at: '2026-12-01T10:00:00Z', slo: null,
  checks: [{ id: 'repo', label: 'Repositorio enlazado', ok: true, detail: 'https://github.com/x/tienda', fix: null },
    { id: 'runbook', label: 'Runbook enlazado', ok: false, detail: 'Sin runbook', fix: 'Escribe el runbook y agrega su URL.' }],
};
const pagina = (slug?: string, onServicio = vi.fn()) => <ServicesPage slug={slug} onServicio={onServicio} onRecurso={vi.fn()} onIncidente={vi.fn()} />;

describe('Activos → Servicios', () => {
  beforeEach(() => { clearApiCache(); vi.clearAllMocks(); });

  it('lista con su puntaje y registra lo que falta con los datos puestos', async () => {
    api.get.mockImplementation(async (path: string) => (path === '/api/activos/productos' ? { items: [] }
      : { items: [servicio], suggested: [{ project: 'Pagos', cluster: null, namespace: null, resources: 4 }] }));
    api.post.mockResolvedValue({ ...servicio, slug: 'pagos' });
    const onServicio = vi.fn();
    const { user } = renderWithApp(pagina(undefined, onServicio));
    expect(await screen.findByRole('link', { name: 'Tienda' })).toHaveAttribute('href', '#/activos/servicios/tienda');
    expect(screen.getByText('50 % · 1 de 2')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Registrar Pagos' }));
    await user.click(screen.getByRole('button', { name: 'Guardar' }));
    expect(api.post).toHaveBeenCalledWith('/api/activos/servicios', expect.objectContaining({ name: 'Pagos', project: 'Pagos', owner: null }));
    expect(onServicio).toHaveBeenCalledWith('pagos');
  });

  it('la ficha dice qué falta y cómo arreglarlo, y un lector no edita', async () => {
    api.get.mockResolvedValue({ ...servicio, resources: [], incidents: [] });
    renderWithApp(pagina('tienda'), { role: 'lector' });
    expect(await screen.findByText('Escribe el runbook y agrega su URL.')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'https://github.com/x/tienda' })).toHaveAttribute('rel', 'noopener noreferrer');
    expect(screen.queryByRole('button', { name: 'Editar' })).not.toBeInTheDocument();
  });

  it('por producto: lo registrado y los microservicios descubiertos, que se registran con su producto y su equipo', async () => {
    api.get.mockImplementation(async (path: string) => (path === '/api/activos/productos' ? { items: [{
      name: 'pos', score: 50, owners: ['equipo-pagos', 'equipo-caja'],
      services: [{ slug: 'tienda', name: 'Tienda', owner: 'ana@x', score: 50, resources_total: 1 }],
      discovered: [{ name: 'caja', owner: 'equipo-caja', resources: 3, namespaces: ['aks-prod/pos'] }],
    }] } : { items: [servicio], suggested: [] }));
    api.post.mockResolvedValue({ ...servicio, slug: 'caja' });
    const { user } = renderWithApp(pagina(), { role: 'operador' });
    const tabla = await screen.findByRole('table', { name: 'Servicios de pos' });
    expect(tabla).toHaveTextContent('equipo-caja · descubierto en aks-prod/pos');
    expect(screen.getByText('Equipos: equipo-pagos, equipo-caja · madurez 50 %')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Registrar caja' }));
    await user.click(screen.getByRole('button', { name: 'Guardar' }));
    expect(api.post).toHaveBeenCalledWith('/api/activos/servicios', expect.objectContaining({ name: 'caja', product: 'pos', owner: 'equipo-caja' }));
  });
});
