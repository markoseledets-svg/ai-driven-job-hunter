import type {
  FitAnalysisResult,
  PublicDataResponse,
  PublicFitApiResponse,
  PublicMetricsResult,
  SampleJob,
} from '../types/demo';

const API_BASE = (import.meta.env.VITE_API_BASE_URL ?? '').replace(/\/$/, '');
const FETCH_TIMEOUT_MS = 4000;
const ANALYZE_TIMEOUT_MS = 22_000;

export const MAX_DEMO_JD_LENGTH = 5000;
export const DEFAULT_HOURLY_DEMO_LIMIT = 2;
export const SAMPLE_PREVIEW_DISCLAIMER =
  'Precomputed sample preview — paste or edit a job description to run a live AI fit check.';

export class DemoApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly retryAfter?: number;

  constructor(message: string, status: number, code: string, retryAfter?: number) {
    super(message);
    this.name = 'DemoApiError';
    this.status = status;
    this.code = code;
    this.retryAfter = retryAfter;
  }
}

export const MOCK_PUBLIC_DATA: PublicDataResponse = {
  system_status: 'operational',
  last_run: {
    started_at: new Date(Date.now() - 42 * 60 * 1000).toISOString(),
    finished_at: new Date(Date.now() - 42 * 60 * 1000 + 84 * 1000).toISOString(),
    duration_seconds: 84,
  },
  metrics: {
    total_runs: 148,
    total_fetched: 4820,
    total_deduped: 2140,
    total_prefiltered: 1590,
    total_ai_scored: 1090,
    total_notified: 64,
    skipped_percent: 77,
    total_estimated_tokens: 1842600,
  },
};

export const SAMPLE_JOBS: SampleJob[] = [
  {
    id: 'python-backend',
    label: 'Sample Python Backend',
    text: `Senior / Middle Python Backend Engineer (Remote)

We are building high-throughput data ingestion and AI-assisted automation workflows.

Requirements:
- Strong experience with Python 3.12, asyncio, and FastAPI
- Production PostgreSQL design and async SQLAlchemy 2.0
- Structured validation with Pydantic and clean service/repository architecture
- Experience integrating LLM APIs (Gemini / OpenAI) with prompt safety and token budgeting
- Docker, GitHub Actions CI/CD, and automated testing with pytest
- Solid understanding of HTTP APIs, rate limiting, and structured logging

Nice to have:
- Experience with Supabase Transaction Pooler or serverless Postgres
- Webhook integrations (Telegram / Slack)`,
    preview: {
      score: 91,
      verdict:
        'Strong match across core Python backend stack, async PostgreSQL, LLM pipeline integration, and CI/CD.',
      matchedSkills: [
        'Python 3.12',
        'asyncio',
        'FastAPI',
        'PostgreSQL',
        'SQLAlchemy 2.0',
        'Pydantic',
        'LLM APIs',
        'Docker & CI/CD',
      ],
      gaps: [],
    },
  },
  {
    id: 'full-stack',
    label: 'Sample Full-Stack',
    text: `Full-Stack Engineer — Python & TypeScript (Hybrid / Remote)

Join a small product team shipping internal analytics tools and customer dashboards.

Requirements:
- Backend API development with Python, FastAPI, and REST
- Frontend development with React, TypeScript, and Tailwind CSS
- PostgreSQL schema modeling and Redis caching
- Experience deploying containerized services with Docker and CI pipelines
- Strong ownership of end-to-end features, from API contract to clean UI

Nice to have:
- Experience with Kubernetes and Terraform
- GraphQL federation`,
    preview: {
      score: 68,
      verdict:
        'Solid overlap on Python/FastAPI, PostgreSQL, and React/TypeScript, with gaps in Redis and cloud infra.',
      matchedSkills: [
        'Python',
        'FastAPI',
        'PostgreSQL',
        'React & TypeScript',
        'Tailwind CSS',
        'Docker & CI',
      ],
      gaps: ['Redis', 'Kubernetes', 'Terraform', 'GraphQL'],
    },
  },
  {
    id: 'mobile-ios',
    label: 'Sample Mobile / iOS',
    text: `iOS Engineer (Swift / SwiftUI)

We are looking for a native mobile engineer to lead our flagship consumer iOS app.

Requirements:
- 4+ years building native iOS applications in Swift and Objective-C
- Deep knowledge of SwiftUI, UIKit, Combine, and CoreData
- Experience with Metal, CoreAnimation, and App Store Connect release pipelines
- Profiling memory and battery usage in Xcode Instruments

Nice to have:
- Kotlin Multiplatform exposure
- WatchOS or WidgetKit development`,
    preview: {
      score: 12,
      verdict:
        'Low match: native iOS development sits outside the Python backend and web stack.',
      matchedSkills: [],
      gaps: ['Swift / Objective-C', 'SwiftUI & UIKit', 'CoreData', 'Xcode Instruments'],
    },
  },
];

export function getSampleFitPreview(jobDescription: string): FitAnalysisResult | null {
  const normalized = jobDescription.trim().replace(/\r\n/g, '\n');
  const match = SAMPLE_JOBS.find(
    (sample) => sample.text.trim().replace(/\r\n/g, '\n') === normalized,
  );
  if (!match) {
    return null;
  }
  return {
    score: match.preview.score,
    verdict: match.preview.verdict,
    matchedSkills: match.preview.matchedSkills,
    gaps: match.preview.gaps,
    remainingChecks: null,
    hourlyLimit: null,
    cached: false,
    isSample: true,
    disclaimer: SAMPLE_PREVIEW_DISCLAIMER,
  };
}

function isPublicDataResponse(value: unknown): value is PublicDataResponse {
  if (!value || typeof value !== 'object') {
    return false;
  }
  const candidate = value as Record<string, unknown>;
  const validStatus =
    candidate.system_status === 'operational' ||
    candidate.system_status === 'degraded' ||
    candidate.system_status === 'idle';
  if (!validStatus || !candidate.metrics || typeof candidate.metrics !== 'object') {
    return false;
  }
  const metrics = candidate.metrics as Record<string, unknown>;
  return (
    typeof metrics.total_runs === 'number' &&
    typeof metrics.total_fetched === 'number' &&
    typeof metrics.total_deduped === 'number' &&
    typeof metrics.total_prefiltered === 'number' &&
    typeof metrics.total_ai_scored === 'number' &&
    typeof metrics.total_notified === 'number' &&
    typeof metrics.skipped_percent === 'number' &&
    typeof metrics.total_estimated_tokens === 'number'
  );
}

function isStringArray(value: unknown): value is string[] {
  return Array.isArray(value) && value.every((item) => typeof item === 'string');
}

function isPublicFitApiResponse(value: unknown): value is PublicFitApiResponse {
  if (!value || typeof value !== 'object') {
    return false;
  }
  const candidate = value as Record<string, unknown>;
  return (
    typeof candidate.score === 'number' &&
    typeof candidate.verdict === 'string' &&
    isStringArray(candidate.matched_skills) &&
    isStringArray(candidate.gaps) &&
    typeof candidate.remaining_checks === 'number' &&
    typeof candidate.hourly_limit === 'number' &&
    typeof candidate.cached === 'boolean' &&
    typeof candidate.disclaimer === 'string'
  );
}

function parseRetryAfter(headerValue: string | null): number | undefined {
  if (!headerValue) {
    return undefined;
  }
  const parsed = Number.parseInt(headerValue, 10);
  if (Number.isNaN(parsed) || parsed < 0) {
    return undefined;
  }
  return parsed;
}

function parseErrorMessage(
  payload: unknown,
  fallback: string,
): { code: string; message: string } {
  if (payload && typeof payload === 'object') {
    const obj = payload as Record<string, unknown>;
    if (obj.error && typeof obj.error === 'object') {
      const errObj = obj.error as Record<string, unknown>;
      const code = typeof errObj.code === 'string' ? errObj.code : 'api_error';
      if (typeof errObj.message === 'string' && errObj.message.trim().length > 0) {
        return { code, message: errObj.message };
      }
      if (Array.isArray(errObj.details) && errObj.details.length > 0) {
        const first = errObj.details[0] as Record<string, unknown>;
        if (typeof first?.msg === 'string' && first.msg.trim().length > 0) {
          return { code, message: first.msg };
        }
      }
      return { code, message: fallback };
    }
    if (typeof obj.detail === 'string' && obj.detail.trim().length > 0) {
      return { code: 'api_error', message: obj.detail };
    }
    if (Array.isArray(obj.detail) && obj.detail.length > 0) {
      const first = obj.detail[0] as Record<string, unknown>;
      if (typeof first?.msg === 'string' && first.msg.trim().length > 0) {
        return { code: 'validation_error', message: first.msg };
      }
    }
  }
  return { code: 'api_error', message: fallback };
}

export async function fetchPublicMetrics(signal?: AbortSignal): Promise<PublicMetricsResult> {
  const controller = new AbortController();
  const timeoutId = window.setTimeout(() => controller.abort(), FETCH_TIMEOUT_MS);

  const onAbort = () => controller.abort();
  if (signal) {
    if (signal.aborted) {
      window.clearTimeout(timeoutId);
      throw new DOMException('Aborted', 'AbortError');
    }
    signal.addEventListener('abort', onAbort, { once: true });
  }

  try {
    const response = await fetch(`${API_BASE}/api/public`, {
      method: 'GET',
      headers: { Accept: 'application/json' },
      signal: controller.signal,
    });
    if (!response.ok) {
      throw new Error(`Unexpected status: ${response.status}`);
    }
    const payload: unknown = await response.json();
    if (!isPublicDataResponse(payload)) {
      throw new Error('Invalid public metrics response payload');
    }
    return { data: payload, isMock: false };
  } catch (error) {
    if (signal?.aborted) {
      throw error;
    }
    return { data: MOCK_PUBLIC_DATA, isMock: true };
  } finally {
    window.clearTimeout(timeoutId);
    signal?.removeEventListener('abort', onAbort);
  }
}

export async function analyzeJobFit(
  jobDescription: string,
  signal?: AbortSignal,
): Promise<FitAnalysisResult> {
  const controller = new AbortController();
  let timedOut = false;
  const timeoutId = window.setTimeout(() => {
    timedOut = true;
    controller.abort();
  }, ANALYZE_TIMEOUT_MS);

  const onAbort = () => controller.abort();
  if (signal) {
    if (signal.aborted) {
      window.clearTimeout(timeoutId);
      throw new DOMException('Aborted', 'AbortError');
    }
    signal.addEventListener('abort', onAbort, { once: true });
  }

  try {
    const response = await fetch(`${API_BASE}/api/public/analyze`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        Accept: 'application/json',
      },
      body: JSON.stringify({ job_description: jobDescription }),
      signal: controller.signal,
    });

    if (!response.ok) {
      let payload: unknown = null;
      try {
        payload = await response.json();
      } catch {
        payload = null;
      }
      const fallback = `Request failed (${response.status}). Please try again.`;
      const { code, message } = parseErrorMessage(payload, fallback);
      const retryAfter = parseRetryAfter(response.headers.get('Retry-After'));
      throw new DemoApiError(message, response.status, code, retryAfter);
    }

    const payload: unknown = await response.json();
    if (!isPublicFitApiResponse(payload)) {
      throw new DemoApiError(
        'Received an unexpected response from the analysis service.',
        502,
        'invalid_response',
      );
    }

    return {
      score: payload.score,
      verdict: payload.verdict,
      matchedSkills: payload.matched_skills,
      gaps: payload.gaps,
      remainingChecks: payload.remaining_checks,
      hourlyLimit: payload.hourly_limit,
      cached: payload.cached,
      isSample: false,
      disclaimer: payload.disclaimer,
    };
  } catch (error) {
    if (error instanceof DemoApiError) {
      throw error;
    }
    if (signal?.aborted) {
      throw error;
    }
    if (timedOut) {
      throw new DemoApiError(
        'Analysis timed out. Please try again in a moment.',
        504,
        'timeout',
      );
    }
    throw new DemoApiError(
      'Unable to reach the analysis service right now. Please try again later.',
      0,
      'network_error',
    );
  } finally {
    window.clearTimeout(timeoutId);
    signal?.removeEventListener('abort', onAbort);
  }
}
