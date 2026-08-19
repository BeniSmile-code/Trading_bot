"""
Dashboard Viewer — Entry Point
Run this to see the live trading dashboard.

Usage:
    python dashboard.py          # Live auto-refreshing dashboard
    python dashboard.py --once   # Print summary once and exit
"""
import sys
from core.dashboard import run_dashboard, print_summary


def main():
    if "--once" in sys.argv:
        print_summary()
    else:
        run_dashboard()


if __name__ == "__main__":
    main()
