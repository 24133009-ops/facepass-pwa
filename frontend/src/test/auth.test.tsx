import { describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { AuthProvider, useAuth } from '../context/AuthContext';
import { apiService } from '../services/api';
import { LoginForm } from '../components/auth/LoginForm';
import { NewPasswordForm } from '../components/auth/NewPasswordForm';

function Harness() {
  const auth = useAuth();
  if (auth.isAuthenticated) return <><output data-testid="token">{auth.token}</output><button onClick={auth.logout}>Logout test</button></>;
  return auth.isNewPasswordRequired ? <NewPasswordForm /> : <LoginForm />;
}

async function login() {
  const user = userEvent.setup();
  await user.type(screen.getByPlaceholderText('giangvien@university.edu.vn'), 'teacher@example.com');
  await user.type(screen.getByPlaceholderText('••••••••'), 'SyntheticPass123');
  await user.click(screen.getByRole('button', { name: 'Đăng Nhập Vào Hệ Thống' }));
  return user;
}

describe('authentication memory boundary', () => {
  it('logs in and logout clears memory without persisting tokens', async () => {
    vi.spyOn(apiService, 'login').mockResolvedValue({ token: 'synthetic-token-only', teacher: { email: 'teacher@example.com' } });
    const storage = vi.spyOn(Storage.prototype, 'setItem');
    render(<AuthProvider><Harness /></AuthProvider>);
    const user = await login();
    expect(await screen.findByTestId('token')).toHaveTextContent('synthetic-token-only');
    expect(JSON.stringify(localStorage)).not.toContain('synthetic-token-only');
    expect(JSON.stringify(sessionStorage)).not.toContain('synthetic-token-only');
    expect(storage).not.toHaveBeenCalled();
    await user.click(screen.getByText('Logout test'));
    expect(screen.queryByTestId('token')).not.toBeInTheDocument();
  });

  it('NEW_PASSWORD_REQUIRED completes with memory-only challenge', async () => {
    vi.spyOn(apiService, 'login').mockResolvedValue({ isNewPasswordRequired: true, tempSession: 'synthetic-challenge' });
    const complete = vi.spyOn(apiService, 'completeNewPassword').mockResolvedValue({ token: 'synthetic-new-token', teacher: { email: 'teacher@example.com' } });
    const storage = vi.spyOn(Storage.prototype, 'setItem');
    render(<AuthProvider><Harness /></AuthProvider>);
    const user = await login();
    await user.type(await screen.findByPlaceholderText('Nhập mật khẩu mới'), 'NewSynthetic123');
    await user.type(screen.getByPlaceholderText('Nhập lại mật khẩu mới'), 'NewSynthetic123');
    await user.click(screen.getByRole('button', { name: 'Lưu Mật Khẩu Mới & Đăng Nhập' }));
    expect(await screen.findByTestId('token')).toHaveTextContent('synthetic-new-token');
    expect(complete).toHaveBeenCalledWith('synthetic-challenge', 'NewSynthetic123');
    expect(storage).not.toHaveBeenCalled();
  });

  it('remounting the provider does not restore an authenticated session', async () => {
    vi.spyOn(apiService, 'login').mockResolvedValue({ token: 'synthetic-token', teacher: { email: 'teacher@example.com' } });
    const view = render(<AuthProvider><Harness /></AuthProvider>);
    await login();
    expect(await screen.findByTestId('token')).toBeVisible();
    view.unmount();
    render(<AuthProvider><Harness /></AuthProvider>);
    expect(screen.queryByTestId('token')).not.toBeInTheDocument();
    expect(screen.getByPlaceholderText('giangvien@university.edu.vn')).toBeVisible();
  });

  it('shows a retryable 429 message from the API', async () => {
    vi.spyOn(apiService, 'login').mockRejectedValue(new Error('Quá nhiều yêu cầu (429). Vui lòng chờ rồi thử lại.'));
    render(<AuthProvider><Harness /></AuthProvider>);
    await login();
    expect(await screen.findByText(/Quá nhiều yêu cầu \(429\)/)).toBeVisible();
  });
});
