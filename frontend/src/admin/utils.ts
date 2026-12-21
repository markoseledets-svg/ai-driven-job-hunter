import type { VacancyStatus } from '../types/admin';

export interface StatusStyle {
  dot: string;
  text: string;
  bg: string;
  border: string;
}

export const VACANCY_STATUS_STYLES: Record<VacancyStatus, StatusStyle> = {
  NEW: {
    dot: '#2563EB',
    text: '#1D4ED8',
    bg: '#EFF6FF',
    border: '#BFDBFE',
  },
  PREFILTERED: {
    dot: '#71717A',
    text: '#52525B',
    bg: '#FAFAFA',
    border: '#E4E4E7',
  },
  SCORED: {
    dot: '#18181B',
    text: '#09090B',
    bg: '#F4F4F5',
    border: '#E4E4E7',
  },
  NOTIFIED: {
    dot: '#16A34A',
    text: '#15803D',
    bg: '#F0FDF4',
    border: '#BBF7D0',
  },
  SKIPPED: {
    dot: '#A1A1AA',
    text: '#71717A',
    bg: '#FAFAFA',
    border: '#E4E4E7',
  },
  APPLIED: {
    dot: '#16A34A',
    text: '#166534',
    bg: '#F0FDF4',
    border: '#86EFAC',
  },
};

export function getRunStatusStyle(status: string): StatusStyle {
  switch (status) {
    case 'success':
    case 'seed_success':
      return {
        dot: '#16A34A',
        text: '#15803D',
        bg: '#F0FDF4',
        border: '#BBF7D0',
      };
    case 'partial_error':
      return {
        dot: '#D97706',
        text: '#B45309',
        bg: '#FFFBEB',
        border: '#FDE68A',
      };
    case 'failed':
      return {
        dot: '#DC2626',
        text: '#B91C1C',
        bg: '#FEF2F2',
        border: '#FECACA',
      };
    case 'running':
      return {
        dot: '#2563EB',
        text: '#1D4ED8',
        bg: '#EFF6FF',
        border: '#BFDBFE',
      };
    default:
      return {
        dot: '#71717A',
        text: '#52525B',
        bg: '#FAFAFA',
        border: '#E4E4E7',
      };
  }
}

export function computeDurationSeconds(startedAt: string, finishedAt: string | null): number | null {
  if (!finishedAt) {
    return null;
  }
  const start = new Date(startedAt).getTime();
  const finish = new Date(finishedAt).getTime();
  if (Number.isNaN(start) || Number.isNaN(finish)) {
    return null;
  }
  return Math.max(0, Math.round((finish - start) / 1000));
}

export function formatAdminDateTime(iso: string | null): string {
  if (!iso) {
    return '—';
  }
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) {
    return '—';
  }
  return new Intl.DateTimeFormat('en-US', {
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
    hour12: false,
  }).format(date);
}
