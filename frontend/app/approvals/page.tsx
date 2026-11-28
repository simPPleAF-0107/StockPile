'use client';

import { useCallback, useEffect, useRef, useState, type FormEvent } from 'react';
import Link from 'next/link';
import {
  AlertTriangle,
  CheckCircle,
  ClipboardCheck,
  Clock,
  Plus,
  RefreshCw,
  TrendingDown,
  TrendingUp,
  XCircle,
} from 'lucide-react';
import {
  EmptyStateCard,
  ErrorBanner,
  LoadingCard,
  PaperDisclaimerBanner,
} from '@/components/ui/StateBanner';
import {
  formatInr,
  formatNum,
  formatTimestampIst,
  normalizeEvidenceItem,
} from '@/lib/format';
import { api, createIdempotencyKey } from '@/services/api';
import type {
  InstrumentSearchItem,
  PortfolioResponse,
  ProposalApprovalResponse,
  ProposalResponse,
} from '@/types/api';

type FilterTab = 'PENDING' | 'EXECUTED' | 'REJECTED' | 'EXPIRED' | 'ALL';

function StatusBadge({ status }: { status: string }) {
  const styles: Record<string, string> = {
    PENDING: 'border-amber-500/20 bg-amber-500/15 text-amber-400',
    EXECUTED: 'border-green-500/20 bg-green-500/15 text-green-400',
    APPROVED: 'border-green-500/20 bg-green-500/15 text-green-400',
    REJECTED: 'border-red-500/20 bg-red-500/15 text-red-400',
    EXPIRED: 'border-gray-500/20 bg-gray-500/15 text-gray-400',
  };
  return (
    <span
      className={`rounded border px-2 py-0.5 text-xs font-semibold ${styles[status] || 'border-surface-3 bg-surface-2 text-gray-300'}`}
    >
      {status}
    </span>
  );
}

function SideBadge({ side }: { side: string }) {
  return (
    <span
      className={`flex items-center gap-1 rounded px-2 py-0.5 text-xs font-bold ${
        side === 'BUY' ? 'bg-green-500/20 text-green-400' : 'bg-red-500/20 text-red-400'
      }`}
    >
      {side === 'BUY' ? <TrendingUp className="h-3 w-3" /> : <TrendingDown className="h-3 w-3" />}
      {side}
    </span>
  );
}

export default function ApprovalsPage() {
  const [proposals, setProposals] = useState<ProposalResponse[]>([]);
  const [portfolios, setPortfolios] = useState<PortfolioResponse[]>([]);
  const [instruments, setInstruments] = useState<InstrumentSearchItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<unknown>(null);
  const [actionError, setActionError] = useState<unknown>(null);
  const [receipt, setReceipt] = useState<ProposalApprovalResponse | null>(null);

  const [filter, setFilter] = useState<FilterTab>('PENDING');
  const [expandedId, setExpandedId] = useState<string | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);

  // Per-proposal idempotency keys across retries of the same click/session
  const approveKeysRef = useRef<Record<string, string>>({});

  // Inline create proposal state
  const [showCreate, setShowCreate] = useState(false);
  const [portfolioId, setPortfolioId] = useState('');
  const [instrumentId, setInstrumentId] = useState('');
  const [side, setSide] = useState<'BUY' | 'SELL'>('BUY');
  const [quantity, setQuantity] = useState('1');
  const [entryPrice, setEntryPrice] = useState('');
  const [stopLoss, setStopLoss] = useState('');
  const [targetPrice, setTargetPrice] = useState('');
  const [creating, setCreating] = useState(false);
  const [createError, setCreateError] = useState<unknown>(null);

  const loadAll = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [propRes, portRes, instRes] = await Promise.all([
        api.listProposals(),
        api.listPortfolios(),
        api.searchInstruments('', undefined, 100),
      ]);
      setProposals(propRes);
      setPortfolios(portRes);
      setInstruments(instRes);
      if (portRes.length > 0) setPortfolioId((prev) => prev || portRes[0].id);
      if (instRes.length > 0) setInstrumentId((prev) => prev || String(instRes[0].instrument_id));
    } catch (err) {
      setError(err);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  const handleApprove = async (id: string) => {
    if (busyId) return;
    setBusyId(id);
    setActionError(null);
    setReceipt(null);
    const key = approveKeysRef.current[id] || (approveKeysRef.current[id] = createIdempotencyKey());
    try {
      const res = await api.approveProposal(id, key);
      setReceipt(res);
      delete approveKeysRef.current[id];
      await loadAll();
    } catch (err) {
      setActionError(err);
      delete approveKeysRef.current[id];
      await loadAll();
    } finally {
      setBusyId(null);
    }
  };

  const handleReject = async (id: string) => {
    if (busyId) return;
    setBusyId(id);
    setActionError(null);
    setReceipt(null);
    try {
      await api.rejectProposal(id, 'Manual operator rejection');
      await loadAll();
    } catch (err) {
      setActionError(err);
    } finally {
      setBusyId(null);
    }
  };

  const handleCreate = async (e: FormEvent) => {
    e.preventDefault();
    setCreateError(null);
    const iid = Number.parseInt(instrumentId, 10);
    const qty = Number.parseInt(quantity, 10);
    const entry = Number.parseFloat(entryPrice);
    const sl = stopLoss.trim() ? Number.parseFloat(stopLoss) : null;
    const tgt = targetPrice.trim() ? Number.parseFloat(targetPrice) : null;
    if (!portfolioId || !Number.isInteger(iid)) {
      setCreateError('Select both a PAPER portfolio and a registered DB instrument.');
      return;
    }
    if (!Number.isInteger(qty) || qty <= 0) {
      setCreateError('Quantity must be a positive whole integer.');
      return;
    }
    if (!Number.isFinite(entry) || entry <= 0) {
      setCreateError('Entry price must be positive.');
      return;
    }

    setCreating(true);
    try {
      await api.createProposal(portfolioId, {
        instrument_id: iid,
        side,
        quantity: qty,
        entry_price: entry,
        stop_loss: sl,
        target_price: tgt,
        strategy_name: 'manual_approval_queue',
      });
      setShowCreate(false);
      setFilter('PENDING');
      await loadAll();
    } catch (err) {
      setCreateError(err);
    } finally {
      setCreating(false);
    }
  };

  const filtered = filter === 'ALL' ? proposals : proposals.filter((p) => p.status === filter);
  const pendingCount = proposals.filter((p) => p.status === 'PENDING').length;

  return (
    <div className="mx-auto max-w-[1500px] space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="flex items-center gap-2 text-2xl font-bold text-white">
            <ClipboardCheck className="h-6 w-6 text-brand-400" />
            Paper Trade Approvals
          </h1>
          <p className="mt-1 text-sm text-gray-400">
            Mandatory human gate: approvals revalidate live DB prices, 20-day ADV, and all RiskEngine limits before simulated execution
          </p>
        </div>
        <div className="flex gap-2">
          <button
            type="button"
            onClick={() => void loadAll()}
            disabled={loading}
            className="flex items-center gap-1.5 rounded-lg border border-surface-3 bg-surface-1 px-3 py-2 text-xs text-gray-300 hover:bg-surface-2"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? 'animate-spin' : ''}`} />
            Refresh
          </button>
          <button
            type="button"
            onClick={() => setShowCreate((s) => !s)}
            className="flex items-center gap-1.5 rounded-lg bg-brand-600 px-4 py-2 text-xs font-medium text-white hover:bg-brand-500"
          >
            <Plus className="h-4 w-4" />
            New Proposal
          </button>
        </div>
      </div>

      <PaperDisclaimerBanner />
      <ErrorBanner error={error} onRetry={loadAll} />
      <ErrorBanner error={actionError} />

      {receipt && (
        <div className="rounded-xl border border-green-500/40 bg-green-500/10 p-4 text-xs text-green-100">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2 font-semibold text-green-300">
              <CheckCircle className="h-4 w-4" />
              PAPER Execution Complete {receipt.idempotent_replay ? '(Idempotent Replay)' : ''}
            </div>
            <Link href="/portfolio" className="text-green-300 underline">
              Inspect Portfolio & Trade Charges
            </Link>
          </div>
          <div className="mt-2 grid grid-cols-2 gap-3 font-mono sm:grid-cols-4">
            <div>
              <span className="text-gray-400">Fill Price:</span>{' '}
              {formatInr(Number(receipt.trade?.fill_price), 4)}
            </div>
            <div>
              <span className="text-gray-400">Total Charges:</span>{' '}
              {formatInr(Number(receipt.trade?.total_charges), 6)}
            </div>
            <div>
              <span className="text-gray-400">Net INR:</span>{' '}
              {formatInr(Number(receipt.trade?.net_amount), 2)}
            </div>
            <div>
              <span className="text-gray-400">Cash After:</span>{' '}
              {formatInr(Number(receipt.portfolio?.cash_balance), 2)}
            </div>
          </div>
        </div>
      )}

      {showCreate && (
        <form
          onSubmit={handleCreate}
          className="space-y-3 rounded-xl border border-brand-500/30 bg-surface-1 p-5"
        >
          <h2 className="text-sm font-semibold text-white">Create Paper Proposal</h2>
          <ErrorBanner error={createError} />
          {portfolios.length === 0 || instruments.length === 0 ? (
            <p className="text-xs text-gray-400">
              Both a PAPER portfolio and at least one registered DB instrument are required.
            </p>
          ) : (
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-8">
              <select
                aria-label="Portfolio"
                value={portfolioId}
                onChange={(e) => setPortfolioId(e.target.value)}
                className="rounded-lg border border-surface-3 bg-surface-2 px-3 py-2 text-xs text-gray-200"
              >
                {portfolios.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.name} ({formatInr(p.cash_balance)})
                  </option>
                ))}
              </select>
              <select
                aria-label="Instrument"
                value={instrumentId}
                onChange={(e) => setInstrumentId(e.target.value)}
                className="rounded-lg border border-surface-3 bg-surface-2 px-3 py-2 font-mono text-xs text-gray-200"
              >
                {instruments.map((i) => (
                  <option key={`${i.exchange}-${i.instrument_id}`} value={i.instrument_id}>
                    {i.symbol} ({i.exchange}) — {i.company_name}
                  </option>
                ))}
              </select>
              <select
                aria-label="Side"
                value={side}
                onChange={(e) => setSide(e.target.value === 'SELL' ? 'SELL' : 'BUY')}
                className="rounded-lg border border-surface-3 bg-surface-2 px-3 py-2 text-xs text-gray-200"
              >
                <option value="BUY">BUY</option>
                <option value="SELL">SELL</option>
              </select>
              <input
                type="number"
                min={1}
                step={1}
                required
                value={quantity}
                onChange={(e) => setQuantity(e.target.value)}
                placeholder="Whole Qty"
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
                className="rounded-lg border border-surface-3 bg-surface-2 px-3 py-2 font-mono text-xs text-white"
              />
              <input
                type="number"
                min={0.01}
                step="0.01"
                value={targetPrice}
                onChange={(e) => setTargetPrice(e.target.value)}
                placeholder="Target (opt)"
                className="rounded-lg border border-surface-3 bg-surface-2 px-3 py-2 font-mono text-xs text-white"
              />
              <div className="flex gap-2">
                <button
                  type="submit"
                  disabled={creating}
                  className="flex-1 rounded-lg bg-brand-600 px-3 py-2 text-xs font-medium text-white hover:bg-brand-500 disabled:opacity-50"
                >
                  {creating ? 'Creating...' : 'Create'}
                </button>
                <button
                  type="button"
                  onClick={() => setShowCreate(false)}
                  className="rounded-lg border border-surface-3 px-2.5 py-2 text-xs text-gray-400"
                >
                  Cancel
                </button>
              </div>
            </div>
          )}
        </form>
      )}

      <div className="flex flex-wrap gap-2">
        {(['PENDING', 'EXECUTED', 'REJECTED', 'EXPIRED', 'ALL'] as const).map((f) => (
          <button
            key={f}
            type="button"
            onClick={() => setFilter(f)}
            className={`rounded-lg px-4 py-2 text-xs font-medium transition-colors ${
              filter === f
                ? 'border border-brand-700/50 bg-brand-700/30 text-brand-300'
                : 'border border-surface-3 bg-surface-1 text-gray-400 hover:text-gray-200'
            }`}
          >
            {f === 'ALL' ? 'All' : f}
            {f === 'PENDING' && pendingCount > 0 && (
              <span className="ml-1.5 rounded bg-amber-500/20 px-1.5 py-0.5 text-[11px] text-amber-400">
                {pendingCount}
              </span>
            )}
          </button>
        ))}
      </div>

      {loading ? (
        <LoadingCard label="Loading trade proposals..." />
      ) : filtered.length === 0 ? (
        <EmptyStateCard
          icon={<ClipboardCheck className="h-5 w-5" />}
          title={`No ${filter === 'ALL' ? '' : filter.toLowerCase() + ' '}proposals`}
          description="Create a proposal from Stock Analysis or using the New Proposal form above. Every BUY requires a valid stop-loss and passes RiskEngine before fill."
        />
      ) : (
        <div className="space-y-3">
          {filtered.map((p) => {
            const rationaleEvidence = Array.isArray(p.rationale?.evidence)
              ? (p.rationale?.evidence as Array<Record<string, unknown> | string>)
              : [];
            const rationaleWarnings = Array.isArray(p.rationale?.risk_warnings)
              ? (p.rationale?.risk_warnings as string[])
              : [];
            const isBusy = busyId === p.id;
            return (
              <div
                key={p.id}
                className="overflow-hidden rounded-xl border border-surface-3 bg-surface-1"
              >
                <div
                  className="flex cursor-pointer flex-wrap items-center gap-4 px-4 py-3 hover:bg-surface-2/40"
                  onClick={() => setExpandedId(expandedId === p.id ? null : p.id)}
                >
                  <SideBadge side={p.side} />
                  <div className="min-w-[120px] flex-1">
                    <span className="font-mono font-semibold text-white">
                      {p.symbol || `ID:${p.instrument_id}`}
                    </span>
                    <span className="ml-2 text-xs text-gray-500">
                      Created: {formatTimestampIst(p.created_at)}
                    </span>
                  </div>
                  <div className="font-mono text-sm text-gray-200">
                    {p.quantity} × {formatInr(p.entry_price)}
                  </div>
                  <div className="text-xs text-gray-400">
                    Score:{' '}
                    <span className="font-mono font-semibold text-white">
                      {formatNum(p.composite_score, 1)}
                    </span>
                  </div>
                  <StatusBadge status={p.status} />
                  {p.status === 'PENDING' && (
                    <div className="flex gap-2">
                      <button
                        type="button"
                        disabled={isBusy}
                        onClick={(e) => {
                          e.stopPropagation();
                          void handleApprove(p.id);
                        }}
                        className="inline-flex items-center gap-1 rounded-lg bg-green-500/15 px-2.5 py-1.5 text-xs font-medium text-green-300 hover:bg-green-500/25 disabled:opacity-50"
                        title="Approve & Execute PAPER"
                      >
                        <CheckCircle className="h-4 w-4" />
                        {isBusy ? 'Validating...' : 'Approve (PAPER)'}
                      </button>
                      <button
                        type="button"
                        disabled={isBusy}
                        onClick={(e) => {
                          e.stopPropagation();
                          void handleReject(p.id);
                        }}
                        className="inline-flex items-center gap-1 rounded-lg bg-red-500/15 px-2.5 py-1.5 text-xs font-medium text-red-300 hover:bg-red-500/25 disabled:opacity-50"
                        title="Reject Proposal"
                      >
                        <XCircle className="h-4 w-4" />
                        Reject
                      </button>
                    </div>
                  )}
                </div>

                {expandedId === p.id && (
                  <div className="space-y-3 border-t border-surface-3 bg-surface-2/30 px-4 py-3 text-xs">
                    <div className="grid grid-cols-2 gap-4 md:grid-cols-4">
                      <div>
                        <span className="text-gray-500">Stop Loss</span>
                        <div className="font-mono text-red-400">{formatInr(p.stop_loss)}</div>
                      </div>
                      <div>
                        <span className="text-gray-500">Target</span>
                        <div className="font-mono text-green-400">{formatInr(p.target_price)}</div>
                      </div>
                      <div>
                        <span className="text-gray-500">Proposal ID</span>
                        <div className="truncate font-mono text-gray-300">{p.id}</div>
                      </div>
                      <div>
                        <span className="text-gray-500">Expires</span>
                        <div className="flex items-center gap-1 font-mono text-gray-200">
                          <Clock className="h-3 w-3" />
                          {formatTimestampIst(p.expires_at)}
                        </div>
                      </div>
                    </div>

                    {rationaleWarnings.length > 0 && (
                      <div className="rounded-lg border border-amber-500/20 bg-amber-500/5 p-2.5">
                        <div className="mb-1 flex items-center gap-1 font-medium text-amber-400">
                          <AlertTriangle className="h-3.5 w-3.5" />
                          Risk Warnings
                        </div>
                        <ul className="space-y-0.5 text-amber-200/90">
                          {rationaleWarnings.map((w, idx) => (
                            <li key={idx}>• {w}</li>
                          ))}
                        </ul>
                      </div>
                    )}

                    {rationaleEvidence.length > 0 && (
                      <div className="space-y-1">
                        <span className="font-medium text-gray-400">Evidence Snapshot</span>
                        {rationaleEvidence.map((item, idx) => {
                          const norm = normalizeEvidenceItem(item);
                          return (
                            <p key={idx} className="text-gray-300">
                              • <strong>{norm.title}</strong>
                              {norm.detail ? `: ${norm.detail}` : ''}
                            </p>
                          );
                        })}
                      </div>
                    )}
                  </div>
                )}
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
