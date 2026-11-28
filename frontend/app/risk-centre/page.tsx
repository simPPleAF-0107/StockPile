'use client';

import { useCallback, useEffect, useState } from 'react';
import Link from 'next/link';
import {
  Activity,
  AlertTriangle,
  BarChart3,
  CheckCircle2,
  RefreshCw,
  ShieldAlert,
  TrendingDown,
  XCircle,
} from 'lucide-react';
import {
  EmptyStateCard,
  ErrorBanner,
  LoadingCard,
  PaperDisclaimerBanner,
} from '@/components/ui/StateBanner';
import {
  drawdownMagnitudePct,
  formatDrawdownPct,
  formatInr,
  formatNum,
  formatPct,
  isDrawdownBreached,
  isFiniteNumber,
} from '@/lib/format';
import { api } from '@/services/api';
import type { PortfolioResponse, RiskReport, StressTestResponse } from '@/types/api';

function RiskGauge({
  value,
  max,
  label,
  unit = '%',
}: {
  value: number | null;
  max: number;
  label: string;
  unit?: string;
}) {
  if (!isFiniteNumber(value)) {
    return (
      <div className="space-y-1">
        <div className="flex justify-between text-xs">
          <span className="text-gray-400">{label}</span>
          <span className="font-mono text-gray-500">N/A</span>
        </div>
        <div className="h-2 rounded-full bg-surface-3" />
      </div>
    );
  }
  const pct = Math.min((Math.abs(value) / max) * 100, 100);
  const color = pct > 75 ? 'bg-red-500' : pct > 50 ? 'bg-amber-500' : 'bg-green-500';
  return (
    <div className="space-y-1">
      <div className="flex justify-between text-xs">
        <span className="text-gray-400">{label}</span>
        <span className="font-mono font-medium text-gray-200">
          {value.toFixed(2)}
          {unit}
        </span>
      </div>
      <div className="h-2 overflow-hidden rounded-full bg-surface-3">
        <div className={`h-full rounded-full transition-all ${color}`} style={{ width: `${pct}%` }} />
      </div>
    </div>
  );
}

function RiskCard({
  title,
  value,
  subtitle,
  status,
}: {
  title: string;
  value: string;
  subtitle: string;
  status: 'safe' | 'warning' | 'danger';
}) {
  const colors = {
    safe: 'border-green-500/30 bg-green-500/5',
    warning: 'border-amber-500/30 bg-amber-500/5',
    danger: 'border-red-500/30 bg-red-500/5',
  };
  const icons = {
    safe: <CheckCircle2 className="h-5 w-5 text-green-400" />,
    warning: <AlertTriangle className="h-5 w-5 text-amber-400" />,
    danger: <XCircle className="h-5 w-5 text-red-400" />,
  };
  return (
    <div className={`rounded-xl border p-4 ${colors[status]}`}>
      <div className="flex items-start justify-between">
        <div>
          <div className="mb-1 text-xs uppercase tracking-wider text-gray-400">{title}</div>
          <div className="font-mono text-xl font-bold text-white">{value}</div>
          <div className="mt-1 text-xs text-gray-400">{subtitle}</div>
        </div>
        {icons[status]}
      </div>
    </div>
  );
}

export default function RiskCentrePage() {
  const [portfolios, setPortfolios] = useState<PortfolioResponse[]>([]);
  const [selectedId, setSelectedId] = useState('');
  const [metrics, setMetrics] = useState<RiskReport | null>(null);
  const [niftyDropPct, setNiftyDropPct] = useState(-10);
  const [stressResult, setStressResult] = useState<StressTestResponse | null>(null);

  const [loading, setLoading] = useState(true);
  const [stressLoading, setStressLoading] = useState(false);
  const [error, setError] = useState<unknown>(null);

  const loadPortfoliosAndRisk = useCallback(async (preferredId?: string) => {
    setLoading(true);
    setError(null);
    try {
      const list = await api.listPortfolios();
      setPortfolios(list);
      if (list.length === 0) {
        setSelectedId('');
        setMetrics(null);
        setStressResult(null);
        return;
      }
      const targetId =
        preferredId && list.some((p) => p.id === preferredId) ? preferredId : list[0].id;
      setSelectedId(targetId);
      const report = await api.getPortfolioRisk(targetId);
      setMetrics(report);
    } catch (err) {
      setError(err);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadPortfoliosAndRisk();
  }, [loadPortfoliosAndRisk]);

  const handlePortfolioSwitch = async (id: string) => {
    setSelectedId(id);
    setStressResult(null);
    setLoading(true);
    setError(null);
    try {
      const report = await api.getPortfolioRisk(id);
      setMetrics(report);
    } catch (err) {
      setError(err);
    } finally {
      setLoading(false);
    }
  };

  const handleStressTest = async () => {
    if (!selectedId) return;
    setStressLoading(true);
    setError(null);
    try {
      const res = await api.runStressTest(niftyDropPct, selectedId);
      setStressResult(res);
    } catch (err) {
      setError(err);
    } finally {
      setStressLoading(false);
    }
  };

  const cashReservePct =
    metrics && metrics.portfolio_value > 0 ? (metrics.cash / metrics.portfolio_value) * 100 : null;
  const maxDdMag = metrics ? drawdownMagnitudePct(metrics.max_drawdown) : null;
  const curDdMag = metrics ? drawdownMagnitudePct(metrics.current_drawdown) : null;
  const numHoldings = Number(metrics?.concentration?.num_holdings ?? 0);
  const topHoldingPct = isFiniteNumber(metrics?.concentration?.top_holding_pct)
    ? metrics.concentration.top_holding_pct
    : null;
  const top3Pct = isFiniteNumber(metrics?.concentration?.top_3_pct)
    ? metrics.concentration.top_3_pct
    : null;
  const hhi = isFiniteNumber(metrics?.concentration?.herfindahl_index)
    ? metrics.concentration.herfindahl_index
    : null;

  return (
    <div className="mx-auto max-w-[1500px] space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="flex items-center gap-2 text-2xl font-bold text-white">
            <ShieldAlert className="h-6 w-6 text-brand-400" />
            Risk & Stress Centre
          </h1>
          <p className="mt-1 text-sm text-gray-400">
            Stage 0.3 RiskEngine metrics: aligned returns, VaR/CVaR, drawdown gates, sector concentration, and market shock scenarios
          </p>
        </div>
        {portfolios.length > 0 && (
          <div className="flex items-center gap-2">
            <select
              aria-label="Portfolio"
              value={selectedId}
              onChange={(e) => void handlePortfolioSwitch(e.target.value)}
              className="rounded-lg border border-surface-3 bg-surface-1 px-3 py-2 text-sm text-gray-200"
            >
              {portfolios.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name} ({formatInr(p.total_value)})
                </option>
              ))}
            </select>
            <button
              type="button"
              onClick={() => void handlePortfolioSwitch(selectedId)}
              disabled={loading}
              className="rounded-lg border border-surface-3 bg-surface-1 p-2 text-gray-300 hover:bg-surface-2"
              title="Refresh Risk Report"
            >
              <RefreshCw className={`h-4 w-4 ${loading ? 'animate-spin' : ''}`} />
            </button>
          </div>
        )}
      </div>

      <PaperDisclaimerBanner />
      <ErrorBanner error={error} onRetry={() => void loadPortfoliosAndRisk(selectedId)} />

      {loading ? (
        <LoadingCard label="Computing portfolio risk report..." />
      ) : !metrics ? (
        <EmptyStateCard
          icon={<ShieldAlert className="h-5 w-5" />}
          title="No PAPER portfolio available for risk analysis"
          description="Create a PAPER portfolio first to monitor cash reserves, drawdown limits, VaR/CVaR, and stress scenarios."
          action={
            <Link
              href="/portfolio"
              className="inline-flex items-center gap-2 rounded-lg bg-brand-600 px-4 py-2 text-xs font-medium text-white hover:bg-brand-500"
            >
              Go to Portfolio
            </Link>
          }
        />
      ) : (
        <>
          {metrics.insufficient_evidence && (
            <div className="rounded-xl border border-amber-500/30 bg-amber-500/10 p-4 text-xs text-amber-200">
              <div className="flex items-start gap-2">
                <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-400" />
                <div>
                  <strong className="text-amber-300">Insufficient Return History</strong> · Data coverage:{' '}
                  <span className="font-mono">{formatPct(metrics.data_coverage * 100, 0)}</span>. Unavailable statistical ratios remain N/A rather than fabricated zeros.
                </div>
              </div>
            </div>
          )}

          {/* Top KPI Row */}
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
            <RiskCard
              title="Max / Current Drawdown"
              value={`${formatDrawdownPct(metrics.max_drawdown)} / ${formatDrawdownPct(metrics.current_drawdown)}`}
              subtitle="Hard Limit: 5.00% magnitude"
              status={
                isDrawdownBreached(metrics.current_drawdown, 5) ||
                isDrawdownBreached(metrics.max_drawdown, 5)
                  ? 'danger'
                  : (maxDdMag !== null && maxDdMag > 3) || (curDdMag !== null && curDdMag > 3)
                    ? 'warning'
                    : 'safe'
              }
            />
            <RiskCard
              title="VaR (95% / 99%) & CVaR"
              value={
                isFiniteNumber(metrics.var_95) ? formatInr(Math.abs(metrics.var_95)) : 'N/A'
              }
              subtitle={`99%: ${isFiniteNumber(metrics.var_99) ? formatInr(Math.abs(metrics.var_99)) : 'N/A'} · CVaR 95%: ${isFiniteNumber(metrics.cvar_95) ? formatInr(Math.abs(metrics.cvar_95)) : 'N/A'}`}
              status={
                isFiniteNumber(metrics.var_95) &&
                Math.abs(metrics.var_95) > metrics.portfolio_value * 0.02
                  ? 'warning'
                  : 'safe'
              }
            />
            <RiskCard
              title="Sharpe / Sortino"
              value={`${formatNum(metrics.sharpe_ratio, 2)} / ${formatNum(metrics.sortino_ratio, 2)}`}
              subtitle={`Cash Yield Assumed: ${formatPct((metrics.cash_yield_assumed ?? 0) * 100, 1)}`}
              status={
                isFiniteNumber(metrics.sharpe_ratio) && metrics.sharpe_ratio < 0.5
                  ? 'warning'
                  : 'safe'
              }
            />
            <RiskCard
              title="Cash Reserve"
              value={formatPct(cashReservePct, 1)}
              subtitle={`${formatInr(metrics.cash)} cash of ${formatInr(metrics.portfolio_value)} (Min: 10%)`}
              status={cashReservePct !== null && cashReservePct < 10 ? 'danger' : 'safe'}
            />
          </div>

          <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
            {/* Risk Gauges */}
            <div className="space-y-4 rounded-xl border border-surface-3 bg-surface-1 p-5">
              <h2 className="flex items-center gap-2 text-sm font-semibold text-gray-200">
                <Activity className="h-4 w-4 text-brand-400" />
                Portfolio Risk & Beta
              </h2>
              <RiskGauge value={maxDdMag} max={5} label="Max Drawdown Magnitude (vs 5% cap)" />
              <RiskGauge value={curDdMag} max={5} label="Current Drawdown Magnitude (vs 5% cap)" />
              <RiskGauge
                value={metrics.portfolio_volatility !== null ? metrics.portfolio_volatility * 100 : null}
                max={40}
                label="Annualized Volatility"
              />
              <RiskGauge
                value={metrics.beta_vs_nifty}
                max={2}
                label="Beta vs NIFTY 50"
                unit=""
              />
              <p className="text-[11px] text-gray-500">
                Coverage: {formatPct(metrics.data_coverage * 100, 0)} · Cash balance assumption:{' '}
                {formatPct((metrics.cash_yield_assumed ?? 0) * 100, 1)} assumed yield.
              </p>
            </div>

            {/* Sector Exposure */}
            <div className="space-y-4 rounded-xl border border-surface-3 bg-surface-1 p-5">
              <h2 className="flex items-center gap-2 text-sm font-semibold text-gray-200">
                <BarChart3 className="h-4 w-4 text-brand-400" />
                Sector Exposure (35% Max Limit)
              </h2>
              {Object.keys(metrics.sector_exposure).length === 0 ? (
                <div className="py-8 text-center text-xs text-gray-500">
                  No invested sector exposure (100% cash portfolio).
                </div>
              ) : (
                Object.entries(metrics.sector_exposure).map(([sector, pct]) => (
                  <RiskGauge key={sector} value={pct} max={35} label={sector} />
                ))
              )}
            </div>

            {/* Position Concentration */}
            <div className="space-y-4 rounded-xl border border-surface-3 bg-surface-1 p-5">
              <h2 className="flex items-center gap-2 text-sm font-semibold text-gray-200">
                <BarChart3 className="h-4 w-4 text-brand-400" />
                Position Concentration (20% Cap)
              </h2>
              {numHoldings === 0 ? (
                <div className="py-8 text-center text-xs text-gray-500">
                  No open holdings yet (0 positions; 100% cash).
                </div>
              ) : (
                <div className="space-y-4">
                  <RiskGauge value={topHoldingPct} max={20} label="Top Holding Weight (20% Cap)" />
                  <RiskGauge value={top3Pct} max={60} label="Top 3 Holdings Combined" />
                  <div className="grid grid-cols-2 gap-3 pt-1 text-xs">
                    <div className="rounded-lg bg-surface-2 px-3 py-2">
                      <span className="text-gray-400">Herfindahl Index</span>
                      <p className="font-mono text-sm font-semibold text-white">
                        {formatNum(hhi, 4)}
                      </p>
                    </div>
                    <div className="rounded-lg bg-surface-2 px-3 py-2">
                      <span className="text-gray-400">Open Positions</span>
                      <p className="font-mono text-sm font-semibold text-white">{numHoldings}</p>
                    </div>
                  </div>
                </div>
              )}
            </div>
          </div>

          {/* Stress Test */}
          <div className="space-y-4 rounded-xl border border-surface-3 bg-surface-1 p-5">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div>
                <h2 className="flex items-center gap-2 text-sm font-semibold text-white">
                  <TrendingDown className="h-4 w-4 text-amber-400" />
                  Nifty 50 Shock Stress Test
                </h2>
                <p className="mt-0.5 text-xs text-gray-400">
                  Deterministic shock evaluated via backend `/api/v1/risk/stress-test` against DB holdings and realized beta.
                </p>
              </div>
              <div className="flex items-center gap-3">
                <label htmlFor="nifty-drop-select" className="text-xs text-gray-400">
                  Shock Scenario:
                </label>
                <select
                  id="nifty-drop-select"
                  value={niftyDropPct}
                  onChange={(e) => setNiftyDropPct(Number(e.target.value))}
                  className="rounded-lg border border-surface-3 bg-surface-2 px-3 py-1.5 font-mono text-xs text-white"
                >
                  <option value={-5}>-5% Pullback</option>
                  <option value={-10}>-10% Correction</option>
                  <option value={-15}>-15% Drawdown</option>
                  <option value={-20}>-20% Bear Shock</option>
                  <option value={-30}>-30% Crash</option>
                </select>
                <button
                  type="button"
                  onClick={() => void handleStressTest()}
                  disabled={stressLoading}
                  className="rounded-lg bg-brand-600 px-4 py-1.5 text-xs font-medium text-white hover:bg-brand-500 disabled:opacity-50"
                >
                  {stressLoading ? 'Running...' : 'Run Stress Test'}
                </button>
              </div>
            </div>

            {stressResult && (
              <div className="space-y-2 rounded-lg border border-surface-3 bg-surface-2 p-4">
                <div className="grid grid-cols-2 gap-3 font-mono text-xs sm:grid-cols-4">
                  <div>
                    <span className="text-gray-400">Estimated Impact:</span>{' '}
                    <span className="font-semibold text-red-400">
                      {formatInr(stressResult.estimated_impact_inr)} (
                      {formatPct(stressResult.estimated_impact_pct)})
                    </span>
                  </div>
                  <div>
                    <span className="text-gray-400">Stressed Value:</span>{' '}
                    <span className="font-semibold text-white">
                      {formatInr(stressResult.stressed_portfolio_value)}
                    </span>
                  </div>
                  <div>
                    <span className="text-gray-400">Beta Used:</span>{' '}
                    <span className="text-white">{formatNum(stressResult.beta_used, 3)}</span>
                  </div>
                  <div>
                    <span className="text-gray-400">Scenario:</span>{' '}
                    <span className="text-gray-200">{stressResult.scenario}</span>
                  </div>
                </div>
                {stressResult.warnings.length > 0 && (
                  <ul className="space-y-1 border-t border-surface-3 pt-2 text-xs text-amber-200">
                    {stressResult.warnings.map((w, idx) => (
                      <li key={idx}>• {w}</li>
                    ))}
                  </ul>
                )}
              </div>
            )}
          </div>

          {/* Warnings */}
          <div className="rounded-xl border border-surface-3 bg-surface-1 p-5">
            <h2 className="mb-3 flex items-center gap-2 text-sm font-semibold text-gray-200">
              <AlertTriangle className="h-4 w-4 text-amber-400" />
              Active Risk & Data Warnings
            </h2>
            {metrics.risk_warnings.length === 0 ? (
              <div className="flex items-center gap-2 text-xs text-green-400">
                <CheckCircle2 className="h-4 w-4" />
                No active risk warnings reported by RiskEngine.
              </div>
            ) : (
              <ul className="space-y-2 text-xs text-amber-200">
                {metrics.risk_warnings.map((w, i) => (
                  <li key={i} className="flex items-start gap-2">
                    <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-amber-400" />
                    <span>{w}</span>
                  </li>
                ))}
              </ul>
            )}
          </div>
        </>
      )}
    </div>
  );
}
