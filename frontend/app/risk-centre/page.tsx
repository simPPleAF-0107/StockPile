'use client';

import { useState, useEffect } from 'react';
import {
  ShieldAlert,
  AlertTriangle,
  TrendingDown,
  Activity,
  BarChart3,
  RefreshCw,
  CheckCircle2,
  XCircle,
} from 'lucide-react';

interface RiskMetrics {
  portfolio_value: number;
  cash: number;
  portfolio_volatility: number | null;
  var_95: number | null;
  var_99: number | null;
  cvar_95: number | null;
  max_drawdown: number;
  current_drawdown: number;
  sharpe_ratio: number | null;
  sortino_ratio: number | null;
  beta_vs_nifty: number | null;
  sector_exposure: Record<string, number>;
  concentration: Record<string, number>;
  risk_warnings: string[];
}

function RiskGauge({ value, max, label, unit = '%' }: { value: number; max: number; label: string; unit?: string }) {
  const pct = Math.min((Math.abs(value) / max) * 100, 100);
  const color = pct > 75 ? 'bg-red-500' : pct > 50 ? 'bg-amber-500' : 'bg-green-500';
  return (
    <div className="space-y-1">
      <div className="flex justify-between text-xs">
        <span className="text-gray-400">{label}</span>
        <span className="text-gray-200 font-medium">
          {value.toFixed(2)}{unit}
        </span>
      </div>
      <div className="h-2 bg-surface-3 rounded-full overflow-hidden">
        <div className={`h-full rounded-full ${color} transition-all`} style={{ width: `${pct}%` }} />
      </div>
    </div>
  );
}

function RiskCard({ title, value, subtitle, status }: { title: string; value: string; subtitle: string; status: 'safe' | 'warning' | 'danger' }) {
  const colors = {
    safe: 'border-green-500/30 bg-green-500/5',
    warning: 'border-amber-500/30 bg-amber-500/5',
    danger: 'border-red-500/30 bg-red-500/5',
  };
  const icons = {
    safe: <CheckCircle2 className="w-5 h-5 text-green-400" />,
    warning: <AlertTriangle className="w-5 h-5 text-amber-400" />,
    danger: <XCircle className="w-5 h-5 text-red-400" />,
  };
  return (
    <div className={`rounded-xl border p-4 ${colors[status]}`}>
      <div className="flex items-start justify-between">
        <div>
          <div className="text-xs text-gray-400 uppercase tracking-wider mb-1">{title}</div>
          <div className="text-xl font-bold text-white">{value}</div>
          <div className="text-xs text-gray-400 mt-1">{subtitle}</div>
        </div>
        {icons[status]}
      </div>
    </div>
  );
}

export default function RiskCentrePage() {
  const [metrics, setMetrics] = useState<RiskMetrics | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    // Placeholder — will connect to API
    setLoading(false);
    setMetrics({
      portfolio_value: 5000,
      cash: 5000,
      portfolio_volatility: null,
      var_95: null,
      var_99: null,
      cvar_95: null,
      max_drawdown: 0,
      current_drawdown: 0,
      sharpe_ratio: null,
      sortino_ratio: null,
      beta_vs_nifty: null,
      sector_exposure: {},
      concentration: {},
      risk_warnings: [],
    });
  }, []);

  if (loading) {
    return (
      <div className="flex items-center justify-center h-64">
        <RefreshCw className="w-6 h-6 text-brand-400 animate-spin" />
      </div>
    );
  }

  const r = metrics!;

  return (
    <div className="max-w-[1400px] mx-auto space-y-6">
      {/* Header */}
      <div>
        <h1 className="text-2xl font-bold text-white flex items-center gap-2">
          <ShieldAlert className="w-6 h-6 text-brand-400" />
          Risk Centre
        </h1>
        <p className="text-sm text-gray-400 mt-1">
          Real-time portfolio risk monitoring and exposure analysis
        </p>
      </div>

      {/* Key Risk Cards */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
        <RiskCard
          title="Max Drawdown"
          value={`${r.max_drawdown.toFixed(2)}%`}
          subtitle="Limit: 5.00%"
          status={r.max_drawdown > 5 ? 'danger' : r.max_drawdown > 3 ? 'warning' : 'safe'}
        />
        <RiskCard
          title="VaR (95%)"
          value={r.var_95 ? `₹${Math.abs(r.var_95).toFixed(0)}` : 'N/A'}
          subtitle="Daily Value-at-Risk"
          status={r.var_95 && Math.abs(r.var_95) > r.portfolio_value * 0.02 ? 'warning' : 'safe'}
        />
        <RiskCard
          title="Sharpe Ratio"
          value={r.sharpe_ratio?.toFixed(2) || 'N/A'}
          subtitle="Risk-adjusted return"
          status={r.sharpe_ratio && r.sharpe_ratio < 0.5 ? 'warning' : 'safe'}
        />
        <RiskCard
          title="Cash Reserve"
          value={`${((r.cash / r.portfolio_value) * 100).toFixed(1)}%`}
          subtitle="Minimum: 10%"
          status={(r.cash / r.portfolio_value) < 0.1 ? 'danger' : 'safe'}
        />
      </div>

      {/* Risk Gauges */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <div className="bg-surface-1 rounded-xl border border-surface-3 p-4 space-y-4">
          <h3 className="text-sm font-semibold text-gray-200 flex items-center gap-2">
            <Activity className="w-4 h-4 text-brand-400" />
            Risk Metrics
          </h3>
          <RiskGauge value={r.max_drawdown} max={5} label="Max Drawdown" />
          <RiskGauge value={r.current_drawdown} max={5} label="Current Drawdown" />
          <RiskGauge value={r.portfolio_volatility || 0} max={30} label="Portfolio Volatility" />
          <RiskGauge value={Math.abs(r.beta_vs_nifty || 0)} max={2} label="Beta vs Nifty 50" unit="" />
        </div>

        <div className="bg-surface-1 rounded-xl border border-surface-3 p-4 space-y-4">
          <h3 className="text-sm font-semibold text-gray-200 flex items-center gap-2">
            <BarChart3 className="w-4 h-4 text-brand-400" />
            Sector Exposure
          </h3>
          {Object.keys(r.sector_exposure).length === 0 ? (
            <div className="text-center py-8 text-gray-500 text-sm">
              No sector exposure data yet
            </div>
          ) : (
            Object.entries(r.sector_exposure).map(([sector, pct]) => (
              <RiskGauge key={sector} value={pct} max={35} label={sector} />
            ))
          )}
        </div>
      </div>

      {/* Risk Warnings */}
      <div className="bg-surface-1 rounded-xl border border-surface-3 p-4">
        <h3 className="text-sm font-semibold text-gray-200 flex items-center gap-2 mb-3">
          <AlertTriangle className="w-4 h-4 text-amber-400" />
          Active Warnings
        </h3>
        {r.risk_warnings.length === 0 ? (
          <div className="flex items-center gap-2 text-sm text-green-400">
            <CheckCircle2 className="w-4 h-4" />
            No active risk warnings
          </div>
        ) : (
          <ul className="space-y-2">
            {r.risk_warnings.map((w, i) => (
              <li key={i} className="flex items-start gap-2 text-sm text-amber-300">
                <AlertTriangle className="w-4 h-4 mt-0.5 shrink-0" />
                {w}
              </li>
            ))}
          </ul>
        )}
      </div>
    </div>
  );
}
