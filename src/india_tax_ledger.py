"""
Project APEX-India — Exact Path-Dependent Indian Equity Tax Ledger (FIFO, Section 111A & 112A).

Models Resident Indian equity & equity-ETF taxation post-Union Budget 2024 (effective FY 2024-25+):
  - FIFO lot-level matching per symbol.
  - Holding period <= 365 days -> Short-Term Capital Gain/Loss (STCG / STCL), Section 111A: 20.0% + cess.
  - Holding period >  365 days -> Long-Term Capital Gain/Loss (LTCG / LTCL), Section 112A: 12.5% above
    ₹1,25,000 annual exemption per Indian Financial Year (April 1 – March 31) + cess.
  - Intra-year setoff rules (Income Tax Act Sections 70–74):
      * STCL offsets both STCG and LTCG (applied to higher-tax STCG first, then LTCG).
      * LTCL offsets ONLY LTCG.
      * Unabsorbed STCL / LTCL carried forward up to 8 Indian Financial Years.
  - Default cess = 4% Health & Education Cess (20% * 1.04 = 20.8% effective STCG; 12.5% * 1.04 = 13.0% LTCG).
  - Non-equity ETFs (GOLDBEES) can be tagged `is_equity_stt=False` (slab rate, default 30% + cess).

Designed to run BOTH:
  1. Concurrently alongside prospective shadow ledger fills (logging exact tax lots without blocking shadow).
  2. On historical trade logs to compute exact path-dependent after-tax compounding.
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from typing import Any
import warnings

import pandas as pd

STCG_RATE_111A = 0.20
LTCG_RATE_112A = 0.125
LTCG_ANNUAL_EXEMPTION_INR = 125_000.0
DEFAULT_CESS_RATE = 0.04
DEFAULT_NON_EQUITY_SLAB_RATE = 0.30
CARRY_FORWARD_MAX_FY = 8

BUDGET_2024_CUTOFF = pd.Timestamp("2024-07-23")
FINANCE_ACT_2018_CUTOFF = pd.Timestamp("2018-04-01")
FINANCE_ACT_2023_CUTOFF = pd.Timestamp("2023-04-01")


def historical_equity_tax_params(sell_dt: pd.Timestamp) -> tuple[float, float, float, float]:
    """
    Exact Indian statutory equity tax parameters by transfer date:
      Returns (stcg_111a_rate, ltcg_112a_rate, ltcg_exemption_inr, cess_rate).
    """
    ts = pd.Timestamp(sell_dt).normalize()
    cess = 0.03 if ts < FINANCE_ACT_2018_CUTOFF else 0.04
    if ts < FINANCE_ACT_2018_CUTOFF:
        return (0.15, 0.00, 0.0, cess)
    if ts < BUDGET_2024_CUTOFF:
        return (0.15, 0.10, 100_000.0, cess)
    return (0.20, 0.125, 125_000.0, cess)


def classify_gold_etf_bucket(sell_dt: pd.Timestamp, holding_days: int) -> tuple[str, float]:
    """
    Exact Indian Gold ETF (non-equity listed ETF) tax regime by transfer date:
      - Pre-2023-04-01 : > 1095d -> LTCG 20% (unindexed conservative); <= 1095d -> Slab (30%)
      - 2023-04-01 .. 2024-07-22 (Sec 50AA): all gains -> Slab (30%)
      - 2024-07-23+ (Budget 2024 listed Gold ETF): > 365d -> LTCG 12.5%; <= 365d -> Slab (30%)
    """
    ts = pd.Timestamp(sell_dt).normalize()
    if ts < FINANCE_ACT_2023_CUTOFF:
        return ("GOLD_LTCG_20", 0.20) if holding_days > 1095 else ("SLAB_NON_EQUITY", DEFAULT_NON_EQUITY_SLAB_RATE)
    if ts < BUDGET_2024_CUTOFF:
        return ("SLAB_NON_EQUITY", DEFAULT_NON_EQUITY_SLAB_RATE)
    return ("GOLD_LTCG_125", 0.125) if holding_days > 365 else ("SLAB_NON_EQUITY", DEFAULT_NON_EQUITY_SLAB_RATE)


def indian_fy(dt: pd.Timestamp) -> str:
    """Return Indian Financial Year label e.g. 'FY2025-26' for 2025-04-01 .. 2026-03-31."""
    ts = pd.Timestamp(dt)
    start_yr = ts.year if ts.month >= 4 else ts.year - 1
    return f"FY{start_yr}-{(start_yr + 1) % 100:02d}"


VALID_TAX_ASSET_CLASSES = frozenset({"EQUITY_STT", "GOLD_ETF", "SPECIFIED_DEBT_MF_50AA"})


def infer_tax_asset_class(symbol: str, is_equity_stt: bool = True) -> str:
    """
    Deterministic tax asset class inference:
      - EQUITY_STT              : STT-paid NSE equities & equity ETFs (Sec 111A / 112A)
      - GOLD_ETF                : Domestic Gold ETFs like GOLDBEES, GOLDCASE, GOLDSHARE, SETFGOLD
      - SPECIFIED_DEBT_MF_50AA  : Liquid/TREPS/debt/international ETFs (Sec 50AA slab)
    """
    if is_equity_stt:
        return "EQUITY_STT"
    sym_u = str(symbol or "").strip().upper()
    if sym_u in {"GOLDBEES", "GOLDCASE", "GOLDSHARE", "SETFGOLD", "HDFCGOLD", "ICICIGOLD"} or "GOLD" in sym_u:
        return "GOLD_ETF"
    return "SPECIFIED_DEBT_MF_50AA"


@dataclass
class TaxLot:
    symbol: str
    buy_date: pd.Timestamp
    qty: float
    buy_price: float
    is_equity_stt: bool = True
    tax_asset_class: str = "EQUITY_STT"  # "EQUITY_STT", "GOLD_ETF", "SPECIFIED_DEBT_MF_50AA"


@dataclass
class RealisedGainEvent:
    fy: str
    symbol: str
    buy_date: str
    sell_date: str
    holding_days: int
    qty: float
    buy_price: float
    sell_price: float
    realised_pnl_inr: float
    bucket: str  # "STCG_111A", "LTCG_112A", "SLAB_NON_EQUITY", "GOLD_LTCG_20", "GOLD_LTCG_125"


@dataclass
class IndiaFIFOTaxLedger:
    cess_rate: float = DEFAULT_CESS_RATE
    surcharge_rate: float = 0.0
    non_equity_slab_rate: float = DEFAULT_NON_EQUITY_SLAB_RATE
    use_historical_rates: bool = True
    lots: dict[str, deque[TaxLot]] = field(default_factory=dict)
    realised_events: list[RealisedGainEvent] = field(default_factory=list)

    def record_buy(
        self,
        symbol: str,
        date: pd.Timestamp,
        qty: float,
        price: float,
        is_equity_stt: bool = True,
        tax_asset_class: str | None = None,
    ) -> None:
        if qty <= 0.0:
            return
        if tax_asset_class is not None:
            if tax_asset_class not in VALID_TAX_ASSET_CLASSES:
                raise ValueError(
                    f"Unknown tax_asset_class={tax_asset_class!r}; expected one of {sorted(VALID_TAX_ASSET_CLASSES)}"
                )
            ac = tax_asset_class
        else:
            ac = infer_tax_asset_class(symbol, is_equity_stt=is_equity_stt)
        self.lots.setdefault(symbol, deque()).append(
            TaxLot(
                symbol=symbol,
                buy_date=pd.Timestamp(date).normalize(),
                qty=float(qty),
                buy_price=float(price),
                is_equity_stt=(ac == "EQUITY_STT"),
                tax_asset_class=ac,
            )
        )

    def record_sell(
        self,
        symbol: str,
        date: pd.Timestamp,
        qty: float,
        price: float,
        strict_lots: bool = False,
    ) -> list[RealisedGainEvent]:
        if qty <= 0.0:
            return []
        sell_dt = pd.Timestamp(date).normalize()
        q = self.lots.setdefault(symbol, deque())
        rem = float(qty)
        if strict_lots:
            avail = sum(lot.qty for lot in q)
            if rem > avail + 1e-6:
                raise ValueError(
                    f"Unmatched FIFO sell quantity for {symbol} on {sell_dt.date()}: "
                    f"requested={rem:.6f}, available={avail:.6f}"
                )
        events: list[RealisedGainEvent] = []
        while rem > 1e-9 and q:
            lot = q[0]
            take = min(rem, lot.qty)
            h_days = int((sell_dt - lot.buy_date).days)
            if h_days < 0:
                raise ValueError(
                    f"Invalid FIFO sell date for {symbol}: sell_date={sell_dt.date()} precedes buy_date={lot.buy_date.date()}"
                )
            is_ltcg_12m = bool(sell_dt > (lot.buy_date + pd.DateOffset(months=12)))
            pnl = take * (float(price) - lot.buy_price)
            ac = getattr(lot, "tax_asset_class", None) or infer_tax_asset_class(symbol, is_equity_stt=lot.is_equity_stt)
            if ac == "SPECIFIED_DEBT_MF_50AA":
                # Section 50AA (Liquid/Debt ETFs acquired on/after 1 Apr 2023): always slab-rate deemed STCG
                bucket = "SLAB_NON_EQUITY"
            elif ac == "GOLD_ETF":
                if self.use_historical_rates:
                    bucket, _ = classify_gold_etf_bucket(sell_dt, h_days)
                else:
                    bucket = "GOLD_LTCG_125" if is_ltcg_12m else "SLAB_NON_EQUITY"
            elif is_ltcg_12m:
                bucket = "LTCG_112A"
            else:
                bucket = "STCG_111A"
            ev = RealisedGainEvent(
                fy=indian_fy(sell_dt),
                symbol=symbol,
                buy_date=str(lot.buy_date.date()),
                sell_date=str(sell_dt.date()),
                holding_days=h_days,
                qty=round(take, 6),
                buy_price=round(lot.buy_price, 4),
                sell_price=round(float(price), 4),
                realised_pnl_inr=round(pnl, 2),
                bucket=bucket,
            )
            self.realised_events.append(ev)
            events.append(ev)
            lot.qty -= take
            rem -= take
            if lot.qty <= 1e-9:
                q.popleft()
        if rem > 1e-6:
            msg = f"Unmatched FIFO sell quantity for {symbol} on {sell_dt.date()}: remaining={rem:.6f}"
            if strict_lots:
                raise ValueError(msg)
            warnings.warn(msg, RuntimeWarning)
        return events

    def compute_fy_tax_schedule(self) -> list[dict[str, Any]]:
        """
        Compute exact path-dependent annual tax liability per Indian Financial Year with
        intra-year setoff and 8-year STCL/LTCL carry-forward.
        """
        if not self.realised_events:
            return []

        df = pd.DataFrame([e.__dict__ for e in self.realised_events])
        fys = sorted(df["fy"].unique())

        # Carry-forward queues: list of [origin_fy_index, amount_positive_loss]
        cf_stcl: deque[list[float]] = deque()
        cf_ltcl: deque[list[float]] = deque()
        mult = (1.0 + self.surcharge_rate) * (1.0 + self.cess_rate)
        schedule: list[dict[str, Any]] = []

        for fy in fys:
            fy_start_yr = int(fy[2:6])
            # Expire losses older than 8 calendar Indian Financial Years (Income Tax Act Sec 74)
            while cf_stcl and (fy_start_yr - int(cf_stcl[0][0])) > CARRY_FORWARD_MAX_FY:
                cf_stcl.popleft()
            while cf_ltcl and (fy_start_yr - int(cf_ltcl[0][0])) > CARRY_FORWARD_MAX_FY:
                cf_ltcl.popleft()

            sub = df[df["fy"] == fy].copy()
            sub["sell_ts"] = pd.to_datetime(sub["sell_date"])

            # Determine applicable statutory rates for this FY (handling FY2024-25 split at 2024-07-23!)
            if self.use_historical_rates:
                fy_start_yr = int(fy[2:6])
                fy_end_ts = pd.Timestamp(f"{fy_start_yr + 1}-03-31")
                st_rate_def, lt_rate_def, lt_exemp, cess_fy = historical_equity_tax_params(fy_end_ts)
                mult_fy = (1.0 + self.surcharge_rate) * (1.0 + cess_fy)
            else:
                st_rate_def, lt_rate_def, lt_exemp = STCG_RATE_111A, LTCG_RATE_112A, LTCG_ANNUAL_EXEMPTION_INR
                mult_fy = mult

            gross_st = float(sub.loc[sub["bucket"] == "STCG_111A", "realised_pnl_inr"].sum())
            gross_lt = float(sub.loc[sub["bucket"] == "LTCG_112A", "realised_pnl_inr"].sum())
            gross_slab = float(sub.loc[sub["bucket"] == "SLAB_NON_EQUITY", "realised_pnl_inr"].sum())
            gross_gold_lt20 = float(sub.loc[sub["bucket"] == "GOLD_LTCG_20", "realised_pnl_inr"].sum())
            gross_gold_lt125 = float(sub.loc[sub["bucket"] == "GOLD_LTCG_125", "realised_pnl_inr"].sum())

            # Weighted STCG rate if FY2024-25 spans pre- and post-2024-07-23 transfers
            st_sub = sub[sub["bucket"] == "STCG_111A"]
            if self.use_historical_rates and not st_sub.empty and fy == "FY2024-25":
                pre_st = float(st_sub.loc[st_sub["sell_ts"] < BUDGET_2024_CUTOFF, "realised_pnl_inr"].sum())
                post_st = float(st_sub.loc[st_sub["sell_ts"] >= BUDGET_2024_CUTOFF, "realised_pnl_inr"].sum())
                tot_pos = max(0.0, pre_st) + max(0.0, post_st)
                st_rate_eff = (
                    (max(0.0, pre_st) * 0.15 + max(0.0, post_st) * 0.20) / tot_pos
                    if tot_pos > 1e-6
                    else st_rate_def
                )
            else:
                st_rate_eff = st_rate_def

            net_st = gross_st
            net_lt = gross_lt
            net_slab = gross_slab
            net_gold_lt20 = gross_gold_lt20
            net_gold_lt125 = gross_gold_lt125

            # 1a. Intra-year STCL consolidation: negative slab/deemed-STCG (Sec 50AA / <12m Gold)
            # and negative STCG_111A are both short-term capital losses under Sec 70(2) and can
            # offset ANY short-term or long-term capital gain (apply to highest-tax bucket first).
            stcl_pool = 0.0
            if net_st < 0.0:
                stcl_pool += -net_st
                net_st = 0.0
            if net_slab < 0.0:
                stcl_pool += -net_slab
                net_slab = 0.0

            # 1b. Intra-year LTCL consolidation: negative Gold LTCG and negative LTCG_112A are both
            # long-term capital losses under Sec 70(3) and can offset ANY long-term capital gain.
            ltcl_pool = 0.0
            if net_lt < 0.0:
                ltcl_pool += -net_lt
                net_lt = 0.0
            if net_gold_lt20 < 0.0:
                ltcl_pool += -net_gold_lt20
                net_gold_lt20 = 0.0
            if net_gold_lt125 < 0.0:
                ltcl_pool += -net_gold_lt125
                net_gold_lt125 = 0.0

            # Apply current-year STCL pool to highest-tax buckets first:
            # SLAB (30%) -> GOLD_LTCG_20 (20%) -> STCG_111A (15/20%) -> GOLD_LTCG_125 (12.5%) -> LTCG_112A (10/12.5%)
            if stcl_pool > 0.0 and net_slab > 0.0:
                use = min(stcl_pool, net_slab)
                net_slab -= use
                stcl_pool -= use
            if stcl_pool > 0.0 and net_gold_lt20 > 0.0:
                use = min(stcl_pool, net_gold_lt20)
                net_gold_lt20 -= use
                stcl_pool -= use
            if stcl_pool > 0.0 and net_st > 0.0:
                use = min(stcl_pool, net_st)
                net_st -= use
                stcl_pool -= use
            if stcl_pool > 0.0 and net_gold_lt125 > 0.0:
                use = min(stcl_pool, net_gold_lt125)
                net_gold_lt125 -= use
                stcl_pool -= use
            if stcl_pool > 0.0 and net_lt > 0.0:
                use = min(stcl_pool, net_lt)
                net_lt -= use
                stcl_pool -= use

            # Apply current-year LTCL pool strictly to long-term buckets (highest-tax first)
            if ltcl_pool > 0.0 and net_gold_lt20 > 0.0:
                use = min(ltcl_pool, net_gold_lt20)
                net_gold_lt20 -= use
                ltcl_pool -= use
            if ltcl_pool > 0.0 and net_gold_lt125 > 0.0:
                use = min(ltcl_pool, net_gold_lt125)
                net_gold_lt125 -= use
                ltcl_pool -= use
            if ltcl_pool > 0.0 and net_lt > 0.0:
                use = min(ltcl_pool, net_lt)
                net_lt -= use
                ltcl_pool -= use

            # 2. Apply brought-forward STCL against remaining gains (highest-tax bucket first)
            def _consume_cf(queue: deque[list[float]], gain: float) -> float:
                while queue and gain > 0.0:
                    u = min(gain, queue[0][1])
                    gain -= u
                    queue[0][1] -= u
                    if queue[0][1] <= 1e-6:
                        queue.popleft()
                return gain

            net_slab = _consume_cf(cf_stcl, net_slab)
            net_gold_lt20 = _consume_cf(cf_stcl, net_gold_lt20)
            net_st = _consume_cf(cf_stcl, net_st)
            net_gold_lt125 = _consume_cf(cf_stcl, net_gold_lt125)
            net_lt = _consume_cf(cf_stcl, net_lt)

            # 3. Apply brought-forward LTCL strictly against remaining long-term gains (highest-tax first)
            net_gold_lt20 = _consume_cf(cf_ltcl, net_gold_lt20)
            net_gold_lt125 = _consume_cf(cf_ltcl, net_gold_lt125)
            net_lt = _consume_cf(cf_ltcl, net_lt)

            # 4. Carry forward any remaining unabsorbed STCL / LTCL keyed by calendar FY start year
            if stcl_pool > 1e-6:
                cf_stcl.append([float(fy_start_yr), stcl_pool])
            if ltcl_pool > 1e-6:
                cf_ltcl.append([float(fy_start_yr), ltcl_pool])

            taxable_st = max(0.0, net_st)
            taxable_slab = max(0.0, net_slab)

            # Exact FY2024-25 intra-year LTCG split around 23 July 2024 (10% pre-23-Jul vs 12.5% post-23-Jul)
            lt_sub = sub[sub["bucket"] == "LTCG_112A"]
            if self.use_historical_rates and fy == "FY2024-25" and net_lt > 0.0 and not lt_sub.empty:
                pre_lt_g = max(0.0, float(lt_sub.loc[lt_sub["sell_ts"] < BUDGET_2024_CUTOFF, "realised_pnl_inr"].sum()))
                post_lt_g = max(0.0, float(lt_sub.loc[lt_sub["sell_ts"] >= BUDGET_2024_CUTOFF, "realised_pnl_inr"].sum()))
                # Scale pre/post proportionally to net_lt after any loss setoff
                tot_g = pre_lt_g + post_lt_g
                if tot_g > 1e-6:
                    pre_net = net_lt * (pre_lt_g / tot_g)
                    post_net = net_lt * (post_lt_g / tot_g)
                else:
                    pre_net, post_net = 0.0, net_lt
                # If ALL FY2024-25 LTCG occurred strictly pre-23-Jul, cap exemption at ₹1,00,000; else ₹1,25,000
                exemp_eff = 100_000.0 if post_net <= 1e-6 else 125_000.0
                # Apply exemption to pre_net first (chronological), remainder to post_net
                ex_pre = min(pre_net, exemp_eff)
                rem_ex = max(0.0, exemp_eff - ex_pre)
                ex_post = min(post_net, rem_ex)
                taxable_pre_lt = max(0.0, pre_net - ex_pre)
                taxable_post_lt = max(0.0, post_net - ex_post)
                taxable_lt = taxable_pre_lt + taxable_post_lt
                tax_lt = (taxable_pre_lt * 0.10 + taxable_post_lt * 0.125) * mult_fy
                lt_exemp = exemp_eff
                lt_rate_eff = (
                    (tax_lt / (taxable_lt * mult_fy))
                    if taxable_lt > 1e-6
                    else (0.10 if post_net <= 1e-6 else 0.125)
                )
            else:
                taxable_lt = max(0.0, net_lt - lt_exemp) if lt_rate_def > 0.0 else 0.0
                tax_lt = taxable_lt * lt_rate_def * mult_fy
                lt_rate_eff = lt_rate_def

            tax_st = taxable_st * st_rate_eff * mult_fy
            tax_slab = taxable_slab * self.non_equity_slab_rate * mult_fy
            tax_gold_lt = (
                max(0.0, net_gold_lt20) * 0.20 + max(0.0, net_gold_lt125) * 0.125
            ) * mult_fy
            total_tax = tax_st + tax_lt + tax_slab + tax_gold_lt

            schedule.append(
                {
                    "fy": fy,
                    "stcg_rate": round(st_rate_eff, 4),
                    "ltcg_rate": round(lt_rate_eff, 4),
                    "ltcg_exemption_inr": round(lt_exemp, 2),
                    "gross_stcg_inr": round(gross_st, 2),
                    "gross_ltcg_inr": round(gross_lt, 2),
                    "gross_slab_inr": round(gross_slab + gross_gold_lt20 + gross_gold_lt125, 2),
                    "taxable_stcg_inr": round(taxable_st, 2),
                    "taxable_ltcg_inr": round(taxable_lt, 2),
                    "tax_stcg_111a_inr": round(tax_st, 2),
                    "tax_ltcg_112a_inr": round(tax_lt, 2),
                    "tax_slab_inr": round(tax_slab + tax_gold_lt, 2),
                    "total_tax_inr": round(total_tax, 2),
                    "cf_stcl_eoy_inr": round(sum(x[1] for x in cf_stcl), 2),
                    "cf_ltcl_eoy_inr": round(sum(x[1] for x in cf_ltcl), 2),
                }
            )
        return schedule
