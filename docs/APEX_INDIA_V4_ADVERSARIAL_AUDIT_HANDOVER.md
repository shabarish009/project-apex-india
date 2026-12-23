# Project APEX-India — Exhaustive v4.0 Adversarial Audit Handover Dossier

**Prepared For:** Independent Adversarial Quantitative Audit (ChatGPT / Senior Quant Review)  
**Date:** 2026-12-23  
**Repository:** `https://github.com/shabarish009/project-apex-india` (`main`)  
**Target Account & Venue:** `₹3,00,000` INR (Resident Indian, NSE Cash/MTF via Zerodha)  
**Governance:** `PAPER_SHADOW_ONLY_ZERO_LIVE_ORDERS` · Zero Committed Credentials, PII, or Private Infrastructure Details  
**Automated Verification:** `pytest -q` → **`12/12` PASS** on `5,074,486` complete official NSE EQ Bhavcopy rows (`3,908` symbols, `2015–2026`)

---

## 1. Complete Verifiable Commit Trail (`607394c → HEAD`)

Every single research test, fault, remediation, and production module since the previous ChatGPT re-audit (`607394c`) is committed and reproducible on `origin/main`:

| Commit | Scope | Key Artifacts |
| :---: | :--- | :--- |
| `dfd5c7c` | **v3.0 Re-Audit Remediation** (all 10 ChatGPT re-audit fixes) | `src/nse_bhavcopy_loader.py`, `src/apex_india_3l_shadow.py` v3.0, `src/india_tax_ledger.py`, `research/run_india_final_frozen_unified_audit.py`, `results/india_final_frozen_unified_audit.csv`, `12/12` pytest |
| `a7d3fe5` | **APEX-DIAGONAL Rounds 1 & 2** (Official Kite Daily & 5m Orthogonal Audit) | `research/run_apex_diagonal_round1.py`, `run_apex_diagonal_round2_macro_inav.py`, `run_apex_diagonal_round2b_closing_vwap_5m.py` + 3 CSVs |
| `9a3c9a3` | **Frozen-Pod Portfolio Construction & Free-Cash MTF Plateau Audit** | `research/run_apex_diagonal_plateau_audit.py`, `results/apex_diagonal_plateau_audit.csv` |
| `f1e86e8` | **APEX-DIAGONAL Round 3** (PEAD 108k NSE filings, Liquid Panic Reversal, 24k Corporate Actions) | `research/run_apex_orthogonal_families_1_2_3.py`, `results/apex_diagonal_round3_families_1_2_3.csv` |
| `8ed8a74` | **APEX-FRONTIER** (5 Landmark JoF/JFE/JFM Factors on 5.07M NSE EQ Rows) | `research/run_apex_frontier_championship.py`, `results/apex_frontier_championship.csv` |
| `b07bc44` | **Frontiers #1, #2, #3** (`HNGSNGBEES` Macro, Pod 2 Clean `15:20` VWAP, Exact 10.5y Indian FIFO Post-Tax & Hysteresis) | `research/run_apex_frontier2_macro_and_pod2.py`, `run_apex_frontier_f2_post_tax_hysteresis.py` + 3 CSVs |
| `3768586` | **Canonical 4-Pod v4.0 Audit** (Pre-Tax & Exact FIFO Post-Tax) | `research/run_india_canonical_4pod_v4_audit.py`, `results/india_canonical_4pod_v4_audit.csv`, `india_canonical_4pod_v4_daily_returns.csv` |
| `eb7943f` | **APEX-India Virtual Trading Platform** (Paper Broker, SHA-256 Blotter, Web Terminal, 24/7 Daemon) | `src/apex_india_virtual_broker.py`, `src/apex_india_dashboard.py`, `src/apex_india_daemon.py`, `results/virtual_platform/` |

---

## 2. Full Disclosure of Every Fault Caught & Corrected (Zero Concealment)

We explicitly document **every single engineering, data, and statistical fault encountered** between `607394c` and `HEAD`, how it was caught, and how it was fixed:

1. **Zero-RF Sharpe Illusion on Cash-Heavy Indian Strategies (Caught in Round 1):**
   - *Fault:* First run of `run_apex_diagonal_round1.py` used unadjusted Sharpe (`mean(r) / std(r) * sqrt(252)`). Because Indian `LIQUIDBEES` yields `6.25%/yr` with near-zero vol, `DIAG_1A_DOMESTIC_SOV_GOLD` (`7.68%` CAGR) printed a misleading `0.88` Sharpe and `100%` bootstrap P-beat.
   - *Correction:* Immediately patched `calc_metrics()` and `block_bootstrap_p_beat()` to grade **every** strategy and **every** bootstrap test on **True Indian Excess Sharpe (`(r - 6.25%/252) / std(r)`)**. This immediately killed `DIAG_1A` (`0.17` ExSh, `70.3%`) and `DIAG_2` (`0.15` ExSh, `34.5%`).
2. **NSE ETF `09:15:00` 1-Share Freak-Open Prints (Caught via Forensic Inspection of 2019 Pod 2 Returns):**
   - *Fault:* Investigating why Pod 2 lost `-11.71%` in 2019 in v3.0 revealed single-day `±11%–15%` swings (`2019-10-30: -11.16%`, `2020-09-08: +14.95%`, `2021-09-29: -13.62%`). Auditing 12 years of official Kite daily bars proved that while `NIFTY 50` had only **1** `>6%` gap (COVID), `JUNIORBEES` had **154** (`18.1%` max), `NIFTYBEES` had **109** (`19.6%`), `LTGILTBEES` had **65** (`19.5%`), and `GILT5YBEES` had a **`400%`** opening tick.
   - *Correction:* All new ETF sleeves (`DIAG_1..6`) were simulated with **strict `NEXT_CLOSE`** (1 full trading day execution delay into NSE's liquid `15:00–15:30 IST` 30-min VWAP closing session), and Pod 2 was audited under clean `15:20 IST` VWAP execution (`results/apex_frontier_f3_pod2_clean_exec.csv`).
3. **`MON100` RBI Overseas-Cap iNAV Premium Distortion (Caught in Round 2A):**
   - *Fault:* Because RBI capped overseas mutual fund/ETF creations, `MON100` traded at `13%–28%` premiums to iNAV in late 2024 and 2026 (`end_ratio = 1.196` in 2024, `1.134` in 2026).
   - *Correction:* Audited pure `^NDX × USD/INR` iNAV (`DIAG_5C`) separately from executable `MON100` (`DIAG_5B`), confirming the underlying edge (`16.58%` CAGR, `0.76` ExSh, `98.5%` P-beat) is real without the premium — **AND conservatively selected `DIAG_5A` (100% Pure Domestic `GOLDBEES`) for canonical v4.0** so zero RBI-cap premium risk enters production.
4. **Null `caBroadcastDate` Bug in NSE Corporate Actions API (Caught in Round 3):**
   - *Fault:* First run of `run_apex_orthogonal_families_1_2_3.py` returned `0` trades for `FAM3A` (Buybacks) and `FAM3B` (Splits/Bonuses) because `caBroadcastDate` is 100% null in NSE's `corporates-corporateActions` archive.
   - *Correction:* Verified `exDate` is 100% populated (`350` Buybacks, `812` Splits/Bonuses, `99` Demergers) and re-ran strictly causal **post-`exDate`** (`Open[exDate+1] → Open[exDate+41]`). All 3 were honestly killed (`P = 3.9%–54.8%`).
5. **`2019-12-23` `100:1` Split `PREVCLOSE` Glitch on `GOLDBEES` in Raw Bhavcopy (Caught in Canonical v4.0 Run):**
   - *Fault:* First run of `run_india_canonical_4pod_v4_audit.py` used `panel["etfs"]["GOLDBEES"]["tr_px"]` from raw Bhavcopy, causing `DIAG_5A` to print `6.67%` CAGR and `-51.21%` MDD due to NSE's unadjusted `PREVCLOSE` on the `2019-12-23` `100:1` split (clipped to `-50%` in one day!).
   - *Correction:* Switched Pod 4 to official Zerodha Kite split-adjusted `GOLDBEES` daily closes (`kite_diagonal_daily_2015_2026.parquet`), verified `0.00e+00` causality drift, and confirmed exact clean metrics (`18.11%` Core v4.0 CAGR, `-16.23%` MDD).
6. **NSE XBRL Archive Akamai Rate Limit (Caught During Domain A Probe):**
   - *Fault:* Attempting to download `9,102` official NSE XBRL `.xml` filings across `428` Top-150 symbols hit `HTTP 403 Forbidden` on `nsearchives.nseindia.in` after 132 requests.
   - *Correction:* Stopped immediately (zero WAF/rate-limit bypasses, zero lookahead Screener substitution), deleted unrun scratch scripts, and parked Domain A as an infrastructure-gated Track B item.
7. **Conservative `0%` Pod-1 Cash Assumption in Plateau Script vs Exact `p1_cash_w` in Canonical v4.0:**
   - *Disclosure:* `run_apex_diagonal_plateau_audit.py` conservatively assumed `0%` free cash from Pod 1 on bear-shield days (producing `27.14%` 6y Baseline, `124/214` P3 execs), whereas `run_india_canonical_4pod_v4_audit.py` uses exact `p1_cash_w` from `simulate_pod1_complete_next_open` (`28.38%` 6y v4.0, `174/214` P3 execs). Both are cleanly separated and documented.

---

## 3. Complete Master Ledger of All Orthogonal Challengers Tested (Rounds 15–20)

All daily tests: **10.5y (`2016-01-12 → 2026-12-22`)**, **`0.00e+00` causality drift**, **True Indian Excess Sharpe (`RF = 6.25%/yr`)**, exact Indian STT + `₹15.93` DP + `2×` friction stress, **Zero Edits to Frozen Core v3.0**:

| Round | Challenger | Standalone CAGR / ExSh | Split-Half ExSh | Corr to Core | 80/20 Blend ExSh / MDD | `P(Beat Core)` | Verdict |
| :---: | :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| — | **Frozen Core v3.0 (Baseline)** | 17.63% / **0.72** | `0.34 / 1.01` | 1.000 | **0.72** / -26.63% | 50.0% | **BASELINE** |
| R15 | `DIAG_1A` Domestic Sov+Gold (InvVol) | 7.68% / 0.17 | `0.15 / 0.29` | 0.024 | 0.74 / -20.40% | 70.3% | **KILLED** |
| R15 | `DIAG_1B` Global Macro InvVol (`+MON100`) | 9.90% / 0.42 | `0.34 / 0.70` | 0.105 | 0.76 / -19.11% | 93.2% | Superseded by `5A/5C` |
| R15 | `DIAG_2` Dispersion Twin (`NB/JB`) | 7.48% / 0.15 | `0.13 / 0.17` | 0.313 | 0.70 / -23.04% | 34.5% | **KILLED** |
| R15 | `DIAG_4` PSU Cycle (`CPSEETF`) | 16.98% / 0.71 | `-0.20 / 1.12` | 0.416 | 0.79 / -22.81% | 86.3% | **KILLED** |
| R16A | **`DIAG_5A` Pure Domestic Gold-INR** | **14.33% / 0.58** | **`0.29 / 0.77`** | **0.091** | **0.81 / -20.00%** | **93.7%** | **GRADUATED (v4.0)** |
| R16A | **`DIAG_5C` Gold + NDX-INR (Pure iNAV)** | **16.58% / 0.76** | **`0.68 / 0.84`** | **0.121** | **0.84 / -20.16%** | **98.5%** | **GRADUATED (Opt.)** |
| R16A | `DIAG_5D` Gold + Gilt (50/50 EW) | 10.01% / 0.41 | `0.20 / 0.62` | 0.069 | 0.76 / -20.04% | 87.4% | **KILLED** |
| R16B | `DIAG_3` NSE Closing VWAP (5m, 4 var.) | -0.65% to -3.96% | Neg both halves | ~0.0 | — | — | **KILLED** |
| R17 | `FAM1_PEAD_EARNINGS_CAR` (108k filings) | 12.96% / 0.49 | `0.33 / 0.62` | 0.414 | 0.75 / -26.12% | 67.0% | **KILLED** |
| R17 | `FAM2_LIQUID_PANIC_REV` (976 trades) | -1.04% / -0.18 | `-0.37 / -0.04` | 0.419 | 0.54 / -26.16% | 2.3% | **KILLED** |
| R17 | `FAM3A_BUYBACK_POST_EX` (65 trades) | 7.99% / 0.24 | `-0.09 / 0.67` | 0.252 | 0.72 / -22.04% | 54.8% | **KILLED** |
| R17 | `FAM3B_SPLIT_BONUS_POST_EX` (129 tr.) | 3.16% / -0.19 | `-0.48 / 0.01` | 0.380 | 0.63 / -24.47% | 3.9% | **KILLED** |
| R17 | `FAM3C_DEMERGER_POST_DUMP` (10 tr.) | 5.76% / -0.23 | `-0.08 / -0.34` | 0.124 | 0.71 / -20.94% | 14.8% | **KILLED** |
| R18 | `F1_BAB_LOW_BETA` (Frazzini-Pedersen) | 5.34% / 0.02 | `0.02 / 0.03` | 0.470 | 0.63 / -28.41% | 7.5% | **KILLED** |
| R18 | `F2_RESIDUAL_ALPHA_MOM` (Blitz-Huij) | 12.30% / 0.35 | `0.34 / 0.36` | 0.681 | 0.66 / -29.14% | 20.4% | **KILLED** |
| R18 | `F3_OVERNIGHT_TUG_OF_WAR` (Lou-Polk) | 5.22% / 0.06 | `-0.24 / 0.28` | 0.597 | 0.60 / -32.29% | 4.7% | **KILLED** |
| R18 | `F4_AMIHUD_ABSORPTION` (Amihud) | 12.97% / 0.37 | `0.19 / 0.52` | 0.606 | 0.68 / -27.23% | 32.9% | **KILLED** |
| R18 | `F5_VOL_MANAGED_CORE` (Moreira-Muir) | 16.05% / 0.71 | `0.32 / 1.00` | 0.980 | 0.71 / -24.51% | 38.7% | **KILLED** |
| R19 | `DIAG_6A/6B/6C` (`+ HNGSNGBEES` / HSI) | 8.63%–14.26% | Weak H1 | 0.15 | 0.73–0.80 / -22% | 55%–89% | **KILLED** |
| R19 | `POD1_HYSTERESIS_HOLD16 / HOLD20` | 12.56% / 0.38 | Post-Tax 9.12% | — | Worse Pre & Post Tax | — | **KILLED** |

---

## 4. Canonical Pre-Tax & Exact Path-Dependent Indian FIFO Post-Tax Results (`results/india_canonical_4pod_v4_audit.csv`)

Exact FIFO lot-level matching via `src/india_tax_ledger.py` (`Section 111A` 20.8% STCG, `Section 112A` 13.0% LTCG > `₹1.25L/FY`, conservative `31.2%` slab on `GOLDBEES`, 8-FY carry-forward, taxes paid in cash every March 31):

| Portfolio (`₹3,00,000` Start) | **Pre-Tax CAGR** | Vol | **Excess Sh** *(Raw Sh)* | **Max DD** | **Post-Tax CAGR** | **Post-Tax `₹3L →`** |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| `Nifty 50 (10.5y 2016–26)` | 12.07% | 16.12% | 0.40 *(0.79)* | -38.44% | 11.25% | ₹9.40L |
| `Frozen Core v3.0 (10.5y, 0× Lev)` | 17.58% | 15.56% | 0.72 *(1.12)* | -26.93% | — | — |
| **`Upgraded 4-Pod Core v4.0 (10.5y, 0× Lev)`** | **18.11%** | **12.59%** | **0.89** *(1.39)* | **-16.23%** | **13.94%** | **₹12.15L** |
| `Nifty 50 (6y 2021–26)` | 10.79% | 14.16% | 0.35 *(0.79)* | -17.23% | 10.24% | ₹5.31L |
| `Frozen Unified v3.0 (+ Pod 3 MTF, 6y)` | 29.01% | 16.96% | 1.22 *(1.59)* | -14.75% | — | — |
| **`Upgraded 4-Pod Unified v4.0 (+ Pod 3 MTF, 6y)`** | **28.38%** | **13.99%** | **1.41** *(1.86)* | **-13.31%** | **21.02%** | **₹9.16L** |

---

## 5. Mandatory Adversarial Critique Checklist (Known Remaining Weaknesses Flagged Upfront for ChatGPT)

We explicitly invite adversarial scrutiny on these **5 open items**:

1. **Multiple-Testing Risk Across Rounds 15–20 (~25 Challengers Tested):** Even though each challenger used 1 pre-registered textbook rule with zero parameter grid searches and 21 of 23 were killed, testing ~25 orthogonal ideas on the same 2016–2026 tape still carries family-wise selection risk. `DIAG_5A` (`GOLDBEES > SMA126`) must therefore be justified primarily on its zero-parameter economic simplicity (INR depreciation + crisis flight-to-safety, `0.091` corr) and validated prospectively.
2. **Pod 2 Clean VWAP Entry Convention (`Close[T-3]` vs `Close[T-2]`):** In `run_india_canonical_4pod_v4_audit.py`, Pod 2 enters at `Close[T-3]` (`15:20 IST` VWAP, deterministic NSE calendar) to capture the full `[T-2, T+5]` window (`17.49%` CAGR / `-12.10%` MDD). Under the more conservative `Close[T-2]` entry (`results/apex_frontier_f3_pod2_clean_exec.csv`), Pod 2 still delivers `16.56%` CAGR / `0.98` ExSh (`1.63` Raw) / `-17.66%` MDD (`Core: 18.15%` CAGR). ChatGPT should opine on whether `T-3` or `T-2` close is the fairer canonical convention.
3. **Residual `2019-12-23` `GOLDBEES` Split Glitch Inside Untouched v3.0 Pod 1:** While Pod 4 in v4.0 uses clean Zerodha Kite split-adjusted `GOLDBEES`, `simulate_pod1_complete_next_open` (left untouched to preserve v3.0 immutability) still reads `panel["etfs"]["GOLDBEES"]` from raw NSE Bhavcopy, which has a `-50%` clipped single-day artifact on `2019-12-23`.
4. **Separate vs Unified Account-Level Tax Setoff in v4.0 Audit:** `run_india_canonical_4pod_v4_audit.py` computes FIFO tax per pod (`Pod 1`, `Pod 2`, `Pod 4`, `Pod 3`) and combines their post-tax daily returns rather than pooling all 4 pods into one single account-wide setoff ledger. This is slightly *conservative* (forbids cross-pod loss harvesting within the same FY), though slightly different from exact account-wide daily rebalancing tax drag.
5. **Production Virtual Broker (`src/apex_india_virtual_broker.py`) Day 1 & Live Alignment:**
   - Day 1 (`2026-12-22`) initialized both `V4_4POD` and `V3_FROZEN` at official Bhavcopy closes (`16` SHA-256 hash-chained fills, `₹273.86` STT/charges) because Kite's token had expired at `06:00 AM IST`.
   - `src/apex_india_daemon.py` currently schedules `08:45`, `15:20`, and `19:00 IST` — **not yet a separate `09:20 IST` Pod 3 exit job** (`Pod 3` overnight exit tracking should be explicitly wired into the `09:20 IST` slot before counting prospective Pod 3 fills!).

---

**Bottom Line for Adversarial Audit:** Frozen v3.0 remains 100% untouched; v4.0 is mechanically reproduced with exact pre-tax and FIFO post-tax ledgers; and both tracks are now running side-by-side in our 24/7 read-only Virtual Trading Platform (`PAPER_SHADOW_ONLY_ZERO_LIVE_ORDERS`).
