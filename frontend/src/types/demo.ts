export type SystemStatus = 'operational' | 'degraded' | 'idle';

export interface PipelineRunData {
  started_at: string | null;
  finished_at: string | null;
  duration_seconds: number | null;
}

export interface MetricsData {
  total_runs: number;
  total_fetched: number;
  total_deduped: number;
  total_prefiltered: number;
  total_ai_scored: number;
  total_notified: number;
  skipped_percent: number;
  total_estimated_tokens: number;
}

export interface PublicDataResponse {
  system_status: SystemStatus;
  last_run: PipelineRunData | null;
  metrics: MetricsData;
}

export interface PublicMetricsResult {
  data: PublicDataResponse;
  isMock: boolean;
}

export interface PublicFitApiResponse {
  score: number;
  verdict: string;
  matched_skills: string[];
  gaps: string[];
  remaining_checks: number;
  hourly_limit: number;
  cached: boolean;
  disclaimer: string;
}

export interface SampleFitPreview {
  score: number;
  verdict: string;
  matchedSkills: string[];
  gaps: string[];
}

export interface FitAnalysisResult {
  score: number;
  verdict: string;
  matchedSkills: string[];
  gaps: string[];
  remainingChecks: number | null;
  hourlyLimit: number | null;
  cached: boolean;
  isSample: boolean;
  disclaimer: string;
}

export interface SampleJob {
  id: string;
  label: string;
  text: string;
  preview: SampleFitPreview;
}
