import { describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import { LoginPage } from './LoginPage';

describe('LoginPage', () => {
  it('inicia sesión con Microsoft y muestra el error anterior', () => {
    const onLogin = vi.fn().mockResolvedValue(undefined);
    render(<LoginPage onLogin={onLogin} error="No se pudo iniciar sesión" />);
    expect(screen.getByRole('heading', { name: 'CloudOps Copilot' })).toBeInTheDocument();
    expect(screen.getByRole('alert')).toHaveTextContent('No se pudo iniciar sesión');
    fireEvent.click(screen.getByRole('button', { name: /Iniciar sesión con Microsoft/ }));
    expect(onLogin).toHaveBeenCalledOnce();
    expect(screen.getByRole('button', { name: /Abriendo Microsoft/ })).toBeDisabled();
  });
});
