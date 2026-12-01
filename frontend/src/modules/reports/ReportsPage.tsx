import { useState } from 'react';
import { Download, FileText, Send } from 'lucide-react';
import { download, get, post } from '../../lib/api';
import { useApi } from '../../lib/useApi';
import type { Snapshot } from '../../lib/types';
import { useApp } from '../../state/hooks';
import { Card, Empty, Notice, PageHeader, Section, Segmented } from '../../components/ui';
import { InventoryReport } from './InventoryReport';
import { BLOQUES, monthlyUrl } from './monthly';

function readWebhook(): string {
  try {
    return localStorage.getItem('teamsWebhookUrl') ?? '';
  } catch {
    return '';
  }
}

function previousMonth(): string {
  const d = new Date();
  d.setDate(0); // último día del mes anterior
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}`;
}

function MonthlyReport() {
  const { toast, ve } = useApp();
  const visibles = BLOQUES.filter((b) => ve(b.seccion));
  const [month, setMonth] = useState(previousMonth);
  const [busy, setBusy] = useState(false);
  const [bloques, setBloques] = useState(visibles.map((b) => b.id));
  const [narrar, setNarrar] = useState(false);
  const alternar = (id: string) => setBloques(bloques.includes(id) ? bloques.filter((b) => b !== id) : BLOQUES.map((b) => b.id).filter((b) => b === id || bloques.includes(b)));

  const descargar = async () => {
    setBusy(true);
    try {
      await download(monthlyUrl(month, bloques, narrar), undefined, `reporte-${month}.pdf`);
    } catch (e) {
      toast(`No se pudo generar el reporte: ${e instanceof Error ? e.message : String(e)}`);
    } finally {
      setBusy(false);
    }
  };

  return (
    <Card footer={<span>El job lo envía solo al canal de avisos el día 4 de cada mes, con todos los bloques y narrado si hay modelo.</span>}>
      <div className="spread">
        <div>
          <div className="card-title">Reporte ejecutivo mensual</div>
          <div className="card-subtitle">Elige los bloques; la IA puede escribir dos o tres frases por bloque con las cifras del reporte</div>
          <div className="row-actions" style={{ flexWrap: 'wrap', marginTop: 8 }}>
            {visibles.map((b) => (
              <label className="check" key={b.id}><input type="checkbox" checked={bloques.includes(b.id)} onChange={() => alternar(b.id)} /> {b.label}</label>
            ))}
            <label className="check"><input type="checkbox" checked={narrar} onChange={() => setNarrar(!narrar)} /> Narrado por la IA</label>
          </div>
        </div>
        <div className="row-actions">
          <input className="input" type="month" aria-label="Mes del reporte" value={month} onChange={(e) => setMonth(e.target.value)} />
          <button className="btn btn-primary" onClick={descargar} disabled={!month || busy || !bloques.length}>
            <FileText size={14} /> {busy ? 'Generando…' : 'Descargar PDF'}
          </button>
        </div>
      </div>
    </Card>
  );
}

export function ReportsPage({ onSync }: { onSync: () => void }) {
  const { toast, can, ve } = useApp();
  const snapshots = useApi<Snapshot[]>('snapshots', () => (ve('activos/inventario') ? get('/api/inventory/snapshots') : Promise.resolve([])));
  const [webhook, setWebhook] = useState(readWebhook);
  const [kind, setKind] = useState<'all' | 'finops' | 'secops'>('all');
  const [sending, setSending] = useState(false);
  const [result, setResult] = useState<{ ok: boolean; text: string } | null>(null);

  const saveWebhook = (v: string) => {
    setWebhook(v);
    try { localStorage.setItem('teamsWebhookUrl', v); } catch { /* almacenamiento no disponible */ }
  };

  const bajar = (filename: string) => download(`/api/inventory/download/${encodeURIComponent(filename)}`, undefined, filename)
    .catch((e) => toast(`No se pudo descargar ${filename}: ${e instanceof Error ? e.message : String(e)}`));

  const send = async () => {
    setSending(true);
    setResult(null);
    try {
      const r = await post<{ message: string }>('/api/integration/test-webhook', { webhook_url: webhook, alert_type: kind });
      setResult({ ok: true, text: r.message });
      toast('Alerta enviada a Teams');
    } catch (e) {
      setResult({ ok: false, text: e instanceof Error ? e.message : String(e) });
    } finally {
      setSending(false);
    }
  };

  return (
    <>
      <PageHeader
        title="Reportes y automatización"
        description="Inventario de todas las nubes, reporte ejecutivo mensual, inventario maestro en Excel, snapshots semanales y alertas a Microsoft Teams."
      />
      {ve('activos/recursos') && <div style={{ marginBottom: 24 }}><InventoryReport /></div>}
      <div style={{ marginBottom: 24 }}><MonthlyReport /></div>
      <div className="grid grid-2">
        {ve('activos/inventario') && <Section title="Inventario maestro" description="Excel con las revisiones manuales del equipo, actualizado por el pipeline de inventario.">
          <Card
            footer={<><span>El pipeline también clasifica los activos para ISO 27001.</span><button className="btn btn-sm" onClick={onSync} disabled={!can('operador', 'activos/inventario')} title={can('operador', 'activos/inventario') ? undefined : 'Requiere el rol Operador'}>Ejecutar pipeline</button></>}
          >
            <div className="spread">
              <div>
                <div className="card-title">Azure_IaC_Inventario.xlsx</div>
                <div className="card-subtitle">Hojas de análisis, priorización, trazabilidad e ISO</div>
              </div>
              <button className="btn btn-primary" onClick={() => bajar('Azure_IaC_Inventario.xlsx')}><Download size={14} /> Descargar</button>
            </div>
          </Card>
          <Card title="Snapshots semanales" flush>
            {snapshots.data?.length ? (
              <div className="table-wrap">
                <table className="table">
                  <thead><tr><th>Archivo</th><th>Fecha</th><th className="num">Tamaño</th><th /></tr></thead>
                  <tbody>
                    {snapshots.data.map((s) => (
                      <tr key={s.filename}>
                        <td className="mono" style={{ fontSize: 12 }}>{s.filename}</td>
                        <td className="secondary">{s.created_at}</td>
                        <td className="num secondary">{(s.size / 1024).toFixed(0)} KB</td>
                        <td><div className="row-actions"><button className="btn btn-ghost btn-sm btn-icon" onClick={() => bajar(s.filename)} aria-label={`Descargar ${s.filename}`}><Download size={14} /></button></div></td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : <Empty>Aún no hay snapshots. Se generan cada vez que corre el pipeline.</Empty>}
          </Card>
        </Section>}

        {ve('plataforma/ajustes') && <Section title="Alertas a Microsoft Teams" description="Envía un resumen con cifras reales a un webhook entrante de un canal.">
          <Card>
            <div className="stack">
              <label className="stack" style={{ gap: 4 }}>
                <span className="muted" style={{ fontSize: 12 }}>URL del webhook</span>
                <input className="input" placeholder="https://…webhook.office.com/…" value={webhook} onChange={(e) => saveWebhook(e.target.value)} />
              </label>
              <div className="spread">
                <Segmented label="Tipo de alerta" value={kind} onChange={setKind} options={[
                  { id: 'all', label: 'Resumen' }, { id: 'finops', label: 'Costos' }, { id: 'secops', label: 'Seguridad' },
                ]} />
                <button className="btn btn-primary" disabled={!webhook || sending} onClick={send}>
                  <Send size={14} /> {sending ? 'Enviando…' : 'Enviar'}
                </button>
              </div>
              {result && <Notice tone={result.ok ? 'info' : 'critical'}>{result.text}</Notice>}
              <span className="muted" style={{ fontSize: 12.5 }}>La URL se guarda solo en este navegador.</span>
            </div>
          </Card>
        </Section>}
      </div>
    </>
  );
}
