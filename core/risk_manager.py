"""
Risk management: position sizing, stop-loss, take-profit calculations.
Supports dynamic sizing and scale-out.
"""
from config.settings import (
    RISK_PER_TRADE, MAX_OPEN_POSITIONS,
    STOP_LOSS_ATR_MULT, TAKE_PROFIT_ATR_MULT, TRAILING_STOP_ATR_MULT,
    SCALE_OUT_ATR_MULT,
)
from core.logger import setup_logger

log = setup_logger("risk")


class RiskManager:
    def __init__(self):
        self.open_positions: dict[str, dict] = {}  # symbol -> position info

    @property
    def position_count(self) -> int:
        return len(self.open_positions)

    def can_open_position(self, symbol: str) -> bool:
        if symbol in self.open_positions:
            log.debug(f"Already in position for {symbol}")
            return False
        if self.position_count >= MAX_OPEN_POSITIONS:
            log.debug(f"Max positions ({MAX_OPEN_POSITIONS}) reached")
            return False
        return True

    def calculate_position_size(self, capital: float, entry_price: float,
                                atr: float, risk_override: float = None) -> float:
        """
        Position size based on ATR risk.
        risk_override: allows dynamic sizing to pass adjusted risk.
        """
        risk_pct = risk_override if risk_override is not None else RISK_PER_TRADE
        risk_amount = capital * risk_pct
        stop_distance = atr * STOP_LOSS_ATR_MULT
        if stop_distance <= 0:
            return 0.0
        size = risk_amount / stop_distance
        # Cap at 10% of capital per position
        max_size = (capital * 0.10) / entry_price
        size = min(size, max_size)
        return round(size, 6)

    def calculate_levels(self, entry_price: float, atr: float, side: str) -> dict:
        """Calculate stop-loss and take-profit levels."""
        if side == "buy":
            stop_loss = entry_price - (atr * STOP_LOSS_ATR_MULT)
            take_profit = entry_price + (atr * TAKE_PROFIT_ATR_MULT)
            trailing_stop = entry_price - (atr * TRAILING_STOP_ATR_MULT)
        else:
            stop_loss = entry_price + (atr * STOP_LOSS_ATR_MULT)
            take_profit = entry_price - (atr * TAKE_PROFIT_ATR_MULT)
            trailing_stop = entry_price + (atr * TRAILING_STOP_ATR_MULT)

        return {
            "stop_loss": round(stop_loss, 4),
            "take_profit": round(take_profit, 4),
            "trailing_stop": round(trailing_stop, 4),
        }

    def open_position(self, symbol: str, side: str, entry_price: float,
                      amount: float, atr: float) -> dict:
        """Record a new position."""
        levels = self.calculate_levels(entry_price, atr, side)
        position = {
            "symbol": symbol,
            "side": side,
            "entry_price": entry_price,
            "amount": amount,
            "atr": atr,
            "highest_price": entry_price,
            "lowest_price": entry_price,
            **levels,
        }
        self.open_positions[symbol] = position
        log.info(
            f"POSITION OPENED: {side.upper()} {amount} {symbol} @ {entry_price} | "
            f"SL: {levels['stop_loss']} | TP: {levels['take_profit']}"
        )
        return position

    def close_position(self, symbol: str) -> dict | None:
        """Remove and return a position."""
        pos = self.open_positions.pop(symbol, None)
        if pos:
            log.info(f"POSITION CLOSED: {symbol}")
        return pos

    def check_exit(self, symbol: str, current_price: float) -> str | None:
        """
        Check if a position should be exited.
        Returns: 'stop_loss', 'take_profit', 'trailing_stop', or None
        """
        pos = self.open_positions.get(symbol)
        if not pos:
            return None

        side = pos["side"]

        # Update trailing stop
        if side == "buy":
            if current_price > pos["highest_price"]:
                pos["highest_price"] = current_price
                new_trail = current_price - (pos["atr"] * TRAILING_STOP_ATR_MULT)
                if new_trail > pos["trailing_stop"]:
                    pos["trailing_stop"] = round(new_trail, 4)

            if current_price <= pos["stop_loss"]:
                return "stop_loss"
            if current_price >= pos["take_profit"]:
                return "take_profit"
            if current_price <= pos["trailing_stop"] and current_price > pos["entry_price"]:
                return "trailing_stop"
        else:  # sell / short
            if current_price < pos["lowest_price"]:
                pos["lowest_price"] = current_price
                new_trail = current_price + (pos["atr"] * TRAILING_STOP_ATR_MULT)
                if new_trail < pos["trailing_stop"]:
                    pos["trailing_stop"] = round(new_trail, 4)

            if current_price >= pos["stop_loss"]:
                return "stop_loss"
            if current_price <= pos["take_profit"]:
                return "take_profit"
            if current_price >= pos["trailing_stop"] and current_price < pos["entry_price"]:
                return "trailing_stop"

        return None

    def get_unrealized_pnl(self, symbol: str, current_price: float) -> float:
        """Get unrealized PnL for a position."""
        pos = self.open_positions.get(symbol)
        if not pos:
            return 0.0
        if pos["side"] == "buy":
            return (current_price - pos["entry_price"]) * pos["amount"]
        else:
            return (pos["entry_price"] - current_price) * pos["amount"]

    def get_scale_out_price(self, symbol: str) -> float | None:
        """Get the scale-out target price (1.5x ATR from entry)."""
        pos = self.open_positions.get(symbol)
        if not pos:
            return None
        atr = pos["atr"]
        if pos["side"] == "buy":
            return pos["entry_price"] + (atr * SCALE_OUT_ATR_MULT)
        else:
            return pos["entry_price"] - (atr * SCALE_OUT_ATR_MULT)
