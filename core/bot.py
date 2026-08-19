"""
Main trading bot engine.
Orchestrates data fetching, signal generation, trade execution, and risk management.
Implements: Market Regime, Correlation, Time, Scale-Out, Adaptive, Dynamic Sizing.
"""
import time
from datetime import datetime
from config.settings import (
    SYMBOLS, PRIMARY_TIMEFRAME, HIGHER_TIMEFRAME, CANDLE_LIMIT,
    SCAN_INTERVAL_SECONDS, MIN_VOLUME_USDT, USE_TESTNET, STARTING_CAPITAL,
    SCALE_OUT_ENABLED, SCALE_OUT_PCT, SCALE_OUT_ATR_MULT,
)
from core.exchange import Exchange
from core.indicators import compute_all
from core.strategy import compute_signal, get_htf_trend, Signal
from core.risk_manager import RiskManager
from core.pnl_tracker import PnLTracker, Trade
from core.filters import (
    is_market_tradeable, check_correlation, is_trading_hour,
    AdaptiveThresholds, get_adjusted_risk,
)
from core.dashboard import save_session
from core.logger import setup_logger

log = setup_logger("bot")


class TradingBot:
    def __init__(self):
        self.exchange = Exchange(use_testnet=USE_TESTNET)
        self.risk = RiskManager()
        self.pnl = PnLTracker(starting_capital=STARTING_CAPITAL)
        self.adaptive = AdaptiveThresholds()
        self.running = False

    def _fetch_and_analyze(self, symbol: str) -> tuple[str, float, dict]:
        """Fetch data, compute indicators, generate signal for one symbol."""
        # Check volume filter
        vol = self.exchange.get_24h_volume(symbol)
        if vol < MIN_VOLUME_USDT:
            log.debug(f"{symbol}: Skipping — 24h volume {vol:.0f} < {MIN_VOLUME_USDT}")
            return Signal.HOLD, 0.0, {}

        # Primary timeframe
        df = self.exchange.fetch_ohlcv(symbol, PRIMARY_TIMEFRAME, CANDLE_LIMIT)
        if df.empty:
            return Signal.HOLD, 0.0, {}
        df = compute_all(df)
        if df.empty:
            return Signal.HOLD, 0.0, {}

        # ── FILTER #1: Market Regime ──
        tradeable, regime_reason = is_market_tradeable(df)
        if not tradeable:
            log.debug(f"{symbol}: SKIP — {regime_reason}")
            return Signal.HOLD, 0.0, {}

        # Higher timeframe for trend confirmation
        df_htf = self.exchange.fetch_ohlcv(symbol, HIGHER_TIMEFRAME, CANDLE_LIMIT)
        htf_trend = 0.0
        if not df_htf.empty:
            df_htf = compute_all(df_htf)
            if not df_htf.empty:
                htf_trend = get_htf_trend(df_htf)

        signal, score, breakdown = compute_signal(df, htf_trend)

        # ── FILTER #5: Adaptive Thresholds ──
        if signal == Signal.BUY and score < self.adaptive.buy_threshold:
            signal = Signal.HOLD
            log.debug(f"{symbol}: Score {score:.4f} below adaptive threshold {self.adaptive.buy_threshold}")
        elif signal == Signal.SELL and score > self.adaptive.sell_threshold:
            signal = Signal.HOLD
            log.debug(f"{symbol}: Score {score:.4f} above adaptive threshold {self.adaptive.sell_threshold}")

        # Attach latest ATR and price for position sizing
        if not df.empty:
            breakdown["_atr"] = float(df["atr"].iloc[-1])
            breakdown["_price"] = float(df["close"].iloc[-1])

        return signal, score, breakdown

    def _execute_entry(self, symbol: str, signal: str, score: float, data: dict):
        """Execute a trade entry with correlation filter and dynamic sizing."""
        if not self.risk.can_open_position(symbol):
            return

        # ── FILTER #2: Correlation ──
        can_trade, corr_reason = check_correlation(
            symbol, signal, self.risk.open_positions
        )
        if not can_trade:
            log.info(f"{symbol}: BLOCKED — {corr_reason}")
            return

        price = data.get("_price", self.exchange.get_current_price(symbol))
        atr = data.get("_atr", 0)
        if price <= 0 or atr <= 0:
            return

        # ── FILTER #6: Dynamic Position Sizing ──
        adjusted_risk = get_adjusted_risk(self.pnl.capital, self.pnl.starting_capital)
        side = "buy" if signal == Signal.BUY else "sell"
        amount = self.risk.calculate_position_size(
            self.pnl.capital, price, atr, risk_override=adjusted_risk
        )
        if amount <= 0:
            return

        log.info(f"SIGNAL: {signal} {symbol} | Score: {score:+.4f} | Risk: {adjusted_risk:.2%}")
        for k, v in data.items():
            if not k.startswith("_"):
                log.debug(f"  {k}: {v}")

        # Place order
        order = self.exchange.place_market_order(symbol, side, amount)
        if order:
            fill_price = float(order.get("average", price))
            self.risk.open_position(symbol, side, fill_price, amount, atr)

    def _check_exits(self):
        """Check all open positions for exit conditions. Supports scale-out."""
        for symbol in list(self.risk.open_positions.keys()):
            pos = self.risk.open_positions[symbol]
            current_price = self.exchange.get_current_price(symbol)
            if current_price <= 0:
                continue

            # ── FILTER #4: Scale Out (partial close at first target) ──
            if SCALE_OUT_ENABLED and not pos.get("scaled_out", False):
                scale_target = self.risk.get_scale_out_price(symbol)
                if scale_target and self._hit_scale_target(pos, current_price, scale_target):
                    scale_amount = round(pos["amount"] * SCALE_OUT_PCT, 6)
                    close_side = "sell" if pos["side"] == "buy" else "buy"
                    order = self.exchange.place_market_order(symbol, close_side, scale_amount)
                    if order:
                        fill_price = float(order.get("average", current_price))
                        # Record partial trade
                        trade = Trade(
                            symbol=symbol,
                            side=pos["side"],
                            entry_price=pos["entry_price"],
                            exit_price=fill_price,
                            amount=scale_amount,
                            exit_reason="scale_out",
                        )
                        self.pnl.record_trade(trade)
                        self.adaptive.record_result(trade.pnl >= 0)
                        # Reduce remaining position
                        pos["amount"] = round(pos["amount"] - scale_amount, 6)
                        pos["scaled_out"] = True
                        log.info(f"SCALE OUT: Closed 50% of {symbol} at {fill_price} | Remaining: {pos['amount']}")
                        save_session(self.pnl, self.risk)
                    continue

            exit_reason = self.risk.check_exit(symbol, current_price)
            if exit_reason:
                # Close position
                close_side = "sell" if pos["side"] == "buy" else "buy"
                order = self.exchange.place_market_order(symbol, close_side, pos["amount"])

                if order:
                    fill_price = float(order.get("average", current_price))
                    trade = Trade(
                        symbol=symbol,
                        side=pos["side"],
                        entry_price=pos["entry_price"],
                        exit_price=fill_price,
                        amount=pos["amount"],
                        exit_reason=exit_reason,
                    )
                    self.pnl.record_trade(trade)
                    self.adaptive.record_result(trade.pnl >= 0)
                    self.risk.close_position(symbol)
                    save_session(self.pnl, self.risk)

    def _hit_scale_target(self, pos: dict, current_price: float, target: float) -> bool:
        """Check if price hit the scale-out target."""
        if pos["side"] == "buy":
            return current_price >= target
        else:
            return current_price <= target

    def _close_all_positions(self, reason: str = "daily_limit"):
        """Emergency close all open positions."""
        for symbol in list(self.risk.open_positions.keys()):
            pos = self.risk.open_positions[symbol]
            current_price = self.exchange.get_current_price(symbol)
            close_side = "sell" if pos["side"] == "buy" else "buy"

            order = self.exchange.place_market_order(symbol, close_side, pos["amount"])
            if order:
                fill_price = float(order.get("average", current_price))
                trade = Trade(
                    symbol=symbol,
                    side=pos["side"],
                    entry_price=pos["entry_price"],
                    exit_price=fill_price,
                    amount=pos["amount"],
                    exit_reason=reason,
                )
                self.pnl.record_trade(trade)
            self.risk.close_position(symbol)
        save_session(self.pnl, self.risk)

    def run_once(self):
        """Run one complete scan cycle."""
        if not self.pnl.can_trade():
            log.info(f"Trading paused: {self.pnl.stop_reason or 'cooldown'}")
            return False

        # Check exits first (always check exits regardless of time)
        self._check_exits()

        # Re-check after exits (may have hit daily limit)
        if not self.pnl.can_trade():
            self._close_all_positions("daily_limit")
            log.info(self.pnl.get_daily_summary())
            return False

        # ── FILTER #3: Time-of-Day ──
        can_trade_now, time_reason = is_trading_hour()
        if not can_trade_now:
            log.debug(f"Skipping new entries: {time_reason}")
            save_session(self.pnl, self.risk)
            return True  # Still active, just not entering new trades

        # Scan for new entries
        for symbol in SYMBOLS:
            if not self.pnl.can_trade():
                break
            try:
                signal, score, data = self._fetch_and_analyze(symbol)
                if signal != Signal.HOLD:
                    self._execute_entry(symbol, signal, score, data)
            except Exception as e:
                log.error(f"Error processing {symbol}: {e}")

        save_session(self.pnl, self.risk)
        return True

    def run(self):
        """Main bot loop. Runs continuously until stopped or daily limit hit."""
        self.running = True
        log.info("=" * 60)
        log.info(f"  TRADING BOT STARTED — {datetime.now().strftime('%Y-%m-%d %H:%M')}")
        log.info(f"  Mode: {'TESTNET (Paper)' if USE_TESTNET else 'LIVE'}")
        log.info(f"  Capital: {self.pnl.capital:.2f} USDT")
        log.info(f"  Symbols: {', '.join(SYMBOLS)}")
        log.info(f"  Timeframe: {PRIMARY_TIMEFRAME} (HTF: {HIGHER_TIMEFRAME})")
        log.info(f"  Scan interval: {SCAN_INTERVAL_SECONDS}s")
        log.info("=" * 60)

        try:
            while self.running:
                cycle_start = time.time()

                still_active = self.run_once()

                if not still_active:
                    log.info("Daily session complete. Waiting for next day...")
                    log.info(self.pnl.get_daily_summary())
                    # Wait until next day reset (check every 5 min)
                    while not self.pnl.can_trade() and self.running:
                        time.sleep(300)
                    if not self.running:
                        break
                    log.info("New day — resuming trading!")
                    continue

                # Wait for next scan
                elapsed = time.time() - cycle_start
                wait_time = max(0, SCAN_INTERVAL_SECONDS - elapsed)
                if wait_time > 0:
                    time.sleep(wait_time)

        except KeyboardInterrupt:
            log.info("Bot stopped by user (Ctrl+C)")
        finally:
            self.running = False
            if self.risk.position_count > 0:
                log.warning("Closing all open positions on shutdown...")
                self._close_all_positions("shutdown")
            log.info(self.pnl.get_daily_summary())
            log.info(self.pnl.get_all_time_stats())
