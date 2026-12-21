import { Clock, Github } from 'lucide-react';

import type { PipelineRunData, SystemStatus } from '../types/demo';
import { formatDuration, formatTimestamp } from '../utils/format';

const GITHUB_URL = 'https://github.com/markoseledets-svg/ai-driven-job-hunter';

const STATUS_CONFIG: Record<
  SystemStatus,
  { label: string; dotColor: string; textColor: string; borderColor: string }
> = {
  operational: {
    label: 'Operational',
    dotColor: '#16A34A',
    textColor: '#15803D',
    borderColor: '#E4E4E7',
  },
  degraded: {
    label: 'Degraded',
    dotColor: '#D97706',
    textColor: '#B45309',
    borderColor: '#E4E4E7',
  },
  idle: {
    label: 'Idle',
    dotColor: '#71717A',
    textColor: '#52525B',
    borderColor: '#E4E4E7',
  },
};

interface TopStatusBarProps {
  systemStatus: SystemStatus;
  lastRun: PipelineRunData | null;
  isLoading: boolean;
  isMock: boolean;
}

export function TopStatusBar({
  systemStatus,
  lastRun,
  isLoading,
  isMock,
}: TopStatusBarProps) {
  const statusMeta = STATUS_CONFIG[systemStatus];
  const lastRunTimestamp = lastRun?.finished_at ?? lastRun?.started_at ?? null;

  return (
    <header className="bg-white border-b border-[#E4E4E7]">
      <div className="max-w-5xl mx-auto px-4 sm:px-6 py-3.5 flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-3">
          <h1 className="text-base font-semibold tracking-tight text-[#09090B]">
            AI Job Hunter
          </h1>

          <span
            className="inline-flex items-center gap-1.5 rounded-full border bg-white px-2.5 py-0.5 text-xs font-medium"
            style={{
              borderColor: statusMeta.borderColor,
              color: isLoading ? '#71717A' : statusMeta.textColor,
            }}
          >
            <span
              className="h-2 w-2 rounded-full shrink-0"
              style={{ backgroundColor: isLoading ? '#D4D4D8' : statusMeta.dotColor }}
              aria-hidden="true"
            />
            {isLoading ? 'Checking…' : statusMeta.label}
          </span>

          {!isLoading && isMock && (
            <span className="inline-flex items-center rounded-full border border-[#E4E4E7] bg-[#FAFAFA] px-2 py-0.5 text-[11px] font-medium text-[#71717A]">
              Demo data
            </span>
          )}
        </div>

        <div className="flex flex-wrap items-center gap-3">
          <div className="flex items-center gap-1.5 text-xs text-[#71717A] tabular-nums">
            <Clock className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
            {isLoading ? (
              <span>Loading last run…</span>
            ) : lastRun ? (
              <span>
                Last run: {formatTimestamp(lastRunTimestamp)}
                <span className="mx-1.5 text-[#D4D4D8]" aria-hidden="true">
                  |
                </span>
                Duration: {formatDuration(lastRun.duration_seconds)}
              </span>
            ) : (
              <span>No pipeline runs yet</span>
            )}
          </div>

          <nav aria-label="Project links" className="flex items-center gap-2">
            <a
              href={GITHUB_URL}
              target="_blank"
              rel="noopener noreferrer"
              className="inline-flex items-center gap-1.5 rounded-lg border border-[#E4E4E7] bg-white px-2.5 py-1.5 text-xs font-medium text-[#09090B] hover:bg-[#FAFAFA] hover:border-[#D4D4D8] transition-colors"
            >
              <Github className="h-3.5 w-3.5 text-[#71717A]" aria-hidden="true" />
              GitHub
            </a>
          </nav>
        </div>
      </div>
    </header>
  );
}
