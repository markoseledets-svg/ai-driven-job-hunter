import { useCallback, useEffect, useId, useState, type FormEvent } from 'react';
import { Loader2, Pencil, Plus, RefreshCw, Trash2 } from 'lucide-react';

import {
  createCalibrationExample,
  deleteCalibrationExample,
  getErrorMessage,
  isAbortError,
  isUnauthorizedError,
  listCalibrationExamples,
  updateCalibrationExample,
} from '../../api/admin';
import type { CalibrationExample, CalibrationUpdatePayload } from '../../types/admin';
import { AdminDrawer } from '../components/AdminDrawer';
import { ErrorBanner } from '../components/ErrorBanner';
import { formatAdminDateTime } from '../utils';

type ActiveFilter = 'all' | 'active' | 'inactive';

interface CalibrationViewProps {
  onUnauthorized: () => void;
}

export function CalibrationView({ onUnauthorized }: CalibrationViewProps) {
  const titleInputId = useId();
  const scoreInputId = useId();
  const snippetInputId = useId();
  const rationaleInputId = useId();

  const [filter, setFilter] = useState<ActiveFilter>('all');
  const [examples, setExamples] = useState<CalibrationExample[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [confirmDeleteId, setConfirmDeleteId] = useState<string | null>(null);

  // Drawer form state
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [editing, setEditing] = useState<CalibrationExample | null>(null);
  const [formTitle, setFormTitle] = useState('');
  const [formScore, setFormScore] = useState('80');
  const [formSnippet, setFormSnippet] = useState('');
  const [formRationale, setFormRationale] = useState('');
  const [formActive, setFormActive] = useState(true);
  const [formError, setFormError] = useState<string | null>(null);
  const [isSubmitting, setIsSubmitting] = useState(false);

  const loadExamples = useCallback(
    async (signal?: AbortSignal) => {
      setIsLoading(true);
      setError(null);
      try {
        const isActive =
          filter === 'all' ? undefined : filter === 'active';
        const data = await listCalibrationExamples(isActive, signal);
        setExamples(data);
      } catch (err) {
        if (isAbortError(err)) {
          return;
        }
        if (isUnauthorizedError(err)) {
          onUnauthorized();
          return;
        }
        setError(getErrorMessage(err, 'Failed to load calibration examples.'));
      } finally {
        if (!signal?.aborted) {
          setIsLoading(false);
        }
      }
    },
    [filter, onUnauthorized],
  );

  useEffect(() => {
    const controller = new AbortController();
    void loadExamples(controller.signal);
    return () => controller.abort();
  }, [loadExamples]);

  const openCreateDrawer = () => {
    setEditing(null);
    setFormTitle('');
    setFormScore('80');
    setFormSnippet('');
    setFormRationale('');
    setFormActive(true);
    setFormError(null);
    setDrawerOpen(true);
  };

  const openEditDrawer = (example: CalibrationExample) => {
    setEditing(example);
    setFormTitle(example.title);
    setFormScore(String(example.expected_score));
    setFormSnippet(example.description_snippet);
    setFormRationale(example.rationale);
    setFormActive(example.is_active);
    setFormError(null);
    setDrawerOpen(true);
  };

  const closeDrawer = () => {
    setDrawerOpen(false);
    setEditing(null);
    setFormError(null);
  };

  const handleToggleActive = async (example: CalibrationExample) => {
    if (busyId) {
      return;
    }
    setBusyId(example.id);
    setError(null);
    try {
      const updated = await updateCalibrationExample(example.id, {
        is_active: !example.is_active,
      });
      setExamples((prev) =>
        filter === 'all'
          ? prev.map((item) => (item.id === updated.id ? updated : item))
          : prev.filter((item) => item.id !== updated.id),
      );
    } catch (err) {
      if (isUnauthorizedError(err)) {
        onUnauthorized();
        return;
      }
      setError(getErrorMessage(err, 'Failed to update example status.'));
    } finally {
      setBusyId(null);
    }
  };

  const handleDelete = async (id: string) => {
    if (busyId) {
      return;
    }
    setBusyId(id);
    setError(null);
    try {
      await deleteCalibrationExample(id);
      setConfirmDeleteId(null);
      setExamples((prev) => prev.filter((item) => item.id !== id));
    } catch (err) {
      if (isUnauthorizedError(err)) {
        onUnauthorized();
        return;
      }
      setError(getErrorMessage(err, 'Failed to delete calibration example.'));
    } finally {
      setBusyId(null);
    }
  };

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (isSubmitting) {
      return;
    }

    const title = formTitle.trim();
    const snippet = formSnippet.trim();
    const rationale = formRationale.trim();
    const score = Number(formScore);

    if (title.length < 3 || title.length > 200) {
      setFormError('Title must be between 3 and 200 characters.');
      return;
    }
    if (formScore.trim() === '' || Number.isNaN(score) || score < 0 || score > 100) {
      setFormError('Expected score must be between 0 and 100.');
      return;
    }
    if (snippet.length < 10 || snippet.length > 3000) {
      setFormError('Description snippet must be between 10 and 3,000 characters.');
      return;
    }
    if (rationale.length < 10 || rationale.length > 2000) {
      setFormError('Rationale must be between 10 and 2,000 characters.');
      return;
    }

    setFormError(null);
    setIsSubmitting(true);
    try {
      if (editing) {
        const roundedScore = Math.round(score);
        const patch: CalibrationUpdatePayload = {};
        if (title !== editing.title) patch.title = title;
        if (snippet !== editing.description_snippet) patch.description_snippet = snippet;
        if (roundedScore !== editing.expected_score) patch.expected_score = roundedScore;
        if (rationale !== editing.rationale) patch.rationale = rationale;
        if (formActive !== editing.is_active) patch.is_active = formActive;

        if (Object.keys(patch).length === 0) {
          closeDrawer();
          return;
        }
        await updateCalibrationExample(editing.id, patch);
      } else {
        await createCalibrationExample({
          title,
          description_snippet: snippet,
          expected_score: Math.round(score),
          rationale,
          is_active: formActive,
        });
      }
      closeDrawer();
      await loadExamples();
    } catch (err) {
      if (isUnauthorizedError(err)) {
        onUnauthorized();
        return;
      }
      setFormError(getErrorMessage(err, 'Failed to save calibration example.'));
    } finally {
      setIsSubmitting(false);
    }
  };

  return (
    <section aria-labelledby="calibration-heading" className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1
            id="calibration-heading"
            className="text-lg font-semibold tracking-tight text-[#09090B]"
          >
            Calibration Examples
          </h1>
          <p className="text-xs text-[#71717A] mt-0.5">
            Few-shot reference jobs guiding LLM scoring consistency.
          </p>
        </div>

        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => void loadExamples()}
            disabled={isLoading}
            className="inline-flex items-center gap-1.5 rounded-lg border border-[#E4E4E7] bg-white px-3 py-1.5 text-xs font-medium text-[#09090B] hover:bg-[#FAFAFA] disabled:opacity-60 transition-colors"
          >
            <RefreshCw
              className={`h-3.5 w-3.5 text-[#71717A] ${isLoading ? 'animate-spin' : ''}`}
              aria-hidden="true"
            />
            Refresh
          </button>
          <button
            type="button"
            onClick={openCreateDrawer}
            className="inline-flex items-center gap-1.5 rounded-lg bg-[#18181B] px-3 py-1.5 text-xs font-medium text-white hover:bg-[#27272A] transition-colors"
          >
            <Plus className="h-3.5 w-3.5" aria-hidden="true" />
            New Example
          </button>
        </div>
      </div>

      {/* Filter pills */}
      <div className="flex items-center gap-1.5">
        {(['all', 'active', 'inactive'] as ActiveFilter[]).map((key) => {
          const active = filter === key;
          const label = key === 'all' ? 'All' : key === 'active' ? 'Active' : 'Inactive';
          return (
            <button
              key={key}
              type="button"
              aria-pressed={active}
              onClick={() => setFilter(key)}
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
        <ErrorBanner message={error} onRetry={() => void loadExamples()} />
      )}

      {isLoading ? (
        <div className="rounded-lg border border-[#E4E4E7] bg-white p-6 flex items-center justify-center gap-2 text-xs text-[#71717A]">
          <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />
          Loading calibration examples…
        </div>
      ) : examples.length === 0 ? (
        <div className="rounded-lg border border-[#E4E4E7] bg-white p-10 text-center space-y-2">
          <p className="text-sm font-medium text-[#09090B]">No calibration examples found</p>
          <p className="text-xs text-[#71717A]">
            Add a few representative high- and low-fit vacancies to calibrate scoring.
          </p>
        </div>
      ) : (
        <div className="grid grid-cols-1 gap-3">
          {examples.map((example) => {
            const isBusy = busyId === example.id;
            const isConfirming = confirmDeleteId === example.id;

            return (
              <article
                key={example.id}
                className="rounded-lg border border-[#E4E4E7] bg-white p-4 space-y-3"
              >
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div className="min-w-0 flex-1 space-y-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <h2 className="text-sm font-semibold text-[#09090B]">
                        {example.title}
                      </h2>
                      <span className="inline-flex items-center rounded-md border border-[#E4E4E7] bg-[#FAFAFA] px-2 py-0.5 text-xs font-semibold text-[#09090B] tabular-nums">
                        Score: {example.expected_score}
                      </span>
                      <span
                        className={`inline-flex items-center gap-1.5 rounded-full border px-2 py-0.5 text-[11px] font-medium ${
                          example.is_active
                            ? 'border-[#BBF7D0] bg-[#F0FDF4] text-[#15803D]'
                            : 'border-[#E4E4E7] bg-[#FAFAFA] text-[#71717A]'
                        }`}
                      >
                        <span
                          className="h-1.5 w-1.5 rounded-full"
                          style={{
                            backgroundColor: example.is_active ? '#16A34A' : '#71717A',
                          }}
                          aria-hidden="true"
                        />
                        {example.is_active ? 'Active' : 'Inactive'}
                      </span>
                    </div>
                    <p className="text-[11px] text-[#71717A] tabular-nums">
                      Created {formatAdminDateTime(example.created_at)}
                    </p>
                  </div>

                  <div className="flex flex-wrap items-center gap-1.5 shrink-0">
                    <button
                      type="button"
                      disabled={isBusy}
                      onClick={() => void handleToggleActive(example)}
                      className="rounded-md border border-[#E4E4E7] bg-white px-2.5 py-1 text-xs font-medium text-[#09090B] hover:bg-[#FAFAFA] disabled:opacity-50"
                    >
                      {example.is_active ? 'Deactivate' : 'Activate'}
                    </button>
                    <button
                      type="button"
                      disabled={isBusy}
                      onClick={() => openEditDrawer(example)}
                      aria-label={`Edit ${example.title}`}
                      className="inline-flex items-center gap-1 rounded-md border border-[#E4E4E7] bg-white px-2.5 py-1 text-xs font-medium text-[#09090B] hover:bg-[#FAFAFA] disabled:opacity-50"
                    >
                      <Pencil className="h-3 w-3 text-[#71717A]" aria-hidden="true" />
                      Edit
                    </button>
                    {isConfirming ? (
                      <>
                        <button
                          type="button"
                          disabled={isBusy}
                          onClick={() => void handleDelete(example.id)}
                          className="rounded-md bg-[#DC2626] px-2.5 py-1 text-xs font-medium text-white hover:bg-[#B91C1C] disabled:opacity-50"
                        >
                          Confirm
                        </button>
                        <button
                          type="button"
                          disabled={isBusy}
                          onClick={() => setConfirmDeleteId(null)}
                          className="rounded-md border border-[#E4E4E7] bg-white px-2 py-1 text-xs text-[#52525B] hover:bg-[#FAFAFA]"
                        >
                          Cancel
                        </button>
                      </>
                    ) : (
                      <button
                        type="button"
                        disabled={isBusy}
                        onClick={() => setConfirmDeleteId(example.id)}
                        aria-label={`Delete ${example.title}`}
                        className="inline-flex items-center justify-center rounded-md border border-[#FECACA] bg-white p-1.5 text-[#B91C1C] hover:bg-[#FEF2F2] disabled:opacity-50"
                      >
                        <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                      </button>
                    )}
                  </div>
                </div>

                <div className="grid grid-cols-1 md:grid-cols-2 gap-3 text-xs">
                  <div className="rounded-md border border-[#E4E4E7] bg-[#FAFAFA] p-2.5 space-y-1">
                    <span className="text-[11px] font-medium text-[#71717A] block">
                      Description snippet
                    </span>
                    <p className="text-[#27272A] leading-relaxed whitespace-pre-wrap break-words">
                      {example.description_snippet}
                    </p>
                  </div>
                  <div className="rounded-md border border-[#E4E4E7] bg-[#FAFAFA] p-2.5 space-y-1">
                    <span className="text-[11px] font-medium text-[#71717A] block">
                      Scoring rationale
                    </span>
                    <p className="text-[#27272A] leading-relaxed whitespace-pre-wrap break-words">
                      {example.rationale}
                    </p>
                  </div>
                </div>
              </article>
            );
          })}
        </div>
      )}

      {/* Create / Edit Drawer */}
      <AdminDrawer
        open={drawerOpen}
        onClose={closeDrawer}
        title={editing ? 'Edit Calibration Example' : 'New Calibration Example'}
        subtitle="Used as a few-shot anchor for Gemini vacancy scoring."
      >
        <form onSubmit={handleSubmit} noValidate className="space-y-4">
          {formError && (
            <ErrorBanner message={formError} onDismiss={() => setFormError(null)} />
          )}

          <div className="space-y-1">
            <label htmlFor={titleInputId} className="block text-xs font-medium text-[#09090B]">
              Title
            </label>
            <input
              id={titleInputId}
              type="text"
              minLength={3}
              maxLength={200}
              required
              value={formTitle}
              onChange={(event) => setFormTitle(event.target.value)}
              placeholder="e.g. Strong Python FastAPI Backend"
              className="w-full rounded-lg border border-[#E4E4E7] bg-white px-3 py-2 text-sm text-[#09090B] focus:border-[#2563EB]"
            />
          </div>

          <div className="space-y-1">
            <label htmlFor={scoreInputId} className="block text-xs font-medium text-[#09090B]">
              Expected score (0–100)
            </label>
            <input
              id={scoreInputId}
              type="number"
              min={0}
              max={100}
              step={1}
              required
              value={formScore}
              onChange={(event) => setFormScore(event.target.value)}
              className="w-28 rounded-lg border border-[#E4E4E7] bg-white px-3 py-1.5 text-sm font-medium text-[#09090B] tabular-nums focus:border-[#2563EB]"
            />
          </div>

          <div className="space-y-1">
            <div className="flex items-baseline justify-between gap-2">
              <label htmlFor={snippetInputId} className="text-xs font-medium text-[#09090B]">
                Description snippet
              </label>
              <span className="text-[11px] text-[#71717A] tabular-nums" aria-live="off">
                {formSnippet.length} / 3,000
              </span>
            </div>
            <textarea
              id={snippetInputId}
              rows={5}
              minLength={10}
              maxLength={3000}
              required
              value={formSnippet}
              onChange={(event) => setFormSnippet(event.target.value)}
              placeholder="Excerpt from the job description…"
              className="w-full resize-y rounded-lg border border-[#E4E4E7] bg-white px-3 py-2 text-sm leading-relaxed text-[#09090B] focus:border-[#2563EB]"
            />
          </div>

          <div className="space-y-1">
            <div className="flex items-baseline justify-between gap-2">
              <label htmlFor={rationaleInputId} className="text-xs font-medium text-[#09090B]">
                Rationale
              </label>
              <span className="text-[11px] text-[#71717A] tabular-nums" aria-live="off">
                {formRationale.length} / 2,000
              </span>
            </div>
            <textarea
              id={rationaleInputId}
              rows={4}
              minLength={10}
              maxLength={2000}
              required
              value={formRationale}
              onChange={(event) => setFormRationale(event.target.value)}
              placeholder="Explain why this role deserves this score…"
              className="w-full resize-y rounded-lg border border-[#E4E4E7] bg-white px-3 py-2 text-sm leading-relaxed text-[#09090B] focus:border-[#2563EB]"
            />
          </div>

          <label className="inline-flex items-center gap-2 text-sm text-[#09090B] cursor-pointer">
            <input
              type="checkbox"
              checked={formActive}
              onChange={(event) => setFormActive(event.target.checked)}
              className="h-4 w-4 rounded border-[#D4D4D8] accent-[#18181B]"
            />
            <span>Active (include in LLM scoring prompt)</span>
          </label>

          <div className="flex items-center justify-end gap-2 pt-3 border-t border-[#E4E4E7]">
            <button
              type="button"
              disabled={isSubmitting}
              onClick={closeDrawer}
              className="rounded-lg border border-[#E4E4E7] bg-white px-3 py-2 text-xs font-medium text-[#52525B] hover:bg-[#FAFAFA]"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={isSubmitting}
              className="inline-flex items-center gap-1.5 rounded-lg bg-[#18181B] px-4 py-2 text-xs font-medium text-white hover:bg-[#27272A] disabled:opacity-70"
            >
              {isSubmitting ? (
                <>
                  <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden="true" />
                  Saving…
                </>
              ) : editing ? (
                'Save changes'
              ) : (
                'Create example'
              )}
            </button>
          </div>
        </form>
      </AdminDrawer>
    </section>
  );
}
