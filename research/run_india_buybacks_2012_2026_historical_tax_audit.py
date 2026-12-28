"""
Project APEX-India — Full Regulatory-Era Tender Buyback Audit (2012-2026, 14 Years).

Tests SEBI `< ₹2,00,000` Fixed-Price Tender Buybacks from February 2012 (when SEBI introduced
the mandatory 15% Small-Shareholder Reservation) through December 2026 against our local
100% survivorship-free official NSE Bhavcopy caches (`2007-2014` + `2015-2026`).

Directly addresses adversarial P0 audit finding by computing BOTH:
  1. EXACT HISTORICAL TAX-LAW REPLAY (law effective on each deal's exit date):
     - Pre-Oct 2024 (Sec 115QA / pre-115QA): 0% tax in retail hands on accepted tender proceeds;
       unaccepted market sales taxed at 15.6% STCG (pre-Jul 2024) / 20.8% STCG (post-Jul 2024).
     - Oct 2024 -> Mar 2026 (Sec 2(22)(f)): 31.2% slab tax on GROSS accepted proceeds (brutal!).
     - Apr 2026+ (Finance Act 2026): 20.8% STCG on NET profit.
  2. FORWARD POST-BUDGET 2026 COUNTERFACTUAL (`20.8%` STCG on net profit applied uniformly).

Evaluated under both Ultra-Conservative Flat 20% and Realistic Crowd-Diluted (15% if Prem>30%, 35% if 12%-30%).
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import requests
from scipy import stats

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

HDR = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/126.0.0.0 Safari/537.36",
    "Accept": "application/json",
    "Referer": "https://www.chittorgarh.com/",
}


def _clean(s: Any) -> str:
    return re.sub(r"<[^>]+>", "", str(s or "")).strip()


def _fnum(s: Any) -> float:
    m = re.sub(r"[^0-9.\-]", "", _clean(s))
    try:
        return float(m) if m else 0.0
    except ValueError:
        return 0.0


def _pdate(s: Any) -> pd.Timestamp | None:
    txt = _clean(s)
    if not txt or txt in ("-", "TBA", "N/A"):
        return None
    try:
        ts = pd.to_datetime(txt, errors="coerce")
        if pd.isna(ts):
            return None
        return ts.tz_localize(None) if ts.tzinfo is not None else ts
    except Exception:
        return None


def fetch_chittorgarh_buybacks_2012_2026() -> list[dict[str, Any]]:
    import io

    all_rows: dict[tuple[str, str], dict[str, Any]] = {}
    for yr in range(2012, 2027):
        url = f"https://www.chittorgarh.com/report/latest-buyback-issues-in-india/80/tender-offer/?year={yr}"
        try:
            r = requests.get(url, headers=HDR, timeout=15)
            if r.status_code != 200:
                continue
            dfs = pd.read_html(io.StringIO(r.text))
            if not dfs:
                continue
            d = dfs[0].dropna(how="all")
            for _, row in d.iterrows():
                comp = _clean(row.iloc[0])
                rec_dt = _pdate(row.iloc[1])
                close_dt = _pdate(row.iloc[3]) if len(row) > 3 else None
                btype = _clean(row.iloc[4]).lower() if len(row) > 4 else ""
                offer_px = _fnum(row.iloc[5]) if len(row) > 5 else 0.0
                if "tender" not in btype or not comp or rec_dt is None or offer_px <= 0:
                    continue
                if rec_dt < pd.Timestamp("2012-02-01"):
                    continue
                k = (comp.upper(), str(rec_dt.date()))
                all_rows[k] = {
                    "company": comp,
                    "record_date": rec_dt,
                    "close_date": close_dt if close_dt is not None else (rec_dt + pd.Timedelta(days=35)),
                    "offer_px": offer_px,
                }
        except Exception:
            continue
    return list(all_rows.values())


def main() -> None:
    print("Loading 2007-2026 survivorship-free NSE Bhavcopy parquets...")
    p1 = pd.read_parquet(REPO / "data" / "nse_cache" / "nse_eq_bhavcopy_oos_2007_2014.parquet", columns=["date", "symbol", "close"])
    p2 = pd.read_parquet(REPO / "data" / "nse_cache" / "nse_eq_bhavcopy_full_2015_2026.parquet", columns=["date", "symbol", "close"])
    bhav = pd.concat([p1, p2], ignore_index=True)
    bhav["date"] = pd.to_datetime(bhav["date"])
    bhav = bhav.sort_values(["symbol", "date"]).drop_duplicates(["symbol", "date"], keep="last")
    cal = pd.DatetimeIndex(sorted(bhav["date"].unique()))
    by_sym = {sym: grp.set_index("date")["close"] for sym, grp in bhav.groupby("symbol")}

    # Load existing 2021-2026 symbol map + build fuzzy prefix matcher for 2012-2020
    existing_21_26 = pd.read_csv(REPO / "results" / "india_championship_edge1_tender_buybacks_2021_2026.csv")
    sym_map: dict[str, str] = {}
    for _, r in existing_21_26.iterrows():
        sym_map[str(r["company"]).upper().strip()] = str(r["symbol"]).upper().strip()

    all_syms = set(by_sym.keys())

    def match_sym(comp: str) -> str | None:
        cu = comp.upper().strip()
        if cu in sym_map:
            return sym_map[cu]
        toks = re.sub(r"[^A-Z0-9 ]", "", cu).split()
        if not toks:
            return None
        for cand in [toks[0], "".join(toks[:2])]:
            if cand in all_syms:
                return cand
        return None

    raw_bbs = fetch_chittorgarh_buybacks_2012_2026()
    print(f"Fetched {len(raw_bbs)} Tender Buyback records from Chittorgarh (2012-2026)")

    matched = []
    for bb in raw_bbs:
        sym = match_sym(bb["company"])
        if not sym or sym not in by_sym:
            continue
        ser = by_sym[sym]
        rec_dt = bb["record_date"]
        # Entry T-2 trading days before Record Date (T-1 before Ex-Date)
        pos_rec = cal.searchsorted(rec_dt, side="left")
        if pos_rec < 3 or pos_rec >= len(cal):
            continue
        entry_dt = cal[pos_rec - 2]
        exit_pos = min(len(cal) - 1, cal.searchsorted(bb["close_date"], side="left") + 7)
        exit_dt = cal[exit_pos]
        if entry_dt not in ser.index or exit_dt not in ser.index:
            continue
        entry_px = float(ser.loc[entry_dt])
        exit_px = float(ser.loc[exit_dt])
        offer_px = float(bb["offer_px"])
        if entry_px <= 0 or offer_px <= 0:
            continue
        prem_pct = (offer_px / entry_px - 1.0) * 100.0
        unacc_ret_pct = (exit_px / entry_px - 1.0) * 100.0
        # Filter out obvious symbol mismatches (>150% or <-50% premium)
        if prem_pct < -20.0 or prem_pct > 120.0:
            continue
        lock_days = max(15, int((exit_dt - entry_dt).days))
        matched.append(
            {
                "symbol": sym,
                "company": bb["company"],
                "year": int(entry_dt.year),
                "entry_date": str(entry_dt.date()),
                "exit_date": str(exit_dt.date()),
                "lock_days": lock_days,
                "entry_px": round(entry_px, 2),
                "offer_px": round(offer_px, 2),
                "exit_px": round(exit_px, 2),
                "premium_pct": round(prem_pct, 2),
                "unacc_ret_pct": round(unacc_ret_pct, 2),
            }
        )

    mdf = pd.DataFrame(matched).sort_values("entry_date").drop_duplicates(["symbol", "entry_date"]).reset_index(drop=True)
    print(f"Matched {len(mdf)} official NSE Tender Buybacks across 2012-2026 ({mdf['year'].min()} -> {mdf['year'].max()})")

    # Non-overlapping serial BB_GATE_12PCT deals
    serial = []
    last_exit = ""
    for _, r in mdf.iterrows():
        if float(r["premium_pct"]) < 12.0:
            continue
        if last_exit and str(r["entry_date"]) <= last_exit:
            continue
        last_exit = str(r["exit_date"])
        serial.append(r.to_dict())

    years_span = max(1.0, (pd.Timestamp(serial[-1]["exit_date"]) - pd.Timestamp(serial[0]["entry_date"])).days / 365.25) if serial else 1.0
    print(f"Non-overlapping BB_GATE_12PCT deals (2012-2026): N={len(serial)} over {years_span:.2f}y ({len(serial)/years_span:.2f}/yr)")

    results = {}
    for tax_mode in ("EXACT_HISTORICAL_TAX", "POST_BUDGET_2026_COUNTERFACTUAL"):
        results[tax_mode] = {}
        print(f"\n=== {tax_mode} (N={len(serial)} non-overlapping deals, {years_span:.2f}y) ===")
        for acc_lbl, acc_fn in [
            ("FLAT_20PCT", lambda p: 0.20),
            ("CROWD_DILUTED_15_35", lambda p: 0.15 if p > 30.0 else 0.35),
        ]:
            alphas = []
            for d in serial:
                cap = 185_000.0
                acc = acc_fn(float(d["premium_pct"]))
                acc_cost = cap * acc
                unacc_cost = cap * (1.0 - acc)
                acc_proceeds = acc_cost * (1.0 + float(d["premium_pct"]) / 100.0)
                unacc_proceeds = unacc_cost * (1.0 + float(d["unacc_ret_pct"]) / 100.0)
                charges = cap * 0.0040 + 15.34
                acc_gain = acc_proceeds - acc_cost
                unacc_gain = unacc_proceeds - unacc_cost
                net_pre = acc_gain + unacc_gain - charges

                ex_dt = pd.Timestamp(d["exit_date"])
                if tax_mode == "POST_BUDGET_2026_COUNTERFACTUAL":
                    tax = max(0.0, net_pre) * 0.208
                else:
                    if ex_dt < pd.Timestamp("2024-07-23"):
                        # Pre-Oct 2024: 0% tax in retail hands on accepted buyback; 15.6% STCG on unaccepted market gain
                        tax = max(0.0, unacc_gain) * 0.156
                    elif ex_dt < pd.Timestamp("2024-10-01"):
                        tax = max(0.0, unacc_gain) * 0.208
                    elif ex_dt < pd.Timestamp("2026-04-01"):
                        # Sec 2(22)(f) brutal regime: 31.2% slab tax on GROSS accepted proceeds
                        tax = acc_proceeds * 0.312 + max(0.0, unacc_gain) * 0.208
                    else:
                        tax = max(0.0, net_pre) * 0.208

                net_post = net_pre - tax
                arb_opp = cap * (0.0685 * (1.0 - 0.208)) * (float(d["lock_days"]) / 365.0)
                alphas.append(net_post - arb_opp)

            arr = np.array(alphas, dtype=float)
            ann_alpha = float(arr.sum() / years_span)
            wr = float((arr > 0).mean() * 100.0)
            t_stat, p_t = stats.ttest_1samp(arr, 0.0)
            _, p_w = stats.wilcoxon(arr)
            p_bin = float(stats.binomtest(int((arr > 0).sum()), len(arr), 0.5, alternative="greater").pvalue)
            rec = {
                "n_deals": len(arr),
                "deals_per_yr": round(len(arr) / years_span, 2),
                "win_rate_pct": round(wr, 1),
                "mean_alpha_per_deal_inr": round(float(arr.mean()), 0),
                "ann_alpha_over_arb_inr": round(ann_alpha, 0),
                "ann_alpha_pct_of_3l": round((ann_alpha / 300_000.0) * 100.0, 2),
                "t_stat": round(float(t_stat), 2),
                "p_ttest": round(float(p_t), 5),
                "p_wilcoxon": round(float(p_w), 5),
                "p_binomial": round(float(p_bin), 5),
            }
            results[tax_mode][acc_lbl] = rec
            print(
                f"  {acc_lbl:22s} | WR={rec['win_rate_pct']:5.1f}% | Mean=₹{rec['mean_alpha_per_deal_inr']:+,.0f}/deal | "
                f"AnnAlpha=₹{rec['ann_alpha_over_arb_inr']:+,.0f}/yr ({rec['ann_alpha_pct_of_3l']:+.2f}% of ₹3L) | "
                f"t={rec['t_stat']:4.2f} p_t={rec['p_ttest']:.5f} p_W={rec['p_wilcoxon']:.5f} p_Bin={rec['p_binomial']:.5f}"
            )

    out_path = REPO / "results" / "india_buybacks_2012_2026_historical_tax_audit.json"
    out_path.write_text(json.dumps({"years_span": round(years_span, 2), "matched_total": len(mdf), "results": results}, indent=2), encoding="utf-8")
    print(f"\nSaved 2012-2026 Tender Buyback audit -> {out_path}")


if __name__ == "__main__":
    main()
