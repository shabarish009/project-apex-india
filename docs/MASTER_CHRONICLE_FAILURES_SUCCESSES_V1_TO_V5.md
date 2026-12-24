# Project APEX-India — Master Chronicle of Every Failure, Success & Forensic Audit (`V1 → V5.0`)

> **Purpose:** Complete, brutally honest, chronologically organized record of every single strategy tested, every prop-firm and intraday failure across all prior repositories, every swing/overnight victory (`V3 → V4 → V5.0 → APEX-LTCG-15 + Special-Situations Radar`), every quant, tax, settlement, and UI/UX bug caught by adversarial audits, and the exact verified performance on `₹3,00,000` INR (Zerodha India).  
> **Governance:** Zero edits to Frozen v3.0 or Canonical v4.0 · Zero committed credentials, API keys, or PII · **`62/62` automated pytest invariants passing** · `0.00e+00` full-input causality perturbation drift (`r_cc`, `raw_c`, `nifty`, `k5m`).

---

## Phase 0 — Complete Post-Mortem: Why Prop-Firm & Intraday Trading Failed vs. Why Swing/Overnight Won

Audited across all **25 GitHub repositories** (`shabarish009`) and **20+ local quant/prop workspaces**. Every prop-firm and intraday failure stemmed from the same mathematical law:

$$E[r_{\text{net}}] = \underbrace{E[r_{\text{gross}}]}_{\propto \text{SNR} \times \sigma\sqrt{\Delta t}} - \underbrace{c_{\text{friction}}}_{\text{fixed floor (spread + STT + brok + slippage)}}$$

At intraday horizons (`5m–120m`), $\sigma\sqrt{\Delta t}$ is small (`10–40 bps`), retail traders compete directly against co-located HFT market makers, retail friction (`11.17 bps` Zerodha MIS; `4–8 bps` Binance; ticks + commissions on MNQ) exceeds gross alpha (`+1` to `+14 bps`), and prop firms stack **absorbing trailing-drawdown barriers + overnight swaps** on top.

| Repository / Workspace | Domain | Verified Outcome | Structural Root Cause |
| :--- | :--- | :--- | :--- |
| `oanda-rsi-bot`, `trading`, `trading_bot` | FX / Intraday ORB-VWAP | Failed | Retail indicator rules have zero microstructure edge vs spread/commission. |
| `Nasdaq100-ORB-Backtest` | Reddit ORB + Fib + MACD | `+$229.60` gross → **`-$2,997.55` net** (`-29.98%`, PF `0.662`, `976` fills) | `$3,227.15` in fees/friction destroyed thin gross price efficiency. |
| `crt-prop-audit` | MNQ 5y CRT + Prop Eval Math | All CRT variants collapsed OOS (`2025–26`): `-0.09R` to `-0.25R` (PF `0.55–0.80`); random walk beat CRT OOS | Retail ICT/CRT patterns are noise; prop eval math is a reset-fee lottery (`29.2%` pass even for a losing random walk). |
| `Operation Prometheus` (`prop_firm_championship`) | NQ/MNQ Prop Futures | `commercial_qualification_standing: STRICTLY_ZERO_0.00_PCT`; 12-session blind OOS `+$39.14` vs `-$1,619.92` DD | 1-bar delay + `3×` friction cut PF `1.18 → 1.097`; absorbing trailing-DD barrier kills real edges. |
| `swing-prop-adaptation` | FTMO Swing M2B | Swap-free `1.06` Sh (`9.01%` CAGR) → **Real swaps `0.47` Sh (`3.72%` CAGR, `363–725d` to fund)** | Prop-firm overnight swaps (`8.5%/7.5%`) and DD caps gut even genuine swing edges. |
| `strix-orderflow-backtest` | 148M Binance BTC ticks (5m) | `oos_survivors_maker_4bps_fdr10: []`, `taker_8bps: []` (**0 survivors**) | Public crypto footprint/orderflow is already arbitraged by HFTs. |
| `Project-Moksha-Creamer-Orderflow-Engine` | Sierra/Quantower Footprint | 150 bars with 150 absent VAD, 77-bar replay with 0 trades | Heavy platform plumbing chasing retail footprint mythology. |
| `gold-digger-binance-audit` | XAUUSD 1H | All leveraged perpetual variants **FAILED** acceptance gates | Leverage + funding + paper-runner bugs killed net expectancy. |
| `jj-simon-news-backtest` & `zarattini-kaufman-audit` | Intraday News & ORB | `JJ5` `-$12,869`; best FOMC (`N=41`) `p=0.25`; `MYM` negative OOS, `MES` `p=0.47`, `MNQ` `p=0.22` | Statistically indistinguishable from noise after costs. |
| `project-apex-india` Intraday (`1.05M` Kite 5m bars) | NSE 29-stock Stat-Arb & 6-Family Order-Flow | **30/30** stat-arb negative even at `0 bps`; **7/7** order-flow families KILLED (`+9` to `+14 bps` gross vs `11.17 bps` MIS cost) | **NIFTY intraday drift (`2021–26`) is `-4.44%/yr` (`-0.36` Sh)** vs overnight **`+15.80%/yr` (`1.65` Sh)**. |
| `Project-Moksha-Sovereign-Astro` & `FB` | Astro / Football Betting | Astro: no causal mechanism; `FB`: Betfair commission + Pinnacle sharp-line efficiency | Narrative/data-mining trap (Astro) & razor-thin exchange efficiency (`FB`). |

**Why Swing/Overnight Won (`project-apex-india`):** At `1d–30d`, volatility scales with $\sqrt{\Delta t}$ while friction stays fixed, and the system harvests **structural Indian risk premia & forced institutional flows** (ex-Top-30 persistent momentum + weekly crash-shield convexity, mechanical monthly SIP inflows `T-2 → T+5`, overnight institutional gap drift after rip days, INR Gold crisis alpha, and unpledged `LIQUIDCASE` excess-cash carry) on owned Zerodha capital with zero absorbing prop-firm barriers.

---

## Phase 1 — Strategy Evolution Timeline (`V1 → V3 → V4 → V5.0 + Brutal Reality`)

| Milestone | Key Architecture & Milestone Summary | Outcome / Status |
| :--- | :--- | :--- |
| **V1–V2 (Rounds 1–14)** | Initial Top-500 Bhavcopy + Yahoo Finance research, Pod 1 Sortino-VR(5) + Dual Crash Shield, Pod 2 SIP Calendar, Pod 3 `IND_ON_RIP`. | Superseded after ChatGPT adversarial re-audit caught Top-500 truncation, Yahoo dependency, and mixed-shift alignment. |
| **Frozen V3.0 (`dfd5c7c`)** | Complete `5.08M`-row official NSE EQ Bhavcopy (`3,908` listed & delisted symbols), `70%` Pod 1 (`NEXT_OPEN`) + `30%` Pod 2 (`NEXT_OPEN`) + `1.5×` Pod 3 (`09:20` Kite 5m MTF). | **Immutable Control Benchmark** (`17.57%` Core / `29.01%` Unified Pre-Tax; note: V3 credited `6.25%` RF on idle cash). |
| **Rounds 15–20 Challenger Graveyard** | Tested **25+ landmark academic & event-driven challengers** (PEAD 108k filings, BAB, Residual Mom, Amihud, Overnight Tug-of-War, Vol-Managed Core, Panic Reversal, Buybacks/Splits/Demergers, Bonds, Dispersion, PSU Cycle, HSI, Hysteresis). | **23/25 Honestly Killed** net of Indian costs & Excess Sharpe (`RF=6.25%`). Only `DIAG_5A` Pure Domestic Gold-INR graduated. |
| **Canonical V4.0 (`3768586`)** | 4-Pod (`56%` P1 + `24%` P2 clean `T-2 15:20` VWAP + `20%` P4 `GOLDBEES > SMA126`), `0.0%` idle MTF cash yield, ONE unified historical-rate `IndiaFIFOTaxLedger`, `GOLDBEES` 2019 split fixed. | **Immutable V4 Baseline** (`15.99%` Pre / `12.84%` Post Core; `26.04%` Pre / `20.87%` Post Unified). |
| **Canonical V5.0 + Brutal Reality (`HEAD`)** | Zero signal edits. Core: `V5A` Arbitrage MF (`18.30%` Pre / `14.74%` Post, `P>V4 = 100%`). Unified: **`V5D_LIQ_40%Res`** (`LIQUIDCASE` ETF on Kite @ `40%` MTF reserve, `₹0` exit load, instant 80% EPI liquidity, `0` extra Pod 3 scaling). Added **Brutal Reality** mode (all 5 Zerodha MTF charges + 108 weekend nights + T+1 settlement + daily weight drift). | **Production Champion** (`26.19%` Pre / `20.96%` Post Standard; `23.72%` Pre / `18.59%` Post Brutal Reality). Research formally frozen. |

---

## Phase 2 — Complete Verified Performance Tables (`results/india_canonical_4pod_v5_audit.csv`)

All V4/V5 figures use exact account-level FIFO `IndiaFIFOTaxLedger(use_historical_rates=True)` (with Sec 70–74 STCL/LTCL setoff compliance), `0.00e+00` causality perturbation drift, and `₹3,00,000` starting capital.

### A. 10.5-Year Core (`2016–2026`, `0×` Leverage)

| Portfolio (`₹3,00,000` Start) | Pre CAGR | Vol | Pre ExSh *(Raw)* | Pre MDD | Pre `₹3L→` | **Post CAGR** | Post ExSh | Post MDD | **Post `₹3L→`** | Total Tax | Exit Load / ETF Sell | Avg Sweep % |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `Nifty 50 (10.5y)` | 12.09% | 16.11% | 0.40 *(0.79)* | -38.44% | ₹10.20L | 11.27% | — | -38.44% | ₹9.42L | — | — | — |
| `V3 Frozen Orig (0×)` *(Immutable)* | 17.57% | 15.56% | 0.72 *(1.12)* | -26.93% | ₹17.01L | — | — | — | — | — | — | — |
| `V3 Frozen Data-Corrected (0×)` | 18.16% | 15.53% | 0.75 *(1.15)* | -27.78% | ₹17.93L | — | — | — | — | — | — | — |
| `V4 Core T-2 (0% idle cash)` | 15.99% | 12.74% | 0.74 *(1.23)* | -21.60% | ₹14.71L | 12.84% | 0.52 | -23.39% | ₹10.95L | ₹2,01,089 | — | 0.00% |
| **`V5A Core Arb 6.85% (15d)`** | **18.30%** | **12.74%** | **0.89** *(1.38)* | **-17.98%** | **₹18.18L** | **14.74%** | **0.65** | **-20.21%** | **₹13.10L** | ₹2,50,286 | ₹3,931 | 28.94% |
| `V5B Core Arb 6.25% (15d)` | 18.09% | 12.74% | 0.88 *(1.37)* | -18.32% | ₹17.83L | 14.57% | 0.63 | -20.50% | ₹12.88L | ₹2,45,506 | ₹3,884 | 28.93% |
| `V5C Core Arb 6.85% (30d stress)` | 17.49% | 12.74% | 0.84 *(1.33)* | -19.28% | ₹16.88L | 13.80% | 0.58 | -21.58% | ₹11.99L | ₹2,37,687 | ₹58,371 | 28.93% |
| `V5D Core LIQUIDCASE 6.25% (50AA)` | 17.63% | 12.74% | 0.85 *(1.34)* | -19.07% | ₹17.09L | 13.83% | 0.58 | -21.43% | ₹12.02L | ₹2,47,279 | ₹20,202 | 28.93% |

### B. 6-Year Unified (`2021–2026`, `+ Pod 3 MTF`) — Including V3, V4, V5 & Brutal Reality

| Portfolio (`₹3,00,000` Start) | Pre CAGR | Vol | Pre ExSh *(Raw)* | Pre MDD | Pre `₹3L→` | **Post CAGR** | Post ExSh | Post MDD | **Post `₹3L→`** | P3 Exec / Scaled | Notes |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :--- |
| `Nifty 50 (6y)` | 10.83% | 14.16% | 0.36 *(0.80)* | -17.23% | ₹5.48L | 10.27% | — | -17.23% | ₹5.32L | — | 6y Benchmark |
| `V3 Frozen Unified (+P3)` *(Immutable)* | 29.01% | 16.96% | 1.22 *(1.59)* | -14.75% | ₹13.32L | — | — | — | — | — | Credits 6.25% RF on idle cash |
| `V4 Unified T-2 (+P3, 0% sweep)` | 26.04% | 14.01% | 1.28 *(1.72)* | -14.69% | ₹11.63L | 20.87% | 0.96 | -15.85% | ₹9.10L | 173/214 · `57` | Standard V4 Baseline |
| **`V5D Unified LIQUIDCASE 40%Res`** | **26.19%** | **14.01%** | **1.29** *(1.73)* | **-14.47%** | **₹11.71L** | **20.96%** | **0.97** | **-15.70%** | **₹9.14L** | 173/214 · **`57`** | **CANONICAL V5 (Kite ETF, 0d lag, `P>V4: 100%/97.2%`)** |
| `V5A Unified Arb 6.85% 40%Res` | 26.27% | 14.01% | 1.29 *(1.74)* | -14.41% | ₹11.75L | 21.05% | 0.97 | -15.64% | ₹9.18L | 173/214 · `57` | Coin MF Ref *(T+2/T+3 redemption lag caveat)* |
| `V5A Unified Arb 6.85% 25%Res` | 25.64% | 13.81% | 1.27 *(1.72)* | -13.07% | ₹11.41L | 20.54% | 0.95 | -14.33% | ₹8.95L | 173/214 · `82` | Prior 25% Res *(scales 25 dual-trigger P3 days)* |
| `V4 Unified BRUTAL REALITY` | 23.67% | 13.78% | 1.16 *(1.61)* | -15.91% | ₹10.40L | 18.59% | 0.84 | -16.99% | ₹8.14L | 176/214 · `69` | Full 5 MTF charges + 108 wknd nights + T+1 + Drift |
| **`V5D Unified LIQ 40% BRUTAL REALITY`** | **23.72%** | **13.76%** | **1.16** *(1.62)* | **-15.31%** | **₹10.43L** | **18.59%** | **0.84** | **-17.07%** | **₹8.14L** | 176/214 · `78` | Full 5 MTF charges + T+1 + Drift (`+0.60%` shallower Pre MDD) |

### C. Complete Year-on-Year Breakdown (`results/india_canonical_4pod_v5_yoy.csv`, `2016–2026`, %)

| Year | Nifty 50 | V3 Orig | V3 DataFix | V4 Core Post | V5A Core Post | V3 Uni | V4 Uni Post | **V5D 40% Post** | V4 Real Post | **V5D 40% Real Post** |
| :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **2016** | +8.99% | +12.64% | +12.02% | +9.77% | +11.97% | — | — | — | — | — |
| **2017** | +28.65% | +37.97% | +37.96% | +21.93% | +23.96% | — | — | — | — | — |
| **2018** | +3.15% | -12.08% | -12.08% | -13.18% | -11.19% | — | — | — | — | — |
| **2019** | +12.02% | -6.94% | -7.03% | -2.75% | -1.21% | — | — | — | — | — |
| **2020** | +14.90% | +28.20% | +36.46% | +29.68% | +31.98% | — | — | — | — | — |
| **2021** | +24.12% | +34.59% | +33.67% | +24.63% | +26.13% | +44.97% | +43.93% | **+43.98%** | +42.20% | **+42.14%** |
| **2022** | +4.33% | +22.65% | +22.69% | +10.76% | +13.00% | +30.84% | +15.00% | **+15.30%** | +10.18% | **+10.32%** |
| **2023** | +20.03% | +54.68% | +54.73% | +47.32% | +49.10% | +55.19% | +46.92% | **+46.79%** | +47.22% | **+47.09%** |
| **2024** | +8.80% | +19.29% | +19.31% | +9.68% | +10.67% | +23.34% | +11.56% | **+11.55%** | +9.78% | **+9.77%** |
| **2025** | +10.51% | +14.68% | +13.91% | +16.81% | +18.53% | +19.91% | +18.17% | **+18.23%** | +16.08% | **+16.21%** |
| **2026** | -2.31% | -0.42% | +0.57% | -4.43% | -2.53% | +2.13% | -5.38% | **-5.24%** | -7.70% | **-7.78%** |

---

## Phase 3 — Complete Forensic Fault Register & Resolution Status (Zero Concealment)

| # | Fault / Oversight Discovered | Bias Direction | Resolution Status |
| :---: | :--- | :---: | :--- |
| 1 | V3 Frozen credited `6.25%` `RF_DAILY` on Pod 1/2 cash while also using it as Pod 3 MTF free cash | Overstated V3 | **Fixed in V4 & V5** (V3 kept immutable as historical control). |
| 2 | V3/V4/V5 backtests omitted 5 real Zerodha MTF charges (`₹17.70` pledge + `₹15.93` unpledge + `0.015%` stamp + `0.005%` STT/GST + `108` weekend/holiday nights) | Overstated Backtests | **Fixed in V5 Brutal Reality mode** & already present in `apex_india_virtual_broker.py`. |
| 3 | T+0 CNC sale proceeds treated as settled Pod 3 MTF cash in backtests; `exit_pod3_overnight()` credited 100% of profit immediately to `cash_inr` | Overstated Backtests / Broker | **Fixed** (`enforce_t1_mtf_settlement=True` in V5 Brutal Reality + T+1 `unsettled_cash_inr` profit holdback in `apex_india_virtual_broker.py`, `test_22`, `test_52`). |
| 4 | Silent daily zero-cost rebalancing (`W_prev = W_new` ignored daily weight drift) | Slightly Overstated | **Quantified & Fixed** in V5 Brutal Reality (`simulate_weight_drift=True`). |
| 5 | Continuous fractional weights in backtests vs `TRUNC` integer shares at `₹3L` | Slightly Overstated | **Documented**; live broker enforces exact `TRUNC` integer shares (`test_01`). |
| 6 | Annual April-1 tax settlement vs quarterly Indian Advance Tax (Sec 234B/234C) | Slightly Overstated | **Documented** (conservative real-world tax planning reminder). |
| 7 | `V5A` Coin Arbitrage MF assumed instant same-day redemption (`T+2/T+3` bank lag in reality) + `V5D` `LIQUIDCASE` paid `0.005%` MF stamp instead of `5 bps` ETF cost + `₹15.93` DP | Overstated `V5A`/`V5D` | **Fixed:** Promoted **`V5D_LIQ_40%Res`** (Kite ETF, instant 80% EPI) as Unified champion with exact `5 bps` + `₹15.93` DP costs. |
| 8 | Pod 3 6-year bull-market sample (`2021–2026`, `173` trades) & 20-round multiple-testing budget | Structural Risk | **Research Formally Frozen**; prospective live shadow time is now the sole arbiter. |
| 9 | 8 unadjusted Pod 1 splits/bonuses (`BAJFINANCE`, `LAURUSLABS`, `DIXON`, `SRF`, `BSE`, `BEL`, `PERSISTENT`, `DISHMAN`) clipped to `-50%` phantom crashes in Bhavcopy (`0` phantom `+50%` entries) | **Understated** Backtests | **Deliberately left un-hacked** in `nse_bhavcopy_loader.py` to avoid fake split heuristics or breaking bit-for-bit V3 reproducibility. |
| 10 | Cash dividends (`~1.0%–1.5%/yr`) omitted from price-only Bhavcopy returns | **Understated** Backtests | **Documented** conservative cushion. |
| 11 | `IndiaFIFOTaxLedger` did not allow STCL to offset positive `SLAB_NON_EQUITY`/`GOLD_LTCG`, and dropped negative `GOLD_LTCG` losses | **Overcharged** Tax | **Fixed** in `src/india_tax_ledger.py` (full Sec 70–74 compliance, `test_51`). |
| 12 | Live `V4_4POD` virtual broker (`compute_tier2_liquidcase_target`) swept down to `~24%` (or `0%` during SIP window!) MTF reserve | Live Broker Drag | **Fixed** in `src/apex_india_virtual_broker.py` (`mtf_reserve_weight=0.40` + `pod2_invested_target_inr`, `test_17`). |
| 13 | `SERIES == "EQ"` Bhavcopy filter dropped temporary `BE` (Trade-to-Trade) shifts (`ADANIPOWER`, `ADANITRANS`, `TRIDENT`) & broke ticker renames (`SKSMICRO`, `TATAGLOBAL`) | Data Continuity | **Documented**; live Kite LTP quotes resolve `NSE:<SYMBOL>` regardless of EQ/BE. |
| 14 | Windows `subprocess.run(["git", ...])` failed resolving `git.cmd` in `sync_data_cache_from_github.py` | Local Sync Friction | **Fixed** via `shutil.which("git")` & `shutil.which("tar")`. |

---

## Phase 4 — Final Live-Verified Zerodha Reality Shortlist & Killed Extensions

Following live verification against official Zerodha MTF & settlement policies (`0.04%/day` calendar-day interest incl. weekends/holidays, `₹17.70 + ₹17.70 = ₹35.40`/leg CDSL pledge/unpledge, `80%` CNC→MTF EPI, and same-day MTF sell/buy block on `29/214` consecutive rip days + T+1 MTF proceeds lock), **all remaining Unified extensions were tested and honestly killed**:
- **Unified `LIQUIDCASE` `40%` Res (`18.11%` Post) & JIT `LIQUIDCASE` (`17.93%` Post):** Killed vs `V4 Unified 0% sweep` (`18.22%` Post) due to `31.2%` Sec 50AA tax + ETF spread/DP churn + `20%` EPI Pod 3 scaling.
- **Pod 2 `1.5×`/`2.0×` Zerodha MTF on `JUNIORBEES` `[T-2, T+5]`:** Killed across both 10.5y Core (`P=0.2%–21.4%`, MDD `-23.3% → -32.6%`) and 6y Unified (`P=8.1%–29.3%`, worse Sharpe & deeper MDD).
- **Dual Precious Metals (`10% GOLDBEES + 10% SILVERBEES` `> SMA126`):** Killed (`18.14%` vs `18.22%` Post, `P=31.7%`; isolated active window `15.32%` vs `15.44%`, `P=33.8%`).

### Final Shortlist (`₹3,00,000` Zerodha India, Live-Verified Zerodha Reality)
1. **#1 `V4 Unified (56/24/20 + Pod 3 MTF, 0% sweep)`:** **`23.28%` Pre / `18.22%` Post-Tax**, `13.76%` Vol, **`1.14` Pre / `0.82` Post ExSh**, **`-14.56%` Post MDD**, `₹3L → ₹7.99L` in 6y (**2.1× Nifty's net profit**). *All-weather champion; default in `apex_india_virtual_broker.py` (`enable_unified_liquidcase_sweep=False`).*
2. **#2 `V3 Unified (70/30 + Pod 3 MTF, 0% fake RF)`:** **`24.76%` Pre / `19.50%` Post-Tax**, `16.04%` Vol, `1.07` Pre / `0.79` Post ExSh, `-17.20%` Post MDD, `₹3L → ₹8.51L` in 6y (**2.4× Nifty's net profit**). *Max-CAGR aggressive alternative.*
3. **#3 `V5A Core (56/24/20 + Arbitrage MF, 0× Lev, NO Pod 3)`:** **`18.30%` Pre / `14.74%` Post-Tax** (10.5y), `0.65` Post ExSh, **`-20.21%` Post MDD**, `₹3L → ₹13.10L` (vs Nifty `₹9.42L`, half the drawdown). *Note: Superseded by Phase 5 below — Arbitrage MFs are Non-Cash Collateral under SEBI's 50:50 rule.*

---

## Phase 5 — Independent Institutional Adversarial Audit, Shortlist Reversal, `APEX-LTCG-15`, Special-Situations Radar & Full Production Deployment (2026-12-24)

An independent institutional adversarial audit (`docs/ADVERSARIAL_QUANT_AUDIT_2026_12_24.md`, `research/run_india_adversarial_ltcg_and_events_audit.py`) tore apart Phase 4's assumptions and uncovered **15 additional quant, tax, execution, and UI/UX flaws** — every single one of which was verified empirically on the lossless cache and resolved in production.

### A. Quant & Tax Mistakes Caught in Phase 4 (Zero Concealment)

| # | Flaw Discovered in Phase 4 | Empirical Evidence / Impact | Resolution |
| :---: | :--- | :--- | :--- |
| 15 | **Apples-to-Oranges Horizon Error** (`10.5y` Core vs `6y` Unified) inverted `#1` vs `#3` | On the **exact same 6y window (`2021–2026`)**, `V5A Core` (`19.30%` / `18.72%` single-ISIN, `0×` lev, `-12.8%` to `-15.3%` MDD) **strictly beat `V4 Unified` (`18.22%` / `17.68%` single-ISIN, `P = 80.9%`)**. Pod 3 MTF only added `+0.78%–0.91%/yr` while forfeiting `~1.86%/yr` of `V5A` carry. | Demoted `V4 Unified` to shadow-only control; promoted `APEX-LTCG-15` (`#1`) and `V5A Core` (`#2`). |
| 16 | **Illegal Split-ISIN `GOLDBEES` FIFO Cheat** (`GOLDBEES_P1` / `GOLDBEES_P4`) | Violated CBDT Circular 768 (strict FIFO per ISIN per Demat). Real unified single-ISIN `GOLDBEES` FIFO cost **`₹16,440` extra tax (`-0.49%/yr` Post-Tax, `18.24% → 17.75%`, MDD `-14.16% → -16.17%`)**. | Fixed in `research/run_india_zerodha_reality_audit.py` (`4ca2334`). |
| 17 | **Pod 1 `Top-8` Knife-Edge Cliff & Benchmark Illusion** | `Top-8` (`18.63%`) sat on a `+4.5%–5.1%/yr` isolated cliff vs `Top-5` (`13.50%`), `Top-12` (`14.17%`), `Top-15` (`13.70%`). Plain Equal Weight (`20.07%`) beat `1/down_vol60`. Over 10.5y, `V4 Core` (`12.45%` Post) **lost** to zero-code `80% JUNIORBEES + 20% GOLDBEES` B&H (`13.36%` Post). | Added `PASSIVE_80_20` as a live hurdle track in MaghaWon; designed cliff-free `APEX-LTCG-15` (`Top-12/15/20` flat plateau). |
| 18 | **Pod 2 Decay (`2024–2026`), Pod 4 Tax Destruction & Pod 3 Concentration** | Pod 2 SIP spread collapsed to `+3.48%/yr` (`t = 0.16, p = 0.87`) in `2024–2026`. Pod 4 `SMA126` (32 switches → 31.2% slab tax) delivered `11.65%` vs `GOLDBEES` B&H `13.54%` (`-1.89%/yr`). Pod 3 (`N=272`) had `t = 1.44 (p = 0.15)` with `83.8%` of 6y P&L in 2021 alone. | Documented hard prospective shadow kill-switches; stopped further signal tuning (DSR protection). |
| 19 | **SEBI 50:50 Cash-Collateral Rule Violation** (Phase 4 `₹15L–₹20L` note) | Arbitrage MFs (`>= 65%` equity) are **Non-Cash Collateral** on NSE Clearing/Zerodha — pledging only `V5A` for 1 lot `NIFTY` Futures incurs ~18% DPC. | Corrected roadmap: requires **50% Liquid Fund/`LIQUIDCASE`/T-Bills (Cash-Equiv) + 50% Arb MF/Equity (Non-Cash)** + MTM cash buffer. |
| 20 | **Incomplete Causality Gate & `k5m` Diwali Muhurat Alignment** | Audit script only perturbed `kite_gold`; `p_c920.shift(-1)` before `.reindex(cal)` caused 4 multi-day exit jumps on missing Diwali Muhurat dates. | Fixed `k5m` alignment and verified **`0.00e+00`** full-input causality drift across `r_cc`, `raw_c`, `nifty`, and `k5m` (`4ca2334`). |

### B. Live-Broker, Daemon & MaghaWon UI/UX Bugs Caught & Fixed (`4ca2334 → 5e48585`)

| # | Bug Caught in Production Code / UI | Impact | Fix & Regression Test |
| :---: | :--- | :--- | :--- |
| 21 | **Stranded-Cash Key Typo** in `exit_pod3_overnight()` | Wrote `unsettled_cash_date` instead of `unsettled_settlement_date`; positive Pod 3 profits were stranded in `unsettled_cash_inr` permanently. | Fixed in `src/apex_india_virtual_broker.py` (`4ca2334`, `test_55`). |
| 22 | **Daily Micro-Rebalancing DP/STCG Churn** on non-rebalance days | Recomputed integer target shares daily on Tue–Fri; **literally caught firing live on old VPS commit `e4fc512` on `2026-12-24`** (`SELL 2 PNB` & `SELL 4 TFCILTD`, paying `₹31.86` DP for `₹17.68` gain!). | Fixed in `src/apex_india_virtual_broker.py` (`4ca2334`, `test_56`). |
| 23 | **`09:15 morning_open` vs `09:20 pod3_exit` Margin Deadlock** | Pod 1 buys at `09:15` ran while Pod 3 still held `~35%` NAV in `blocked_mtf_margin_inr`. | Fixed in `src/apex_india_daemon.py`: defers `09:15` when Pod 3 is open and runs `pod3_exit` before `morning_open` at `09:20` (`4ca2334`, `test_57`). |
| 24 | **Virtual Broker Never Debited Realized FY Taxes from `cash_inr`** | `total_tax_accrued_inr` was display-only, artificially compounding untaxed capital by ~4–5%/yr. | Added idempotent `settle_fy_tax_if_due()` on April 1 FY rollover (`a37ac65`, `test_58`) + exposed `total_tax_paid_inr` in MaghaWon Tax & Costs. |
| 25 | **Desktop `.m-row` CSS Missing Outside `@media (max-width: 900px)`** | Key-value rows across Desktop Tax & Costs, Events, Pod 3 Radar, and Shadow Arena lacked `display: flex; justify-content: space-between`. | Moved `.m-row` to global scope in `frontend/src/styles.css` (`5e48585`). |
| 26 | **Mobile (`390px`) 5-Track Topbar Overflow + UI Polish Flaws** | 5 track buttons + Kite pill + Sync overflowed `390px`; `Pod3Radar` showed on `0×` tracks; default track was still `V4_4POD`; `19:10 IST` slot missing from `SessionTimeline`; bright native scrollbars; `TREASURY_LIQUIDCASE` wrapped mobile P&L; Windows `http.server` 403 CSRF TCP RST race. | Converted mobile topbar to 2-tier sticky header, defaulted to `#1 APEX_LTCG_15`, gated `Pod3Radar` to `V4`/`V3`, added 5-col `.arena-grid`, 7-slot `SessionTimeline`, dark scrollbars, `humanPod()` badges, and 403 body drain (`5e48585`). Verified `0` console errors & `0` horizontal overflow on live `1440×900` & `390×844` browser audit. |

### C. Finalized Shortlist (`results/india_adversarial_audit_final_shortlist_2026_12_24.csv`)

1. **`#1 · APEX-LTCG-15` (`0×` Lev, 4×/yr Quarterly Pre-Open):** `80%` Top-15 EW 12-1 Momentum (`Rank 31–200`) + `20%` Passive `GOLDBEES`, strict `366d` LTCG winner lock (`0` STCG sells; exploits `₹1.25L/yr` `0%` Sec 112A shield) + immediate STCL loser harvest. **`16.55%` (10.5y) / `24.92%` (6y) Post-Tax**, `₹81k` / `₹37k` tax, flat `Top-12/15/20` plateau, Realistic OOS **`14.5%–18.0%`**, MDD `-30% to -38%`.
2. **`#2 · V5A Core` (`0×` Lev, NO Pod 3, Arb MF `6.85%`):** **`14.37%` (10.5y) / `18.72%` (6y) Post-Tax** (real single-ISIN `GOLDBEES` FIFO; `14.74%` / `19.30%` split-ISIN), `0.86` 6y ExSh, Realistic OOS **`11.5%–14.0%`**, MDD `-18% to -23%`.
3. **`#3 · Special-Situations Radar` (Post-Budget 2026 Bolt-On):** Finance Act 2026 (effective Apr 1, 2026) reversed Sec 2(22)(f) back to `20.8%` STCG on net profit for retail while penalizing promoters (`22%–30%`). Built strictly read-only in `src/special_situations_radar.py` (`eb4b8cf`, `test_61`–`test_62`) and wired into `src/apex_india_daemon.py` (`19:10 IST` daily scan + `/radar` Telegram command) for `< ₹1.85L` Fixed-Price Tender Buybacks (`Delta >= 12%`, `p_est >= 45%`) + Demerger spin-off watchlist.
4. **Shadow Controls (Running Live in Parallel):** `PASSIVE_80_20` (`80% JUNIORBEES + 20% GOLDBEES` B&H: `13.36%` 10.5y / `14.53%` 6y Post-Tax), `V4_4POD` (`17.68%` 6y single-ISIN), and `V3_FROZEN` (`19.51%` 6y).
5. **Additional Killed Variants:** `Weekday-Only Pod 3 MTF` (`16.88%` V4 / `18.18%` V3, `P = 19.8%–30.4%`), `Micro-Cap Price-Only Momentum Rank 201–500` (`8.98%` 10.5y Post, `-45.98%` MDD), `APEX-LTCG-15 + Quarterly Nifty>SMA200 Bear Gate` (`10.74%` 10.5y Post).

### D. Live Production Deployment & Exact Parallel Shadow Sync (`2026-12-24`)
- Deployed `main` (`5e48585`) to Oracle Cloud VPS (`132.226.191.11`, `/home/ubuntu/apex_live_state`, backup at `/home/ubuntu/apex_live_state_backup_20261224`).
- Backfilled `APEX_LTCG_15` (`16` pos), `V5A_CORE` (`9` pos), and `PASSIVE_80_20` (`2` pos) strictly on the **exact same `2026-12-22` NSE Bhavcopy cutoff** as untouched live `V4_4POD` and `V3_FROZEN`, with 100% verified SHA-256 hash-chained blotters across all 5 tracks and synchronized `virtual_nav_history.jsonl` (`2026-12-22` → `2026-12-23` → `2026-12-24`).
- **Commit History (`main`):** `f043ff0` (Sec 70–74 tax fix + Chronicle) → `94aa985` (Zerodha MTF rules + 0% sweep) → `3ffed23` (Reality Audit + Handover) → `4ca2334` (4 broker/audit bug fixes, `57/57`) → `028eac0` (Adversarial Audit + `APEX-LTCG-15` + Final Shortlist) → `a37ac65` (FY tax cash debit + 5-track broker & MaghaWon UI, `60/60`) → `eb4b8cf` (Special-Situations Radar + `19:10 IST` / `/radar`, `62/62`) → `5e48585` (Desktop + Mobile UI/UX audit & polish).


