# Project APEX-India — Independent Institutional Adversarial Quant Audit (2026-12-24)

> **Audited Commit:** `3ffed237a9354058c045fbc8cef7d809605260da` (`main`) · **Venue & Budget:** `₹3,00,000` INR · Resident Indian · Zerodha India (NSE Cash CNC + MTF)  
> **Verification Status:** `54/54` pytest PASS independently verified · `0.00e+00` full-input causality perturbation drift verified across `r_cc`, `raw_c`, `nifty`, and `k5m` · Zero edits to Frozen V3.0 or Canonical V4.0 baselines · Zero committed credentials/PII.

---

## 1. Executive Bombshell: Shortlist Inversion (Apples-to-Oranges Horizon Error)

The prior handover compared **10.5-year `V4 Core` (`12.79%`)** against **6-year `V4 Unified` (`18.22%`)** and concluded Pod 3 MTF drove most of V4's alpha. Evaluated **apples-to-apples on the exact same 6-year window (`2021–2026`)** with daily weight drift on the lossless cache:

| Portfolio (`2021–2026`, `₹3,00,000` Start) | Lev | Pre CAGR | Pre ExSh | Pre MDD | **Post CAGR** | **Post ExSh** | **Post MDD** | Total Tax | Block-Bootstrap vs V4 Unified |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **`6y V5A Core (0× Pod 3, Arb MF 6.85%)`** | **`0×`** | **23.74%** | **1.19** | **-11.85%** | **19.30%** | **0.91** | **-12.79%** | ₹1,32,357 | **BEATS V4 Unified (`P = 81.0%`)** |
| **`6y V5D Core (0× Pod 3, LIQUIDCASE)`** | **`0×`** | 23.05% | 1.15 | -11.88% | **18.37%** *(~18.1% w/ DP)* | **0.85** | **-13.26%** | ₹1,35,072 | **Ties/Beats V4 Unified (`P = 59.6%`)** |
| `6y V4 Unified (+Pod 3 MTF, 0% sweep)` | `2.5×` | 23.28% | 1.14 | -14.47% | **18.22%** *(17.75% real ISIN)* | 0.82 | -14.56% | ₹1,46,151 | Baseline |
| `6y V4 Core (0× Pod 3, 0% sweep)` | `0×` | 21.49% | 1.05 | -11.95% | **17.44%** | 0.79 | -14.32% | ₹1,16,387 | `P(Unified > Core) = 64.8%` |
| `6y V3 Unified (+Pod 3 MTF, 0% RF)` | `2.5×` | 24.76% | 1.07 | -16.47% | **19.50%** | 0.79 | -17.20% | ₹1,61,639 | Higher vol (`16.04%`), deeper MDD |

**Root Cause:** Under live-verified Zerodha MTF costs at `₹3L`, Pod 3 only adds **`+0.78%/yr` Post-Tax** (`17.44% → 18.22%`) while forcing `0%` idle cash and **forfeiting `~+1.86%/yr` Post-Tax** of zero-leverage `V5A` Arbitrage MF carry — a **net `-1.08%/yr` opportunity-cost drag + `1.77%` deeper MDD**.

---

## 2. Concrete Code, Settlement, Tax & Execution Bugs Found (Unfixed in `3ffed23`)

1. **CRITICAL — Permanent Stranded-Cash Key Typo (`src/apex_india_virtual_broker.py:866-868`):** `exit_pod3_overnight()` writes `track["unsettled_cash_date"] = exit_date`, whereas `settle_pending_cash()` (`lines 546-560`) checks `track.get("unsettled_settlement_date")`. Positive Pod 3 profits remain stranded in `unsettled_cash_inr` permanently until an unrelated CNC sell overwrites `unsettled_settlement_date`.
2. **HIGH — Daily Micro-Rebalancing & DP Churn on Non-Rebalance Days (`src/apex_india_virtual_broker.py:1387,1432,1491,1503` & `src/apex_india_3l_shadow.py:421-433`):** `morning_open` and `intraday_close` run daily and recompute `iv = 1/down_vol60`, `qty = trunc(alloc/px)` for Pod 1, Pod 2, and Pod 4 every trading day, triggering ±1 share trades (`₹15.93` DP + `17.5 bps` + premature STCG) on non-rebalance days.
3. **HIGH — `09:15` vs `09:20` Margin Deadlock (`src/apex_india_daemon.py:64-65`):** `morning_open` (`09:15`) runs **before** `pod3_exit` (`09:20`). After a rip day when Pod 3 holds ~35% of NAV in `blocked_mtf_margin_inr`, `_execute_virtual_rebalance` silently truncates/skips Pod 1 buys at `09:15` because MTF margin isn't released until `09:20`.
4. **HIGH — Virtual Broker Never Debits Realized Taxes from `cash_inr` / `nav_inr` (`src/apex_india_virtual_broker.py:1151-1178`):** `total_tax_accrued_inr` is display-only; untaxed capital silently compounds at ~4–5%/yr above real INR.
5. **HIGH — Illegal Split-ISIN `GOLDBEES` FIFO Tax Cheat (`research/run_india_zerodha_reality_audit.py:241,300`):** Splitting `GOLDBEES` into `"GOLDBEES_P1"` and `"GOLDBEES_P4"` violates CBDT Circular 768 (strict FIFO per ISIN per Demat). Real single-ISIN `GOLDBEES` FIFO costs **`₹16,440` extra tax (`-0.49%/yr` Post-Tax, `18.24% → 17.75%`, MDD `-14.16% → -16.17%`)** because Pod 1 crash-shield sells consume Pod 4's oldest lots first.
6. **MEDIUM — Backtest vs Broker Contradictions & Minor Data Leaks:**
   - `run_india_zerodha_reality_audit.py` locks 100% of `mgn_used` until T+1 (`line 384`), while `apex_india_virtual_broker.py` releases `mgn_used` immediately on T+0 (`line 863`). DP charge is `₹15.34` in backtest vs `₹15.93` in virtual broker.
   - `k5m` is missing 5 `cal` dates (`2021-02-24` NSE outage + 4 Diwali Muhurat sessions); `p_c920.shift(-1)` before `.reindex(cal)` causes 4 multi-day exit jumps (`2021-11-03`, `2022-10-21`, `2024-10-31`, `2025-10-20`) while `nights` only bills 1 trading step.
   - `morning_open` executes at `09:15–09:19 IST` (widest midcap spreads, `30–60 bps`) while backtests assume `09:08` NSE Pre-Open Call Auction `raw_o`. Live deployment must use `09:00–09:07` AMO/Pre-Open limit orders.
   - `15` historical Pod 1 `NaN`-exits (BE/T2T shifts/suspensions) and `2` circuit-lock exits (`open == close`, `|r_cc| >= 4.8%`) are filled at 0% slippage via `fillna(0.0)`.

---

## 3. Deep Forensic & Statistical Autopsy of V3 / V4 / V5

### A. Pod 3 (`IND_ON_RIP`) Trade-Level Decomposition (`2021–2026`, `N = 272` MTF Legs at `₹3L`)
- **All Legs (`N = 272`):** Gross `+20.7 bps` → **Net `+5.7 bps/leg`**, SD `64.8 bps`, WR `52.9%`, **`t = +1.44 (p = 0.1486)`** (statistically insignificant).
- **Extreme Outlier & Single-Year Concentration:** `2021` alone = `+12.93%` (`83.8%` of 6y total!). `2022–2026` combined (`212` legs) = `+2.50%` (`+1.2 bps/leg`). **Top 5 legs = `86.0%` of total P&L; Top 10 = `133.8%`** (other 262 legs net `-5.21%`).
- **Weekend/Holiday MTF Interest Trap:** Weekday (`nights == 1`, `N=199`): **Net `+8.5 bps` (`t = +1.89`, `p = 0.059`)**. Weekend/Holiday (`nights >= 2`, `N=73`): **Net `-1.9 bps` (`t = -0.24`, WR `46.6%`)** — 3-night MTF interest destroys Friday/pre-holiday trades.
- **Shadow Kill-Switch Criteria (if ever run):** Minimum 40 executed legs; kill if rolling 30-leg net expectancy `< +5.0 bps/leg`, realized RT slippage `> 8 bps`, standalone Pod 3 DD hits `-4.0%` of NAV, or 12m net P&L trails Arbitrage MF carry.

### B. Deflated Sharpe Ratio (Bailey & López de Prado 2014)
Incorporating empirical skewness (`-0.65` to `-0.89`) and excess kurtosis (`+4.2` to `+5.2`):
- At `N_trials = 25–50`: **Post-Tax ExSh DSR** is only **`38.7%–49.5%`** for `V4 Unified` (`0.82` ExSh), **`36.0%–46.6%`** for `V3 Unified` (`0.79`), and **`43.0%–53.8%`** for `10.5y V5A Core` (`0.64`). On **Raw Sharpe**, `10.5y V5A Core` (`91.1%–94.7%`) is the strongest survivor.

### C. Pod 1 Parameter Cliff-Edge Ablation (`10.5y` Standalone Pre-Tax)
- **`Top-8` (`18.63%`, `0.64` ExSh)** sits on an isolated **+4.5% to +5.1%/yr knife-edge cliff** between `Top-5` (`13.50%`, `0.39`), `Top-12` (`14.17%`, `0.48`), and `Top-15` (`13.70%`, `0.46`).
- Plain **Equal Weight (`20.07%`, `0.69` ExSh)** beat `1/down_vol60` (`18.63%`, `0.64`).
- `Rank 1–100` collapsed to `11.90%` (`0.35`), while `Rank 51–150` hit `24.78%` (`0.90`) — confirming midcap size-beta × momentum is the primary driver.

### D. Pod 2 & Pod 4 Structural Reality Checks
- **Pod 2 (`JUNIORBEES [T-2, T+5]`):** Genuine in 2016–2023 (`+38.27%/yr` full 10.5y spread, `p = 0.0004`), **but decayed to statistical zero in `2024–2026`** (`+14.38%` in-window vs `+10.89%` out-of-window, spread `+3.48%/yr`, **`t = +0.16, p = 0.8726`**) while forcing 100% of gains into `20.8%` STCG.
- **Pod 4 (`GOLDBEES > SMA126`):** Over 10.5y, 32 switches kept holding periods `< 365d` (31.2% slab tax), delivering **`11.65%` Post-Tax** vs **Buy-and-Hold `GOLDBEES` `13.54%` Post-Tax** (`-1.89%/yr` tax destruction).
- **True Benchmark Audit (10.5y Post-Tax):** Zero-code Buy-and-Hold **`80% JUNIORBEES + 20% GOLDBEES`** delivered **`13.36%` Post-Tax** (`14.53%` over 6y), beating `10.5y V4 Core (0% sweep)` (`12.79%`) by `+0.57%/yr`.
- **SEBI `₹15L–₹20L+` Collateral Check:** Arbitrage MFs (`>= 65%` equity) are **Non-Cash Collateral** on NSE Clearing/Zerodha — pledging *only* `V5A` for 1 lot `NIFTY` Futures (`65` lot size ≈ `₹16.9L`, margin `~₹1.9L–₹2.5L`) violates SEBI's **50:50 Cash-Collateral Rule** and incurs ~18% DPC. Must split **50% Liquid Fund/`LIQUIDCASE`/T-Bills (Cash-Equiv) + 50% Arbitrage MF/Equities (Non-Cash)** + cash MTM buffer.

---

## 4. Pre-Registered Zero-Tuning Structural Discovery: `APEX-LTCG-15`

Exploiting India's **statutory Section 112A `₹1,25,000/yr` `0.00%`-tax LTCG shield** on a `₹3L` account — pre-registered **once** with zero parameter sweeps (`80%` Top-15 Equal-Weight Jegadeesh–Titman `12-1` Momentum on `Rank 31–200` + `20%` Passive Buy-and-Hold `GOLDBEES`, Quarterly check `4×/yr`, strict `366d` LTCG winner lock + immediate STCL loser harvest, exact `₹3L` integer shares, real single-ISIN FIFO tax):

| Variant (`₹3,00,000` Start, Exact Integer Shares) | 10.5y Post *(ExSh / MDD)* | 10.5y Tax | 6y Post *(ExSh / MDD)* | 6y Tax | Sells (`LTCG/STCL/STCG`) | Verdict |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| **`APEX-LTCG-15` (Raw 12-1, LTCG Lock)** | **`16.55%`** *(0.55 / -36.18%)* | **`₹81,384`** | **`24.92%`** *(0.84 / -34.39%)* | **`₹36,869`** | `58 / 95 / 0` (10.5y) | **SURVIVED (Primary Max-CAGR)** |
| *Control: Same WITHOUT LTCG Lock* | `15.99%` *(0.54 / -37.93%)* | `₹1,05,388` | `24.05%` *(0.82 / -32.30%)* | `₹75,916` | `21 / 101 / 77` | Proves pure LTCG tax alpha |
| *Breadth Plateau: `Top-12` / `Top-20`* | **`19.29%`** / **`16.11%`** | `₹1.07L` / `₹60k` | **`21.38%`** / **`21.71%`** | `₹28k` / `₹26k` | `0` STCG sells | **Zero cliff-edge!** |
| *Test: + Risk-Adj Mom (`12-1 / vol126`)* | `14.75%` *(0.51 / -32.44%)* | `₹51,649` | `21.37%` *(0.76 / -26.92%)* | `₹32,726` | `0` STCG sells | Lower CAGR, slightly lower MDD |
| *Test: + Quarterly `Nifty > SMA200` Bear Gate* | `10.74%` *(0.32 / -34.64%)* | `₹13,937` | `16.45%` *(0.59 / -24.29%)* | `₹11,088` | `0` STCG sells | **KILLED** (misses V-bottoms) |
| *Test: Micro-Cap `Rank 201–500` (`30 bps`)* | `8.98%` *(0.22 / -45.98%)* | `₹9,588` | `15.15%` *(0.49 / -27.18%)* | `₹20,163` | CircSkips=`7` | **KILLED** (needs fundamentals) |

---

## 5. Small-Capital Special-Situations Audit (NSE `24,591` Corporate Actions + Live 2026 Law)

1. **SEBI `< ₹2,00,000` Tender Buyback Arbitrage — RE-OPENED BY BUDGET 2026 (Effective April 1, 2026):**
   - Finance Act 2026 **reversed Section 2(22)(f)** back to **Capital Gains (`20.8%` STCG on net profit only)** for retail shareholders while imposing a **`22%–30%` additional tax on promoters** — discouraging promoter tendering and expanding retail acceptance inside the 15% Small-Shareholder Quota (`<= ₹2L` on Record Date). *(Note: Open Market buybacks reintroduced Aug 1, 2026 do NOT qualify.)*
   - **Empirical NSE Event Study (`N = 125` Buybacks):** Pre-Ex `[T-10 → T-1]` = `+2.32%` (`p=0.0004`); **Ex-Day `[T0]` = `-2.79%` (`t=-10.94`)**; **Post-Ex `[T0 → T+19]` = `-4.39%` mean / `-5.33%` median (`t=-4.99`)**.
   - **Hard Institutional Gate:** $p_{\text{BE}} = (\delta + c)/(\Delta + \delta)$. Only enter Fixed-Price Tender Buybacks with $\Delta \ge 12\%$, modeled retail acceptance $p \ge 45\%$, promoter non-participating, position capped at `₹1.80L–₹1.85L`, and immediate exit of unaccepted shares (`~+3.5%` Post-Tax in ~40d; `4–6` deals/yr = `+8%–12%/yr` uncorrelated cash-sleeve alpha).
2. **NSE Demergers (`N = 109` Matched Events):** Pre-Ex `[T-10 → T-1]` = `+4.23%` (`p=0.0001`), Post-Ex parent `[T0 → T+19]` = `-4.29%` (`WR 33.9%`). Never buy the parent on Ex-Date; real edge is **confirmed Nifty 50/100/500 index-exclusion spin-off children** during Listing Day + 3 to 10 forced passive selling.
3. **Automation Architecture:** 90% automated Python daemon polling **official NSE/BSE/NSE-Indices JSON & PDF feeds + Kite Live LTP** → Telegram Deal Card → 5-minute human PDF verification & Zerodha Console tender execution (Kite API has no programmatic buyback tender endpoint).

---

## 6. Finalized Shortlist (`results/india_adversarial_audit_final_shortlist_2026_12_24.csv`)

1. **`#1 · APEX-LTCG-15` (`0×` Lev, 4×/yr):** `16.55%` (10.5y) / `24.92%` (6y) Post-Tax · **Realistic OOS: `14.5%–18.0%`**, MDD `-30% to -38%`. *Primary Max-CAGR Core.*
2. **`#2 · V5A Core` (`0×` Lev, NO Pod 3, Arb MF):** `14.74%` (10.5y) / `19.30%` (6y) Post-Tax · **Realistic OOS: `11.5%–14.0%`**, MDD `-18% to -23%`. *Low-Drawdown Active Core.*
3. **`#3 · Special-Situations Radar` (Post-Budget 2026 Bolt-On):** `+8%–12%/yr` uncorrelated cash-sleeve overlay on `< ₹1.85L` Tender Buybacks + Index-Exclusion Demergers.
4. **Shadow Controls:** Passive `80% JUNIORBEES + 20% GOLDBEES` (`13.36%` 10.5y / `14.53%` 6y Post-Tax, zero code) & `V4 Unified (+Pod 3 MTF)` (demoted from #1 to shadow-only control).
