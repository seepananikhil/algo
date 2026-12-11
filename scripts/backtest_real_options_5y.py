#!/usr/bin/env python3
"""
Exact-Contract Real Option PnL Backtest (2021-12 to 2026-11)
Uses:
1. True 1m Intraday India VIX (Dhan 2021-2026)
2. True 1m NIFTY 50 & SENSEX Spot (Dhan 2021-2026)
3. Exact-Strike 1m Option Prices via Dhan /v2/charts/rollingoption (cached per day/strike)
   - No delta estimates: tracks the exact entry_strike from entry_time to exit_time.
"""

import argparse
import json
import os
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
import pandas as pd
import requests

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "execution_engine"))
from apex_duo_rules import (
    evaluate_bo_candle,
    check_initial_sl,
    is_ema20_armed,
    check_ema20_cross,
    REENTRY_CUTOFF_TIME,
)

IST = timezone(timedelta(hours=5, minutes=30))
CACHE_DIR = ROOT / "captured_data" / "dhan_option_trade_cache"
CACHE_DIR.mkdir(parents=True, exist_ok=True)
SESSION = requests.Session()


def fetch_day_rolling(token: str, symbol: str, date_s: str, side: str, strike_lbl: str) -> dict:
    """Fetch 1m rolling option bars for a single day & strike label, with disk cache."""
    safe_s = strike_lbl.replace("+", "P").replace("-", "M")
    cpath = CACHE_DIR / f"{symbol}_{date_s}_{side}_{safe_s}.json"
    if cpath.exists():
        try:
            return json.loads(cpath.read_text(encoding="utf-8"))
        except Exception:
            pass

    is_sx = symbol == "SENSEX"
    payload = {
        "exchangeSegment": "BSE_FNO" if is_sx else "NSE_FNO",
        "interval": "1",
        "securityId": "51" if is_sx else "13",
        "instrument": "OPTIDX",
        "expiryFlag": "WEEK",
        "expiryCode": 1,
        "strike": strike_lbl,
        "drvOptionType": side,
        "requiredData": ["open", "high", "low", "close", "strike", "spot"],
        "fromDate": date_s,
        "toDate": date_s,
    }
    headers = {"Content-Type": "application/json", "Accept": "application/json", "access-token": token}
    for attempt in range(5):
        try:
            resp = SESSION.post("https://api.dhan.co/v2/charts/rollingoption", json=payload, headers=headers, timeout=20)
            if resp.status_code == 200:
                data = resp.json()
                node = (data or {}).get("data", {}).get("ce" if side == "CALL" else "pe") or {}
                out = {}
                ts_list = node.get("timestamp") or []
                closes = node.get("close") or []
                strikes = node.get("strike") or []
                for ts, c, st in zip(ts_list, closes, strikes):
                    t_hm = datetime.fromtimestamp(ts, tz=IST).strftime("%H:%M")
                    out[t_hm] = [float(c), float(st)]
                cpath.write_text(json.dumps(out), encoding="utf-8")
                time.sleep(0.22)
                return out
            if resp.status_code == 429:
                time.sleep(2.0 * (attempt + 1))
                continue
            break
        except Exception:
            time.sleep(1.5 * (attempt + 1))
    return {}


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--token", required=True)
    args = p.parse_args()

    print("Loading 5-year 1m VIX, NIFTY, and SENSEX data...", flush=True)
    v_all = pd.concat([pd.read_csv(ROOT / f"captured_data/dhan_india_vix/1min/INDIA_VIX_1min_{y}.csv") for y in range(2021, 2027)], ignore_index=True)
    v_all["d"] = v_all["Timestamp"].str.slice(0, 10)
    v_all["t"] = v_all["Timestamp"].str.slice(11, 16)
    v_day_close = v_all.groupby("d")["Close"].last()
    v_prev_close = v_day_close.shift(1).to_dict()
    v_map = {(r.d, r.t): r.Close for r in v_all.itertuples()}

    n_all = pd.concat([pd.read_csv(ROOT / f"captured_data/dhan_nifty50/1min/NIFTY_1min_{y}.csv") for y in range(2021, 2027)], ignore_index=True)
    n_all["ema200"] = n_all["Close"].ewm(span=200, adjust=False).mean()
    n_all["d"] = n_all["Timestamp"].str.slice(0, 10)
    n_all["t"] = n_all["Timestamp"].str.slice(11, 16)
    n_days = {d: g.drop_duplicates("t").set_index("t") for d, g in n_all.groupby("d")}

    s_all = pd.concat([pd.read_csv(ROOT / f"captured_data/dhan_sensex/1min/SENSEX_1min_{y}.csv") for y in range(2021, 2027)], ignore_index=True)
    s_all["ema200"] = s_all["Close"].ewm(span=200, adjust=False).mean()
    s_all["d"] = s_all["Timestamp"].str.slice(0, 10)
    s_all["t"] = s_all["Timestamp"].str.slice(11, 16)
    s_days = {d: g.drop_duplicates("t").set_index("t") for d, g in s_all.groupby("d")}

    # Preload existing 2023-2026 SENSEX ATM cache
    sc_all = pd.concat([pd.read_csv(ROOT / f"captured_data/dhan_sensex_options/1min/SENSEX_ATM_CALL_1min_{y}.csv") for y in range(2023, 2027)], ignore_index=True)
    sp_all = pd.concat([pd.read_csv(ROOT / f"captured_data/dhan_sensex_options/1min/SENSEX_ATM_PUT_1min_{y}.csv") for y in range(2023, 2027)], ignore_index=True)
    sx_atm_map = {
        "CALL": {(r.Timestamp[:10], r.Timestamp[11:16]): (float(r.Close), float(r.Strike)) for r in sc_all.itertuples()},
        "PUT":  {(r.Timestamp[:10], r.Timestamp[11:16]): (float(r.Close), float(r.Strike)) for r in sp_all.itertuples()},
    }

    dates = sorted(set(n_days).intersection(set(s_days)))

    def simulate_trades(put_min: float, call_max: float):
        trades = []
        for d in dates:
            ndf, sdf = n_days[d], s_days[d]
            n_or = ndf[(ndf.index >= "09:15") & (ndf.index < "09:30")]
            s_or = sdf[(sdf.index >= "09:15") & (sdf.index < "09:30")]
            if n_or.empty or s_or.empty:
                continue
            n_hi, n_lo = n_or["High"].max(), n_or["Low"].min()
            s_hi, s_lo = s_or["High"].max(), s_or["Low"].min()
            prev_vc = v_prev_close.get(d, 0.0)
            if not prev_vc or pd.isna(prev_vc) or prev_vc <= 0:
                continue
            times = sorted(t for t in set(ndf.index).intersection(set(sdf.index)) if "09:30" <= t <= "15:15")
            n_arm = s_arm = None
            pos = None
            tc = 0
            for i, t in enumerate(times):
                nr, sr = ndf.loc[t], sdf.loc[t]
                vc_now = v_map.get((d, t))
                if not vc_now:
                    continue
                v_chg = (vc_now - prev_vc) / prev_vc * 100.0
                if pos is None:
                    if tc >= 2 or (tc > 0 and t > REENTRY_CUTOFF_TIME):
                        continue
                    ns = evaluate_bo_candle("NIFTY", nr["Open"], nr["High"], nr["Low"], nr["Close"], v_chg, t, n_hi, n_lo)
                    ss = evaluate_bo_candle("SENSEX", sr["Open"], sr["High"], sr["Low"], sr["Close"], v_chg, t, s_hi, s_lo)
                    if ns == "PUT" and v_chg < put_min: ns = None
                    if ss == "PUT" and v_chg < put_min: ss = None
                    if ns == "CALL" and v_chg > call_max: ns = None
                    if ss == "CALL" and v_chg > call_max: ss = None
                    if ns: n_arm = (ns, i)
                    if ss: s_arm = (ss, i)
                    if n_arm and s_arm and n_arm[0] == s_arm[0] and abs(n_arm[1] - s_arm[1]) <= 60:
                        side = n_arm[0]
                        tc += 1
                        pos = {
                            "side": side, "in_t": t, "n_in": float(nr["Close"]), "s_in": float(sr["Close"]),
                            "n_sl": float(nr["Close"]) - 55.0 if side == "CALL" else float(nr["Close"]) + 55.0,
                            "s_sl": float(sr["Close"]) - 220.0 if side == "CALL" else float(sr["Close"]) + 220.0,
                            "n_mf": 0.0, "s_mf": 0.0, "n_open": True, "s_open": True,
                            "n_out_t": t, "s_out_t": t, "n_out": 0.0, "s_out": 0.0,
                        }
                        n_arm = s_arm = None
                else:
                    side = pos["side"]
                    if pos["n_open"]:
                        pos["n_mf"] = max(pos["n_mf"], (float(nr["High"]) - pos["n_in"]) if side == "CALL" else (pos["n_in"] - float(nr["Low"])))
                        if check_initial_sl(side, float(nr["High"]), float(nr["Low"]), pos["n_sl"]):
                            pos["n_open"] = False; pos["n_out"] = -55.0; pos["n_out_t"] = t
                    if pos["s_open"]:
                        pos["s_mf"] = max(pos["s_mf"], (float(sr["High"]) - pos["s_in"]) if side == "CALL" else (pos["s_in"] - float(sr["Low"])))
                        if check_initial_sl(side, float(sr["High"]), float(sr["Low"]), pos["s_sl"]):
                            pos["s_open"] = False; pos["s_out"] = -220.0; pos["s_out_t"] = t
                    if pos["n_open"] or pos["s_open"]:
                        na = is_ema20_armed("NIFTY", pos["n_mf"])
                        sa = is_ema20_armed("SENSEX", pos["s_mf"])
                        nc = check_ema20_cross("NIFTY", side, float(nr["Close"]), float(nr["ema200"])) if na else False
                        sc = check_ema20_cross("SENSEX", side, float(sr["Close"]), float(sr["ema200"])) if sa else False
                        if nc and sc:
                            if pos["n_open"]:
                                pos["n_open"] = False
                                pos["n_out"] = (float(nr["Close"]) - pos["n_in"]) if side == "CALL" else (pos["n_in"] - float(nr["Close"]))
                                pos["n_out_t"] = t
                            if pos["s_open"]:
                                pos["s_open"] = False
                                pos["s_out"] = (float(sr["Close"]) - pos["s_in"]) if side == "CALL" else (pos["s_in"] - float(sr["Close"]))
                                pos["s_out_t"] = t
                    if t == "15:15" or (not pos["n_open"] and not pos["s_open"]):
                        if pos["n_open"]:
                            pos["n_out"] = (float(nr["Close"]) - pos["n_in"]) if side == "CALL" else (pos["n_in"] - float(nr["Close"]))
                            pos["n_out_t"] = t
                        if pos["s_open"]:
                            pos["s_out"] = (float(sr["Close"]) - pos["s_in"]) if side == "CALL" else (pos["s_in"] - float(sr["Close"]))
                            pos["s_out_t"] = t
                        trades.append({
                            "date": d, "side": side, "in_t": pos["in_t"],
                            "n_in": pos["n_in"], "s_in": pos["s_in"],
                            "n_out_t": pos["n_out_t"], "s_out_t": pos["s_out_t"],
                            "n_spot": pos["n_out"], "s_spot": pos["s_out"],
                        })
                        pos = None
        return pd.DataFrame(trades)

    def get_exact_option_pnl(symbol: str, date_s: str, side: str, in_t: str, out_t: str, spot_in: float) -> float | None:
        step = 100.0 if symbol == "SENSEX" else 50.0
        # 1. Get ATM at entry
        if symbol == "SENSEX" and date_s >= "2023-05-15":
            in_rec = sx_atm_map[side].get((date_s, in_t))
            out_atm_rec = sx_atm_map[side].get((date_s, out_t))
        else:
            atm_bars = fetch_day_rolling(args.token, symbol, date_s, side, "ATM")
            in_rec = tuple(atm_bars[in_t]) if in_t in atm_bars else None
            out_atm_rec = tuple(atm_bars[out_t]) if out_t in atm_bars else None

        if not in_rec or not out_atm_rec:
            return None
        in_px, in_strike = in_rec
        out_atm_px, out_atm_strike = out_atm_rec
        if out_atm_strike == in_strike:
            return out_atm_px - in_px

        # Compute offset from out_atm_strike to in_strike
        diff_steps = int(round((in_strike - out_atm_strike) / step))
        if abs(diff_steps) > 10:
            # Clamp search around diff_steps if needed, else fallback
            return None
        lbl = f"ATM{diff_steps:+d}" if diff_steps != 0 else "ATM"
        off_bars = fetch_day_rolling(args.token, symbol, date_s, side, lbl)
        if out_t in off_bars and off_bars[out_t][1] == in_strike:
            return off_bars[out_t][0] - in_px
        # Try +/- 1 step if boundary rounding shifted by 1 strike
        for adj in (diff_steps - 1, diff_steps + 1):
            if abs(adj) <= 10 and adj != 0:
                b2 = fetch_day_rolling(args.token, symbol, date_s, side, f"ATM{adj:+d}")
                if out_t in b2 and b2[out_t][1] == in_strike:
                    return b2[out_t][0] - in_px
        return None

    for lbl, pm, cm in [
        ("Current (PUT>=0 / CALL<=0)", 0.0, 0.0),
        ("Symmetrical +-1.8%", 1.8, -1.8),
        ("Symmetrical +-2.0%", 2.0, -2.0),
    ]:
        tdf = simulate_trades(pm, cm)
        print(f"\nFetching exact-contract option exits for [{lbl}] ({len(tdf)} trades)...", flush=True)
        n_rs, s_rs, n_exact, s_exact = [], [], 0, 0
        for r in tdf.itertuples():
            np_opt = get_exact_option_pnl("NIFTY", r.date, r.side, r.in_t, r.n_out_t, r.n_in)
            if np_opt is not None:
                n_exact += 1
                n_rs.append(np_opt * 65.0)
            else:
                n_rs.append(None)

            if r.date >= "2023-05-15":
                sp_opt = get_exact_option_pnl("SENSEX", r.date, r.side, r.in_t, r.s_out_t, r.s_in)
                if sp_opt is not None:
                    s_exact += 1
                    s_rs.append(sp_opt * 20.0)
                else:
                    s_rs.append(None)
            else:
                s_rs.append(None)

        tdf["n_rs"] = n_rs
        tdf["s_rs"] = s_rs
        tdf["yr"] = tdf["date"].str.slice(0, 4)

        print(f"==================== {lbl} (100% REAL OPTION DATA) ====================")
        for sym, col, sp_col, ex_cnt in [("NIFTY", "n_rs", "n_spot", n_exact), ("SENSEX", "s_rs", "s_spot", s_exact)]:
            sub = tdf[tdf[col].notna()].copy()
            eq = sub[col].cumsum()
            dd = (eq - eq.cummax()).min()
            gp = sub.loc[sub[col] > 0, col].sum()
            gl = abs(sub.loc[sub[col] < 0, col].sum())
            pf = gp / gl if gl > 0 else 99.9
            print(f"  {sym:6s} | Exact={ex_cnt}/{len(sub if sym=='NIFTY' else tdf[tdf['date']>='2023-05-15'])} | WR={(sub[col]>0).mean()*100:5.1f}% | Spot={sub[sp_col].sum():+9.1f}p | Real 1L Opt=₹{sub[col].sum():+9,.0f} | PF={pf:4.2f} | MaxDD=₹{dd:+8,.0f}")
            for yr, g in sub.groupby("yr"):
                yeq = g[col].cumsum(); ydd = (yeq - yeq.cummax()).min()
                print(f"    {yr}: {len(g):3d}T | WR={(g[col]>0).mean()*100:5.1f}% | Spot={g[sp_col].sum():+8.1f}p | Real 1L=₹{g[col].sum():+9,.0f} | MaxDD=₹{ydd:+8,.0f}")


if __name__ == "__main__":
    main()
