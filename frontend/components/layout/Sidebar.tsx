'use client';

import { useEffect, useState } from 'react';
import Link from 'next/link';
import { usePathname, useRouter } from 'next/navigation';
import {
  Activity,
  BarChart3,
  Bot,
  Briefcase,
  ClipboardCheck,
  LayoutDashboard,
  LogOut,
  Search,
  ShieldAlert,
  TrendingUp,
} from 'lucide-react';
import { useAuth } from '@/components/auth/AuthContext';
import { api } from '@/services/api';
import type { MarketCalendarStatus } from '@/types/api';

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
  const router = useRouter();
  const { user, logout } = useAuth();
  const [marketStatus, setMarketStatus] = useState<MarketCalendarStatus | null>(null);

  useEffect(() => {
    if (!user) return;
    let mounted = true;
    api
      .getMarketCalendar()
      .then((res) => {
        if (mounted) setMarketStatus(res);
      })
      .catch(() => {
        if (mounted) setMarketStatus(null);
      });
    return () => {
      mounted = false;
    };
  }, [user]);

  const handleLogout = async () => {
    await logout();
    router.replace('/login');
  };

  const statusLabel = marketStatus?.status
    ? `NSE · ${marketStatus.status.replace(/_/g, ' ')}`
    : 'NSE · Status unavailable';
  const statusOpen = marketStatus?.status === 'OPEN';

  return (
    <aside className="flex w-64 shrink-0 flex-col border-r border-surface-3 bg-surface-1">
      <div className="border-b border-surface-3 p-4">
        <div className="flex items-center gap-2.5">
          <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-brand-600">
            <TrendingUp className="h-5 w-5 text-white" />
          </div>
          <div>
            <h1 className="text-lg font-bold tracking-tight text-white">StockPile</h1>
            <div className="flex items-center gap-1.5">
              <span className="h-1.5 w-1.5 rounded-full bg-amber-400 animate-pulse" />
              <span className="text-[10px] font-medium uppercase tracking-wider text-amber-400">
                Paper Mode · INR 5,000
              </span>
            </div>
          </div>
        </div>
      </div>

      <nav className="flex-1 space-y-0.5 px-2 py-3">
        {navItems.map(({ href, label, icon: Icon }) => {
          const active = pathname === href;
          return (
            <Link
              key={href}
              href={href}
              className={`flex items-center gap-3 rounded-lg px-3 py-2.5 text-sm font-medium transition-colors ${
                active
                  ? 'border border-brand-700/50 bg-brand-700/30 text-brand-300'
                  : 'text-gray-400 hover:bg-surface-3 hover:text-gray-200'
              }`}
            >
              <Icon className="h-4 w-4" />
              {label}
            </Link>
          );
        })}
      </nav>

      <div className="space-y-3 border-t border-surface-3 p-3">
        <div className="flex items-center gap-2 text-xs text-gray-400">
          <Activity className={`h-3.5 w-3.5 ${statusOpen ? 'text-accent-green' : 'text-gray-500'}`} />
          <span>{statusLabel}</span>
        </div>
        {user && (
          <div className="flex items-center justify-between gap-2 rounded-lg border border-surface-3 bg-surface-2 px-2.5 py-2">
            <div className="min-w-0">
              <p className="truncate text-xs font-medium text-gray-200">{user.email}</p>
              <p className="text-[10px] text-gray-500">Authenticated Session</p>
            </div>
            <button
              type="button"
              onClick={handleLogout}
              title="Sign Out"
              className="rounded-md p-1.5 text-gray-400 hover:bg-surface-3 hover:text-red-400"
            >
              <LogOut className="h-4 w-4" />
            </button>
          </div>
        )}
      </div>
    </aside>
  );
}
