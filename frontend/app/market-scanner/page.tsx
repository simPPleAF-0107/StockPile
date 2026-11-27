'use client';

import { useState } from 'react';
import {
  Search,
  SlidersHorizontal,
  TrendingUp,
  TrendingDown,
  ArrowUpDown,
  Filter,
  RefreshCw,
} from 'lucide-react';

interface ScanResult {
  symbol: string;
  company_name: string;
  sector: string;
  composite_score: number;
  fundamental_score: number;
  technical_score: number;
  decision: string;
  trend: string;
  rsi: number;
  relative_volume: number;
  price: number;
  change_pct: number;
}

const SECTORS = [
  'All Sectors',
  'Information Technology',
  'Financial Services',
  'Healthcare',
  'Consumer Goods',
  'Energy',
  'Automobile',
  'Infrastructure',
  'Metals & Mining',
  'Pharma',
  'Telecom',
];

const MARKET_CAPS = ['All', 'Large Cap', 'Mid Cap', 'Small Cap'];
const TRENDS = ['All', 'BULLISH', 'BEARISH', 'SIDEWAYS'];

function ScoreBadge({ score }: { score: number }) {
  const color =
    score >= 80
      ? 'text-green-400 bg-green-400/10'
      : score >= 65
        ? 'text-brand-300 bg-brand-300/10'
        : score >= 45
          ? 'text-amber-400 bg-amber-400/10'
          : 'text-red-400 bg-red-400/10';
  return (
    <span className={`px-2 py-0.5 rounded text-xs font-semibold ${color}`}>
      {score.toFixed(0)}
    </span>
  );
}

function DecisionBadge({ decision }: { decision: string }) {
  const styles: Record<string, string> = {
    STRONG_BUY: 'bg-green-500/20 text-green-400 border-green-500/30',
    BUY: 'bg-green-500/15 text-green-400 border-green-500/20',
    WATCH: 'bg-amber-500/15 text-amber-400 border-amber-500/20',
    HOLD: 'bg-blue-500/15 text-blue-400 border-blue-500/20',
    SELL: 'bg-red-500/15 text-red-400 border-red-500/20',
    AVOID: 'bg-red-500/20 text-red-400 border-red-500/30',
  };
  return (
    <span
      className={`px-2 py-0.5 rounded border text-xs font-semibold ${styles[decision] || 'bg-surface-3 text-gray-400 border-surface-3'}`}
    >
      {decision.replace('_', ' ')}
    </span>
  );
}

export default function MarketScannerPage() {
  const [sector, setSector] = useState('All Sectors');
  const [marketCap, setMarketCap] = useState('All');
  const [trend, setTrend] = useState('All');
  const [minScore, setMinScore] = useState(0);
  const [loading, setLoading] = useState(false);
  const [results, setResults] = useState<ScanResult[]>([]);
  const [sortBy, setSortBy] = useState<string>('composite_score');
  const [sortAsc, setSortAsc] = useState(false);

  const handleScan = async () => {
    setLoading(true);
    try {
      const params = new URLSearchParams();
      if (sector !== 'All Sectors') params.set('sectors', sector);
      if (marketCap !== 'All') params.set('market_cap', marketCap);
      if (trend !== 'All') params.set('trend', trend);
      if (minScore > 0) params.set('min_composite_score', String(minScore));
      params.set('sort_by', sortBy);
      params.set('limit', '100');

      const res = await fetch(`/api/v1/scanner?${params.toString()}`);
      if (res.ok) {
        const data = await res.json();
        setResults(data.items || []);
      }
    } catch {
      // Scanner not yet connected
      setResults([]);
    } finally {
      setLoading(false);
    }
  };

  const handleSort = (col: string) => {
    if (sortBy === col) setSortAsc(!sortAsc);
    else {
      setSortBy(col);
      setSortAsc(false);
    }
  };

  const sortedResults = [...results].sort((a, b) => {
    const va = (a as Record<string, unknown>)[sortBy] as number;
    const vb = (b as Record<string, unknown>)[sortBy] as number;
    return sortAsc ? va - vb : vb - va;
  });

  return (
    <div className="max-w-[1600px] mx-auto space-y-6">
      {/* Header */}
      <div>
        <h1 className="text-2xl font-bold text-white">Market Scanner</h1>
        <p className="text-sm text-gray-400 mt-1">
          Scan NSE & BSE equities across fundamental, technical, and ML dimensions
        </p>
      </div>

      {/* Filters */}
      <div className="bg-surface-1 rounded-xl border border-surface-3 p-4">
        <div className="flex items-center gap-2 mb-3">
          <Filter className="w-4 h-4 text-brand-400" />
          <span className="text-sm font-medium text-gray-300">Filters</span>
        </div>
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-5 gap-3">
          <select
            value={sector}
            onChange={(e) => setSector(e.target.value)}
            className="bg-surface-2 border border-surface-3 rounded-lg px-3 py-2 text-sm text-gray-200 focus:outline-none focus:ring-1 focus:ring-brand-500"
          >
            {SECTORS.map((s) => (
              <option key={s}>{s}</option>
            ))}
          </select>
          <select
            value={marketCap}
            onChange={(e) => setMarketCap(e.target.value)}
            className="bg-surface-2 border border-surface-3 rounded-lg px-3 py-2 text-sm text-gray-200 focus:outline-none focus:ring-1 focus:ring-brand-500"
          >
            {MARKET_CAPS.map((m) => (
              <option key={m}>{m}</option>
            ))}
          </select>
          <select
            value={trend}
            onChange={(e) => setTrend(e.target.value)}
            className="bg-surface-2 border border-surface-3 rounded-lg px-3 py-2 text-sm text-gray-200 focus:outline-none focus:ring-1 focus:ring-brand-500"
          >
            {TRENDS.map((t) => (
              <option key={t}>{t}</option>
            ))}
          </select>
          <div className="flex items-center gap-2">
            <label className="text-xs text-gray-400 whitespace-nowrap">Min Score</label>
            <input
              type="number"
              min={0}
              max={100}
              value={minScore}
              onChange={(e) => setMinScore(Number(e.target.value))}
              className="w-20 bg-surface-2 border border-surface-3 rounded-lg px-3 py-2 text-sm text-gray-200 focus:outline-none focus:ring-1 focus:ring-brand-500"
            />
          </div>
          <button
            onClick={handleScan}
            disabled={loading}
            className="bg-brand-600 hover:bg-brand-700 disabled:opacity-50 text-white rounded-lg px-4 py-2 text-sm font-medium flex items-center justify-center gap-2 transition-colors"
          >
            {loading ? (
              <RefreshCw className="w-4 h-4 animate-spin" />
            ) : (
              <Search className="w-4 h-4" />
            )}
            Scan Market
          </button>
        </div>
      </div>

      {/* Results Table */}
      <div className="bg-surface-1 rounded-xl border border-surface-3 overflow-hidden">
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b border-surface-3 text-gray-400 text-xs uppercase tracking-wider">
                {[
                  { key: 'symbol', label: 'Symbol' },
                  { key: 'sector', label: 'Sector' },
                  { key: 'composite_score', label: 'Composite' },
                  { key: 'fundamental_score', label: 'Fund.' },
                  { key: 'technical_score', label: 'Tech.' },
                  { key: 'decision', label: 'Decision' },
                  { key: 'trend', label: 'Trend' },
                  { key: 'rsi', label: 'RSI' },
                  { key: 'relative_volume', label: 'R.Vol' },
                  { key: 'change_pct', label: 'Change' },
                ].map(({ key, label }) => (
                  <th
                    key={key}
                    onClick={() => handleSort(key)}
                    className="px-4 py-3 text-left cursor-pointer hover:text-gray-200 transition-colors"
                  >
                    <div className="flex items-center gap-1">
                      {label}
                      {sortBy === key && (
                        <ArrowUpDown className="w-3 h-3 text-brand-400" />
                      )}
                    </div>
                  </th>
                ))}
              </tr>
            </thead>
            <tbody className="divide-y divide-surface-3">
              {sortedResults.length === 0 ? (
                <tr>
                  <td colSpan={10} className="px-4 py-12 text-center text-gray-500">
                    <SlidersHorizontal className="w-8 h-8 mx-auto mb-2 opacity-40" />
                    <p>Configure filters and click &quot;Scan Market&quot; to find stocks</p>
                  </td>
                </tr>
              ) : (
                sortedResults.map((r, i) => (
                  <tr
                    key={i}
                    className="hover:bg-surface-2/50 transition-colors cursor-pointer"
                  >
                    <td className="px-4 py-3">
                      <div>
                        <div className="font-medium text-white">{r.symbol}</div>
                        <div className="text-xs text-gray-500 truncate max-w-[140px]">
                          {r.company_name}
                        </div>
                      </div>
                    </td>
                    <td className="px-4 py-3 text-gray-400 text-xs">{r.sector}</td>
                    <td className="px-4 py-3">
                      <ScoreBadge score={r.composite_score} />
                    </td>
                    <td className="px-4 py-3">
                      <ScoreBadge score={r.fundamental_score} />
                    </td>
                    <td className="px-4 py-3">
                      <ScoreBadge score={r.technical_score} />
                    </td>
                    <td className="px-4 py-3">
                      <DecisionBadge decision={r.decision} />
                    </td>
                    <td className="px-4 py-3">
                      <span
                        className={`text-xs font-medium ${r.trend === 'BULLISH' ? 'text-green-400' : r.trend === 'BEARISH' ? 'text-red-400' : 'text-gray-400'}`}
                      >
                        {r.trend}
                      </span>
                    </td>
                    <td className="px-4 py-3 text-gray-300">{r.rsi?.toFixed(1)}</td>
                    <td className="px-4 py-3 text-gray-300">
                      {r.relative_volume?.toFixed(1)}x
                    </td>
                    <td className="px-4 py-3">
                      <span
                        className={`flex items-center gap-1 text-xs font-medium ${r.change_pct >= 0 ? 'text-green-400' : 'text-red-400'}`}
                      >
                        {r.change_pct >= 0 ? (
                          <TrendingUp className="w-3 h-3" />
                        ) : (
                          <TrendingDown className="w-3 h-3" />
                        )}
                        {r.change_pct?.toFixed(2)}%
                      </span>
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
