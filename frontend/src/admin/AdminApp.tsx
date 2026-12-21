import { useCallback, useEffect, useState } from 'react';
import {
  Activity,
  Briefcase,
  Loader2,
  LogOut,
  SlidersHorizontal,
  UserCog,
} from 'lucide-react';
import { Navigate, NavLink, Route, Routes } from 'react-router-dom';

import {
  adminLogout,
  checkAdminSession,
  getErrorMessage,
  isAbortError,
  isUnauthorizedError,
} from '../api/admin';
import { ErrorBanner } from './components/ErrorBanner';
import { LoginScreen } from './components/LoginScreen';
import { CalibrationView } from './views/CalibrationView';
import { ProfileView } from './views/ProfileView';
import { RunsView } from './views/RunsView';
import { VacanciesView } from './views/VacanciesView';

type AuthState = 'checking' | 'unauthenticated' | 'authenticated';

const NAV_ITEMS = [
  { to: '/admin/vacancies', label: 'Vacancies', icon: Briefcase },
  { to: '/admin/profile', label: 'Profile', icon: UserCog },
  { to: '/admin/calibration', label: 'Calibration', icon: SlidersHorizontal },
  { to: '/admin/runs', label: 'Pipeline Runs', icon: Activity },
] as const;

export default function AdminApp() {
  const [authState, setAuthState] = useState<AuthState>('checking');
  const [sessionNotice, setSessionNotice] = useState<string | null>(null);
  const [logoutError, setLogoutError] = useState<string | null>(null);
  const [isLoggingOut, setIsLoggingOut] = useState(false);

  const verifySession = useCallback(async (signal?: AbortSignal) => {
    setAuthState('checking');
    try {
      const status = await checkAdminSession(signal);
      setAuthState(status.authenticated ? 'authenticated' : 'unauthenticated');
      if (status.authenticated) {
        setSessionNotice(null);
      }
    } catch (err) {
      if (isAbortError(err)) {
        return;
      }
      if (isUnauthorizedError(err)) {
        setAuthState('unauthenticated');
        return;
      }
      setSessionNotice(getErrorMessage(err, 'Unable to verify session.'));
      setAuthState('unauthenticated');
    }
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    void verifySession(controller.signal);
    return () => controller.abort();
  }, [verifySession]);

  const handleUnauthorized = useCallback(() => {
    setSessionNotice('Your session expired. Please sign in again.');
    setAuthState('unauthenticated');
  }, []);

  const handleAuthenticated = useCallback(() => {
    setSessionNotice(null);
    setLogoutError(null);
    setAuthState('authenticated');
  }, []);

  const handleLogout = async () => {
    if (isLoggingOut) {
      return;
    }
    setIsLoggingOut(true);
    setLogoutError(null);
    try {
      await adminLogout();
      setSessionNotice('Signed out.');
      setAuthState('unauthenticated');
    } catch (err) {
      if (isUnauthorizedError(err)) {
        setSessionNotice('Signed out.');
        setAuthState('unauthenticated');
        return;
      }
      setLogoutError(getErrorMessage(err, 'Failed to sign out.'));
    } finally {
      setIsLoggingOut(false);
    }
  };

  if (authState === 'checking') {
    return (
      <main className="min-h-dvh bg-[#FAFAFA] text-[#71717A] flex items-center justify-center p-6 text-sm gap-2">
        <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />
        Checking admin session…
      </main>
    );
  }

  if (authState === 'unauthenticated') {
    return (
      <LoginScreen
        onAuthenticated={handleAuthenticated}
        sessionNotice={sessionNotice}
      />
    );
  }

  return (
    <div className="min-h-dvh bg-[#FAFAFA] text-[#09090B] flex flex-col md:flex-row">
      <aside className="md:w-56 md:shrink-0 bg-white border-b md:border-b-0 md:border-r border-[#E4E4E7] flex flex-col">
        <div className="px-4 py-4 border-b border-[#E4E4E7] flex items-center justify-between md:block">
          <div className="text-sm font-semibold tracking-tight text-[#09090B]">
            AI Job Hunter
          </div>
          <div className="text-[11px] font-medium text-[#71717A] mt-0.5">
            Admin Workspace
          </div>
        </div>

        <nav
          aria-label="Admin navigation"
          className="flex md:flex-col gap-1 p-2.5 overflow-x-auto md:flex-1"
        >
          {NAV_ITEMS.map(({ to, label, icon: Icon }) => (
            <NavLink
              key={to}
              to={to}
              className={({ isActive }) =>
                `inline-flex items-center gap-2 rounded-lg px-3 py-2 text-xs font-medium whitespace-nowrap transition-colors ${
                  isActive
                    ? 'bg-[#EFF6FF] text-[#2563EB] border border-[#BFDBFE]'
                    : 'text-[#52525B] border border-transparent hover:bg-[#FAFAFA] hover:text-[#09090B]'
                }`
              }
            >
              <Icon className="h-4 w-4 shrink-0" aria-hidden="true" />
              {label}
            </NavLink>
          ))}
        </nav>

        <div className="p-2.5 border-t border-[#E4E4E7]">
          <button
            type="button"
            disabled={isLoggingOut}
            onClick={() => void handleLogout()}
            className="w-full inline-flex items-center gap-2 rounded-lg border border-transparent px-3 py-2 text-xs font-medium text-[#52525B] hover:bg-[#FAFAFA] hover:text-[#09090B] disabled:opacity-60 transition-colors"
          >
            {isLoggingOut ? (
              <Loader2 className="h-4 w-4 animate-spin shrink-0" aria-hidden="true" />
            ) : (
              <LogOut className="h-4 w-4 shrink-0" aria-hidden="true" />
            )}
            Logout
          </button>
        </div>
      </aside>

      <main className="flex-1 min-w-0 p-4 sm:p-6 space-y-4">
        {logoutError && (
          <ErrorBanner message={logoutError} onDismiss={() => setLogoutError(null)} />
        )}

        <Routes>
          <Route index element={<Navigate to="/admin/vacancies" replace />} />
          <Route
            path="vacancies"
            element={<VacanciesView onUnauthorized={handleUnauthorized} />}
          />
          <Route
            path="profile"
            element={<ProfileView onUnauthorized={handleUnauthorized} />}
          />
          <Route
            path="calibration"
            element={<CalibrationView onUnauthorized={handleUnauthorized} />}
          />
          <Route
            path="runs"
            element={<RunsView onUnauthorized={handleUnauthorized} />}
          />
          <Route path="*" element={<Navigate to="/admin/vacancies" replace />} />
        </Routes>
      </main>
    </div>
  );
}
