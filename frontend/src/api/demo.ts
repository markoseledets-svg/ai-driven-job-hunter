import type {
  FitAnalysisResult,
  PublicDataResponse,
  PublicMetricsResult,
  PublicResumeProfile,
  SampleJob,
} from '../types/demo';

const API_BASE = (import.meta.env.VITE_API_BASE_URL ?? '').replace(/\/$/, '');
const FETCH_TIMEOUT_MS = 4000;

export const MAX_DEMO_JD_LENGTH = 5000;
export const MAX_DEMO_CHECKS = 5;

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
  },
];

export const PUBLIC_RESUME: PublicResumeProfile = {
  name: 'Marko Seledets',
  headline: 'Python Backend Engineer',
  location: 'Lviv, Ukraine · Remote (EU / Worldwide)',
  availability: 'Open to Backend & AI Engineering roles',
  summary:
    'Backend-focused engineer building reliable async Python systems, REST APIs, and automated LLM pipelines. I prioritize clean layered architecture, predictable database access, strict typing, and observable production workflows over over-engineered abstractions.',
  coreSkills: [
    'Python 3.12',
    'FastAPI',
    'asyncio',
    'PostgreSQL',
    'SQLAlchemy 2.0',
    'Pydantic v2',
    'asyncpg',
    'Docker',
    'GitHub Actions',
    'pytest',
    'LLM Pipelines',
    'TypeScript',
    'React',
    'Tailwind CSS',
  ],
  experienceHighlights: [
    'Designed and shipped AI-Driven Job Hunter: an automated ingestion, deduplication, prefiltering, LLM scoring, and Telegram alert pipeline with a FastAPI web layer and Supabase PostgreSQL.',
    'Cut LLM token consumption by ~75% via deterministic deduplication and rule-based prefiltering before scoring.',
    'Enforced strict CI quality gates (ruff, mypy, integration tests on real PostgreSQL) and defense-in-depth API security (rate limiting, OTP/cookie sessions, untrusted-input isolation).',
    'Built lightweight React + TypeScript dashboards focused on fast load times, code splitting, and clear operational telemetry.',
  ],
  architectureFocus: [
    'Thin entrypoints with isolated services and repository layers',
    'Idempotent batch workers and graceful partial-failure handling',
    'Structured logging, correlation IDs, and minimal in-memory TTL caching',
  ],
};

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

interface SkillRule {
  label: string;
  patterns: RegExp[];
  weight: number;
}

const MATCHED_SKILL_RULES: SkillRule[] = [
  { label: 'Python', patterns: [/\bpython\b/i], weight: 16 },
  { label: 'FastAPI', patterns: [/\bfastapi\b/i], weight: 14 },
  { label: 'asyncio', patterns: [/\basyncio\b/i, /\basync\b/i], weight: 8 },
  { label: 'PostgreSQL', patterns: [/\bpostgres(?:ql)?\b/i, /\bsupabase\b/i], weight: 12 },
  { label: 'SQLAlchemy', patterns: [/\bsqlalchemy\b/i], weight: 9 },
  { label: 'Pydantic', patterns: [/\bpydantic\b/i], weight: 7 },
  { label: 'LLM / AI Integration', patterns: [/\bllm\b/i, /\bgemini\b/i, /\bopenai\b/i, /\bai\b/i], weight: 10 },
  { label: 'Docker', patterns: [/\bdocker\b/i, /\bcontainerized\b/i], weight: 7 },
  { label: 'GitHub Actions / CI', patterns: [/\bgithub actions\b/i, /\bci\/cd\b/i, /\bci pipelines\b/i], weight: 6 },
  { label: 'pytest', patterns: [/\bpytest\b/i, /\bautomated testing\b/i], weight: 5 },
  { label: 'REST APIs', patterns: [/\brest\b/i, /\bhttp apis?\b/i, /\brate limiting\b/i], weight: 6 },
  { label: 'React', patterns: [/\breact\b/i], weight: 6 },
  { label: 'TypeScript', patterns: [/\btypescript\b/i], weight: 6 },
  { label: 'Tailwind CSS', patterns: [/\btailwind\b/i], weight: 4 },
  { label: 'Webhooks / Telegram', patterns: [/\bwebhook/i, /\btelegram\b/i], weight: 4 },
];

const GAP_SKILL_RULES: SkillRule[] = [
  { label: 'Redis', patterns: [/\bredis\b/i], weight: 6 },
  { label: 'Kubernetes', patterns: [/\bkubernetes\b/i, /\bk8s\b/i], weight: 10 },
  { label: 'Terraform', patterns: [/\bterraform\b/i], weight: 8 },
  { label: 'GraphQL', patterns: [/\bgraphql\b/i], weight: 8 },
  { label: 'Swift / iOS', patterns: [/\bswift(?:ui)?\b/i, /\bobjective-c\b/i, /\bios\b/i, /\buikit\b/i], weight: 22 },
  { label: 'CoreData / Xcode', patterns: [/\bcoredata\b/i, /\bxcode\b/i, /\bmetal\b/i], weight: 14 },
  { label: 'Kotlin / Android', patterns: [/\bkotlin\b/i, /\bandroid\b/i], weight: 16 },
  { label: 'Java / Spring', patterns: [/\bjava\b/i, /\bspring\b/i], weight: 16 },
  { label: 'Go / Golang', patterns: [/\bgolang\b/i, /\bgo developer\b/i], weight: 12 },
  { label: 'Rust', patterns: [/\brust\b/i], weight: 12 },
];

function delay(ms: number): Promise<void> {
  return new Promise((resolve) => {
    window.setTimeout(resolve, ms);
  });
}

/**
 * Simulates a 1-second fit analysis request.
 * To connect to the real backend later, replace the body with:
 *   POST `${API_BASE}/api/public/analyze` sending `{ job_description: jobDescription }`
 */
export async function analyzeJobFit(jobDescription: string): Promise<FitAnalysisResult> {
  await delay(1000);

  const normalized = jobDescription.trim();
  const matchedSkills: string[] = [];
  const gaps: string[] = [];
  let matchWeight = 0;
  let gapPenalty = 0;

  for (const rule of MATCHED_SKILL_RULES) {
    if (rule.patterns.some((pattern) => pattern.test(normalized))) {
      matchedSkills.push(rule.label);
      matchWeight += rule.weight;
    }
  }

  for (const rule of GAP_SKILL_RULES) {
    if (rule.patterns.some((pattern) => pattern.test(normalized))) {
      gaps.push(rule.label);
      gapPenalty += rule.weight;
    }
  }

  let rawScore: number;
  if (matchedSkills.length === 0 && gaps.length === 0) {
    rawScore = 44;
    gaps.push('Specific stack requirements not detected');
  } else {
    rawScore = 22 + matchWeight * 0.9 - gapPenalty * 0.85;
  }

  const score = Math.min(98, Math.max(8, Math.round(rawScore)));

  let verdict: string;
  if (score >= 78) {
    verdict =
      'Strong alignment with core Python backend, async API, PostgreSQL, and LLM pipeline experience.';
  } else if (score >= 52) {
    verdict =
      'Partial alignment: solid overlap on API/web fundamentals, with a few adjacent stack gaps to ramp up on.';
  } else {
    verdict =
      'Low alignment: this role centers on technologies outside the primary Python backend profile.';
  }

  return {
    score,
    verdict,
    matchedSkills: matchedSkills.slice(0, 8),
    gaps: gaps.slice(0, 6),
  };
}
