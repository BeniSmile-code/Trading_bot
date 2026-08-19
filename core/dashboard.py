"""
Live terminal dashboard for the trading bot.
Shows real-time positions, PnL, trade history, signals, and daily stats.
"""
import time
import json
import os
from datetime import datetime, date
from rich.console import Console
from rich.table import Table
from rich.panel import Panel
from rich.layout import Layout
from rich.live import Live
from rich.text import Text
from rich.columns import Columns
from rich import box

from config.settings import (
    SYMBOLS, PRIMARY_TIMEFRAME, HIGHER_TIMEFRAME, CANDLE_LIMIT,
    STARTING_CAPITAL, DAILY_PROFIT_TARGET, DAILY_LOSS_LIMIT,
    USE_TESTNET, SCAN_INTERVAL_SECONDS, MAX_OPEN_POSITIONS,
    RISK_PER_TRADE,
)
from core.exchange import Exchange
from core.indicators import compute_all
from core.strategy import compute_signal, get_htf_trend, Signal
from core.risk_manager import RiskManager
from core.pnl_tracker import PnLTracker, Trade
from core.logger import setup_logger

log = setup_logger("dashboard")
console = Console()

DATA_FILE = os.path.join(os.path.dirname(os.path.dirname(__file__)), "data", "session.json")


def save_session(pnl: PnLTracker, risk: RiskManager):
    """Save current session state to disk for the dashboard to read."""
    trades_data = []
    for t in pnl.all_trades:
        trades_data.append({
            "symbol": t.symbol,
            "side": t.side,
            "entry_price": t.entry_price,
            "exit_price": t.exit_price,
            "amount": t.amount,
            "pnl": t.pnl,
            "pnl_pct": t.pnl_pct,
            "exit_reason": t.exit_reason,
            "timestamp": t.timestamp.isoformat(),
        })

    positions_data = {}
    for sym, pos in risk.open_positions.items():
        positions_data[sym] = {
            "symbol": pos["symbol"],
            "side": pos["side"],
            "entry_price": pos["entry_price"],
            "amount": pos["amount"],
            "stop_loss": pos["stop_loss"],
            "take_profit": pos["take_profit"],
            "trailing_stop": pos["trailing_stop"],
        }

    session = {
        "updated_at": datetime.now().isoformat(),
        "capital": pnl.capital,
        "starting_capital": pnl.starting_capital,
        "daily_pnl": pnl.daily_pnl,
        "is_stopped": pnl.is_stopped,
        "stop_reason": pnl.stop_reason,
        "consecutive_losses": pnl.consecutive_losses,
        "trades": trades_data,
        "positions": positions_data,
        "today": str(pnl.today),
    }

    os.makedirs(os.path.dirname(DATA_FILE), exist_ok=True)
    with open(DATA_FILE, "w") as f:
        json.dump(session, f, indent=2)


def load_session() -> dict:
    """Load session state from disk."""
    if not os.path.exists(DATA_FILE):
        return {}
    with open(DATA_FILE, "r") as f:
        return json.load(f)


# ─────────────────────────────────────────────────────────
# Dashboard Panel Builders
# ─────────────────────────────────────────────────────────

def build_header() -> Panel:
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    mode = "[bold green]PAPER (TESTNET)[/]" if USE_TESTNET else "[bold red]LIVE[/]"
    grid = Table.grid(expand=True)
    grid.add_column(justify="left")
    grid.add_column(justify="center")
    grid.add_column(justify="right")
    grid.add_row(
        f"[bold cyan]TRADING BOT DASHBOARD[/]",
        mode,
        f"[dim]{now}[/]",
    )
    return Panel(grid, style="bold white", box=box.DOUBLE)


def build_account_panel(session: dict) -> Panel:
    capital = session.get("capital", STARTING_CAPITAL)
    starting = session.get("starting_capital", STARTING_CAPITAL)
    daily_pnl = session.get("daily_pnl", 0)
    total_return = (capital - starting) / starting * 100 if starting > 0 else 0
    daily_return = daily_pnl / starting * 100 if starting > 0 else 0
    target_pct = DAILY_PROFIT_TARGET * 100
    limit_pct = DAILY_LOSS_LIMIT * 100

    # Progress toward daily target
    if daily_return >= 0:
        progress = min(daily_return / target_pct * 100, 100) if target_pct > 0 else 0
        bar_len = 20
        filled = int(progress / 100 * bar_len)
        bar = f"[green]{'█' * filled}[/][dim]{'░' * (bar_len - filled)}[/] {progress:.0f}%"
    else:
        progress = min(abs(daily_return) / abs(limit_pct) * 100, 100) if limit_pct != 0 else 0
        bar_len = 20
        filled = int(progress / 100 * bar_len)
        bar = f"[red]{'█' * filled}[/][dim]{'░' * (bar_len - filled)}[/] {progress:.0f}%"

    daily_color = "green" if daily_pnl >= 0 else "red"
    total_color = "green" if total_return >= 0 else "red"

    is_stopped = session.get("is_stopped", False)
    stop_reason = session.get("stop_reason", "")
    status = f"[bold red]{stop_reason}[/]" if is_stopped else "[bold green]ACTIVE[/]"

    table = Table(box=None, show_header=False, padding=(0, 1))
    table.add_column("Label", style="dim", width=18)
    table.add_column("Value")
    table.add_row("Capital", f"[bold]{capital:,.2f}[/] USDT")
    table.add_row("Starting Capital", f"{starting:,.2f} USDT")
    table.add_row("Total Return", f"[{total_color}]{total_return:+.2f}%[/]")
    table.add_row("", "")
    table.add_row("Daily PnL", f"[bold {daily_color}]{daily_pnl:+.2f} USDT ({daily_return:+.2f}%)[/]")
    table.add_row("Daily Target", f"+{target_pct:.1f}%  →  {bar}")
    table.add_row("Daily Loss Limit", f"{limit_pct:.1f}%")
    table.add_row("", "")
    table.add_row("Status", status)

    return Panel(table, title="[bold]ACCOUNT[/]", border_style="cyan", box=box.ROUNDED)


def build_positions_panel(session: dict, exchange: Exchange | None = None) -> Panel:
    positions = session.get("positions", {})

    table = Table(box=box.SIMPLE_HEAVY, expand=True)
    table.add_column("Symbol", style="bold")
    table.add_column("Side", justify="center")
    table.add_column("Entry", justify="right")
    table.add_column("Current", justify="right")
    table.add_column("Unrealized PnL", justify="right")
    table.add_column("Stop Loss", justify="right", style="red")
    table.add_column("Take Profit", justify="right", style="green")
    table.add_column("Trail Stop", justify="right", style="yellow")

    if not positions:
        table.add_row("[dim]No open positions[/]", "", "", "", "", "", "", "")
    else:
        for sym, pos in positions.items():
            side_color = "green" if pos["side"] == "buy" else "red"
            current = 0.0
            if exchange:
                try:
                    current = exchange.get_current_price(sym)
                except Exception:
                    pass

            if current > 0:
                if pos["side"] == "buy":
                    upnl = (current - pos["entry_price"]) * pos["amount"]
                else:
                    upnl = (pos["entry_price"] - current) * pos["amount"]
                upnl_color = "green" if upnl >= 0 else "red"
                upnl_str = f"[{upnl_color}]{upnl:+.2f} USDT[/]"
                current_str = f"{current:,.2f}"
            else:
                upnl_str = "[dim]—[/]"
                current_str = "[dim]—[/]"

            table.add_row(
                sym,
                f"[{side_color}]{pos['side'].upper()}[/]",
                f"{pos['entry_price']:,.2f}",
                current_str,
                upnl_str,
                f"{pos['stop_loss']:,.2f}",
                f"{pos['take_profit']:,.2f}",
                f"{pos['trailing_stop']:,.2f}",
            )

    return Panel(table, title=f"[bold]OPEN POSITIONS ({len(positions)}/{MAX_OPEN_POSITIONS})[/]",
                 border_style="yellow", box=box.ROUNDED)


def build_trades_panel(session: dict) -> Panel:
    trades = session.get("trades", [])
    today_str = str(date.today())
    today_trades = [t for t in trades if t.get("timestamp", "").startswith(today_str)]

    table = Table(box=box.SIMPLE, expand=True)
    table.add_column("#", style="dim", width=3)
    table.add_column("Time", width=8)
    table.add_column("Symbol", style="bold")
    table.add_column("Side", justify="center", width=5)
    table.add_column("Entry", justify="right")
    table.add_column("Exit", justify="right")
    table.add_column("Amount", justify="right")
    table.add_column("PnL", justify="right")
    table.add_column("PnL %", justify="right")
    table.add_column("Reason", width=12)

    if not today_trades:
        table.add_row("[dim]No trades today[/]", "", "", "", "", "", "", "", "", "")
    else:
        for i, t in enumerate(reversed(today_trades[-20:]), 1):  # Last 20, newest first
            pnl = t["pnl"]
            pnl_pct = t["pnl_pct"]
            color = "green" if pnl >= 0 else "red"
            result = "WIN" if pnl >= 0 else "LOSS"

            ts = t.get("timestamp", "")
            time_str = ts[11:19] if len(ts) > 19 else ts

            reason_colors = {
                "take_profit": "green",
                "stop_loss": "red",
                "trailing_stop": "yellow",
                "daily_limit": "cyan",
                "shutdown": "dim",
            }
            reason = t.get("exit_reason", "")
            r_color = reason_colors.get(reason, "white")

            table.add_row(
                str(i),
                time_str,
                t["symbol"],
                f"[{'green' if t['side'] == 'buy' else 'red'}]{t['side'].upper()}[/]",
                f"{t['entry_price']:,.2f}",
                f"{t['exit_price']:,.2f}",
                f"{t['amount']:.4f}",
                f"[{color}]{pnl:+.2f}[/]",
                f"[{color}]{pnl_pct:+.2%}[/]",
                f"[{r_color}]{reason}[/]",
            )

    return Panel(table, title=f"[bold]TODAY'S TRADES ({len(today_trades)})[/]",
                 border_style="magenta", box=box.ROUNDED)


def build_stats_panel(session: dict) -> Panel:
    trades = session.get("trades", [])
    today_str = str(date.today())
    today_trades = [t for t in trades if t.get("timestamp", "").startswith(today_str)]

    wins = [t for t in today_trades if t["pnl"] >= 0]
    losses = [t for t in today_trades if t["pnl"] < 0]
    total_count = len(today_trades)

    win_rate = len(wins) / total_count * 100 if total_count > 0 else 0
    total_pnl = sum(t["pnl"] for t in today_trades)
    avg_win = sum(t["pnl"] for t in wins) / len(wins) if wins else 0
    avg_loss = sum(t["pnl"] for t in losses) / len(losses) if losses else 0
    largest_win = max((t["pnl"] for t in wins), default=0)
    largest_loss = min((t["pnl"] for t in losses), default=0)
    profit_factor = abs(sum(t["pnl"] for t in wins) / sum(t["pnl"] for t in losses)) if losses and sum(t["pnl"] for t in losses) != 0 else float("inf")

    # Streak
    streak = 0
    streak_type = ""
    for t in reversed(today_trades):
        if not streak_type:
            streak_type = "W" if t["pnl"] >= 0 else "L"
            streak = 1
        elif (t["pnl"] >= 0 and streak_type == "W") or (t["pnl"] < 0 and streak_type == "L"):
            streak += 1
        else:
            break
    streak_color = "green" if streak_type == "W" else "red" if streak_type == "L" else "dim"

    # All-time stats
    all_wins = [t for t in trades if t["pnl"] >= 0]
    all_losses = [t for t in trades if t["pnl"] < 0]
    all_win_rate = len(all_wins) / len(trades) * 100 if trades else 0
    all_pnl = sum(t["pnl"] for t in trades)

    table = Table(box=None, show_header=False, padding=(0, 1))
    table.add_column("Label", style="dim", width=16)
    table.add_column("Today", justify="right", width=14)
    table.add_column("All-Time", justify="right", width=14)

    table.add_row("Trades", str(total_count), str(len(trades)))
    table.add_row("Wins / Losses",
                   f"[green]{len(wins)}[/] / [red]{len(losses)}[/]",
                   f"[green]{len(all_wins)}[/] / [red]{len(all_losses)}[/]")
    wr_color = "green" if win_rate >= 50 else "yellow" if win_rate >= 40 else "red"
    awr_color = "green" if all_win_rate >= 50 else "yellow" if all_win_rate >= 40 else "red"
    table.add_row("Win Rate",
                   f"[{wr_color}]{win_rate:.1f}%[/]",
                   f"[{awr_color}]{all_win_rate:.1f}%[/]")
    table.add_row("Total PnL",
                   f"[{'green' if total_pnl >= 0 else 'red'}]{total_pnl:+.2f}[/]",
                   f"[{'green' if all_pnl >= 0 else 'red'}]{all_pnl:+.2f}[/]")
    table.add_row("Avg Win", f"[green]{avg_win:+.2f}[/]", "")
    table.add_row("Avg Loss", f"[red]{avg_loss:+.2f}[/]", "")
    table.add_row("Largest Win", f"[green]{largest_win:+.2f}[/]", "")
    table.add_row("Largest Loss", f"[red]{largest_loss:+.2f}[/]", "")
    table.add_row("Profit Factor", f"{profit_factor:.2f}" if profit_factor != float("inf") else "∞", "")
    table.add_row("Current Streak",
                   f"[{streak_color}]{streak} {streak_type}[/]" if streak_type else "[dim]—[/]", "")

    return Panel(table, title="[bold]STATISTICS[/]", border_style="green", box=box.ROUNDED)


def build_signals_panel(exchange: Exchange) -> Panel:
    """Scan current signals for all symbols."""
    table = Table(box=box.SIMPLE, expand=True)
    table.add_column("Symbol", style="bold")
    table.add_column("Price", justify="right")
    table.add_column("Signal", justify="center")
    table.add_column("Score", justify="right")
    table.add_column("RSI", justify="right")
    table.add_column("MACD", justify="center")
    table.add_column("EMA", justify="center")
    table.add_column("BB %", justify="right")
    table.add_column("ADX", justify="right")
    table.add_column("Vol Ratio", justify="right")

    for symbol in SYMBOLS:
        try:
            df = exchange.fetch_ohlcv(symbol, PRIMARY_TIMEFRAME, CANDLE_LIMIT)
            if df.empty:
                table.add_row(symbol, "[dim]—[/]", "[dim]—[/]", "", "", "", "", "", "", "")
                continue

            df = compute_all(df)
            if df.empty:
                table.add_row(symbol, "[dim]—[/]", "[dim]—[/]", "", "", "", "", "", "", "")
                continue

            # HTF
            df_htf = exchange.fetch_ohlcv(symbol, HIGHER_TIMEFRAME, CANDLE_LIMIT)
            htf_trend = 0.0
            if not df_htf.empty:
                df_htf = compute_all(df_htf)
                if not df_htf.empty:
                    htf_trend = get_htf_trend(df_htf)

            signal, score, _ = compute_signal(df, htf_trend)
            row = df.iloc[-1]

            sig_colors = {Signal.BUY: "bold green", Signal.SELL: "bold red", Signal.HOLD: "dim"}
            score_color = "green" if score > 0 else "red" if score < 0 else "dim"

            rsi_val = row["rsi"]
            rsi_color = "red" if rsi_val >= 70 else "green" if rsi_val <= 30 else "white"

            macd_up = row["macd_hist"] > 0
            ema_bull = row["ema_fast"] > row["ema_slow"]

            bb_pct = row["bb_pct"]
            bb_color = "green" if bb_pct < 0.2 else "red" if bb_pct > 0.8 else "white"

            adx_val = row["adx"]
            adx_color = "green" if adx_val >= 25 else "dim"

            vol_r = row["vol_ratio"]
            vol_color = "green" if vol_r > 1.5 else "red" if vol_r < 0.5 else "white"

            table.add_row(
                symbol,
                f"{row['close']:,.2f}",
                f"[{sig_colors[signal]}]{signal}[/]",
                f"[{score_color}]{score:+.4f}[/]",
                f"[{rsi_color}]{rsi_val:.1f}[/]",
                f"[green]▲[/]" if macd_up else f"[red]▼[/]",
                f"[green]▲[/]" if ema_bull else f"[red]▼[/]",
                f"[{bb_color}]{bb_pct:.2f}[/]",
                f"[{adx_color}]{adx_val:.1f}[/]",
                f"[{vol_color}]{vol_r:.2f}[/]",
            )
        except Exception as e:
            table.add_row(symbol, f"[red]Error[/]", "", "", "", "", "", "", "", "")

    return Panel(table, title="[bold]LIVE SIGNALS[/]", border_style="blue", box=box.ROUNDED)


def build_config_panel() -> Panel:
    table = Table(box=None, show_header=False, padding=(0, 1))
    table.add_column("", style="dim", width=16)
    table.add_column("")
    table.add_row("Symbols", ", ".join(SYMBOLS))
    table.add_row("Timeframe", f"{PRIMARY_TIMEFRAME} (HTF: {HIGHER_TIMEFRAME})")
    table.add_row("Scan Interval", f"{SCAN_INTERVAL_SECONDS}s")
    table.add_row("Risk per Trade", f"{RISK_PER_TRADE:.0%}")
    table.add_row("Max Positions", str(MAX_OPEN_POSITIONS))
    table.add_row("Daily Target", f"+{DAILY_PROFIT_TARGET:.1%}")
    table.add_row("Daily Limit", f"{DAILY_LOSS_LIMIT:.1%}")
    return Panel(table, title="[bold]CONFIG[/]", border_style="dim", box=box.ROUNDED)


# ─────────────────────────────────────────────────────────
# Main Dashboard
# ─────────────────────────────────────────────────────────

def render_dashboard(exchange: Exchange, session: dict) -> Table:
    """Build the full dashboard layout as a grid."""
    grid = Table.grid(expand=True)
    grid.add_row(build_header())

    # Top row: Account + Stats side by side
    top_row = Table.grid(expand=True)
    top_row.add_column(ratio=1)
    top_row.add_column(ratio=1)
    top_row.add_row(
        build_account_panel(session),
        build_stats_panel(session),
    )
    grid.add_row(top_row)

    # Positions
    grid.add_row(build_positions_panel(session, exchange))

    # Signals
    grid.add_row(build_signals_panel(exchange))

    # Trades
    grid.add_row(build_trades_panel(session))

    # Config
    grid.add_row(build_config_panel())

    return grid


def run_dashboard():
    """Run the dashboard in live-updating mode."""
    console.clear()
    console.print("[bold cyan]Loading dashboard...[/]")

    exchange = Exchange(use_testnet=USE_TESTNET)

    try:
        with Live(console=console, refresh_per_second=0.2, screen=True) as live:
            while True:
                session = load_session()
                dashboard = render_dashboard(exchange, session)
                live.update(dashboard)
                time.sleep(5)  # Refresh every 5 seconds
    except KeyboardInterrupt:
        console.print("\n[dim]Dashboard closed.[/]")


def print_summary():
    """Print a one-time summary (non-live mode)."""
    exchange = Exchange(use_testnet=USE_TESTNET)
    session = load_session()
    dashboard = render_dashboard(exchange, session)
    console.print(dashboard)
