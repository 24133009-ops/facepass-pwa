import React, { useState } from 'react';
import { Mail, Lock, KeyRound, Sparkles, ChevronDown, ChevronUp, UserPlus } from 'lucide-react';
import { useAuth } from '../../context/AuthContext';
import { Button } from '../common/Button';
import { apiService } from '../../services/api';
import { createRegistration, demoCode, UnconfirmedAccount } from '../../services/registration';

type Mode = 'login' | 'signup' | 'verify';
const field = 'w-full min-h-[48px] pl-11 pr-4 rounded-2xl border border-slate-200 text-base text-slate-900 bg-slate-50/50 placeholder-slate-400 focus:outline-none focus:ring-2 focus:ring-blue-500 focus:border-transparent focus:bg-white transition-all';

function AuthField({ label, icon: Icon, ...props }: React.InputHTMLAttributes<HTMLInputElement> & {
  label: string; icon: typeof Mail;
}) {
  return (
    <label className="block text-sm font-semibold text-slate-700">
      {label}
      <span className="relative block mt-1.5 text-slate-400 focus-within:text-blue-500">
        <Icon aria-hidden="true" className="absolute left-3.5 top-3.5 w-5 h-5 pointer-events-none" />
        <input required className={field + ' font-normal'} {...props} />
      </span>
    </label>
  );
}

export const LoginForm: React.FC = () => {
  const { login, isLoading, error, clearError } = useAuth();
  const [mode, setMode] = useState<Mode>('login');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [repeat, setRepeat] = useState('');
  const [code, setCode] = useState('');
  const [feedback, setFeedback] = useState('');
  const [notice, setNotice] = useState('');
  const [pending, setPending] = useState(false);
  const [isDemoExpanded, setIsDemoExpanded] = useState(false);
  const isMock = apiService.isMockMode();
  const canRegister = isMock || import.meta.env.VITE_SELF_SIGNUP === 'true';
  const registration = createRegistration(isMock);
  const busy = pending || isLoading;

  const resetFeedback = () => {
    clearError();
    setFeedback('');
    setNotice('');
  };

  const changeMode = (next: Mode, message = '') => {
    resetFeedback();
    setMode(next);
    setPassword('');
    setRepeat('');
    setCode('');
    setNotice(message);
  };

  const submit = async (resend = false) => {
    if (busy) return;
    setPending(true);
    resetFeedback();
    try {
      if (resend) {
        await registration.resend(email);
        setCode('');
        setNotice(isMock ? 'Mã demo đã sẵn sàng.' : 'Đã yêu cầu gửi lại mã. Hãy kiểm tra hộp thư.');
      } else if (mode === 'login') {
        await login(email, password);
      } else if (mode === 'signup') {
        if (password !== repeat) throw new Error('Mật khẩu xác nhận không khớp.');
        const confirmed = await registration.signUp(email, password);
        if (confirmed) changeMode('login', 'Đã tạo tài khoản. Bạn có thể đăng nhập.');
        else changeMode('verify');
      } else {
        await registration.confirm(email, code);
        changeMode('login', 'Xác minh thành công. Hãy đăng nhập bằng mật khẩu vừa tạo.');
      }
    } catch (err) {
      if (err instanceof UnconfirmedAccount) changeMode('verify');
      else if (mode !== 'login') setFeedback(err instanceof Error ? err.message : 'Vui lòng thử lại.');
    } finally {
      setPending(false);
    }
  };

  const handleQuickLogin = (demoEmail: string, demoPass: string) => {
    setEmail(demoEmail);
    setPassword(demoPass);
    resetFeedback();
  };

  return (
    <form onSubmit={e => { e.preventDefault(); void submit(); }} className="space-y-5" aria-busy={busy}>
      {mode !== 'login' && (
        <div className="text-center">
          <h2 className="font-bold text-xl text-slate-900">
            {mode === 'signup' ? 'Đăng ký tài khoản giảng viên' : 'Xác minh email'}
          </h2>
          {mode === 'verify' && (
            <p className="text-sm mt-2 text-slate-600 break-words">
              {isMock ? <>Mã demo <strong>{demoCode}</strong> · Không gửi email thật</> :
                <>Nhập mã 6 chữ số gửi đến <strong>{email}</strong>. Nếu chưa nhận được, hãy kiểm tra thư rác hoặc gửi lại mã.</>}
            </p>
          )}
        </div>
      )}
      {(feedback || error) && <p role="alert" className="rounded-xl bg-red-50 p-3 text-sm text-red-800">{feedback || error}</p>}
      {notice && <p role="status" className="rounded-xl bg-emerald-50 p-3 text-sm text-emerald-800">{notice}</p>}

      <fieldset disabled={busy} className="min-w-0 space-y-4">
        {mode === 'verify' ? (
          <AuthField key="otp" label="Mã xác minh" icon={KeyRound} type="text" inputMode="numeric"
            autoComplete="one-time-code" maxLength={6} pattern="[0-9]{6}" placeholder="000000"
            value={code} onChange={e => { setCode(e.target.value.trim()); resetFeedback(); }} />
        ) : (
          <>
            <AuthField label="Email giảng viên" icon={Mail} type="email" autoComplete="username"
              placeholder="giangvien@university.edu.vn" value={email}
              onChange={e => { setEmail(e.target.value); resetFeedback(); }} />
            <div>
              <AuthField label="Mật khẩu" icon={Lock} type="password" placeholder="••••••••"
                autoComplete={mode === 'signup' ? 'new-password' : 'current-password'}
                value={password} onChange={e => { setPassword(e.target.value); resetFeedback(); }} />
              {mode === 'signup' && <p className="mt-1.5 text-xs text-slate-600">Từ 8 ký tự, có chữ hoa, chữ thường và số, không có khoảng trắng.</p>}
            </div>
            {mode === 'signup' && (
              <AuthField label="Xác nhận mật khẩu" icon={Lock} type="password" autoComplete="new-password"
                placeholder="Nhập lại mật khẩu" value={repeat}
                onChange={e => { setRepeat(e.target.value); resetFeedback(); }} />
            )}
          </>
        )}
        <Button type="submit" isLoading={busy} variant="gradient">
          {mode === 'login' ? 'Đăng nhập' : mode === 'signup' ? 'Tạo tài khoản' : 'Xác minh'}
        </Button>
        {mode === 'login' && canRegister && (
          <Button type="button" variant="outline" className="gap-2 border-indigo-200 text-indigo-700 hover:bg-indigo-50"
            onClick={() => changeMode('signup')}>
            <UserPlus aria-hidden="true" className="w-5 h-5" /> Đăng ký
          </Button>
        )}
        {mode === 'verify' && (
          <Button type="button" variant="outline" onClick={() => void submit(true)}>Gửi lại mã</Button>
        )}
        {mode !== 'login' && (
          <div className="flex flex-wrap justify-center gap-x-5 gap-y-2 text-sm font-semibold text-indigo-700">
            {mode === 'signup' && email.trim() && (
              <button type="button" onClick={() => changeMode('verify')}>Đã có mã xác minh?</button>
            )}
            <button type="button" onClick={() => changeMode('login')}>Quay lại đăng nhập</button>
          </div>
        )}
      </fieldset>

      {isMock && mode === 'login' && (
        <div className="mt-6 pt-4 border-t border-slate-200/80">
          <button
            type="button"
            onClick={() => setIsDemoExpanded(!isDemoExpanded)}
            className="w-full flex items-center justify-between text-xs font-semibold uppercase tracking-wider text-slate-500 hover:text-slate-700 transition-colors"
          >
            <div className="flex items-center gap-1.5">
              <Sparkles className="w-4 h-4 text-amber-500" />
              <span>Tài khoản kiểm thử nhanh (Demo)</span>
            </div>
            {isDemoExpanded ? (
              <ChevronUp className="w-4 h-4" />
            ) : (
              <ChevronDown className="w-4 h-4" />
            )}
          </button>

          {isDemoExpanded && (
            <div className="mt-3 grid grid-cols-1 gap-2.5 animate-slide-up">
              <button
                type="button"
                onClick={() => handleQuickLogin('teacher@example.com', 'Teacher@123')}
                className="w-full p-3 text-left bg-slate-50 hover:bg-blue-50 border border-slate-200 hover:border-blue-300 rounded-2xl transition-all active:scale-[0.99]"
              >
                <div className="text-sm font-semibold text-slate-900">
                  1. Giảng viên chính thức (Đã đổi pass)
                </div>
                <div className="text-xs text-slate-500 font-mono mt-0.5">
                  teacher@example.com | Teacher@123
                </div>
              </button>

              <button
                type="button"
                onClick={() => handleQuickLogin('newteacher@example.com', 'TempPass@123')}
                className="w-full p-3 text-left bg-amber-50/60 hover:bg-amber-100/70 border border-amber-200 hover:border-amber-300 rounded-2xl transition-all active:scale-[0.99]"
              >
                <div className="text-sm font-semibold text-amber-900 flex items-center justify-between">
                  <span>2. Giảng viên mới (Yêu cầu đổi pass)</span>
                  <span className="text-[10px] font-bold bg-amber-200 text-amber-800 px-1.5 py-0.5 rounded">
                    NEW_PASSWORD
                  </span>
                </div>
                <div className="text-xs text-amber-700 font-mono mt-0.5">
                  newteacher@example.com | TempPass@123
                </div>
              </button>
            </div>
          )}
        </div>
      )}
    </form>
  );
};
