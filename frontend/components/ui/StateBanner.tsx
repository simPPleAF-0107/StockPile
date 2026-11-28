'use client';

import type { ReactNode } from 'react';
import { AlertTriangle, Database, Info, RefreshCw, ShieldAlert } from 'lucide-react';
import { ApiError } from '@/services/api';
import { formatTimestampIst } from '@/lib/format';

export function PaperDisclaimerBanner() {
  return (
    <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-amber-500/30 bg-amber-500/10 px-4 py-2.5 text-xs text-amber-200">
      <div className="flex items-center gap-2">
        <ShieldAlert className="h-4 w-4 shrink-0 text-amber-400" />
        <span>
          <strong className="font-semibold text-amber-300">PAPER MODE ONLY</strong> · INR 5,000 initial capital · Research only — Not SEBI-registered investment advice.
        </span>
      </div>
      <span className="font-mono text-[11px] uppercase tracking-wider text-amber-300/90">
        No Live Broker Execution
      </span>
    </div>
  );
}

export function ErrorBanner({
  error,
  onRetry,
}: {
  error: unknown;
  onRetry?: () => void;
}) {
  if (!error) return null;
  const message =
    error instanceof Error ? error.message : typeof error === 'string' ? error : 'Request failed';
  const rejections = error instanceof ApiError ? error.rejections : [];

  return (
    <div
      role="alert"
      className="rounded-xl border border-red-500/40 bg-red-500/10 p-4 text-sm text-red-200"
    >
      <div className="flex items-start justify-between gap-3">
        <div className="flex items-start gap-2.5">
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-red-400" />
          <div>
            <p className="font-medium text-red-300">{message}</p>
            {rejections.length > 0 && (
              <ul className="mt-2 list-disc space-y-1 pl-4 text-xs text-red-200/90">
                {rejections.map((rej, idx) => (
                  <li key={idx}>{rej}</li>
                ))}
              </ul>
            )}
          </div>
        </div>
        {onRetry && (
          <button
            type="button"
            onClick={onRetry}
            className="shrink-0 rounded-lg border border-red-400/30 bg-red-500/20 px-3 py-1.5 text-xs font-medium text-red-100 hover:bg-red-500/30"
          >
            Retry
          </button>
        )}
      </div>
    </div>
  );
}

export function LoadingCard({ label = 'Loading live backend state...' }: { label?: string }) {
  return (
    <div className="flex items-center justify-center gap-3 rounded-xl border border-surface-3 bg-surface-1 py-16 text-sm text-gray-400">
      <RefreshCw className="h-5 w-5 animate-spin text-brand-400" />
      <span>{label}</span>
    </div>
  );
}

export function EmptyStateCard({
  icon,
  title,
  description,
  action,
}: {
  icon?: ReactNode;
  title: string;
  description: string;
  action?: ReactNode;
}) {
  return (
    <div className="rounded-xl border border-surface-3 bg-surface-1 p-10 text-center text-gray-400">
      <div className="mx-auto mb-3 flex h-10 w-10 items-center justify-center rounded-lg bg-surface-2 text-gray-400">
        {icon || <Info className="h-5 w-5" />}
      </div>
      <p className="text-sm font-semibold text-gray-200">{title}</p>
      <p className="mx-auto mt-1 max-w-md text-xs text-gray-500">{description}</p>
      {action && <div className="mt-4">{action}</div>}
    </div>
  );
}

export function ProvenanceBar({
  source,
  retrievedAt,
  isOfficialFeed,
  warnings = [],
}: {
  source?: string | null;
  retrievedAt?: string | null;
  isOfficialFeed?: boolean | null;
  warnings?: string[];
}) {
  const unofficial = isOfficialFeed === false;
  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center gap-2 text-xs text-gray-400">
        <span className="inline-flex items-center gap-1.5 rounded-md border border-surface-3 bg-surface-2 px-2.5 py-1 font-mono text-gray-300">
          <Database className="h-3.5 w-3.5 text-brand-400" />
          Source: {source || 'postgresql'}
        </span>
        <span className="rounded-md border border-surface-3 bg-surface-2 px-2.5 py-1 font-mono">
          Retrieved: {formatTimestampIst(retrievedAt)}
        </span>
        {isOfficialFeed === true && (
          <span className="rounded-md border border-green-500/30 bg-green-500/10 px-2.5 py-1 text-green-300">
            Official Exchange Feed
          </span>
        )}
        {unofficial && (
          <span className="rounded-md border border-amber-500/30 bg-amber-500/10 px-2.5 py-1 text-amber-300">
            Unofficial Dev Fallback Feed (Non-Production)
          </span>
        )}
      </div>
      {warnings.length > 0 && (
        <div className="rounded-lg border border-amber-500/30 bg-amber-500/5 px-3 py-2 text-xs text-amber-200">
          <ul className="space-y-1">
            {warnings.map((w, idx) => (
              <li key={idx} className="flex items-start gap-1.5">
                <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-amber-400" />
                <span>{w}</span>
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}
