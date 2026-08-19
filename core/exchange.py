"""
Exchange connectivity layer using ccxt.
Handles both testnet (paper) and live Binance connections.
"""
import os
import ccxt
import pandas as pd
from dotenv import load_dotenv
from core.logger import setup_logger

load_dotenv()
log = setup_logger("exchange")


class Exchange:
    def __init__(self, use_testnet: bool = True):
        api_key = os.getenv("BINANCE_API_KEY", "")
        api_secret = os.getenv("BINANCE_API_SECRET", "")

        self.exchange = ccxt.binance({
            "apiKey": api_key,
            "secret": api_secret,
            "enableRateLimit": True,
            "options": {"defaultType": "spot"},
        })

        if use_testnet:
            self.exchange.set_sandbox_mode(True)
            log.info("Connected to Binance TESTNET (paper trading)")
        else:
            log.warning("Connected to Binance LIVE — real money!")

        self.exchange.load_markets()

    def fetch_ohlcv(self, symbol: str, timeframe: str = "5m", limit: int = 200) -> pd.DataFrame:
        """Fetch OHLCV candle data and return as DataFrame."""
        try:
            raw = self.exchange.fetch_ohlcv(symbol, timeframe, limit=limit)
            df = pd.DataFrame(raw, columns=["timestamp", "open", "high", "low", "close", "volume"])
            df["timestamp"] = pd.to_datetime(df["timestamp"], unit="ms")
            df.set_index("timestamp", inplace=True)
            df = df.astype(float)
            return df
        except Exception as e:
            log.error(f"Failed to fetch OHLCV for {symbol}: {e}")
            return pd.DataFrame()

    def get_ticker(self, symbol: str) -> dict:
        """Get current price and 24h volume."""
        try:
            return self.exchange.fetch_ticker(symbol)
        except Exception as e:
            log.error(f"Failed to fetch ticker for {symbol}: {e}")
            return {}

    def get_balance(self, currency: str = "USDT") -> float:
        """Get available balance for a currency."""
        try:
            balance = self.exchange.fetch_balance()
            return float(balance.get("free", {}).get(currency, 0))
        except Exception as e:
            log.error(f"Failed to fetch balance: {e}")
            return 0.0

    def place_market_order(self, symbol: str, side: str, amount: float) -> dict | None:
        """Place a market order. Side = 'buy' or 'sell'."""
        try:
            order = self.exchange.create_market_order(symbol, side, amount)
            log.info(f"ORDER PLACED: {side.upper()} {amount} {symbol} @ market | ID: {order['id']}")
            return order
        except Exception as e:
            log.error(f"Order failed: {side} {amount} {symbol} — {e}")
            return None

    def get_current_price(self, symbol: str) -> float:
        """Get the last traded price."""
        ticker = self.get_ticker(symbol)
        return float(ticker.get("last", 0)) if ticker else 0.0

    def get_24h_volume(self, symbol: str) -> float:
        """Get 24h quote volume in USDT."""
        ticker = self.get_ticker(symbol)
        return float(ticker.get("quoteVolume", 0)) if ticker else 0.0
