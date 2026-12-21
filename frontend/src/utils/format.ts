const numberFormatter = new Intl.NumberFormat('en-US');

const dateTimeFormatter = new Intl.DateTimeFormat('en-US', {
  month: 'short',
  day: 'numeric',
  hour: '2-digit',
  minute: '2-digit',
});

const relativeTimeFormatter = new Intl.RelativeTimeFormat('en', { numeric: 'auto' });

export function formatNumber(value: number): string {
  return numberFormatter.format(value);
}

export function formatDuration(seconds: number | null): string {
  if (seconds === null || Number.isNaN(seconds) || seconds < 0) {
    return '—';
  }
  const rounded = Math.round(seconds);
  if (rounded < 60) {
    return `${rounded}s`;
  }
  const mins = Math.floor(rounded / 60);
  const secs = rounded % 60;
  if (mins < 60) {
    return secs === 0 ? `${mins}m` : `${mins}m ${secs}s`;
  }
  const hours = Math.floor(mins / 60);
  const remMins = mins % 60;
  return remMins === 0 ? `${hours}h` : `${hours}h ${remMins}m`;
}

export function formatTimestamp(iso: string | null): string {
  if (!iso) {
    return 'Never';
  }
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) {
    return '—';
  }

  const diffSeconds = Math.round((date.getTime() - Date.now()) / 1000);
  const absSeconds = Math.abs(diffSeconds);

  let relative: string;
  if (absSeconds < 60) {
    relative = 'just now';
  } else if (absSeconds < 3600) {
    relative = relativeTimeFormatter.format(Math.round(diffSeconds / 60), 'minute');
  } else if (absSeconds < 86_400) {
    relative = relativeTimeFormatter.format(Math.round(diffSeconds / 3600), 'hour');
  } else {
    relative = relativeTimeFormatter.format(Math.round(diffSeconds / 86_400), 'day');
  }

  return `${relative} · ${dateTimeFormatter.format(date)}`;
}

export function formatPercent(part: number, total: number): string {
  if (total <= 0) {
    return '0%';
  }
  const raw = (part / total) * 100;
  if (raw > 0 && raw < 1) {
    return `${raw.toFixed(1)}%`;
  }
  return `${Math.round(raw)}%`;
}
