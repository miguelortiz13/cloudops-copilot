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
interface Datos { configured: boolean; enabled?: boolean; approver: boolean; actor?: string; profiles: string[]; hours: number[]; items: Solicitud[] }

const ESTADO: Record<Solicitud['status'], string> = { pendiente: 'Esperando aprobación', aprobado: 'Vigente', rechazado: 'Rechazado', revocado: 'Revocado', vencido: 'Vencido' };
const perfil = (p: string) => p.replace(':', ' ');
const mensaje = (e: unknown) => (e instanceof Error ? e.message : String(e));

/** Pedir un perfil extra por unas horas (fase 8.4). También aparece en la pantalla de quien no tiene perfil. */
export function PedirAcceso({ datos, onPedido }: { datos: Datos; onPedido: () => void }) {
  const { me } = useApp();
  const propios = new Set([...(me?.access?.profiles ?? []).map((a) => `area:${a}`), ...(me?.access?.teams ?? []).map((e) => `equipo:${e}`)]);
  const opciones = datos.profiles.filter((p) => !propios.has(p));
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
    <Card title="Pedir un acceso temporal" subtitle="Suma un perfil por unas horas. Lo aprueba un administrador y vence solo.">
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
      <PedirAcceso datos={data} onPedido={reload} />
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
          {!data.configured ? <Notice>Sin base de datos no hay accesos temporales.</Notice>
            : data.enabled === false ? <Notice>Los perfiles por área no están encendidos: hoy todos ven todo.</Notice>
            : !data.approver && <PedirAcceso datos={data} onPedido={reload} />}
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
        </div>
      )}
    </>
  );
}
