import { useState } from 'react';
import { download, get, post, upload } from '../../lib/api';
import { useApi } from '../../lib/useApi';
import { useApp } from '../../state/hooks';
import { ErrorState, Loading, Modal, Notice } from '../../components/ui';

interface Pieza {
  id: number; service: string | null; kind: string; filename: string; size: number; sha256: string; retention_years: number;
  description: string | null; uploaded_by: string; uploaded_at: string; verified_at: string | null; verified_ok: boolean | null;
}
interface Entrada { id: number; at: string; actor: string; kind: string; text: string; evidence_id: number | null }
interface EstadoBoveda { immutable: boolean; account_configured: boolean; policies: Record<string, boolean | null> }

const TIPO_PIEZA: Record<string, string> = { adjunto: 'Adjunto', reporte: 'Reporte', plan: 'Plan aprobado', exportacion: 'Exportación' };
const TIPO_ENTRADA: Record<string, string> = {
  nota: 'Nota', decision: 'Decisión', comunicacion: 'Comunicación', evidencia: 'Evidencia', verificacion: 'Verificación',
};
const fecha = (iso: string) => new Date(iso).toLocaleString('es', { dateStyle: 'medium', timeStyle: 'short' });
const tamano = (b: number) => (b < 1024 ? `${b} B` : b < 1048576 ? `${(b / 1024).toFixed(0)} KB` : `${(b / 1048576).toFixed(1)} MB`);
const MAX = 25 * 1024 * 1024;

/** Bitácora y evidencia de un servicio (fase 10.3, plan 16). Nada se edita ni se borra: todo se agrega. */
export function Bitacora({ slug, nombre, salud, onCerrar }: { slug: string; nombre: string; salud: boolean; onCerrar: () => void }) {
  const { can, toast } = useApp();
  const q = `?servicio=${encodeURIComponent(slug)}`;
  const piezas = useApi<{ items: Pieza[] }>(`evidencia-${slug}`, () => get(`/api/operacion/evidencia${q}`));
  const entradas = useApi<{ items: Entrada[] }>(`bitacora-${slug}`, () => get(`/api/operacion/bitacora${q}`));
  const boveda = useApi<EstadoBoveda>('evidencia-estado', () => get('/api/operacion/evidencia/estado'));
  const [archivo, setArchivo] = useState<File | null>(null);
  const [tipo, setTipo] = useState('adjunto');
  const [descripcion, setDescripcion] = useState('');
  const [entrada, setEntrada] = useState({ kind: 'nota', text: '' });
  const [ocupado, setOcupado] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const recargar = () => { piezas.reload(); entradas.reload(); };
  const hacer = async (fn: () => Promise<unknown>, listo: string) => {
    setOcupado(true);
    setError(null);
    try {
      await fn();
      toast(listo);
      recargar();
      return true;
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
      return false;
    } finally {
      setOcupado(false);
    }
  };
  const subir = async () => {
    if (!archivo) return;
    const params = new URLSearchParams({ servicio: slug, tipo, nombre: archivo.name, ...(descripcion.trim() ? { descripcion: descripcion.trim() } : {}) });
    if (await hacer(() => upload(`/api/operacion/evidencia?${params}`, archivo), 'Evidencia guardada')) { setArchivo(null); setDescripcion(''); }
  };
  const anotar = async () => {
    if (await hacer(() => post('/api/operacion/bitacora', { service: slug, ...entrada }), 'Entrada agregada')) setEntrada({ ...entrada, text: '' });
  };
  const b = boveda.data;
  return (
    <Modal title={`Bitácora y evidencia · ${nombre}`} subtitle={`Retención ${salud ? '10 años (sector salud)' : '2 años'}. Nada se edita ni se borra: todo se agrega.`} onClose={onCerrar}>
      <div className="stack" style={{ gap: 16 }}>
        {b && !b.immutable && <Notice tone="warning">La bóveda no es inmutable: falta configurar EVIDENCE_ACCOUNT y los archivos quedan en el almacenamiento de la plataforma. Úsalo solo para desarrollo.</Notice>}
        {b?.immutable && Object.values(b.policies).some((p) => p !== true) && <Notice tone="warning">Uno de los contenedores de la bóveda no tiene política de inmutabilidad: revisa el despliegue (continuidad.tf).</Notice>}
        {error && <Notice tone="critical">{error}</Notice>}

        <section className="stack" style={{ gap: 8 }}>
          <div className="card-title">Evidencia</div>
          {can('operador') && (
            <div className="row" style={{ gap: 8, flexWrap: 'wrap', alignItems: 'end' }}>
              <label className="field">Archivo
                <input type="file" onChange={(e) => setArchivo(e.target.files?.[0] ?? null)} />
              </label>
              <label className="field">Tipo de evidencia
                <select className="input" value={tipo} onChange={(e) => setTipo(e.target.value)}>
                  {Object.entries(TIPO_PIEZA).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
                </select>
              </label>
              <label className="field" style={{ flex: 1, minWidth: 200 }}>Descripción
                <input className="input" maxLength={500} value={descripcion} onChange={(e) => setDescripcion(e.target.value)} />
              </label>
              <button className="btn btn-primary btn-sm" disabled={ocupado || !archivo || archivo.size > MAX} onClick={() => void subir()}>Subir</button>
              {archivo && archivo.size > MAX && <span className="hint">Supera 25 MB</span>}
            </div>
          )}
          {piezas.loading && !piezas.data ? <Loading /> : piezas.error && !piezas.data ? <ErrorState error={piezas.error} onRetry={piezas.reload} /> : (
            piezas.data?.items.length ? (
              <div className="table-wrap">
                <table className="table">
                  <thead><tr><th>Archivo</th><th>Tipo</th><th>SHA-256</th><th>Subido</th><th>Integridad</th><th /></tr></thead>
                  <tbody>
                    {piezas.data.items.map((p) => (
                      <tr key={p.id}>
                        <td>{p.filename}<span className="sub">{[tamano(p.size), `${p.retention_years} años`, p.description].filter(Boolean).join(' · ')}</span></td>
                        <td>{TIPO_PIEZA[p.kind] ?? p.kind}</td>
                        <td><span className="mono" title={p.sha256} style={{ fontSize: 12 }}>{p.sha256.slice(0, 12)}…</span></td>
                        <td style={{ whiteSpace: 'nowrap' }}>{fecha(p.uploaded_at)}<span className="sub">{p.uploaded_by}</span></td>
                        <td>
                          <span className="badge"><span className={`dot ${p.verified_ok === false ? 'dot-critical' : 'dot-good'}`} aria-hidden="true" />{p.verified_ok === false ? 'No coincide' : 'Coincide'}</span>
                          {p.verified_at && <span className="sub">{fecha(p.verified_at)}</span>}
                        </td>
                        <td>
                          <div className="row-actions">
                            <button className="btn btn-ghost btn-sm" aria-label={`Descargar ${p.filename}`} onClick={() => void download(`/api/operacion/evidencia/${p.id}/archivo`, undefined, p.filename)}>Descargar</button>
                            {can('operador') && <button className="btn btn-ghost btn-sm" disabled={ocupado} aria-label={`Verificar ${p.filename}`} onClick={() => void hacer(() => post(`/api/operacion/evidencia/${p.id}/verificar`, {}), 'Verificación registrada')}>Verificar</button>}
                          </div>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : <span className="secondary">Todavía no hay evidencia de este servicio.</span>
          )}
        </section>

        <section className="stack" style={{ gap: 8 }}>
          <div className="card-title">Bitácora</div>
          {can('operador') && (
            <div className="row" style={{ gap: 8, alignItems: 'end' }}>
              <label className="field">Tipo de entrada
                <select className="input" value={entrada.kind} onChange={(e) => setEntrada({ ...entrada, kind: e.target.value })}>
                  <option value="nota">Nota</option><option value="decision">Decisión</option><option value="comunicacion">Comunicación</option>
                </select>
              </label>
              <label className="field" style={{ flex: 1 }}>Entrada
                <input className="input" maxLength={4000} value={entrada.text} onChange={(e) => setEntrada({ ...entrada, text: e.target.value })} />
              </label>
              <button className="btn btn-sm" disabled={ocupado || !entrada.text.trim()} onClick={() => void anotar()}>Agregar</button>
            </div>
          )}
          {entradas.data?.items.length ? (
            <ul className="stack" style={{ gap: 8, listStyle: 'none', padding: 0, margin: 0 }}>
              {entradas.data.items.map((e) => (
                <li key={e.id}>
                  <div><span className="badge">{TIPO_ENTRADA[e.kind] ?? e.kind}</span> {e.text}</div>
                  <div className="secondary" style={{ fontSize: 12, marginTop: 2 }}>{fecha(e.at)} · {e.actor}</div>
                </li>
              ))}
            </ul>
          ) : !entradas.loading && <span className="secondary">La bitácora está vacía.</span>}
        </section>
      </div>
    </Modal>
  );
}
