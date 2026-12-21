import { lazy, Suspense } from 'react';
import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom';

import { DemoPage } from './pages/DemoPage';

const AdminApp = lazy(() => import('./admin/AdminApp'));

function AdminFallback() {
  return (
    <main className="min-h-dvh bg-[#FAFAFA] text-[#71717A] flex items-center justify-center p-6 text-sm">
      Loading workspace…
    </main>
  );
}

export function App() {
  return (
    <BrowserRouter>
      <Routes>
        <Route path="/" element={<DemoPage />} />
        <Route
          path="/admin/*"
          element={
            <Suspense fallback={<AdminFallback />}>
              <AdminApp />
            </Suspense>
          }
        />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    </BrowserRouter>
  );
}
