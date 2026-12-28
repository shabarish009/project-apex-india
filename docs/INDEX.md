# Project APEX-India — Complete Repository & Research Index

This index organizes every document, production module, research audit, and verified result in `shabarish009/project-apex-india`.

---

## 1. Master Documentation (`docs/`)

| Document | Scope |
|---|---|
| **[`MASTER_AUDIT_AND_PRODUCTION_DOSSIER_2026_12_25.md`](MASTER_AUDIT_AND_PRODUCTION_DOSSIER_2026_12_25.md)** | **START HERE.** Complete end-to-end dossier: every success, every failure, 24-year untouched OOS (`2003–2026`), exact historical-tax buybacks, `p`-values / DSR / Bootstrap, CRO crisis & slippage audits, ChatGPT adversarial review & remediations, and live Oracle VPS state. |
| [`CLOUD_HANDOVER_2026_12_24.md`](CLOUD_HANDOVER_2026_12_24.md) | Dynamic 2D architecture, 9 non-negotiable live operational & tax rules, and Oracle VPS deployment state. |
| [`ADVERSARIAL_QUANT_AUDIT_2026_12_24.md`](ADVERSARIAL_QUANT_AUDIT_2026_12_24.md) | Independent adversarial audit of `APEX-LTCG-15`, Rights Issues, Micro-Caps, and Special-Situations Radar. |
| [`MASTER_CHRONICLE_FAILURES_SUCCESSES_V1_TO_V5.md`](MASTER_CHRONICLE_FAILURES_SUCCESSES_V1_TO_V5.md) | Complete chronological history of Rounds 1–20, prop-firm & intraday failure autopsies, and V1→V5 evolution. |
| [`CHATGPT_ADVERSARIAL_REVIEW_HANDOVER_2026_12_24.md`](CHATGPT_ADVERSARIAL_REVIEW_HANDOVER_2026_12_24.md) | Live-verified Zerodha Reality audit (`V3/V4/V5/Pod2-MTF/Dual-Metals`) and tariff verification. |
| [`V5_AND_INTRADAY_AUTOPSY_HANDOVER_2026_12_23.md`](V5_AND_INTRADAY_AUTOPSY_HANDOVER_2026_12_23.md) | `1.05M`-bar NSE 5m intraday stat-arb (`30/30` killed) and orderflow (`7/7` killed) autopsy. |
| [`REMOTE_DASHBOARD_ACCESS.md`](REMOTE_DASHBOARD_ACCESS.md) | Cloudflare Tunnel HTTPS + Passkey / WebAuthn remote access runbook. |

---

## 2. Live Production System (`src/` & `frontend/`)

| File | Responsibility |
|---|---|
| `src/apex_india_virtual_broker.py` | Stateful paper-shadow broker (`V5A_CORE`, `APEX_LTCG_15`, `PASSIVE_80_20`), SHA-256 hash-chained blotters, first-class `DYNAMIC_2D` NAV series. |
| `src/dual_demat_2d.py` | Dynamic 2D Account 1 ⇄ Account 2 engine, PAN-level `< ₹2L` guard, `Ex-Date − 4 NSE trading days` redeem calculator, PAN-wide Sec 70 STCL set-off, and cash-transfer ledger. |
| `src/india_tax_ledger.py` | Exact Indian FIFO tax ledger (`Sec 111A`, `Sec 112A`, `Sec 50AA`, `Sec 70–74` carry-forward, atomic `strict_lots=True` sell validation). |
| `src/special_situations_radar.py` | Daily `19:10 IST` NSE+BSE Tender Buyback Radar + `14:30 IST` Day-3 ASBA Mainboard IPO (`QIB >= 25×`) Radar with immutable PIT JSONL snapshots. |
| `src/pit_data_collector.py` | Daily `19:20 IST` zero-cost Point-in-Time institutional archiver (NSE SEBI PIT Insider, SAST Reg 29, Corporate Actions). |
| `src/apex_india_daemon.py` | 24/7 systemd scheduler with post-success slot persistence, bounded retries, Telegram listener, and holiday calendar. |
| `src/apex_india_dashboard.py` | Hardened HTTP/SSE server, WebAuthn Passkeys, `/api/state`, `/api/dual_demat/state`, `/api/ipo_radar`, and `execution_telemetry`. |
| `frontend/src/` | MaghaWon Private-Wealth Terminal (React 19 + TypeScript): 4 curated strategies (`V5A + Buybacks (2D)`, `V5A Core`, `APEX-LTCG-15`, `80/20 Passive`), Radar-gated logging, `AbortController` polling. |
| `scripts/backfill_forward_test_dec23.py` | Deterministic zero-lookahead forward-test alignment script (`2026-12-23` unified start). |
| `tests/` | `82/82` automated `pytest` invariants (`test_apex_india_3l_shadow.py` + `test_dual_demat_2d.py`). |

---

## 3. Research & Verification Scripts (`research/` → `results/`)

| Phase | Script | Verified Output |
|---|---|---|
| **Immutable Controls** | `run_india_final_frozen_unified_audit.py` *(DO NOT EDIT)* | Frozen V3.0 control baseline |
| **Immutable Controls** | `run_india_canonical_4pod_v4_audit.py` *(DO NOT EDIT)* | `results/india_canonical_4pod_v4_daily_returns.csv` |
| **V5 & Zerodha Reality** | `run_india_canonical_4pod_v5_audit.py` | `results/india_canonical_4pod_v5_daily_returns.csv` |
| **LTCG-15 & Events** | `run_india_adversarial_ltcg_and_events_audit.py` | Exact `₹3L` FIFO `APEX-LTCG-15` verification |
| **Orthogonal Round 1** | `run_india_orthogonal_championship_2026.py` | `results/india_orthogonal_championship_2026_summary.json` |
| **Orthogonal Round 2** | `run_india_orthogonal_championship_round2_2026.py` | `results/india_orthogonal_championship_round2_2026_summary.json` |
| **Historical Buyback Tax** | `run_india_buybacks_2012_2026_historical_tax_audit.py` | `results/india_buybacks_2012_2026_historical_tax_audit.json` |
| **Institutional `p`-Values** | `run_india_quant_significance_audit_2026.py` | `results/india_quant_significance_audit_2026.json` |
| **CRO Risk & Crises** | `run_india_cro_risk_and_stress_audit_2026.py` | `results/india_cro_risk_and_stress_audit_2026.json` |
| **Untouched 2008–14 OOS** | `run_india_untouched_oos_2008_2014.py` | `results/india_untouched_oos_2008_2014_summary.json` |
| **Full 24-Year OOS** | `run_india_full_24y_oos_2003_2026.py` | `results/india_full_2003_2014_oos_summary.json` |
