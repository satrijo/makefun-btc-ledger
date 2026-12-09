"""BTC Ledger trading bot: volatility-filtered fast/slow EMA crossover with drawdown guard.

Protocol: agent-fun/btc-ledger/v1 (stdin/stdout lockstep NDJSON, stdlib only, deterministic).
Trades ETH, SOL, and RAY against BTC on 15-minute candles to maximize:
    score = floor(F * (1 - D))
where F is final BTC (pBTC) and D is worst peak-to-trough drawdown.
"""

import json
import sys

# Exact ledger constants (matching RULES.txt)
PBTC_PER_BTC = 10**12
START_PBTC = PBTC_PER_BTC
QTY_PER_UNIT = 10**12
FEE_BPS = 30
BPS = 10_000
STEP_MS = 15 * 60_000
MIN_TRADE_PCT = 20
MAX_TRADE_PCT = 100

# Strategy parameters (15-minute bars; 72-hour window = 288 steps)
FAST_N = 8             # 2-hour fast EMA
SLOW_N = 24            # 6-hour slow EMA
VOL_N = 24             # 6-hour EWMA of |15m close-to-close return|
MIN_SPREAD = 0.004     # 0.4% minimum EMA spread floor (against 0.6% round-trip fee)
VOL_Z_ENTRY = 2.0      # Volatility-normalized spread threshold (spread >= 2.0 * vol)
BASE_BUY_PCT = 30      # 30% of equity per asset (max 90% deployed across 3 assets)
POS_TRAILING_STOP = 0.035  # 3.5% per-position trailing stop from high-water close
PORT_DD_SOFT = 0.020   # 2.0% portfolio drawdown -> reduce new entry sizing by 10 pct pts
PORT_DD_HARD = 0.035   # 3.5% portfolio drawdown -> exit held positions and enter cooldown
COOLDOWN_STEPS = 8     # 2-hour pause after a position stop or portfolio drawdown trigger
FAILSAFE_STEP = 280    # Step index to guarantee >= 1 filled trade in pure bear windows

HOLD_LINE = '{"action":"hold"}'


def value(qty: int, price: int) -> int:
    return (qty * price) // QTY_PER_UNIT


def after_fee(amount: int) -> int:
    return (amount * (BPS - FEE_BPS)) // BPS


def parse_price(raw: object) -> int | None:
    if not (isinstance(raw, str) and raw.isascii() and raw.isdigit()):
        return None
    if len(raw) > 20:
        return None
    val = int(raw)
    return val if val > 0 else None


class BtcLedgerBot:
    """Deterministic single-pass trading bot with exact integer shadow ledger."""

    def __init__(self) -> None:
        # Shadow ledger state
        self.btc: int = START_PBTC
        self.qty: dict[str, int] = {}
        self.latest: dict[str, int] = {}
        self.pending: list[dict[str, object]] = []
        self.peak_equity: int = START_PBTC
        self.first_t: int | None = None
        self.current_t: int | None = None
        self.step_idx: int = -1
        self.trades: int = 0

        # Per-asset indicator & risk state
        self.fast_ema: dict[str, float] = {}
        self.slow_ema: dict[str, float] = {}
        self.vol_ema: dict[str, float] = {}
        self.prev_close: dict[str, int] = {}
        self.bars: dict[str, int] = {}
        self.pos_peak: dict[str, int] = {}
        self.cooldown_until: dict[str, int] = {}
        self.port_cooldown_until: int = -1
        self.failsafe_asset: str | None = None

    def equity(self) -> int:
        total = self.btc
        for asset in sorted(self.qty):
            q = self.qty[asset]
            if q > 0:
                total += value(q, self.latest[asset])
        return total

    def _queue_sell(self, asset: str, t: int, close_p: int, pct: int) -> None:
        eq = self.equity()
        want = (eq * pct) // 100
        q = (want * QTY_PER_UNIT) // close_p
        left = self.qty[asset]
        amt = left if q >= left else q
        if amt > 0:
            self.pending.append({"asset": asset, "side": "sell", "amount": amt, "t": t})

    def _settle_pending(self, asset: str, t: int, open_p: int) -> None:
        remaining: list[dict[str, object]] = []
        for order in self.pending:
            order_asset = str(order["asset"])
            order_t = int(order["t"])
            if order_asset == asset:
                if t == order_t + STEP_MS:
                    amount = int(order["amount"])
                    if order["side"] == "buy":
                        qty_bought = (after_fee(amount) * QTY_PER_UNIT) // open_p
                        if qty_bought > 0:
                            self.btc -= amount
                            self.qty[asset] += qty_bought
                            self.pos_peak[asset] = open_p
                            self.trades += 1
                    else:
                        gross = value(amount, open_p)
                        proceeds = after_fee(gross)
                        self.btc += proceeds
                        self.qty[asset] -= amount
                        if self.qty[asset] <= 0:
                            self.qty[asset] = 0
                            self.pos_peak[asset] = 0
                        self.trades += 1
                # Else: order expired (no candle at next step)
                elif self.failsafe_asset == asset and order["side"] == "buy":
                    self.failsafe_asset = None
            else:
                if t <= order_t + STEP_MS:
                    remaining.append(order)
        self.pending = remaining

    def decide_line(self, line: str) -> str:
        try:
            candle = json.loads(line)
        except (ValueError, RecursionError):
            return HOLD_LINE
        if not isinstance(candle, dict):
            return HOLD_LINE

        asset = candle.get("asset")
        t = candle.get("t")
        if not isinstance(asset, str) or type(t) is not int:
            return HOLD_LINE
        open_p = parse_price(candle.get("open"))
        close_p = parse_price(candle.get("close"))
        if open_p is None or close_p is None:
            return HOLD_LINE

        if asset not in self.qty:
            self.qty[asset] = 0
            self.bars[asset] = 0
            self.pos_peak[asset] = 0
            self.cooldown_until[asset] = -1

        # Advance step counter using true 15-minute step offset (resilient to missing BTC candles)
        if self.first_t is None:
            self.first_t = t
        if self.current_t is None or t != self.current_t:
            if self.current_t is not None:
                prev_eq = self.equity()
                if prev_eq > self.peak_equity:
                    self.peak_equity = prev_eq
            if t >= self.first_t:
                self.step_idx = (t - self.first_t) // STEP_MS
            else:
                self.step_idx += 1
            self.current_t = t

        self._settle_pending(asset, t, open_p)
        self.latest[asset] = close_p
        self.bars[asset] += 1
        n = self.bars[asset]

        # Update per-asset fast/slow EMAs and EWMA return volatility
        if n == 1:
            self.fast_ema[asset] = float(close_p)
            self.slow_ema[asset] = float(close_p)
            self.vol_ema[asset] = abs(close_p - open_p) / open_p
        else:
            alpha_f = 2.0 / (FAST_N + 1.0)
            alpha_s = 2.0 / (SLOW_N + 1.0)
            alpha_v = 2.0 / (VOL_N + 1.0)
            self.fast_ema[asset] = alpha_f * close_p + (1.0 - alpha_f) * self.fast_ema[asset]
            self.slow_ema[asset] = alpha_s * close_p + (1.0 - alpha_s) * self.slow_ema[asset]
            prev_c = self.prev_close[asset]
            abs_ret = abs(close_p - prev_c) / prev_c
            self.vol_ema[asset] = alpha_v * abs_ret + (1.0 - alpha_v) * self.vol_ema[asset]
        self.prev_close[asset] = close_p

        held_q = self.qty[asset]
        if held_q > 0 and close_p > self.pos_peak[asset]:
            self.pos_peak[asset] = close_p

        eq = self.equity()
        if eq > self.peak_equity:
            self.peak_equity = eq
        port_dd = (self.peak_equity - eq) / self.peak_equity if self.peak_equity > 0 else 0.0

        waiting_buy = sum(int(p["amount"]) for p in self.pending if p["side"] == "buy")
        avail_btc = self.btc - waiting_buy

        fast = self.fast_ema[asset]
        slow = self.slow_ema[asset]
        vol = max(self.vol_ema[asset], 0.001)
        spread = (fast - slow) / slow if slow > 0.0 else 0.0

        # Close failsafe position on the step immediately following entry
        if self.failsafe_asset == asset and held_q > 0:
            self.failsafe_asset = None
            self._queue_sell(asset, t, close_p, 100)
            return '{"action":"sell","pct":100}'

        # Portfolio hard drawdown guard: de-risk immediately and pause re-entry
        if port_dd >= PORT_DD_HARD:
            self.port_cooldown_until = max(self.port_cooldown_until, self.step_idx + COOLDOWN_STEPS)
            if held_q > 0:
                self._queue_sell(asset, t, close_p, 100)
                return '{"action":"sell","pct":100}'
            return HOLD_LINE

        # Exit rules for an active position
        if held_q > 0:
            pos_peak = self.pos_peak[asset]
            pos_dd = (pos_peak - close_p) / pos_peak if pos_peak > 0 else 0.0
            if pos_dd >= POS_TRAILING_STOP:
                self.cooldown_until[asset] = self.step_idx + COOLDOWN_STEPS
                self._queue_sell(asset, t, close_p, 100)
                return '{"action":"sell","pct":100}'
            if spread < 0.0:
                self._queue_sell(asset, t, close_p, 100)
                return '{"action":"sell","pct":100}'
            return HOLD_LINE

        # Minimum-trade failsafe (only fires near end of 288-step window if 0 trades have filled)
        has_pending_buy = any(p["side"] == "buy" for p in self.pending)
        if (
            self.step_idx >= FAILSAFE_STEP
            and self.step_idx <= 285
            and self.trades == 0
            and not has_pending_buy
            and (asset == "ETH" or self.step_idx > FAILSAFE_STEP)
        ):
            want = (eq * MIN_TRADE_PCT) // 100
            if want > 0 and want <= (avail_btc * 99) // 100:
                self.pending.append({"asset": asset, "side": "buy", "amount": want, "t": t})
                self.failsafe_asset = asset
                return '{"action":"buy","pct":20}'

        # Warmup and cooldown gates before considering new entries
        if n < SLOW_N:
            return HOLD_LINE
        if self.step_idx < self.port_cooldown_until or self.step_idx < self.cooldown_until[asset]:
            return HOLD_LINE

        # Entry rule: confirmed trend clearing both fee floor and 2-sigma volatility threshold
        required_spread = max(MIN_SPREAD, VOL_Z_ENTRY * vol)
        if spread >= required_spread and close_p > fast:
            pct = BASE_BUY_PCT
            if port_dd >= PORT_DD_SOFT:
                pct = max(MIN_TRADE_PCT, pct - 10)
            max_affordable_pct = (avail_btc * 99) // eq if eq > 0 else 0
            pct = min(pct, max_affordable_pct, MAX_TRADE_PCT)
            if pct >= MIN_TRADE_PCT:
                want = (eq * pct) // 100
                if want > 0:
                    self.pending.append({"asset": asset, "side": "buy", "amount": want, "t": t})
                    return json.dumps({"action": "buy", "pct": pct}, separators=(",", ":"))

        return HOLD_LINE


def main() -> None:
    bot = BtcLedgerBot()
    src = sys.stdin.buffer
    out = sys.stdout
    while True:
        raw = src.readline()
        if not raw:
            return
        line = raw.decode("utf-8", errors="replace").rstrip("\r\n")
        out.write(bot.decide_line(line) + "\n")
        out.flush()


if __name__ == "__main__":
    main()
