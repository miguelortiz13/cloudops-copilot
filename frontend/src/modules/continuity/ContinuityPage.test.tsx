import { fireEvent, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { clearApiCache } from '../../lib/useApi';
import { renderWithApp } from '../../test/render';

const api = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn(), put: vi.fn(), del: vi.fn() }));
vi.mock('../../lib/api', () => api);

const { ContinuityPage } = await import('./ContinuityPage');
const { leerCsv, tiempo } = await import('./bia');

const DATOS = {
  summary: { services: 2, with_bia: 1, without_bia: 1, documented_only: 1, tested: 0, review_overdue: 0, health_sector: 1 },
  items: [
    { slug: 'pagos', name: 'Pagos', owner: 'pagos@x', status: 'documentado', tier: 'N1', rto_minutes: 60, rpo_minutes: 0, mtpd_minutes: 1440, health_sector: true, depends_on: [], bia_ref: 'BIA §3.1', review_overdue: false, notes: ['Depende de Base, que recupera en 4 h: no alcanza su RTO de 1 h.'] },
    { slug: 'intranet', name: 'Intranet', owner: null, status: 'sin_bia' },
  ],
};

describe('Operación → Continuidad', () => {
  beforeEach(() => { clearApiCache(); vi.clearAllMocks(); });

  it('lee el CSV de Excel en español, con comillas', () => {
    expect(leerCsv('\uFEFFServicio;RTO;Depende de\nPagos;1h;"Base; Portal"\n\n')).toEqual([{ Servicio: 'Pagos', RTO: '1h', 'Depende de': 'Base; Portal' }]);
    expect(leerCsv('Servicio,RTO\n"Tienda ""web""",4h')).toEqual([{ Servicio: 'Tienda "web"', RTO: '4h' }]);
    expect(leerCsv('Servicio;RTO')).toEqual([]);
    expect([tiempo(60), tiempo(90), tiempo(1440), tiempo(0), tiempo(null)]).toEqual(['1 h', '90 min', '1 d', '0', '—']);
  });

  it('muestra la brecha: lo documentado, lo que falta y lo que no se ha probado', async () => {
    api.get.mockResolvedValue(DATOS);
    renderWithApp(<ContinuityPage />);
    expect(await screen.findByText('1 de 2')).toBeInTheDocument();
    expect(screen.getByText('Documentado, no probado', { selector: '.badge' })).toBeInTheDocument();
    expect(screen.getByText('Sin BIA', { selector: '.badge' })).toBeInTheDocument();
    expect(screen.getByText(/no alcanza su RTO de 1 h/)).toBeInTheDocument();
    expect(screen.getByText(/Sector salud · 10 años/)).toBeInTheDocument();
    expect(screen.getByText('Nunca')).toBeInTheDocument();
  });

  it('muestra la postura de respaldo de un servicio y las bóvedas sin protección', async () => {
    const backup = { data: 2, protected: 1, issues: 2, rpo_real_minutes: 1800, checked_at: '2026-10-10T06:00:00Z', resources: [
      { resource_uid: 'a', name: 'vm-pagos', type: 'microsoft.compute/virtualmachines', protected: false, source: null, last_backup_at: null, last_status: null, rpo_real_minutes: null, meets_rpo: null, geo_redundant: null, issues: ['dr_sin_respaldo'] },
      { resource_uid: 'b', name: 'vm-batch', type: 'microsoft.compute/virtualmachines', protected: true, source: 'azure_backup', last_backup_at: '2026-10-09T09:00:00Z', last_status: 'Failed', rpo_real_minutes: 1800, meets_rpo: false, geo_redundant: null, issues: ['dr_respaldo_viejo'] }] };
    api.get.mockResolvedValue({ ...DATOS, items: [{ ...DATOS.items[0], backup }, DATOS.items[1]],
      vaults: [{ resource_uid: 'v', name: 'rsv-prod', type: 'x', immutability: 'Disabled', soft_delete: 'Enabled' }] });
    renderWithApp(<ContinuityPage />);
    expect(await screen.findByText(/rsv-prod \(sin inmutabilidad\)/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Respaldo de Pagos' }));
    expect(screen.getByText('Sin respaldo', { selector: '.badge' })).toBeInTheDocument();
    expect(screen.getByText('Respaldo más viejo que el RPO')).toBeInTheDocument();
    expect(screen.getByText('supera el objetivo')).toBeInTheDocument();
    expect(screen.getByText('Failed')).toBeInTheDocument();
  });

  it('importa con vista previa y no deja importar con errores', async () => {
    api.get.mockResolvedValue(DATOS);
    api.post.mockResolvedValueOnce({ create: [], update: ['pagos'], errors: [{ row: 3, service: 'Nuevo', error: 'No está en el catálogo: agrega su proyecto' }], applied: false });
    renderWithApp(<ContinuityPage />);
    fireEvent.click(await screen.findByRole('button', { name: 'Importar BIA' }));
    fireEvent.change(screen.getByLabelText(/O pega la tabla/), { target: { value: 'Servicio;Nivel;RTO;RPO\nPagos;N1;1h;0\nNuevo;N3;1d;1d' } });
    fireEvent.click(screen.getByRole('button', { name: 'Vista previa' }));
    expect(await screen.findByText(/Fila 3 \(Nuevo\): No está en el catálogo/)).toBeInTheDocument();
    expect(api.post).toHaveBeenCalledWith('/api/operacion/continuidad/importar', { rows: [
      { Servicio: 'Pagos', Nivel: 'N1', RTO: '1h', RPO: '0' }, { Servicio: 'Nuevo', Nivel: 'N3', RTO: '1d', RPO: '1d' }], apply: false });
    expect(screen.getByRole('button', { name: 'Importar 2 servicios' })).toBeDisabled();
  });

  it('carga el BIA de un servicio que no lo tiene', async () => {
    api.get.mockResolvedValue(DATOS);
    api.put.mockResolvedValue({});
    renderWithApp(<ContinuityPage />);
    fireEvent.click(await screen.findByRole('button', { name: 'Cargar el BIA de Intranet' }));
    fireEvent.change(screen.getByLabelText(/^RTO/), { target: { value: '4h' } });
    fireEvent.change(screen.getByLabelText(/^RPO/), { target: { value: '1h' } });
    fireEvent.change(screen.getByLabelText(/^Depende de/), { target: { value: 'pagos, ' } });
    fireEvent.click(screen.getByRole('button', { name: 'Guardar' }));
    await vi.waitFor(() => expect(api.put).toHaveBeenCalledWith('/api/operacion/continuidad/intranet', expect.objectContaining({
      tier: 'N2', rto: '4h', rpo: '1h', mtpd: null, depends_on: ['pagos'], health_sector: false })));
  });
});
