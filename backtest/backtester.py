"""
Backtesting engine.
Replays historical candle data through the strategy to evaluate performance.
"""
import pandas as pd
from datetime import datetime
from config.settings import (
    SYMBOLS, PRIMARY_TIMEFRAME, HIGHER_TIMEFRAME, CANDLE_LIMIT,
    STARTING_CAPITAL, MIN_VOLUME_USDT,
)
from core.exchange import Exchange
from core.indicators import compute_all
from core.strategy import compute_signal, get_htf_trend, Signal
from core.risk_manager import RiskManager
from core.pnl_tracker import PnLTracker, Trade
from core.logger import setup_logger

log = setup_logger("backtest")


class Backtester:
    def __init__(self, symbols: list[str] = None, timeframe: str = None):
        self.symbols = symbols or SYMBOLS
        self.timeframe = timeframe or PRIMARY_TIMEFRAME
        self.exchange = Exchange(use_testnet=True)

    def run(self, candle_limit: int = 1000) -> PnLTracker:
        """
        Run backtest across all symbols.
        Walks through historical candles one by one, simulating live trading.
        """
        log.info(f"Starting backtest: {', '.join(self.symbols)} | {self.timeframe} | {candle_limit} candles")

        risk = RiskManager()
        pnl = PnLTracker(starting_capital=STARTING_CAPITAL)

        for symbol in self.symbols:
            log.info(f"\n{'─' * 40}")
            log.info(f"Backtesting {symbol}")
            log.info(f"{'─' * 40}")

            # Fetch all historical data at once
            df = self.exchange.fetch_ohlcv(symbol, self.timeframe, limit=candle_limit)
            if df.empty or len(df) < 100:
                log.warning(f"Not enough data for {symbol}, skipping")
                continue

            df_htf = self.exchange.fetch_ohlcv(symbol, HIGHER_TIMEFRAME, limit=candle_limit)

            # Walk forward through the data
            window = 100  # Minimum candles needed for indicators
            for i in range(window, len(df)):
                if not pnl.can_trade():
                    break

                # Slice data up to current candle (no look-ahead)
                df_slice = df.iloc[:i + 1].copy()
                df_slice = compute_all(df_slice)
                if df_slice.empty:
                    continue

                current_price = float(df_slice["close"].iloc[-1])
                current_atr = float(df_slice["atr"].iloc[-1]) if "atr" in df_slice.columns else 0

                # Check exits on existing positions
                if symbol in risk.open_positions:
                    exit_reason = risk.check_exit(symbol, current_price)
                    if exit_reason:
                        pos = risk.open_positions[symbol]
                        trade = Trade(
                            symbol=symbol,
                            side=pos["side"],
                            entry_price=pos["entry_price"],
                            exit_price=current_price,
                            amount=pos["amount"],
                            exit_reason=exit_reason,
                        )
                        pnl.record_trade(trade)
                        risk.close_position(symbol)
                    continue  # Don't enter and exit on same candle

                # Get HTF trend
                htf_trend = 0.0
                if not df_htf.empty:
                    htf_slice = df_htf.iloc[:max(1, i // 12 + 1)].copy()
                    htf_slice = compute_all(htf_slice)
                    if not htf_slice.empty:
                        htf_trend = get_htf_trend(htf_slice)

                # Generate signal
                signal, score, data = compute_signal(df_slice, htf_trend)

                # Entry
                if signal != Signal.HOLD and risk.can_open_position(symbol):
                    side = "buy" if signal == Signal.BUY else "sell"
                    amount = risk.calculate_position_size(pnl.capital, current_price, current_atr)
                    if amount > 0:
                        risk.open_position(symbol, side, current_price, amount, current_atr)

        # Close any remaining positions at last price
        for symbol in list(risk.open_positions.keys()):
            pos = risk.open_positions[symbol]
            df_sym = self.exchange.fetch_ohlcv(symbol, self.timeframe, limit=1)
            last_price = float(df_sym["close"].iloc[-1]) if not df_sym.empty else pos["entry_price"]
            trade = Trade(
                symbol=symbol,
                side=pos["side"],
                entry_price=pos["entry_price"],
                exit_price=last_price,
                amount=pos["amount"],
                exit_reason="end_of_backtest",
            )
            pnl.record_trade(trade)
            risk.close_position(symbol)

        return pnl
