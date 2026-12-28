import { useCallback, useEffect, useId, useRef, useState, type FormEvent } from 'react';
import { Loader2, RefreshCw, Save } from 'lucide-react';

import {
  AdminApiError,
  getErrorMessage,
  getProfile,
  isAbortError,
  isUnauthorizedError,
  upsertProfile,
} from '../../api/admin';
import type { AllowedLanguage, PrefilterConfig } from '../../types/admin';
import { ErrorBanner } from '../components/ErrorBanner';
import { TagListInput } from '../components/TagListInput';
import { formatAdminDateTime } from '../utils';

const LANGUAGE_OPTIONS: { value: AllowedLanguage; label: string }[] = [
  { value: 'en', label: 'English (en)' },
  { value: 'uk', label: 'Ukrainian (uk)' },
  { value: 'ru', label: 'Russian (ru)' },
];

const DEFAULT_PREFILTER: PrefilterConfig = {
  excluded_title_keywords: [],
  excluded_description_keywords: [],
  excluded_companies: [],
  required_any_keywords: [],
  allowed_languages: ['en', 'uk'],
};

interface ProfileViewProps {
  onUnauthorized: () => void;
}

export function ProfileView({ onUnauthorized }: ProfileViewProps) {
  const resumeId = useId();
  const publicResumeId = useId();
  const publicResumeHintId = useId();
  const minScoreId = useId();
  const minScoreHintId = useId();

  const resumeRef = useRef<HTMLTextAreaElement>(null);
  const publicResumeRef = useRef<HTMLTextAreaElement>(null);
  const minScoreRef = useRef<HTMLInputElement>(null);

  const [isNew, setIsNew] = useState(false);
  const [resumeText, setResumeText] = useState('');
  const [publicResumeText, setPublicResumeText] = useState('');
  const [minNotifyScore, setMinNotifyScore] = useState('75');
  const [prefilter, setPrefilter] = useState<PrefilterConfig>(DEFAULT_PREFILTER);
  const [updatedAt, setUpdatedAt] = useState<string | null>(null);

  const [isLoading, setIsLoading] = useState(true);
  const [isSaving, setIsSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [successMessage, setSuccessMessage] = useState<string | null>(null);

  const loadProfile = useCallback(
    async (signal?: AbortSignal) => {
      setIsLoading(true);
      setError(null);
      setSuccessMessage(null);
      try {
        const data = await getProfile(signal);
        setIsNew(false);
        setResumeText(data.resume_text);
        setPublicResumeText(data.public_resume_text ?? '');
        setMinNotifyScore(String(data.min_notify_score));
        setPrefilter(data.prefilter_config);
        setUpdatedAt(data.updated_at);
      } catch (err) {
        if (isAbortError(err)) {
          return;
        }
        if (isUnauthorizedError(err)) {
          onUnauthorized();
          return;
        }
        if (err instanceof AdminApiError && err.status === 404) {
          setIsNew(true);
          setResumeText('');
          setPublicResumeText('');
          setMinNotifyScore('75');
          setPrefilter(DEFAULT_PREFILTER);
          setUpdatedAt(null);
          return;
        }
        setError(getErrorMessage(err, 'Failed to load candidate profile.'));
      } finally {
        if (!signal?.aborted) {
          setIsLoading(false);
        }
      }
    },
    [onUnauthorized],
  );

  useEffect(() => {
    const controller = new AbortController();
    void loadProfile(controller.signal);
    return () => controller.abort();
  }, [loadProfile]);

  const toggleLanguage = (lang: AllowedLanguage) => {
    setPrefilter((prev) => ({
      ...prev,
      allowed_languages: prev.allowed_languages.includes(lang)
        ? prev.allowed_languages.filter((item) => item !== lang)
        : [...prev.allowed_languages, lang],
    }));
  };

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (isSaving) {
      return;
    }

    const trimmedResume = resumeText.trim();
    if (trimmedResume.length < 20) {
      setError('Resume text must be at least 20 characters.');
      setSuccessMessage(null);
      resumeRef.current?.focus();
      return;
    }

    const trimmedPublicResume = publicResumeText.trim();
    if (trimmedPublicResume.length > 0 && trimmedPublicResume.length < 20) {
      setError(
        'Public demo resume must be at least 20 characters, or leave it empty to disable the public demo.',
      );
      setSuccessMessage(null);
      publicResumeRef.current?.focus();
      return;
    }
    if (trimmedPublicResume.length > 10_000) {
      setError('Public demo resume must be 10,000 characters or fewer.');
      setSuccessMessage(null);
      publicResumeRef.current?.focus();
      return;
    }

    const parsedScore = Number(minNotifyScore);
    if (minNotifyScore.trim() === '' || Number.isNaN(parsedScore) || parsedScore < 0 || parsedScore > 100) {
      setError('Minimum notification score must be an integer between 0 and 100.');
      setSuccessMessage(null);
      minScoreRef.current?.focus();
      return;
    }

    setError(null);
    setSuccessMessage(null);
    setIsSaving(true);
    try {
      const saved = await upsertProfile({
        resume_text: trimmedResume,
        public_resume_text: trimmedPublicResume.length > 0 ? trimmedPublicResume : null,
        min_notify_score: Math.round(parsedScore),
        prefilter_config: prefilter,
      });
      setIsNew(false);
      setResumeText(saved.resume_text);
      setPublicResumeText(saved.public_resume_text ?? '');
      setMinNotifyScore(String(saved.min_notify_score));
      setPrefilter(saved.prefilter_config);
      setUpdatedAt(saved.updated_at);
      setSuccessMessage('Profile and prefilter configuration saved.');
    } catch (err) {
      if (isUnauthorizedError(err)) {
        onUnauthorized();
        return;
      }
      setError(getErrorMessage(err, 'Failed to save profile.'));
    } finally {
      setIsSaving(false);
    }
  };

  return (
    <section aria-labelledby="profile-heading" className="space-y-4 max-w-4xl">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1
            id="profile-heading"
            className="text-lg font-semibold tracking-tight text-[#09090B]"
          >
            Search Profile &amp; Prefilter
          </h1>
          <p className="text-xs text-[#71717A] mt-0.5 tabular-nums">
            {isLoading
              ? 'Loading profile…'
              : isNew
                ? 'No profile saved yet. Create one to enable scoring.'
                : `Last updated: ${formatAdminDateTime(updatedAt)}`}
          </p>
        </div>

        <button
          type="button"
          onClick={() => void loadProfile()}
          disabled={isLoading || isSaving}
          className="inline-flex items-center gap-1.5 rounded-lg border border-[#E4E4E7] bg-white px-3 py-1.5 text-xs font-medium text-[#09090B] hover:bg-[#FAFAFA] disabled:opacity-60 transition-colors"
        >
          <RefreshCw
            className={`h-3.5 w-3.5 text-[#71717A] ${isLoading ? 'animate-spin' : ''}`}
            aria-hidden="true"
          />
          Reload
        </button>
      </div>

      {error && (
        <ErrorBanner message={error} onDismiss={() => setError(null)} />
      )}

      {successMessage && (
        <div
          role="status"
          className="rounded-lg border border-[#BBF7D0] bg-[#F0FDF4] px-3.5 py-2.5 text-xs font-medium text-[#15803D]"
        >
          {successMessage}
        </div>
      )}

      {isLoading ? (
        <div className="rounded-lg border border-[#E4E4E7] bg-white p-6 flex items-center justify-center gap-2 text-xs text-[#71717A]">
          <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />
          Loading candidate profile…
        </div>
      ) : (
        <form onSubmit={handleSubmit} noValidate className="space-y-4">
          {/* Core profile */}
          <div className="rounded-lg border border-[#E4E4E7] bg-white p-5 space-y-4">
            <h2 className="text-sm font-semibold tracking-tight text-[#09090B]">
              Candidate Resume &amp; Alert Threshold
            </h2>

            <div className="space-y-1.5">
              <div className="flex items-baseline justify-between gap-2">
                <label htmlFor={resumeId} className="text-xs font-medium text-[#09090B]">
                  Resume text
                </label>
                <span className="text-[11px] text-[#71717A] tabular-nums" aria-live="off">
                  {resumeText.length.toLocaleString('en-US')} / 20,000
                </span>
              </div>
              <textarea
                ref={resumeRef}
                id={resumeId}
                name="resume_text"
                rows={9}
                minLength={20}
                maxLength={20000}
                required
                value={resumeText}
                onChange={(event) => {
                  setResumeText(event.target.value);
                  if (successMessage) setSuccessMessage(null);
                }}
                placeholder="Paste your canonical backend resume used by the AI scoring pipeline…"
                className="w-full resize-y rounded-lg border border-[#E4E4E7] bg-white px-3 py-2 text-sm leading-relaxed text-[#09090B] placeholder:text-[#A1A1AA] hover:border-[#D4D4D8] focus:border-[#2563EB]"
              />
            </div>

            <div className="space-y-1.5 pt-2 border-t border-[#F4F4F5]">
              <div className="flex items-baseline justify-between gap-2">
                <label htmlFor={publicResumeId} className="text-xs font-medium text-[#09090B]">
                  Public demo resume (optional)
                </label>
                <span className="text-[11px] text-[#71717A] tabular-nums" aria-live="off">
                  {publicResumeText.length.toLocaleString('en-US')} / 10,000
                </span>
              </div>
              <p id={publicResumeHintId} className="text-[11px] text-[#71717A]">
                Condensed, non-sensitive profile summary used only by the public AI Fit Demo.
                Leave empty to disable the public demo — your private resume above is never
                exposed or used as a fallback.
              </p>
              <textarea
                ref={publicResumeRef}
                id={publicResumeId}
                name="public_resume_text"
                rows={6}
                maxLength={10000}
                aria-describedby={publicResumeHintId}
                value={publicResumeText}
                onChange={(event) => {
                  setPublicResumeText(event.target.value);
                  if (successMessage) setSuccessMessage(null);
                }}
                placeholder="Paste a short public summary (skills, stack focus, seniority) for the live demo…"
                className="w-full resize-y rounded-lg border border-[#E4E4E7] bg-white px-3 py-2 text-sm leading-relaxed text-[#09090B] placeholder:text-[#A1A1AA] hover:border-[#D4D4D8] focus:border-[#2563EB]"
              />
            </div>

            <div className="max-w-xs space-y-1">
              <label htmlFor={minScoreId} className="block text-xs font-medium text-[#09090B]">
                Minimum notify score (0–100)
              </label>
              <p id={minScoreHintId} className="text-[11px] text-[#71717A]">
                Only scored vacancies at or above this threshold trigger Telegram alerts.
              </p>
              <input
                ref={minScoreRef}
                id={minScoreId}
                type="number"
                min={0}
                max={100}
                step={1}
                required
                aria-describedby={minScoreHintId}
                value={minNotifyScore}
                onChange={(event) => {
                  setMinNotifyScore(event.target.value);
                  if (successMessage) setSuccessMessage(null);
                }}
                className="w-28 rounded-lg border border-[#E4E4E7] bg-white px-3 py-1.5 text-sm font-medium text-[#09090B] tabular-nums focus:border-[#2563EB]"
              />
            </div>
          </div>

          {/* Prefilter */}
          <div className="rounded-lg border border-[#E4E4E7] bg-white p-5 space-y-5">
            <div>
              <h2 className="text-sm font-semibold tracking-tight text-[#09090B]">
                Deterministic Prefilter Rules
              </h2>
              <p className="text-xs text-[#71717A] mt-0.5">
                Applied before LLM scoring to drop irrelevant listings and save tokens.
              </p>
            </div>

            <fieldset className="space-y-2">
              <legend className="text-xs font-medium text-[#09090B]">
                Allowed languages
              </legend>
              <p className="text-[11px] text-[#71717A]">
                Leave all unchecked to disable language filtering.
              </p>
              <div className="flex flex-wrap gap-4 pt-1">
                {LANGUAGE_OPTIONS.map((option) => {
                  const checked = prefilter.allowed_languages.includes(option.value);
                  return (
                    <label
                      key={option.value}
                      className="inline-flex items-center gap-2 text-sm text-[#09090B] cursor-pointer"
                    >
                      <input
                        type="checkbox"
                        checked={checked}
                        onChange={() => toggleLanguage(option.value)}
                        className="h-4 w-4 rounded border-[#D4D4D8] accent-[#18181B]"
                      />
                      <span>{option.label}</span>
                    </label>
                  );
                })}
              </div>
            </fieldset>

            <div className="grid grid-cols-1 md:grid-cols-2 gap-5 pt-2 border-t border-[#F4F4F5]">
              <TagListInput
                label="Required any keywords"
                description="Vacancy must match at least one keyword in title or description (if non-empty)."
                values={prefilter.required_any_keywords}
                onChange={(next) =>
                  setPrefilter((prev) => ({ ...prev, required_any_keywords: next }))
                }
                placeholder="e.g. Python, FastAPI"
              />

              <TagListInput
                label="Excluded companies"
                description="Exact company names (case-insensitive) to exclude from scoring."
                values={prefilter.excluded_companies}
                onChange={(next) =>
                  setPrefilter((prev) => ({ ...prev, excluded_companies: next }))
                }
                placeholder="e.g. Agency Corp"
              />

              <TagListInput
                label="Excluded title keywords"
                description="Whole-word title keywords that immediately reject the vacancy."
                values={prefilter.excluded_title_keywords}
                onChange={(next) =>
                  setPrefilter((prev) => ({ ...prev, excluded_title_keywords: next }))
                }
                placeholder="e.g. PHP, WordPress, iOS"
              />

              <TagListInput
                label="Excluded description keywords"
                description="Whole-word description keywords that immediately reject the vacancy."
                values={prefilter.excluded_description_keywords}
                onChange={(next) =>
                  setPrefilter((prev) => ({ ...prev, excluded_description_keywords: next }))
                }
                placeholder="e.g. unpaid, internship"
              />
            </div>
          </div>

          <div className="flex items-center justify-end gap-2">
            <button
              type="submit"
              disabled={isSaving}
              className="inline-flex items-center gap-1.5 rounded-lg bg-[#18181B] px-4 py-2 text-sm font-medium text-white hover:bg-[#27272A] disabled:opacity-70 transition-colors"
            >
              {isSaving ? (
                <>
                  <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />
                  Saving…
                </>
              ) : (
                <>
                  <Save className="h-4 w-4" aria-hidden="true" />
                  Save profile
                </>
              )}
            </button>
          </div>
        </form>
      )}
    </section>
  );
}
