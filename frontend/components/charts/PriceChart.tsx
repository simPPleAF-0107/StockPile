'use client';

import { useEffect, useRef } from 'react';
import { ColorType, createChart, type CandlestickData, type Time } from 'lightweight-charts';
import type { PriceBar } from '@/types/api';

export function PriceChart({
  bars,
  symbol,
}: {
  bars: PriceBar[];
  symbol: string;
}) {
  const containerRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    const el = containerRef.current;
    if (!el || bars.length === 0) return;

    const chart = createChart(el, {
      width: el.clientWidth,
      height: 280,
      layout: {
        background: { type: ColorType.Solid, color: '#0f1523' },
        textColor: '#9ca3af',
      },
      grid: {
        vertLines: { color: '#1a2236' },
        horzLines: { color: '#1a2236' },
      },
      rightPriceScale: {
        borderColor: '#1f293f',
      },
      timeScale: {
        borderColor: '#1f293f',
      },
    });

    const series = chart.addCandlestickSeries({
      upColor: '#00C853',
      downColor: '#FF1744',
      borderVisible: false,
      wickUpColor: '#00C853',
      wickDownColor: '#FF1744',
    });

    const formatted: CandlestickData<Time>[] = bars
      .filter(
        (b) =>
          b.date &&
          Number.isFinite(b.open) &&
          Number.isFinite(b.high) &&
          Number.isFinite(b.low) &&
          Number.isFinite(b.close)
      )
      .map((b) => ({
        time: b.date.slice(0, 10) as Time,
        open: b.open,
        high: b.high,
        low: b.low,
        close: b.close,
      }));

    if (formatted.length > 0) {
      series.setData(formatted);
      chart.timeScale().fitContent();
    }

    const observer = new ResizeObserver((entries) => {
      if (entries[0] && el) {
        chart.applyOptions({ width: el.clientWidth });
      }
    });
    observer.observe(el);

    return () => {
      observer.disconnect();
      chart.remove();
    };
  }, [bars]);

  if (bars.length === 0) {
    return (
      <div className="flex h-44 items-center justify-center rounded-xl border border-surface-3 bg-surface-1 text-xs text-gray-500">
        No OHLC price series stored in PostgreSQL for {symbol}.
      </div>
    );
  }

  return (
    <div className="rounded-xl border border-surface-3 bg-surface-1 p-3">
      <div className="mb-2 flex items-center justify-between text-xs text-gray-400">
        <span className="font-medium text-gray-300">{symbol} Historical OHLCV ({bars.length} sessions)</span>
        <span className="font-mono">INR</span>
      </div>
      <div ref={containerRef} className="w-full" />
    </div>
  );
}
