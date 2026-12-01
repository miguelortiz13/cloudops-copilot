/** Reporte mensual por bloques (fase 5 del plan 10). */

export const BLOQUES = [
  { id: 'costos', label: 'Costos', seccion: 'costos/gasto' }, { id: 'seguridad', label: 'Seguridad', seccion: 'riesgo/hallazgos' },
  { id: 'inventario', label: 'Inventario', seccion: 'activos/inventario' }, { id: 'incidentes', label: 'Incidentes', seccion: 'operacion/incidentes' },
  { id: 'plataforma', label: 'Plataforma', seccion: 'plataforma/reportes' },
];

/** La URL del PDF con los bloques elegidos (todos = sin filtro) y la narración de la IA. */
export function monthlyUrl(month: string, bloques: string[], narrar: boolean): string {
  const q = new URLSearchParams({ month });
  if (bloques.length < BLOQUES.length) q.set('bloques', bloques.join(','));
  if (narrar) q.set('narrar', 'true');
  return `/api/reports/monthly?${q}`;
}
