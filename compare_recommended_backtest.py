"""
Combined Leg 1 + Leg 2 4-Year Backtest (2022-2026) with Recommended Edge Rules:
- Leg 1: swingernew + Wick >= 0.65
- Leg 2: 120d VCP Base + No Top Cap + Wick >= 0.65 + Vol >= 2.0x (vs 1.5x)
- Conviction Ranking (Volume + Wick + 20d Momentum)
- 15-Day Dead-Money Time Stop (< +4% after 15 bars)
"""
import pickle, json
from pathlib import Path
import pandas as pd
import numpy as np

ROOT = Path(__file__).resolve().parent

def load_data():
    with open(ROOT / "scratch" / "universe_4y_prices.pkl", "rb") as f:
        price_data = pickle.load(f)
    extra_p = ROOT / "scratch" / "universe_down_50_prices.pkl"
    if extra_p.exists():
        with open(extra_p, "rb") as f:
            extra = pickle.load(f)
            for s, df in extra.items():
                if s not in price_data or len(df) > len(price_data[s]):
                    price_data[s] = df
    with open(ROOT / "scratch" / "marketcap_2000_symbols.json", "r") as f:
        mcap = set(json.load(f))
    return price_data, mcap

def build_combined_signals(price_data, mcap, leg2_vol_mult=2.0):
    blacklist = {"V2RETAIL", "RAYMOND", "RAYMONDREL", "^NSEI", "NIFTY"}
    stock_bars = {}
    for s, df in price_data.items():
        if len(df) < 150 or s in blacklist or s not in mcap:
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

        vol_sma60 = pd.Series(v).rolling(60, min_periods=20).mean().values
        vol_sma50 = pd.Series(v).rolling(50, min_periods=20).mean().values
        vol_sma10 = pd.Series(v).rolling(10, min_periods=5).mean().values
        ema20 = pd.Series(c).ewm(span=20, adjust=False).mean().values
        ema50 = pd.Series(c).ewm(span=50, adjust=False).mean().values
        max_1000 = pd.Series(h).rolling(1000, min_periods=50).max().values

        delta = pd.Series(c).diff().values
        gain = pd.Series(np.where(delta > 0, delta, 0)).rolling(14, min_periods=10).mean().values
        loss = pd.Series(np.where(delta < 0, -delta, 0)).rolling(14, min_periods=10).mean().values
        with np.errstate(divide="ignore", invalid="ignore"):
            rs = np.where(loss > 0, gain / loss, 1.0)
            rsi = np.nan_to_num(100.0 - (100.0 / (1.0 + rs)), nan=50.0)
            prev_c = np.roll(c, 1)
            pct_chg = np.nan_to_num(np.where(prev_c > 0, (c - prev_c) / prev_c * 100.0, 0.0), nan=0.0)
            vr60 = np.nan_to_num(np.where(vol_sma60 > 0, v / vol_sma60, 0.0), nan=0.0)
            vr50 = np.nan_to_num(np.where(vol_sma50 > 0, v / vol_sma50, 0.0), nan=0.0)
            rng = h - l
            wick_ratio = np.nan_to_num(np.where(rng > 0, (c - l) / rng, 1.0), nan=1.0)
            c_20 = np.roll(c, 20)
            mom_20 = np.nan_to_num(np.where(c_20 > 0, (c - c_20) / c_20 * 100.0, 0.0), nan=0.0)

        prev_rsi = np.roll(rsi, 1)
        prev_vsma10 = np.roll(vol_sma10, 1)
        prev_vsma50 = np.roll(vol_sma50, 1)

        # Leg 1: swingernew + anti-wick
        l1_base = (c <= max_1000 * 0.40) & (c >= 20.0) & (c > o) & (c * v >= 25000000) & (wick_ratio >= 0.65)
        l1_a = (pct_chg >= 10.0) & (vr60 >= 3.5) & (rsi > 54.0)
        l1_b = (pct_chg >= 5.0) & (vr60 >= 3.0) & (rsi > 54.0) & (rsi <= 72.0) & (prev_rsi <= 60.0) & (c > ema20)
        mask_l1 = l1_base & (l1_a | l1_b)

        # Leg 2: 120d VCP, no top cap, anti-wick
        max_vr_120 = pd.Series(vr50).rolling(120, min_periods=20).max().shift(10).values
        max_c_120 = pd.Series(c).rolling(120, min_periods=20).max().shift(10).values
        min_c_120 = pd.Series(c).rolling(120, min_periods=20).min().shift(10).values
        mask_l2 = (
            (c >= 20.0) & (c * v >= 25000000) & (c > o) & (c > prev_c) &
            (wick_ratio >= 0.65) & (vr50 >= leg2_vol_mult) & (c >= ema20) &
            (max_vr_120 >= 3.0) & (max_c_120 >= min_c_120 * 1.15) &
            (prev_vsma10 < prev_vsma50 * 0.85)
        )

        # Conviction score (0-100)
        score = np.clip(vr50 / 5.0 * 40.0, 0.0, 40.0) + np.clip(wick_ratio * 30.0, 0.0, 30.0) + np.clip((mom_20 + 10.0) / 30.0 * 30.0, 0.0, 30.0)

        stock_bars[s] = {
            "dates": df.index,
            "date_map": {d.strftime("%Y-%m-%d"): i for i, d in enumerate(df.index)},
            "c": c, "h": h, "l": l, "o": o, "v": v,
            "e50": ema50, "vsma50": vol_sma50, "score": score,
            "mask_l1": mask_l1, "mask_l2": mask_l2
        }
    return stock_bars

def run_sim(stock_bars, max_slots=12, slot_size=40000.0, use_ranking=True, time_stop_bars=15, sim_start="2022-01-01"):
    dt_start = pd.to_datetime(sim_start)
    all_dates = sorted(list(set(d for b in stock_bars.values() for d in b["dates"] if d >= dt_start)))
    sig_by_date = {}
    for s, b in stock_bars.items():
        for leg, mkey in [(1, "mask_l1"), (2, "mask_l2")]:
            idxs = np.where(b[mkey])[0]
            last_i = -999
            for i in idxs:
                if i <= last_i + 15:
                    continue
                if b["dates"][i] >= dt_start:
                    ds = b["dates"][i].strftime("%Y-%m-%d")
                    sig_by_date.setdefault(ds, []).append({
                        "symbol": s, "leg": leg, "price": b["c"][i], "score": b["score"][i]
                    })
                    last_i = i

    positions = []
    closed = []
    for cur_dt in all_dates:
        cur_str = cur_dt.strftime("%Y-%m-%d")
        surviving = []
        for pos in positions:
            b = stock_bars[pos["symbol"]]
            i = b["date_map"].get(cur_str)
            if i is None:
                surviving.append(pos)
                continue
            c = b["c"][i]; h = b["h"][i]; l = b["l"][i]; o = b["o"][i]; v = b["v"][i]
            e50 = b["e50"][i]; vsma50 = b["vsma50"][i]
            ep = pos["ep"]
            pos["bars"] += 1
            if c > pos["hc"]: pos["hc"] = c
            high_ret = (pos["hc"] - ep) / ep * 100.0
            cur_ret = (c - ep) / ep * 100.0
            sl_mult = 0.85 if pos["leg"] == 1 else 0.92
            be_trig = 15.0 if pos["leg"] == 1 else 10.0
            trail_mult = 0.75 if pos["leg"] == 1 else 0.82

            exited = False; exit_p = c; reason = ""
            if not pos["runner"]:
                if pos["be"] and l <= ep * 1.005:
                    exited = True; exit_p = min(o, ep * 1.005) if o < ep * 1.005 else ep * 1.005; reason = "BE"
                elif c <= ep * sl_mult:
                    exited = True; exit_p = c; reason = "SL"
                elif time_stop_bars > 0 and pos["bars"] >= time_stop_bars and cur_ret < 4.0:
                    exited = True; exit_p = c; reason = "TimeStop15d"
            else:
                trail = pos["peak"] * trail_mult
                if l <= trail:
                    exited = True; exit_p = min(o, trail) if o < trail else trail; reason = "Trail"
                elif pos["bars"] >= 10 and c < e50 and vsma50 > 0 and v > 1.2 * vsma50:
                    exited = True; exit_p = c; reason = "50EMA"

            if exited:
                pnl = round(pos["sh"] * (exit_p - ep), 2)
                pct = round((exit_p / ep - 1.0) * 100.0, 2)
                closed.append({"symbol": pos["symbol"], "leg": pos["leg"], "pnl": pnl, "pct": pct, "year": cur_str[:4], "bars": pos["bars"], "reason": reason})
            else:
                if high_ret >= be_trig: pos["be"] = True
                if high_ret >= 20.0 and not pos["runner"]:
                    pos["runner"] = True; pos["peak"] = pos["hc"]
                elif pos["runner"] and pos["hc"] > pos["peak"]:
                    pos["peak"] = pos["hc"]
                surviving.append(pos)
        positions = surviving

        sigs = sig_by_date.get(cur_str, [])
        if sigs and len(positions) < max_slots:
            if use_ranking:
                sigs = sorted(sigs, key=lambda x: x["score"], reverse=True)
            held = {p["symbol"] for p in positions}
            for sig in sigs:
                if sig["symbol"] in held: continue
                if len(positions) >= max_slots: break
                p = sig["price"]
                sh = int(slot_size / p)
                if sh < 1: continue
                positions.append({"symbol": sig["symbol"], "leg": sig["leg"], "ep": p, "sh": sh, "hc": p, "peak": p, "bars": 0, "be": False, "runner": False})
                held.add(sig["symbol"])

    wins = [t for t in closed if t["pnl"] > 0]
    losses = [t for t in closed if t["pnl"] <= 0]
    gw = sum(t["pnl"] for t in wins)
    gl = abs(sum(t["pnl"] for t in losses))
    pf = gw / gl if gl > 0 else 99.0
    wr = len(wins) / len(closed) * 100.0 if closed else 0.0
    net = sum(t["pnl"] for t in closed)
    avg_w = sum(t["pct"] for t in wins) / len(wins) if wins else 0.0
    avg_l = sum(t["pct"] for t in losses) / len(losses) if losses else 0.0
    avg_bars = sum(t["bars"] for t in closed) / len(closed) if closed else 0.0
    return {"trades": len(closed), "wr": wr, "pf": pf, "net": net, "avg_w": avg_w, "avg_l": avg_l, "avg_bars": avg_bars, "closed": closed}

if __name__ == "__main__":
    pdata, mcap = load_data()
    sb_v15 = build_combined_signals(pdata, mcap, leg2_vol_mult=1.5)
    sb_v20 = build_combined_signals(pdata, mcap, leg2_vol_mult=2.0)

    configs = [
        ("Current Unlimited (L1+L2 1.5x, No TimeStop, Rs25k)", sb_v15, 999, 25000.0, False, 0),
        ("Recommended 12 Slots (L1+L2 2.0x, Ranked + 15d Stop, Rs40k)", sb_v20, 12, 40000.0, True, 15),
        ("Recommended 10 Slots (L1+L2 2.0x, Ranked + 15d Stop, Rs50k)", sb_v20, 10, 50000.0, True, 15),
        ("Recommended 8 Slots (L1+L2 2.0x, Ranked + 15d Stop, Rs60k)", sb_v20, 8, 60000.0, True, 15),
    ]
    for label, sb, slots, sz, rank, ts in configs:
        r = run_sim(sb, max_slots=slots, slot_size=sz, use_ranking=rank, time_stop_bars=ts)
        print(f"{label:<60} | Trades={r['trades']:<4} | WR={r['wr']:>5.1f}% | PF={r['pf']:>4.2f} | Net=Rs {r['net']:>10,.2f} | AvgW={r['avg_w']:>+5.1f}% | AvgL={r['avg_l']:>+5.1f}% | AvgHold={r['avg_bars']:.0f}d")
