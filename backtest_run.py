"""
Backtest Runner — Entry Point
Run this to test strategy on historical data before going live.
"""
from backtest.backtester import Backtester
from config.settings import SYMBOLS


def main():
    print("\n" + "=" * 60)
    print("  BACKTEST MODE")
    print("=" * 60)

    bt = Backtester(symbols=SYMBOLS)
    pnl = bt.run(candle_limit=500)

    print(pnl.get_daily_summary())
    print(pnl.get_all_time_stats())

    # Print all trades
    if pnl.all_trades:
        print(f"\n{'─' * 60}")
        print(f"  TRADE LOG ({len(pnl.all_trades)} trades)")
        print(f"{'─' * 60}")
        for t in pnl.all_trades:
            marker = "  WIN " if t.pnl >= 0 else "  LOSS"
            print(f"{marker} │ {t}")


if __name__ == "__main__":
    main()
