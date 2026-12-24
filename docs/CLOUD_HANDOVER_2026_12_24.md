# Project APEX-India — Complete Master Handover & Cloud Continuation Guide (2026-12-24)

> **Repo:** `https://github.com/shabarish009/project-apex-india` (`main`) · **Capital:** `₹3,00,000` INR (Resident Indian, Zerodha + optional Zero-AMC 2nd Demat)  
> **Verification:** **`67/67` automated pytest invariants PASS** · `tsc -b` + `vite build` **0 errors** · Live on Oracle Cloud VPS (`132.226.191.11`) with both `apex-india-dashboard.service` & `apex-india-daemon.service` `active` · Zero edits to Frozen V3.0 or Canonical V4.0 · Zero committed credentials/PII.

---

## 1. Complete History: What Failed, What Survived & Why

### A. Everything We Tried & Honestly Killed
1. **Prop-Firm & Intraday Trading (25 Prior Repos + `1.05M` Kite 5m NSE Bars):**
   - Retail ORB, ICT/CRT, FX RSI, Binance orderflow (`148M` ticks, 0 survivors), NSE 29-stock stat-arb (30/30 negative even at `0 bps`), 7/7 NSE orderflow families (`+9` to `+14 bps` gross vs `11.17 bps` MIS friction).
   - **Law:** NIFTY intraday drift (`2021–26`) is `-4.44%/yr` vs overnight `+15.80%/yr`. Fixed retail friction + HFT competition + absorbing prop-firm drawdown barriers destroy intraday edges.
2. **Rounds 15–20 Academic & Event Challengers (23/25 Killed):**
   - PEAD, BAB, Residual Momentum, Amihud, Vol-Managed Core, Panic Reversal, Dispersion, PSU Cycle, HSI, Hysteresis — all killed net of Indian costs & `6.25%` RF. Only `GOLDBEES` crisis alpha survived.
3. **Zerodha Reality & Adversarial Audit Kills:**
   - **Unified `LIQUIDCASE` (`17.58%`) & JIT `LIQUIDCASE` (`17.42%`):** Killed vs `V4 Unified 0% sweep` (`17.68%`) due to `31.2%` Sec 50AA tax + ETF spread/DP + `20%` EPI Pod 3 scaling.
   - **Pod 2 `1.5×`/`2.0×` MTF on `JUNIORBEES` & Dual Metals (`GOLD + SILVER`):** Killed (worse Sharpe & deeper MDD).
   - **Pod 3 MTF (`IND_ON_RIP`, `N=272`):** Demoted to shadow control (`t = 1.44, p = 0.15`; `83.8%` of 6y P&L in 2021 alone; Friday/pre-holiday legs `-1.9 bps` due to 3-night MTF interest; forfeits `+1.86%/yr` of `V5A` Arbitrage MF carry).
   - **Weekday-Only Pod 3 MTF (`16.88%` V4 / `18.18%` V3):** Killed (`P = 19.8%–30.4%`).
   - **NSE Rights Issues (`N=225`, `2016–2026`):** Killed (`caBroadcastDate` missing for pre-ex lookahead safety; Ex-Day `-9.57%`, Post-Ex `[T+1→T+10]` `-4.08%`, `WR 26.9%`).
   - **Micro-Cap `Rank 201–500` Momentum (Price-Only `8.98%` & `+Pos PEAD` `9.99%` 10.5y / `9.22%` 6y, `-66.5%` MDD):** Killed — without paid point-in-time balance-sheet/FCF/promoter-pledge data, `Rank 201–500` is strictly inferior to `Rank 31–200`.
   - **`APEX-LTCG-15` + Quarterly `Nifty > SMA200` Bear Gate (`10.74%` 10.5y):** Killed (misses V-bottoms).

### B. The 3 Structural Edges That Survived Brutal Reality
1. **`#1 · APEX-LTCG-15` (`0×` Lev, 4×/yr Pre-Open):** `80%` Top-15 EW 12-1 Mom (`Rank 31–200`) + `20%` Passive `GOLDBEES`, strict `366d` LTCG winner lock (`0` STCG sells; exploits `₹1.25L/yr` `0%` Sec 112A shield) + immediate STCL loser harvest. **`16.55%` (10.5y) / `24.92%` (6y) Post-Tax**, flat `Top-12/15/20` plateau, `-36.2%` MDD.
2. **`#2 · V5A Core` (`0×` Lev, NO Pod 3, `6.85%` Arbitrage MF Sweep):** `56%` Pod 1 + `24%` Pod 2 + `20%` Pod 4 + idle cash (`~29%` avg) swept into equity-taxed Arbitrage MF. **`14.37%` (10.5y) / `18.72%` (6y) Post-Tax** (real single-ISIN `GOLDBEES` FIFO), `-15.3%` to `-20.1%` MDD.
3. **`#3 · Special-Situations Radar` (Post-Budget 2026 Bolt-On):** Finance Act 2026 (effective Apr 1, 2026) reversed Sec 2(22)(f) back to `20.8%` STCG on net profit for retail while penalizing promoters (`22%–30%`). Automated `19:10 IST` daily scan + `/radar` Telegram command for `< ₹1.85L` Fixed-Price Tender Buybacks (`Delta >= 12%`, `p_est >= 45%`) + index-exclusion demerger spin-offs.

---

## 2. Finalized Optimal Architecture for `₹3,00,000` INR (`Dynamic 2D`)

Tested Static 2-Demat, Static 3-Demat (idle Radar cash), and Dynamic `2+1` / `2D` capital-recycling setups across 10.5y and 6y:
- **#1 Winner at `₹3,00,000` — `Dynamic 2D` (`100% V5A Core` in Demat 1 + `Special-Situations Radar` in Demat 2 with `₹0` permanent idle cash):**
  - **10.5-Year Backtest (`2016–2026`):** **`17.52%` Post-Tax CAGR**, `0.82` ExSh (`1.30` Raw), **`-15.29%` MDD**, `₹3L → ₹16.93L` (vs Nifty `₹9.42L`).
  - **6-Year Backtest (`2021–2026`):** **`22.28%` Post-Tax CAGR**, `1.07` ExSh (`1.52` Raw), **`-15.30%` MDD**, `₹3L → ₹9.74L` (vs Nifty `₹5.32L`).
  - **Realistic Forward OOS Expectation:** **`14.5%–18.0%` Post-Tax CAGR** (`-15% to -22%` MDD) with `2–4` Radar deals/yr; quiet-year floor `11.5%–14.0%`.
  - **Future Scaling:** At `₹5L–₹6L+`, add `APEX-LTCG-15` in a 3rd Demat (`40% LTCG / 60% V5A + DynRadar`). At `₹15L–₹20L+`, SEBI's 50:50 cash-collateral rule unlocks pledged F&O overlays.

### 9 Non-Negotiable Live Operational & Tax Rules
1. **Separate Demats (BO IDs)** eliminate CBDT Circular 768 FIFO collision.
2. **SEBI `₹2,00,000` Buyback Quota is PAN-Level:** Cross-check Demat 1 Pod 1 holdings before buying in Demat 2 (`max_safe = min(₹1.85L, ₹1.95L - Demat1_Overlap)`).
3. **Yield Pod 2 (`24%` `JUNIORBEES`) to Radar** if a qualifying buyback overlaps `[T-2, T+5]`.
4. **Redeem Arbitrage MF `4–5` trading days before Ex-Date** (`T+2/T+3` bank transfer lead time).
5. **Use SoA mode (`₹0` DP) & a `15d` exit-load Arbitrage MF** (Coin Demat charges `₹15.93` DP per redemption).
6. **Use a Zero-AMC broker for Demat 2** (BSDA `₹0` AMC applies to only one Demat per PAN).
7. **Sell 100% of unaccepted buyback shares immediately on return** (harvests STCL to offset STCG; never cross **March 31 FY boundary**).
8. **Execute Pod 1 weekly rebalances in NSE Pre-Open (`09:00–09:07` AMO/limit)** and verify fills at `09:16 IST`.
9. **Pay Quarterly Advance Tax** (`15 Jun / 15 Sep / 15 Dec / 15 Mar`) to avoid Sec 234B/234C interest.

---

## 3. Current Production & Codebase State (Oracle VPS @ `c8a28a1`)

- **Live Services (`132.226.191.11`, state in `/home/ubuntu/apex_live_state`):**
  - `apex-india-dashboard.service`: `active` (Node 20 installed, `frontend/dist` built cleanly with 0 TS errors).
  - `apex-india-daemon.service`: `active` (5 parallel shadow tracks synced from `2026-12-22` + `19:10 IST` / `/radar` alerts).
- **Recent Major Implementation & Bug Fixes (`67/67` pytest PASS):**
  - Built `src/dual_demat_2d.py` (PAN-level ₹2L guard across Demat 1 + Demat 2, March 31 FY warning, `T+2` deadline, Quarterly Advance Tax, SHA-256 hash-chained blotter) + APIs in `src/apex_india_dashboard.py`.
  - Built `frontend/src/components/DualDematCockpit.tsx` (Today's Action Banner, Visual Demat 1 ⇄ Demat 2 Flow Bridge, 1-click Radar Pre-Fill, Deal Logger & Settlement) + `Single Demat` | `Dual Demat 2D` switcher in `App.tsx`.
  - Fixed **CRITICAL** Weekly Crash Shield key bug (`weekly_regime_refresh`), `ARB_FUND_V5` brokerage/DP & daily churn, `V3_FROZEN` non-rebalance churn, Radar-to-Dual-Demat metadata schema, `VP_DIR` EOD GitHub backup path, and `nse_holidays_override.json` auto-loader.

---

## 4. Immediate Next Task (UX Simplification)

The user noted that MaghaWon currently feels like **engineer UI** (too many topbar switches + sidebar stays visible in Dual Demat mode + quant jargon like `Pod 1/2/4`, `[T-2, T+5]`).
- **Next Goal:** Simplify MaghaWon into **2 crystal-clear workspaces** in the sidebar:
  1. **`My Portfolio (Dual Demat)`** — Plain-English daily view (Total Value, 1-line "All clear / Action needed" banner, Account 1 Zerodha vs Account 2 Buybacks in plain English, Upcoming Buyback Alerts).
  2. **`Shadow Lab (5 Tracks)`** — Moves the 5 shadow tracks (`LTCG-15`, `V5A`, `V4`, `V3`, `80/20`), Ledger, Tax, and Kite & Ops neatly into one lab view.
