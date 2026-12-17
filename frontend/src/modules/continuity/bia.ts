/** Formato y lectura del BIA (fase 10.1, plan 16). */

/** Minutos en la unidad más legible. */
export const tiempo = (m?: number | null) => (m == null ? '—' : m === 0 ? '0' : m % 1440 === 0 ? `${m / 1440} d` : m % 60 === 0 ? `${m / 60} h` : `${m} min`);

/** Lee un CSV (coma o punto y coma, como lo exporta Excel en español) con comillas. La primera fila es el encabezado. */
export function leerCsv(texto: string): Record<string, string>[] {
  const lineas = texto.replace(/^\uFEFF/, '').split(/\r?\n/).filter((l) => l.trim());
  if (lineas.length < 2) return [];
  const sep = (lineas[0].match(/;/g)?.length ?? 0) > (lineas[0].match(/,/g)?.length ?? 0) ? ';' : ',';
  const partir = (l: string) => {
    const celdas: string[] = [];
    let actual = '', comillas = false;
    for (let i = 0; i < l.length; i++) {
      const c = l[i];
      if (c === '"' && comillas && l[i + 1] === '"') { actual += '"'; i++; } else if (c === '"') comillas = !comillas;
      else if (c === sep && !comillas) { celdas.push(actual.trim()); actual = ''; } else actual += c;
    }
    return [...celdas, actual.trim()];
  };
  const encabezado = partir(lineas[0]);
  return lineas.slice(1).map((l) => Object.fromEntries(partir(l).map((v, i) => [encabezado[i] ?? `col${i}`, v])));
}

