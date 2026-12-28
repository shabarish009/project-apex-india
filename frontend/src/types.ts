export interface Holding {
  symbol: string;
  pod: string;
  qty: number;
  avg_price: number;
  ltp: number;
  value_inr: number;
  pnl_inr: number;
  pnl_pct: number;
  holding_days: number;
  suspended?: boolean;
}

export interface TaxScheduleRow {
  fy: string;
  stcg_rate: number;
  ltcg_rate: number;
  ltcg_exemption_inr: number;
  gross_stcg_inr: number;
  gross_ltcg_inr: number;
  gross_slab_inr: number;
  taxable_stcg_inr: number;
  taxable_ltcg_inr: number;
  tax_stcg_111a_inr: number;
  tax_ltcg_112a_inr: number;
  tax_slab_inr: number;
  total_tax_inr: number;
  cf_stcl_eoy_inr: number;
  cf_ltcl_eoy_inr: number;
}

export interface WeeklyRegime {
  label: string;
  eq_frac: number;
  gold_frac: number;
  nifty_above_200dma: boolean;
  ex_top30_breadth_pct: number;
  gold_uptrend: boolean;
}

export interface TrackValuation {
  track_id: string;
  nav_inr: number;
  starting_capital_inr: number;
  total_pnl_inr: number;
  total_return_pct: number;
  free_cash_inr: number;
  unsettled_cash_inr: number;
  blocked_mtf_margin_inr: number;
  core_invested_inr: number;
  unrealised_pnl_inr: number;
  pod3_overnight_notional_inr: number;
  pod3_unrealised_pnl_inr: number;
  combined_leverage: number;
  total_charges_inr: number;
  total_dp_inr: number;
  total_mtf_interest_inr: number;
  total_tax_accrued_inr: number;
  total_tax_paid_inr?: number;
  tax_schedule: TaxScheduleRow[];
  holdings: Holding[];
  last_rebalance_date: string | null;
  regime: WeeklyRegime | null;
  pod4_gold_active: boolean;
}

export interface BlotterEntry {
  timestamp_utc: string;
  trade_date: string;
  track: string;
  side: string;
  symbol: string;
  pod: string;
  qty: number;
  fill_price_inr: number;
  gross_inr: number;
  charges_inr: number;
  dp_inr: number;
  realised_pnl_inr: number;
  prev_hash: string;
  entry_hash: string;
  git_commit_sha?: string;
}

export interface NavPoint {
  date: string;
  timestamp_utc?: string;
  cycle_mode?: string;
  nifty50_close: number;
  nifty50_ret_pct: number;
  dynamic_2d_nav_inr?: number;
  dynamic_2d_ret_pct?: number;
  v4_nav_inr?: number;
  v4_ret_pct?: number;
  v3_nav_inr?: number;
  v3_ret_pct?: number;
  ltcg15_nav_inr?: number;
  ltcg15_ret_pct?: number;
  v5a_nav_inr?: number;
  v5a_ret_pct?: number;
  passive_nav_inr?: number;
  passive_ret_pct?: number;
}

export interface OperationalEvent {
  timestamp_utc: string;
  severity: string;
  event_type: string;
  mode: string;
  details: Record<string, unknown>;
}

export interface ApiState {
  mode: string;
  auth_enabled: boolean;
  kite: {
    connected: boolean;
    nifty50_ltp?: number;
    reason?: string;
    login_url?: string;
    updated_utc?: string;
  };
  login_url: string;
  last_bhavcopy_date: string | null;
  forward_test_start_date?: string;
  active_strategies?: string[];
  execution_telemetry?: {
    v5a_fill_count: number;
    v5a_gross_volume_inr: number;
    v5a_charges_inr: number;
    v5a_dp_inr: number;
    effective_friction_bps: number;
  };
  tracks: {
    V4_4POD?: TrackValuation;
    V3_FROZEN?: TrackValuation;
    APEX_LTCG_15?: TrackValuation;
    V5A_CORE?: TrackValuation;
    PASSIVE_80_20?: TrackValuation;
  };
  blotter: BlotterEntry[];
  nav_history: NavPoint[];
  events: OperationalEvent[];
  dual_demat_summary?: {
    total_nav_inr: number;
    total_pnl_inr: number;
    total_return_pct: number;
    capital_in_transit_inr: number;
    radar_net_profit_inr: number;
    active_deals_count: number;
  } | null;
}

export type TrackKey = 'APEX_LTCG_15' | 'V5A_CORE' | 'PASSIVE_80_20';
export type ChartTrackKey = 'DYNAMIC_2D' | TrackKey;
export type ViewKey = 'overview' | 'positions' | 'blotter' | 'tax' | 'system';
