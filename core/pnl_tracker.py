"""
Daily PnL tracker with profit target and loss limit auto-cutoff.
Tracks all trades, daily stats, and determines when to stop trading.
"""
from datetime import datetime, date
from config.settings import (
    DAILY_PROFIT_TARGET, DAILY_LOSS_LIMIT,
    MAX_CONSECUTIVE_LOSSES, COOLDOWN_MINUTES, STARTING_CAPITAL,
)
from core.logger import setup_logger

log = setup_logger("pnl")


class Trade:
    def __init__(self, symbol: str, side: str, entry_price: float,
                 exit_price: float, amount: float, exit_reason: str):
        self.symbol = symbol
        self.side = side
        self.entry_price = entry_price
        self.exit_price = exit_price
        self.amount = amount
        self.exit_reason = exit_reason
        self.timestamp = datetime.now()

        if side == "buy":
            self.pnl = (exit_price - entry_price) * amount
        else:
            self.pnl = (entry_price - exit_price) * amount

        self.pnl_pct = self.pnl / (entry_price * amount) if (entry_price * amount) > 0 else 0

    def __repr__(self):
        emoji = "+" if self.pnl >= 0 else ""
        return (f"{self.symbol} {self.side.upper()} | "
                f"Entry: {self.entry_price} → Exit: {self.exit_price} | "
                f"PnL: {emoji}{self.pnl:.2f} USDT ({emoji}{self.pnl_pct:.2%}) | "
                f"Reason: {self.exit_reason}")


class PnLTracker:
    def __init__(self, starting_capital: float = STARTING_CAPITAL):
        self.starting_capital = starting_capital
        self.capital = starting_capital
        self.today = date.today()
        self.daily_pnl = 0.0
        self.daily_trades: list[Trade] = []
        self.all_trades: list[Trade] = []
        self.consecutive_losses = 0
        self.cooldown_until: datetime | None = None
        self.is_stopped = False
        self.stop_reason = ""

    def _check_new_day(self):
        """Reset daily counters if it's a new day."""
        if date.today() != self.today:
            log.info(f"═══ NEW DAY: {date.today()} ═══ Yesterday PnL: {self.daily_pnl:+.2f} USDT")
            self.today = date.today()
            self.daily_pnl = 0.0
            self.daily_trades = []
            self.consecutive_losses = 0
            self.cooldown_until = None
            self.is_stopped = False
            self.stop_reason = ""

    def record_trade(self, trade: Trade):
        """Record a completed trade and check daily limits."""
        self._check_new_day()

        self.daily_pnl += trade.pnl
        self.capital += trade.pnl
        self.daily_trades.append(trade)
        self.all_trades.append(trade)

        if trade.pnl >= 0:
            self.consecutive_losses = 0
            log.info(f"WIN  │ {trade}")
        else:
            self.consecutive_losses += 1
            log.warning(f"LOSS │ {trade}")

        self._check_limits()

    def _check_limits(self):
        """Check if daily limits have been hit."""
        daily_return = self.daily_pnl / self.starting_capital

        # Daily profit target hit
        if daily_return >= DAILY_PROFIT_TARGET:
            self.is_stopped = True
            self.stop_reason = f"DAILY TARGET REACHED: +{daily_return:.2%} ({self.daily_pnl:+.2f} USDT)"
            log.info(f"🎯 {self.stop_reason}")
            return

        # Daily loss limit hit
        if daily_return <= DAILY_LOSS_LIMIT:
            self.is_stopped = True
            self.stop_reason = f"DAILY LOSS LIMIT HIT: {daily_return:.2%} ({self.daily_pnl:+.2f} USDT)"
            log.error(f"🛑 {self.stop_reason}")
            return

        # Consecutive losses
        if self.consecutive_losses >= MAX_CONSECUTIVE_LOSSES:
            self.cooldown_until = datetime.now().replace(
                minute=datetime.now().minute + COOLDOWN_MINUTES
            )
            log.warning(
                f"COOLDOWN: {self.consecutive_losses} consecutive losses. "
                f"Pausing until {self.cooldown_until.strftime('%H:%M')}"
            )
            self.consecutive_losses = 0

    def can_trade(self) -> bool:
        """Check if trading is allowed right now."""
        self._check_new_day()

        if self.is_stopped:
            return False

        if self.cooldown_until and datetime.now() < self.cooldown_until:
            return False

        if self.cooldown_until and datetime.now() >= self.cooldown_until:
            self.cooldown_until = None
            log.info("Cooldown period ended. Resuming trading.")

        return True

    def get_daily_summary(self) -> str:
        """Generate daily performance summary."""
        wins = [t for t in self.daily_trades if t.pnl >= 0]
        losses = [t for t in self.daily_trades if t.pnl < 0]
        win_rate = len(wins) / len(self.daily_trades) * 100 if self.daily_trades else 0

        daily_return = self.daily_pnl / self.starting_capital * 100

        summary = (
            f"\n{'═' * 60}\n"
            f"  DAILY SUMMARY — {self.today}\n"
            f"{'═' * 60}\n"
            f"  Total Trades:  {len(self.daily_trades)}\n"
            f"  Wins / Losses: {len(wins)} / {len(losses)}\n"
            f"  Win Rate:      {win_rate:.1f}%\n"
            f"  Daily PnL:     {self.daily_pnl:+.2f} USDT ({daily_return:+.2f}%)\n"
            f"  Capital:       {self.capital:.2f} USDT\n"
            f"  Status:        {'STOPPED — ' + self.stop_reason if self.is_stopped else 'ACTIVE'}\n"
            f"{'═' * 60}\n"
        )
        return summary

    def get_all_time_stats(self) -> str:
        """Generate all-time performance summary."""
        if not self.all_trades:
            return "No trades recorded yet."

        wins = [t for t in self.all_trades if t.pnl >= 0]
        losses = [t for t in self.all_trades if t.pnl < 0]
        total_pnl = sum(t.pnl for t in self.all_trades)
        total_return = (self.capital - self.starting_capital) / self.starting_capital * 100
        avg_win = sum(t.pnl for t in wins) / len(wins) if wins else 0
        avg_loss = sum(t.pnl for t in losses) / len(losses) if losses else 0

        return (
            f"\n{'═' * 60}\n"
            f"  ALL-TIME STATS\n"
            f"{'═' * 60}\n"
            f"  Total Trades:    {len(self.all_trades)}\n"
            f"  Win Rate:        {len(wins) / len(self.all_trades) * 100:.1f}%\n"
            f"  Total PnL:       {total_pnl:+.2f} USDT ({total_return:+.2f}%)\n"
            f"  Avg Win:         {avg_win:+.2f} USDT\n"
            f"  Avg Loss:        {avg_loss:+.2f} USDT\n"
            f"  Capital:         {self.capital:.2f} USDT\n"
            f"{'═' * 60}\n"
        )
