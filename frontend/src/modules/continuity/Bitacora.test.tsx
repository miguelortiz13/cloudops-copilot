import { fireEvent, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { clearApiCache } from '../../lib/useApi';
import { renderWithApp } from '../../test/render';

const api = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn(), upload: vi.fn(), download: vi.fn() }));
vi.mock('../../lib/api', () => api);

const { Bitacora } = await import('./Bitacora');

const RESPUESTAS: Record<string, unknown> = {
  '/api/operacion/evidencia?servicio=pagos': { items: [
    { id: 7, service: 'pagos', kind: 'reporte', filename: 'prueba-q4.pdf', size: 2048, sha256: 'a'.repeat(64), retention_years: 2, description: 'Prueba trimestral',
      uploaded_by: 'ana@x', uploaded_at: '2026-12-01T10:00:00Z', verified_at: '2026-12-02T10:00:00Z', verified_ok: false }] },
  '/api/operacion/bitacora?servicio=pagos': { items: [
    { id: 2, at: '2026-12-02T10:00:00Z', actor: 'luis@x', kind: 'verificacion', text: 'Verificó prueba-q4.pdf: EL HASH NO COINCIDE', evidence_id: 7 }] },
  '/api/operacion/evidencia/estado': { immutable: false, account_configured: false, policies: { 'evidencia-2a': false } },
};

describe('Continuidad → Bitácora y evidencia', () => {
  beforeEach(() => {
    clearApiCache();
    vi.clearAllMocks();
    api.get.mockImplementation((ruta: string) => Promise.resolve(RESPUESTAS[ruta]));
  });

  it('muestra la integridad de cada pieza y avisa si la bóveda no es inmutable', async () => {
    renderWithApp(<Bitacora slug="pagos" nombre="Pagos" salud={false} onCerrar={() => {}} />);
    expect(await screen.findByText('prueba-q4.pdf')).toBeInTheDocument();
    expect(screen.getByText('No coincide')).toBeInTheDocument();
    expect(screen.getByText(/EL HASH NO COINCIDE/)).toBeInTheDocument();
    expect(await screen.findByText(/La bóveda no es inmutable/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Descargar prueba-q4.pdf' }));
    expect(api.download).toHaveBeenCalledWith('/api/operacion/evidencia/7/archivo', undefined, 'prueba-q4.pdf');
  });

  it('sube el archivo con sus datos en la consulta y agrega entradas', async () => {
    api.upload.mockResolvedValue({});
    api.post.mockResolvedValue({});
    renderWithApp(<Bitacora slug="pagos" nombre="Pagos" salud onCerrar={() => {}} />);
    await screen.findByText('prueba-q4.pdf');
    const archivo = new File(['%PDF'], 'acta de prueba.pdf', { type: 'application/pdf' });
    fireEvent.change(screen.getByLabelText('Archivo'), { target: { files: [archivo] } });
    fireEvent.change(screen.getByLabelText('Tipo de evidencia'), { target: { value: 'plan' } });
    fireEvent.click(screen.getByRole('button', { name: 'Subir' }));
    await vi.waitFor(() => expect(api.upload).toHaveBeenCalledWith(
      '/api/operacion/evidencia?servicio=pagos&tipo=plan&nombre=acta+de+prueba.pdf', archivo));
    fireEvent.change(screen.getByLabelText('Entrada'), { target: { value: 'Cliente informado por correo' } });
    fireEvent.click(screen.getByRole('button', { name: 'Agregar' }));
    await vi.waitFor(() => expect(api.post).toHaveBeenCalledWith('/api/operacion/bitacora', { service: 'pagos', kind: 'nota', text: 'Cliente informado por correo' }));
    expect(screen.getByText(/10 años \(sector salud\)/)).toBeInTheDocument();
  });
});
