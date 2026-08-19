"""
Multi-signal composite strategy.
Each indicator contributes a weighted score from -1.0 to 1.0.
Combined score determines BUY / SELL / HOLD.
"""
import pandas as pd
from config.settings import (
    SIGNAL_WEIGHTS, BUY_THRESHOLD, SELL_THRESHOLD,
    RSI_OVERSOLD, RSI_OVERBOUGHT, ADX_STRONG_TREND,
)
from core.logger import setup_logger

log = setup_logger("strategy")


class Signal:
    BUY = "BUY"
    SELL = "SELL"
    HOLD = "HOLD"


def _score_ema_cross(row: pd.Series) -> float:
    """EMA 9/21 crossover: +1 if fast > slow, -1 if below."""
    if row["ema_fast"] > row["ema_slow"]:
        return 1.0
    elif row["ema_fast"] < row["ema_slow"]:
        return -1.0
    return 0.0


def _score_ema_trend(row: pd.Series) -> float:
    """Price vs EMA 50: +1 if price above trend, -1 below."""
    if row["close"] > row["ema_trend"]:
        return 1.0
    elif row["close"] < row["ema_trend"]:
        return -1.0
    return 0.0


def _score_rsi(row: pd.Series) -> float:
    """RSI: +1 at oversold (buy opportunity), -1 at overbought."""
    rsi = row["rsi"]
    if rsi <= RSI_OVERSOLD:
        return 1.0
    elif rsi >= RSI_OVERBOUGHT:
        return -1.0
    elif rsi < 45:
        return 0.5
    elif rsi > 55:
        return -0.5
    return 0.0


def _score_macd(row: pd.Series) -> float:
    """MACD histogram: +1 if positive and rising, -1 if negative and falling."""
    hist = row["macd_hist"]
    if hist > 0:
        return min(1.0, hist / (abs(row["close"]) * 0.001 + 1e-10))
    elif hist < 0:
        return max(-1.0, hist / (abs(row["close"]) * 0.001 + 1e-10))
    return 0.0


def _score_bollinger(row: pd.Series) -> float:
    """Bollinger %B: near lower band = buy, near upper = sell."""
    pct = row["bb_pct"]
    if pct <= 0.0:
        return 1.0    # At or below lower band
    elif pct >= 1.0:
        return -1.0   # At or above upper band
    elif pct < 0.2:
        return 0.7
    elif pct > 0.8:
        return -0.7
    return 0.0


def _score_adx(row: pd.Series) -> float:
    """ADX: confirms trend strength. Returns directional signal only if strong trend."""
    adx = row["adx"]
    if adx < ADX_STRONG_TREND:
        return 0.0  # No strong trend — neutral
    # Strong trend: use DI+/DI- for direction
    if row["di_plus"] > row["di_minus"]:
        return 1.0
    elif row["di_minus"] > row["di_plus"]:
        return -1.0
    return 0.0


def _score_volume(row: pd.Series) -> float:
    """Volume confirmation: amplifies signal if volume is above average."""
    ratio = row["vol_ratio"]
    if ratio > 1.5:
        return 0.5   # High volume — supports the move
    elif ratio < 0.5:
        return -0.3  # Low volume — suspicious move
    return 0.0


def compute_signal(df: pd.DataFrame, htf_trend: float = 0.0) -> tuple[str, float, dict]:
    """
    Compute composite signal from the latest candle.
    Returns: (signal, score, breakdown)
    """
    if df.empty or len(df) < 2:
        return Signal.HOLD, 0.0, {}

    row = df.iloc[-1]
    prev = df.iloc[-2]

    scorers = {
        "ema_cross":  _score_ema_cross(row),
        "ema_trend":  _score_ema_trend(row),
        "rsi":        _score_rsi(row),
        "macd":       _score_macd(row),
        "bollinger":  _score_bollinger(row),
        "adx":        _score_adx(row),
        "volume":     _score_volume(row),
        "htf_trend":  htf_trend,
    }

    # Weighted composite score
    total = sum(scorers[k] * SIGNAL_WEIGHTS[k] for k in scorers)

    # Volume acts as a confidence multiplier
    vol_mult = min(1.5, max(0.5, row["vol_ratio"]))
    adjusted = total * (0.7 + 0.3 * vol_mult)

    # Fresh EMA cross bonus (happened in last 3 candles)
    recent_cross_up = df["ema_cross_up"].iloc[-3:].any()
    recent_cross_down = df["ema_cross_down"].iloc[-3:].any()
    if recent_cross_up and adjusted > 0:
        adjusted += 0.1
    elif recent_cross_down and adjusted < 0:
        adjusted -= 0.1

    # Clamp to [-1, 1]
    adjusted = max(-1.0, min(1.0, adjusted))

    if adjusted >= BUY_THRESHOLD:
        signal = Signal.BUY
    elif adjusted <= SELL_THRESHOLD:
        signal = Signal.SELL
    else:
        signal = Signal.HOLD

    breakdown = {k: f"{scorers[k]:+.2f} × {SIGNAL_WEIGHTS[k]:.0%}" for k in scorers}
    return signal, round(adjusted, 4), breakdown


def get_htf_trend(df_htf: pd.DataFrame) -> float:
    """Determine the higher-timeframe trend direction. Returns -1.0 to 1.0."""
    if df_htf.empty or len(df_htf) < 2:
        return 0.0
    row = df_htf.iloc[-1]
    score = 0.0
    if row["ema_fast"] > row["ema_slow"]:
        score += 0.5
    else:
        score -= 0.5
    if row["close"] > row["ema_trend"]:
        score += 0.5
    else:
        score -= 0.5
    return max(-1.0, min(1.0, score))
