import { afterEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import { AuthProvider } from '../../context/AuthContext';
import { apiService } from '../../services/api';
import { checkDemoLogin, createRegistration, demoCode, UnconfirmedAccount } from '../../services/registration';
import { LoginForm } from './LoginForm';

const email = 'lecturer@example.com';
const password = 'Test9' + crypto.randomUUID();
const click = (name: string) => fireEvent.click(screen.getByRole('button', { name }));
const fill = (label: string, value: string) => fireEvent.change(screen.getByLabelText(label), { target: { value } });

afterEach(() => {
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe('Teacher registration', () => {
  it('checks matching passwords and verifies the mock code before login without sending mail', async () => {
    vi.spyOn(apiService, 'isMockMode').mockReturnValue(true);
    const fetchMock = vi.fn();
    vi.stubGlobal('fetch', fetchMock);
    render(<AuthProvider><LoginForm /></AuthProvider>);
    click('Đăng ký');
    fill('Email giảng viên', email);
    fill('Mật khẩu', password);
    fill('Xác nhận mật khẩu', password + 'x');
    click('Tạo tài khoản');
    expect(await screen.findByRole('alert')).toHaveTextContent('không khớp');
    fill('Xác nhận mật khẩu', password);
    click('Tạo tài khoản');
    await screen.findByText('Xác minh email');
    expect(() => checkDemoLogin(email, password)).toThrow(UnconfirmedAccount);
    fill('Mã xác minh', '000000');
    click('Xác minh');
    expect(await screen.findByRole('alert')).toHaveTextContent('chưa đúng');
    click('Gửi lại mã');
    await screen.findByRole('status');
    fill('Mã xác minh', demoCode);
    click('Xác minh');
    await screen.findByRole('button', { name: 'Đăng nhập' });
    expect(screen.getByLabelText('Email giảng viên')).toHaveValue(email);
    expect(screen.getByLabelText('Mật khẩu')).toHaveValue('');
    expect(() => checkDemoLogin(email, password)).not.toThrow();
    expect(() => checkDemoLogin(email, password + 'x')).toThrow();
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it('sends separate Cognito requests and never sends a password on resend or confirmation', async () => {
    vi.stubEnv('VITE_COGNITO_CLIENT_ID', 'client');
    const fetchMock = vi.fn().mockImplementation(async () => new Response('{}'));
    vi.stubGlobal('fetch', fetchMock);
    const service = createRegistration(false);
    await expect(service.signUp(email, 'invalid')).rejects.toThrow('8 ký tự');
    await expect(service.signUp(email.toUpperCase(), password)).resolves.toBe(false);
    await service.resend(email);
    await service.confirm(email, '012345');
    expect(fetchMock.mock.calls.map(([, options]) => options.headers['X-Amz-Target'])).toEqual(
      ['SignUp', 'ResendConfirmationCode', 'ConfirmSignUp'].map(op => 'AWSCognitoIdentityProviderService.' + op)
    );
    const common = { Username: email, ClientId: 'client' };
    expect(fetchMock.mock.calls.map(([, options]) => JSON.parse(options.body))).toEqual([
      { ...common, Password: password, UserAttributes: [{ Name: 'email', Value: email }] },
      common, { ...common, ConfirmationCode: '012345' },
    ]);
    fetchMock.mockResolvedValueOnce(new Response(JSON.stringify({ __type: 'NotAuthorizedException' }), { status: 400 }));
    await expect(service.signUp(email, password)).rejects.toThrow('chưa cho phép tự đăng ký');
  });

  it('lets an unconfirmed user reopen verification from login', async () => {
    vi.stubEnv('VITE_SELF_SIGNUP', 'true');
    vi.spyOn(apiService, 'login').mockRejectedValue(new UnconfirmedAccount());
    render(<AuthProvider><LoginForm /></AuthProvider>);
    fill('Email giảng viên', email);
    fill('Mật khẩu', password);
    click('Đăng nhập');
    await screen.findByText('Xác minh email');
    expect(screen.queryByRole('alert')).toBeNull();
    click('Quay lại đăng nhập');
    expect(screen.getByLabelText('Mật khẩu')).toHaveValue('');
  });
});
