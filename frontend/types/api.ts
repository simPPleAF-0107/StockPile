/**
 * StockPile — Frontend TypeScript Contracts
 * Strictly aligned with FastAPI Pydantic v2 schemas in `backend/app/api/schemas.py`
 * and `backend/app/engines/contracts.py`.
 */

export interface TokenResponse {
  access_token: string;
  refresh_token: string;
  token_type: string;
}

export interface UserResponse {
  id: string;
  email: string;
  is_active: boolean;
  created_at: string;
}

export interface MarketIndexSummary {
  name: string;
  close: number;
  change: number;
  change_pct: number;
  date: string;
}

export interface MarketCalendarStatus {
  status: string;
  reason?: string;
  next_open?: string;
  opens_at?: string;
  closes_at?: string;
}

export interface MarketOverview {
  nifty_50: MarketIndexSummary | null;
  sensex: MarketIndexSummary | null;
  market_status: MarketCalendarStatus;
  regime: string | null;
  source: string;
  is_official_feed: boolean | null;
  retrieved_at: string | null;
  warnings: string[];
  timestamp: string;
}

export interface PriceBar {
  date: string;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
  adjusted_close?: number | null;
}

export interface InstrumentHistoryResponse {
  symbol: string;
  exchange: string;
  source: string;
  is_official_feed: boolean | null;
  retrieved_at: string | null;
  disclaimer?: string;
  count: number;
  data: PriceBar[];
}

export interface InstrumentSearchItem {
  instrument_id: number;
  symbol: string;
  exchange: string;
  segment: string;
  isin: string;
  company_name: string;
  sector: string | null;
  market_cap_category: string | null;
}

export interface ScoreBreakdown {
  fundamental_score: number | null;
  technical_score: number | null;
  ml_score: number | null;
  sentiment_score: number | null;
  quality_score: number | null;
  composite_score: number | null;
}

export interface AnalysisResult {
  symbol: string;
  component: string;
  score: number | null;
  signals: Array<Record<string, unknown>>;
  evidence: Array<Record<string, unknown>>;
  warnings: string[];
  data_timestamp: string | null;
  data_coverage: number;
  confidence: number | null;
  methodology_version: string;
  insufficient_evidence: boolean;
  missing_fields: string[];
  decision: string | null;
  provenance: Record<string, unknown>;
  metrics: Record<string, unknown>;
}

export interface AnalysisResponse {
  instrument_id: number | null;
  symbol: string;
  exchange: string;
  analysis_date: string;
  current_price: number | null;
  scores: ScoreBreakdown;
  decision: string;
  trend: string | null;
  momentum: string | null;
  volatility_regime: string | null;
  technical_indicators: Record<string, unknown>;
  fundamental_metrics: Record<string, unknown>;
  evidence: Array<Record<string, unknown> | string>;
  vetoes: string[];
  warnings: string[];
  missing_fields: string[];
  data_coverage: number;
  insufficient_evidence: boolean;
  risk_warnings: string[];
  data_quality: Record<string, unknown>;
  prediction: Record<string, unknown> | null;
  persisted: boolean;
  source: string;
  methodology_version: string;
  canonical: AnalysisResult | null;
  components: Record<string, AnalysisResult>;
}

export interface TechnicalAnalysisResponse {
  symbol: string;
  exchange: string;
  component: string;
  score: number | null;
  score_breakdown: Record<string, unknown>;
  indicators: Record<string, unknown>;
  trend: string | null;
  momentum: string | null;
  volatility_regime: string | null;
  signals: Array<Record<string, unknown>>;
  evidence: Array<Record<string, unknown>>;
  warnings: string[];
  missing_fields: string[];
  data_coverage: number;
  insufficient_evidence: boolean;
  data_timestamp: string | null;
  data_quality: Record<string, unknown>;
  methodology_version: string;
  canonical: AnalysisResult | null;
  source: string;
}

export interface FundamentalAnalysisResponse {
  symbol: string;
  exchange: string;
  component: string;
  score: number | null;
  breakdown: Record<string, unknown>;
  piotroski_score: number;
  piotroski_f_score: number;
  altman_z: number | null;
  metrics: Record<string, unknown>;
  signals: Array<Record<string, unknown>>;
  evidence: Array<Record<string, unknown>>;
  warnings: string[];
  missing_metrics: string[];
  missing_fields: string[];
  data_coverage: number;
  insufficient_evidence: boolean;
  data_timestamp: string | null;
  data_quality: Record<string, unknown>;
  methodology_version: string;
  canonical: AnalysisResult | null;
  source: string;
}

export interface InstrumentSummary {
  id: number;
  isin: string;
  company_name: string;
  sector: string | null;
  industry: string | null;
  market_cap_category: string | null;
}

export interface ScannerRequest {
  exchange?: string | null;
  sectors?: string[];
  market_cap?: string | null;
  min_composite_score?: number;
  min_fundamental_score?: number;
  min_technical_score?: number;
  rsi_min?: number | null;
  rsi_max?: number | null;
  trend?: string | null;
  volume_filter?: string | null;
  sort_by?: string;
  limit?: number;
  offset?: number;
}

export interface ScannerResult {
  instrument: InstrumentSummary;
  symbol: string | null;
  exchange?: string | null;
  scores: ScoreBreakdown;
  decision: string;
  trend: string | null;
  rsi: number | null;
  relative_volume: number | null;
  analysis_date: string | null;
  data_coverage: number;
  insufficient_evidence: boolean;
}

export interface ScannerResponse {
  status: string;
  source: string;
  total: number;
  filters_applied: Record<string, unknown>;
  results: ScannerResult[];
  note?: string;
}

export interface PortfolioCreate {
  name: string;
  initial_capital: number;
}

export interface PortfolioResponse {
  id: string;
  name: string;
  initial_capital: number;
  cash_balance: number;
  realized_pnl: number;
  trading_mode: string;
  created_at: string;
  total_value: number | null;
  total_return_pct: number | null;
}

export interface HoldingResponse {
  instrument_id: number;
  symbol: string | null;
  company_name: string | null;
  quantity: number;
  average_price: number;
  cost_basis: number | null;
  current_price: number | null;
  current_value: number | null;
  unrealized_pnl: number | null;
  unrealized_pnl_pct: number | null;
  allocation_pct: number | null;
}

export interface PaperOrderResponse {
  id: number;
  portfolio_id: string;
  proposal_id: string;
  side: string;
  quantity: number;
  order_price: number;
  fill_price: number | null;
  fill_quantity: number | null;
  status: string;
  charges: Record<string, number> | null;
  idempotency_key: string | null;
  created_at: string;
  filled_at: string | null;
}

export interface TradeResponse {
  id: number;
  order_id: number;
  quantity: number;
  fill_price: number;
  brokerage: number;
  stt: number;
  exchange_charges: number;
  sebi_fee: number;
  gst: number;
  stamp_duty: number;
  total_charges: number;
  net_amount: number;
  realized_pnl: number | null;
  created_at: string;
}

export interface ProposalCreate {
  instrument_id: number;
  side: 'BUY' | 'SELL';
  quantity: number;
  entry_price: number;
  stop_loss?: number | null;
  target_price?: number | null;
  strategy_name?: string;
}

export interface ProposalResponse {
  id: string;
  portfolio_id: string;
  instrument_id: number;
  symbol: string | null;
  side: 'BUY' | 'SELL' | string;
  quantity: number;
  entry_price: number;
  stop_loss: number | null;
  target_price: number | null;
  composite_score: number | null;
  rationale: Record<string, unknown> | null;
  idempotency_key: string | null;
  status: 'PENDING' | 'APPROVED' | 'REJECTED' | 'EXPIRED' | 'EXECUTED' | string;
  expires_at: string | null;
  created_at: string;
}

export interface ProposalApprovalResponse {
  status: string;
  proposal_id: string;
  portfolio_id: string;
  idempotent_replay: boolean;
  order: Record<string, unknown>;
  trade: Record<string, unknown>;
  portfolio: Record<string, unknown>;
  holding: Record<string, unknown> | null;
}

export interface RiskReport {
  portfolio_value: number;
  cash: number;
  invested: number;
  portfolio_volatility: number | null;
  var_95: number | null;
  var_99: number | null;
  cvar_95: number | null;
  max_drawdown: number;
  current_drawdown: number;
  sharpe_ratio: number | null;
  sortino_ratio: number | null;
  beta_vs_nifty: number | null;
  sector_exposure: Record<string, number>;
  concentration: Record<string, number>;
  cash_yield_assumed: number | null;
  data_coverage: number;
  insufficient_evidence: boolean;
  risk_warnings: string[];
}

export interface StressTestResponse {
  portfolio_id?: string;
  scenario: string;
  portfolio_value?: number;
  cash?: number;
  invested?: number;
  beta_used?: number | null;
  estimated_impact_inr: number | null;
  estimated_impact_pct: number | null;
  stressed_portfolio_value?: number;
  insufficient_evidence: boolean;
  warnings: string[];
}

export interface AssistantResponse {
  answer: string;
  sources: string[];
  confidence: string;
}
