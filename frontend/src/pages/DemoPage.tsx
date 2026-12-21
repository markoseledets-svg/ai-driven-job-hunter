import { useCallback, useEffect, useState } from 'react';

import { fetchPublicMetrics, MOCK_PUBLIC_DATA } from '../api/demo';
import { FitCheckWidget } from '../components/FitCheckWidget';
import { PipelineTelemetry } from '../components/PipelineTelemetry';
import { ResumeDrawer } from '../components/ResumeDrawer';
import { TopStatusBar } from '../components/TopStatusBar';
import type { PublicDataResponse } from '../types/demo';

export function DemoPage() {
  const [data, setData] = useState<PublicDataResponse>(MOCK_PUBLIC_DATA);
  const [isMock, setIsMock] = useState(false);
  const [isLoading, setIsLoading] = useState(true);
  const [isRefreshing, setIsRefreshing] = useState(false);
  const [isResumeOpen, setIsResumeOpen] = useState(false);

  const loadMetrics = useCallback(async (signal?: AbortSignal, refresh = false) => {
    if (refresh) {
      setIsRefreshing(true);
    }
    try {
      const result = await fetchPublicMetrics(signal);
      setData(result.data);
      setIsMock(result.isMock);
    } catch {
      // Request was aborted during unmount or refresh cancellation.
    } finally {
      if (!signal?.aborted) {
        setIsLoading(false);
        setIsRefreshing(false);
      }
    }
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    void loadMetrics(controller.signal, false);
    return () => controller.abort();
  }, [loadMetrics]);

  return (
    <div className="min-h-dvh bg-[#FAFAFA] text-[#09090B] flex flex-col">
      <TopStatusBar
        systemStatus={data.system_status}
        lastRun={data.last_run}
        isLoading={isLoading}
        isMock={isMock}
      />

      <main className="w-full max-w-5xl mx-auto px-4 sm:px-6 py-5 space-y-5 flex-1">
        <PipelineTelemetry
          metrics={data.metrics}
          isLoading={isLoading}
          isRefreshing={isRefreshing}
          onRefresh={() => void loadMetrics(undefined, true)}
        />

        <FitCheckWidget onOpenResume={() => setIsResumeOpen(true)} />
      </main>

      <footer className="border-t border-[#E4E4E7] bg-white">
        <div className="max-w-5xl mx-auto px-4 sm:px-6 py-3 flex flex-wrap items-center justify-between gap-2 text-xs text-[#71717A]">
          <span>AI Job Hunter · Public pipeline status and interactive fit demo</span>
          <span>Read-only public telemetry · no internal logs exposed</span>
        </div>
      </footer>

      <ResumeDrawer open={isResumeOpen} onClose={() => setIsResumeOpen(false)} />
    </div>
  );
}
