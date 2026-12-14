/** Configuración de compilación del panel (variables VITE_*). */

const API = import.meta.env.VITE_API_URL as string | undefined;
/**
 * Dónde está el API. `/` = en la misma dirección que el panel (detrás de Front Door, plan 15 A7): rutas relativas, sin CORS.
 */
export const API_URL = API === '/' ? '' : API?.replace(/\/$/, '') || 'http://localhost:8000';
/** La URL absoluta del API, para lo que se copia fuera del panel (el comando MCP). */
export const apiAbsoluta = () => API_URL || window.location.origin;

/** Marca y textos del inicio de sesión (variables VITE_*; vacías = valores por defecto). */
export const APP_NAME = (import.meta.env.VITE_APP_NAME as string | undefined) || 'CloudOps Copilot';
export const ORG_NAME = (import.meta.env.VITE_ORG_NAME as string | undefined) || '';
export const LOGIN_TAGLINE =
  (import.meta.env.VITE_LOGIN_TAGLINE as string | undefined) ||
  'Inventario, costos, seguridad y operación de tus nubes en un solo lugar.';

export const USER_NAME = (import.meta.env.VITE_USER_DISPLAY_NAME as string | undefined) || 'Operador';
export const USER_ROLE = (import.meta.env.VITE_USER_ROLE as string | undefined) || 'DevOps Engineer';
export const USER_INITIALS = USER_NAME.split(/\s+/)
  .map((p) => p[0])
  .join('')
  .slice(0, 2)
  .toUpperCase();
