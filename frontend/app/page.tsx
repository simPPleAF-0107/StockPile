'use client';

import { useCallback, useEffect, useState, type ElementType } from 'react';
import Link from 'next/link';
import {
  Activity,
  BarChart3,
  Briefcase,
  IndianRupee,
  RefreshCw,
  ShieldCheck,
  TrendingUp,
} from 'lucide-react';
import {
  EmptyStateCard,
  ErrorBanner,
  LoadingCard,
  PaperDisclaimerBanner,
  ProvenanceBar,
} from '@/components/ui/StateBanner';
import {
  drawdownMagnitudePct,
  formatDrawdownPct,
  formatInr,
  formatPct,
  isDrawdownBreached,
} from '@/lib/format';
import { api } from '@/services/api';
import type { MarketIndexSummary, MarketOverview, PortfolioResponse, RiskReport } from '@/types/api';

function MetricCard({
  title,
  value,
  change,
  icon: Icon,
  positive,
}: {
  title: string;
  value: string;
  change?: string;
  icon: ElementType;
  positive?: boolean;
}) {
  return (
    <div className="rounded-xl border border-surface-3 bg-surface-1 p-5">
      <div className="flex items-start justify-between">
        <div>
          <p className="text-xs font-medium uppercase tracking-wider text-gray-500">{title}</p>
          <p className="mt-1 font-mono text-2xl font-bold text-white">{value}</p>
          {change && (
            <p
              className={`mt-1 text-xs font-medium ${
                positive === true
                  ? 'text-accent-green'
                  : positive === false
                    ? 'text-accent-red'
                    : 'text-gray-400'
              }`}
            >
              {change}
            </p>
          )}
        </div>
        <div className="rounded-lg bg-surface-2 p-2">
          <Icon className="h-5 w-5 text-brand-400" />
        </div>
      </div>
    </div>
  );
}

function IndexRow({ label, data }: { label: string; data: MarketIndexSummary | null }) {
  return (
    <div className="flex items-center justify-between border-b border-surface-3 py-2.5 last:border-b-0">
      <div>
        <span className="text-sm font-medium text-gray-200">{label}</span>
        {data?.date && <p className="text-[11px] font-mono text-gray-500">{data.date}</p>}
      </div>
      {data ? (
        <div className="text-right font-mono">
          <div className="text-sm font-semibold text-white">
            {data.close.toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}
          </div>
          <div
            className={`text-xs ${
              data.change >= 0 ? 'text-accent-green' : 'text-accent-red'
            }`}
          >
            {data.change >= 0 ? '+' : ''}
            {data.change.toFixed(2)} ({formatPct(data.change_pct, 2, true)})
          </div>
        </div>
      ) : (
        <span className="font-mono text-xs text-gray-500">Unavailable in DB</span>
      )}
    </div>
  );
}

export default function DashboardPage() {
  const [loading, setLoading] = useState(true);
  const [market, setMarket] = useState<MarketOverview | null>(null);
  const [portfolios, setPortfolios] = useState<PortfolioResponse[]>([]);
  const [risk, setRisk] = useState<RiskReport | null>(null);
  const [error, setError] = useState<unknown>(null);

  const loadDashboard = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      let hadError = false;
      const [mktRes, portRes] = await Promise.allSettled([
        api.getMarketOverview(),
        api.listPortfolios(),
      ]);

      if (mktRes.status === 'fulfilled') {
        setMarket(mktRes.value);
      } else {
        setError(mktRes.reason);
        hadError = true;
      }

      if (portRes.status === 'fulfilled') {
        setPortfolios(portRes.value);
        if (portRes.value.length > 0) {
          try {
            const riskRes = await api.getPortfolioRisk(portRes.value[0].id);
            setRisk(riskRes);
          } catch {
            setRisk(null);
          }
        } else {
          setRisk(null);
        }
      } else if (!hadError) {
        setError(portRes.reason);
      }
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadDashboard();
  }, [loadDashboard]);

  const primary = portfolios[0] ?? null;
  const currentDdBreached = risk ? isDrawdownBreached(risk.current_drawdown, 5) : false;
  const maxDdMag = risk ? drawdownMagnitudePct(risk.max_drawdown) : null;
  const riskLabel = !primary
    ? 'No Portfolio'
    : risk?.insufficient_evidence
      ? 'Insufficient History'
      : currentDdBreached
        ? 'Drawdown Breach'
        : maxDdMag !== null && maxDdMag > 5
          ? 'Hist. DD > 5%'
          : 'Within Limits';

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold text-white">Overview</h1>
          <p className="mt-1 text-sm text-gray-400">
            StockPile — Indian Equity Investment Intelligence & Paper Portfolio Summary
          </p>
        </div>
        <button
          type="button"
          onClick={loadDashboard}
          disabled={loading}
          className="inline-flex items-center gap-2 rounded-lg border border-surface-3 bg-surface-1 px-3 py-2 text-xs font-medium text-gray-300 hover:bg-surface-2 disabled:opacity-50"
        >
          <RefreshCw className={`h-3.5 w-3.5 ${loading ? 'animate-spin' : ''}`} />
          Refresh
        </button>
      </div>

      <PaperDisclaimerBanner />
      <ErrorBanner error={error} onRetry={loadDashboard} />

      {loading && !market && portfolios.length === 0 ? (
        <LoadingCard label="Loading market overview and portfolio state..." />
      ) : (
        <>
          {primary ? (
            <div className="grid grid-cols-1 gap-4 md:grid-cols-2 lg:grid-cols-4">
              <MetricCard
                title={`Portfolio (${primary.name})`}
                value={formatInr(primary.total_value)}
                change={`Initial: ${formatInr(primary.initial_capital)}`}
                icon={IndianRupee}
              />
              <MetricCard
                title="Cash Available"
                value={formatInr(primary.cash_balance)}
                change={`Realized P&L: ${formatInr(primary.realized_pnl)}`}
                icon={Briefcase}
                positive={primary.realized_pnl >= 0}
              />
              <MetricCard
                title="Total Return"
                value={formatPct(primary.total_return_pct, 2, true)}
                change={`Mode: ${primary.trading_mode}`}
                icon={TrendingUp}
                positive={
                  primary.total_return_pct === null
                    ? undefined
                    : primary.total_return_pct >= 0
                }
              />
              <MetricCard
                title="Risk Status"
                value={riskLabel}
                change={
                  risk
                    ? `Max DD: ${formatDrawdownPct(risk.max_drawdown)} · Coverage: ${(risk.data_coverage * 100).toFixed(0)}%`
                    : 'Risk report unavailable'
                }
                icon={ShieldCheck}
                positive={risk ? !currentDdBreached : undefined}
              />
            </div>
          ) : (
            <EmptyStateCard
              icon={<Briefcase className="h-5 w-5" />}
              title="No PAPER portfolio initialized yet"
              description="Create a PAPER portfolio (INR 5,000 default capital) to track simulated holdings, statutory transaction charges, and risk metrics."
              action={
                <Link
                  href="/portfolio"
                  className="inline-flex items-center gap-2 rounded-lg bg-brand-600 px-4 py-2 text-xs font-medium text-white hover:bg-brand-500"
                >
                  Open Portfolio Setup
                </Link>
              }
            />
          )}

          <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
            <div className="space-y-4 rounded-xl border border-surface-3 bg-surface-1 p-5">
              <div className="flex items-center justify-between">
                <h2 className="flex items-center gap-2 text-lg font-semibold text-white">
                  <Activity className="h-5 w-5 text-brand-400" />
                  Indian Market Indices
                </h2>
                {market?.market_status?.status && (
                  <span className="rounded-md border border-surface-3 bg-surface-2 px-2.5 py-1 font-mono text-xs text-gray-300">
                    {market.market_status.status}
                    {market.market_status.reason ? ` · ${market.market_status.reason}` : ''}
                  </span>
                )}
              </div>

              {market ? (
                <>
                  <div>
                    <IndexRow label="NIFTY 50" data={market.nifty_50} />
                    <IndexRow label="SENSEX" data={market.sensex} />
                  </div>
                  <ProvenanceBar
                    source={market.source}
                    retrievedAt={market.retrieved_at}
                    isOfficialFeed={market.is_official_feed}
                    warnings={market.warnings}
                  />
                </>
              ) : (
                <p className="text-xs text-gray-500">Market overview unavailable from backend.</p>
              )}
            </div>

            <div className="rounded-xl border border-surface-3 bg-surface-1 p-5">
              <h2 className="mb-4 flex items-center gap-2 text-lg font-semibold text-white">
                <BarChart3 className="h-5 w-5 text-brand-400" />
                Research & Execution Workflow
              </h2>
              <div className="space-y-2">
                <Link
                  href="/market-scanner"
                  className="block w-full rounded-lg bg-surface-2 px-4 py-3 transition-colors hover:bg-surface-3"
                >
                  <span className="text-sm font-medium text-white">1. Market Scanner</span>
                  <p className="mt-0.5 text-xs text-gray-400">
                    Screen persisted PostgreSQL analyses across sectors, RSI, trend, and scores.
                  </p>
                </Link>
                <Link
                  href="/stock-analysis"
                  className="block w-full rounded-lg bg-surface-2 px-4 py-3 transition-colors hover:bg-surface-3"
                >
                  <span className="text-sm font-medium text-white">2. Stock Analysis & Thesis</span>
                  <p className="mt-0.5 text-xs text-gray-400">
                    Inspect fundamental, technical, quant, risk evidence, coverage, and create paper proposals.
                  </p>
                </Link>
                <Link
                  href="/approvals"
                  className="block w-full rounded-lg bg-surface-2 px-4 py-3 transition-colors hover:bg-surface-3"
                >
                  <span className="text-sm font-medium text-white">3. Paper Trade Approvals</span>
                  <p className="mt-0.5 text-xs text-gray-400">
                    Review risk gates, approve idempotently with 6-decimal Indian statutory cost breakdown.
                  </p>
                </Link>
                <Link
                  href="/risk-centre"
                  className="block w-full rounded-lg bg-surface-2 px-4 py-3 transition-colors hover:bg-surface-3"
                >
                  <span className="text-sm font-medium text-white">4. Risk & Stress Centre</span>
                  <p className="mt-0.5 text-xs text-gray-400">
                    Monitor VaR, CVaR, beta, sector exposure, and Nifty drop stress scenarios.
                  </p>
                </Link>
              </div>
            </div>
          </div>

          <div className="rounded-xl border border-surface-3 bg-surface-1 p-5">
            <h2 className="mb-3 text-sm font-semibold uppercase tracking-wider text-gray-300">
              Platform Invariants & Readiness
            </h2>
            <div className="grid grid-cols-2 gap-4 text-sm md:grid-cols-4">
              <div>
                <span className="text-xs text-gray-500">Execution Mode</span>
                <p className="font-mono font-semibold text-amber-400">PAPER ONLY</p>
              </div>
              <div>
                <span className="text-xs text-gray-500">Default Paper Capital</span>
                <p className="font-mono font-semibold text-white">₹5,000.00</p>
              </div>
              <div>
                <span className="text-xs text-gray-500">Analytical Engines</span>
                <p className="font-medium text-accent-green">Canonical ADR-008 Active</p>
              </div>
              <div>
                <span className="text-xs text-gray-500">ML Predictions</span>
                <p className="font-medium text-gray-400">Unavailable (ml_score = None)</p>
              </div>
            </div>
          </div>
        </>
      )}
    </div>
  );
}
