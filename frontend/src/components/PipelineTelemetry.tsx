import { RefreshCw } from 'lucide-react';

import type { MetricsData } from '../types/demo';
import { formatNumber, formatPercent } from '../utils/format';

const ACTIVE_SOURCES = ['Djinni', 'DOU', 'LinkedIn', 'Work.ua', 'Robota.ua'] as const;

interface PipelineTelemetryProps {
  metrics: MetricsData;
  isLoading: boolean;
  isRefreshing: boolean;
  onRefresh: () => void;
}

interface FunnelStage {
  id: string;
  label: string;
  description: string;
  count: number;
  conversionText: string;
  barColor: string;
}

export function PipelineTelemetry({
  metrics,
  isLoading,
  isRefreshing,
  onRefresh,
}: PipelineTelemetryProps) {
  const totalFetched = metrics.total_fetched;

  const stages: FunnelStage[] = [
    {
      id: 'fetched',
      label: 'Fetched',
      description: 'Raw vacancies ingested from RSS & email feeds',
      count: metrics.total_fetched,
      conversionText: totalFetched > 0 ? '100% baseline' : '0%',
      barColor: '#18181B',
    },
    {
      id: 'deduped',
      label: 'Deduplicated',
      description: 'Exact and hash duplicates removed before processing',
      count: metrics.total_deduped,
      conversionText: `${formatPercent(metrics.total_deduped, totalFetched)} dropped`,
      barColor: '#71717A',
    },
    {
      id: 'prefiltered',
      label: 'Prefiltered',
      description: 'Filtered by deterministic rules before LLM calls',
      count: metrics.total_prefiltered,
      conversionText: `${formatPercent(metrics.total_prefiltered, totalFetched)} skipped`,
      barColor: '#52525B',
    },
    {
      id: 'ai-scored',
      label: 'AI Scored',
      description: 'Evaluated by LLM with calibration examples',
      count: metrics.total_ai_scored,
      conversionText: `${formatPercent(metrics.total_ai_scored, totalFetched)} of fetched`,
      barColor: '#27272A',
    },
    {
      id: 'notified',
      label: 'Notified',
      description: 'High-fit matches delivered via Telegram alerts',
      count: metrics.total_notified,
      conversionText:
        metrics.total_ai_scored > 0
          ? `${formatPercent(metrics.total_notified, metrics.total_ai_scored)} of scored · ${formatPercent(metrics.total_notified, totalFetched)} total`
          : '0% of scored',
      barColor: '#16A34A',
    },
  ];

  const kpis = [
    {
      id: 'filtered-before-ai',
      label: 'Filtered before AI',
      value: `${metrics.skipped_percent}%`,
      hint: 'Deduped + prefiltered share of total fetched',
    },
    {
      id: 'estimated-tokens',
      label: 'Estimated Tokens',
      value: formatNumber(metrics.total_estimated_tokens),
      hint: 'Cumulative LLM scoring tokens processed',
    },
    {
      id: 'total-runs',
      label: 'Total Runs',
      value: formatNumber(metrics.total_runs),
      hint: 'Completed and recorded pipeline executions',
    },
  ];

  return (
    <section aria-labelledby="telemetry-heading" className="space-y-3">
      <div className="space-y-2">
        <div className="flex items-center justify-between gap-3">
          <div>
            <h2
              id="telemetry-heading"
              className="text-sm font-semibold tracking-tight text-[#09090B]"
            >
              Pipeline Telemetry &amp; Funnel
            </h2>
            <p className="text-xs text-[#71717A] mt-0.5">
              Aggregate throughput across all automated scraping, filtering, and AI scoring runs.
            </p>
          </div>

          <button
            type="button"
            onClick={onRefresh}
            disabled={isRefreshing}
            className="inline-flex items-center gap-1.5 rounded-lg border border-[#E4E4E7] bg-white px-2.5 py-1.5 text-xs font-medium text-[#09090B] hover:bg-[#FAFAFA] hover:border-[#D4D4D8] disabled:opacity-60 transition-colors shrink-0"
          >
            <RefreshCw
              className={`h-3.5 w-3.5 text-[#71717A] ${isRefreshing ? 'animate-spin' : ''}`}
              aria-hidden="true"
            />
            Refresh
          </button>
        </div>

        <div className="flex flex-wrap items-center gap-1.5">
          <span className="text-[11px] font-medium text-[#71717A] mr-0.5">
            Active sources:
          </span>
          <ul className="flex flex-wrap items-center gap-1.5" aria-label="Active job sources">
            {ACTIVE_SOURCES.map((source) => (
              <li
                key={source}
                className="inline-flex items-center rounded-full border border-[#E4E4E7] bg-[#FAFAFA] px-2 py-0.5 text-[11px] font-medium text-[#52525B]"
              >
                {source}
              </li>
            ))}
          </ul>
        </div>
      </div>

      <div className="bg-white border border-[#E4E4E7] rounded-lg p-4">
        {isLoading ? (
          <div className="space-y-3" aria-label="Loading pipeline funnel">
            {stages.map((stage) => (
              <div key={stage.id} className="space-y-1.5">
                <div className="flex items-center justify-between">
                  <div className="h-3.5 w-32 rounded bg-[#F4F4F5]" />
                  <div className="h-3.5 w-20 rounded bg-[#F4F4F5]" />
                </div>
                <div className="h-2 w-full rounded bg-[#F4F4F5]" />
              </div>
            ))}
          </div>
        ) : (
          <ol className="space-y-2.5" aria-label="Pipeline conversion funnel">
            {stages.map((stage) => {
              const rawPercent = totalFetched > 0 ? (stage.count / totalFetched) * 100 : 0;
              const widthPercent =
                stage.count > 0 ? Math.max(2.5, Math.min(100, rawPercent)) : 0;

              return (
                <li key={stage.id}>
                  <div className="flex flex-col sm:flex-row sm:items-baseline sm:justify-between gap-1 mb-1">
                    <div className="flex flex-wrap items-baseline gap-x-2">
                      <span className="text-sm font-medium text-[#09090B]">
                        {stage.label}
                      </span>
                      <span className="text-xs text-[#71717A]">{stage.description}</span>
                    </div>

                    <div className="flex items-baseline gap-2.5 shrink-0 tabular-nums">
                      <span className="text-sm font-semibold text-[#09090B]">
                        {formatNumber(stage.count)}
                      </span>
                      <span className="text-xs text-[#71717A] min-w-[7rem] sm:text-right">
                        {stage.conversionText}
                      </span>
                    </div>
                  </div>

                  <div className="h-2 w-full rounded bg-[#F4F4F5] overflow-hidden">
                    <div
                      className="h-full rounded transition-[width] duration-300"
                      style={{
                        width: `${widthPercent}%`,
                        backgroundColor: stage.barColor,
                      }}
                    />
                  </div>
                </li>
              );
            })}
          </ol>
        )}
      </div>

      <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
        {kpis.map((kpi) => (
          <div
            key={kpi.id}
            className="bg-white border border-[#E4E4E7] rounded-lg p-3.5 flex flex-col justify-between"
          >
            <span className="text-xs font-medium text-[#71717A]">{kpi.label}</span>
            {isLoading ? (
              <div className="mt-2 h-7 w-24 rounded bg-[#F4F4F5]" />
            ) : (
              <span className="mt-1 text-2xl font-semibold tracking-tight text-[#09090B] tabular-nums">
                {kpi.value}
              </span>
            )}
            <span className="mt-0.5 text-[11px] text-[#71717A]">{kpi.hint}</span>
          </div>
        ))}
      </div>
    </section>
  );
}
