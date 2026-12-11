"""Pure scoring / normalisation logic for Preflight.

No network access in this module: every function takes plain dicts, so the
verdict logic is unit-testable with fixtures and a judge can audit exactly
how a GO / CAUTION / NO-GO verdict was reached.

Evidence labels follow the project's quality discipline:
  READ     - a value read verbatim from a named CoinGecko/GeckoTerminal endpoint
  EXECUTED - a value obtained by executing a Solana JSON-RPC read
  ASSUMED  - a derived estimate (e.g. slippage) with its formula stated
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timezone

BASE58_RE = re.compile(r"^[1-9A-HJ-NP-Za-km-z]{32,44}$")


def validate_mint(mint: str) -> str:
    mint = (mint or "").strip()
    if not BASE58_RE.match(mint):
        raise ValueError(
            "Invalid Solana mint address: expected 32-44 base58 characters."
        )
    return mint


def _f(value):
    """Best-effort float conversion; None stays None (never invented)."""
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _attrs(payload):
    if not isinstance(payload, dict):
        return {}
    data = payload.get("data") or {}
    if isinstance(data, dict):
        return data.get("attributes") or {}
    return {}


def _tri_state(value):
    """CoinGecko token/info uses 'yes'/'no'/'unknown' strings (verified live
    2026-12-12 on USDC: is_honeypot='unknown', mint_authority='yes').
    A truthy 'unknown' must never be read as True."""
    if value is True or (isinstance(value, str) and value.lower() in ("yes", "true")):
        return True
    if value is False or (isinstance(value, str) and value.lower() in ("no", "false")):
        return False
    return None


def _authority_present(value):
    """'yes' -> True, 'no'/null -> False, an address string -> True."""
    if value is None:
        return False
    if isinstance(value, str):
        low = value.lower()
        if low in ("yes", "true"):
            return True
        if low in ("no", "false", "unknown", ""):
            return False
        return True  # looks like an address
    return bool(value)


def normalise_top_holders(payload):
    """Normalise CoinGecko top_holders payload (Analyst+ / pro mode).

    Verified shape 2026-12-12 via the Pro API: data.attributes holds
    last_updated_at and holders[] with rank, address, label (may be null),
    amount / percentage / value as strings. Returns None when the payload
    carries no usable holder rows (empty, malformed, or a failure body) —
    callers then fall back honestly instead of inventing a share.
    """
    attrs = _attrs(payload)
    rows = attrs.get("holders")
    if not isinstance(rows, list) or not rows:
        return None
    holders = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        pct = _f(row.get("percentage"))
        if pct is None:
            continue
        holders.append({
            "rank": row.get("rank"),
            "address": row.get("address"),
            "label": row.get("label"),  # may legitimately be None
            "amount": _f(row.get("amount")),
            "percentage": pct,
            "value_usd": _f(row.get("value")),
        })
    if not holders:
        return None
    # Trust rank when present; otherwise order by share descending.
    if all(isinstance(h["rank"], int) for h in holders):
        holders.sort(key=lambda h: h["rank"])
    else:
        holders.sort(key=lambda h: h["percentage"], reverse=True)
    return {
        "holders": holders,
        "top1_pct": holders[0]["percentage"],
        "top10_pct": sum(h["percentage"] for h in holders[:10]),
        "rows_returned": len(holders),
        "last_updated_at": attrs.get("last_updated_at"),
    }


def normalise_token(token_payload, info_payload=None, top_holders_payload=None):
    """Normalise CoinGecko Onchain / GeckoTerminal JSON:API payloads.

    Both APIs return the same JSON:API shape; field names below were taken
    from that documented shape and every lookup is defensive: a missing
    field becomes None and later surfaces as an 'unknown' check, never as
    a fabricated number.
    """
    a = _attrs(token_payload)
    info = _attrs(info_payload) if info_payload else {}

    pools = []
    included = (token_payload or {}).get("included") or []
    for item in included:
        if not isinstance(item, dict) or item.get("type") != "pool":
            continue
        p = item.get("attributes") or {}
        tx24 = ((p.get("transactions") or {}).get("h24") or {})
        vol24 = ((p.get("volume_usd") or {}).get("h24"))
        rel = item.get("relationships") or {}
        base_id = ((rel.get("base_token") or {}).get("data") or {}).get("id", "")
        quote_id = ((rel.get("quote_token") or {}).get("data") or {}).get("id", "")
        pools.append({
            "address": p.get("address"),
            "base_token_id": base_id,
            "quote_token_id": quote_id,
            "name": p.get("name"),
            "reserve_usd": _f(p.get("reserve_in_usd")),
            "volume_24h_usd": _f(vol24),
            "created_at": p.get("pool_created_at"),
            "buys_24h": tx24.get("buys"),
            "sells_24h": tx24.get("sells"),
            "buyers_24h": tx24.get("buyers"),
            "sellers_24h": tx24.get("sellers"),
            "price_change_24h_pct": _f(
                ((p.get("price_change_percentage") or {}).get("h24"))),
        })
    pools.sort(key=lambda x: x["reserve_usd"] or 0, reverse=True)

    holders = info.get("holders") or {}
    dist = holders.get("distribution_percentage") or {}
    vol = a.get("volume_usd") or {}

    return {
        "name": a.get("name") or info.get("name"),
        "symbol": a.get("symbol") or info.get("symbol"),
        "price_usd": _f(a.get("price_usd")),
        "fdv_usd": _f(a.get("fdv_usd")),
        "market_cap_usd": _f(a.get("market_cap_usd")),
        "total_reserve_usd": _f(a.get("total_reserve_in_usd")),
        "volume_24h_usd": _f(vol.get("h24")) if isinstance(vol, dict) else _f(vol),
        "decimals": a.get("decimals"),
        "total_supply": _f(a.get("total_supply") or a.get("normalized_total_supply")),
        "pools": pools,
        # token/info fields (may be absent on some plans / tokens)
        "gt_score": _f(info.get("gt_score")),
        "mint_authority": info.get("mint_authority"),
        "freeze_authority": info.get("freeze_authority"),
        "mint_authority_present": _authority_present(info.get("mint_authority")),
        "freeze_authority_present": _authority_present(info.get("freeze_authority")),
        # Presence flags: an explicit null ("revoked") is a claim that can
        # mismatch the chain; a missing field is no claim at all.
        "mint_authority_reported": "mint_authority" in info,
        "freeze_authority_reported": "freeze_authority" in info,
        "is_honeypot": _tri_state(info.get("is_honeypot")),
        "holder_count": holders.get("count"),
        "top10_holder_pct": _f(dist.get("top_10")),
        # Precise holder rows (pro/Analyst+ only); None when unavailable.
        "top_holders": normalise_top_holders(top_holders_payload)
                       if top_holders_payload else None,
    }


def estimate_price_impact_pct(trade_usd, pool_reserve_usd):
    """Rough constant-product price-impact estimate, in percent.

    ASSUMED, not an AMM simulation: one side of the pool is approximated as
    half of total reserve, and impact ~= trade / (one_side + trade).
    Concentrated-liquidity pools will differ; the UI/README say so.
    """
    if not trade_usd or not pool_reserve_usd or pool_reserve_usd <= 0:
        return None
    one_side = pool_reserve_usd / 2.0
    return 100.0 * trade_usd / (one_side + trade_usd)


def pool_age_hours(created_at, now=None):
    if not created_at:
        return None
    try:
        dt = datetime.fromisoformat(str(created_at).replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    now = now or datetime.now(timezone.utc)
    return max(0.0, (now - dt).total_seconds() / 3600.0)


@dataclass
class Check:
    id: str
    label: str
    status: str            # pass | warn | fail | unknown
    value: str
    evidence: str
    source: str            # e.g. "READ CoinGecko /onchain/.../tokens/{mint}?include=top_pools"


@dataclass
class Report:
    mint: str
    trade_usd: float
    verdict: str           # GO | CAUTION | NO-GO
    score: int
    checks: list = field(default_factory=list)
    token: dict = field(default_factory=dict)
    onchain: dict = field(default_factory=dict)
    demo: bool = False
    generated_at: str = ""

    def to_dict(self):
        return {
            "mint": self.mint, "trade_usd": self.trade_usd,
            "verdict": self.verdict, "score": self.score,
            "demo": self.demo, "generated_at": self.generated_at,
            "token": self.token, "onchain": self.onchain,
            "checks": [vars(c) for c in self.checks],
            "attribution": "Data by CoinGecko",
            "disclaimer": "Pre-trade risk checks only. Not financial advice. "
                          "Slippage is a rough estimate, not an AMM simulation.",
        }


def _fmt_usd(v):
    return "unknown" if v is None else f"${v:,.2f}"


def evaluate(mint, trade_usd, token, onchain, sources, demo=False, now=None):
    """Build checks + verdict from normalised token data and RPC reads.

    `sources` maps 'token'/'info'/'rpc' to human-readable source labels so
    every number in the report names the endpoint it came from.
    """
    checks = []
    pools = token.get("pools") or []
    if demo:
        base_pools = pools  # fixture pools belong to the fixture token
    else:
        base_pools = [p for p in pools
                      if str(p.get("base_token_id", "")).endswith(mint)] or \
                     [p for p in pools if not p.get("base_token_id")]
    top = base_pools[0] if base_pools else {}
    quote_only = bool(pools) and not top
    top_reserve = top.get("reserve_usd")
    total_reserve = token.get("total_reserve_usd")
    src_token = sources.get("token", "READ CoinGecko onchain token endpoint")
    src_info = sources.get("info", "READ CoinGecko onchain token/info endpoint")
    src_top_holders = sources.get(
        "top_holders",
        "READ CoinGecko GET /onchain/networks/solana/tokens/{mint}/top_holders")
    src_rpc = sources.get("rpc", "EXECUTED Solana JSON-RPC")

    # 1. Liquidity vs planned trade size -> estimated price impact.
    # Effective one-side reserve: half the representative pool, capped at
    # the total token reserve CoinGecko reports (pool reserve_in_usd can be
    # inflated by a fake-priced counterparty token).
    one_side_candidates = []
    if top_reserve:
        one_side_candidates.append(top_reserve / 2.0)
    if token.get("total_reserve_usd"):
        one_side_candidates.append(token["total_reserve_usd"])
    effective_one_side = min(one_side_candidates) if one_side_candidates else None
    impact = (100.0 * trade_usd / (effective_one_side + trade_usd)
              if effective_one_side else None)
    if impact is None:
        checks.append(Check("price_impact", "Estimated price impact vs trade size",
                            "unknown", "unknown",
                            "No reserve figure was returned, so impact cannot be estimated.",
                            src_token))
    else:
        status = "pass" if impact <= 1 else "warn" if impact <= 5 else "fail"
        checks.append(Check(
            "price_impact", "Estimated price impact vs trade size", status,
            f"~{impact:.2f}% for a {_fmt_usd(trade_usd)} trade",
            f"Effective one-side reserve {_fmt_usd(effective_one_side)} "
            f"(representative pool reserve {_fmt_usd(top_reserve)}, total token reserve "
            f"{_fmt_usd(token.get('total_reserve_usd'))}); "
            f"impact ~= trade/(one_side+trade). Rough estimate only.",
            "ASSUMED from " + src_token))

    # 2. Absolute liquidity depth
    liq = total_reserve if total_reserve is not None else top_reserve
    if liq is None:
        checks.append(Check("liquidity", "Total liquidity depth", "unknown",
                            "unknown", "No reserve figure was returned.", src_token))
    else:
        status = "pass" if liq >= 50_000 else "warn" if liq >= 10_000 else "fail"
        checks.append(Check("liquidity", "Total liquidity depth", status,
                            _fmt_usd(liq),
                            "Thin liquidity means exits move the price against you.",
                            src_token))

    # 3. Liquidity concentration in the top pool
    base_reserve_sum = sum(p["reserve_usd"] or 0 for p in base_pools)
    if top_reserve is not None and base_reserve_sum and len(base_pools) >= 2:
        share = 100.0 * top_reserve / base_reserve_sum
        status = "pass" if share <= 80 else "warn"
        checks.append(Check("pool_concentration", "Liquidity concentration (top pool share)",
                            status, f"{share:.1f}% in top pool",
                            "Share among the returned top pools where this token is the "
                            "base token. If the dominant pool is pulled, there is no "
                            "fallback venue.", src_token))
    else:
        checks.append(Check("pool_concentration", "Liquidity concentration (top pool share)",
                            "unknown", "unknown",
                            "Fewer than two pools with this token as base token were "
                            "returned, so concentration cannot be measured honestly."
                            + (" Returned top pools quote this token against other "
                               "base tokens." if quote_only else ""), src_token))

    # 4. Pool age
    age_h = pool_age_hours(top.get("created_at"), now=now)
    if age_h is None:
        checks.append(Check("pool_age", "Top pool age", "unknown", "unknown",
                            "No pool with this token as base token was returned."
                            if quote_only else
                            "Pool creation time was not returned.", src_token))
    else:
        status = "pass" if age_h >= 24 * 7 else "warn" if age_h >= 1 else "fail"
        checks.append(Check("pool_age", "Top pool age", status,
                            f"{age_h / 24:.1f} days" if age_h >= 24 else f"{age_h:.1f} hours",
                            "Brand-new pools are where rug pulls and fake volume concentrate.",
                            src_token))

    # 5. Honeypot flag
    honeypot = token.get("is_honeypot")
    if honeypot is None:
        checks.append(Check("honeypot", "Honeypot flag", "unknown", "unknown",
                            "token/info reports the honeypot flag as unknown for this mint.",
                            src_info))
    else:
        checks.append(Check("honeypot", "Honeypot flag",
                            "fail" if honeypot else "pass",
                            "flagged" if honeypot else "not flagged",
                            "A honeypot lets you buy but blocks or taxes selling.",
                            src_info))

    # 6. GT Score
    gt = token.get("gt_score")
    if gt is None:
        checks.append(Check("gt_score", "GT Score", "unknown", "unknown",
                            "token/info did not return a GT Score for this mint.", src_info))
    else:
        status = "pass" if gt >= 70 else "warn" if gt >= 40 else "fail"
        checks.append(Check("gt_score", "GT Score", status, f"{gt:.0f}/100",
                            "CoinGecko's composite token trust score.", src_info))

    # 7. Holder concentration — ONE check, best available source, never
    # double-scored: precise top_holders rows in pro (Analyst+) mode replace
    # the coarser token/info distribution; without them the info figure is
    # used and the reason top_holders is unavailable is stated; unknown only
    # when neither source returned data.
    precise = token.get("top_holders") or {}
    top10_precise = precise.get("top10_pct")
    top1_precise = precise.get("top1_pct")
    unavailable = token.get("top_holders_unavailable_reason")
    if top10_precise is not None and top1_precise is not None:
        if top10_precise > 80 or top1_precise > 50:
            status = "fail"
        elif top10_precise > 50 or top1_precise > 20:
            status = "warn"
        else:
            status = "pass"
        top_holder = (precise.get("holders") or [{}])[0]
        who = top_holder.get("label") or (
            (top_holder.get("address") or "")[:4] + "…"
            + (top_holder.get("address") or "")[-4:]
            if top_holder.get("address") else "unlabelled")
        updated = precise.get("last_updated_at")
        checks.append(Check(
            "holder_concentration", "Holder concentration (top-1 / top-10)",
            status,
            f"top-1 {top1_precise:.2f}% · top-10 {top10_precise:.2f}%",
            f"Summed from the {precise.get('rows_returned')} holder rows "
            f"returned; largest holder: {who}."
            + (f" Data last updated {updated}." if updated else "")
            + " A few wallets can dump on the pool at any time.",
            src_top_holders))
    elif token.get("top10_holder_pct") is not None:
        top10 = token["top10_holder_pct"]
        status = "pass" if top10 <= 50 else "warn" if top10 <= 80 else "fail"
        checks.append(Check(
            "holder_concentration", "Top-10 holder concentration",
            status, f"{top10:.1f}% held by top 10",
            "Coarser token/info distribution figure."
            + (f" Precise top_holders unavailable: {unavailable}."
               if unavailable else "")
            + " A few wallets can dump on the pool at any time.", src_info))
    else:
        checks.append(Check(
            "holder_concentration", "Holder concentration (top-1 / top-10)",
            "unknown", "unknown",
            "No holder distribution was returned."
            + (f" Precise top_holders unavailable: {unavailable}."
               if unavailable else ""),
            src_top_holders if unavailable else src_info))

    # 8. 24h buy/sell anomaly on the top pool
    buys, sells = top.get("buys_24h"), top.get("sells_24h")
    if buys is None or sells is None or (buys + sells) == 0:
        checks.append(Check("flow_anomaly", "24h buy/sell flow (top pool)", "unknown",
                            "unknown",
                            "No pool with this token as base token was returned."
                            if quote_only else
                            "Transaction counts were not returned.", src_token))
    else:
        ratio = sells / max(buys, 1)
        status = "warn" if ratio >= 3 or ratio <= 1 / 3 else "pass"
        checks.append(Check("flow_anomaly", "24h buy/sell flow (top pool)", status,
                            f"{buys} buys / {sells} sells",
                            "Extreme one-sided flow can mean exit pressure or wash activity.",
                            src_token))

    # 9. Volume churn vs liquidity
    vol = token.get("volume_24h_usd")
    if vol is None or not liq:
        checks.append(Check("volume_churn", "24h volume vs liquidity", "unknown",
                            "unknown", "Volume or liquidity was not returned.", src_token))
    else:
        churn = vol / liq
        status = "warn" if churn > 5 else "pass"
        checks.append(Check("volume_churn", "24h volume vs liquidity", status,
                            f"{churn:.2f}x liquidity in 24h",
                            "Volume many times the liquidity often indicates wash trading.",
                            src_token))

    # 10. Mint / freeze authority: CoinGecko claim cross-checked on-chain.
    cg_mint, cg_freeze = token.get("mint_authority"), token.get("freeze_authority")
    rpc_mint = onchain.get("mint_authority") if onchain else None
    rpc_freeze = onchain.get("freeze_authority") if onchain else None
    rpc_ok = bool(onchain) and onchain.get("rpc_ok")

    if not rpc_ok:
        checks.append(Check("authority_crosscheck", "Mint/freeze authority (on-chain cross-check)",
                            "unknown", "RPC read unavailable",
                            "Could not verify authorities directly on Solana; "
                            "CoinGecko values are shown unverified in the token panel.",
                            src_rpc))
    else:
        mismatches = []
        # Compare whenever CoinGecko reported the field at all: an explicit
        # null claims "revoked", so null-vs-live on chain is a real mismatch.
        # token/info reports 'yes'/'no', not addresses (verified live), so
        # compare presence; compare the address too if one was reported.
        if token.get("mint_authority_reported") and \
                bool(token.get("mint_authority_present")) != bool(rpc_mint):
            mismatches.append("mint authority")
        if token.get("freeze_authority_reported") and \
                bool(token.get("freeze_authority_present")) != bool(rpc_freeze):
            mismatches.append("freeze authority")
        if isinstance(cg_mint, str) and len(cg_mint) >= 32 and cg_mint != rpc_mint:
            mismatches.append("mint authority address")
        if isinstance(cg_freeze, str) and len(cg_freeze) >= 32 and cg_freeze != rpc_freeze:
            mismatches.append("freeze authority address")
        if mismatches:
            checks.append(Check("authority_crosscheck", "Mint/freeze authority (on-chain cross-check)",
                                "fail", "MISMATCH: " + ", ".join(mismatches),
                                "CoinGecko data disagrees with the live mint account. "
                                "Trust the chain, not the aggregator.",
                                src_rpc + " vs " + src_info))
        elif rpc_mint or rpc_freeze:
            present = [n for n, v in (("mint", rpc_mint), ("freeze", rpc_freeze)) if v]
            checks.append(Check("authority_crosscheck", "Mint/freeze authority (on-chain cross-check)",
                                "warn", "authority still live: " + ", ".join(present),
                                "A live mint authority can inflate supply; a live freeze "
                                "authority can freeze your token account. Some legitimate "
                                "tokens (e.g. regulated stablecoins) keep these by design.",
                                src_rpc))
        else:
            checks.append(Check("authority_crosscheck", "Mint/freeze authority (on-chain cross-check)",
                                "pass", "both revoked",
                                "Neither mint nor freeze authority exists on the mint account.",
                                src_rpc))

    # 11. Largest-accounts concentration, read directly on-chain.
    # Honest caveat: pool vaults are usually among the largest accounts, so
    # this overstates human concentration. It is a warning signal, not proof.
    largest_pct = onchain.get("largest_accounts_pct") if onchain else None
    if not rpc_ok or largest_pct is None:
        checks.append(Check("largest_accounts", "Largest token accounts share (on-chain)",
                            "unknown", "unknown",
                            "getTokenLargestAccounts was unavailable.", src_rpc))
    else:
        status = "warn" if largest_pct > 90 else "pass"
        checks.append(Check("largest_accounts", "Largest token accounts share (on-chain)",
                            status, f"{largest_pct:.1f}% in largest accounts",
                            "Includes pool vaults, so this overstates holder concentration; "
                            "compare with the CoinGecko top-10 figure above.", src_rpc))

    # Verdict + score
    statuses = [c.status for c in checks]
    if "fail" in statuses:
        verdict = "NO-GO"
    elif "warn" in statuses or "unknown" in statuses:
        verdict = "CAUTION"
    else:
        verdict = "GO"
    score = 100
    for s in statuses:
        score -= {"fail": 30, "warn": 10, "unknown": 5, "pass": 0}[s]
    score = max(0, score)

    return Report(
        mint=mint, trade_usd=trade_usd, verdict=verdict, score=score,
        checks=checks, token=token, onchain=onchain or {}, demo=demo,
        generated_at=datetime.now(timezone.utc).isoformat(),
    )
