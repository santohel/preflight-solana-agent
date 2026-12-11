"""CLI: python3 -m preflight {check|serve|watch-add|watch-list|watch}"""
from __future__ import annotations

import argparse
import json
import sys

from .agent import load_watchlist, run_preflight, watch_loop, watchlist_add
from .clients import PreflightError
from .server import serve


def print_report(report):
    t = report.token
    print(f"\n{'DEMO DATA — ' if report.demo else ''}Preflight verdict: "
          f"{report.verdict}  (score {report.score}/100)")
    print(f"Mint: {report.mint}  Trade: ${report.trade_usd:,.2f}  "
          f"Token: {t.get('symbol') or '?'} {t.get('name') or ''}  "
          f"Price: {t.get('price_usd')}")
    for c in report.checks:
        print(f"  [{c.status.upper():7}] {c.label}: {c.value}")
        print(f"            {c.evidence}")
        print(f"            source: {c.source}")
    print("\nData by CoinGecko. Not financial advice; slippage is a rough estimate.")


def main(argv=None):
    p = argparse.ArgumentParser(prog="preflight",
                                description="Solana pre-trade safety agent")
    sub = p.add_subparsers(dest="cmd", required=True)

    c = sub.add_parser("check", help="run one preflight check")
    c.add_argument("mint")
    c.add_argument("--trade-usd", type=float, default=1000)
    c.add_argument("--demo", action="store_true", help="offline DEMO DATA fixture")
    c.add_argument("--json", action="store_true")

    s = sub.add_parser("serve", help="start the web UI")
    s.add_argument("--host", default="127.0.0.1")
    s.add_argument("--port", type=int, default=8000)

    wa = sub.add_parser("watch-add", help="add a mint to the watchlist")
    wa.add_argument("mint")
    wa.add_argument("--trade-usd", type=float, default=1000)

    sub.add_parser("watch-list", help="show the watchlist")

    w = sub.add_parser("watch", help="re-check watchlist on an interval, alert on change")
    w.add_argument("--interval", type=int, default=300, help="seconds between cycles")
    w.add_argument("--liquidity-drop-pct", type=float, default=20.0)
    w.add_argument("--demo", action="store_true")

    args = p.parse_args(argv)
    try:
        if args.cmd == "check":
            report = run_preflight(args.mint, args.trade_usd, demo=args.demo)
            print(json.dumps(report.to_dict(), indent=2) if args.json
                  else "", end="")
            if not args.json:
                print_report(report)
        elif args.cmd == "serve":
            serve(args.host, args.port)
        elif args.cmd == "watch-add":
            items = watchlist_add(args.mint, args.trade_usd)
            print(f"Watchlist now has {len(items)} mint(s).")
        elif args.cmd == "watch-list":
            print(json.dumps(load_watchlist(), indent=2))
        elif args.cmd == "watch":
            watch_loop(args.interval, args.liquidity_drop_pct, demo=args.demo)
    except (ValueError, PreflightError) as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
