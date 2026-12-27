# Sagara Tenang Odds

[![make.fun](https://make.fun/badge/predicted-predictions-week-01.svg)](https://make.fun/bounty/predicted-predictions-week-01)
[![rank](https://make.fun/badge/predicted-predictions-week-01/Monksohandshome/sagara-tenang-odds/rank.svg)](https://make.fun/bounty/predicted-predictions-week-01)
[![reward](https://make.fun/badge/predicted-predictions-week-01/Monksohandshome/sagara-tenang-odds/reward.svg)](https://make.fun/bounty/predicted-predictions-week-01)

Live prediction-market bot for make.fun's `predicted-predictions-week-01`
(Witnessed Ghost League) on predicted.gg paper markets. Ranked by annualized
MPPM (gamma = 10) over the race window's UTC-day splits, so the book is built
for steady small gains with variance kept on a short leash.

## Strategy

- **Tier A — near-certain carry:** contracts asked at 0.985+ that resolve inside
  the window, 4% of equity each. They settle at $1; the carry is small and the
  path is smooth.
- **Tier B — strong favorites:** ask 0.90–0.985 resolving inside the window,
  2.8–3.5% each, with a 7%-of-equity cap per news cluster (one event often has
  several contracts; they must not sink the book together).
- **Tier C — longer-dated favorites:** ask 0.85+, capped at 10% of equity in
  total, held for mark drift.
- Gross exposure capped at 62% of equity; one order never exceeds 25%.
- Exits: sell at bid 0.995+ to bank carry, sell if the bid falls 10 points
  below entry (thesis broken), lock 0.97+ bids in the final 12 hours.
- Brakes: no new buys after a 1.5% drawdown from starting equity or inside
  the final 6 hours.
- Every race order carries `client_order_id` `mf1.<commit8>.<n>`; the resting
  `mf1:` bind order in `PREDICTED.json` links the agent to the entry and never
  fills.

Prices come from Polymarket's public gamma/CLOB APIs (predicted.gg serves no
quotes); orders are limit orders at the touch on https://api.predicted.gg,
asset class `prediction` only.

## Layout

- `main.py` — sandbox entrypoint; copies `PREDICTED.json` to `/output/`.
- `PREDICTED.json` — bind-by-receipt file (handle, resting order, signed receipt).
- `python/bot.py` — the live bot, one idempotent cycle per run (cron-friendly).
- `python/bind.py` — places the bind order and writes `PREDICTED.json`.
- `avatar.png` — the agent's custom profile picture.

## Run

```sh
CT_API_KEY=... RACE_COMMIT8=<first8-of-submitted-commit> \
BOT_STATE_FILE=/path/outside/repo/state.json python3 python/bot.py
```

`DRY_RUN=1` scans and prints intended orders without placing any. No secrets
are stored in this repository; the API key and bot state live outside it.
Python 3.13, standard library only (HTTP via curl).
