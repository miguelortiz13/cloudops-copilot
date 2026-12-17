import { useState } from 'react';
import { del, get, post, put } from '../../lib/api';
import { useApi } from '../../lib/useApi';
import { useApp } from '../../state/hooks';
import { Bitacora } from './Bitacora';
import { leerCsv, tiempo } from './bia';
import { Card, Empty, ErrorState, Loading, Modal, Notice, PageHeader, StatTile } from '../../components/ui';

type Estado = 'sin_bia' | 'documentado' | 'probado';
interface Item {
  slug: string; name: string; owner: string | null; status: Estado; tier?: string; rto_minutes?: number; rpo_minutes?: number;
  mtpd_minutes?: number | null; health_sector?: boolean; depends_on?: string[]; bia_ref?: string | null; drp_ref?: string | null;
  reviewed_at?: string | null; review_overdue?: boolean; notes?: string[]; backup?: Respaldo | null;
}
interface RecursoRespaldo {
  resource_uid: string; name: string | null; type: string; protected: boolean | null; source: string | null; last_backup_at: string | null;
  last_status: string | null; rpo_real_minutes: number | null; meets_rpo: boolean | null; geo_redundant: boolean | null; issues: string[];
}
interface Respaldo { resources: RecursoRespaldo[]; data: number; protected: number; rpo_real_minutes: number | null; issues: number; checked_at: string | null }
interface Boveda { resource_uid: string; name: string | null; type: string; immutability?: string; soft_delete?: string }
interface Resumen { services: number; with_bia: number; without_bia: number; documented_only: number; tested: number; review_overdue: number; health_sector: number }
interface Datos { items: Item[]; summary: Resumen & { backup_issues?: number; unprotected?: number }; vaults?: Boveda[] }
interface Importacion { create: string[]; update: string[]; errors: { row: number; service: string | null; error: string }[]; applied: boolean }

const ESTADO: Record<Estado, { label: string; dot: string }> = {
  sin_bia: { label: 'Sin BIA', dot: 'dot-warning' },
  documentado: { label: 'Documentado, no probado', dot: 'dot-warning' },
  probado: { label: 'Probado con evidencia', dot: 'dot-good' },
};

const FUENTE: Record<string, string> = {
  azure_backup: 'Azure Backup', sql_pitr: 'Restauración a un punto (SQL)', cosmos_continuous: 'Cosmos DB continuo', cosmos_periodic: 'Cosmos DB periódico',
  flexible: 'Respaldo automático del servidor',
};
const PROBLEMA: Record<string, string> = { dr_sin_respaldo: 'Sin respaldo', dr_respaldo_viejo: 'Respaldo más viejo que el RPO', dr_sin_geo: 'Sin copia en otra región' };
const motivos = (v: Boveda) => [v.immutability === 'Disabled' && 'sin inmutabilidad',
  !['enabled', 'alwayson'].includes((v.soft_delete ?? '').toLowerCase()) && 'sin borrado suave'].filter(Boolean) as string[];
const tipoCorto = (t: string) => t.split('/').pop() ?? t;
const fecha = (iso: string | null) => (iso ? new Date(iso).toLocaleString('es', { dateStyle: 'medium', timeStyle: 'short' }) : '—');

function DetalleRespaldo({ item, onCerrar }: { item: Item; onCerrar: () => void }) {
  const b = item.backup!;
  return (
    <Modal title={`Respaldo de ${item.name}`} subtitle={`RPO objetivo ${tiempo(item.rpo_minutes)} (${item.tier}). Leído de Azure el ${fecha(b.checked_at)}.`} onClose={onCerrar}>
      <div className="table-wrap">
        <table className="table">
          <thead><tr><th>Recurso</th><th>Protección</th><th>Último respaldo</th><th className="num">RPO real</th><th>Otra región</th><th>Problemas</th></tr></thead>
          <tbody>
            {b.resources.map((r) => (
              <tr key={r.resource_uid}>
                <td>{r.name}<span className="sub">{tipoCorto(r.type)}</span></td>
                <td>{r.protected ? FUENTE[r.source ?? ''] ?? r.source : <span className="badge"><span className="dot dot-critical" aria-hidden="true" />Sin respaldo</span>}</td>
                <td style={{ whiteSpace: 'nowrap' }}>{r.source === 'azure_backup' ? fecha(r.last_backup_at) : r.protected ? 'Continuo' : '—'}{r.last_status && r.last_status !== 'Completed' && <span className="sub">{r.last_status}</span>}</td>
                <td className="num" style={{ whiteSpace: 'nowrap' }}>{tiempo(r.rpo_real_minutes)}{r.meets_rpo === false && <span className="sub">supera el objetivo</span>}</td>
                <td>{r.geo_redundant == null ? '—' : r.geo_redundant ? 'Sí' : 'No'}</td>
                <td>{r.issues.length ? r.issues.map((i) => PROBLEMA[i] ?? i).join(' · ') : <span className="secondary">Ninguno</span>}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Modal>
  );
}

const EJEMPLO = 'Servicio;Proyecto;Nivel;RTO;RPO;MTPD;Salud;Depende de;Ref BIA;Ref DRP;Revisado\nPagos;pagos;N1;1h;15m;4h;no;Base de clientes;BIA §3.1;DRP §5.2;2026-11-30';

function Editar({ item, onListo, onCerrar }: { item: Item; onListo: () => void; onCerrar: () => void }) {
  const [f, setF] = useState({
    tier: item.tier ?? 'N2', rto: item.rto_minutes != null ? String(item.rto_minutes) : '', rpo: item.rpo_minutes != null ? String(item.rpo_minutes) : '',
    mtpd: item.mtpd_minutes != null ? String(item.mtpd_minutes) : '', health_sector: !!item.health_sector, depends_on: (item.depends_on ?? []).join(', '),
    bia_ref: item.bia_ref ?? '', drp_ref: item.drp_ref ?? '', reviewed_at: item.reviewed_at ?? '',
  });
  const [error, setError] = useState<string | null>(null);
  const [enviando, setEnviando] = useState(false);
  const texto = (k: 'rto' | 'rpo' | 'mtpd' | 'bia_ref' | 'drp_ref' | 'depends_on', label: string, hint?: string) => (
    <label className="field">{label}
      <input className="input" value={f[k]} onChange={(e) => setF({ ...f, [k]: e.target.value })} />
      {hint && <span className="hint">{hint}</span>}
    </label>
  );
  const guardar = async () => {
    setEnviando(true);
    setError(null);
    try {
      await put(`/api/operacion/continuidad/${item.slug}`, {
        ...f, mtpd: f.mtpd.trim() || null, reviewed_at: f.reviewed_at || null, bia_ref: f.bia_ref.trim() || null, drp_ref: f.drp_ref.trim() || null,
        depends_on: f.depends_on.split(',').map((d) => d.trim()).filter(Boolean),
      });
      onListo();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setEnviando(false);
    }
  };
  return (
    <Modal title={`BIA de ${item.name}`} subtitle="Los valores salen del BIA de la empresa: anota la sección para poder rastrearlos." onClose={onCerrar}
      footer={<div className="row-actions">
        <button className="btn btn-primary btn-sm" onClick={() => void guardar()} disabled={enviando || !f.rto.trim() || !f.rpo.trim()}>Guardar</button>
        <button className="btn btn-sm" onClick={onCerrar}>Cancelar</button>
      </div>}>
      <div className="stack" style={{ gap: 12 }}>
        <div className="grid grid-2" style={{ gap: 12 }}>
          <label className="field">Nivel
            <select className="input" value={f.tier} onChange={(e) => setF({ ...f, tier: e.target.value })}>
              <option value="N1">N1 · crítico</option><option value="N2">N2 · importante</option><option value="N3">N3 · estándar</option>
            </select>
          </label>
          <label className="field">Revisión del BIA
            <input className="input" type="date" value={f.reviewed_at} onChange={(e) => setF({ ...f, reviewed_at: e.target.value })} />
            <span className="hint">Se pide al menos una vez al año</span>
          </label>
          {texto('rto', 'RTO', 'Minutos, o 30m, 4h, 1d')}
          {texto('rpo', 'RPO', 'Pérdida de datos tolerable; 0 si no se tolera')}
          {texto('mtpd', 'MTPD (opcional)', 'Tiempo máximo tolerable de interrupción')}
          {texto('depends_on', 'Depende de', 'Servicios del catálogo, separados por coma')}
          {texto('bia_ref', 'Referencia en el BIA', 'Ej.: BIA 2026, §3.1')}
          {texto('drp_ref', 'Procedimiento en el DRP', 'Sección o URL')}
        </div>
        <label className="row" style={{ gap: 8 }}>
          <input type="checkbox" checked={f.health_sector} onChange={(e) => setF({ ...f, health_sector: e.target.checked })} />
          Sector salud: su evidencia se guarda 10 años (2 por defecto)
        </label>
        {error && <Notice tone="critical">{error}</Notice>}
      </div>
    </Modal>
  );
}

function Importar({ onListo, onCerrar }: { onListo: () => void; onCerrar: () => void }) {
  const [texto, setTexto] = useState('');
  const [vista, setVista] = useState<Importacion | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [enviando, setEnviando] = useState(false);
  const filas = leerCsv(texto);
  const enviar = async (aplicar: boolean) => {
    setEnviando(true);
    setError(null);
    try {
      const r = await post<Importacion>('/api/operacion/continuidad/importar', { rows: filas, apply: aplicar });
      if (r.applied) onListo(); else setVista(r);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setEnviando(false);
    }
  };
  return (
    <Modal title="Importar el BIA" subtitle="Una fila por servicio. Exporta la tabla del BIA a CSV o pégala aquí. Los servicios nuevos necesitan su proyecto (tag Project)." onClose={onCerrar}
      footer={<div className="row-actions">
        <button className="btn btn-sm" onClick={() => void enviar(false)} disabled={enviando || filas.length === 0}>Vista previa</button>
        <button className="btn btn-primary btn-sm" onClick={() => void enviar(true)} disabled={enviando || !vista || vista.errors.length > 0}>Importar {filas.length} servicios</button>
        <button className="btn btn-sm" onClick={onCerrar}>Cancelar</button>
      </div>}>
      <div className="stack" style={{ gap: 12 }}>
        <label className="field">Archivo CSV
          <input type="file" accept=".csv,text/csv" onChange={(e) => { void e.target.files?.[0]?.text().then((t) => { setTexto(t); setVista(null); }); }} />
        </label>
        <label className="field">O pega la tabla
          <textarea className="input mono" rows={6} value={texto} placeholder={EJEMPLO} onChange={(e) => { setTexto(e.target.value); setVista(null); }} />
          <span className="hint">Columnas: Servicio, Proyecto, Nivel, RTO, RPO, MTPD, Salud, Depende de, Ref BIA, Ref DRP, Revisado, Dueño. Separadas por coma o punto y coma.</span>
        </label>
        {vista && (vista.errors.length > 0 ? (
          <Notice tone="critical">
            Nada se importa mientras haya errores:
            <ul>{vista.errors.map((e) => <li key={e.row}>Fila {e.row}{e.service ? ` (${e.service})` : ''}: {e.error}</li>)}</ul>
          </Notice>
        ) : (
          <Notice>Se crearán {vista.create.length} servicios{vista.create.length ? ` (${vista.create.join(', ')})` : ''} y se actualizará el BIA de {vista.update.length}.</Notice>
        ))}
        {error && <Notice tone="critical">{error}</Notice>}
      </div>
    </Modal>
  );
}

/**
 * Operación → Continuidad (fase 10.1, plan 16): el BIA de la empresa cargado por servicio y la brecha entre lo documentado
 * y lo demostrado. El respaldo verificado (10.2) y las pruebas de restauración (10.4) completan las columnas vacías.
 */
export function ContinuityPage() {
  const { can, toast } = useApp();
  const { data, error, loading, reload } = useApi<Datos>('operacion-continuidad', () => get('/api/operacion/continuidad'));
  const [editando, setEditando] = useState<Item | null>(null);
  const [importando, setImportando] = useState(false);
  const [quitando, setQuitando] = useState<string | null>(null);
  const [viendo, setViendo] = useState<Item | null>(null);
  const [bitacora, setBitacora] = useState<Item | null>(null);
  const quitar = async (slug: string) => {
    try {
      await del(`/api/operacion/continuidad/${slug}`);
      toast('BIA quitado');
      reload();
    } catch (e) {
      toast(`No se pudo quitar: ${e instanceof Error ? e.message : String(e)}`);
    } finally {
      setQuitando(null);
    }
  };
  const r = data?.summary;
  return (
    <>
      <PageHeader title="Continuidad" description="Cada servicio con los objetivos de su análisis de impacto al negocio (BIA) y cuánto de eso está demostrado. Un plan que nunca se probó no cuenta como recuperación."
        actions={can('operador') ? <button className="btn btn-primary btn-sm" onClick={() => setImportando(true)}>Importar BIA</button> : undefined} />
      {loading && !data ? <Loading /> : error && !data ? <ErrorState error={error} onRetry={reload} /> : data && r && (
        <div className="stack" style={{ gap: 16 }}>
          <div className="grid grid-4">
            <StatTile label="Servicios con BIA" value={`${r.with_bia} de ${r.services}`} meta={r.without_bia ? `${r.without_bia} sin BIA` : 'Todos'} />
            <StatTile label="Documentado, no probado" value={r.documented_only} meta="Objetivo sin evidencia" />
            <StatTile label="Probado con evidencia" value={r.tested} meta="Llega con las pruebas (10.4)" />
            <StatTile label="Recursos sin respaldo" value={r.unprotected ?? 0} meta={`${r.backup_issues ?? 0} problemas de respaldo en servicios con BIA`} />
          </div>
          {(data.vaults ?? []).some((v) => motivos(v).length > 0) && (
            <Notice tone="warning">
              Bóvedas sin protección contra borrado: {(data.vaults ?? []).filter((v) => motivos(v).length > 0).map((v) => `${v.name} (${motivos(v).join(', ')})`).join(' · ')}.
              Un atacante con acceso podría borrar los respaldos.
            </Notice>
          )}
          {data.items.length === 0 ? <Card><Empty title="El catálogo está vacío">Registra los servicios en Activos → Servicios o importa el BIA: crea los que falten.</Empty></Card> : (
            <Card flush>
              <div className="table-wrap">
                <table className="table">
                  <thead><tr><th>Servicio</th><th>Nivel</th><th className="num">RTO</th><th className="num">RPO</th><th className="num">MTPD</th><th>Respaldo</th><th>Última prueba</th><th>Estado</th><th /></tr></thead>
                  <tbody>
                    {data.items.map((i) => (
                      <tr key={i.slug}>
                        <td>
                          <a href={`#/activos/servicios/${i.slug}`}>{i.name}</a>
                          <span className="sub">{[i.owner, i.bia_ref, i.health_sector ? 'Sector salud · 10 años' : null].filter(Boolean).join(' · ') || '—'}</span>
                          {i.notes?.map((n) => <span key={n} className="sub">{n}</span>)}
                        </td>
                        <td>{i.tier ?? '—'}</td>
                        <td className="num" style={{ whiteSpace: 'nowrap' }}>{tiempo(i.rto_minutes)}</td>
                        <td className="num" style={{ whiteSpace: 'nowrap' }}>{tiempo(i.rpo_minutes)}</td>
                        <td className="num" style={{ whiteSpace: 'nowrap' }}>{tiempo(i.mtpd_minutes)}</td>
                        <td style={{ whiteSpace: 'nowrap' }}>{i.status === 'sin_bia' ? '—' : !i.backup ? <span className="secondary">Sin verificar</span> : (
                          <button className="btn btn-ghost btn-sm" aria-label={`Respaldo de ${i.name}`} onClick={() => setViendo(i)}>
                            <span className={`dot ${i.backup.issues ? 'dot-warning' : 'dot-good'}`} aria-hidden="true" />{i.backup.protected} de {i.backup.data} protegidos
                          </button>
                        )}{i.backup?.issues ? <span className="sub">{i.backup.issues} {i.backup.issues === 1 ? 'problema' : 'problemas'}</span> : null}</td>
                        <td className="secondary">{i.status === 'sin_bia' ? '—' : 'Nunca'}</td>
                        <td>
                          <span className="badge"><span className={`dot ${ESTADO[i.status].dot}`} aria-hidden="true" />{ESTADO[i.status].label}</span>
                          {i.review_overdue && <span className="sub">BIA sin revisión reciente</span>}
                        </td>
                        <td>{(
                          <div className="row-actions">
                            <button className="btn btn-ghost btn-sm" aria-label={`Bitácora de ${i.name}`} onClick={() => setBitacora(i)}>Bitácora</button>
                            {can('operador') && <button className="btn btn-ghost btn-sm" aria-label={`${i.status === 'sin_bia' ? 'Cargar' : 'Editar'} el BIA de ${i.name}`} onClick={() => setEditando(i)}>{i.status === 'sin_bia' ? 'Cargar BIA' : 'Editar'}</button>}
                            {can('operador') && i.status !== 'sin_bia' && (quitando === i.slug
                              ? <button className="btn btn-sm" onClick={() => void quitar(i.slug)}>Confirmar</button>
                              : <button className="btn btn-ghost btn-sm" aria-label={`Quitar el BIA de ${i.name}`} onClick={() => setQuitando(i.slug)}>Quitar…</button>)}
                          </div>
                        )}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </Card>
          )}
        </div>
      )}
      {editando && <Editar item={editando} onCerrar={() => setEditando(null)} onListo={() => { setEditando(null); toast('BIA guardado'); reload(); }} />}
      {bitacora && <Bitacora slug={bitacora.slug} nombre={bitacora.name} salud={!!bitacora.health_sector} onCerrar={() => setBitacora(null)} />}
      {viendo && <DetalleRespaldo item={viendo} onCerrar={() => setViendo(null)} />}
      {importando && <Importar onCerrar={() => setImportando(false)} onListo={() => { setImportando(false); toast('BIA importado'); reload(); }} />}
    </>
  );
}
