#!/usr/bin/env python3
"""
Fetch 5-Year 1-Minute Historical Data from DhanHQ Data APIs:
1. India VIX (IDX_I, securityId=21)
2. SENSEX Spot (IDX_I, securityId=51)
3. NIFTY 50 Spot (IDX_I, securityId=13)
4. Optional: Rolling 1-Minute Expired Options (/v2/charts/rollingoption) for SENSEX & NIFTY

Saves yearly CSVs under captured_data/dhan_*/1min/ so each file stays well under GitHub's 100MB limit.
"""

import argparse
import os
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
import pandas as pd
import requests

ROOT = Path(__file__).resolve().parent.parent
IST = timezone(timedelta(hours=5, minutes=30))

INDEX_SPECS = {
    "india_vix": {"securityId": "21", "exchangeSegment": "IDX_I", "out_dir": ROOT / "captured_data" / "dhan_india_vix" / "1min", "prefix": "INDIA_VIX_1min"},
    "sensex":    {"securityId": "51", "exchangeSegment": "IDX_I", "out_dir": ROOT / "captured_data" / "dhan_sensex" / "1min",    "prefix": "SENSEX_1min"},
    "nifty":     {"securityId": "13", "exchangeSegment": "IDX_I", "out_dir": ROOT / "captured_data" / "dhan_nifty50" / "1min",   "prefix": "NIFTY_1min"},
}


def post_with_retry(url: str, payload: dict, token: str, retries: int = 4) -> dict | None:
    headers = {"Content-Type": "application/json", "Accept": "application/json", "access-token": token}
    for attempt in range(retries):
        resp = requests.post(url, json=payload, headers=headers, timeout=25)
        if resp.status_code == 200:
            return resp.json()
        if resp.status_code == 429:
            wait = 2.0 * (attempt + 1)
            print(f"  [429 rate-limit] sleeping {wait:.1f}s...")
            time.sleep(wait)
            continue
        print(f"  [HTTP {resp.status_code}] {resp.text[:240]}")
        if resp.status_code in (401, 403):
            raise RuntimeError(f"Dhan Auth/Plan Error ({resp.status_code}): {resp.text[:240]}")
        time.sleep(1.0)
    return None


def fetch_index_1m(name: str, token: str, start_dt: datetime, end_dt: datetime) -> None:
    spec = INDEX_SPECS[name]
    out_dir: Path = spec["out_dir"]
    out_dir.mkdir(parents=True, exist_ok=True)
    url = "https://api.dhan.co/v2/charts/intraday"

    all_rows = []
    cur = start_dt
    while cur <= end_dt:
        chunk_end = min(end_dt, cur + timedelta(days=59))
        payload = {
            "securityId": spec["securityId"],
            "exchangeSegment": spec["exchangeSegment"],
            "instrument": "INDEX",
            "interval": "1",
            "oi": False,
            "fromDate": cur.strftime("%Y-%m-%d 09:15:00"),
            "toDate": chunk_end.strftime("%Y-%m-%d 15:30:00"),
        }
        data = post_with_retry(url, payload, token)
        if data and data.get("timestamp"):
            ts_list = data["timestamp"]
            df_chunk = pd.DataFrame({
                "Epoch": ts_list,
                "Timestamp": [datetime.fromtimestamp(t, tz=IST).strftime("%Y-%m-%dT%H:%M:%S") for t in ts_list],
                "Open": data["open"],
                "High": data["high"],
                "Low": data["low"],
                "Close": data["close"],
                "Volume": data.get("volume", [0] * len(ts_list)),
            })
            all_rows.append(df_chunk)
            print(f"[{name}] {cur.strftime('%Y-%m-%d')} -> {chunk_end.strftime('%Y-%m-%d')}: {len(df_chunk)} bars")
        else:
            print(f"[{name}] {cur.strftime('%Y-%m-%d')} -> {chunk_end.strftime('%Y-%m-%d')}: 0 bars")
        cur = chunk_end + timedelta(days=1)
        time.sleep(0.35)

    if not all_rows:
        print(f"[{name}] No data fetched.")
        return

    full = pd.concat(all_rows, ignore_index=True).drop_duplicates(subset=["Epoch"]).sort_values("Epoch")
    full["Year"] = full["Timestamp"].str.slice(0, 4)
    for yr, grp in full.groupby("Year"):
        fp = out_dir / f"{spec['prefix']}_{yr}.csv"
        grp.drop(columns=["Year"]).to_csv(fp, index=False)
        print(f"  Saved {fp.relative_to(ROOT)} ({len(grp):,} rows)")


def fetch_rolling_options(symbol: str, token: str, start_dt: datetime, end_dt: datetime, strikes: list[str]) -> None:
    is_sx = symbol.upper() == "SENSEX"
    seg = "BSE_FNO" if is_sx else "NSE_FNO"
    sid = "51" if is_sx else "13"
    out_dir = ROOT / "captured_data" / f"dhan_{symbol.lower()}_options" / "1min"
    out_dir.mkdir(parents=True, exist_ok=True)
    url = "https://api.dhan.co/v2/charts/rollingoption"

    for strike_lbl in strikes:
        for opt_type in ("CALL", "PUT"):
            all_rows = []
            cur = start_dt
            while cur <= end_dt:
                chunk_end = min(end_dt, cur + timedelta(days=1))
                payload = {
                    "exchangeSegment": seg,
                    "interval": "1",
                    "securityId": sid,
                    "instrument": "OPTIDX",
                    "expiryFlag": "WEEK",
                    "expiryCode": 1,
                    "strike": strike_lbl,
                    "drvOptionType": opt_type,
                    "requiredData": ["open", "high", "low", "close", "iv", "volume", "strike", "oi", "spot"],
                    "fromDate": cur.strftime("%Y-%m-%d"),
                    "toDate": chunk_end.strftime("%Y-%m-%d"),
                }
                data = post_with_retry(url, payload, token)
                node = (data or {}).get("data", {}).get("ce" if opt_type == "CALL" else "pe") if isinstance(data, dict) else None
                if node and node.get("timestamp"):
                    ts_list = node["timestamp"]
                    df_c = pd.DataFrame({
                        "Epoch": ts_list,
                        "Timestamp": [datetime.fromtimestamp(t, tz=IST).strftime("%Y-%m-%dT%H:%M:%S") for t in ts_list],
                        "Open": node.get("open", []),
                        "High": node.get("high", []),
                        "Low": node.get("low", []),
                        "Close": node.get("close", []),
                        "Volume": node.get("volume", []),
                        "OI": node.get("oi", []),
                        "IV": node.get("iv", []),
                        "Strike": node.get("strike", []),
                        "Spot": node.get("spot", []),
                    })
                    all_rows.append(df_c)
                    print(f"[{symbol} {strike_lbl} {opt_type}] {cur.strftime('%Y-%m-%d')} -> {chunk_end.strftime('%Y-%m-%d')}: {len(df_c)} bars")
                cur = chunk_end + timedelta(days=1)
                time.sleep(0.4)

            if all_rows:
                full = pd.concat(all_rows, ignore_index=True).drop_duplicates(subset=["Epoch"]).sort_values("Epoch")
                full["Year"] = full["Timestamp"].str.slice(0, 4)
                safe_s = strike_lbl.replace("+", "P").replace("-", "M")
                for yr, grp in full.groupby("Year"):
                    fp = out_dir / f"{symbol.upper()}_{safe_s}_{opt_type}_1min_{yr}.csv"
                    grp.drop(columns=["Year"]).to_csv(fp, index=False)
                    print(f"  Saved {fp.relative_to(ROOT)} ({len(grp):,} rows)")


def main():
    p = argparse.ArgumentParser(description="Fetch 5y 1m historical index & rolling options data from DhanHQ")
    p.add_argument("--token", default=os.environ.get("DHAN_ACCESS_TOKEN", ""), help="DhanHQ JWT access token")
    p.add_argument("--start", default="2021-12-01", help="Start date YYYY-MM-DD")
    p.add_argument("--end", default=datetime.now(IST).strftime("%Y-%m-%d"), help="End date YYYY-MM-DD")
    p.add_argument("--indices", default="india_vix,sensex,nifty", help="Comma-separated: india_vix,sensex,nifty")
    p.add_argument("--options", action="store_true", help="Also fetch rolling 1m expired options (ATM)")
    p.add_argument("--opt-symbols", default="SENSEX,NIFTY", help="Comma-separated option symbols: SENSEX,NIFTY")
    p.add_argument("--strikes", default="ATM", help="Comma-separated rolling strikes, e.g. ATM,ATM+3,ATM-2")
    args = p.parse_args()

    if not args.token:
        raise SystemExit("ERROR: Provide --token <DHAN_JWT> or set DHAN_ACCESS_TOKEN")

    start_dt = datetime.strptime(args.start, "%Y-%m-%d")
    end_dt = datetime.strptime(args.end, "%Y-%m-%d")

    for idx_name in [x.strip() for x in args.indices.split(",") if x.strip()]:
        if idx_name in INDEX_SPECS:
            fetch_index_1m(idx_name, args.token, start_dt, end_dt)

    if args.options:
        strikes = [s.strip() for s in args.strikes.split(",") if s.strip()]
        opt_syms = [x.strip().upper() for x in args.opt_symbols.split(",") if x.strip()]
        if "SENSEX" in opt_syms:
            fetch_rolling_options("SENSEX", args.token, max(start_dt, datetime(2023, 5, 15)), end_dt, strikes)
        if "NIFTY" in opt_syms:
            fetch_rolling_options("NIFTY", args.token, start_dt, end_dt, strikes)


if __name__ == "__main__":
    main()
