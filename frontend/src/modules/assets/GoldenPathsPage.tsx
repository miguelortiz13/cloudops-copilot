import { useState, type ReactNode } from 'react';
import { get, post } from '../../lib/api';
import { useApi } from '../../lib/useApi';
import { dateTime, money } from '../../lib/format';
import { useApp } from '../../state/hooks';
import { Badge, Card, Empty, ErrorState, Loading, Notice, PageHeader, Section, StatusBadge } from '../../components/ui';

type Estado = 'en_revision' | 'cambios_pedidos' | 'aprobada' | 'rechazada' | 'cancelada' | 'creando' | 'abierto' | 'fusionado' | 'cerrado' | 'error'
  | 'activo' | 'incompleta' | 'retirado';
type Kind = 'complemento' | 'especial' | 'stack' | 'cambio' | 'baja';
interface Manifiesto { tier: string; apps: string[]; sql: boolean; storage: { containers: string[]; queues: string[] } | null; jobs: Record<string, string>; expires_on?: string }
interface Evento { at: string; actor: string; event: string; from: string | null; to: string | null; comment: string | null }
interface Solicitud {
  id: number; kind?: Kind; path: string; project: string; name: string; size_gb?: number | null; reason: string; status: Estado;
  requested_by: string; created_at: string; repo: string; pr_number: number | null; pr_url: string | null; cost_usd: number; error: string | null;
  check_ok?: boolean | null; check_detail?: string | null; decided_by?: string | null; auto_approved?: boolean;
  tier?: string | null; connection?: string | null; resources?: Recurso[]; usage?: Uso;
  label?: string; events?: Evento[];
  can?: { decide: boolean; retry: boolean; resubmit: boolean; cancel: boolean; comment: boolean; change?: boolean; remove?: boolean; link?: boolean };
  manifest?: Manifiesto | null; parent_id?: number | null; expires_on?: string | null; file_path?: string | null; verified_at?: string | null;
  real_cost_usd?: number | null; diff?: string[]; cost_delta?: number; parent?: { id: number; name: string; status: Estado; cost_usd: number } | null;
}
interface Recurso { tipo: string; detalle: string }
interface Uso { salidas: string[]; variables: Record<string, string>; ejemplos: Record<string, string> }
interface Opciones {
  configured: boolean; paths: { id: string; label: string; description: string }[]; sizes_gb: number[]; items: Solicitud[];
  projects: { id: string; repo: string; base: string; environment: string; private: boolean; paths?: string[]; tiers?: string[]; services?: string[] }[];
  tiers: Record<string, Record<string, { label: string; usd?: number; usd_gb?: number; puntos: string[] }>>;
  policy: { auto_max_usd: number; max_usd: number; l_reason_min: number; max_open: number };
  stacks?: { types: { id: string; label: string; description: string }[]; max_ephemeral_days: number };
}
interface Vista {
  file: string; code: string; guardrails: { label: string; ok: boolean; detail: string }[]; ok: boolean; cost_usd: number; repo: string; base: string; owner: string;
  tier: string; resources: Recurso[]; usage: Uso; approval: { auto: boolean; detail: string }; diff?: string[]; cost_delta?: number;
}

const ESTADO: Record<Estado, string> = {
  en_revision: 'En revisión', cambios_pedidos: 'Cambios pedidos', aprobada: 'Aprobada', rechazada: 'Rechazada', cancelada: 'Cancelada',
  creando: 'Abriendo el PR', abierto: 'PR abierto', fusionado: 'Fusionado', cerrado: 'Cerrado sin fusionar', error: 'Falló el PR',
  activo: 'Activo', incompleta: 'Incompleto', retirado: 'Retirado',
};
const ATENCION: Estado[] = ['en_revision', 'cambios_pedidos', 'error', 'incompleta'];
const EVENTO: Record<string, string> = {
  creada: 'Pidió', aprobada: 'Aprobó', rechazada: 'Rechazó', cambios_pedidos: 'Pidió cambios', reenviada: 'Reenvió con cambios',
  comentario: 'Comentó', cancelada: 'Canceló', pr_abierto: 'Abrió el PR', error: 'No se pudo abrir el PR', reintento: 'Reintentó',
  verificada: 'Verificó en el inventario', incompleta: 'No encontró sus recursos', costo_real: 'Midió el costo real',
  cambio_aplicado: 'Aplicó un cambio', retirado: 'Retiró el stack', excepcion_vencida: 'Venció la excepción', pr_vinculado: 'Vinculó el PR',
};
const lista = (t: string) => [...new Set(t.split(/[\s,]+/).map((x) => x.trim()).filter(Boolean))];
const KIND: Record<Kind, string> = { complemento: '', especial: 'Especial', stack: 'Stack', cambio: 'Cambio de stack', baja: 'Baja de stack' };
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

/**
 * Un servicio completo (fase 9.3): tipo de stack, tier y su manifiesto (apps, base, storage, colas, jobs, efímero).
 * Con `base` es un cambio sobre ese stack: muestra el diff del manifiesto y del costo antes de enviar.
 */
export function StackForm({ o, onPedido, base }: { o: Opciones; onPedido: (s: Solicitud) => void; base?: Solicitud }) {
  const tipos = o.stacks?.types ?? [];
  const m0 = base?.manifest;
  const [path, setPath] = useState(base?.path ?? tipos[0]?.id ?? 'web-api');
  const [project, setProject] = useState(base?.project ?? o.projects[0].id);
  const [name, setName] = useState(base?.name ?? '');
  const [tier, setTier] = useState(m0?.tier ?? 'S');
  const [apps, setApps] = useState((m0?.apps ?? ['api']).join(', '));
  const [sql, setSql] = useState(m0?.sql ?? false);
  const [containers, setContainers] = useState((m0?.storage?.containers ?? []).join(', '));
  const [queues, setQueues] = useState((m0?.storage?.queues ?? []).join(', '));
  const [jobs, setJobs] = useState(Object.entries(m0?.jobs ?? {}).map(([k, v]) => `${k} ${v}`).join('\n'));
  const [dias, setDias] = useState(m0?.expires_on ? '' : '0');
  const [reason, setReason] = useState('');
  const [vista, setVista] = useState<Vista | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [ocupado, setOcupado] = useState(false);
  const p = o.projects.find((x) => x.id === project) ?? o.projects[0];
  const efimeroPosible = ['dev', 'lab'].includes(p.environment) && tier === 'S';
  const worker = path === 'worker';
  const manifiesto = (): Manifiesto => {
    const vence = efimeroPosible && Number(dias) > 0 ? new Date(Date.now() + Number(dias) * 86400000).toISOString().slice(0, 10) : m0?.expires_on;
    const st = containers.trim() || queues.trim() ? { containers: lista(containers), queues: lista(queues) } : null;
    const js = Object.fromEntries(jobs.split('\n').map((l) => l.trim()).filter(Boolean).map((l) => [l.split(/\s+/)[0], l.split(/\s+/).slice(1).join(' ')]));
    return { tier, apps: worker ? [] : lista(apps), sql, storage: st, jobs: js, ...(vence ? { expires_on: vence } : {}) };
  };
  const cambiar = <T,>(f: (v: T) => void) => (v: T) => { f(v); setVista(null); };
  const hacer = async (accion: () => Promise<void>) => {
    setOcupado(true);
    setError(null);
    try { await accion(); } catch (e) { setError(mensaje(e)); } finally { setOcupado(false); }
  };
  const revisar = () => hacer(async () => {
    setVista(await post<Vista>('/api/activos/golden-paths/vista-stack', { path, project, name, manifest: manifiesto(), parent_id: base?.id ?? null }));
  });
  const pedir = () => hacer(async () => {
    onPedido(await post<Solicitud>('/api/activos/golden-paths', base
      ? { kind: 'cambio', project, name, parent_id: base.id, manifest: manifiesto(), reason: reason.trim() }
      : { kind: 'stack', path, project, name, manifest: manifiesto(), reason: reason.trim() }));
  });
  const listo = NOMBRE.test(name) && reason.trim().length >= (tier === 'L' ? o.policy.l_reason_min : 5);
  return (
    <Card title={base ? `Cambio en el stack ${base.name}` : 'Servicio completo (stack)'}
          subtitle={base ? 'Ajusta el manifiesto: quien aprueba ve el diff y el costo nuevo; el PR reemplaza el archivo del stack.'
            : `Todo lo que un servicio necesita en un PR en ${p.repo}: identidad, Key Vault, logs, presupuesto y lo que elijas.`}>
      <form className="stack" style={{ gap: 16 }} onSubmit={(e) => { e.preventDefault(); if (vista?.ok) void pedir(); else void revisar(); }}>
        {!base && (
          <div className="opciones" role="group" aria-label="Tipo de stack">
            {tipos.map((t) => (
              <button key={t.id} type="button" className="opcion" aria-pressed={path === t.id} onClick={() => cambiar(setPath)(t.id)}>
                <strong>{t.label}</strong><span className="secondary" style={{ fontSize: 13 }}>{t.description}</span>
              </button>
            ))}
          </div>
        )}
        <div className="grid grid-2" style={{ gap: 12 }}>
          {!base && (
            <label className="field">Proyecto
              <select className="select" value={project} onChange={(e) => { cambiar(setProject)(e.target.value); setTier('S'); }}>
                {o.projects.map((x) => <option key={x.id} value={x.id}>{x.id} · {x.environment}</option>)}
              </select>
            </label>
          )}
          {!base && (
            <label className="field">Nombre del stack
              <input className="input" value={name} required maxLength={10} placeholder="pagos" onChange={(e) => cambiar(setName)(e.target.value.toLowerCase())} />
              <span className="hint">De 3 a 10 letras minúsculas o números; es la tag Service y entra al catálogo de servicios</span>
            </label>
          )}
          <label className="field">Tier
            <select className="select" value={tier} onChange={(e) => cambiar(setTier)(e.target.value)}>
              {(p.tiers ?? ['S', 'M', 'L']).map((t) => <option key={t} value={t}>{t}</option>)}
            </select>
            <span className="hint">S: escala a cero, base que se pausa. M: réplicas mínimas y respaldo zonal. L: alta disponibilidad.</span>
          </label>
          {!worker && (
            <label className="field">Apps (Container Apps)
              <input className="input" value={apps} onChange={(e) => cambiar(setApps)(e.target.value)} placeholder="api, web" />
              <span className="hint">De 1 a 5, separadas por coma</span>
            </label>
          )}
          <label className="field">Contenedores de blobs
            <input className="input" value={containers} onChange={(e) => cambiar(setContainers)(e.target.value)} placeholder="recibos" />
          </label>
          <label className="field">Colas
            <input className="input" value={queues} onChange={(e) => cambiar(setQueues)(e.target.value)} placeholder="cobros" />
            <span className="hint">Storage Queue: la identidad del stack envía y lee sin claves</span>
          </label>
          {path !== 'web-completa' && (
            <label className="field">Jobs programados
              <textarea className="input" rows={2} value={jobs} onChange={(e) => cambiar(setJobs)(e.target.value)} placeholder={'cierre 0 3 * * *'} />
              <span className="hint">Uno por línea: nombre y cron de cinco campos (UTC)</span>
            </label>
          )}
          <label className="field"><span><input type="checkbox" checked={sql} onChange={(e) => cambiar(setSql)(e.target.checked)} /> Base Azure SQL</span>
            <span className="hint">Serverless, solo Entra ID: la identidad del stack es su administradora</span>
          </label>
          {efimeroPosible && !base && (
            <label className="field">Ambiente efímero
              <select className="select" value={dias} onChange={(e) => cambiar(setDias)(e.target.value)}>
                <option value="0">No: queda hasta que se dé de baja</option>
                {[3, 7, o.stacks?.max_ephemeral_days ?? 14].map((d) => <option key={d} value={d}>Vence en {d} días y se da de baja solo</option>)}
              </select>
            </label>
          )}
        </div>
        <label className="field">Para qué lo necesitas
          <textarea className="input" rows={2} value={reason} required maxLength={500} onChange={(e) => setReason(e.target.value)} />
          {tier === 'L' && <span className="hint">Tier L: explica por qué no alcanza el M (mínimo {o.policy.l_reason_min} caracteres)</span>}
        </label>
        {vista && (
          <div className="stack" style={{ gap: 12 }}>
            <Notice tone={!vista.ok ? 'critical' : undefined}>
              {vista.ok ? <><strong>{money(vista.cost_usd, 'USD')}/mes</strong>{vista.cost_delta != null ? ` (${vista.cost_delta >= 0 ? '+' : ''}${money(vista.cost_delta, 'USD')})` : ''} · tier {tier} · {vista.approval.detail}.</>
                : 'Hay algo que corregir: mira los controles.'}
            </Notice>
            {vista.diff && <ul aria-label="Qué cambia">{vista.diff.map((d) => <li key={d}>{d}</li>)}</ul>}
            <Uso resources={vista.resources} usage={vista.usage} />
            <ul aria-label="Controles">{vista.guardrails.map((g) => <li key={g.label}><StatusBadge ok={g.ok} okLabel="Cumple" badLabel="No cumple" /> {g.label} · <span className="secondary">{g.detail}</span></li>)}</ul>
            <details><summary>Ver el Terraform ({vista.file})</summary><pre className="console" style={{ height: 'auto', maxHeight: 480 }} tabIndex={0}>{vista.code}</pre></details>
          </div>
        )}
        {error && <Notice tone="critical">{error}</Notice>}
        <div className="row-actions">
          <button type="button" className="btn" disabled={ocupado || !NOMBRE.test(name)} onClick={() => void revisar()}>Revisar</button>
          <button className="btn btn-primary" disabled={ocupado || !vista?.ok || !listo || !o.configured}>{ocupado ? 'Enviando…' : 'Enviar la solicitud'}</button>
        </div>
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
function Detalle({ id, onVolver, o, onPedido }: { id: number; onVolver: () => void; o?: Opciones; onPedido?: (s: Solicitud) => void }) {
  const { toast } = useApp();
  const { data: s, error, loading, reload } = useApi<Solicitud>(`solicitud-${id}`, () => get(`/api/activos/golden-paths/${id}`));
  const [cambio, setCambio] = useState(false);
  const [hasta, setHasta] = useState('');
  const [pr, setPr] = useState('');
  const [archivo, setArchivo] = useState('');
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
  const pedirBaja = async () => {
    setOcupado(true);
    setFallo(null);
    try {
      const r = await post<Solicitud>('/api/activos/golden-paths', { kind: 'baja', project: s.project, name: s.name, parent_id: s.id, reason: comentario.trim() });
      onPedido?.(r);
    } catch (e) { setFallo(mensaje(e)); } finally { setOcupado(false); }
  };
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
          {s.expires_on && dato(s.kind === 'especial' ? 'Excepción vigente hasta' : 'Vence', s.expires_on)}
          {s.file_path && dato('Archivo', s.file_path)}
          {s.verified_at && dato('Verificado en el inventario', dateTime(s.verified_at))}
          {s.real_cost_usd != null && dato('Costo real (30 días)', `${money(s.real_cost_usd, 'USD')} · estimado ${money(s.cost_usd, 'USD')}`)}
          {s.parent && dato('Stack', `#${s.parent.id} ${s.parent.name} · ${ESTADO[s.parent.status] ?? s.parent.status}`)}
          {s.error && dato('Error', s.error)}
        </div>
        {s.manifest && (
          <p className="secondary" style={{ marginBottom: 0 }}>
            Manifiesto: tier {s.manifest.tier}{s.manifest.apps.length ? ` · apps ${s.manifest.apps.join(', ')}` : ''}{s.manifest.sql ? ' · base SQL' : ''}
            {s.manifest.storage ? ` · storage ${[...s.manifest.storage.containers, ...s.manifest.storage.queues].join(', ') || 'sin contenedores'}` : ''}
            {Object.keys(s.manifest.jobs).length ? ` · jobs ${Object.entries(s.manifest.jobs).map(([k, v]) => `${k} (${v})`).join(', ')}` : ''}
          </p>
        )}
        {s.diff && <ul aria-label="Qué cambia">{s.diff.map((d) => <li key={d}>{d}</li>)}{s.cost_delta != null && <li>Costo: {s.cost_delta >= 0 ? '+' : ''}{money(s.cost_delta, 'USD')}/mes</li>}</ul>}
      </Card>
      {cambio && o && <StackForm o={o} base={s} onPedido={(r) => { setCambio(false); onPedido?.(r); }} />}
      {s.can && (s.can.decide || s.can.retry || s.can.resubmit || s.can.cancel || s.can.comment || s.can.change || s.can.remove || s.can.link) && (
        <Card title={s.can.decide ? 'Tu decisión' : s.can.resubmit ? 'Corregir y reenviar' : 'Comentar'}>
          <div className="stack" style={{ gap: 12 }}>
            {s.can.resubmit && (
              <label className="field">Nombre
                <input className="input" value={nombre ?? s.name} maxLength={30} onChange={(e) => setNombre(e.target.value)} />
              </label>
            )}
            {s.can.decide && s.kind === 'especial' && (
              <label className="field">Excepción vigente hasta
                <input className="input" type="date" value={hasta} onChange={(e) => setHasta(e.target.value)} />
                <span className="hint">Vacío: 90 días. Al vencer, el check del PR vinculado queda en rojo.</span>
              </label>
            )}
            {s.can.link && (
              <div className="grid grid-2" style={{ gap: 12 }}>
                <label className="field">Número del PR<input className="input" inputMode="numeric" value={pr} onChange={(e) => setPr(e.target.value.replace(/\D/g, ''))} /></label>
                <label className="field">Archivo .tf<input className="input" value={archivo} placeholder="infra/terraform/redis.tf" onChange={(e) => setArchivo(e.target.value)} /></label>
              </div>
            )}
            <label className="field">{s.can.remove ? 'Comentario (en una baja, el motivo)' : 'Comentario'}
              <textarea className="input" rows={3} maxLength={2000} value={comentario} placeholder={s.can.decide ? 'Obligatorio para rechazar o pedir cambios' : ''}
                        onChange={(e) => setComentario(e.target.value)} />
            </label>
            {fallo && <Notice tone="critical">{fallo}</Notice>}
            <div className="row-actions">
              {s.can.decide && (
                <>
                  <button className="btn btn-primary" disabled={ocupado} onClick={() => void hacer('aprobar', hasta ? { until: hasta } : {})}>Aprobar</button>
                  <button className="btn" disabled={ocupado} onClick={() => void hacer('cambios')}>Pedir cambios</button>
                  <button className="btn btn-ghost" disabled={ocupado} onClick={() => void hacer('rechazar')}>Rechazar</button>
                </>
              )}
              {s.can.retry && <button className="btn btn-primary" disabled={ocupado} onClick={() => void hacer('reintentar')}>Reintentar el PR</button>}
              {s.can.resubmit && <button className="btn btn-primary" disabled={ocupado} onClick={() => void hacer('reenviar', nombre && nombre !== s.name ? { name: nombre } : {})}>Reenviar</button>}
              {s.can.comment && <button className="btn" disabled={ocupado || !comentario.trim()} onClick={() => void hacer('comentar')}>Comentar</button>}
              {s.can.change && o && <button className="btn" disabled={ocupado} onClick={() => setCambio(!cambio)}>Pedir un cambio</button>}
              {s.can.remove && <button className="btn btn-ghost" disabled={ocupado || comentario.trim().length < 5} onClick={() => void pedirBaja()}>Dar de baja</button>}
              {s.can.link && <button className="btn btn-primary" disabled={ocupado || !pr || !archivo.endsWith('.tf')}
                                     onClick={() => void hacer('vincular', { pr_number: Number(pr), file: archivo.trim() })}>Vincular el PR</button>}
              {s.can.cancel && <button className="btn btn-ghost" disabled={ocupado} onClick={() => void hacer('cancelar')}>Cancelar la solicitud</button>}
            </div>
          </div>
        </Card>
      )}
      {(s.resources || s.usage) && (
        <Section title={['fusionado', 'activo'].includes(s.status) ? 'Cómo usarlo' : 'Qué se crea y cómo usarlo'}>
          <Card>
            {!['fusionado', 'activo'].includes(s.status) && <p className="secondary" style={{ marginTop: 0 }}>Existe cuando el proyecto fusione el PR y su pipeline lo aplique; las salidas de Terraform dan los valores.</p>}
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
  const [modo, setModo] = useState<'catalogo' | 'stack' | 'especial'>('catalogo');
  const [filtro, setFiltro] = useState<'atencion' | 'todas'>('todas');
  const abrir = (n: number | null) => { onSolicitud?.(n); if (n === null) reload(); };
  if (id && Number(id) > 0) {
    return (
      <>
        <PageHeader title="Pedir infraestructura" description="Cada solicitud guarda quién la pidió, quién decidió, con qué comentario y qué PR abrió." />
        <Detalle key={id} id={Number(id)} onVolver={() => abrir(null)} o={data && data.projects.length ? data : undefined} onPedido={(s) => { reload(); abrir(s.id); }} />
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
                {data.stacks && <button className={`btn btn-sm ${modo === 'stack' ? 'btn-primary' : ''}`} aria-pressed={modo === 'stack'} onClick={() => setModo('stack')}>Servicio completo</button>}
                <button className={`btn btn-sm ${modo === 'especial' ? 'btn-primary' : ''}`} aria-pressed={modo === 'especial'} onClick={() => setModo('especial')}>Fuera del catálogo</button>
              </div>
              {modo === 'catalogo' ? <Formulario o={data} onPedido={pedido} /> : modo === 'stack' ? <StackForm o={data} onPedido={pedido} /> : <Especial o={data} onPedido={pedido} />}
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
                          <td>{s.kind && s.kind !== 'complemento' ? KIND[s.kind] : data.paths.find((x) => x.id === s.path)?.label ?? s.path} <strong>{s.name}</strong></td>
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
