import { describe, expect, it } from 'vitest';
import { me } from '../test/fixtures';
import type { Me } from './types';
import { rolEnSeccion, sinPerfil, veSeccion } from './acceso';

const con = (domains: NonNullable<Me['access']>['domains'], sections: NonNullable<Me['access']>['sections'] = {}): Me =>
  ({ ...me('lector'), access: { limited: true, domains, sections, profiles: [], teams: [] } });

describe('acceso por perfil', () => {
  it('sin límite rige el rol de siempre', () => {
    expect(veSeccion(me('administrador'), 'plataforma/auditoria', 'administrador')).toBe(true);
    expect(veSeccion(me('lector'), 'plataforma/auditoria', 'administrador')).toBe(false);
    expect(sinPerfil(me('lector'))).toBe(false);
  });

  it('limitado: el dominio da su nivel y una sección concedida aparte manda', () => {
    const seguridad = con({ riesgo: 'operador', activos: 'lector' }, { 'riesgo/cumplimiento': 'lector', 'plataforma/auditoria': 'administrador' });
    expect(rolEnSeccion(seguridad, 'riesgo/hallazgos')).toBe('operador');
    expect(rolEnSeccion(seguridad, 'riesgo/cumplimiento')).toBe('lector');
    expect(veSeccion(seguridad, 'plataforma/auditoria', 'administrador')).toBe(true);
    expect(veSeccion(seguridad, 'plataforma/estado', 'administrador')).toBe(false);
    expect(veSeccion(seguridad, 'costos/gasto')).toBe(false);
  });

  it('sin dominios ni secciones no tiene perfil', () => {
    expect(sinPerfil(con({}))).toBe(true);
    expect(sinPerfil(con({}, { 'riesgo/hallazgos': 'lector' }))).toBe(false);
  });
});
