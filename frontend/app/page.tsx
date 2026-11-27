import {
  TrendingUp,
  TrendingDown,
  BarChart3,
  IndianRupee,
  Activity,
  ShieldCheck,
} from 'lucide-react';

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
  icon: any;
  positive?: boolean;
}) {
  return (
    <div className="bg-surface-1 rounded-xl border border-surface-3 p-5">
      <div className="flex items-start justify-between">
        <div>
          <p className="text-xs text-gray-500 uppercase tracking-wider font-medium">
            {title}
          </p>
          <p className="text-2xl font-bold text-white mt-1">{value}</p>
          {change && (
            <p
              className={`text-sm mt-1 font-medium ${
                positive ? 'text-accent-green' : 'text-accent-red'
              }`}
            >
              {change}
            </p>
          )}
        </div>
        <div className="p-2 rounded-lg bg-surface-2">
          <Icon className="w-5 h-5 text-brand-400" />
        </div>
      </div>
    </div>
  );
}

export default function DashboardPage() {
  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-bold text-white">Dashboard</h1>
          <p className="text-sm text-gray-500 mt-1">
            ArthNex AI — Investment Intelligence Overview
          </p>
        </div>
        <div className="flex items-center gap-2 px-3 py-1.5 rounded-full bg-amber-500/10 border border-amber-500/30">
          <span className="w-2 h-2 rounded-full bg-amber-400 animate-pulse" />
          <span className="text-xs font-semibold text-amber-400 uppercase tracking-wider">
            Paper Trading
          </span>
        </div>
      </div>

      {/* Metric Cards */}
      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-4">
        <MetricCard
          title="Portfolio Value"
          value="₹5,000"
          change="Initial capital"
          icon={IndianRupee}
        />
        <MetricCard
          title="Cash Available"
          value="₹5,000"
          change="100% cash"
          icon={BarChart3}
        />
        <MetricCard
          title="Total Return"
          value="0.0%"
          change="Paper mode"
          icon={TrendingUp}
          positive={true}
        />
        <MetricCard
          title="Risk Status"
          value="Safe"
          change="No positions"
          icon={ShieldCheck}
          positive={true}
        />
      </div>

      {/* Market Overview */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <div className="bg-surface-1 rounded-xl border border-surface-3 p-5">
          <h2 className="text-lg font-semibold text-white mb-4 flex items-center gap-2">
            <Activity className="w-5 h-5 text-brand-400" />
            Market Status
          </h2>
          <div className="space-y-3">
            <div className="flex items-center justify-between py-2 border-b border-surface-3">
              <span className="text-gray-400">NIFTY 50</span>
              <span className="text-white font-mono">—</span>
            </div>
            <div className="flex items-center justify-between py-2 border-b border-surface-3">
              <span className="text-gray-400">SENSEX</span>
              <span className="text-white font-mono">—</span>
            </div>
            <div className="flex items-center justify-between py-2 border-b border-surface-3">
              <span className="text-gray-400">NIFTY BANK</span>
              <span className="text-white font-mono">—</span>
            </div>
            <div className="flex items-center justify-between py-2">
              <span className="text-gray-400">INDIA VIX</span>
              <span className="text-white font-mono">—</span>
            </div>
          </div>
          <p className="text-xs text-gray-600 mt-4">
            Connect to backend (/api/v1/market/overview) for live data
          </p>
        </div>

        <div className="bg-surface-1 rounded-xl border border-surface-3 p-5">
          <h2 className="text-lg font-semibold text-white mb-4 flex items-center gap-2">
            <BarChart3 className="w-5 h-5 text-brand-400" />
            Quick Actions
          </h2>
          <div className="space-y-2">
            <a
              href="/stock-analysis"
              className="block w-full text-left px-4 py-3 rounded-lg bg-surface-2 hover:bg-surface-3 transition-colors"
            >
              <span className="text-sm font-medium text-white">Analyse a Stock</span>
              <p className="text-xs text-gray-500 mt-0.5">
                Get full fundamental + technical + ML analysis
              </p>
            </a>
            <a
              href="/market-scanner"
              className="block w-full text-left px-4 py-3 rounded-lg bg-surface-2 hover:bg-surface-3 transition-colors"
            >
              <span className="text-sm font-medium text-white">Market Scanner</span>
              <p className="text-xs text-gray-500 mt-0.5">
                Scan NSE/BSE for investment opportunities
              </p>
            </a>
            <a
              href="/portfolio"
              className="block w-full text-left px-4 py-3 rounded-lg bg-surface-2 hover:bg-surface-3 transition-colors"
            >
              <span className="text-sm font-medium text-white">View Portfolio</span>
              <p className="text-xs text-gray-500 mt-0.5">
                Holdings, allocation, and performance
              </p>
            </a>
            <a
              href="/assistant"
              className="block w-full text-left px-4 py-3 rounded-lg bg-surface-2 hover:bg-surface-3 transition-colors"
            >
              <span className="text-sm font-medium text-white">Ask AI Assistant</span>
              <p className="text-xs text-gray-500 mt-0.5">
                Research questions about stocks and markets
              </p>
            </a>
          </div>
        </div>
      </div>

      {/* System Status */}
      <div className="bg-surface-1 rounded-xl border border-surface-3 p-5">
        <h2 className="text-lg font-semibold text-white mb-3">System Status</h2>
        <div className="grid grid-cols-2 md:grid-cols-4 gap-4 text-sm">
          <div>
            <span className="text-gray-500">Trading Mode</span>
            <p className="text-amber-400 font-medium">PAPER</p>
          </div>
          <div>
            <span className="text-gray-500">Initial Capital</span>
            <p className="text-white font-medium">₹5,000</p>
          </div>
          <div>
            <span className="text-gray-500">Analysis Engine</span>
            <p className="text-accent-green font-medium">Ready</p>
          </div>
          <div>
            <span className="text-gray-500">ML Model</span>
            <p className="text-gray-400 font-medium">Not trained yet</p>
          </div>
        </div>
      </div>
    </div>
  );
}
