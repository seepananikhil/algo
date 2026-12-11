# Options OHLC Data (NIFTY & SENSEX)

Historical Weekly Expiry Option Intraday OHLC data (1-minute candles) aligned with Spot Index candles, following the structure and design of [nifty50-historical-data](https://github.com/technovusin/nifty50-historical-data).

## Data Structure

Written by `scripts/fetch_weekly_options.py` (Kotak Neo): for each session it saves
**both** a combined per-day CSV **and** per-strike partitions under the date folder.

```text
options_data/
├── banknifty/
│   └── 1min/2026/11/2026-11-03/3150000/{CE,PE}.csv   (tracked so far; new dates gitignored)
├── nifty/
│   ├── 1min/
│   │   └── 2026/
│   │       └── 10/
│   │           ├── NIFTY_options_1min_2026-10-08.csv        # combined spot + ±15 strikes, CE+PE
│   │           └── NIFTY_options_1min_2026-10-15.csv
│   │       └── 11/
│   │           └── 2026-11-03/
│   │               ├── spot.csv                              # INDEX candles only
│   │               └── 2625000/{CE,PE}.csv                   # per-strike partitions
│   ├── parquet/               # DuckDB master catalogs (tracked; regenerable)
│   │   ├── .gitkeep
│   │   └── NIFTY_options_master.parquet
│   ├── scripts/
│   │   └── build_parquet.sql  # DuckDB script to compile Parquet files (paths relative to this folder — do not move)
│   └── README.md
│
└── sensex/
    ├── 1min/2026/10/SENSEX_options_1min_2026-10-08.csv
    ├── parquet/{.gitkeep, SENSEX_options_master.parquet}
    ├── scripts/build_parquet.sql
    └── README.md
```

> **Git hygiene (2026-12-11):** `.gitignore` now excludes `options_data/*/1min/`
> and `options_data/*/parquet/*.parquet`, so future daily fetches/rebuilds no
> longer flood `git status`. Files already tracked stay tracked. The 17.5k-file
> regenerable cache `captured_data/dhan_option_trade_cache/` (used by
> `scripts/backtest_real_options_5y.py`) is likewise ignored. To bring new
> 1min dates into git, force-add them, e.g.
> `git add -f options_data/nifty/1min/2026/12/...`.

## File Format

Each CSV file contains 1-minute candles for the spot index along with a strike ladder ($\pm 15$ strikes above and below the 09:15 open for both CE and PE):

| Column | Type | Description |
|---|---|---|
| `Epoch` | BIGINT | Unix timestamp (seconds since 1970-01-01) |
| `Timestamp` | TIMESTAMP | ISO 8601 format (`YYYY-MM-DDTHH:MM:SS`), IST |
| `InstrumentType` | VARCHAR | `INDEX` or `OPTION` |
| `Symbol` | VARCHAR | Full exchange symbol (e.g., `BSE:SENSEX24O0872500CE`) |
| `Expiry` | DATE | Expiry date (`YYYY-MM-DD`) |
| `OptionType` | VARCHAR | `CE`, `PE`, or empty for index |
| `Strike` | DOUBLE | Strike price |
| `SpotRef` | DOUBLE | 09:15 IST opening spot price used as anchor |
| `IndexClose` | DOUBLE | Simultaneous spot index close price for that minute |
| `Open` | DOUBLE | Candle open |
| `High` | DOUBLE | Candle high |
| `Low` | DOUBLE | Candle low |
| `Close` | DOUBLE | Candle close |
| `Volume` | BIGINT | Traded volume |
| `DuplicateCount`| INT | Duplicate resolution metric |

## Building Parquet for Fast Backtesting

Run from `options_data/nifty` or `options_data/sensex`:

```bash
duckdb -c ".read scripts/build_parquet.sql"
```

## Fast Backtesting Query Example (Python & DuckDB)

```python
import duckdb

# Query ATM and near-ATM calls on expiry day in milliseconds:
df = duckdb.query("""
    SELECT Timestamp, Symbol, Strike, OptionType, Close, IndexClose
    FROM 'options_data/sensex/parquet/SENSEX_options_master.parquet'
    WHERE Expiry = '2026-10-08'
      AND OptionType = 'CE'
      AND Strike BETWEEN 72000 AND 73000
    ORDER BY Epoch, Strike
""").df()

print(df.head())
```
