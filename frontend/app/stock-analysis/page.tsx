'use client';

import { Suspense, useCallback, useEffect, useState, type FormEvent } from 'react';
import Link from 'next/link';
import { useSearchParams } from 'next/navigation';
import {
  AlertTriangle,
  BarChart3,
  CheckCircle2,
  ClipboardPlus,
  Minus,
  RefreshCw,
  Search,
  ShieldAlert,
  TrendingDown,
  TrendingUp,
} from 'lucide-react';
import { PriceChart } from '@/components/charts/PriceChart';
import {
  EmptyStateCard,
  ErrorBanner,
  LoadingCard,
  PaperDisclaimerBanner,
  ProvenanceBar,
} from '@/components/ui/StateBanner';
import {
  buildInvalidationConditions,
  formatInr,
  formatNum,
  formatPct,
  formatTimestampIst,
  getPiotroskiDisplay,
  isFiniteNumber,
  normalizeEvidenceItem,
} from '@/lib/format';
import { api } from '@/services/api';
import type {
  AnalysisResponse,
  FundamentalAnalysisResponse,
  InstrumentHistoryResponse,
  InstrumentSearchItem,
  PortfolioResponse,
  ProposalResponse,
  TechnicalAnalysisResponse,
} from '@/types/api';

const DECISION_COLORS: Record<string, string> = {
  STRONG_BUY: 'border-accent-green/30 bg-accent-green/10 text-accent-green',
  BUY: 'border-green-400/30 bg-green-400/10 text-green-400',
  HOLD: 'border-amber-400/30 bg-amber-400/10 text-amber-400',
  WATCH: 'border-blue-400/30 bg-blue-400/10 text-blue-400',
  SELL: 'border-red-400/30 bg-red-400/10 text-red-400',
  AVOID: 'border-accent-red/30 bg-accent-red/10 text-accent-red',
  INSUFFICIENT_EVIDENCE: 'border-gray-400/30 bg-gray-500/10 text-gray-300',
};

function ScoreCell({ label, value, subtitle }: { label: string; value: number | null; subtitle?: string }) {
  return (
    <div className="rounded-lg border border-surface-3 bg-surface-1 p-3 text-center">
      <p className="text-xs uppercase tracking-wider text-gray-400">{label}</p>
      <p className="mt-1 font-mono text-xl font-bold text-white">
        {isFiniteNumber(value) ? value.toFixed(1) : '—'}
      </p>
      {subtitle && <p className="mt-0.5 text-[11px] text-gray-500">{subtitle}</p>}
    </div>
  );
}

function StockAnalysisContent() {
  const searchParams = useSearchParams();
  const initialSym = (searchParams.get('symbol') || '').toUpperCase();
  const initialExch = searchParams.get('exchange') === 'BSE' ? 'BSE' : 'NSE';

  const [symbol, setSymbol] = useState(initialSym);
  const [exchange, setExchange] = useState<'NSE' | 'BSE'>(initialExch);
  const [instruments, setInstruments] = useState<InstrumentSearchItem[]>([]);

  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [analysis, setAnalysis] = useState<AnalysisResponse | null>(null);
  const [history, setHistory] = useState<InstrumentHistoryResponse | null>(null);
  const [technical, setTechnical] = useState<TechnicalAnalysisResponse | null>(null);
  const [fundamental, setFundamental] = useState<FundamentalAnalysisResponse | null>(null);

  // Paper proposal creation state
  const [portfolios, setPortfolios] = useState<PortfolioResponse[]>([]);
  const [selectedPortfolioId, setSelectedPortfolioId] = useState('');
  const [side, setSide] = useState<'BUY' | 'SELL'>('BUY');
  const [quantity, setQuantity] = useState('1');
  const [entryPrice, setEntryPrice] = useState('');
  const [stopLoss, setStopLoss] = useState('');
  const [targetPrice, setTargetPrice] = useState('');
  const [submittingProp, setSubmittingProp] = useState(false);
  const [proposalError, setProposalError] = useState<unknown>(null);
  const [createdProposal, setCreatedProposal] = useState<ProposalResponse | null>(null);

  useEffect(() => {
    api
      .searchInstruments(symbol.trim(), exchange, 15)
      .then(setInstruments)
      .catch(() => setInstruments([]));
  }, [exchange, symbol]);

  useEffect(() => {
    api
      .listPortfolios()
      .then((list) => {
        setPortfolios(list);
        if (list.length > 0) setSelectedPortfolioId((prev) => prev || list[0].id);
      })
      .catch(() => setPortfolios([]));
  }, []);

  const runAnalysis = useCallback(
    async (targetSym: string, targetExch: 'NSE' | 'BSE') => {
      const clean = targetSym.trim().toUpperCase();
      if (!clean) return;
      setLoading(true);
      setError(null);
      setCreatedProposal(null);
      setProposalError(null);

      try {
        const [fullRes, histRes, techRes, fundRes] = await Promise.allSettled([
          api.getFullAnalysis(clean, targetExch),
          api.getInstrumentHistory(clean, targetExch),
          api.getTechnicalAnalysis(clean, targetExch),
          api.getFundamentalAnalysis(clean, targetExch),
        ]);

        if (fullRes.status === 'rejected') {
          setAnalysis(null);
          setHistory(null);
          setTechnical(null);
          setFundamental(null);
          setError(fullRes.reason);
          return;
        }

        const full = fullRes.value;
        setAnalysis(full);
        if (isFiniteNumber(full.current_price)) {
          setEntryPrice(full.current_price.toFixed(2));
          setStopLoss((full.current_price * 0.97).toFixed(2));
          setTargetPrice((full.current_price * 1.06).toFixed(2));
        } else {
          setEntryPrice('');
          setStopLoss('');
          setTargetPrice('');
        }

        setHistory(histRes.status === 'fulfilled' ? histRes.value : null);
        setTechnical(techRes.status === 'fulfilled' ? techRes.value : null);
        setFundamental(fundRes.status === 'fulfilled' ? fundRes.value : null);
      } finally {
        setLoading(false);
      }
    },
    []
  );

  useEffect(() => {
    if (initialSym) {
      void runAnalysis(initialSym, initialExch);
    }
  }, [initialExch, initialSym, runAnalysis]);

  const handleCreateProposal = async (e: FormEvent) => {
    e.preventDefault();
    if (!analysis?.instrument_id || !selectedPortfolioId) return;
    setProposalError(null);
    setCreatedProposal(null);

    const qtyInt = Number.parseInt(quantity, 10);
    const entryNum = Number.parseFloat(entryPrice);
    const slNum = stopLoss.trim() ? Number.parseFloat(stopLoss) : null;
    const tgtNum = targetPrice.trim() ? Number.parseFloat(targetPrice) : null;
    if (!Number.isInteger(qtyInt) || qtyInt <= 0) {
      setProposalError('Quantity must be a positive whole-share integer.');
      return;
    }
    if (!Number.isFinite(entryNum) || entryNum <= 0) {
      setProposalError('Entry price must be positive.');
      return;
    }

    setSubmittingProp(true);
    try {
      const created = await api.createProposal(selectedPortfolioId, {
        instrument_id: analysis.instrument_id,
        side,
        quantity: qtyInt,
        entry_price: entryNum,
        stop_loss: slNum,
        target_price: tgtNum,
        strategy_name: 'analysis_workbench',
      });
      setCreatedProposal(created);
    } catch (err) {
      setProposalError(err);
    } finally {
      setSubmittingProp(false);
    }
  };

  const invalidationConditions = analysis ? buildInvalidationConditions(analysis) : [];
  const piotroskiDisplay = getPiotroskiDisplay(fundamental);
  const quantComponent = analysis?.components?.quant;
  const riskComponent = analysis?.components?.risk;
  const dqSource = typeof analysis?.data_quality?.source === 'string' ? analysis.data_quality.source : analysis?.source;
  const dqRetrieved = typeof analysis?.data_quality?.retrieved_at === 'string' ? analysis.data_quality.retrieved_at : null;
  const dqOfficial =
    typeof analysis?.data_quality?.provider_is_official_feed === 'boolean'
      ? analysis.data_quality.provider_is_official_feed
      : null;

  return (
    <div className="mx-auto max-w-[1500px] space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-white">Stock Analysis</h1>
        <p className="mt-1 text-sm text-gray-400">
          Evidence-backed ADR-008 canonical evaluation, risk vetoes, and paper proposal creation
        </p>
      </div>

      <PaperDisclaimerBanner />

      <div className="space-y-3 rounded-xl border border-surface-3 bg-surface-1 p-4">
        <div className="flex flex-wrap gap-3">
          <div className="relative min-w-[260px] flex-1">
            <Search className="absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-gray-500" />
            <input
              type="text"
              placeholder="Search symbol or company (e.g. RELIANCE, TCS, INFY)"
              value={symbol}
              onChange={(e) => setSymbol(e.target.value.toUpperCase())}
              onKeyDown={(e) => {
                if (e.key === 'Enter') void runAnalysis(symbol, exchange);
              }}
              className="w-full rounded-xl border border-surface-3 bg-surface-2 py-2.5 pl-10 pr-4 font-mono text-sm text-white placeholder-gray-500 focus:border-brand-500 focus:outline-none"
            />
          </div>
          <select
            aria-label="Exchange"
            value={exchange}
            onChange={(e) => setExchange(e.target.value === 'BSE' ? 'BSE' : 'NSE')}
            className="rounded-xl border border-surface-3 bg-surface-2 px-3 py-2.5 text-sm text-gray-200 focus:outline-none focus:ring-1 focus:ring-brand-500"
          >
            <option value="NSE">NSE</option>
            <option value="BSE">BSE</option>
          </select>
          <button
            type="button"
            onClick={() => void runAnalysis(symbol, exchange)}
            disabled={loading || !symbol.trim()}
            className="flex items-center gap-2 rounded-xl bg-brand-600 px-5 py-2.5 text-sm font-medium text-white hover:bg-brand-500 disabled:opacity-50"
          >
            {loading && <RefreshCw className="h-4 w-4 animate-spin" />}
            {loading ? 'Analysing...' : 'Analyse'}
          </button>
        </div>

        {instruments.length > 0 && (
          <div className="flex flex-wrap items-center gap-1.5 text-xs">
            <span className="text-gray-500">Registered DB symbols:</span>
            {instruments.slice(0, 8).map((item) => (
              <button
                key={`${item.exchange}-${item.instrument_id}`}
                type="button"
                onClick={() => {
                  const ex = item.exchange === 'BSE' ? 'BSE' : 'NSE';
                  setSymbol(item.symbol);
                  setExchange(ex);
                  void runAnalysis(item.symbol, ex);
                }}
                className="rounded-md border border-surface-3 bg-surface-2 px-2 py-1 font-mono text-gray-300 hover:border-brand-500/50 hover:text-brand-300"
              >
                {item.symbol}
              </button>
            ))}
          </div>
        )}
      </div>

      <ErrorBanner error={error} />

      {loading && <LoadingCard label={`Running analytical engines for ${symbol}...`} />}

      {!loading && !analysis && !error && (
        <EmptyStateCard
          icon={<BarChart3 className="h-5 w-5" />}
          title="Select or enter an Indian equity symbol"
          description="Analysis queries PostgreSQL prices, fundamentals, market index returns, and news sentiment strictly without fabricating missing scores."
        />
      )}

      {!loading && analysis && (
        <div className="space-y-5">
          {analysis.insufficient_evidence && (
            <div className="rounded-xl border border-amber-500/40 bg-amber-500/10 p-4 text-sm text-amber-200">
              <div className="flex items-start gap-2.5">
                <AlertTriangle className="mt-0.5 h-5 w-5 shrink-0 text-amber-400" />
                <div>
                  <p className="font-semibold text-amber-300">
                    INSUFFICIENT EVIDENCE — Composite conviction withheld
                  </p>
                  <p className="mt-1 text-xs text-amber-200/90">
                    Missing evidence is treated strictly as unknown (score withheld as —), never a negative investment decision or fabricated zero.
                    {analysis.missing_fields.length > 0
                      ? ` Missing inputs: ${analysis.missing_fields.join(', ')}.`
                      : ''}
                  </p>
                </div>
              </div>
            </div>
          )}

          {/* Header Summary */}
          <div className="flex flex-wrap items-center justify-between gap-4 rounded-xl border border-surface-3 bg-surface-1 p-5">
            <div>
              <div className="flex items-center gap-2.5">
                <h2 className="text-2xl font-bold text-white">{analysis.symbol}</h2>
                <span className="rounded border border-surface-3 bg-surface-2 px-2 py-0.5 font-mono text-xs text-gray-300">
                  {analysis.exchange}
                </span>
                <span className="rounded border border-surface-3 bg-surface-2 px-2 py-0.5 font-mono text-xs text-gray-400">
                  {analysis.persisted ? 'Persisted in PostgreSQL' : 'Research Snapshot (Unregistered)'}
                </span>
              </div>
              <p className="mt-1 text-xs text-gray-400">
                Analysis Date: <span className="font-mono">{analysis.analysis_date}</span> · Methodology:{' '}
                <span className="font-mono">{analysis.methodology_version}</span> · Coverage:{' '}
                <span className="font-mono">{formatPct(analysis.data_coverage * 100, 0)}</span>
              </p>
              <p className="mt-2 font-mono text-3xl font-bold text-white">
                {formatInr(analysis.current_price)}
              </p>
            </div>
            <div className="text-right">
              <div
                className={`inline-flex rounded-lg border px-4 py-2 text-base font-bold ${DECISION_COLORS[analysis.decision] || 'border-surface-3 bg-surface-2 text-gray-200'}`}
              >
                {analysis.decision.replace(/_/g, ' ')}
              </div>
              <p className="mt-2 font-mono text-3xl font-bold text-white">
                {isFiniteNumber(analysis.scores.composite_score)
                  ? analysis.scores.composite_score.toFixed(1)
                  : '—'}
                <span className="text-base text-gray-500">/100</span>
              </p>
              <p className="text-xs text-gray-500">
                Confidence:{' '}
                {analysis.canonical && isFiniteNumber(analysis.canonical.confidence)
                  ? formatPct(analysis.canonical.confidence * 100, 0)
                  : '—'}
              </p>
            </div>
          </div>

          <ProvenanceBar
            source={dqSource}
            retrievedAt={dqRetrieved}
            isOfficialFeed={dqOfficial}
            warnings={analysis.warnings}
          />

          {/* Component Scores */}
          <div className="grid grid-cols-2 gap-3 md:grid-cols-6">
            <ScoreCell label="Fundamental" value={analysis.scores.fundamental_score} />
            <ScoreCell label="Technical" value={analysis.scores.technical_score} />
            <ScoreCell label="Quant Factor" value={quantComponent?.score ?? null} />
            <ScoreCell label="Sentiment" value={analysis.scores.sentiment_score} />
            <ScoreCell label="Quality / Risk" value={analysis.scores.quality_score} />
            <ScoreCell
              label="ML Model"
              value={analysis.scores.ml_score}
              subtitle={analysis.scores.ml_score === null ? 'Not trained/integrated' : undefined}
            />
          </div>

          {/* OHLC Chart + Technical Regime */}
          <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
            <div className="lg:col-span-2">
              <PriceChart bars={history?.data || []} symbol={analysis.symbol} />
              {history && (
                <p className="mt-1.5 text-[11px] text-gray-500">
                  Price bars source: {history.source} · Retrieved: {formatTimestampIst(history.retrieved_at)}
                </p>
              )}
            </div>
            <div className="space-y-3 rounded-xl border border-surface-3 bg-surface-1 p-4">
              <h3 className="text-xs font-semibold uppercase tracking-wider text-gray-400">
                Market Regime & Risk Assessment
              </h3>
              <div className="grid grid-cols-1 gap-2.5 text-sm">
                <div className="rounded-lg bg-surface-2 p-3">
                  <span className="text-xs text-gray-500">Trend</span>
                  <div className="mt-1 flex items-center gap-2 font-medium text-white">
                    {analysis.trend?.includes('BULL') ? (
                      <TrendingUp className="h-4 w-4 text-accent-green" />
                    ) : analysis.trend?.includes('BEAR') ? (
                      <TrendingDown className="h-4 w-4 text-accent-red" />
                    ) : (
                      <Minus className="h-4 w-4 text-gray-400" />
                    )}
                    <span>{analysis.trend || '—'}</span>
                  </div>
                </div>
                <div className="rounded-lg bg-surface-2 p-3">
                  <span className="text-xs text-gray-500">Momentum · Volatility</span>
                  <p className="mt-1 font-medium text-white">
                    {analysis.momentum || '—'} · {analysis.volatility_regime || '—'}
                  </p>
                </div>
                <div className="rounded-lg bg-surface-2 p-3">
                  <span className="text-xs text-gray-500">Risk Gate Check</span>
                  <p className="mt-1 font-medium text-white">
                    {riskComponent
                      ? riskComponent.insufficient_evidence
                        ? 'Insufficient Risk Evidence'
                        : riskComponent.decision || (riskComponent.score === 100 ? 'PASSED' : 'REJECTED')
                      : 'Unavailable'}
                  </p>
                  {riskComponent && (
                    <p className="mt-0.5 text-xs text-gray-400">
                      Coverage: {formatPct(riskComponent.data_coverage * 100, 0)}
                    </p>
                  )}
                </div>
              </div>
            </div>
          </div>

          {/* Thesis Invalidation & Risk Vetoes */}
          <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
            <div className="rounded-xl border border-surface-3 bg-surface-1 p-5">
              <h3 className="mb-3 flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-gray-300">
                <ShieldAlert className="h-4 w-4 text-amber-400" />
                Thesis Invalidation Conditions & Vetoes
              </h3>
              {invalidationConditions.length === 0 ? (
                <p className="text-xs text-gray-400">No active risk vetoes or missing-input blockers recorded.</p>
              ) : (
                <ul className="space-y-2 text-xs text-amber-200">
                  {invalidationConditions.map((cond, idx) => (
                    <li key={idx} className="flex items-start gap-2">
                      <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-amber-400" />
                      <span>{cond}</span>
                    </li>
                  ))}
                </ul>
              )}
            </div>

            <div className="rounded-xl border border-surface-3 bg-surface-1 p-5">
              <h3 className="mb-3 text-xs font-semibold uppercase tracking-wider text-gray-300">
                Quantitative Factors & Fundamental Scoring
              </h3>
              <div className="space-y-3 text-xs">
                {fundamental && (
                  <div className="flex flex-wrap gap-3 rounded-lg bg-surface-2 p-3">
                    <span>
                      Piotroski F-Score:{' '}
                      <strong className="font-mono text-white">{piotroskiDisplay.valueText}</strong>
                      {piotroskiDisplay.note && (
                        <span className="ml-1 text-[11px] text-gray-400">
                          ({piotroskiDisplay.note})
                        </span>
                      )}
                    </span>
                    <span>
                      Altman Z:{' '}
                      <strong className="font-mono text-white">
                        {formatNum(fundamental.altman_z, 2)}
                      </strong>
                    </span>
                    <span>
                      Coverage:{' '}
                      <strong className="font-mono text-white">
                        {formatPct(fundamental.data_coverage * 100, 0)}
                      </strong>
                    </span>
                  </div>
                )}
                {quantComponent && Object.keys(quantComponent.metrics).length > 0 ? (
                  <div className="grid grid-cols-2 gap-2 sm:grid-cols-3">
                    {Object.entries(quantComponent.metrics)
                      .slice(0, 9)
                      .map(([k, v]) => (
                        <div key={k} className="rounded bg-surface-2 px-2.5 py-1.5">
                          <span className="text-[11px] text-gray-500">{k.replace(/_/g, ' ')}</span>
                          <p className="font-mono text-xs text-white">
                            {isFiniteNumber(v) ? v.toFixed(3) : typeof v === 'string' ? v : '—'}
                          </p>
                        </div>
                      ))}
                  </div>
                ) : (
                  <p className="text-gray-500">
                    Quant cross-sectional metrics unavailable (requires multi-instrument DB return/fundamental universe).
                  </p>
                )}
              </div>
            </div>
          </div>

          {/* Structured Supporting Evidence */}
          <div className="rounded-xl border border-surface-3 bg-surface-1 p-5">
            <h3 className="mb-3 text-xs font-semibold uppercase tracking-wider text-gray-300">
              Supporting Evidence ({analysis.evidence.length} items)
            </h3>
            {analysis.evidence.length === 0 ? (
              <p className="text-xs text-gray-500">No supporting evidence emitted for this snapshot.</p>
            ) : (
              <div className="grid grid-cols-1 gap-2.5 md:grid-cols-2">
                {analysis.evidence.map((raw, idx) => {
                  const ev = normalizeEvidenceItem(raw);
                  return (
                    <div key={idx} className="rounded-lg border border-surface-3 bg-surface-2 p-3">
                      <div className="flex items-center justify-between gap-2">
                        <span className="text-sm font-medium text-white">{ev.title}</span>
                        {ev.tag && (
                          <span className="rounded bg-surface-3 px-2 py-0.5 font-mono text-[10px] uppercase text-brand-300">
                            {ev.tag}
                          </span>
                        )}
                      </div>
                      {ev.detail && <p className="mt-1 text-xs text-gray-400">{ev.detail}</p>}
                    </div>
                  );
                })}
              </div>
            )}
          </div>

          {/* Technical & Fundamental Metrics */}
          <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
            <div className="rounded-xl border border-surface-3 bg-surface-1 p-5">
              <h3 className="mb-3 text-xs font-semibold uppercase tracking-wider text-gray-300">
                Technical Indicators ({technical ? formatPct(technical.data_coverage * 100, 0) : '—'} coverage)
              </h3>
              {Object.keys(analysis.technical_indicators || {}).length === 0 ? (
                <p className="text-xs text-gray-500">No technical indicators available.</p>
              ) : (
                <div className="grid grid-cols-2 gap-3 sm:grid-cols-3">
                  {Object.entries(analysis.technical_indicators)
                    .slice(0, 12)
                    .map(([key, val]) => (
                      <div key={key} className="rounded-lg bg-surface-2 px-3 py-2">
                        <span className="text-[11px] text-gray-500">{key.replace(/_/g, ' ')}</span>
                        <p className="font-mono text-sm text-white">
                          {isFiniteNumber(val) ? val.toFixed(2) : typeof val === 'string' ? val : '—'}
                        </p>
                      </div>
                    ))}
                </div>
              )}
            </div>

            <div className="rounded-xl border border-surface-3 bg-surface-1 p-5">
              <h3 className="mb-3 text-xs font-semibold uppercase tracking-wider text-gray-300">
                Fundamental Metrics ({fundamental?.missing_metrics.length ? `${fundamental.missing_metrics.length} missing` : 'DB / Provider'})
              </h3>
              {Object.keys(analysis.fundamental_metrics || {}).length === 0 ? (
                <p className="text-xs text-gray-500">
                  No fundamental statement metrics available in PostgreSQL for {analysis.symbol}.
                </p>
              ) : (
                <div className="grid grid-cols-2 gap-3 sm:grid-cols-3">
                  {Object.entries(analysis.fundamental_metrics)
                    .slice(0, 12)
                    .map(([key, val]) => (
                      <div key={key} className="rounded-lg bg-surface-2 px-3 py-2">
                        <span className="text-[11px] text-gray-500">{key.replace(/_/g, ' ')}</span>
                        <p className="font-mono text-sm text-white">
                          {isFiniteNumber(val) ? val.toFixed(2) : typeof val === 'string' ? val : '—'}
                        </p>
                      </div>
                    ))}
                </div>
              )}
            </div>
          </div>

          {/* Create Paper Proposal Panel */}
          <div className="rounded-xl border border-surface-3 bg-surface-1 p-5">
            <h3 className="flex items-center gap-2 text-sm font-semibold text-white">
              <ClipboardPlus className="h-4 w-4 text-brand-400" />
              Create Human-Approved Paper Trade Proposal
            </h3>
            {!analysis.instrument_id ? (
              <p className="mt-2 text-xs text-gray-400">
                {analysis.symbol} is not registered in the PostgreSQL instruments table; register and ingest DB prices before creating paper proposals.
              </p>
            ) : portfolios.length === 0 ? (
              <p className="mt-2 text-xs text-gray-400">
                No PAPER portfolio exists yet.{' '}
                <Link href="/portfolio" className="text-brand-400 hover:underline">
                  Create a portfolio first
                </Link>
                .
              </p>
            ) : (
              <form onSubmit={handleCreateProposal} className="mt-4 space-y-4">
                <ErrorBanner error={proposalError} />
                {createdProposal && (
                  <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-green-500/30 bg-green-500/10 p-3 text-xs text-green-200">
                    <span className="flex items-center gap-1.5">
                      <CheckCircle2 className="h-4 w-4 text-green-400" />
                      Created PENDING proposal for {createdProposal.quantity} shares of {createdProposal.symbol || analysis.symbol}. Live RiskEngine checks run on approval.
                    </span>
                    <Link href="/approvals" className="font-semibold text-green-300 underline">
                      Go to Approvals
                    </Link>
                  </div>
                )}
                <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-7">
                  <select
                    aria-label="Portfolio"
                    value={selectedPortfolioId}
                    onChange={(e) => setSelectedPortfolioId(e.target.value)}
                    className="rounded-lg border border-surface-3 bg-surface-2 px-3 py-2 text-xs text-gray-200"
                  >
                    {portfolios.map((p) => (
                      <option key={p.id} value={p.id}>
                        {p.name} ({formatInr(p.cash_balance)})
                      </option>
                    ))}
                  </select>
                  <select
                    aria-label="Side"
                    value={side}
                    onChange={(e) => setSide(e.target.value === 'SELL' ? 'SELL' : 'BUY')}
                    className="rounded-lg border border-surface-3 bg-surface-2 px-3 py-2 text-xs text-gray-200"
                  >
                    <option value="BUY">BUY (Delivery)</option>
                    <option value="SELL">SELL (Close/Reduce)</option>
                  </select>
                  <input
                    type="number"
                    min={1}
                    step={1}
                    required
                    value={quantity}
                    onChange={(e) => setQuantity(e.target.value)}
                    placeholder="Whole Qty"
                    aria-label="Whole-share quantity"
                    className="rounded-lg border border-surface-3 bg-surface-2 px-3 py-2 font-mono text-xs text-white"
                  />
                  <input
                    type="number"
                    min={0.01}
                    step="0.01"
                    required
                    value={entryPrice}
                    onChange={(e) => setEntryPrice(e.target.value)}
                    placeholder="Entry INR"
                    aria-label="Entry Price INR"
                    className="rounded-lg border border-surface-3 bg-surface-2 px-3 py-2 font-mono text-xs text-white"
                  />
                  <input
                    type="number"
                    min={0.01}
                    step="0.01"
                    required={side === 'BUY'}
                    value={stopLoss}
                    onChange={(e) => setStopLoss(e.target.value)}
                    placeholder="Stop Loss INR"
                    aria-label="Stop Loss INR"
                    className="rounded-lg border border-surface-3 bg-surface-2 px-3 py-2 font-mono text-xs text-white"
                  />
                  <input
                    type="number"
                    min={0.01}
                    step="0.01"
                    value={targetPrice}
                    onChange={(e) => setTargetPrice(e.target.value)}
                    placeholder="Target (opt)"
                    aria-label="Target Price INR"
                    className="rounded-lg border border-surface-3 bg-surface-2 px-3 py-2 font-mono text-xs text-white"
                  />
                  <button
                    type="submit"
                    disabled={submittingProp}
                    className="rounded-lg bg-brand-600 px-4 py-2 text-xs font-medium text-white hover:bg-brand-500 disabled:opacity-50"
                  >
                    {submittingProp ? 'Submitting...' : 'Submit Proposal'}
                  </button>
                </div>
              </form>
            )}
          </div>
        </div>
      )}
    </div>
  );
}

export default function StockAnalysisPage() {
  return (
    <Suspense fallback={<LoadingCard label="Loading Stock Analysis..." />}>
      <StockAnalysisContent />
    </Suspense>
  );
}
