import { useState } from 'react';
import { get, post } from '../../lib/api';
import { useApi } from '../../lib/useApi';
import { dateTime } from '../../lib/format';
import { useApp } from '../../state/hooks';
import { Badge, Card, Empty, ErrorState, Loading, Notice, PageHeader, Section } from '../../components/ui';

interface Solicitud {
  id: number; requested_by: string; profile: string; hours: number; reason: string;
  status: 'pendiente' | 'aprobado' | 'rechazado' | 'revocado' | 'vencido';
  decided_by: string | null; created_at: string; expires_at: string | null;
}
interface Datos { configured: boolean; enabled?: boolean; approver: boolean; actor?: string; profiles: string[]; quotas?: string[]; hours: number[]; items: Solicitud[] }
interface Miembro { oid: string; name: string; upn: string; decision: 'confirmado' | 'quitar' | null; decided_by: string | null; self: boolean }
interface Revision {
  configured: boolean; quarter: string; graph_error?: string | null;
  profiles: { profile: string; members: Miembro[]; temporary: { who: string; expires_at: string }[]; mcp_tokens: { name: string; issued_by: string; expires_at: string }[] }[];
}

const ESTADO: Record<Solicitud['status'], string> = { pendiente: 'Esperando aprobación', aprobado: 'Vigente', rechazado: 'Rechazado', revocado: 'Revocado', vencido: 'Vencido' };
const perfil = (p: string) => (p.startsWith('cuota:') ? `Cuota de IA ×${p.slice(6)}` : p.replace(':', ' '));
const mensaje = (e: unknown) => (e instanceof Error ? e.message : String(e));

/** Pedir un perfil extra por unas horas (fase 8.4). También aparece en la pantalla de quien no tiene perfil. */
export function PedirAcceso({ datos, onPedido, sinCuotas }: { datos: Datos; onPedido: () => void; sinCuotas?: boolean }) {
  const { me } = useApp();
  const propios = new Set([...(me?.access?.profiles ?? []).map((a) => `area:${a}`), ...(me?.access?.teams ?? []).map((e) => `equipo:${e}`)]);
  // La cuota mayor de IA la pide cualquiera con acceso; quien no tiene perfil no usa la IA.
  const opciones = [...datos.profiles.filter((p) => !propios.has(p)), ...(sinCuotas ? [] : datos.quotas ?? [])];
  const [profile, setProfile] = useState(opciones[0] ?? '');
  const [hours, setHours] = useState(datos.hours[1] ?? datos.hours[0]);
  const [reason, setReason] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [ocupado, setOcupado] = useState(false);

  if (!opciones.length) return null;
  const pedir = async () => {
    setOcupado(true);
    setError(null);
    try {
      await post('/api/accesos', { profile, hours, reason: reason.trim() });
      setReason('');
      onPedido();
    } catch (e) { setError(mensaje(e)); } finally { setOcupado(false); }
  };
  return (
    <Card title="Pedir un acceso temporal" subtitle="Un perfil más o una cuota mayor de IA por unas horas. Lo aprueba un administrador y vence solo.">
      <form className="stack" style={{ gap: 12, textAlign: 'left' }} onSubmit={(e) => { e.preventDefault(); void pedir(); }}>
        <div className="grid grid-2" style={{ gap: 12 }}>
          <label className="field">Perfil
            <select className="select" value={profile} onChange={(e) => setProfile(e.target.value)}>
              {opciones.map((p) => <option key={p} value={p}>{perfil(p)}</option>)}
            </select>
          </label>
          <label className="field">Por
            <select className="select" value={hours} onChange={(e) => setHours(Number(e.target.value))}>
              {datos.hours.map((h) => <option key={h} value={h}>{h} h</option>)}
            </select>
          </label>
        </div>
        <label className="field">Para qué
          <input className="input" value={reason} minLength={10} maxLength={500} required placeholder="Revisar el gasto del mes del proyecto" onChange={(e) => setReason(e.target.value)} />
        </label>
        {error && <Notice tone="critical">{error}</Notice>}
        <div className="row-actions"><button className="btn btn-primary" disabled={ocupado || reason.trim().length < 10}>{ocupado ? 'Pidiendo…' : 'Pedir'}</button></div>
      </form>
    </Card>
  );
}

function useAccesos() {
  return useApi<Datos>('accesos', () => get('/api/accesos'));
}

/** En la pantalla de quien no tiene perfil: pedir uno y ver si ya espera aprobación. */
export function PedirAccesoSinPerfil() {
  const { data, reload } = useAccesos();
  if (!data?.configured || data.enabled === false) return null;
  const esperando = data.items.filter((s) => s.status === 'pendiente');
  return (
    <div className="stack" style={{ gap: 8, width: '100%' }}>
      {esperando.length > 0 && <Notice>Esperando aprobación: {esperando.map((s) => `${perfil(s.profile)} por ${s.hours} h`).join(', ')}.</Notice>}
      <PedirAcceso datos={data} onPedido={reload} sinCuotas />
    </div>
  );
}

/** Acceso temporal (fase 8.4): quien no es administrador pide y ve lo suyo; un administrador aprueba, rechaza o revoca. */
export function AccesosPage() {
  const { toast } = useApp();
  const { data, error, loading, reload } = useAccesos();
  const decidir = async (s: Solicitud, accion: 'aprobar' | 'rechazar' | 'revocar') => {
    try {
      await post(`/api/accesos/${s.id}/${accion}`, {});
      toast(`${perfil(s.profile)} de ${s.requested_by}: ${{ aprobar: 'aprobado', rechazar: 'rechazado', revocar: 'revocado' }[accion]}`);
    } catch (e) { toast(`No se pudo: ${mensaje(e)}`); }
    reload();
  };
  return (
    <>
      <PageHeader title="Accesos temporales" description="Un perfil extra por unas horas: lo pide una persona, lo aprueba un administrador distinto y vence solo. Todo queda en la auditoría." />
      {loading && <Loading />}
      {error && !data && <ErrorState error={error} onRetry={reload} />}
      {data && (
        <div className="stack" style={{ gap: 24 }}>
          {!data.configured ? <Notice>Sin base de datos no hay accesos temporales.</Notice> : <PedirAcceso datos={data} onPedido={reload} />}
          <Section title={data.approver ? 'Solicitudes' : 'Mis solicitudes'}>
            <Card flush>
              {data.items.length === 0 ? <Empty>Todavía no hay solicitudes.</Empty> : (
                <div className="table-wrap">
                  <table className="table">
                    <thead><tr><th>Quién y para qué</th><th>Perfil</th><th>Estado</th><th>Vence</th>{data.approver && <th />}</tr></thead>
                    <tbody>
                      {data.items.map((s) => (
                        <tr key={s.id}>
                          <td><div>{s.requested_by}</div><div className="secondary">{s.reason} · {dateTime(s.created_at)}</div></td>
                          <td>{perfil(s.profile)} · {s.hours} h</td>
                          <td><Badge tone={s.status === 'pendiente' ? 'accent' : undefined}>{ESTADO[s.status]}</Badge>{s.decided_by && <div className="secondary">por {s.decided_by}</div>}</td>
                          <td className="secondary" style={{ whiteSpace: 'nowrap' }}>{s.expires_at ? dateTime(s.expires_at) : '—'}</td>
                          {data.approver && (
                            <td>
                              <div className="row-actions" style={{ flexWrap: 'nowrap' }}>
                                {s.status === 'pendiente' && s.requested_by !== data.actor && (
                                  <>
                                    <button className="btn btn-primary btn-sm" onClick={() => void decidir(s, 'aprobar')}>Aprobar</button>
                                    <button className="btn btn-ghost btn-sm" onClick={() => void decidir(s, 'rechazar')}>Rechazar</button>
                                  </>
                                )}
                                {s.status === 'aprobado' && <button className="btn btn-ghost btn-sm" onClick={() => void decidir(s, 'revocar')}>Revocar</button>}
                              </div>
                            </td>
                          )}
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </Card>
          </Section>
          {data.configured && <RevisionTrimestral />}
        </div>
      )}
    </>
  );
}

/**
 * Revisión trimestral (fase 8.4): quién tiene cada perfil, según Entra ID, para confirmarlo o pedir que salga.
 * Revisa un administrador o alguien del mismo grupo; nadie lo suyo. Quitar es un pendiente para Terraform.
 */
function RevisionTrimestral() {
  const { toast } = useApp();
  const { data, reload } = useApi<Revision>('accesos-revision', () => get('/api/accesos/revision'));
  if (!data?.configured || (!data.graph_error && data.profiles.length === 0)) return null;
  const decidir = async (profile: string, m: Miembro, decision: 'confirmado' | 'quitar') => {
    try {
      await post('/api/accesos/revision', { profile, member_oid: m.oid, decision });
      toast(`${m.upn || m.name} en ${perfil(profile)}: ${decision === 'quitar' ? 'a quitar' : 'confirmado'}`);
      reload();
    } catch (e) { toast(`No se pudo: ${mensaje(e)}`); }
  };
  return (
    <Section title={`Revisión de accesos ${data.quarter}`} description="Confirma quién sigue necesitando cada perfil. Quitar a alguien queda como pendiente del administrador: la membresía se cambia en Terraform.">
      <div className="stack" style={{ gap: 16 }}>
        {data.graph_error && <Notice tone="critical">{data.graph_error}. Se muestran solo los accesos temporales y los tokens MCP.</Notice>}
        {data.profiles.map((g) => (
          <Card key={g.profile} title={perfil(g.profile)} flush>
            <div className="table-wrap">
              <table className="table">
                <thead><tr><th>Quién</th><th>Origen</th><th>Revisión</th><th /></tr></thead>
                <tbody>
                  {g.members.map((m) => (
                    <tr key={m.oid}>
                      <td><div>{m.name}</div><div className="secondary">{m.upn}</div></td>
                      <td className="secondary">Grupo</td>
                      <td>{m.decision ? <Badge tone={m.decision === 'quitar' ? 'accent' : undefined}>{m.decision === 'quitar' ? 'Quitar' : 'Confirmado'}</Badge> : <span className="secondary">Sin revisar</span>}
                        {m.decided_by && <div className="secondary">por {m.decided_by}</div>}</td>
                      <td>
                        {!m.self && (
                          <div className="row-actions" style={{ flexWrap: 'nowrap' }}>
                            <button className="btn btn-sm" aria-label={`Confirmar a ${m.upn || m.name}`} onClick={() => void decidir(g.profile, m, 'confirmado')}>Confirmar</button>
                            <button className="btn btn-ghost btn-sm" aria-label={`Quitar a ${m.upn || m.name}`} onClick={() => void decidir(g.profile, m, 'quitar')}>Quitar</button>
                          </div>
                        )}
                      </td>
                    </tr>
                  ))}
                  {g.temporary.map((t) => (
                    <tr key={`t-${t.who}`}><td>{t.who}</td><td className="secondary">Acceso temporal</td><td className="secondary">Vence {dateTime(t.expires_at)}</td><td /></tr>
                  ))}
                  {g.mcp_tokens.map((t) => (
                    <tr key={`m-${t.name}`}><td>{t.name}</td><td className="secondary">Token MCP de {t.issued_by}</td><td className="secondary">Vence {dateTime(t.expires_at)}</td><td /></tr>
                  ))}
                  {g.members.length + g.temporary.length + g.mcp_tokens.length === 0 && <tr><td colSpan={4} className="secondary">Nadie.</td></tr>}
                </tbody>
              </table>
            </div>
          </Card>
        ))}
      </div>
    </Section>
  );
}
