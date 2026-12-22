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

import pandas as pd

STCG_RATE_111A = 0.20
LTCG_RATE_112A = 0.125
LTCG_ANNUAL_EXEMPTION_INR = 125_000.0
DEFAULT_CESS_RATE = 0.04
DEFAULT_NON_EQUITY_SLAB_RATE = 0.30
CARRY_FORWARD_MAX_FY = 8


def indian_fy(dt: pd.Timestamp) -> str:
    """Return Indian Financial Year label e.g. 'FY2025-26' for 2025-04-01 .. 2026-03-31."""
    ts = pd.Timestamp(dt)
    start_yr = ts.year if ts.month >= 4 else ts.year - 1
    return f"FY{start_yr}-{(start_yr + 1) % 100:02d}"


@dataclass
class TaxLot:
    symbol: str
    buy_date: pd.Timestamp
    qty: float
    buy_price: float
    is_equity_stt: bool = True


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
    bucket: str  # "STCG_111A", "LTCG_112A", "SLAB_NON_EQUITY"


@dataclass
class IndiaFIFOTaxLedger:
    cess_rate: float = DEFAULT_CESS_RATE
    surcharge_rate: float = 0.0
    non_equity_slab_rate: float = DEFAULT_NON_EQUITY_SLAB_RATE
    lots: dict[str, deque[TaxLot]] = field(default_factory=dict)
    realised_events: list[RealisedGainEvent] = field(default_factory=list)

    def record_buy(
        self,
        symbol: str,
        date: pd.Timestamp,
        qty: float,
        price: float,
        is_equity_stt: bool = True,
    ) -> None:
        if qty <= 0.0:
            return
        self.lots.setdefault(symbol, deque()).append(
            TaxLot(
                symbol=symbol,
                buy_date=pd.Timestamp(date).normalize(),
                qty=float(qty),
                buy_price=float(price),
                is_equity_stt=is_equity_stt,
            )
        )

    def record_sell(
        self,
        symbol: str,
        date: pd.Timestamp,
        qty: float,
        price: float,
    ) -> list[RealisedGainEvent]:
        if qty <= 0.0:
            return []
        sell_dt = pd.Timestamp(date).normalize()
        q = self.lots.setdefault(symbol, deque())
        rem = float(qty)
        events: list[RealisedGainEvent] = []
        while rem > 1e-9 and q:
            lot = q[0]
            take = min(rem, lot.qty)
            h_days = int((sell_dt - lot.buy_date).days)
            pnl = take * (float(price) - lot.buy_price)
            if not lot.is_equity_stt:
                bucket = "SLAB_NON_EQUITY"
            elif h_days > 365:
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

        for fy_idx, fy in enumerate(fys):
            # Expire losses older than 8 FYs
            while cf_stcl and (fy_idx - int(cf_stcl[0][0])) > CARRY_FORWARD_MAX_FY:
                cf_stcl.popleft()
            while cf_ltcl and (fy_idx - int(cf_ltcl[0][0])) > CARRY_FORWARD_MAX_FY:
                cf_ltcl.popleft()

            sub = df[df["fy"] == fy]
            gross_st = float(sub.loc[sub["bucket"] == "STCG_111A", "realised_pnl_inr"].sum())
            gross_lt = float(sub.loc[sub["bucket"] == "LTCG_112A", "realised_pnl_inr"].sum())
            gross_slab = float(sub.loc[sub["bucket"] == "SLAB_NON_EQUITY", "realised_pnl_inr"].sum())

            net_st = gross_st
            net_lt = gross_lt

            # 1. Intra-year setoff: current-year STCL can offset current-year LTCG
            if net_st < 0.0 and net_lt > 0.0:
                offset = min(-net_st, net_lt)
                net_st += offset
                net_lt -= offset

            # 2. Apply brought-forward STCL against net_st first, then net_lt
            if net_st > 0.0:
                while cf_stcl and net_st > 0.0:
                    use = min(net_st, cf_stcl[0][1])
                    net_st -= use
                    cf_stcl[0][1] -= use
                    if cf_stcl[0][1] <= 1e-6:
                        cf_stcl.popleft()
            if net_lt > 0.0:
                while cf_stcl and net_lt > 0.0:
                    use = min(net_lt, cf_stcl[0][1])
                    net_lt -= use
                    cf_stcl[0][1] -= use
                    if cf_stcl[0][1] <= 1e-6:
                        cf_stcl.popleft()

            # 3. Apply brought-forward LTCL strictly against net_lt
            if net_lt > 0.0:
                while cf_ltcl and net_lt > 0.0:
                    use = min(net_lt, cf_ltcl[0][1])
                    net_lt -= use
                    cf_ltcl[0][1] -= use
                    if cf_ltcl[0][1] <= 1e-6:
                        cf_ltcl.popleft()

            # 4. Carry forward any remaining negative STCL / LTCL
            if net_st < 0.0:
                cf_stcl.append([float(fy_idx), -net_st])
            if net_lt < 0.0:
                cf_ltcl.append([float(fy_idx), -net_lt])

            taxable_st = max(0.0, net_st)
            taxable_lt = max(0.0, net_lt - LTCG_ANNUAL_EXEMPTION_INR)
            taxable_slab = max(0.0, gross_slab)

            tax_st = taxable_st * STCG_RATE_111A * mult
            tax_lt = taxable_lt * LTCG_RATE_112A * mult
            tax_slab = taxable_slab * self.non_equity_slab_rate * mult
            total_tax = tax_st + tax_lt + tax_slab

            schedule.append(
                {
                    "fy": fy,
                    "gross_stcg_inr": round(gross_st, 2),
                    "gross_ltcg_inr": round(gross_lt, 2),
                    "gross_slab_inr": round(gross_slab, 2),
                    "taxable_stcg_inr": round(taxable_st, 2),
                    "taxable_ltcg_inr": round(taxable_lt, 2),
                    "tax_stcg_111a_inr": round(tax_st, 2),
                    "tax_ltcg_112a_inr": round(tax_lt, 2),
                    "tax_slab_inr": round(tax_slab, 2),
                    "total_tax_inr": round(total_tax, 2),
                    "cf_stcl_eoy_inr": round(sum(x[1] for x in cf_stcl), 2),
                    "cf_ltcl_eoy_inr": round(sum(x[1] for x in cf_ltcl), 2),
                }
            )
        return schedule
