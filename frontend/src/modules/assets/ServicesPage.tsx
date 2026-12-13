import { useState } from 'react';
import { del, get, post, put } from '../../lib/api';
import { useApi } from '../../lib/useApi';
import { dateTime, money, number } from '../../lib/format';
import { useApp } from '../../state/hooks';
import { Card, Empty, ErrorState, Loading, Meter, Notice, PageHeader, Section, SeverityBadge, StatTile } from '../../components/ui';

type Campo = 'name' | 'description' | 'owner' | 'repo_url' | 'runbook_url' | 'check_url' | 'project' | 'product' | 'cluster' | 'namespace';
type Datos = Record<Campo, string | null>;
interface Control { id: string; label: string; ok: boolean | null; detail: string; fix: string | null }
interface Servicio extends Datos {
  slug: string; score: number; passed: number; applicable: number; checks: Control[]; resources_total: number; cost_30d: number;
  findings: Record<string, number>; incidents_open: number; incidents_30d: number; updated_by: string; updated_at: string;
  slo: { availability_pct: number | null; budget_remaining_pct: number | null; met: boolean | null; burning: boolean } | null;
}
interface Detalle extends Servicio {
  resources: { uid: string; name: string; provider: string; type: string; in_iac: boolean | null; cost_30d: number; findings: number }[];
  incidents: { id: number; title: string; severity: 'critica' | 'alta' | 'media'; status: string; opened_at: string }[];
}
interface Sugerido { project: string | null; cluster: string | null; namespace: string | null; resources: number }
interface Producto {
  name: string | null; score: number | null; owners: string[];
  services: { slug: string; name: string; owner: string | null; score: number; resources_total: number }[];
  discovered: { name: string; owner: string | null; resources: number; namespaces: string[] }[];
}

const CAMPOS: { k: Campo; label: string; hint?: string }[] = [
  { k: 'name', label: 'Nombre' }, { k: 'owner', label: 'Dueño', hint: 'Correo de la persona o nombre del equipo' },
  { k: 'description', label: 'Descripción' }, { k: 'repo_url', label: 'Repositorio', hint: 'URL https' },
  { k: 'runbook_url', label: 'Runbook', hint: 'URL https' }, { k: 'project', label: 'Tag Project', hint: 'Los recursos de nube con esta tag son del servicio' },
  { k: 'product', label: 'Producto', hint: 'Tag Product o etiqueta app.kubernetes.io/part-of: sus componentes llevan el nombre del servicio en la tag Service' },
  { k: 'cluster', label: 'Clúster', hint: 'Junto con el namespace' }, { k: 'namespace', label: 'Namespace' },
  { k: 'check_url', label: 'URL del chequeo', hint: 'La misma de Plataforma → Ajustes → Chequeos HTTP: de ahí sale su SLO' },
];
const VACIO = Object.fromEntries(CAMPOS.map((c) => [c.k, ''])) as Record<Campo, string>;
const tono = (p: number) => (p >= 80 ? 'good' : p >= 50 ? 'warning' : 'critical');

function Formulario({ inicial, slug, onListo, onCancelar }: { inicial: Partial<Datos>; slug?: string; onListo: (slug: string) => void; onCancelar: () => void }) {
  const [f, setF] = useState<Record<Campo, string>>({ ...VACIO, ...Object.fromEntries(CAMPOS.map((c) => [c.k, inicial[c.k] ?? ''])) });
  const [error, setError] = useState<string | null>(null);
  const [enviando, setEnviando] = useState(false);
  const guardar = async () => {
    setEnviando(true);
    setError(null);
    const body = Object.fromEntries(CAMPOS.map((c) => [c.k, f[c.k].trim() || null]));
    try {
      const r = slug ? await put<Servicio>(`/api/activos/servicios/${slug}`, body) : await post<Servicio>('/api/activos/servicios', body);
      onListo(r.slug);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setEnviando(false);
    }
  };
  return (
    <Card title={slug ? 'Editar servicio' : 'Nuevo servicio'} subtitle="Se reconoce por la tag Project, por su producto (y su nombre en la tag Service), por su clúster y namespace o por la URL de su chequeo: al menos uno.">
      <form className="stack" style={{ gap: 12 }} onSubmit={(e) => { e.preventDefault(); void guardar(); }}>
        <div className="grid grid-2" style={{ gap: 12 }}>
          {CAMPOS.map((c) => (
            <label className="field" key={c.k}>
              {c.label}
              <input className="input" value={f[c.k]} maxLength={c.k === 'description' ? 500 : 300} onChange={(e) => setF({ ...f, [c.k]: e.target.value })} />
              {c.hint && <span className="hint">{c.hint}</span>}
            </label>
          ))}
        </div>
        {error && <Notice tone="critical">{error}</Notice>}
        <div className="row-actions">
          <button className="btn btn-primary btn-sm" type="submit" disabled={enviando || !f.name.trim()}>Guardar</button>
          <button className="btn btn-sm" type="button" onClick={onCancelar}>Cancelar</button>
        </div>
      </form>
    </Card>
  );
}

const Puntaje = ({ s }: { s: Servicio }) => (
  <div className="stack" style={{ gap: 4, minWidth: 110 }}>
    <Meter value={s.score} tone={tono(s.score)} />
    <span className="secondary" style={{ fontSize: 12 }}>{s.score} % · {s.passed} de {s.applicable}</span>
  </div>
);

/**
 * Producto → servicios (plan 15, A5): lo registrado con su madurez y los microservicios que el inventario descubre por sus
 * etiquetas (app.kubernetes.io/part-of y name) o tags (Product, Service), con su equipo.
 */
function Productos({ onRegistrar }: { onRegistrar?: (n: Partial<Datos>) => void }) {
  const { data } = useApi<{ items: Producto[] }>('productos', () => get('/api/activos/productos'));
  const items = (data?.items ?? []).filter((p) => p.name || p.discovered.length);
  if (!items.length) return null;
  return (
    <Section title="Por producto" description="Servicios del catálogo y microservicios descubiertos por sus etiquetas de Kubernetes o tags, con su equipo.">
      <div className="stack" style={{ gap: 16 }}>
        {items.map((p) => (
          <Card key={p.name ?? '-'} title={p.name ?? 'Sin producto'} flush
                subtitle={[p.owners.length ? `Equipos: ${p.owners.join(', ')}` : 'Sin dueño', p.score != null ? `madurez ${p.score} %` : null].filter(Boolean).join(' · ')}>
            <div className="table-wrap">
              <table className="table" aria-label={`Servicios de ${p.name ?? 'sin producto'}`}>
                <tbody>
                  {p.services.map((s) => (
                    <tr key={s.slug}>
                      <td><a className="primary-cell" href={`#/activos/servicios/${s.slug}`}>{s.name}</a><span className="sub">{s.owner ?? 'sin dueño'}</span></td>
                      <td className="num secondary">{number(s.resources_total)} recursos</td>
                      <td className="secondary">{s.score} %</td>
                      <td />
                    </tr>
                  ))}
                  {p.discovered.map((d) => (
                    <tr key={`d-${d.name}`}>
                      <td><span className="primary-cell">{d.name}</span><span className="sub">{d.owner ?? 'sin dueño'} · descubierto{d.namespaces.length ? ` en ${d.namespaces.join(', ')}` : ''}</span></td>
                      <td className="num secondary">{number(d.resources)} recursos</td>
                      <td className="secondary">sin registrar</td>
                      <td>{onRegistrar && <button className="btn btn-ghost btn-sm" aria-label={`Registrar ${d.name}`}
                        onClick={() => onRegistrar({ name: d.name, product: p.name, owner: d.owner })}>Registrar</button>}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Card>
        ))}
      </div>
    </Section>
  );
}

/** Activos → Servicios (fase 8.2, plan 13): cada servicio con su dueño, su costo, sus riesgos y qué le falta para madurar. */
export function ServicesPage({ slug, onServicio, onRecurso, onIncidente }: {
  slug?: string; onServicio: (slug: string | null) => void; onRecurso: (uid: string) => void; onIncidente: (id: number) => void;
}) {
  return slug ? <Ficha key={slug} slug={slug} onServicio={onServicio} onRecurso={onRecurso} onIncidente={onIncidente} /> : <Lista onServicio={onServicio} />;
}

function Lista({ onServicio }: { onServicio: (slug: string | null) => void }) {
  const { can } = useApp();
  const { data, error, loading, reload } = useApi<{ items: Servicio[]; suggested: Sugerido[] }>('servicios', () => get('/api/activos/servicios'));
  const [nuevo, setNuevo] = useState<Partial<Datos> | null>(null);
  if (loading && !data) return <Loading />;
  if (error && !data) return <ErrorState error={error} onRetry={reload} />;
  if (!data) return null;
  return (
    <>
      <PageHeader title="Servicios" description="Cada servicio con su dueño, su costo, sus riesgos y un puntaje de madurez: los controles que cumple sobre los que le aplican."
        actions={can('operador') && !nuevo ? <button className="btn btn-primary btn-sm" onClick={() => setNuevo({})}>Nuevo servicio</button> : undefined} />
      <div className="stack" style={{ gap: 24 }}>
        {nuevo && <Formulario key={JSON.stringify(nuevo)} inicial={nuevo} onListo={(s) => { reload(); onServicio(s); }} onCancelar={() => setNuevo(null)} />}
        {data.items.length === 0 ? <Card><Empty title="Todavía no hay servicios">Crea el primero o regístralo desde la lista de abajo.</Empty></Card> : (
          <Card flush>
            <div className="table-wrap">
              <table className="table">
                <thead><tr><th>Servicio</th><th>Madurez</th><th className="num">Gasto 30 días</th><th className="num">Hallazgos graves</th><th className="num">Incidentes</th><th>SLO</th></tr></thead>
                <tbody>
                  {[...data.items].sort((a, b) => a.score - b.score).map((s) => (
                    <tr key={s.slug}>
                      <td><a className="primary-cell" href={`#/activos/servicios/${s.slug}`}>{s.name}</a><span className="sub">{s.owner ?? 'sin dueño'} · {number(s.resources_total)} recursos</span></td>
                      <td><Puntaje s={s} /></td>
                      <td className="num">{money(s.cost_30d, 'USD', 2)}</td>
                      <td className="num">{number((s.findings.critica ?? 0) + (s.findings.alta ?? 0))}</td>
                      <td className="num">{number(s.incidents_open)}</td>
                      <td>{s.slo?.met == null ? <span className="secondary">—</span> : <span className="badge"><span className={`dot ${s.slo.met ? 'dot-good' : 'dot-critical'}`} aria-hidden="true" />{s.slo.availability_pct} %</span>}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Card>
        )}
        <Productos onRegistrar={can('operador') ? (n) => { setNuevo(n); window.scrollTo?.(0, 0); } : undefined} />
        {data.suggested.length > 0 && (
          <Section title="Por registrar" description="Proyectos (tag Project) y namespaces que existen en la nube y no tienen servicio.">
            <Card flush>
              <div className="table-wrap">
                <table className="table">
                  <tbody>
                    {data.suggested.map((g) => {
                      const nombre = g.project ?? g.namespace ?? '';
                      return (
                        <tr key={`${g.project}-${g.cluster}-${g.namespace}`}>
                          <td><span className="primary-cell">{nombre}</span><span className="sub">{g.project ? 'tag Project' : `namespace de ${g.cluster}`}</span></td>
                          <td className="num secondary">{number(g.resources)} recursos</td>
                          <td>{can('operador') && <button className="btn btn-ghost btn-sm" aria-label={`Registrar ${nombre}`} onClick={() => { setNuevo({ name: nombre, project: g.project, cluster: g.cluster, namespace: g.namespace }); window.scrollTo?.(0, 0); }}>Registrar</button>}</td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            </Card>
          </Section>
        )}
      </div>
    </>
  );
}

function Ficha({ slug, onServicio, onRecurso, onIncidente }: { slug: string; onServicio: (slug: string | null) => void; onRecurso: (uid: string) => void; onIncidente: (id: number) => void }) {
  const { can, toast } = useApp();
  const { data: s, error, loading, reload } = useApi<Detalle>(`servicio-${slug}`, () => get(`/api/activos/servicios/${slug}`));
  const [editando, setEditando] = useState(false);
  const [quitando, setQuitando] = useState(false);
  if (loading && !s) return <Loading />;
  if (error && !s) return <ErrorState error={error} onRetry={reload} />;
  if (!s) return null;
  const quitar = async () => {
    try {
      await del(`/api/activos/servicios/${slug}`);
      toast('Servicio quitado del catálogo');
      onServicio(null);
    } catch (e) {
      toast(`No se pudo quitar: ${e instanceof Error ? e.message : String(e)}`);
    }
  };
  return (
    <>
      <PageHeader title={s.name ?? slug} description={s.description ?? undefined}
        actions={(
          <div className="row-actions">
            <button className="btn btn-sm" onClick={() => onServicio(null)}>Todos los servicios</button>
            {can('operador') && <button className="btn btn-sm" onClick={() => setEditando(!editando)}>Editar</button>}
            {can('operador') && (quitando ? <button className="btn btn-sm" onClick={quitar}>Confirmar: quitar del catálogo</button> : <button className="btn btn-ghost btn-sm" onClick={() => setQuitando(true)}>Quitar…</button>)}
          </div>
        )} />
      <div className="stack" style={{ gap: 24 }}>
        {editando && <Formulario inicial={s} slug={slug} onListo={() => { setEditando(false); toast('Servicio guardado'); reload(); }} onCancelar={() => setEditando(false)} />}
        <div className="grid grid-4">
          <StatTile label="Madurez" value={`${s.score} %`} meta={`${s.passed} de ${s.applicable} controles`} />
          <StatTile label="Gasto de 30 días" value={money(s.cost_30d, 'USD', 2)} meta={`${number(s.resources_total)} recursos`} />
          <StatTile label="Hallazgos graves" value={number((s.findings.critica ?? 0) + (s.findings.alta ?? 0))} meta={`${number(s.findings.media ?? 0)} medios`} />
          <StatTile label="Incidentes abiertos" value={number(s.incidents_open)} meta={`${number(s.incidents_30d)} en 30 días`} />
        </div>
        <Section title="Scorecard" description={`Dueño: ${s.owner ?? 'sin dueño'}. Lo que no aplica o no tiene dato no suma ni resta.`}>
          <Card flush>
            <div className="table-wrap">
              <table className="table">
                <tbody>
                  {s.checks.map((c) => (
                    <tr key={c.id}>
                      <td style={{ width: 120 }}><span className="badge"><span className={`dot ${c.ok === null ? 'dot-accent' : c.ok ? 'dot-good' : 'dot-critical'}`} aria-hidden="true" />{c.ok === null ? 'No aplica' : c.ok ? 'Cumple' : 'Falta'}</span></td>
                      <td><span className="primary-cell">{c.label}</span>
                        <span className="sub">{c.ok && c.detail.startsWith('https://') ? <a href={c.detail} target="_blank" rel="noopener noreferrer">{c.detail}</a> : c.detail}</span></td>
                      <td className="secondary">{c.fix}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Card>
        </Section>
        <Section title="Recursos" description={s.resources_total > s.resources.length ? `Los ${s.resources.length} de mayor gasto de ${number(s.resources_total)}` : undefined}>
          <Card flush>
            {s.resources.length === 0 ? <Empty>Ningún recurso del inventario coincide con su tag Project ni con su namespace.</Empty> : (
              <div className="table-wrap">
                <table className="table">
                  <thead><tr><th>Recurso</th><th>En Terraform</th><th className="num">Hallazgos</th><th className="num">Gasto 30 días</th></tr></thead>
                  <tbody>
                    {s.resources.map((r) => (
                      <tr key={r.uid}>
                        <td><button className="btn btn-ghost btn-sm" onClick={() => onRecurso(r.uid)}>{r.name}</button><span className="sub">{r.provider} · {r.type}</span></td>
                        <td className="secondary">{r.in_iac === null ? '—' : r.in_iac ? 'Sí' : 'No'}</td>
                        <td className="num">{number(r.findings)}</td>
                        <td className="num">{money(r.cost_30d, 'USD', 2)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Card>
        </Section>
        {s.incidents.length > 0 && (
          <Section title="Incidentes de 30 días">
            <Card flush>
              <div className="table-wrap">
                <table className="table">
                  <tbody>
                    {s.incidents.map((i) => (
                      <tr key={i.id}>
                        <td style={{ width: 110 }}><SeverityBadge severity={i.severity} /></td>
                        <td><button className="btn btn-ghost btn-sm" onClick={() => onIncidente(i.id)}>#{i.id} {i.title}</button></td>
                        <td className="secondary">{i.status.replace('_', ' ')}</td>
                        <td className="secondary" style={{ whiteSpace: 'nowrap' }}>{dateTime(i.opened_at)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </Card>
          </Section>
        )}
      </div>
    </>
  );
}
