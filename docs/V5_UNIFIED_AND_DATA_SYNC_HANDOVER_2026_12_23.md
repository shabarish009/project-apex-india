# Project APEX-India — V5.0 Unified Audit & Local Data-Cache Handover Dossier (2026-12-23)

> **Purpose:** Complete, brutally honest handover of every single deliverable, verified number, failure, bug caught, and engineering decision from the 2026-12-23 V5 Unified + Data-Sync session so a fresh Antigravity session running locally on your personal computer can resume in seconds with zero lost context and zero Oracle VPS bottlenecks.
> **Governance:** Target budget `₹3,00,000` INR (Zerodha India) · Zero edits to Frozen v3.0 or Canonical v4.0 · Zero committed credentials, API keys, or PII · Always ask permission before spending paid credits (e.g., Databento).

---

## 1. Instant Local Quickstart (Personal Computer — Zero VPS Needed for Backtests)

All `105 MB` of canonical NSE Bhavcopy & Zerodha Kite `.parquet` caches from the Oracle VPS have been uploaded **100% losslessly** to a dedicated orphan branch **`origin/data-cache`** (`78c95b9`, every file `<= 40 MB`, `SHA256SUMS.txt` verified) so `main` stays tiny and fast.

On your personal computer, run:
```bash
git pull origin main
python3 scripts/sync_data_cache_from_github.py
```

This shallow-fetches `origin/data-cache`, automatically reassembles `nse_eq_bhavcopy_full_2015_2026.parquet` from its two `<= 40 MB` chunks (`.part00` + `.part01`), and verifies all 5 SHA-256 hashes in ~5 seconds:

| File in `data/nse_cache/` | Size | Verified SHA-256 Prefix | Contents |
| :--- | :---: | :---: | :--- |
| `nse_eq_bhavcopy_full_2015_2026.parquet` | 77.76 MB | `8deba2d4732d...` | `5.08M` complete official NSE EQ Bhavcopy rows (`3,908` symbols, `2015–2026`) |
| `kite_5m_statarb_30.parquet` | 16.52 MB | `a83ed6b8f42c...` | `1,054,672` Kite 5m bars (`2025–2026`, 29 liquid NSE stocks) |
| `kite_etfs_nb_bb_5m_2021_2026.parquet` | 9.90 MB | `c0ac1dbec06e...` | `442,433` Kite 5m bars (`NIFTYBEES`, `BANKBEES`, `NIFTY50`, `BANKNIFTY`, `2021-01-01 → 2026-12-23`) |
| `kite_diagonal_daily_2015_2026.parquet` | 0.76 MB | `6490e64543c5...` | Split-adjusted Kite daily ETF bars (`GOLDBEES`, etc.) |
| `nse_nifty50_index_2015_2026.parquet` | 0.04 MB | `36fb02556d19...` | Official NSE Nifty 50 index history (`2015–2026`) |

---

## 2. Verifiable Git Commit & Artifact Trail

| Ref / Commit | Scope | Key Files |
| :---: | :--- | :--- |
| `origin/data-cache` (`78c95b9`) | **100% Lossless VPS Data Cache** (`<= 40 MB` chunks + `SHA256SUMS.txt`) | `nse_cache/*.parquet`, `nse_eq_bhavcopy_full_2015_2026.parquet.part00/01`, `SHA256SUMS.txt` |
| `main` (`0ed0e33`) | **Canonical 4-Pod V5 Audit + 5m Kite Fetcher + Verified CSVs** | `research/run_india_canonical_4pod_v5_audit.py`, `scripts/fetch_kite_5m_pod3_etfs.py`, `results/india_canonical_4pod_v5_{audit,daily_returns,yoy}.csv` |
| `main` (`47f68d4`) | **One-Command Local Data Sync (`FETCH_HEAD` fix + end-to-end verified)** | `scripts/sync_data_cache_from_github.py` |
| `main` (`HEAD`) | **This Handover Dossier** | `docs/V5_UNIFIED_AND_DATA_SYNC_HANDOVER_2026_12_23.md` |

- **Immutable Baselines Untouched:** Zero edits to `research/run_india_final_frozen_unified_audit.py`, `research/run_india_canonical_4pod_v4_audit.py`, or any V3/V4 CSV artifacts.
- **Causality Perturbation Check (`kite_gold * 1.43` on `>= 2022-01-01`):** **`0.00e+00` (`PASS=True`)**.

---

## 3. Canonical Verified Results (`results/india_canonical_4pod_v5_audit.csv`)

Exact unified account-level [`IndiaFIFOTaxLedger(use_historical_rates=True)`](../src/india_tax_ledger.py) across Pods 1–4 + Pod 3 MTF lots + V5 Arbitrage MF lots, exact FIFO 15-day `0.25%` exit load, `0.005%` MF purchase stamp duty, `₹5,000` minimum sweep threshold, and **strict zero double-counting** in Unified (`free_cash_inr = eq_pre * (free_cash_w - actual_arb_w)` passed to `evaluate_pod3_ind_on_rip`).

### A. 10.5-Year Core (`2016–2026`, `0×` Leverage, `0%` MTF Reserve)
| Portfolio (`₹3,00,000` Start) | Pre-Tax CAGR | Vol | Pre ExSh *(Raw)* | Pre MDD | Pre `₹3L→` | **Post-Tax CAGR** | Post ExSh | Post MDD | **Post `₹3L→`** | Total Tax | Exit Load | Avg Arb % |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `Nifty 50 (10.5y)` | 12.09% | 16.11% | 0.40 *(0.79)* | -38.44% | ₹10.20L | 11.27% | — | -38.44% | ₹9.42L | — | — | — |
| `V3 Frozen Orig (0×)` | 17.57% | 15.56% | 0.72 *(1.12)* | -26.93% | ₹17.01L | — | — | — | — | — | — | — |
| `V3 Frozen Data-Corrected (0×)` | 18.16% | 15.53% | 0.75 *(1.15)* | -27.78% | ₹17.93L | — | — | — | — | — | — | — |
| `V4 Core T-2 (0% idle cash)` | 15.99% | 12.74% | 0.74 *(1.23)* | -21.60% | ₹14.71L | 12.64% | 0.50 | -23.39% | ₹10.75L | ₹2,09,224 | — | 0.00% |
| **`V5A Core Arb 6.85% (15d)`** | **18.30%** | **12.74%** | **0.89** *(1.38)* | **-17.98%** | **₹18.18L** | **14.62%** | **0.64** | **-20.21%** | **₹12.95L** | ₹2,54,324 | ₹3,931 | 28.94% |
| `V5B Core Arb 6.25% (15d)` | 18.09% | 12.74% | 0.88 *(1.37)* | -18.32% | ₹17.83L | 14.44% | 0.62 | -20.50% | ₹12.73L | ₹2,49,905 | ₹3,884 | 28.93% |
| `V5C Core Arb 6.85% (30d stress)` | 17.49% | 12.74% | 0.84 *(1.33)* | -19.28% | ₹16.88L | 13.68% | 0.57 | -21.58% | ₹11.85L | ₹2,41,470 | ₹58,371 | 28.93% |
| `V5D Core LIQUIDCASE 6.25% (50AA)` | 18.15% | 12.73% | 0.88 *(1.37)* | -18.16% | ₹17.93L | 14.25% | 0.61 | -20.78% | ₹12.50L | ₹2,60,276 | ₹0 | 28.93% |

- **Verdict (Core `0×` Lev):** **`V5A Core` is a strict dominant upgrade** over V4 Core (`+2.31%/yr` Pre-Tax, `+1.98%/yr` Post-Tax / `+₹2.20L`, `+0.15` Excess Sharpe, `+3.62%` shallower MDD, `0.00%` added vol, `P(>V4) = 100.0%`, `P(>V3 Corrected) = 94.0%`, wins `11/11` calendar years).

### B. 6-Year Unified (`2021–2026`, `+ Pod 3 MTF` with `25%` Free-Cash MTF Reserve)
| Portfolio (`₹3,00,000` Start) | Pre-Tax CAGR | Vol | Pre ExSh *(Raw)* | Pre MDD | Pre `₹3L→` | **Post-Tax CAGR** | Post ExSh | Post MDD | **Post `₹3L→`** | Total Tax | Exit Load | Avg Arb % | P3 Exec |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `Nifty 50 (6y)` | 10.83% | 14.16% | 0.36 *(0.80)* | -17.23% | ₹5.48L | 10.27% | — | -17.23% | ₹5.32L | — | — | — | — |
| `V3 Frozen Unified (+P3)` | 29.01% | 16.96% | 1.22 *(1.59)* | -14.75% | ₹13.32L | — | — | — | — | — | — | — | — |
| `V4 Unified T-2 (+P3, 0% cash)` | **26.04%** | 14.01% | **1.28** *(1.72)* | -14.69% | **₹11.63L** | **20.84%** | **0.96** | -16.01% | **₹9.08L** | ₹1,64,096 | — | 0.00% | 173/214 |
| **`V5A Unified Arb 6.85% (25% Res)`** | 25.64% | **13.81%** | 1.27 *(1.72)* | **-13.07%** | ₹11.41L | 20.51% | 0.95 | **-14.43%** | ₹8.94L | ₹1,58,692 | ₹3,641 | 8.06% | 173/214 |
| `V5B Unified Arb 6.25% (25% Res)` | 25.57% | 13.81% | 1.27 *(1.72)* | -13.14% | ₹11.38L | 20.46% | 0.95 | -14.50% | ₹8.92L | ₹1,58,333 | ₹3,633 | 8.06% | 173/214 |

- **Critical Quant Discovery (Unified `+ Pod 3 MTF`):** Capping liquid free cash at `25%` scales down dual-trigger `1.5×` Pod 3 rip days (which need `~33–38%` free cash including Zerodha's RMS cash buffer), producing a slight CAGR drag (`-0.40%/yr` Pre-Tax, `-0.33%/yr` Post-Tax, `P(>V4) = 41.0%`) in exchange for `+1.62%` shallower MDD (`-14.69% → -13.07%`) and lower vol (`14.01% → 13.81%`). Testing a `38%–40%` MTF reserve (sweeping only true bear-shield excess cash above dual-leg MTF margin) is the obvious next zero-overfit test locally.

---

## 4. Complete Year-on-Year Comparison (`results/india_canonical_4pod_v5_yoy.csv`, `2016–2026`, %)

| Year | Nifty 50 | V3 Orig | V3 DataFix | V4 Core Pre | V4 Core Post | **V5A Core Pre** | **V5A Core Post** | V3 Uni | V4 Uni Pre | V4 Uni Post | **V5A Uni Pre** | **V5A Uni Post** |
| :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **2016** | +8.99% | +12.64% | +12.02% | +10.16% | +9.77% | **+12.47%** | **+11.97%** | — | — | — | — | — |
| **2017** | +28.65% | +37.97% | +37.96% | +25.43% | +21.93% | **+27.87%** | **+23.96%** | — | — | — | — | — |
| **2018** | +3.15% | -12.08% | -12.08% | -11.22% | -13.18% | **-8.97%** | **-11.19%** | — | — | — | — | — |
| **2019** | +12.02% | -6.94% | -7.03% | -2.69% | -2.75% | **-0.94%** | **-1.21%** | — | — | — | — | — |
| **2020** | +14.90% | +28.20% | +36.46% | +29.75% | +29.02% | **+32.06%** | **+31.31%** | — | — | — | — | — |
| **2021** | +24.12% | +34.59% | +33.67% | +31.16% | +23.62% | **+33.98%** | **+25.59%** | +44.97% | +45.26% | +43.93% | **+42.50%** | **+41.10%** |
| **2022** | +4.33% | +22.65% | +22.69% | +14.51% | +10.75% | **+17.13%** | **+12.99%** | +30.84% | +21.22% | +15.00% | **+20.25%** | **+14.60%** |
| **2023** | +20.03% | +54.68% | +54.73% | +50.88% | +47.31% | **+53.18%** | **+49.09%** | +55.19% | +51.84% | +46.92% | **+52.36%** | **+47.39%** |
| **2024** | +8.80% | +19.29% | +19.31% | +17.36% | +9.67% | **+18.62%** | **+10.66%** | +23.34% | +19.61% | +11.56% | **+19.55%** | **+11.45%** |
| **2025** | +10.51% | +14.68% | +13.91% | +18.48% | +16.80% | **+20.49%** | **+18.52%** | +19.91% | +20.74% | +18.17% | **+20.65%** | **+18.00%** |
| **2026** | -2.31% | -0.42% | +0.57% | +0.48% | -4.87% | **+2.98%** | **-2.68%** | +2.13% | +0.37% | -5.55% | **+0.99%** | **-4.90%** |

---

## 5. Full Disclosure of Every Failure, Bug & Friction Point Encountered (Zero Concealment)

1. **Expired Zerodha Kite Access Token on VPS:** `/home/ubuntu/.apex_india_secrets.json` (from `2026-12-23T03:15:44Z`) returned `HTTP 403 TokenException`. Refreshed via Kite OAuth login + `exchange_kite_request_token()` on VPS at `2026-12-23T23:11:47Z`. *(Note: Kite tokens expire daily ~06:00 IST; only needed when pulling fresh live Kite data, not for local backtests.)*
2. **`exchange_kite_request_token()` Default Path Failure:** First call omitted `secrets_path=Path("/home/ubuntu/.apex_india_secrets.json")` and failed because `DEFAULT_EXTERNAL_SECRETS` resolved elsewhere. Fixed immediately by passing `secrets_path` explicitly.
3. **Cloud Devbox Outbound Block on `api.kite.trade`:** Attempting `/session/token` from the remote cloud devbox VM returned `HTTP 403 Forbidden` (sandbox proxy restricts outbound hosts). Solved by executing the Kite exchange & fetch on the Oracle VPS, then migrating all resulting `.parquet` files to GitHub `origin/data-cache`.
4. **Cloud Devbox Proxy `HTTP 401` on `uploads.github.com`:** `gh release create` created the release metadata via `api.github.com` but failed uploading binary assets to `uploads.github.com` (`401 Bad credentials`). Pivoted cleanly to the orphan `origin/data-cache` branch with `<= 40 MB` split chunks + `SHA256SUMS.txt` (works via standard `git` everywhere, zero bloat on `main`).
5. **`git archive origin/data-cache` Failure in First Sync Test:** After `git fetch --depth 1 origin data-cache`, single-branch clones store the fetched ref in `FETCH_HEAD`, not `origin/data-cache`. Fixed `scripts/sync_data_cache_from_github.py` to archive `FETCH_HEAD` and verified `5/5` SHA-256 checksums from a clean directory.
6. **Prior Draft Double-Counting Bug Caught & Fixed:** The previous session's `/tmp/run_v5_unified.py` did not deduct swept Arbitrage MF capital from `free_cash_inr` before calling `evaluate_pod3_ind_on_rip`. Fixing this in `research/run_india_canonical_4pod_v5_audit.py` prevented false CAGR inflation and surfaced the real `25%` MTF reserve scaling trade-off above.
7. **Slow Oracle VPS Compute (~7–8 min per full V5 audit):** Running 9 backtests on the Oracle VPS CPU dragged progress. Now completely eliminated—future research runs locally on your personal computer using `python3 scripts/sync_data_cache_from_github.py`.
8. **Minor Shell Escaping Glitches:** Hit Python `SyntaxError` twice using `\x27` inside `python3 -c` over SSH; switched to single-quoted heredocs (`<< 'EOF'`).

---

## 6. Recommended Next Steps for Fresh Local Antigravity Session

1. **Sync data locally in 5 seconds:** `git pull origin main && python3 scripts/sync_data_cache_from_github.py` and run `pytest -q` locally.
2. **Test `35%–40%` MTF Reserve Sweep in V5 Unified (Zero-Overfit Boundary Check):** Verify whether setting `mtf_reserve_w = 0.38` (or `0.40`, matching the true max dual-leg `1.5×` Pod 3 margin + RMS buffer) eliminates the `-0.40%/yr` Pod 3 scaling drag while still harvesting bear-shield arbitrage yield.
3. **Decide V5 Promotion & Virtual Broker Integration:**
   - **V5A Core (`0×` Lev):** Clear dominant upgrade (`18.30%` Pre-Tax / `14.62%` Post-Tax, `-17.98%` MDD).
   - **V5 Unified (`+ Pod 3 MTF`):** Only adopt if higher MTF reserve (`~38–40%`) proves strictly non-dilutive to Pod 3; otherwise keep V4 Unified (`26.04%` Pre / `20.84%` Post) as Unified champion.
4. **Remaining Roadmap Items:** (a) Non-distorted global/USD diversification (`DIAG_5C`) once capital scales beyond `₹3,00,000`, and (b) live paper-shadow execution telemetry via `src/apex_india_daemon.py` & `MaghaWon` terminal.
