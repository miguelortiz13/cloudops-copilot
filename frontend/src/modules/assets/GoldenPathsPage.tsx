import { useState, type ReactNode } from 'react';
import { get, post } from '../../lib/api';
import { useApi } from '../../lib/useApi';
import { dateTime, money } from '../../lib/format';
import { useApp } from '../../state/hooks';
import { Badge, Card, Empty, ErrorState, Loading, Notice, PageHeader, Section, StatusBadge } from '../../components/ui';

type Estado = 'en_revision' | 'cambios_pedidos' | 'aprobada' | 'rechazada' | 'cancelada' | 'creando' | 'abierto' | 'fusionado' | 'cerrado' | 'error';
interface Evento { at: string; actor: string; event: string; from: string | null; to: string | null; comment: string | null }
interface Solicitud {
  id: number; kind?: 'complemento' | 'especial'; path: string; project: string; name: string; size_gb?: number | null; reason: string; status: Estado;
  requested_by: string; created_at: string; repo: string; pr_number: number | null; pr_url: string | null; cost_usd: number; error: string | null;
  check_ok?: boolean | null; check_detail?: string | null; decided_by?: string | null; auto_approved?: boolean;
  tier?: string | null; connection?: string | null; resources?: Recurso[]; usage?: Uso;
  label?: string; events?: Evento[]; can?: { decide: boolean; retry: boolean; resubmit: boolean; cancel: boolean; comment: boolean };
}
interface Recurso { tipo: string; detalle: string }
interface Uso { salidas: string[]; variables: Record<string, string>; ejemplos: Record<string, string> }
interface Opciones {
  configured: boolean; paths: { id: string; label: string; description: string }[]; sizes_gb: number[]; items: Solicitud[];
  projects: { id: string; repo: string; base: string; environment: string; private: boolean; paths?: string[]; tiers?: string[]; services?: string[] }[];
  tiers: Record<string, Record<string, { label: string; usd?: number; usd_gb?: number; puntos: string[] }>>;
  policy: { auto_max_usd: number; max_usd: number; l_reason_min: number; max_open: number };
}
interface Vista {
  file: string; code: string; guardrails: { label: string; ok: boolean; detail: string }[]; ok: boolean; cost_usd: number; repo: string; base: string; owner: string;
  tier: string; resources: Recurso[]; usage: Uso; approval: { auto: boolean; detail: string };
}

const ESTADO: Record<Estado, string> = {
  en_revision: 'En revisión', cambios_pedidos: 'Cambios pedidos', aprobada: 'Aprobada', rechazada: 'Rechazada', cancelada: 'Cancelada',
  creando: 'Abriendo el PR', abierto: 'PR abierto', fusionado: 'Fusionado', cerrado: 'Cerrado sin fusionar', error: 'Falló el PR',
};
const ATENCION: Estado[] = ['en_revision', 'cambios_pedidos', 'error'];
const EVENTO: Record<string, string> = {
  creada: 'Pidió', aprobada: 'Aprobó', rechazada: 'Rechazó', cambios_pedidos: 'Pidió cambios', reenviada: 'Reenvió con cambios',
  comentario: 'Comentó', cancelada: 'Canceló', pr_abierto: 'Abrió el PR', error: 'No se pudo abrir el PR', reintento: 'Reintentó',
};
const mensaje = (e: unknown) => (e instanceof Error ? e.message : String(e));

type Nivel = { label: string; usd?: number; usd_gb?: number; puntos: string[] };
const PASOS = ['Qué necesitas', 'Dónde y cómo', 'Para qué', 'Revisión'];
const NOMBRE = /^[a-z][a-z0-9]{2,9}$/;
const costoDe = (n: Nivel, gb: number) => (n.usd_gb != null ? n.usd_gb * gb : n.usd ?? 0);

/** Qué se crea y cómo usarlo desde el código: en la revisión y en el detalle de la solicitud. */
function Uso({ resources, usage }: { resources?: Recurso[]; usage?: Uso }) {
  const [lenguaje, setLenguaje] = useState<string | null>(null);
  if (!resources && !usage) return null;
  const ejemplos = usage ? Object.entries(usage.ejemplos) : [];
  const actual = ejemplos.find(([k]) => k === lenguaje) ?? ejemplos[0];
  return (
    <div className="grid grid-2" style={{ gap: 16 }}>
      {resources && (
        <div>
          <h4 style={{ margin: '0 0 8px' }}>Qué se crea</h4>
          <ul style={{ margin: 0, paddingLeft: 18 }}>{resources.map((r, i) => <li key={i}><strong>{r.tipo}</strong> <span className="secondary">· {r.detalle}</span></li>)}</ul>
        </div>
      )}
      {usage && actual && (
        <div>
          <h4 style={{ margin: '0 0 8px' }}>Cómo usarlo</h4>
          <div className="secondary" style={{ fontSize: 13 }}>
            Sin claves: la app entra con su identidad administrada. Variables: {Object.entries(usage.variables).map(([k, v]) => <code key={k} style={{ marginRight: 8 }}>{k} ← {v}</code>)}
          </div>
          <div className="row-actions" role="group" aria-label="Lenguaje" style={{ margin: '8px 0' }}>
            {ejemplos.map(([k]) => <button key={k} type="button" className={`btn btn-sm ${k === actual[0] ? 'btn-primary' : ''}`} aria-pressed={k === actual[0]} onClick={() => setLenguaje(k)}>{k}</button>)}
          </div>
          <pre className="console" style={{ height: 'auto' }} tabIndex={0} aria-label={`Ejemplo en ${actual[0]}`}>{actual[1]}</pre>
        </div>
      )}
    </div>
  );
}

/** Asistente: qué necesitas → dónde y cómo (nivel, conexión) → para qué → revisión con costo, aprobación y guía de uso. */
function Formulario({ o, onPedido }: { o: Opciones; onPedido: (s: Solicitud) => void }) {
  const [paso, setPaso] = useState(0);
  const [path, setPath] = useState(o.paths[0].id);
  const [project, setProject] = useState(o.projects[0].id);
  const [name, setName] = useState('');
  const [gb, setGb] = useState(o.sizes_gb[0]);
  const [tier, setTier] = useState('S');
  const [connection, setConnection] = useState('');
  const [reason, setReason] = useState('');
  const [vista, setVista] = useState<Vista | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [ocupado, setOcupado] = useState(false);
  const p = o.projects.find((x) => x.id === project)!;
  const caminos = o.paths.filter((x) => !p.paths || p.paths.includes(x.id));
  const niveles = Object.entries(o.tiers[path] ?? {});
  const permitido = (k: string) => path === 'secretos' || (p.tiers ?? ['S', 'M', 'L']).includes(k);
  const size = path === 'almacenamiento' ? gb : null;
  const conectable = path !== 'servicio' && (p.services ?? []).length > 0;
  // Validación en vivo de cada paso: el botón Siguiente no avanza con datos que el servidor rechazaría.
  const errNombre = name && !NOMBRE.test(name) ? 'De 3 a 10 letras minúsculas o números; empieza por letra.' : null;
  const minMotivo = tier === 'L' ? o.policy.l_reason_min : 5;
  const errMotivo = reason && reason.trim().length < minMotivo
    ? (tier === 'L' ? `El nivel L se justifica: al menos ${minMotivo} caracteres (llevas ${reason.trim().length}).` : 'Al menos 5 caracteres.') : null;
  const listo = [true, NOMBRE.test(name) && permitido(tier), reason.trim().length >= minMotivo, !!vista?.ok && o.configured];
  const nivel = o.tiers[path]?.[tier];

  const elegirCamino = (id: string) => { setPath(id); setTier('S'); setConnection(''); setVista(null); };
  const hacer = async (accion: () => Promise<void>) => {
    setOcupado(true);
    setError(null);
    try { await accion(); } catch (e) { setError(mensaje(e)); } finally { setOcupado(false); }
  };
  const revisar = () => hacer(async () => {
    const q = new URLSearchParams({ path, project, name, tier, ...(size ? { size_gb: String(size) } : {}), ...(connection ? { connection } : {}) });
    setVista(await get<Vista>(`/api/activos/golden-paths/vista?${q}`));
    setPaso(3);
  });
  const pedir = () => hacer(async () => {
    onPedido(await post<Solicitud>('/api/activos/golden-paths', { path, project, name, size_gb: size, tier, connection: connection || null, reason: reason.trim() }));
    setVista(null); setName(''); setReason(''); setPaso(0);
  });
  const siguiente = () => (paso === 2 ? void revisar() : paso === 3 ? void pedir() : setPaso(paso + 1));

  return (
    <Card title="Del catálogo" subtitle={`Se propone como PR en ${p.repo} (rama ${p.base}, entorno ${p.environment}) con nombres, tags y seguridad resueltos; lo aplica el proyecto.`}>
      <form className="stack" style={{ gap: 16 }} onSubmit={(e) => { e.preventDefault(); if (listo[paso]) siguiente(); }}>
        <ol className="pasos" aria-label="Pasos">
          {PASOS.map((t, i) => <li key={t} aria-current={i === paso ? 'step' : undefined}>{i + 1}. {t}</li>)}
        </ol>

        {paso === 0 && (
          <div className="opciones" role="group" aria-label="Qué necesitas">
            {caminos.map((x) => {
              const ns = Object.values(o.tiers[x.id] ?? {});
              const desde = Math.min(...ns.map((n) => costoDe(n, o.sizes_gb[0])));
              return (
                <button key={x.id} type="button" className="opcion" aria-pressed={path === x.id} onClick={() => elegirCamino(x.id)}>
                  <strong>{x.label}</strong>
                  <span className="secondary" style={{ fontSize: 13 }}>{x.description}</span>
                  <span style={{ fontSize: 13 }}>Desde {money(desde, 'USD')}/mes · {ns.length > 1 ? `${ns.length} niveles` : 'un nivel'}</span>
                </button>
              );
            })}
          </div>
        )}

        {paso === 1 && (
          <>
            <div className="grid grid-2" style={{ gap: 12 }}>
              <label className="field">Proyecto
                <select className="select" value={project} onChange={(e) => {
                  const otro = o.projects.find((x) => x.id === e.target.value)!;
                  if (otro.paths && !otro.paths.includes(path)) elegirCamino(otro.paths[0]);
                  setProject(otro.id); setConnection(''); setVista(null);
                  if (!(otro.tiers ?? ['S']).includes(tier)) setTier('S');
                }}>
                  {o.projects.map((x) => <option key={x.id} value={x.id}>{x.id} · {x.environment}</option>)}
                </select>
                <span className="hint">El entorno decide los niveles: {(p.tiers ?? ['S', 'M', 'L']).join(', ')}</span>
              </label>
              <label className="field">Nombre
                <input className="input" value={name} required maxLength={10} placeholder="pedidos" aria-invalid={!!errNombre}
                       onChange={(e) => { setName(e.target.value.toLowerCase()); setVista(null); }} />
                {errNombre ? <span className="field-error">{errNombre}</span> : <span className="hint">De 3 a 10 letras minúsculas o números; va en el nombre de cada recurso</span>}
              </label>
              {path === 'almacenamiento' && (
                <label className="field">Tamaño esperado
                  <select className="select" value={gb} onChange={(e) => { setGb(Number(e.target.value)); setVista(null); }}>
                    {o.sizes_gb.map((x) => <option key={x} value={x}>{x} GB</option>)}
                  </select>
                  <span className="hint">Solo para estimar el costo; no es un límite</span>
                </label>
              )}
              {conectable && (
                <label className="field">Lo usa el servicio
                  <select className="select" value={connection} onChange={(e) => { setConnection(e.target.value); setVista(null); }}>
                    <option value="">Ninguno: crea una identidad nueva</option>
                    {(p.services ?? []).map((x) => <option key={x} value={x}>{x}</option>)}
                  </select>
                  <span className="hint">Su identidad recibe el acceso en el mismo PR</span>
                </label>
              )}
            </div>
            {niveles.length > 1 && (
              <div className="opciones" role="group" aria-label="Nivel">
                {niveles.map(([k, n]) => (
                  <button key={k} type="button" className="opcion" aria-pressed={tier === k} disabled={!permitido(k)}
                          onClick={() => { setTier(k); setVista(null); }} title={permitido(k) ? undefined : `No disponible en ${p.environment}`}>
                    <strong>{n.label}</strong>
                    <span>{money(costoDe(n, gb), 'USD')}/mes{n.usd_gb != null ? ` con ${gb} GB` : ''}</span>
                    <ul>{n.puntos.map((x) => <li key={x}>{x}</li>)}</ul>
                    {!permitido(k) && <span className="secondary" style={{ fontSize: 12 }}>No disponible en {p.environment}</span>}
                  </button>
                ))}
              </div>
            )}
          </>
        )}

        {paso === 2 && (
          <label className="field">Para qué lo necesitas
            <textarea className="input" rows={3} value={reason} required maxLength={500} aria-invalid={!!errMotivo} onChange={(e) => setReason(e.target.value)}
                      placeholder="Qué guarda o atiende, quién lo usa y desde cuándo" />
            {errMotivo ? <span className="field-error">{errMotivo}</span>
              : <span className="hint">{tier === 'L' ? `Nivel L: explica por qué no alcanza el M (mínimo ${minMotivo} caracteres). ` : ''}Lo lee quien aprueba; queda en la auditoría, no en el PR</span>}
          </label>
        )}

        {paso === 3 && vista && (
          <div className="stack" style={{ gap: 16 }}>
            <Notice tone={!vista.ok ? 'critical' : undefined}>
              {vista.ok ? <><strong>{money(vista.cost_usd, 'USD')}/mes</strong> · {nivel?.label} · {vista.approval.detail}.</> : 'Hay algo que corregir antes de enviar: mira la tabla de controles.'}
            </Notice>
            <Uso resources={vista.resources} usage={vista.usage} />
            <div className="table-wrap">
              <table className="table">
                <thead><tr><th>Control</th><th>Resultado</th><th /></tr></thead>
                <tbody>
                  {vista.guardrails.map((g) => (
                    <tr key={g.label}><td>{g.label}</td><td className="secondary">{g.detail}</td><td><StatusBadge ok={g.ok} okLabel="Cumple" badLabel="No cumple" /></td></tr>
                  ))}
                </tbody>
              </table>
            </div>
            <details>
              <summary>Ver el Terraform ({vista.file} · tag Owner: {vista.owner})</summary>
              <pre className="console" style={{ height: 'auto', maxHeight: 480 }} tabIndex={0} aria-label="Terraform que se propondrá">{vista.code}</pre>
            </details>
          </div>
        )}

        {error && <Notice tone="critical">{error}</Notice>}
        {paso === 3 && !o.configured && <Notice>Falta conectar la GitHub App: puedes revisar, pero todavía no enviar.</Notice>}
        <div className="row-actions">
          {paso > 0 && <button type="button" className="btn btn-ghost" onClick={() => setPaso(paso - 1)}>Atrás</button>}
          <button className="btn btn-primary" disabled={ocupado || !listo[paso]}>
            {ocupado ? (paso === 3 ? 'Enviando…' : 'Revisando…') : paso === 2 ? 'Revisar' : paso === 3 ? 'Enviar la solicitud' : 'Siguiente'}
          </button>
        </div>
      </form>
    </Card>
  );
}


/** Algo fuera del catálogo (fase 9.1): texto libre con su costo; plataforma lo agrega al catálogo o lo aprueba como excepción. */
function Especial({ o, onPedido }: { o: Opciones; onPedido: (s: Solicitud) => void }) {
  const [project, setProject] = useState(o.projects[0].id);
  const [name, setName] = useState('');
  const [cost, setCost] = useState('');
  const [reason, setReason] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [ocupado, setOcupado] = useState(false);
  const enviar = async () => {
    setOcupado(true);
    setError(null);
    try {
      onPedido(await post<Solicitud>('/api/activos/golden-paths', { kind: 'especial', project, name, cost_usd: Number(cost), reason: reason.trim() }));
    } catch (e) { setError(mensaje(e)); } finally { setOcupado(false); }
  };
  return (
    <Card title="Fuera del catálogo" subtitle="Describe qué necesitas y para qué. Plataforma lo agrega al catálogo o lo aprueba como excepción; siempre lo revisa.">
      <form className="stack" style={{ gap: 12 }} onSubmit={(e) => { e.preventDefault(); void enviar(); }}>
        <div className="grid grid-2" style={{ gap: 12 }}>
          <label className="field">Proyecto
            <select className="select" value={project} onChange={(e) => setProject(e.target.value)}>
              {o.projects.map((x) => <option key={x.id} value={x.id}>{x.id}</option>)}
            </select>
          </label>
          <label className="field">Nombre corto
            <input className="input" value={name} required pattern="[a-z][a-z0-9\-]{2,29}" maxLength={30} placeholder="redis-cache" onChange={(e) => setName(e.target.value)} />
          </label>
          <label className="field">Costo mensual estimado (USD)
            <input className="input" type="number" min={0} max={1000} step="0.01" required value={cost} onChange={(e) => setCost(e.target.value)} />
          </label>
        </div>
        <label className="field">Qué necesitas y para qué
          <textarea className="input" rows={4} value={reason} required minLength={5} maxLength={500} onChange={(e) => setReason(e.target.value)} />
        </label>
        {error && <Notice tone="critical">{error}</Notice>}
        <div className="row-actions"><button className="btn btn-primary" disabled={ocupado}>{ocupado ? 'Enviando…' : 'Enviar la solicitud'}</button></div>
      </form>
    </Card>
  );
}

function Linea({ e }: { e: Evento }) {
  return (
    <li className="stack" style={{ gap: 2, paddingBottom: 12, borderBottom: '1px solid var(--border)' }}>
      <span><strong>{e.actor}</strong> · {EVENTO[e.event] ?? e.event}{e.to && e.event !== 'comentario' ? ` → ${ESTADO[e.to as Estado] ?? e.to}` : ''}</span>
      <span className="secondary" style={{ fontSize: 12 }}>{dateTime(e.at)}</span>
      {e.comment && <span style={{ whiteSpace: 'pre-wrap' }}>{e.comment}</span>}
    </li>
  );
}

/** Una solicitud: datos, acciones según quién mira, y la línea de tiempo con los comentarios. */
function Detalle({ id, onVolver }: { id: number; onVolver: () => void }) {
  const { toast } = useApp();
  const { data: s, error, loading, reload } = useApi<Solicitud>(`solicitud-${id}`, () => get(`/api/activos/golden-paths/${id}`));
  const [comentario, setComentario] = useState('');
  const [nombre, setNombre] = useState<string | null>(null);
  const [ocupado, setOcupado] = useState(false);
  const [fallo, setFallo] = useState<string | null>(null);
  const hacer = async (accion: string, body: Record<string, unknown> = {}) => {
    setOcupado(true);
    setFallo(null);
    try {
      await post(`/api/activos/golden-paths/${id}/${accion}`, { comment: comentario.trim() || null, ...body });
      setComentario('');
      toast(`Solicitud #${id}: hecho`);
      reload();
    } catch (e) { setFallo(mensaje(e)); } finally { setOcupado(false); }
  };
  if (loading && !s) return <Loading />;
  if (error && !s) return <ErrorState error={error} onRetry={reload} />;
  if (!s) return null;
  const dato = (k: string, v: ReactNode) => <div><div className="secondary" style={{ fontSize: 12 }}>{k}</div><div>{v}</div></div>;
  return (
    <div className="stack" style={{ gap: 24 }}>
      <div><button className="btn btn-ghost btn-sm" onClick={onVolver}>← Todas las solicitudes</button></div>
      <Card title={`#${s.id} · ${s.label ?? s.name}`} subtitle={s.reason}
            actions={<Badge tone={ATENCION.includes(s.status) ? 'accent' : undefined}>{ESTADO[s.status]}</Badge>}>
        <div className="grid grid-4" style={{ gap: 12 }}>
          {dato('Proyecto', `${s.project} · ${s.repo}`)}
          {dato('Pidió', s.requested_by)}
          {dato('Costo estimado', `${money(s.cost_usd, 'USD')} / mes`)}
          {dato('Decidió', s.decided_by ? `${s.decided_by}${s.auto_approved ? ' (automática)' : ''}` : '—')}
          {s.pr_url && dato('PR', <a href={s.pr_url} target="_blank" rel="noreferrer">#{s.pr_number}</a>)}
          {s.check_ok != null && dato('Guardrails en el PR', <span title={s.check_detail ?? undefined}>{s.check_ok ? 'Cumple' : 'No cumple'}</span>)}
          {s.size_gb != null && dato('Tamaño', `${s.size_gb} GB`)}
          {s.tier && dato('Nivel', s.tier)}
          {s.connection && dato('Lo usa', s.connection)}
          {s.error && dato('Error', s.error)}
        </div>
      </Card>
      {s.can && (s.can.decide || s.can.retry || s.can.resubmit || s.can.cancel || s.can.comment) && (
        <Card title={s.can.decide ? 'Tu decisión' : s.can.resubmit ? 'Corregir y reenviar' : 'Comentar'}>
          <div className="stack" style={{ gap: 12 }}>
            {s.can.resubmit && (
              <label className="field">Nombre
                <input className="input" value={nombre ?? s.name} maxLength={30} onChange={(e) => setNombre(e.target.value)} />
              </label>
            )}
            <label className="field">Comentario
              <textarea className="input" rows={3} maxLength={2000} value={comentario} placeholder={s.can.decide ? 'Obligatorio para rechazar o pedir cambios' : ''}
                        onChange={(e) => setComentario(e.target.value)} />
            </label>
            {fallo && <Notice tone="critical">{fallo}</Notice>}
            <div className="row-actions">
              {s.can.decide && (
                <>
                  <button className="btn btn-primary" disabled={ocupado} onClick={() => void hacer('aprobar')}>Aprobar</button>
                  <button className="btn" disabled={ocupado} onClick={() => void hacer('cambios')}>Pedir cambios</button>
                  <button className="btn btn-ghost" disabled={ocupado} onClick={() => void hacer('rechazar')}>Rechazar</button>
                </>
              )}
              {s.can.retry && <button className="btn btn-primary" disabled={ocupado} onClick={() => void hacer('reintentar')}>Reintentar el PR</button>}
              {s.can.resubmit && <button className="btn btn-primary" disabled={ocupado} onClick={() => void hacer('reenviar', nombre && nombre !== s.name ? { name: nombre } : {})}>Reenviar</button>}
              {s.can.comment && <button className="btn" disabled={ocupado || !comentario.trim()} onClick={() => void hacer('comentar')}>Comentar</button>}
              {s.can.cancel && <button className="btn btn-ghost" disabled={ocupado} onClick={() => void hacer('cancelar')}>Cancelar la solicitud</button>}
            </div>
          </div>
        </Card>
      )}
      {(s.resources || s.usage) && (
        <Section title={s.status === 'fusionado' ? 'Cómo usarlo' : 'Qué se crea y cómo usarlo'}>
          <Card>
            {s.status !== 'fusionado' && <p className="secondary" style={{ marginTop: 0 }}>Existe cuando el proyecto fusione el PR y su pipeline lo aplique; las salidas de Terraform dan los valores.</p>}
            <Uso resources={s.resources} usage={s.usage} />
          </Card>
        </Section>
      )}
      <Section title="Línea de tiempo">
        <Card>
          <ol className="stack" style={{ gap: 12, listStyle: 'none', margin: 0, padding: 0 }} aria-label="Línea de tiempo">
            {(s.events ?? []).map((e, i) => <Linea key={i} e={e} />)}
          </ol>
        </Card>
      </Section>
    </div>
  );
}

/**
 * Solicitudes de infraestructura (fases 8.3 y 9.1): se piden del catálogo o fuera de él, las revisa el administrador
 * (aprueba, rechaza o pide cambios, con comentario) y lo aprobado del catálogo se propone como PR en el repositorio del proyecto.
 */
export function GoldenPathsPage({ id, onSolicitud }: { id?: string; onSolicitud?: (id: number | null) => void }) {
  const { data, error, loading, reload } = useApi<Opciones>('golden-paths', () => get('/api/activos/golden-paths'));
  const [modo, setModo] = useState<'catalogo' | 'especial'>('catalogo');
  const [filtro, setFiltro] = useState<'atencion' | 'todas'>('todas');
  const abrir = (n: number | null) => { onSolicitud?.(n); if (n === null) reload(); };
  if (id && Number(id) > 0) {
    return (
      <>
        <PageHeader title="Pedir infraestructura" description="Cada solicitud guarda quién la pidió, quién decidió, con qué comentario y qué PR abrió." />
        <Detalle key={id} id={Number(id)} onVolver={() => abrir(null)} />
      </>
    );
  }
  const items = (data?.items ?? []).filter((s) => filtro === 'todas' || ATENCION.includes(s.status));
  const pedido = (s: Solicitud) => { reload(); abrir(s.id); };
  return (
    <>
      <PageHeader title="Pedir infraestructura" description="Pide algo del catálogo o fuera de él. Lo revisa plataforma y, al aprobarse, se propone como PR en el repositorio de tu proyecto con nombres, tags y seguridad ya resueltos." />
      {loading && <Loading />}
      {error && !data && <ErrorState error={error} onRetry={reload} />}
      {data && (
        <div className="stack" style={{ gap: 24 }}>
          {!data.configured && <Notice>Falta conectar la GitHub App: puedes revisar el Terraform, pero todavía no abrir el PR.</Notice>}
          {data.projects.length > 0 ? (
            <>
              <div className="row-actions" role="group" aria-label="Qué pedir">
                <button className={`btn btn-sm ${modo === 'catalogo' ? 'btn-primary' : ''}`} aria-pressed={modo === 'catalogo'} onClick={() => setModo('catalogo')}>Del catálogo</button>
                <button className={`btn btn-sm ${modo === 'especial' ? 'btn-primary' : ''}`} aria-pressed={modo === 'especial'} onClick={() => setModo('especial')}>Fuera del catálogo</button>
              </div>
              {modo === 'catalogo' ? <Formulario o={data} onPedido={pedido} /> : <Especial o={data} onPedido={pedido} />}
            </>
          ) : (
            <Card><Empty title="No tienes proyectos para pedir">Pide el equipo dueño del proyecto o quien gestiona activos, y el proyecto debe estar habilitado.</Empty></Card>
          )}
          <Section title="Solicitudes" actions={
            <div className="row-actions" role="group" aria-label="Filtro">
              <button className={`btn btn-sm ${filtro === 'atencion' ? 'btn-primary' : ''}`} aria-pressed={filtro === 'atencion'} onClick={() => setFiltro('atencion')}>Por atender</button>
              <button className={`btn btn-sm ${filtro === 'todas' ? 'btn-primary' : ''}`} aria-pressed={filtro === 'todas'} onClick={() => setFiltro('todas')}>Todas</button>
            </div>
          }>
            <Card flush>
              {items.length === 0 ? <Empty>{filtro === 'todas' ? 'Todavía no hay solicitudes.' : 'Nada por atender.'}</Empty> : (
                <div className="table-wrap">
                  <table className="table">
                    <thead><tr><th>#</th><th>Pedido</th><th>Proyecto</th><th>Quién y para qué</th><th className="num">USD/mes</th><th>Estado</th><th>PR</th></tr></thead>
                    <tbody>
                      {items.map((s) => (
                        <tr key={s.id}>
                          <td><button className="btn btn-ghost btn-sm" onClick={() => abrir(s.id)} aria-label={`Abrir la solicitud ${s.id}`}>#{s.id}</button></td>
                          <td>{s.kind === 'especial' ? 'Especial' : data.paths.find((x) => x.id === s.path)?.label ?? s.path} <strong>{s.name}</strong></td>
                          <td>{s.project}</td>
                          <td><div>{s.requested_by}</div><div className="secondary">{s.reason} · {dateTime(s.created_at)}</div></td>
                          <td className="num">{money(s.cost_usd, 'USD')}</td>
                          <td><Badge tone={ATENCION.includes(s.status) ? 'accent' : undefined}>{ESTADO[s.status] ?? s.status}</Badge>{s.error && <div className="secondary">{s.error}</div>}</td>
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
