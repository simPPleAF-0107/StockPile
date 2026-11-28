'use client';

import { useCallback, useEffect, useState, type FormEvent } from 'react';
import Link from 'next/link';
import {
  Briefcase,
  IndianRupee,
  PieChart,
  Plus,
  RefreshCw,
  TrendingDown,
  TrendingUp,
} from 'lucide-react';
import {
  EmptyStateCard,
  ErrorBanner,
  LoadingCard,
  PaperDisclaimerBanner,
} from '@/components/ui/StateBanner';
import { formatInr, formatPct, formatTimestampIst, isFiniteNumber } from '@/lib/format';
import { api } from '@/services/api';
import type {
  HoldingResponse,
  PaperOrderResponse,
  PortfolioResponse,
  TradeResponse,
} from '@/types/api';

type ActiveTab = 'holdings' | 'orders' | 'trades';

export default function PortfolioPage() {
  const [portfolios, setPortfolios] = useState<PortfolioResponse[]>([]);
  const [selectedId, setSelectedId] = useState('');
  const [holdings, setHoldings] = useState<HoldingResponse[]>([]);
  const [orders, setOrders] = useState<PaperOrderResponse[]>([]);
  const [trades, setTrades] = useState<TradeResponse[]>([]);
  const [tab, setTab] = useState<ActiveTab>('holdings');

  const [loading, setLoading] = useState(true);
  const [detailLoading, setDetailLoading] = useState(false);
  const [error, setError] = useState<unknown>(null);

  // Create portfolio modal/panel
  const [showCreate, setShowCreate] = useState(false);
  const [newName, setNewName] = useState('');
  const [newCapital, setNewCapital] = useState('5000');
  const [creating, setCreating] = useState(false);
  const [createError, setCreateError] = useState<unknown>(null);

  const loadPortfolios = useCallback(async (preferredId?: string) => {
    setLoading(true);
    setError(null);
    try {
      const list = await api.listPortfolios();
      setPortfolios(list);
      if (list.length > 0) {
        setSelectedId((prev) => {
          if (preferredId && list.some((p) => p.id === preferredId)) return preferredId;
          if (prev && list.some((p) => p.id === prev)) return prev;
          return list[0].id;
        });
      } else {
        setSelectedId('');
        setHoldings([]);
        setOrders([]);
        setTrades([]);
      }
    } catch (err) {
      setError(err);
    } finally {
      setLoading(false);
    }
  }, []);

  const loadSelectedDetails = useCallback(async (portfolioId: string) => {
    if (!portfolioId) return;
    setDetailLoading(true);
    setError(null);
    try {
      const [hRes, oRes, tRes] = await Promise.all([
        api.getHoldings(portfolioId),
        api.getOrders(portfolioId, 50, 0),
        api.getTrades(portfolioId, 50, 0),
      ]);
      setHoldings(hRes);
      setOrders(oRes);
      setTrades(tRes);
    } catch (err) {
      setError(err);
    } finally {
      setDetailLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadPortfolios();
  }, [loadPortfolios]);

  useEffect(() => {
    if (selectedId) {
      void loadSelectedDetails(selectedId);
    }
  }, [loadSelectedDetails, selectedId]);

  const handleCreate = async (e: FormEvent) => {
    e.preventDefault();
    setCreateError(null);
    const cap = Number.parseFloat(newCapital);
    if (!newName.trim()) {
      setCreateError('Portfolio name is required.');
      return;
    }
    if (!Number.isFinite(cap) || cap <= 0) {
      setCreateError('Initial capital must be positive.');
      return;
    }

    setCreating(true);
    try {
      const created = await api.createPortfolio({ name: newName.trim(), initial_capital: cap });
      setNewName('');
      setNewCapital('5000');
      setShowCreate(false);
      await loadPortfolios(created.id);
    } catch (err) {
      setCreateError(err);
    } finally {
      setCreating(false);
    }
  };

  const activePortfolio = portfolios.find((p) => p.id === selectedId) ?? null;
  const investedValue =
    activePortfolio && isFiniteNumber(activePortfolio.total_value)
      ? Math.max(0, activePortfolio.total_value - activePortfolio.cash_balance)
      : null;

  return (
    <div className="mx-auto max-w-[1500px] space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold text-white">Paper Portfolio & Ledger</h1>
          <p className="mt-1 text-sm text-gray-400">
            PostgreSQL mark-to-market valuation, cost basis, paper orders, and 6-decimal Indian statutory charges
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {portfolios.length > 0 && (
            <select
              aria-label="Select Portfolio"
              value={selectedId}
              onChange={(e) => setSelectedId(e.target.value)}
              className="rounded-lg border border-surface-3 bg-surface-1 px-3 py-2 text-sm text-gray-200"
            >
              {portfolios.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name} ({p.trading_mode})
                </option>
              ))}
            </select>
          )}
          <button
            type="button"
            onClick={() => setShowCreate((s) => !s)}
            className="flex items-center gap-2 rounded-lg bg-brand-600 px-4 py-2 text-sm font-medium text-white hover:bg-brand-500"
          >
            <Plus className="h-4 w-4" />
            New Paper Portfolio
          </button>
        </div>
      </div>

      <PaperDisclaimerBanner />
      <ErrorBanner error={error} onRetry={() => void loadPortfolios(selectedId)} />

      {showCreate && (
        <form
          onSubmit={handleCreate}
          className="space-y-3 rounded-xl border border-brand-500/30 bg-surface-1 p-5"
        >
          <h2 className="text-sm font-semibold text-white">Create New PAPER Portfolio</h2>
          <ErrorBanner error={createError} />
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
            <input
              type="text"
              required
              maxLength={128}
              value={newName}
              onChange={(e) => setNewName(e.target.value)}
              placeholder="Portfolio name (e.g. Primary Paper)"
              className="rounded-lg border border-surface-3 bg-surface-2 px-3 py-2 text-sm text-white"
            />
            <input
              type="number"
              min={1}
              step="0.01"
              required
              value={newCapital}
              onChange={(e) => setNewCapital(e.target.value)}
              placeholder="Initial Capital (INR)"
              className="rounded-lg border border-surface-3 bg-surface-2 px-3 py-2 font-mono text-sm text-white"
            />
            <div className="flex gap-2">
              <button
                type="submit"
                disabled={creating}
                className="flex-1 rounded-lg bg-brand-600 px-4 py-2 text-sm font-medium text-white hover:bg-brand-500 disabled:opacity-50"
              >
                {creating ? 'Creating...' : 'Create'}
              </button>
              <button
                type="button"
                onClick={() => setShowCreate(false)}
                className="rounded-lg border border-surface-3 px-4 py-2 text-sm text-gray-400 hover:text-white"
              >
                Cancel
              </button>
            </div>
          </div>
        </form>
      )}

      {loading ? (
        <LoadingCard label="Loading portfolios..." />
      ) : !activePortfolio ? (
        <EmptyStateCard
          icon={<Briefcase className="h-5 w-5" />}
          title="No portfolios created yet"
          description="Create your first simulated PAPER portfolio (INR 5,000 recommended default) to track holdings and statutory costs."
          action={
            <button
              type="button"
              onClick={() => setShowCreate(true)}
              className="rounded-lg bg-brand-600 px-4 py-2 text-xs font-medium text-white hover:bg-brand-500"
            >
              Create Paper Portfolio
            </button>
          }
        />
      ) : (
        <>
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
            <div className="rounded-xl border border-surface-3 bg-surface-1 p-4">
              <div className="mb-2 flex items-center justify-between text-xs uppercase tracking-wider text-gray-400">
                <span>Total Equity</span>
                <IndianRupee className="h-4 w-4 text-gray-500" />
              </div>
              <div className="font-mono text-xl font-bold text-white">
                {formatInr(activePortfolio.total_value)}
              </div>
              <div className="mt-1 text-xs text-gray-400">
                Initial: {formatInr(activePortfolio.initial_capital)} · Mode:{' '}
                <span className="font-semibold text-amber-400">{activePortfolio.trading_mode}</span>
              </div>
            </div>

            <div className="rounded-xl border border-surface-3 bg-surface-1 p-4">
              <div className="mb-2 flex items-center justify-between text-xs uppercase tracking-wider text-gray-400">
                <span>Total Return & Realized P&L</span>
                <TrendingUp className="h-4 w-4 text-gray-500" />
              </div>
              <div className="font-mono text-xl font-bold text-white">
                {formatPct(activePortfolio.total_return_pct, 2, true)}
              </div>
              <div
                className={`mt-1 font-mono text-xs font-medium ${
                  activePortfolio.realized_pnl >= 0 ? 'text-accent-green' : 'text-accent-red'
                }`}
              >
                Realized P&L: {formatInr(activePortfolio.realized_pnl)}
              </div>
            </div>

            <div className="rounded-xl border border-surface-3 bg-surface-1 p-4">
              <div className="mb-2 flex items-center justify-between text-xs uppercase tracking-wider text-gray-400">
                <span>Invested Value</span>
                <PieChart className="h-4 w-4 text-gray-500" />
              </div>
              <div className="font-mono text-xl font-bold text-white">{formatInr(investedValue)}</div>
              <div className="mt-1 text-xs text-gray-400">
                {holdings.length} active position{holdings.length === 1 ? '' : 's'}
              </div>
            </div>

            <div className="rounded-xl border border-surface-3 bg-surface-1 p-4">
              <div className="mb-2 flex items-center justify-between text-xs uppercase tracking-wider text-gray-400">
                <span>Cash Balance</span>
                <Briefcase className="h-4 w-4 text-gray-500" />
              </div>
              <div className="font-mono text-xl font-bold text-white">
                {formatInr(activePortfolio.cash_balance)}
              </div>
              <div className="mt-1 text-xs text-gray-400">
                {isFiniteNumber(activePortfolio.total_value) && activePortfolio.total_value > 0
                  ? `${((activePortfolio.cash_balance / activePortfolio.total_value) * 100).toFixed(1)}% liquid cash`
                  : '—'}
              </div>
            </div>
          </div>

          {/* Sub-navigation Tabs */}
          <div className="flex items-center justify-between border-b border-surface-3 pb-2">
            <div className="flex gap-2">
              {(
                [
                  { id: 'holdings', label: `Holdings (${holdings.length})` },
                  { id: 'orders', label: `Paper Orders (${orders.length})` },
                  { id: 'trades', label: `Executed Trades (${trades.length})` },
                ] as const
              ).map((item) => (
                <button
                  key={item.id}
                  type="button"
                  onClick={() => setTab(item.id)}
                  className={`rounded-lg px-3.5 py-2 text-xs font-medium transition-colors ${
                    tab === item.id
                      ? 'border border-brand-700/50 bg-brand-700/30 text-brand-300'
                      : 'text-gray-400 hover:bg-surface-2 hover:text-gray-200'
                  }`}
                >
                  {item.label}
                </button>
              ))}
            </div>
            <button
              type="button"
              onClick={() => void loadSelectedDetails(activePortfolio.id)}
              disabled={detailLoading}
              className="flex items-center gap-1.5 text-xs text-gray-400 hover:text-white"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${detailLoading ? 'animate-spin' : ''}`} />
              Refresh Ledger
            </button>
          </div>

          {tab === 'holdings' && (
            <div className="overflow-hidden rounded-xl border border-surface-3 bg-surface-1">
              {holdings.length === 0 ? (
                <div className="p-10 text-center text-gray-500">
                  <Briefcase className="mx-auto mb-2 h-8 w-8 opacity-40" />
                  <p className="text-sm font-medium text-gray-300">No open holdings</p>
                  <p className="mt-1 text-xs">
                    Submit a proposal from <Link href="/stock-analysis" className="text-brand-400 hover:underline">Stock Analysis</Link> and execute it in <Link href="/approvals" className="text-brand-400 hover:underline">Approvals</Link>.
                  </p>
                </div>
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full text-sm">
                    <thead>
                      <tr className="border-b border-surface-3 text-xs uppercase tracking-wider text-gray-400">
                        <th className="px-4 py-3 text-left">Stock</th>
                        <th className="px-4 py-3 text-right">Qty</th>
                        <th className="px-4 py-3 text-right">Avg Cost</th>
                        <th className="px-4 py-3 text-right">Cost Basis</th>
                        <th className="px-4 py-3 text-right">DB CMP</th>
                        <th className="px-4 py-3 text-right">Market Value</th>
                        <th className="px-4 py-3 text-right">Unrealized P&L</th>
                        <th className="px-4 py-3 text-right">Alloc %</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-surface-3 font-mono">
                      {holdings.map((h) => {
                        const upnlPositive = isFiniteNumber(h.unrealized_pnl) && h.unrealized_pnl >= 0;
                        return (
                          <tr key={h.instrument_id} className="hover:bg-surface-2/40">
                            <td className="px-4 py-3 font-sans">
                              {h.symbol ? (
                                <Link
                                  href={`/stock-analysis?symbol=${encodeURIComponent(h.symbol)}`}
                                  className="font-mono font-semibold text-brand-300 hover:underline"
                                >
                                  {h.symbol}
                                </Link>
                              ) : (
                                <span className="font-mono text-white">ID:{h.instrument_id}</span>
                              )}
                              <div className="text-xs text-gray-500">{h.company_name || '—'}</div>
                            </td>
                            <td className="px-4 py-3 text-right text-gray-200">{h.quantity}</td>
                            <td className="px-4 py-3 text-right text-gray-300">
                              {formatInr(h.average_price)}
                            </td>
                            <td className="px-4 py-3 text-right text-gray-300">
                              {formatInr(h.cost_basis)}
                            </td>
                            <td className="px-4 py-3 text-right text-white">
                              {formatInr(h.current_price)}
                            </td>
                            <td className="px-4 py-3 text-right text-white">
                              {formatInr(h.current_value)}
                            </td>
                            <td className="px-4 py-3 text-right">
                              {isFiniteNumber(h.unrealized_pnl) ? (
                                <div className={upnlPositive ? 'text-accent-green' : 'text-accent-red'}>
                                  <span className="inline-flex items-center gap-1">
                                    {upnlPositive ? (
                                      <TrendingUp className="h-3 w-3" />
                                    ) : (
                                      <TrendingDown className="h-3 w-3" />
                                    )}
                                    {formatInr(h.unrealized_pnl)}
                                  </span>
                                  <div className="text-[11px]">
                                    {formatPct(h.unrealized_pnl_pct, 2, true)}
                                  </div>
                                </div>
                              ) : (
                                <span className="text-gray-500">— (No DB price)</span>
                              )}
                            </td>
                            <td className="px-4 py-3 text-right text-gray-400">
                              {formatPct(h.allocation_pct, 1)}
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          )}

          {tab === 'orders' && (
            <div className="overflow-hidden rounded-xl border border-surface-3 bg-surface-1">
              {orders.length === 0 ? (
                <div className="p-10 text-center text-xs text-gray-500">No paper orders recorded yet.</div>
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full text-sm">
                    <thead>
                      <tr className="border-b border-surface-3 text-xs uppercase tracking-wider text-gray-400">
                        <th className="px-4 py-3 text-left">Order</th>
                        <th className="px-4 py-3 text-left">Side</th>
                        <th className="px-4 py-3 text-right">Qty</th>
                        <th className="px-4 py-3 text-right">Order Px</th>
                        <th className="px-4 py-3 text-right">Fill Px</th>
                        <th className="px-4 py-3 text-right">Total Charges</th>
                        <th className="px-4 py-3 text-left">Status (PAPER)</th>
                        <th className="px-4 py-3 text-left">Filled At</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-surface-3 font-mono text-xs">
                      {orders.map((o) => (
                        <tr key={o.id} className="hover:bg-surface-2/40">
                          <td className="px-4 py-3 text-gray-300">#{o.id}</td>
                          <td
                            className={`px-4 py-3 font-semibold ${o.side === 'BUY' ? 'text-green-400' : 'text-red-400'}`}
                          >
                            {o.side}
                          </td>
                          <td className="px-4 py-3 text-right text-gray-200">{o.quantity}</td>
                          <td className="px-4 py-3 text-right text-gray-300">
                            {formatInr(o.order_price, 4)}
                          </td>
                          <td className="px-4 py-3 text-right text-white">
                            {formatInr(o.fill_price, 4)}
                          </td>
                          <td className="px-4 py-3 text-right text-amber-300">
                            {o.charges && isFiniteNumber(o.charges.total)
                              ? formatInr(o.charges.total, 6)
                              : '—'}
                          </td>
                          <td className="px-4 py-3 text-brand-300">
                            {o.status} (PAPER)
                          </td>
                          <td className="px-4 py-3 font-sans text-gray-400">
                            {formatTimestampIst(o.filled_at || o.created_at)}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          )}

          {tab === 'trades' && (
            <div className="overflow-hidden rounded-xl border border-surface-3 bg-surface-1">
              {trades.length === 0 ? (
                <div className="p-10 text-center text-xs text-gray-500">No executed paper trades recorded yet.</div>
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full text-xs">
                    <thead>
                      <tr className="border-b border-surface-3 uppercase tracking-wider text-gray-400">
                        <th className="px-3 py-3 text-left">Trade</th>
                        <th className="px-3 py-3 text-right">Qty</th>
                        <th className="px-3 py-3 text-right">Fill Px</th>
                        <th className="px-3 py-3 text-right">STT</th>
                        <th className="px-3 py-3 text-right">Exch+SEBI</th>
                        <th className="px-3 py-3 text-right">GST</th>
                        <th className="px-3 py-3 text-right">Stamp</th>
                        <th className="px-3 py-3 text-right">Total Fees</th>
                        <th className="px-3 py-3 text-right">Net INR</th>
                        <th className="px-3 py-3 text-right">Realized P&L</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-surface-3 font-mono">
                      {trades.map((t) => (
                        <tr key={t.id} className="hover:bg-surface-2/40">
                          <td className="px-3 py-3 text-gray-300">#{t.id} (Ord #{t.order_id})</td>
                          <td className="px-3 py-3 text-right text-gray-200">{t.quantity}</td>
                          <td className="px-3 py-3 text-right text-white">
                            {formatInr(t.fill_price, 4)}
                          </td>
                          <td className="px-3 py-3 text-right text-gray-300">₹{t.stt.toFixed(6)}</td>
                          <td className="px-3 py-3 text-right text-gray-300">
                            ₹{(t.exchange_charges + t.sebi_fee).toFixed(6)}
                          </td>
                          <td className="px-3 py-3 text-right text-gray-300">₹{t.gst.toFixed(6)}</td>
                          <td className="px-3 py-3 text-right text-gray-300">
                            ₹{t.stamp_duty.toFixed(6)}
                          </td>
                          <td className="px-3 py-3 text-right text-amber-300">
                            ₹{t.total_charges.toFixed(6)}
                          </td>
                          <td className="px-3 py-3 text-right font-semibold text-white">
                            {formatInr(t.net_amount)}
                          </td>
                          <td
                            className={`px-3 py-3 text-right font-semibold ${
                              t.realized_pnl === null
                                ? 'text-gray-500'
                                : t.realized_pnl >= 0
                                  ? 'text-accent-green'
                                  : 'text-accent-red'
                            }`}
                          >
                            {t.realized_pnl === null ? '— (BUY)' : formatInr(t.realized_pnl)}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          )}
        </>
      )}
    </div>
  );
}
