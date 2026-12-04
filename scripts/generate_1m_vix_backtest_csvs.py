#!/usr/bin/env python3
"""Generate 1m VIX (+-1.8%) + 1m BO + VIX Trap Reverse-After-TR-SL backtest CSVs
with real MONTH OTM +300 option entry/exit & rupee gains.
"""
import csv
import sys
from pathlib import Path
import pandas as pd

ROOT = Path(r"d:\nikhil\algo")
sys.path.insert(0, str(ROOT / "execution_engine"))
sys.path.insert(0, r"C:\Users\hp\.gemini\antigravity\brain\779585ef-e9f8-456d-8fca-9fe65e4e9c0c\scratch")
import backtest_5y_month_otm as m


def main():
    print("Loading 5y 1m VIX, NIFTY, SENSEX + cached MONTH OTM +300...", flush=True)
    v_all = pd.concat([pd.read_csv(ROOT / f"captured_data/dhan_india_vix/1min/INDIA_VIX_1min_{y}.csv") for y in range(2021, 2027)], ignore_index=True)
    v_all["d"] = v_all["Timestamp"].str.slice(0, 10)
    v_all["t"] = v_all["Timestamp"].str.slice(11, 16)
    v_prev = v_all.groupby("d")["Close"].last().shift(1).to_dict()
    v_map = {(r.d, r.t): float(r.Close) for r in v_all.itertuples()}

    def prep(pat: str):
        df = pd.concat([pd.read_csv(ROOT / pat.format(y=y)) for y in range(2021, 2027)], ignore_index=True)
        df["ema200"] = df["Close"].ewm(span=200, adjust=False).mean()
        df["d"] = df["Timestamp"].str.slice(0, 10)
        df["t"] = df["Timestamp"].str.slice(11, 16)
        df["tp"] = (df["High"] + df["Low"] + df["Close"]) / 3.0
        df["vwap"] = df.groupby("d")["tp"].transform(lambda s: s.expanding().mean())
        return {d: g.drop_duplicates("t").set_index("t") for d, g in df.groupby("d")}

    n_days = prep("captured_data/dhan_nifty50/1min/NIFTY_1min_{y}.csv")
    s_days = prep("captured_data/dhan_sensex/1min/SENSEX_1min_{y}.csv")

    dates = sorted(set(n_days).intersection(set(s_days)))
    n_rows, s_rows = [], []

    for d in dates:
        ndf, sdf = n_days[d], s_days[d]
        n_or = ndf[(ndf.index >= "09:15") & (ndf.index < "09:30")]
        s_or = sdf[(sdf.index >= "09:15") & (sdf.index < "09:30")]
        if n_or.empty or s_or.empty:
            continue
        n_hi, n_lo = float(n_or["High"].max()), float(n_or["Low"].min())
        s_hi, s_lo = float(s_or["High"].max()), float(s_or["Low"].min())
        prev_vc = v_prev.get(d, 0.0)
        if not prev_vc or pd.isna(prev_vc) or prev_vc <= 0:
            continue
        times = sorted(t for t in set(ndf.index).intersection(set(sdf.index)) if "09:30" <= t <= "15:15")
        n_arm = s_arm = None
        nt_arm = st_arm = None
        n_th = n_tl = s_th = s_tl = False
        pos = None
        tc = 0
        tr1_sl_hit = False
        vt_done = False

        for i, t in enumerate(times):
            nr, sr = ndf.loc[t], sdf.loc[t]
            if float(nr["High"]) >= n_hi: n_th = True
            if float(nr["Low"]) <= n_lo: n_tl = True
            if float(sr["High"]) >= s_hi: s_th = True
            if float(sr["Low"]) <= s_lo: s_tl = True
            vc_now = v_map.get((d, t))
            if not vc_now:
                continue
            v_chg = (vc_now - prev_vc) / prev_vc * 100.0
            if pos is None:
                if tc >= 2 or (tc > 0 and t > m.REENTRY_CUTOFF_TIME):
                    continue
                # 1. If T1 hit SL, allow VIX Trap Reverse-After-TR-SL first
                entered_vt = False
                if tr1_sl_hit and not vt_done:
                    nt = st = None
                    if v_chg >= 2.0 and n_th and nr["Close"] < nr["Open"] and nr["Close"] < nr["vwap"] and nr["Close"] < n_hi: nt = "PUT"
                    elif v_chg <= -2.0 and n_tl and nr["Close"] > nr["Open"] and nr["Close"] > nr["vwap"] and nr["Close"] > n_lo: nt = "CALL"
                    if v_chg >= 2.0 and s_th and sr["Close"] < sr["Open"] and sr["Close"] < sr["vwap"] and sr["Close"] < s_hi: st = "PUT"
                    elif v_chg <= -2.0 and s_tl and sr["Close"] > sr["Open"] and sr["Close"] > sr["vwap"] and sr["Close"] > s_lo: st = "CALL"
                    if nt: nt_arm = (nt, i)
                    if st: st_arm = (st, i)
                    if nt_arm and st_arm and nt_arm[0] == st_arm[0] and abs(nt_arm[1] - st_arm[1]) <= 60:
                        side = nt_arm[0]
                        tc += 1
                        vt_done = True
                        entered_vt = True
                        pos = {
                            "tc": tc, "origin": "VIX_TRAP_REV", "side": side, "in_t": t, "v_chg": v_chg,
                            "n_in": float(nr["Close"]), "s_in": float(sr["Close"]),
                            "n_sl": float(nr["Close"]) - 55.0 if side == "CALL" else float(nr["Close"]) + 55.0,
                            "s_sl": float(sr["Close"]) - 220.0 if side == "CALL" else float(sr["Close"]) + 220.0,
                            "n_mf": 0.0, "s_mf": 0.0, "n_open": True, "s_open": True,
                            "n_out_t": t, "s_out_t": t, "n_out": 0.0, "s_out": 0.0,
                            "n_px_out": float(nr["Close"]), "s_px_out": float(sr["Close"]),
                            "n_reason": "EOD_1515", "s_reason": "EOD_1515",
                        }
                        nt_arm = st_arm = n_arm = s_arm = None

                if not entered_vt:
                    ns = m.evaluate_bo_candle("NIFTY", nr["Open"], nr["High"], nr["Low"], nr["Close"], v_chg, t, n_hi, n_lo)
                    ss = m.evaluate_bo_candle("SENSEX", sr["Open"], sr["High"], sr["Low"], sr["Close"], v_chg, t, s_hi, s_lo)
                    if ns == "PUT" and v_chg < 1.8: ns = None
                    if ss == "PUT" and v_chg < 1.8: ss = None
                    if ns == "CALL" and v_chg > -1.8: ns = None
                    if ss == "CALL" and v_chg > -1.8: ss = None
                    if ns: n_arm = (ns, i)
                    if ss: s_arm = (ss, i)
                    if n_arm and s_arm and n_arm[0] == s_arm[0] and abs(n_arm[1] - s_arm[1]) <= 60:
                        side = n_arm[0]
                        tc += 1
                        pos = {
                            "tc": tc, "origin": "1M_VIX_BO", "side": side, "in_t": t, "v_chg": v_chg,
                            "n_in": float(nr["Close"]), "s_in": float(sr["Close"]),
                            "n_sl": float(nr["Close"]) - 55.0 if side == "CALL" else float(nr["Close"]) + 55.0,
                            "s_sl": float(sr["Close"]) - 220.0 if side == "CALL" else float(sr["Close"]) + 220.0,
                            "n_mf": 0.0, "s_mf": 0.0, "n_open": True, "s_open": True,
                            "n_out_t": t, "s_out_t": t, "n_out": 0.0, "s_out": 0.0,
                            "n_px_out": float(nr["Close"]), "s_px_out": float(sr["Close"]),
                            "n_reason": "EOD_1515", "s_reason": "EOD_1515",
                        }
                        n_arm = s_arm = nt_arm = st_arm = None
            else:
                side = pos["side"]
                if pos["n_open"]:
                    pos["n_mf"] = max(pos["n_mf"], (float(nr["High"]) - pos["n_in"]) if side == "CALL" else (pos["n_in"] - float(nr["Low"])))
                    if m.check_initial_sl(side, float(nr["High"]), float(nr["Low"]), pos["n_sl"]):
                        pos["n_open"] = False; pos["n_out"] = -55.0; pos["n_out_t"] = t
                        pos["n_px_out"] = pos["n_sl"]; pos["n_reason"] = "INITIAL_SL"
                if pos["s_open"]:
                    pos["s_mf"] = max(pos["s_mf"], (float(sr["High"]) - pos["s_in"]) if side == "CALL" else (pos["s_in"] - float(sr["Low"])))
                    if m.check_initial_sl(side, float(sr["High"]), float(sr["Low"]), pos["s_sl"]):
                        pos["s_open"] = False; pos["s_out"] = -220.0; pos["s_out_t"] = t
                        pos["s_px_out"] = pos["s_sl"]; pos["s_reason"] = "INITIAL_SL"
                if pos["n_open"] or pos["s_open"]:
                    na = m.is_ema20_armed("NIFTY", pos["n_mf"])
                    sa = m.is_ema20_armed("SENSEX", pos["s_mf"])
                    nc = m.check_ema20_cross("NIFTY", side, float(nr["Close"]), float(nr["ema200"])) if na else False
                    sc = m.check_ema20_cross("SENSEX", side, float(sr["Close"]), float(sr["ema200"])) if sa else False
                    if nc and sc:
                        if pos["n_open"]:
                            pos["n_open"] = False
                            pos["n_px_out"] = float(nr["Close"])
                            pos["n_out"] = (pos["n_px_out"] - pos["n_in"]) if side == "CALL" else (pos["n_in"] - pos["n_px_out"])
                            pos["n_out_t"] = t; pos["n_reason"] = "EMA200_CROSS"
                        if pos["s_open"]:
                            pos["s_open"] = False
                            pos["s_px_out"] = float(sr["Close"])
                            pos["s_out"] = (pos["s_px_out"] - pos["s_in"]) if side == "CALL" else (pos["s_in"] - pos["s_px_out"])
                            pos["s_out_t"] = t; pos["s_reason"] = "EMA200_CROSS"
                if t == "15:15" or (not pos["n_open"] and not pos["s_open"]):
                    if pos["n_open"]:
                        pos["n_px_out"] = float(nr["Close"])
                        pos["n_out"] = (pos["n_px_out"] - pos["n_in"]) if side == "CALL" else (pos["n_in"] - pos["n_px_out"])
                        pos["n_out_t"] = t; pos["n_reason"] = "EOD_1515"
                    if pos["s_open"]:
                        pos["s_px_out"] = float(sr["Close"])
                        pos["s_out"] = (pos["s_px_out"] - pos["s_in"]) if side == "CALL" else (pos["s_in"] - pos["s_px_out"])
                        pos["s_out_t"] = t; pos["s_reason"] = "EOD_1515"

                    if pos["tc"] == 1 and (pos["n_out"] < 0 or pos["s_out"] < 0):
                        tr1_sl_hit = True

                    nres = m.get_otm_trade("NIFTY", d, side, pos["in_t"], pos["n_out_t"], 300)
                    n_opt_in = round(nres[0], 2) if nres else 0.0
                    n_opt_out = round(nres[1], 2) if nres else 0.0
                    n_opt_rs = round((nres[1] - nres[0]) * 65.0, 2) if nres else 0.0
                    n_rows.append({
                        "date": d, "year": d[:4], "trade_num": pos["tc"], "stage": pos["origin"],
                        "origin": pos["origin"], "side": side, "option": "MONTH OTM +300",
                        "entry_time": pos["in_t"], "entry_price": round(pos["n_in"], 2),
                        "exit_time": pos["n_out_t"], "exit_price": round(pos["n_px_out"], 2),
                        "opt_entry": n_opt_in, "opt_exit": n_opt_out,
                        "initial_sl": round(pos["n_sl"], 2), "final_sl": round(pos["n_sl"], 2),
                        "pnl_points": round(pos["n_out"], 2), "weighted_pnl_points": round(pos["n_out"], 2),
                        "pnl_rupees": n_opt_rs, "futures_pnl_rupees": round(pos["n_out"] * 65.0, 2),
                        "max_fav": round(pos["n_mf"], 2), "exit_reason": pos["n_reason"],
                        "vix_chg": round(pos["v_chg"], 2), "base_lots": 1, "pyramided": False, "total_lots": 1,
                    })

                    if d >= "2023-05-15":
                        sres = m.get_otm_trade("SENSEX", d, side, pos["in_t"], pos["s_out_t"], 300)
                        s_opt_in = round(sres[0], 2) if sres else 0.0
                        s_opt_out = round(sres[1], 2) if sres else 0.0
                        s_opt_rs = round((sres[1] - sres[0]) * 20.0, 2) if sres else 0.0
                        s_rows.append({
                            "date": d, "year": d[:4], "trade_num": pos["tc"], "stage": pos["origin"],
                            "origin": pos["origin"], "side": side, "option": "MONTH OTM +300",
                            "entry_time": pos["in_t"], "entry_price": round(pos["s_in"], 2),
                            "exit_time": pos["s_out_t"], "exit_price": round(pos["s_px_out"], 2),
                            "opt_entry": s_opt_in, "opt_exit": s_opt_out,
                            "initial_sl": round(pos["s_sl"], 2), "final_sl": round(pos["s_sl"], 2),
                            "pnl_points": round(pos["s_out"], 2), "weighted_pnl_points": round(pos["s_out"], 2),
                            "pnl_rupees": s_opt_rs, "futures_pnl_rupees": round(pos["s_out"] * 20.0, 2),
                            "max_fav": round(pos["s_mf"], 2), "exit_reason": pos["s_reason"],
                            "vix_chg": round(pos["v_chg"], 2), "base_lots": 1, "pyramided": False, "total_lots": 1,
                        })
                    pos = None

    cols = [
        "date", "year", "trade_num", "stage", "origin", "side", "option",
        "entry_time", "entry_price", "exit_time", "exit_price", "opt_entry", "opt_exit",
        "initial_sl", "final_sl",
        "pnl_points", "weighted_pnl_points", "pnl_rupees", "futures_pnl_rupees",
        "max_fav", "exit_reason", "vix_chg", "base_lots", "pyramided", "total_lots",
    ]
    for fname, rows in [
        ("vix_trend_runner_trades.csv", n_rows),
        ("master_portfolio_nifty_trades.csv", n_rows),
        ("sensex_backtest_trades.csv", s_rows),
        ("master_portfolio_sensex_trades.csv", s_rows),
    ]:
        out_p = ROOT / "performance" / fname
        with open(out_p, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=cols)
            w.writeheader()
            w.writerows(rows)
        print(f"Wrote {len(rows)} rows to {out_p}")

    ndf = pd.DataFrame(n_rows)
    sdf = pd.DataFrame(s_rows)
    print(f"\nNIFTY  | N={len(ndf)} ({ndf['origin'].value_counts().to_dict()}) | Spot={ndf['pnl_points'].sum():+,.1f}p | RealOpt=₹{ndf['pnl_rupees'].sum():+,.0f} | Fut=₹{ndf['futures_pnl_rupees'].sum():+,.0f}")
    print(f"SENSEX | N={len(sdf)} ({sdf['origin'].value_counts().to_dict()}) | Spot={sdf['pnl_points'].sum():+,.1f}p | RealOpt=₹{sdf['pnl_rupees'].sum():+,.0f} | Fut=₹{sdf['futures_pnl_rupees'].sum():+,.0f}")
    c = pd.concat([ndf[["date","year","entry_time","pnl_rupees","futures_pnl_rupees"]], sdf[["date","year","entry_time","pnl_rupees","futures_pnl_rupees"]]]).groupby(["date","year","entry_time"], as_index=False)[["pnl_rupees","futures_pnl_rupees"]].sum().sort_values(["date","entry_time"])
    eq_o = c["pnl_rupees"].cumsum(); dd_o = (eq_o - eq_o.cummax()).min()
    eq_f = c["futures_pnl_rupees"].cumsum(); dd_f = (eq_f - eq_f.cummax()).min()
    print(f"COMBO  | N={len(c)} | RealOpt=₹{c['pnl_rupees'].sum():+,.0f} (MaxDD=₹{dd_o:+,.0f}) | Fut=₹{c['futures_pnl_rupees'].sum():+,.0f} (MaxDD=₹{dd_f:+,.0f})")
    for yr, g in c.groupby("year"):
        print(f"  {yr}: {len(g):3d}T | RealOpt=₹{g['pnl_rupees'].sum():+8,.0f} | Fut=₹{g['futures_pnl_rupees'].sum():+9,.0f}")


if __name__ == "__main__":
    main()
