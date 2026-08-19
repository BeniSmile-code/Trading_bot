"""
Web Dashboard - Flask API server.
Serves live trading data to the browser UI.
"""
import json
import os
import sys
from datetime import date, datetime
from flask import Flask, render_template, jsonify

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from config.settings import (
    SYMBOLS, PRIMARY_TIMEFRAME, HIGHER_TIMEFRAME, STARTING_CAPITAL,
    DAILY_PROFIT_TARGET, DAILY_LOSS_LIMIT, USE_TESTNET,
    SCAN_INTERVAL_SECONDS, MAX_OPEN_POSITIONS, RISK_PER_TRADE,
)
from core.exchange import Exchange
from core.indicators import compute_all
from core.strategy import compute_signal, get_htf_trend, Signal

app = Flask(__name__)

DATA_FILE = os.path.join(os.path.dirname(os.path.dirname(__file__)), "data", "session.json")

# Initialize exchange once
exchange = None


def get_exchange():
    global exchange
    if exchange is None:
        exchange = Exchange(use_testnet=USE_TESTNET)
    return exchange


def load_session() -> dict:
    if not os.path.exists(DATA_FILE):
        return {
            "capital": STARTING_CAPITAL,
            "starting_capital": STARTING_CAPITAL,
            "daily_pnl": 0,
            "is_stopped": False,
            "stop_reason": "",
            "trades": [],
            "positions": {},
            "today": str(date.today()),
        }
    with open(DATA_FILE, "r") as f:
        return json.load(f)


@app.route("/")
def index():
    return render_template("dashboard.html")


@app.route("/api/session")
def api_session():
    """Return current session data."""
    session = load_session()
    return jsonify(session)


@app.route("/api/signals")
def api_signals():
    """Return current signals for all symbols."""
    ex = get_exchange()
    signals = []

    for symbol in SYMBOLS:
        try:
            df = ex.fetch_ohlcv(symbol, PRIMARY_TIMEFRAME, 200)
            if df.empty:
                signals.append({"symbol": symbol, "error": True})
                continue

            df = compute_all(df)
            if df.empty:
                signals.append({"symbol": symbol, "error": True})
                continue

            df_htf = ex.fetch_ohlcv(symbol, HIGHER_TIMEFRAME, 200)
            htf_trend = 0.0
            if not df_htf.empty:
                df_htf = compute_all(df_htf)
                if not df_htf.empty:
                    htf_trend = get_htf_trend(df_htf)

            signal, score, _ = compute_signal(df, htf_trend)
            row = df.iloc[-1]

            signals.append({
                "symbol": symbol,
                "price": round(float(row["close"]), 2),
                "signal": signal,
                "score": round(score, 4),
                "rsi": round(float(row["rsi"]), 1),
                "macd_up": bool(row["macd_hist"] > 0),
                "ema_bull": bool(row["ema_fast"] > row["ema_slow"]),
                "bb_pct": round(float(row["bb_pct"]), 3),
                "adx": round(float(row["adx"]), 1),
                "vol_ratio": round(float(row["vol_ratio"]), 2),
                "atr": round(float(row["atr"]), 4),
            })
        except Exception as e:
            signals.append({"symbol": symbol, "error": True, "message": str(e)})

    return jsonify(signals)


@app.route("/api/prices")
def api_prices():
    """Return current prices for open positions."""
    session = load_session()
    ex = get_exchange()
    prices = {}
    for symbol in session.get("positions", {}).keys():
        try:
            prices[symbol] = ex.get_current_price(symbol)
        except Exception:
            prices[symbol] = 0
    return jsonify(prices)


@app.route("/api/candles/<path:symbol>")
def api_candles(symbol):
    """Return OHLCV candle data for charting."""
    from flask import request
    timeframe = request.args.get("tf", PRIMARY_TIMEFRAME)
    limit = min(int(request.args.get("limit", 100)), 500)

    ex = get_exchange()
    df = ex.fetch_ohlcv(symbol, timeframe, limit)
    if df.empty:
        return jsonify([])

    candles = []
    for ts, row in df.iterrows():
        candles.append({
            "time": int(ts.timestamp()),
            "open": round(float(row["open"]), 2),
            "high": round(float(row["high"]), 2),
            "low": round(float(row["low"]), 2),
            "close": round(float(row["close"]), 2),
            "volume": round(float(row["volume"]), 4),
        })
    return jsonify(candles)


@app.route("/api/indicators/<path:symbol>")
def api_indicators(symbol):
    """Return indicator overlay data (EMA, Bollinger) for charting."""
    from flask import request
    timeframe = request.args.get("tf", PRIMARY_TIMEFRAME)

    ex = get_exchange()
    df = ex.fetch_ohlcv(symbol, timeframe, 200)
    if df.empty:
        return jsonify({})

    df = compute_all(df)
    if df.empty:
        return jsonify({})

    data = {"ema_fast": [], "ema_slow": [], "ema_trend": [], "bb_upper": [], "bb_lower": [], "volume": [], "rsi": []}
    for ts, row in df.iterrows():
        t = int(ts.timestamp())
        data["ema_fast"].append({"time": t, "value": round(float(row["ema_fast"]), 2)})
        data["ema_slow"].append({"time": t, "value": round(float(row["ema_slow"]), 2)})
        data["ema_trend"].append({"time": t, "value": round(float(row["ema_trend"]), 2)})
        data["bb_upper"].append({"time": t, "value": round(float(row["bb_upper"]), 2)})
        data["bb_lower"].append({"time": t, "value": round(float(row["bb_lower"]), 2)})
        data["volume"].append({"time": t, "value": round(float(row["volume"]), 4), "color": "rgba(38,166,154,0.5)" if row["close"] >= row["open"] else "rgba(239,83,80,0.5)"})
        data["rsi"].append({"time": t, "value": round(float(row["rsi"]), 2)})

    return jsonify(data)


@app.route("/api/activity")
def api_activity():
    """Return recent bot activity log for the live feed."""
    log_dir = os.path.join(os.path.dirname(os.path.dirname(__file__)), "logs")
    today = datetime.now().strftime("%Y%m%d")
    log_file = os.path.join(log_dir, f"bot_{today}.log")

    if not os.path.exists(log_file):
        return jsonify([])

    lines = []
    try:
        with open(log_file, "r", encoding="utf-8") as f:
            all_lines = f.readlines()
            # Get last 50 lines
            recent = all_lines[-50:]
            for line in recent:
                line = line.strip()
                if not line:
                    continue
                # Parse: "HH:MM:SS │ LEVEL │ module │ message"
                parts = line.split("│")
                if len(parts) >= 4:
                    timestamp = parts[0].strip()
                    level = parts[1].strip()
                    message = "│".join(parts[3:]).strip()
                    # Determine type for color coding
                    event_type = "info"
                    if "ORDER PLACED" in message or "POSITION OPENED" in message:
                        event_type = "trade"
                    elif "WIN" in message or "TARGET" in message:
                        event_type = "win"
                    elif "LOSS" in message or "ERROR" in message:
                        event_type = "loss"
                    elif "SIGNAL" in message:
                        event_type = "signal"
                    elif "STARTED" in message or "═" in message:
                        event_type = "system"

                    lines.append({
                        "time": timestamp,
                        "level": level,
                        "message": message,
                        "type": event_type,
                    })
    except Exception:
        pass

    return jsonify(lines)


@app.route("/api/market")
def api_market():
    """Return quick market overview for all symbols."""
    ex = get_exchange()
    market = []
    for symbol in SYMBOLS:
        try:
            ticker = ex.get_ticker(symbol)
            if ticker:
                change = float(ticker.get("percentage", 0) or 0)
                market.append({
                    "symbol": symbol,
                    "price": float(ticker.get("last", 0)),
                    "high": float(ticker.get("high", 0)),
                    "low": float(ticker.get("low", 0)),
                    "volume": float(ticker.get("quoteVolume", 0)),
                    "change": round(change, 2),
                })
        except Exception:
            pass
    return jsonify(market)


@app.route("/api/config")
def api_config():
    return jsonify({
        "symbols": SYMBOLS,
        "timeframe": PRIMARY_TIMEFRAME,
        "htf": HIGHER_TIMEFRAME,
        "scan_interval": SCAN_INTERVAL_SECONDS,
        "risk_per_trade": RISK_PER_TRADE,
        "max_positions": MAX_OPEN_POSITIONS,
        "daily_target": DAILY_PROFIT_TARGET,
        "daily_limit": DAILY_LOSS_LIMIT,
        "testnet": USE_TESTNET,
        "starting_capital": STARTING_CAPITAL,
    })


if __name__ == "__main__":
    print("\n" + "=" * 50)
    print("  TRADING BOT — WEB DASHBOARD")
    print("  Open http://localhost:5000 in your browser")
    print("=" * 50 + "\n")
    app.run(host="127.0.0.1", port=5000, debug=False)
