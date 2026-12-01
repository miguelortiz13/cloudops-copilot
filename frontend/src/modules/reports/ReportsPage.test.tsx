import { screen } from '@testing-library/react';
import { expect, it, vi } from 'vitest';
import { renderWithApp } from '../../test/render';
import { ReportsPage } from './ReportsPage';

const download = vi.hoisted(() => vi.fn<(path: string, body: unknown, filename: string) => Promise<void>>());
vi.mock('../../lib/api', async (original) => ({
  ...(await original<typeof import('../../lib/api')>()),
  download,
  get: (path: string) => Promise.resolve(path === '/api/inventory/snapshots'
    ? [{ filename: 'snap 1.xlsx', size: 2048, created_at: '2026-11-30 06:00:00' }] : { configured: false }),
}));
vi.mock('./InventoryReport', () => ({ InventoryReport: () => null }));

it('el Excel maestro y los snapshots se bajan con la sesión y un fallo se avisa', async () => {
  download.mockResolvedValueOnce().mockRejectedValueOnce(new Error('HTTP 404'));
  const { user, app } = renderWithApp(<ReportsPage onSync={() => undefined} />);
  await user.click(await screen.findByRole('button', { name: 'Descargar snap 1.xlsx' }));
  expect(download).toHaveBeenLastCalledWith('/api/inventory/download/snap%201.xlsx', undefined, 'snap 1.xlsx');
  await user.click(screen.getByRole('button', { name: 'Descargar' }));
  expect(download).toHaveBeenLastCalledWith('/api/inventory/download/Azure_IaC_Inventario.xlsx', undefined, 'Azure_IaC_Inventario.xlsx');
  await vi.waitFor(() => expect(app.toast).toHaveBeenCalledWith('No se pudo descargar Azure_IaC_Inventario.xlsx: HTTP 404'));
});
