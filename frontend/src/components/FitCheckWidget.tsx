import { useEffect, useId, useRef, useState, type FormEvent } from 'react';
import { Check, Loader2, Minus, Sparkles } from 'lucide-react';

import {
  analyzeJobFit,
  DEFAULT_HOURLY_DEMO_LIMIT,
  DemoApiError,
  getSampleFitPreview,
  MAX_DEMO_JD_LENGTH,
  SAMPLE_JOBS,
} from '../api/demo';
import type { FitAnalysisResult } from '../types/demo';

function getScoreIndicator(score: number): { color: string; label: string } {
  if (score >= 78) {
    return { color: '#16A34A', label: 'Strong match' };
  }
  if (score >= 52) {
    return { color: '#D97706', label: 'Partial match' };
  }
  return { color: '#71717A', label: 'Low match' };
}

function formatRetryAfter(seconds: number): string {
  if (seconds < 60) {
    return `${seconds}s`;
  }
  if (seconds < 3600) {
    return `~${Math.ceil(seconds / 60)} min`;
  }
  return `~${Math.ceil(seconds / 3600)} h`;
}

export function FitCheckWidget() {
  const textareaId = useId();
  const helperId = useId();
  const errorId = useId();
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const abortControllerRef = useRef<AbortController | null>(null);

  const [jobDescription, setJobDescription] = useState('');
  const [remainingChecks, setRemainingChecks] = useState<number | null>(null);
  const [hourlyLimit, setHourlyLimit] = useState<number>(DEFAULT_HOURLY_DEMO_LIMIT);
  const [isAnalyzing, setIsAnalyzing] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<FitAnalysisResult | null>(null);

  useEffect(() => {
    return () => {
      abortControllerRef.current?.abort();
    };
  }, []);

  const handleSelectSample = (sampleText: string) => {
    setJobDescription(sampleText.slice(0, MAX_DEMO_JD_LENGTH));
    setError(null);
    setResult(null);
  };

  const handleClear = () => {
    setJobDescription('');
    setError(null);
    setResult(null);
  };

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (isAnalyzing) {
      return;
    }

    const trimmed = jobDescription.trim();
    if (trimmed.length < 30) {
      setError('Please paste a job description with at least 30 characters.');
      setResult(null);
      textareaRef.current?.focus();
      return;
    }

    const samplePreview = getSampleFitPreview(trimmed);
    if (samplePreview !== null) {
      abortControllerRef.current?.abort();
      abortControllerRef.current = null;
      setError(null);
      setResult(samplePreview);
      return;
    }

    abortControllerRef.current?.abort();
    const controller = new AbortController();
    abortControllerRef.current = controller;

    setError(null);
    setIsAnalyzing(true);
    try {
      const analysis = await analyzeJobFit(trimmed, controller.signal);
      setResult(analysis);
      if (analysis.remainingChecks !== null) {
        setRemainingChecks(analysis.remainingChecks);
      }
      if (analysis.hourlyLimit !== null) {
        setHourlyLimit(analysis.hourlyLimit);
      }
    } catch (err) {
      if (controller.signal.aborted) {
        return;
      }
      if (err instanceof DemoApiError) {
        if (err.status === 429) {
          const isDailyLimit = /\b(daily|tomorrow)\b/i.test(err.message);
          if (!isDailyLimit) {
            setRemainingChecks(0);
          }
          const waitHint =
            err.retryAfter !== undefined
              ? ` Try again in ${formatRetryAfter(err.retryAfter)}.`
              : '';
          setError(
            isDailyLimit
              ? `${err.message}${waitHint && !err.message.toLowerCase().includes('try again') ? waitHint : ''}`
              : err.retryAfter !== undefined
                ? `Too many requests — try again in ${formatRetryAfter(err.retryAfter)}.`
                : err.message,
          );
        } else if (err.status === 400 || err.status === 422) {
          setError(err.message);
          textareaRef.current?.focus();
        } else {
          setError(err.message);
        }
      } else {
        setError('Unable to run the fit analysis right now. Please try again.');
      }
    } finally {
      if (abortControllerRef.current === controller) {
        abortControllerRef.current = null;
        setIsAnalyzing(false);
      }
    }
  };

  const describedBy = error ? `${helperId} ${errorId}` : helperId;
  const scoreMeta = result ? getScoreIndicator(result.score) : null;

  return (
    <section
      aria-labelledby="fit-widget-heading"
      className="bg-white border border-[#E4E4E7] rounded-lg p-5 space-y-4"
    >
      <div>
        <h2
          id="fit-widget-heading"
          className="text-sm font-semibold tracking-tight text-[#09090B]"
        >
          Check Fit with My Resume
        </h2>
        <p id={helperId} className="text-xs text-[#71717A] mt-0.5">
          Pick a sample for an instant preview, or paste your own job description to run a live AI
          fit check.
        </p>
      </div>

      <div className="flex flex-wrap items-center gap-2">
        <span className="text-[11px] font-medium text-[#71717A] mr-0.5">Samples:</span>
        {SAMPLE_JOBS.map((sample) => (
          <button
            key={sample.id}
            type="button"
            onClick={() => handleSelectSample(sample.text)}
            className="rounded-lg border border-[#E4E4E7] bg-[#FAFAFA] px-2.5 py-1 text-xs font-medium text-[#09090B] hover:bg-[#F4F4F5] hover:border-[#D4D4D8] transition-colors"
          >
            {sample.label}
          </button>
        ))}
      </div>

      <form onSubmit={handleSubmit} noValidate className="space-y-3">
        <div>
          <div className="flex items-baseline justify-between gap-2 mb-1.5">
            <label htmlFor={textareaId} className="text-xs font-medium text-[#09090B]">
              Job description
            </label>
            <span className="text-[11px] text-[#71717A] tabular-nums" aria-live="off">
              {jobDescription.length.toLocaleString('en-US')} /{' '}
              {MAX_DEMO_JD_LENGTH.toLocaleString('en-US')}
            </span>
          </div>

          <textarea
            ref={textareaRef}
            id={textareaId}
            name="jobDescription"
            rows={6}
            maxLength={MAX_DEMO_JD_LENGTH}
            value={jobDescription}
            onChange={(event) => {
              setJobDescription(event.target.value);
              if (error) {
                setError(null);
              }
            }}
            aria-describedby={describedBy}
            aria-invalid={error ? 'true' : 'false'}
            placeholder="Paste a role overview, tech stack, and requirements…"
            className="w-full resize-y rounded-lg border border-[#E4E4E7] bg-white px-3 py-2.5 text-sm leading-relaxed text-[#09090B] placeholder:text-[#A1A1AA] hover:border-[#D4D4D8] focus:border-[#2563EB] transition-colors"
          />

          {error && (
            <p
              id={errorId}
              role="alert"
              className="mt-1.5 text-xs font-medium text-[#B45309]"
            >
              {error}
            </p>
          )}
        </div>

        <div className="flex flex-wrap items-center justify-between gap-3 pt-1">
          <p className="text-xs text-[#71717A] tabular-nums">
            {remainingChecks === null ? (
              <>
                Up to <span className="font-medium text-[#09090B]">{hourlyLimit}</span> checks /
                hour
              </>
            ) : (
              <>
                Remaining checks this hour:{' '}
                <span className="font-medium text-[#09090B]">
                  {remainingChecks}/{hourlyLimit}
                </span>
              </>
            )}
          </p>

          <div className="flex items-center gap-2">
            {jobDescription.length > 0 && (
              <button
                type="button"
                onClick={handleClear}
                disabled={isAnalyzing}
                className="rounded-lg border border-[#E4E4E7] bg-white px-3 py-2 text-xs font-medium text-[#52525B] hover:bg-[#FAFAFA] hover:text-[#09090B] disabled:opacity-60 transition-colors"
              >
                Clear
              </button>
            )}

            <button
              type="submit"
              disabled={isAnalyzing}
              className="inline-flex items-center gap-1.5 rounded-lg bg-[#18181B] px-4 py-2 text-xs font-medium text-white hover:bg-[#27272A] disabled:opacity-70 transition-colors"
            >
              {isAnalyzing ? (
                <>
                  <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden="true" />
                  Analyzing…
                </>
              ) : (
                <>
                  <Sparkles className="h-3.5 w-3.5" aria-hidden="true" />
                  Analyze Fit
                </>
              )}
            </button>
          </div>
        </div>
      </form>

      {result && scoreMeta && (
        <div
          role="status"
          aria-live="polite"
          className="border-t border-[#E4E4E7] pt-4 space-y-4"
        >
          <div className="flex flex-col sm:flex-row sm:items-center gap-4">
            <div className="flex items-baseline gap-2 rounded-lg border border-[#E4E4E7] bg-[#FAFAFA] px-4 py-2.5 shrink-0">
              <span
                className="h-2 w-2 rounded-full self-center"
                style={{ backgroundColor: scoreMeta.color }}
                aria-hidden="true"
              />
              <span className="text-2xl font-semibold tracking-tight text-[#09090B] tabular-nums">
                {result.score}
              </span>
              <span className="text-xs text-[#71717A] tabular-nums">/ 100</span>
            </div>

            <div className="space-y-1 min-w-0">
              <div className="flex flex-wrap items-center gap-2">
                <p className="text-xs font-semibold text-[#09090B]">{scoreMeta.label}</p>
                {result.isSample ? (
                  <span className="rounded-md border border-[#E4E4E7] bg-[#FAFAFA] px-1.5 py-0.5 text-[11px] font-medium text-[#71717A]">
                    Sample preview
                  </span>
                ) : result.cached ? (
                  <span className="rounded-md border border-[#E4E4E7] bg-[#FAFAFA] px-1.5 py-0.5 text-[11px] font-medium text-[#71717A]">
                    Cached
                  </span>
                ) : null}
              </div>
              <p className="text-sm leading-relaxed text-[#52525B]">{result.verdict}</p>
            </div>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            <div>
              <h3 className="text-xs font-medium text-[#71717A] mb-2">Matched skills</h3>
              {result.matchedSkills.length > 0 ? (
                <ul className="flex flex-wrap gap-1.5">
                  {result.matchedSkills.map((skill) => (
                    <li
                      key={skill}
                      className="inline-flex items-center gap-1 rounded-md border border-[#E4E4E7] bg-[#FAFAFA] px-2 py-1 text-xs font-medium text-[#09090B]"
                    >
                      <Check
                        className="h-3 w-3 text-[#16A34A] shrink-0"
                        aria-hidden="true"
                      />
                      {skill}
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="text-xs text-[#71717A]">No direct skill overlaps detected.</p>
              )}
            </div>

            <div>
              <h3 className="text-xs font-medium text-[#71717A] mb-2">Gaps</h3>
              {result.gaps.length > 0 ? (
                <ul className="flex flex-wrap gap-1.5">
                  {result.gaps.map((gap) => (
                    <li
                      key={gap}
                      className="inline-flex items-center gap-1 rounded-md border border-[#E4E4E7] bg-white px-2 py-1 text-xs font-medium text-[#52525B]"
                    >
                      <Minus
                        className="h-3 w-3 text-[#D97706] shrink-0"
                        aria-hidden="true"
                      />
                      {gap}
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="text-xs text-[#71717A]">No major stack gaps detected.</p>
              )}
            </div>
          </div>

          <p className="text-[11px] text-[#71717A] border-t border-[#F4F4F5] pt-3">
            {result.disclaimer}
          </p>
        </div>
      )}
    </section>
  );
}
