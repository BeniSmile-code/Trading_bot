"""
Trading Bot Configuration
All tunable parameters in one place.
"""

# ──────────────────────────────────────────────
# TRADING PAIRS
# ──────────────────────────────────────────────
SYMBOLS = [
    "BTC/USDT",
    "ETH/USDT",
    "SOL/USDT",
    "BNB/USDT",
]

# ──────────────────────────────────────────────
# TIMEFRAMES
# ──────────────────────────────────────────────
PRIMARY_TIMEFRAME = "5m"        # Main signal timeframe
HIGHER_TIMEFRAME = "1h"        # Trend confirmation timeframe
CANDLE_LIMIT = 200             # How many candles to fetch

# ──────────────────────────────────────────────
# STRATEGY - Signal Weights (must sum to ~1.0)
# ──────────────────────────────────────────────
SIGNAL_WEIGHTS = {
    "ema_cross":       0.20,   # EMA 9/21 crossover
    "ema_trend":       0.10,   # Price vs EMA 50 (trend direction)
    "rsi":             0.15,   # RSI oversold/overbought
    "macd":            0.15,   # MACD histogram direction
    "bollinger":       0.15,   # Bollinger Band position
    "adx":             0.10,   # Trend strength
    "volume":          0.10,   # Volume confirmation
    "htf_trend":       0.05,   # Higher timeframe alignment
}

# Signal thresholds (-1.0 to 1.0 scale)
BUY_THRESHOLD = 0.35           # Score above this → BUY
SELL_THRESHOLD = -0.35         # Score below this → SELL

# ──────────────────────────────────────────────
# INDICATOR PARAMETERS
# ──────────────────────────────────────────────
EMA_FAST = 9
EMA_SLOW = 21
EMA_TREND = 50
RSI_PERIOD = 14
RSI_OVERSOLD = 30
RSI_OVERBOUGHT = 70
MACD_FAST = 12
MACD_SLOW = 26
MACD_SIGNAL = 9
BB_PERIOD = 20
BB_STD = 2.0
ADX_PERIOD = 14
ADX_STRONG_TREND = 25
ATR_PERIOD = 14

# ──────────────────────────────────────────────
# RISK MANAGEMENT
# ──────────────────────────────────────────────
STARTING_CAPITAL = 1000.0      # USDT starting balance (paper)
RISK_PER_TRADE = 0.01          # Risk 1% of capital per trade
MAX_OPEN_POSITIONS = 2         # Max simultaneous positions
STOP_LOSS_ATR_MULT = 2.0       # Stop loss = entry - 2*ATR
TAKE_PROFIT_ATR_MULT = 3.0     # Take profit = entry + 3*ATR (1.5:1 R:R)
TRAILING_STOP_ATR_MULT = 1.5   # Trailing stop distance in ATR

# ──────────────────────────────────────────────
# DAILY LIMITS
# ──────────────────────────────────────────────
DAILY_PROFIT_TARGET = 0.005    # 0.5% daily profit target → stop trading
DAILY_LOSS_LIMIT = -0.02       # -2% daily loss limit → stop trading
MAX_CONSECUTIVE_LOSSES = 3     # Pause after 3 consecutive losses
COOLDOWN_MINUTES = 30          # Pause duration after consecutive losses

# ──────────────────────────────────────────────
# EXECUTION
# ──────────────────────────────────────────────
SCAN_INTERVAL_SECONDS = 60     # How often to scan for signals (seconds)
MIN_VOLUME_USDT = 100_000     # Minimum 24h volume to trade a pair

# ──────────────────────────────────────────────
# MARKET REGIME FILTER (#1 Priority)
# ──────────────────────────────────────────────
REGIME_ADX_MIN = 20            # ADX below this = choppy market, skip
REGIME_VOL_RATIO_MIN = 0.6    # Volume ratio below this = dead market, skip
REGIME_BB_WIDTH_MIN = 0.005   # Bollinger Band width too narrow = no volatility

# ──────────────────────────────────────────────
# CORRELATION FILTER (#2 Priority)
# ──────────────────────────────────────────────
# Pairs that are highly correlated — only trade the strongest signal
CORRELATED_GROUPS = [
    ["BTC/USDT", "ETH/USDT"],     # BTC and ETH move together ~80%
    ["SOL/USDT", "BNB/USDT"],     # SOL and BNB have moderate correlation
]
MAX_POSITIONS_PER_CORR_GROUP = 1  # Only 1 position per correlated group

# ──────────────────────────────────────────────
# TIME-OF-DAY FILTER (#3 Priority)
# ──────────────────────────────────────────────
# Best hours to trade (UTC) — US/EU market overlap
TRADING_HOURS_UTC = list(range(7, 22))  # 07:00 - 22:00 UTC
# Avoid low-volume dead hours: 00:00 - 06:00 UTC

# ──────────────────────────────────────────────
# SCALE OUT (#4 Priority)
# ──────────────────────────────────────────────
SCALE_OUT_ENABLED = True
SCALE_OUT_PCT = 0.50           # Close 50% at first target
SCALE_OUT_ATR_MULT = 1.5      # First TP at 1.5x ATR (quick profit lock)
# Remaining 50% rides to full TP (3x ATR) with trailing stop

# ──────────────────────────────────────────────
# ADAPTIVE THRESHOLDS (#5 Priority)
# ──────────────────────────────────────────────
ADAPTIVE_ENABLED = True
ADAPTIVE_LOSS_STREAK_THRESHOLD = 2   # After 2 consecutive losses
ADAPTIVE_BUY_THRESHOLD_STRICT = 0.45 # Raise threshold when losing
ADAPTIVE_SELL_THRESHOLD_STRICT = -0.45
ADAPTIVE_RECOVERY_WINS = 2          # Wins needed to go back to normal

# ──────────────────────────────────────────────
# DYNAMIC POSITION SIZING (#6 Priority)
# ──────────────────────────────────────────────
DYNAMIC_SIZING_ENABLED = True
# After drawdown > 5%, reduce risk to half
DRAWDOWN_REDUCE_THRESHOLD = 0.05    # 5% drawdown
DRAWDOWN_RISK_MULTIPLIER = 0.5     # Use 50% of normal risk
# After recovery, return to normal

# ──────────────────────────────────────────────
# EXCHANGE
# ──────────────────────────────────────────────
EXCHANGE_ID = "binance"
USE_TESTNET = True             # True = paper trading on testnet
