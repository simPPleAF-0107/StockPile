'use client';

import { useState } from 'react';
import { Search, TrendingUp, TrendingDown, Minus } from 'lucide-react';

export default function StockAnalysisPage() {
  const [symbol, setSymbol] = useState('');
  const [loading, setLoading] = useState(false);
  const [analysis, setAnalysis] = useState<any>(null);
  const [error, setError] = useState('');

  async function handleAnalyze() {
    if (!symbol.trim()) return;
    setLoading(true);
    setError('');
    setAnalysis(null);

    try {
      const res = await fetch(
        `/api/v1/analysis/${symbol.toUpperCase()}?exchange=NSE`
      );
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(err.detail || 'Analysis failed');
      }
      setAnalysis(await res.json());
    } catch (e: any) {
      setError(e.message);
    } finally {
      setLoading(false);
    }
  }

  const decisionColors: Record<string, string> = {
    STRONG_BUY: 'text-accent-green bg-accent-green/10 border-accent-green/30',
    BUY: 'text-green-400 bg-green-400/10 border-green-400/30',
    HOLD: 'text-amber-400 bg-amber-400/10 border-amber-400/30',
    WATCH: 'text-blue-400 bg-blue-400/10 border-blue-400/30',
    AVOID: 'text-accent-red bg-accent-red/10 border-accent-red/30',
    INSUFFICIENT_EVIDENCE: 'text-gray-400 bg-gray-400/10 border-gray-400/30',
  };

  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-bold text-white">Stock Analysis</h1>

      {/* Search */}
      <div className="flex gap-3">
        <div className="relative flex-1 max-w-md">
          <Search className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-gray-500" />
          <input
            type="text"
            placeholder="Enter NSE symbol (e.g. RELIANCE, TCS, INFY)"
            value={symbol}
            onChange={(e) => setSymbol(e.target.value.toUpperCase())}
            onKeyDown={(e) => e.key === 'Enter' && handleAnalyze()}
            className="w-full pl-10 pr-4 py-3 bg-surface-1 border border-surface-3 rounded-xl text-white placeholder-gray-500 focus:outline-none focus:border-brand-500 font-mono"
          />
        </div>
        <button
          onClick={handleAnalyze}
          disabled={loading || !symbol.trim()}
          className="px-6 py-3 bg-brand-600 hover:bg-brand-500 disabled:opacity-50 text-white rounded-xl font-medium transition-colors"
        >
          {loading ? 'Analysing...' : 'Analyse'}
        </button>
      </div>

      {error && (
        <div className="p-4 bg-red-500/10 border border-red-500/30 rounded-xl text-red-400 text-sm">
          {error}
        </div>
      )}

      {/* Results */}
      {analysis && (
        <div className="space-y-4">
          {/* Header */}
          <div className="flex items-center justify-between bg-surface-1 rounded-xl border border-surface-3 p-5">
            <div>
              <h2 className="text-xl font-bold text-white">{analysis.symbol}</h2>
              <p className="text-gray-500 text-sm">{analysis.exchange} · {analysis.analysis_date}</p>
              <p className="text-2xl font-bold text-white mt-1 font-mono">
                ₹{analysis.current_price?.toFixed(2)}
              </p>
            </div>
            <div className="text-right">
              <div className={`inline-flex px-4 py-2 rounded-lg border text-lg font-bold ${decisionColors[analysis.decision] || ''}`}>
                {analysis.decision}
              </div>
              <p className="text-3xl font-bold text-white mt-2">
                {analysis.scores?.composite_score?.toFixed(1)}<span className="text-lg text-gray-500">/100</span>
              </p>
            </div>
          </div>

          {/* Scores Grid */}
          <div className="grid grid-cols-2 md:grid-cols-5 gap-3">
            {[
              { label: 'Fundamental', value: analysis.scores?.fundamental_score },
              { label: 'Technical', value: analysis.scores?.technical_score },
              { label: 'ML Prediction', value: analysis.scores?.ml_score },
              { label: 'Sentiment', value: analysis.scores?.sentiment_score },
              { label: 'Quality', value: analysis.scores?.quality_score },
            ].map(({ label, value }) => (
              <div key={label} className="bg-surface-1 rounded-lg border border-surface-3 p-3 text-center">
                <p className="text-xs text-gray-500 uppercase tracking-wider">{label}</p>
                <p className="text-xl font-bold text-white mt-1 font-mono">
                  {value != null ? value.toFixed(1) : '—'}
                </p>
              </div>
            ))}
          </div>

          {/* Trend & Momentum */}
          <div className="grid grid-cols-3 gap-3">
            <div className="bg-surface-1 rounded-lg border border-surface-3 p-4">
              <p className="text-xs text-gray-500">Trend</p>
              <div className="flex items-center gap-2 mt-1">
                {analysis.trend?.includes('BULL') ? (
                  <TrendingUp className="w-5 h-5 text-accent-green" />
                ) : analysis.trend?.includes('BEAR') ? (
                  <TrendingDown className="w-5 h-5 text-accent-red" />
                ) : (
                  <Minus className="w-5 h-5 text-gray-400" />
                )}
                <span className="font-medium text-white">{analysis.trend}</span>
              </div>
            </div>
            <div className="bg-surface-1 rounded-lg border border-surface-3 p-4">
              <p className="text-xs text-gray-500">Momentum</p>
              <p className="font-medium text-white mt-1">{analysis.momentum}</p>
            </div>
            <div className="bg-surface-1 rounded-lg border border-surface-3 p-4">
              <p className="text-xs text-gray-500">Volatility</p>
              <p className="font-medium text-white mt-1">{analysis.volatility_regime}</p>
            </div>
          </div>

          {/* Evidence */}
          {analysis.evidence?.length > 0 && (
            <div className="bg-surface-1 rounded-xl border border-surface-3 p-5">
              <h3 className="text-sm font-semibold text-gray-400 uppercase tracking-wider mb-3">
                Evidence
              </h3>
              <ul className="space-y-2">
                {analysis.evidence.map((e: string, i: number) => (
                  <li key={i} className="text-sm text-gray-300 flex gap-2">
                    <span className="text-brand-400 mt-0.5">•</span>
                    {e}
                  </li>
                ))}
              </ul>
            </div>
          )}

          {/* Key Indicators */}
          {analysis.technical_indicators && (
            <div className="bg-surface-1 rounded-xl border border-surface-3 p-5">
              <h3 className="text-sm font-semibold text-gray-400 uppercase tracking-wider mb-3">
                Technical Indicators
              </h3>
              <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
                {Object.entries(analysis.technical_indicators)
                  .filter(([_, v]) => v != null)
                  .slice(0, 12)
                  .map(([key, val]) => (
                    <div key={key} className="text-sm">
                      <span className="text-gray-500">{key.replace(/_/g, ' ')}</span>
                      <p className="text-white font-mono">{(val as number).toFixed(2)}</p>
                    </div>
                  ))}
              </div>
            </div>
          )}

          <p className="text-xs text-gray-600 italic">{analysis.source}</p>
        </div>
      )}
    </div>
  );
}
