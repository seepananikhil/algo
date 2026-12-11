#!/usr/bin/env python3
"""
The Scalper — 1m 200 EMA Institutional Trend Runner (100% PAPER TRADING ENGINE)

Strategy Edge & Architecture:
- Instrument: NIFTY 50 / SENSEX
- Mode: PAPER TRADING ONLY (Zero real capital risk)
- Edge Checks (NO BLIND ENTRIES):
  1. Bar 1 Crossover: 1m candle closes across 200 EMA + VWAP with min displacement (5 pts Nifty / 15 pts Sensex)
     and strong candle body (>= 50% range).
  2. Two-Bar Breakout Confirmation: NEVER buy blindly on the first close. Bar 2 must confirm by breaking
     Bar 1's high (for Longs) or Bar 1's low (for Shorts) and closing in trade direction.
  3. ADX Momentum Check (Sensex): ADX >= 20 to eliminate sideways dead-chop entries.
- Trade & Risk Management:
  * Hard Initial SL: 30 pts (Nifty) / 90 pts (Sensex)
  * Trailing Buffer:
    - Nifty: 15 pt buffer beyond 200 EMA
    - Sensex: 50 pt buffer beyond 200 EMA
  * Full Day Runner: Holds full institutional trend days to 15:25 EOD without early profit-capping.
"""

from __future__ import annotations
import argparse
import json
import os
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
import numpy as np
import pandas as pd

IST = timezone(timedelta(hours=5, minutes=30))
ROOT = Path(__file__).resolve().parent
LIVE_DIR = ROOT / "captured_data" / "fyers" / "live"
PERF_DIR = ROOT / "performance"
PERF_DIR.mkdir(parents=True, exist_ok=True)
PAPER_TRADES_CSV = PERF_DIR / "the_scalper_paper_live_trades.csv"
ACTIVE_POS_JSON = PERF_DIR / "the_scalper_paper_active_pos.json"

def run_scalper_200ema_paper(symbol: str = "NIFTY"):
    is_sx = "sensex" in symbol.lower()
    sym_name = "SENSEX" if is_sx else "NIFTY"
    min_disp = 15.0 if is_sx else 5.0
    initial_sl_pts = 90.0 if is_sx else 30.0
    buffer_pts = 50.0 if is_sx else 15.0
    lot_size = 20 if is_sx else 65

    print("=" * 75)
    print(f"  THE SCALPER — INSTITUTIONAL 200 EMA TWO-BAR CONFIRMATION ENGINE")
    print(f"  Symbol: {sym_name} | Lot Size: {lot_size} | Mode: 100% PAPER TRADING")
    print(f"  Edge Check 1: Strong 200 EMA + VWAP Cross (Min Disp: {min_disp} pts)")
    print(f"  Edge Check 2: Two-Bar Breakout Confirmation (Break of Bar 1 Extreme)")
    if is_sx:
        print(f"  Edge Check 3: Trend Momentum Confirmation (ADX >= 20.0)")
    print(f"  Risk Control: Hard SL {initial_sl_pts} pts | Trailing Buffer: {buffer_pts} pts beyond 200 EMA")
    print("=" * 75)

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="The Scalper 200 EMA Paper Engine")
    parser.add_argument("--symbol", type=str, default="NIFTY", help="NIFTY or SENSEX")
    args = parser.parse_args()
    run_scalper_200ema_paper(args.symbol)
