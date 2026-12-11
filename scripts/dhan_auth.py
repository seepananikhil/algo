#!/usr/bin/env python3
"""
Automated DhanHQ v2 Token Manager (TOTP + PIN auto-login & RenewToken).

Reads credentials from .env (or environment):
  DHAN_CLIENT_ID
  DHAN_TOTP_SECRET
  DHAN_PIN           (required for unattended TOTP login after expiry)
  DHAN_ACCESS_TOKEN
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pyotp
import requests

ROOT = Path(__file__).resolve().parent.parent
ENV_FILE = ROOT / ".env"
IST = timezone(timedelta(hours=5, minutes=30))


def load_env_dict() -> dict[str, str]:
    vals: dict[str, str] = {}
    if ENV_FILE.exists():
        for line in ENV_FILE.read_text(encoding="utf-8", errors="ignore").splitlines():
            s = line.strip()
            if not s or s.startswith("#") or "=" not in s:
                continue
            k, v = s.split("=", 1)
            vals[k.strip()] = v.strip().strip('"').strip("'")
    for k in ("DHAN_CLIENT_ID", "DHAN_TOTP_SECRET", "DHAN_PIN", "DHAN_ACCESS_TOKEN"):
        if os.environ.get(k):
            vals[k] = os.environ[k].strip()
    return vals


def save_env_key(key: str, value: str) -> None:
    lines = ENV_FILE.read_text(encoding="utf-8", errors="ignore").splitlines() if ENV_FILE.exists() else []
    updated = False
    new_lines = []
    for line in lines:
        if line.strip().startswith(f"{key}="):
            new_lines.append(f"{key}={value}")
            updated = True
        else:
            new_lines.append(line)
    if not updated:
        new_lines.append(f"{key}={value}")
    ENV_FILE.write_text("\n".join(new_lines) + "\n", encoding="utf-8")
    os.environ[key] = value


def decode_jwt_exp(token: str) -> int | None:
    try:
        parts = token.split(".")
        if len(parts) < 2:
            return None
        pad = parts[1] + "=" * (-len(parts[1]) % 4)
        payload = json.loads(base64.urlsafe_b64decode(pad))
        return int(payload["exp"]) if "exp" in payload else None
    except Exception:
        return None


def is_token_valid(token: str, min_remaining_sec: int = 3600) -> bool:
    if not token:
        return False
    exp = decode_jwt_exp(token)
    if exp is None:
        return False
    return (exp - time.time()) > min_remaining_sec


def renew_active_token(token: str, client_id: str) -> str | None:
    """Extend an active (non-expired) DhanHQ v2 token by another 24h."""
    if not token or not client_id:
        return None
    try:
        resp = requests.get(
            "https://api.dhan.co/v2/RenewToken",
            headers={
                "access-token": token,
                "dhanClientId": client_id,
                "Accept": "application/json",
            },
            timeout=15,
        )
        if resp.status_code == 200:
            data = resp.json()
            new_tok = data.get("accessToken") or data.get("token")
            if new_tok:
                save_env_key("DHAN_ACCESS_TOKEN", new_tok)
                print(f"[DhanAuth] RenewToken succeeded; new token saved to .env")
                return new_tok
        print(f"[DhanAuth] RenewToken HTTP {resp.status_code}: {resp.text[:200]}")
    except Exception as exc:
        print(f"[DhanAuth] RenewToken error: {exc}")
    return None


def generate_token_with_totp(client_id: str, pin: str, totp_secret: str) -> str | None:
    """Generate a fresh 24h DhanHQ access token using Client ID, PIN, and TOTP."""
    if not (client_id and pin and totp_secret):
        return None
    totp_code = pyotp.TOTP(totp_secret).now()
    try:
        resp = requests.post(
            "https://auth.dhan.co/app/generateAccessToken",
            params={
                "dhanClientId": client_id,
                "pin": pin,
                "totp": totp_code,
            },
            headers={"Accept": "application/json"},
            timeout=15,
        )
        if resp.status_code == 200:
            data = resp.json()
            new_tok = data.get("accessToken")
            if new_tok:
                save_env_key("DHAN_ACCESS_TOKEN", new_tok)
                exp = decode_jwt_exp(new_tok)
                exp_str = datetime.fromtimestamp(exp, tz=IST).strftime("%Y-%m-%d %H:%M IST") if exp else "24h"
                print(f"[DhanAuth] Generated fresh token via TOTP (expires {exp_str})")
                return new_tok
        print(f"[DhanAuth] generateAccessToken HTTP {resp.status_code}: {resp.text[:240]}")
    except Exception as exc:
        print(f"[DhanAuth] generateAccessToken error: {exc}")
    return None


def get_valid_dhan_token(force_refresh: bool = False, min_remaining_sec: int = 3600) -> str:
    env = load_env_dict()
    token = env.get("DHAN_ACCESS_TOKEN", "")
    client_id = env.get("DHAN_CLIENT_ID", "")
    pin = env.get("DHAN_PIN", "")
    totp_secret = env.get("DHAN_TOTP_SECRET", "")

    if not force_refresh and is_token_valid(token, min_remaining_sec=min_remaining_sec):
        return token

    if client_id and pin and totp_secret:
        new_tok = generate_token_with_totp(client_id, pin, totp_secret)
        if new_tok:
            return new_tok

    if token and client_id and is_token_valid(token, min_remaining_sec=0):
        renewed = renew_active_token(token, client_id)
        if renewed:
            return renewed

    if is_token_valid(token, min_remaining_sec=0):
        return token

    raise RuntimeError(
        "Dhan token is missing or expired. Add DHAN_PIN to .env for automatic TOTP login, "
        "or update DHAN_ACCESS_TOKEN in .env."
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser(description="Check or refresh DhanHQ access token")
    p.add_argument("--refresh", action="store_true", help="Force refresh/renew token now")
    args = p.parse_args()
    tok = get_valid_dhan_token(force_refresh=args.refresh)
    exp = decode_jwt_exp(tok)
    exp_str = datetime.fromtimestamp(exp, tz=IST).strftime("%Y-%m-%d %H:%M IST") if exp else "unknown"
    print(f"[DhanAuth] Active token valid until: {exp_str}")
