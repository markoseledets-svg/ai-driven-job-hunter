import type {
  AuthStatusResponse,
  CalibrationCreatePayload,
  CalibrationExample,
  CalibrationUpdatePayload,
  LoginPayload,
  LoginResponse,
  OtpPayload,
  PipelineRun,
  PipelineRunListQueryParams,
  PipelineRunListResponse,
  ProfileResponse,
  ProfileUpdatePayload,
  ProfileUpsertPayload,
  UpdatableVacancyStatus,
  VacancyDetailResponse,
  VacancyListQueryParams,
  VacancyListResponse,
} from '../types/admin';

const API_BASE = (import.meta.env.VITE_API_BASE_URL ?? '').replace(/\/$/, '');

export interface ValidationDetail {
  loc: (string | number)[];
  msg: string;
  type: string;
}

interface BackendErrorEnvelope {
  error?: {
    code?: string;
    message?: string;
    details?: ValidationDetail[];
  };
}

export class AdminApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly retryAfter?: number;
  readonly details?: ValidationDetail[];

  constructor(
    message: string,
    options: {
      status: number;
      code: string;
      retryAfter?: number;
      details?: ValidationDetail[];
    },
  ) {
    super(message);
    this.name = 'AdminApiError';
    this.status = options.status;
    this.code = options.code;
    this.retryAfter = options.retryAfter;
    this.details = options.details;
  }
}

export function isUnauthorizedError(error: unknown): boolean {
  return error instanceof AdminApiError && error.status === 401;
}

export function isAbortError(error: unknown): boolean {
  return error instanceof DOMException && error.name === 'AbortError';
}

export function getErrorMessage(error: unknown, fallback = 'Request failed. Please try again.'): string {
  if (error instanceof AdminApiError) {
    return error.message;
  }
  if (error instanceof Error && error.message) {
    return error.message;
  }
  return fallback;
}

function formatValidationDetails(details: ValidationDetail[] | undefined): string | null {
  if (!details || details.length === 0) {
    return null;
  }
  const formatted = details
    .slice(0, 3)
    .map((item) => {
      const field = item.loc.filter((part) => part !== 'body' && part !== 'query').join('.');
      return field ? `${field}: ${item.msg}` : item.msg;
    })
    .join(' · ');
  return formatted || null;
}

function parseRetryAfter(headerValue: string | null): number | undefined {
  if (!headerValue) {
    return undefined;
  }
  const parsed = Number.parseInt(headerValue, 10);
  if (Number.isNaN(parsed) || parsed <= 0) {
    return undefined;
  }
  return parsed;
}

async function adminFetch<T>(
  path: string,
  init: RequestInit & { json?: unknown } = {},
): Promise<T> {
  const { json, headers: customHeaders, ...rest } = init;
  const headers = new Headers(customHeaders);
  headers.set('Accept', 'application/json');

  let body: BodyInit | null | undefined = rest.body;
  if (json !== undefined) {
    headers.set('Content-Type', 'application/json');
    body = JSON.stringify(json);
  }

  let response: Response;
  try {
    response = await fetch(`${API_BASE}${path}`, {
      ...rest,
      headers,
      body,
      credentials: 'include',
    });
  } catch (error) {
    if (isAbortError(error)) {
      throw error;
    }
    throw new AdminApiError(
      'Unable to reach the API server. Verify the backend is running on localhost:8000.',
      { status: 0, code: 'network_error' },
    );
  }

  if (!response.ok) {
    let payload: BackendErrorEnvelope | null = null;
    try {
      payload = (await response.json()) as BackendErrorEnvelope;
    } catch {
      payload = null;
    }

    const code = payload?.error?.code ?? `http_${response.status}`;
    const details = payload?.error?.details;
    const retryAfter = parseRetryAfter(response.headers.get('Retry-After'));

    let message = payload?.error?.message ?? `Request failed with status ${response.status}.`;
    if (response.status === 429) {
      message = retryAfter
        ? `Too many requests (429). Please wait ${retryAfter}s before trying again.`
        : 'Too many requests (429). Please wait a moment before trying again.';
    } else if (response.status === 422) {
      const detailText = formatValidationDetails(details);
      if (detailText) {
        message = detailText;
      }
    }

    throw new AdminApiError(message, {
      status: response.status,
      code,
      retryAfter,
      details,
    });
  }

  if (response.status === 204) {
    return undefined as T;
  }

  return (await response.json()) as T;
}

// --- Auth ---

export function checkAdminSession(signal?: AbortSignal): Promise<AuthStatusResponse> {
  return adminFetch<AuthStatusResponse>('/api/auth/me', { method: 'GET', signal });
}

export function adminLogin(payload: LoginPayload): Promise<LoginResponse> {
  return adminFetch<LoginResponse>('/api/auth/login', { method: 'POST', json: payload });
}

export function adminVerifyOtp(payload: OtpPayload): Promise<AuthStatusResponse> {
  return adminFetch<AuthStatusResponse>('/api/auth/verify-otp', { method: 'POST', json: payload });
}

export function adminLogout(): Promise<AuthStatusResponse> {
  return adminFetch<AuthStatusResponse>('/api/auth/logout', { method: 'POST' });
}

// --- Vacancies ---

export function listVacancies(
  params: VacancyListQueryParams = {},
  signal?: AbortSignal,
): Promise<VacancyListResponse> {
  const qs = new URLSearchParams();
  if (params.status && params.status.length > 0) {
    for (const s of params.status) {
      qs.append('status', s);
    }
  }
  if (params.source) {
    qs.set('source', params.source);
  }
  if (params.min_score !== undefined) {
    qs.set('min_score', String(params.min_score));
  }
  if (params.max_score !== undefined) {
    qs.set('max_score', String(params.max_score));
  }
  if (params.search) {
    qs.set('search', params.search);
  }
  if (params.sort_by) {
    qs.set('sort_by', params.sort_by);
  }
  if (params.sort_order) {
    qs.set('sort_order', params.sort_order);
  }
  if (params.limit !== undefined) {
    qs.set('limit', String(params.limit));
  }
  if (params.offset !== undefined) {
    qs.set('offset', String(params.offset));
  }

  const query = qs.toString();
  return adminFetch<VacancyListResponse>(`/api/vacancies${query ? `?${query}` : ''}`, {
    method: 'GET',
    signal,
  });
}

export function getVacancy(id: string, signal?: AbortSignal): Promise<VacancyDetailResponse> {
  return adminFetch<VacancyDetailResponse>(`/api/vacancies/${encodeURIComponent(id)}`, {
    method: 'GET',
    signal,
  });
}

export function updateVacancyStatus(
  id: string,
  status: UpdatableVacancyStatus,
): Promise<VacancyDetailResponse> {
  return adminFetch<VacancyDetailResponse>(`/api/vacancies/${encodeURIComponent(id)}/status`, {
    method: 'PATCH',
    json: { status },
  });
}

export function deleteVacancy(id: string): Promise<void> {
  return adminFetch<void>(`/api/vacancies/${encodeURIComponent(id)}`, {
    method: 'DELETE',
  });
}

// --- Candidate Profile ---

export function getProfile(signal?: AbortSignal): Promise<ProfileResponse> {
  return adminFetch<ProfileResponse>('/api/profile', { method: 'GET', signal });
}

export function upsertProfile(payload: ProfileUpsertPayload): Promise<ProfileResponse> {
  return adminFetch<ProfileResponse>('/api/profile', { method: 'PUT', json: payload });
}

export function patchProfile(payload: ProfileUpdatePayload): Promise<ProfileResponse> {
  return adminFetch<ProfileResponse>('/api/profile', { method: 'PATCH', json: payload });
}

// --- Calibration Examples ---

export function listCalibrationExamples(
  isActive?: boolean,
  signal?: AbortSignal,
): Promise<CalibrationExample[]> {
  const qs = isActive === undefined ? '' : `?is_active=${String(isActive)}`;
  return adminFetch<CalibrationExample[]>(`/api/calibration-examples${qs}`, {
    method: 'GET',
    signal,
  });
}

export function createCalibrationExample(
  payload: CalibrationCreatePayload,
): Promise<CalibrationExample> {
  return adminFetch<CalibrationExample>('/api/calibration-examples', {
    method: 'POST',
    json: payload,
  });
}

export function updateCalibrationExample(
  id: string,
  payload: CalibrationUpdatePayload,
): Promise<CalibrationExample> {
  return adminFetch<CalibrationExample>(`/api/calibration-examples/${encodeURIComponent(id)}`, {
    method: 'PATCH',
    json: payload,
  });
}

export function deleteCalibrationExample(id: string): Promise<void> {
  return adminFetch<void>(`/api/calibration-examples/${encodeURIComponent(id)}`, {
    method: 'DELETE',
  });
}

// --- Pipeline Runs ---

export function listPipelineRuns(
  params: PipelineRunListQueryParams = {},
  signal?: AbortSignal,
): Promise<PipelineRunListResponse> {
  const qs = new URLSearchParams();
  if (params.status) {
    qs.set('status', params.status);
  }
  if (params.limit !== undefined) {
    qs.set('limit', String(params.limit));
  }
  if (params.offset !== undefined) {
    qs.set('offset', String(params.offset));
  }
  const query = qs.toString();
  return adminFetch<PipelineRunListResponse>(`/api/runs${query ? `?${query}` : ''}`, {
    method: 'GET',
    signal,
  });
}

export function getPipelineRun(id: string, signal?: AbortSignal): Promise<PipelineRun> {
  return adminFetch<PipelineRun>(`/api/runs/${encodeURIComponent(id)}`, {
    method: 'GET',
    signal,
  });
}
