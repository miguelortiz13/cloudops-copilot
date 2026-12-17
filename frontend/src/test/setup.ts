import '@testing-library/jest-dom/vitest';
import { configure } from '@testing-library/react';

// En los runners de CI una página que carga y pinta puede pasar de 1 s (el valor por defecto) sin estar rota:
// esperas de hasta 10 s evitan fallos intermitentes (p. ej. la paginación de Clasificación de activos).
configure({ asyncUtilTimeout: 10_000 });
import { cleanup } from '@testing-library/react';
import { afterEach } from 'vitest';
import { clearApiCache } from '../lib/useApi';

afterEach(() => {
  cleanup();
  clearApiCache();
  window.location.hash = '';
});
