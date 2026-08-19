"""
Advanced filters for trade signal validation.
Implements: Market Regime, Correlation, Time-of-Day, and Adaptive Thresholds.
"""
from datetime import datetime, timezone
import pandas as pd
from config.settings import (
    REGIME_ADX_MIN, REGIME_VOL_RATIO_MIN, REGIME_BB_WIDTH_MIN,
    CORRELATED_GROUPS, MAX_POSITIONS_PER_CORR_GROUP,
    TRADING_HOURS_UTC,
    ADAPTIVE_ENABLED, ADAPTIVE_LOSS_STREAK_THRESHOLD,
    ADAPTIVE_BUY_THRESHOLD_STRICT, ADAPTIVE_SELL_THRESHOLD_STRICT,
    ADAPTIVE_RECOVERY_WINS, BUY_THRESHOLD, SELL_THRESHOLD,
    DYNAMIC_SIZING_ENABLED, DRAWDOWN_REDUCE_THRESHOLD,
    DRAWDOWN_RISK_MULTIPLIER, RISK_PER_TRADE,
)
from core.logger import setup_logger

log = setup_logger("filters")


# ─────────────────────────────────────────────────
# #1 — MARKET REGIME FILTER
# ─────────────────────────────────────────────────
def is_market_tradeable(df: pd.DataFrame) -> tuple[bool, str]:
    """
    Check if the market is suitable for trading.
    Returns (tradeable, reason).
    Rejects: low ADX (choppy), low volume, ultra-narrow Bollinger Bands.
    """
    if df.empty:
        return False, "no_data"

    row = df.iloc[-1]

    # ADX check — skip choppy markets
    adx = float(row.get("adx", 0))
    if adx < REGIME_ADX_MIN:
        return False, f"choppy_market(ADX={adx:.1f}<{REGIME_ADX_MIN})"

    # Volume check — skip dead markets
    vol_ratio = float(row.get("vol_ratio", 1.0))
    if vol_ratio < REGIME_VOL_RATIO_MIN:
        return False, f"low_volume(ratio={vol_ratio:.2f}<{REGIME_VOL_RATIO_MIN})"

    # Bollinger Width check — skip when no volatility
    bb_upper = float(row.get("bb_upper", 0))
    bb_lower = float(row.get("bb_lower", 0))
    price = float(row.get("close", 1))
    if price > 0:
        bb_width = (bb_upper - bb_lower) / price
        if bb_width < REGIME_BB_WIDTH_MIN:
            return False, f"no_volatility(BB_width={bb_width:.4f}<{REGIME_BB_WIDTH_MIN})"

    return True, "ok"


# ─────────────────────────────────────────────────
# #2 — CORRELATION FILTER
# ─────────────────────────────────────────────────
def check_correlation(symbol: str, signal: str, open_positions: dict) -> tuple[bool, str]:
    """
    Prevent taking same-direction trades on correlated assets.
    If already SELL BTC, don't also SELL ETH.
    """
    for group in CORRELATED_GROUPS:
        if symbol not in group:
            continue

        # Count positions in this correlated group
        group_positions = 0
        same_direction_exists = False
        for pos_symbol, pos_data in open_positions.items():
            if pos_symbol in group:
                group_positions += 1
                if pos_data["side"] == ("buy" if signal == "BUY" else "sell"):
                    same_direction_exists = True

        if group_positions >= MAX_POSITIONS_PER_CORR_GROUP:
            return False, f"corr_group_full({', '.join(group)})"

        if same_direction_exists:
            return False, f"correlated_same_dir({symbol})"

    return True, "ok"


# ─────────────────────────────────────────────────
# #3 — TIME-OF-DAY FILTER
# ─────────────────────────────────────────────────
def is_trading_hour() -> tuple[bool, str]:
    """
    Check if current UTC hour is within allowed trading hours.
    Avoids low-volume dead hours where signals are unreliable.
    """
    current_hour = datetime.now(timezone.utc).hour
    if current_hour in TRADING_HOURS_UTC:
        return True, "ok"
    return False, f"outside_hours(UTC_{current_hour}:00_not_in_active_window)"


# ─────────────────────────────────────────────────
# #5 — ADAPTIVE THRESHOLDS
# ─────────────────────────────────────────────────
class AdaptiveThresholds:
    """
    Dynamically adjusts entry thresholds based on recent performance.
    After consecutive losses → raise threshold (be more selective).
    After recovery → return to normal.
    """

    def __init__(self):
        self.consecutive_losses = 0
        self.recovery_wins = 0
        self.is_strict = False

    def record_result(self, won: bool):
        """Call after each trade completes."""
        if not ADAPTIVE_ENABLED:
            return

        if won:
            self.consecutive_losses = 0
            if self.is_strict:
                self.recovery_wins += 1
                if self.recovery_wins >= ADAPTIVE_RECOVERY_WINS:
                    self.is_strict = False
                    self.recovery_wins = 0
                    log.info("ADAPTIVE: Threshold returned to NORMAL (recovered)")
        else:
            self.consecutive_losses += 1
            self.recovery_wins = 0
            if self.consecutive_losses >= ADAPTIVE_LOSS_STREAK_THRESHOLD:
                self.is_strict = True
                log.warning(
                    f"ADAPTIVE: Threshold raised to STRICT "
                    f"(after {self.consecutive_losses} consecutive losses)"
                )

    @property
    def buy_threshold(self) -> float:
        if self.is_strict:
            return ADAPTIVE_BUY_THRESHOLD_STRICT
        return BUY_THRESHOLD

    @property
    def sell_threshold(self) -> float:
        if self.is_strict:
            return ADAPTIVE_SELL_THRESHOLD_STRICT
        return SELL_THRESHOLD


# ─────────────────────────────────────────────────
# #6 — DYNAMIC POSITION SIZING
# ─────────────────────────────────────────────────
def get_adjusted_risk(capital: float, starting_capital: float) -> float:
    """
    Reduce position size during drawdown periods.
    If account is down > 5%, trade at half risk.
    """
    if not DYNAMIC_SIZING_ENABLED:
        return RISK_PER_TRADE

    peak = max(capital, starting_capital)
    drawdown = (peak - capital) / peak if peak > 0 else 0

    if drawdown >= DRAWDOWN_REDUCE_THRESHOLD:
        reduced = RISK_PER_TRADE * DRAWDOWN_RISK_MULTIPLIER
        log.debug(f"RISK REDUCED: {drawdown:.1%} drawdown → risk={reduced:.3%}")
        return reduced

    return RISK_PER_TRADE
