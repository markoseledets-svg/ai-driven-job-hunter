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

export interface FitAnalysisResult {
  score: number;
  verdict: string;
  matchedSkills: string[];
  gaps: string[];
}

export interface SampleJob {
  id: string;
  label: string;
  text: string;
}

export interface PublicResumeProfile {
  name: string;
  headline: string;
  location: string;
  availability: string;
  summary: string;
  coreSkills: string[];
  experienceHighlights: string[];
  architectureFocus: string[];
}
