'use client';

import { useState, useEffect } from 'react';
import {
  Briefcase,
  TrendingUp,
  TrendingDown,
  IndianRupee,
  PieChart,
  Plus,
  RefreshCw,
} from 'lucide-react';

interface Holding {
  symbol: string;
  company_name: string;
  quantity: number;
  average_price: number;
  current_price: number;
  current_value: number;
  unrealized_pnl: number;
  unrealized_pnl_pct: number;
  allocation_pct: number;
}

interface PortfolioSummary {
  name: string;
  initial_capital: number;
  cash_balance: number;
  total_value: number;
  total_return_pct: number;
  holdings: Holding[];
}

function MetricCard({
  label,
  value,
  subValue,
  icon: Icon,
  trend,
}: {
  label: string;
  value: string;
  subValue?: string;
  icon: React.ElementType;
  trend?: 'up' | 'down' | 'neutral';
}) {
  return (
    <div className="bg-surface-1 rounded-xl border border-surface-3 p-4">
      <div className="flex items-center justify-between mb-2">
        <span className="text-xs text-gray-400 uppercase tracking-wider">{label}</span>
        <Icon className="w-4 h-4 text-gray-500" />
      </div>
      <div className="text-xl font-bold text-white">{value}</div>
      {subValue && (
        <div
          className={`text-xs mt-1 font-medium ${trend === 'up' ? 'text-green-400' : trend === 'down' ? 'text-red-400' : 'text-gray-400'}`}
        >
          {subValue}
        </div>
      )}
    </div>
  );
}

export default function PortfolioPage() {
  const [portfolio, setPortfolio] = useState<PortfolioSummary | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    // Placeholder — will connect to API
    setLoading(false);
    setPortfolio({
      name: 'Primary Portfolio',
      initial_capital: 5000,
      cash_balance: 5000,
      total_value: 5000,
      total_return_pct: 0,
      holdings: [],
    });
  }, []);

  if (loading) {
    return (
      <div className="flex items-center justify-center h-64">
        <RefreshCw className="w-6 h-6 text-brand-400 animate-spin" />
      </div>
    );
  }

  const p = portfolio!;
  const investedValue = p.total_value - p.cash_balance;

  return (
    <div className="max-w-[1400px] mx-auto space-y-6">
      {/* Header */}
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-bold text-white">Portfolio</h1>
          <p className="text-sm text-gray-400 mt-1">{p.name} · Paper Trading</p>
        </div>
        <button className="bg-brand-600 hover:bg-brand-700 text-white rounded-lg px-4 py-2 text-sm font-medium flex items-center gap-2 transition-colors">
          <Plus className="w-4 h-4" />
          New Portfolio
        </button>
      </div>

      {/* Summary Cards */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
        <MetricCard
          label="Total Value"
          value={`₹${p.total_value.toLocaleString('en-IN')}`}
          icon={IndianRupee}
        />
        <MetricCard
          label="Total Return"
          value={`${p.total_return_pct >= 0 ? '+' : ''}${p.total_return_pct.toFixed(2)}%`}
          subValue={`₹${((p.total_value - p.initial_capital)).toFixed(0)} P&L`}
          icon={TrendingUp}
          trend={p.total_return_pct >= 0 ? 'up' : 'down'}
        />
        <MetricCard
          label="Invested"
          value={`₹${investedValue.toLocaleString('en-IN')}`}
          subValue={`${((investedValue / p.total_value) * 100).toFixed(1)}% deployed`}
          icon={PieChart}
        />
        <MetricCard
          label="Cash Balance"
          value={`₹${p.cash_balance.toLocaleString('en-IN')}`}
          subValue={`${((p.cash_balance / p.total_value) * 100).toFixed(1)}% available`}
          icon={Briefcase}
        />
      </div>

      {/* Holdings Table */}
      <div className="bg-surface-1 rounded-xl border border-surface-3 overflow-hidden">
        <div className="px-4 py-3 border-b border-surface-3">
          <h2 className="text-sm font-semibold text-gray-200">Holdings</h2>
        </div>
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b border-surface-3 text-gray-400 text-xs uppercase tracking-wider">
                <th className="px-4 py-3 text-left">Stock</th>
                <th className="px-4 py-3 text-right">Qty</th>
                <th className="px-4 py-3 text-right">Avg Price</th>
                <th className="px-4 py-3 text-right">CMP</th>
                <th className="px-4 py-3 text-right">Value</th>
                <th className="px-4 py-3 text-right">P&L</th>
                <th className="px-4 py-3 text-right">P&L %</th>
                <th className="px-4 py-3 text-right">Alloc %</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-surface-3">
              {p.holdings.length === 0 ? (
                <tr>
                  <td colSpan={8} className="px-4 py-12 text-center text-gray-500">
                    <Briefcase className="w-8 h-8 mx-auto mb-2 opacity-40" />
                    <p>No holdings yet</p>
                    <p className="text-xs mt-1">
                      Use the Scanner or Analysis page to find stocks, then approve trade proposals
                    </p>
                  </td>
                </tr>
              ) : (
                p.holdings.map((h, i) => (
                  <tr key={i} className="hover:bg-surface-2/50 transition-colors">
                    <td className="px-4 py-3">
                      <div className="font-medium text-white">{h.symbol}</div>
                      <div className="text-xs text-gray-500">{h.company_name}</div>
                    </td>
                    <td className="px-4 py-3 text-right text-gray-300">{h.quantity}</td>
                    <td className="px-4 py-3 text-right text-gray-300">
                      ₹{h.average_price.toFixed(2)}
                    </td>
                    <td className="px-4 py-3 text-right text-white font-medium">
                      ₹{h.current_price.toFixed(2)}
                    </td>
                    <td className="px-4 py-3 text-right text-gray-300">
                      ₹{h.current_value.toFixed(0)}
                    </td>
                    <td className="px-4 py-3 text-right">
                      <span
                        className={`flex items-center justify-end gap-1 ${h.unrealized_pnl >= 0 ? 'text-green-400' : 'text-red-400'}`}
                      >
                        {h.unrealized_pnl >= 0 ? (
                          <TrendingUp className="w-3 h-3" />
                        ) : (
                          <TrendingDown className="w-3 h-3" />
                        )}
                        ₹{Math.abs(h.unrealized_pnl).toFixed(0)}
                      </span>
                    </td>
                    <td
                      className={`px-4 py-3 text-right font-medium ${h.unrealized_pnl_pct >= 0 ? 'text-green-400' : 'text-red-400'}`}
                    >
                      {h.unrealized_pnl_pct >= 0 ? '+' : ''}
                      {h.unrealized_pnl_pct.toFixed(2)}%
                    </td>
                    <td className="px-4 py-3 text-right text-gray-400">
                      {h.allocation_pct.toFixed(1)}%
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
