import type {
  AnalysisResponse,
  AssistantResponse,
  FundamentalAnalysisResponse,
  HoldingResponse,
  InstrumentHistoryResponse,
  InstrumentSearchItem,
  MarketCalendarStatus,
  MarketOverview,
  PaperOrderResponse,
  PortfolioCreate,
  PortfolioResponse,
  ProposalApprovalResponse,
  ProposalCreate,
  ProposalResponse,
  RiskReport,
  ScannerRequest,
  ScannerResponse,
  StressTestResponse,
  TechnicalAnalysisResponse,
  TokenResponse,
  TradeResponse,
  UserResponse,
} from '@/types/api';

const DEFAULT_API_BASE = '/api/v1';

export class ApiError extends Error {
  status: number;
  rejections: string[];
  rawDetail: unknown;

  constructor(status: number, message: string, rejections: string[] = [], rawDetail: unknown = null) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.rejections = rejections;
    this.rawDetail = rawDetail;
  }
}

export function createIdempotencyKey(): string {
  if (typeof globalThis.crypto !== 'undefined' && typeof globalThis.crypto.randomUUID === 'function') {
    return globalThis.crypto.randomUUID();
  }
  return `sp-${Date.now()}-${Math.random().toString(36).slice(2, 11)}`;
}

function parseErrorPayload(status: number, statusText: string, payload: unknown): ApiError {
  if (payload && typeof payload === 'object' && 'detail' in payload) {
    const detail = (payload as { detail: unknown }).detail;
    if (typeof detail === 'string' && detail.trim()) {
      return new ApiError(status, detail, [], detail);
    }
    if (detail && typeof detail === 'object' && !Array.isArray(detail)) {
      const obj = detail as { message?: unknown; rejections?: unknown };
      const rejections = Array.isArray(obj.rejections)
        ? obj.rejections.map((r) => String(r))
        : [];
      const message =
        typeof obj.message === 'string' && obj.message.trim()
          ? obj.message
          : rejections.join('; ') || `Request failed (${status})`;
      return new ApiError(status, message, rejections, detail);
    }
    if (Array.isArray(detail)) {
      const msgs = detail
        .map((item) => {
          if (item && typeof item === 'object' && 'msg' in item) {
            const loc = Array.isArray((item as { loc?: unknown[] }).loc)
              ? (item as { loc: unknown[] }).loc.slice(1).join('.')
              : '';
            return loc ? `${loc}: ${String((item as { msg: unknown }).msg)}` : String((item as { msg: unknown }).msg);
          }
          return String(item);
        })
        .filter(Boolean);
      if (msgs.length > 0) {
        return new ApiError(status, msgs.join('; '), [], detail);
      }
    }
  }
  return new ApiError(status, statusText || `HTTP ${status}`, [], payload);
}

export type FetchLike = typeof fetch;

export class ApiClient {
  private baseUrl: string;
  private fetchImpl: FetchLike;
  // Access token kept strictly in JS memory (never localStorage/sessionStorage).
  private accessToken: string | null = null;
  private refreshPromise: Promise<TokenResponse | null> | null = null;
  private unauthorizedHandler: (() => void) | null = null;

  constructor(baseUrl?: string, fetchImpl?: FetchLike) {
    this.baseUrl = (baseUrl ?? process.env.NEXT_PUBLIC_API_URL ?? DEFAULT_API_BASE).replace(/\/$/, '');
    this.fetchImpl = fetchImpl ?? ((input, init) => fetch(input, init));
  }

  setToken(token: string | null): void {
    this.accessToken = token;
  }

  getToken(): string | null {
    return this.accessToken;
  }

  setOnUnauthorized(handler: (() => void) | null): void {
    this.unauthorizedHandler = handler;
  }

  private async tryRefreshInternal(): Promise<TokenResponse | null> {
    if (this.refreshPromise) {
      return this.refreshPromise;
    }

    this.refreshPromise = (async () => {
      try {
        const res = await this.fetchImpl(`${this.baseUrl}/auth/refresh`, {
          method: 'POST',
          credentials: 'include',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({}),
        });
        if (!res.ok) {
          this.accessToken = null;
          return null;
        }
        const data = (await res.json()) as TokenResponse;
        this.accessToken = data.access_token;
        return data;
      } catch {
        this.accessToken = null;
        return null;
      } finally {
        this.refreshPromise = null;
      }
    })();

    return this.refreshPromise;
  }

  async bootstrapSession(): Promise<boolean> {
    if (this.accessToken) return true;
    const refreshed = await this.tryRefreshInternal();
    return Boolean(refreshed?.access_token);
  }

  async request<T>(
    path: string,
    options: RequestInit & { skipAuthRefresh?: boolean } = {}
  ): Promise<T> {
    const { skipAuthRefresh = false, ...fetchOptions } = options;
    const isAuthRoute = path.startsWith('/auth/');

    const runFetch = async (): Promise<Response> => {
      const headers: Record<string, string> = {
        'Content-Type': 'application/json',
        ...((fetchOptions.headers as Record<string, string>) || {}),
      };
      if (this.accessToken) {
        headers['Authorization'] = `Bearer ${this.accessToken}`;
      }
      return this.fetchImpl(`${this.baseUrl}${path}`, {
        ...fetchOptions,
        credentials: 'include',
        headers,
      });
    };

    let res = await runFetch();

    if (res.status === 401 && !skipAuthRefresh && !isAuthRoute) {
      const refreshed = await this.tryRefreshInternal();
      if (refreshed?.access_token) {
        res = await runFetch();
      } else {
        this.accessToken = null;
        if (this.unauthorizedHandler) {
          this.unauthorizedHandler();
        }
      }
    }

    if (!res.ok) {
      const body = await res.json().catch(() => null);
      throw parseErrorPayload(res.status, res.statusText, body);
    }

    if (res.status === 204) {
      return undefined as T;
    }
    return (await res.json()) as T;
  }

  // ── Auth ──────────────────────────────────────────────────────
  async register(email: string, password: string): Promise<TokenResponse> {
    const tokens = await this.request<TokenResponse>('/auth/register', {
      method: 'POST',
      body: JSON.stringify({ email, password }),
      skipAuthRefresh: true,
    });
    this.accessToken = tokens.access_token;
    return tokens;
  }

  async login(email: string, password: string): Promise<TokenResponse> {
    const tokens = await this.request<TokenResponse>('/auth/login', {
      method: 'POST',
      body: JSON.stringify({ email, password }),
      skipAuthRefresh: true,
    });
    this.accessToken = tokens.access_token;
    return tokens;
  }

  async refresh(): Promise<TokenResponse | null> {
    return this.tryRefreshInternal();
  }

  async logout(): Promise<void> {
    try {
      await this.request<{ status: string }>('/auth/logout', {
        method: 'POST',
        body: JSON.stringify({}),
        skipAuthRefresh: true,
      });
    } finally {
      this.accessToken = null;
    }
  }

  getMe(): Promise<UserResponse> {
    return this.request<UserResponse>('/auth/me');
  }

  // ── Market ────────────────────────────────────────────────────
  getMarketOverview(): Promise<MarketOverview> {
    return this.request<MarketOverview>('/market/overview');
  }

  getMarketCalendar(): Promise<MarketCalendarStatus> {
    return this.request<MarketCalendarStatus>('/market/calendar');
  }

  searchInstruments(query = '', exchange?: string, limit = 25): Promise<InstrumentSearchItem[]> {
    const params = new URLSearchParams();
    if (query.trim()) params.set('query', query.trim());
    if (exchange) params.set('exchange', exchange);
    params.set('limit', String(limit));
    return this.request<InstrumentSearchItem[]>(`/market/instruments?${params.toString()}`);
  }

  getInstrumentHistory(symbol: string, exchange = 'NSE'): Promise<InstrumentHistoryResponse> {
    return this.request<InstrumentHistoryResponse>(
      `/market/instruments/${encodeURIComponent(symbol.toUpperCase())}/history?exchange=${encodeURIComponent(exchange)}`
    );
  }

  // ── Analysis ──────────────────────────────────────────────────
  getFullAnalysis(symbol: string, exchange = 'NSE'): Promise<AnalysisResponse> {
    return this.request<AnalysisResponse>(
      `/analysis/${encodeURIComponent(symbol.toUpperCase())}?exchange=${encodeURIComponent(exchange)}`
    );
  }

  getLatestPersistedAnalysis(symbol: string, exchange = 'NSE'): Promise<AnalysisResponse> {
    return this.request<AnalysisResponse>(
      `/analysis/${encodeURIComponent(symbol.toUpperCase())}/latest?exchange=${encodeURIComponent(exchange)}`
    );
  }

  getTechnicalAnalysis(symbol: string, exchange = 'NSE'): Promise<TechnicalAnalysisResponse> {
    return this.request<TechnicalAnalysisResponse>(
      `/analysis/${encodeURIComponent(symbol.toUpperCase())}/technical?exchange=${encodeURIComponent(exchange)}`
    );
  }

  getFundamentalAnalysis(symbol: string, exchange = 'NSE'): Promise<FundamentalAnalysisResponse> {
    return this.request<FundamentalAnalysisResponse>(
      `/analysis/${encodeURIComponent(symbol.toUpperCase())}/fundamental?exchange=${encodeURIComponent(exchange)}`
    );
  }

  // ── Scanner ───────────────────────────────────────────────────
  runScanner(filters: ScannerRequest): Promise<ScannerResponse> {
    return this.request<ScannerResponse>('/scanner/run', {
      method: 'POST',
      body: JSON.stringify(filters),
    });
  }

  // ── Portfolio & Ledger History ────────────────────────────────
  listPortfolios(): Promise<PortfolioResponse[]> {
    return this.request<PortfolioResponse[]>('/portfolios/');
  }

  createPortfolio(payload: PortfolioCreate): Promise<PortfolioResponse> {
    return this.request<PortfolioResponse>('/portfolios/', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  }

  getPortfolio(id: string): Promise<PortfolioResponse> {
    return this.request<PortfolioResponse>(`/portfolios/${id}`);
  }

  getHoldings(id: string): Promise<HoldingResponse[]> {
    return this.request<HoldingResponse[]>(`/portfolios/${id}/holdings`);
  }

  getOrders(id: string, limit = 50, offset = 0): Promise<PaperOrderResponse[]> {
    return this.request<PaperOrderResponse[]>(
      `/portfolios/${id}/orders?limit=${limit}&offset=${offset}`
    );
  }

  getTrades(id: string, limit = 50, offset = 0): Promise<TradeResponse[]> {
    return this.request<TradeResponse[]>(
      `/portfolios/${id}/trades?limit=${limit}&offset=${offset}`
    );
  }

  // ── Paper Trade Proposals ─────────────────────────────────────
  listProposals(portfolioId?: string, status?: string): Promise<ProposalResponse[]> {
    const params = new URLSearchParams();
    if (portfolioId) params.set('portfolio_id', portfolioId);
    if (status) params.set('status', status);
    const qs = params.toString();
    return this.request<ProposalResponse[]>(`/proposals/${qs ? `?${qs}` : ''}`);
  }

  createProposal(
    portfolioId: string,
    payload: ProposalCreate,
    idempotencyKey?: string
  ): Promise<ProposalResponse> {
    const key = idempotencyKey || createIdempotencyKey();
    return this.request<ProposalResponse>(
      `/proposals/?portfolio_id=${encodeURIComponent(portfolioId)}`,
      {
        method: 'POST',
        headers: { 'Idempotency-Key': key },
        body: JSON.stringify(payload),
      }
    );
  }

  approveProposal(id: string, idempotencyKey?: string): Promise<ProposalApprovalResponse> {
    const key = idempotencyKey || createIdempotencyKey();
    return this.request<ProposalApprovalResponse>(`/proposals/${id}/approve`, {
      method: 'POST',
      headers: { 'Idempotency-Key': key },
    });
  }

  rejectProposal(id: string, reason: string): Promise<{ status: string; proposal_id: string; reason: string }> {
    return this.request(`/proposals/${id}/reject`, {
      method: 'POST',
      body: JSON.stringify({ reason }),
    });
  }

  // ── Risk Intelligence ─────────────────────────────────────────
  getPortfolioRisk(portfolioId: string): Promise<RiskReport> {
    return this.request<RiskReport>(`/risk/portfolio/${portfolioId}`);
  }

  runStressTest(niftyDropPct: number, portfolioId?: string): Promise<StressTestResponse> {
    return this.request<StressTestResponse>('/risk/stress-test', {
      method: 'POST',
      body: JSON.stringify({
        nifty_drop_pct: niftyDropPct,
        ...(portfolioId ? { portfolio_id: portfolioId } : {}),
      }),
    });
  }

  // ── Research Assistant ────────────────────────────────────────
  askAssistant(query: string): Promise<AssistantResponse> {
    return this.request<AssistantResponse>('/assistant/query', {
      method: 'POST',
      body: JSON.stringify({ query }),
    });
  }
}

export const api = new ApiClient();
