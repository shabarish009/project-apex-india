# Project APEX-India — Comprehensive Adversarial Audit Handover Dossier for ChatGPT (2026-12-24)

> **Prepared For:** Independent Adversarial Quantitative Audit & Brutal Critique (ChatGPT / Senior Quant Review)  
> **Repository:** `https://github.com/shabarish009/project-apex-india` (`main`) · Lossless Data Cache: `origin/data-cache` (`105 MB`, `5/5` SHA-256 verified)  
> **Target Venue & Budget:** `₹3,00,000` INR · Resident Indian · Zerodha India (NSE Cash CNC + MTF)  
> **Governance:** `PROSPECTIVE_SHADOW_ONLY_ZERO_LIVE_ORDERS` · Zero Edits to Frozen V3.0 or Canonical V4.0 · Zero Committed Credentials/PII · `54/54` pytest PASS · `tsc -b && vite build` PASS (`82.60 kB` gzipped) · `0.00e+00` Causality Drift

---

## 1. Executive Summary & Verifiable Commit Trail (`e4fc512 → HEAD`)

This handover documents **every single research test, failure, success, live broker policy check, code bug caught & fixed, and agent mistake corrected** since the `2026-12-23` V4/MaghaWon checkpoint so an external auditor can verify every claim from first principles with zero lost context.

| Commit | Scope | Key Reproducible Files |
| :---: | :--- | :--- |
| `origin/data-cache` (`78c95b9`) | **100% Lossless Market Data Cache** (`<= 40 MB` chunks + `SHA256SUMS.txt`) | `5.08M` NSE EQ Bhavcopy + `442k` Kite 5m ETF/Index + `1.05M` Kite 5m 29-stock + Kite Daily ETFs + Nifty 50 |
| `0ed0e33` / `47f68d4` | **Initial V5 Audit & Local Sync Script** | `research/run_india_canonical_4pod_v5_audit.py`, `scripts/sync_data_cache_from_github.py` |
| `f043ff0` | **Sec 70–74 Tax Fixes, Brutal Reality Mode, Windows Sync Fix, Master Chronicle** | `src/india_tax_ledger.py`, `docs/MASTER_CHRONICLE_FAILURES_SUCCESSES_V1_TO_V5.md`, `results/india_canonical_4pod_v5_*.csv` |
| `94aa985` | **Live-Verified Zerodha MTF Fixes & MaghaWon UI Sync** (`54/54` pytest, `tsc -b && vite build`) | `src/apex_india_virtual_broker.py` (`0%` default Unified sweep, `₹17.70` unpledge, same-day MTF block), `frontend/src/App.tsx`, `frontend/dist/` |
| `HEAD` | **Official Live-Verified Zerodha Reality Audit Script, CSVs & This ChatGPT Handover** | `research/run_india_zerodha_reality_audit.py`, `results/india_zerodha_reality_{audit,yoy}.csv`, `docs/CHATGPT_ADVERSARIAL_REVIEW_HANDOVER_2026_12_24.md` |

- **Immutable Baselines Untouched:** Zero edits to `research/run_india_final_frozen_unified_audit.py` (V3), `research/run_india_canonical_4pod_v4_audit.py` (V4), or any V3/V4 CSV artifacts.

---

## 2. Complete Cross-Repository Failure Autopsy (Prop Firms & Intraday vs. Swing/Overnight)

Audited across all **25 GitHub repositories** (`shabarish009`) and **20+ local quant/prop workspaces** to break out of echo chambers:

| Repository / Project | Domain | Verified Empirical Outcome | Structural Cause of Failure |
| :--- | :--- | :--- | :--- |
| `oanda-rsi-bot`, `trading`, `trading_bot` | Retail FX / Intraday ORB-VWAP | Failed | Zero microstructure edge against retail spread/commission. |
| `Nasdaq100-ORB-Backtest` | Reddit ORB + Fib + MACD | `+$229.60` gross → **`-$2,997.55` net** (`-29.98%`, PF `0.662`, `976` fills) | `$3,227.15` fees/friction wiped out thin gross alpha. |
| `crt-prop-audit` | MNQ 5y CRT + Prop Eval Math | All CRT variants collapsed OOS (`2025–26`): `-0.09R` to `-0.25R` (PF `0.55–0.80`); random walk beat CRT OOS | Retail ICT/CRT noise + absorbing prop DD barrier (`29.2%` eval pass even for a losing random walk). |
| `Operation Prometheus` | NQ/MNQ Prop Futures | `commercial_qualification_standing: STRICTLY_ZERO_0.00_PCT`; 12-session blind OOS `+$39.14` vs `-$1,619.92` DD | 1-bar delay + `3×` friction cut PF `1.18 → 1.097`. |
| `swing-prop-adaptation` | FTMO Swing M2B | Swap-free `1.06` Sh (`9.01%`) → **Real swaps `0.47` Sh (`3.72%`, `363–725d` to fund)** | Prop overnight swaps (`8.5%/7.5%`) & DD caps destroy even real swing edges. |
| `strix-orderflow-backtest` | 148M Binance BTC 5m ticks | `oos_survivors_maker_4bps_fdr10: []`, `taker_8bps: []` (**0 survivors**) | Public crypto orderflow is arbitraged by HFTs. |
| `Project-Moksha-Creamer-Orderflow` | Sierra/Quantower Footprint | 150 bars / 150 absent VAD, 77-bar replay with 0 trades | Platform plumbing chasing retail footprint mythology. |
| `gold-digger-binance-audit` | XAUUSD 1H | All leveraged perp variants **FAILED** acceptance gates | Leverage + funding + paper-runner bugs. |
| `jj-simon-news-backtest` & `zarattini-kaufman-audit` | Intraday News & ORB | `JJ5` `-$12,869`; FOMC `p=0.25`; `MYM` neg OOS, `MES` `p=0.47`, `MNQ` `p=0.22` | Statistically indistinguishable from noise after costs. |
| `project-apex-india` Intraday (`1.05M` Kite 5m bars) | NSE 29-stock Stat-Arb & 6-Family Order-Flow | **30/30** stat-arb neg even at `0 bps`; **7/7** order-flow KILLED (`+9–14 bps` gross vs `11.17 bps` MIS cost) | **NIFTY intraday drift (`2021–26`) is `-4.44%/yr` (`-0.36` Sh)** vs overnight **`+15.80%/yr` (`1.65` Sh)**. |
| `Project-Moksha-Sovereign-Astro` & `FB` | Astro / Football Betting | No causal mechanism (Astro); Pinnacle sharp-line + Betfair commission (`FB`) | Narrative trap / exchange efficiency. |

**Why Swing/Overnight Won:** Volatility scales with $\sqrt{\Delta t}$ while retail friction stays fixed, and the system harvests structural Indian risk premia & forced flows (ex-Top-30 momentum + weekly crash shield, monthly AMFI/EPFO SIP flows `T-2 → T+5`, overnight institutional gap drift after rip days, INR Gold crisis alpha) on owned Zerodha capital with no prop-firm barrier.

---

## 3. Live-Verified Zerodha / SEBI Rules Enforced (`research/run_india_zerodha_reality_audit.py`)

Every rule below was verified live against official Zerodha MTF, settlement, and tariff documentation:

1. **MTF Interest:** `0.04%/day` (~14.6% p.a.) charged on **calendar days including weekends and public holidays** (`54/214` Pod 3 triggers were Fri/pre-holiday = **`108` previously missed calendar nights**).
2. **MTF Statutory & CDSL Fees:** `₹15 + 18% GST = ₹17.70` CDSL pledge + `₹17.70` CDSL unpledge (**`₹35.40`/leg**), `₹20` or `0.3%` brokerage/order (`₹40` RT/leg), `0.015%` buy stamp duty, `0.001%` equity ETF sell STT + `0.004%` NSE/SEBI/GST, `5 bps` RT spread; normal CNC ETF DP = `₹15.34` (`₹13 + 18% GST`).
3. **CNC → MTF Same-Day Funding:** **Allowed** at **`80%` EPI** (20% settles T+1).
4. **MTF → MTF Same-Day Sell/Buy Block & T+1 Lock:** Proceeds from selling an MTF holding (`09:20`) **cannot** be reused same-day (T+1 settlement), AND Zerodha **blocks placing a fresh MTF buy on the same symbol on the same day it was sold from MTF** (`29/214` consecutive rip days in `2021–2026`).
5. **Daily Weight Drift:** Real shares drift daily between monthly rebalances (eliminating silent daily zero-cost rebalancing).
6. **Exact Indian FIFO Tax (`src/india_tax_ledger.py`):** Historical rates (`15%→20%` STCG, `0%→10%→12.5%` LTCG, FY24-25 Jul 23 split, Sec 50AA `31.2%` slab for `LIQUIDCASE`, Gold ETF regimes) + **Sec 70–74 STCL/LTCL cross-bucket setoff fixes**.
7. **Indian Broker Comparison Verified Live:** Shoonya has **no MTF**; Kotak Neo (`9.99%` MTF) / Dhan (`12.49%`) / m.Stock (`11.99%–14.99%`) still charge CDSL pledge/unpledge + identical statutory taxes, saving only `~0.25%/yr` (`~₹1,200–₹1,800/yr` on `₹3L`) vs Zerodha (`14.6%`).

---

## 4. Complete Live-Verified Zerodha Reality Results (`results/india_zerodha_reality_audit.csv`)

All Unified rows below enforce **all 6 Zerodha Reality rules simultaneously** (`0.00e+00` causality drift, `₹3,00,000` start, Excess Sharpe vs `6.25%` Indian RF):

### A. 10.5-Year Core (`2016–2026`, `0×` Pod 3) & Choice 1 Core Test

| Portfolio (`₹3,00,000` Start) | Pre CAGR | Vol | Pre ExSh | Pre MDD | **Post CAGR** | **Post ExSh** | **Post MDD** | **Post `₹3L→`** | Verdict |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `Nifty 50 (10.5y)` | 12.09% | 16.11% | 0.40 | -38.44% | 11.27% | — | -38.44% | ₹9.42L | Benchmark |
| `V4 Core Reality (Pod 2 1.0× CNC, 0% sweep)` | 15.95% | 12.73% | 0.74 | -21.49% | 12.79% | 0.51 | -23.32% | ₹10.90L | Baseline |
| **`V5A Core (Arb MF 6.85% 15d, from v5_audit)`** | **18.30%** | **12.74%** | **0.89** | **-17.98%** | **14.74%** | **0.65** | **-20.21%** | **₹13.10L** | **SHORTLIST #3 (`0×` Lev)** |
| `V5D Core (LIQUIDCASE 6.25% Kite ETF, from v5_audit)` | 17.63% | 12.74% | 0.85 | -19.07% | 13.83% | 0.58 | -21.43% | ₹12.02L | 0d-Lag Kite Control |
| `V4 Core + Pod 2 MTF 1.5× (JUNIORBEES 20% mgn)` | 15.24% | 13.29% | 0.66 | -27.41% | 11.85% | 0.44 | -29.37% | ₹9.97L | **KILLED** (`P=0.2%`) |
| `V4 Core + Pod 2 MTF 2.0× (JUNIORBEES 20% mgn)` | 16.26% | 13.93% | 0.70 | -30.50% | 12.66% | 0.47 | -32.55% | ₹10.77L | **KILLED** (`P=21.4%`) |

### B. 6-Year Unified (`2021–2026`, `+ Pod 3 MTF`) — Live-Verified Zerodha Reality

| Portfolio (`₹3,00,000` Start) | Pre CAGR | Vol | Pre ExSh | Pre MDD | **Post CAGR** | **Post ExSh** | **Post MDD** | **Post `₹3L→`** | P3 Ex / Sc / Blk | Verdict |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `Nifty 50 (6y)` | 10.83% | 14.16% | 0.36 | -17.23% | 10.27% | — | -17.23% | ₹5.32L | — | Benchmark |
| **`#1 · V4 Unified Reality (56/24/20, 0% sweep)`** | 23.28% | **13.76%** | **1.14** | **-14.47%** | **18.22%** | **0.82** | **-14.56%** | **₹7.99L** | 174 · 69 · 17 | **PRIMARY CHAMP** |
| **`#2 · V3 Unified Reality (70/30, 0% fake RF)`** | **24.76%** | 16.04% | 1.07 | -16.47% | **19.50%** | 0.79 | -17.20% | **₹8.51L** | 163 · 65 · 15 | **MAX-CAGR ALT** |
| `V3 Unified + JIT LIQUIDCASE (0% Res)` | 24.98% | 15.96% | 1.09 | -16.25% | 19.14% | 0.77 | -17.05% | ₹8.36L | 160 · 113 · 15 | **KILLED** (`P=25.6%`) |
| `V5D Unified (LIQUIDCASE 40% Res)` | 23.24% | 13.75% | 1.13 | -14.31% | 18.11% | 0.81 | -14.45% | ₹7.95L | 174 · 70 · 17 | **KILLED** (`-0.11%/yr`) |
| `V5E Unified (JIT LIQUIDCASE 0% Res)` | 23.55% | 13.67% | 1.16 | -13.14% | 17.93% | 0.80 | -13.85% | ₹7.88L | 169 · 124 · 16 | **KILLED** (`P=35.0%`) |
| `V4 Unified + Pod 2 MTF 1.5×` | 23.22% | 14.48% | 1.08 | -15.67% | 17.63% | 0.75 | -16.03% | ₹7.76L | 195 · 71 · — | **KILLED** (`P=8.1%`) |
| `V4 Unified + Pod 2 MTF 2.0×` | 24.59% | 15.08% | 1.12 | -15.89% | 18.66% | 0.78 | -16.41% | ₹8.17L | 195 · 75 · — | **KILLED** (`P=29.3%`, worse Sh/MDD) |
| `V4 Unified + Dual Metals (Gold+Silver 50/50)` | 23.64% | 14.11% | 1.13 | -14.76% | 18.14% | 0.79 | -15.85% | ₹7.96L | — | **KILLED** (`P=31.7%`) |

**V4 Unified Waterfall (`26.04% → 18.22%`):** Standard V4 Pre-Tax `26.04%` → minus FIFO Indian Tax (`-5.17%/yr`) = `20.87%` → minus Live-Verified Zerodha Reality (`-2.65%/yr`: 5 real MTF fees + 108 weekend nights + same-day MTF block + 20% EPI + daily weight drift) = **`18.22%` Post-Tax** (`+7.95%/yr` above Nifty 50's `10.27%` Post-Tax with shallower MDD).

---

## 5. Complete Unfiltered Fault & Agent-Mistake Disclosure (Zero Concealment)

1. **Agent Mistake #1 (Caught & Corrected):** Initially recommended `V5A` Coin Arbitrage MF (`40%` Res) for Unified without checking `V5D` (`LIQUIDCASE`) or Coin's `T+2/T+3` redemption settlement lag. Corrected by testing `V5D` and then testing both under live-verified Zerodha Reality—which proved **ALL** Unified sweeps (`V5A`, `V5D`, `V5E`) lose Post-Tax to `0%` sweep (`18.22%`).
2. **Agent Mistake #2 (Caught & Corrected):** Initial Brutal Reality blocked CNC→MTF same-day funding (too pessimistic vs Zerodha's real `80%` EPI rule) while missing Zerodha's real **MTF→MTF same-day sell/buy restriction (`29/214` days) + T+1 MTF proceeds lock**. Verified live via Zerodha docs and fixed in both `run_india_zerodha_reality_audit.py` and `src/apex_india_virtual_broker.py` (`test_53`).
3. **Live Virtual Broker Bug Found & Fixed:** `V4_4POD` in `apex_india_virtual_broker.py` previously swept `pod1_idle + pod4_idle` into `LIQUIDCASE`, leaving `<= 24%` (or `0%` during SIP window!) MTF free cash. Defaulted Unified sweep to `False` (`test_54`), added `₹17.70` MTF unpledge fee, routed positive BTST/MTF exit profit to T+1 `unsettled_cash_inr` (`test_22`, `test_52`), and synced MaghaWon `frontend/src/App.tsx` + `frontend/dist/`.
4. **Tax Ledger Setoff Bugs Found & Fixed (`src/india_tax_ledger.py`):** Enabled Sec 70–74 STCL offset against positive `SLAB_NON_EQUITY` & `GOLD_LTCG` and carried forward negative `GOLD_LTCG` in `cf_ltcl` (`test_51`).
5. **Known Remaining Data & Modeling Limitations (Deliberately Left Untouched to Avoid Corrupting Baselines):**
   - **8 Unadjusted Pod 1 Splits/Bonuses Clipped to `-50%` Phantom Crashes** (`DISHMAN`, `BAJFINANCE`, `LAURUSLABS`, `DIXON`, `SRF`, `BSE`, `BEL`, `PERSISTENT` — `0` phantom `+50%` entries). Left un-hacked in `nse_bhavcopy_loader.py` to avoid fake split heuristics or breaking bit-for-bit V3 reproducibility (*conservative* bias).
   - **Omitted Cash Dividends (~`1.0%–1.5%/yr`):** Price-only Bhavcopy returns (*conservative* bias).
   - **`82` Held `NaN` Stock-Days (`SERIES == "EQ"` filter):** Temporary NSE `BE` (Trade-to-Trade) shifts (`ADANIPOWER`, `ADANITRANS`, `TRIDENT`) and ticker renames (`SKSMICRO`, `TATAGLOBAL`).
   - **Continuous Fractional Weights in Backtest vs `TRUNC` Integer Shares at `₹3L`:** Live broker enforces exact `TRUNC` integer shares (`test_01`); backtests use continuous weights.
   - **Annual April-1 Tax Payment vs Quarterly Indian Advance Tax (Sec 234B/234C).**
   - **Pod 3 6-Year Secular Bull-Market Sample (`2021–2026`, `163–174` trades):** Never tested in a 2008/2011/2020 Indian bear market.

---

## 6. Specific Adversarial Questions for ChatGPT to Critique

1. **Statistical Ceiling & Multiple-Testing Risk:** Given 20+ rounds (~25 daily challengers + 37 intraday variants + 3 Unified sweeps + Pod 2 MTF + Dual Metals) on a single 10.5y/6y Indian dataset, is freezing all signal research and running `#1 V4 Unified (0% sweep)` vs `#2 V3 Unified` in prospective shadow (`MaghaWon`) the right decision—or is there any genuine, non-overfit structural flaw still hidden in V4/V3?
2. **Pod 3 Bear-Market Fragility:** Under live-verified Zerodha Reality, Pod 3 accounts for almost all of V4's Post-Tax alpha over Nifty (`12.79%` Core vs `18.22%` Unified). What specific prospective shadow kill-switch criteria (e.g., rolling trade expectancy, drawdown threshold, or regime-conditional slippage) should govern Pod 3 before real INR deployment?
3. **`₹3,00,000` `TRUNC` Integer-Sizing Drag:** Is the gap between continuous-weight backtests and `₹3L` `TRUNC` integer sizing (`~₹21k`/stock in V4 Pod 1) large enough to warrant an explicit integer-share historical simulation before live deployment?
4. **Capital-Scaling Roadmap (`₹15L–₹20L+`):** Is our proposed institutional unlock at `₹15L–₹20L+`—pledging `V5A` Equity Arbitrage MF (`90%` cash-equivalent collateral) to run Pod 3 on **1 lot of NSE `NIFTY` Futures (`~₹18L`)** instead of MTF ETFs—sound under SEBI's current F&O collateral and margin rules?

---

## 7. Addendum — Independent Adversarial Audit Remediations Verified (`HEAD`)

Every valid finding from the independent adversarial audit was implemented and verified (`57/57` pytest PASS, `0.00e+00` full-input causality drift across `r_cc`, `nifty`, `kite_gold`, and `k5m`):

1. **Live Broker & Daemon Bugs Fixed (`src/apex_india_virtual_broker.py`, `src/apex_india_daemon.py`):**
   - Fixed `unsettled_cash_date` → `unsettled_settlement_date = next_nse_trading_day(exit_date)` in `exit_pod3_overnight()` (`test_55`).
   - Eliminated Tue–Fri daily micro-rebalancing DP/STCG churn in Pod 1, Pod 2, and Pod 4 on non-rebalance days (`test_56`).
   - Deferred `09:15` `morning_open` until immediately after `09:20` `pod3_exit` whenever `pod3_overnight` is active (`test_57`).
   - Aligned `DP_CHARGE_INR = 15.34` (`₹13 + 18% GST`).
2. **CBDT Circular 768 Single-ISIN `GOLDBEES` FIFO + Exact `k5m` Exit Alignment + Full-Input Causality (`research/run_india_zerodha_reality_audit.py`):**
   - Unified `"GOLDBEES_P1"`/`"GOLDBEES_P4"` into single-ISIN `"GOLDBEES"` FIFO, aligned `k5m` exits to exact `next_k5m_dt` dates (fixing Diwali Muhurat `shift(-1)`), and verified `0.00e+00` full-input causality drift.
3. **Corrected Apples-to-Apples 6y Ranking (`results/india_zerodha_reality_audit.csv`, Single-ISIN `GOLDBEES`):**
   - **#1 `6y V5A Core (0× Lev, Coin Arb MF)`:** **`18.72%` Post-Tax, `0.86` Post ExSh, `-15.30%` Post MDD (`₹8.19L`, `P(>V4_Uni) = 80.9%`)**.
   - **#1B `6y V5D Core (0× Lev, LIQUIDCASE Kite ETF, 0d lag)`:** **`17.78%` Post-Tax, `0.80` Post ExSh, `-15.78%` Post MDD (`₹7.82L`, `P(>V4_Uni) = 59.6%`)**.
   - **#2 `6y V4 Unified (+Pod 3 MTF, All Days, 0% sweep)`:** **`17.68%` Post-Tax, `0.78` Post ExSh, `-16.18%` Post MDD (`₹7.78L`)**.
   - **#3 `6y V3 Unified (+Pod 3 MTF, All Days, 0% fake RF)`:** **`19.51%` Post-Tax, `0.79` Post ExSh, `-17.20%` Post MDD (`₹8.51L`)**.
   - **Empirical Check on Weekday-Only Pod 3 (`skip Fri/Hol nights >= 2`):** **KILLED** (`V4: 16.88%` vs `17.68%`, `P=30.4%`; `V3: 18.18%` vs `19.51%`, `P=19.8%`) — NOT added to production.
4. **SEBI 50:50 Collateral Correction (`₹15L–₹20L+`):** Updated roadmap to require **50% `LIQUIDCASE`/T-Bills (Cash-Equivalent) + 50% `V5A` Arbitrage MF/Equities (Non-Cash)** + `~₹50k` MTM cash buffer for 1-lot `NIFTY` Futures. **Research is now permanently frozen.**
