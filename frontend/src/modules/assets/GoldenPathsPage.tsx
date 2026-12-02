import { useState } from 'react';
import { get, post } from '../../lib/api';
import { useApi } from '../../lib/useApi';
import { dateTime, money } from '../../lib/format';
import { Badge, Card, Empty, ErrorState, Loading, Notice, PageHeader, Section, StatusBadge } from '../../components/ui';

interface Solicitud {
  id: number; path: string; project: string; name: string; reason: string; status: 'creando' | 'abierto' | 'fusionado' | 'cerrado' | 'error';
  requested_by: string; created_at: string; repo: string; pr_number: number | null; pr_url: string | null; cost_usd: number; error: string | null;
  check_ok?: boolean | null; check_detail?: string | null;
}
interface Opciones {
  configured: boolean; paths: { id: string; label: string; description: string }[]; sizes_gb: number[]; items: Solicitud[];
  projects: { id: string; repo: string; base: string; environment: string; private: boolean; paths?: string[] }[];
}
interface Vista {
  file: string; code: string; guardrails: { label: string; ok: boolean; detail: string }[]; ok: boolean; cost_usd: number; repo: string; base: string; owner: string;
}

const ESTADO: Record<Solicitud['status'], string> = { creando: 'Creando', abierto: 'PR abierto', fusionado: 'Fusionado', cerrado: 'Cerrado sin fusionar', error: 'Falló' };
const mensaje = (e: unknown) => (e instanceof Error ? e.message : String(e));

function Formulario({ o, onPedido }: { o: Opciones; onPedido: (s: Solicitud) => void }) {
  const [path, setPath] = useState(o.paths[0].id);
  const [project, setProject] = useState(o.projects[0].id);
  const [name, setName] = useState('');
  const [gb, setGb] = useState(o.sizes_gb[0]);
  const [reason, setReason] = useState('');
  const [vista, setVista] = useState<Vista | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [ocupado, setOcupado] = useState(false);
  const p = o.projects.find((x) => x.id === project)!;
  // Cada proyecto ofrece lo que su configuración permite (el servicio necesita su entorno de Container Apps).
  const caminos = o.paths.filter((x) => !p.paths || p.paths.includes(x.id));
  const size = path === 'almacenamiento' ? gb : null;
  // Lo que se revisó deja de valer al cambiar cualquier dato del código.
  const cambiar = <T,>(set: (v: T) => void) => (v: T) => { set(v); setVista(null); setError(null); };

  const hacer = async (accion: () => Promise<void>) => {
    setOcupado(true);
    setError(null);
    try { await accion(); } catch (e) { setError(mensaje(e)); } finally { setOcupado(false); }
  };
  const revisar = () => hacer(async () => {
    const q = new URLSearchParams({ path, project, name, ...(size ? { size_gb: String(size) } : {}) });
    setVista(await get<Vista>(`/api/activos/golden-paths/vista?${q}`));
  });
  const pedir = () => hacer(async () => {
    const r = await post<Solicitud>('/api/activos/golden-paths', { path, project, name, size_gb: size, reason: reason.trim() });
    onPedido(r);
    if (r.error) { setError(r.error); return; }
    setVista(null);
    setName('');
    setReason('');
  });

  return (
    <Card title="Nueva solicitud" subtitle={`Se propone como PR en ${p.repo} (rama ${p.base}, entorno ${p.environment}). Lo revisa y aplica el proyecto.`}>
      <form className="stack" style={{ gap: 12 }} onSubmit={(e) => { e.preventDefault(); void (vista ? pedir() : revisar()); }}>
        <div className="grid grid-2" style={{ gap: 12 }}>
          <label className="field">Qué necesitas
            <select className="select" value={path} onChange={(e) => cambiar(setPath)(e.target.value)}>
              {caminos.map((x) => <option key={x.id} value={x.id}>{x.label}</option>)}
            </select>
            <span className="hint">{o.paths.find((x) => x.id === path)?.description}</span>
          </label>
          <label className="field">Proyecto
            <select className="select" value={project} onChange={(e) => {
              const otro = o.projects.find((x) => x.id === e.target.value);
              if (otro?.paths && !otro.paths.includes(path)) setPath(otro.paths[0]);
              cambiar(setProject)(e.target.value);
            }}>
              {o.projects.map((x) => <option key={x.id} value={x.id}>{x.id}</option>)}
            </select>
          </label>
          <label className="field">Nombre
            <input className="input" value={name} required pattern="[a-z][a-z0-9]{2,9}" maxLength={10} placeholder="pedidos" onChange={(e) => cambiar(setName)(e.target.value)} />
            <span className="hint">De 3 a 10 letras minúsculas o números; empieza por letra</span>
          </label>
          {path === 'almacenamiento' && (
            <label className="field">Tamaño esperado
              <select className="select" value={gb} onChange={(e) => cambiar(setGb)(Number(e.target.value))}>
                {o.sizes_gb.map((x) => <option key={x} value={x}>{x} GB</option>)}
              </select>
              <span className="hint">Solo para estimar el costo</span>
            </label>
          )}
        </div>
        <label className="field">Para qué
          <input className="input" value={reason} required minLength={5} maxLength={500} onChange={(e) => setReason(e.target.value)} />
          <span className="hint">Queda aquí y en la auditoría; no se publica en el PR</span>
        </label>
        {error && <Notice tone="critical">{error}</Notice>}
        {vista && (
          <div className="stack" style={{ gap: 12 }}>
            <div className="table-wrap">
              <table className="table">
                <thead><tr><th>Guardrail</th><th>Resultado</th><th /></tr></thead>
                <tbody>
                  {vista.guardrails.map((g) => (
                    <tr key={g.label}><td>{g.label}</td><td className="secondary">{g.detail}</td><td><StatusBadge ok={g.ok} okLabel="Cumple" badLabel="No cumple" /></td></tr>
                  ))}
                </tbody>
              </table>
            </div>
            <span className="secondary">{vista.file} · tag Owner: {vista.owner}</span>
            <pre className="console" style={{ height: 'auto', maxHeight: 480 }} tabIndex={0} aria-label="Terraform que se propondrá">{vista.code}</pre>
          </div>
        )}
        <div className="row-actions">
          {vista ? (
            <>
              <button className="btn btn-primary" disabled={ocupado || !vista.ok || !o.configured}>{ocupado ? 'Abriendo el PR…' : `Abrir el PR en ${p.repo}`}</button>
              <button type="button" className="btn btn-ghost" onClick={() => setVista(null)}>Cambiar</button>
            </>
          ) : <button className="btn btn-primary" disabled={ocupado}>Revisar</button>}
        </div>
      </form>
    </Card>
  );
}

/** Golden paths (fase 8.3): infraestructura pedida desde el panel y propuesta como PR en el repositorio del proyecto. */
export function GoldenPathsPage() {
  const { data, error, loading, reload } = useApi<Opciones>('golden-paths', () => get('/api/activos/golden-paths'));
  return (
    <>
      <PageHeader title="Pedir infraestructura" description="Elige qué necesitas y la plataforma propone el Terraform como PR en el repositorio de tu proyecto, con nombres, tags y seguridad ya resueltos." />
      {loading && <Loading />}
      {error && !data && <ErrorState error={error} onRetry={reload} />}
      {data && (
        <div className="stack" style={{ gap: 24 }}>
          {!data.configured && <Notice>Falta conectar la GitHub App: puedes revisar el Terraform, pero todavía no abrir el PR.</Notice>}
          {data.projects.length > 0 ? <Formulario o={data} onPedido={reload} /> : (
            <Card><Empty title="No tienes proyectos para pedir">Pide el equipo dueño del proyecto o quien gestiona activos, y el proyecto debe estar habilitado.</Empty></Card>
          )}
          <Section title="Solicitudes">
            <Card flush>
              {data.items.length === 0 ? <Empty>Todavía no hay solicitudes.</Empty> : (
                <div className="table-wrap">
                  <table className="table">
                    <thead><tr><th>#</th><th>Pedido</th><th>Proyecto</th><th>Quién y para qué</th><th className="num">USD/mes</th><th>Estado</th><th>PR</th></tr></thead>
                    <tbody>
                      {data.items.map((s) => (
                        <tr key={s.id}>
                          <td className="secondary">{s.id}</td>
                          <td>{data.paths.find((x) => x.id === s.path)?.label ?? s.path} <strong>{s.name}</strong></td>
                          <td>{s.project}</td>
                          <td><div>{s.requested_by}</div><div className="secondary">{s.reason} · {dateTime(s.created_at)}</div></td>
                          <td className="num">{money(s.cost_usd, 'USD')}</td>
                          <td><Badge>{ESTADO[s.status]}</Badge>{s.error && <div className="secondary">{s.error}</div>}</td>
                          <td>
                            {s.pr_url && <a href={s.pr_url} target="_blank" rel="noreferrer">#{s.pr_number}</a>}
                            {s.status === 'abierto' && s.check_ok != null && (
                              <div className="secondary" title={s.check_detail ?? undefined}>{s.check_ok ? 'Guardrails: cumple' : 'Guardrails: no cumple'}</div>
                            )}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </Card>
          </Section>
        </div>
      )}
    </>
  );
}
