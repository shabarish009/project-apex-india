# Project APEX-India — Systematic ₹3,00,000 INR Multi-Pod Alpha Engine

> **Research Status:** 12 Institutional Rounds Complete (`3/3` pytest PASS)  
> **Governance:** Strict Prospective Shadow / Paper Only · Zero Live Orders · Zero Committed Credentials  
> **Official Exchange Data Audited:** `215,345` Zerodha Kite Connect 5m bars (`2021–2026`) + `200,936` Official NSE UDiFF F&O Bhavcopy option rows (`2024–2026`) + `150`-stock Dynamic NSE Pool (incl. 25 fallen angels)

See **[`docs/PROJECT_APEX_INDIA_GRANDMASTER_HANDOVER.md`](docs/PROJECT_APEX_INDIA_GRANDMASTER_HANDOVER.md)** for the complete 12-round audit log, exact mathematical formulas, every killed myth, and the full adversarial critique checklist.

## Locked Unified Champion (`Top8 | P1 70%@1.00x + P2 30% + P3 1.5x`)
- **11.5-Year Core (`P1 + P2`, `0×` Leverage, `2015–2026`):** `25.38%` CAGR, `1.83` Sharpe, `-13.70%` Max DD, `100.0%` P(Beat Nifty50), `₹3L → ₹44.99L`.
- **6-Year Unified 3-Pod (`+ P3 IND_ON_RIP 1.5x`, `2021–2026`, Official Kite 5m):** `40.25%` CAGR, `2.39` Sharpe, `-11.11%` Max DD, `3.62` Calmar, `97.6%` P(Beat Core), `6/6` positive years (`2022: +21.9%`, `2026: +7.9%` vs Nifty `-2.2%`), `₹3L → ₹24.22L`.

## Quickstart
```bash
# 1. Run automated shadow engine & ledger integrity tests
pytest -q

# 2. Generate today's ₹3,00,000 prospective shadow order sheet (strictly zero live orders)
python -m src.apex_india_3l_shadow --capital-inr 300000 --nifty-id-ret 0.0085 --bn-id-ret 0.0120
```
