const API_BASE = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000/api/v1';

class ApiClient {
  private token: string | null = null;

  setToken(token: string) {
    this.token = token;
  }

  private async request(path: string, options: RequestInit = {}) {
    const headers: Record<string, string> = {
      'Content-Type': 'application/json',
      ...((options.headers as Record<string, string>) || {}),
    };

    if (this.token) {
      headers['Authorization'] = `Bearer ${this.token}`;
    }

    const res = await fetch(`${API_BASE}${path}`, { ...options, headers });

    if (!res.ok) {
      const error = await res.json().catch(() => ({ detail: res.statusText }));
      throw new Error(error.detail || 'API request failed');
    }

    return res.json();
  }

  // Auth
  register(email: string, password: string) {
    return this.request('/auth/register', {
      method: 'POST',
      body: JSON.stringify({ email, password }),
    });
  }

  login(email: string, password: string) {
    return this.request('/auth/login', {
      method: 'POST',
      body: JSON.stringify({ email, password }),
    });
  }

  getMe() {
    return this.request('/auth/me');
  }

  // Market
  getMarketOverview() {
    return this.request('/market/overview');
  }

  getInstrumentHistory(symbol: string, exchange = 'NSE') {
    return this.request(`/market/instruments/${symbol}/history?exchange=${exchange}`);
  }

  // Analysis
  getFullAnalysis(symbol: string, exchange = 'NSE') {
    return this.request(`/analysis/${symbol}?exchange=${exchange}`);
  }

  getTechnicalAnalysis(symbol: string, exchange = 'NSE') {
    return this.request(`/analysis/${symbol}/technical?exchange=${exchange}`);
  }

  getFundamentalAnalysis(symbol: string, exchange = 'NSE') {
    return this.request(`/analysis/${symbol}/fundamental?exchange=${exchange}`);
  }

  // Portfolio
  listPortfolios() {
    return this.request('/portfolios/');
  }

  createPortfolio(name: string, initialCapital: number) {
    return this.request('/portfolios/', {
      method: 'POST',
      body: JSON.stringify({ name, initial_capital: initialCapital }),
    });
  }

  getPortfolio(id: string) {
    return this.request(`/portfolios/${id}`);
  }

  getHoldings(id: string) {
    return this.request(`/portfolios/${id}/holdings`);
  }

  // Risk
  getPortfolioRisk(portfolioId: string) {
    return this.request(`/risk/portfolio/${portfolioId}`);
  }

  // Proposals
  listProposals(portfolioId?: string, status?: string) {
    const params = new URLSearchParams();
    if (portfolioId) params.set('portfolio_id', portfolioId);
    if (status) params.set('status', status);
    return this.request(`/proposals/?${params}`);
  }

  approveProposal(id: string) {
    return this.request(`/proposals/${id}/approve`, { method: 'POST' });
  }

  rejectProposal(id: string, reason: string) {
    return this.request(`/proposals/${id}/reject`, {
      method: 'POST',
      body: JSON.stringify({ reason }),
    });
  }

  // Scanner
  runScanner(filters: Record<string, any>) {
    return this.request('/scanner/run', {
      method: 'POST',
      body: JSON.stringify(filters),
    });
  }

  // Assistant
  askAssistant(query: string) {
    return this.request('/assistant/query', {
      method: 'POST',
      body: JSON.stringify({ query }),
    });
  }
}

export const api = new ApiClient();
