'use client';

import { useEffect, type ReactNode } from 'react';
import { usePathname, useRouter } from 'next/navigation';
import { RefreshCw } from 'lucide-react';
import { useAuth } from '@/components/auth/AuthContext';
import { Sidebar } from '@/components/layout/Sidebar';
import { sanitizeNextPath } from '@/lib/format';

const PUBLIC_PATHS = new Set(['/login', '/register']);

export function AppShell({ children }: { children: ReactNode }) {
  const pathname = usePathname();
  const router = useRouter();
  const { user, loading } = useAuth();
  const isPublic = PUBLIC_PATHS.has(pathname);

  useEffect(() => {
    if (loading) return;
    if (!isPublic && !user) {
      const next = pathname && pathname !== '/' ? `?next=${encodeURIComponent(pathname)}` : '';
      router.replace(`/login${next}`);
    } else if (isPublic && user) {
      const nextParam =
        typeof window !== 'undefined'
          ? new URLSearchParams(window.location.search).get('next')
          : null;
      router.replace(sanitizeNextPath(nextParam));
    }
  }, [isPublic, loading, pathname, router, user]);

  if (isPublic) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-surface-0 px-4 py-8">
        {children}
      </div>
    );
  }

  if (loading || !user) {
    return (
      <div className="flex min-h-screen flex-col items-center justify-center gap-3 bg-surface-0 text-sm text-gray-400">
        <RefreshCw className="h-6 w-6 animate-spin text-brand-400" />
        <span>{loading ? 'Verifying StockPile session...' : 'Redirecting to login...'}</span>
      </div>
    );
  }

  return (
    <div className="flex h-screen overflow-hidden">
      <Sidebar />
      <main className="flex-1 overflow-y-auto">
        <div className="p-6">{children}</div>
      </main>
    </div>
  );
}
