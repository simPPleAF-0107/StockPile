'use client';

import { useCallback, useEffect, useMemo, useState } from 'react';
import Link from 'next/link';
import {
  ArrowUpDown,
  Filter,
  RefreshCw,
  Search,
  SlidersHorizontal,
} from 'lucide-react';
import {
  EmptyStateCard,
  ErrorBanner,
  LoadingCard,
  PaperDisclaimerBanner,
} from '@/components/ui/StateBanner';
import { formatNum, formatPct } from '@/lib/format';
import { api } from '@/services/api';
import type { ScannerRequest, ScannerResult } from '@/types/api';

const SECTORS = [
  'All Sectors',
  'Information Technology',
  'Financial Services',
  'Healthcare',
  'Consumer Goods',
  'Energy',
  'Automobile',
  'Industrials',
  'Metals & Mining',
  'Telecom',
];

const EXCHANGES = ['ALL', 'NSE', 'BSE'] as const;
const MARKET_CAPS = ['ALL', 'LARGE', 'MID', 'SMALL'] as const;
const TRENDS = ['ALL', 'BULLISH', 'BEARISH', 'SIDEWAYS'] as const;
const VOLUME_FILTERS = ['ALL', 'HIGH', 'ELEVATED', 'NORMAL', 'LOW'] as const;

type SortField =
  | 'composite_score'
  | 'fundamental_score'
  | 'technical_score'
  | 'sentiment_score'
  | 'quality_score'
  | 'rsi'
  | 'relative_volume';

function ScoreBadge({ score }: { score: number | null | undefined }) {
  if (score === null || score === undefined || !Number.isFinite(score)) {
    return <span className="font-mono text-xs text-gray-500">—</span>;
  }
  const color =
    score >= 80
      ? 'bg-green-400/10 text-green-400'
      : score >= 65
        ? 'bg-brand-300/10 text-brand-300'
        : score >= 45
          ? 'bg-amber-400/10 text-amber-400'
          : 'bg-red-400/10 text-red-400';
  return <span className={`rounded px-2 py-0.5 font-mono text-xs font-semibold ${color}`}>{score.toFixed(1)}</span>;
}

function DecisionBadge({ decision }: { decision: string }) {
  const styles: Record<string, string> = {
    STRONG_BUY: 'border-green-500/30 bg-green-500/20 text-green-400',
    BUY: 'border-green-500/20 bg-green-500/15 text-green-400',
    WATCH: 'border-amber-500/20 bg-amber-500/15 text-amber-400',
    HOLD: 'border-blue-500/20 bg-blue-500/15 text-blue-400',
    SELL: 'border-red-500/20 bg-red-500/15 text-red-400',
    AVOID: 'border-red-500/30 bg-red-500/20 text-red-400',
    INSUFFICIENT_EVIDENCE: 'border-gray-500/30 bg-gray-500/15 text-gray-300',
  };
  return (
    <span
      className={`rounded border px-2 py-0.5 text-xs font-semibold ${styles[decision] || 'border-surface-3 bg-surface-3 text-gray-300'}`}
    >
      {decision.replace(/_/g, ' ')}
    </span>
  );
}

function getNumericSortValue(row: ScannerResult, field: SortField): number {
  switch (field) {
    case 'composite_score':
      return row.scores.composite_score ?? Number.NEGATIVE_INFINITY;
    case 'fundamental_score':
      return row.scores.fundamental_score ?? Number.NEGATIVE_INFINITY;
    case 'technical_score':
      return row.scores.technical_score ?? Number.NEGATIVE_INFINITY;
    case 'sentiment_score':
      return row.scores.sentiment_score ?? Number.NEGATIVE_INFINITY;
    case 'quality_score':
      return row.scores.quality_score ?? Number.NEGATIVE_INFINITY;
    case 'rsi':
      return row.rsi ?? Number.NEGATIVE_INFINITY;
    case 'relative_volume':
      return row.relative_volume ?? Number.NEGATIVE_INFINITY;
  }
}

export default function MarketScannerPage() {
  const [exchange, setExchange] = useState<(typeof EXCHANGES)[number]>('ALL');
  const [sector, setSector] = useState('All Sectors');
  const [marketCap, setMarketCap] = useState<(typeof MARKET_CAPS)[number]>('ALL');
  const [trend, setTrend] = useState<(typeof TRENDS)[number]>('ALL');
  const [volumeFilter, setVolumeFilter] = useState<(typeof VOLUME_FILTERS)[number]>('ALL');
  const [minScore, setMinScore] = useState(0);
  const [sortBy, setSortBy] = useState<SortField>('composite_score');
  const [sortAsc, setSortAsc] = useState(false);

  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<unknown>(null);
  const [results, setResults] = useState<ScannerResult[]>([]);
  const [total, setTotal] = useState(0);
  const [source, setSource] = useState('postgresql');
  const [note, setNote] = useState<string | undefined>(undefined);

  const runScan = useCallback(async () => {
    setLoading(true);
    setError(null);
    const payload: ScannerRequest = {
      sort_by: sortBy,
      limit: 100,
      offset: 0,
    };
    if (exchange !== 'ALL') payload.exchange = exchange;
    if (sector !== 'All Sectors') payload.sectors = [sector];
    if (marketCap !== 'ALL') payload.market_cap = marketCap;
    if (trend !== 'ALL') payload.trend = trend;
    if (volumeFilter !== 'ALL') payload.volume_filter = volumeFilter;
    if (minScore > 0) payload.min_composite_score = minScore;

    try {
      const data = await api.runScanner(payload);
      setResults(data.results || []);
      setTotal(data.total ?? 0);
      setSource(data.source || 'postgresql');
      setNote(data.note);
    } catch (err) {
      setError(err);
      setResults([]);
    } finally {
      setLoading(false);
    }
  }, [exchange, marketCap, minScore, sector, sortBy, trend, volumeFilter]);

  useEffect(() => {
    void runScan();
  }, [runScan]);

  const handleSort = (col: SortField) => {
    if (sortBy === col) {
      setSortAsc((prev) => !prev);
    } else {
      setSortBy(col);
      setSortAsc(false);
    }
  };

  const sortedResults = useMemo(() => {
    return [...results].sort((a, b) => {
      const va = getNumericSortValue(a, sortBy);
      const vb = getNumericSortValue(b, sortBy);
      return sortAsc ? va - vb : vb - va;
    });
  }, [results, sortAsc, sortBy]);

  return (
    <div className="mx-auto max-w-[1600px] space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold text-white">Market Scanner</h1>
          <p className="mt-1 text-sm text-gray-400">
            DB-backed screening across latest persisted StockAnalysis records ({source})
          </p>
        </div>
        <span className="rounded-lg border border-surface-3 bg-surface-1 px-3 py-1.5 font-mono text-xs text-gray-300">
          Matches: {total}
        </span>
      </div>

      <PaperDisclaimerBanner />
      <ErrorBanner error={error} onRetry={runScan} />

      <div className="rounded-xl border border-surface-3 bg-surface-1 p-4">
        <div className="mb-3 flex items-center gap-2">
          <Filter className="h-4 w-4 text-brand-400" />
          <span className="text-sm font-medium text-gray-300">Screener Filters</span>
        </div>
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-7">
          <select
            aria-label="Exchange"
            value={exchange}
            onChange={(e) => setExchange(e.target.value as (typeof EXCHANGES)[number])}
            className="rounded-lg border border-surface-3 bg-surface-2 px-3 py-2 text-sm text-gray-200 focus:outline-none focus:ring-1 focus:ring-brand-500"
          >
            {EXCHANGES.map((ex) => (
              <option key={ex} value={ex}>
                {ex === 'ALL' ? 'All Exchanges' : ex}
              </option>
            ))}
          </select>
          <select
            aria-label="Sector"
            value={sector}
            onChange={(e) => setSector(e.target.value)}
            className="rounded-lg border border-surface-3 bg-surface-2 px-3 py-2 text-sm text-gray-200 focus:outline-none focus:ring-1 focus:ring-brand-500"
          >
            {SECTORS.map((s) => (
              <option key={s} value={s}>
                {s}
              </option>
            ))}
          </select>
          <select
            aria-label="Market Cap"
            value={marketCap}
            onChange={(e) => setMarketCap(e.target.value as (typeof MARKET_CAPS)[number])}
            className="rounded-lg border border-surface-3 bg-surface-2 px-3 py-2 text-sm text-gray-200 focus:outline-none focus:ring-1 focus:ring-brand-500"
          >
            {MARKET_CAPS.map((m) => (
              <option key={m} value={m}>
                {m === 'ALL' ? 'All Caps' : `${m} Cap`}
              </option>
            ))}
          </select>
          <select
            aria-label="Trend"
            value={trend}
            onChange={(e) => setTrend(e.target.value as (typeof TRENDS)[number])}
            className="rounded-lg border border-surface-3 bg-surface-2 px-3 py-2 text-sm text-gray-200 focus:outline-none focus:ring-1 focus:ring-brand-500"
          >
            {TRENDS.map((t) => (
              <option key={t} value={t}>
                {t === 'ALL' ? 'All Trends' : t}
              </option>
            ))}
          </select>
          <select
            aria-label="Volume Filter"
            value={volumeFilter}
            onChange={(e) => setVolumeFilter(e.target.value as (typeof VOLUME_FILTERS)[number])}
            className="rounded-lg border border-surface-3 bg-surface-2 px-3 py-2 text-sm text-gray-200 focus:outline-none focus:ring-1 focus:ring-brand-500"
          >
            {VOLUME_FILTERS.map((v) => (
              <option key={v} value={v}>
                {v === 'ALL' ? 'All Volume' : `${v} R.Vol`}
              </option>
            ))}
          </select>
          <div className="flex items-center gap-2">
            <label htmlFor="min-score-input" className="whitespace-nowrap text-xs text-gray-400">
              Min Score
            </label>
            <input
              id="min-score-input"
              type="number"
              min={0}
              max={100}
              value={minScore}
              onChange={(e) => setMinScore(Math.max(0, Math.min(100, Number(e.target.value) || 0)))}
              className="w-full rounded-lg border border-surface-3 bg-surface-2 px-3 py-2 font-mono text-sm text-gray-200 focus:outline-none focus:ring-1 focus:ring-brand-500"
            />
          </div>
          <button
            type="button"
            onClick={() => void runScan()}
            disabled={loading}
            className="flex items-center justify-center gap-2 rounded-lg bg-brand-600 px-4 py-2 text-sm font-medium text-white transition-colors hover:bg-brand-500 disabled:opacity-50"
          >
            {loading ? <RefreshCw className="h-4 w-4 animate-spin" /> : <Search className="h-4 w-4" />}
            Scan DB
          </button>
        </div>
      </div>

      {loading && results.length === 0 ? (
        <LoadingCard label="Running PostgreSQL market scan..." />
      ) : sortedResults.length === 0 ? (
        <EmptyStateCard
          icon={<SlidersHorizontal className="h-5 w-5" />}
          title="No persisted analyses match current filters"
          description={
            note ||
            'Analyse registered NSE/BSE equities on the Stock Analysis screen first to populate persisted records in PostgreSQL.'
          }
          action={
            <Link
              href="/stock-analysis"
              className="inline-flex items-center gap-2 rounded-lg bg-brand-600 px-4 py-2 text-xs font-medium text-white hover:bg-brand-500"
            >
              Open Stock Analysis
            </Link>
          }
        />
      ) : (
        <div className="overflow-hidden rounded-xl border border-surface-3 bg-surface-1">
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b border-surface-3 text-left text-xs uppercase tracking-wider text-gray-400">
                  <th className="px-4 py-3">Symbol</th>
                  <th className="px-4 py-3">Sector</th>
                  {(
                    [
                      { key: 'composite_score', label: 'Composite' },
                      { key: 'fundamental_score', label: 'Fund.' },
                      { key: 'technical_score', label: 'Tech.' },
                      { key: 'sentiment_score', label: 'Sent.' },
                      { key: 'quality_score', label: 'Quality' },
                    ] as const
                  ).map(({ key, label }) => (
                    <th
                      key={key}
                      onClick={() => handleSort(key)}
                      className="cursor-pointer px-4 py-3 hover:text-gray-200"
                    >
                      <div className="flex items-center gap-1">
                        {label}
                        <ArrowUpDown
                          className={`h-3 w-3 ${sortBy === key ? 'text-brand-400' : 'text-gray-600'}`}
                        />
                      </div>
                    </th>
                  ))}
                  <th className="px-4 py-3">Decision</th>
                  <th className="px-4 py-3">Trend</th>
                  <th
                    onClick={() => handleSort('rsi')}
                    className="cursor-pointer px-4 py-3 hover:text-gray-200"
                  >
                    <div className="flex items-center gap-1">
                      RSI
                      <ArrowUpDown
                        className={`h-3 w-3 ${sortBy === 'rsi' ? 'text-brand-400' : 'text-gray-600'}`}
                      />
                    </div>
                  </th>
                  <th
                    onClick={() => handleSort('relative_volume')}
                    className="cursor-pointer px-4 py-3 hover:text-gray-200"
                  >
                    <div className="flex items-center gap-1">
                      R.Vol
                      <ArrowUpDown
                        className={`h-3 w-3 ${sortBy === 'relative_volume' ? 'text-brand-400' : 'text-gray-600'}`}
                      />
                    </div>
                  </th>
                  <th className="px-4 py-3">Coverage</th>
                  <th className="px-4 py-3">Date</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-surface-3">
                {sortedResults.map((r) => {
                  const symLabel = r.symbol || `ID:${r.instrument.id}`;
                  return (
                    <tr key={r.instrument.id} className="transition-colors hover:bg-surface-2/50">
                      <td className="px-4 py-3">
                        {r.symbol ? (
                          <Link
                            href={`/stock-analysis?symbol=${encodeURIComponent(r.symbol)}&exchange=${encodeURIComponent(r.exchange || (exchange === 'BSE' ? 'BSE' : 'NSE'))}`}
                            className="block group"
                          >
                            <div className="font-mono font-semibold text-brand-300 group-hover:underline">
                              {symLabel}
                            </div>
                            <div className="max-w-[160px] truncate text-xs text-gray-400">
                              {r.instrument.company_name}
                            </div>
                          </Link>
                        ) : (
                          <div>
                            <div className="font-mono font-medium text-white">{symLabel}</div>
                            <div className="max-w-[160px] truncate text-xs text-gray-500">
                              {r.instrument.company_name}
                            </div>
                          </div>
                        )}
                      </td>
                      <td className="px-4 py-3 text-xs text-gray-400">{r.instrument.sector || '—'}</td>
                      <td className="px-4 py-3">
                        <ScoreBadge score={r.scores.composite_score} />
                      </td>
                      <td className="px-4 py-3">
                        <ScoreBadge score={r.scores.fundamental_score} />
                      </td>
                      <td className="px-4 py-3">
                        <ScoreBadge score={r.scores.technical_score} />
                      </td>
                      <td className="px-4 py-3">
                        <ScoreBadge score={r.scores.sentiment_score} />
                      </td>
                      <td className="px-4 py-3">
                        <ScoreBadge score={r.scores.quality_score} />
                      </td>
                      <td className="px-4 py-3">
                        <DecisionBadge decision={r.decision} />
                      </td>
                      <td className="px-4 py-3">
                        <span
                          className={`text-xs font-medium ${
                            r.trend === 'BULLISH'
                              ? 'text-green-400'
                              : r.trend === 'BEARISH'
                                ? 'text-red-400'
                                : 'text-gray-400'
                          }`}
                        >
                          {r.trend || '—'}
                        </span>
                      </td>
                      <td className="px-4 py-3 font-mono text-gray-300">{formatNum(r.rsi, 1)}</td>
                      <td className="px-4 py-3 font-mono text-gray-300">
                        {r.relative_volume !== null ? `${formatNum(r.relative_volume, 2)}x` : '—'}
                      </td>
                      <td className="px-4 py-3 font-mono text-xs text-gray-300">
                        {formatPct(r.data_coverage * 100, 0)}
                      </td>
                      <td className="px-4 py-3 font-mono text-xs text-gray-500">
                        {r.analysis_date || '—'}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  );
}
