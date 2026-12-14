import { useEffect, useRef, useState, type ReactNode } from 'react';
import { NAV } from './nav';
import {
  ChevronDown, Cloud, LogOut, Menu, MessageSquare, Monitor, Moon, RefreshCw, Send, Sun, X,
} from 'lucide-react';
import { APP_NAME, USER_INITIALS, USER_NAME, USER_ROLE } from '../lib/config';
import { authEnabled, logout } from '../auth';
import { get, post } from '../lib/api';
import { Markdown } from '../lib/markdown';
import type { SyncStatus } from '../lib/types';
import { useApp, type AgentType, type Theme } from '../state/hooks';
import { Modal } from './ui';
import { cambiarVerComo, nombrePerfil, verComo } from '../lib/verComo';

// ------------------------------------------------------------------ Sidebar

const PLEGADOS = 'cloudops.navPlegados';


export function Sidebar({ active, mobileOpen, onNavigate }: {
  active: string;
  mobileOpen: boolean;
  onNavigate: () => void;
}) {
  const { me, ve } = useApp();
  const [plegados, setPlegados] = useState<string[]>(() => {
    try { return JSON.parse(localStorage.getItem(PLEGADOS) || '[]'); } catch { return []; }
  });
  const alternar = (id: string) => {
    const nuevos = plegados.includes(id) ? plegados.filter((x) => x !== id) : [...plegados, id];
    setPlegados(nuevos);
    try { localStorage.setItem(PLEGADOS, JSON.stringify(nuevos)); } catch { /* sin almacenamiento: solo esta visita */ }
  };
  return (
    <aside className={`sidebar ${mobileOpen ? 'is-mobile-open' : ''}`}>
      <div className="brand">
        <div className="brand-mark"><Cloud size={16} /></div>
        <div>
          <div className="brand-name">{APP_NAME}</div>
          <div className="brand-sub">Operaciones cloud · Azure y AWS</div>
        </div>
      </div>
      <nav className="nav" aria-label="Secciones">
        {NAV.filter((g) => !me?.access?.limited || g.items.some((it) => ve(it.id, it.role))).map((g) => {
          // El grupo de la sección abierta nunca se pliega: siempre se ve dónde estás.
          const abierto = !plegados.includes(g.id) || active.startsWith(`${g.id}/`);
          return (
          <div key={g.group}>
            <button type="button" className="nav-group-label" aria-expanded={abierto} onClick={() => alternar(g.id)}>
              {g.group}<ChevronDown size={12} aria-hidden="true" />
            </button>
            {abierto && g.items.filter((it) => (me?.access?.limited ? ve(it.id, it.role) : !it.role || Boolean(me?.permissions[it.role]))).map((it) => (
              <a
                key={it.id}
                href={`#/${it.id}`}
                className={`nav-item ${active === it.id ? 'is-active' : ''}`}
                aria-current={active === it.id ? 'page' : undefined}
                onClick={onNavigate}
              >
                {it.icon}
                {it.label}
              </a>
            ))}
          </div>
          );
        })}
      </nav>
      <VerComo />
      <UserCard />
    </aside>
  );
}

const ROLE_LABEL = { lector: 'Lector', operador: 'Operador', administrador: 'Administrador' } as const;

/** Solo un administrador recibe opciones: mirar el panel como un área o un equipo. */
function VerComo() {
  const { me } = useApp();
  if (!me?.view_as_options?.length) return null;
  return (
    <div style={{ padding: '8px 12px' }}>
      <select className="select" style={{ width: '100%' }} aria-label="Ver como" value="" onChange={(e) => cambiarVerComo(e.target.value)}>
        <option value="" disabled>Ver como…</option>
        {me.view_as_options.map((p) => <option key={p} value={p}>{nombrePerfil(p)}</option>)}
      </select>
    </div>
  );
}

/** Siempre visible mientras se mira como otro, también si el perfil ya no existe y el API rechaza todo. */
export function AvisoVerComo() {
  const perfil = verComo();
  if (!perfil) return null;
  return (
    <div className="notice notice-warning" role="status" style={{ borderRadius: 0, alignItems: 'center' }}>
      <span style={{ flex: 1 }}>Estás viendo como <strong>{nombrePerfil(perfil)}</strong>: solo lectura, y queda en la auditoría.</span>
      <button className="btn btn-sm" onClick={() => cambiarVerComo(null)}>Salir</button>
    </div>
  );
}

function UserCard() {
  const { me } = useApp();
  const name = me?.name || USER_NAME;
  const initials = me?.name ? me.name.split(/\s+/).map((p) => p[0]).join('').slice(0, 2).toUpperCase() : USER_INITIALS;
  return (
    <div className="sidebar-foot" title={me?.upn || undefined}>
      <div className="avatar">{initials}</div>
      <div style={{ minWidth: 0 }}>
        <div className="user-name truncate">{name}</div>
        <div className="user-role truncate">
          {!me ? USER_ROLE : me.access?.limited ? [...me.access.profiles, ...me.access.teams].join(', ') || 'Sin perfil' : ROLE_LABEL[me.role]}
          {me && !me.auth_enabled ? ' · sin autenticación' : ''}
        </div>
      </div>
      {authEnabled && (
        <button className="btn btn-ghost btn-icon salir" onClick={() => void logout()} title="Cerrar sesión" aria-label="Cerrar sesión">
          <LogOut size={16} />
        </button>
      )}
    </div>
  );
}

// ------------------------------------------------------------------ Topbar

function useClickOutside(ref: React.RefObject<HTMLElement | null>, onOutside: () => void) {
  useEffect(() => {
    const handler = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) onOutside();
    };
    document.addEventListener('mousedown', handler);
    return () => document.removeEventListener('mousedown', handler);
  }, [ref, onOutside]);
}

export function ScopeSelector() {
  const { accounts, providerLabels, selected, setSelected, subscriptionsLoaded } = useApp();
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  useClickOutside(ref, () => setOpen(false));

  const nubes = [...new Set(accounts.map((a) => a.provider))];
  const etiqueta = (p: string) => providerLabels[p] ?? p;
  const soloNube = nubes.find((n) => {
    const propias = accounts.filter((a) => a.provider === n);
    return propias.length === selected.length && propias.every((a) => selected.includes(a.uid));
  });
  const label = !subscriptionsLoaded
    ? 'Cargando…'
    : selected.length === accounts.length
      ? `Todas las cuentas (${accounts.length})`
      : selected.length === 1
        ? accounts.find((a) => a.uid === selected[0])?.name ?? '1 cuenta'
        : soloNube && nubes.length > 1 ? `Solo ${etiqueta(soloNube)}` : `${selected.length} de ${accounts.length} cuentas`;

  // Siempre queda al menos una: un alcance vacío no tiene datos que mostrar.
  const elegir = (uids: string[]) => { if (uids.length) setSelected(uids); };
  const toggle = (uid: string) =>
    elegir(selected.includes(uid) ? selected.filter((s) => s !== uid) : [...selected, uid]);
  const toggleNube = (n: string) => {
    const propias = accounts.filter((a) => a.provider === n).map((a) => a.uid);
    const todas = propias.every((u) => selected.includes(u));
    elegir(todas ? selected.filter((u) => !propias.includes(u)) : [...new Set([...selected, ...propias])]);
  };

  return (
    <div style={{ position: 'relative' }} ref={ref}>
      <button className="btn" onClick={() => setOpen((v) => !v)} aria-expanded={open}>
        <span className="truncate" style={{ maxWidth: 240 }}>{label}</span>
        <ChevronDown size={14} />
      </button>
      {open && (
        <div className="popover">
          <div className="popover-head">
            <span>Alcance</span>
            <button className="link-btn" onClick={() => setSelected(accounts.map((a) => a.uid))}>
              Seleccionar todas
            </button>
          </div>
          {nubes.map((n) => {
            const propias = accounts.filter((a) => a.provider === n);
            const marcadas = propias.filter((a) => selected.includes(a.uid)).length;
            return (
              <div key={n} role="group" aria-label={etiqueta(n)}>
                <label className="popover-item" style={{ fontWeight: 600 }}>
                  <input
                    type="checkbox"
                    checked={marcadas === propias.length}
                    ref={(el) => { if (el) el.indeterminate = marcadas > 0 && marcadas < propias.length; }}
                    onChange={() => toggleNube(n)}
                    style={{ accentColor: 'var(--accent)' }}
                  />
                  <span>{etiqueta(n)}</span>
                </label>
                {propias.map((a) => (
                  <label key={a.uid} className="popover-item" style={{ paddingLeft: 28 }}>
                    <input
                      type="checkbox"
                      checked={selected.includes(a.uid)}
                      onChange={() => toggle(a.uid)}
                      style={{ accentColor: 'var(--accent)' }}
                    />
                    <div style={{ minWidth: 0 }}>
                      <div className="truncate">{a.name}</div>
                      <div className="mono muted" style={{ fontSize: 11 }}>{a.native_id.slice(0, 12)}{a.native_id.length > 12 ? '…' : ''}</div>
                    </div>
                  </label>
                ))}
              </div>
            );
          })}
          {subscriptionsLoaded && !accounts.length && (
            <div className="empty">La identidad no ve ninguna cuenta.</div>
          )}
        </div>
      )}
    </div>
  );
}

const THEMES: { id: Theme; icon: ReactNode; label: string }[] = [
  { id: 'light', icon: <Sun size={15} />, label: 'Tema claro' },
  { id: 'dark', icon: <Moon size={15} />, label: 'Tema oscuro' },
  { id: 'system', icon: <Monitor size={15} />, label: 'Tema del sistema' },
];

function ThemeToggle() {
  const { theme, setTheme } = useApp();
  const i = THEMES.findIndex((t) => t.id === theme);
  const next = THEMES[(i + 1) % THEMES.length];
  return (
    <button className="btn btn-ghost btn-icon" onClick={() => setTheme(next.id)} title={`${THEMES[i].label} · cambiar a ${next.label.toLowerCase()}`} aria-label="Cambiar tema">
      {THEMES[i].icon}
    </button>
  );
}

function HealthIndicator() {
  const [ok, setOk] = useState<boolean | null>(null);
  useEffect(() => {
    const check = () =>
      get<{ azureConnected: boolean }>('/api/inventory/health')
        .then((r) => setOk(r.azureConnected))
        .catch(() => setOk(false));
    check();
    const t = setInterval(check, 60000);
    return () => clearInterval(t);
  }, []);
  if (ok === null) return null;
  return (
    <span className="badge" title={ok ? 'El API está conectado a Azure' : 'El API no responde o no tiene conexión con Azure'}>
      <span className={`dot ${ok ? 'dot-good' : 'dot-critical'}`} />
      {ok ? 'Conectado' : 'Sin conexión'}
    </span>
  );
}

export function Topbar({ trail, onMenu, onSync }: { trail: string[]; onMenu: () => void; onSync: () => void }) {
  const { setDockOpen, can } = useApp();
  return (
    <header className="topbar">
      <button className="btn btn-ghost btn-icon mobile-only" onClick={onMenu} aria-label="Menú"><Menu size={18} /></button>
      <div className="breadcrumb">
        {trail.map((t, i) => (
          <span key={i} className="row crumb" style={{ gap: 8 }}>
            {i > 0 && <span className="crumb-sep" aria-hidden="true">/</span>}
            {i === trail.length - 1 ? <strong>{t}</strong> : <span>{t}</span>}
          </span>
        ))}
      </div>
      <div className="topbar-actions">
        <HealthIndicator />
        <ScopeSelector />
        <button
          className="btn"
          onClick={onSync}
          disabled={!can('operador', 'activos/inventario')}
          title={can('operador', 'activos/inventario') ? 'Ejecutar el pipeline de inventario' : 'Requiere el rol Operador'}
        >
          <RefreshCw size={14} /> Sincronizar
        </button>
        <button className="btn" onClick={() => setDockOpen(true)}>
          <MessageSquare size={14} /> Agentes
        </button>
        <ThemeToggle />
      </div>
    </header>
  );
}

// ------------------------------------------------------------------ Sync

export function SyncDialog({ onClose }: { onClose: () => void }) {
  const [status, setStatus] = useState<SyncStatus | null>(null);
  const [error, setError] = useState<string | null>(null);
  const end = useRef<HTMLDivElement>(null);

  useEffect(() => {
    let cancelado = false;
    post<{ status: string }>('/api/sync', {}).catch((e) => setError(String(e.message || e)));
    const poll = () =>
      get<SyncStatus>('/api/sync/status').then((s) => !cancelado && setStatus(s)).catch(() => undefined);
    poll();
    const t = setInterval(poll, 3000);
    return () => { cancelado = true; clearInterval(t); };
  }, []);

  useEffect(() => {
    end.current?.scrollIntoView({ block: 'end' });
  }, [status?.logs]);

  return (
    <Modal
      title="Pipeline de inventario"
      subtitle="Exporta el inventario a Azure Resource Graph, actualiza el Excel maestro y genera el snapshot semanal."
      onClose={onClose}
      footer={<button className="btn" onClick={onClose}>Cerrar</button>}
    >
      <div className="row">
        {status?.running ? <div className="spinner" /> : <span className={`dot ${status?.error ? 'dot-critical' : 'dot-good'}`} />}
        <span className="secondary">
          {error ? `No se pudo iniciar: ${error}` : status?.running ? 'En ejecución…' : status?.error ? status.error : `Última ejecución: ${status?.last_run ?? '—'}`}
        </span>
      </div>
      <pre className="console">{status?.logs ?? 'Esperando el registro…'}<div ref={end} /></pre>
      <span className="muted" style={{ fontSize: 12.5 }}>Puedes cerrar esta ventana: el pipeline sigue en segundo plano.</span>
    </Modal>
  );
}

// ------------------------------------------------------------------ Agent dock

const AGENTS: { id: AgentType; label: string; desc: string; suggestions: string[] }[] = [
  {
    id: 'inventory', label: 'Inventario', desc: 'Recursos, tags y gobernanza',
    suggestions: ['Dame un resumen del inventario', '¿Qué recursos incumplen la política de tags?'],
  },
  {
    id: 'finops', label: 'Costos', desc: 'Gasto, atribución y ahorro',
    suggestions: ['¿En qué se va la mayor parte del gasto?', '¿Cuáles son las oportunidades de ahorro?'],
  },
  {
    id: 'secops', label: 'Seguridad', desc: 'Exposición y salud operativa',
    suggestions: ['¿Qué debo remediar primero?', '¿Qué recursos están expuestos a internet?'],
  },
  {
    id: 'k8s', label: 'Kubernetes', desc: 'Diagnóstico de clústeres con sus logs',
    suggestions: ['Hazme un diagnóstico del clúster', '¿Qué pods tienen problemas?'],
  },
];

interface Message {
  id: string;
  from: 'user' | 'bot';
  text: string;
  time: string;
  mode?: string;
}

const now = () => new Date().toLocaleTimeString('es-CO', { hour: '2-digit', minute: '2-digit' });

export function AgentDock() {
  const { dockOpen, setDockOpen, dockAgent, setDockAgent, pendingQuestion, scope, can, ve } = useApp();
  const [histories, setHistories] = useState<Record<AgentType, Message[]>>({
    inventory: [], finops: [], secops: [], k8s: [],
  });
  const [typing, setTyping] = useState<AgentType | null>(null);
  const [input, setInput] = useState('');
  const end = useRef<HTMLDivElement>(null);
  const agent = AGENTS.find((a) => a.id === dockAgent)!;
  const messages = histories[dockAgent];

  const send = async (agentId: AgentType, text: string) => {
    if (!text.trim()) return;
    const push = (m: Message) => setHistories((h) => ({ ...h, [agentId]: [...h[agentId], m] }));
    push({ id: crypto.randomUUID(), from: 'user', text, time: now() });
    setInput('');
    setTyping(agentId);
    try {
      const r = agentId === 'k8s'
        ? await post<{ answer: string; mode: string }>('/api/k8s/chat', { message: text })
        : await post<{ answer: string; mode: string }>('/api/chat', { message: text, agent_type: agentId, subscriptions: scope });
      push({ id: crypto.randomUUID(), from: 'bot', text: r.answer, time: now(), mode: r.mode });
    } catch (e) {
      // Sin respuesta del API no se inventa una: se dice qué pasó.
      push({
        id: crypto.randomUUID(), from: 'bot', time: now(), mode: 'error',
        text: `No pude obtener respuesta del API: ${e instanceof Error ? e.message : String(e)}`,
      });
    } finally {
      setTyping(null);
    }
  };

  // Otra vista pidió preguntar algo al agente: se trata como un evento externo.
  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect
    if (pendingQuestion) send(pendingQuestion.agent, pendingQuestion.text);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [pendingQuestion?.id]);

  useEffect(() => {
    end.current?.scrollIntoView({ block: 'end' });
  }, [messages.length, typing]);

  return (
    <aside className={`dock ${dockOpen ? 'is-open' : ''}`} aria-hidden={!dockOpen} aria-label="Agentes de IA">
      <div className="dock-head">
        <div className="dock-title">
          <div>
            <div className="card-title">Agentes de IA</div>
            <div className="card-subtitle">{agent.desc}</div>
          </div>
          <button className="btn btn-ghost btn-icon" onClick={() => setDockOpen(false)} aria-label="Cerrar"><X size={16} /></button>
        </div>
        <div className="segmented" role="tablist" aria-label="Agente">
          {AGENTS.filter((a) => a.id !== 'k8s' || ve('activos/kubernetes')).map((a) => {
            // El agente de Kubernetes ejecuta comandos en el clúster: solo operadores.
            const bloqueado = a.id === 'k8s' && !can('operador', 'activos/kubernetes');
            return (
              <button
                key={a.id}
                className={dockAgent === a.id ? 'is-active' : ''}
                onClick={() => setDockAgent(a.id)}
                disabled={bloqueado}
                title={bloqueado ? 'Requiere el rol Operador' : undefined}
              >
                {a.label}
              </button>
            );
          })}
        </div>
      </div>
      <div className="dock-messages">
        {messages.length === 0 && (
          <div className="empty" style={{ padding: '24px 8px' }}>
            <strong>Agente de {agent.label.toLowerCase()}</strong>
            Responde con los mismos datos y reglas que muestra el panel, sobre las suscripciones del alcance actual.
          </div>
        )}
        {messages.map((m) => (
          <div key={m.id} className={`msg ${m.from === 'user' ? 'msg-user' : 'msg-bot'}`}>
            <div className="msg-meta">
              {m.from === 'user' ? USER_NAME : `Agente de ${agent.label.toLowerCase()}`} · {m.time}
              {m.mode && m.from === 'bot' && (
                <> · {m.mode === 'error' ? 'error' : m.mode.startsWith('llm_') ? 'IA' : 'motor de reglas'}</>
              )}
            </div>
            <div className="msg-body">{m.from === 'bot' ? <Markdown text={m.text} /> : m.text}</div>
          </div>
        ))}
        {typing === dockAgent && (
          <div className="msg msg-bot">
            <div className="msg-body"><span className="typing"><span /><span /><span /></span></div>
          </div>
        )}
        <div ref={end} />
      </div>
      <div className="dock-input">
        <div className="chips">
          {agent.suggestions.map((s) => (
            <button key={s} className="chip" onClick={() => send(dockAgent, s)}>{s}</button>
          ))}
        </div>
        <form className="row" onSubmit={(e) => { e.preventDefault(); send(dockAgent, input); }}>
          <input
            className="input"
            style={{ flex: 1 }}
            placeholder={`Pregunta al agente de ${agent.label.toLowerCase()}…`}
            value={input}
            onChange={(e) => setInput(e.target.value)}
          />
          <button className="btn btn-primary btn-icon" type="submit" disabled={!input.trim()} aria-label="Enviar">
            <Send size={14} />
          </button>
        </form>
      </div>
    </aside>
  );
}
