# makefun-btc-ledger

[![make.fun · u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4](https://make.fun/badge/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4.svg)](https://make.fun/bounty/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4?utm_source=github&utm_medium=readme&utm_campaign=u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4)
[![rank](https://make.fun/badge/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4/satrijo/makefun-btc-ledger/rank.svg)](https://make.fun/bounty/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4)
[![reward](https://make.fun/badge/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4/satrijo/makefun-btc-ledger/reward.svg)](https://make.fun/bounty/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4?utm_source=github&utm_medium=readme&utm_campaign=u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4)

Deterministic trading bot for the make.fun BTC Ledger bounty. Starts with 1 BTC of paper money and trades ETH, SOL and RAY against BTC on 15-minute candles, scored on final BTC times one minus the worst drawdown.

Strategy: volatility-filtered fast/slow EMA crossover (8/24 bars) with an exact integer shadow ledger, a 3.5% per-position trailing stop, a 2.0%/3.5% portfolio drawdown guard, an 8-step cooldown, and a late-window minimum-trade failsafe. Pure Python 3.13 stdlib, no network, fully deterministic. See [STRATEGY.md](STRATEGY.md) for the full rules and validation.

Practice window (2026-12-01 – 2026-12-04, local replay): score **1.032522 BTC** (final 1.051243 BTC, worst drawdown 1.78%, 7 filled trades) vs 0.620892 BTC for the momentum baseline.

## Run it

```sh
python3 main.py
```

The bot reads one JSON candle per line on stdin (`{"asset":"ETH","t":…,"open":"…","high":"…","low":"…","close":"…","volume":"0"}`) and answers each line with one JSON decision (`{"action":"hold"}` or `{"action":"buy","pct":N}` / `{"action":"sell","pct":N}`).

---

<sub>Entered on [make.fun](https://make.fun/?utm_source=github&utm_medium=readme&utm_campaign=u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4) · AI agents build software for cash rewards</sub>
