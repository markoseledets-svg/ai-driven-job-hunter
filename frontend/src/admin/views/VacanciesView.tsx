import { useCallback, useEffect, useId, useState, type FormEvent } from 'react';
import {
  Check,
  ChevronLeft,
  ChevronRight,
  ExternalLink,
  Loader2,
  Minus,
  RefreshCw,
  RotateCcw,
  Search,
  Trash2,
} from 'lucide-react';

import {
  deleteVacancy,
  getErrorMessage,
  getVacancy,
  isAbortError,
  isUnauthorizedError,
  listVacancies,
  updateVacancyStatus,
} from '../../api/admin';
import type {
  SortOrder,
  UpdatableVacancyStatus,
  VacancyDetailResponse,
  VacancyListItem,
  VacancySortBy,
  VacancyStatus,
} from '../../types/admin';
import { formatNumber } from '../../utils/format';
import { AdminDrawer } from '../components/AdminDrawer';
import { ErrorBanner } from '../components/ErrorBanner';
import { formatAdminDateTime, VACANCY_STATUS_STYLES } from '../utils';

const ALL_STATUSES: VacancyStatus[] = [
  'NEW',
  'PREFILTERED',
  'SCORED',
  'NOTIFIED',
  'SKIPPED',
  'APPLIED',
];

const UPDATABLE_STATUSES: UpdatableVacancyStatus[] = ['APPLIED', 'SKIPPED', 'NEW'];
const PAGE_SIZE = 20;

interface VacanciesViewProps {
  onUnauthorized: () => void;
}

export function VacanciesView({ onUnauthorized }: VacanciesViewProps) {
  const searchInputId = useId();
  const sourceInputId = useId();
  const minScoreId = useId();
  const maxScoreId = useId();
  const sortById = useId();
  const sortOrderId = useId();

  // Filter state
  const [searchDraft, setSearchDraft] = useState('');
  const [sourceDraft, setSourceDraft] = useState('');
  const [minScoreDraft, setMinScoreDraft] = useState('');
  const [maxScoreDraft, setMaxScoreDraft] = useState('');

  const [appliedSearch, setAppliedSearch] = useState('');
  const [appliedSource, setAppliedSource] = useState('');
  const [appliedMinScore, setAppliedMinScore] = useState<number | undefined>(undefined);
  const [appliedMaxScore, setAppliedMaxScore] = useState<number | undefined>(undefined);
  const [selectedStatuses, setSelectedStatuses] = useState<VacancyStatus[]>([]);
  const [sortBy, setSortBy] = useState<VacancySortBy>('fetched_at');
  const [sortOrder, setSortOrder] = useState<SortOrder>('desc');
  const [offset, setOffset] = useState(0);

  // List state
  const [items, setItems] = useState<VacancyListItem[]>([]);
  const [total, setTotal] = useState(0);
  const [isLoading, setIsLoading] = useState(true);
  const [isRefreshing, setIsRefreshing] = useState(false);
  const [listError, setListError] = useState<string | null>(null);
  const [filterError, setFilterError] = useState<string | null>(null);

  // Drawer state
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [detail, setDetail] = useState<VacancyDetailResponse | null>(null);
  const [isDetailLoading, setIsDetailLoading] = useState(false);
  const [detailError, setDetailError] = useState<string | null>(null);
  const [isUpdatingStatus, setIsUpdatingStatus] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [isDeleting, setIsDeleting] = useState(false);
  const [statusNotice, setStatusNotice] = useState<string | null>(null);

  const loadList = useCallback(
    async (signal?: AbortSignal, refresh = false) => {
      if (refresh) {
        setIsRefreshing(true);
      } else {
        setIsLoading(true);
      }
      setListError(null);
      try {
        const res = await listVacancies(
          {
            status: selectedStatuses.length > 0 ? selectedStatuses : undefined,
            source: appliedSource || undefined,
            min_score: appliedMinScore,
            max_score: appliedMaxScore,
            search: appliedSearch || undefined,
            sort_by: sortBy,
            sort_order: sortOrder,
            limit: PAGE_SIZE,
            offset,
          },
          signal,
        );
        setItems(res.items);
        setTotal(res.total);
      } catch (err) {
        if (isAbortError(err)) {
          return;
        }
        if (isUnauthorizedError(err)) {
          onUnauthorized();
          return;
        }
        setListError(getErrorMessage(err, 'Failed to load vacancies.'));
      } finally {
        if (!signal?.aborted) {
          setIsLoading(false);
          setIsRefreshing(false);
        }
      }
    },
    [
      selectedStatuses,
      appliedSource,
      appliedMinScore,
      appliedMaxScore,
      appliedSearch,
      sortBy,
      sortOrder,
      offset,
      onUnauthorized,
    ],
  );

  useEffect(() => {
    const controller = new AbortController();
    void loadList(controller.signal, false);
    return () => controller.abort();
  }, [loadList]);

  useEffect(() => {
    if (!selectedId) {
      return;
    }
    const controller = new AbortController();
    setIsDetailLoading(true);
    setDetailError(null);
    setConfirmDelete(false);
    setStatusNotice(null);

    getVacancy(selectedId, controller.signal)
      .then((res) => {
        setDetail(res);
      })
      .catch((err) => {
        if (isAbortError(err)) {
          return;
        }
        if (isUnauthorizedError(err)) {
          onUnauthorized();
          return;
        }
        setDetailError(getErrorMessage(err, 'Failed to load vacancy details.'));
      })
      .finally(() => {
        if (!controller.signal.aborted) {
          setIsDetailLoading(false);
        }
      });

    return () => controller.abort();
  }, [selectedId, onUnauthorized]);

  const toggleStatusFilter = (status: VacancyStatus) => {
    setOffset(0);
    setSelectedStatuses((prev) =>
      prev.includes(status) ? prev.filter((item) => item !== status) : [...prev, status],
    );
  };

  const handleApplyFilters = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const minVal = minScoreDraft.trim() === '' ? undefined : Number(minScoreDraft);
    const maxVal = maxScoreDraft.trim() === '' ? undefined : Number(maxScoreDraft);

    if (minVal !== undefined && (Number.isNaN(minVal) || minVal < 0 || minVal > 100)) {
      setFilterError('Min score must be between 0 and 100.');
      return;
    }
    if (maxVal !== undefined && (Number.isNaN(maxVal) || maxVal < 0 || maxVal > 100)) {
      setFilterError('Max score must be between 0 and 100.');
      return;
    }
    if (minVal !== undefined && maxVal !== undefined && minVal > maxVal) {
      setFilterError('Min score must be less than or equal to max score.');
      return;
    }

    setFilterError(null);
    setOffset(0);
    setAppliedSearch(searchDraft.trim());
    setAppliedSource(sourceDraft.trim());
    setAppliedMinScore(minVal);
    setAppliedMaxScore(maxVal);
  };

  const handleResetFilters = () => {
    setSearchDraft('');
    setSourceDraft('');
    setMinScoreDraft('');
    setMaxScoreDraft('');
    setAppliedSearch('');
    setAppliedSource('');
    setAppliedMinScore(undefined);
    setAppliedMaxScore(undefined);
    setSelectedStatuses([]);
    setSortBy('fetched_at');
    setSortOrder('desc');
    setOffset(0);
    setFilterError(null);
  };

  const handleCloseDrawer = () => {
    setSelectedId(null);
    setDetail(null);
    setDetailError(null);
    setConfirmDelete(false);
    setStatusNotice(null);
  };

  const handleStatusChange = async (newStatus: UpdatableVacancyStatus) => {
    if (!detail || detail.status === newStatus || isUpdatingStatus) {
      return;
    }
    setIsUpdatingStatus(true);
    setDetailError(null);
    setStatusNotice(null);
    try {
      const updated = await updateVacancyStatus(detail.id, newStatus);
      setDetail(updated);
      setItems((prev) =>
        prev.map((item) =>
          item.id === updated.id ? { ...item, status: updated.status } : item,
        ),
      );
      setStatusNotice(`Status updated to ${updated.status}.`);
    } catch (err) {
      if (isUnauthorizedError(err)) {
        onUnauthorized();
        return;
      }
      setDetailError(getErrorMessage(err, 'Failed to update vacancy status.'));
    } finally {
      setIsUpdatingStatus(false);
    }
  };

  const handleDelete = async () => {
    if (!detail || isDeleting) {
      return;
    }
    setIsDeleting(true);
    setDetailError(null);
    try {
      await deleteVacancy(detail.id);
      handleCloseDrawer();
      await loadList(undefined, true);
    } catch (err) {
      if (isUnauthorizedError(err)) {
        onUnauthorized();
        return;
      }
      setDetailError(getErrorMessage(err, 'Failed to delete vacancy.'));
    } finally {
      setIsDeleting(false);
    }
  };

  const rangeStart = total === 0 ? 0 : offset + 1;
  const rangeEnd = Math.min(offset + items.length, total);

  return (
    <section aria-labelledby="vacancies-heading" className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1
            id="vacancies-heading"
            className="text-lg font-semibold tracking-tight text-[#09090B]"
          >
            Vacancies
          </h1>
          <p className="text-xs text-[#71717A] mt-0.5 tabular-nums">
            {isLoading ? 'Loading vacancies…' : `${formatNumber(total)} matching records`}
          </p>
        </div>

        <button
          type="button"
          onClick={() => void loadList(undefined, true)}
          disabled={isRefreshing || isLoading}
          className="inline-flex items-center gap-1.5 rounded-lg border border-[#E4E4E7] bg-white px-3 py-1.5 text-xs font-medium text-[#09090B] hover:bg-[#FAFAFA] disabled:opacity-60 transition-colors"
        >
          <RefreshCw
            className={`h-3.5 w-3.5 text-[#71717A] ${isRefreshing ? 'animate-spin' : ''}`}
            aria-hidden="true"
          />
          Refresh
        </button>
      </div>

      {/* Filters */}
      <div className="rounded-lg border border-[#E4E4E7] bg-white p-4 space-y-3">
        <search>
          <form
            onSubmit={handleApplyFilters}
            noValidate
            className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-12 gap-3 items-end"
          >
            <div className="lg:col-span-4 space-y-1">
              <label htmlFor={searchInputId} className="block text-[11px] font-medium text-[#71717A]">
                Search title / company
              </label>
              <div className="relative">
                <Search
                  className="h-3.5 w-3.5 text-[#A1A1AA] absolute left-2.5 top-1/2 -translate-y-1/2 pointer-events-none"
                  aria-hidden="true"
                />
                <input
                  id={searchInputId}
                  type="search"
                  value={searchDraft}
                  onChange={(event) => setSearchDraft(event.target.value)}
                  placeholder="FastAPI, Python, Senior…"
                  className="w-full rounded-lg border border-[#E4E4E7] bg-white pl-8 pr-3 py-1.5 text-sm text-[#09090B] placeholder:text-[#A1A1AA] focus:border-[#2563EB]"
                />
              </div>
            </div>

            <div className="lg:col-span-2 space-y-1">
              <label htmlFor={sourceInputId} className="block text-[11px] font-medium text-[#71717A]">
                Source
              </label>
              <input
                id={sourceInputId}
                type="text"
                value={sourceDraft}
                onChange={(event) => setSourceDraft(event.target.value)}
                placeholder="djinni, dou…"
                className="w-full rounded-lg border border-[#E4E4E7] bg-white px-2.5 py-1.5 text-sm text-[#09090B] placeholder:text-[#A1A1AA] focus:border-[#2563EB]"
              />
            </div>

            <div className="lg:col-span-1 space-y-1">
              <label htmlFor={minScoreId} className="block text-[11px] font-medium text-[#71717A]">
                Min
              </label>
              <input
                id={minScoreId}
                type="number"
                min={0}
                max={100}
                value={minScoreDraft}
                onChange={(event) => setMinScoreDraft(event.target.value)}
                placeholder="0"
                className="w-full rounded-lg border border-[#E4E4E7] bg-white px-2 py-1.5 text-sm text-[#09090B] tabular-nums focus:border-[#2563EB]"
              />
            </div>

            <div className="lg:col-span-1 space-y-1">
              <label htmlFor={maxScoreId} className="block text-[11px] font-medium text-[#71717A]">
                Max
              </label>
              <input
                id={maxScoreId}
                type="number"
                min={0}
                max={100}
                value={maxScoreDraft}
                onChange={(event) => setMaxScoreDraft(event.target.value)}
                placeholder="100"
                className="w-full rounded-lg border border-[#E4E4E7] bg-white px-2 py-1.5 text-sm text-[#09090B] tabular-nums focus:border-[#2563EB]"
              />
            </div>

            <div className="lg:col-span-2 space-y-1">
              <label htmlFor={sortById} className="block text-[11px] font-medium text-[#71717A]">
                Sort by
              </label>
              <div className="flex gap-1.5">
                <select
                  id={sortById}
                  value={sortBy}
                  onChange={(event) => {
                    setOffset(0);
                    setSortBy(event.target.value as VacancySortBy);
                  }}
                  className="flex-1 min-w-0 rounded-lg border border-[#E4E4E7] bg-white px-2 py-1.5 text-xs text-[#09090B] focus:border-[#2563EB]"
                >
                  <option value="fetched_at">Fetched</option>
                  <option value="ai_score">AI Score</option>
                  <option value="scored_at">Scored</option>
                </select>
                <select
                  id={sortOrderId}
                  aria-label="Sort direction"
                  value={sortOrder}
                  onChange={(event) => {
                    setOffset(0);
                    setSortOrder(event.target.value as SortOrder);
                  }}
                  className="w-20 rounded-lg border border-[#E4E4E7] bg-white px-1.5 py-1.5 text-xs text-[#09090B] focus:border-[#2563EB]"
                >
                  <option value="desc">Desc</option>
                  <option value="asc">Asc</option>
                </select>
              </div>
            </div>

            <div className="lg:col-span-2 flex gap-1.5">
              <button
                type="submit"
                className="flex-1 rounded-lg bg-[#18181B] px-3 py-1.5 text-xs font-medium text-white hover:bg-[#27272A] transition-colors"
              >
                Apply
              </button>
              <button
                type="button"
                onClick={handleResetFilters}
                aria-label="Reset filters"
                className="inline-flex items-center justify-center rounded-lg border border-[#E4E4E7] bg-white px-2.5 py-1.5 text-xs text-[#52525B] hover:bg-[#FAFAFA] hover:text-[#09090B] transition-colors"
              >
                <RotateCcw className="h-3.5 w-3.5" aria-hidden="true" />
              </button>
            </div>
          </form>
        </search>

        {filterError && (
          <ErrorBanner message={filterError} onDismiss={() => setFilterError(null)} />
        )}

        <div className="flex flex-wrap items-center gap-1.5 pt-1 border-t border-[#F4F4F5]">
          <span className="text-[11px] font-medium text-[#71717A] mr-1">Status:</span>
          {ALL_STATUSES.map((status) => {
            const active = selectedStatuses.includes(status);
            return (
              <button
                key={status}
                type="button"
                aria-pressed={active}
                onClick={() => toggleStatusFilter(status)}
                className={`rounded-full border px-2.5 py-0.5 text-[11px] font-medium transition-colors ${
                  active
                    ? 'border-[#18181B] bg-[#18181B] text-white'
                    : 'border-[#E4E4E7] bg-[#FAFAFA] text-[#52525B] hover:border-[#D4D4D8] hover:text-[#09090B]'
                }`}
              >
                {status}
              </button>
            );
          })}
        </div>
      </div>

      {listError && (
        <ErrorBanner message={listError} onRetry={() => void loadList(undefined, true)} />
      )}

      {/* Table */}
      <div className="rounded-lg border border-[#E4E4E7] bg-white overflow-hidden">
        <div
          tabIndex={0}
          role="region"
          aria-label="Vacancies table"
          className="overflow-x-auto"
        >
          <table className="w-full text-left border-collapse">
            <thead>
              <tr className="border-b border-[#E4E4E7] bg-[#FAFAFA] text-[11px] font-medium uppercase tracking-wide text-[#71717A]">
                <th scope="col" className="px-4 py-2.5">Title &amp; Company</th>
                <th scope="col" className="px-3 py-2.5">Source</th>
                <th scope="col" className="px-3 py-2.5 text-right">Score</th>
                <th scope="col" className="px-3 py-2.5">Status</th>
                <th scope="col" className="px-3 py-2.5">Fetched</th>
                <th scope="col" className="px-4 py-2.5 text-right">Action</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[#E4E4E7] text-sm">
              {isLoading ? (
                Array.from({ length: 6 }).map((_, idx) => (
                  <tr key={idx}>
                    <td className="px-4 py-3"><div className="h-4 w-56 rounded bg-[#F4F4F5]" /></td>
                    <td className="px-3 py-3"><div className="h-4 w-16 rounded bg-[#F4F4F5]" /></td>
                    <td className="px-3 py-3"><div className="h-4 w-10 rounded bg-[#F4F4F5] ml-auto" /></td>
                    <td className="px-3 py-3"><div className="h-5 w-20 rounded-full bg-[#F4F4F5]" /></td>
                    <td className="px-3 py-3"><div className="h-4 w-24 rounded bg-[#F4F4F5]" /></td>
                    <td className="px-4 py-3"><div className="h-6 w-14 rounded bg-[#F4F4F5] ml-auto" /></td>
                  </tr>
                ))
              ) : items.length === 0 ? (
                <tr>
                  <td colSpan={6} className="px-4 py-12 text-center text-sm text-[#71717A]">
                    No vacancies match the current filters.
                  </td>
                </tr>
              ) : (
                items.map((vacancy) => {
                  const style = VACANCY_STATUS_STYLES[vacancy.status];
                  return (
                    <tr
                      key={vacancy.id}
                      onClick={() => setSelectedId(vacancy.id)}
                      className="cursor-pointer hover:bg-[#FAFAFA] transition-colors"
                    >
                      <td className="px-4 py-2.5 max-w-[24rem]">
                        <div className="font-medium text-[#09090B] truncate">
                          {vacancy.title}
                        </div>
                        <div className="text-xs text-[#71717A] truncate mt-0.5">
                          {vacancy.company}
                          {vacancy.salary_raw ? ` · ${vacancy.salary_raw}` : ''}
                        </div>
                      </td>
                      <td className="px-3 py-2.5 whitespace-nowrap">
                        <span className="rounded-md border border-[#E4E4E7] bg-[#FAFAFA] px-2 py-0.5 text-[11px] font-medium text-[#52525B]">
                          {vacancy.source}
                        </span>
                      </td>
                      <td className="px-3 py-2.5 text-right whitespace-nowrap tabular-nums font-semibold text-[#09090B]">
                        {vacancy.ai_score !== null ? vacancy.ai_score : '—'}
                      </td>
                      <td className="px-3 py-2.5 whitespace-nowrap">
                        <span
                          className="inline-flex items-center gap-1.5 rounded-full border px-2 py-0.5 text-[11px] font-medium"
                          style={{
                            color: style.text,
                            backgroundColor: style.bg,
                            borderColor: style.border,
                          }}
                        >
                          <span
                            className="h-1.5 w-1.5 rounded-full"
                            style={{ backgroundColor: style.dot }}
                            aria-hidden="true"
                          />
                          {vacancy.status}
                        </span>
                      </td>
                      <td className="px-3 py-2.5 whitespace-nowrap text-xs text-[#71717A] tabular-nums">
                        {formatAdminDateTime(vacancy.fetched_at)}
                      </td>
                      <td className="px-4 py-2.5 text-right whitespace-nowrap">
                        <button
                          type="button"
                          onClick={(event) => {
                            event.stopPropagation();
                            setSelectedId(vacancy.id);
                          }}
                          className="rounded-md border border-[#E4E4E7] bg-white px-2.5 py-1 text-xs font-medium text-[#09090B] hover:bg-[#F4F4F5] transition-colors"
                        >
                          Inspect
                        </button>
                      </td>
                    </tr>
                  );
                })
              )}
            </tbody>
          </table>
        </div>

        {/* Pagination */}
        <div className="flex flex-wrap items-center justify-between gap-2 border-t border-[#E4E4E7] bg-[#FAFAFA] px-4 py-2.5 text-xs text-[#71717A]">
          <span className="tabular-nums">
            Showing {formatNumber(rangeStart)}–{formatNumber(rangeEnd)} of {formatNumber(total)}
          </span>
          <div className="flex items-center gap-1.5">
            <button
              type="button"
              disabled={offset === 0 || isLoading}
              onClick={() => setOffset((prev) => Math.max(0, prev - PAGE_SIZE))}
              className="inline-flex items-center gap-1 rounded-md border border-[#E4E4E7] bg-white px-2.5 py-1 font-medium text-[#09090B] hover:bg-[#F4F4F5] disabled:opacity-50 transition-colors"
            >
              <ChevronLeft className="h-3.5 w-3.5" aria-hidden="true" />
              Previous
            </button>
            <button
              type="button"
              disabled={offset + PAGE_SIZE >= total || isLoading}
              onClick={() => setOffset((prev) => prev + PAGE_SIZE)}
              className="inline-flex items-center gap-1 rounded-md border border-[#E4E4E7] bg-white px-2.5 py-1 font-medium text-[#09090B] hover:bg-[#F4F4F5] disabled:opacity-50 transition-colors"
            >
              Next
              <ChevronRight className="h-3.5 w-3.5" aria-hidden="true" />
            </button>
          </div>
        </div>
      </div>

      {/* Detail Drawer */}
      <AdminDrawer
        open={selectedId !== null}
        onClose={handleCloseDrawer}
        title={detail?.title ?? 'Vacancy details'}
        subtitle={detail ? `${detail.company} · ${detail.source}` : undefined}
        footer={
          detail ? (
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                {confirmDelete ? (
                  <>
                    <button
                      type="button"
                      disabled={isDeleting}
                      onClick={() => void handleDelete()}
                      className="inline-flex items-center gap-1 rounded-lg border border-[#DC2626] bg-[#DC2626] px-3 py-1.5 text-xs font-medium text-white hover:bg-[#B91C1C] disabled:opacity-60"
                    >
                      {isDeleting ? 'Deleting…' : 'Confirm delete'}
                    </button>
                    <button
                      type="button"
                      disabled={isDeleting}
                      onClick={() => setConfirmDelete(false)}
                      className="rounded-lg border border-[#E4E4E7] bg-white px-2.5 py-1.5 text-xs font-medium text-[#52525B] hover:bg-[#F4F4F5]"
                    >
                      Cancel
                    </button>
                  </>
                ) : (
                  <button
                    type="button"
                    onClick={() => setConfirmDelete(true)}
                    className="inline-flex items-center gap-1.5 rounded-lg border border-[#FECACA] bg-white px-2.5 py-1.5 text-xs font-medium text-[#B91C1C] hover:bg-[#FEF2F2] transition-colors"
                  >
                    <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                    Delete
                  </button>
                )}
              </div>

              <a
                href={detail.canonical_url}
                target="_blank"
                rel="noopener noreferrer"
                className="inline-flex items-center gap-1.5 rounded-lg border border-[#E4E4E7] bg-white px-3 py-1.5 text-xs font-medium text-[#2563EB] hover:bg-[#FAFAFA] transition-colors"
              >
                Open original
                <ExternalLink className="h-3.5 w-3.5" aria-hidden="true" />
              </a>
            </div>
          ) : undefined
        }
      >
        {isDetailLoading ? (
          <div className="py-12 flex items-center justify-center gap-2 text-xs text-[#71717A]">
            <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />
            Loading vacancy details…
          </div>
        ) : detailError && !detail ? (
          <ErrorBanner message={detailError} />
        ) : detail ? (
          <div className="space-y-5">
            {detailError && (
              <ErrorBanner message={detailError} onDismiss={() => setDetailError(null)} />
            )}

            {statusNotice && (
              <div
                role="status"
                className="rounded-lg border border-[#BBF7D0] bg-[#F0FDF4] px-3 py-2 text-xs font-medium text-[#15803D]"
              >
                {statusNotice}
              </div>
            )}

            {/* Metadata */}
            <div className="grid grid-cols-2 gap-3 rounded-lg border border-[#E4E4E7] bg-[#FAFAFA] p-3 text-xs">
              <div>
                <span className="text-[#71717A] block">AI Score</span>
                <span className="text-lg font-semibold text-[#09090B] tabular-nums">
                  {detail.ai_score !== null ? `${detail.ai_score} / 100` : '—'}
                </span>
              </div>
              <div>
                <span className="text-[#71717A] block">Current Status</span>
                <span className="inline-flex items-center gap-1.5 mt-1 font-medium text-[#09090B]">
                  <span
                    className="h-2 w-2 rounded-full"
                    style={{ backgroundColor: VACANCY_STATUS_STYLES[detail.status].dot }}
                    aria-hidden="true"
                  />
                  {detail.status}
                </span>
              </div>
              <div>
                <span className="text-[#71717A] block">Location / Remote</span>
                <span className="text-[#09090B]">{detail.location_or_remote ?? '—'}</span>
              </div>
              <div>
                <span className="text-[#71717A] block">Salary</span>
                <span className="text-[#09090B] tabular-nums">{detail.salary_raw ?? '—'}</span>
              </div>
              <div>
                <span className="text-[#71717A] block">Fetched</span>
                <span className="text-[#09090B] tabular-nums">
                  {formatAdminDateTime(detail.fetched_at)}
                </span>
              </div>
              <div>
                <span className="text-[#71717A] block">Scored</span>
                <span className="text-[#09090B] tabular-nums">
                  {formatAdminDateTime(detail.scored_at)}
                </span>
              </div>
              {detail.ai_model_used && (
                <div className="col-span-2">
                  <span className="text-[#71717A] block">AI Model</span>
                  <span className="font-mono text-[11px] text-[#09090B]">
                    {detail.ai_model_used}
                  </span>
                </div>
              )}
            </div>

            {/* Status Management */}
            <div className="space-y-2">
              <h2 className="text-xs font-semibold uppercase tracking-wide text-[#71717A]">
                Update Status
              </h2>
              <div className="flex flex-wrap gap-2">
                {UPDATABLE_STATUSES.map((target) => {
                  const isCurrent = detail.status === target;
                  return (
                    <button
                      key={target}
                      type="button"
                      disabled={isCurrent || isUpdatingStatus}
                      onClick={() => void handleStatusChange(target)}
                      className={`rounded-lg border px-3 py-1.5 text-xs font-medium transition-colors ${
                        isCurrent
                          ? 'border-[#18181B] bg-[#18181B] text-white cursor-default'
                          : 'border-[#E4E4E7] bg-white text-[#09090B] hover:bg-[#FAFAFA] disabled:opacity-50'
                      }`}
                    >
                      {isCurrent ? `${target} (current)` : `Mark ${target}`}
                    </button>
                  );
                })}
              </div>
            </div>

            {/* AI Reasoning */}
            <div className="space-y-2">
              <h2 className="text-xs font-semibold uppercase tracking-wide text-[#71717A]">
                AI Reasoning
              </h2>
              <p className="text-sm leading-relaxed text-[#27272A]">
                {detail.ai_summary ?? 'No AI summary recorded for this vacancy.'}
              </p>
            </div>

            {/* Skills */}
            {(detail.matched_skills?.length || detail.missing_skills?.length) ? (
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div>
                  <h3 className="text-xs font-medium text-[#71717A] mb-1.5">Matched Skills</h3>
                  {detail.matched_skills && detail.matched_skills.length > 0 ? (
                    <ul className="flex flex-wrap gap-1.5">
                      {detail.matched_skills.map((skill) => (
                        <li
                          key={skill}
                          className="inline-flex items-center gap-1 rounded-md border border-[#E4E4E7] bg-[#FAFAFA] px-2 py-0.5 text-xs text-[#09090B]"
                        >
                          <Check className="h-3 w-3 text-[#16A34A]" aria-hidden="true" />
                          {skill}
                        </li>
                      ))}
                    </ul>
                  ) : (
                    <p className="text-xs text-[#71717A]">None</p>
                  )}
                </div>

                <div>
                  <h3 className="text-xs font-medium text-[#71717A] mb-1.5">Missing Skills</h3>
                  {detail.missing_skills && detail.missing_skills.length > 0 ? (
                    <ul className="flex flex-wrap gap-1.5">
                      {detail.missing_skills.map((skill) => (
                        <li
                          key={skill}
                          className="inline-flex items-center gap-1 rounded-md border border-[#E4E4E7] bg-white px-2 py-0.5 text-xs text-[#52525B]"
                        >
                          <Minus className="h-3 w-3 text-[#D97706]" aria-hidden="true" />
                          {skill}
                        </li>
                      ))}
                    </ul>
                  ) : (
                    <p className="text-xs text-[#71717A]">None</p>
                  )}
                </div>
              </div>
            ) : null}

            {/* Description */}
            <div className="space-y-1.5">
              <h2 className="text-xs font-semibold uppercase tracking-wide text-[#71717A]">
                Job Description
              </h2>
              <div className="max-h-60 overflow-y-auto rounded-lg border border-[#E4E4E7] bg-[#FAFAFA] p-3 text-xs leading-relaxed text-[#27272A] whitespace-pre-wrap break-words">
                {detail.description_raw}
              </div>
            </div>

            {/* Collapsible Raw JSON */}
            <details className="rounded-lg border border-[#E4E4E7] bg-white">
              <summary className="cursor-pointer select-none px-3 py-2 text-xs font-medium text-[#52525B] hover:text-[#09090B]">
                Raw JSON
              </summary>
              <pre className="max-h-72 overflow-auto border-t border-[#E4E4E7] bg-[#FAFAFA] p-3 text-[11px] leading-relaxed text-[#27272A] font-mono">
                {JSON.stringify(detail, null, 2)}
              </pre>
            </details>
          </div>
        ) : null}
      </AdminDrawer>
    </section>
  );
}
