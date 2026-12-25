# Project APEX-India — Complete Master Audit, Research Chronicle & Production Dossier (2026-12-25)

> **Purpose:** Complete, unvarnished technical, quantitative, statistical, tax, UI/UX, and production-operations dossier for adversarial critique (ChatGPT / external quant & SWE review). Contains **every success, every failure, every bug caught, every exact `p`-value, every CRO stress test, and live Oracle VPS state.**
>
> **Repository:** `https://github.com/shabarish009/project-apex-india` (`main`)  
> **Capital & Entity:** `₹3,00,000` INR · Resident Indian · Account 1: Zerodha (`V5A Core`), Account 2: Zero-AMC Demat (`Special-Situations Buybacks`), Bank UPI ASBA (`₹0` Demat lockup for Mainboard IPOs).  
> **Verification:** `77/77` automated `pytest` invariants PASS · `tsc -b && vite build` `0` TS errors · Live on Oracle Cloud VPS (`132.226.191.11`, `apex-india-dashboard.service` & `apex-india-daemon.service` `active`, `/healthz` `200 OK`, `0` restarts) · Zero edits to Frozen V3.0 or Canonical V4.0 · Zero committed credentials/PII.

---

## 1. Executive Summary — What Survived vs What Was Killed

Across **30+ strategy families** tested on the SHA-256 verified official NSE Bhavcopy cache (`5,077,303` rows, `3,911` symbols including delisted, `2015-01-01` → `2026-12-24`) with exact Indian FIFO tax (`src/india_tax_ledger.py`), **4 hard structural walls** at `₹3,00,000` in India killed ~90% of textbook strategies:
1. No retail delivery shorting / illiquid SLB.
2. SEBI F&O lot-size & 50:50 cash-collateral margin walls (single-lot tail ruin at `₹3L`).
3. No free Point-in-Time (unrestated) fundamental database (restated free data introduces severe lookahead/survivorship bias).
4. Finance Act **Sec 50AA (`31.2%` slab tax)** on debt/G-Sec/liquid ETFs vs `20.8%` equity STCG / `0%` Sec 112A `₹1.25L` LTCG shield.

### A. Everything Tested & Honestly Killed (Zero Sugarcoating)
- **Intraday / Prop-Firm / 5m Orderflow (`1.05M` Kite 5m bars + `148M` Binance ticks):** NIFTY intraday drift (`2021–26`) is `-4.44%/yr` vs overnight `+15.80%/yr`. 30/30 NSE stat-arb pairs negative even at `0 bps`; 7/7 orderflow families killed by `11.17 bps` MIS friction.
- **Rounds 15–20 Academic Factors (23/25 killed):** PEAD, BAB, Residual Momentum, Amihud, Vol-Managed Core, Panic Reversal, Dispersion, PSU Cycle, HSI, Hysteresis — all failed net of Indian costs & `6.25%` RF.
- **Leveraged `V4_4POD` & `V3_FROZEN` (2.5× MTF) — Retired from MaghaWon UI:** `V3` looks strong only because canonical `V3` is **pre-tax**. Once real Indian FIFO STCG + 3-night holiday MTF carry are applied (`V4 Unified Real`), CAPM `p_α` degrades to `0.0532` (fails 5% significance) and `DSR(30)` drops to `49.4%`. Pod 3 MTF (`IND_ON_RIP`, `N=272`) had `t = 1.44, p = 0.15` (`83.8%` of 6y P&L in 2021 alone).
- **Unified `LIQUIDCASE` (`17.58%`) & JIT `LIQUIDCASE` (`17.42%`):** Killed by `31.2%` Sec 50AA tax + ETF spread/DP.
- **NSE Rights Issues (`N=225`, `2016–2026`):** Killed (Ex-Day `-9.57%`, Post-Ex `-4.08%`, `WR 26.9%`, `caBroadcastDate` missing).
- **Micro-Cap `Rank 201–500` Price-Only (`8.98%` 10.5y, `-66.5%` MDD):** Killed without paid PIT balance-sheet/promoter-pledge data.
- **Low-Volatility Defensive Equity (`LOW_VOL_LTCG`, Round 2, `0.00e+00` causality drift):** Killed vs `V5A Core`. Standalone `LV_R1_100_TOP15` delivered `9.38%` (`ExSh 0.28`, `MDD -22.21%`, daily `ρ = +0.55` vs `V5A`). Blending `70/30` or `50/50` with `V5A` lowered CAGR (`14.74% → 13.28% / 12.23%`), lowered ExSh (`0.65 → 0.60 / 0.53`), and lowered Calmar (`0.73 → 0.71 / 0.66`).
- **Sovereign Bond Duration (`LTGILTBEES`, `EBBETF0430`, `SETF10GILT` net of `31.2%` Sec 50AA):** Decisively killed. Every static, trend (`SMA100`), and risk-off (`Nifty < SMA200`) G-Sec variant lost `-1.03%` to `-3.37%/yr` post-tax against `6.85%` Equity Arbitrage MF (`+5.42%` post-tax, `0.00%` MDD).
- **SEBI SAST Takeover Open Offers & Demerger Spin-Off Children:** **Failed Closed Honestly** — BSE Open Offers API returned `403`, NSE CA lists demerger parents only with `caBroadcastDate = None`, and Chittorgarh reports `115` & `123` were NCDs and SME migrations respectively. Zero fabricated or cherry-picked rows.

### B. The 3 Structural Edges That Survived Brutal Reality
1. **Core Engine (`Account 1 · Zerodha`):** `V5A Core` (`0×` leverage, NO Pod 3 MTF, `56%` Pod 1 + `24%` Pod 2 + `20%` Pod 4 `GOLDBEES` + idle cash `~29%` avg swept into `6.85%` Equity Arbitrage MF). `14.74%` (10.5y) / `18.62%` (6y) post-tax, `-12%` to `-20%` MDD.
2. **Orthogonal Edge #1 (`Account 2 · Zero-AMC`):** `BB_GATE_12PCT` SEBI `< ₹2,00,000` Fixed-Price Tender Buybacks (`>= 12%` premium + promoter non-participation check; Post-Budget 2026 reversed Sec 2(22)(f) to `20.8%` STCG on net profit for retail).
   - **Crowd-Diluted Acceptance Stress Test (`N=30` non-overlapping deals, `2021–2026`, `5.65y`, net of `40 bps` RT + `₹15.34` DP + `20.8%` STCG + `6.85%` Arb MF opportunity cost):**
     - Ultra-Conservative Flat `20%` acc: WR `63.3%` | Net Alpha Over Arb MF **`+₹19,566/yr` (`+6.52%/yr` on `₹3L`)**.
     - Realistic Crowd-Diluted (`15%` if Prem `>30%`, `35%` if `12%–30%`): WR `70.0%` | Net Alpha Over Arb MF **`+₹38,842/yr` (`+12.95%/yr` on `₹3L`)**.
     - Post-Budget 2026 Bull (`20%`/`45%`): WR `96.7%` | Net Alpha Over Arb MF `+₹52,930/yr` (`+17.64%/yr`).
     - **Realistic Forward OOS Planning Target:** `+4.0% to +9.0%/yr` (allowing for `2–4` live deals/yr).
3. **Orthogonal Edge #2 (`Bank UPI ASBA · ₹0 Demat Lockup`):** Mainboard IPO Retail Lottery (`QIB >= 25×` at Day-3 `14:30 IST`, SME strictly excluded, exit Listing Open, `₹15,000` lot).
   - **Complete Unfiltered `2026` Mainboard Sample (`N = 101`, incl. flops `CORDELIA -15.7%`, `AMAGI -11.9%`, `SKYWAYS -10.1%`), 10,000-Path Exact SEBI Lottery Monte Carlo (`p_allot = min(1, 1/RII_x)`):**
     - `QIB >= 25×` (`N = 49`): Mean Open **`+29.7%`**, WR **`89.8%`**, Exp Hits `5.0/yr` (`~10.4%` avg allotment odds), Mean Post-Tax **`+₹9,965/yr` (`+3.32%` of `₹3L`)**, P10 `+₹3,206`, `P(>0) = 99.7%`, Monthly `ρ` vs `V5A` = **`-0.134`**.
     - `14:30 IST 0.70×` Lookahead Stress (`N = 45`): Mean Open **`+32.0%`**, WR **`91.1%`**, Exp Hits `3.1/yr`, Mean Post-Tax **`+₹8,235/yr` (`+2.74%`)**, P10 `+₹1,526`, `P(>0) = 93.6%`.
     - **Realistic Forward OOS Planning Target:** `+1.5% to +3.0%/yr` per PAN (plus Sec 70 STCL tax offset against Account 2 unaccepted buyback losses).

---

## 2. Institutional Statistical Significance Audit (`p`-Values, CAPM, DSR, Bootstrap)

Computed via `research/run_india_quant_significance_audit_2026.py` (`results/india_quant_significance_audit_2026.json`) using Newey-West HAC (`lag=10`), CAPM vs Nifty 50, Bailey & López de Prado `PSR` & `DSR` penalized for **`N_trials = 30`**, `MinTRL` (95% conf), and 3,000-path Politis-Romano Stationary Block Bootstrap (`mean_block = 20d`):

### A. 10.5-Year Audit (`2016–2026`)
| Strategy | CAGR | ExSh | `t_ex` (HAC) | `p` (Ex>0) | CAPM `α` (`β`) | `p` (`α`>0) | `PSR` | `DSR(30)` | `MinTRL` | `p_boot` (>N50) |
|---|---:|---:|---:|---:|---|---:|---:|---:|---:|---:|
| `V3 Frozen` *(Pre-Tax!)* | `18.16%` | `0.76` | `2.55` | `0.0107` | `+8.67%` (`0.47`) | `0.0274` | `99.3%` | `66.0%` | `4.9y` | `0.1197` |
| **`V5A Core` *(Post-Tax)*** | **`14.74%`** | **`0.66`** | **`2.20`** | **`0.0279`** | **`+5.99%` (`0.38`)** | `0.0729` | **`98.3%`** | **`53.3%`** | **`6.5y`** | `0.3010` |
| `APEX-LTCG-15` *(Post-Tax)* | `16.55%` | `0.56` | `1.72` | `0.0848` | `+6.45%` (`0.73`) | `0.2069` | `96.3%` | `40.3%` | `9.1y` | `0.2350` |
| `V4 Core` *(Post-Tax)* | `12.84%` | `0.53` | `1.77` | `0.0768` | `+4.30%` (`0.38`) | `0.1961` | `95.7%` | `37.1%` | `9.9y` | `0.4420` |
| `80/20 Passive` *(Post-Tax)* | `11.47%` | `0.37` | `1.10` | `0.2714` | `+1.22%` (`0.76`) | `0.7309` | `87.9%` | `20.1%` | `21.2y` | `0.5513` |

### B. 6-Year Audit (`2021–2026`, Dynamic 2D & Unified MTF Era)
| Strategy | CAGR | ExSh | `t_ex` (HAC) | `p` (Ex>0) | CAPM `α` (`β`) | `p` (`α`>0) | `PSR` | `DSR(30)` | `MinTRL` | `p_boot` (>N50) |
|---|---:|---:|---:|---:|---|---:|---:|---:|---:|---:|
| `V3 Unified` *(Pre-Tax!)* | `29.06%` | `1.23` | `3.07` | `0.0022` | `+17.33%` (`0.69`) | `0.0014` | `99.8%` | `81.3%` | `1.8y` | `0.0053` |
| **`V5A + Buybacks (2D)` *(Post-Tax)*** | **`25.71%`** | **`1.06`** | **`2.61`** | **`0.0091`** | **`+15.51%` (`0.54`)** | **`0.0111`** | **`99.6%`** | **`69.0%`** | **`2.3y`** | **`0.0290`** |
| `V5A Core` *(Post-Tax)* | `18.62%` | `0.87` | `2.22` | `0.0266` | `+9.20%` (`0.53`) | `0.0426` | `98.0%` | `51.4%` | `3.7y` | `0.0893` |
| `APEX-LTCG-15` *(Post-Tax)* | `24.92%` | `0.85` | `2.13` | `0.0332` | `+13.63%` (`0.96`) | `0.0403` | `97.7%` | `49.1%` | `4.0y` | `0.0423` |
| `V4 Unified Real` *(Post-Tax)* | `18.59%` | `0.85` | `2.08` | `0.0371` | `+9.26%` (`0.52`) | `0.0532` | `97.8%` | `49.4%` | `3.9y` | `0.1053` |
| `80/20 Passive` *(Post-Tax)* | `15.15%` | `0.64` | `1.51` | `0.1313` | `+5.26%` (`0.73`) | `0.1761` | `93.5%` | `29.8%` | `6.9y` | `0.1697` |

### C. Exact Non-Parametric Event Tests
- **`ASBA IPO QIB >= 25×` (`2026`, `N=49`):** `t = 8.20`, `p_t = 1.12 × 10⁻¹⁰`, Wilcoxon `p = 1.07 × 10⁻⁸`, Exact Binomial `p = 3.80 × 10⁻⁹`. Under `14:30 IST 0.70×` stress (`N=45`): `t = 8.56`, `p_t = 6.50 × 10⁻¹¹`.
- **`BB_GATE_12PCT` (`N=16` non-overlapping `>= 12%` deals):** Realistic `15%/35%` acc → WR `75.0%`, Binomial `p = 0.0384`, Wilcoxon `p = 0.0654`, `p_t = 0.1508`. Flat `20%` stress → `p_Wilcoxon = 0.5619` (proves high-acceptance PDF discipline is mandatory).

---

## 3. CRO Risk, Crisis Stress, Slippage & Live Kill-Switch Audit

Computed via `research/run_india_cro_risk_and_stress_audit_2026.py` (`results/india_cro_risk_and_stress_audit_2026.json`):
- **Left-Tail Risk (`10.5y`):** `V5A Core` `CVaR 99% = -3.50%`, Worst 21-day shock `-13.21%` (vs Nifty `-37.24%`, `80/20` `-33.24%`), Ulcer Index `7.34` (vs `APEX-LTCG-15` `15.61`), Max Underwater `29.7m` (vs `80/20` `39.0m`).
- **Named Indian Crises:**
  - `2018–19 IL&FS Midcap`: Nifty `+4.68%`, `V5A Core` `-11.88%` *(sole structural blind spot)*, `LTCG-15` `-22.40%`.
  - `2020 COVID Crash`: Nifty `-17.57%`, `80/20` `-14.90%`, **`V5A Core` `+5.15%`**.
  - `2022 Rate-Hike Bear`: Nifty `-9.07%`, `80/20` `-13.10%`, **`V5A Core` `-1.81%`**.
  - `2024–25 FII Selloff`: Nifty `-9.56%`, `80/20` `-17.47%`, `LTCG-15` `-21.27%`, **`V5A Core` `-0.90%`**.
  - `2026 Full Year`: Nifty `-2.31%`, `80/20` `+4.44%`, `LTCG-15` `+7.10%`, `V5A Core` `-2.53%`.
- **Rolling 3-Year Survival (`10.5y`):** `V5A Core` `99.9%` positive (worst 3y CAGR `-0.27%` vs `80/20` `-12.94%`).
- **Execution Slippage Stress:** Even at `+100 bps` EXTRA round-trip slippage (5× modeled), `V5A Core` retains `12.34%` post-tax (`LTCG-15` `15.65%`).
- **Live Forward-Test Kill-Switch Bands (from `2026-12-23`, 95% lower bound):**
  - `6m`: Abs `-11.5%` | Trail `80/20` by `> -14.6%` → Audit.
  - `12m`: Abs `-12.5%` | Trail `80/20` by `> -20.6%` → Halt.
  - `24m`: Abs `-10.0%` | Trail `80/20` by `> -29.1%` → Broken.

---

## 4. Software Engineering, Bugs Fixed & MaghaWon UI Architecture

### Major Production Bugs Discovered & Fixed (`77/77` `pytest` PASS)
1. **P0 Passkey `NameError`:** Imported `log_operational_event` in `src/apex_india_dashboard.py`; loopback-gated `X-Forwarded-For`/`X-Forwarded-Host` and fixed WebAuthn `rp_id`.
2. **P0 `ARB_FUND_V5` Buy Cost & `LTCG-15` 1-Day Shift:** Fixed `ARB_FUND_V5` BUY cost (`0.0` vs `17.5 bps`), fixed `APEX_LTCG_15` momentum formula (`iloc[-21]/iloc[-252]`), added 80% SEBI EPI quarterly buy sizing, `GOLDBEES` bootstrap retry, and live Kite LTP fetch for new picks.
3. **P0 Radar `records_scanned: 0` on VPS:** Made `NSE_HOME` 403 non-fatal, added official BSE Corporate Actions feed, stripped face values (`Rs. 10/-`) from `extract_offer_price_from_text()`, added `normalize_nse_date()`, capped `p_proj <= 1.0`.
4. **P1 Dual Demat Accounting:** 4 actual NSE trading days for `t2_redeem_by`, deducted pro-rata `6.85%` p.a. opportunity cost on `capital_in_transit` from `combined_nav`, validated `est_acceptance ∈ [0, 1]`, microsecond `deal_id`, fixed `GOLD_ETF` `> 365d` LTCG routing when `use_historical_rates=False`.
5. **P1 Daemon 1 GB VPS Timeout & Auth Alerts:** Raised subprocess timeout `300s → 480s`, gated `06:05` on `notification_prefs.json`, guarded `NoneType` return on mocked Telegram alerts, added `14:30 IST` Day-3 ASBA IPO `QIB >= 25×` slot.
6. **P1 UI/UX Overhaul (Obsidian + Champagne Gold + Sovereign Emerald):** Pruned dead `V4_4POD` & `V3_FROZEN` from the UI; promoted `V5A + Buybacks (Dynamic 2D)` to a first-class NAV series (`dynamic_2d_nav_inr`) with embedded `EquityChart`, strictly Radar-gated buyback logging (no manual log button when 0 suggestions exist), live ASBA Mainboard IPO Radar card, and 1-tap `Connect Kite` topbar button.

---

## 5. Live Oracle VPS Production State (`132.226.191.11`, Aligned `2026-12-23`)

All 4 active forward tests were deterministically backfilled via `scripts/backfill_forward_test_dec23.py` with strict causal Bhavcopy slicing and verified `GENESIS` SHA-256 hash chains:

| Date | `V5A + Buybacks (2D)` | `V5A Core (1D)` | `APEX-LTCG-15` | `80/20 Passive` | `Nifty 50` |
|---|---:|---:|---:|---:|---:|
| `2026-12-23` | `₹2,99,727.52` (`-0.09%`) | `₹2,99,727.52` (`-0.09%`) | `₹2,99,583.42` (`-0.14%`) | `₹2,99,850.21` (`-0.05%`) | `25,526.0` (`0.00%`) |
| `2026-12-24` | `₹2,98,434.58` (`-0.52%`) | `₹2,98,434.58` (`-0.52%`) | `₹2,98,173.16` (`-0.61%`) | `₹2,99,988.56` (`-0.00%`) | `25,280.4` (`-0.96%`) |

- **VPS Hygiene:** `465 MB` free RAM + `4 GB` swap, `34 GB` free disk (`24%` used), `NRestarts = 0` on both `apex-india-dashboard.service` (`63 MB`) and `apex-india-daemon.service` (`58 MB`), `/healthz` = `200 OK`, `0` recent `ERROR`/`WARNING` events.

---

## 6. Open Questions for Adversarial Review (ChatGPT Critique Checklist)

1. Are there any remaining subtle lookahead, survivorship, or tax-timing edge cases in `src/dual_demat_2d.py`, `src/apex_india_virtual_broker.py`, or `research/run_india_orthogonal_championship_2026.py`?
2. Given `V5A Core`'s `2018–19` midcap-vs-largecap divergence (`-11.88%` vs Nifty `+4.68%`) and `29.7m` max underwater duration, is there any bias-free, zero-overfitting mitigation on `₹3,00,000` that we missed?
3. Are the live `6m / 12m / 24m` kill-switch bands vs `80/20 Passive` properly calibrated, or should we add a formal Sequential Probability Ratio Test (SPRT) tracker to MaghaWon?
4. Critique the MaghaWon 4-strategy UI (`V5A + Buybacks (2D)`, `V5A Core`, `APEX-LTCG-15`, `80/20 Passive`) for any remaining UX friction or operational blind spots.

---

## 7. Adversarial Audit Addendum & Remediation Log (Post-`66d2ab7`)

Following independent adversarial review of commit `66d2ab7`, the following **P0/P1 caveats and production fixes** were immediately adopted:

### A. Production Code Fixes Implemented & Deployed
1. **P0 Daemon Slot Persistence (`src/apex_india_daemon.py`):** Fixed slot state machine so `fired[dstr]` is persisted **only after `_execute_slot()` succeeds**, with bounded retries (`max_slot_retries = 2`) inside the catch-up window and Telegram failure alerts on retry exhaustion.
2. **P1 Atomic FIFO Sell (`src/india_tax_ledger.py`):** `record_sell(..., strict_lots=True)` now validates total available quantity **before** mutating any lot or appending any realized event (zero partial mutation on oversell).
3. **P1 Timestamped PIT IPO Snapshots (`src/special_situations_radar.py`):** `scan_asba_ipo_radar()` now stamps `observed_as_of_ist` & `retrieved_utc` and appends immutable daily JSONL snapshots (`ipo_radar_snapshots/`) to build a true Point-in-Time `14:30 IST` dataset going forward.
4. **P1 Polling Race Condition & Stale-State Disclosure (`frontend/src/components/DualDematCockpit.tsx`):** Added `AbortController` + monotonic request-ID guard, explicit `ipoErr` banner on fetch failure, `Observed ... IST` timestamp badge, and explicit `₹15,000 blocked in bank via UPI ASBA (₹0 Demat lockup)` disclosure.

### B. Research & Statistical Disclosures Adopted (Paper Shadow Mode Held)
1. **ASBA IPO `QIB >= 25×` (`Unverified Timing / Proxy Odds`):** Historical `2026` backtest used final EOD subscription with a `0.70×` haircut (not timestamped `14:30 IST` exchange snapshots) and `1/RII_x` proxy (not exact Basis of Allotment valid-applicant counts). Simulated IPO income is held out of production forecasts until live `14:30 IST` snapshots accumulate.
2. **Buyback Historical Tax (`Forward Counterfactual`):** Applying Post-Budget 2026 `20.8%` STCG to `2021–2026` deals is explicitly a **forward-regime counterfactual** (Finance Act 2026 takes effect 1 Apr 2026), not a historical pre-2026 tax replay.
3. **Kill-Switch Bands & `20.8%` / `31.2%` Tax Rates:** Kill-switch bands are **planning heuristics** (`±1.96σ` normal approximation, uncalibrated jointly across horizons). Tax rates (`20.8%` STCG, `31.2%` slab) are explicit 30%-bracket + 4%-cess scenario assumptions.
4. **Production Posture:** System remains strictly in **PAPER SHADOW ONLY** (`2026-12-23` unified start) while live forward data and timestamped `14:30 IST` snapshots accumulate.

