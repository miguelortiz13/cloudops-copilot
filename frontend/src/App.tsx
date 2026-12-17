import { lazy, Suspense, useEffect, useState } from 'react';
import { Cloud } from 'lucide-react';
import { authEnabled, initAuth, login, logout } from './auth';
import { sinPerfil } from './lib/acceso';
import { APP_NAME } from './lib/config';
import { AppProvider } from './state/AppContext';
import { useApp, useRoute } from './state/hooks';
import { LoginPage } from './components/LoginPage';
import { AgentDock, AvisoVerComo, Sidebar, SyncDialog, Topbar } from './components/layout';
import { ETIQUETA, resolver } from './components/nav';
import { AzureGuard } from './components/AzureGuard';
import { SectionBoundary } from './components/SectionBoundary';
import { Card, Empty, Loading } from './components/ui';

// Cada sección se descarga al abrirla: la carga inicial no paga por módulos
// que el usuario quizá no visite (gráficos, tablas, gestión, administración).
const OverviewPage = lazy(() => import('./modules/overview/OverviewPage').then((m) => ({ default: m.OverviewPage })));
const InventoryPage = lazy(() => import('./modules/inventory/InventoryPage').then((m) => ({ default: m.InventoryPage })));
const FinOpsPage = lazy(() => import('./modules/finops/FinOpsPage').then((m) => ({ default: m.FinOpsPage })));
const SecOpsPage = lazy(() => import('./modules/secops/SecOpsPage').then((m) => ({ default: m.SecOpsPage })));
const IacPage = lazy(() => import('./modules/iac/IacPage').then((m) => ({ default: m.IacPage })));
const CompliancePage = lazy(() => import('./modules/compliance/CompliancePage').then((m) => ({ default: m.CompliancePage })));
const KubernetesPage = lazy(() => import('./modules/kubernetes/KubernetesPage').then((m) => ({ default: m.KubernetesPage })));
const IncidentsPage = lazy(() => import('./modules/incidents/IncidentsPage').then((m) => ({ default: m.IncidentsPage })));
const ReportsPage = lazy(() => import('./modules/reports/ReportsPage').then((m) => ({ default: m.ReportsPage })));
const AccesosPage = lazy(() => import('./modules/admin/AccesosPage').then((m) => ({ default: m.AccesosPage })));
const PedirAccesoSinPerfil = lazy(() => import('./modules/admin/AccesosPage').then((m) => ({ default: m.PedirAccesoSinPerfil })));
const AdminPage = lazy(() => import('./modules/admin/AdminPage').then((m) => ({ default: m.AdminPage })));
const SilencesPage = lazy(() => import('./modules/incidents/SilencesView').then((m) => ({ default: m.SilencesPage })));
const ContinuityPage = lazy(() => import('./modules/continuity/ContinuityPage').then((m) => ({ default: m.ContinuityPage })));
const ServicesPage = lazy(() => import('./modules/assets/ServicesPage').then((m) => ({ default: m.ServicesPage })));
const SlosPage = lazy(() => import('./modules/incidents/SlosPage').then((m) => ({ default: m.SlosPage })));
const NotificationsPage = lazy(() => import('./modules/notifications/NotificationsPage').then((m) => ({ default: m.NotificationsPage })));
const ResourcesPage = lazy(() => import('./modules/assets/ResourcesPage').then((m) => ({ default: m.ResourcesPage })));
const GoldenPathsPage = lazy(() => import('./modules/assets/GoldenPathsPage').then((m) => ({ default: m.GoldenPathsPage })));
const DriftPage = lazy(() => import('./modules/assets/DriftPage').then((m) => ({ default: m.DriftPage })));
const CostAlertsPage = lazy(() => import('./modules/finops/CostAlertsPage').then((m) => ({ default: m.CostAlertsPage })));
const AiPage = lazy(() => import('./modules/ai/AiPage').then((m) => ({ default: m.AiPage })));
const SettingsPage = lazy(() => import('./modules/settings/SettingsPage').then((m) => ({ default: m.SettingsPage })));

function Shell() {
  const [route, navigate] = useRoute();
  const { toasts, setDockAgent, me, meLoaded, ve } = useApp();
  const [mobileNav, setMobileNav] = useState(false);
  const [syncOpen, setSyncOpen] = useState(false);
  const destino = resolver(route);
  const seccion = 'seccion' in destino ? destino.seccion : null;
  const [sub] = 'resto' in destino ? destino.resto : [];
  const etiqueta = seccion ? ETIQUETA[seccion] : null;

  // Rutas anteriores a los dominios (enlaces guardados, avisos ya enviados): a su sección nueva, sin dejar
  // la vieja en el historial.
  useEffect(() => {
    if ('redirigir' in destino) window.location.replace(`#/${destino.redirigir}`);
  });

  useEffect(() => {
    if (!seccion) return;
    document.title = `${ETIQUETA[seccion].seccion} · ${APP_NAME}`;
    window.scrollTo(0, 0);
    // La consola se sintoniza con el dominio: casi siempre es el agente que se quiere.
    const agente = seccion === 'activos/kubernetes' ? 'k8s' : { costos: 'finops', riesgo: 'secops' }[seccion.split('/')[0]] ?? 'inventory';
    setDockAgent(agente as 'finops' | 'secops' | 'inventory' | 'k8s');
  }, [seccion, setDockAgent]);

  if (!seccion || !etiqueta) return null;
  const trail = [APP_NAME, etiqueta.dominio, etiqueta.seccion];
  if (meLoaded && sinPerfil(me)) return <SinPerfil upn={me?.upn ?? ''} />;
  const permitida = !me?.access?.limited || ve(seccion);

  return (
    <div className="shell">
      <Sidebar active={seccion} mobileOpen={mobileNav} onNavigate={() => setMobileNav(false)} />
      {mobileNav && <div className="overlay" onClick={() => setMobileNav(false)} />}
      <div className="main">
        <AvisoVerComo />
        <Topbar trail={trail} onMenu={() => setMobileNav(true)} onSync={() => setSyncOpen(true)} />
        <main className="content">
          <SectionBoundary name={etiqueta.seccion} key={seccion}>
            <Suspense fallback={<Loading />}>
            {!meLoaded ? <Loading /> : !permitida ? (
              <Card><Empty title="Tu perfil no incluye esta sección">Si la necesitas, pídesela a quien administra la plataforma.</Empty></Card>
            ) : (<>
            {seccion === 'inicio/resumen' && <AzureGuard><OverviewPage /></AzureGuard>}
            {seccion === 'activos/servicios' && <ServicesPage slug={sub} onServicio={(s) => navigate(s ? `activos/servicios/${s}` : 'activos/servicios')} onRecurso={(u) => navigate(`activos/recursos/${encodeURIComponent(u)}`)} onIncidente={(i) => navigate(`operacion/incidentes/${i}`)} />}
            {seccion === 'activos/recursos' && <ResourcesPage uid={sub} onRecurso={(u) => navigate(u ? `activos/recursos/${encodeURIComponent(u)}` : 'activos/recursos')} onGo={navigate} />}
            {seccion === 'activos/pedir' && <GoldenPathsPage id={sub} onSolicitud={(n) => navigate(n ? `activos/pedir/${n}` : 'activos/pedir')} />}
            {seccion === 'activos/inventario' && <AzureGuard><InventoryPage /></AzureGuard>}
            {seccion === 'activos/iac' && <AzureGuard><IacPage /></AzureGuard>}
            {seccion === 'activos/drift' && <DriftPage onRecurso={(u) => navigate(`activos/recursos/${encodeURIComponent(u)}`)} />}
            {seccion === 'activos/kubernetes' && <KubernetesPage cluster={sub} onCluster={(c) => navigate(`activos/kubernetes/${c}`)} onIncidente={(i) => navigate(`operacion/incidentes/${i}`)} />}
            {seccion === 'costos/gasto' && <FinOpsPage view="costos" />}
            {seccion === 'costos/historial' && <FinOpsPage view="historial" />}
            {seccion === 'costos/ahorro' && <FinOpsPage view="ahorro" />}
            {seccion === 'costos/alertas' && <CostAlertsPage />}
            {seccion === 'riesgo/hallazgos' && <SecOpsPage view="gestion" />}
            {seccion === 'riesgo/exposicion' && <SecOpsPage view="vivo" />}
            {seccion === 'riesgo/cumplimiento' && <CompliancePage view={sub} onView={(v) => navigate(`riesgo/cumplimiento/${v}`)} onGo={navigate} />}
            {seccion === 'riesgo/clasificacion' && <CompliancePage view="activos" onView={(v) => navigate(`riesgo/cumplimiento/${v}`)} onGo={navigate} />}
            {seccion === 'operacion/incidentes' && <IncidentsPage incidente={sub} onIncidente={(i) => navigate(`operacion/incidentes/${i}`)} />}
            {seccion === 'operacion/silencios' && <SilencesPage />}
            {seccion === 'operacion/avisos' && <NotificationsPage />}
            {seccion === 'operacion/slos' && <SlosPage />}
            {seccion === 'operacion/continuidad' && <ContinuityPage />}
            {seccion === 'plataforma/reportes' && <ReportsPage onSync={() => setSyncOpen(true)} />}
            {seccion === 'plataforma/ajustes' && <SettingsPage onGo={navigate} />}
            {seccion === 'plataforma/ia' && <AiPage />}
            {seccion === 'plataforma/cuentas' && <AdminPage view="cuentas" />}
            {seccion === 'plataforma/auditoria' && <AdminPage view="actividad" />}
            {seccion === 'plataforma/estado' && <AdminPage view="plataforma" />}
            {seccion === 'plataforma/accesos' && <AccesosPage />}
            </>)}
            </Suspense>
          </SectionBoundary>
        </main>
      </div>
      <AgentDock />
      {syncOpen && <SyncDialog onClose={() => setSyncOpen(false)} />}
      <div className="toast-stack" aria-live="polite">
        {toasts.map((t) => <div key={t.id} className="toast">{t.text}</div>)}
      </div>
    </div>
  );
}

/** Asignado a la aplicación pero sin área ni equipo: no ve datos. */
function SinPerfil({ upn }: { upn: string }) {
  return (
    <div className="center-screen">
      <div className="stack" style={{ alignItems: 'center', maxWidth: 420, textAlign: 'center' }}>
        <div className="brand-mark" style={{ width: 40, height: 40, borderRadius: 10 }}><Cloud size={20} /></div>
        <h1 className="page-title" style={{ fontSize: 18 }}>Tu cuenta no tiene un perfil asignado</h1>
        <span className="secondary">Entraste como {upn}. Pide acceso a quien administra la plataforma: con tu área o tu equipo verás lo que te corresponde.</span>
        <Suspense fallback={null}><PedirAccesoSinPerfil /></Suspense>
        <button className="btn" onClick={() => void logout()}>Cerrar sesión</button>
      </div>
    </div>
  );
}

/**
 * Resuelve la sesión de Entra ID antes de pedir datos: con AUTH_ENABLED el API
 * responde 401 sin token, y lanzar las consultas antes solo produce un panel
 * vacío. Sin autenticación configurada arranca directo.
 */
export default function App() {
  // listo: con sesión; login: sin sesión, se muestra la página de inicio; null: resolviendo.
  const [estado, setEstado] = useState<'listo' | 'login' | null>(authEnabled ? null : 'listo');
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!authEnabled) return;
    initAuth()
      .then((account) => setEstado(account ? 'listo' : 'login'))
      .catch((e) => {
        console.error(e);
        setError('No se pudo iniciar sesión con Microsoft Entra ID. Vuelve a intentarlo.');
        setEstado('login');
      });
  }, []);

  if (estado === 'login') return <LoginPage onLogin={login} error={error} />;

  if (estado !== 'listo') {
    return (
      <div className="center-screen">
        <div className="stack" style={{ alignItems: 'center' }}>
          <div className="brand-mark" style={{ width: 40, height: 40, borderRadius: 10 }}><Cloud size={20} /></div>
          <div className="page-title" style={{ fontSize: 18 }}>{APP_NAME}</div>
          <span className="secondary">Comprobando la sesión…</span>
          <div className="spinner" />
        </div>
      </div>
    );
  }

  return (
    <AppProvider>
      <Shell />
    </AppProvider>
  );
}
