"""Agent orchestration: fetch -> cross-check -> verdict, plus watchlist mode.

Watchlist mode is what makes this an agent rather than a dashboard: it
re-checks saved mints on an interval and prints an alert when a verdict
changes or liquidity drops past a threshold.
"""
from __future__ import annotations

import json
import os
import time

from .clients import CoinGeckoClient, PreflightError, SolanaRPC, load_dotenv
from .core import evaluate, normalise_token, validate_mint

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEMO_FIXTURE = os.path.join(ROOT, "fixtures", "demo_token.json")
WATCHLIST_FILE = os.path.join(ROOT, "watchlist.json")


def run_preflight(mint, trade_usd, demo=False):
    """Return a Report. Raises PreflightError/ValueError on hard failure.

    A failed token/info call (e.g. plan limits) degrades to 'unknown'
    checks with the error recorded; a failed token call is fatal because
    there would be nothing honest left to report.
    """
    mint = validate_mint(mint)
    trade_usd = float(trade_usd)
    if trade_usd <= 0:
        raise ValueError("Trade size must be a positive USD amount.")

    if demo:
        with open(DEMO_FIXTURE, encoding="utf-8") as fh:
            fixture = json.load(fh)
        token = normalise_token(fixture["token"], fixture.get("info"))
        token["top_holders_unavailable_reason"] = (
            "DEMO DATA fixture has no top_holders rows")
        sources = {"token": "DEMO DATA fixture (not live)",
                   "info": "DEMO DATA fixture (not live)",
                   "rpc": "DEMO DATA fixture (not live)"}
        return evaluate(mint, trade_usd, token, fixture.get("onchain") or {},
                        sources, demo=True)

    load_dotenv(os.path.join(ROOT, ".env"))
    cg = CoinGeckoClient()
    token_payload, src_token = cg.token_with_pools(mint)
    info_payload, src_info = None, "READ CoinGecko token/info (not fetched)"
    info_error = None
    try:
        info_payload, src_info = cg.token_info(mint)
    except PreflightError as e:
        info_error = str(e)
        src_info = f"token/info unavailable: {info_error}"

    # Precise holder rows only in pro (Analyst+) mode. Any failure is
    # recorded as the reason and the holder check falls back to the
    # token/info distribution — or unknown if that is missing too.
    top_holders_payload, src_top_holders = None, None
    top_holders_reason = None
    if cg.mode == "pro":
        try:
            top_holders_payload, src_top_holders = cg.top_holders(mint)
        except PreflightError as e:
            top_holders_reason = str(e)
    else:
        top_holders_reason = (
            "endpoint requires Analyst+ (pro mode); "
            f"current mode is {cg.mode}")

    token = normalise_token(token_payload, info_payload, top_holders_payload)
    token["data_mode"] = cg.mode
    if info_error:
        token["info_error"] = info_error
    if token.get("top_holders") is None:
        token["top_holders_unavailable_reason"] = (
            top_holders_reason or "endpoint returned no usable holder rows")

    onchain = SolanaRPC().read_mint(mint)
    sources = {"token": src_token, "info": src_info,
               "rpc": onchain.get("source", "EXECUTED Solana JSON-RPC")}
    if src_top_holders:
        sources["top_holders"] = src_top_holders
    return evaluate(mint, trade_usd, token, onchain, sources, demo=False)


# ---------------- watchlist ----------------

def load_watchlist(path=WATCHLIST_FILE):
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (FileNotFoundError, json.JSONDecodeError):
        return []


def save_watchlist(items, path=WATCHLIST_FILE):
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(items, fh, indent=2)


def watchlist_add(mint, trade_usd, path=WATCHLIST_FILE):
    mint = validate_mint(mint)
    items = [i for i in load_watchlist(path) if i.get("mint") != mint]
    items.append({"mint": mint, "trade_usd": float(trade_usd)})
    save_watchlist(items, path)
    return items


def _emit(line):
    print(line, flush=True)  # alerts must not sit in a pipe buffer


def watch_once(items, previous, liquidity_drop_pct=20.0, demo=False, emit=_emit):
    """One watch cycle. `previous` maps mint -> {verdict, liquidity}.

    Returns the new state dict. Alerts are emitted (printed) when a verdict
    changes or liquidity drops >= liquidity_drop_pct vs the previous cycle.
    """
    state = {}
    for item in items:
        mint, trade = item["mint"], item.get("trade_usd", 1000)
        try:
            report = run_preflight(mint, trade, demo=demo)
        except (PreflightError, ValueError) as e:
            emit(f"[watch] {mint}: check failed honestly, no verdict: {e}")
            if mint in previous:
                state[mint] = previous[mint]
            continue
        liq = report.token.get("total_reserve_usd")
        prev = previous.get(mint)
        emit(f"[watch] {mint} verdict={report.verdict} score={report.score} "
             f"liquidity={liq if liq is None else round(liq, 2)}")
        if prev:
            if prev.get("verdict") != report.verdict:
                emit(f"[ALERT] {mint} verdict changed {prev.get('verdict')} -> {report.verdict}")
            prev_liq = prev.get("liquidity")
            if prev_liq and liq is not None and liq < prev_liq * (1 - liquidity_drop_pct / 100.0):
                drop = 100.0 * (prev_liq - liq) / prev_liq
                emit(f"[ALERT] {mint} liquidity dropped {drop:.1f}% "
                     f"({prev_liq:,.0f} -> {liq:,.0f} USD)")
        state[mint] = {"verdict": report.verdict, "liquidity": liq}
    return state


def watch_loop(interval_seconds=300, liquidity_drop_pct=20.0, demo=False,
               path=WATCHLIST_FILE, emit=_emit):
    items = load_watchlist(path)
    if not items:
        raise ValueError("Watchlist is empty. Add a mint first: "
                         "python3 -m preflight watch-add <mint> --trade-usd 1000")
    emit(f"[watch] {len(items)} mint(s), every {interval_seconds}s. Ctrl-C to stop.")
    state = {}
    try:
        while True:
            state = watch_once(items, state, liquidity_drop_pct, demo=demo, emit=emit)
            time.sleep(interval_seconds)
    except KeyboardInterrupt:
        emit("[watch] stopped.")
