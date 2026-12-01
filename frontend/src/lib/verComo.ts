/**
 * "Ver como" (fase 8.1): un administrador mira el panel como un área o un equipo. El servidor decide quién puede y lo
 * deja en solo lectura; aquí solo se recuerda el perfil en esta pestaña y se envía en cada petición.
 */
const CLAVE = 'cloudops.verComo';
export const CABECERA_VER_COMO = 'X-Ver-Como';

export function verComo(): string | null {
  try { return sessionStorage.getItem(CLAVE); } catch { return null; }
}

export function olvidarVerComo(): void {
  try { sessionStorage.removeItem(CLAVE); } catch { /* sin almacenamiento no hay nada que olvidar */ }
}

/** Cambia de perfil (null = volver al propio) y recarga: nada de lo que se cargó con el otro perfil queda en memoria. */
export function cambiarVerComo(perfil: string | null): void {
  try {
    if (perfil) sessionStorage.setItem(CLAVE, perfil);
  } catch { return; }
  if (!perfil) olvidarVerComo();
  window.location.hash = '#/inicio/resumen';
  window.location.reload();
}

export const nombrePerfil = (perfil: string) => perfil.replace(':', ' ');
