'use client';

import { useState, useEffect } from 'react';
import {
  ClipboardCheck,
  CheckCircle,
  XCircle,
  Clock,
  AlertTriangle,
  TrendingUp,
  TrendingDown,
  RefreshCw,
} from 'lucide-react';

interface Proposal {
  id: string;
  symbol: string;
  company_name: string;
  side: 'BUY' | 'SELL';
  quantity: number;
  entry_price: number;
  stop_loss: number | null;
  target_price: number | null;
  composite_score: number;
  strategy_name: string;
  rationale: {
    fundamental_score?: number;
    technical_score?: number;
    ml_score?: number;
    risk_warnings?: string[];
    evidence?: string[];
  };
  status: 'PENDING' | 'APPROVED' | 'REJECTED' | 'EXPIRED';
  expires_at: string;
  created_at: string;
}

function StatusBadge({ status }: { status: string }) {
  const styles: Record<string, string> = {
    PENDING: 'bg-amber-500/15 text-amber-400 border-amber-500/20',
    APPROVED: 'bg-green-500/15 text-green-400 border-green-500/20',
    REJECTED: 'bg-red-500/15 text-red-400 border-red-500/20',
    EXPIRED: 'bg-gray-500/15 text-gray-400 border-gray-500/20',
  };
  return (
    <span className={`px-2 py-0.5 rounded border text-xs font-semibold ${styles[status]}`}>
      {status}
    </span>
  );
}

function SideBadge({ side }: { side: string }) {
  return (
    <span
      className={`flex items-center gap-1 px-2 py-0.5 rounded text-xs font-bold ${
        side === 'BUY'
          ? 'bg-green-500/20 text-green-400'
          : 'bg-red-500/20 text-red-400'
      }`}
    >
      {side === 'BUY' ? <TrendingUp className="w-3 h-3" /> : <TrendingDown className="w-3 h-3" />}
      {side}
    </span>
  );
}

export default function ApprovalsPage() {
  const [proposals, setProposals] = useState<Proposal[]>([]);
  const [loading, setLoading] = useState(true);
  const [filter, setFilter] = useState<'all' | 'PENDING' | 'APPROVED' | 'REJECTED'>('PENDING');
  const [expandedId, setExpandedId] = useState<string | null>(null);

  useEffect(() => {
    setLoading(false);
    setProposals([]);
  }, []);

  const handleApprove = async (id: string) => {
    try {
      const res = await fetch(`/api/v1/proposals/${id}/approve`, { method: 'POST' });
      if (res.ok) {
        setProposals((prev) =>
          prev.map((p) => (p.id === id ? { ...p, status: 'APPROVED' as const } : p))
        );
      }
    } catch {
      // Handle error
    }
  };

  const handleReject = async (id: string) => {
    try {
      const res = await fetch(`/api/v1/proposals/${id}/reject`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ reason: 'Manual rejection' }),
      });
      if (res.ok) {
        setProposals((prev) =>
          prev.map((p) => (p.id === id ? { ...p, status: 'REJECTED' as const } : p))
        );
      }
    } catch {
      // Handle error
    }
  };

  const filtered =
    filter === 'all' ? proposals : proposals.filter((p) => p.status === filter);

  if (loading) {
    return (
      <div className="flex items-center justify-center h-64">
        <RefreshCw className="w-6 h-6 text-brand-400 animate-spin" />
      </div>
    );
  }

  return (
    <div className="max-w-[1400px] mx-auto space-y-6">
      {/* Header */}
      <div>
        <h1 className="text-2xl font-bold text-white flex items-center gap-2">
          <ClipboardCheck className="w-6 h-6 text-brand-400" />
          Trade Approvals
        </h1>
        <p className="text-sm text-gray-400 mt-1">
          Review and approve AI-generated trade proposals before execution
        </p>
      </div>

      {/* Filter Tabs */}
      <div className="flex gap-2">
        {(['PENDING', 'APPROVED', 'REJECTED', 'all'] as const).map((f) => (
          <button
            key={f}
            onClick={() => setFilter(f)}
            className={`px-4 py-2 rounded-lg text-sm font-medium transition-colors ${
              filter === f
                ? 'bg-brand-700/30 text-brand-300 border border-brand-700/50'
                : 'bg-surface-1 text-gray-400 border border-surface-3 hover:text-gray-200'
            }`}
          >
            {f === 'all' ? 'All' : f.charAt(0) + f.slice(1).toLowerCase()}
            {f === 'PENDING' && proposals.filter((p) => p.status === 'PENDING').length > 0 && (
              <span className="ml-1.5 px-1.5 py-0.5 bg-amber-500/20 text-amber-400 rounded text-xs">
                {proposals.filter((p) => p.status === 'PENDING').length}
              </span>
            )}
          </button>
        ))}
      </div>

      {/* Proposals List */}
      <div className="space-y-3">
        {filtered.length === 0 ? (
          <div className="bg-surface-1 rounded-xl border border-surface-3 p-12 text-center text-gray-500">
            <ClipboardCheck className="w-10 h-10 mx-auto mb-3 opacity-40" />
            <p className="font-medium">No trade proposals</p>
            <p className="text-xs mt-1">
              Proposals will appear here when the analysis engine identifies opportunities
            </p>
          </div>
        ) : (
          filtered.map((p) => (
            <div
              key={p.id}
              className="bg-surface-1 rounded-xl border border-surface-3 overflow-hidden"
            >
              {/* Summary row */}
              <div
                className="px-4 py-3 flex items-center gap-4 cursor-pointer hover:bg-surface-2/30 transition-colors"
                onClick={() => setExpandedId(expandedId === p.id ? null : p.id)}
              >
                <SideBadge side={p.side} />
                <div className="flex-1 min-w-0">
                  <span className="font-medium text-white">{p.symbol}</span>
                  <span className="text-gray-500 text-xs ml-2">{p.company_name}</span>
                </div>
                <div className="text-sm text-gray-300">
                  {p.quantity} × ₹{p.entry_price.toFixed(2)}
                </div>
                <div className="text-sm text-gray-400">
                  Score: <span className="text-white font-medium">{p.composite_score?.toFixed(0)}</span>
                </div>
                <StatusBadge status={p.status} />
                {p.status === 'PENDING' && (
                  <div className="flex gap-2">
                    <button
                      onClick={(e) => {
                        e.stopPropagation();
                        handleApprove(p.id);
                      }}
                      className="p-1.5 rounded-lg bg-green-500/15 text-green-400 hover:bg-green-500/25 transition-colors"
                      title="Approve"
                    >
                      <CheckCircle className="w-5 h-5" />
                    </button>
                    <button
                      onClick={(e) => {
                        e.stopPropagation();
                        handleReject(p.id);
                      }}
                      className="p-1.5 rounded-lg bg-red-500/15 text-red-400 hover:bg-red-500/25 transition-colors"
                      title="Reject"
                    >
                      <XCircle className="w-5 h-5" />
                    </button>
                  </div>
                )}
              </div>

              {/* Expanded Detail */}
              {expandedId === p.id && (
                <div className="px-4 py-3 border-t border-surface-3 bg-surface-2/30">
                  <div className="grid grid-cols-2 md:grid-cols-4 gap-4 text-sm">
                    <div>
                      <span className="text-gray-500 text-xs">Stop Loss</span>
                      <div className="text-red-400">
                        {p.stop_loss ? `₹${p.stop_loss.toFixed(2)}` : 'Not set'}
                      </div>
                    </div>
                    <div>
                      <span className="text-gray-500 text-xs">Target</span>
                      <div className="text-green-400">
                        {p.target_price ? `₹${p.target_price.toFixed(2)}` : 'Not set'}
                      </div>
                    </div>
                    <div>
                      <span className="text-gray-500 text-xs">Strategy</span>
                      <div className="text-gray-200">{p.strategy_name}</div>
                    </div>
                    <div>
                      <span className="text-gray-500 text-xs">Expires</span>
                      <div className="text-gray-200 flex items-center gap-1">
                        <Clock className="w-3 h-3" />
                        {new Date(p.expires_at).toLocaleDateString('en-IN')}
                      </div>
                    </div>
                  </div>
                  {p.rationale?.risk_warnings && p.rationale.risk_warnings.length > 0 && (
                    <div className="mt-3 p-2 rounded-lg bg-amber-500/5 border border-amber-500/20">
                      <div className="flex items-center gap-1 text-xs text-amber-400 font-medium mb-1">
                        <AlertTriangle className="w-3 h-3" />
                        Risk Warnings
                      </div>
                      <ul className="text-xs text-amber-300/80 space-y-0.5">
                        {p.rationale.risk_warnings.map((w, i) => (
                          <li key={i}>• {w}</li>
                        ))}
                      </ul>
                    </div>
                  )}
                </div>
              )}
            </div>
          ))
        )}
      </div>
    </div>
  );
}
