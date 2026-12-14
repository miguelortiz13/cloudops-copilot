import { useState } from 'react';
import { Cloud, DollarSign, Server, ShieldCheck } from 'lucide-react';
import { APP_NAME, LOGIN_TAGLINE, ORG_NAME } from '../lib/config';

const CAPACIDADES = [
  { icon: Server, texto: 'Inventario de Azure, AWS y Kubernetes' },
  { icon: DollarSign, texto: 'Costos y presupuestos por equipo' },
  { icon: ShieldCheck, texto: 'Hallazgos, cumplimiento e incidentes' },
];

/** Logo de Microsoft para el botón de inicio de sesión (guía de marca de Microsoft identity platform). */
function LogoMicrosoft() {
  return (
    <svg width="18" height="18" viewBox="0 0 21 21" aria-hidden="true">
      <rect x="1" y="1" width="9" height="9" fill="#f25022" />
      <rect x="11" y="1" width="9" height="9" fill="#7fba00" />
      <rect x="1" y="11" width="9" height="9" fill="#00a4ef" />
      <rect x="11" y="11" width="9" height="9" fill="#ffb900" />
    </svg>
  );
}

/** Nube decorativa del fondo. */
function Nube({ className }: { className: string }) {
  return (
    <svg className={`login-nube ${className}`} viewBox="0 -30 200 120" aria-hidden="true">
      <path d="M50 80h105a35 35 0 0 0 0-70 45 45 0 0 0-85 10A30 30 0 0 0 50 80z" />
    </svg>
  );
}

/**
 * Inicio de sesión del panel: por ahora solo Microsoft Entra ID. `error` llega cuando falló el inicio de sesión
 * anterior; el botón vuelve a intentarlo.
 */
export function LoginPage({ onLogin, error }: { onLogin: () => Promise<void>; error?: string | null }) {
  const [entrando, setEntrando] = useState(false);
  const entrar = () => {
    setEntrando(true);
    onLogin().catch(() => setEntrando(false));
  };

  return (
    <div className="login">
      <Nube className="n1" />
      <Nube className="n2" />
      <Nube className="n3" />
      <main className="login-card">
        <div className="login-marca">
          <div className="brand-mark login-logo"><Cloud size={22} /></div>
          <div>
            <h1 className="login-titulo">{APP_NAME}</h1>
            {ORG_NAME && <div className="login-org">{ORG_NAME}</div>}
          </div>
        </div>
        <p className="login-lema">{LOGIN_TAGLINE}</p>
        <ul className="login-capacidades">
          {CAPACIDADES.map(({ icon: Icono, texto }) => (
            <li key={texto}><Icono size={15} aria-hidden="true" />{texto}</li>
          ))}
        </ul>
        {error && <div className="login-error" role="alert">{error}</div>}
        <button className="login-boton" onClick={entrar} disabled={entrando}>
          <LogoMicrosoft />
          {entrando ? 'Abriendo Microsoft…' : 'Iniciar sesión con Microsoft'}
        </button>
        <p className="login-nota">Entra con tu cuenta de Microsoft Entra ID. Verás solo lo que tu área o tu equipo tiene asignado.</p>
      </main>
    </div>
  );
}
