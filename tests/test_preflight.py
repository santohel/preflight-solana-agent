"""Unit tests for verdict logic + normalisation. Run: python3 -m unittest discover -s tests -v"""
import copy
import json
import os
import sys
import unittest
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from preflight.agent import run_preflight, watch_once  # noqa: E402
from preflight.clients import CoinGeckoClient, PreflightError  # noqa: E402
from preflight.core import (  # noqa: E402
    estimate_price_impact_pct, evaluate, normalise_token,
    normalise_top_holders, validate_mint,
)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
with open(os.path.join(ROOT, "fixtures", "demo_token.json"), encoding="utf-8") as fh:
    FIXTURE = json.load(fh)
SOURCES = {"token": "READ test", "info": "READ test", "rpc": "EXECUTED test"}
NOW = datetime(2026, 12, 12, tzinfo=timezone.utc)
MINT = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"


def demo_token():
    return normalise_token(copy.deepcopy(FIXTURE["token"]),
                           copy.deepcopy(FIXTURE["info"]))


class TestValidateMint(unittest.TestCase):
    def test_valid(self):
        self.assertEqual(validate_mint(MINT), MINT)

    def test_invalid_rejected(self):
        for bad in ["", "hello", "0OIl" * 10, MINT + "x" * 20]:
            with self.assertRaises(ValueError):
                validate_mint(bad)


class TestImpact(unittest.TestCase):
    def test_formula(self):
        # reserve 200k -> one side 100k; trade 1000 -> 1000/101000 = 0.990%
        self.assertAlmostEqual(estimate_price_impact_pct(1000, 200_000), 0.990, places=3)

    def test_unknown_when_no_reserve(self):
        self.assertIsNone(estimate_price_impact_pct(1000, None))
        self.assertIsNone(estimate_price_impact_pct(1000, 0))


class TestNormalise(unittest.TestCase):
    def test_fixture_fields(self):
        t = demo_token()
        self.assertEqual(t["symbol"], "DEMO")
        self.assertEqual(t["total_reserve_usd"], 850_000)
        self.assertEqual(len(t["pools"]), 2)
        self.assertEqual(t["pools"][0]["reserve_usd"], 600_000)  # sorted desc
        self.assertEqual(t["gt_score"], 82.5)
        self.assertEqual(t["top10_holder_pct"], 18.5)
        self.assertIs(t["is_honeypot"], False)

    def test_missing_fields_become_none_not_invented(self):
        t = normalise_token({"data": {"attributes": {}}}, None)
        self.assertIsNone(t["price_usd"])
        self.assertIsNone(t["gt_score"])
        self.assertEqual(t["pools"], [])


class TestVerdict(unittest.TestCase):
    def evaluate_demo(self, trade=1000, token=None, onchain=None):
        return evaluate(MINT, trade, token or demo_token(),
                        onchain if onchain is not None else copy.deepcopy(FIXTURE["onchain"]),
                        SOURCES, demo=True, now=NOW)

    def test_healthy_demo_is_go(self):
        r = self.evaluate_demo()
        self.assertEqual(r.verdict, "GO", [(c.id, c.status) for c in r.checks])
        self.assertEqual(r.score, 100)

    def test_huge_trade_is_no_go(self):
        r = self.evaluate_demo(trade=500_000)  # impact >> 5%
        self.assertEqual(r.verdict, "NO-GO")
        impact = [c for c in r.checks if c.id == "price_impact"][0]
        self.assertEqual(impact.status, "fail")

    def test_honeypot_is_no_go(self):
        t = demo_token(); t["is_honeypot"] = True
        self.assertEqual(self.evaluate_demo(token=t).verdict, "NO-GO")

    def test_live_authority_is_caution(self):
        oc = copy.deepcopy(FIXTURE["onchain"])
        oc["mint_authority"] = "SomeAuthority1111111111111111111111111111"
        t = demo_token(); t["mint_authority"] = oc["mint_authority"]
        t["mint_authority_present"] = True
        r = self.evaluate_demo(token=t, onchain=oc)
        self.assertEqual(r.verdict, "CAUTION")

    def test_authority_mismatch_is_no_go(self):
        oc = copy.deepcopy(FIXTURE["onchain"])
        oc["freeze_authority"] = "HiddenFreeze11111111111111111111111111111"
        # CoinGecko fixture says freeze_authority is null -> mismatch with chain
        r = self.evaluate_demo(onchain=oc)
        self.assertEqual(r.verdict, "NO-GO")
        check = [c for c in r.checks if c.id == "authority_crosscheck"][0]
        self.assertIn("MISMATCH", check.value)

    def test_unknown_data_is_caution_never_go(self):
        t = normalise_token({"data": {"attributes": {}}}, None)
        r = evaluate(MINT, 1000, t, {"rpc_ok": False}, SOURCES, now=NOW)
        self.assertEqual(r.verdict, "CAUTION")
        self.assertTrue(any(c.status == "unknown" for c in r.checks))

    def test_every_check_names_a_source(self):
        r = self.evaluate_demo()
        for c in r.checks:
            self.assertTrue(c.source.strip(), c.id)
            self.assertTrue(c.evidence.strip(), c.id)


class TestDemoEndToEnd(unittest.TestCase):
    def test_demo_run_is_labelled(self):
        r = run_preflight(MINT, 1000, demo=True)
        self.assertTrue(r.demo)
        self.assertEqual(r.verdict, "GO")
        self.assertEqual(r.to_dict()["attribution"], "Data by CoinGecko")


class TestWatch(unittest.TestCase):
    def test_alert_on_liquidity_drop_and_verdict_change(self):
        lines = []
        prev = {MINT: {"verdict": "NO-GO", "liquidity": 2_000_000}}
        state = watch_once([{"mint": MINT, "trade_usd": 1000}], prev,
                           liquidity_drop_pct=20, demo=True, emit=lines.append)
        joined = "\n".join(lines)
        self.assertIn("verdict changed NO-GO -> GO", joined)
        self.assertIn("liquidity dropped", joined)  # 850k vs 2M = 57.5% drop
        self.assertEqual(state[MINT]["verdict"], "GO")


def top_holders_payload(percentages, updated="2026-12-12T00:00:00Z"):
    """Fixture in the verified Analyst+ shape: string numbers, label may
    be null. Percentages are invented test values, not live data."""
    return {"data": {"attributes": {
        "last_updated_at": updated,
        "holders": [
            {"rank": i + 1, "address": f"Holder{i + 1:036d}",
             "label": "Known Exchange" if i == 0 else None,
             "amount": str(1000 - i), "percentage": str(p),
             "value": str(5000 - i)}
            for i, p in enumerate(percentages)
        ],
    }}}


class TestTopHolders(unittest.TestCase):
    def test_parses_string_percentages_and_null_labels(self):
        parsed = normalise_top_holders(
            top_holders_payload([19.5798, 8.7276, 5.0, 4.0, 3.0,
                                 2.0, 1.5, 1.0, 0.8, 0.6, 0.4]))
        self.assertAlmostEqual(parsed["top1_pct"], 19.5798)
        # top-10 excludes the 11th row
        self.assertAlmostEqual(parsed["top10_pct"], 46.2074, places=4)
        self.assertEqual(parsed["rows_returned"], 11)
        self.assertEqual(parsed["last_updated_at"], "2026-12-12T00:00:00Z")
        self.assertEqual(parsed["holders"][0]["label"], "Known Exchange")
        self.assertIsNone(parsed["holders"][1]["label"])

    def test_empty_and_failed_payloads_become_none(self):
        for bad in [None, {}, {"data": {"attributes": {"holders": []}}},
                    {"data": {"attributes": {"holders": [
                        {"rank": 1, "percentage": "not-a-number"}]}}},
                    {"error": "plan does not support this endpoint"}]:
            self.assertIsNone(normalise_top_holders(bad), bad)

    def test_precise_rows_replace_info_figure_without_double_scoring(self):
        # Info says top-10 is a healthy 18.5%; precise rows say one wallet
        # holds 60%. The single holder check must follow the precise data.
        t = normalise_token(copy.deepcopy(FIXTURE["token"]),
                            copy.deepcopy(FIXTURE["info"]),
                            top_holders_payload([60.0, 10.0, 5.0]))
        r = evaluate(MINT, 1000, t, copy.deepcopy(FIXTURE["onchain"]),
                     SOURCES, demo=True, now=NOW)
        holder_checks = [c for c in r.checks if c.id == "holder_concentration"]
        self.assertEqual(len(holder_checks), 1)
        self.assertEqual(holder_checks[0].status, "fail")
        self.assertIn("top-1 60.00%", holder_checks[0].value)
        self.assertIn("top_holders", holder_checks[0].source)
        self.assertIn("2026-12-12T00:00:00Z", holder_checks[0].evidence)
        self.assertEqual(r.verdict, "NO-GO")

    def test_fallback_to_info_states_why_top_holders_unavailable(self):
        t = demo_token()
        t["top_holders_unavailable_reason"] = (
            "endpoint requires Analyst+ (pro mode); current mode is demo")
        r = evaluate(MINT, 1000, t, copy.deepcopy(FIXTURE["onchain"]),
                     SOURCES, demo=True, now=NOW)
        check = [c for c in r.checks if c.id == "holder_concentration"][0]
        self.assertEqual(check.status, "pass")  # info figure 18.5%
        self.assertIn("Precise top_holders unavailable", check.evidence)
        self.assertIn("Analyst+", check.evidence)

    def test_unknown_when_neither_source_returned(self):
        t = normalise_token({"data": {"attributes": {}}}, None)
        t["top_holders_unavailable_reason"] = "HTTP 403 from top_holders"
        r = evaluate(MINT, 1000, t, {"rpc_ok": False}, SOURCES, now=NOW)
        check = [c for c in r.checks if c.id == "holder_concentration"][0]
        self.assertEqual(check.status, "unknown")
        self.assertIn("HTTP 403", check.evidence)

    def test_client_refuses_top_holders_outside_pro_mode(self):
        for client in [CoinGeckoClient(api_key="", plan=""),
                       CoinGeckoClient(api_key="test-only", plan="demo")]:
            with self.assertRaises(PreflightError):
                client.top_holders(MINT)


if __name__ == "__main__":
    unittest.main()


class TestLiveShapeSemantics(unittest.TestCase):
    """Regression tests from the live USDC payload inspected 2026-12-12:
    token/info uses 'yes'/'no'/'unknown' strings, and top_pools can be
    quote-side pools with inflated reserves."""

    def test_honeypot_unknown_is_unknown_not_flagged(self):
        info = copy.deepcopy(FIXTURE["info"])
        info["data"]["attributes"]["is_honeypot"] = "unknown"
        t = normalise_token(copy.deepcopy(FIXTURE["token"]), info)
        self.assertIsNone(t["is_honeypot"])

    def test_authority_yes_matches_live_rpc_as_warn_not_mismatch(self):
        info = copy.deepcopy(FIXTURE["info"])
        info["data"]["attributes"]["mint_authority"] = "yes"
        info["data"]["attributes"]["freeze_authority"] = "yes"
        t = normalise_token(copy.deepcopy(FIXTURE["token"]), info)
        oc = copy.deepcopy(FIXTURE["onchain"])
        oc["mint_authority"] = "BJE5MMbqXjVwjAF7oxwPYXnTXDyspzZyt4vwenNw5ruG"
        oc["freeze_authority"] = "7dGbd2QZcCKcTndnHcTL8q7SMVXAkp688NTQYwrRCrar"
        r = evaluate(MINT, 1000, t, oc, SOURCES, now=NOW)
        check = [c for c in r.checks if c.id == "authority_crosscheck"][0]
        self.assertEqual(check.status, "warn")
        self.assertEqual(r.verdict, "CAUTION")

    def test_quote_only_pools_yield_unknowns_not_fake_numbers(self):
        tok = copy.deepcopy(FIXTURE["token"])
        for pool in tok["included"]:
            pool["relationships"]["base_token"]["data"]["id"] = "solana_SomeOtherToken111111111111111111111111"
            pool["attributes"]["reserve_in_usd"] = "999999999999"
        t = normalise_token(tok, copy.deepcopy(FIXTURE["info"]))
        r = evaluate(MINT, 1000, t, copy.deepcopy(FIXTURE["onchain"]), SOURCES, now=NOW)
        by_id = {c.id: c for c in r.checks}
        self.assertEqual(by_id["pool_age"].status, "unknown")
        self.assertEqual(by_id["pool_concentration"].status, "unknown")
        # impact must be capped by total token reserve, not the fake pool
        self.assertIn("$850,000.00", by_id["price_impact"].evidence)
