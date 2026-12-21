import { useCallback, useEffect, useState } from 'react';
import { ChevronLeft, ChevronRight, RefreshCw } from 'lucide-react';

import {
  getErrorMessage,
  isAbortError,
  isUnauthorizedError,
  listPipelineRuns,
} from '../../api/admin';
import type { PipelineRun } from '../../types/admin';
import { formatDuration, formatNumber } from '../../utils/format';
import { AdminDrawer } from '../components/AdminDrawer';
import { ErrorBanner } from '../components/ErrorBanner';
import {
  computeDurationSeconds,
  formatAdminDateTime,
  getRunStatusStyle,
} from '../utils';

const RUN_STATUS_FILTERS = ['all', 'success', 'partial_error', 'failed', 'running'] as const;
const PAGE_SIZE = 20;

interface RunsViewProps {
  onUnauthorized: () => void;
}

export function RunsView({ onUnauthorized }: RunsViewProps) {
  const [statusFilter, setStatusFilter] = useState<string>('all');
  const [offset, setOffset] = useState(0);
  const [runs, setRuns] = useState<PipelineRun[]>([]);
  const [total, setTotal] = useState(0);
  const [isLoading, setIsLoading] = useState(true);
  const [isRefreshing, setIsRefreshing] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [selectedRun, setSelectedRun] = useState<PipelineRun | null>(null);

  const loadRuns = useCallback(
    async (signal?: AbortSignal, refresh = false) => {
      if (refresh) {
        setIsRefreshing(true);
      } else {
        setIsLoading(true);
      }
      setError(null);
      try {
        const res = await listPipelineRuns(
          {
            status: statusFilter === 'all' ? undefined : statusFilter,
            limit: PAGE_SIZE,
            offset,
          },
          signal,
        );
        setRuns(res.items);
        setTotal(res.total);
      } catch (err) {
        if (isAbortError(err)) {
          return;
        }
        if (isUnauthorizedError(err)) {
          onUnauthorized();
          return;
        }
        setError(getErrorMessage(err, 'Failed to load pipeline runs.'));
      } finally {
        if (!signal?.aborted) {
          setIsLoading(false);
          setIsRefreshing(false);
        }
      }
    },
    [statusFilter, offset, onUnauthorized],
  );

  useEffect(() => {
    const controller = new AbortController();
    void loadRuns(controller.signal, false);
    return () => controller.abort();
  }, [loadRuns]);

  const rangeStart = total === 0 ? 0 : offset + 1;
  const rangeEnd = Math.min(offset + runs.length, total);

  return (
    <section aria-labelledby="runs-heading" className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1
            id="runs-heading"
            className="text-lg font-semibold tracking-tight text-[#09090B]"
          >
            Pipeline Runs
          </h1>
          <p className="text-xs text-[#71717A] mt-0.5 tabular-nums">
            {isLoading ? 'Loading run history…' : `${formatNumber(total)} recorded executions`}
          </p>
        </div>

        <button
          type="button"
          onClick={() => void loadRuns(undefined, true)}
          disabled={isRefreshing || isLoading}
          className="inline-flex items-center gap-1.5 rounded-lg border border-[#E4E4E7] bg-white px-3 py-1.5 text-xs font-medium text-[#09090B] hover:bg-[#FAFAFA] disabled:opacity-60 transition-colors"
        >
          <RefreshCw
            className={`h-3.5 w-3.5 text-[#71717A] ${isRefreshing ? 'animate-spin' : ''}`}
            aria-hidden="true"
          />
          Refresh
        </button>
      </div>

      {/* Status filter */}
      <div className="flex flex-wrap items-center gap-1.5">
        {RUN_STATUS_FILTERS.map((key) => {
          const active = statusFilter === key;
          const label = key === 'all' ? 'All' : key;
          return (
            <button
              key={key}
              type="button"
              aria-pressed={active}
              onClick={() => {
                setOffset(0);
                setStatusFilter(key);
              }}
              className={`rounded-full border px-3 py-1 text-xs font-medium transition-colors ${
                active
                  ? 'border-[#18181B] bg-[#18181B] text-white'
                  : 'border-[#E4E4E7] bg-white text-[#52525B] hover:border-[#D4D4D8] hover:text-[#09090B]'
              }`}
            >
              {label}
            </button>
          );
        })}
      </div>

      {error && (
        <ErrorBanner message={error} onRetry={() => void loadRuns(undefined, true)} />
      )}

      <div className="rounded-lg border border-[#E4E4E7] bg-white overflow-hidden">
        <div
          tabIndex={0}
          role="region"
          aria-label="Pipeline runs table"
          className="overflow-x-auto"
        >
          <table className="w-full text-left border-collapse">
            <thead>
              <tr className="border-b border-[#E4E4E7] bg-[#FAFAFA] text-[11px] font-medium uppercase tracking-wide text-[#71717A]">
                <th scope="col" className="px-4 py-2.5">Started</th>
                <th scope="col" className="px-3 py-2.5">Duration</th>
                <th scope="col" className="px-3 py-2.5">Status</th>
                <th scope="col" className="px-3 py-2.5 text-right">Fetched</th>
                <th scope="col" className="px-3 py-2.5 text-right">Deduped</th>
                <th scope="col" className="px-3 py-2.5 text-right">Prefilt.</th>
                <th scope="col" className="px-3 py-2.5 text-right">Scored</th>
                <th scope="col" className="px-3 py-2.5 text-right">Notified</th>
                <th scope="col" className="px-3 py-2.5 text-right">Tokens</th>
                <th scope="col" className="px-4 py-2.5 text-right">Log</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[#E4E4E7] text-sm">
              {isLoading ? (
                Array.from({ length: 6 }).map((_, idx) => (
                  <tr key={idx}>
                    {Array.from({ length: 10 }).map((__, cellIdx) => (
                      <td key={cellIdx} className="px-3 py-3">
                        <div className="h-4 w-12 rounded bg-[#F4F4F5]" />
                      </td>
                    ))}
                  </tr>
                ))
              ) : runs.length === 0 ? (
                <tr>
                  <td colSpan={10} className="px-4 py-12 text-center text-sm text-[#71717A]">
                    No pipeline runs recorded for this filter.
                  </td>
                </tr>
              ) : (
                runs.map((run) => {
                  const style = getRunStatusStyle(run.status);
                  const duration = computeDurationSeconds(run.started_at, run.finished_at);
                  return (
                    <tr
                      key={run.id}
                      onClick={() => setSelectedRun(run)}
                      className="cursor-pointer hover:bg-[#FAFAFA] transition-colors"
                    >
                      <td className="px-4 py-2.5 whitespace-nowrap text-xs font-medium text-[#09090B] tabular-nums">
                        {formatAdminDateTime(run.started_at)}
                      </td>
                      <td className="px-3 py-2.5 whitespace-nowrap text-xs text-[#52525B] tabular-nums">
                        {formatDuration(duration)}
                      </td>
                      <td className="px-3 py-2.5 whitespace-nowrap">
                        <span
                          className="inline-flex items-center gap-1.5 rounded-full border px-2 py-0.5 text-[11px] font-medium"
                          style={{
                            color: style.text,
                            backgroundColor: style.bg,
                            borderColor: style.border,
                          }}
                        >
                          <span
                            className="h-1.5 w-1.5 rounded-full"
                            style={{ backgroundColor: style.dot }}
                            aria-hidden="true"
                          />
                          {run.status}
                        </span>
                      </td>
                      <td className="px-3 py-2.5 text-right whitespace-nowrap text-xs text-[#09090B] tabular-nums">
                        {formatNumber(run.fetched_count)}
                      </td>
                      <td className="px-3 py-2.5 text-right whitespace-nowrap text-xs text-[#52525B] tabular-nums">
                        {formatNumber(run.deduped_count)}
                      </td>
                      <td className="px-3 py-2.5 text-right whitespace-nowrap text-xs text-[#52525B] tabular-nums">
                        {formatNumber(run.prefiltered_count)}
                      </td>
                      <td className="px-3 py-2.5 text-right whitespace-nowrap text-xs font-medium text-[#09090B] tabular-nums">
                        {formatNumber(run.ai_scored_count)}
                      </td>
                      <td className="px-3 py-2.5 text-right whitespace-nowrap text-xs font-medium text-[#09090B] tabular-nums">
                        {formatNumber(run.notified_count)}
                      </td>
                      <td className="px-3 py-2.5 text-right whitespace-nowrap text-xs text-[#52525B] tabular-nums">
                        {formatNumber(run.estimated_tokens)}
                      </td>
                      <td className="px-4 py-2.5 text-right whitespace-nowrap">
                        <button
                          type="button"
                          onClick={(event) => {
                            event.stopPropagation();
                            setSelectedRun(run);
                          }}
                          className="rounded-md border border-[#E4E4E7] bg-white px-2.5 py-1 text-xs font-medium text-[#09090B] hover:bg-[#F4F4F5] transition-colors"
                        >
                          View
                        </button>
                      </td>
                    </tr>
                  );
                })
              )}
            </tbody>
          </table>
        </div>

        {/* Pagination */}
        <div className="flex flex-wrap items-center justify-between gap-2 border-t border-[#E4E4E7] bg-[#FAFAFA] px-4 py-2.5 text-xs text-[#71717A]">
          <span className="tabular-nums">
            Showing {formatNumber(rangeStart)}–{formatNumber(rangeEnd)} of {formatNumber(total)}
          </span>
          <div className="flex items-center gap-1.5">
            <button
              type="button"
              disabled={offset === 0 || isLoading}
              onClick={() => setOffset((prev) => Math.max(0, prev - PAGE_SIZE))}
              className="inline-flex items-center gap-1 rounded-md border border-[#E4E4E7] bg-white px-2.5 py-1 font-medium text-[#09090B] hover:bg-[#F4F4F5] disabled:opacity-50"
            >
              <ChevronLeft className="h-3.5 w-3.5" aria-hidden="true" />
              Previous
            </button>
            <button
              type="button"
              disabled={offset + PAGE_SIZE >= total || isLoading}
              onClick={() => setOffset((prev) => prev + PAGE_SIZE)}
              className="inline-flex items-center gap-1 rounded-md border border-[#E4E4E7] bg-white px-2.5 py-1 font-medium text-[#09090B] hover:bg-[#F4F4F5] disabled:opacity-50"
            >
              Next
              <ChevronRight className="h-3.5 w-3.5" aria-hidden="true" />
            </button>
          </div>
        </div>
      </div>

      {/* Run Detail Drawer */}
      <AdminDrawer
        open={selectedRun !== null}
        onClose={() => setSelectedRun(null)}
        title="Pipeline Run Details"
        subtitle={selectedRun ? selectedRun.id : undefined}
      >
        {selectedRun && (
          <div className="space-y-5">
            <div className="grid grid-cols-2 gap-3 rounded-lg border border-[#E4E4E7] bg-[#FAFAFA] p-3 text-xs">
              <div>
                <span className="text-[#71717A] block">Status</span>
                <span className="inline-flex items-center gap-1.5 mt-1 font-medium text-[#09090B]">
                  <span
                    className="h-2 w-2 rounded-full"
                    style={{ backgroundColor: getRunStatusStyle(selectedRun.status).dot }}
                    aria-hidden="true"
                  />
                  {selectedRun.status}
                </span>
              </div>
              <div>
                <span className="text-[#71717A] block">Duration</span>
                <span className="text-sm font-semibold text-[#09090B] tabular-nums">
                  {formatDuration(
                    computeDurationSeconds(selectedRun.started_at, selectedRun.finished_at),
                  )}
                </span>
              </div>
              <div>
                <span className="text-[#71717A] block">Started</span>
                <span className="text-[#09090B] tabular-nums">
                  {formatAdminDateTime(selectedRun.started_at)}
                </span>
              </div>
              <div>
                <span className="text-[#71717A] block">Finished</span>
                <span className="text-[#09090B] tabular-nums">
                  {formatAdminDateTime(selectedRun.finished_at)}
                </span>
              </div>
            </div>

            <div className="grid grid-cols-2 sm:grid-cols-3 gap-2.5">
              {[
                ['Fetched', selectedRun.fetched_count],
                ['Deduped', selectedRun.deduped_count],
                ['Prefiltered', selectedRun.prefiltered_count],
                ['AI Scored', selectedRun.ai_scored_count],
                ['Notified', selectedRun.notified_count],
                ['Tokens', selectedRun.estimated_tokens],
              ].map(([label, value]) => (
                <div
                  key={label as string}
                  className="rounded-lg border border-[#E4E4E7] bg-white p-3"
                >
                  <span className="text-[11px] text-[#71717A] block">{label}</span>
                  <span className="text-lg font-semibold text-[#09090B] tabular-nums">
                    {formatNumber(value as number)}
                  </span>
                </div>
              ))}
            </div>

            <div className="space-y-1.5">
              <h2 className="text-xs font-semibold uppercase tracking-wide text-[#71717A]">
                Error Log
              </h2>
              {selectedRun.error_log ? (
                <pre className="max-h-72 overflow-auto rounded-lg border border-[#FECACA] bg-[#FEF2F2] p-3 text-xs leading-relaxed text-[#991B1B] font-mono whitespace-pre-wrap break-words">
                  {selectedRun.error_log}
                </pre>
              ) : (
                <p className="rounded-lg border border-[#E4E4E7] bg-[#FAFAFA] px-3 py-2.5 text-xs text-[#71717A]">
                  No errors recorded for this run.
                </p>
              )}
            </div>
          </div>
        )}
      </AdminDrawer>
    </section>
  );
}
