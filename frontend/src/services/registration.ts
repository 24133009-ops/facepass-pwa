import { isValidEmail } from '../utils/validators';

export class UnconfirmedAccount extends Error {
  constructor() {
    super('Hãy xác minh email trước khi đăng nhập.');
  }
}

const messages: Record<string, string> = {
  UsernameExistsException: 'Email này đã được đăng ký. Hãy đăng nhập hoặc xác minh email.',
  InvalidPasswordException: 'Mật khẩu chưa đáp ứng yêu cầu bảo mật.',
  InvalidParameterException: 'Kiểm tra lại địa chỉ email và thông tin đã nhập.',
  CodeMismatchException: 'Mã xác minh chưa đúng. Vui lòng thử lại.',
  ExpiredCodeException: 'Mã đã hết hạn. Hãy yêu cầu gửi lại mã.',
  LimitExceededException: 'Đã đạt giới hạn. Vui lòng thử lại sau.',
  TooManyRequestsException: 'Bạn thao tác quá nhanh. Vui lòng thử lại sau.',
  CodeDeliveryFailureException: 'Không gửi được mã. Hãy kiểm tra email và thử gửi lại.',
  NotAuthorizedException: 'Thao tác bị từ chối. Nếu đã xác minh email, hãy đăng nhập.',
  UserNotFoundException: 'Không thể xác minh. Hãy kiểm tra email hoặc đăng ký lại.',
};

type Operation = 'SignUp' | 'ConfirmSignUp' | 'ResendConfirmationCode';

async function request(operation: Operation, username: string, fields: Record<string, unknown> = {}) {
  const clientId = import.meta.env.VITE_COGNITO_CLIENT_ID;
  const region = import.meta.env.VITE_COGNITO_REGION || 'ap-southeast-1';
  if (!clientId) throw new Error('Chưa cấu hình đăng ký qua Cognito.');
  const response = await fetch(`https://cognito-idp.${region}.amazonaws.com/`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/x-amz-json-1.1',
      'X-Amz-Target': `AWSCognitoIdentityProviderService.${operation}`,
    },
    body: JSON.stringify({ ClientId: clientId, Username: username, ...fields }),
  }).catch(() => { throw new Error('Không thể kết nối. Kiểm tra mạng và thử lại.'); });
  const data = await response.json().catch(() => null);
  if (!response.ok || !data) {
    const type = String(data?.__type || '').split('#').pop()!;
    if (operation === 'SignUp' && type === 'NotAuthorizedException') {
      throw new Error('Cognito chưa cho phép tự đăng ký. Vui lòng liên hệ quản trị viên.');
    }
    throw new Error(messages[type] || 'Không thể hoàn tất yêu cầu. Vui lòng thử lại.');
  }
  return data;
}

// Demo accounts only live in this tab until refresh.
const demoAccounts = new Map<string, { password: string; confirmed: boolean }>();
export const demoCode = '123456';

export function checkDemoLogin(email: string, password: string) {
  const account = demoAccounts.get(email);
  if (!account) return;
  if (account.password !== password) throw new Error('Email hoặc mật khẩu không đúng.');
  if (!account.confirmed) throw new UnconfirmedAccount();
}

export function createRegistration(mock: boolean) {
  const normalize = (email: string) => email.trim().toLowerCase();
  return {
    async signUp(email: string, password: string): Promise<boolean> {
      const username = normalize(email);
      if (!isValidEmail(username)) throw new Error('Địa chỉ email không hợp lệ.');
      if (password.length < 8 || !/[A-Z]/.test(password) || !/[a-z]/.test(password) ||
          !/[0-9]/.test(password) || /\s/.test(password)) {
        throw new Error('Dùng ít nhất 8 ký tự gồm chữ hoa, chữ thường và số, không có khoảng trắng.');
      }
      if (mock) {
        if (demoAccounts.has(username) || ['teacher@example.com', 'newteacher@example.com'].includes(username)) {
          throw new Error(messages.UsernameExistsException);
        }
        demoAccounts.set(username, { password, confirmed: false });
        return false;
      }
      const result = await request('SignUp', username, {
        Password: password, UserAttributes: [{ Name: 'email', Value: username }],
      });
      return result.UserConfirmed === true;
    },

    async confirm(email: string, code: string) {
      const username = normalize(email);
      if (!/^\d{6}$/.test(code)) throw new Error('Nhập đủ 6 chữ số trong mã xác minh.');
      if (mock) {
        const account = demoAccounts.get(username);
        if (!account) throw new Error(messages.UserNotFoundException);
        if (code !== demoCode) throw new Error(messages.CodeMismatchException);
        account.confirmed = true;
        return;
      }
      await request('ConfirmSignUp', username, { ConfirmationCode: code });
    },

    async resend(email: string) {
      const username = normalize(email);
      if (!isValidEmail(username)) throw new Error('Địa chỉ email không hợp lệ.');
      if (mock) {
        if (!demoAccounts.has(username)) throw new Error(messages.UserNotFoundException);
        return;
      }
      await request('ResendConfirmationCode', username);
    },
  };
}
