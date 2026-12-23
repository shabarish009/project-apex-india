# Project APEX-India — Intraday/Prop Autopsy & Version 5.0 Handover Dossier (2026-12-23)

> **Purpose:** Complete, brutally honest record of everything audited, built, failed, and won in the 2026-12-23 session—including all agent flaws and exact verified numbers—so a fresh Antigravity session can resume cleanly with zero lost context.  
> **Governance:** Zero committed credentials, API keys, or PII. Zero edits to Frozen v3.0 or Canonical v4.0.

---

## 1. Complete Post-Mortem: Why Prop Firm & Intraday Trading Failed vs. Swing/Overnight

Audited across all historical repositories (`shabarish009/trading`, `trading_bot`, `oanda-rsi-bot`), Oracle VPS (`/home/ubuntu/apex_prospective`: `prop_firm_championship`, `prop_championship`, `prometheus`), and `project-apex-india`:

1. **Negative Intraday Structural Drift (`india_round9a_kite_plumbing.csv`):** On `215,345` official Kite 5m bars (`2021–2026`), `NIFTY` Overnight Gross = **`+15.80%/yr` (`1.65` Sharpe)** vs. `NIFTY` Intraday Gross = **`-4.44%/yr` (`-0.36` Sharpe, `-28.37%` MDD)**.
2. **Prop Firm Absorbing Barriers (`Operation Prometheus`):** `PAPER_BENCHMARK_MANIFEST_V5.json` recorded **`commercial_qualification_standing: STRICTLY_ZERO_0.00_PCT`**. On NQ/MNQ futures (`H_BASELINE_27`, `4,934` trades), adding 1-bar delay + `3×` friction (`full_3x_d1`) slashed net PnL from `$88.1k → $48.3k` (PF `1.18 → 1.097`). In the 12-session blind post-freeze OOS holdout (`2026-11-20` to `12-07`), `K33_3x_D1` netted **`+$39.14`** across 38 trades with **`-$1,619.92` Max DD**.
3. **Retail Intraday Friction Kills Thin Edges (`₹3,00,000` Zerodha MIS):** On `₹1.5L/leg`, minimum realistic round-trip cost is **`11.17 bps`** (`2.67 bps` brokerage + `3.50 bps` statutory STT/exchange/stamp + `5.00 bps` slippage).

---

## 2. New Empirical Intraday Audits Run on 1,054,672 Real Kite 5m Bars (`2025–2026`, 29 Liquid NSE Stocks)

### A. Market-Neutral Intraday Stat-Arb (30 Variants: `CS_MR`, `CS_MOM`, `VWAP_MR`, `VWAP_MOM`, `SECTOR_MR`, `SECTOR_MOM`)
- **Result:** **30/30 negative**, even at `0 bps` slippage (`SECTOR_MOM@10:00` best at `-4.55%` CAGR / `-0.37` Sharpe at `0 bps`; `-15.14%` CAGR / `-1.44` Sharpe at `5 bps`).

### B. Proper Vol-Normalized Sector-Neutral Z-Score Gross Alpha Diagnostic (`15m / 30m / 60m / 120m`)
- **Result:** Real but microscopic gross alpha at `120m` (`|Z|>2.0`, `N=41,589`: **`+0.59 bps` gross mean**, `+1.61 bps` median, `51.5%` WR, `t = +2.28`). Completely un-tradable against `10–11 bps` retail MIS costs.

### C. 6-Family Institutional Intraday Order-Flow Championship (`11.17 bps` Realistic Zerodha MIS Cost)

| Alpha Family | Trades | **Gross bps/tr** | **Net bps/tr** | **Net CAGR** | **Net Sharpe** | **Max DD** | `2025` Sh | `2026` Sh | Verdict |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `F5B_GAP_CONT_WITH_TREND` | 226 | **`+13.78`** | `+2.61` | `+0.84%` | `0.13` | -20.60% | `+0.40` | `-0.18` | **KILLED** |
| `F1B_RVOL_OPEN_DRIVE` | 400 | **`+9.16`** | `-2.01` | `-2.81%` | `-0.16` | -18.13% | `-0.81` | `+0.38` | **KILLED** |
| `F2_LOWVOL_SPIKE_FADE` | 300 | **`+9.70`** | `-1.47` | `-1.32%` | `-0.18` | -7.68% | `-0.53` | `+0.18` | **KILLED** |
| `F1_RVOL_GAP_AND_GO` | 179 | `-4.14` | `-15.31` | `-7.19%` | `-0.78` | -20.14% | `-3.21` | `+0.77` | **KILLED** |
| `F5A_GAP_FADE_VS_TREND` | 480 | `-4.78` | `-15.95` | `-18.34%` | `-1.86` | -39.31% | `-3.37` | `-0.72` | **KILLED** |
| `F4_COIL_VOL_BREAK` | 747 | `+0.57` | `-10.60` | `-18.65%` | `-2.82` | -35.75% | `-2.51` | `-3.11` | **KILLED** |
| `F3_POWER_HOUR_MOC` | 717 | `+0.57` | `-10.60` | `-17.90%` | `-3.31` | -32.95% | `-3.95` | `-2.77` | **KILLED** |

**Conclusion:** Gross intraday alpha exists (`+9` to `+14 bps`), but retail Zerodha MIS friction (`11.17 bps`) consumes 80%–120% of it.

---

## 3. Victory: Version 5.0 (Zero-Overfit Equity Arbitrage Idle-Cash Sweep)

Exact 10.5-year (`2016–2026`) Unified FIFO Pre-Tax & Post-Tax Audit on `5.08M` official NSE Bhavcopy rows (`0×` Leverage Core, zero signal edits, exact `0.005%` MF stamp duty, exact FIFO `0.25%` exit load, exact unified `IndiaFIFOTaxLedger`):

| Variant (`₹3,00,000` Start, `10.5y` Core) | **Pre-Tax CAGR** | **Vol** | **Excess Sh** *(Raw Sh)* | **Max DD** | **Post-Tax CAGR** | **Post-Tax `₹3L →`** | Total Tax |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `V4_BASELINE` (`0.0%` idle cash) | 15.99% | 12.74% | 0.74 *(1.23)* | -21.60% | 12.64% | ₹10.75L | ₹2,09,224 |
| **`V5A_ARB_6.85%_15dLoad` (Invesco/Mirae)** | **18.30%** | **12.74%** | **0.89** *(1.38)* | **-17.98%** | **14.62%** | **₹12.95L** | ₹2,54,324 |
| `V5B_ARB_6.25%_15dLoad` *(Zero Yield Prem)* | 18.09% | 12.74% | 0.88 *(1.37)* | -18.32% | 14.44% | ₹12.73L | ₹2,49,905 |
| `V5C_ARB_6.85%_30dLoad` *(Harsh 30d Stress)* | 17.49% | 12.74% | 0.84 *(1.33)* | -19.28% | 13.68% | ₹11.85L | ₹2,41,470 |
| `V5D_LIQUIDCASE_6.25%_50AA` *(Slab Tax Ctrl)* | 18.15% | 12.73% | 0.88 *(1.37)* | -18.16% | 14.25% | ₹12.50L | ₹2,60,276 |

- **`V4 → V5A` Gain:** **`+2.31%/yr` Pre-Tax**, **`+1.98%/yr` Post-Tax** (`+₹2.20L` extra post-tax wealth), **`+0.15` Excess Sharpe**, **`+3.62%` shallower Max DD**, **0.00% added volatility**, zero overfitting risk.

---

## 4. Full Disclosure of Agent Flaws & Mistakes in This Session (Do Not Repeat)

1. **Rookie first stat-arb test:** Held trades blindly until `15:10 IST` every single day (`489/489`) using unnormalized returns instead of vol-normalized z-scores and short horizons (later corrected with proper gross-alpha diagnostic).
2. **Skipped user's direct question:** Rushed into coding V5 without first answering whether there is any further room for improvement (later answered honestly).
3. **Ran V5 Core before V5 Unified:** User wanted Unified (`+ Pod 3 MTF`) as well; `kite_etfs_nb_bb_5m_2021_2026.parquet` was missing on the Oracle VPS.
4. **Preventable script typos:** Hit `load_nifty50_official(cal)`, `kite_gold` long-format filter, `start_i` anchor, and `record_buy` kwarg errors across sequential VPS runs, wasting ~15 minutes. **Rule for next session:** Always inspect exact function signatures and file schemas *before* launching a 4-minute VPS job.

---

## 5. Exact Next Steps for Fresh Session

1. **Fetch `kite_etfs_nb_bb_5m_2021_2026.parquet` on Oracle VPS** via live Zerodha Kite API (`NIFTYBEES`, `BANKBEES`, `NIFTY 50`, `BANKNIFTY` 5m bars `2021–2026`) so Pod 3 runs cleanly on the VPS.
2. **Run & commit `research/run_india_canonical_4pod_v5_audit.py`** covering BOTH **10.5y V5 Core** AND **6y V5 Unified (+ Pod 3 MTF with 25% free-cash reserve)** with full YoY (`2016–2026`) CSV output and `0.00e+00` causality check.
3. **Evaluate remaining zero-overfit structural upgrades:** (a) clean non-distorted global/USD diversification once capital scales beyond ₹3L (`DIAG_5C`), and (b) live paper-shadow execution telemetry via `apex_india_daemon.py`.
