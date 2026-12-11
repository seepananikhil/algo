"""
Compare Swinger Edge Strategies:
1. Baseline: 15 slots, no ranking, no time stop
2. Unlimited: unlimited slots, no ranking, no time stop
3. Edge 1: 8 slots, Conviction Ranking (Volume + Wick + Momentum)
4. Edge 2: 8 slots, Conviction Ranking + 15-day Dead Money Time Stop (< +4% after 15 bars)
5. Edge 3: 6 slots, Conviction Ranking + 15-day Dead Money Time Stop
"""

import pickle
import json
from pathlib import Path
from datetime import datetime
from collections import defaultdict
import pandas as pd
import numpy as np

ROOT = Path(__file__).resolve().parent

def load_data():
    prices_path = ROOT / "scratch" / "universe_4y_prices.pkl"
    prices_extra_path = ROOT / "scratch" / "universe_down_50_prices.pkl"
    mcap_path = ROOT / "scratch" / "marketcap_2000_symbols.json"
    
    with open(prices_path, "rb") as f:
        price_data = pickle.load(f)
        
    if prices_extra_path.exists():
        with open(prices_extra_path, "rb") as f:
            extra = pickle.load(f)
            for s, df in extra.items():
                if s not in price_data or len(df) > len(price_data[s]):
                    price_data[s] = df
                    
    with open(mcap_path, "r") as f:
        mcap_2000 = set(json.load(f))
        
    return price_data, mcap_2000

def precompute_indicators(price_data, mcap_2000, blacklist=None):
    blacklist = blacklist or {"V2RETAIL", "^NSEI", "NIFTY"}
    stock_bars = {}
    
    for s, df in price_data.items():
        if len(df) < 100 or s in blacklist or s not in mcap_2000:
            continue
        df = df.copy()
        if not isinstance(df.index, pd.DatetimeIndex):
            df.index = pd.to_datetime(df.index)
        df.index = df.index.tz_localize(None)
        df = df.sort_index()
        
        c = df["Close"].values
        h = df["High"].values
        l = df["Low"].values
        o = df["Open"].values
        v = df["Volume"].values
        dates = df.index
        n = len(df)
        if n < 100: continue
        
        vol_sma60 = pd.Series(v).rolling(60, min_periods=20).mean().values
        with np.errstate(divide='ignore', invalid='ignore'):
            vr60 = np.where(vol_sma60 > 0, v / vol_sma60, 0.0)
            vr60 = np.nan_to_num(vr60, nan=0.0)
            
        ema20 = pd.Series(c).ewm(span=20, adjust=False).mean().values
        ema50 = pd.Series(c).ewm(span=50, adjust=False).mean().values
        max_1000 = pd.Series(h).rolling(1000, min_periods=50).max().values
        
        # RSI 14
        delta = pd.Series(c).diff().values
        gain = pd.Series(np.where(delta > 0, delta, 0)).rolling(14, min_periods=10).mean().values
        loss = pd.Series(np.where(delta < 0, -delta, 0)).rolling(14, min_periods=10).mean().values
        with np.errstate(divide='ignore', invalid='ignore'):
            rs = np.where(loss > 0, gain / loss, 1.0)
            rsi = 100.0 - (100.0 / (1.0 + rs))
            rsi = np.nan_to_num(rsi, nan=50.0)
            
        prev_c = np.roll(c, 1)
        with np.errstate(divide='ignore', invalid='ignore'):
            pct_chg = np.where(prev_c > 0, (c - prev_c) / prev_c * 100.0, 0.0)
            pct_chg = np.nan_to_num(pct_chg, nan=0.0)
            
        prev_rsi = np.roll(rsi, 1)
        rng = h - l
        with np.errstate(divide='ignore', invalid='ignore'):
            wick_ratio = np.where(rng > 0, (c - l) / rng, 1.0)
            wick_ratio = np.nan_to_num(wick_ratio, nan=1.0)
            strong_close = wick_ratio >= 0.65
        
        # 20-day momentum
        c_20 = np.roll(c, 20)
        with np.errstate(divide='ignore', invalid='ignore'):
            mom_20 = np.where(c_20 > 0, (c - c_20) / c_20 * 100.0, 0.0)
            mom_20 = np.nan_to_num(mom_20, nan=0.0)
            
        # Base: 60% Capitulation, Mcap > 2000, Price >= 20, Green candle
        base_cond = (c <= max_1000 * 0.40) & (c >= 20.0) & (c > o)
        
        # Engine 1: +10% Circuit Blast, Volume >= 3.5x, RSI > 54
        path_a = (pct_chg >= 10.0) & (vr60 >= 3.5) & (rsi > 54.0)
        
        # Engine 2: Precision +5% Breakout, Volume >= 1.5x, 54 < RSI <= 72, Prior RSI <= 60, > 20 EMA, Upper 65% Wick
        path_b = (pct_chg >= 5.0) & (vr60 >= 1.5) & (rsi > 54.0) & (rsi <= 72.0) & (prev_rsi <= 60.0) & (c > ema20) & strong_close
        
        trigger_mask = base_cond & (path_a | path_b)
        
        # Compute conviction score for each bar
        # Volume score (0-40)
        vol_score = np.clip(vr60 / 5.0 * 40.0, 0.0, 40.0)
        # Wick score (0-30)
        wick_score = np.clip(wick_ratio * 30.0, 0.0, 30.0)
        # Momentum score (0-30)
        mom_score = np.clip((mom_20 + 10.0) / 30.0 * 30.0, 0.0, 30.0)
        conviction_score = vol_score + wick_score + mom_score
        
        stock_bars[s] = {
            "dates": dates,
            "date_map": {d.strftime("%Y-%m-%d"): i for i, d in enumerate(dates)},
            "c": c, "h": h, "l": l, "o": o, "v": v,
            "e50": ema50, "e20": ema20, "vsma50": vol_sma60,
            "vr60": vr60, "wick_ratio": wick_ratio, "mom_20": mom_20,
            "score": conviction_score,
            "mask": trigger_mask, "n": n
        }
        
    return stock_bars

def simulate(stock_bars, max_slots=15, slot_size=25000.0, sim_start="2022-01-01", 
             use_ranking=False, min_score=0.0, time_stop_bars=0, time_stop_min_pct=4.0):
    dt_sim_start = pd.to_datetime(sim_start)
    all_market_dates = sorted(list(set(d for b in stock_bars.values() for d in b["dates"] if d >= dt_sim_start)))
    
    signals = []
    for s, b in stock_bars.items():
        dates = b["dates"]
        idxs = np.where(b["mask"])[0]
        last_i = -999
        for i in idxs:
            if i <= last_i + 20: continue
            if dates[i] >= dt_sim_start:
                signals.append({
                    "symbol": s, "date": dates[i], "price": b["c"][i],
                    "score": b["score"][i], "vr": b["vr60"][i]
                })
                last_i = i
                
    sig_by_date = {}
    for sig in signals:
        sig_by_date.setdefault(sig["date"].strftime("%Y-%m-%d"), []).append(sig)
        
    positions = []
    closed = []
    trade_id = 1
    
    for cur_dt in all_market_dates:
        cur_str = cur_dt.strftime("%Y-%m-%d")
        
        # 1. Manage exits
        surviving = []
        for pos in positions:
            s = pos["symbol"]
            b = stock_bars[s]
            i = b["date_map"].get(cur_str)
            if i is None:
                surviving.append(pos)
                continue
                
            c = b["c"][i]; h = b["h"][i]; l = b["l"][i]; o = b["o"][i]; v = b["v"][i]
            e50 = b["e50"][i]; e20 = b["e20"][i]; vsma50 = b["vsma50"][i]
            entry_p = pos["entry_price"]
            pos["days_held"] += 1
            pos["bars_held"] += 1
            if h > pos["highest_high"]: pos["highest_high"] = h
            if c > pos["highest_close"]: pos["highest_close"] = c
            
            high_ret = (pos["highest_close"] - entry_p) / entry_p * 100.0
            cur_ret = (c - entry_p) / entry_p * 100.0
            exited = False; exit_p = None; exit_reason = None
            
            # Risk controls
            if not pos["runner_mode"]:
                if pos.get("be_shield_active", False) and l <= entry_p * 1.01:
                    exited = True
                    exit_p = min(o, entry_p * 1.01) if o < entry_p * 1.01 else entry_p * 1.01
                    exit_reason = "BE Shield (+1%)"
                elif c <= entry_p * 0.88:
                    exited = True
                    exit_p = c
                    exit_reason = "Initial SL (-12%)"
                # Dead-money time stop
                elif time_stop_bars > 0 and pos["bars_held"] >= time_stop_bars and cur_ret < time_stop_min_pct:
                    exited = True
                    exit_p = c
                    exit_reason = f"Dead Money Time Stop ({time_stop_bars} bars < {time_stop_min_pct}%)"
            else:
                peak_trail = pos["runner_peak"] * 0.82  # 18% trail
                if l <= peak_trail:
                    exited = True
                    exit_p = min(o, peak_trail) if o < peak_trail else peak_trail
                    exit_reason = "Peak Trail (18%)"
                elif pos["bars_held"] >= 10 and c < e50 and vsma50 > 0 and v > 1.2 * vsma50:
                    exited = True
                    exit_p = c
                    exit_reason = "50 EMA Vol Breakdown"
                    
            if exited:
                pnl = round(pos["shares"] * (exit_p - entry_p), 2)
                pnl_pct = round((exit_p / entry_p - 1.0) * 100.0, 2)
                closed.append({
                    "trade_id": trade_id, "symbol": s,
                    "entry_date": pos["entry_date"].strftime("%Y-%m-%d"),
                    "exit_date": cur_str, "entry_price": round(entry_p, 2), "exit_price": round(exit_p, 2),
                    "shares": pos["shares"], "pnl": pnl, "pnl_pct": pnl_pct,
                    "days_held": pos["days_held"], "reason": exit_reason
                })
                trade_id += 1
            else:
                if high_ret >= 15.0: pos["be_shield_active"] = True
                if high_ret >= 20.0 and not pos["runner_mode"]:
                    pos["runner_mode"] = True
                    pos["runner_peak"] = pos["highest_close"]
                elif pos["runner_mode"] and pos["highest_close"] > pos["runner_peak"]:
                    pos["runner_peak"] = pos["highest_close"]
                surviving.append(pos)
                
        positions = surviving
        
        # 2. Enter new signals
        daily_sigs = sig_by_date.get(cur_str, [])
        if daily_sigs and len(positions) < max_slots:
            if min_score > 0:
                daily_sigs = [sig for sig in daily_sigs if sig["score"] >= min_score]
            if use_ranking:
                daily_sigs = sorted(daily_sigs, key=lambda x: x["score"], reverse=True)
                
            held = set(p["symbol"] for p in positions)
            for sig in daily_sigs:
                s = sig["symbol"]
                if s in held: continue
                if len(positions) >= max_slots: break
                p = sig["price"]
                if p <= 0: continue
                shs = int(slot_size / p)
                if shs < 1: continue
                positions.append({
                    "symbol": s, "entry_date": cur_dt, "entry_price": p,
                    "shares": shs, "highest_high": p, "highest_close": p,
                    "days_held": 0, "bars_held": 0, "runner_mode": False, "be_shield_active": False
                })
                held.add(s)
                
    wins = [t for t in closed if t["pnl"] > 0]
    losses = [t for t in closed if t["pnl"] <= 0]
    wr = len(wins) / len(closed) * 100.0 if closed else 0.0
    gw = sum(t["pnl"] for t in wins)
    gl = abs(sum(t["pnl"] for t in losses))
    pf = gw / gl if gl > 0 else 99.0
    tot_pnl = sum(t["pnl"] for t in closed)
    
    avg_win_pct = sum(t["pnl_pct"] for t in wins) / len(wins) if wins else 0.0
    avg_loss_pct = sum(t["pnl_pct"] for t in losses) / len(losses) if losses else 0.0
    avg_hold = sum(t["days_held"] for t in closed) / len(closed) if closed else 0.0
    
    return {
        "trades": len(closed),
        "wins": len(wins),
        "losses": len(losses),
        "win_rate": wr,
        "profit_factor": pf,
        "net_pnl": tot_pnl,
        "avg_win_pct": avg_win_pct,
        "avg_loss_pct": avg_loss_pct,
        "avg_hold_days": avg_hold,
        "gross_win": gw,
        "gross_loss": gl
    }

if __name__ == "__main__":
    print("[1/2] Loading data & computing indicators...")
    price_data, mcap_2000 = load_data()
    stock_bars = precompute_indicators(price_data, mcap_2000)
    print("[2/2] Running comparative backtests...\n")
    
    configs = [
        ("Unlimited Slots (No ranking, No time stop)", 9999, 25000.0, False, 0.0, 0),
        ("Baseline (15 Slots, No ranking, No time stop)", 15, 25000.0, False, 0.0, 0),
        ("Concentrated (8 Slots, No ranking, Rs 50k)", 8, 50000.0, False, 0.0, 0),
        ("Ranked Leaderboard (8 Slots, Conviction Ranking, Rs 50k)", 8, 50000.0, True, 0.0, 0),
        ("Full Edge (8 Slots, Ranking + 15d Dead Money Time Stop, Rs 50k)", 8, 50000.0, True, 0.0, 15),
        ("Elite Concentration (6 Slots, Ranking + 15d Time Stop, Rs 65k)", 6, 65000.0, True, 0.0, 15),
    ]
    
    print(f"{'Strategy Variant':<55} | {'Trades':<6} | {'WinRate':<7} | {'PF':<5} | {'Net Realized PnL':<17} | {'Avg Win%':<8} | {'Avg Loss%':<9}")
    print("-" * 120)
    
    for name, slots, size, rank, score, time_stop in configs:
        res = simulate(stock_bars, max_slots=slots, slot_size=size, use_ranking=rank, min_score=score, time_stop_bars=time_stop)
        print(f"{name:<55} | {res['trades']:<6} | {res['win_rate']:>5.1f}% | {res['profit_factor']:>4.2f} | Rs {res['net_pnl']:>13,.2f} | {res['avg_win_pct']:>+6.1f}% | {res['avg_loss_pct']:>+6.1f}%")
