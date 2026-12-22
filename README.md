# Project APEX-India — Systematic ₹3,00,000 INR Multi-Pod Alpha Engine

> **Research Status:** Formally Closed (**14 Institutional Rounds**, `6/6` pytest PASS)  
> **Governance:** Strict Prospective Shadow / Paper Only · Zero Live Orders · Zero Committed Credentials  
> **Official Indian Exchange Data Audited (`2.91M+` Rows):**  
> `1,479,000` NSE EQ Bhavcopy (`2,968` listed & delisted stocks, `2015–2026`) + `541,800` NSE Physical Delivery % (`2020–2026`) + `323,082` Zerodha Kite 5m Executable ETFs (`NIFTYBEES`, `BANKBEES`, `JUNIORBEES`, `2021–2026`) + `215,345` Kite 5m Indices + `200,936` NSE UDiFF F&O Option Chains (`2024–2026`) + `137,855` SEBI PIT Insider Filings (`2020–2026`) + `10,832` NSE Participant OI (`2016–2026`)

See **[`docs/PROJECT_APEX_INDIA_GRANDMASTER_HANDOVER.md`](docs/PROJECT_APEX_INDIA_GRANDMASTER_HANDOVER.md)** for the complete 14-round audit chronicle, exact mathematical formulas, every killed myth, and the full independent audit remediation log.

---

## Final Verified Performance (100% Survivorship-Free, `NEXT_OPEN` + `₹15.93` DP, Real Zerodha Free-Cash MTF, Pre-Tax)

| Strategy (`₹3,00,000` Starting Capital) | **CAGR** | Vol | **Sharpe** | **Max DD** | **Calmar** | **`₹3L →`** | Status |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :--- |
| `Nifty 50 (2016–2026, 10.5y)` | 11.48% | 16.12% | 0.76 | -38.44% | 0.30 | ₹9.65L | Benchmark |
| **`Core P1+P2 (2016–2026, 10.5y, 0× Lev)`** | **18.72%** | **14.15%** | **1.28** | **-24.98%** | **0.75** | **₹18.99L** | **VERIFIED SURVIVORSHIP-FREE** |
| `Core P1+P2 (2021–2026, 6y, 0× Lev)` | 25.99% | 14.72% | 1.64 | -15.38% | 1.69 | ₹11.59L | 6y Overlap |
| **`Unified P1+P2+P3 Real ETF & Cash MTF (2021–26)`** | **28.48%** | **15.10%** | **1.74** | **-14.16%** | **2.01** | **₹12.99L** | **P3 FROZEN PROSPECTIVE** |

---

## Repository Structure

```text
project-apex-india/
├── README.md                                            # Master overview & quickstart
├── docs/
│   └── PROJECT_APEX_INDIA_GRANDMASTER_HANDOVER.md       # ★ Complete 14-round audit chronicle & remediation log
├── src/
│   ├── data_loader.py                                   # NSE macro/ETF cache (with 2019-12-23 split repair & <100% guard)
│   └── apex_india_3l_shadow.py                          # Hardened prospective shadow engine (v2.1) & SHA-256 ledger
├── tests/
│   └── test_apex_india_3l_shadow.py                     # Automated institutional test suite (6/6 PASS)
├── research/                                            # All 14 reproducible championship, Bhavcopy & audit scripts
└── results/                                             # All machine-readable CSV outputs across all 14 rounds
```

---

## Quickstart

```bash
# 1. Run full automated causality, Zerodha free-cash MTF, leverage-cap & SHA-256 ledger test suite (6/6 PASS)
pytest -q

# 2. Generate today's ₹3,00,000 prospective shadow order sheet (strictly zero live orders)
python -m src.apex_india_3l_shadow --capital-inr 300000 --nifty-id-ret 0.0085 --bn-id-ret 0.0120
```
