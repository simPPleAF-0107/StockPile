import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { describe, it } from 'node:test';

import {
  buildInvalidationConditions,
  drawdownMagnitudePct,
  formatDrawdownPct,
  formatInr,
  formatNum,
  formatPct,
  getPiotroskiDisplay,
  isDrawdownBreached,
  normalizeEvidenceItem,
  sanitizeNextPath,
} from '../lib/format';
import {
  buildUpstreamTargetUrl,
  extractConnectionHeaderNames,
  isNullBodyStatus,
  rewriteRedirectLocation,
} from '../lib/proxy';
import { ApiClient, ApiError } from '../services/api';
import type { AnalysisResponse, FundamentalAnalysisResponse } from '../types/api';

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

describe('ApiClient session, refresh, idempotency, and error handling', () => {
  it('stores token strictly in memory, sets Bearer headers, and sends Idempotency-Key on proposal ops', async () => {
    const calls: Array<{ url: string; init?: RequestInit }> = [];
    const client = new ApiClient('/api/v1', async (input, init) => {
      calls.push({ url: String(input), init });
      if (String(input).endsWith('/auth/login')) {
        return jsonResponse({ access_token: 'acc-1', refresh_token: 'ref-1', token_type: 'bearer' });
      }
      if (String(input).includes('/proposals/?portfolio_id=')) {
        return jsonResponse({ id: 'p-1', status: 'PENDING' }, 201);
      }
      return jsonResponse({ status: 'EXECUTED', proposal_id: 'p-1' });
    });

    await client.login('user@example.com', 'VeryStrongPassphrase-123!');
    assert.equal(client.getToken(), 'acc-1');

    await client.createProposal(
      'port-1',
      { instrument_id: 7, side: 'BUY', quantity: 2, entry_price: 100, stop_loss: 97 },
      'fixed-create-key'
    );
    await client.approveProposal('p-1');

    assert.equal(calls.length, 3);
    assert.equal(calls[0].init?.credentials, 'include');
    const createHeaders = calls[1].init?.headers as Record<string, string>;
    assert.equal(createHeaders['Authorization'], 'Bearer acc-1');
    assert.equal(createHeaders['Idempotency-Key'], 'fixed-create-key');

    const approveHeaders = calls[2].init?.headers as Record<string, string>;
    assert.equal(approveHeaders['Authorization'], 'Bearer acc-1');
    assert.ok(approveHeaders['Idempotency-Key'] && approveHeaders['Idempotency-Key'].length > 8);
  });

  it('deduplicates concurrent 401 refresh calls and retries original requests with refreshed token', async () => {
    let refreshCount = 0;
    const client = new ApiClient('/api/v1', async (input, init) => {
      const url = String(input);
      const auth = (init?.headers as Record<string, string> | undefined)?.['Authorization'];
      if (url.endsWith('/auth/refresh')) {
        refreshCount += 1;
        return jsonResponse({ access_token: 'acc-fresh', refresh_token: 'ref-2', token_type: 'bearer' });
      }
      if (auth !== 'Bearer acc-fresh') {
        return jsonResponse({ detail: 'Token expired' }, 401);
      }
      return jsonResponse(
        url.includes('/market/overview')
          ? { nifty_50: null, sensex: null, market_status: { status: 'CLOSED' }, source: 'postgresql', warnings: [], timestamp: '2026-11-28T00:00:00Z' }
          : []
      );
    });

    client.setToken('acc-expired');
    const [mkt, ports] = await Promise.all([client.getMarketOverview(), client.listPortfolios()]);
    assert.equal(refreshCount, 1);
    assert.equal(mkt.source, 'postgresql');
    assert.deepEqual(ports, []);
    assert.equal(client.getToken(), 'acc-fresh');
  });

  it('invokes unauthorized handler on failed refresh and extracts 422 RiskEngine rejections', async () => {
    let unauthorizedTriggered = false;
    const client = new ApiClient('/api/v1', async (input) => {
      const url = String(input);
      if (url.endsWith('/auth/refresh')) {
        return jsonResponse({ detail: 'Invalid refresh token' }, 401);
      }
      if (url.includes('/approve')) {
        return jsonResponse(
          {
            detail: {
              message: 'Risk gates rejected approval',
              rejections: ['Stock allocation 25.0% exceeds limit 20%'],
            },
          },
          422
        );
      }
      return jsonResponse({ detail: 'Unauthorized' }, 401);
    });

    client.setOnUnauthorized(() => {
      unauthorizedTriggered = true;
    });

    await assert.rejects(() => client.listPortfolios(), ApiError);
    assert.equal(unauthorizedTriggered, true);
    assert.equal(client.getToken(), null);

    await assert.rejects(
      () => client.approveProposal('prop-1', 'k1'),
      (err: unknown) =>
        err instanceof ApiError &&
        err.status === 422 &&
        err.rejections.includes('Stock allocation 25.0% exceeds limit 20%')
    );
  });
});

describe('Financial formatting, evidence normalization, and security hygiene', () => {
  it('never fabricates zeros for null or non-finite values', () => {
    assert.equal(formatInr(null), '—');
    assert.equal(formatInr(Number.NaN), '—');
    assert.equal(formatNum(undefined), '—');
    assert.equal(formatPct(null), '—');
    assert.equal(formatInr(1234.5), '₹1,234.50');
    assert.equal(formatPct(-2.345, 2, true), '-2.35%');
  });

  it('renders structured evidence dicts cleanly and extracts thesis invalidation triggers', () => {
    const ev = normalizeEvidenceItem({
      component: 'fundamental',
      metric: 'ROE',
      value: 18.5,
      summary: 'Strong return on equity above sector benchmark',
    });
    assert.equal(ev.title, 'ROE');
    assert.equal(ev.detail, 'Strong return on equity above sector benchmark');
    assert.equal(ev.tag, 'fundamental');

    const sampleAnalysis: AnalysisResponse = {
      instrument_id: 1,
      symbol: 'INFY',
      exchange: 'NSE',
      analysis_date: '2026-11-28',
      current_price: 1500,
      scores: {
        fundamental_score: 72,
        technical_score: 65,
        ml_score: null,
        sentiment_score: null,
        quality_score: 70,
        composite_score: null,
      },
      decision: 'INSUFFICIENT_EVIDENCE',
      trend: 'SIDEWAYS',
      momentum: 'NEUTRAL',
      volatility_regime: 'NORMAL',
      technical_indicators: {},
      fundamental_metrics: {},
      evidence: [],
      vetoes: ['HIGH_DRAWDOWN'],
      warnings: [],
      missing_fields: ['fundamentals'],
      data_coverage: 0.4,
      insufficient_evidence: true,
      risk_warnings: ['20-day ADV below minimum threshold'],
      data_quality: {},
      prediction: null,
      persisted: true,
      source: 'postgresql',
      methodology_version: 'composite-v1.0',
      canonical: null,
      components: {
        risk: {
          symbol: 'INFY',
          component: 'risk',
          score: 0,
          signals: [],
          evidence: [],
          warnings: [],
          data_timestamp: null,
          data_coverage: 1,
          confidence: null,
          methodology_version: 'risk-v1.0',
          insufficient_evidence: false,
          missing_fields: [],
          decision: 'REJECTED',
          provenance: {},
          metrics: { stop_loss: 1455 },
        },
      },
    };
    const conds = buildInvalidationConditions(sampleAnalysis);
    assert.ok(conds.some((c) => c.includes('HIGH_DRAWDOWN')));
    assert.ok(conds.some((c) => c.includes('fundamentals')));
    assert.ok(conds.some((c) => c.includes('₹1,455.00')));
  });

  it('sanitizes redirect targets (including backslash URLs) and keeps browser storage clean', () => {
    assert.equal(sanitizeNextPath('https://evil.test'), '/');
    assert.equal(sanitizeNextPath('//evil.test'), '/');
    assert.equal(sanitizeNextPath('/\\evil.com'), '/');
    assert.equal(sanitizeNextPath('/portfolio\nHost: evil'), '/');
    assert.equal(sanitizeNextPath('/login'), '/');
    assert.equal(sanitizeNextPath('/portfolio'), '/portfolio');
    assert.equal(sanitizeNextPath('/stock-analysis?symbol=INFY&exchange=NSE'), '/stock-analysis?symbol=INFY&exchange=NSE');

    // Static check across all UI source files: zero localStorage or sessionStorage calls
    const scanDirs = ['app', 'components', 'services', 'lib'];
    const baseDir = path.resolve(__dirname, '..', '..');
    const walk = (dir: string): string[] => {
      if (!fs.existsSync(dir)) return [];
      const out: string[] = [];
      for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
        const full = path.join(dir, entry.name);
        if (entry.isDirectory()) out.push(...walk(full));
        else if (/\.(ts|tsx|js|jsx)$/.test(entry.name)) out.push(full);
      }
      return out;
    };
    const files = scanDirs.flatMap((d) => walk(path.join(baseDir, d)));
    assert.ok(files.length >= 10);
    for (const filePath of files) {
      const text = fs.readFileSync(filePath, 'utf8');
      const codeOnly = text
        .replace(/\/\*[\s\S]*?\*\//g, '')
        .replace(/^\s*\/\/.*$/gm, '');
      assert.equal(
        /\b(localStorage|sessionStorage)\b/.test(codeOnly),
        false,
        `Forbidden browser storage reference in ${filePath}`
      );
    }
  });

  it('converts negative decimal drawdown ratios accurately and distinguishes missing Piotroski from 0/9', () => {
    assert.equal(drawdownMagnitudePct(-0.1008)?.toFixed(2), '10.08');
    assert.equal(formatDrawdownPct(-0.1008), '-10.08%');
    assert.equal(isDrawdownBreached(-0.0918, 5.0), true);
    assert.equal(isDrawdownBreached(-0.032, 5.0), false);
    assert.equal(isDrawdownBreached(0, 5.0), false);

    const emptyFund: FundamentalAnalysisResponse = {
      symbol: 'INFY',
      exchange: 'NSE',
      component: 'fundamental',
      score: null,
      breakdown: {},
      piotroski_score: 0,
      piotroski_f_score: 0,
      altman_z: null,
      metrics: {},
      signals: [],
      evidence: [],
      warnings: [],
      missing_metrics: [],
      missing_fields: [],
      data_coverage: 0,
      insufficient_evidence: true,
      data_timestamp: null,
      data_quality: { periods: 0 },
      methodology_version: 'fundamental-v1.0',
      canonical: null,
      source: 'postgresql',
    };
    const emptyPiotroski = getPiotroskiDisplay(emptyFund);
    assert.equal(emptyPiotroski.insufficient, true);
    assert.equal(emptyPiotroski.valueText, '—');

    const genuineZero: FundamentalAnalysisResponse = {
      ...emptyFund,
      insufficient_evidence: false,
      data_coverage: 1,
      data_quality: { periods: 2 },
      canonical: {
        symbol: 'INFY',
        component: 'fundamental',
        score: 20,
        signals: [
          {
            name: 'piotroski_f_score',
            value: 0,
            evaluable_criteria: 7,
            insufficient_evidence: false,
          },
        ],
        evidence: [],
        warnings: [],
        data_timestamp: null,
        data_coverage: 1,
        confidence: null,
        methodology_version: 'fundamental-v1.0',
        insufficient_evidence: false,
        missing_fields: [],
        decision: null,
        provenance: {},
        metrics: {},
      },
    };
    const zeroPiotroski = getPiotroskiDisplay(genuineZero);
    assert.equal(zeroPiotroski.insufficient, false);
    assert.equal(zeroPiotroski.valueText, '0/9');
  });

  it('restricts runtime API proxy to /api/v1 paths, strips internal redirects, and handles null-body responses', () => {
    const valid = buildUpstreamTargetUrl(
      'http://127.0.0.1:18000/',
      '/api/v1/portfolios/',
      '?limit=20'
    );
    assert.equal(valid.ok, true);
    if (valid.ok) {
      assert.equal(valid.url, 'http://127.0.0.1:18000/api/v1/portfolios/?limit=20');
      assert.equal(valid.origin, 'http://127.0.0.1:18000');
    }

    assert.deepEqual(
      buildUpstreamTargetUrl('http://127.0.0.1:8000', '/api/openapi.json', ''),
      { ok: false, status: 400, detail: 'Invalid API proxy path' }
    );
    assert.deepEqual(
      buildUpstreamTargetUrl('http://127.0.0.1:8000', '/api/v1/%2e%2e/docs', ''),
      { ok: false, status: 400, detail: 'Invalid API proxy path' }
    );
    assert.deepEqual(
      buildUpstreamTargetUrl('http://127.0.0.1:8000', '/api/v1/\\admin', ''),
      { ok: false, status: 400, detail: 'Invalid API proxy path' }
    );
    assert.deepEqual(
      buildUpstreamTargetUrl('file:///etc/passwd', '/api/v1/auth/me', ''),
      { ok: false, status: 500, detail: 'Backend proxy configuration invalid' }
    );

    assert.equal(
      rewriteRedirectLocation('http://backend:8000/api/v1/portfolios/', 'http://backend:8000'),
      '/api/v1/portfolios/'
    );
    assert.equal(
      rewriteRedirectLocation('https://evil.example.com/phish', 'http://backend:8000'),
      null
    );

    const connHeaders = extractConnectionHeaderNames(
      new Headers({ Connection: 'keep-alive, x-internal-hop' })
    );
    assert.equal(connHeaders.has('x-internal-hop'), true);
    assert.equal(isNullBodyStatus(204, 'GET'), true);
    assert.equal(isNullBodyStatus(304, 'GET'), true);
    assert.equal(isNullBodyStatus(200, 'HEAD'), true);
    assert.equal(isNullBodyStatus(200, 'GET'), false);
  });
});
