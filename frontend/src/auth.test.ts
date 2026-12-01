import { beforeEach, describe, expect, it, vi } from 'vitest';

const msal = vi.hoisted(() => ({ silent: vi.fn(), redirect: vi.fn() }));
vi.mock('@azure/msal-browser', () => ({
  CacheLookupPolicy: { AccessTokenAndRefreshToken: 2 },
  PublicClientApplication: class {
    initialize = async () => {};
    getActiveAccount = () => ({ username: 'ana@contoso.example' });
    getAllAccounts = () => [];
    acquireTokenSilent = msal.silent;
    acquireTokenRedirect = msal.redirect;
  },
}));

async function cargar() {
  vi.resetModules();
  vi.stubEnv('VITE_AZURE_AD_CLIENT_ID', 'c');
  vi.stubEnv('VITE_AZURE_AD_TENANT_ID', 't');
  vi.stubEnv('VITE_API_SCOPE', 'api://x/access_as_user');
  return import('./auth');
}

describe('sesión del panel', () => {
  beforeEach(() => { vi.clearAllMocks(); sessionStorage.clear(); vi.spyOn(console, 'error').mockImplementation(() => {}); });

  it('renueva sin el iframe que la CSP bloquea', async () => {
    msal.silent.mockResolvedValue({ accessToken: 'tok' });
    const { getAccessToken } = await cargar();
    expect(await getAccessToken()).toBe('tok');
    expect(msal.silent).toHaveBeenCalledWith(expect.objectContaining({ cacheLookupPolicy: 2 }));
  });

  it('una renovación vencida pide iniciar sesión una sola vez, aunque fallen varias peticiones a la vez', async () => {
    msal.silent.mockRejectedValue({ name: 'ServerError', errorCode: 'invalid_grant' });
    const { getAccessToken } = await cargar();
    await Promise.all([getAccessToken(), getAccessToken(), getAccessToken()]);
    expect(msal.redirect).toHaveBeenCalledTimes(1);
  });

  it('"ver como" viaja en cada petición y solo mientras está puesto', async () => {
    msal.silent.mockResolvedValue({ accessToken: 'tok' });
    const fetch = vi.fn<typeof globalThis.fetch>().mockResolvedValue(new Response('{}'));
    vi.stubGlobal('fetch', fetch);
    const { apiFetch } = await cargar();
    const cabecera = () => new Headers(fetch.mock.lastCall?.[1]?.headers).get('X-Ver-Como');
    await apiFetch('https://api.example/api/me');
    expect(cabecera()).toBeNull();
    sessionStorage.setItem('cloudops.verComo', 'equipo:nexpos');
    await apiFetch('https://api.example/api/me');
    expect(cabecera()).toBe('equipo:nexpos');
    vi.unstubAllGlobals();
  });

  it('sin red no saca a nadie de la página', async () => {
    msal.silent.mockRejectedValue({ errorCode: 'no_network_connectivity' });
    const { getAccessToken } = await cargar();
    expect(await getAccessToken()).toBeNull();
    expect(msal.redirect).not.toHaveBeenCalled();
  });
});
