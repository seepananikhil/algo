"""
Midpoint Scalper Strategy Package
=================================
High-Frequency Level Breakout & Midpoint Mean-Reversion for NIFTY Options
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import midpoint_strategy
import backtest_midpoint_strategy

__all__ = ["midpoint_strategy", "backtest_midpoint_strategy"]

# ---------------------------------------------------------------------------
# Phase mode (version switch — rules are never deleted, only gated here):
#   "all"           : SL_FLIP + REENTRY + REV2 + REV3 (shipped default, v2)
#   "first_reverse" : SL_FLIP + REV2 + REV3, no same-side REENTRY (leaner)
#   "first_only"    : first trade of the day only
# Flip this one line to change behaviour; restart app_server to apply live.
# Backtest (2021-12..2026-12): all=1541tr/+8918pts/dd247 | first_reverse=
# 1341tr/+8223pts/dd194 | first_only=982tr/+5030pts/dd201.
# ---------------------------------------------------------------------------
PHASE_MODE = "first_reverse"


def midpoint_entry_signal(bars):
    """Return the first eligible Scalper entry from completed minute candles."""
    if len(bars) < 3:
        return None
    first, second, third = bars[:3]
    high, low = first["high"], first["low"]
    opening_mid = (high + low) / 2

    def entry_at(index, sign, midpoint, kind, range_end=0):
        bar = bars[index]
        opening = bars[:range_end + 1]
        return {"index": index, "sign": sign, "entry": bar["close"], "midpoint": midpoint,
                "hm": bar["hm"], "kind": kind, "range_high": max(c["high"] for c in opening),
                "range_low": min(c["low"] for c in opening), "range_fixed_at": bars[range_end]["hm"]}

    def buffer_confirmed(index, sign, midpoint):
        """Late entries (>09:35) must CLOSE beyond the midpoint buffer on the trade side.

        A trigger candle that only closes inside/near the buffer band (e.g. Dec-10: close
        +1.95 past mid vs 5.0 buffer) never confirmed - invalidate the setup instead of
        entering. Early (<=09:35) setups keep their existing close conditions.
        """
        bar = bars[index]
        if bar["hm"] <= "09:35":
            return True
        return sign * bar["close"] - sign * midpoint > midpoint_strategy.MIDPOINT_BUFFER_POINTS

    if high - low >= 20:
        # Wick-retest entry: bar 3 must touch the midpoint zone (within 3pts) and
        # CLOSE back beyond midpoint. The old green/red-close rule (close beyond
        # own open) is intentionally dropped — a long lower wick through midpoint
        # that closes back above it already shows buyers defending the level
        # (Dec-7: 09:17 low -5.45 through mid, close +8.65 above -> entry).
        # Far-entry guard lives in midpoint_day_trades (early BOUNCE dist cap).
        if second["close"] > opening_mid and third["low"] <= opening_mid + 3:
            if third["close"] > opening_mid:
                return entry_at(2, 1, opening_mid, "BOUNCE")
        elif second["close"] < opening_mid and third["high"] >= opening_mid - 3:
            if third["close"] < opening_mid:
                return entry_at(2, -1, opening_mid, "BOUNCE")

    end, sign = None, None
    for i in range(1, min(4, len(bars))):
        bar = bars[i]
        if bar["high"] > high and bar["close"] > bar["open"] and bar["close"] >= first["close"]:
            end, sign = i, 1
            break
        if bar["low"] < low and bar["close"] < bar["open"] and bar["close"] <= first["close"]:
            end, sign = i, -1
            break
        if i == 1 and first["close"] != first["open"]:
            bias = 1 if first["close"] > first["open"] else -1
            if bias * (bar["close"] - first["close"]) >= 0:
                end, sign = i, bias
                break
    if end is None:
        if len(bars) < 4 or high - low < 20 or abs(first["close"] - first["open"]) < 30:
            return None
        # A confirmed first-candle bounce takes precedence over a later breakout.
        sign = 1 if first["close"] > first["open"] else -1
        fourth = bars[3]
        mid = sign * opening_mid
        third_touch = third["low"] if sign == 1 else -third["high"]
        third_edge = third["high"] if sign == 1 else -third["low"]
        start = 3
        if sign * first["close"] > mid > sign * second["close"] and third_touch <= mid + 3:
            if sign * third["close"] > max(mid, sign * third["open"]):
                if sign * fourth["close"] > max(sign * fourth["open"], third_edge):
                    return entry_at(3, sign, opening_mid, "BOUNCE")
                start = 4
        end = 0
    else:
        while end < 4:
            if end + 1 >= len(bars):
                return None
            bar = bars[end + 1]
            if sign * bar["close"] <= max(sign * bar["open"], sign * bars[end]["close"]):
                break
            end += 1
        start = max(2, end + 1)
    swing = bars[:end + 1]
    high = max(bar["high"] for bar in swing)
    low = min(bar["low"] for bar in swing)
    width = high - low
    if width < 20:
        return None
    midpoint = (high + low) / 2
    mid = sign * midpoint
    edge = high if sign == 1 else -low
    broke = False
    for i in range(start, len(bars)):
        bar, previous = bars[i], bars[i - 1]
        if bar["hm"] > "10:00":
            break
        near = bar["low"] if sign == 1 else -bar["high"]
        far = bar["high"] if sign == 1 else -bar["low"]
        prev_near = previous["low"] if sign == 1 else -previous["high"]
        opening, close = sign * bar["open"], sign * bar["close"]
        if close > max(mid, opening) and (near <= mid + 3 or mid - 10 <= prev_near <= mid + 3):
            if not buffer_confirmed(i, sign, midpoint):
                return None  # late weak close inside buffer -> setup invalidated (Dec-10 case)
            return entry_at(i, sign, midpoint, "BOUNCE", end)
        spread = max(0.01, far - near)
        if not broke and bar["hm"] <= "09:35" and close > max(edge, opening):
            if width <= 70 and (close - opening) / spread >= 0.50 and (far - close) / spread <= 0.15:
                if buffer_confirmed(i, sign, midpoint):
                    return entry_at(i, sign, midpoint, "IMP_BO", end)
            if width > 70 and close - opening >= 15 and (far - close) / spread <= 0.10:
                if buffer_confirmed(i, sign, midpoint):
                    return entry_at(i, sign, midpoint, "IMP_BO_GT70", end)
        if not broke and i <= start + 6 and close < min(mid - 6, opening):
            broke = True
            continue
        if broke and i <= start + 8 and far >= mid - 3 and close <= mid:
            if (far - max(opening, close)) / spread >= 0.35:
                if buffer_confirmed(i, -sign, midpoint):
                    return entry_at(i, -sign, midpoint, "BRK_RETEST_REV", end)
                return None  # late reverse entry did not close beyond buffer -> invalidated
    return None


def midpoint_trade_exit(bars, signal):
    """Replay the exporter stop, target and trailing rules on closed candles."""
    i, sign = signal["index"], signal["sign"]
    entry, mid = sign * signal["entry"], sign * signal["midpoint"]
    stop, target, best = entry - 30, entry + 100, entry
    trailing = False
    for j in range(i + 1, min(len(bars), i + 61)):
        bar = bars[j]
        adverse = bar["low"] if sign == 1 else -bar["high"]
        favorable = bar["high"] if sign == 1 else -bar["low"]
        if adverse <= stop:
            return j, sign * stop, "TRAIL_STOP" if trailing else "STOP"
        if favorable >= target:
            return j, sign * target, "TARGET"
        # Structural SL: adverse wick beyond midpoint+7 AND close beyond midpoint+10
        # on the wrong side exits at the wick-buffer level. Two buffers by design:
        # wick7 = how far price spikes THROUGH midpoint (intrusion depth),
        # close10 = how far the candle must SETTLE beyond midpoint (confirmation).
        # A poke without settlement (Mar-24) survives; poke+settle (Oct-6) exits.
        # Backtested v2: 1761->1541 trades, +7765->+8918 pts, avg 4.41->5.79,
        # maxDD 366->247 (2021-2026 archive). Supersedes wick5/close7 (+8551).
        _raw_mid = signal["midpoint"]
        _lvl = _raw_mid - 7 if sign == 1 else _raw_mid + 7
        # The exit level must actually have been REACHED favourably (entry,
        # a prior bar, or this bar) before it can be booked as an exit price.
        # Without this guard a far-from-midpoint entry (e.g. a TRAIL_FLIP)
        # fires MID_WICK_SOFT on the next bar merely for remaining beyond
        # mid+-10 and books mid+-7 even though price never traded there
        # (Dec-02-2026 audit: claimed 25743.67, high was only 25683.70).
        _reached_mid_exit = max(best, favorable) >= sign * _lvl
        _wick_hit = (bar["low"] < _raw_mid - 7) if sign == 1 else (bar["high"] > _raw_mid + 7)
        _close_wrong = (bar["close"] < _raw_mid - 10) if sign == 1 else (bar["close"] > _raw_mid + 10)
        if _wick_hit and _close_wrong and _reached_mid_exit:
            return j, _lvl, "MID_WICK_SOFT"
        if j == i + 60:
            return j, bar["close"], "TIME_EXIT"
        best = max(best, favorable)
        # NOTE: the old +18 profit-lock stage (stop -> min(entry+5, mid-3)) is
        # REMOVED (2026-12, archive-validated): it tagged out normal pullbacks
        # at MFE 18-25 (that bucket averaged -11.58 pts) and pushed the day into
        # weaker REV2 follow-ups. Removing it: +8352->+8834 pts, avg 6.24->6.80,
        # TRAIN 5.42->5.82 / TEST 7.51->8.32, maxDD 288->245. The +5 floor now
        # only enters via the +25 trail below, which is also where trailing
        # is first flagged.
        if best - entry >= 25:
            trailing = True
            if best - entry >= 45:
                candidate = best - 4
            elif j >= i + 6:
                swing = min(b["low"] if sign == 1 else -b["high"] for b in bars[j - 5:j + 1])
                candidate = min(swing - 2, best - 8)
            else:
                candidate = best - 10
            stop = max(stop, entry + 5, candidate)
    return None


def _exit_index(bars, signal, sl_pts=30.0, target_pts=100.0):
    """Index of the exit bar under midpoint_trade_exit's rules (SL30/TGT100 trail)."""
    i, sign = signal["index"], signal["sign"]
    entry, mid = sign * signal["entry"], sign * signal["midpoint"]
    stop, target, best = entry - sl_pts, entry + target_pts, entry
    for j in range(i + 1, min(len(bars), i + 61)):
        bar = bars[j]
        adverse = bar["low"] if sign == 1 else -bar["high"]
        favorable = bar["high"] if sign == 1 else -bar["low"]
        if adverse <= stop or favorable >= target or j == i + 60:
            return j
        _raw_mid = signal["midpoint"]
        _lvl = _raw_mid - 7 if sign == 1 else _raw_mid + 7
        _reached_mid_exit = max(best, favorable) >= sign * _lvl
        _wick_hit = (bar["low"] < _raw_mid - 7) if sign == 1 else (bar["high"] > _raw_mid + 7)
        _close_wrong = (bar["close"] < _raw_mid - 10) if sign == 1 else (bar["close"] > _raw_mid + 10)
        if _wick_hit and _close_wrong and _reached_mid_exit:
            return j
        best = max(best, favorable)
        if best - entry >= 25:
            if best - entry >= 45:
                cand = best - 4
            elif j >= i + 6:
                cand = min(min(b["low"] if sign == 1 else -b["high"] for b in bars[j - 5:j + 1]) - 2, best - 8)
            else:
                cand = best - 10
            stop = max(stop, entry + 5, cand)
    return i


def _scan_same_range(bars, start, sign, midpoint, range_high, range_low):
    """Next BOUNCE/IMP trigger in the already-fixed range for follow-up phases."""
    buf = midpoint_strategy.MIDPOINT_BUFFER_POINTS
    for i in range(start, len(bars)):
        bar = bars[i]
        if bar["hm"] > "10:00":
            break
        near = bar["low"] if sign == 1 else -bar["high"]
        prev = bars[i - 1]
        prev_near = prev["low"] if sign == 1 else -prev["high"]
        opening, close = sign * bar["open"], sign * bar["close"]
        smid = sign * midpoint
        if close > max(smid, opening) and (near <= smid + 3 or smid - 10 <= prev_near <= smid + 3):
            if bar["hm"] > "09:35" and not (sign * bar["close"] - sign * midpoint > buf):
                return None
            return {"index": i, "sign": sign, "entry": bar["close"], "midpoint": midpoint,
                    "hm": bar["hm"], "kind": "BOUNCE",
                    "range_high": range_high, "range_low": range_low,
                    "range_fixed_at": bars[0]["hm"]}
        spread = max(0.01, bar["high"] - bar["low"])
        edge = range_high if sign == 1 else -range_low
        if bar["hm"] <= "09:35" and close > max(edge, opening):
            width = range_high - range_low
            if width <= 70 and (close - opening) / spread >= 0.50 and (edge - close) / spread <= 0.15:
                if bar["hm"] > "09:35" and not (sign * bar["close"] - sign * midpoint > buf):
                    return None
                return {"index": i, "sign": sign, "entry": bar["close"], "midpoint": midpoint,
                        "hm": bar["hm"], "kind": "IMP_BO",
                        "range_high": range_high, "range_low": range_low,
                        "range_fixed_at": bars[0]["hm"]}
            if width > 70 and close - opening >= 15 and (edge - close) / spread <= 0.10:
                if bar["hm"] > "09:35" and not (sign * bar["close"] - sign * midpoint > buf):
                    return None
                return {"index": i, "sign": sign, "entry": bar["close"], "midpoint": midpoint,
                        "hm": bar["hm"], "kind": "IMP_BO_GT70",
                        "range_high": range_high, "range_low": range_low,
                        "range_fixed_at": bars[0]["hm"]}
    return None


def _wide_range_delayed_signal(bars):
    """09:18 delayed-rejection fallback, wide ranges only (opening range > 60pts).

    Backtested gate (2021-12..2026-12 archive, first-trade only): added 47 trades,
    +450.7 pts (TRAIN +5.59 avg n=14, TEST +11.29 avg n=33) vs the ungated variant's
    -101.35 pts. Only consulted when the core engine finds no signal, so existing
    entries are never displaced. Feb-26 (range 43.35) correctly stays excluded.
    """
    if len(bars) < 4:
        return None
    first, second, third, fourth = bars[:4]
    range_high, range_low = first["high"], first["low"]
    if range_high - range_low <= 60:
        return None
    midpoint = (range_high + range_low) / 2
    buf = midpoint_strategy.MIDPOINT_BUFFER_POINTS
    if (second["close"] < midpoint
            and third["close"] <= midpoint + 0.10
            and third["high"] <= midpoint + 1.5
            and fourth["close"] <= midpoint - buf
            and fourth["close"] < fourth["open"]):
        sign = -1
    elif (second["close"] > midpoint
            and third["close"] >= midpoint - 0.10
            and third["low"] >= midpoint - 1.5
            and fourth["close"] >= midpoint + buf
            and fourth["close"] > fourth["open"]):
        sign = 1
    else:
        return None
    return {"index": 3, "sign": sign, "entry": fourth["close"], "midpoint": midpoint,
            "hm": fourth["hm"], "kind": "BOUNCE",
            "range_high": range_high, "range_low": range_low,
            "range_fixed_at": first["hm"]}


def _immediate_flip_signal(bars, exit_index, sign, midpoint, range_high, range_low, kind):
    """Opposite-side entry at the exit bar's close, or None if the late buffer
    guard (>09:35 must close beyond MIDPOINT_BUFFER_POINTS) rejects it."""
    bar = bars[exit_index]
    buf = midpoint_strategy.MIDPOINT_BUFFER_POINTS
    if bar["hm"] > "09:35" and not (-sign * bar["close"] + sign * midpoint > buf):
        return None
    return {"index": exit_index, "sign": -sign, "entry": bar["close"], "midpoint": midpoint,
            "hm": bar["hm"], "kind": kind,
            "range_high": range_high, "range_low": range_low,
            "range_fixed_at": bars[0]["hm"]}


def midpoint_day_trades(bars):
    """Full-day phase machine: first entry, then SL_FLIP / REENTRY / REV2 / REV3 follow-ups.

    - STOP exit  -> immediate opposite-side flip at the stop bar's close (SL_FLIP);
      if the flip also stops, rescan the same range for the flip-back entry (REV3).
    - TRAIL_STOP exit -> rescan same range (same side = REENTRY, opposite = REV2).
      NOTE: an immediate flip on TRAIL_STOP (TRAIL_FLIP) was tested 2026-12 and
      REMOVED: its apparent edge was an unreachable MID_WICK_SOFT exit bug
      (booking mid+-7 without price trading there). With the reachable guard in
      midpoint_trade_exit/_exit_index, flips average only +3.96 pts and lose on
      avg/trade in both splits vs the REV2 rescan — no validated subset.
    - TARGET/TIME_EXIT end the day (23-Nov: single ride, no re-entries).
    Max 3 trades/day. Late (>09:35) follow-ups must close beyond the midpoint buffer.
    Returns list of (signal_dict_with_kind, exit_outcome_or_None).
    """
    out = []
    sig = midpoint_entry_signal(bars) or _wide_range_delayed_signal(bars)
    if not sig:
        return out
    # Far-entry guard (user rule): never chase an early BOUNCE entry that closes
    # >30pts from midpoint — enter on the retest candle itself or let it go.
    # (Dec-7 old behaviour: 09:18 entry at +31.95 from mid -> now void.
    #  IMP_BO breakouts are exempt: far entries are by design there.)
    if sig["kind"] == "BOUNCE" and sig["index"] <= 3 and abs(sig["entry"] - sig["midpoint"]) > 30:
        return out
    ex = midpoint_trade_exit(bars, sig)
    if not ex:
        return out
    out.append(({**sig, "kind": sig["kind"]}, ex))
    if PHASE_MODE == "first_only":
        return out
    range_high = max(c["high"] for c in bars[:sig["index"] + 1])
    range_low = min(c["low"] for c in bars[:sig["index"] + 1])
    buf = midpoint_strategy.MIDPOINT_BUFFER_POINTS
    phase = 1
    while phase < 3 and len(out) < 3:
        psig, pex = out[-1]
        pidx, pprice, preason = pex
        psign = psig["sign"]
        mid = psig["midpoint"]
        if preason == "STOP" and phase == 1:
            s2 = _immediate_flip_signal(bars, pidx, psign, mid, range_high, range_low, "SL_FLIP")
            if not s2:
                break
        elif preason == "STOP":
            s2 = _scan_same_range(bars, pidx + 1, -psign, mid, range_high, range_low)
            if not s2:
                break
            s2 = {**s2, "kind": "REV3"}
        elif preason != "TRAIL_STOP":
            break  # TARGET / TIME_EXIT / MID_WICK_SOFT end the day (23-Nov: single ride, no re-entries)
        else:
            if PHASE_MODE == "first_reverse":
                # Leaner version: no same-side REENTRY; only opposite-side REV2.
                s2 = _scan_same_range(bars, pidx + 1, -psign, mid, range_high, range_low)
                if not s2:
                    break
                s2 = {**s2, "kind": "REV2"}
            else:
                s2 = _scan_same_range(bars, pidx + 1, psign, mid, range_high, range_low)
                if s2 is None:
                    s2 = _scan_same_range(bars, pidx + 1, -psign, mid, range_high, range_low)
                if not s2:
                    break
                s2 = {**s2, "kind": "REENTRY" if s2["sign"] == psign else "REV2"}
        ex2 = midpoint_trade_exit(bars, s2)
        if not ex2:
            break
        out.append((s2, ex2))
        phase += 1
    return out
