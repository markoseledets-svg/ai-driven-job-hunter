import { AlertCircle, X } from 'lucide-react';

interface ErrorBannerProps {
  message: string;
  onRetry?: () => void;
  onDismiss?: () => void;
}

export function ErrorBanner({ message, onRetry, onDismiss }: ErrorBannerProps) {
  return (
    <div
      role="alert"
      className="flex flex-wrap items-start justify-between gap-3 rounded-lg border border-[#FECACA] bg-[#FEF2F2] px-3.5 py-2.5 text-xs text-[#991B1B]"
    >
      <div className="flex items-start gap-2 min-w-0 flex-1">
        <AlertCircle className="h-4 w-4 text-[#DC2626] shrink-0 mt-0.5" aria-hidden="true" />
        <p className="leading-relaxed break-words">{message}</p>
      </div>

      <div className="flex items-center gap-1.5 shrink-0">
        {onRetry && (
          <button
            type="button"
            onClick={onRetry}
            className="rounded-md border border-[#FECACA] bg-white px-2.5 py-1 text-[11px] font-medium text-[#991B1B] hover:bg-[#FEE2E2] transition-colors"
          >
            Retry
          </button>
        )}
        {onDismiss && (
          <button
            type="button"
            onClick={onDismiss}
            aria-label="Dismiss error"
            className="inline-flex h-6 w-6 items-center justify-center rounded-md text-[#B91C1C] hover:bg-[#FEE2E2] transition-colors"
          >
            <X className="h-3.5 w-3.5" aria-hidden="true" />
          </button>
        )}
      </div>
    </div>
  );
}
