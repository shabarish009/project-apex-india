# Project APEX-India — Systematic ₹3,00,000 INR Multi-Pod Alpha Engine

> **Research Status:** Formally Closed (**14 Institutional Rounds** + Full Re-Audit Remediation, `12/12` pytest PASS)  
> **Governance:** Strict Prospective Shadow / Paper Only · Zero Live Orders · Zero Committed Credentials  
> **Canonical Official Indian Exchange Data Audited (`6.51M+` Rows, Zero Top-500 Truncation):**  
> `5,080,982` Complete NSE EQ Bhavcopy (`3,908` listed & delisted symbols, `2,959` days, `2015–2026`) + `541,800` NSE Physical Delivery % (`2020–2026`) + `323,082` Zerodha Kite 5m Executable ETFs (`NIFTYBEES`, `BANKBEES`, `JUNIORBEES`, `2021–2026`) + `215,345` Kite 5m Indices + `200,936` NSE UDiFF F&O Option Chains (`2024–2026`) + `137,855` SEBI PIT Insider Filings (`2020–2026`) + `10,832` NSE Participant OI (`2016–2026`)

See **[`docs/PROJECT_APEX_INDIA_GRANDMASTER_HANDOVER.md`](docs/PROJECT_APEX_INDIA_GRANDMASTER_HANDOVER.md)** for the complete 14-round audit chronicle, exact mathematical formulas, and the full post-audit engineering remediation log.  
See **[`docs/APEX_INDIA_V4_ADVERSARIAL_AUDIT_HANDOVER.md`](docs/APEX_INDIA_V4_ADVERSARIAL_AUDIT_HANDOVER.md)** for the complete v4.0 adversarial audit dossier (Rounds 15–20, every fault caught & corrected, exact Indian FIFO post-tax results, and open critique targets).

---

## Canonical Verified Performance (`results/india_final_frozen_unified_audit.csv`)

All figures below are mechanically reproduced by [`research/run_india_final_frozen_unified_audit.py`](research/run_india_final_frozen_unified_audit.py) on complete official NSE EQ & Index Bhavcopies (zero Top-500 truncation), exact `NEXT_OPEN` execution for equities, `GOLDBEES`, and Pod 2 `JUNIORBEES`, `₹15.93` DP charges, frozen `09:20 IST` real-ETF 5m Pod 3 under the real Zerodha Free-Cash MTF state machine, `0.00e+00` causality drift, **Pre-Tax**:

| Strategy (`₹3,00,000` Starting Capital, Pre-Tax) | **CAGR** | Vol | **Sharpe** | **Max DD** | **Calmar** | **`₹3L →`** | Status |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :--- |
| `Nifty 50 (2016–2026, 10.5y)` | 11.43% | 16.11% | 0.75 | -38.44% | 0.30 | ₹9.61L | Benchmark |
| `Pod 1 Complete Bhavcopy + NEXT_OPEN Gold (100%, 10.5y)` | 18.11% | 19.95% | 0.94 | -30.29% | 0.60 | ₹17.98L | Complete NSE EQ |
| `Pod 2 P4_SIP NEXT_OPEN (100%, 10.5y)` | 13.70% | 17.02% | 0.84 | -26.90% | 0.51 | ₹11.94L | `NEXT_OPEN` Verified |
| **`Core 70% P1 + 30% P2 NEXT_OPEN (2016–26, 10.5y, 0× Lev)`** | **17.51%** | **15.54%** | **1.12** | **-26.63%** | **0.66** | **₹17.02L** | **CANONICAL CORE** |
| `Core 70/30 NEXT_OPEN (2016–19)` | 6.29% | 13.77% | 0.51 | -23.93% | 0.26 | ₹3.81L | Subperiod 1 |
| `Core 70/30 NEXT_OPEN (2020–26)` | 24.43% | 16.45% | 1.41 | -15.04% | 1.62 | ₹13.41L | Subperiod 2 |
| `Nifty 50 (2021–2026, 6y)` | 10.79% | 14.16% | 0.79 | -17.23% | 0.63 | ₹5.46L | 6y Benchmark |
| `Core 70/30 NEXT_OPEN (2021–26, 6y, 0× Lev)` | 23.74% | 16.29% | 1.39 | -15.04% | 1.58 | ₹10.44L | 6y Core Overlap |
| **`Unified Frozen 09:20 Real-ETF Cash MTF (2021–26, 6y)`** | **29.01%** | **16.96%** | **1.59** | **-14.75%** | **1.97** | **₹13.32L** | **P3 FROZEN PROSPECTIVE** |

*Note: Round 14B (SEBI PIT Promoter Buying) is archived strictly as an **Independent challenger, no capital allocation**.*

---

## Verified 4-Pod v4.0 Upgrade (`results/india_canonical_4pod_v4_audit.csv`)

Mechanically reproduced by [`research/run_india_canonical_4pod_v4_audit.py`](research/run_india_canonical_4pod_v4_audit.py) (`0.00e+00` causality drift, zero edits to Frozen v3.0). Implements all ChatGPT adversarial audit fixes: **(1) Canonical `T-2 15:20 → T+5 15:20` clean VWAP for Pod 2 `JUNIORBEES`** (eliminating `09:15:00` freak opens without `T-3` shifting), **(2) `20%` Pod 4 `DIAG_5A` Pure Domestic Gold-INR** (`GOLDBEES > SMA126`, else cash), **(3) `0.0%` fictional yield on idle free MTF cash**, and **(4) ONE unified account-level historical-rate Indian FIFO Tax Ledger** across all 4 pods + Pod 3 lots (`15%→20%` STCG, `0%→10%→12.5%` LTCG, single shared annual exemption, exact Gold ETF regimes):

| Portfolio (`₹3,00,000` Start) | **Pre-Tax CAGR** | Vol | **Excess Sh** *(Raw Sh)* | **Max DD** | **Post-Tax CAGR** | **Post-Tax `₹3L →`** |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| `Nifty 50 (10.5y 2016–26)` | 12.07% | 16.12% | 0.40 *(0.79)* | -38.44% | 11.25% | ₹9.40L |
| `Frozen Core v3.0 Orig (10.5y, 0× Lev)` | 17.58% | 15.56% | 0.72 *(1.12)* | -26.93% | — | — |
| `Frozen Core v3.0 Data-Corrected (10.5y)` *(Gold split fixed)* | 18.06% | 15.53% | 0.74 *(1.15)* | -27.78% | — | — |
| **`Canonical 4-Pod Core v4.0 T-2 (10.5y, 0× Lev)`** | **15.90%** | **12.74%** | **0.73** *(1.22)* | **-21.60%** | **12.50%** | **₹10.60L** |
| `Nifty 50 (6y 2021–26)` | 10.79% | 14.16% | 0.35 *(0.79)* | -17.23% | 10.24% | ₹5.31L |
| `Frozen Unified v3.0 (+ Pod 3 MTF, 6y)` | 29.01% | 16.96% | 1.22 *(1.59)* | -14.75% | — | — |
| **`Canonical 4-Pod Unified v4.0 T-2 (+ Pod 3 MTF, 6y)`** *(173/214 P3 exec)* | **25.86%** | **14.01%** | **1.27** *(1.71)* | **-14.81%** | **20.55%** | **₹8.95L** |

---

## Repository Structure

```text
project-apex-india/
├── README.md                                            # Master overview & quickstart
├── docs/
│   └── PROJECT_APEX_INDIA_GRANDMASTER_HANDOVER.md       # ★ Complete 14-round chronicle & re-audit remediation log
├── src/
│   ├── nse_bhavcopy_loader.py                           # Official complete NSE EQ & Index Bhavcopy loader (zero Yahoo)
│   ├── apex_india_3l_shadow.py                          # Stateful v3.0 prospective shadow engine & SHA-256 ledger
│   ├── india_tax_ledger.py                              # Exact FIFO Indian Section 111A/112A tax & carry-forward ledger
│   └── data_loader.py                                   # Legacy macro/ETF cache (reconciliation only)
├── tests/
│   └── test_apex_india_3l_shadow.py                     # Automated institutional test suite (12/12 PASS)
├── research/
│   ├── build_nse_bhavcopy_security_master.py            # Complete official NSE EQ (5.08M rows) & Nifty 50 Index builder
│   ├── run_india_final_frozen_unified_audit.py          # ★ Single canonical reproducible unified audit script
│   └── ...                                              # Historical 14-round research & audit scripts
└── results/
    ├── india_final_frozen_unified_audit.csv             # ★ Canonical pre-tax performance table
    └── ...                                              # Historical round CSV outputs
```

---

## Quickstart

```bash
# 1. Run full 12-test institutional invariant suite (causality, stateful cadence, timestamp parity, MTF, tax ledger)
pytest -q

# 2. Reproduce the single canonical unified audit CSV on complete official NSE Bhavcopy data
python research/run_india_final_frozen_unified_audit.py

# 3. Generate today's stateful ₹3,00,000 prospective shadow order sheet directly from official NSE Bhavcopies (zero live orders)
python -m src.apex_india_3l_shadow --refresh-nse --capital-inr 300000 --nifty-id-ret 0.0085 --bn-id-ret 0.0120 --write-ledger
```
