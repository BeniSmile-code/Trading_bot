"""
Trading Bot — Single Entry Point
Starts both the trading bot AND the web dashboard in one process.

Usage:
    python run.py          → Bot + Dashboard at http://localhost:5000
    python run.py --no-web → Bot only (no dashboard)
"""
import sys
import threading
import webbrowser
import time


def start_web_dashboard():
    """Run Flask dashboard in a background thread."""
    import os
    sys.path.insert(0, os.path.dirname(__file__))
    from web.app import app
    # Suppress Flask's default startup messages
    import logging
    log = logging.getLogger('werkzeug')
    log.setLevel(logging.WARNING)
    app.run(host="127.0.0.1", port=5000, debug=False, use_reloader=False)


def main():
    from core.bot import TradingBot

    no_web = "--no-web" in sys.argv

    if not no_web:
        # Start web dashboard in background thread
        web_thread = threading.Thread(target=start_web_dashboard, daemon=True)
        web_thread.start()
        time.sleep(1)
        print("\n  📊 Dashboard: http://localhost:5000")
        print("  (Opening in browser...)\n")
        webbrowser.open("http://localhost:5000")

    # Start bot (main thread — handles Ctrl+C)
    bot = TradingBot()
    bot.run()


if __name__ == "__main__":
    main()
