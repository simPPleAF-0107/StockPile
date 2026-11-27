'use client';

import Link from 'next/link';
import { usePathname } from 'next/navigation';
import {
  LayoutDashboard,
  Search,
  BarChart3,
  Briefcase,
  ShieldAlert,
  ClipboardCheck,
  Bot,
  TrendingUp,
  Activity,
} from 'lucide-react';

const navItems = [
  { href: '/', label: 'Overview', icon: LayoutDashboard },
  { href: '/market-scanner', label: 'Scanner', icon: Search },
  { href: '/stock-analysis', label: 'Analysis', icon: BarChart3 },
  { href: '/portfolio', label: 'Portfolio', icon: Briefcase },
  { href: '/risk-centre', label: 'Risk Centre', icon: ShieldAlert },
  { href: '/approvals', label: 'Approvals', icon: ClipboardCheck },
  { href: '/assistant', label: 'AI Research', icon: Bot },
];

export function Sidebar() {
  const pathname = usePathname();

  return (
    <aside className="w-64 bg-surface-1 border-r border-surface-3 flex flex-col">
      {/* Logo */}
      <div className="p-4 border-b border-surface-3">
        <div className="flex items-center gap-2">
          <div className="w-8 h-8 rounded-lg bg-brand-600 flex items-center justify-center">
            <TrendingUp className="w-5 h-5 text-white" />
          </div>
          <div>
            <h1 className="text-lg font-bold text-white">ArthNex AI</h1>
            <div className="flex items-center gap-1.5">
              <span className="w-1.5 h-1.5 rounded-full bg-amber-400 animate-pulse" />
              <span className="text-[10px] text-amber-400 font-medium tracking-wider uppercase">
                Paper Mode
              </span>
            </div>
          </div>
        </div>
      </div>

      {/* Navigation */}
      <nav className="flex-1 py-3 px-2 space-y-0.5">
        {navItems.map(({ href, label, icon: Icon }) => {
          const active = pathname === href;
          return (
            <Link
              key={href}
              href={href}
              className={`flex items-center gap-3 px-3 py-2.5 rounded-lg text-sm font-medium transition-colors ${
                active
                  ? 'bg-brand-700/30 text-brand-300 border border-brand-700/50'
                  : 'text-gray-400 hover:text-gray-200 hover:bg-surface-3'
              }`}
            >
              <Icon className="w-4 h-4" />
              {label}
            </Link>
          );
        })}
      </nav>

      {/* Market Status Footer */}
      <div className="p-3 border-t border-surface-3">
        <div className="flex items-center gap-2 text-xs text-gray-500">
          <Activity className="w-3 h-3" />
          <span>NSE · Market Closed</span>
        </div>
      </div>
    </aside>
  );
}
