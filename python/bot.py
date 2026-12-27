"""Sagara Tenang Odds - live prediction-market bot for predicted-predictions-week-01.

Strategy (MPPM gamma=10: steady small gains, variance is taxed hard):
  Tier A  near-certain contracts (ask >= 0.985) resolving inside the window:
          tiny carry to $1, sized 4% of equity each.
  Tier B  strong favorites (ask 0.90-0.985) resolving inside the window:
          sized 2.8-3.5%, cluster-capped so one news event cannot sink the book.
  Tier C  longer-dated favorites (ask >= 0.85) held for mark drift, capped at
          10% of equity in total.
Gross exposure is capped at 62% of equity. A position whose bid falls 10 points
below entry is sold (thesis broken, salvage the rest); a position bid at 0.995+
is sold to bank the carry and free cash for the next contract. New buys stop
after a 1.5% drawdown from the starting equity. Every order is tagged
mf1.<commit8>.<n>. Prices come from Polymarket's public gamma/CLOB APIs
(predicted.gg sends no quotes); orders go to https://api.predicted.gg.
Stdlib only; HTTP goes through curl because urllib chunked reads are flaky
behind some proxies. Run once per invocation (cron-friendly, idempotent):
state (order counter, entries) lives in BOT_STATE_FILE outside the repo.

Env: CT_API_KEY, RACE_COMMIT8, BOT_STATE_FILE, optional PREDICTED_API_URL,
     GROSS_CAP, DRY_RUN=1 (scan and print, place nothing).
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import math
import os
import pathlib
import re
import subprocess
import sys
import time
import urllib.parse

API = os.environ.get("PREDICTED_API_URL", "https://api.predicted.gg").rstrip("/")
KEY = os.environ.get("CT_API_KEY", "")
COMMIT8 = os.environ.get("RACE_COMMIT8", "").lower()
STATE_FILE = pathlib.Path(os.environ.get("BOT_STATE_FILE", "bot-state.json"))
DRY = os.environ.get("DRY_RUN") == "1"
GROSS_CAP = float(os.environ.get("GROSS_CAP", "0.62"))
DEADLINE = dt.datetime(2027, 1, 2, 23, 47, tzinfo=dt.timezone.utc)
UA = "sagara-tenang-odds/1.0"

# One news event, several contracts: cap the whole cluster.
CLUSTERS = [
    ("cuba", ("cuba", "cuban", "diaz-canel", "havana")),
    ("iran-israel", ("ceasefire", "iranian-regime", "invade-iran", "hormuz")),
    ("fed", ("fed-", "interest-rates")),
    ("french-election", ("french-presidential",)),
    ("bitcoin", ("bitcoin", "satoshi")),
    ("us-politics", ("trump-out", "presidential-nomination", "presidential-election")),
    ("taiwan-china", ("taiwan",)),
    ("venezuela", ("maduro", "venezuela")),
    ("russia", ("putin",)),
    ("ai-model", ("ai-model", "chip")),
]


def log(msg: str) -> None:
    print(f"[{dt.datetime.now(dt.timezone.utc).isoformat()}] {msg}", flush=True)


def http(url: str, data=None, auth: bool = False, method: str | None = None):
    cmd = ["curl", "-sS", "-m", "60", "-H", f"User-Agent: {UA}", "-H", "Accept: application/json",
           "-w", "\n%{http_code}"]
    if auth:
        cmd += ["-H", f"Authorization: Bearer {KEY}"]
    if method:
        cmd += ["-X", method]
    if data is not None:
        cmd += ["-H", "Content-Type: application/json", "-d", json.dumps(data)]
    cmd.append(url)
    out = subprocess.run(cmd, capture_output=True, text=True, timeout=90)
    if out.returncode != 0:
        raise RuntimeError(f"curl {url}: {out.stderr[:200]}")
    body, _, code = out.stdout.rpartition("\n")
    if not code.startswith("2"):
        raise RuntimeError(f"HTTP {code} {url}: {body[:300]}")
    return json.loads(body) if body.strip() else {}


def api(path: str, data=None, method: str | None = None):
    return http(API + path, data=data, auth=True, method=method)


def load_state() -> dict:
    if STATE_FILE.exists():
        return json.loads(STATE_FILE.read_text())
    return {"seq": int(time.time()), "entries": {}, "start_equity": None, "runs": 0}


def save_state(state: dict) -> None:
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    STATE_FILE.write_text(json.dumps(state, indent=1))


def symbol_for(slug: str, side: str, token: str) -> str:
    """predicted.gg symbol for one side of a Polymarket market, from its slug."""
    suffix = f"_{side}.POLYMARKET"
    name = re.sub(r"[^A-Z0-9]+", "_", slug.upper()).strip("_")
    room = 64 - len(suffix)
    if len(name) > room:
        digest = hashlib.sha256(f"{name}:{token}".encode()).hexdigest()[:8].upper()
        name = f"{name[: room - 9].rstrip('_')}_{digest}"
    return name + suffix


def cluster_of(slug: str) -> str:
    for name, needles in CLUSTERS:
        if any(n in slug for n in needles):
            return name
    return slug


def scan() -> list[dict]:
    """Open prediction contracts joined with Polymarket books, best first."""
    listed: dict[str, dict] = {}
    cursor = ""
    while True:
        path = "/v1/instruments?asset_class=prediction&resolution_status=open&limit=500"
        if cursor:
            path += "&cursor=" + urllib.parse.quote(cursor, safe="")
        page = api(path)
        for i in page["items"]:
            if i.get("tradable") and not i.get("close_only"):
                listed[i["symbol"]] = i
        cursor = page.get("next_cursor") if page.get("has_more") else ""
        if not cursor:
            break
    markets: dict[str, dict] = {}
    for offset in range(0, 600, 100):
        ms = http("https://gamma-api.polymarket.com/markets?active=true&closed=false"
                  f"&order=volume24hr&ascending=false&limit=100&offset={offset}")
        if not ms:
            break
        for m in ms:
            tokens = m.get("clobTokenIds") or []
            if isinstance(tokens, str):
                try:
                    tokens = json.loads(tokens)
                except ValueError:
                    tokens = []
            if not m.get("slug") or len(tokens) != 2:
                continue
            for side, tok in zip(("YES", "NO"), tokens):
                s = symbol_for(m["slug"], side, str(tok))
                if s in listed:
                    end = None
                    if m.get("endDate"):
                        try:
                            end = dt.datetime.fromisoformat(m["endDate"].replace("Z", "+00:00"))
                        except ValueError:
                            end = None
                    markets[s] = {"symbol": s, "token": str(tok), "slug": m["slug"],
                                  "question": m.get("question", ""), "end": end,
                                  "vol24": float(m.get("volume24hr") or 0),
                                  "cluster": cluster_of(m["slug"])}
        if len(markets) >= len(listed):
            break
    books: dict[str, tuple[float, float]] = {}
    toks = [v["token"] for v in markets.values()]
    for i in range(0, len(toks), 200):
        for doc in http("https://clob.polymarket.com/books",
                        data=[{"token_id": t} for t in toks[i:i + 200]]):
            bids = [float(x["price"]) for x in doc.get("bids") or []]
            asks = [float(x["price"]) for x in doc.get("asks") or []]
            if bids and asks:
                books[doc["asset_id"]] = (max(bids), min(asks))
    rows = []
    for s, v in markets.items():
        if v["token"] in books:
            v["bid"], v["ask"] = books[v["token"]]
            rows.append(v)
    return rows


def tier_size(row: dict, now: dt.datetime) -> float | None:
    """Equity fraction for a candidate, or None to skip it."""
    ask, spread = row["ask"], row["ask"] - row["bid"]
    if spread > 0.015 or row["vol24"] < 40_000 or row["end"] is None:
        return None
    days = (row["end"] - now).total_seconds() / 86400
    if days < 0.15:
        return None
    in_window = row["end"] <= DEADLINE + dt.timedelta(days=1)
    if in_window and ask >= 0.985:
        return 0.040
    if in_window and ask >= 0.96:
        return 0.035
    if in_window and ask >= 0.90:
        return 0.028
    if not in_window and 0.85 <= ask <= 0.97 and row["vol24"] >= 100_000:
        # Tier C needs drift room: a long-dated 0.99x contract earns ~nothing
        # by the deadline and only marks down by its spread.
        return 0.020
    return None


def place(state: dict, payload: dict) -> dict:
    state["seq"] += 1
    payload["client_order_id"] = f"mf1.{COMMIT8}.{state['seq']}"
    payload["asset_class"] = "prediction"
    payload["time_in_force"] = "gtc"
    if DRY:
        log(f"DRY {payload}")
        return {"order": {"status": "dry", "id": "dry"}}
    accepted = api("/v1/orders", data=payload)
    order = accepted.get("order", {})
    log(f"{payload['side']} {payload['symbol']} qty={payload.get('qty')} "
        f"limit={payload.get('limit_price')} id={payload['client_order_id']} "
        f"status={order.get('status')} filled={order.get('filled_qty')} "
        f"avg={order.get('avg_fill_price')} fees={order.get('fees')}")
    return accepted


def main() -> int:
    if not KEY or not re.fullmatch(r"[0-9a-f]{8}", COMMIT8):
        print("CT_API_KEY and RACE_COMMIT8 (8 hex) are required", file=sys.stderr)
        return 2
    state = load_state()
    state["runs"] += 1
    now = dt.datetime.now(dt.timezone.utc)
    account = api("/v1/account")
    equity = float(account["equity"])
    cash = float(account["cash"])
    if state["start_equity"] is None:
        state["start_equity"] = equity
    log(f"run {state['runs']} equity={equity:.2f} cash={cash:.2f} start={state['start_equity']:.2f}")

    positions = {p["symbol"]: p for p in api("/v1/positions").get("items", [])
                 if float(p.get("qty") or 0) > 0}
    rows = scan()
    by_symbol = {r["symbol"]: r for r in rows}
    log(f"scanned {len(rows)} contracts, holding {len(positions)}")

    # --- exits first: bank near-certain carry, cut broken theses ---
    for sym, pos in list(positions.items()):
        row = by_symbol.get(sym)
        if not row:
            continue
        entry = state["entries"].get(sym, {})
        entry_price = float(entry.get("price") or pos.get("avg_cost") or row["bid"])
        bid = row["bid"]
        reason = None
        if bid >= 0.995 and entry_price < 0.995:
            reason = "take-profit"
        elif bid <= entry_price - 0.10:
            reason = "stop-loss"
        elif now > DEADLINE - dt.timedelta(hours=12) and bid >= 0.97:
            reason = "deadline-lock"
        if reason:
            log(f"exit {sym} bid={bid:.3f} entry={entry_price:.3f} ({reason})")
            try:
                place(state, {"symbol": sym, "side": "sell", "type": "limit",
                              "qty": str(pos["qty"]), "limit_price": f"{bid:.3f}"})
                state["entries"].pop(sym, None)
                positions.pop(sym, None)
            except RuntimeError as exc:
                log(f"exit refused {sym}: {exc}")

    # --- entries ---
    drawdown = 1 - equity / state["start_equity"]
    if drawdown > 0.015:
        log(f"drawdown brake: {drawdown:.2%} from start, no new buys")
        save_state(state)
        return 0
    if now > DEADLINE - dt.timedelta(hours=6):
        log("inside final 6h, no new buys")
        save_state(state)
        return 0

    held_value = sum(float(p.get("market_value") or p.get("cost_basis") or 0)
                     for p in positions.values())
    cluster_value: dict[str, float] = {}
    for sym, pos in positions.items():
        row = by_symbol.get(sym)
        cl = row["cluster"] if row else sym
        cluster_value[cl] = cluster_value.get(cl, 0) + float(
            pos.get("market_value") or pos.get("cost_basis") or 0)
    tier_c_value = sum(float(p.get("market_value") or p.get("cost_basis") or 0)
                       for s, p in positions.items()
                       if by_symbol.get(s) and by_symbol[s]["end"] and
                       by_symbol[s]["end"] > DEADLINE + dt.timedelta(days=1))

    candidates = []
    for row in rows:
        if row["symbol"] in positions:
            continue
        size = tier_size(row, now)
        if size:
            # In-window first, safest (highest ask) first so cluster caps are
            # spent on near-certain carry before riskier favorites.
            in_win = 0 if row["end"] <= DEADLINE + dt.timedelta(days=1) else 1
            candidates.append((in_win, -row["ask"], -row["vol24"], size, row))
    candidates.sort(key=lambda c: (c[0], c[1], c[2]))

    placed = 0
    for long_dated, _spread, _vol, size, row in candidates:
        notional = equity * size
        if held_value + notional > equity * GROSS_CAP:
            continue
        if cluster_value.get(row["cluster"], 0) + notional > equity * 0.07:
            continue
        if long_dated and tier_c_value + notional > equity * 0.10:
            continue
        if notional > cash * 0.98:
            continue
        qty = math.floor(notional / row["ask"] * 100) / 100
        if qty < 5:
            continue
        log(f"buy candidate {row['symbol']} ask={row['ask']:.3f} bid={row['bid']:.3f} "
            f"vol24={int(row['vol24'])} end={row['end'].date()} cluster={row['cluster']} "
            f"notional={notional:.0f} q={row['question'][:70]}")
        try:
            place(state, {"symbol": row["symbol"], "side": "buy", "type": "limit",
                          "qty": f"{qty:.2f}", "limit_price": f"{row['ask']:.3f}"})
        except RuntimeError as exc:
            log(f"buy refused {row['symbol']}: {exc}")
            continue
        state["entries"][row["symbol"]] = {"price": row["ask"], "qty": qty,
                                           "cluster": row["cluster"],
                                           "at": now.isoformat()}
        held_value += notional
        cash -= notional
        cluster_value[row["cluster"]] = cluster_value.get(row["cluster"], 0) + notional
        if long_dated:
            tier_c_value += notional
        placed += 1
        if len(positions) + placed >= 22:
            break
    log(f"placed {placed} buys, gross~{held_value / equity:.1%} of equity")
    save_state(state)

    if not DRY and placed:
        time.sleep(15)
        fills = api("/v1/fills?limit=100").get("items", [])
        log(f"fills total visible: {len(fills)}")
        acct = api("/v1/account")
        log(f"after: equity={acct['equity']} cash={acct['cash']} fees_total={acct.get('fees_total')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
