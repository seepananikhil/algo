"""
Backtest Old Leg 2 vs New 120d Anti-Wick Leg 2 across 4-year NSE data (2022-2026).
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

def build_signals(price_data, mcap, mode="new"):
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
        n = len(df)

        vol_sma50 = pd.Series(v).rolling(50, min_periods=20).mean().values
        vol_sma10 = pd.Series(v).rolling(10, min_periods=5).mean().values
        ema20 = pd.Series(c).ewm(span=20, adjust=False).mean().values
        ema50 = pd.Series(c).ewm(span=50, adjust=False).mean().values
        max_1000 = pd.Series(h).rolling(1000, min_periods=50).max().values

        prev_c = np.roll(c, 1)
        prev_vsma10 = np.roll(vol_sma10, 1)
        prev_vsma50 = np.roll(vol_sma50, 1)
        rng = h - l
        with np.errstate(divide="ignore", invalid="ignore"):
            wick_ratio = np.where(rng > 0, (c - l) / rng, 1.0)
            wick_ratio = np.nan_to_num(wick_ratio, nan=1.0)
            vr50 = np.where(vol_sma50 > 0, v / vol_sma50, 0.0)
            vr50 = np.nan_to_num(vr50, nan=0.0)

        win = 35 if mode == "old" else 120
        # 10 days ago max(win, ...)
        vol_ratio_arr = vr50
        max_vr_win = pd.Series(vol_ratio_arr).rolling(win, min_periods=20).max().shift(10).values
        max_c_win = pd.Series(c).rolling(win, min_periods=20).max().shift(10).values
        min_c_win = pd.Series(c).rolling(win, min_periods=20).min().shift(10).values

        base_common = (
            (c >= 20.0) &
            (c * v >= 25000000) &
            (c > o) &
            (c > prev_c) &
            (vr50 >= 1.5) &
            (c >= ema20) &
            (max_vr_win >= 3.0) &
            (max_c_win >= min_c_win * 1.15) &
            (prev_vsma10 < prev_vsma50 * 0.85)
        )
        if mode == "old":
            mask = base_common & (c <= max_1000 * 0.60)
        else:
            mask = base_common & (wick_ratio >= 0.65)

        stock_bars[s] = {
            "dates": df.index,
            "date_map": {d.strftime("%Y-%m-%d"): i for i, d in enumerate(df.index)},
            "c": c, "h": h, "l": l, "o": o, "v": v,
            "e50": ema50, "vsma50": vol_sma50, "mask": mask
        }
    return stock_bars

def run_sim(stock_bars, max_slots=15, slot_size=25000.0, sim_start="2022-01-01"):
    dt_start = pd.to_datetime(sim_start)
    all_dates = sorted(list(set(d for b in stock_bars.values() for d in b["dates"] if d >= dt_start)))
    sig_by_date = {}
    for s, b in stock_bars.items():
        idxs = np.where(b["mask"])[0]
        last_i = -999
        for i in idxs:
            if i <= last_i + 15:
                continue
            if b["dates"][i] >= dt_start:
                ds = b["dates"][i].strftime("%Y-%m-%d")
                sig_by_date.setdefault(ds, []).append({"symbol": s, "price": b["c"][i]})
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
            exited = False; exit_p = c; reason = ""
            if not pos["runner"]:
                if pos["be"] and l <= ep * 1.005:
                    exited = True; exit_p = min(o, ep * 1.005) if o < ep * 1.005 else ep * 1.005; reason = "BE"
                elif c <= ep * 0.92:  # -8% Leg 2 SL
                    exited = True; exit_p = c; reason = "SL -8%"
            else:
                trail = pos["peak"] * 0.82  # 18% trail
                if l <= trail:
                    exited = True; exit_p = min(o, trail) if o < trail else trail; reason = "Trail 18%"
                elif pos["bars"] >= 10 and c < e50 and vsma50 > 0 and v > 1.2 * vsma50:
                    exited = True; exit_p = c; reason = "50EMA Vol"

            if exited:
                pnl = round(pos["sh"] * (exit_p - ep), 2)
                pct = round((exit_p / ep - 1.0) * 100.0, 2)
                closed.append({"symbol": pos["symbol"], "pnl": pnl, "pct": pct, "year": cur_str[:4], "reason": reason})
            else:
                if high_ret >= 10.0: pos["be"] = True
                if high_ret >= 15.0 and not pos["runner"]:
                    pos["runner"] = True; pos["peak"] = pos["hc"]
                elif pos["runner"] and pos["hc"] > pos["peak"]:
                    pos["peak"] = pos["hc"]
                surviving.append(pos)
        positions = surviving

        sigs = sig_by_date.get(cur_str, [])
        if sigs and len(positions) < max_slots:
            held = {p["symbol"] for p in positions}
            for sig in sigs:
                if sig["symbol"] in held: continue
                if len(positions) >= max_slots: break
                p = sig["price"]
                sh = int(slot_size / p)
                if sh < 1: continue
                positions.append({"symbol": sig["symbol"], "ep": p, "sh": sh, "hc": p, "peak": p, "bars": 0, "be": False, "runner": False})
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
    return {"trades": len(closed), "wr": wr, "pf": pf, "net": net, "avg_w": avg_w, "avg_l": avg_l, "closed": closed}

if __name__ == "__main__":
    pdata, mcap = load_data()
    for label, mode, slots, sz in [
        ("Old Leg 2 (35d, <=0.60x top, No Wick)", "old", 15, 25000.0),
        ("New Leg 2 (120d, No Top Cap, Wick>=0.65)", "new", 15, 25000.0),
        ("New Leg 2 Concentrated (8 Slots, Rs 50k)", "new", 8, 50000.0),
    ]:
        sb = build_signals(pdata, mcap, mode=mode)
        r = run_sim(sb, max_slots=slots, slot_size=sz)
        print(f"{label:<45} | Trades={r['trades']:<4} | WR={r['wr']:>5.1f}% | PF={r['pf']:>4.2f} | Net=Rs {r['net']:>10,.2f} | AvgW={r['avg_w']:>+5.1f}% | AvgL={r['avg_l']:>+5.1f}%")
