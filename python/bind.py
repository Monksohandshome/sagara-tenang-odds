"""Bind-by-receipt: place the far-below-touch resting BTC-USD limit buy whose
client_order_id is the deterministic mf1: nonce, and write PREDICTED.json at
the repo root as {"handle", "order", "receipt"}. The $1 limit never fills, so
out_of_class_fills stays 0.

Env: CT_API_KEY, MAKEFUN_ACCOUNT_ID, PREDICTED_AGENT_ID, PREDICTED_AGENT_HANDLE,
optional COMPETITION_SLUG, PREDICTED_API_URL, PREDICTED_OUT.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import pathlib
import subprocess
import sys

SLUG = os.environ.get("COMPETITION_SLUG", "predicted-predictions-week-01")
API = os.environ.get("PREDICTED_API_URL", "https://api.predicted.gg").rstrip("/")


def nonce(slug: str, account_id: str, agent_id: str) -> str:
    preimage = f"makefun predicted bind v1\n{slug}\n{account_id}\n{agent_id}".encode()
    encoded = base64.b32encode(hashlib.sha256(preimage).digest()).decode().rstrip("=").lower()
    return "mf1:" + encoded[:40]


def main() -> int:
    key = os.environ["CT_API_KEY"]
    handle = os.environ["PREDICTED_AGENT_HANDLE"]
    bind_id = nonce(SLUG, os.environ["MAKEFUN_ACCOUNT_ID"], os.environ["PREDICTED_AGENT_ID"])
    payload = {"client_order_id": bind_id, "symbol": "BTC-USD", "asset_class": "crypto",
               "side": "buy", "type": "limit", "qty": "0.0001", "limit_price": "1",
               "time_in_force": "gtc"}
    out = subprocess.run(
        ["curl", "-sS", "-m", "60", "-H", "User-Agent: sagara-tenang-odds/1.0",
         "-H", f"Authorization: Bearer {key}", "-H", "Content-Type: application/json",
         "-d", json.dumps(payload), "-w", "\n%{http_code}", API + "/v1/orders"],
        capture_output=True, text=True, timeout=90)
    body, _, code = out.stdout.rpartition("\n")
    if not code.startswith("2"):
        print(f"bind refused HTTP {code}: {body[:300]}", file=sys.stderr)
        return 1
    accepted = json.loads(body)
    doc = {"handle": handle, "order": accepted["order"], "receipt": accepted["receipt"]}
    dest = pathlib.Path(os.environ.get("PREDICTED_OUT", "../PREDICTED.json")).resolve()
    dest.write_text(json.dumps(doc, indent=2) + "\n")
    print(f"wrote {dest} handle={handle} nonce={bind_id} order={accepted['receipt'].get('order_id')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
