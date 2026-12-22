"""
Project APEX-DIAGONAL — Round 3: Pre-Registered Institutional Families 1, 2, and 3 Championship.

Tests 5 genuinely orthogonal, non-momentum Indian alpha mechanisms on 100% COMPLETE,
SURVIVORSHIP-FREE Official NSE Data (ZERO Yahoo, ZERO Top-500 truncation, ZERO edits to Frozen Core):
  - 5.08M-row Complete Official NSE EQ Bhavcopy (2015-2026)
  - 108,951 Official NSE Quarterly Financial Results (point-in-time `exchdisstime`, 2016-2026)
  - 24,591 Official NSE Corporate Actions (350 Buybacks, 99 Demergers, 387 Splits, 434 Bonuses)

Pre-Registered Challengers (1 exact textbook rule each, ZERO parameter sweeps):
  - FAM1_PEAD_EARNINGS_CAR    : Official NSE Earnings Reaction Day (CAR > +5% & Vol > 2x 60d med)
                                in Top-200 liquid stocks -> NEXT_OPEN entry, 40d hold (1/10 slot).
  - FAM2_LIQUID_PANIC_REV     : Top-100 liquid stocks above SMA200 with 3d panic drop < -7% ->
                                NEXT_OPEN entry, 5d hold (1/5 slot).
  - FAM3A_BUYBACK_PRE_EX      : Official NSE Buybacks (Top-200) -> NEXT_OPEN after caBroadcastDate
                                to Open[exDate] (avoids Oct-2024 Sec 2(22)(f) tender tax!).
  - FAM3B_SPLIT_BONUS_PRE_EX  : Official NSE Splits & Bonuses (Top-200) -> NEXT_OPEN after
                                caBroadcastDate to Open[exDate] (retail accessibility rush).
  - FAM3C_DEMERGER_POST_DUMP  : Official NSE Demergers (Top-200) -> Open[exDate+5] to Open[exDate+45].

Hard Institutional Gates (ALL must pass or challenger is KILLED):
  1. Exact NEXT_OPEN execution (W_prev earns r_co, transition at Open[t] pays 17.5 bps/side + ₹15.93 DP,
     W_new earns r_oc + idle cash RF_DAILY = 6.25%/252).
  2. Causality Perturbation Gate: max_abs_diff == 0.00e+00.
  3. True Indian Excess Sharpe (r - 6.25%/252) > 0.25 in BOTH halves (2016-2020 AND 2021-2026).
  4. Correlation < 0.35 to Frozen Core v3.0.
  5. Block-bootstrap P(80/20 Blend Excess Sharpe > Core Excess Sharpe) >= 90% AND survives 2x friction (70 bps RT).
"""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from src.nse_bhavcopy_loader import CACHE_DIR, load_complete_bhavcopy_panel, load_nifty50_official
from research.run_apex_diagonal_round1 import (
    CORE_DAILY,
    DP_CHARGE_INR,
    RF_DAILY,
    START_CAPITAL_INR,
    block_bootstrap_p_beat,
    calc_metrics,
)

FIN_PARQUET = CACHE_DIR / "nse_financial_results_2016_2026.parquet"
CA_PARQUET = CACHE_DIR / "nse_corporate_actions_2016_2026.parquet"
OUT_CSV = REPO / "results" / "apex_diagonal_round3_families_1_2_3.csv"

STOCK_ONE_WAY_COST = 0.00175  # 17.5 bps/side = 35 bps RT (exact Indian cash equity friction)


def simulate_event_slots_next_open(
    panel: dict[str, Any],
    events: list[tuple[int, int, int]],  # (entry_idx, exit_idx, sym_idx)
    max_slots: int,
    one_way_cost: float = STOCK_ONE_WAY_COST,
    dp_inr: float = DP_CHARGE_INR,
    start_cap_inr: float = START_CAPITAL_INR,
) -> tuple[pd.Series, int]:
    """
    Strictly causal NEXT_OPEN event-slot portfolio simulator:
      - Each event (entry_i, exit_i, sym_j) enters at Open[entry_i] and exits at Open[exit_i].
      - Fixed slot weight = 1.0 / max_slots per active position (total equity weight <= 1.0).
      - Idle cash earns RF_DAILY (LIQUIDBEES 6.25%/yr).
      - Exact friction: one_way_cost on buys/sells + ₹15.93 DP per sell.
    """
    cal = panel["cal"]
    n_days = len(cal)
    co_mat = panel["r_co"].fillna(0.0).values
    oc_mat = panel["r_oc"].fillna(0.0).values
    raw_c = panel["raw_c"].values
    n_syms = co_mat.shape[1]

    # Index events by entry_idx
    entries_by_day: dict[int, list[tuple[int, int]]] = {}
    for en_i, ex_i, sj in events:
        if 0 < en_i < n_days and ex_i > en_i:
            entries_by_day.setdefault(en_i, []).append((min(ex_i, n_days - 1), sj))

    slot_w = 1.0 / float(max_slots)
    W_prev = np.zeros(n_syms, dtype=np.float64)
    active_holds: dict[int, int] = {}  # sym_j -> exit_idx
    eq = float(start_cap_inr)
    daily_r = np.zeros(n_days, dtype=np.float64)
    n_trades = 0

    for i in range(1, n_days):
        # 1. Overnight Close[i-1] -> Open[i] earned by W_prev
        r_on = float(np.dot(W_prev, co_mat[i]))

        # 2. Exits at Open[i]
        to_remove = [sj for sj, ex_i in active_holds.items() if i >= ex_i or np.isnan(raw_c[i - 1, sj])]
        for sj in to_remove:
            del active_holds[sj]

        # 3. Entries at Open[i] (up to max_slots)
        for ex_i, sj in entries_by_day.get(i, []):
            if sj in active_holds:
                active_holds[sj] = max(active_holds[sj], ex_i)
            elif len(active_holds) < max_slots:
                active_holds[sj] = ex_i
                n_trades += 1

        W_new = np.zeros(n_syms, dtype=np.float64)
        for sj in active_holds:
            W_new[sj] = slot_w

        # 4. Friction at Open[i]
        dW = W_new - W_prev
        to = float(np.abs(dW).sum())
        n_sells = int((dW < -1e-6).sum())
        cost = to * one_way_cost + (n_sells * dp_inr) / max(eq, 50_000.0)

        # 5. Intraday Open[i] -> Close[i] earned by W_new + RF on idle cash
        cash_w = max(0.0, 1.0 - float(W_new.sum()))
        r_id = float(np.dot(W_new, oc_mat[i])) + cash_w * RF_DAILY

        r_day = (1.0 + r_on) * (1.0 - cost) * (1.0 + r_id) - 1.0
        daily_r[i] = r_day
        eq *= (1.0 + r_day)
        W_prev = W_new

    return pd.Series(daily_r, index=cal), n_trades


def build_events_fam1_pead(panel: dict[str, Any], nifty: pd.Series, fin_df: pd.DataFrame) -> list[tuple[int, int, int]]:
    cal = panel["cal"]
    cal_idx = {pd.Timestamp(d).normalize(): i for i, d in enumerate(cal)}
    syms = list(panel["r_cc"].columns)
    sym_idx = {s: j for j, s in enumerate(syms)}

    r_cc = panel["r_cc"]
    raw_c = panel["raw_c"]
    tval = panel["tval"]

    med_tval = tval.rolling(60, min_periods=40).median().shift(1)
    base_ok = raw_c.shift(1).notna() & (raw_c.shift(1) >= 50.0)
    liq_rank = med_tval.where(base_ok).rank(axis=1, ascending=False)
    top200 = (liq_rank <= 200)
    n_ret = nifty.reindex(cal).pct_change(fill_method=None).fillna(0.0)

    # Parse exact point-in-time dissemination timestamp
    ts_str = fin_df["exchdisstime"].fillna(fin_df["broadCastDate"]).fillna(fin_df["filingDate"])
    ts = pd.to_datetime(ts_str, format="mixed", dayfirst=True, errors="coerce")
    sub = fin_df.assign(ts=ts).dropna(subset=["ts", "symbol"])
    sub = sub[sub["symbol"].isin(sym_idx)]

    cal_arr = cal.values
    events: list[tuple[int, int, int]] = []
    seen = set()

    for sym, t in zip(sub["symbol"].values, sub["ts"].values):
        t_pd = pd.Timestamp(t)
        d_norm = t_pd.normalize()
        # If disseminated AFTER 15:30 IST, reaction day is the NEXT trading day
        after_close = (t_pd.hour > 15) or (t_pd.hour == 15 and t_pd.minute >= 30)
        if d_norm in cal_idx and not after_close:
            react_i = cal_idx[d_norm]
        else:
            pos = int(np.searchsorted(cal_arr, np.datetime64(d_norm), side="right"))
            if pos >= len(cal_arr):
                continue
            react_i = pos

        if react_i < 255 or react_i + 1 >= len(cal_arr):
            continue
        sj = sym_idx[sym]
        key = (react_i, sj)
        if key in seen:
            continue
        seen.add(key)

        if not bool(top200.iloc[react_i, sj]):
            continue
        r_ev = r_cc.iloc[react_i, sj]
        tv_ev = tval.iloc[react_i, sj]
        tv_med = med_tval.iloc[react_i, sj]
        if pd.isna(r_ev) or pd.isna(tv_ev) or pd.isna(tv_med) or tv_med <= 0:
            continue
        car = float(r_ev) - float(n_ret.iloc[react_i])
        if car > 0.05 and float(tv_ev) > 2.0 * float(tv_med):
            events.append((react_i + 1, react_i + 41, sj))

    return events


def build_events_fam2_panic_rev(panel: dict[str, Any]) -> list[tuple[int, int, int]]:
    cal = panel["cal"]
    tr_px = panel["tr_px"]
    raw_c = panel["raw_c"]
    tval = panel["tval"]

    med_tval = tval.rolling(60, min_periods=40).median().shift(1)
    base_ok = raw_c.shift(1).notna() & (raw_c.shift(1) >= 100.0)
    liq_rank = med_tval.where(base_ok).rank(axis=1, ascending=False)
    top100 = (liq_rank <= 100)

    sma200 = tr_px.rolling(200, min_periods=120).mean().shift(1)
    r3 = (tr_px.shift(1) / tr_px.shift(4) - 1.0)
    trig = top100 & (tr_px.shift(1) > sma200) & (r3 < -0.07)

    events: list[tuple[int, int, int]] = []
    trig_mat = trig.values
    r3_mat = r3.values
    for i in range(255, len(cal) - 1):
        hits = np.where(trig_mat[i])[0]
        if len(hits) > 0:
            # Sort most oversold first (strictly causal t-1)
            hits = hits[np.argsort(r3_mat[i, hits])]
            for sj in hits:
                events.append((i, i + 5, int(sj)))
    return events


def build_events_fam3_corp_actions(
    panel: dict[str, Any],
    ca_df: pd.DataFrame,
    kind: str,
) -> list[tuple[int, int, int]]:
    cal = panel["cal"]
    cal_arr = cal.values
    syms = list(panel["r_cc"].columns)
    sym_idx = {s: j for j, s in enumerate(syms)}

    raw_c = panel["raw_c"]
    tval = panel["tval"]
    med_tval = tval.rolling(60, min_periods=40).median().shift(1)
    base_ok = raw_c.shift(1).notna() & (raw_c.shift(1) >= 50.0)
    liq_rank = med_tval.where(base_ok).rank(axis=1, ascending=False)
    top200 = (liq_rank <= 200)

    subj = ca_df["subject"].fillna("").str.lower()
    if kind == "BUYBACK":
        mask = subj.str.contains("buy back|buyback")
    elif kind == "SPLIT_BONUS":
        mask = subj.str.contains("split|sub-division|bonus")
    elif kind == "DEMERGER":
        mask = subj.str.contains("demerger|spin")
    else:
        raise ValueError(kind)

    sub = ca_df[mask & ca_df["symbol"].isin(sym_idx)].copy()
    sub["ex_dt"] = pd.to_datetime(sub["exDate"], format="mixed", dayfirst=True, errors="coerce").dt.normalize()
    sub["bc_dt"] = pd.to_datetime(sub["caBroadcastDate"], format="mixed", dayfirst=True, errors="coerce").dt.normalize()
    sub = sub.dropna(subset=["ex_dt"])

    events: list[tuple[int, int, int]] = []
    seen = set()
    for sym, ex_dt, bc_dt in zip(sub["symbol"].values, sub["ex_dt"].values, sub["bc_dt"].values):
        sj = sym_idx[sym]
        ex_i = int(np.searchsorted(cal_arr, np.datetime64(pd.Timestamp(ex_dt)), side="left"))
        if ex_i < 255 or ex_i >= len(cal_arr) - 1:
            continue

        if kind in ("BUYBACK", "SPLIT_BONUS"):
            # Strictly causal post-exDate drift (caBroadcastDate is null in NSE API;
            # exDate is 100% known on exDate -> enter at Open[exDate + 1], hold 40 trading days)
            en_i, out_i = ex_i + 1, min(ex_i + 41, len(cal_arr) - 1)
            if en_i >= out_i:
                continue
        else:  # DEMERGER post-ex forced dump
            en_i, out_i = ex_i + 5, min(ex_i + 45, len(cal_arr) - 1)
            if en_i >= out_i:
                continue

        if not bool(top200.iloc[en_i, sj]):
            continue
        key = (en_i, sj)
        if key not in seen:
            seen.add(key)
            events.append((en_i, out_i, sj))
    return events


def verify_causality_events(panel: dict[str, Any], build_fn, max_slots: int) -> float:
    r_orig, _ = simulate_event_slots_next_open(panel, build_fn(panel), max_slots=max_slots)
    pert = {k: (v.copy() if isinstance(v, pd.DataFrame) else v) for k, v in panel.items()}
    mask = pert["cal"] >= "2022-01-01"
    for k in ("r_cc", "r_co", "r_oc", "tr_px", "raw_c", "raw_o", "tval"):
        pert[k] = pert[k].copy()
        pert[k].loc[mask] = pert[k].loc[mask] * 1.43
    r_pert, _ = simulate_event_slots_next_open(pert, build_fn(pert), max_slots=max_slots)
    return float((r_orig.loc[:"2021-12-31"] - r_pert.loc[:"2021-12-31"]).abs().max())


def main() -> None:
    print("Loading complete 5.08M-row official NSE EQ Bhavcopy panel...")
    panel = load_complete_bhavcopy_panel()
    nifty = load_nifty50_official(panel["cal"])
    fin_df = pd.read_parquet(FIN_PARQUET)
    ca_df = pd.read_parquet(CA_PARQUET)

    core_df = pd.read_csv(CORE_DAILY, parse_dates=[0], index_col=0)
    first_active = core_df.index[core_df["pod1"].ne(0.0)][0]
    core_r = core_df.loc[first_active:, "core_70_30"]

    challengers = [
        ("FAM1_PEAD_EARNINGS_CAR", lambda p: build_events_fam1_pead(p, nifty, fin_df), 10),
        ("FAM2_LIQUID_PANIC_REV", lambda p: build_events_fam2_panic_rev(p), 5),
        ("FAM3A_BUYBACK_POST_EX", lambda p: build_events_fam3_corp_actions(p, ca_df, "BUYBACK"), 5),
        ("FAM3B_SPLIT_BONUS_POST_EX", lambda p: build_events_fam3_corp_actions(p, ca_df, "SPLIT_BONUS"), 5),
        ("FAM3C_DEMERGER_POST_DUMP", lambda p: build_events_fam3_corp_actions(p, ca_df, "DEMERGER"), 5),
    ]

    rows = []
    m_core = calc_metrics(core_r)
    m_h1 = calc_metrics(core_r.loc["2016-01-12":"2020-12-31"])
    m_h2 = calc_metrics(core_r.loc["2021-01-01":])
    c_1819 = float(((1.0 + core_r.loc["2018-01-01":"2019-12-31"]).prod() - 1.0) * 100.0)
    rows.append({
        "challenger": "BASELINE_FROZEN_CORE_70_30",
        "trades": 0,
        "drift": 0.0,
        "cagr%": m_core["cagr"],
        "vol%": m_core["vol"],
        "sh_ex": m_core["sh_ex"],
        "sh_raw": m_core["sh_raw"],
        "mdd%": m_core["mdd"],
        "sh_ex_16_20": m_h1["sh_ex"],
        "sh_ex_21_26": m_h2["sh_ex"],
        "ret_1819%": round(c_1819, 2),
        "corr": 1.00,
        "sh_ex_2x": m_core["sh_ex"],
        "b80_20_cagr%": m_core["cagr"],
        "b80_20_sh_ex": m_core["sh_ex"],
        "b80_20_mdd%": m_core["mdd"],
        "p_beat_ex%": 50.0,
        "verdict": "FROZEN_BASELINE",
    })

    for name, bfn, slots in challengers:
        evs = bfn(panel)
        drift = verify_causality_events(panel, bfn, slots)
        r_1x, n_tr = simulate_event_slots_next_open(panel, evs, max_slots=slots, one_way_cost=STOCK_ONE_WAY_COST)
        r_2x, _ = simulate_event_slots_next_open(panel, evs, max_slots=slots, one_way_cost=STOCK_ONE_WAY_COST * 2.0)

        r_al = r_1x.reindex(core_r.index).fillna(0.0)
        r_2x_al = r_2x.reindex(core_r.index).fillna(0.0)

        m_all = calc_metrics(r_al)
        mh1 = calc_metrics(r_al.loc["2016-01-12":"2020-12-31"])
        mh2 = calc_metrics(r_al.loc["2021-01-01":])
        m2x = calc_metrics(r_2x_al)
        ret_1819 = float(((1.0 + r_al.loc["2018-01-01":"2019-12-31"]).prod() - 1.0) * 100.0)
        corr = float(r_al.corr(core_r))

        r_blend = 0.80 * core_r + 0.20 * r_al
        mb = calc_metrics(r_blend)
        p_beat = block_bootstrap_p_beat(r_blend, core_r)

        passed = (
            drift == 0.0
            and n_tr >= 25
            and mh1["sh_ex"] > 0.25
            and mh2["sh_ex"] > 0.25
            and corr < 0.35
            and p_beat >= 90.0
            and m2x["sh_ex"] > 0.25
        )
        verdict = "PASS_GRADUATED" if passed else "KILLED"

        rows.append({
            "challenger": name,
            "trades": n_tr,
            "drift": drift,
            "cagr%": m_all["cagr"],
            "vol%": m_all["vol"],
            "sh_ex": m_all["sh_ex"],
            "sh_raw": m_all["sh_raw"],
            "mdd%": m_all["mdd"],
            "sh_ex_16_20": mh1["sh_ex"],
            "sh_ex_21_26": mh2["sh_ex"],
            "ret_1819%": round(ret_1819, 2),
            "corr": round(corr, 3),
            "sh_ex_2x": m2x["sh_ex"],
            "b80_20_cagr%": mb["cagr"],
            "b80_20_sh_ex": mb["sh_ex"],
            "b80_20_mdd%": mb["mdd"],
            "p_beat_ex%": p_beat,
            "verdict": verdict,
        })

    out = pd.DataFrame(rows)
    out.to_csv(OUT_CSV, index=False)
    pd.set_option("display.max_columns", 30)
    pd.set_option("display.width", 240)
    print("\n=== APEX-DIAGONAL ROUND 3: FAMILIES 1, 2 & 3 (COMPLETE 5.08M BHAVCOPY, NEXT_OPEN + DP) ===")
    print(out.to_string(index=False))
    print(f"\nSaved -> {OUT_CSV}")


if __name__ == "__main__":
    main()
