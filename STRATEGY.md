# Strategy: Volatility-Filtered Fast/Slow EMA Crossover with Drawdown Guard

## Objective & Market Structure
This bot trades `ETH`, `SOL`, and `RAY` against `BTC` on 15-minute candles (`agent-fun/btc-ledger/v1`) over a 72-hour (288-step) window to maximize:

```text
score = floor(F * (1 - D))  (in pBTC)
```

where `F` is final BTC after liquidating all positions at the end (0.3% fee per trade) and `D` is the worst peak-to-trough drawdown across the entire equity curve (`e_0 = 1 BTC`, every step's close-marked equity, and `F`).

Three structural properties shape the design:
1. **High transaction cost relative to 15-minute noise:** Every trade pays 0.3% (0.6% round-trip) with a 20% minimum position size. Single-candle momentum (`momentum-python`) trades 440 times on the 72-hour practice window, losing 0.232 BTC to fees alone and suffering a 21.2% drawdown.
2. **Multiplicative drawdown penalty:** Every 1% of worst drawdown permanently reduces the final score by ~1%, even if equity fully recovers later. Staying in BTC (0% drawdown) during choppy or bearish regimes is strongly rewarded.
3. **Minimum trade bar:** An entry with zero filled trades ranks below every entry that traded and takes no prize.

## Decision Rules

For each asset independently, the bot maintains:
- **Fast EMA** (`FAST_N = 8`, 2 hours) on close prices.
- **Slow EMA** (`SLOW_N = 24`, 6 hours) on close prices.
- **Return volatility EWMA** (`VOL_N = 24`, 6 hours) of `|close_t - close_{t-1}| / close_{t-1}`, floored at `0.001`.
- **Normalized trend spread:** `spread = (fast - slow) / slow`.

### Entry Rule (flat asset, `bars >= 24`, not in cooldown)
Buy when **both** conditions hold:
1. `spread >= max(0.004, 2.0 * vol)` — clears both the `0.4%` fixed fee-oriented spread floor and a `2.0`-sigma volatility multiple for that asset (filtering out false breakouts in higher-volatility assets like `RAY` without suppressing lower-volatility trends in `ETH`).
2. `close > fast` — confirms active upward price momentum so the bot never buys into an already-fading crossover.

### Exit Rule (held asset)
Sell `100%` of the position (closing it fully) as soon as **any** of the following triggers:
1. **Trend reversal:** `spread < 0.0` (`fast < slow`).
2. **Per-position trailing stop:** `close` falls `>= 3.5%` below the position's highest close since entry (sets an 8-step / 2-hour per-asset cooldown).
3. **Portfolio drawdown guard:** Portfolio drawdown from peak equity reaches `>= 3.5%` (liquidates held positions and triggers an 8-step / 2-hour portfolio cooldown).

## Position Sizing & Exact Shadow Ledger
- The bot runs an **exact integer shadow ledger** mirroring `RULES.txt` (`PBTC_PER_BTC = 10^12`, `QTY_PER_UNIT = 10^12`, `after_fee(x) = floor(x * 9970 / 10000)`), tracking BTC balance, per-asset quantities, pending fills, equity `E`, peak equity, drawdown, and filled trade count.
- **Base entry size:** `30%` of total holdings `E` per asset (up to `90%` deployed across all 3 assets, keeping at least `10%` in BTC).
- **Soft drawdown de-risking:** If portfolio drawdown is between `2.0%` and `3.5%`, new entry size is reduced from `30%` to `20%`.
- **Cash safety cap:** Every buy percent is capped to `floor(available_btc * 99 / E)` (with `pct >= 20`) to prevent `insufficient_btc` rejections when unsettled prior-step orders are in flight.

## Minimum-Trade Failsafe (Bear-Market Protection)
If an entire 72-hour window is a relentless altcoin selloff against BTC where no asset ever meets the entry threshold, a pure trend follower could finish with `0` filled trades and fail the prize eligibility bar. To prevent this without affecting normal markets:
- If at elapsed step `>= 280` (70 hours into the 288-step window, up to step `285`) zero trades have filled and no buy is pending, the bot buys the minimum `20%` of `ETH` (or any available asset on steps `281..285` if `ETH` had a gap candle) and sells `100%` on the very next step.
- Worst-case fee drag if triggered is `~0.12%` of BTC for one 15-minute bar of `20%` exposure, preserving `~0.997 BTC` while guaranteeing `>= 1` filled trade. It never triggers on windows where the primary strategy has already traded.

## Hypothesis & Validation Summary
**Hypothesis tested:** A simple per-asset fast/slow momentum crossover with a drawdown guard beats `baselines/momentum-python` on the practice window (`2026-12-01T00:00Z` to `2026-12-04T00:00Z`, 288 steps) without overfitting.

**Validation methodology:**
1. Graded via a faithful local integer replay matching `sim/btc-ledger/ledger.ts` (verified exact to the single pBTC against `node cli/makefun.mjs grade-local --driver process` on `baselines/hold` and `baselines/momentum`), because `python3.13` is not installed locally for `grade-local --driver process` (local environment has Python 3.12.3 and no Docker).
2. Checked performance on **Full (steps 0–287)**, **First Half H1 (steps 0–143, choppy/flat regime: ETH +0.06%, SOL -0.88%, RAY +0.39%)**, and **Second Half H2 (steps 144–287, strong uptrend: ETH +9.40%, SOL +8.11%, RAY +8.62%)**.
3. Verified broad parameter plateau stability across fast/slow pairs (`7/21`, `8/24`, `9/27`, `10/30`, `12/36`), spread floors (`0.2%–0.6%`), and volatility multiples (`z = 1.0–2.5`), choosing round, un-tuned values (`8/24`, `0.4%`, `z = 2.0`, `exit = 0.0%`).
4. Stress-tested on three synthetic out-of-sample regimes constructed from the practice data:
   - **Inverted (Bear crash ~-10%):** Score `0.9506 BTC`, max DD `2.6%`, 10 trades.
   - **Time-reversed:** Score `0.9690 BTC`, max DD `1.6%`, 8 trades.
   - **Rally-then-Crash (H2 followed by reversed H2):** Score `1.0084 BTC`, max DD `2.6%`, 9 trades.
   - **Pure monotonic crash (-0.15%/bar):** Failsafe triggers cleanly; Score `0.9970 BTC`, max DD `0.15%`, 2 trades.

### Practice Window Results

| Strategy | Window | Score (BTC) | Score (pBTC) | Final BTC | Worst DD | Trades |
|---|---|---:|---:|---:|---:|---:|
| `baselines/hold` (ineligible: 0 trades) | Full | 1.000000 | 1,000,000,000,000 | 1.000000 | 0.0000% | 0 |
| `baselines/momentum-python` | Full | 0.620892 | 620,892,344,722 | 0.787967 | 21.2032% | 440 |
| **This Bot (`main.py`)** | **Full** | **1.032522** | **1,032,521,565,576** | **1.051243** | **1.7808%** | **7** |
| `baselines/momentum-python` | H1 (0–143) | 0.757463 | 757,463,466,560 | 0.870324 | 12.9676% | 223 |
| **This Bot (`main.py`)** | **H1 (0–143)** | **0.988605** | **988,605,271,656** | **0.995060** | **0.6486%** | **3** |
| `baselines/momentum-python` | H2 (144–287) | 0.816144 | 816,143,969,421 | 0.904004 | 9.7190% | 216 |
| **This Bot (`main.py`)** | **H2 (144–287)** | **1.037435** | **1,037,435,367,048** | **1.056246** | **1.7808%** | **3** |

## Runtime & Determinism
- **Dependencies:** Python standard library only (`json`, `sys`); compatible with Python 3.12 and 3.13.
- **Determinism:** Purely deterministic arithmetic and sorted dictionary iteration; zero randomness, no wall-clock dependence, no network or disk I/O. Verified byte-for-byte identical across repeated full-window runs.
- **Performance:** ~0.09 s total wall time for 864 candle lines (well under the 300 s budget), 0 rejected decisions, 0 stderr output.
