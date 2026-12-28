// Auth
export interface AuthStatusResponse {
  authenticated: boolean;
}

export interface LoginResponse {
  otp_required: boolean;
}

export interface LoginPayload {
  admin_username: string;
  admin_password: string;
}

export interface OtpPayload {
  otp: string;
}

// Vacancies
export type VacancyStatus =
  | 'NEW'
  | 'PREFILTERED'
  | 'SCORED'
  | 'NOTIFIED'
  | 'SKIPPED'
  | 'APPLIED';

export type UpdatableVacancyStatus = 'APPLIED' | 'SKIPPED' | 'NEW';

export type VacancySortBy = 'fetched_at' | 'scored_at' | 'ai_score';
export type SortOrder = 'asc' | 'desc';

export interface VacancyListQueryParams {
  status?: VacancyStatus[];
  source?: string;
  min_score?: number;
  max_score?: number;
  search?: string;
  sort_by?: VacancySortBy;
  sort_order?: SortOrder;
  limit?: number;
  offset?: number;
}

export interface VacancyListItem {
  id: string;
  pipeline_id: string | null;
  source: string;
  canonical_url: string;
  title: string;
  company: string;
  location_or_remote: string | null;
  salary_raw: string | null;
  partial_data: boolean;
  status: VacancyStatus;
  ai_score: number | null;
  ai_summary: string | null;
  matched_skills: string[] | null;
  missing_skills: string[] | null;
  ai_model_used: string | null;
  fetched_at: string;
  scored_at: string | null;
}

export interface VacancyDetailResponse extends VacancyListItem {
  external_id: string | null;
  description_raw: string;
}

export interface VacancyListResponse {
  items: VacancyListItem[];
  total: number;
  limit: number;
  offset: number;
}

// Candidate Profile
export type AllowedLanguage = 'en' | 'uk' | 'ru';

export interface PrefilterConfig {
  excluded_title_keywords: string[];
  excluded_description_keywords: string[];
  excluded_companies: string[];
  required_any_keywords: string[];
  allowed_languages: AllowedLanguage[];
}

export type PrefilterConfigUpdate = Partial<PrefilterConfig>;

export interface ProfileResponse {
  id: string;
  resume_text: string;
  public_resume_text: string | null;
  min_notify_score: number;
  prefilter_config: PrefilterConfig;
  updated_at: string;
}

export interface ProfileUpsertPayload {
  resume_text: string;
  public_resume_text?: string | null;
  min_notify_score: number;
  prefilter_config?: PrefilterConfig;
}

export interface ProfileUpdatePayload {
  resume_text?: string;
  public_resume_text?: string | null;
  min_notify_score?: number;
  prefilter_config?: PrefilterConfigUpdate;
}

// Calibration Examples
export interface CalibrationExample {
  id: string;
  title: string;
  description_snippet: string;
  expected_score: number;
  rationale: string;
  is_active: boolean;
  created_at: string;
}

export interface CalibrationCreatePayload {
  title: string;
  description_snippet: string;
  expected_score: number;
  rationale: string;
  is_active: boolean;
}

export type CalibrationUpdatePayload = Partial<CalibrationCreatePayload>;

// Pipeline Runs
export interface PipelineRun {
  id: string;
  started_at: string;
  finished_at: string | null;
  created_at: string;
  fetched_count: number;
  deduped_count: number;
  prefiltered_count: number;
  ai_scored_count: number;
  notified_count: number;
  estimated_tokens: number;
  status: string;
  error_log: string | null;
}

export interface PipelineRunListQueryParams {
  status?: string;
  limit?: number;
  offset?: number;
}

export interface PipelineRunListResponse {
  items: PipelineRun[];
  total: number;
  limit: number;
  offset: number;
}
