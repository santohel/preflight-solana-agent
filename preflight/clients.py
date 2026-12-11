"""Network clients: CoinGecko (pro/demo), GeckoTerminal keyless, Solana RPC.

Read-only. No wallet, no seed phrase, no transactions, ever.
Every failure raises PreflightError with the real HTTP status / RPC error;
callers surface it honestly instead of substituting invented numbers.
"""
from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request

USER_AGENT = "preflight-agent/0.1 (Superteam Earn hackathon; read-only)"


class PreflightError(Exception):
    pass


def load_dotenv(path=".env"):
    """Tiny .env loader (stdlib only). Existing env vars win."""
    try:
        with open(path, encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, _, value = line.partition("=")
                os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))
    except FileNotFoundError:
        pass


def _request_json(url, headers=None, payload=None, timeout=20):
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(url, data=data, method="POST" if data else "GET")
    req.add_header("User-Agent", USER_AGENT)
    req.add_header("Accept", "application/json")
    if data:
        req.add_header("Content-Type", "application/json")
    for k, v in (headers or {}).items():
        req.add_header(k, v)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "replace")[:300]
        raise PreflightError(f"HTTP {e.code} from {url.split('?')[0]}: {body}") from e
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as e:
        raise PreflightError(f"Request failed for {url.split('?')[0]}: {e}") from e


class CoinGeckoClient:
    """Three modes, chosen by env:

    COINGECKO_PLAN=pro   + COINGECKO_API_KEY -> pro-api.coingecko.com/api/v3
                                                header x-cg-pro-api-key
                                                (hackathon Analyst key)
    COINGECKO_PLAN=demo  + COINGECKO_API_KEY -> api.coingecko.com/api/v3
                                                header x-cg-demo-api-key
    (no key)             -> keyless GeckoTerminal public API,
                            api.geckoterminal.com/api/v2, same JSON:API shape,
                            lower rate limits. Paths drop the /onchain prefix.
    """

    def __init__(self, api_key=None, plan=None):
        self.api_key = api_key if api_key is not None else os.environ.get("COINGECKO_API_KEY", "")
        self.plan = (plan or os.environ.get("COINGECKO_PLAN", "")).lower()
        if self.api_key and self.plan == "pro":
            self.mode, self.base = "pro", "https://pro-api.coingecko.com/api/v3/onchain"
            self.headers = {"x-cg-pro-api-key": self.api_key}
        elif self.api_key:
            self.mode, self.base = "demo", "https://api.coingecko.com/api/v3/onchain"
            self.headers = {"x-cg-demo-api-key": self.api_key}
        else:
            self.mode, self.base = "keyless-geckoterminal", "https://api.geckoterminal.com/api/v2"
            self.headers = {}

    def _label(self, path):
        prefix = "READ CoinGecko" if self.mode in ("pro", "demo") else "READ GeckoTerminal (keyless, CoinGecko onchain data)"
        return f"{prefix} {path}"

    def token_with_pools(self, mint):
        path = f"/networks/solana/tokens/{mint}?include=top_pools"
        return _request_json(self.base + path, self.headers), self._label(path)

    def token_info(self, mint):
        path = f"/networks/solana/tokens/{mint}/info"
        return _request_json(self.base + path, self.headers), self._label(path)

    def top_holders(self, mint):
        """Precise holder rows. Analyst+ only: verified live 2026-12-12 on
        the Pro API with a hackathon Analyst key. Refuses in demo/keyless
        mode instead of firing a request the plan cannot serve."""
        if self.mode != "pro":
            raise PreflightError(
                "top_holders requires an Analyst+ key in pro mode "
                f"(COINGECKO_PLAN=pro); current mode is {self.mode}")
        path = f"/networks/solana/tokens/{mint}/top_holders"
        label = ("READ CoinGecko GET "
                 f"/onchain/networks/solana/tokens/{mint}/top_holders")
        return _request_json(self.base + path, self.headers), label


class SolanaRPC:
    """Read-only Solana JSON-RPC. Default public mainnet endpoint."""

    def __init__(self, url=None):
        self.url = url or os.environ.get("SOLANA_RPC_URL", "https://api.mainnet-beta.solana.com")

    def _call(self, method, params):
        payload = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}
        try:
            resp = _request_json(self.url, payload=payload)
        except PreflightError as e:
            if "429" not in str(e):
                raise
            time.sleep(2)  # public RPC rate-limits getTokenLargestAccounts
            resp = _request_json(self.url, payload=payload)
        if isinstance(resp, dict) and resp.get("error"):
            raise PreflightError(f"Solana RPC {method} error: {resp['error']}")
        return (resp or {}).get("result")

    def mint_account(self, mint):
        """Mint/freeze authority, supply, decimals straight from the chain."""
        result = self._call("getAccountInfo", [mint, {"encoding": "jsonParsed"}])
        value = (result or {}).get("value")
        if not value:
            raise PreflightError(f"Mint account {mint} not found on Solana mainnet.")
        info = (((value.get("data") or {}).get("parsed") or {}).get("info") or {})
        return {
            "mint_authority": info.get("mintAuthority"),
            "freeze_authority": info.get("freezeAuthority"),
            "supply_raw": info.get("supply"),
            "decimals": info.get("decimals"),
            "is_initialized": info.get("isInitialized"),
        }

    def largest_accounts_pct(self, mint, supply_raw):
        """Share of supply in the largest token accounts (includes pool vaults)."""
        result = self._call("getTokenLargestAccounts", [mint])
        accounts = (result or {}).get("value") or []
        if not accounts or not supply_raw:
            return None, len(accounts)
        try:
            total = sum(float(a.get("amount") or 0) for a in accounts)
            supply = float(supply_raw)
        except (TypeError, ValueError):
            return None, len(accounts)
        if supply <= 0:
            return None, len(accounts)
        return 100.0 * total / supply, len(accounts)

    def read_mint(self, mint):
        """Combined read; partial failures are reported, not hidden."""
        out = {"rpc_ok": False, "rpc_url": self.url,
               "source": f"EXECUTED Solana JSON-RPC getAccountInfo/getTokenLargestAccounts via {self.url}"}
        try:
            out.update(self.mint_account(mint))
            out["rpc_ok"] = True
        except PreflightError as e:
            out["error"] = str(e)
            return out
        try:
            pct, count = self.largest_accounts_pct(mint, out.get("supply_raw"))
            out["largest_accounts_pct"] = pct
            out["largest_accounts_count"] = count
        except PreflightError as e:
            out["largest_accounts_pct"] = None
            out["largest_accounts_error"] = str(e)
        return out
