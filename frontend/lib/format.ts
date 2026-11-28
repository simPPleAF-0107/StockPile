import type { AnalysisResponse, FundamentalAnalysisResponse } from '@/types/api';

export function isFiniteNumber(val: unknown): val is number {
  return typeof val === 'number' && Number.isFinite(val);
}

export function formatInr(val: number | null | undefined, digits = 2): string {
  if (!isFiniteNumber(val)) return '—';
  const sign = val < 0 ? '-' : '';
  const absFormatted = Math.abs(val).toLocaleString('en-IN', {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  });
  return `${sign}₹${absFormatted}`;
}

export function formatNum(val: number | null | undefined, digits = 2, suffix = ''): string {
  if (!isFiniteNumber(val)) return '—';
  return `${val.toFixed(digits)}${suffix}`;
}

export function formatPct(val: number | null | undefined, digits = 2, signed = false): string {
  if (!isFiniteNumber(val)) return '—';
  const prefix = signed && val > 0 ? '+' : '';
  return `${prefix}${val.toFixed(digits)}%`;
}

export function formatTimestampIst(iso: string | null | undefined): string {
  if (!iso) return 'Unavailable';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString('en-IN', {
    timeZone: 'Asia/Kolkata',
    year: 'numeric',
    month: 'short',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    hour12: false,
  }) + ' IST';
}

export function sanitizeNextPath(raw: string | null | undefined): string {
  if (!raw || typeof raw !== 'string') return '/';
  if (!raw.startsWith('/') || raw.startsWith('//')) return '/';
  if (/[\\\u0000-\u001f]/.test(raw)) return '/';
  try {
    const parsed = new URL(raw, 'http://localhost');
    if (parsed.origin !== 'http://localhost') return '/';
  } catch {
    return '/';
  }
  if (raw.startsWith('/login') || raw.startsWith('/register')) return '/';
  return raw;
}

/**
 * RiskEngine reports max_drawdown / current_drawdown as negative decimal ratios
 * (e.g. -0.1008 represents -10.08%). Convert to positive magnitude percentage points.
 */
export function drawdownMagnitudePct(raw: number | null | undefined): number | null {
  if (!isFiniteNumber(raw)) return null;
  return Math.abs(raw) * 100;
}

export function isDrawdownBreached(raw: number | null | undefined, limitPct = 5.0): boolean {
  const mag = drawdownMagnitudePct(raw);
  return mag !== null && mag > limitPct;
}

export function formatDrawdownPct(raw: number | null | undefined, digits = 2): string {
  if (!isFiniteNumber(raw)) return '—';
  return formatPct(raw * 100, digits);
}

export interface PiotroskiDisplay {
  valueText: string;
  note: string | null;
  insufficient: boolean;
}

export function getPiotroskiDisplay(
  fundamental: FundamentalAnalysisResponse | null | undefined
): PiotroskiDisplay {
  if (!fundamental) {
    return { valueText: '—', note: 'Unavailable', insufficient: true };
  }
  const periods =
    typeof fundamental.data_quality?.periods === 'number' ? fundamental.data_quality.periods : null;
  const sig = fundamental.canonical?.signals?.find((s) => s?.name === 'piotroski_f_score');
  const evaluable =
    sig && typeof sig.evaluable_criteria === 'number' ? sig.evaluable_criteria : null;
  const sigInsufficient = sig?.insufficient_evidence === true;

  if (
    periods === 0 ||
    !sig ||
    sigInsufficient ||
    (evaluable !== null && evaluable < 5)
  ) {
    return {
      valueText: '—',
      note:
        evaluable !== null
          ? `Insufficient criteria (${evaluable}/9 evaluable)`
          : 'Insufficient periods',
      insufficient: true,
    };
  }

  return {
    valueText: `${fundamental.piotroski_f_score}/9`,
    note: evaluable !== null && evaluable < 9 ? `${evaluable}/9 evaluable` : null,
    insufficient: false,
  };
}

export interface NormalizedEvidence {
  title: string;
  detail: string;
  tag: string | null;
}

export function normalizeEvidenceItem(item: Record<string, unknown> | string): NormalizedEvidence {
  if (typeof item === 'string') {
    return { title: item, detail: '', tag: null };
  }
  if (!item || typeof item !== 'object') {
    return { title: String(item ?? ''), detail: '', tag: null };
  }

  const component =
    typeof item.component === 'string' && item.component.trim() ? item.component.trim() : null;
  const primaryTitle =
    (typeof item.title === 'string' && item.title) ||
    (typeof item.signal === 'string' && item.signal) ||
    (typeof item.name === 'string' && item.name) ||
    (typeof item.metric === 'string' && item.metric) ||
    (typeof item.indicator === 'string' && item.indicator) ||
    (typeof item.criterion === 'string' && item.criterion) ||
    (typeof item.description === 'string' && item.description) ||
    (typeof item.summary === 'string' && item.summary) ||
    (typeof item.message === 'string' && item.message) ||
    component ||
    'Evidence';

  const detailCandidates = [
    item.detail,
    item.description,
    item.summary,
    item.message,
    item.reason,
    item.evidence,
  ];
  let detail = '';
  for (const cand of detailCandidates) {
    if (typeof cand === 'string' && cand.trim() && cand.trim() !== primaryTitle.trim()) {
      detail = cand.trim();
      break;
    }
  }

  const skippedKeys = new Set([
    'component',
    'title',
    'signal',
    'name',
    'metric',
    'indicator',
    'criterion',
    'detail',
    'description',
    'summary',
    'message',
    'reason',
    'evidence',
  ]);
  if (!detail) {
    const extras = Object.entries(item)
      .filter(([k, v]) => !skippedKeys.has(k) && v !== null && v !== undefined)
      .map(([k, v]) => {
        const rendered =
          typeof v === 'number'
            ? Number.isInteger(v)
              ? String(v)
              : v.toFixed(2)
            : typeof v === 'object'
              ? JSON.stringify(v)
              : String(v);
        return `${k.replace(/_/g, ' ')}: ${rendered}`;
      });
    detail = extras.join(' · ');
  }

  return { title: primaryTitle, detail, tag: component };
}

export function buildInvalidationConditions(analysis: AnalysisResponse): string[] {
  const items: string[] = [];

  for (const v of analysis.vetoes || []) {
    if (v.trim()) items.push(`Active veto condition: ${v}`);
  }
  for (const rw of analysis.risk_warnings || []) {
    if (rw.trim()) items.push(`Risk constraint: ${rw}`);
  }
  if (analysis.insufficient_evidence || (analysis.missing_fields && analysis.missing_fields.length > 0)) {
    const missing = analysis.missing_fields?.length ? analysis.missing_fields.join(', ') : 'required inputs';
    items.push(`Evidence gap invalidates conviction until supplied: missing ${missing}`);
  }

  const riskMetrics = analysis.components?.risk?.metrics;
  if (riskMetrics && typeof riskMetrics === 'object') {
    const stopLoss = riskMetrics.stop_loss;
    if (isFiniteNumber(stopLoss)) {
      items.push(`Stop-loss invalidation level probed at ${formatInr(stopLoss)}`);
    }
  }
  if (isFiniteNumber(analysis.current_price)) {
    items.push(
      `Paper approvals fail closed if DB price becomes stale (>2 NSE trading sessions), liquidity falls below ADV gate, or portfolio drawdown exceeds 5.0%.`
    );
  }

  return Array.from(new Set(items));
}
