/** Qué muestra el panel a cada perfil (fase 8.1). El servidor decide; esto evita ofrecer lo que respondería 403. */
import type { Me, Role } from './types';

const NIVEL: Record<Role, number> = { lector: 0, operador: 1, administrador: 2 };
export const alcanza = (rol: Role | undefined, pedido: Role) => rol !== undefined && NIVEL[rol] >= NIVEL[pedido];

/** El rol de la persona en una sección (`dominio/sección`), o undefined si no la ve. */
export function rolEnSeccion(me: Me | null, seccion: string): Role | undefined {
  if (!me?.access?.limited) return me?.role;
  return me.access.sections[seccion] ?? me.access.domains[seccion.split('/')[0]];
}

/** Si ve la sección; `pedido` es el rol que exige la entrada del menú (una sección concedida aparte no lo exige). */
export function veSeccion(me: Me | null, seccion: string, pedido?: Role): boolean {
  const rol = rolEnSeccion(me, seccion);
  if (!rol) return false;
  return !pedido || Boolean(me?.access?.limited && me.access.sections[seccion]) || alcanza(rol, pedido);
}

/** Con acceso limitado, sin dominios ni secciones: está asignado a la aplicación y nada más. */
export const sinPerfil = (me: Me | null) =>
  Boolean(me?.access?.limited && !Object.keys(me.access.domains).length && !Object.keys(me.access.sections).length);
