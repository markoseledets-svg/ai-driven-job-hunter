import { useId, useState, type FormEvent } from 'react';
import { ArrowLeft, Eye, EyeOff, Loader2, Lock, ShieldCheck } from 'lucide-react';

import { adminLogin, adminVerifyOtp, getErrorMessage } from '../../api/admin';
import { ErrorBanner } from './ErrorBanner';

interface LoginScreenProps {
  onAuthenticated: () => void;
  sessionNotice?: string | null;
}

export function LoginScreen({ onAuthenticated, sessionNotice }: LoginScreenProps) {
  const usernameId = useId();
  const passwordId = useId();
  const otpId = useId();
  const otpHintId = useId();

  const [step, setStep] = useState<'credentials' | 'otp'>('credentials');
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [showPassword, setShowPassword] = useState(false);
  const [otp, setOtp] = useState('');
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const handleCredentialsSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (isSubmitting) {
      return;
    }

    const trimmedUser = username.trim();
    if (!trimmedUser) {
      setError('Please enter your admin username.');
      return;
    }
    if (password.length < 8) {
      setError('Password must be at least 8 characters.');
      return;
    }

    setError(null);
    setIsSubmitting(true);
    try {
      const response = await adminLogin({
        admin_username: trimmedUser,
        admin_password: password,
      });
      if (response.otp_required) {
        setStep('otp');
        setOtp('');
      } else {
        onAuthenticated();
      }
    } catch (err) {
      setError(getErrorMessage(err, 'Sign in failed. Please check your credentials.'));
    } finally {
      setIsSubmitting(false);
    }
  };

  const handleOtpSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (isSubmitting) {
      return;
    }

    const normalized = otp.replace(/\s+/g, '');
    if (!/^\d{6}$/.test(normalized)) {
      setError('Enter the 6-digit verification code from your authenticator app.');
      return;
    }

    setError(null);
    setIsSubmitting(true);
    try {
      const response = await adminVerifyOtp({ otp: normalized });
      if (response.authenticated) {
        onAuthenticated();
      } else {
        setError('Verification did not establish a session. Please try again.');
      }
    } catch (err) {
      setError(getErrorMessage(err, 'Invalid or expired verification code.'));
    } finally {
      setIsSubmitting(false);
    }
  };

  return (
    <main className="min-h-dvh bg-[#FAFAFA] text-[#09090B] flex items-center justify-center p-4">
      <div className="w-full max-w-sm rounded-lg border border-[#E4E4E7] bg-white p-6 space-y-5">
        <div className="flex items-start gap-3">
          <div className="flex h-9 w-9 items-center justify-center rounded-lg border border-[#E4E4E7] bg-[#FAFAFA] shrink-0">
            {step === 'credentials' ? (
              <Lock className="h-4 w-4 text-[#09090B]" aria-hidden="true" />
            ) : (
              <ShieldCheck className="h-4 w-4 text-[#09090B]" aria-hidden="true" />
            )}
          </div>
          <div>
            <h1 className="text-base font-semibold tracking-tight text-[#09090B]">
              {step === 'credentials' ? 'Admin Sign In' : 'Two-Factor Verification'}
            </h1>
            <p className="text-xs text-[#71717A] mt-0.5">
              {step === 'credentials'
                ? 'AI Job Hunter workspace · cookie session auth'
                : 'Enter the 6-digit code from your authenticator app.'}
            </p>
          </div>
        </div>

        {sessionNotice && !error && (
          <div
            role="status"
            className="rounded-lg border border-[#E4E4E7] bg-[#FAFAFA] px-3 py-2 text-xs text-[#52525B]"
          >
            {sessionNotice}
          </div>
        )}

        {error && (
          <ErrorBanner message={error} onDismiss={() => setError(null)} />
        )}

        {step === 'credentials' ? (
          <form onSubmit={handleCredentialsSubmit} noValidate className="space-y-4">
            <div className="space-y-1.5">
              <label htmlFor={usernameId} className="block text-xs font-medium text-[#09090B]">
                Username
              </label>
              <input
                id={usernameId}
                name="admin_username"
                type="text"
                autoComplete="username"
                autoCorrect="off"
                autoCapitalize="none"
                spellCheck={false}
                maxLength={64}
                required
                value={username}
                onChange={(event) => {
                  setUsername(event.target.value);
                  if (error) setError(null);
                }}
                className="w-full rounded-lg border border-[#E4E4E7] bg-white px-3 py-2 text-sm text-[#09090B] hover:border-[#D4D4D8] focus:border-[#2563EB] transition-colors"
              />
            </div>

            <div className="space-y-1.5">
              <label htmlFor={passwordId} className="block text-xs font-medium text-[#09090B]">
                Password
              </label>
              <div className="relative">
                <input
                  id={passwordId}
                  name="admin_password"
                  type={showPassword ? 'text' : 'password'}
                  autoComplete="current-password"
                  minLength={8}
                  maxLength={128}
                  required
                  value={password}
                  onChange={(event) => {
                    setPassword(event.target.value);
                    if (error) setError(null);
                  }}
                  className="w-full rounded-lg border border-[#E4E4E7] bg-white pl-3 pr-10 py-2 text-sm text-[#09090B] hover:border-[#D4D4D8] focus:border-[#2563EB] transition-colors"
                />
                <button
                  type="button"
                  onClick={() => setShowPassword((prev) => !prev)}
                  aria-pressed={showPassword}
                  aria-label={showPassword ? 'Hide password' : 'Show password'}
                  className="absolute inset-y-0 right-0 flex w-9 items-center justify-center text-[#71717A] hover:text-[#09090B]"
                >
                  {showPassword ? (
                    <EyeOff className="h-4 w-4" aria-hidden="true" />
                  ) : (
                    <Eye className="h-4 w-4" aria-hidden="true" />
                  )}
                </button>
              </div>
            </div>

            <button
              type="submit"
              disabled={isSubmitting}
              className="w-full inline-flex items-center justify-center gap-1.5 rounded-lg bg-[#18181B] px-4 py-2 text-sm font-medium text-white hover:bg-[#27272A] disabled:opacity-70 transition-colors"
            >
              {isSubmitting ? (
                <>
                  <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />
                  Verifying…
                </>
              ) : (
                'Continue to OTP'
              )}
            </button>
          </form>
        ) : (
          <form onSubmit={handleOtpSubmit} noValidate className="space-y-4">
            <div className="space-y-1.5">
              <label htmlFor={otpId} className="block text-xs font-medium text-[#09090B]">
                6-digit code
              </label>
              <p id={otpHintId} className="text-[11px] text-[#71717A]">
                Signed in as <span className="font-medium text-[#09090B]">{username}</span>
              </p>
              <input
                id={otpId}
                name="otp"
                type="text"
                inputMode="numeric"
                autoComplete="one-time-code"
                maxLength={6}
                pattern="\d{6}"
                required
                aria-describedby={otpHintId}
                value={otp}
                onChange={(event) => {
                  const digits = event.target.value.replace(/\D/g, '').slice(0, 6);
                  setOtp(digits);
                  if (error) setError(null);
                }}
                placeholder="000000"
                className="w-full rounded-lg border border-[#E4E4E7] bg-white px-3 py-2 text-center text-lg font-semibold tracking-[0.35em] text-[#09090B] placeholder:text-[#D4D4D8] tabular-nums hover:border-[#D4D4D8] focus:border-[#2563EB] transition-colors"
              />
            </div>

            <button
              type="submit"
              disabled={isSubmitting}
              className="w-full inline-flex items-center justify-center gap-1.5 rounded-lg bg-[#18181B] px-4 py-2 text-sm font-medium text-white hover:bg-[#27272A] disabled:opacity-70 transition-colors"
            >
              {isSubmitting ? (
                <>
                  <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />
                  Signing in…
                </>
              ) : (
                'Verify & Sign In'
              )}
            </button>

            <button
              type="button"
              disabled={isSubmitting}
              onClick={() => {
                setStep('credentials');
                setOtp('');
                setError(null);
              }}
              className="w-full inline-flex items-center justify-center gap-1.5 rounded-lg border border-[#E4E4E7] bg-white px-3 py-1.5 text-xs font-medium text-[#52525B] hover:bg-[#FAFAFA] hover:text-[#09090B] transition-colors"
            >
              <ArrowLeft className="h-3.5 w-3.5" aria-hidden="true" />
              Back to credentials
            </button>
          </form>
        )}
      </div>
    </main>
  );
}
